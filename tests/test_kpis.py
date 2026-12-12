"""REV-007/008: the 20 KPIs — SQL results checked against independently computed expectations, with metadata on every row."""
from decimal import Decimal

import pytest

KPIS = ["spend", "clicks", "impressions", "ads_platform_conversions", "ga4_sessions_paid_search", "ga4_generate_lead_events",
        "leads", "mqls", "sqls", "opportunities", "pipeline_created", "won_deals", "closed_won_revenue", "win_rate", "cpl",
        "cost_per_mql", "cost_per_sql", "paid_search_sourced_pipeline", "roas_attributed", "paid_media_cac_proxy"]
PERIODS = ["2026-08", "2026-09", "2026-10", "2026-11"]


def _rows(conn, tenant):
    return {(r[0], r[1]): r[2:] for r in conn.execute(
        "SELECT period_label, kpi_name, value, completeness, join_coverage, unit, currency, date_basis, source_systems, model, warnings "
        "FROM mart.kpi_results WHERE tenant_id=%s", (tenant,))}


def test_twenty_kpis_per_period(conn):
    rows = _rows(conn, "tenant1")
    assert sorted({k[0] for k in rows}) == PERIODS
    for p in PERIODS:
        assert sorted(k[1] for k in rows if k[0] == p) == sorted(KPIS)


def _same(a, b):
    if a is None or b is None:
        return a is None and b is None
    return abs(Decimal(a) - Decimal(b)) <= Decimal("0.0001")


@pytest.mark.parametrize("tenant", ["tenant1", "tenant2"])
@pytest.mark.parametrize("period", PERIODS)
def test_kpis_match_expected(conn, expected, tenant, period):
    rows = _rows(conn, tenant)
    bad = []
    for name in KPIS:
        v, comp, cov = rows[(period, name)][:3]
        e = expected[tenant]["kpis"][(period, name)]
        for field, got, want in (("value", v, e["value"]), ("completeness", comp, e["completeness"]), ("join_coverage", cov, e["join_coverage"])):
            if not _same(got, want):
                bad.append((name, field, str(got), want))
    assert not bad, bad


def test_every_metric_carries_metadata(conn):
    for (period, name), (v, comp, cov, unit, ccy, basis, srcs, model, warns) in _rows(conn, "tenant1").items():
        assert basis, name
        assert srcs and set(srcs) <= {"google_ads", "ga4", "hubspot"}, name
        assert 0 <= comp <= 1
        if unit in ("currency", "currency_per_count"):
            assert ccy == "AUD", name
        else:
            assert ccy is None, name
        if name in ("paid_search_sourced_pipeline", "roas_attributed", "paid_media_cac_proxy"):
            assert model == "deterministic_v1", name
            assert cov is None or 0 <= cov <= 1  # NULL when the denominator (deals in the period) is 0
            assert any(w.startswith(("attribution_not_causal", "paid_media_cost_only")) for w in warns), name


def test_known_october_facts(conn):
    rows = _rows(conn, "tenant1")
    # data problems are not hidden: one missing October ad day, JPY/NULL-amount revenue excluded, time zone difference warnings
    spend = rows[("2026-10", "spend")]
    assert spend[1] < 1 and "missing_account_days" in spend[8]
    assert "account_timezone_differs_from_reporting_timezone" in spend[8]
    rev = rows[("2026-10", "closed_won_revenue")]
    assert rev[1] < 1 and "excluded_null_amount_or_missing_fx" in rev[8]
    assert rows[("2026-11", "spend")][1] == 1  # November (days 1–15) has no gaps


def test_null_is_not_zero(conn):
    # tenant2: with no paid-attributed wins in the period, the CAC proxy is NULL (not 0)
    rows = _rows(conn, "tenant2")
    nulls = [k for k, v in rows.items() if k[1] == "paid_media_cac_proxy" and v[0] is None]
    assert nulls, "expected at least one NULL CAC proxy"


def test_cohort_mart_reconciles_with_lead_kpi(conn):
    total_cohort = conn.execute("SELECT sum(leads) FROM mart.funnel_cohorts WHERE tenant_id='tenant1'").fetchone()[0]
    total_kpi = conn.execute("SELECT sum(value) FROM mart.kpi_results WHERE tenant_id='tenant1' AND kpi_name='leads'").fetchone()[0]
    persons = conn.execute("SELECT count(*) FROM staging.persons WHERE tenant_id='tenant1'").fetchone()[0]
    assert total_cohort == total_kpi == persons


def test_spend_reconciles_with_raw(conn):
    # mart ad spend (account currency) = latest raw snapshot cost_micros / 1e6
    mart = conn.execute("SELECT sum(cost) FROM mart.spend_daily WHERE tenant_id='tenant1'").fetchone()[0]
    raw = conn.execute(
        "SELECT sum(cost_micros)::numeric/1000000 FROM (SELECT DISTINCT ON (campaign_id, date_local) cost_micros "
        "FROM raw.ads_campaign_daily WHERE tenant_id='tenant1' ORDER BY campaign_id, date_local, fetched_at DESC) s").fetchone()[0]
    assert mart == raw
