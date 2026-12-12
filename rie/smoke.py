"""Real-account smoke test: reads only, and writes a reconciliation report against the source. Run by the user once setup is done.

    RIE_ENABLE_LIVE_HTTP=1 .venv/bin/python -m rie.smoke --tenant live1 --source google_ads --days 7
    RIE_ENABLE_LIVE_HTTP=1 .venv/bin/python -m rie.smoke --tenant live1 --source ga4 --days 7
    RIE_ENABLE_LIVE_HTTP=1 .venv/bin/python -m rie.smoke --tenant live1 --source hubspot --max-pages 20

1. Fetch a small range with the connector and load it into raw (rie_app + RLS, this tenant's rows only)
2. Fetch the same range separately from the source API as an 'aggregate query' (Ads: FROM customer, GA4: totals with no dimensions, HubSpot: search total)
   and compare it with the raw totals
3. Write reports/smoke_<tenant>_<source>_<UTC time>.md (aggregates only, no personal data or secrets; git-ignored)
"""
from __future__ import annotations

import argparse
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from rie.config import ROOT
from rie.connectors.base import Credentials, Request, RetryPolicy, RetryStats
from rie.connectors.ga4 import GA4Adapter, HOST as GA4_HOST
from rie.connectors.google_ads import API_VERSION, GoogleAdsAdapter, HOST as ADS_HOST
from rie.connectors.hubspot import HOST as HS_HOST, HubSpotAdapter
from rie.connectors.runner import run_sync
from rie.db import connect, set_tenant
from rie.load import register_tenant
from rie.tenants import TENANTS, load_local_tenants

SOURCES = ("google_ads", "ga4", "hubspot")
PLACEHOLDER = "fake-placeholder-replaced-by-live-transport"
FAILURE_HELP = {
    "google_ads_project_not_approved": ("Google Ads: the Cloud project that owns the OAuth client is still at Test access, so it cannot read production accounts "
                                        "(CLOUD_PROJECT_NOT_APPROVED_FOR_PRODUCTION). Apply for Explorer access on the Google Ads API overview page in Cloud Console "
                                        "and run this again once approved. Free-trial or suspended billing accounts can be refused."),
    "google_ads_permission_denied": "Google Ads: this Google user has no access to that ad account. Check the account ID and the user's access (read-only).",
    "http_401": "Authentication failed: check what is stored in the Keychain with `python -m rie.auth.setup status`, and re-authenticate if needed.",
    "http_403": "Insufficient permissions: check the scopes (the 4 or 2 read-only scopes) and the account role.",
    "rate_limited": "Stopped after retries because of the rate limit (429). Run the same command again later and it will continue.",
    "transport_disabled": "Real calls only happen when run with RIE_ENABLE_LIVE_HTTP=1.",
}


def _window(days, until=None):
    until = until or (date.today() - timedelta(days=1))
    return until - timedelta(days=days - 1), until


def _q(conn, tenant, sql, params=()):
    with conn.transaction():
        set_tenant(conn, tenant)
        return conn.execute(sql, params).fetchone()


def reconcile_google_ads(conn, tenant, cfg, transport, start, until, retry):
    stats, lines = RetryStats(), []
    for acct in cfg["ads_accounts"]:
        q = (f"SELECT customer.id, metrics.cost_micros, metrics.clicks, metrics.impressions FROM customer "
             f"WHERE segments.date BETWEEN '{start}' AND '{until}'")
        data = retry.send(transport, Request("POST", f"{ADS_HOST}/{API_VERSION}/customers/{acct['id']}/googleAds:search",
                                             body={"query": q}, headers=(("Authorization", f"Bearer {PLACEHOLDER}"),)), stats).json()
        src = {"cost_micros": 0, "clicks": 0, "impressions": 0}
        for r in data.get("results", []):
            m = r["metrics"]
            src["cost_micros"] += int(m.get("costMicros", 0)); src["clicks"] += int(m.get("clicks", 0))
            src["impressions"] += int(m.get("impressions", 0))
        got = _q(conn, tenant, """
            SELECT coalesce(sum(cost_micros),0), coalesce(sum(clicks),0), coalesce(sum(impressions),0) FROM (
              SELECT DISTINCT ON (campaign_id, date_local) cost_micros, clicks, impressions FROM raw.ads_campaign_daily
              WHERE tenant_id=%s AND ads_account_id=%s AND date_local BETWEEN %s AND %s
              ORDER BY campaign_id, date_local, fetched_at DESC) s""", (tenant, acct["id"], start, until))
        for (k, v), g in zip(src.items(), got):
            lines.append((f"{acct['id']} {k}", v, int(g)))
    notes = ["Dates are in the account time zone (segments.date). Campaign totals and account totals should match.",
             "If removed or paused campaigns drop out of the campaign report, totals can differ → check the differing rows."]
    return lines, notes


def reconcile_ga4(conn, tenant, cfg, transport, start, until, retry):
    stats = RetryStats()
    body = {"dateRanges": [{"startDate": str(start), "endDate": str(until)}], "dimensions": [],
            "metrics": [{"name": "sessions"}, {"name": "keyEvents:generate_lead"}]}
    data = retry.send(transport, Request("POST", f"{GA4_HOST}/v1beta/properties/{cfg['ga4_property_id']}:runReport", body=body,
                                         headers=(("Authorization", f"Bearer {PLACEHOLDER}"),)), stats).json()
    vals = [int(v["value"]) for v in (data.get("rows") or [{"metricValues": [{"value": "0"}, {"value": "0"}]}])[0]["metricValues"]]
    got = _q(conn, tenant, """
        SELECT coalesce(sum((metric_json->>'sessions')::int),0), coalesce(sum((metric_json->>'keyEvents:generate_lead')::int),0) FROM (
          SELECT DISTINCT ON (date_local, dims_key) metric_json FROM raw.ga4_reports
          WHERE tenant_id=%s AND date_local BETWEEN %s AND %s ORDER BY date_local, dims_key, requested_at DESC) s""",
             (tenant, start, until))
    notes = ["GA4 totals can differ when there are many dimension combinations, because of (other) rows and thresholding (see the Data API's reporting data expectations).",
             f"thresholding flag: {bool(data.get('metadata', {}).get('subjectToThresholding'))}"]
    return [("sessions", vals[0], int(got[0])), ("keyEvents:generate_lead", vals[1], int(got[1]))], notes


def reconcile_hubspot(conn, tenant, cfg, transport, retry, complete):
    stats, lines = RetryStats(), []
    for kind, table, idc in (("contacts", "raw.hubspot_contacts", "contact_id"), ("deals", "raw.hubspot_deals", "deal_id")):
        data = retry.send(transport, Request("POST", f"{HS_HOST}/crm/v3/objects/{kind}/search", body={"filterGroups": [], "limit": 1},
                                             headers=(("Authorization", f"Bearer {PLACEHOLDER}"),)), stats).json()
        got = _q(conn, tenant, f"""SELECT count(*) FROM (SELECT DISTINCT ON ({idc}) archived FROM {table} WHERE tenant_id=%s
                                    ORDER BY {idc}, updated_at DESC) s WHERE NOT archived""", (tenant,))
        lines.append((f"{kind} (live, not archived)", int(data.get("total", 0)), int(got[0])))
    notes = ["The search total is the value right now. Records created during the fetch can cause a difference."]
    if not complete:
        notes.insert(0, "Only part was fetched with --max-pages, so a difference is expected. Run the same command again to continue.")
    return lines, notes


def build_adapter(source, tenant, cfg, transport, start, until, retry):
    # The token the adapter adds is a placeholder. LiveHttpTransport replaces the real auth header with the Keychain value.
    if source == "google_ads":
        return GoogleAdsAdapter(tenant, [a["id"] for a in cfg["ads_accounts"]], transport, start, until,
                                Credentials(f"keychain:{tenant}", PLACEHOLDER), login_customer_id=cfg.get("login_customer_id"), retry=retry)
    if source == "ga4":
        return GA4Adapter(tenant, cfg["ga4_property_id"], transport, start, until, Credentials(f"keychain:{tenant}", PLACEHOLDER), retry=retry)
    return HubSpotAdapter(tenant, cfg["portal_id"], transport, Credentials(f"keychain:{tenant}", PLACEHOLDER), retry=retry)


def live_transport(tenant, cfg, store=None):
    from rie.auth.keychain import SecretStore
    from rie.connectors.live_http import GoogleAuth, HubSpotAuth, LiveHttpTransport
    store = store or SecretStore()
    return LiveHttpTransport(google=GoogleAuth(store, tenant, cfg.get("login_customer_id")), hubspot=HubSpotAuth(store, tenant))


def run(tenant, source, days=7, max_pages=None, transport=None, conn=None, until=None, out_dir=ROOT / "reports", retry=None):
    cfg = TENANTS[tenant]
    transport = transport or live_transport(tenant, cfg)
    retry = retry or RetryPolicy(max_attempts=5, base_delay=2, max_delay=60)
    start, end = _window(days, until)
    own = conn is None
    conn = conn or connect(autocommit=True)
    try:
        register_tenant(conn, tenant)
        res = run_sync(conn, tenant, build_adapter(source, tenant, cfg, transport, start, end, retry), start, end, max_units=max_pages)
        if res.status != "succeeded":
            lines, notes = [], [FAILURE_HELP.get(res.error_code, f"Fetch failed: {res.error_code} — check permissions, scopes and the account ID.")
                                + f" (ops.sync_runs run_id {res.run_id})"]
        elif source == "google_ads":
            lines, notes = reconcile_google_ads(conn, tenant, cfg, transport, start, end, retry)
        elif source == "ga4":
            lines, notes = reconcile_ga4(conn, tenant, cfg, transport, start, end, retry)
        else:
            lines, notes = reconcile_hubspot(conn, tenant, cfg, transport, retry, (res.cursor or {}).get("complete", False))
    finally:
        if own:
            conn.close()
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    path = out_dir / f"smoke_{tenant}_{source}_{ts}.md"
    ok = res.status == "succeeded" and all(a == b for _, a, b in lines)
    body = [f"# Smoke test — {tenant} / {source}", "",
            f"- Run: {ts} (UTC), range: {start} to {end}" + (" (HubSpot: full/incremental)" if source == "hubspot" else ""),
            f"- sync run: #{res.run_id} {res.status}{' / ' + res.error_code if res.error_code else ''}, "
            f"pages {res.pages}, rows read {res.rows_read}, inserted {res.rows_inserted}",
            f"- Result: {'✅ matches the source' if ok else '⚠️ differences / needs a check'}",
            "- Read-only calls only. This report contains aggregates only, with no personal data or secrets.", "",
            "| Item | Source API total | Loaded raw | Difference |", "|---|---|---|---|"]
    body += [f"| {k} | {a} | {b} | {b - a} |" for k, a, b in lines]
    body += ["", "## Notes", *[f"- {n}" for n in notes]]
    out_dir.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(body) + "\n", encoding="utf-8")
    return path, ok, res


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m rie.smoke")
    ap.add_argument("--tenant", required=True)
    ap.add_argument("--source", required=True, choices=SOURCES)
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--max-pages", type=int, default=20)
    a = ap.parse_args(argv)
    load_local_tenants()
    if a.tenant not in TENANTS or TENANTS[a.tenant].get("synthetic"):
        raise SystemExit("First create a real-account tenant with `python -m rie.auth.setup init-tenant --tenant <name>`.")
    if not 1 <= a.days <= 31:
        raise SystemExit("--days must be 1–31")
    path, ok, res = run(a.tenant, a.source, a.days, a.max_pages)
    print(f"{'OK' if ok else 'CHECK'}: {path.relative_to(ROOT)} (sync run #{res.run_id} {res.status})")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
