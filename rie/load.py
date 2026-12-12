"""Load fixture JSONL into RAW (idempotent upsert). No external API calls; reads local files only."""
import json
from pathlib import Path

from psycopg.types.json import Jsonb

from rie.config import FIXTURES
from rie.db import set_tenant
from rie.tenants import DATA_END, DATA_START, TENANTS

TABLES = {
    "ads_campaign_daily": ("google_ads", ["tenant_id", "ads_account_id", "account_currency", "account_timezone", "campaign_id",
                                          "campaign_name", "campaign_status", "date_local", "cost_micros", "clicks", "impressions",
                                          "conversions", "fetched_at"]),
    "ads_click_view": ("google_ads", ["tenant_id", "ads_account_id", "gclid", "campaign_id", "click_date_local", "fetched_at"]),
    "ga4_reports": ("ga4", ["tenant_id", "property_id", "property_timezone", "requested_report", "date_local", "dimension_json",
                           "metric_json", "report_metadata", "requested_at"]),
    "hubspot_contacts": ("hubspot", ["tenant_id", "portal_id", "contact_id", "props_json", "created_at", "updated_at", "archived", "fetched_at"]),
    "hubspot_deals": ("hubspot", ["tenant_id", "portal_id", "deal_id", "props_json", "amount", "currency", "pipeline", "stage",
                                 "created_at", "closed_at", "updated_at", "archived", "fetched_at"]),
    "hubspot_associations": ("hubspot", ["tenant_id", "portal_id", "contact_id", "deal_id", "association_type_id",
                                        "association_label", "fetched_at"]),
}
JSON_COLS = {"dimension_json", "metric_json", "report_metadata", "props_json"}


def read_jsonl(path: Path):
    with path.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def insert_rows(conn, tenant: str, table: str, rows) -> int:
    """Idempotent insert into a raw table (rows with the same snapshot PK are ignored). Returns the number of rows actually inserted."""
    cols = TABLES[table][1]
    sql = (f"INSERT INTO raw.{table} ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))}) "
           "ON CONFLICT DO NOTHING")
    inserted = 0
    with conn.cursor() as cur:
        for r in rows:
            if r["tenant_id"] != tenant:
                raise ValueError(f"row for {r['tenant_id']} while loading {tenant}")
            cur.execute(sql, [Jsonb(r[c]) if c in JSON_COLS else r[c] for c in cols])
            inserted += cur.rowcount
    return inserted


def register_tenant(conn, tenant: str):
    with conn.transaction():
        set_tenant(conn, tenant)
        ensure_tenant(conn, tenant)


def ensure_tenant(conn, tenant: str):
    cfg = TENANTS[tenant]
    conn.execute(
        "INSERT INTO ops.tenants (id, name, base_currency, reporting_timezone) VALUES (%s,%s,%s,%s) "
        "ON CONFLICT (id) DO UPDATE SET name=EXCLUDED.name, base_currency=EXCLUDED.base_currency, "
        "reporting_timezone=EXCLUDED.reporting_timezone",
        (tenant, cfg["name"], cfg["base_currency"], cfg["reporting_timezone"]),
    )
    conns = [("google_ads", a["id"], "https://www.googleapis.com/auth/adwords (read-only reporting use)") for a in cfg["ads_accounts"]]
    conns += [("ga4", cfg["ga4_property_id"], "https://www.googleapis.com/auth/analytics.readonly"),
              ("hubspot", str(cfg["portal_id"]), "crm.objects.contacts.read crm.objects.deals.read crm.schemas.contacts.read crm.schemas.deals.read")]
    live = not cfg.get("synthetic", True)
    refs = {"google_ads": "google_refresh_token", "ga4": "google_refresh_token", "hubspot": "hubspot_access_token"}
    for provider, ext, scope in conns:
        # Real-account tenant: secrets are Keychain reference names only (not values), status active. Synthetic tenant: fixture_only
        ref = f"keychain://rie-revenue-engine/{tenant}/{refs[provider]}" if live else None
        conn.execute(
            "INSERT INTO ops.connections (tenant_id, provider, external_account_id, secret_ref, scope, status) "
            "VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT (tenant_id, provider, external_account_id) "
            "DO UPDATE SET secret_ref = EXCLUDED.secret_ref, scope = EXCLUDED.scope, status = EXCLUDED.status",
            (tenant, provider, ext, ref, scope, "active" if live else "fixture_only"),
        )


def load_tenant(conn, tenant: str, root: Path = FIXTURES) -> dict:
    """Return {table: rows_inserted}. Running twice inserts 0 rows the second time."""
    d = root / tenant
    result = {}
    with conn.transaction():
        set_tenant(conn, tenant)  # RLS: this transaction can only see and write this tenant's rows
        ensure_tenant(conn, tenant)
        for table, (source, cols) in TABLES.items():
            rows = read_jsonl(d / f"{table}.jsonl")
            run_id = conn.execute(
                "INSERT INTO ops.sync_runs (tenant_id, source, window_start, window_end, cursor, status, rows_read) "
                "VALUES (%s,%s,%s,%s,%s,'running',%s) RETURNING run_id",
                (tenant, f"{source}:{table}", DATA_START, DATA_END, f"fixture:{d.name}/{table}.jsonl", len(rows)),
            ).fetchone()[0]
            inserted = insert_rows(conn, tenant, table, rows)
            conn.execute(
                "UPDATE ops.sync_runs SET status='succeeded', rows_inserted=%s, finished_at=now() WHERE run_id=%s",
                (inserted, run_id),
            )
            result[table] = inserted
        fx = d / "fx_rates.jsonl"
        if fx.exists():
            result["fx_rates"] = load_fx(conn, fx)
    return result


def load_fx(conn, path: Path) -> int:
    """FX is reference data shared across tenants (not under RLS)."""
    n = 0
    with conn.cursor() as cur:
        for r in read_jsonl(path):
            cur.execute(
                "INSERT INTO raw.fx_rates (rate_date, from_ccy, to_ccy, rate, provider) VALUES (%s,%s,%s,%s,%s) "
                "ON CONFLICT DO NOTHING",
                (r["rate_date"], r["from_ccy"], r["to_ccy"], r["rate"], r["provider"]),
            )
            n += cur.rowcount
    return n
