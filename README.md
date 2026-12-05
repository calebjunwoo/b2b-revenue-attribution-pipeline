# B2B revenue attribution pipeline

[![CI](https://github.com/calebjunwoo/b2b-revenue-attribution-pipeline/actions/workflows/ci.yml/badge.svg?branch=master)](https://github.com/calebjunwoo/b2b-revenue-attribution-pipeline/actions/workflows/ci.yml)

A Python and SQL pipeline that joins Google Ads spend, GA4 sessions and HubSpot contacts and deals, then reports what paid search actually produced in the CRM. Every KPI comes with how complete its data was and which assumptions it rests on.

All numbers in this repository come from seeded synthetic data. It has no connection to real accounts.

## Problem

In B2B, the conversions an ad platform reports are not leads, and leads are not revenue. To connect spend to closed deals you have to join three systems that disagree: UTM tags go missing, the same person appears twice with different email casing, a gclid points to one campaign while the UTM points to another, deals link to several contacts, and the months don't line up across time zones and currencies. Most dashboards pick an answer and hide the conflict.

## Solution

- Layered schemas: `raw` holds source records as fetched, `staging` cleans and types them, `mart` holds matched facts and KPIs. Reloading inserts 0 rows, and rebuilding gives identical checksums.
- Deterministic matching: A contact is `direct` only when its gclid exists in Google Ads click data, `declared` when the UTM campaign matches exactly, `aggregate_only` when we only know it was paid search, and `unknown` otherwise. When the evidence conflicts the record is held as `conflicted`, not guessed. Held records go to `mart.unmatched_pool` with a reason code.
- 20 KPIs, from spend to CPL, cost per SQL, pipeline created and attributed ROAS. Each row carries its date basis, source, completeness, join coverage and warnings such as `attribution_not_causal` or `pipeline_is_not_bookings`.
- Connectors for Google Ads, GA4 and HubSpot with incremental sync, retries on 429 and 503, and resume after hitting a quota. Live HTTP is off by default.
- Multi-tenant: Postgres row-level security on every tenant table, under an app role that can't bypass it. The code refuses to run if it connects as a role that could.
- API and dashboard: FastAPI metrics API with roles, audit logs and token and PII masking in logs. A Next.js and TypeScript dashboard covers overview, funnel, match coverage, pipeline quality, data health, and drilldown from any KPI to its source records.

## Results

- 271 Python tests and 7 dashboard tests pass, and the dashboard type-checks (checked 2026-12-05, Python 3.13, PostgreSQL 16).
- A separate Python oracle recomputes every attribution and KPI straight from the fixtures without sharing code with the SQL. It matches the SQL for 2 tenants × 4 periods × 20 KPIs, including completeness and join coverage. See `reports/kpi_results_tenant1.md`.
- 36 hand-written golden cases check the intended matching rules.
- The fake-API connector path produces the same result as loading fixtures directly, down to checksums on 11 tables.
- The tests catch real mistakes: switching the per-person time zone conversion to UTC fails 5 tests, and turning off the deal conflict rule fails 2.

The synthetic data includes the problems above on purpose: missing UTMs, duplicate contacts, gclid and UTM conflicts, 1:N and N:M associations, AUD, USD, NZD and JPY with a missing JPY rate, month boundaries across UTC and Melbourne time including DST changes, archived and orphaned records, GA4 thresholding and NULL deal amounts.

## Architecture

```mermaid
flowchart LR
  subgraph Sources
    GA[Google Ads]
    G4[GA4]
    HS[HubSpot]
  end
  GA --> C[Connectors<br/>incremental, retries]
  G4 --> C
  HS --> C
  C --> RAW[(raw)]
  RAW --> STG[(staging)]
  STG --> MATCH[Deterministic matching]
  MATCH --> MART[(mart + unmatched_pool)]
  MART --> KPI[20 KPIs with completeness and warnings]
  KPI --> API[FastAPI]
  API --> DASH[Next.js dashboard]
  ORACLE[Python oracle] -.->|independent check| KPI
```

| Path | What it does |
|---|---|
| `rie/generate.py` | Seeded synthetic data generator |
| `rie/connectors/` | Google Ads, GA4 and HubSpot connectors, fake APIs, live transport |
| `migrations/` | `ops`, `raw`, `staging`, `mart` schemas and RLS |
| `sql/10_staging.sql` to `sql/50_quality.sql` | Transform, match, build marts, compute KPIs, run quality checks |
| `rie/oracle.py` | Independent expected-value calculator |
| `rie/api/` | FastAPI metrics API |
| `dashboard/` | Next.js and TypeScript dashboard |
| `data_dictionary.md` | Units, time zones, CRM stages, join keys, matching rules, KPI definitions, assumptions |
| `docs/ERD.md` | Entity relationship diagram |

## Run it

Requires Python 3.13+ and PostgreSQL 16+ with a database named `revenue_engine`.

```sh
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m rie.generate --seed 42
.venv/bin/python -m rie.cli all        # migrate, load both tenants, transform, write the KPI report
```

API and dashboard:

```sh
RIE_ENV=dev .venv/bin/uvicorn rie.api.app:app --port 8800
npm --prefix dashboard install && npm --prefix dashboard run dev   # http://127.0.0.1:3800
```

## Tests

```sh
.venv/bin/python -m pytest -q
npm --prefix dashboard test
```

`pytest` drops and recreates the `ops`, `raw`, `staging` and `mart` schemas in `revenue_engine`, and refuses to run against any other database name.

## Limits

- Real API field names and limits are not confirmed yet. Open items are tagged in `data_dictionary.md` and `docs/connectors.md`.
- The oracle and the SQL were written by the same person from the same spec, so a mistake in the spec itself is only caught by the golden cases and review.
- Per-user access control (who can see which tenant) is not built yet.
- `data_dictionary.md` and the documents under `docs/` are written in Korean.
