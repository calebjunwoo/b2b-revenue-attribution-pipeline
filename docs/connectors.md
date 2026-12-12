# Connectors (W3–W4): read-only, built on fake APIs

> Not connected to real Google Ads / GA4 / HubSpot accounts. The default transport is `DisabledTransport`, which
> builds requests but never sends them (an attempt raises `TransportDisabled` → sync_runs `failed/transport_disabled`).
> Tests run only against the fake APIs in `rie/connectors/fake_apis.py` (generated deterministically from the fixtures).
> Sample responses: `fixtures/api_responses/*.json` (`python -m rie.connectors.fake_apis --record`).

## Structure

| File | Role |
|---|---|
| `rie/connectors/base.py` | `Request`/`Response`, `Transport`, `DisabledTransport`, `RetryPolicy`, `Unit`, the `SourceAdapter` interface |
| `rie/connectors/google_ads.py` | `googleAds:search` (daily campaign metrics, click_view) → `raw.ads_campaign_daily`, `raw.ads_click_view` |
| `rie/connectors/ga4.py` | `runReport`, one day at a time → `raw.ga4_reports` |
| `rie/connectors/hubspot.py` | CRM v3 search (incremental) and list (archived), v4 association batch read → `raw.hubspot_*` |
| `rie/connectors/runner.py` | Resume from the cursor → commit per page → record in `ops.sync_runs` |
| `rie/connectors/factory.py` | Builds the three adapters from tenant settings (default transport = Disabled) |

## Common rules

- **Commit unit = one response page.** The raw insert and the `ops.sync_runs.cursor` update share a transaction → after a mid-run failure the committed pages remain, and the next run continues from that cursor.
- **Idempotent:** the raw PK is a snapshot key (including fetch time), so re-inserting the same response adds 0 rows. Values fetched again at a new time are a new snapshot, and staging uses only the latest.
- **Retries:** only 429 and 500/502/503/504. `Retry-After` first, otherwise `base × 2^(n-1)` (capped at `max_delay`). Attempts are limited to 1–10 (default 5); unlimited retries are impossible. Other 4xx fail immediately.
- **Records:** `ops.sync_runs` stores status, cursor, pages, rows_read, rows_inserted, http_retries, http_429 and error_code (`rate_limited`, `http_403`, `transport_disabled`, `search_limit_exceeded`, etc.).
- **Null properties:** properties HubSpot returns as null are not put in raw `props_json` (treated the same as no value).
- Every write happens only as the app role `rie_app` with `rie.tenant_id` set (RLS).

## Incremental cursors by source

| Source | Cursor | On a new run |
|---|---|---|
| Google Ads | Next date per account × {campaign, click} + pageToken, `complete` | campaign re-reads `lookback_days` (default 3) to pick up late conversion restatements; click continues |
| GA4 | Next date + offset, `complete` | Re-requests `lookback_days` (default 3) |
| HubSpot | phase (contacts search → archived contacts → deals search → archived deals), after, max modified time per object | Searches only after the last completed run's max modified time; archived lists are read in full each time |

## How the fake responses relate to the fixtures

The fake APIs return the "current state" as of `as_of` (the latest snapshot per record before as_of). So raw from the connector
path has fewer snapshot rows than the fixture path (past snapshots cannot be fetched again from an API), but staging, mart and KPIs
must be the same. `tests/test_connector_pipeline.py` checks this with checksums over 2 tenants × 11 tables and the KPI expectations.

**Fixture v2 change:** the GA4 API flags thresholding per response (report), so the generator moved from per-row to per-date flags
(same random sequence, all other data unchanged). As a result no KPI value changed; only the completeness of two GA4 KPIs did.

## [To confirm] — check against the official docs before connecting a real account

| Item | Current assumption |
|---|---|
| Google Ads API version | `v26` (`API_VERSION`) |
| Google Ads page size | Fixed by the server; small in the fake to exercise pagination |
| click_view | Requires a single-day `segments.date` filter; limited lookback |
| `metrics.conversions` format | JSON number (double); int64 values are strings |
| GA4 key event metric name | `keyEvents:generate_lead` |
| GA4 thresholding metadata field | `metadata.subjectToThresholding` (per response) |
| GA4 quota | `propertyQuota` in responses to `returnPropertyQuota: true` |
| HubSpot search | 10,000 result cap (exceeding it fails with `SearchLimitExceeded`), limit max 200, date filter value = ms epoch |
| HubSpot associations | v4 batch read, default contact↔deal typeId (deal→contact 3), label = USER_DEFINED, response format for inputs without associations, association lookups on archived deals |
| HubSpot association changes | If they do not update the deal's `hs_lastmodifieddate`, association-only changes are missed incrementally → whether a periodic full association re-read is needed |
| HubSpot 429 | Whether `Retry-After` is sent, and the names of the daily/burst limit headers |
| HubSpot 2026 API versions and routing | See the 2026 changelog |
| Exchange rates | Outside these three APIs. Source not decided → loaded from fixtures only for now |
