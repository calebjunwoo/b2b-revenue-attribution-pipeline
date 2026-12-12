"""Fake Google Ads / GA4 / HubSpot APIs, built deterministically from fixtures/<tenant>/*.jsonl.

Response shapes follow the official docs as closely as possible but were not checked against a real account. Uncertain parts
are marked `[to confirm]` in comments and in docs/connectors.md. The fake APIs return the "current state" as of `as_of`:
when a record has several snapshots, only the latest one before as_of is visible.

    python -m rie.connectors.fake_apis --record   # write sample responses to fixtures/api_responses/
"""
from __future__ import annotations

import json
import re
import sys
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Callable

from rie.config import FIXTURES
from rie.connectors.base import Request, Response
from rie.tenants import TENANTS

UTC = timezone.utc
GOOGLE_ADS_HOST = "https://googleads.googleapis.com"
GA4_HOST = "https://analyticsdata.googleapis.com"
HUBSPOT_HOST = "https://api.hubapi.com"
DEFAULT_AS_OF = datetime(2026, 11, 20, 0, 0, tzinfo=UTC)


def _ts(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def _iso(dt):
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def _read(d: Path, name):
    p = d / f"{name}.jsonl"
    return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()] if p.exists() else []


def _latest(rows, key, ts_field, as_of):
    best = {}
    for r in rows:
        t = _ts(r[ts_field])
        if t > as_of:
            continue
        k = key(r)
        if k not in best or t > _ts(best[k][ts_field]):
            best[k] = r
    return best


def _json(status, obj, as_of, extra=None):
    h = {"Content-Type": "application/json", "Date": _iso(as_of)}
    h.update(extra or {})

    def default(o):
        if isinstance(o, Decimal):
            return float(o)
        raise TypeError(o)
    return Response(status, json.dumps(obj, default=default, ensure_ascii=False), h)


def _err(status, msg, as_of):
    return _json(status, {"error": {"code": status, "message": msg}}, as_of)


def _auth_ok(req: Request, *extra_headers):
    h = dict(req.headers)
    return h.get("Authorization", "").startswith("Bearer fake-") and all(x in h for x in extra_headers)


# --------------------------------------------------------------------- Google Ads
class FakeGoogleAds:
    """POST /{ver}/customers/{cid}/googleAds:search  body={query, pageToken}

    [to confirm] The real API is said to use a fixed (large) page size. It is small here to exercise
    the pagination path.
    """

    def __init__(self, tenant, as_of=DEFAULT_AS_OF, page_size=40, root=FIXTURES, test_access_only=False):
        d = root / tenant
        self.test_access_only = test_access_only
        self.as_of = as_of
        self.page_size = page_size
        self.accounts = {a["id"]: a for a in TENANTS[tenant]["ads_accounts"]}
        rows = _latest(_read(d, "ads_campaign_daily"), lambda r: (r["campaign_id"], r["date_local"]), "fetched_at", as_of)
        self.campaign_rows = sorted(rows.values(), key=lambda r: (r["ads_account_id"], r["date_local"], r["campaign_id"]))
        self.clicks = sorted(_read(d, "ads_click_view"), key=lambda r: (r["ads_account_id"], r["click_date_local"], r["gclid"]))

    def handle(self, req: Request) -> Response:
        m = re.fullmatch(rf"{GOOGLE_ADS_HOST}/v\d+/customers/(\d+)/googleAds:search", req.url)
        if req.method != "POST" or not m:
            return _err(404, "not found", self.as_of)
        if not _auth_ok(req):
            return _err(401, "UNAUTHENTICATED", self.as_of)
        cid = m.group(1)
        if self.test_access_only:  # production account called from a Test-level Cloud project (v25+)
            return _err(403, "CLOUD_PROJECT_NOT_APPROVED_FOR_PRODUCTION", self.as_of)
        if cid not in self.accounts:
            return _err(403, "USER_PERMISSION_DENIED", self.as_of)
        q = " ".join(req.body["query"].split())
        rm = re.search(r"FROM customer WHERE segments\.date BETWEEN '(\d{4}-\d{2}-\d{2})' AND '(\d{4}-\d{2}-\d{2})'", q)
        if rm:  # account-level totals (for smoke test reconciliation)
            rows = [r for r in self.campaign_rows if r["ads_account_id"] == cid and rm.group(1) <= r["date_local"] <= rm.group(2)]
            res = [{"customer": {"id": cid}, "metrics": {"costMicros": str(sum(r["cost_micros"] for r in rows)),
                    "clicks": str(sum(r["clicks"] for r in rows)), "impressions": str(sum(r["impressions"] for r in rows))}}]
            return _json(200, {"results": res}, self.as_of)
        dm = re.search(r"segments\.date = '(\d{4}-\d{2}-\d{2})'", q)
        if not dm:
            return _err(400, "single-day segments.date filter required by this fake", self.as_of)
        day = dm.group(1)
        acct = self.accounts[cid]
        if re.search(r"\bFROM campaign\b", q):
            results = [{
                "customer": {"resourceName": f"customers/{cid}", "currencyCode": acct["currency"], "timeZone": acct["timezone"]},
                "campaign": {"resourceName": f"customers/{cid}/campaigns/{r['campaign_id']}", "id": r["campaign_id"],
                             "name": r["campaign_name"], "status": r["campaign_status"]},
                "segments": {"date": day},
                "metrics": {"costMicros": str(r["cost_micros"]), "clicks": str(r["clicks"]),
                            "impressions": str(r["impressions"]), "conversions": Decimal(r["conversions"])},
            } for r in self.campaign_rows if r["ads_account_id"] == cid and r["date_local"] == day]
        elif re.search(r"\bFROM click_view\b", q):
            results = [{
                "clickView": {"resourceName": f"customers/{cid}/clickViews/{day}~{r['gclid']}", "gclid": r["gclid"]},
                "campaign": {"resourceName": f"customers/{cid}/campaigns/{r['campaign_id']}", "id": r["campaign_id"]},
                "segments": {"date": day},
            } for r in self.clicks if r["ads_account_id"] == cid and r["click_date_local"] == day]
        else:
            return _err(400, "unsupported resource in fake", self.as_of)
        return self._page(req, results, cid, day)

    def _page(self, req, results, cid, day):
        start = int((req.body.get("pageToken") or "p:0").split(":")[1])
        page = results[start:start + self.page_size]
        body = {"results": page, "fieldMask": "fake"}
        if start + self.page_size < len(results):
            body["nextPageToken"] = f"p:{start + self.page_size}"
        return _json(200, body, self.as_of, {"request-id": f"fake-{cid}-{day}-{start}"})


# --------------------------------------------------------------------- GA4
class FakeGA4:
    """POST /v1beta/properties/{pid}:runReport  (limit/offset pagination, response-level metadata)."""

    def __init__(self, tenant, as_of=DEFAULT_AS_OF, page_size=4, root=FIXTURES):
        d = root / tenant
        self.as_of = as_of
        self.page_size = page_size
        self.property_id = TENANTS[tenant]["ga4_property_id"]
        rows = _latest(_read(d, "ga4_reports"),
                       lambda r: (r["requested_report"], r["date_local"], json.dumps(r["dimension_json"], sort_keys=True)),
                       "requested_at", as_of)
        self.rows = sorted(rows.values(), key=lambda r: (r["date_local"], json.dumps(r["dimension_json"], sort_keys=True)))
        self.quota_used = 0

    def handle(self, req: Request) -> Response:
        m = re.fullmatch(rf"{GA4_HOST}/v1beta/properties/(\d+):runReport", req.url)
        if req.method != "POST" or not m:
            return _err(404, "not found", self.as_of)
        if not _auth_ok(req):
            return _err(401, "UNAUTHENTICATED", self.as_of)
        if m.group(1) != self.property_id:
            return _err(403, "PERMISSION_DENIED", self.as_of)
        b = req.body
        (dr,) = b["dateRanges"]
        dims = [x["name"] for x in b.get("dimensions", [])]
        mets = [x["name"] for x in b["metrics"]]
        day_rows = [r for r in self.rows if dr["startDate"] <= r["date_local"] <= dr["endDate"]]
        agg = {}
        for r in day_rows:  # sum by the requested dimensions (as the real API does)
            dvals = {"date": r["date_local"].replace("-", ""), **r["dimension_json"]}
            key = tuple(str(dvals[n]) for n in dims)
            acc = agg.setdefault(key, [0] * len(mets))
            for i, n in enumerate(mets):
                acc[i] += int(r["metric_json"].get(n, 0))
        out = [{"dimensionValues": [{"value": v} for v in k], "metricValues": [{"value": str(m)} for m in ms]}
               for k, ms in sorted(agg.items())]
        off, lim = int(b.get("offset", 0)), int(b.get("limit", 10000))
        meta = {"currencyCode": day_rows[0]["report_metadata"]["currency_code"] if day_rows else "AUD",
                "timeZone": day_rows[0]["report_metadata"]["time_zone"] if day_rows else "Australia/Melbourne"}
        # [to confirm] the thresholding flag field name. Assumed to be a per-response (report) flag
        if any(r["report_metadata"].get("subject_to_thresholding") for r in day_rows):
            meta["subjectToThresholding"] = True
        self.quota_used += 1
        body = {"dimensionHeaders": [{"name": n} for n in dims],
                "metricHeaders": [{"name": n, "type": "TYPE_INTEGER"} for n in mets],
                "rows": out[off:off + min(lim, self.page_size)], "rowCount": len(out), "metadata": meta,
                "kind": "analyticsData#runReport"}
        if b.get("returnPropertyQuota"):
            body["propertyQuota"] = {"tokensPerDay": {"consumed": self.quota_used, "remaining": 200000 - self.quota_used}}
        return _json(200, body, self.as_of)


# --------------------------------------------------------------------- HubSpot
class FakeHubSpot:
    """CRM v3 search / list(archived) + v4 associations batch read.

    [to confirm] the search result cap (10,000), the maximum limit, the date filter value format (ms epoch), and whether
    associations of archived deals can be read.
    """
    SEARCH_LIMIT = 10_000

    def __init__(self, tenant, as_of=DEFAULT_AS_OF, page_size=100, root=FIXTURES):
        d = root / tenant
        self.as_of = as_of
        self.page_size = page_size
        self.portal = TENANTS[tenant]["portal_id"]
        self.objects = {
            "contacts": list(_latest(_read(d, "hubspot_contacts"), lambda r: r["contact_id"], "updated_at", as_of).values()),
            "deals": list(_latest(_read(d, "hubspot_deals"), lambda r: r["deal_id"], "updated_at", as_of).values()),
        }
        self.modified_prop = {"contacts": "lastmodifieddate", "deals": "hs_lastmodifieddate"}
        visible_deals = {r["deal_id"] for r in self.objects["deals"]}
        self.assoc = {}
        for a in _read(d, "hubspot_associations"):
            if a["deal_id"] in visible_deals:
                self.assoc.setdefault(a["deal_id"], []).append(a)

    def _obj(self, kind, r, props):
        idk = "contact_id" if kind == "contacts" else "deal_id"
        p = r["props_json"]
        o = {"id": str(r[idk]), "properties": {k: (None if p.get(k) is None else str(p[k])) for k in props},
             "createdAt": r["created_at"], "updatedAt": r["updated_at"], "archived": r["archived"]}
        if r["archived"]:
            o["archivedAt"] = r["updated_at"]
        return o

    def _page(self, items, after, limit):
        start = int(after or 0)
        lim = min(int(limit or 10), self.page_size, 200)
        body = {"results": items[start:start + lim]}
        if start + lim < len(items):
            body["paging"] = {"next": {"after": str(start + lim)}}
        return body, start

    def handle(self, req: Request) -> Response:
        if not _auth_ok(req):
            return _err(401, "Authentication credentials not found", self.as_of)
        hdr = {"X-HubSpot-RateLimit-Daily-Remaining": "249000"}
        m = re.fullmatch(rf"{HUBSPOT_HOST}/crm/v3/objects/(contacts|deals)/search", req.url)
        if m and req.method == "POST":
            kind = m.group(1)
            b = req.body
            mod = self.modified_prop[kind]
            since = None
            for g in b.get("filterGroups", []):
                for f in g["filters"]:
                    if f["propertyName"] == mod and f["operator"] == "GT":
                        since = datetime.fromtimestamp(int(f["value"]) / 1000, UTC)
            items = [r for r in self.objects[kind] if not r["archived"] and (since is None or _ts(r["updated_at"]) > since)]
            items.sort(key=lambda r: (r["updated_at"], r["contact_id" if kind == "contacts" else "deal_id"]))
            body, start = self._page([self._obj(kind, r, b.get("properties", [])) for r in items], b.get("after"), b.get("limit"))
            if start >= self.SEARCH_LIMIT:
                return _err(400, "search results beyond 10,000 are not available", self.as_of)
            body["total"] = len(items)
            return _json(200, body, self.as_of, hdr)
        m = re.fullmatch(rf"{HUBSPOT_HOST}/crm/v3/objects/(contacts|deals)", req.url)
        if m and req.method == "GET":
            kind = m.group(1)
            archived = req.param("archived") == "true"
            idk = "contact_id" if kind == "contacts" else "deal_id"
            items = sorted((r for r in self.objects[kind] if r["archived"] == archived), key=lambda r: r[idk])
            props = [p for p in (req.param("properties") or "").split(",") if p]
            body, _ = self._page([self._obj(kind, r, props) for r in items], req.param("after"), req.param("limit"))
            return _json(200, body, self.as_of, hdr)
        if req.url == f"{HUBSPOT_HOST}/crm/v4/associations/deals/contacts/batch/read" and req.method == "POST":
            results = []
            for inp in req.body["inputs"]:
                did = int(inp["id"])
                links = self.assoc.get(did, [])
                if not links:
                    continue  # [to confirm] the real API may return inputs without associations under errors
                to = []
                for a in sorted(links, key=lambda a: a["contact_id"]):
                    types = [{"category": "HUBSPOT_DEFINED", "typeId": 3, "label": None}]
                    if a["association_label"]:
                        types.append({"category": "USER_DEFINED", "typeId": 101, "label": a["association_label"]})
                    to.append({"toObjectId": a["contact_id"], "associationTypes": types})
                results.append({"from": {"id": str(did)}, "to": to})
            return _json(200, {"status": "COMPLETE", "results": results}, self.as_of, hdr)
        return _err(404, "not found", self.as_of)


# --------------------------------------------------------------------- transport
class FakeTransport:
    """Routes requests to fake services and can inject failures.

    fault(call_index, request) -> Response | None : None means normal handling.
    """

    def __init__(self, *services, fault: Callable | None = None):
        self.routes = []
        for s in services:
            host = GOOGLE_ADS_HOST if isinstance(s, FakeGoogleAds) else GA4_HOST if isinstance(s, FakeGA4) else HUBSPOT_HOST
            self.routes.append((host, s))
        self.fault = fault
        self.log: list[Request] = []

    def send(self, request: Request) -> Response:
        i = len(self.log)
        self.log.append(request)
        if self.fault:
            r = self.fault(i, request)
            if r is not None:
                return r
        for host, svc in self.routes:
            if request.url.startswith(host):
                return svc.handle(request)
        raise AssertionError(f"fake transport has no route for {request.url} (would be an external call)")


def status_at(calls: dict, retry_after: str | None = None):
    """Fault injection as {call_index: status}."""
    def fault(i, req):
        if i in calls:
            h = {"Retry-After": retry_after} if retry_after else {}
            return Response(calls[i], json.dumps({"error": "injected"}), h)
        return None
    return fault


def always_after(n: int, status=429):
    """Fails from the nth call onwards (to test the retry limit)."""
    def fault(i, req):
        return Response(status, '{"error":"injected"}', {}) if i >= n else None
    return fault


def record_samples(out: Path = FIXTURES / "api_responses"):
    """Records one sample response each (for docs and contract tests). Deterministic."""
    out.mkdir(parents=True, exist_ok=True)
    h = (("Authorization", "Bearer fake-token"),)
    samples = {
        "google_ads_campaign_search": FakeGoogleAds("tenant1", page_size=3).handle(Request(
            "POST", f"{GOOGLE_ADS_HOST}/v26/customers/1110000002/googleAds:search",
            body={"query": "SELECT campaign.id FROM campaign WHERE segments.date = '2026-10-12'"}, headers=h)),
        "google_ads_click_view_search": FakeGoogleAds("tenant1", page_size=2).handle(Request(
            "POST", f"{GOOGLE_ADS_HOST}/v26/customers/1110000001/googleAds:search",
            body={"query": "SELECT click_view.gclid FROM click_view WHERE segments.date = '2026-08-10'"}, headers=h)),
        "ga4_run_report": FakeGA4("tenant1", page_size=3).handle(Request(
            "POST", f"{GA4_HOST}/v1beta/properties/300000001:runReport", headers=h,
            body={"dateRanges": [{"startDate": "2026-10-01", "endDate": "2026-10-01"}],
                  "dimensions": [{"name": n} for n in ("date", "sessionSource", "sessionMedium", "sessionCampaignName")],
                  "metrics": [{"name": "sessions"}, {"name": "keyEvents:generate_lead"}], "limit": 3, "offset": 0,
                  "returnPropertyQuota": True})),
        "hubspot_contacts_search": FakeHubSpot("tenant1", page_size=2).handle(Request(
            "POST", f"{HUBSPOT_HOST}/crm/v3/objects/contacts/search", headers=h,
            body={"filterGroups": [], "sorts": [{"propertyName": "lastmodifieddate", "direction": "ASCENDING"}],
                  "properties": ["email", "createdate", "lastmodifieddate", "utm_campaign", "hs_google_click_id"], "limit": 2})),
        "hubspot_deals_associations_batch_read": FakeHubSpot("tenant1").handle(Request(
            "POST", f"{HUBSPOT_HOST}/crm/v4/associations/deals/contacts/batch/read", headers=h,
            body={"inputs": [{"id": "80001"}, {"id": "80002"}]})),
    }
    for name, resp in samples.items():
        (out / f"{name}.json").write_text(json.dumps({"status": resp.status, "body": json.loads(resp.body)},
                                                     indent=1, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")
    return sorted(samples)


if __name__ == "__main__":
    if "--record" in sys.argv:
        print(record_samples())
