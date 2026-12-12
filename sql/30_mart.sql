-- 30_mart.sql — STAGING → MART
DELETE FROM mart.kpi_results       WHERE tenant_id = current_setting('rie.tenant_id');
DELETE FROM mart.unmatched_pool    WHERE tenant_id = current_setting('rie.tenant_id');
DELETE FROM mart.match_coverage    WHERE tenant_id = current_setting('rie.tenant_id');
DELETE FROM mart.funnel_cohorts    WHERE tenant_id = current_setting('rie.tenant_id');
DELETE FROM mart.deal_revenue      WHERE tenant_id = current_setting('rie.tenant_id');
DELETE FROM mart.lead_funnel       WHERE tenant_id = current_setting('rie.tenant_id');
DELETE FROM mart.spend_daily       WHERE tenant_id = current_setting('rie.tenant_id');
DELETE FROM mart.reporting_periods WHERE tenant_id = current_setting('rie.tenant_id');

-- Monthly reporting periods (clipped to the data range → is_partial)
INSERT INTO mart.reporting_periods (tenant_id, period_label, period_start, period_end, is_partial)
SELECT current_setting('rie.tenant_id'), to_char(m, 'YYYY-MM'),
       greatest(m::date, current_setting('rie.data_start')::date),
       least((m + interval '1 month - 1 day')::date, current_setting('rie.data_end')::date),
       greatest(m::date, current_setting('rie.data_start')::date) > m::date
         OR least((m + interval '1 month - 1 day')::date, current_setting('rie.data_end')::date) < (m + interval '1 month - 1 day')::date
FROM generate_series(date_trunc('month', current_setting('rie.data_start')::date),
                     current_setting('rie.data_end')::date, interval '1 month') AS m;

INSERT INTO mart.spend_daily (tenant_id, ads_account_id, campaign_id, date_local, account_timezone, account_currency, cost,
                              base_currency, fx_rate, spend_base, clicks, impressions, conversions_platform)
SELECT s.tenant_id, s.ads_account_id, s.campaign_id, s.date_local, s.account_timezone, s.account_currency, s.cost,
       t.base_currency,
       CASE WHEN s.account_currency = t.base_currency THEN 1 ELSE f.rate END,
       round(s.cost * CASE WHEN s.account_currency = t.base_currency THEN 1 ELSE f.rate END, 2),
       s.clicks, s.impressions, s.conversions_platform
FROM staging.ads_spend_daily s
JOIN ops.tenants t ON t.id = s.tenant_id
LEFT JOIN staging.fx_rates f ON f.rate_date = s.date_local AND f.from_ccy = s.account_currency AND f.to_ccy = t.base_currency
WHERE s.tenant_id = current_setting('rie.tenant_id');

INSERT INTO mart.lead_funnel (tenant_id, person_id, lead_created_date_local, lead_cohort_month, mql_date_local, sql_date_local,
                              status, confidence_level, channel, campaign_id, reason, model)
SELECT p.tenant_id, p.person_id, p.lead_created_date_local, to_char(p.lead_created_date_local, 'YYYY-MM'),
       p.mql_date_local, p.sql_date_local, a.status, a.confidence_level, a.channel, a.campaign_id, a.reason, a.model
FROM staging.persons p
JOIN staging.attribution a ON a.tenant_id = p.tenant_id AND a.entity_type = 'person' AND a.entity_id = p.person_id
WHERE p.tenant_id = current_setting('rie.tenant_id');

INSERT INTO mart.deal_revenue (tenant_id, deal_id, pipeline, stage, is_new_business, is_won, is_lost, created_date_local,
                               closed_date_local, amount, currency, base_currency, amount_base_at_create, amount_base_at_close,
                               associated_person_count, status, confidence_level, channel, campaign_id, reason, model)
SELECT d.tenant_id, d.deal_id, d.pipeline, d.stage, d.is_new_business, d.is_won, d.is_lost, d.created_date_local,
       d.closed_date_local, d.amount, d.currency, t.base_currency, d.amount_base_at_create, d.amount_base_at_close,
       (SELECT count(DISTINCT person_id) FROM staging.contact_deal_associations x
         WHERE x.tenant_id = d.tenant_id AND x.deal_id = d.deal_id),
       a.status, a.confidence_level, a.channel, a.campaign_id, a.reason, a.model
FROM staging.deals d
JOIN ops.tenants t ON t.id = d.tenant_id
JOIN staging.attribution a ON a.tenant_id = d.tenant_id AND a.entity_type = 'deal' AND a.entity_id = d.deal_id::text
WHERE d.tenant_id = current_setting('rie.tenant_id');

-- Lead cohort funnel. A deal can appear in the cohort of every linked person (N:M) → row totals can exceed the deal count.
INSERT INTO mart.funnel_cohorts (tenant_id, cohort_month, channel, campaign_id, confidence_level, leads, mqls, sqls,
                                 opportunities, won_deals, won_revenue_base, base_currency)
WITH grp AS (
    SELECT lf.*, coalesce(lf.channel, '(none)') AS g_channel, coalesce(lf.campaign_id, '(none)') AS g_campaign
    FROM mart.lead_funnel lf WHERE lf.tenant_id = current_setting('rie.tenant_id')
),
gd AS (
    SELECT DISTINCT g.lead_cohort_month, g.g_channel, g.g_campaign, g.confidence_level, dr.deal_id, dr.is_won, dr.amount_base_at_close
    FROM grp g
    JOIN staging.contact_deal_associations a ON a.tenant_id = g.tenant_id AND a.person_id = g.person_id
    JOIN mart.deal_revenue dr ON dr.tenant_id = a.tenant_id AND dr.deal_id = a.deal_id AND dr.is_new_business
),
gl AS (
    SELECT lead_cohort_month, g_channel, g_campaign, confidence_level, count(*) AS leads,
           count(mql_date_local) AS mqls, count(sql_date_local) AS sqls
    FROM grp GROUP BY 1, 2, 3, 4
),
gdd AS (
    SELECT lead_cohort_month, g_channel, g_campaign, confidence_level, count(*) AS opps,
           count(*) FILTER (WHERE is_won) AS won, coalesce(sum(amount_base_at_close) FILTER (WHERE is_won), 0) AS rev
    FROM gd GROUP BY 1, 2, 3, 4
)
SELECT current_setting('rie.tenant_id'), gl.lead_cohort_month, gl.g_channel, gl.g_campaign, gl.confidence_level,
       gl.leads, gl.mqls, gl.sqls, coalesce(gdd.opps, 0), coalesce(gdd.won, 0), coalesce(gdd.rev, 0),
       (SELECT base_currency FROM ops.tenants WHERE id = current_setting('rie.tenant_id'))
FROM gl LEFT JOIN gdd USING (lead_cohort_month, g_channel, g_campaign, confidence_level);

-- Match coverage
INSERT INTO mart.match_coverage (tenant_id, entity_type, metric, numerator, denominator, rate)
WITH pc AS (
    SELECT p.person_id,
           bool_or(c.has_gclid) AS has_gclid, bool_or(c.has_gbraid) AS has_gbraid,
           bool_or(c.utm_source IS NOT NULL OR c.utm_medium IS NOT NULL OR c.utm_campaign_norm IS NOT NULL) AS has_utm
    FROM staging.persons p JOIN staging.contacts c ON c.tenant_id = p.tenant_id AND c.person_id = p.person_id
    WHERE p.tenant_id = current_setting('rie.tenant_id') GROUP BY p.person_id
),
m AS (
    SELECT 'person' AS et, 'has_gclid' AS metric, count(*) FILTER (WHERE has_gclid) AS num, count(*) AS den FROM pc
    UNION ALL SELECT 'person', 'has_gbraid_or_wbraid', count(*) FILTER (WHERE has_gbraid), count(*) FROM pc
    UNION ALL SELECT 'person', 'has_any_utm', count(*) FILTER (WHERE has_utm), count(*) FROM pc
    UNION ALL SELECT 'person', 'has_no_tracking_key', count(*) FILTER (WHERE NOT (has_gclid OR has_gbraid OR has_utm)), count(*) FROM pc
    UNION ALL
    SELECT 'person', 'level_' || lv, count(*) FILTER (WHERE lf.confidence_level = lv AND lf.status <> 'conflicted'), count(*)
    FROM mart.lead_funnel lf CROSS JOIN unnest(ARRAY['direct','declared','aggregate_only','unknown']) AS lv
    WHERE lf.tenant_id = current_setting('rie.tenant_id') GROUP BY lv
    UNION ALL
    SELECT 'person', 'status_conflicted', count(*) FILTER (WHERE status = 'conflicted'), count(*)
    FROM mart.lead_funnel WHERE tenant_id = current_setting('rie.tenant_id')
    UNION ALL
    SELECT 'contact', 'merged_duplicate_contacts', count(*) FILTER (WHERE p.contact_count > 1), count(*)
    FROM staging.contacts c JOIN staging.persons p ON p.tenant_id = c.tenant_id AND p.person_id = c.person_id
    WHERE c.tenant_id = current_setting('rie.tenant_id')
    UNION ALL
    SELECT 'deal', 'level_' || lv, count(*) FILTER (WHERE dr.confidence_level = lv AND dr.status <> 'conflicted'), count(*)
    FROM mart.deal_revenue dr CROSS JOIN unnest(ARRAY['direct','declared','aggregate_only','unknown']) AS lv
    WHERE dr.tenant_id = current_setting('rie.tenant_id') AND dr.is_new_business GROUP BY lv
    UNION ALL
    SELECT 'deal', 'status_conflicted', count(*) FILTER (WHERE status = 'conflicted'), count(*)
    FROM mart.deal_revenue WHERE tenant_id = current_setting('rie.tenant_id') AND is_new_business
)
SELECT current_setting('rie.tenant_id'), et, metric, num, den, round(num::numeric / nullif(den, 0), 4) FROM m;

-- Unmatched / held records (with the reason)
INSERT INTO mart.unmatched_pool (tenant_id, entity_ref, reason, detail)
SELECT tenant_id, 'person:' || person_id, reason, 'confidence=' || confidence_level
FROM mart.lead_funnel WHERE tenant_id = current_setting('rie.tenant_id') AND status IN ('unknown','conflicted')
UNION ALL
SELECT tenant_id, 'deal:' || deal_id, reason, 'pipeline=' || pipeline
FROM mart.deal_revenue WHERE tenant_id = current_setting('rie.tenant_id') AND status IN ('unknown','conflicted')
UNION ALL
SELECT tenant_id, 'deal:' || deal_id, 'missing_fx_rate', currency || '->' || base_currency
FROM mart.deal_revenue WHERE tenant_id = current_setting('rie.tenant_id') AND amount IS NOT NULL
  AND (amount_base_at_create IS NULL OR (closed_date_local IS NOT NULL AND amount_base_at_close IS NULL))
UNION ALL
SELECT tenant_id, 'deal:' || deal_id, 'null_amount', 'stage=' || stage
FROM mart.deal_revenue WHERE tenant_id = current_setting('rie.tenant_id') AND amount IS NULL
UNION ALL
SELECT DISTINCT a.tenant_id, 'association:' || a.contact_id || '->' || a.deal_id,
       CASE WHEN rc.contact_id IS NULL THEN 'orphan_contact_ref'
            WHEN rd.deal_id IS NULL THEN 'orphan_deal_ref'
            WHEN c.contact_id IS NULL THEN 'archived_contact_ref'
            ELSE 'archived_deal_ref' END,
       NULL
FROM raw.hubspot_associations a
LEFT JOIN (SELECT DISTINCT tenant_id, portal_id, contact_id FROM raw.hubspot_contacts) rc
       ON rc.tenant_id = a.tenant_id AND rc.portal_id = a.portal_id AND rc.contact_id = a.contact_id
LEFT JOIN (SELECT DISTINCT tenant_id, portal_id, deal_id FROM raw.hubspot_deals) rd
       ON rd.tenant_id = a.tenant_id AND rd.portal_id = a.portal_id AND rd.deal_id = a.deal_id
LEFT JOIN staging.contacts c ON c.tenant_id = a.tenant_id AND c.portal_id = a.portal_id AND c.contact_id = a.contact_id
LEFT JOIN staging.deals d    ON d.tenant_id = a.tenant_id AND d.portal_id = a.portal_id AND d.deal_id = a.deal_id
WHERE a.tenant_id = current_setting('rie.tenant_id') AND (c.contact_id IS NULL OR d.deal_id IS NULL);
