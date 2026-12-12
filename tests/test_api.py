"""W6: metrics API — the 20 KPIs match SQL, recomputing from the drilldown rows gives the same values, and the chain reaches the raw source."""
import json
import os
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from rie.api.app import app
from rie.api.drilldown import KPI_NAMES
from rie.config import ROOT

PERIODS = ["2026-08", "2026-09", "2026-10", "2026-11"]
UI_FIXTURES = ROOT / "dashboard" / "test-fixtures"
META_KEYS = {"date_basis", "timezone", "currency", "source_systems", "model", "join_coverage", "last_refreshed_at", "warnings"}
VOLATILE = {"computed_at", "last_refreshed_at", "last_synced_at"}


@pytest.fixture(scope="module")
def client():
    return TestClient(app)


def H(token="dev-analyst-tenant1"):
    return {"Authorization": f"Bearer {token}"}


def _dec(v):
    return None if v is None else Decimal(v)


@pytest.mark.parametrize("tenant", ["tenant1", "tenant2"])
@pytest.mark.parametrize("period", PERIODS)
def test_overview_equals_sql(conn, client, tenant, period):
    r = client.get("/api/v1/metrics/overview", params={"period": period}, headers=H(f"dev-analyst-{tenant}"))
    assert r.status_code == 200
    body = r.json()
    assert META_KEYS <= body["metadata"].keys()
    api = {k["kpi_name"]: k for k in body["data"]["kpis"]}
    sql = {n: (v, c, j, b, s, cur) for n, v, c, j, b, s, cur in conn.execute(
        "SELECT kpi_name, value, completeness, join_coverage, date_basis, source_systems, currency FROM mart.kpi_results "
        "WHERE tenant_id=%s AND period_label=%s", (tenant, period)).fetchall()}
    assert set(api) == set(sql) and len(api) == 20
    for name, (v, comp, cov, basis, srcs, ccy) in sql.items():
        a = api[name]
        assert _dec(a["value"]) == v, name
        assert _dec(a["completeness"]) == comp and _dec(a["join_coverage"]) == cov
        assert a["date_basis"] == basis and a["source_systems"] == srcs and a["currency"] == ccy


@pytest.mark.parametrize("period", PERIODS)
@pytest.mark.parametrize("kpi", KPI_NAMES)
def test_drilldown_rows_reproduce_kpi(client, kpi, period):
    r = client.get(f"/api/v1/kpis/{kpi}/drilldown", params={"period": period, "limit": 5000}, headers=H())
    assert r.status_code == 200, r.text
    d = r.json()["data"]
    assert d["matches_kpi_value"] is True, (kpi, period, d["kpi"]["value"], d["recomputed"])
    assert _dec(d["recomputed"]) == _dec(d["kpi"]["value"])
    if d["components"] is None:
        assert d["sql"] and d["row_count"] == len(d["rows"])
        keys = [r.get("raw_id") for r in d["rows"]]
        assert all(keys) and len(keys) == len(set(keys)), "every row links to a unique raw record"


@pytest.mark.parametrize("kpi", ["spend", "ga4_sessions_paid_search", "leads", "closed_won_revenue"])
def test_drilldown_reaches_raw_records(client, kpi):
    d = client.get(f"/api/v1/kpis/{kpi}/drilldown", params={"period": "2026-10", "limit": 3}, headers=H()).json()["data"]
    for row in d["rows"]:
        r = client.get("/api/v1/raw-records", params={"table": row["raw_table"].removeprefix("raw."), "id": row["raw_id"]}, headers=H())
        assert r.status_code == 200, (kpi, row["raw_id"], r.text)
        assert r.json()["data"]


def test_endpoints_carry_common_metadata(client):
    for path in ["/api/v1/health/connections", "/api/v1/periods", "/api/v1/funnel?cohort=2026-10", "/api/v1/attribution",
                 "/api/v1/match-coverage", "/api/v1/identity-matches?status=unknown", "/api/v1/pipeline-quality",
                 "/api/v1/data-quality", "/api/v1/kpis/cpl/drilldown?period=2026-10"]:
        r = client.get(path, headers=H())
        assert r.status_code == 200, path
        assert META_KEYS <= r.json()["metadata"].keys(), path


def test_funnel_and_identity_matches(client):
    f = client.get("/api/v1/funnel", params={"cohort": "2026-10", "group_by": "confidence"}, headers=H()).json()
    leads = client.get("/api/v1/metrics/overview", params={"period": "2026-10"}, headers=H()).json()
    total = next(k for k in leads["data"]["kpis"] if k["kpi_name"] == "leads")["value"]
    assert sum(r["leads"] for r in f["data"]) == int(total)
    m = client.get("/api/v1/identity-matches", params={"status": "conflicted", "entity": "deal"}, headers=H()).json()["data"]
    assert m["total"] > 0 and all(i["reason"] for i in m["items"])
    assert client.get("/api/v1/attribution", params={"model": "last_touch"}, headers=H()).status_code == 400


def test_data_health_is_clean_on_fixtures(client):
    h = client.get("/api/v1/data-quality", headers=H()).json()["data"]
    assert all(d["duplicates"] == 0 for d in h["duplicates"])
    assert all(r["matches"] for r in h["reconciliation"]), h["reconciliation"]
    names = {c["check_name"] for c in h["checks"]}
    assert {"missing_fx_rate", "raw_association_unresolved_ref", "raw_email_in_staging_or_mart"} <= names


def test_admin_rebuild_is_local_and_idempotent(conn, client):
    before = conn.execute("SELECT md5(string_agg(kpi_name||coalesce(value::text,'∅'), ',' ORDER BY period_label, kpi_name)) "
                          "FROM mart.kpi_results WHERE tenant_id='tenant1'").fetchone()[0]
    r = client.post("/api/v1/sync-runs", headers=H("dev-admin-tenant1"))
    assert r.status_code == 202 and r.json()["data"]["external_calls"] == 0
    after = conn.execute("SELECT md5(string_agg(kpi_name||coalesce(value::text,'∅'), ',' ORDER BY period_label, kpi_name)) "
                         "FROM mart.kpi_results WHERE tenant_id='tenant1'").fetchone()[0]
    assert before == after


def _strip(o):
    if isinstance(o, dict):
        return {k: _strip(v) for k, v in o.items() if k not in VOLATILE}
    if isinstance(o, list):
        return [_strip(v) for v in o]
    return o


@pytest.mark.parametrize("period", PERIODS)
def test_ui_fixture_is_current_api_output(client, period):
    """dashboard/test-fixtures must be real API responses (vitest checks the UI against these files)."""
    body = _strip(client.get("/api/v1/metrics/overview", params={"period": period}, headers=H()).json())
    text = json.dumps(body, ensure_ascii=False, indent=1, sort_keys=True) + "\n"
    path = UI_FIXTURES / f"overview-tenant1-{period}.json"
    if os.environ.get("RIE_UPDATE_UI_FIXTURES") == "1":
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    assert path.exists() and path.read_text(encoding="utf-8") == text, \
        "UI fixture out of date: RIE_UPDATE_UI_FIXTURES=1 pytest tests/test_api.py -k ui_fixture"
