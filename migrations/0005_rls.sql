-- 0005: Row-level security + 앱 전용 비소유자 역할 + sync_runs 관측 컬럼.
-- 마이그레이션은 소유자(관리자) 연결로만 실행한다. 앱(적재·변환·커넥터)은 rie_app 으로 접속한다.
-- rie_app: 슈퍼유저 아님, BYPASSRLS 아님, 어떤 테이블의 소유자도 아님 → RLS 를 우회할 수 없다.
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'rie_app') THEN
        CREATE ROLE rie_app LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOINHERIT;
    END IF;
END $$;
-- 이미 있던 역할이 위험한 속성을 갖고 있으면 중단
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
-- ops.schema_migrations 에는 권한 없음 (스키마 변경은 관리자만)

-- tenant 경계 정책: tenant_id 를 가진 모든 테이블. current_setting 이 없으면 NULL → 0행.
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

-- 이후 마이그레이션이 만드는 테이블에도 같은 권한
ALTER DEFAULT PRIVILEGES IN SCHEMA raw, staging, mart GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO rie_app;
