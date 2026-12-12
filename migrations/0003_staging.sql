-- 0003: STAGING layer: latest snapshot selection, normalization, hashing, person-level merging and deterministic match results.
-- Every table puts tenant_id first in its PK (tenant isolation). transform deletes and rebuilds per tenant.

-- Text normalization: collapse whitespace → trim → lowercase; empty string becomes NULL
CREATE OR REPLACE FUNCTION staging.norm_text(x text) RETURNS text
LANGUAGE sql IMMUTABLE AS $$
    SELECT nullif(lower(btrim(regexp_replace(x, '\s+', ' ', 'g'))), '')
$$;

CREATE OR REPLACE FUNCTION staging.sha256_hex(x text) RETURNS text
LANGUAGE sql IMMUTABLE AS $$
    SELECT CASE WHEN x IS NULL THEN NULL ELSE encode(sha256(convert_to(x, 'UTF8')), 'hex') END
$$;

-- utm_medium/utm_source → channel (data_dictionary.md §5.2)
CREATE OR REPLACE FUNCTION staging.classify_channel(medium text, source text) RETURNS text
LANGUAGE sql IMMUTABLE AS $$
    SELECT CASE
        WHEN staging.norm_text(medium) IN ('cpc','ppc','paid_search','paidsearch') THEN 'paid_search'
        WHEN staging.norm_text(medium) IN ('email','newsletter') THEN 'email'
        WHEN staging.norm_text(medium) IN ('paid_social','paidsocial') THEN 'paid_social'
        WHEN staging.norm_text(medium) IN ('social','organic_social') THEN 'organic_social'
        WHEN staging.norm_text(medium) = 'referral' THEN 'referral'
        WHEN staging.norm_text(medium) = 'organic' THEN 'organic_search'
        WHEN staging.norm_text(medium) IS NOT NULL OR staging.norm_text(source) IS NOT NULL THEN 'other'
        ELSE NULL
    END
$$;

CREATE TABLE IF NOT EXISTS staging.fx_rates (
    rate_date date NOT NULL, from_ccy char(3) NOT NULL, to_ccy char(3) NOT NULL,
    rate numeric(18,6) NOT NULL, provider text NOT NULL,
    PRIMARY KEY (rate_date, from_ccy, to_ccy)
);

CREATE TABLE IF NOT EXISTS staging.ads_campaigns (
    tenant_id text NOT NULL, ads_account_id text NOT NULL, campaign_id text NOT NULL,
    campaign_name text NOT NULL, name_norm text NOT NULL,
    account_currency char(3) NOT NULL, account_timezone text NOT NULL,
    PRIMARY KEY (tenant_id, campaign_id),
    UNIQUE (tenant_id, name_norm)
);

CREATE TABLE IF NOT EXISTS staging.ads_spend_daily (
    tenant_id text NOT NULL, ads_account_id text NOT NULL, campaign_id text NOT NULL,
    date_local date NOT NULL, account_currency char(3) NOT NULL, account_timezone text NOT NULL,
    cost numeric(18,6) NOT NULL, clicks integer NOT NULL, impressions integer NOT NULL,
    conversions_platform numeric(14,2) NOT NULL, fetched_at timestamptz NOT NULL,
    PRIMARY KEY (tenant_id, campaign_id, date_local),
    FOREIGN KEY (tenant_id, campaign_id) REFERENCES staging.ads_campaigns (tenant_id, campaign_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS staging.ads_clicks (
    tenant_id text NOT NULL, ads_account_id text NOT NULL, gclid_hash text NOT NULL,
    campaign_id text NOT NULL, click_date_local date NOT NULL,
    PRIMARY KEY (tenant_id, gclid_hash),
    FOREIGN KEY (tenant_id, campaign_id) REFERENCES staging.ads_campaigns (tenant_id, campaign_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS staging.ga4_daily (
    tenant_id text NOT NULL, property_id text NOT NULL, date_local date NOT NULL,
    session_source text, session_medium text, session_campaign text,
    sessions integer NOT NULL, key_events_generate_lead integer NOT NULL,
    subject_to_thresholding boolean NOT NULL, requested_at timestamptz NOT NULL, dims_key text NOT NULL,
    PRIMARY KEY (tenant_id, property_id, date_local, dims_key)
);

CREATE TABLE IF NOT EXISTS staging.contacts (
    tenant_id text NOT NULL, contact_id bigint NOT NULL, portal_id bigint NOT NULL,
    person_id text NOT NULL,
    email_hash text,                        -- sha256(lower(trim(email))). Raw emails are not kept in staging
    created_at timestamptz NOT NULL, lead_created_date_local date NOT NULL,
    lifecyclestage text, mql_at timestamptz, sql_at timestamptz,
    utm_source text, utm_medium text, utm_campaign_norm text,
    gclid_hash text, has_gclid boolean NOT NULL, has_gbraid boolean NOT NULL,
    hs_analytics_source text, snapshot_updated_at timestamptz NOT NULL,
    PRIMARY KEY (tenant_id, contact_id)
);

CREATE TABLE IF NOT EXISTS staging.persons (
    tenant_id text NOT NULL, person_id text NOT NULL, canonical_contact_id bigint NOT NULL,
    contact_count integer NOT NULL, lead_created_at timestamptz NOT NULL, lead_created_date_local date NOT NULL,
    mql_at timestamptz, mql_date_local date, sql_at timestamptz, sql_date_local date,
    lifecycle_rank integer NOT NULL,
    PRIMARY KEY (tenant_id, person_id)
);

CREATE TABLE IF NOT EXISTS staging.deals (
    tenant_id text NOT NULL, deal_id bigint NOT NULL, portal_id bigint NOT NULL,
    amount numeric(18,2), currency char(3), pipeline text NOT NULL, stage text NOT NULL,
    created_at timestamptz NOT NULL, created_date_local date NOT NULL,
    closed_at timestamptz, closed_date_local date,
    is_won boolean NOT NULL, is_lost boolean NOT NULL, is_new_business boolean NOT NULL,
    amount_base_at_create numeric(18,2), fx_rate_at_create numeric(18,6),
    amount_base_at_close numeric(18,2), fx_rate_at_close numeric(18,6),
    snapshot_updated_at timestamptz NOT NULL,
    PRIMARY KEY (tenant_id, deal_id)
);

-- Referential integrity enforced: only existing contacts/deals can be linked
CREATE TABLE IF NOT EXISTS staging.contact_deal_associations (
    tenant_id text NOT NULL, contact_id bigint NOT NULL, deal_id bigint NOT NULL,
    person_id text NOT NULL, association_type_id integer NOT NULL, association_label text,
    PRIMARY KEY (tenant_id, contact_id, deal_id, association_type_id),
    FOREIGN KEY (tenant_id, contact_id) REFERENCES staging.contacts (tenant_id, contact_id) ON DELETE CASCADE,
    FOREIGN KEY (tenant_id, deal_id) REFERENCES staging.deals (tenant_id, deal_id) ON DELETE CASCADE,
    FOREIGN KEY (tenant_id, person_id) REFERENCES staging.persons (tenant_id, person_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS staging.funnel_stage_events (
    tenant_id text NOT NULL, entity_ref text NOT NULL, stage text NOT NULL,
    entered_at timestamptz NOT NULL, source text NOT NULL, known_from timestamptz NOT NULL,
    PRIMARY KEY (tenant_id, entity_ref, stage)
);

-- Match evidence. In the MVP every method is deterministic (inferred is not allowed → CHECK)
CREATE TABLE IF NOT EXISTS staging.identity_matches (
    tenant_id text NOT NULL, source_ref text NOT NULL, target_ref text NOT NULL,
    method text NOT NULL CHECK (method IN ('gclid_click_view','utm_campaign_name','utm_campaign_id',
                                           'utm_channel','utm_paid_unmatched','gbraid_present','hs_original_source',
                                           'email_hash_dedupe','crm_association')),
    match_kind text NOT NULL CHECK (match_kind = 'deterministic'),
    evidence_ref text NOT NULL,
    confidence text NOT NULL CHECK (confidence IN ('direct','declared','aggregate_only')),
    PRIMARY KEY (tenant_id, source_ref, target_ref, method)
);

-- Attribution results (three levels: contact / person / deal)
CREATE TABLE IF NOT EXISTS staging.attribution (
    tenant_id text NOT NULL,
    entity_type text NOT NULL CHECK (entity_type IN ('contact','person','deal')),
    entity_id text NOT NULL,
    status text NOT NULL CHECK (status IN ('attributed','unknown','conflicted')),
    confidence_level text NOT NULL CHECK (confidence_level IN ('direct','declared','aggregate_only','unknown')),
    channel text, campaign_id text, attribution_key text, reason text,
    model text NOT NULL,
    PRIMARY KEY (tenant_id, entity_type, entity_id),
    CHECK ((status = 'attributed') = (confidence_level <> 'unknown')),
    CHECK (status = 'attributed' OR (campaign_id IS NULL AND channel IS NULL)),
    CHECK (campaign_id IS NULL OR confidence_level IN ('direct','declared'))
);
