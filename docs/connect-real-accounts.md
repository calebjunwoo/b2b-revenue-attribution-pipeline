# Connecting real ad, analytics and CRM accounts (for the account owner)

> Docs checked on **2026-11-23**. The official links below were opened and checked on that date. Platform policies change often, so check again just before connecting.
> This system **only reads**. The code has no path for changing ads or CRM data, uploading customer data or sending offline conversions
> (requests outside the allowlist in `rie/connectors/live_http.py` are refused before they reach the network).
> Secrets (client secret, refresh token, HubSpot token) are stored **only in the macOS Keychain** and never appear on screen, in logs, in files or in chats.
> **Never paste secrets into a chat, issue or document.** Run every command below yourself in a terminal.

## 0. Reference setup (example)

| Item | Value | How this guide handles it |
|---|---|---|
| Google Ads | One ad account, **no MCC** | Leave out `login-customer-id` (press Enter at the MCC question in init-tenant) |
| GA4 | Property exists | Only the property ID is needed |
| HubSpot | Account exists | Issue one service key |
| Cloud project | Created **just for this project** | The Cloud project and OAuth client are not shared with other projects |

Before you start:
- [ ] This repository's `.venv` and a running local PostgreSQL
- [ ] The Google Ads customer ID (10 digits), the GA4 property ID and the HubSpot portal (hub) ID
- [ ] Internal sign-off: what data is read, for what purpose, and how long it is kept

## 1. Least privilege (scopes)

| Source | Requested access | Notes |
|---|---|---|
| GA4 Data API | `https://www.googleapis.com/auth/analytics.readonly` | Read-only scope. The **Viewer** property role is enough |
| Google Ads API | `https://www.googleapis.com/auth/adwords` | Google Ads has **no read-only OAuth scope**. So (1) give the connecting Google user **Read only** access to the ad account, and (2) the code only sends `SELECT` queries to `googleAds:search` |
| HubSpot | `crm.objects.contacts.read`, `crm.objects.deals.read`, `crm.schemas.contacts.read`, `crm.schemas.deals.read` | All read. Do not enable any `.write` scope. Whether contact↔deal association lookups need a separate scope could not be confirmed in the official docs **[to confirm]**; add it if the smoke test returns 403 |

If the Google consent result includes access beyond the two Google scopes above, the auth script refuses to save it.

## 2. Register the non-secret account settings

```bash
.venv/bin/python -m rie.auth.setup init-tenant --tenant live1
```

It asks for the currency, time zone, GA4 property ID, HubSpot portal ID and Google Ads customer IDs. **Press Enter at the MCC question** (none).
The result is saved to `config/tenants.local.json` (git-ignored). `tenant1`/`tenant2` are reserved for synthetic data.

## 3. Google (Ads + GA4): OAuth consent

### 3-1. One-time setup in Google Cloud (a Cloud project just for this project)

1. Create a **new project** in the Google Cloud console (separate from projects used by other tools).
2. Enable the **Google Ads API** and the **Google Analytics Data API** in it.
3. Set up the OAuth consent screen and add only the two Google scopes from table 1. If you leave the consent screen in "Testing", add your own Google account as a test user.
4. Create an OAuth client ID of type **Desktop app** (loopback `http://127.0.0.1:<port>` + PKCE; the script handles this).
5. **Apply for a Google Ads API access level (required):** developer tokens ended on 2026-09-09, and access levels now attach to **the Cloud project that owns the OAuth client**.
   - A new project starts at *Test* and **cannot read production ad accounts**. Apply for **Explorer** on the Google Ads API overview page in Cloud Console (2,880 operations a day on production accounts — enough for this MVP's once-a-day fetch; mostly approved automatically).
   - Projects linked to a free-trial or suspended billing account can be refused.
   - Running the smoke test before approval gives a `CLOUD_PROJECT_NOT_APPROVED_FOR_PRODUCTION` error, and the report shows how to apply for Explorer.
   - **Do not enter a developer token** (it is ignored if sent). This repository never sends one.
6. Check that the connecting Google user has at least **Read only** access to the ad account and at least **Viewer** on the GA4 property. With no MCC, `login-customer-id` is not used.

### 3-2. Run the consent flow

```bash
.venv/bin/python -m rie.auth.setup google --tenant live1
```

- Enter the client ID, then paste the client secret into the **hidden** prompt.
- The Google consent screen opens in your browser. **Sign in with your passkey**, check that only **Google Ads** and **Google Analytics (read-only)** are listed, and allow.
- When it finishes, the terminal shows **only fingerprints** (the first 8 characters of a hash), such as `Saved to the Keychain: ... (fp 1a2b3c4d)`. The access token is discarded, not stored.

## 4. HubSpot: register a service key

Checked 2026-11-23: HubSpot no longer allows new legacy private apps (for existing accounts from 2026-10-26) and recommends
**service keys** for API integrations used within one account. An existing private app token also works the same way.

1. Sign in to HubSpot as a super admin or a user with "Developer tools access".
2. **Development > Keys > Service keys** → **Create service key**. (The changelog also points to Settings > Integrations > Service Keys. The Fall 2026 changelog lists this feature as a public beta.)
3. Name it (for example `rie-readonly`) → **Add new scope** and select only the four HubSpot read scopes from table 1 → Update → Create.
4. Open the key, **Show → Copy**, and paste it straight into the hidden prompt of the command below (do not save it anywhere else).

```bash
.venv/bin/python -m rie.auth.setup hubspot --tenant live1
```

- The token is sent as `Authorization: Bearer <key>`. The docs give no expiry, and HubSpot recommends rotating it about every 6 months. After rotating, run the command again.
- Limits (per the docs): 100 requests per 10 seconds per app (Free/Starter) or 190 (Pro/Enterprise), search 5 per second, associations 100–150 per 10 seconds. The connector sends at most 4 per second.
- API versions: the connector uses `/crm/v3/objects/*` and `/crm/v4/associations/*`, which are still valid. HubSpot is moving to date-based versions (`/crm/objects/2026-09/...`); v4 support ends on 2027-03-30 and v1–v3 in 2027-09 → **switch to the date-based paths before 2027-03** (separate work).

## 5. Check or delete what is stored

```bash
.venv/bin/python -m rie.auth.setup status --tenant live1
```

```bash
.venv/bin/python -m rie.auth.setup remove --tenant live1
```

`status` shows only `stored (fp ........)` / `missing`, never values. To revoke Google's access itself, remove the app under "Third-party apps" in your Google account.

## 6. Smoke test (read-only, reconciled against the source)

Real calls happen **only in commands run with the environment variable `RIE_ENABLE_LIVE_HTTP=1`**. Run each source separately.

```bash
RIE_ENABLE_LIVE_HTTP=1 .venv/bin/python -m rie.smoke --tenant live1 --source google_ads --days 7
```

```bash
RIE_ENABLE_LIVE_HTTP=1 .venv/bin/python -m rie.smoke --tenant live1 --source ga4 --days 7
```

```bash
RIE_ENABLE_LIVE_HTTP=1 .venv/bin/python -m rie.smoke --tenant live1 --source hubspot --max-pages 20
```

Each command:
1. Reads the last N days up to yesterday with the connector (for HubSpot, at most N pages) into `raw` in the local DB (as `rie_app`, this tenant's rows only).
2. Fetches the same range separately as an **aggregate query** from the source API: Ads, account-level totals `FROM customer`; GA4, totals with no dimensions; HubSpot, the search `total`.
3. Writes `reports/smoke_live1_<source>_<time>.md` comparing the two (aggregates only, no personal data, git-ignored). It shows `OK` when they match, or `CHECK` with the differences.

Common reasons for differences (also listed under "Notes" in the report):
- Ads: dates are in the **ad account's time zone**; removed campaigns; late conversion restatements.
- GA4: `(other)` rows or thresholding when there are many dimensions (see the official reporting data expectations).
- HubSpot: only part was fetched with `--max-pages` (run the same command again to continue), or records created during the run.

HubSpot search is limited to **10,000 results** per query, 200 per page, and **5 requests per second** per account (checked 2026-11-23).
The connector sends at most 4 per second, and if a query would exceed 10,000 results it fails with `search_limit_exceeded` instead of silently dropping data.

## 7. What to check after connecting (no secrets involved)

- Check the smoke test results (OK/CHECK) and the aggregate numbers in the report files. Secrets never appear in reports.
- Do not run the pipeline on real accounts until all three smoke tests are OK.

## Official references (checked 2026-11-23)

| Topic | Link |
|---|---|
| Google Ads OAuth (scope, login-customer-id) | https://developers.google.com/google-ads/api/docs/oauth/single-user-authentication |
| Google Ads API access levels (Test/Explorer/Basic/Standard) | https://developers.google.com/google-ads/api/docs/api-policy/access-levels |
| Google Ads developer token retirement (2026-09-09) | https://developers.google.com/google-ads/api/docs/api-policy/developer-token |
| Google Ads first call (Cloud project access level, CLOUD_PROJECT_NOT_APPROVED_FOR_PRODUCTION) | https://developers.google.com/google-ads/api/docs/get-started/make-first-call |
| Google Ads API versions (latest v26.2) / sunset schedule | https://developers.google.com/google-ads/api/docs/release-notes · https://developers.google.com/google-ads/api/docs/sunset-dates |
| GA4 Data API (analytics.readonly, v1beta runReport) | https://developers.google.com/analytics/devguides/reporting/data/v1/quickstart-client-libraries |
| Desktop app OAuth (loopback, PKCE) | https://developers.google.com/identity/protocols/oauth2/native-app |
| HubSpot legacy private apps (no new ones) | https://developers.hubspot.com/docs/apps/legacy-apps/private-apps/overview · https://developers.hubspot.com/changelog/legacy-private-app-creation-sunset |
| HubSpot service keys (issuing and rotating) | https://developers.hubspot.com/docs/apps/developer-platform/build-apps/authentication/account-service-keys |
| HubSpot Fall 2026 changelog / legacy API end-of-support schedule | https://developers.hubspot.com/changelog/fall-2026-spotlight · https://developers.hubspot.com/changelog/legacy-apis-and-legacy-apps-whats-going-unsupported-and-when |
| HubSpot usage limits | https://developers.hubspot.com/docs/developer-tooling/platform/usage-guidelines |
| HubSpot scopes | https://developers.hubspot.com/docs/apps/developer-platform/build-apps/authentication/scopes |
| HubSpot CRM search limits | https://developers.hubspot.com/docs/api-reference/search/guide |

## Checklist for the account owner

1. Create a Cloud project just for this project → enable the Ads API and the Analytics Data API → create a desktop OAuth client
2. In the same project, **apply for Google Ads API Explorer access** (and confirm approval)
3. Run the auth scripts in order: `init-tenant` → `google` → `hubspot` (press Enter at the MCC question)
4. Issue a HubSpot service key with the four read scopes and paste it into the `hubspot` command
5. Confirm storage with `status` → run the three smoke tests → check the results (OK/CHECK) and the aggregate numbers in the reports
