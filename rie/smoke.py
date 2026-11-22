"""실계정 smoke test — 읽기만 하고, 원본 대비 대조 리포트를 만든다. 사용자가 준비를 마친 뒤 직접 실행.

    RIE_ENABLE_LIVE_HTTP=1 .venv/bin/python -m rie.smoke --tenant live1 --source google_ads --days 7
    RIE_ENABLE_LIVE_HTTP=1 .venv/bin/python -m rie.smoke --tenant live1 --source ga4 --days 7
    RIE_ENABLE_LIVE_HTTP=1 .venv/bin/python -m rie.smoke --tenant live1 --source hubspot --max-pages 20

1. 커넥터로 작은 범위를 수집해 raw 에 적재 (rie_app + RLS, 이 tenant 행만)
2. 같은 범위를 원본 API 에서 '집계 쿼리'로 따로 받아(Ads: FROM customer, GA4: 차원 없는 합계, HubSpot: search total)
   raw 합계와 비교
3. reports/smoke_<tenant>_<source>_<UTC시각>.md 작성 (집계값만, 개인정보·비밀값 없음. git 제외)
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
    "google_ads_project_not_approved": ("Google Ads: OAuth 클라이언트를 만든 Cloud 프로젝트가 아직 Test 접근 수준이라 운영 계정을 읽을 수 없습니다 "
                                        "(CLOUD_PROJECT_NOT_APPROVED_FOR_PRODUCTION). Cloud Console → Google Ads API 개요 페이지에서 "
                                        "Explorer 접근을 신청하고 승인 후 다시 실행하세요. 무료 체험·정지된 결제 계정이면 거부될 수 있습니다."),
    "google_ads_permission_denied": "Google Ads: 이 Google 사용자에게 해당 광고 계정 접근 권한이 없습니다. 계정 ID 와 사용자 권한(읽기 전용)을 확인하세요.",
    "http_401": "인증 실패: `python -m rie.auth.setup status` 로 Keychain 저장 상태를 확인하고, 필요하면 인증을 다시 하세요.",
    "http_403": "권한 부족: scope(읽기 전용 4종/2종)와 계정 역할을 확인하세요.",
    "rate_limited": "요청 한도 초과(429)로 재시도 후 멈췄습니다. 잠시 뒤 같은 명령을 다시 실행하면 이어서 수집합니다.",
    "transport_disabled": "RIE_ENABLE_LIVE_HTTP=1 을 붙여 실행해야 실제 호출이 됩니다.",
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
    notes = ["계정 타임존 기준 날짜(segments.date). 캠페인 합계와 계정 합계는 같아야 정상.",
             "삭제/일시중지 캠페인이 캠페인 보고서에서 빠지면 차이가 날 수 있음 → 차이 행을 확인."]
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
    notes = ["GA4 는 차원 조합이 많으면 (other) 행·thresholding 때문에 합계가 다를 수 있음 (Data API 문서의 reporting data expectations).",
             f"thresholding 표시: {bool(data.get('metadata', {}).get('subjectToThresholding'))}"]
    return [("sessions", vals[0], int(got[0])), ("keyEvents:generate_lead", vals[1], int(got[1]))], notes


def reconcile_hubspot(conn, tenant, cfg, transport, retry, complete):
    stats, lines = RetryStats(), []
    for kind, table, idc in (("contacts", "raw.hubspot_contacts", "contact_id"), ("deals", "raw.hubspot_deals", "deal_id")):
        data = retry.send(transport, Request("POST", f"{HS_HOST}/crm/v3/objects/{kind}/search", body={"filterGroups": [], "limit": 1},
                                             headers=(("Authorization", f"Bearer {PLACEHOLDER}"),)), stats).json()
        got = _q(conn, tenant, f"""SELECT count(*) FROM (SELECT DISTINCT ON ({idc}) archived FROM {table} WHERE tenant_id=%s
                                    ORDER BY {idc}, updated_at DESC) s WHERE NOT archived""", (tenant,))
        lines.append((f"{kind} (live, not archived)", int(data.get("total", 0)), int(got[0])))
    notes = ["search total 은 지금 시점 값. 수집 중 새로 생긴 레코드만큼 차이가 날 수 있음."]
    if not complete:
        notes.insert(0, "--max-pages 로 일부만 수집함 → 차이는 예상된 것. 같은 명령을 다시 실행하면 이어서 수집.")
    return lines, notes


def build_adapter(source, tenant, cfg, transport, start, until, retry):
    # 어댑터가 붙이는 토큰은 자리표시자다. 실제 인증 헤더는 LiveHttpTransport 가 Keychain 값으로 덮어쓴다.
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
            lines, notes = [], [FAILURE_HELP.get(res.error_code, f"수집 실패: {res.error_code} — 권한·scope·계정 ID 를 확인.")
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
            f"- 실행: {ts} (UTC), 범위: {start} ~ {end}" + (" (HubSpot 은 전체/증분)" if source == "hubspot" else ""),
            f"- sync run: #{res.run_id} {res.status}{' / ' + res.error_code if res.error_code else ''}, "
            f"pages {res.pages}, rows read {res.rows_read}, inserted {res.rows_inserted}",
            f"- 결과: {'✅ 원본과 일치' if ok else '⚠️ 차이 있음 / 확인 필요'}",
            "- 읽기 전용 호출만 사용. 이 리포트에는 집계값만 있고 개인정보·비밀값은 없음.", "",
            "| 항목 | 원본 API 집계 | 적재된 raw | 차이 |", "|---|---|---|---|"]
    body += [f"| {k} | {a} | {b} | {b - a} |" for k, a, b in lines]
    body += ["", "## 참고", *[f"- {n}" for n in notes]]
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
        raise SystemExit("먼저 `python -m rie.auth.setup init-tenant --tenant <이름>` 으로 실계정 tenant 를 만드세요.")
    if not 1 <= a.days <= 31:
        raise SystemExit("--days 는 1~31")
    path, ok, res = run(a.tenant, a.source, a.days, a.max_pages)
    print(f"{'OK' if ok else 'CHECK'}: {path.relative_to(ROOT)} (sync run #{res.run_id} {res.status})")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
