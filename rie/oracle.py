"""Independent expected-value calculator ("oracle").

Reads the fixture JSONL files in pure Python, without a database, and computes attribution and the 20 KPIs
following the rules in data_dictionary.md. It shares no code with the SQL implementation, so when the two results
agree, the rules have been implemented twice as documented.

    python -m rie.oracle fixtures/tenant1      # writes expected_kpis.json
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from collections import defaultdict
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

from rie.tenants import DATA_END, DATA_START, TENANTS

D2, D4 = Decimal("0.01"), Decimal("0.0001")
STAGE_RANK = {"subscriber": 1, "lead": 2, "marketingqualifiedlead": 3, "salesqualifiedlead": 4,
              "opportunity": 5, "customer": 6, "evangelist": 7}


def q2(x):
    return None if x is None else Decimal(x).quantize(D2, ROUND_HALF_UP)


def q4(x):
    return None if x is None else Decimal(x).quantize(D4, ROUND_HALF_UP)


def ratio(n, d):
    return None if n is None or d in (None, 0) else q4(Decimal(n) / Decimal(d))


def ts(s):
    return None if s in (None, "") else datetime.fromisoformat(s.replace("Z", "+00:00"))


def norm(x):
    if x is None:
        return None
    y = re.sub(r"\s+", " ", x).strip(" ").lower()
    return y or None


def sha(x):
    return None if x is None else hashlib.sha256(x.encode()).hexdigest()


def strip_or_none(x):
    if x is None:
        return None
    y = x.strip(" ")
    return y or None


def channel(medium, source):
    m = norm(medium)
    if m in ("cpc", "ppc", "paid_search", "paidsearch"):
        return "paid_search"
    if m in ("email", "newsletter"):
        return "email"
    if m in ("paid_social", "paidsocial"):
        return "paid_social"
    if m in ("social", "organic_social"):
        return "organic_social"
    if m == "referral":
        return "referral"
    if m == "organic":
        return "organic_search"
    if m is not None or norm(source) is not None:
        return "other"
    return None


def read(d: Path, name):
    p = d / f"{name}.jsonl"
    return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()] if p.exists() else []


def latest(rows, key, order):
    best = {}
    for r in rows:
        k = key(r)
        if k not in best or order(r) > order(best[k]):
            best[k] = r
    return best


def months(start: date, end: date):
    m = date(start.year, start.month, 1)
    while m <= end:
        nxt = date(m.year + (m.month == 12), m.month % 12 + 1, 1)
        yield m.strftime("%Y-%m"), max(m, start), min(nxt - timedelta(days=1), end)
        m = nxt


def combine(items, conflict_reason, disagree_reason, unknown_reason):
    """items: list of (status, level, key, reason). Returns (status, level, key, reason)."""
    if any(s == "conflicted" for s, _, _, _ in items):
        return ("conflicted", "unknown", None, conflict_reason)
    keys = {k for s, lv, k, _ in items if lv in ("direct", "declared")}
    if len(keys) > 1:
        return ("conflicted", "unknown", None, disagree_reason)
    if len(keys) == 1:
        k = next(iter(keys))
        lv = "direct" if any(l == "direct" for _, l, _, _ in items) else "declared"
        return ("attributed", lv, k, None)
    if any(lv == "aggregate_only" for _, lv, _, _ in items):
        return ("attributed", "aggregate_only", "paid_search|", None)
    return ("unknown", "unknown", None, unknown_reason(items))


def split_key(status, level, key):
    if status != "attributed":
        return None, None
    ch, _, ref = key.partition("|")
    camp = ref if level in ("direct", "declared") and ref and not ref.startswith("utm:") else None
    return ch, camp


def compute_expected(d: Path) -> dict:
    tenant = json.loads((d / "manifest.json").read_text())["tenant_id"]
    cfg = TENANTS[tenant]
    tz = ZoneInfo(cfg["reporting_timezone"])
    base = cfg["base_currency"]
    fx_dir = d.parent / "tenant1"  # FX is global reference data (included in the tenant1 fixture)
    fx = {}
    for r in read(fx_dir, "fx_rates"):
        fx.setdefault((r["rate_date"], r["from_ccy"], r["to_ccy"]), Decimal(r["rate"]))

    def rate(day: date, ccy):
        if ccy == base:
            return Decimal(1)
        return fx.get((day.isoformat(), ccy, base))

    # ---------------- ads
    ads = latest(read(d, "ads_campaign_daily"), lambda r: (r["campaign_id"], r["date_local"]), lambda r: r["fetched_at"])
    campaigns = {}
    for r in sorted(read(d, "ads_campaign_daily"), key=lambda r: (r["date_local"], r["fetched_at"])):
        campaigns[r["campaign_id"]] = norm(r["campaign_name"])
    name_to_id = {v: k for k, v in campaigns.items()}
    spend_rows = []
    for (cid, day), r in ads.items():
        dl = date.fromisoformat(day)
        cost = Decimal(r["cost_micros"]) / Decimal(1_000_000)
        rt = rate(dl, r["account_currency"])
        spend_rows.append({"date": dl, "spend": q2(cost * rt) if rt is not None else None, "clicks": r["clicks"],
                           "impressions": r["impressions"], "conv": Decimal(r["conversions"]),
                           "tz": r["account_timezone"], "ccy": r["account_currency"]})
    clicks = {}
    for r in sorted(read(d, "ads_click_view"), key=lambda r: r["fetched_at"]):
        clicks[sha(r["gclid"].strip(" "))] = r["campaign_id"]

    ga4 = latest(read(d, "ga4_reports"),
                 lambda r: (r["date_local"], json.dumps(r["dimension_json"], sort_keys=True)) if r["requested_report"] == "daily_acquisition_v1" else None,
                 lambda r: r["requested_at"])
    ga4.pop(None, None)

    # ---------------- contacts → persons
    cl = latest(read(d, "hubspot_contacts"), lambda r: r["contact_id"], lambda r: (r["updated_at"], r["fetched_at"]))
    contacts = {}
    for cid, r in cl.items():
        if r["archived"]:
            continue
        p = r["props_json"]
        email = p.get("email")
        email_n = email.strip(" ").lower() if email is not None else None
        created = ts(p.get("createdate")) or ts(r["created_at"])
        gclid = strip_or_none(p.get("hs_google_click_id"))
        contacts[cid] = {
            "id": cid, "email_hash": sha(email_n) if email_n else None, "created": created,
            "stage": p.get("lifecyclestage"), "mql": ts(p.get("hs_lifecyclestage_marketingqualifiedlead_date")),
            "sql": ts(p.get("hs_lifecyclestage_salesqualifiedlead_date")),
            "utm_source": norm(p.get("utm_source")), "utm_medium": norm(p.get("utm_medium")), "utm_campaign": norm(p.get("utm_campaign")),
            "gclid_hash": sha(gclid), "has_gbraid": bool(strip_or_none(p.get("gbraid")) or strip_or_none(p.get("wbraid"))),
            "hs_source": (strip_or_none(p.get("hs_analytics_source")) or "").upper() or None,
        }
    groups = defaultdict(list)
    for c in contacts.values():
        groups[("e", c["email_hash"]) if c["email_hash"] else ("c", c["id"])].append(c)
    persons = {}
    for members in groups.values():
        members.sort(key=lambda c: (c["created"], c["id"]))
        pid = f"P{members[0]['id']}"
        for c in members:
            c["person"] = pid
        mqls = [c["mql"] for c in members if c["mql"]]
        sqls = [c["sql"] for c in members if c["sql"]]
        persons[pid] = {"members": members, "lead": members[0]["created"], "mql": min(mqls) if mqls else None,
                        "sql": min(sqls) if sqls else None,
                        "rank": max(STAGE_RANK.get(c["stage"], 0) for c in members)}

    # ---------------- contact attribution
    contact_attr = {}
    for c in contacts.values():
        click_c = clicks.get(c["gclid_hash"]) if c["gclid_hash"] else None
        utm_c = None
        if c["utm_campaign"] is not None:
            utm_c = c["utm_campaign"] if c["utm_campaign"] in campaigns else name_to_id.get(c["utm_campaign"])
        ch = channel(c["utm_medium"], c["utm_source"])
        click_key = f"paid_search|{click_c}" if click_c else None
        if utm_c:
            utm_key = f"paid_search|{utm_c}"
        elif ch is not None and ch != "paid_search":
            utm_key = f"{ch}|utm:{c['utm_campaign'] or ''}"
        else:
            utm_key = None
        agg = (ch == "paid_search" and utm_c is None) or c["has_gbraid"] or c["hs_source"] == "PAID_SEARCH"
        if click_key and utm_key and click_key != utm_key:
            res = ("conflicted", "unknown", None, "click_vs_utm_conflict")
        elif click_key:
            res = ("attributed", "direct", click_key, None)
        elif utm_key:
            res = ("attributed", "declared", utm_key, None)
        elif agg:
            res = ("attributed", "aggregate_only", "paid_search|", None)
        else:
            res = ("unknown", "unknown", None, "gclid_not_in_click_view" if c["gclid_hash"] else "no_tracking_evidence")
        contact_attr[c["id"]] = res

    person_attr = {}
    for pid, p in persons.items():
        items = [contact_attr[c["id"]] for c in p["members"]]
        person_attr[pid] = combine(items, "contact_level_conflict", "duplicate_contacts_disagree",
                                   lambda it: "gclid_not_in_click_view" if any(r == "gclid_not_in_click_view" for *_, r in it) else "no_tracking_evidence")

    # ---------------- deals
    dl_ = latest(read(d, "hubspot_deals"), lambda r: r["deal_id"], lambda r: (r["updated_at"], r["fetched_at"]))
    deals = {}
    for did, r in dl_.items():
        if r["archived"]:
            continue
        created, closed = ts(r["created_at"]), ts(r["closed_at"])
        cdate = created.astimezone(tz).date()
        kdate = closed.astimezone(tz).date() if closed else None
        amt = Decimal(r["amount"]) if r["amount"] is not None else None
        ccy = r["currency"].upper() if r["currency"] else None
        rc = rate(cdate, ccy)
        rk = rate(kdate, ccy) if kdate else None
        deals[did] = {"id": did, "new": r["pipeline"] == "default", "won": r["stage"] == "closedwon", "lost": r["stage"] == "closedlost",
                      "cdate": cdate, "kdate": kdate,
                      "base_c": q2(amt * rc) if amt is not None and rc is not None else None,
                      "base_k": q2(amt * rk) if amt is not None and rk is not None else None, "persons": set()}
    for a in read(d, "hubspot_associations"):
        if a["contact_id"] in contacts and a["deal_id"] in deals:
            deals[a["deal_id"]]["persons"].add(contacts[a["contact_id"]]["person"])
    deal_attr = {}
    for did, dd in deals.items():
        if not dd["persons"]:
            deal_attr[did] = ("unknown", "unknown", None, "no_associated_contacts")
        else:
            deal_attr[did] = combine([person_attr[p] for p in sorted(dd["persons"])], "associated_person_conflicted",
                                     "associated_persons_disagree", lambda it: "no_tracking_evidence")
        dd["status"], dd["level"], key, dd["reason"] = deal_attr[did]
        dd["channel"], dd["campaign"] = split_key(dd["status"], dd["level"], key)

    # ---------------- KPIs
    local = lambda t: t.astimezone(tz).date() if t else None
    n_campaigns = len(campaigns)
    mql_stage = [p for p in persons.values() if p["rank"] >= 3]
    sql_stage = [p for p in persons.values() if p["rank"] >= 4]
    mql_comp = q4(Decimal(sum(1 for p in mql_stage if p["mql"])) / len(mql_stage)) if mql_stage else Decimal(1)
    sql_comp = q4(Decimal(sum(1 for p in sql_stage if p["sql"])) / len(sql_stage)) if sql_stage else Decimal(1)
    kpis = {}
    for label, ps, pe in months(DATA_START, DATA_END):
        inp = lambda x: x is not None and ps <= x <= pe
        sr = [r for r in spend_rows if inp(r["date"])]
        ok = [r for r in sr if r["spend"] is not None]
        expected_rows = n_campaigns * ((pe - ps).days + 1)
        spend = q2(sum(r["spend"] for r in ok)) if ok else None
        spend_comp = q4(Decimal(len(ok)) / expected_rows) if expected_rows else Decimal(1)
        ads_comp = q4(Decimal(len(sr)) / expected_rows) if expected_rows else Decimal(1)
        g = [r for k, r in ga4.items() if inp(date.fromisoformat(r["date_local"]))]
        gp = [r for r in g if channel(r["dimension_json"]["sessionMedium"], r["dimension_json"]["sessionSource"]) == "paid_search"]
        thr = lambda r: bool(r["report_metadata"].get("subject_to_thresholding"))
        leads = sum(1 for p in persons.values() if inp(local(p["lead"])))
        mqls = sum(1 for p in persons.values() if inp(local(p["mql"])))
        sqls = sum(1 for p in persons.values() if inp(local(p["sql"])))
        opps = [x for x in deals.values() if x["new"] and inp(x["cdate"])]
        closed = [x for x in deals.values() if x["new"] and inp(x["kdate"])]
        won = [x for x in closed if x["won"]]
        lost = [x for x in closed if x["lost"]]
        paid = lambda x: x["channel"] == "paid_search" and x["campaign"] is not None
        o_ok = [x for x in opps if x["base_c"] is not None]
        w_ok = [x for x in won if x["base_k"] is not None]
        pipeline = Decimal(0) if not opps else (sum(x["base_c"] for x in o_ok) if o_ok else None)
        pipeline_paid = Decimal(0) if not opps else (sum((x["base_c"] for x in o_ok if paid(x)), Decimal(0)) if o_ok else None)
        revenue = Decimal(0) if not won else (sum(x["base_k"] for x in w_ok) if w_ok else None)
        revenue_paid = Decimal(0) if not won else (sum((x["base_k"] for x in w_ok if paid(x)), Decimal(0)) if w_ok else None)
        pipe_comp = q4(Decimal(len(o_ok)) / len(opps)) if opps else Decimal(1)
        rev_comp = q4(Decimal(len(w_ok)) / len(won)) if won else Decimal(1)
        opps_cov = ratio(sum(1 for x in opps if x["level"] in ("direct", "declared")), len(opps))
        won_cov = ratio(sum(1 for x in won if x["level"] in ("direct", "declared")), len(won))
        won_paid = sum(1 for x in won if paid(x))
        vals = {
            "spend": (spend, spend_comp, None),
            "clicks": (Decimal(sum(r["clicks"] for r in sr)), ads_comp, None),
            "impressions": (Decimal(sum(r["impressions"] for r in sr)), ads_comp, None),
            "ads_platform_conversions": (sum((r["conv"] for r in sr), Decimal(0)), ads_comp, None),
            "ga4_sessions_paid_search": (Decimal(sum(r["metric_json"]["sessions"] for r in gp)),
                                         q4(1 - Decimal(sum(map(thr, gp))) / len(gp)) if gp else Decimal(1), None),
            "ga4_generate_lead_events": (Decimal(sum(r["metric_json"].get("keyEvents:generate_lead", 0) for r in g)),
                                         q4(1 - Decimal(sum(map(thr, g))) / len(g)) if g else Decimal(1), None),
            "leads": (Decimal(leads), Decimal(1), None),
            "mqls": (Decimal(mqls), mql_comp, None),
            "sqls": (Decimal(sqls), sql_comp, None),
            "opportunities": (Decimal(len(opps)), Decimal(1), None),
            "pipeline_created": (pipeline, pipe_comp, None),
            "won_deals": (Decimal(len(won)), Decimal(1), None),
            "closed_won_revenue": (revenue, rev_comp, None),
            "win_rate": (ratio(len(won), len(won) + len(lost)), Decimal(1), None),
            "cpl": (ratio(spend, leads), spend_comp, None),
            "cost_per_mql": (ratio(spend, mqls), min(spend_comp, mql_comp), None),
            "cost_per_sql": (ratio(spend, sqls), min(spend_comp, sql_comp), None),
            "paid_search_sourced_pipeline": (pipeline_paid, pipe_comp, opps_cov),
            "roas_attributed": (ratio(revenue_paid, spend), min(spend_comp, rev_comp), won_cov),
            "paid_media_cac_proxy": (ratio(spend, won_paid), spend_comp, won_cov),
        }
        for name, (v, comp, cov) in vals.items():
            kpis[(label, name)] = {"value": None if v is None else str(v), "completeness": str(comp),
                                   "join_coverage": None if cov is None else str(cov)}

    return {
        "tenant_id": tenant,
        "kpis": kpis,
        "contact_attribution": {str(k): v for k, v in contact_attr.items()},
        "person_attribution": person_attr,
        "deal_attribution": {str(k): v for k, v in deal_attr.items()},
        "persons": {pid: {"contact_count": len(p["members"]), "lead_date": local(p["lead"]).isoformat(),
                          "mql_date": local(p["mql"]).isoformat() if p["mql"] else None,
                          "sql_date": local(p["sql"]).isoformat() if p["sql"] else None} for pid, p in persons.items()},
        "deals": {str(k): {"amount_base_at_close": None if v["base_k"] is None else str(v["base_k"]),
                           "won_month": v["kdate"].strftime("%Y-%m") if v["won"] and v["kdate"] else None}
                  for k, v in deals.items()},
    }


def main(argv=None):
    d = Path((argv or sys.argv[1:] or ["fixtures/tenant1"])[0])
    res = compute_expected(d)
    out = {f"{k[0]}|{k[1]}": v for k, v in sorted(res["kpis"].items())}
    (d / "expected_kpis.json").write_text(json.dumps(out, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print(f"wrote {d / 'expected_kpis.json'} ({len(out)} KPI rows)")


if __name__ == "__main__":
    main()
