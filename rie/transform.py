"""Run RAW → STAGING → MART → KPI → quality SQL for one tenant in a single transaction."""
from rie.config import SQL_DIR
from rie.tenants import DATA_END, DATA_START

STEPS = ["10_staging.sql", "20_matching.sql", "30_mart.sql", "40_kpis.sql", "50_quality.sql"]


def build_tenant(conn, tenant: str, run_id: str = "manual") -> None:
    with conn.transaction():
        conn.execute(
            "SELECT set_config('rie.tenant_id', %s, true), set_config('rie.run_id', %s, true), "
            "set_config('rie.data_start', %s, true), set_config('rie.data_end', %s, true)",
            (tenant, run_id, DATA_START.isoformat(), DATA_END.isoformat()),
        )
        # prevent concurrent rebuilds of the same tenant
        conn.execute("SELECT pg_advisory_xact_lock(hashtext('rie.build:' || %s))", (tenant,))
        for step in STEPS:
            conn.execute((SQL_DIR / step).read_text(encoding="utf-8"))
