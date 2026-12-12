-- 50_quality.sql — records quality gate results (run_id = current_setting('rie.run_id'))
DELETE FROM ops.data_quality_checks
WHERE tenant_id = current_setting('rie.tenant_id') AND run_id = current_setting('rie.run_id');

INSERT INTO ops.data_quality_checks (run_id, tenant_id, check_type, check_name, failure_count, severity, sample_refs)
SELECT current_setting('rie.run_id'), current_setting('rie.tenant_id'), c.check_type, c.check_name, c.n, c.severity, coalesce(c.samples, '{}')
FROM (
    SELECT 'referential' AS check_type, 'raw_association_unresolved_ref' AS check_name, count(*)::int AS n,
           CASE WHEN count(*) > 0 THEN 'warn' ELSE 'info' END AS severity,
           (array_agg(entity_ref || ' ' || reason ORDER BY entity_ref))[1:5] AS samples
    FROM mart.unmatched_pool WHERE tenant_id = current_setting('rie.tenant_id') AND entity_ref LIKE 'association:%'
    UNION ALL
    SELECT 'referential', 'staging_association_fk_violations', count(*)::int, CASE WHEN count(*) > 0 THEN 'error' ELSE 'info' END,
           (array_agg(a.contact_id || '->' || a.deal_id))[1:5]
    FROM staging.contact_deal_associations a
    LEFT JOIN staging.contacts c ON c.tenant_id = a.tenant_id AND c.contact_id = a.contact_id
    LEFT JOIN staging.deals d ON d.tenant_id = a.tenant_id AND d.deal_id = a.deal_id
    WHERE a.tenant_id = current_setting('rie.tenant_id') AND (c.contact_id IS NULL OR d.deal_id IS NULL)
    UNION ALL
    SELECT 'uniqueness', 'raw_contact_snapshots_superseded', (count(*) - count(DISTINCT contact_id))::int, 'info', '{}'
    FROM raw.hubspot_contacts WHERE tenant_id = current_setting('rie.tenant_id')
    UNION ALL
    SELECT 'uniqueness', 'duplicate_email_contacts_merged', count(*) FILTER (WHERE p.contact_count > 1)::int, 'info',
           (array_agg(c.contact_id::text ORDER BY c.contact_id) FILTER (WHERE p.contact_count > 1))[1:5]
    FROM staging.contacts c JOIN staging.persons p ON p.tenant_id = c.tenant_id AND p.person_id = c.person_id
    WHERE c.tenant_id = current_setting('rie.tenant_id')
    UNION ALL
    SELECT 'completeness', 'missing_fx_rate', count(*)::int, CASE WHEN count(*) > 0 THEN 'warn' ELSE 'info' END,
           (array_agg(entity_ref ORDER BY entity_ref))[1:5]
    FROM mart.unmatched_pool WHERE tenant_id = current_setting('rie.tenant_id') AND reason = 'missing_fx_rate'
    UNION ALL
    SELECT 'completeness', 'null_deal_amount', count(*)::int, CASE WHEN count(*) > 0 THEN 'warn' ELSE 'info' END,
           (array_agg(entity_ref ORDER BY entity_ref))[1:5]
    FROM mart.unmatched_pool WHERE tenant_id = current_setting('rie.tenant_id') AND reason = 'null_amount'
    UNION ALL
    SELECT 'completeness', 'missing_ads_account_days',
           ((SELECT count(*) FROM staging.ads_campaigns WHERE tenant_id = current_setting('rie.tenant_id'))
             * (current_setting('rie.data_end')::date - current_setting('rie.data_start')::date + 1)
             - (SELECT count(*) FROM staging.ads_spend_daily WHERE tenant_id = current_setting('rie.tenant_id')))::int,
           'warn', '{}'
    UNION ALL
    SELECT 'accuracy', 'ga4_rows_subject_to_thresholding', count(*) FILTER (WHERE subject_to_thresholding)::int, 'warn', '{}'
    FROM staging.ga4_daily WHERE tenant_id = current_setting('rie.tenant_id')
    UNION ALL
    SELECT 'completeness', 'gclid_not_in_click_view', count(*)::int, 'warn', (array_agg(entity_id ORDER BY entity_id))[1:5]
    FROM staging.attribution a JOIN staging.contacts c ON c.tenant_id = a.tenant_id AND c.contact_id::text = a.entity_id
    WHERE a.tenant_id = current_setting('rie.tenant_id') AND a.entity_type = 'contact' AND c.has_gclid AND a.confidence_level <> 'direct'
      AND a.status <> 'conflicted'
    UNION ALL
    SELECT 'completeness', 'stage_entry_date_missing', count(*) FILTER (WHERE lifecycle_rank >= 3 AND mql_at IS NULL)::int, 'warn', '{}'
    FROM staging.persons WHERE tenant_id = current_setting('rie.tenant_id')
    UNION ALL
    SELECT 'privacy', 'raw_email_in_staging_or_mart', count(*)::int, CASE WHEN count(*) > 0 THEN 'error' ELSE 'info' END, '{}'
    FROM information_schema.columns
    WHERE table_schema IN ('staging','mart') AND column_name IN ('email','phone','gclid','gbraid','wbraid')
) c;
