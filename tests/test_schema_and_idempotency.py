"""REV-003: idempotent migrations, loads and transforms; zero duplicate loads."""
from rie.load import load_tenant
from rie.migrate import apply_migrations
from rie.transform import build_tenant
from tests.conftest import table_checksum

RAW = ["raw.ads_campaign_daily", "raw.ads_click_view", "raw.ga4_reports", "raw.hubspot_contacts",
       "raw.hubspot_deals", "raw.hubspot_associations", "raw.fx_rates"]
DERIVED = ["staging.contacts", "staging.persons", "staging.deals", "staging.contact_deal_associations", "staging.attribution",
           "staging.identity_matches", "staging.ads_spend_daily", "staging.ga4_daily", "mart.spend_daily", "mart.lead_funnel",
           "mart.deal_revenue", "mart.funnel_cohorts", "mart.match_coverage", "mart.unmatched_pool", "mart.kpi_results"]


def test_migrations_rerun_is_noop(conn):
    assert apply_migrations(conn) == []
    versions = [r[0] for r in conn.execute("SELECT version FROM ops.schema_migrations ORDER BY 1")]
    assert versions == ["0001_ops", "0002_raw", "0003_staging", "0004_mart", "0005_rls"]


def test_reload_inserts_zero_rows(conn, app):
    before = {t: conn.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in RAW}
    for tenant in ("tenant1", "tenant2"):
        res = load_tenant(app, tenant)
        assert all(v == 0 for v in res.values()), (tenant, res)
    after = {t: conn.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in RAW}
    assert before == after
    runs = conn.execute("SELECT count(*) FROM ops.sync_runs WHERE status='succeeded' AND rows_inserted = 0").fetchone()[0]
    assert runs >= 12  # re-run records for 2 tenants × 6 sources


def test_rebuild_is_deterministic(conn, app):
    before = {t: table_checksum(conn, t, "tenant1") for t in DERIVED}
    build_tenant(app, "tenant1", run_id="pytest-rebuild")
    build_tenant(app, "tenant1", run_id="pytest-rebuild")
    after = {t: table_checksum(conn, t, "tenant1") for t in DERIVED}
    assert before == after
    assert all(n > 0 for _, n in after.values())


def test_staging_one_row_per_source_id(conn):
    # only the latest snapshot: staging row count = distinct raw IDs that are not archived
    exp = conn.execute(
        "SELECT count(*) FROM (SELECT DISTINCT ON (contact_id) archived FROM raw.hubspot_contacts WHERE tenant_id='tenant1' "
        "ORDER BY contact_id, updated_at DESC) s WHERE NOT archived").fetchone()[0]
    got = conn.execute("SELECT count(*), count(DISTINCT contact_id) FROM staging.contacts WHERE tenant_id='tenant1'").fetchone()
    assert got == (exp, exp)
    exp_d = conn.execute(
        "SELECT count(*) FROM (SELECT DISTINCT ON (deal_id) archived FROM raw.hubspot_deals WHERE tenant_id='tenant1' "
        "ORDER BY deal_id, updated_at DESC) s WHERE NOT archived").fetchone()[0]
    assert conn.execute("SELECT count(*) FROM staging.deals WHERE tenant_id='tenant1'").fetchone()[0] == exp_d
    # only the latest re-fetched ad snapshot
    dup = conn.execute("SELECT count(*) FROM (SELECT 1 FROM staging.ads_spend_daily GROUP BY tenant_id, campaign_id, date_local HAVING count(*)>1) s").fetchone()[0]
    assert dup == 0
    restated = conn.execute(
        "SELECT count(*) FROM staging.ads_spend_daily s JOIN (SELECT campaign_id, date_local, max(fetched_at) mf FROM raw.ads_campaign_daily "
        "WHERE tenant_id='tenant1' GROUP BY 1,2 HAVING count(*)>1) r USING (campaign_id, date_local) "
        "WHERE s.tenant_id='tenant1' AND s.fetched_at = r.mf").fetchone()[0]
    total_restated = conn.execute(
        "SELECT count(*) FROM (SELECT 1 FROM raw.ads_campaign_daily WHERE tenant_id='tenant1' GROUP BY campaign_id, date_local HAVING count(*)>1) s").fetchone()[0]
    assert restated == total_restated > 0


def test_raw_rejects_same_snapshot_twice(conn):
    with conn.transaction():
        n = conn.execute(
            "INSERT INTO raw.hubspot_contacts SELECT * FROM raw.hubspot_contacts WHERE tenant_id='tenant1' LIMIT 5 ON CONFLICT DO NOTHING"
        ).rowcount
    assert n == 0
