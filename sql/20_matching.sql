-- 20_matching.sql — deterministic matching only (model = 'deterministic_v1')
-- Rules: data_dictionary.md §6. No probabilistic or similarity matching. Unclear → unknown, contradictory → conflicted.

-- ---------------------------------------------------------------- contact-level evidence
DROP TABLE IF EXISTS _contact_ev;
CREATE TEMP TABLE _contact_ev ON COMMIT DROP AS
WITH c AS (SELECT * FROM staging.contacts WHERE tenant_id = current_setting('rie.tenant_id')),
click AS (
    SELECT c.contact_id, k.campaign_id
    FROM c JOIN staging.ads_clicks k ON k.tenant_id = c.tenant_id AND k.gclid_hash = c.gclid_hash
),
utm AS (
    SELECT c.contact_id, ac.campaign_id,
           CASE WHEN c.utm_campaign_norm = ac.campaign_id THEN 'utm_campaign_id' ELSE 'utm_campaign_name' END AS method
    FROM c JOIN staging.ads_campaigns ac
      ON ac.tenant_id = c.tenant_id AND (c.utm_campaign_norm = ac.name_norm OR c.utm_campaign_norm = ac.campaign_id)
)
SELECT c.tenant_id, c.contact_id, c.person_id, c.has_gclid, c.has_gbraid, c.hs_analytics_source, c.utm_campaign_norm, c.utm_medium,
       c.gclid_hash, c.email_hash,
       cl.campaign_id AS click_campaign,
       u.campaign_id  AS utm_campaign, u.method AS utm_method,
       staging.classify_channel(c.utm_medium, c.utm_source) AS utm_channel
FROM c LEFT JOIN click cl USING (contact_id) LEFT JOIN utm u USING (contact_id);

DROP TABLE IF EXISTS _contact_keys;
CREATE TEMP TABLE _contact_keys ON COMMIT DROP AS
SELECT e.*,
       CASE WHEN click_campaign IS NOT NULL THEN 'paid_search|' || click_campaign END AS click_key,
       CASE WHEN utm_campaign IS NOT NULL THEN 'paid_search|' || utm_campaign
            WHEN utm_channel IS NOT NULL AND utm_channel <> 'paid_search' THEN utm_channel || '|utm:' || coalesce(utm_campaign_norm, '')
       END AS utm_key,
       coalesce(utm_channel = 'paid_search' AND utm_campaign IS NULL, false) AS agg_utm,
       has_gbraid AS agg_gbraid,
       coalesce(hs_analytics_source = 'PAID_SEARCH', false) AS agg_hs
FROM _contact_ev e;

INSERT INTO staging.attribution (tenant_id, entity_type, entity_id, status, confidence_level, channel, campaign_id, attribution_key, reason, model)
SELECT tenant_id, 'contact', contact_id::text, x.status, x.level,
       CASE WHEN x.status = 'attributed' THEN split_part(x.key, '|', 1) END,
       CASE WHEN x.status = 'attributed' AND x.level IN ('direct','declared')
             AND split_part(x.key, '|', 2) <> '' AND split_part(x.key, '|', 2) NOT LIKE 'utm:%'
            THEN split_part(x.key, '|', 2) END,
       x.key, x.reason, 'deterministic_v1'
FROM _contact_keys k
CROSS JOIN LATERAL (
    SELECT * FROM (VALUES (
        CASE WHEN click_key IS NOT NULL AND utm_key IS NOT NULL AND click_key <> utm_key THEN 'conflicted'
             WHEN click_key IS NOT NULL OR utm_key IS NOT NULL OR agg_utm OR agg_gbraid OR agg_hs THEN 'attributed'
             ELSE 'unknown' END,
        CASE WHEN click_key IS NOT NULL AND utm_key IS NOT NULL AND click_key <> utm_key THEN 'unknown'
             WHEN click_key IS NOT NULL THEN 'direct'
             WHEN utm_key IS NOT NULL THEN 'declared'
             WHEN agg_utm OR agg_gbraid OR agg_hs THEN 'aggregate_only'
             ELSE 'unknown' END,
        CASE WHEN click_key IS NOT NULL AND utm_key IS NOT NULL AND click_key <> utm_key THEN NULL
             WHEN click_key IS NOT NULL THEN click_key
             WHEN utm_key IS NOT NULL THEN utm_key
             WHEN agg_utm OR agg_gbraid OR agg_hs THEN 'paid_search|'
        END,
        CASE WHEN click_key IS NOT NULL AND utm_key IS NOT NULL AND click_key <> utm_key THEN 'click_vs_utm_conflict'
             WHEN click_key IS NOT NULL OR utm_key IS NOT NULL OR agg_utm OR agg_gbraid OR agg_hs THEN NULL
             WHEN has_gclid THEN 'gclid_not_in_click_view'
             ELSE 'no_tracking_evidence' END
    )) AS v(status, level, key, reason)
) x;

-- Evidence ledger (which field linked to which target)
INSERT INTO staging.identity_matches (tenant_id, source_ref, target_ref, method, match_kind, evidence_ref, confidence)
SELECT tenant_id, 'contact:' || contact_id, 'campaign:' || click_campaign, 'gclid_click_view', 'deterministic',
       'ads_click_view:sha256:' || left(gclid_hash, 16), 'direct'
FROM _contact_keys WHERE click_campaign IS NOT NULL
UNION ALL
SELECT tenant_id, 'contact:' || contact_id, 'campaign:' || utm_campaign, utm_method, 'deterministic',
       'hubspot:utm_campaign=' || utm_campaign_norm, 'declared'
FROM _contact_keys WHERE utm_campaign IS NOT NULL
UNION ALL
SELECT tenant_id, 'contact:' || contact_id, 'channel:' || utm_channel, 'utm_channel', 'deterministic',
       'hubspot:utm_medium=' || coalesce(utm_medium, '(null)'), 'declared'
FROM _contact_keys WHERE utm_campaign IS NULL AND utm_channel IS NOT NULL AND utm_channel <> 'paid_search'
UNION ALL
SELECT tenant_id, 'contact:' || contact_id, 'channel:paid_search', 'utm_paid_unmatched', 'deterministic',
       'hubspot:utm_campaign=' || coalesce(utm_campaign_norm, '(null)'), 'aggregate_only'
FROM _contact_keys WHERE agg_utm
UNION ALL
SELECT tenant_id, 'contact:' || contact_id, 'channel:paid_search', 'gbraid_present', 'deterministic', 'hubspot:gbraid/wbraid', 'aggregate_only'
FROM _contact_keys WHERE agg_gbraid
UNION ALL
SELECT tenant_id, 'contact:' || contact_id, 'channel:paid_search', 'hs_original_source', 'deterministic',
       'hubspot:hs_analytics_source=PAID_SEARCH', 'aggregate_only'
FROM _contact_keys WHERE agg_hs
UNION ALL
SELECT c.tenant_id, 'contact:' || c.contact_id, 'person:' || c.person_id, 'email_hash_dedupe', 'deterministic',
       'email_sha256:' || left(c.email_hash, 12), 'direct'
FROM staging.contacts c JOIN staging.persons p ON p.tenant_id = c.tenant_id AND p.person_id = c.person_id
WHERE c.tenant_id = current_setting('rie.tenant_id') AND p.contact_count > 1
UNION ALL
SELECT DISTINCT a.tenant_id, 'deal:' || a.deal_id, 'person:' || a.person_id, 'crm_association', 'deterministic',
       'hubspot:association_type=' || a.association_type_id, 'direct'
FROM staging.contact_deal_associations a WHERE a.tenant_id = current_setting('rie.tenant_id');

-- ---------------------------------------------------------------- person-level merge
INSERT INTO staging.attribution (tenant_id, entity_type, entity_id, status, confidence_level, channel, campaign_id, attribution_key, reason, model)
WITH ca AS (
    SELECT c.person_id, a.*
    FROM staging.attribution a
    JOIN staging.contacts c ON c.tenant_id = a.tenant_id AND c.contact_id::text = a.entity_id
    WHERE a.tenant_id = current_setting('rie.tenant_id') AND a.entity_type = 'contact'
),
g AS (
    SELECT person_id,
           bool_or(status = 'conflicted') AS any_conf,
           count(DISTINCT attribution_key) FILTER (WHERE confidence_level IN ('direct','declared')) AS n_keys,
           min(attribution_key) FILTER (WHERE confidence_level IN ('direct','declared')) AS the_key,
           bool_or(confidence_level = 'direct') AS any_direct,
           bool_or(confidence_level = 'aggregate_only') AS any_agg,
           bool_or(reason = 'gclid_not_in_click_view') AS any_gclid_unverified
    FROM ca GROUP BY person_id
)
SELECT current_setting('rie.tenant_id'), 'person', person_id, x.status, x.level,
       CASE WHEN x.status = 'attributed' THEN split_part(x.key, '|', 1) END,
       CASE WHEN x.level IN ('direct','declared') AND split_part(x.key, '|', 2) <> '' AND split_part(x.key, '|', 2) NOT LIKE 'utm:%'
            THEN split_part(x.key, '|', 2) END,
       x.key, x.reason, 'deterministic_v1'
FROM g CROSS JOIN LATERAL (
    SELECT * FROM (VALUES (
        CASE WHEN any_conf OR n_keys > 1 THEN 'conflicted' WHEN n_keys = 1 OR any_agg THEN 'attributed' ELSE 'unknown' END,
        CASE WHEN any_conf OR n_keys > 1 THEN 'unknown' WHEN n_keys = 1 AND any_direct THEN 'direct' WHEN n_keys = 1 THEN 'declared'
             WHEN any_agg THEN 'aggregate_only' ELSE 'unknown' END,
        CASE WHEN any_conf OR n_keys > 1 THEN NULL WHEN n_keys = 1 THEN the_key WHEN any_agg THEN 'paid_search|' END,
        CASE WHEN any_conf THEN 'contact_level_conflict' WHEN n_keys > 1 THEN 'duplicate_contacts_disagree'
             WHEN n_keys = 1 OR any_agg THEN NULL WHEN any_gclid_unverified THEN 'gclid_not_in_click_view'
             ELSE 'no_tracking_evidence' END
    )) AS v(status, level, key, reason)
) x;

-- ---------------------------------------------------------------- deal level (follows associations from person → deal)
INSERT INTO staging.attribution (tenant_id, entity_type, entity_id, status, confidence_level, channel, campaign_id, attribution_key, reason, model)
WITH ap AS (
    SELECT DISTINCT deal_id, person_id FROM staging.contact_deal_associations WHERE tenant_id = current_setting('rie.tenant_id')
),
pa AS (
    SELECT ap.deal_id, a.*
    FROM ap JOIN staging.attribution a
      ON a.tenant_id = current_setting('rie.tenant_id') AND a.entity_type = 'person' AND a.entity_id = ap.person_id
),
g AS (
    SELECT deal_id, count(*) AS n_persons,
           bool_or(status = 'conflicted') AS any_conf,
           count(DISTINCT attribution_key) FILTER (WHERE confidence_level IN ('direct','declared')) AS n_keys,
           min(attribution_key) FILTER (WHERE confidence_level IN ('direct','declared')) AS the_key,
           bool_or(confidence_level = 'direct') AS any_direct,
           bool_or(confidence_level = 'aggregate_only') AS any_agg
    FROM pa GROUP BY deal_id
),
d AS (
    SELECT d.deal_id, coalesce(g.n_persons, 0) AS n_persons, coalesce(g.any_conf, false) AS any_conf, coalesce(g.n_keys, 0) AS n_keys,
           g.the_key, coalesce(g.any_direct, false) AS any_direct, coalesce(g.any_agg, false) AS any_agg
    FROM staging.deals d LEFT JOIN g USING (deal_id)
    WHERE d.tenant_id = current_setting('rie.tenant_id')
)
SELECT current_setting('rie.tenant_id'), 'deal', deal_id::text, x.status, x.level,
       CASE WHEN x.status = 'attributed' THEN split_part(x.key, '|', 1) END,
       CASE WHEN x.level IN ('direct','declared') AND split_part(x.key, '|', 2) <> '' AND split_part(x.key, '|', 2) NOT LIKE 'utm:%'
            THEN split_part(x.key, '|', 2) END,
       x.key, x.reason, 'deterministic_v1'
FROM d CROSS JOIN LATERAL (
    SELECT * FROM (VALUES (
        CASE WHEN n_persons = 0 THEN 'unknown' WHEN any_conf OR n_keys > 1 THEN 'conflicted'
             WHEN n_keys = 1 OR any_agg THEN 'attributed' ELSE 'unknown' END,
        CASE WHEN n_persons = 0 OR any_conf OR n_keys > 1 THEN 'unknown' WHEN n_keys = 1 AND any_direct THEN 'direct'
             WHEN n_keys = 1 THEN 'declared' WHEN any_agg THEN 'aggregate_only' ELSE 'unknown' END,
        CASE WHEN n_persons = 0 OR any_conf OR n_keys > 1 THEN NULL WHEN n_keys = 1 THEN the_key WHEN any_agg THEN 'paid_search|' END,
        CASE WHEN n_persons = 0 THEN 'no_associated_contacts' WHEN any_conf THEN 'associated_person_conflicted'
             WHEN n_keys > 1 THEN 'associated_persons_disagree' WHEN n_keys = 1 OR any_agg THEN NULL
             ELSE 'no_tracking_evidence' END
    )) AS v(status, level, key, reason)
) x;
