# API permission checklist for the next stage (W3–W4)

> W1–W2 did not connect to any real account. The items below are checked one by one when connecting real accounts,
> **after the account owner approves**. Check every item against the platform's official docs and the real account screens, and note the date and source link.
> Details in this list (scope names, limits, field names) are a draft as of 2026-11-21 and are all **[to confirm]**.

## 0. Common (before connecting)

- [ ] Written approval from the client: which accounts are read, for what purpose, and for how long
- [ ] Legal basis and consent scope for personal data (the purpose of collecting and keeping CRM emails and click IDs)
- [ ] Retention period and how deletion requests propagate (HubSpot deletion → delete from raw/staging)
- [ ] Secrets stored only in a secret manager; `ops.connections.secret_ref` holds the reference name only
- [ ] Read-only principle: re-confirm through code review and tests (`tests/test_safety.py`) that no code path calls a write API
- [ ] Exponential backoff with a capped number of retries on 429/quota errors, recorded in `ops.sync_runs.error_code`
- [ ] Separate connections per tenant (one token never reads several clients' data)

## 1. Google Ads API

- [ ] The Cloud project has Explorer access or higher (developer tokens ended on 2026-09-09; Test access cannot read production accounts) — docs/connect-real-accounts.md 3-1
- [ ] OAuth scope `https://www.googleapis.com/auth/adwords`. There is reportedly no separate read-only scope → confirm that writes are blocked by **giving the account user "Read only" access**
- [ ] When going through an MCC (manager account): `login-customer-id` and the list of reachable sub-accounts
- [ ] Read each account's `customer.currency_code` and `customer.time_zone` → must match `raw.ads_campaign_daily.account_currency/timezone`
- [ ] GAQL `campaign` report access: `segments.date`, `metrics.cost_micros`, `metrics.clicks`, `metrics.impressions`, `metrics.conversions`
- [ ] Whether `click_view` can be queried, its single-day filter requirement and its lookback (retention) → document the limits of direct gclid matching
- [ ] How far back conversions are recalculated (late conversions) → choose the re-fetch window (last N days)
- [ ] The API version in use and its sunset schedule
- [ ] **Not done:** offline conversion uploads, the Data Manager API, campaign or budget changes (a separately approved project after P1)

## 2. GA4 Data API

- [ ] Scope `https://www.googleapis.com/auth/analytics.readonly`
- [ ] Add the service account (or OAuth user) to the property as **Viewer**
- [ ] Check the property time zone and currency → `raw.ga4_reports.property_timezone`
- [ ] `runReport` dimensions `date`, `sessionSource`, `sessionMedium`, `sessionCampaignName` / metrics `sessions`, `keyEvents` (whether a key event named `generate_lead` exists)
- [ ] Confirm the field names for the thresholding / sampling flags in the response metadata → map to `report_metadata.subject_to_thresholding`
- [ ] Per-property token quotas (daily / hourly / concurrent), recorded with `returnPropertyQuota`
- [ ] Record at least one case where UI and API numbers differ
- [ ] (Optional) whether a BigQuery export is needed — separate approval and cost review

## 3. HubSpot CRM API

- [ ] A HubSpot service key (new legacy private apps can no longer be created), kept in the Keychain — docs/connect-real-accounts.md 4
- [ ] Scopes: `crm.objects.contacts.read`, `crm.objects.deals.read`, `crm.schemas.contacts.read`, `crm.schemas.deals.read` (property definitions) — **no write scopes requested**
- [ ] Real contact property names: `email`, `createdate`, `lifecyclestage`, the MQL/SQL entry date properties (`hs_lifecyclestage_*_date` or `hs_v2_date_entered_*`), UTM capture properties, the gclid property (whether it is `hs_google_click_id`), gbraid/wbraid
- [ ] Deal properties: `amount`, `deal_currency_code`, `pipeline`, `dealstage`, `createdate`, `closedate`, whether multi-currency is used and its exchange rate properties
- [ ] Pipeline and stage IDs (Pipelines API) → the mapping table for `is_new_business` and won/lost stages
- [ ] Associations v4: the contact↔deal type id, the label list, pagination
- [ ] Change history: whether `propertiesWithHistory` provides lifecycle change history → `staging.funnel_stage_events`
- [ ] Reading deleted or archived records (`archived=true`) and handling merged contacts
- [ ] The incremental cursor (`lastmodifieddate`/`hs_lastmodifieddate`) plus the search API result cap → restart cursor design
- [ ] Rate limits per plan (burst / daily) and the 429 response headers
- [ ] Whether the 2026 API version and routing changes are reflected

## 4. First reconciliation after connecting (tied to the W8 exit criteria)

- [ ] Difference between Google Ads UI cost and clicks for the same period and the `mart.spend_daily` totals, with reasons
- [ ] Difference between the GA4 UI exploration report and `staging.ga4_daily`, with reasons
- [ ] Difference between the closed-won total in HubSpot's deal report and `mart.deal_revenue`, with reasons
- [ ] Record a baseline for real-data match coverage (`mart.match_coverage`) → set a target
