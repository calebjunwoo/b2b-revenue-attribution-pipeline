# Data Dictionary — Revenue Intelligence Engine (v0.1, 2026-11-21)

> Status: **draft based on synthetic data.** Nothing here was confirmed against real Google Ads / GA4 / HubSpot accounts.
> Labels: **[assumption]** = a definition each company (tenant) must agree on; for now this repository picks a provisional value.
> **[to confirm]** = a fact to verify against platform docs and real accounts in W3–W4.
> If this document disagrees with `sql/` or `rie/oracle.py`, that is a bug. When a rule changes, change all three and bump the version.

## 1. Scope and principles

- Funnel: `Ad Spend → Leads → MQL → SQL → Opportunity → Closed-won` (B2B, new-business pipeline).
- Layers: `raw` (source snapshots) → `staging` (normalization, merging, matching) → `mart` (KPIs and dashboard). Operational metadata lives in `ops`.
- **Deterministic matching only.** There are no probabilistic, similarity or AI-inferred links (CHECK constraint on `staging.identity_matches.match_kind`).
- With no evidence the result is `unknown`; with contradictory evidence it is `conflicted`. Both are **held** and kept in `mart.unmatched_pool` with the reason.
- Every KPI row has `date_basis`, `source_systems`, `currency`, `completeness` (plus `join_coverage` for attribution KPIs), `warnings` and `sql_ref`.
- `NULL` means "cannot be calculated" (zero denominator, no conversion rate, etc.) and is not the same as `0`.
- Attribution ≠ correlation ≠ incremental (causal) lift. This system stops at attribution.

## 2. Definitions by source system

### 2.1 Google Ads (`raw.ads_campaign_daily`, `raw.ads_click_view`)

| Field | Unit / format | Description |
|---|---|---|
| `cost_micros` | Integer, account currency × 1,000,000 | Ad spend. `cost = cost_micros / 1e6` (staging). |
| `account_currency` | ISO 4217 | Fixed when the account is created **[to confirm: the real value per account]**. |
| `account_timezone` | IANA tz | Fixed when the account is created. `date_local` (= `segments.date`) is **a date in this time zone**. |
| `clicks`, `impressions` | Integer | Platform totals. |
| `conversions` | Decimal | Conversions reported by the platform. Affected by conversion action settings, the attribution model and conversion lag, and recalculated later → never treated as CRM leads (`aggregate_only`). |
| `fetched_at` | timestamptz (UTC) | Fetch time. Re-fetching the same (campaign, date) adds a new snapshot row. Staging uses the latest `fetched_at`. |
| `click_view.gclid` → `campaign_id` | String | The **only direct evidence** that ties a gclid to a campaign. **[to confirm]** click_view is reportedly queried one day at a time with a limited lookback; confirm retention and query limits in the real API docs in W3. |

Synthetic fixture: two accounts — `1110000001` (AUD, Australia/Melbourne, campaigns 2001–2003) and `1110000002` (USD, America/Los_Angeles, campaigns 2101–2102).

### 2.2 GA4 (`raw.ga4_reports`)

| Field | Description |
|---|---|
| `date_local` | Date in the **property time zone**. |
| `dimension_json` | `sessionSource`, `sessionMedium`, `sessionCampaignName` (session-scoped dimensions). |
| `metric_json.sessions` | Session count. **Not a count of people.** |
| `metric_json["keyEvents:generate_lead"]` | Key event count. **Not the same as CRM contacts created.** |
| `report_metadata.subject_to_thresholding` | Flagged per response (that day's report). When true, some rows that day may be hidden → every row of that day is left out of completeness and a warning is added. **[to confirm]** the real field name in the Data API response metadata (assumed `subjectToThresholding`). |
| `requested_at` | Request time. Recent dates can change because of processing lag, so re-requested snapshots are kept. |

GA4 users and sessions are never linked to HubSpot contacts at the person level. GA4 KPIs always carry an `aggregate_only` warning.

### 2.3 HubSpot (`raw.hubspot_contacts`, `raw.hubspot_deals`, `raw.hubspot_associations`)

**Timestamps:** the ISO-8601 UTC strings from the API are stored as `timestamptz`, and reporting dates are converted to the tenant's reporting time zone.

Contact properties (props_json):

| Property | Use | Notes |
|---|---|---|
| `email` | Person-level merge key | Staging stores only `sha256(lower(trim(email)))`, never the raw email. |
| `createdate` | Lead creation time | |
| `lifecyclestage` | Current stage | Internal values: subscriber, lead, marketingqualifiedlead, salesqualifiedlead, opportunity, customer, evangelist, other. |
| `hs_lifecyclestage_marketingqualifiedlead_date` | MQL entry time | **[assumption]** MQL = a person with this property. **[to confirm]** some portals may need the `hs_v2_date_entered_*` properties. |
| `hs_lifecyclestage_salesqualifiedlead_date` | SQL entry time | **[assumption]** SQL = a person with this property. |
| `utm_source`, `utm_medium`, `utm_campaign` | Declared source | **[assumption]** custom properties captured by form hidden fields. Not standard properties. |
| `hs_google_click_id` | gclid | **[assumption / to confirm]** a gclid captured by the HubSpot ads integration or a hidden field. Confirm the property name in the real portal. |
| `gbraid`, `wbraid` | Click parameters for iOS app / web measurement | **[assumption]** custom properties. Individual click → campaign lookup is assumed impossible, so they are used only as `aggregate_only` evidence. |
| `hs_analytics_source` | HubSpot original source (auto-classified) | `aggregate_only` evidence only when it is `PAID_SEARCH`. Other values are not used for attribution in the MVP **[assumption]**. |

Deal:

| Field | Description |
|---|---|
| `amount` | Deal amount (string → numeric). Can be NULL. **[assumption]** Until the portal's policy on tax, discounts and refunds is confirmed, it is called only "closed-won deal amount". |
| `currency` (`deal_currency_code`) | ISO 4217. Differs per deal in multi-currency portals. |
| `pipeline` | `default` = new business **[assumption]**. Other pipelines such as `renewals` are excluded from new-business KPIs. |
| `stage` (`dealstage`) | Default pipeline internal values: appointmentscheduled, qualifiedtobuy, presentationscheduled, decisionmakerboughtin, contractsent, closedwon, closedlost. **[to confirm]** the mapping of custom stage IDs per portal. |
| `createdate`, `closedate` | Create / close time (UTC). |
| `archived` | Deleted (archived) records. Excluded from staging; references go to `unmatched_pool`. |

Association: `association_type_id = 4` (contact → deal, HubSpot's default definition) **[to confirm: the v4 API type id / label]**. Labels (e.g. "Decision maker") are stored but not used by the MVP rules.

## 3. Time zones and date_basis

- Tenant reporting time zone: `ops.tenants.reporting_timezone` (fixture: `Australia/Melbourne`, switching from AEST+10 to AEDT+11 on 2026-10-04).
- HubSpot times are converted from UTC to dates in the reporting time zone. Example: `2026-09-30T14:30Z` = Melbourne `2026-10-01 00:30` → **an October lead**.
- Google Ads and GA4 arrive as daily data only, so they are **not redistributed**; each account's or property's own date is used as is. If an account time zone differs from the reporting time zone, the warning `account_timezone_differs_from_reporting_timezone` is added.

| date_basis | Meaning |
|---|---|
| `ads_account_local_date` | Date in the Google Ads account time zone (`segments.date`) |
| `ga4_property_local_date` | Date in the GA4 property time zone |
| `lead_created` | The person's (after merging) first contact `createdate`, in the reporting time zone |
| `mql_entered` / `sql_entered` | The person's MQL/SQL entry time (earliest across their contacts), in the reporting time zone |
| `deal_created` / `deal_closed` | Deal `createdate` / `closedate`, in the reporting time zone |
| `a:x\|b:y` | A ratio KPI whose numerator and denominator use different bases (warning `mixed_date_basis`) |

## 4. Currency and exchange rates

- Tenant base currency: `ops.tenants.base_currency` (fixture: AUD).
- Exchange rates: `raw.fx_rates(rate_date, from_ccy, to_ccy, rate, provider)` → `staging.fx_rates` (if several providers cover the same date and pair, the first by name wins). **[assumption]** the production rate source (e.g. central bank rates) is not decided.
- Rate date used: ad spend = `date_local`, pipeline = deal create date (reporting time zone), won amount = deal close date (reporting time zone).
- Calculation: `round(amount × rate, 2)` **per row**, then summed (ROUND_HALF_UP).
- **No exchange rate → not summed** (the JPY deal in the fixture). That amount drops out of the KPIs, completeness goes down, and it stays in `unmatched_pool(reason=missing_fx_rate)`.

## 5. Join keys

### 5.1 Key list

| Key | Where | Links to | Confidence |
|---|---|---|---|
| gclid (`hs_google_click_id`) | HubSpot contact ↔ Ads click_view | A specific campaign | `direct` (only when found in click_view) |
| `utm_campaign` = campaign name (normalized) or campaign_id | HubSpot contact ↔ Ads campaign dimension | A specific campaign | `declared` |
| `utm_medium` → non-ad channel | HubSpot contact | A channel (email etc.) | `declared` (no campaign) |
| Paid-search UTM with no confirmed campaign / gbraid·wbraid / `hs_analytics_source=PAID_SEARCH` | HubSpot contact | The paid_search channel (platform level) | `aggregate_only` |
| email (exact match, hashed) | contact ↔ contact | The same person | Merge (`email_hash_dedupe`) |
| association | contact ↔ deal | deal | `crm_association` |

Normalization: text is `collapse whitespace → trim → lowercase`, and an empty string becomes NULL (`staging.norm_text`). Emails are `trim → lower`. A contact without an email is one person and is **never merged on other fields**.

### 5.2 utm_medium → channel

| utm_medium (normalized) | Channel |
|---|---|
| cpc, ppc, paid_search, paidsearch | paid_search |
| email, newsletter | email |
| paid_social, paidsocial | paid_social |
| social, organic_social | organic_social |
| referral | referral |
| organic | organic_search |
| Any other value, or a source with no medium | other |
| Neither present | (none) |

**[assumption]** Replace with each company's UTM rulebook.

## 6. Matching and attribution rules (model = `deterministic_v1`)

The attribution key is a `channel|campaign_ref` string (e.g. `paid_search|2001`, `email|utm:nov_newsletter`; aggregate is `paid_search|`).

### 6.1 Contact level

1. **Click evidence**: if the gclid hash is in `staging.ads_clicks` → `paid_search|<campaign>`.
2. **UTM evidence**: if utm_campaign exactly equals a campaign name or ID → `paid_search|<campaign>`; otherwise, if the channel is not paid_search → `<channel>|utm:<utm_campaign>`.
3. Decision:
   - Both click and UTM exist but the keys differ → `conflicted` (`click_vs_utm_conflict`)
   - Click exists → `direct`
   - UTM exists → `declared`
   - Paid-search UTM (no confirmed campaign) / gbraid·wbraid / `hs_analytics_source=PAID_SEARCH` → `aggregate_only`
   - Nothing → `unknown` (`gclid_not_in_click_view` or `no_tracking_evidence`)

### 6.2 Person level (contacts sharing an email)

- Any contact conflicted → `conflicted` (`contact_level_conflict`)
- Two or more distinct keys among direct/declared contacts → `conflicted` (`duplicate_contacts_disagree`)
- One key → that key, at the strongest level among them (direct > declared)
- No key but some aggregate_only → `aggregate_only`
- Otherwise `unknown`

### 6.3 Deal level (association → person)

- No linked (non-archived) person → `unknown` (`no_associated_contacts`)
- Any linked person conflicted → `conflicted` (`associated_person_conflicted`)
- Two or more distinct direct/declared keys among linked people → `conflicted` (`associated_persons_disagree`)
- One key → that key (an unknown colleague is not counter-evidence, so it is ignored)
- No key but some aggregate_only → `aggregate_only`, otherwise `unknown`

**1:N policy:** when one person is linked to several deals, each deal takes that person's attribution as is.
**N:M policy:** when several people are linked to one deal, the rules above settle on **a single attribution**. Amounts are not split (split attribution belongs to the P1 model comparison). If the evidence disagrees, nothing is picked arbitrarily; the deal is held as conflicted. **[assumption]**

### 6.4 Confidence levels and status

| status | confidence_level | campaign_id |
|---|---|---|
| attributed | direct | Present (click_view evidence) |
| attributed | declared | Present for an ad campaign, absent for a non-ad channel |
| attributed | aggregate_only | Always absent (platform-level comparison only) |
| unknown | unknown | Absent |
| conflicted | unknown | Absent |

Enforced by DB CHECK constraints (`staging.attribution`).

## 7. The 20 KPIs (`mart.kpi_results`, monthly; November is days 1–15, partial)

"New deal" = a non-archived deal with `pipeline='default'`. "Paid-attributed" = a deal with `channel='paid_search'` and a `campaign_id` (direct/declared).

| # | KPI | Definition | date_basis | source | completeness | Caveats / warnings |
|---|---|---|---|---|---|---|
| 1 | spend | Σ round(cost × fx, 2) | ads_account_local_date | google_ads | Converted (campaign × day) rows / (campaigns × days) | Missing days, time zone differences, daily rates |
| 2 | clicks | Σ clicks | 〃 | google_ads | Rows present / rows expected | |
| 3 | impressions | Σ impressions | 〃 | google_ads | 〃 | |
| 4 | ads_platform_conversions | Σ platform conversions | 〃 | google_ads | 〃 | Not CRM-verified, aggregate_only |
| 5 | ga4_sessions_paid_search | Σ sessions (medium → paid_search) | ga4_property_local_date | ga4 | 1 − share of thresholded rows | Sessions ≠ people |
| 6 | ga4_generate_lead_events | Σ keyEvents:generate_lead | 〃 | ga4 | 〃 | Events ≠ contacts |
| 7 | leads | People created in the period (after email merging) | lead_created | hubspot | 1 | |
| 8 | mqls | People entering MQL in the period | mql_entered | hubspot | Share of MQL-or-later people with an entry date | **[assumption]** MQL definition |
| 9 | sqls | People entering SQL in the period | sql_entered | hubspot | Share of SQL-or-later people with an entry date | **[assumption]** SQL definition |
| 10 | opportunities | New deals created in the period | deal_created | hubspot | 1 | **[assumption]** Opportunity = a new-pipeline deal is created |
| 11 | pipeline_created | Σ amount at the create-date rate | deal_created | hubspot | Share of deals with an amount and a rate | Not won revenue |
| 12 | won_deals | New deals closed-won in the period | deal_closed | hubspot | 1 | |
| 13 | closed_won_revenue | Σ amount at the close-date rate | deal_closed | hubspot | Share of won deals with an amount and a rate | Not accounting revenue recognition |
| 14 | win_rate | won ÷ (won + lost), closed in the same period | deal_closed | hubspot | 1 | Zero denominator → NULL |
| 15 | cpl | spend ÷ leads | spend:…\|leads:… | google_ads, hubspot | Same as spend | Denominator includes non-ad leads |
| 16 | cost_per_mql | spend ÷ mqls | mixed | 〃 | min(spend, mql) | 〃 |
| 17 | cost_per_sql | spend ÷ sqls | mixed | 〃 | min(spend, sql) | 〃 |
| 18 | paid_search_sourced_pipeline | Σ pipeline (paid-attributed deals) | deal_created | hubspot, google_ads | Same as pipeline; join_coverage = share of new deals that are direct/declared | Excludes aggregate/unknown/conflicted; not causal |
| 19 | roas_attributed | Paid-attributed won revenue ÷ spend | mixed | 〃 | min(spend, revenue); join_coverage = share of won deals that are direct/declared | Not platform ROAS, not causal, period cohorts differ |
| 20 | paid_media_cac_proxy | spend ÷ paid-attributed won deals | mixed | 〃 | Same as spend | Ad spend only (not full CAC); **[assumption]** one won new deal = one new customer |

Amounts round to 2 decimals and ratios to 4. Zero denominator → NULL. With zero deals in a period the total is 0; with deals that all cannot be converted, it is NULL.

## 8. Assumptions (provisional until the tenant agrees)

| ID | Assumption | Where to change |
|---|---|---|
| A1 | MQL/SQL = the HubSpot lifecycle entry date property exists | `sql/10_staging.sql`, `rie/oracle.py` |
| A2 | Opportunity = a deal created in the `default` pipeline | `sql/10_staging.sql` (`is_new_business`) |
| A3 | Closed-won amount = deal `amount` (tax, discounts and refunds not applied) | KPIs 13, 19 |
| A4 | UTM/gclid/gbraid are captured as custom contact properties | §2.3 |
| A5 | Only exact email matches are merged into the same person | `staging.contacts.person_id` |
| A6 | N:M deals are not split; a single attribution, or conflicted if evidence disagrees | §6.3 |
| A7 | Rate source = first provider by name, daily rates | §4 |
| A8 | Only PAID_SEARCH in `hs_analytics_source` counts as aggregate evidence | §6.1 |
| A9 | One won new deal = one new customer (CAC proxy) | KPI 20 |
| A10 | Reporting period = calendar month in the reporting time zone | `mart.reporting_periods` |

## 9. Mapping cases (fixtures/tenant1/golden_cases.json)

36 cases written as "intent", separately from the rules. `tests/test_matching.py::test_golden_cases` checks them against the SQL results.

| Case | Input | Expected |
|---|---|---|
| 90001 | gclid (click_view: 2001) + UTM 2001 | direct 2001 |
| 90002 | gclid only (USD/LA account 2102) | direct 2102 |
| 90003 | utm_campaign `"  generic search AU "` | declared 2002 |
| 90004 | utm_campaign `"2003"` (ID) | declared 2003 |
| 90005 / 90006 / 90007 / 90019 | google/cpc with no campaign / original source only / gbraid only / campaign name typo | aggregate_only, no campaign |
| 90008 | No evidence | unknown (no_tracking_evidence) |
| 90009 | gclid not in click_view | unknown (gclid_not_in_click_view) |
| 90010 | gclid 2001 vs UTM 2101 | conflicted |
| 90011+90111 | Same email (case and whitespace differ), same campaign | One person, direct 2002 |
| 90012+90112 | Same email, different campaigns | conflicted (duplicate_contacts_disagree) |
| 90013 | newsletter/email | declared email, no campaign |
| 90014 / 90015 / 90016 | UTC 9/30 14:30, 10/31 13:15, 10/31 12:45 | October / November (after DST) / October |
| 90017 | Archived contact | Excluded |
| 90018 / 90118 | No email | Two separate people |
| 90020 | SQL stage but no MQL entry date | Not counted as MQL, completeness < 1 |
| 80001 | Direct contact + a link to a contact that does not exist | direct 2001; the orphan link goes to the held list |
| 80002 | A 2001 person + a 2002 person | conflicted |
| 80003 | Linked to a duplicate (non-primary) contact, NZD | Person-level direct 2002, converted |
| 80004 / 80012 | unknown + declared / unknown + aggregate | declared 2003 / aggregate_only |
| 80005 / 80015 | No links / linked only to an archived contact | unknown (no_associated_contacts) |
| 80006 / 80007 | JPY (no rate) / amount NULL | Excluded from revenue totals |
| 80008 | Archived deal | Excluded |
| 80009 | Closed UTC 10/31 13:30 | November revenue |
| 80010 / 80011 | Two deals for one person (1:N) | Both direct 2102 |
| 80013 | renewals pipeline | Excluded from new-business KPIs |
| 80014 | Linked to a conflicted person | conflicted |

## 10. Change history

| Version | Date | Change |
|---|---|---|
| 0.1 | 2026-11-21 | W1–W2 draft (synthetic data) |
| 0.2 | 2026-11-21 | GA4 thresholding moved to per-response (daily) flags (fixture v2), connector path added (`docs/connectors.md`), RLS |
