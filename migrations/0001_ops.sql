-- 0001: schemas and operational (ops) tables. Every statement is safe to re-run (IF NOT EXISTS).
CREATE SCHEMA IF NOT EXISTS ops;
CREATE SCHEMA IF NOT EXISTS raw;
CREATE SCHEMA IF NOT EXISTS staging;
CREATE SCHEMA IF NOT EXISTS mart;

CREATE TABLE IF NOT EXISTS ops.tenants (
    id                  text PRIMARY KEY,
    name                text NOT NULL,
    base_currency       char(3) NOT NULL,
    reporting_timezone  text NOT NULL,
    created_at          timestamptz NOT NULL DEFAULT now()
);

-- Connection details. Raw secrets are never stored, only a secret manager reference (secret_ref).
CREATE TABLE IF NOT EXISTS ops.connections (
    tenant_id            text NOT NULL REFERENCES ops.tenants(id),
    provider             text NOT NULL CHECK (provider IN ('google_ads','ga4','hubspot')),
    external_account_id  text NOT NULL,
    secret_ref           text,
    scope                text NOT NULL,
    status               text NOT NULL CHECK (status IN ('fixture_only','pending_approval','active','revoked','error')),
    created_at           timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, provider, external_account_id)
);

CREATE TABLE IF NOT EXISTS ops.sync_runs (
    run_id        bigserial PRIMARY KEY,
    tenant_id     text NOT NULL REFERENCES ops.tenants(id),
    source        text NOT NULL,
    window_start  date,
    window_end    date,
    cursor        text,
    status        text NOT NULL CHECK (status IN ('running','succeeded','failed')),
    rows_read     integer,
    rows_inserted integer,
    error_code    text,
    started_at    timestamptz NOT NULL DEFAULT now(),
    finished_at   timestamptz
);

CREATE TABLE IF NOT EXISTS ops.data_quality_checks (
    check_id      bigserial PRIMARY KEY,
    run_id        text NOT NULL,
    tenant_id     text NOT NULL REFERENCES ops.tenants(id),
    check_type    text NOT NULL CHECK (check_type IN ('schema','uniqueness','referential','freshness','accuracy','completeness','privacy')),
    check_name    text NOT NULL,
    failure_count integer NOT NULL,
    severity      text NOT NULL CHECK (severity IN ('info','warn','error')),
    sample_refs   text[] NOT NULL DEFAULT '{}',
    created_at    timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS ops.audit_events (
    event_id    bigserial PRIMARY KEY,
    actor_id    text NOT NULL,
    tenant_id   text REFERENCES ops.tenants(id),
    action      text NOT NULL,
    object_ref  text,
    created_at  timestamptz NOT NULL DEFAULT now()
);
