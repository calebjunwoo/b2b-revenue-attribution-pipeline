"""REV-003: referential integrity — staging enforces it with FKs; broken references in raw show up in the held list and quality checks."""
import psycopg
import pytest


def test_fk_constraints_exist(conn):
    fks = {r[0] for r in conn.execute(
        "SELECT conrelid::regclass::text || ':' || pg_get_constraintdef(oid) FROM pg_constraint "
        "WHERE contype='f' AND connamespace = 'staging'::regnamespace")}
    assoc = [f for f in fks if f.startswith("staging.contact_deal_associations")]
    assert any("staging.contacts" in f for f in assoc)
    assert any("staging.deals" in f for f in assoc)
    assert any("staging.persons" in f for f in assoc)


def test_no_dangling_references(conn):
    q = """
    SELECT
      (SELECT count(*) FROM staging.contact_deal_associations a LEFT JOIN staging.contacts c USING (tenant_id, contact_id) WHERE c.contact_id IS NULL),
      (SELECT count(*) FROM staging.contact_deal_associations a LEFT JOIN staging.deals d USING (tenant_id, deal_id) WHERE d.deal_id IS NULL),
      (SELECT count(*) FROM staging.contacts c LEFT JOIN staging.persons p USING (tenant_id, person_id) WHERE p.person_id IS NULL),
      (SELECT count(*) FROM staging.attribution a LEFT JOIN staging.deals d ON d.tenant_id=a.tenant_id AND d.deal_id::text=a.entity_id
         WHERE a.entity_type='deal' AND d.deal_id IS NULL),
      (SELECT count(*) FROM staging.ads_clicks k LEFT JOIN staging.ads_campaigns c USING (tenant_id, campaign_id) WHERE c.campaign_id IS NULL),
      (SELECT count(*) FROM mart.deal_revenue d LEFT JOIN staging.deals s USING (tenant_id, deal_id) WHERE s.deal_id IS NULL)
    """
    assert conn.execute(q).fetchone() == (0, 0, 0, 0, 0, 0)


def test_every_entity_has_exactly_one_attribution(conn):
    for et, table, col in [("contact", "staging.contacts", "contact_id"), ("person", "staging.persons", "person_id"), ("deal", "staging.deals", "deal_id")]:
        n_ent = conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
        n_att = conn.execute("SELECT count(*) FROM staging.attribution WHERE entity_type=%s", (et,)).fetchone()[0]
        assert n_ent == n_att, et


def test_orphan_association_is_held_not_dropped_silently(conn):
    pool = dict(conn.execute(
        "SELECT entity_ref, reason FROM mart.unmatched_pool WHERE tenant_id='tenant1' AND entity_ref LIKE 'association:%'").fetchall())
    assert pool["association:99999999->80001"] == "orphan_contact_ref"
    assert pool["association:90017->80015"] == "archived_contact_ref"
    assert pool["association:90013->80008"] == "archived_deal_ref"
    n = conn.execute(
        "SELECT failure_count FROM ops.data_quality_checks WHERE tenant_id='tenant1' AND run_id='pytest' "
        "AND check_name='raw_association_unresolved_ref'").fetchone()[0]
    assert n == len(pool) >= 3
    fk = conn.execute(
        "SELECT failure_count FROM ops.data_quality_checks WHERE tenant_id='tenant1' AND run_id='pytest' "
        "AND check_name='staging_association_fk_violations'").fetchone()[0]
    assert fk == 0


def test_fk_rejects_orphan_insert(conn):
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        with conn.transaction():
            conn.execute("INSERT INTO staging.contact_deal_associations VALUES ('tenant1', 99999999, 80001, 'P99999999', 4, NULL)")


def test_no_raw_pii_or_click_ids_below_raw(conn):
    n = conn.execute(
        "SELECT failure_count FROM ops.data_quality_checks WHERE tenant_id='tenant1' AND run_id='pytest' "
        "AND check_name='raw_email_in_staging_or_mart'").fetchone()[0]
    assert n == 0
    leaked = conn.execute(
        "SELECT count(*) FROM staging.identity_matches WHERE evidence_ref ~ '(@|EAIaIQ|G01CLICK)'").fetchone()[0]
    assert leaked == 0
