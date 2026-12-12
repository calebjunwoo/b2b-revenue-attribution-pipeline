# B2B revenue attribution pipeline

[![CI](https://github.com/calebjunwoo/b2b-revenue-attribution-pipeline/actions/workflows/ci.yml/badge.svg?branch=master)](https://github.com/calebjunwoo/b2b-revenue-attribution-pipeline/actions/workflows/ci.yml)

A Python and SQL pipeline that joins Google Ads spend, GA4 sessions and HubSpot contacts and deals, then reports what paid search actually produced in the CRM. Every KPI comes with how complete its data was and which assumptions it rests on.

All numbers in this repository come from seeded synthetic data. It has no connection to real accounts.

## Problem

In B2B, the conversions an ad platform reports are not leads, and leads are not revenue. To connect spend to closed deals you have to join three systems that disagree: UTM tags go missing, the same person appears twice with different email casing, a gclid points to one campaign while the UTM points to another, deals link to several contacts, and the months don't line up across time zones and currencies. Most dashboards pick an answer and hide the conflict.

## Run it

Requirements: Python 3.11+, PostgreSQL 16, Node 20+ for the dashboard. Copy `.env.example` to `.env`, create the database and the restricted app role, then:

```bash
python -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python -m rie.migrate
.venv/bin/python -m rie.seed
.venv/bin/python -m rie.pipeline
.venv/bin/python -m rie.api
```

Health is at `GET /health`. The dashboard is in `dashboard/`; see `dashboard/README.md`.

## Design choices

- Layered schemas: `raw` holds source records as fetched, `staging` cleans and types them, `mart` holds matched facts and KPIs. Reloading inserts 0 rows, and rebuilding gives identical checksums.
- Deterministic matching: A contact is `direct` only when its gclid exists in Google Ads click data, `declared` when the UTM campaign matches exactly, `aggregate_only` when we only know it was paid search, and `unknown` otherwise. When the evidence conflicts the record is held as `conflicted`, not guessed. Held records go to `mart.unmatched_pool` with a reason code.
- 20 KPIs, from spend to CPL, cost per SQL, pipeline created and attributed ROAS. Each row carries its date basis, source, completeness, join coverage and warnings such as `attribution_not_causal` or `pipeline_is_not_bookings`.
- Connectors for Google Ads, GA4 and HubSpot with incremental sync, retries on 429 and 503, and resume after hitting a quota. Live HTTP is off by default.
- Multi-tenant: Postgres row-level security on every tenant table, under an app role that can't bypass it. The code refuses to run if it connects as a role that could.
- API and dashboard: FastAPI metrics API with roles, audit logs and token and PII masking in logs. A Next.js and TypeScript dashboard covers overview, funnel, match coverage, pipeline quality, data health, and drilldown from any KPI to its source records.

### Architecture

PostgreSQL holds the data; SQL in `sql/` does the matching and KPI work; Python in `rie/` handles connectors, orchestration, the API and the oracle. See `docs/architecture.md` for the layers and data flow, `docs/adr/` for the decisions and `data_dictionary.md` for every table and KPI.

## Verification

- 271 Python tests and 7 dashboard tests pass, and the dashboard type-checks (checked 2026-12-05, Python 3.13, PostgreSQL 16).
- A separate Python oracle recomputes every attribution and KPI straight from the fixtures without sharing code with the SQL. It matches the SQL for 2 tenants × 4 periods × 20 KPIs, including completeness and join coverage. See `reports/kpi_results_tenant1.md`.
- 36 hand-written golden cases check the intended matching rules.
- The fake-API connector path produces the same result as loading fixtures directly, down to checksums on 11 tables.
- CI runs ruff, mypy, a migration upgrade-downgrade-upgrade cycle, pytest, and the dashboard typecheck, tests and build on every push.

```bash
.venv/bin/python -m pytest
cd dashboard && npm test
```

Tests need a PostgreSQL 16 database; `tests/conftest.py` documents the setup.

## Scope

The pipeline runs on synthetic data: the connectors were checked against a fake API, and the real Google Ads, GA4 and HubSpot field names and quotas have not been exercised. Attribution is last non-direct click, with no data-driven or multi-touch model, and matching has no fuzzy or probabilistic step by design. Pipeline figures are not bookings and attribution is not causal; the KPI warnings say so on every row.

## License

MIT. See [LICENSE](LICENSE).
