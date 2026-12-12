"""Revenue Intelligence metrics API.

    RIE_ENV=dev .venv/bin/uvicorn rie.api.app:app --port 8800

- Auth: Authorization: Bearer <token> → principal(tenant, role). The tenant comes only from the token.
- Every DB access uses rie_app (RLS), a per-request transaction and set_config('rie.tenant_id').
- Every response: {"data": ..., "metadata": {date_basis, timezone, currency, source_systems, model, join_coverage,
  last_refreshed_at, warnings, ...}}. A NULL value is null (not 0). Amounts and ratios are strings to keep precision.
- Logs go through the redact filter (no raw tokens, emails or click IDs).
"""
from __future__ import annotations

import csv
import hashlib
import io
import logging
import re
import time
from datetime import date, datetime, timezone
from decimal import Decimal
from urllib.parse import unquote_plus

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse, PlainTextResponse

from rie.api import redact
from rie.api.auth import Principal, resolve
from rie.api.drilldown import KPI_NAMES, drill
from rie.db import connect, set_tenant
from rie.tenants import TENANTS

log = logging.getLogger("rie.api")
redact.install()

app = FastAPI(title="Revenue Intelligence Engine API", version="0.3.0", docs_url="/api/docs", openapi_url="/api/openapi.json")

PERIOD_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
SYNTHETIC_WARNING = "synthetic_fixture_data_not_real_performance"


# ------------------------------------------------------------------ plumbing
@app.middleware("http")
async def access_log(request: Request, call_next):
    t0 = time.perf_counter()
    resp = await call_next(request)
    # Log only the path and query (no headers or body). The redact filter scrubs again.
    log.info("%s %s?%s -> %s %.0fms", request.method, request.url.path, redact.redact(unquote_plus(request.url.query)),
             resp.status_code, (time.perf_counter() - t0) * 1000)
    resp.headers["Cache-Control"] = "no-store"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    return resp


def principal(request: Request) -> Principal:
    h = request.headers.get("authorization", "")
    token = h[7:].strip() if h.lower().startswith("bearer ") else None
    p = resolve(token)
    if p is None:
        raise HTTPException(401, "missing or invalid bearer token", headers={"WWW-Authenticate": "Bearer"})
    return p


def require(role: str):
    def dep(p: Principal = Depends(principal)):
        if not p.can(role):
            raise HTTPException(403, f"role '{p.role}' cannot access this resource (needs {role})")
        return p
    return dep


def db_for(role: str):
    def dep(p: Principal = Depends(require(role))):
        conn = connect()
        try:
            with conn.transaction():
                set_tenant(conn, p.tenant)
                with conn.cursor() as cur:
                    yield cur, p
        finally:
            conn.close()
    return dep


def jsonable(x):
    if isinstance(x, Decimal):
        return format(x.normalize(), "f") if x == x.to_integral_value() else format(x.normalize(), "f")
    if isinstance(x, (datetime, date)):
        return x.isoformat()
    if isinstance(x, dict):
        return {k: jsonable(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [jsonable(v) for v in x]
    return x


def rows(cur, sql, params=None):
    cur.execute(sql, params or {})
    cols = [c.name for c in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def audit(cur, p: Principal, action, ref):
    cur.execute("INSERT INTO ops.audit_events (actor_id, tenant_id, action, object_ref) VALUES (%s,%s,%s,%s)",
                (p.user, p.tenant, action, ref))


def metadata(cur, p: Principal, *, date_basis, source_systems, model=None, join_coverage=None, warnings=(), **extra):
    t = rows(cur, "SELECT base_currency, reporting_timezone FROM ops.tenants WHERE id = %(t)s", {"t": p.tenant})
    if not t:
        raise HTTPException(404, "tenant has no data")
    refreshed = rows(cur, "SELECT max(computed_at) AS r FROM mart.kpi_results")[0]["r"]
    synced = rows(cur, "SELECT max(finished_at) AS s FROM ops.sync_runs WHERE status = 'succeeded'")[0]["s"]
    w = list(warnings)
    if TENANTS.get(p.tenant, {}).get("synthetic", False):
        w.insert(0, SYNTHETIC_WARNING)
    return {"tenant_id": p.tenant, "date_basis": date_basis, "timezone": t[0]["reporting_timezone"],
            "currency": t[0]["base_currency"], "source_systems": list(source_systems), "model": model,
            "join_coverage": join_coverage, "last_refreshed_at": refreshed, "last_synced_at": synced,
            "warnings": sorted(set(w), key=w.index), **extra}


def envelope(data, meta, status=200):
    return JSONResponse(jsonable({"data": data, "metadata": meta}), status_code=status)


def periods(cur):
    return rows(cur, "SELECT period_label, period_start, period_end, is_partial FROM mart.reporting_periods ORDER BY period_start")


def pick_period(cur, period: str | None):
    ps = periods(cur)
    if not ps:
        raise HTTPException(404, "no reporting periods")
    if period is None:
        full = [x for x in ps if not x["is_partial"]] or ps
        return full[-1]
    if not PERIOD_RE.match(period):
        raise HTTPException(422, "period must be YYYY-MM")
    for x in ps:
        if x["period_label"] == period:
            return x
    raise HTTPException(404, f"period {period} not available")


KPI_SQL = """SELECT period_label, period_start, period_end, kpi_order, kpi_name, value, unit, currency, date_basis,
                    source_systems, model, completeness, join_coverage, numerator, denominator, warnings, sql_ref, computed_at
             FROM mart.kpi_results WHERE period_label = %(p)s ORDER BY kpi_order"""


# ------------------------------------------------------------------ endpoints
@app.get("/api/v1/health/connections")
def health_connections(ctx=Depends(db_for("viewer"))):
    cur, p = ctx
    data = rows(cur, """
        SELECT c.provider, c.external_account_id, c.scope, c.status, c.secret_ref IS NOT NULL AS has_secret_ref,
               s.status AS last_sync_status, s.finished_at AS last_sync_finished_at, s.error_code AS last_error_code,
               s.http_429 AS last_http_429
        FROM ops.connections c
        LEFT JOIN LATERAL (SELECT * FROM ops.sync_runs r
                           WHERE r.tenant_id = c.tenant_id
                             AND (split_part(r.source, ':', 1) = c.provider OR split_part(r.source, ':', 2) = c.provider)
                           ORDER BY r.run_id DESC LIMIT 1) s ON true
        ORDER BY c.provider, c.external_account_id""")
    return envelope(data, metadata(cur, p, date_basis="n/a", source_systems=["google_ads", "ga4", "hubspot"]))


@app.post("/api/v1/sync-runs", status_code=202)
def post_sync_run(ctx=Depends(db_for("admin"))):
    """Admins only. MVP: recomputes raw → mart only, not a real API re-fetch (no external calls)."""
    cur, p = ctx
    from rie.transform import STEPS
    from rie.config import SQL_DIR
    from rie.tenants import DATA_END, DATA_START
    run_id = f"api-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')}"
    cur.execute("SELECT set_config('rie.run_id', %s, true), set_config('rie.data_start', %s, true), "
                "set_config('rie.data_end', %s, true)", (run_id, DATA_START.isoformat(), DATA_END.isoformat()))
    for step in STEPS:
        cur.execute((SQL_DIR / step).read_text(encoding="utf-8"))
    audit(cur, p, "rebuild", run_id)
    return envelope({"run_id": run_id, "kind": "rebuild_from_raw", "external_calls": 0},
                    metadata(cur, p, date_basis="n/a", source_systems=["google_ads", "ga4", "hubspot"]), status=202)


@app.get("/api/v1/periods")
def get_periods(ctx=Depends(db_for("viewer"))):
    cur, p = ctx
    return envelope(periods(cur), metadata(cur, p, date_basis="reporting_timezone_calendar_month", source_systems=["google_ads", "ga4", "hubspot"]))


@app.get("/api/v1/metrics/overview")
def overview(period: str | None = None, date_basis: str | None = Query(None, pattern=r"^[a-z_:|]+$"),
             ctx=Depends(db_for("viewer"))):
    cur, p = ctx
    per = pick_period(cur, period)
    kpis = rows(cur, KPI_SQL, {"p": per["period_label"]})
    if date_basis:
        kpis = [k for k in kpis if date_basis in k["date_basis"]]
    srcs = sorted({s for k in kpis for s in k["source_systems"]})
    cov = next((k["join_coverage"] for k in kpis if k["kpi_name"] == "paid_search_sourced_pipeline"), None)
    warns = sorted({w for k in kpis for w in k["warnings"]})
    return envelope({"period": per, "kpis": kpis},
                    metadata(cur, p, date_basis=date_basis or "per_kpi (see data.kpis[].date_basis)", source_systems=srcs,
                             model="deterministic_v1", join_coverage=cov, warnings=warns))


@app.get("/api/v1/kpis/{kpi}/drilldown")
def kpi_drilldown(kpi: str, period: str | None = None, limit: int = Query(200, ge=1, le=5000),
                  ctx=Depends(db_for("analyst"))):
    cur, p = ctx
    if kpi not in KPI_NAMES:
        raise HTTPException(404, "unknown kpi")
    per = pick_period(cur, period)
    k = rows(cur, KPI_SQL.replace("ORDER BY kpi_order", "AND kpi_name = %(k)s"), {"p": per["period_label"], "k": kpi})[0]
    d = drill(cur, kpi, per["period_start"], per["period_end"], limit)
    audit(cur, p, "drilldown", f"{kpi}@{per['period_label']}")
    return envelope({"kpi": k, "period": per, **d, "matches_kpi_value": (d["recomputed"] == k["value"]) or
                     (d["recomputed"] is not None and k["value"] is not None and abs(d["recomputed"] - k["value"]) <= Decimal("0.0001"))},
                    metadata(cur, p, date_basis=k["date_basis"], source_systems=k["source_systems"], model=k["model"],
                             join_coverage=k["join_coverage"], warnings=k["warnings"], sql_ref=k["sql_ref"]))


def _mask_props(props: dict) -> dict:
    out = {}
    for key, v in props.items():
        if v is None:
            out[key] = None
        elif key == "email":
            out[key] = "sha256:" + hashlib.sha256(str(v).strip().lower().encode()).hexdigest()[:12]
        elif key in ("hs_google_click_id", "gclid", "gbraid", "wbraid"):
            out[key] = "present:sha256:" + hashlib.sha256(str(v).strip().encode()).hexdigest()[:12]
        elif key in ("phone", "mobilephone", "firstname", "lastname", "address"):
            continue
        else:
            out[key] = v
    return out


RAW_TABLES = {"hubspot_contacts", "hubspot_deals", "ads_campaign_daily", "ga4_reports"}


@app.get("/api/v1/raw-records")
def raw_records(table: str, id: str = Query(..., max_length=200), ctx=Depends(db_for("analyst"))):
    """Drilldown raw_table/raw_id → the source snapshot (PII masked). Analyst or above; written to the audit log."""
    cur, p = ctx
    if table not in RAW_TABLES:
        raise HTTPException(404, "unknown raw table")
    if table == "hubspot_contacts":
        ids = [int(x) for x in id.split(",") if x.strip().isdigit()][:50]
        data = rows(cur, "SELECT contact_id, portal_id, props_json, created_at, updated_at, archived, fetched_at "
                         "FROM raw.hubspot_contacts WHERE contact_id = ANY(%(i)s) ORDER BY contact_id, updated_at", {"i": ids})
        for r in data:
            r["props_json"] = _mask_props(r["props_json"])
    elif table == "hubspot_deals":
        if not id.isdigit():
            raise HTTPException(422, "deal id must be numeric")
        data = rows(cur, "SELECT deal_id, portal_id, props_json, amount, currency, pipeline, stage, created_at, closed_at, "
                         "updated_at, archived, fetched_at FROM raw.hubspot_deals WHERE deal_id = %(i)s ORDER BY updated_at", {"i": int(id)})
        assoc = rows(cur, "SELECT contact_id, association_type_id, association_label FROM raw.hubspot_associations "
                          "WHERE deal_id = %(i)s ORDER BY contact_id", {"i": int(id)})
        data = {"snapshots": data, "associations": assoc}
    elif table == "ads_campaign_daily":
        m = re.fullmatch(r"(\w+):(\d{4}-\d{2}-\d{2})", id)
        if not m:
            raise HTTPException(422, "id must be campaign_id:YYYY-MM-DD")
        data = rows(cur, "SELECT * FROM raw.ads_campaign_daily WHERE campaign_id = %(c)s AND date_local = %(d)s ORDER BY fetched_at",
                    {"c": m.group(1), "d": m.group(2)})
    else:
        m = re.fullmatch(r"(\d{4}-\d{2}-\d{2}):([0-9a-f]{32})", id)
        if not m:
            raise HTTPException(422, "id must be YYYY-MM-DD:dims_key")
        data = rows(cur, "SELECT property_id, date_local, dimension_json, metric_json, report_metadata, requested_at "
                         "FROM raw.ga4_reports WHERE date_local = %(d)s AND dims_key = %(k)s ORDER BY requested_at",
                    {"d": m.group(1), "k": m.group(2)})
    if not data or (isinstance(data, dict) and not data["snapshots"]):
        raise HTTPException(404, "no such raw record for this tenant")
    audit(cur, p, "raw_record_view", f"{table}:{id[:60]}")
    return envelope(data, metadata(cur, p, date_basis="source_native", source_systems=[table.split("_")[0].replace("ads", "google_ads")],
                                   warnings=["pii_masked"]))


@app.get("/api/v1/funnel")
def funnel(cohort: str | None = None, group_by: str = Query("channel", pattern="^(channel|campaign|confidence)$"),
           ctx=Depends(db_for("viewer"))):
    cur, p = ctx
    if cohort is not None and not PERIOD_RE.match(cohort):
        raise HTTPException(422, "cohort must be YYYY-MM")
    col = {"channel": "channel", "campaign": "campaign_id", "confidence": "confidence_level"}[group_by]
    data = rows(cur, f"""
        SELECT cohort_month, {col} AS group_key, sum(leads) AS leads, sum(mqls) AS mqls, sum(sqls) AS sqls,
               sum(opportunities) AS opportunities, sum(won_deals) AS won_deals, sum(won_revenue_base) AS won_revenue_base
        FROM mart.funnel_cohorts WHERE (%(c)s::text IS NULL OR cohort_month = %(c)s)
        GROUP BY 1, 2 ORDER BY 1, 3 DESC, 2""", {"c": cohort})
    return envelope(data, metadata(cur, p, date_basis="lead_created (cohort); stages = ever reached by data cutoff",
                                   source_systems=["hubspot", "google_ads"], model="deterministic_v1",
                                   warnings=["deal_counted_in_every_associated_person_cohort"]))


@app.get("/api/v1/attribution")
def attribution(model: str = "deterministic_v1", ctx=Depends(db_for("viewer"))):
    cur, p = ctx
    if model != "deterministic_v1":
        raise HTTPException(400, "only model=deterministic_v1 exists in the MVP (multi-touch comparison is P1)")
    data = rows(cur, """
        SELECT confidence_level, status, coalesce(channel, '(none)') AS channel, coalesce(campaign_id, '(none)') AS campaign_id,
               count(*) AS deals, count(*) FILTER (WHERE is_won) AS won_deals,
               sum(amount_base_at_close) FILTER (WHERE is_won) AS won_revenue_base
        FROM mart.deal_revenue WHERE is_new_business GROUP BY 1, 2, 3, 4 ORDER BY 5 DESC, 1, 3, 4""")
    cov = rows(cur, "SELECT rate FROM mart.match_coverage WHERE entity_type='deal' AND metric='level_direct'")
    return envelope(data, metadata(cur, p, date_basis="all_time_new_business_deals", source_systems=["hubspot", "google_ads"],
                                   model=model, join_coverage=cov[0]["rate"] if cov else None, warnings=["attribution_not_causal"]))


@app.get("/api/v1/match-coverage")
def match_coverage(ctx=Depends(db_for("viewer"))):
    cur, p = ctx
    cov = rows(cur, "SELECT entity_type, metric, numerator, denominator, rate FROM mart.match_coverage ORDER BY 1, 2")
    pool = rows(cur, "SELECT split_part(entity_ref, ':', 1) AS entity_type, reason, count(*) AS n FROM mart.unmatched_pool "
                     "GROUP BY 1, 2 ORDER BY 3 DESC, 1, 2")
    return envelope({"coverage": cov, "unmatched_by_reason": pool},
                    metadata(cur, p, date_basis="all_time", source_systems=["hubspot", "google_ads"], model="deterministic_v1"))


@app.get("/api/v1/identity-matches")
def identity_matches(status: str = Query("unknown", pattern="^(unknown|conflicted|attributed)$"),
                     entity: str = Query("person", pattern="^(contact|person|deal)$"),
                     limit: int = Query(100, ge=1, le=500), ctx=Depends(db_for("analyst"))):
    cur, p = ctx
    data = rows(cur, """
        SELECT a.entity_type, a.entity_id, a.status, a.confidence_level, a.channel, a.campaign_id, a.reason, a.model,
               coalesce((SELECT jsonb_agg(jsonb_build_object('method', m.method, 'target', m.target_ref, 'evidence', m.evidence_ref,
                                                             'confidence', m.confidence) ORDER BY m.method, m.target_ref)
                         FROM staging.identity_matches m
                         WHERE m.tenant_id = a.tenant_id AND (
                               m.source_ref = a.entity_type || ':' || a.entity_id
                            OR (a.entity_type = 'person' AND m.source_ref IN (
                                  SELECT 'contact:' || c.contact_id FROM staging.contacts c
                                  WHERE c.tenant_id = a.tenant_id AND c.person_id = a.entity_id)))), '[]'::jsonb) AS evidence
        FROM staging.attribution a WHERE a.entity_type = %(e)s AND a.status = %(s)s
        ORDER BY a.entity_id LIMIT %(l)s""", {"e": entity, "s": status, "l": limit})
    total = rows(cur, "SELECT count(*) AS n FROM staging.attribution WHERE entity_type = %(e)s AND status = %(s)s",
                 {"e": entity, "s": status})[0]["n"]
    return envelope({"total": total, "items": data},
                    metadata(cur, p, date_basis="all_time", source_systems=["hubspot", "google_ads"], model="deterministic_v1"))


@app.get("/api/v1/pipeline-quality")
def pipeline_quality(ctx=Depends(db_for("viewer"))):
    cur, p = ctx
    data = rows(cur, """
        WITH c AS (
            SELECT campaign_id, sum(leads) AS leads, sum(sqls) AS sqls, sum(opportunities) AS opportunities
            FROM mart.funnel_cohorts GROUP BY 1),
        d AS (
            SELECT coalesce(campaign_id, '(none)') AS campaign_id, count(*) FILTER (WHERE is_won) AS won,
                   count(*) FILTER (WHERE is_lost) AS lost, count(*) AS deals
            FROM mart.deal_revenue WHERE is_new_business GROUP BY 1)
        SELECT c.campaign_id, ac.campaign_name, c.leads, c.sqls, c.opportunities,
               round(c.sqls::numeric / nullif(c.leads, 0), 4) AS sql_rate,
               coalesce(d.deals, 0) AS attributed_deals, coalesce(d.won, 0) AS won, coalesce(d.lost, 0) AS lost,
               round(d.won::numeric / nullif(d.won + d.lost, 0), 4) AS win_rate
        FROM c LEFT JOIN d USING (campaign_id)
        LEFT JOIN staging.ads_campaigns ac ON ac.campaign_id = c.campaign_id
        ORDER BY c.campaign_id = '(none)', c.campaign_id""")
    return envelope(data, metadata(cur, p, date_basis="lead_created cohorts (rates) / deal attribution (win rate), all periods",
                                   source_systems=["hubspot", "google_ads"], model="deterministic_v1",
                                   warnings=["win_rate_uses_deal_level_attribution", "(none)=aggregate_only/unknown/conflicted or non-ads channel"]))


@app.get("/api/v1/data-quality")
def data_quality(ctx=Depends(db_for("viewer"))):
    cur, p = ctx
    checks = rows(cur, """
        SELECT DISTINCT ON (check_name) run_id, check_type, check_name, failure_count, severity, sample_refs, created_at
        FROM ops.data_quality_checks ORDER BY check_name, check_id DESC""")
    syncs = rows(cur, """
        SELECT DISTINCT ON (source) source, status, rows_read, rows_inserted, pages, http_retries, http_429, error_code,
               started_at, finished_at
        FROM ops.sync_runs ORDER BY source, run_id DESC""")
    nulls = rows(cur, """
        SELECT 'deal_amount_null' AS metric, count(*) FILTER (WHERE amount IS NULL) AS n, count(*) AS total FROM mart.deal_revenue
        UNION ALL SELECT 'won_amount_base_null', count(*) FILTER (WHERE is_won AND amount_base_at_close IS NULL),
                         count(*) FILTER (WHERE is_won) FROM mart.deal_revenue
        UNION ALL SELECT 'person_unattributed', count(*) FILTER (WHERE status <> 'attributed'), count(*) FROM mart.lead_funnel
        UNION ALL SELECT 'spend_base_null', count(*) FILTER (WHERE spend_base IS NULL), count(*) FROM mart.spend_daily""")
    dups = rows(cur, """
        SELECT 'staging.contacts' AS t, count(*) - count(DISTINCT contact_id) AS duplicates FROM staging.contacts
        UNION ALL SELECT 'staging.deals', count(*) - count(DISTINCT deal_id) FROM staging.deals
        UNION ALL SELECT 'mart.spend_daily', count(*) - count(DISTINCT (campaign_id, date_local)) FROM mart.spend_daily
        UNION ALL SELECT 'mart.kpi_results', count(*) - count(DISTINCT (period_label, kpi_name)) FROM mart.kpi_results""")
    recon = rows(cur, """
        SELECT 'google_ads_cost_account_ccy' AS check,
               (SELECT sum(cost_micros)::numeric / 1000000 FROM (SELECT DISTINCT ON (campaign_id, date_local) cost_micros
                  FROM raw.ads_campaign_daily ORDER BY campaign_id, date_local, fetched_at DESC) s) AS raw_value,
               (SELECT sum(cost) FROM mart.spend_daily) AS mart_value
        UNION ALL
        SELECT 'hubspot_live_deals', (SELECT count(*) FROM (SELECT DISTINCT ON (deal_id) archived FROM raw.hubspot_deals
                                        ORDER BY deal_id, updated_at DESC) s WHERE NOT archived),
               (SELECT count(*) FROM mart.deal_revenue)
        UNION ALL
        SELECT 'ga4_sessions', (SELECT sum((metric_json->>'sessions')::int) FROM (SELECT DISTINCT ON (date_local, dims_key) metric_json
                                  FROM raw.ga4_reports ORDER BY date_local, dims_key, requested_at DESC) s),
               (SELECT sum(sessions) FROM staging.ga4_daily)""")
    for r in recon:
        r["matches"] = r["raw_value"] == r["mart_value"]
    fresh = rows(cur, """
        SELECT 'google_ads' AS source, max(fetched_at) AS last_data_fetched_at FROM raw.ads_campaign_daily
        UNION ALL SELECT 'ga4', max(requested_at) FROM raw.ga4_reports
        UNION ALL SELECT 'hubspot', max(fetched_at) FROM raw.hubspot_contacts""")
    return envelope({"checks": checks, "sync_runs": syncs, "null_rates": nulls, "duplicates": dups,
                     "reconciliation": recon, "freshness": fresh},
                    metadata(cur, p, date_basis="n/a", source_systems=["google_ads", "ga4", "hubspot"],
                             freshness_sla_hours=48))


def _csv_cell(v):
    s = "" if v is None else str(jsonable(v) if not isinstance(v, list) else ";".join(map(str, v)))
    return "'" + s if s[:1] in ("=", "+", "-", "@", "\t", "\r") else s  # prevent CSV/formula injection


@app.get("/api/v1/reports/export")
def export(format: str = Query("csv", pattern="^(csv|md)$"), period: str | None = None, ctx=Depends(db_for("analyst"))):
    cur, p = ctx
    per = pick_period(cur, period)
    kpis = rows(cur, KPI_SQL, {"p": per["period_label"]})
    meta = metadata(cur, p, date_basis="per_kpi", source_systems=["google_ads", "ga4", "hubspot"], model="deterministic_v1")
    audit(cur, p, f"export_{format}", per["period_label"])
    cols = ["kpi_order", "kpi_name", "value", "unit", "currency", "date_basis", "source_systems", "model",
            "completeness", "join_coverage", "warnings", "sql_ref"]
    fname = f"rie_{p.tenant}_{per['period_label']}_kpis.{format}"
    if format == "csv":
        buf = io.StringIO()
        w = csv.writer(buf, lineterminator="\n")
        w.writerow(["# tenant", p.tenant, "period", per["period_label"], "timezone", meta["timezone"],
                    "last_refreshed_at", jsonable(meta["last_refreshed_at"]), "warnings", ";".join(meta["warnings"])])
        w.writerow(cols)
        for k in kpis:
            w.writerow([_csv_cell(k[c]) for c in cols])
        return PlainTextResponse(buf.getvalue(), media_type="text/csv; charset=utf-8",
                                 headers={"Content-Disposition": f'attachment; filename="{fname}"'})
    esc = lambda v: _csv_cell(v).replace("|", "\\|")
    lines = [f"# KPI report — {p.tenant} — {per['period_label']}", "",
             f"- period: {per['period_start']} ~ {per['period_end']}{' (partial)' if per['is_partial'] else ''}",
             f"- timezone: {meta['timezone']} / currency: {meta['currency']} / model: deterministic_v1",
             f"- last refreshed: {jsonable(meta['last_refreshed_at'])}",
             f"- warnings: {', '.join(meta['warnings']) or '-'}",
             "- NULL = not computable (different from 0). Attribution is not causal.", "",
             "| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    lines += ["| " + " | ".join(esc(k[c]) for c in cols) + " |" for k in kpis]
    return PlainTextResponse("\n".join(lines) + "\n", media_type="text/markdown; charset=utf-8",
                             headers={"Content-Disposition": f'attachment; filename="{fname}"'})


@app.exception_handler(Exception)
async def unhandled(request: Request, exc: Exception):
    log.error("unhandled %s on %s", type(exc).__name__, request.url.path)  # never expose the message or stack in the response
    return JSONResponse({"detail": "internal error"}, status_code=500)
