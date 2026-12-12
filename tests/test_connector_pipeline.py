"""W3–W4 integration: fake API → connectors → raw → staging → matching → mart.

It must produce the same staging/mart results and the same KPI expectations as the fixture load path. This path deliberately
mixes in two incremental runs, 429/503 retries, and a restart after a stop caused by exceeding the retry limit.
When the module finishes, the DB is returned to the fixture-path state.
"""
import json
import re
from datetime import date, datetime, timezone

import pytest

from rie.config import FIXTURES
from rie.connectors.base import RetryPolicy
from rie.connectors.factory import build_adapters
from rie.connectors.fake_apis import FakeGA4, FakeGoogleAds, FakeHubSpot, FakeTransport, always_after, status_at
from rie.connectors.runner import run_sync
from rie.load import load_fx, register_tenant
from rie.transform import build_tenant
from tests.conftest import TENANTS, load_and_build_from_fixtures, reset_schemas, table_checksum

COMPARE = ["staging.persons", "staging.attribution", "staging.deals", "staging.ga4_daily", "mart.spend_daily",
           "mart.lead_funnel", "mart.deal_revenue", "mart.funnel_cohorts", "mart.match_coverage", "mart.unmatched_pool",
           "mart.kpi_results"]
EXCLUDE = ("computed_at", "loaded_at", "created_at", "snapshot_updated_at", "requested_at")


class Sleeps(list):
    def __call__(self, s):
        self.append(s)


@pytest.fixture(scope="module")
def connector_db(conn, app):
    before = {(t, tab): table_checksum(conn, tab, t, EXCLUDE) for t in TENANTS for tab in COMPARE}
    reset_schemas(conn)
    log = {"sleeps": Sleeps(), "runs": []}
    retry = RetryPolicy(max_attempts=4, base_delay=0.5, sleep=log["sleeps"])
    load_fx(app, FIXTURES / "tenant1" / "fx_rates.jsonl")  # exchange rates are separate reference data (outside the connectors)

    # tenant1: two incremental runs + transient 429/503
    register_tenant(app, "tenant1")
    early = datetime(2026, 10, 1, tzinfo=timezone.utc)
    t1a = FakeTransport(FakeGoogleAds("tenant1"), FakeGA4("tenant1"), FakeHubSpot("tenant1", as_of=early),
                        fault=status_at({3: 429, 4: 429, 40: 503}, retry_after="0"))
    for a in build_adapters("tenant1", t1a, until=date(2026, 10, 31), retry=retry, ga4_page_size=4, hubspot_page_size=60):
        log["runs"].append(("tenant1", "first", run_sync(app, "tenant1", a)))
    t1b = FakeTransport(FakeGoogleAds("tenant1"), FakeGA4("tenant1"), FakeHubSpot("tenant1"))
    for a in build_adapters("tenant1", t1b, retry=retry, ga4_page_size=4, hubspot_page_size=60):
        log["runs"].append(("tenant1", "second", run_sync(app, "tenant1", a)))

    # tenant2: stopped by 429s beyond the retry limit → restart from the same cursor
    register_tenant(app, "tenant2")
    t2a = FakeTransport(FakeGoogleAds("tenant2"), FakeGA4("tenant2"), FakeHubSpot("tenant2", page_size=10), fault=always_after(25))
    log["t2_failed"] = [run_sync(app, "tenant2", a) for a in build_adapters("tenant2", t2a, retry=retry, hubspot_page_size=10)]
    t2b = FakeTransport(FakeGoogleAds("tenant2"), FakeGA4("tenant2"), FakeHubSpot("tenant2", page_size=10))
    log["t2_resumed"] = [run_sync(app, "tenant2", a) for a in build_adapters("tenant2", t2b, retry=retry, hubspot_page_size=10)]
    log["t2b_first_request"] = t2b.log[0]

    for t in TENANTS:
        build_tenant(app, t, run_id="pytest-connectors")
    after = {(t, tab): table_checksum(conn, tab, t, EXCLUDE) for t in TENANTS for tab in COMPARE}
    log["before"], log["after"] = before, after

    # third run: no new data → 0 rows
    t1c = FakeTransport(FakeGoogleAds("tenant1"), FakeGA4("tenant1"), FakeHubSpot("tenant1"))
    log["third"] = [run_sync(app, "tenant1", a) for a in build_adapters("tenant1", t1c, retry=retry)]
    yield log
    reset_schemas(conn)
    load_and_build_from_fixtures(app)


@pytest.mark.parametrize("table", COMPARE)
@pytest.mark.parametrize("tenant", TENANTS)
def test_connector_path_equals_fixture_path(connector_db, tenant, table):
    assert connector_db["after"][(tenant, table)] == connector_db["before"][(tenant, table)]


@pytest.mark.parametrize("tenant", TENANTS)
def test_connector_kpis_match_expected(conn, connector_db, expected, tenant):
    rows = conn.execute("SELECT period_label, kpi_name, value, completeness, join_coverage FROM mart.kpi_results "
                        "WHERE tenant_id=%s", (tenant,)).fetchall()
    assert len(rows) == 80
    for p, k, v, comp, cov in rows:
        e = expected[tenant]["kpis"][(p, k)]
        assert (None if v is None else float(v)) == pytest.approx(None if e["value"] is None else float(e["value"]), abs=1e-4), (p, k)
        assert float(comp) == pytest.approx(float(e["completeness"]), abs=1e-4), (p, k)


def test_all_tenant1_runs_succeeded_with_retries(connector_db):
    runs = [r for t, phase, r in connector_db["runs"]]
    assert all(r.status == "succeeded" for r in runs), [(r.status, r.error_code) for r in runs]
    assert all(r.cursor.get("complete") for r in runs)
    assert connector_db["sleeps"].count(0.0) >= 2  # Retry-After: 0 respected
    assert 0.5 in connector_db["sleeps"]           # 503 → first exponential backoff step


def test_incremental_second_run_fetches_only_new_window(conn, connector_db):
    rows = conn.execute("SELECT source, status, rows_inserted, pages, http_429, http_retries FROM ops.sync_runs "
                        "WHERE tenant_id='tenant1' AND source LIKE 'connector:%%' ORDER BY run_id").fetchall()
    first, second, third = rows[0:3], rows[3:6], rows[6:9]
    assert [r[0] for r in first] == ["connector:google_ads", "connector:ga4", "connector:hubspot"]
    assert sum(r[4] for r in first) >= 2
    assert all(r[2] > 0 for r in second)
    ads1, ads2 = first[0][3], second[0][3]
    assert ads2 < ads1, "second Ads run reads only Nov + lookback, not the whole range again"
    assert all(r[2] == 0 for r in third), third


def test_restart_resumes_from_last_committed_cursor(conn, connector_db):
    failed, resumed = connector_db["t2_failed"], connector_db["t2_resumed"]
    assert any(r.status == "failed" and r.error_code == "rate_limited" for r in failed)
    assert all(r.status == "succeeded" for r in resumed)
    bad = next(r for r in failed if r.status == "failed")
    assert bad.pages > 0 and not bad.cursor.get("complete")
    # the first request after the restart starts after the stop point, not from the beginning (8/1)
    q = connector_db["t2b_first_request"].body["query"]
    assert "2026-08-01" not in q
    # rows committed by the failed run + rows from the restart = everything (no duplicates)
    n = conn.execute("SELECT count(*), count(DISTINCT (campaign_id, date_local)) FROM raw.ads_campaign_daily WHERE tenant_id='tenant2'").fetchone()
    assert n[0] == n[1]


def test_no_unbounded_retry_in_failed_run(conn, connector_db):
    r = conn.execute("SELECT http_429, http_retries, status FROM ops.sync_runs WHERE tenant_id='tenant2' "
                     "AND status='failed' AND error_code='rate_limited'").fetchall()
    assert r and all(h429 <= 4 and retries <= 3 for h429, retries, _ in r)


# ---------------------------------------------------------------- smoke test command (runs only against the fake APIs)
@pytest.mark.parametrize("source", ["google_ads", "ga4", "hubspot"])
def test_smoke_reconciles_against_source_aggregates(app, connector_db, tmp_path, source):
    from rie import smoke
    t = FakeTransport(FakeGoogleAds("tenant1"), FakeGA4("tenant1"), FakeHubSpot("tenant1"))
    path, ok, res = smoke.run("tenant1", source, days=7, max_pages=None, transport=t, conn=app,
                              until=date(2026, 11, 15), out_dir=tmp_path, retry=RetryPolicy(sleep=lambda s: None))
    text = path.read_text()
    assert ok and res.status == "succeeded", text
    assert "✅ matches the source" in text and "@example" not in text and "fake-placeholder" not in text
    for req in t.log:  # smoke makes read requests only
        assert req.method in ("GET", "POST") and not re.search(r"mutate|batch/(create|update|upsert)|:create", req.url)


def test_smoke_reports_partial_hubspot_run(app, connector_db, tmp_path):
    from rie import smoke
    register_tenant(app, "tenant2")
    t = FakeTransport(FakeHubSpot("tenant2", page_size=5))
    path, ok, res = smoke.run("tenant2", "hubspot", max_pages=2, transport=t, conn=app, out_dir=tmp_path,
                              retry=RetryPolicy(sleep=lambda s: None))
    assert res.status == "succeeded" and res.pages <= 2
    assert "⚠️" in path.read_text() or res.error_code in (None, "paused_max_pages")
