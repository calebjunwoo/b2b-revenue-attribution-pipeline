-- 0005: row-level security, an app-only non-owner role, and observation columns on sync_runs.
-- Migrations run only on the owner (admin) connection. The app (load, transform, connectors) connects as rie_app.
-- rie_app: not a superuser, no BYPASSRLS, owns no tables → it cannot bypass RLS.
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'rie_app') THEN
        CREATE ROLE rie_app LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOINHERIT;
    END IF;
END $$;
-- Stop if an existing role has dangerous attributes
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'rie_app' AND (rolsuper OR rolbypassrls OR rolcreaterole)) THEN
        RAISE EXCEPTION 'role rie_app must not be superuser / bypassrls / createrole';
    END IF;
END $$;

DO $$ BEGIN EXECUTE format('GRANT CONNECT, TEMPORARY ON DATABASE %I TO rie_app', current_database()); END $$;

ALTER TABLE ops.sync_runs ADD COLUMN IF NOT EXISTS pages integer;
ALTER TABLE ops.sync_runs ADD COLUMN IF NOT EXISTS http_retries integer;
ALTER TABLE ops.sync_runs ADD COLUMN IF NOT EXISTS http_429 integer;

GRANT USAGE ON SCHEMA ops, raw, staging, mart TO rie_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA raw, staging, mart TO rie_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON ops.tenants, ops.connections, ops.sync_runs, ops.data_quality_checks TO rie_app;
GRANT SELECT, INSERT ON ops.audit_events TO rie_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA ops TO rie_app;
GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA staging TO rie_app;
-- No privileges on ops.schema_migrations (only admins change the schema)

-- Tenant boundary policy on every table with tenant_id. Without current_setting the value is NULL → 0 rows.
DO $$
DECLARE r record; col text;
BEGIN
    FOR r IN
        SELECT c.table_schema, c.table_name, c.column_name
        FROM information_schema.columns c
        JOIN information_schema.tables t USING (table_schema, table_name)
        WHERE c.table_schema IN ('ops','raw','staging','mart') AND t.table_type = 'BASE TABLE'
          AND (c.column_name = 'tenant_id' OR (c.table_schema = 'ops' AND c.table_name = 'tenants' AND c.column_name = 'id'))
    LOOP
        col := r.column_name;
        EXECUTE format('ALTER TABLE %I.%I ENABLE ROW LEVEL SECURITY', r.table_schema, r.table_name);
        EXECUTE format('ALTER TABLE %I.%I FORCE ROW LEVEL SECURITY', r.table_schema, r.table_name);
        EXECUTE format('DROP POLICY IF EXISTS tenant_isolation ON %I.%I', r.table_schema, r.table_name);
        EXECUTE format(
            'CREATE POLICY tenant_isolation ON %I.%I USING (%I = current_setting(''rie.tenant_id'', true)) '
            'WITH CHECK (%I = current_setting(''rie.tenant_id'', true))',
            r.table_schema, r.table_name, col, col);
    END LOOP;
END $$;

-- Tables created by later migrations get the same privileges
ALTER DEFAULT PRIVILEGES IN SCHEMA raw, staging, mart GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO rie_app;
