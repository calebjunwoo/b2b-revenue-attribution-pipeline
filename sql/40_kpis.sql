-- 40_kpis.sql — the 20 KPIs (period × KPI). Definitions: data_dictionary.md §7.
-- Every row has date_basis / source_systems / currency / completeness (+join_coverage) / warnings / sql_ref.
-- A NULL value means "cannot be calculated" (zero denominator, no conversion rate, etc.) and is not the same as 0.

DROP TABLE IF EXISTS _agg;
CREATE TEMP TABLE _agg ON COMMIT DROP AS
SELECT p.tenant_id, p.period_label, p.period_start, p.period_end, t.base_currency, t.reporting_timezone,
       ads.*, ga.*, ld.*, op.*, cl.*
FROM mart.reporting_periods p
JOIN ops.tenants t ON t.id = p.tenant_id
CROSS JOIN LATERAL (
    SELECT sum(sd.spend_base) AS spend_sum,
           count(sd.spend_base) AS spend_rows_ok,
           count(*) AS ads_rows,
           (SELECT count(*) FROM staging.ads_campaigns ac WHERE ac.tenant_id = p.tenant_id) * (p.period_end - p.period_start + 1) AS ads_rows_expected,
           coalesce(sum(sd.clicks), 0) AS clicks, coalesce(sum(sd.impressions), 0) AS impressions,
           coalesce(sum(sd.conversions_platform), 0) AS platform_conv,
           coalesce(bool_or(sd.account_timezone <> t.reporting_timezone), false) AS tz_mismatch,
           coalesce(bool_or(sd.account_currency <> t.base_currency), false) AS fx_used
    FROM mart.spend_daily sd
    WHERE sd.tenant_id = p.tenant_id AND sd.date_local BETWEEN p.period_start AND p.period_end
) ads
CROSS JOIN LATERAL (
    SELECT coalesce(sum(g.sessions) FILTER (WHERE staging.classify_channel(g.session_medium, g.session_source) = 'paid_search'), 0) AS ga4_paid_sessions,
           count(*) FILTER (WHERE staging.classify_channel(g.session_medium, g.session_source) = 'paid_search') AS ga4_paid_rows,
           count(*) FILTER (WHERE staging.classify_channel(g.session_medium, g.session_source) = 'paid_search' AND g.subject_to_thresholding) AS ga4_paid_thr,
           coalesce(sum(g.key_events_generate_lead), 0) AS ga4_lead_events,
           count(*) AS ga4_rows,
           count(*) FILTER (WHERE g.subject_to_thresholding) AS ga4_thr
    FROM staging.ga4_daily g
    WHERE g.tenant_id = p.tenant_id AND g.date_local BETWEEN p.period_start AND p.period_end
) ga
CROSS JOIN LATERAL (
    SELECT count(*) FILTER (WHERE lead_created_date_local BETWEEN p.period_start AND p.period_end) AS leads,
           count(*) FILTER (WHERE mql_date_local BETWEEN p.period_start AND p.period_end) AS mqls,
           count(*) FILTER (WHERE sql_date_local BETWEEN p.period_start AND p.period_end) AS sqls,
           count(*) FILTER (WHERE lifecycle_rank >= 3) AS mql_stage_persons,
           count(*) FILTER (WHERE lifecycle_rank >= 3 AND mql_at IS NOT NULL) AS mql_stage_dated,
           count(*) FILTER (WHERE lifecycle_rank >= 4) AS sql_stage_persons,
           count(*) FILTER (WHERE lifecycle_rank >= 4 AND sql_at IS NOT NULL) AS sql_stage_dated
    FROM staging.persons sp WHERE sp.tenant_id = p.tenant_id
) ld
CROSS JOIN LATERAL (
    SELECT count(*) AS opps,
           count(amount_base_at_create) AS opps_amount_ok,
           sum(amount_base_at_create) AS pipeline_sum,
           count(*) FILTER (WHERE confidence_level IN ('direct','declared')) AS opps_join,
           sum(amount_base_at_create) FILTER (WHERE channel = 'paid_search' AND campaign_id IS NOT NULL) AS pipeline_paid_sum
    FROM mart.deal_revenue dr
    WHERE dr.tenant_id = p.tenant_id AND dr.is_new_business AND dr.created_date_local BETWEEN p.period_start AND p.period_end
) op
CROSS JOIN LATERAL (
    SELECT count(*) FILTER (WHERE is_won) AS won,
           count(*) FILTER (WHERE is_lost) AS lost,
           count(amount_base_at_close) FILTER (WHERE is_won) AS won_amount_ok,
           sum(amount_base_at_close) FILTER (WHERE is_won) AS revenue_sum,
           count(*) FILTER (WHERE is_won AND confidence_level IN ('direct','declared')) AS won_join,
           count(*) FILTER (WHERE is_won AND channel = 'paid_search' AND campaign_id IS NOT NULL) AS won_paid,
           sum(amount_base_at_close) FILTER (WHERE is_won AND channel = 'paid_search' AND campaign_id IS NOT NULL) AS revenue_paid_sum
    FROM mart.deal_revenue dr
    WHERE dr.tenant_id = p.tenant_id AND dr.is_new_business AND dr.closed_date_local BETWEEN p.period_start AND p.period_end
) cl
WHERE p.tenant_id = current_setting('rie.tenant_id');

DROP TABLE IF EXISTS _v;
CREATE TEMP TABLE _v ON COMMIT DROP AS
SELECT a.*,
       CASE WHEN spend_rows_ok = 0 THEN NULL ELSE round(spend_sum, 2) END AS spend,
       round(CASE WHEN ads_rows_expected = 0 THEN 1 ELSE spend_rows_ok::numeric / ads_rows_expected END, 4) AS spend_comp,
       round(CASE WHEN ads_rows_expected = 0 THEN 1 ELSE ads_rows::numeric / ads_rows_expected END, 4) AS ads_comp,
       round(CASE WHEN ga4_paid_rows = 0 THEN 1 ELSE 1 - ga4_paid_thr::numeric / ga4_paid_rows END, 4) AS ga4_paid_comp,
       round(CASE WHEN ga4_rows = 0 THEN 1 ELSE 1 - ga4_thr::numeric / ga4_rows END, 4) AS ga4_comp,
       round(CASE WHEN mql_stage_persons = 0 THEN 1 ELSE mql_stage_dated::numeric / mql_stage_persons END, 4) AS mql_comp,
       round(CASE WHEN sql_stage_persons = 0 THEN 1 ELSE sql_stage_dated::numeric / sql_stage_persons END, 4) AS sql_comp,
       round(CASE WHEN opps = 0 THEN 1 ELSE opps_amount_ok::numeric / opps END, 4) AS pipe_comp,
       round(CASE WHEN won = 0 THEN 1 ELSE won_amount_ok::numeric / won END, 4) AS rev_comp,
       CASE WHEN opps = 0 THEN 0 WHEN opps_amount_ok = 0 THEN NULL ELSE pipeline_sum END AS pipeline,
       CASE WHEN opps = 0 THEN 0 WHEN opps_amount_ok = 0 THEN NULL ELSE coalesce(pipeline_paid_sum, 0) END AS pipeline_paid,
       CASE WHEN won = 0 THEN 0 WHEN won_amount_ok = 0 THEN NULL ELSE revenue_sum END AS revenue,
       CASE WHEN won = 0 THEN 0 WHEN won_amount_ok = 0 THEN NULL ELSE coalesce(revenue_paid_sum, 0) END AS revenue_paid,
       round(opps_join::numeric / nullif(opps, 0), 4) AS opps_cov,
       round(won_join::numeric / nullif(won, 0), 4) AS won_cov
FROM _agg a;

INSERT INTO mart.kpi_results (tenant_id, period_label, period_start, period_end, kpi_order, kpi_name, value, unit, currency,
                              date_basis, source_systems, model, completeness, join_coverage, numerator, denominator, warnings, sql_ref)
SELECT v.tenant_id, v.period_label, v.period_start, v.period_end, k.ord, k.name, k.value, k.unit,
       CASE WHEN k.unit IN ('currency','currency_per_count') THEN v.base_currency END,
       k.basis, k.sources, k.model, k.comp, k.cov, k.num, k.den,
       array_remove(k.warn, NULL), 'sql/40_kpis.sql#' || k.name
FROM _v v
CROSS JOIN LATERAL (VALUES
  (1, 'spend', v.spend, 'currency', 'ads_account_local_date', ARRAY['google_ads'], NULL, v.spend_comp, NULL::numeric,
      v.spend_rows_ok::numeric, v.ads_rows_expected::numeric,
      ARRAY[CASE WHEN v.spend_comp < 1 THEN 'missing_account_days' END,
            CASE WHEN v.tz_mismatch THEN 'account_timezone_differs_from_reporting_timezone' END,
            CASE WHEN v.fx_used THEN 'fx_converted_at_daily_rate' END]),
  (2, 'clicks', v.clicks::numeric, 'count', 'ads_account_local_date', ARRAY['google_ads'], NULL, v.ads_comp, NULL,
      NULL, NULL, ARRAY[CASE WHEN v.ads_comp < 1 THEN 'missing_account_days' END]),
  (3, 'impressions', v.impressions::numeric, 'count', 'ads_account_local_date', ARRAY['google_ads'], NULL, v.ads_comp, NULL,
      NULL, NULL, ARRAY[CASE WHEN v.ads_comp < 1 THEN 'missing_account_days' END]),
  (4, 'ads_platform_conversions', v.platform_conv, 'count', 'ads_account_local_date', ARRAY['google_ads'], 'google_ads_platform_reported', v.ads_comp, NULL,
      NULL, NULL, ARRAY['platform_reported_not_crm_verified', 'aggregate_only',
                        CASE WHEN v.ads_comp < 1 THEN 'missing_account_days' END]),
  (5, 'ga4_sessions_paid_search', v.ga4_paid_sessions::numeric, 'count', 'ga4_property_local_date', ARRAY['ga4'], NULL, v.ga4_paid_comp, NULL,
      NULL, NULL, ARRAY['sessions_are_not_people', 'aggregate_only',
                        CASE WHEN v.ga4_paid_thr > 0 THEN 'ga4_thresholding_applied' END]),
  (6, 'ga4_generate_lead_events', v.ga4_lead_events::numeric, 'count', 'ga4_property_local_date', ARRAY['ga4'], NULL, v.ga4_comp, NULL,
      NULL, NULL, ARRAY['ga4_event_is_not_crm_contact', 'aggregate_only',
                        CASE WHEN v.ga4_thr > 0 THEN 'ga4_thresholding_applied' END]),
  (7, 'leads', v.leads::numeric, 'count', 'lead_created', ARRAY['hubspot'], NULL, 1::numeric, NULL,
      NULL, NULL, ARRAY['deduplicated_by_exact_email_hash']),
  (8, 'mqls', v.mqls::numeric, 'count', 'mql_entered', ARRAY['hubspot'], NULL, v.mql_comp, NULL,
      v.mql_stage_dated::numeric, v.mql_stage_persons::numeric,
      ARRAY['assumption:mql=hs_lifecyclestage_marketingqualifiedlead_date', CASE WHEN v.mql_comp < 1 THEN 'stage_entry_date_missing' END]),
  (9, 'sqls', v.sqls::numeric, 'count', 'sql_entered', ARRAY['hubspot'], NULL, v.sql_comp, NULL,
      v.sql_stage_dated::numeric, v.sql_stage_persons::numeric,
      ARRAY['assumption:sql=hs_lifecyclestage_salesqualifiedlead_date', CASE WHEN v.sql_comp < 1 THEN 'stage_entry_date_missing' END]),
  (10, 'opportunities', v.opps::numeric, 'count', 'deal_created', ARRAY['hubspot'], NULL, 1::numeric, NULL,
      NULL, NULL, ARRAY['assumption:opportunity=new_business_pipeline_deal_created']),
  (11, 'pipeline_created', v.pipeline, 'currency', 'deal_created', ARRAY['hubspot'], NULL, v.pipe_comp, NULL,
      v.opps_amount_ok::numeric, v.opps::numeric,
      ARRAY['pipeline_is_not_bookings', 'fx_at_deal_created_date',
            CASE WHEN v.pipe_comp < 1 THEN 'excluded_null_amount_or_missing_fx' END]),
  (12, 'won_deals', v.won::numeric, 'count', 'deal_closed', ARRAY['hubspot'], NULL, 1::numeric, NULL, NULL, NULL, ARRAY[]::text[]),
  (13, 'closed_won_revenue', v.revenue, 'currency', 'deal_closed', ARRAY['hubspot'], NULL, v.rev_comp, NULL,
      v.won_amount_ok::numeric, v.won::numeric,
      ARRAY['closed_won_deal_amount_not_recognised_revenue', 'fx_at_deal_closed_date',
            CASE WHEN v.rev_comp < 1 THEN 'excluded_null_amount_or_missing_fx' END]),
  (14, 'win_rate', round(v.won::numeric / nullif(v.won + v.lost, 0), 4), 'ratio', 'deal_closed', ARRAY['hubspot'], NULL, 1::numeric, NULL,
      v.won::numeric, (v.won + v.lost)::numeric, ARRAY['closed_in_same_period_cohort']),
  (15, 'cpl', round(v.spend / nullif(v.leads, 0), 4), 'currency_per_count', 'spend:ads_account_local_date|leads:lead_created',
      ARRAY['google_ads','hubspot'], NULL, v.spend_comp, NULL, v.spend, v.leads::numeric,
      ARRAY['denominator_includes_all_sources_not_only_paid', 'mixed_date_basis']),
  (16, 'cost_per_mql', round(v.spend / nullif(v.mqls, 0), 4), 'currency_per_count', 'spend:ads_account_local_date|mqls:mql_entered',
      ARRAY['google_ads','hubspot'], NULL, least(v.spend_comp, v.mql_comp), NULL, v.spend, v.mqls::numeric,
      ARRAY['denominator_includes_all_sources_not_only_paid', 'mixed_date_basis']),
  (17, 'cost_per_sql', round(v.spend / nullif(v.sqls, 0), 4), 'currency_per_count', 'spend:ads_account_local_date|sqls:sql_entered',
      ARRAY['google_ads','hubspot'], NULL, least(v.spend_comp, v.sql_comp), NULL, v.spend, v.sqls::numeric,
      ARRAY['denominator_includes_all_sources_not_only_paid', 'mixed_date_basis']),
  (18, 'paid_search_sourced_pipeline', v.pipeline_paid, 'currency', 'deal_created', ARRAY['hubspot','google_ads'], 'deterministic_v1',
      v.pipe_comp, v.opps_cov, NULL, NULL,
      ARRAY['levels_included:direct,declared', 'excludes_aggregate_only_unknown_conflicted', 'attribution_not_causal']),
  (19, 'roas_attributed', round(v.revenue_paid / nullif(v.spend, 0), 4), 'ratio', 'revenue:deal_closed|spend:ads_account_local_date',
      ARRAY['google_ads','hubspot'], 'deterministic_v1', least(v.spend_comp, v.rev_comp), v.won_cov, v.revenue_paid, v.spend,
      ARRAY['attribution_not_causal', 'not_platform_roas', 'spend_and_revenue_periods_not_cohort_matched']),
  (20, 'paid_media_cac_proxy', round(v.spend / nullif(v.won_paid, 0), 4), 'currency_per_count', 'spend:ads_account_local_date|customers:deal_closed',
      ARRAY['google_ads','hubspot'], 'deterministic_v1', v.spend_comp, v.won_cov, v.spend, v.won_paid::numeric,
      ARRAY['paid_media_cost_only_not_full_cac', 'assumption:one_won_new_business_deal_equals_one_new_customer'])
) AS k(ord, name, value, unit, basis, sources, model, comp, cov, num, den, warn);
