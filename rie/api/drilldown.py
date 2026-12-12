"""KPI → the mart/staging rows behind its value → raw source keys.

The drilldown returns the rows and recomputes the value from those same rows in Python (`recomputed`).
Tests check recomputed == mart.kpi_results.value for all 80 KPIs.
"""
from decimal import ROUND_HALF_UP, Decimal

Q2, Q4 = Decimal("0.01"), Decimal("0.0001")

ADS_SQL = """
SELECT s.ads_account_id, s.campaign_id, s.date_local::text AS date_local, s.account_timezone, s.account_currency,
       s.cost::text AS cost, s.fx_rate::text AS fx_rate, s.spend_base::text AS spend_base, s.clicks, s.impressions,
       s.conversions_platform::text AS conversions_platform,
       'raw.ads_campaign_daily' AS raw_table, s.campaign_id || ':' || s.date_local AS raw_id,
       st.fetched_at AS raw_snapshot
FROM mart.spend_daily s
JOIN staging.ads_spend_daily st ON st.tenant_id = s.tenant_id AND st.campaign_id = s.campaign_id AND st.date_local = s.date_local
WHERE s.date_local BETWEEN %(ps)s AND %(pe)s
ORDER BY s.date_local, s.campaign_id"""

GA4_SQL = """
SELECT g.date_local::text AS date_local, g.session_source, g.session_medium, g.session_campaign, g.sessions,
       g.key_events_generate_lead, g.subject_to_thresholding,
       staging.classify_channel(g.session_medium, g.session_source) AS channel,
       'raw.ga4_reports' AS raw_table, g.date_local || ':' || g.dims_key AS raw_id, g.requested_at AS raw_snapshot
FROM staging.ga4_daily g
WHERE g.date_local BETWEEN %(ps)s AND %(pe)s {extra}
ORDER BY g.date_local, g.dims_key"""

PERSON_SQL = """
SELECT lf.person_id, lf.lead_created_date_local::text AS lead_created_date_local, lf.mql_date_local::text AS mql_date_local,
       lf.sql_date_local::text AS sql_date_local, lf.status, lf.confidence_level, lf.channel, lf.campaign_id, lf.reason,
       'raw.hubspot_contacts' AS raw_table,
       (SELECT string_agg(c.contact_id::text, ',' ORDER BY c.contact_id) FROM staging.contacts c
         WHERE c.tenant_id = lf.tenant_id AND c.person_id = lf.person_id) AS raw_id
FROM mart.lead_funnel lf
WHERE lf.{col} BETWEEN %(ps)s AND %(pe)s
ORDER BY lf.{col}, lf.person_id"""

DEAL_SQL = """
SELECT d.deal_id, d.pipeline, d.stage, d.is_won, d.is_lost, d.created_date_local::text AS created_date_local,
       d.closed_date_local::text AS closed_date_local, d.amount::text AS amount, d.currency,
       d.amount_base_at_create::text AS amount_base_at_create, d.amount_base_at_close::text AS amount_base_at_close,
       d.associated_person_count, d.status, d.confidence_level, d.channel, d.campaign_id, d.reason,
       'raw.hubspot_deals' AS raw_table, d.deal_id::text AS raw_id
FROM mart.deal_revenue d
WHERE d.is_new_business AND d.{col} BETWEEN %(ps)s AND %(pe)s
ORDER BY d.{col}, d.deal_id"""

KPI_SOURCES = {
    "spend": "ads", "clicks": "ads", "impressions": "ads", "ads_platform_conversions": "ads",
    "ga4_sessions_paid_search": "ga4_paid", "ga4_generate_lead_events": "ga4",
    "leads": "lead_created_date_local", "mqls": "mql_date_local", "sqls": "sql_date_local",
    "opportunities": "created", "pipeline_created": "created", "paid_search_sourced_pipeline": "created",
    "won_deals": "closed", "closed_won_revenue": "closed", "win_rate": "closed",
}
RATIOS = {  # name: (numerator kpi or special, denominator kpi)
    "cpl": ("spend", "leads"), "cost_per_mql": ("spend", "mqls"), "cost_per_sql": ("spend", "sqls"),
    "roas_attributed": ("paid_won_revenue", "spend"), "paid_media_cac_proxy": ("spend", "paid_won_deals"),
}
KPI_NAMES = list(KPI_SOURCES) + list(RATIOS)


def _d(x):
    return None if x is None else Decimal(x)


def _paid(r):
    return r["channel"] == "paid_search" and r["campaign_id"] is not None


def _sum_or_null(rows, field):
    """Mart rule: no rows → 0; rows whose values are all NULL → NULL."""
    if not rows:
        return Decimal(0)
    vals = [_d(r[field]) for r in rows if r[field] is not None]
    return sum(vals, Decimal(0)) if vals else None


def fetch_rows(cur, source, ps, pe):
    p = {"ps": ps, "pe": pe}
    if source == "ads":
        sql = ADS_SQL
    elif source in ("ga4", "ga4_paid"):
        sql = GA4_SQL.format(extra="AND staging.classify_channel(g.session_medium, g.session_source) = 'paid_search'"
                             if source == "ga4_paid" else "")
    elif source in ("lead_created_date_local", "mql_date_local", "sql_date_local"):
        sql = PERSON_SQL.format(col=source)
    elif source == "created":
        sql = DEAL_SQL.format(col="created_date_local")
    elif source == "closed":
        sql = DEAL_SQL.format(col="closed_date_local")
    else:
        raise KeyError(source)
    cur.execute(sql, p)
    cols = [c.name for c in cur.description]
    rows = [dict(zip(cols, r)) for r in cur.fetchall()]
    for r in rows:
        if "raw_snapshot" in r and r["raw_snapshot"] is not None:
            r["raw_snapshot"] = r["raw_snapshot"].isoformat()
    return sql.strip(), rows


def recompute(name, rows, other=None):
    """Recompute the value from the rows with the same rule (in Python, independent of the mart)."""
    if name == "spend":
        ok = [r for r in rows if r["spend_base"] is not None]
        return sum((_d(r["spend_base"]) for r in ok), Decimal(0)).quantize(Q2) if ok else None
    if name in ("clicks", "impressions"):
        return Decimal(sum(r[name] for r in rows))
    if name == "ads_platform_conversions":
        return sum((_d(r["conversions_platform"]) for r in rows), Decimal(0))
    if name == "ga4_sessions_paid_search":
        return Decimal(sum(r["sessions"] for r in rows))
    if name == "ga4_generate_lead_events":
        return Decimal(sum(r["key_events_generate_lead"] for r in rows))
    if name in ("leads", "mqls", "sqls", "opportunities"):
        return Decimal(len(rows))
    if name == "pipeline_created":
        return _sum_or_null(rows, "amount_base_at_create")
    if name == "paid_search_sourced_pipeline":
        if not rows:
            return Decimal(0)
        if all(r["amount_base_at_create"] is None for r in rows):
            return None
        return sum((_d(r["amount_base_at_create"]) for r in rows if _paid(r) and r["amount_base_at_create"] is not None), Decimal(0))
    won = [r for r in rows if r.get("is_won")]
    if name == "won_deals":
        return Decimal(len(won))
    if name == "closed_won_revenue":
        return _sum_or_null(won, "amount_base_at_close")
    if name == "win_rate":
        lost = [r for r in rows if r.get("is_lost")]
        return None if not (won or lost) else (Decimal(len(won)) / (len(won) + len(lost))).quantize(Q4, ROUND_HALF_UP)
    if name == "paid_won_revenue":
        if not won:
            return Decimal(0)
        if all(r["amount_base_at_close"] is None for r in won):
            return None
        return sum((_d(r["amount_base_at_close"]) for r in won if _paid(r) and r["amount_base_at_close"] is not None), Decimal(0))
    if name == "paid_won_deals":
        return Decimal(sum(1 for r in won if _paid(r)))
    raise KeyError(name)


def ratio(num, den):
    if num is None or den is None or den == 0:
        return None
    return (Decimal(num) / Decimal(den)).quantize(Q4, ROUND_HALF_UP)


def drill(cur, name, ps, pe, limit):
    if name in RATIOS:
        n_name, d_name = RATIOS[name]
        parts = {}
        for role, part in (("numerator", n_name), ("denominator", d_name)):
            base = {"paid_won_revenue": "closed", "paid_won_deals": "closed"}.get(part) or KPI_SOURCES[part]
            sql, rows = fetch_rows(cur, base, ps, pe)
            parts[role] = {"component": part, "drilldown_kpi": part if part in KPI_SOURCES else "won_deals",
                           "value": recompute(part, rows), "row_count": len(rows)}
        return {"recomputed": ratio(parts["numerator"]["value"], parts["denominator"]["value"]),
                "components": parts, "rows": [], "row_count": 0, "sql": None}
    sql, rows = fetch_rows(cur, KPI_SOURCES[name], ps, pe)
    return {"recomputed": recompute(name, rows), "components": None, "rows": rows[:limit], "row_count": len(rows),
            "truncated": len(rows) > limit, "sql": sql}
