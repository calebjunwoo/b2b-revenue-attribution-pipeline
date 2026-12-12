# ERD — Revenue Intelligence Engine (W2 schema)

Every business table has `tenant_id` as the first PK column. Raw tables include a snapshot key (such as fetch time) in the PK,
staging has one row per source ID, and contact↔deal associations enforce referential integrity through FKs.
`raw.fx_rates` / `staging.fx_rates` are reference data shared across tenants.

```mermaid
erDiagram
    OPS_TENANTS ||--o{ OPS_CONNECTIONS : has
    OPS_TENANTS ||--o{ OPS_SYNC_RUNS : logs
    OPS_TENANTS ||--o{ OPS_DATA_QUALITY_CHECKS : gates
    OPS_TENANTS ||--o{ RAW_ADS_CAMPAIGN_DAILY : owns
    OPS_TENANTS ||--o{ RAW_ADS_CLICK_VIEW : owns
    OPS_TENANTS ||--o{ RAW_GA4_REPORTS : owns
    OPS_TENANTS ||--o{ RAW_HUBSPOT_CONTACTS : owns
    OPS_TENANTS ||--o{ RAW_HUBSPOT_DEALS : owns
    OPS_TENANTS ||--o{ RAW_HUBSPOT_ASSOCIATIONS : owns

    RAW_ADS_CAMPAIGN_DAILY }o--|| STG_ADS_CAMPAIGNS : "latest name"
    STG_ADS_CAMPAIGNS ||--o{ STG_ADS_SPEND_DAILY : "FK campaign"
    STG_ADS_CAMPAIGNS ||--o{ STG_ADS_CLICKS : "FK campaign"
    RAW_ADS_CLICK_VIEW ||--|| STG_ADS_CLICKS : "gclid -> sha256"
    RAW_GA4_REPORTS }o--|| STG_GA4_DAILY : "latest request"
    RAW_HUBSPOT_CONTACTS }o--|| STG_CONTACTS : "latest snapshot, not archived"
    RAW_HUBSPOT_DEALS }o--|| STG_DEALS : "latest snapshot, not archived"
    STG_PERSONS ||--|{ STG_CONTACTS : "email_hash merge"
    STG_CONTACTS ||--o{ STG_CONTACT_DEAL_ASSOC : "FK contact"
    STG_DEALS ||--o{ STG_CONTACT_DEAL_ASSOC : "FK deal"
    STG_PERSONS ||--o{ STG_CONTACT_DEAL_ASSOC : "FK person"
    STG_FX_RATES ||--o{ STG_DEALS : "fx at create/close"
    STG_CONTACTS ||--o{ STG_IDENTITY_MATCHES : evidence
    STG_CONTACTS ||--|| STG_ATTRIBUTION : "entity_type=contact"
    STG_PERSONS ||--|| STG_ATTRIBUTION : "entity_type=person"
    STG_DEALS ||--|| STG_ATTRIBUTION : "entity_type=deal"
    STG_PERSONS ||--o{ STG_FUNNEL_STAGE_EVENTS : "lead/mql/sql"

    STG_ADS_SPEND_DAILY ||--|| MART_SPEND_DAILY : "fx -> base"
    STG_PERSONS ||--|| MART_LEAD_FUNNEL : "+attribution"
    STG_DEALS ||--|| MART_DEAL_REVENUE : "+attribution"
    MART_LEAD_FUNNEL }o--o{ MART_FUNNEL_COHORTS : "cohort x channel x campaign"
    MART_DEAL_REVENUE }o--o{ MART_FUNNEL_COHORTS : "via associations"
    MART_REPORTING_PERIODS ||--o{ MART_KPI_RESULTS : "20 KPI per period"
    MART_SPEND_DAILY }o--o{ MART_KPI_RESULTS : spend
    MART_LEAD_FUNNEL }o--o{ MART_KPI_RESULTS : leads
    MART_DEAL_REVENUE }o--o{ MART_KPI_RESULTS : deals
    STG_ATTRIBUTION }o--o{ MART_UNMATCHED_POOL : "unknown/conflicted"
    RAW_HUBSPOT_ASSOCIATIONS }o--o{ MART_UNMATCHED_POOL : "orphan/archived refs"

    OPS_TENANTS {
        text id PK
        char base_currency
        text reporting_timezone
    }
    OPS_CONNECTIONS {
        text tenant_id PK
        text provider PK
        text external_account_id PK
        text secret_ref
        text scope
        text status
    }
    OPS_SYNC_RUNS {
        bigint run_id PK
        text tenant_id
        text source
        text cursor
        text status
        int rows_read
        int rows_inserted
    }
    OPS_DATA_QUALITY_CHECKS {
        bigint check_id PK
        text run_id
        text check_type
        text check_name
        int failure_count
        text severity
    }
    RAW_ADS_CAMPAIGN_DAILY {
        text tenant_id PK
        text ads_account_id PK
        text campaign_id PK
        date date_local PK
        timestamptz fetched_at PK
        bigint cost_micros
        char account_currency
        text account_timezone
    }
    RAW_ADS_CLICK_VIEW {
        text tenant_id PK
        text ads_account_id PK
        text gclid PK
        text campaign_id
        date click_date_local
    }
    RAW_GA4_REPORTS {
        text tenant_id PK
        text property_id PK
        date date_local PK
        text dims_key PK
        timestamptz requested_at PK
        jsonb metric_json
        jsonb report_metadata
    }
    RAW_HUBSPOT_CONTACTS {
        text tenant_id PK
        bigint portal_id PK
        bigint contact_id PK
        timestamptz updated_at PK
        jsonb props_json
        bool archived
    }
    RAW_HUBSPOT_DEALS {
        text tenant_id PK
        bigint portal_id PK
        bigint deal_id PK
        timestamptz updated_at PK
        numeric amount
        char currency
        text pipeline
        text stage
    }
    RAW_HUBSPOT_ASSOCIATIONS {
        text tenant_id PK
        bigint contact_id PK
        bigint deal_id PK
        int association_type_id PK
    }
    STG_ADS_CAMPAIGNS {
        text tenant_id PK
        text campaign_id PK
        text name_norm UK
    }
    STG_ADS_SPEND_DAILY {
        text tenant_id PK
        text campaign_id PK
        date date_local PK
        numeric cost
    }
    STG_ADS_CLICKS {
        text tenant_id PK
        text gclid_hash PK
        text campaign_id FK
    }
    STG_GA4_DAILY {
        text tenant_id PK
        date date_local PK
        text dims_key PK
        int sessions
        bool subject_to_thresholding
    }
    STG_CONTACTS {
        text tenant_id PK
        bigint contact_id PK
        text person_id FK
        text email_hash
        text gclid_hash
        text utm_campaign_norm
    }
    STG_PERSONS {
        text tenant_id PK
        text person_id PK
        int contact_count
        date lead_created_date_local
        date mql_date_local
        date sql_date_local
    }
    STG_DEALS {
        text tenant_id PK
        bigint deal_id PK
        numeric amount_base_at_create
        numeric amount_base_at_close
        bool is_new_business
    }
    STG_CONTACT_DEAL_ASSOC {
        text tenant_id PK
        bigint contact_id PK
        bigint deal_id PK
        text person_id FK
    }
    STG_IDENTITY_MATCHES {
        text tenant_id PK
        text source_ref PK
        text target_ref PK
        text method PK
        text confidence
    }
    STG_ATTRIBUTION {
        text tenant_id PK
        text entity_type PK
        text entity_id PK
        text status
        text confidence_level
        text campaign_id
        text reason
    }
    STG_FUNNEL_STAGE_EVENTS {
        text tenant_id PK
        text entity_ref PK
        text stage PK
        timestamptz entered_at
    }
    STG_FX_RATES {
        date rate_date PK
        char from_ccy PK
        char to_ccy PK
        numeric rate
    }
    MART_SPEND_DAILY {
        text tenant_id PK
        text campaign_id PK
        date date_local PK
        numeric spend_base
    }
    MART_LEAD_FUNNEL {
        text tenant_id PK
        text person_id PK
        text lead_cohort_month
        text confidence_level
    }
    MART_DEAL_REVENUE {
        text tenant_id PK
        bigint deal_id PK
        numeric amount_base_at_close
        text confidence_level
    }
    MART_FUNNEL_COHORTS {
        text tenant_id PK
        text cohort_month PK
        text channel PK
        text campaign_id PK
        text confidence_level PK
    }
    MART_REPORTING_PERIODS {
        text tenant_id PK
        text period_label PK
        date period_start
        date period_end
    }
    MART_KPI_RESULTS {
        text tenant_id PK
        text period_label PK
        text kpi_name PK
        numeric value
        text date_basis
        text_array source_systems
        numeric completeness
        numeric join_coverage
    }
    MART_UNMATCHED_POOL {
        text tenant_id PK
        text entity_ref PK
        text reason PK
    }
```

Data flow by layer: `rie/load.py` (fixture → raw, `ON CONFLICT DO NOTHING`) → `sql/10_staging.sql` → `sql/20_matching.sql`
→ `sql/30_mart.sql` → `sql/40_kpis.sql` → `sql/50_quality.sql`. Transforms delete and rebuild per tenant in a single transaction.
