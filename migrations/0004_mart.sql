-- 0004: MART layer for the dashboard and KPIs. Every numeric row carries its basis (date_basis), sources, currency and completeness.
CREATE TABLE IF NOT EXISTS mart.reporting_periods (
    tenant_id text NOT NULL, period_label text NOT NULL,
    period_start date NOT NULL, period_end date NOT NULL,
    is_partial boolean NOT NULL,
    PRIMARY KEY (tenant_id, period_label)
);

CREATE TABLE IF NOT EXISTS mart.spend_daily (
    tenant_id text NOT NULL, ads_account_id text NOT NULL, campaign_id text NOT NULL,
    date_local date NOT NULL, account_timezone text NOT NULL,
    account_currency char(3) NOT NULL, cost numeric(18,6) NOT NULL,
    base_currency char(3) NOT NULL, fx_rate numeric(18,6), spend_base numeric(18,2),
    clicks integer NOT NULL, impressions integer NOT NULL, conversions_platform numeric(14,2) NOT NULL,
    date_basis text NOT NULL DEFAULT 'ads_account_local_date',
    source_system text NOT NULL DEFAULT 'google_ads',
    PRIMARY KEY (tenant_id, campaign_id, date_local)
);

CREATE TABLE IF NOT EXISTS mart.lead_funnel (
    tenant_id text NOT NULL, person_id text NOT NULL,
    lead_created_date_local date NOT NULL, lead_cohort_month text NOT NULL,
    mql_date_local date, sql_date_local date,
    status text NOT NULL, confidence_level text NOT NULL, channel text, campaign_id text, reason text,
    model text NOT NULL,
    PRIMARY KEY (tenant_id, person_id)
);

CREATE TABLE IF NOT EXISTS mart.deal_revenue (
    tenant_id text NOT NULL, deal_id bigint NOT NULL, pipeline text NOT NULL, stage text NOT NULL,
    is_new_business boolean NOT NULL, is_won boolean NOT NULL, is_lost boolean NOT NULL,
    created_date_local date NOT NULL, closed_date_local date,
    amount numeric(18,2), currency char(3), base_currency char(3) NOT NULL,
    amount_base_at_create numeric(18,2), amount_base_at_close numeric(18,2),
    associated_person_count integer NOT NULL,
    status text NOT NULL, confidence_level text NOT NULL, channel text, campaign_id text, reason text,
    model text NOT NULL,
    PRIMARY KEY (tenant_id, deal_id)
);

CREATE TABLE IF NOT EXISTS mart.funnel_cohorts (
    tenant_id text NOT NULL, cohort_month text NOT NULL,
    channel text NOT NULL, campaign_id text NOT NULL, confidence_level text NOT NULL,
    leads integer NOT NULL, mqls integer NOT NULL, sqls integer NOT NULL,
    opportunities integer NOT NULL, won_deals integer NOT NULL, won_revenue_base numeric(18,2) NOT NULL,
    base_currency char(3) NOT NULL,
    date_basis text NOT NULL DEFAULT 'lead_created (cohort); stages = ever reached by cutoff',
    PRIMARY KEY (tenant_id, cohort_month, channel, campaign_id, confidence_level)
);

CREATE TABLE IF NOT EXISTS mart.match_coverage (
    tenant_id text NOT NULL, entity_type text NOT NULL, metric text NOT NULL,
    numerator integer NOT NULL, denominator integer NOT NULL, rate numeric(6,4),
    PRIMARY KEY (tenant_id, entity_type, metric)
);

CREATE TABLE IF NOT EXISTS mart.unmatched_pool (
    tenant_id text NOT NULL, entity_ref text NOT NULL, reason text NOT NULL, detail text,
    PRIMARY KEY (tenant_id, entity_ref, reason)
);

CREATE TABLE IF NOT EXISTS mart.kpi_results (
    tenant_id text NOT NULL, period_label text NOT NULL, period_start date NOT NULL, period_end date NOT NULL,
    kpi_order integer NOT NULL, kpi_name text NOT NULL,
    value numeric(20,4),                     -- NULL = cannot be calculated (not the same as 0)
    unit text NOT NULL CHECK (unit IN ('currency','count','ratio','currency_per_count')),
    currency char(3),
    date_basis text NOT NULL,
    source_systems text[] NOT NULL CHECK (cardinality(source_systems) > 0),
    model text,
    completeness numeric(6,4) NOT NULL CHECK (completeness BETWEEN 0 AND 1),
    join_coverage numeric(6,4) CHECK (join_coverage BETWEEN 0 AND 1),
    numerator numeric(20,4), denominator numeric(20,4),
    warnings text[] NOT NULL DEFAULT '{}',
    sql_ref text NOT NULL,
    computed_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, period_label, kpi_name),
    CHECK ((unit IN ('currency','currency_per_count')) = (currency IS NOT NULL))
);
