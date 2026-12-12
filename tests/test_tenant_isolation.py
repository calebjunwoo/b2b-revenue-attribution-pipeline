"""REV-003: data never mixes between tenants."""
from rie.transform import build_tenant
from tests.conftest import table_checksum

TABLES = ["staging.contacts", "staging.attribution", "mart.kpi_results", "mart.deal_revenue", "mart.lead_funnel"]


def test_overlapping_source_ids_stay_separate(conn):
    shared = conn.execute(
        "SELECT count(*) FROM (SELECT contact_id FROM staging.contacts GROUP BY contact_id HAVING count(DISTINCT tenant_id) = 2) s").fetchone()[0]
    assert shared > 0, "fixture should reuse contact ids across tenants"
    # every association's person must come from the same contact in the same tenant
    cross = conn.execute("""
        SELECT count(*) FROM staging.contact_deal_associations a
        WHERE NOT EXISTS (SELECT 1 FROM staging.contacts c WHERE c.tenant_id = a.tenant_id
                          AND c.contact_id = a.contact_id AND c.person_id = a.person_id)""").fetchone()[0]
    assert cross == 0
    # the same contact_id still has separate attribution per tenant
    both = conn.execute("""
        SELECT count(*) FROM staging.attribution a1 JOIN staging.attribution a2
          ON a1.entity_type = a2.entity_type AND a1.entity_id = a2.entity_id AND a1.tenant_id = 'tenant1' AND a2.tenant_id = 'tenant2'
        WHERE a1.entity_type = 'contact'""").fetchone()[0]
    assert both == shared


def test_same_campaign_name_does_not_cross_tenants(conn):
    t2 = {r[0] for r in conn.execute(
        "SELECT DISTINCT campaign_id FROM staging.attribution WHERE tenant_id='tenant2' AND campaign_id IS NOT NULL")}
    t1 = {r[0] for r in conn.execute("SELECT campaign_id FROM staging.ads_campaigns WHERE tenant_id='tenant1'")}
    assert t2 and not (t2 & t1)


def test_rebuilding_one_tenant_leaves_other_untouched(conn, app):
    before = {t: table_checksum(conn, t, "tenant2") for t in TABLES}
    build_tenant(app, "tenant1", run_id="pytest-isolation")
    after = {t: table_checksum(conn, t, "tenant2") for t in TABLES}
    assert before == after


def test_kpis_are_tenant_scoped(conn):
    t1 = conn.execute("SELECT sum(value) FROM mart.kpi_results WHERE tenant_id='tenant1' AND kpi_name='leads'").fetchone()[0]
    t2 = conn.execute("SELECT sum(value) FROM mart.kpi_results WHERE tenant_id='tenant2' AND kpi_name='leads'").fetchone()[0]
    p1 = conn.execute("SELECT count(*) FROM staging.persons WHERE tenant_id='tenant1'").fetchone()[0]
    p2 = conn.execute("SELECT count(*) FROM staging.persons WHERE tenant_id='tenant2'").fetchone()[0]
    assert (t1, t2) == (p1, p2)
