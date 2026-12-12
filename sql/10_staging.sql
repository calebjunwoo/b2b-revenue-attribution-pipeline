-- 10_staging.sql — RAW → STAGING (tenant = current_setting('rie.tenant_id'))
-- Deletes and rebuilds the tenant's rows in one transaction → the result is the same however many times it runs (idempotent).

DELETE FROM staging.attribution               WHERE tenant_id = current_setting('rie.tenant_id');
DELETE FROM staging.identity_matches          WHERE tenant_id = current_setting('rie.tenant_id');
DELETE FROM staging.funnel_stage_events       WHERE tenant_id = current_setting('rie.tenant_id');
DELETE FROM staging.contact_deal_associations WHERE tenant_id = current_setting('rie.tenant_id');
DELETE FROM staging.deals                     WHERE tenant_id = current_setting('rie.tenant_id');
DELETE FROM staging.persons                   WHERE tenant_id = current_setting('rie.tenant_id');
DELETE FROM staging.contacts                  WHERE tenant_id = current_setting('rie.tenant_id');
DELETE FROM staging.ga4_daily                 WHERE tenant_id = current_setting('rie.tenant_id');
DELETE FROM staging.ads_clicks                WHERE tenant_id = current_setting('rie.tenant_id');
DELETE FROM staging.ads_spend_daily           WHERE tenant_id = current_setting('rie.tenant_id');
DELETE FROM staging.ads_campaigns             WHERE tenant_id = current_setting('rie.tenant_id');

-- FX: global reference data. If several providers cover the same date and currency pair, the first by name wins (deterministic).
DELETE FROM staging.fx_rates;
INSERT INTO staging.fx_rates (rate_date, from_ccy, to_ccy, rate, provider)
SELECT DISTINCT ON (rate_date, from_ccy, to_ccy) rate_date, from_ccy, to_ccy, rate, provider
FROM raw.fx_rates
ORDER BY rate_date, from_ccy, to_ccy, provider;

-- Google Ads campaign dimension: uses the name from the latest date and fetch
INSERT INTO staging.ads_campaigns (tenant_id, ads_account_id, campaign_id, campaign_name, name_norm, account_currency, account_timezone)
SELECT DISTINCT ON (campaign_id) tenant_id, ads_account_id, campaign_id, campaign_name,
       staging.norm_text(campaign_name), account_currency, account_timezone
FROM raw.ads_campaign_daily
WHERE tenant_id = current_setting('rie.tenant_id')
ORDER BY campaign_id, date_local DESC, fetched_at DESC;

-- Daily ad spend: one row per (campaign, date) from the latest fetch
INSERT INTO staging.ads_spend_daily (tenant_id, ads_account_id, campaign_id, date_local, account_currency, account_timezone,
                                     cost, clicks, impressions, conversions_platform, fetched_at)
SELECT DISTINCT ON (campaign_id, date_local) tenant_id, ads_account_id, campaign_id, date_local, account_currency, account_timezone,
       cost_micros::numeric / 1000000, clicks, impressions, conversions, fetched_at
FROM raw.ads_campaign_daily
WHERE tenant_id = current_setting('rie.tenant_id')
ORDER BY campaign_id, date_local, fetched_at DESC;

-- Only click ID hashes go to staging
INSERT INTO staging.ads_clicks (tenant_id, ads_account_id, gclid_hash, campaign_id, click_date_local)
SELECT DISTINCT ON (staging.sha256_hex(btrim(gclid))) tenant_id, ads_account_id, staging.sha256_hex(btrim(gclid)), campaign_id, click_date_local
FROM raw.ads_click_view
WHERE tenant_id = current_setting('rie.tenant_id')
ORDER BY staging.sha256_hex(btrim(gclid)), fetched_at DESC, ads_account_id;

INSERT INTO staging.ga4_daily (tenant_id, property_id, date_local, session_source, session_medium, session_campaign,
                               sessions, key_events_generate_lead, subject_to_thresholding, requested_at, dims_key)
SELECT DISTINCT ON (property_id, date_local, dims_key) tenant_id, property_id, date_local,
       dimension_json->>'sessionSource', dimension_json->>'sessionMedium', dimension_json->>'sessionCampaignName',
       (metric_json->>'sessions')::int, coalesce((metric_json->>'keyEvents:generate_lead')::int, 0),
       coalesce((report_metadata->>'subject_to_thresholding')::boolean, false), requested_at, dims_key
FROM raw.ga4_reports
WHERE tenant_id = current_setting('rie.tenant_id') AND requested_report = 'daily_acquisition_v1'
ORDER BY property_id, date_local, dims_key, requested_at DESC;

-- Contacts: latest snapshot, archived excluded, merged into people by email hash (exact match only)
INSERT INTO staging.contacts (tenant_id, contact_id, portal_id, person_id, email_hash, created_at, lead_created_date_local,
                              lifecyclestage, mql_at, sql_at, utm_source, utm_medium, utm_campaign_norm,
                              gclid_hash, has_gclid, has_gbraid, hs_analytics_source, snapshot_updated_at)
WITH t AS (SELECT reporting_timezone AS tz FROM ops.tenants WHERE id = current_setting('rie.tenant_id')),
latest AS (
    SELECT DISTINCT ON (portal_id, contact_id) *
    FROM raw.hubspot_contacts
    WHERE tenant_id = current_setting('rie.tenant_id')
    ORDER BY portal_id, contact_id, updated_at DESC, fetched_at DESC
),
n AS (
    SELECT l.*,
           staging.sha256_hex(nullif(lower(btrim(l.props_json->>'email')), '')) AS email_hash,
           coalesce((l.props_json->>'createdate')::timestamptz, l.created_at) AS created_ts,
           nullif(btrim(l.props_json->>'hs_google_click_id'), '') AS gclid
    FROM latest l
    WHERE NOT l.archived
)
SELECT tenant_id, contact_id, portal_id,
       'P' || first_value(contact_id) OVER (PARTITION BY coalesce('e:' || email_hash, 'c:' || contact_id) ORDER BY created_ts, contact_id),
       email_hash, created_ts, (created_ts AT TIME ZONE (SELECT tz FROM t))::date,
       props_json->>'lifecyclestage',
       (props_json->>'hs_lifecyclestage_marketingqualifiedlead_date')::timestamptz,
       (props_json->>'hs_lifecyclestage_salesqualifiedlead_date')::timestamptz,
       staging.norm_text(props_json->>'utm_source'), staging.norm_text(props_json->>'utm_medium'),
       staging.norm_text(props_json->>'utm_campaign'),
       staging.sha256_hex(gclid), gclid IS NOT NULL,
       coalesce(nullif(btrim(props_json->>'gbraid'), ''), nullif(btrim(props_json->>'wbraid'), '')) IS NOT NULL,
       upper(nullif(btrim(props_json->>'hs_analytics_source'), '')),
       updated_at
FROM n;

INSERT INTO staging.persons (tenant_id, person_id, canonical_contact_id, contact_count, lead_created_at, lead_created_date_local,
                             mql_at, mql_date_local, sql_at, sql_date_local, lifecycle_rank)
WITH t AS (SELECT reporting_timezone AS tz FROM ops.tenants WHERE id = current_setting('rie.tenant_id'))
SELECT tenant_id, person_id, substr(person_id, 2)::bigint, count(*),
       min(created_at), (min(created_at) AT TIME ZONE (SELECT tz FROM t))::date,
       min(mql_at), (min(mql_at) AT TIME ZONE (SELECT tz FROM t))::date,
       min(sql_at), (min(sql_at) AT TIME ZONE (SELECT tz FROM t))::date,
       max(CASE lifecyclestage WHEN 'subscriber' THEN 1 WHEN 'lead' THEN 2 WHEN 'marketingqualifiedlead' THEN 3
                               WHEN 'salesqualifiedlead' THEN 4 WHEN 'opportunity' THEN 5 WHEN 'customer' THEN 6
                               WHEN 'evangelist' THEN 7 ELSE 0 END)
FROM staging.contacts
WHERE tenant_id = current_setting('rie.tenant_id')
GROUP BY tenant_id, person_id;

-- Deals: latest snapshot, archived excluded, converted to the base currency (rates on the create and close dates, by local date)
INSERT INTO staging.deals (tenant_id, deal_id, portal_id, amount, currency, pipeline, stage, created_at, created_date_local,
                           closed_at, closed_date_local, is_won, is_lost, is_new_business,
                           amount_base_at_create, fx_rate_at_create, amount_base_at_close, fx_rate_at_close, snapshot_updated_at)
WITH t AS (SELECT reporting_timezone AS tz, base_currency AS base FROM ops.tenants WHERE id = current_setting('rie.tenant_id')),
latest AS (
    SELECT DISTINCT ON (portal_id, deal_id) *
    FROM raw.hubspot_deals
    WHERE tenant_id = current_setting('rie.tenant_id')
    ORDER BY portal_id, deal_id, updated_at DESC, fetched_at DESC
),
d AS (
    SELECT l.*, upper(l.currency) AS ccy,
           (l.created_at AT TIME ZONE (SELECT tz FROM t))::date AS cdate,
           (l.closed_at  AT TIME ZONE (SELECT tz FROM t))::date AS kdate
    FROM latest l WHERE NOT l.archived
),
r AS (
    SELECT d.*,
           CASE WHEN d.ccy = (SELECT base FROM t) THEN 1::numeric ELSE fc.rate END AS rate_c,
           CASE WHEN d.kdate IS NULL THEN NULL WHEN d.ccy = (SELECT base FROM t) THEN 1::numeric ELSE fk.rate END AS rate_k
    FROM d
    LEFT JOIN staging.fx_rates fc ON fc.rate_date = d.cdate AND fc.from_ccy = d.ccy AND fc.to_ccy = (SELECT base FROM t)
    LEFT JOIN staging.fx_rates fk ON fk.rate_date = d.kdate AND fk.from_ccy = d.ccy AND fk.to_ccy = (SELECT base FROM t)
)
SELECT tenant_id, deal_id, portal_id, amount, ccy, pipeline, stage, created_at, cdate, closed_at, kdate,
       stage = 'closedwon', stage = 'closedlost', pipeline = 'default',
       round(amount * rate_c, 2), rate_c, round(amount * rate_k, 2), rate_k, updated_at
FROM r;

-- Only associations between existing (latest, non-archived) contacts and deals go down. The rest go to unmatched_pool.
INSERT INTO staging.contact_deal_associations (tenant_id, contact_id, deal_id, person_id, association_type_id, association_label)
SELECT a.tenant_id, a.contact_id, a.deal_id, c.person_id, a.association_type_id, a.association_label
FROM raw.hubspot_associations a
JOIN staging.contacts c ON c.tenant_id = a.tenant_id AND c.portal_id = a.portal_id AND c.contact_id = a.contact_id
JOIN staging.deals d    ON d.tenant_id = a.tenant_id AND d.portal_id = a.portal_id AND d.deal_id = a.deal_id
WHERE a.tenant_id = current_setting('rie.tenant_id');

-- Stage entry events (from HubSpot date properties; the change-history API is checked in W4)
INSERT INTO staging.funnel_stage_events (tenant_id, entity_ref, stage, entered_at, source, known_from)
SELECT p.tenant_id, 'person:' || p.person_id, s.stage, s.at, s.src, k.known_from
FROM staging.persons p
JOIN LATERAL (SELECT max(snapshot_updated_at) AS known_from FROM staging.contacts c
              WHERE c.tenant_id = p.tenant_id AND c.person_id = p.person_id) k ON true
CROSS JOIN LATERAL (VALUES ('lead', p.lead_created_at, 'hubspot:createdate'),
                           ('mql', p.mql_at, 'hubspot:hs_lifecyclestage_marketingqualifiedlead_date'),
                           ('sql', p.sql_at, 'hubspot:hs_lifecyclestage_salesqualifiedlead_date')) AS s(stage, at, src)
WHERE p.tenant_id = current_setting('rie.tenant_id') AND s.at IS NOT NULL
UNION ALL
SELECT d.tenant_id, 'deal:' || d.deal_id, s.stage, s.at, s.src, d.snapshot_updated_at
FROM staging.deals d
CROSS JOIN LATERAL (VALUES ('opportunity_created', d.created_at, 'hubspot:createdate'),
                           (CASE WHEN d.is_won THEN 'closedwon' WHEN d.is_lost THEN 'closedlost' END, d.closed_at, 'hubspot:closedate')) AS s(stage, at, src)
WHERE d.tenant_id = current_setting('rie.tenant_id') AND s.at IS NOT NULL AND s.stage IS NOT NULL;
