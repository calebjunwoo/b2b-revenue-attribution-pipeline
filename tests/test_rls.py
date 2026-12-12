"""REV-003: the tenant boundary is enforced by DB policy (RLS). The app role cannot bypass RLS."""
import psycopg
import pytest

from rie.config import APP_ROLE

SCHEMAS = ("ops", "raw", "staging", "mart")


def _tenant_tables(conn):
    return [r[0] for r in conn.execute("""
        SELECT c.table_schema || '.' || c.table_name FROM information_schema.columns c
        JOIN information_schema.tables t USING (table_schema, table_name)
        WHERE t.table_type = 'BASE TABLE' AND c.table_schema = ANY(%s) AND c.column_name = 'tenant_id'
        ORDER BY 1""", (list(SCHEMAS),))]


def test_app_role_cannot_bypass_rls(conn, app):
    who, sup, bypass, createrole = app.execute(
        "SELECT current_user, rolsuper, rolbypassrls, rolcreaterole FROM pg_roles WHERE rolname = current_user").fetchone()
    assert who == APP_ROLE and not sup and not bypass and not createrole
    owned = conn.execute("""
        SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = ANY(%s) AND pg_get_userbyid(c.relowner) = %s""", (list(SCHEMAS), APP_ROLE)).fetchone()[0]
    assert owned == 0, "app role must not own any table (owners can disable RLS)"
    member_of = conn.execute(
        "SELECT count(*) FROM pg_auth_members m JOIN pg_roles r ON r.oid = m.member WHERE r.rolname = %s", (APP_ROLE,)).fetchone()[0]
    assert member_of == 0


def test_every_tenant_table_has_forced_rls_policy(conn):
    tables = _tenant_tables(conn) + ["ops.tenants"]
    assert len(tables) >= 30
    for t in tables:
        enabled, forced = conn.execute(
            "SELECT relrowsecurity, relforcerowsecurity FROM pg_class WHERE oid = %s::regclass", (t,)).fetchone()
        assert enabled and forced, t
        n = conn.execute("SELECT count(*) FROM pg_policies WHERE schemaname||'.'||tablename = %s AND policyname='tenant_isolation'",
                         (t,)).fetchone()[0]
        assert n == 1, t


@pytest.mark.parametrize("tenant,other", [("tenant1", "tenant2"), ("tenant2", "tenant1")])
def test_app_sees_only_its_tenant(conn, app, tenant, other):
    leaks = []
    with app.transaction():
        app.execute("SELECT set_config('rie.tenant_id', %s, true)", (tenant,))
        for t in _tenant_tables(conn):
            own, foreign = app.execute(
                f"SELECT count(*) FILTER (WHERE tenant_id = %s), count(*) FILTER (WHERE tenant_id <> %s) FROM {t}",
                (tenant, tenant)).fetchone()
            if foreign:
                leaks.append(t)
    assert not leaks, leaks
    # confirm the check ran on tables where another tenant's data really exists (as seen by the admin)
    assert conn.execute("SELECT count(*) FROM staging.contacts WHERE tenant_id = %s", (other,)).fetchone()[0] > 0


def test_no_tenant_context_sees_nothing(conn, app):
    for t in _tenant_tables(conn) + ["ops.tenants"]:
        assert app.execute(f"SELECT count(*) FROM {t}").fetchone()[0] == 0, t


def test_cannot_write_into_another_tenant(app):
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        with app.transaction():
            app.execute("SELECT set_config('rie.tenant_id', 'tenant1', true)")
            app.execute("INSERT INTO ops.audit_events (actor_id, tenant_id, action) VALUES ('pytest', 'tenant2', 'probe')")


def test_cannot_move_rows_across_tenants(app):
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        with app.transaction():
            app.execute("SELECT set_config('rie.tenant_id', 'tenant1', true)")
            app.execute("UPDATE staging.contacts SET tenant_id = 'tenant2' WHERE contact_id = 90001")


def test_cannot_delete_other_tenant_rows(conn, app):
    before = conn.execute("SELECT count(*) FROM raw.hubspot_contacts WHERE tenant_id='tenant2'").fetchone()[0]
    with app.transaction():
        app.execute("SELECT set_config('rie.tenant_id', 'tenant1', true)")
        n = app.execute("DELETE FROM raw.hubspot_contacts WHERE tenant_id = 'tenant2'").rowcount
        assert n == 0
    assert conn.execute("SELECT count(*) FROM raw.hubspot_contacts WHERE tenant_id='tenant2'").fetchone()[0] == before


@pytest.mark.parametrize("stmt", [
    "ALTER TABLE staging.contacts DISABLE ROW LEVEL SECURITY",
    "ALTER TABLE staging.contacts NO FORCE ROW LEVEL SECURITY",
    "DROP POLICY tenant_isolation ON staging.contacts",
    "SET ROLE postgres",
    "SELECT * FROM ops.schema_migrations",
    "CREATE TABLE raw.evil (x int)",
])
def test_app_cannot_change_security(app, stmt):
    with pytest.raises((psycopg.errors.InsufficientPrivilege, psycopg.errors.InvalidParameterValue)):
        with app.transaction():
            app.execute(stmt)


def test_pipeline_refuses_privileged_role(monkeypatch):
    from rie import db
    from rie.config import admin_database_url
    monkeypatch.setenv("RIE_DATABASE_URL", admin_database_url())
    with pytest.raises(RuntimeError, match="non-superuser"):
        db.connect()
