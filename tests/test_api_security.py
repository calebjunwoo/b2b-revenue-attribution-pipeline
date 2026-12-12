"""W7 security: auth and roles, tenant leaks, NULLs and duplicates, no raw PII or secrets in logs, input validation, audit log."""
import logging
import re

import pytest
from fastapi.testclient import TestClient

from rie.api import redact
from rie.api.app import _csv_cell, app

PII = re.compile(r"@example\.(com|org)|EAIaIQ|G\d\dCLICK|NOTFOUND|G09-NOT-IN|golden\d\d@", re.I)
GET_PATHS = ["/api/v1/health/connections", "/api/v1/periods", "/api/v1/metrics/overview?period=2026-10",
             "/api/v1/funnel?cohort=2026-10", "/api/v1/attribution", "/api/v1/match-coverage", "/api/v1/pipeline-quality",
             "/api/v1/data-quality", "/api/v1/identity-matches?status=attributed&entity=contact&limit=500",
             "/api/v1/kpis/leads/drilldown?period=2026-10&limit=5000",
             "/api/v1/raw-records?table=hubspot_contacts&id=90001,90002,90009,90011,90111",
             "/api/v1/raw-records?table=hubspot_deals&id=80001",
             "/api/v1/reports/export?format=csv&period=2026-10", "/api/v1/reports/export?format=md&period=2026-10"]


@pytest.fixture(scope="module")
def client():
    return TestClient(app)


def H(t):
    return {"Authorization": f"Bearer {t}"}


@pytest.mark.parametrize("headers", [{}, H("nope"), {"Authorization": "dev-analyst-tenant1"}, {"Authorization": "Basic abc"}])
def test_requires_valid_bearer_token(client, headers):
    for path in GET_PATHS:
        assert client.get(path, headers=headers).status_code == 401, path


ROLE_MATRIX = [  # (path, method, minimum role)
    ("/api/v1/metrics/overview", "GET", "viewer"), ("/api/v1/data-quality", "GET", "viewer"),
    ("/api/v1/kpis/spend/drilldown", "GET", "analyst"), ("/api/v1/raw-records?table=hubspot_deals&id=80001", "GET", "analyst"),
    ("/api/v1/identity-matches", "GET", "analyst"), ("/api/v1/reports/export", "GET", "analyst"),
    ("/api/v1/sync-runs", "POST", "admin"),
]


@pytest.mark.parametrize("path,method,need", ROLE_MATRIX)
def test_role_matrix(client, path, method, need):
    order = ["viewer", "analyst", "admin"]
    for role in order:
        r = client.request(method, path, headers=H(f"dev-{role}-tenant1"))
        allowed = order.index(role) >= order.index(need)
        assert (r.status_code < 400) == allowed, (path, role, r.status_code)
        if not allowed:
            assert r.status_code == 403


def test_production_mode_disables_dev_tokens(client, monkeypatch):
    monkeypatch.setenv("RIE_ENV", "production")
    assert client.get("/api/v1/periods", headers=H("dev-admin-tenant1")).status_code == 401


def test_tenant_cannot_be_chosen_by_parameter(client, conn):
    r = client.get("/api/v1/metrics/overview", params={"period": "2026-10", "tenant_id": "tenant1", "tenant": "tenant1"},
                   headers=H("dev-analyst-tenant2"))
    assert r.json()["metadata"]["tenant_id"] == "tenant2"
    leads = next(k for k in r.json()["data"]["kpis"] if k["kpi_name"] == "leads")["value"]
    sql = conn.execute("SELECT value FROM mart.kpi_results WHERE tenant_id='tenant2' AND period_label='2026-10' AND kpi_name='leads'").fetchone()[0]
    assert int(leads) == sql


def test_no_cross_tenant_records(client):
    # tenant1-only golden deals/contacts are invisible to a tenant2 token
    assert client.get("/api/v1/raw-records", params={"table": "hubspot_deals", "id": "80001"}, headers=H("dev-analyst-tenant2")).status_code == 404
    assert client.get("/api/v1/raw-records", params={"table": "hubspot_contacts", "id": "90001"}, headers=H("dev-analyst-tenant2")).status_code == 404
    # Even with the same contact_id (100001) in both tenants, each sees only its own
    a = client.get("/api/v1/raw-records", params={"table": "hubspot_contacts", "id": "100001"}, headers=H("dev-analyst-tenant1")).json()
    b = client.get("/api/v1/raw-records", params={"table": "hubspot_contacts", "id": "100001"}, headers=H("dev-analyst-tenant2")).json()
    assert a["metadata"]["tenant_id"] == "tenant1" and b["metadata"]["tenant_id"] == "tenant2"
    assert a["data"] != b["data"]
    t2 = client.get("/api/v1/identity-matches", params={"status": "attributed", "entity": "contact", "limit": 500},
                    headers=H("dev-analyst-tenant2")).json()["data"]["items"]
    assert not any(i["entity_id"].startswith("900") for i in t2)


def test_null_stays_null_everywhere(client):
    ov = client.get("/api/v1/metrics/overview", params={"period": "2026-08"}, headers=H("dev-analyst-tenant1")).json()
    wr = next(k for k in ov["data"]["kpis"] if k["kpi_name"] == "win_rate")
    assert wr["value"] is None
    csv_text = client.get("/api/v1/reports/export", params={"format": "csv", "period": "2026-08"}, headers=H("dev-analyst-tenant1")).text
    line = next(l for l in csv_text.splitlines() if ",win_rate," in l)
    assert line.split(",")[2] == ""            # NULL → empty cell (not 0)
    md = client.get("/api/v1/reports/export", params={"format": "md", "period": "2026-08"}, headers=H("dev-analyst-tenant1")).text
    assert "| win_rate |  |" in md and "NULL = not computable" in md


def test_no_duplicate_rows_in_outputs(client):
    ov = client.get("/api/v1/metrics/overview", params={"period": "2026-10"}, headers=H("dev-analyst-tenant1")).json()
    names = [k["kpi_name"] for k in ov["data"]["kpis"]]
    assert len(names) == len(set(names)) == 20
    csv_rows = client.get("/api/v1/reports/export", params={"format": "csv", "period": "2026-10"}, headers=H("dev-analyst-tenant1")).text.splitlines()[2:]
    assert len(csv_rows) == len(set(csv_rows)) == 20
    for kpi in ("leads", "opportunities", "spend"):
        rows = client.get(f"/api/v1/kpis/{kpi}/drilldown", params={"period": "2026-10", "limit": 5000}, headers=H("dev-analyst-tenant1")).json()["data"]["rows"]
        ids = [r["raw_id"] for r in rows]
        assert len(ids) == len(set(ids))


def test_responses_never_contain_raw_pii_or_click_ids(client):
    for path in GET_PATHS:
        for t in ("dev-analyst-tenant1", "dev-analyst-tenant2"):
            r = client.get(path, headers=H(t))
            # requesting a tenant1-only record ID as tenant2 should return 404
            assert r.status_code == 200 or (t.endswith("tenant2") and "raw-records" in path and r.status_code == 404), (path, t, r.status_code)
            m = PII.search(r.text)
            assert m is None, (path, m and m.group(0))
    masked = client.get("/api/v1/raw-records", params={"table": "hubspot_contacts", "id": "90001"}, headers=H("dev-analyst-tenant1")).json()
    props = masked["data"][0]["props_json"]
    assert props["email"].startswith("sha256:") and props["hs_google_click_id"].startswith("present:sha256:")


def test_logs_redact_tokens_and_pii(client, caplog):
    caplog.set_level(logging.INFO, logger="rie")
    client.get("/api/v1/metrics/overview", params={"period": "2026-10", "q": "golden01@example.com", "token": "ya29.secretvalue"},
               headers=H("dev-analyst-tenant1"))
    client.get("/api/v1/periods", headers={"Authorization": "Bearer pat-na1-11111111-2222-3333-4444-555555555555"})
    text = "\n".join(r.getMessage() for r in caplog.records)
    assert "/api/v1/metrics/overview" in text
    for secret in ("golden01@example.com", "ya29.secretvalue", "dev-analyst-tenant1", "pat-na1-1111"):
        assert secret not in text, secret


@pytest.mark.parametrize("raw,expected_absent", [
    ("Authorization: Bearer abc.def", "abc.def"), ("refresh_token=1//0gAbCdEf", "1//0gAbCdEf"),
    ("client_secret=GOCSPX-abc123", "GOCSPX-abc123"), ("access ya29.a0AfH6SM", "ya29.a0AfH6SM"),
    ("hubspot pat-na1-0123abcd-aaaa-bbbb", "pat-na1-0123abcd"), ("mail lead00001@example.com", "lead00001@example.com"),
    ("gclid EAIaIQobChMI12345", "EAIaIQobChMI12345"), ("call +61 3 9999 0000", "9999 0000"),
])
def test_redact_patterns(raw, expected_absent):
    assert expected_absent not in redact.redact(raw)


@pytest.mark.parametrize("path,status", [
    ("/api/v1/metrics/overview?period=2026-10' OR 1=1--", 422), ("/api/v1/metrics/overview?period=2030-01", 404),
    ("/api/v1/kpis/pg_sleep/drilldown?period=2026-10", 404), ("/api/v1/funnel?group_by=tenant_id", 422),
    ("/api/v1/raw-records?table=pg_authid&id=1", 404), ("/api/v1/raw-records?table=hubspot_deals&id=1;DROP", 422),
    ("/api/v1/raw-records?table=ads_campaign_daily&id=x", 422), ("/api/v1/reports/export?format=xlsx", 422),
    ("/api/v1/identity-matches?limit=100000", 422),
])
def test_input_validation(client, path, status):
    assert client.get(path, headers=H("dev-analyst-tenant1")).status_code == status


def test_csv_formula_injection_is_neutralised():
    assert _csv_cell("=HYPERLINK(1)") == "'=HYPERLINK(1)"
    assert _csv_cell("@SUM(A1)") == "'@SUM(A1)"
    assert _csv_cell("deal_created") == "deal_created"


def test_sensitive_actions_are_audited(client, conn):
    before = conn.execute("SELECT count(*) FROM ops.audit_events WHERE tenant_id='tenant1'").fetchone()[0]
    client.get("/api/v1/reports/export", params={"format": "csv", "period": "2026-10"}, headers=H("dev-analyst-tenant1"))
    client.get("/api/v1/raw-records", params={"table": "hubspot_deals", "id": "80001"}, headers=H("dev-analyst-tenant1"))
    rows = conn.execute("SELECT actor_id, action FROM ops.audit_events WHERE tenant_id='tenant1' ORDER BY event_id DESC LIMIT 2").fetchall()
    assert conn.execute("SELECT count(*) FROM ops.audit_events WHERE tenant_id='tenant1'").fetchone()[0] == before + 2
    assert {a for _, a in rows} == {"export_csv", "raw_record_view"} and all(u == "dev.analyst" for u, _ in rows)


def test_security_headers_and_no_cache(client):
    r = client.get("/api/v1/periods", headers=H("dev-viewer-tenant1"))
    assert r.headers["cache-control"] == "no-store" and r.headers["x-content-type-options"] == "nosniff"
