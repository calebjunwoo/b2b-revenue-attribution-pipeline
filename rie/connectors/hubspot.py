"""HubSpot CRM read-only adapter → raw.hubspot_contacts, raw.hubspot_deals, raw.hubspot_associations.

Phases: contacts search (incremental) → archived contacts → deals search (incremental, batch association lookups per page)
→ archived deals (+associations). Each page is a commit unit, and the cursor records phase / after / the max modified time.

Incremental basis: lastmodifieddate (contacts) and hs_lastmodifieddate (deals) > the max of the last completed run.
[to confirm] the 10,000 search result cap (fail and split the range if exceeded), the maximum limit, the date filter value format (ms),
whether association changes update the deal's modified time (if not, association-only changes are missed), association lookups on archived records,
and 2026 API version and routing changes. Properties whose value is null are not stored in raw (in HubSpot null = no value).
"""
from __future__ import annotations

import copy
from datetime import datetime, timezone
from decimal import Decimal

from rie.connectors.base import Credentials, Request, RetryPolicy, RetryStats, Unit

HOST = "https://api.hubapi.com"
CONTACT_PROPS = ["email", "company", "createdate", "lastmodifieddate", "lifecyclestage", "hs_lifecyclestage_lead_date",
                 "hs_lifecyclestage_marketingqualifiedlead_date", "hs_lifecyclestage_salesqualifiedlead_date",
                 "utm_source", "utm_medium", "utm_campaign", "hs_google_click_id", "gbraid", "wbraid", "hs_analytics_source"]
DEAL_PROPS = ["dealname", "amount", "deal_currency_code", "pipeline", "dealstage", "createdate", "closedate", "hs_lastmodifieddate"]
MODIFIED = {"contacts": "lastmodifieddate", "deals": "hs_lastmodifieddate"}
PHASES = [("contacts", "search"), ("contacts", "archived"), ("deals", "search"), ("deals", "archived")]


class SearchLimitExceeded(RuntimeError):
    pass


def _ms(iso):
    return int(datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp() * 1000)


class HubSpotAdapter:
    source = "connector:hubspot"
    raw_tables = ("hubspot_contacts", "hubspot_deals", "hubspot_associations")
    SEARCH_CAP = 10_000

    def __init__(self, tenant, portal_id, transport, creds: Credentials, page_size=100, retry: RetryPolicy | None = None):
        self.tenant, self.portal_id, self.transport, self.creds = tenant, portal_id, transport, creds
        self.page_size = page_size
        self.retry = retry or RetryPolicy()
        self.stats = RetryStats()

    def _send(self, method, path, body=None, params=()):
        return self.retry.send(self.transport, Request(method, f"{HOST}{path}", params=tuple(params), body=body,
                                                       headers=(("Authorization", f"Bearer {self.creds.token}"),)), self.stats)

    def units(self, prev):
        if prev is None:
            cur = {"phase": 0, "after": None, "since_ms": {"contacts": None, "deals": None}, "max_ms": {"contacts": None, "deals": None}}
        else:
            cur = copy.deepcopy(prev)
            if prev.get("complete"):
                cur = {"phase": 0, "after": None, "since_ms": copy.deepcopy(prev["since_ms"]),
                       "max_ms": copy.deepcopy(prev["since_ms"])}
        while cur["phase"] < len(PHASES):
            kind, mode = PHASES[cur["phase"]]
            props = CONTACT_PROPS if kind == "contacts" else DEAL_PROPS
            if mode == "search":
                filters = []
                if cur["since_ms"][kind] is not None:
                    filters = [{"filters": [{"propertyName": MODIFIED[kind], "operator": "GT", "value": str(cur["since_ms"][kind])}]}]
                body = {"filterGroups": filters, "sorts": [{"propertyName": MODIFIED[kind], "direction": "ASCENDING"}],
                        "properties": props, "limit": self.page_size}
                if cur["after"]:
                    body["after"] = cur["after"]
                resp = self._send("POST", f"/crm/v3/objects/{kind}/search", body=body)
                data = resp.json()
                if int(data.get("total", 0)) > self.SEARCH_CAP:
                    raise SearchLimitExceeded(f"{kind} search total {data['total']} > {self.SEARCH_CAP}; split the window")
            else:
                params = [("archived", "true"), ("limit", str(self.page_size)), ("properties", ",".join(props))]
                if cur["after"]:
                    params.append(("after", cur["after"]))
                resp = self._send("GET", f"/crm/v3/objects/{kind}", params=params)
                data = resp.json()
            fetched_at = resp.headers.get("Date")
            results = data.get("results", [])
            rows = {f"hubspot_{kind}": [self._row(kind, o, fetched_at) for o in results]}
            for o in results:
                ms = _ms(o["updatedAt"])
                if cur["max_ms"][kind] is None or ms > cur["max_ms"][kind]:
                    cur["max_ms"][kind] = ms
            if kind == "deals" and results:
                rows["hubspot_associations"] = self._associations([o["id"] for o in results])
            nxt = data.get("paging", {}).get("next", {}).get("after")
            if nxt:
                cur["after"] = nxt
            else:
                cur["phase"], cur["after"] = cur["phase"] + 1, None
            yield Unit(rows, copy.deepcopy(cur), fetched_at)

    def finalize(self, cursor):
        return {"complete": True, "since_ms": copy.deepcopy(cursor.get("max_ms", {"contacts": None, "deals": None}))}

    def _associations(self, deal_ids):
        resp = self.retry.send(self.transport, Request(
            "POST", f"{HOST}/crm/v4/associations/deals/contacts/batch/read", body={"inputs": [{"id": i} for i in deal_ids]},
            headers=(("Authorization", f"Bearer {self.creds.token}"),)), self.stats)
        fetched_at = resp.headers.get("Date")
        out = []
        for r in resp.json().get("results", []):
            for t in r["to"]:
                types = t["associationTypes"]
                base = next((x for x in types if x["category"] == "HUBSPOT_DEFINED"), types[0])
                label = next((x["label"] for x in types if x["category"] == "USER_DEFINED" and x.get("label")), None)
                out.append({"tenant_id": self.tenant, "portal_id": self.portal_id, "contact_id": int(t["toObjectId"]),
                            "deal_id": int(r["from"]["id"]), "association_type_id": int(base["typeId"]),
                            "association_label": label, "fetched_at": fetched_at})
        return out

    def _row(self, kind, o, fetched_at):
        props = {k: v for k, v in o["properties"].items() if v is not None}
        common = {"tenant_id": self.tenant, "portal_id": self.portal_id, "props_json": props,
                  "created_at": o["createdAt"], "updated_at": o["updatedAt"], "archived": bool(o.get("archived")),
                  "fetched_at": fetched_at}
        if kind == "contacts":
            return {**common, "contact_id": int(o["id"])}
        return {**common, "deal_id": int(o["id"]),
                "amount": str(Decimal(props["amount"])) if props.get("amount") not in (None, "") else None,
                "currency": props.get("deal_currency_code"), "pipeline": props["pipeline"], "stage": props["dealstage"],
                "closed_at": props.get("closedate")}
