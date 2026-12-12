# KPI results — tenant1 (synthetic data, not real performance)

SQL values come from `mart.kpi_results`; expected values from `rie/oracle.py` (an independent Python calculation over the fixtures).


## 2026-08

| # | KPI | SQL value | Expected | Match | Unit | Currency | date_basis | source | model | completeness | join_coverage | warnings |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | spend | 133,295.64 | 133,295.64 | ✅ | currency | AUD | ads_account_local_date | google_ads |  | 0.9935 |  | missing_account_days<br>account_timezone_differs_from_reporting_timezone<br>fx_converted_at_daily_rate |
| 2 | clicks | 29,076 | 29,076 | ✅ | count |  | ads_account_local_date | google_ads |  | 0.9935 |  | missing_account_days |
| 3 | impressions | 530,468 | 530,468 | ✅ | count |  | ads_account_local_date | google_ads |  | 0.9935 |  | missing_account_days |
| 4 | ads_platform_conversions | 1,412.13 | 1,412.13 | ✅ | count |  | ads_account_local_date | google_ads | google_ads_platform_reported | 0.9935 |  | platform_reported_not_crm_verified<br>aggregate_only<br>missing_account_days |
| 5 | ga4_sessions_paid_search | 33,220 | 33,220 | ✅ | count |  | ga4_property_local_date | ga4 |  | 0.9355 |  | sessions_are_not_people<br>aggregate_only<br>ga4_thresholding_applied |
| 6 | ga4_generate_lead_events | 1,111 | 1,111 | ✅ | count |  | ga4_property_local_date | ga4 |  | 0.9355 |  | ga4_event_is_not_crm_contact<br>aggregate_only<br>ga4_thresholding_applied |
| 7 | leads | 274 | 274 | ✅ | count |  | lead_created | hubspot |  | 1.0000 |  | deduplicated_by_exact_email_hash |
| 8 | mqls | 108 | 108 | ✅ | count |  | mql_entered | hubspot |  | 0.9761 |  | assumption:mql=hs_lifecyclestage_marketingqualifiedlead_date<br>stage_entry_date_missing |
| 9 | sqls | 35 | 35 | ✅ | count |  | sql_entered | hubspot |  | 1.0000 |  | assumption:sql=hs_lifecyclestage_salesqualifiedlead_date |
| 10 | opportunities | 15 | 15 | ✅ | count |  | deal_created | hubspot |  | 1.0000 |  | assumption:opportunity=new_business_pipeline_deal_created |
| 11 | pipeline_created | 845,151.06 | 845,151.06 | ✅ | currency | AUD | deal_created | hubspot |  | 1.0000 |  | pipeline_is_not_bookings<br>fx_at_deal_created_date |
| 12 | won_deals | 0 | 0 | ✅ | count |  | deal_closed | hubspot |  | 1.0000 |  |  |
| 13 | closed_won_revenue | 0 | 0 | ✅ | currency | AUD | deal_closed | hubspot |  | 1.0000 |  | closed_won_deal_amount_not_recognised_revenue<br>fx_at_deal_closed_date |
| 14 | win_rate | NULL | NULL | ✅ | ratio |  | deal_closed | hubspot |  | 1.0000 |  | closed_in_same_period_cohort |
| 15 | cpl | 486.4804 | 486.4804 | ✅ | currency_per_count | AUD | spend:ads_account_local_date\|leads:lead_created | google_ads,hubspot |  | 0.9935 |  | denominator_includes_all_sources_not_only_paid<br>mixed_date_basis |
| 16 | cost_per_mql | 1,234.2189 | 1,234.2189 | ✅ | currency_per_count | AUD | spend:ads_account_local_date\|mqls:mql_entered | google_ads,hubspot |  | 0.9761 |  | denominator_includes_all_sources_not_only_paid<br>mixed_date_basis |
| 17 | cost_per_sql | 3,808.4469 | 3,808.4469 | ✅ | currency_per_count | AUD | spend:ads_account_local_date\|sqls:sql_entered | google_ads,hubspot |  | 0.9935 |  | denominator_includes_all_sources_not_only_paid<br>mixed_date_basis |
| 18 | paid_search_sourced_pipeline | 366,744.59 | 366,744.59 | ✅ | currency | AUD | deal_created | hubspot,google_ads | deterministic_v1 | 1.0000 | 0.6000 | levels_included:direct,declared<br>excludes_aggregate_only_unknown_conflicted<br>attribution_not_causal |
| 19 | roas_attributed | 0 | 0 | ✅ | ratio |  | revenue:deal_closed\|spend:ads_account_local_date | google_ads,hubspot | deterministic_v1 | 0.9935 |  | attribution_not_causal<br>not_platform_roas<br>spend_and_revenue_periods_not_cohort_matched |
| 20 | paid_media_cac_proxy | NULL | NULL | ✅ | currency_per_count | AUD | spend:ads_account_local_date\|customers:deal_closed | google_ads,hubspot | deterministic_v1 | 0.9935 |  | paid_media_cost_only_not_full_cac<br>assumption:one_won_new_business_deal_equals_one_new_customer |

## 2026-09

| # | KPI | SQL value | Expected | Match | Unit | Currency | date_basis | source | model | completeness | join_coverage | warnings |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | spend | 124,093.91 | 124,093.91 | ✅ | currency | AUD | ads_account_local_date | google_ads |  | 1.0000 |  | account_timezone_differs_from_reporting_timezone<br>fx_converted_at_daily_rate |
| 2 | clicks | 27,252 | 27,252 | ✅ | count |  | ads_account_local_date | google_ads |  | 1.0000 |  |  |
| 3 | impressions | 496,845 | 496,845 | ✅ | count |  | ads_account_local_date | google_ads |  | 1.0000 |  |  |
| 4 | ads_platform_conversions | 1,362.9 | 1,362.9 | ✅ | count |  | ads_account_local_date | google_ads | google_ads_platform_reported | 1.0000 |  | platform_reported_not_crm_verified<br>aggregate_only |
| 5 | ga4_sessions_paid_search | 31,085 | 31,085 | ✅ | count |  | ga4_property_local_date | ga4 |  | 0.9333 |  | sessions_are_not_people<br>aggregate_only<br>ga4_thresholding_applied |
| 6 | ga4_generate_lead_events | 1,013 | 1,013 | ✅ | count |  | ga4_property_local_date | ga4 |  | 0.9333 |  | ga4_event_is_not_crm_contact<br>aggregate_only<br>ga4_thresholding_applied |
| 7 | leads | 283 | 283 | ✅ | count |  | lead_created | hubspot |  | 1.0000 |  | deduplicated_by_exact_email_hash |
| 8 | mqls | 130 | 130 | ✅ | count |  | mql_entered | hubspot |  | 0.9761 |  | assumption:mql=hs_lifecyclestage_marketingqualifiedlead_date<br>stage_entry_date_missing |
| 9 | sqls | 63 | 63 | ✅ | count |  | sql_entered | hubspot |  | 1.0000 |  | assumption:sql=hs_lifecyclestage_salesqualifiedlead_date |
| 10 | opportunities | 63 | 63 | ✅ | count |  | deal_created | hubspot |  | 1.0000 |  | assumption:opportunity=new_business_pipeline_deal_created |
| 11 | pipeline_created | 2,632,433.15 | 2,632,433.15 | ✅ | currency | AUD | deal_created | hubspot |  | 0.9206 |  | pipeline_is_not_bookings<br>fx_at_deal_created_date<br>excluded_null_amount_or_missing_fx |
| 12 | won_deals | 9 | 9 | ✅ | count |  | deal_closed | hubspot |  | 1.0000 |  |  |
| 13 | closed_won_revenue | 449,113.08 | 449,113.08 | ✅ | currency | AUD | deal_closed | hubspot |  | 1.0000 |  | closed_won_deal_amount_not_recognised_revenue<br>fx_at_deal_closed_date |
| 14 | win_rate | 0.5294 | 0.5294 | ✅ | ratio |  | deal_closed | hubspot |  | 1.0000 |  | closed_in_same_period_cohort |
| 15 | cpl | 438.4944 | 438.4944 | ✅ | currency_per_count | AUD | spend:ads_account_local_date\|leads:lead_created | google_ads,hubspot |  | 1.0000 |  | denominator_includes_all_sources_not_only_paid<br>mixed_date_basis |
| 16 | cost_per_mql | 954.5685 | 954.5685 | ✅ | currency_per_count | AUD | spend:ads_account_local_date\|mqls:mql_entered | google_ads,hubspot |  | 0.9761 |  | denominator_includes_all_sources_not_only_paid<br>mixed_date_basis |
| 17 | cost_per_sql | 1,969.7446 | 1,969.7446 | ✅ | currency_per_count | AUD | spend:ads_account_local_date\|sqls:sql_entered | google_ads,hubspot |  | 1.0000 |  | denominator_includes_all_sources_not_only_paid<br>mixed_date_basis |
| 18 | paid_search_sourced_pipeline | 755,380.18 | 755,380.18 | ✅ | currency | AUD | deal_created | hubspot,google_ads | deterministic_v1 | 0.9206 | 0.4286 | levels_included:direct,declared<br>excludes_aggregate_only_unknown_conflicted<br>attribution_not_causal |
| 19 | roas_attributed | 1.3607 | 1.3607 | ✅ | ratio |  | revenue:deal_closed\|spend:ads_account_local_date | google_ads,hubspot | deterministic_v1 | 1.0000 | 0.5556 | attribution_not_causal<br>not_platform_roas<br>spend_and_revenue_periods_not_cohort_matched |
| 20 | paid_media_cac_proxy | 41,364.6367 | 41,364.6367 | ✅ | currency_per_count | AUD | spend:ads_account_local_date\|customers:deal_closed | google_ads,hubspot | deterministic_v1 | 1.0000 | 0.5556 | paid_media_cost_only_not_full_cac<br>assumption:one_won_new_business_deal_equals_one_new_customer |

## 2026-10

| # | KPI | SQL value | Expected | Match | Unit | Currency | date_basis | source | model | completeness | join_coverage | warnings |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | spend | 131,453.31 | 131,453.31 | ✅ | currency | AUD | ads_account_local_date | google_ads |  | 0.9935 |  | missing_account_days<br>account_timezone_differs_from_reporting_timezone<br>fx_converted_at_daily_rate |
| 2 | clicks | 28,568 | 28,568 | ✅ | count |  | ads_account_local_date | google_ads |  | 0.9935 |  | missing_account_days |
| 3 | impressions | 477,154 | 477,154 | ✅ | count |  | ads_account_local_date | google_ads |  | 0.9935 |  | missing_account_days |
| 4 | ads_platform_conversions | 1,340.06 | 1,340.06 | ✅ | count |  | ads_account_local_date | google_ads | google_ads_platform_reported | 0.9935 |  | platform_reported_not_crm_verified<br>aggregate_only<br>missing_account_days |
| 5 | ga4_sessions_paid_search | 31,542 | 31,542 | ✅ | count |  | ga4_property_local_date | ga4 |  | 0.9355 |  | sessions_are_not_people<br>aggregate_only<br>ga4_thresholding_applied |
| 6 | ga4_generate_lead_events | 1,089 | 1,089 | ✅ | count |  | ga4_property_local_date | ga4 |  | 0.9355 |  | ga4_event_is_not_crm_contact<br>aggregate_only<br>ga4_thresholding_applied |
| 7 | leads | 268 | 268 | ✅ | count |  | lead_created | hubspot |  | 1.0000 |  | deduplicated_by_exact_email_hash |
| 8 | mqls | 107 | 107 | ✅ | count |  | mql_entered | hubspot |  | 0.9761 |  | assumption:mql=hs_lifecyclestage_marketingqualifiedlead_date<br>stage_entry_date_missing |
| 9 | sqls | 64 | 64 | ✅ | count |  | sql_entered | hubspot |  | 1.0000 |  | assumption:sql=hs_lifecyclestage_salesqualifiedlead_date |
| 10 | opportunities | 70 | 70 | ✅ | count |  | deal_created | hubspot |  | 1.0000 |  | assumption:opportunity=new_business_pipeline_deal_created |
| 11 | pipeline_created | 3,379,818.95 | 3,379,818.95 | ✅ | currency | AUD | deal_created | hubspot |  | 0.9857 |  | pipeline_is_not_bookings<br>fx_at_deal_created_date<br>excluded_null_amount_or_missing_fx |
| 12 | won_deals | 27 | 27 | ✅ | count |  | deal_closed | hubspot |  | 1.0000 |  |  |
| 13 | closed_won_revenue | 990,824.15 | 990,824.15 | ✅ | currency | AUD | deal_closed | hubspot |  | 0.8889 |  | closed_won_deal_amount_not_recognised_revenue<br>fx_at_deal_closed_date<br>excluded_null_amount_or_missing_fx |
| 14 | win_rate | 0.5625 | 0.5625 | ✅ | ratio |  | deal_closed | hubspot |  | 1.0000 |  | closed_in_same_period_cohort |
| 15 | cpl | 490.4974 | 490.4974 | ✅ | currency_per_count | AUD | spend:ads_account_local_date\|leads:lead_created | google_ads,hubspot |  | 0.9935 |  | denominator_includes_all_sources_not_only_paid<br>mixed_date_basis |
| 16 | cost_per_mql | 1,228.5356 | 1,228.5356 | ✅ | currency_per_count | AUD | spend:ads_account_local_date\|mqls:mql_entered | google_ads,hubspot |  | 0.9761 |  | denominator_includes_all_sources_not_only_paid<br>mixed_date_basis |
| 17 | cost_per_sql | 2,053.958 | 2,053.958 | ✅ | currency_per_count | AUD | spend:ads_account_local_date\|sqls:sql_entered | google_ads,hubspot |  | 0.9935 |  | denominator_includes_all_sources_not_only_paid<br>mixed_date_basis |
| 18 | paid_search_sourced_pipeline | 1,832,922.11 | 1,832,922.11 | ✅ | currency | AUD | deal_created | hubspot,google_ads | deterministic_v1 | 0.9857 | 0.5714 | levels_included:direct,declared<br>excludes_aggregate_only_unknown_conflicted<br>attribution_not_causal |
| 19 | roas_attributed | 4.1222 | 4.1222 | ✅ | ratio |  | revenue:deal_closed\|spend:ads_account_local_date | google_ads,hubspot | deterministic_v1 | 0.8889 | 0.6296 | attribution_not_causal<br>not_platform_roas<br>spend_and_revenue_periods_not_cohort_matched |
| 20 | paid_media_cac_proxy | 7,732.5476 | 7,732.5476 | ✅ | currency_per_count | AUD | spend:ads_account_local_date\|customers:deal_closed | google_ads,hubspot | deterministic_v1 | 0.9935 | 0.6296 | paid_media_cost_only_not_full_cac<br>assumption:one_won_new_business_deal_equals_one_new_customer |

## 2026-11

| # | KPI | SQL value | Expected | Match | Unit | Currency | date_basis | source | model | completeness | join_coverage | warnings |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | spend | 59,649.88 | 59,649.88 | ✅ | currency | AUD | ads_account_local_date | google_ads |  | 1.0000 |  | account_timezone_differs_from_reporting_timezone<br>fx_converted_at_daily_rate |
| 2 | clicks | 12,106 | 12,106 | ✅ | count |  | ads_account_local_date | google_ads |  | 1.0000 |  |  |
| 3 | impressions | 234,258 | 234,258 | ✅ | count |  | ads_account_local_date | google_ads |  | 1.0000 |  |  |
| 4 | ads_platform_conversions | 589.17 | 589.17 | ✅ | count |  | ads_account_local_date | google_ads | google_ads_platform_reported | 1.0000 |  | platform_reported_not_crm_verified<br>aggregate_only |
| 5 | ga4_sessions_paid_search | 15,473 | 15,473 | ✅ | count |  | ga4_property_local_date | ga4 |  | 1.0000 |  | sessions_are_not_people<br>aggregate_only |
| 6 | ga4_generate_lead_events | 493 | 493 | ✅ | count |  | ga4_property_local_date | ga4 |  | 1.0000 |  | ga4_event_is_not_crm_contact<br>aggregate_only |
| 7 | leads | 131 | 131 | ✅ | count |  | lead_created | hubspot |  | 1.0000 |  | deduplicated_by_exact_email_hash |
| 8 | mqls | 63 | 63 | ✅ | count |  | mql_entered | hubspot |  | 0.9761 |  | assumption:mql=hs_lifecyclestage_marketingqualifiedlead_date<br>stage_entry_date_missing |
| 9 | sqls | 35 | 35 | ✅ | count |  | sql_entered | hubspot |  | 1.0000 |  | assumption:sql=hs_lifecyclestage_salesqualifiedlead_date |
| 10 | opportunities | 21 | 21 | ✅ | count |  | deal_created | hubspot |  | 1.0000 |  | assumption:opportunity=new_business_pipeline_deal_created |
| 11 | pipeline_created | 1,311,760.08 | 1,311,760.08 | ✅ | currency | AUD | deal_created | hubspot |  | 0.9524 |  | pipeline_is_not_bookings<br>fx_at_deal_created_date<br>excluded_null_amount_or_missing_fx |
| 12 | won_deals | 12 | 12 | ✅ | count |  | deal_closed | hubspot |  | 1.0000 |  |  |
| 13 | closed_won_revenue | 678,116.09 | 678,116.09 | ✅ | currency | AUD | deal_closed | hubspot |  | 0.8333 |  | closed_won_deal_amount_not_recognised_revenue<br>fx_at_deal_closed_date<br>excluded_null_amount_or_missing_fx |
| 14 | win_rate | 0.4615 | 0.4615 | ✅ | ratio |  | deal_closed | hubspot |  | 1.0000 |  | closed_in_same_period_cohort |
| 15 | cpl | 455.3426 | 455.3426 | ✅ | currency_per_count | AUD | spend:ads_account_local_date\|leads:lead_created | google_ads,hubspot |  | 1.0000 |  | denominator_includes_all_sources_not_only_paid<br>mixed_date_basis |
| 16 | cost_per_mql | 946.8235 | 946.8235 | ✅ | currency_per_count | AUD | spend:ads_account_local_date\|mqls:mql_entered | google_ads,hubspot |  | 0.9761 |  | denominator_includes_all_sources_not_only_paid<br>mixed_date_basis |
| 17 | cost_per_sql | 1,704.2823 | 1,704.2823 | ✅ | currency_per_count | AUD | spend:ads_account_local_date\|sqls:sql_entered | google_ads,hubspot |  | 1.0000 |  | denominator_includes_all_sources_not_only_paid<br>mixed_date_basis |
| 18 | paid_search_sourced_pipeline | 623,273.63 | 623,273.63 | ✅ | currency | AUD | deal_created | hubspot,google_ads | deterministic_v1 | 0.9524 | 0.4286 | levels_included:direct,declared<br>excludes_aggregate_only_unknown_conflicted<br>attribution_not_causal |
| 19 | roas_attributed | 2.9204 | 2.9204 | ✅ | ratio |  | revenue:deal_closed\|spend:ads_account_local_date | google_ads,hubspot | deterministic_v1 | 0.8333 | 0.5000 | attribution_not_causal<br>not_platform_roas<br>spend_and_revenue_periods_not_cohort_matched |
| 20 | paid_media_cac_proxy | 11,929.976 | 11,929.976 | ✅ | currency_per_count | AUD | spend:ads_account_local_date\|customers:deal_closed | google_ads,hubspot | deterministic_v1 | 1.0000 | 0.5000 | paid_media_cost_only_not_full_cac<br>assumption:one_won_new_business_deal_equals_one_new_customer |
