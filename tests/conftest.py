import json

import psycopg
import pytest

from rie.config import FIXTURES, admin_database_url
from rie.db import connect
from rie.load import load_tenant
from rie.migrate import apply_migrations
from rie.oracle import compute_expected
from rie.transform import build_tenant

ALLOWED_DBS = {"revenue_engine", "revenue_engine_test"}
TENANTS = ["tenant1", "tenant2"]


def reset_schemas(admin):
    db = admin.execute("SELECT current_database()").fetchone()[0]
    if db not in ALLOWED_DBS:
        pytest.exit(f"refusing to reset schemas in database {db!r}", returncode=2)
    # Reset only this project's schemas in its dedicated database (synthetic data only)
    with admin.transaction():
        admin.execute("DROP SCHEMA IF EXISTS mart, staging, raw, ops CASCADE")
    apply_migrations(admin)


def load_and_build_from_fixtures(app):
    for t in TENANTS:
        load_tenant(app, t)
        build_tenant(app, t, run_id="pytest")


@pytest.fixture(scope="session")
def conn():
    """Admin (owner) connection: only for setup, migrations and checks across tenants."""
    c = psycopg.connect(admin_database_url(), autocommit=True)
    reset_schemas(c)
    yield c
    c.close()


@pytest.fixture(scope="session")
def app(conn):
    """App connection (rie_app, RLS applied). All loading and transforms use it."""
    a = connect(autocommit=True)
    load_and_build_from_fixtures(a)
    yield a
    a.close()


@pytest.fixture(autouse=True)
def _pipeline_ready(app):
    yield


@pytest.fixture(scope="session")
def expected():
    return {t: compute_expected(FIXTURES / t) for t in TENANTS}


@pytest.fixture(scope="session")
def golden():
    return json.loads((FIXTURES / "tenant1" / "golden_cases.json").read_text(encoding="utf-8"))


def table_checksum(conn, table, tenant=None, exclude=("computed_at", "loaded_at", "created_at")):
    cols = [r[0] for r in conn.execute(
        "SELECT column_name FROM information_schema.columns WHERE table_schema||'.'||table_name = %s ORDER BY ordinal_position",
        (table,)).fetchall() if r[0] not in exclude]
    expr = "md5(string_agg(row_text, E'\\n' ORDER BY row_text))"
    where = "WHERE tenant_id = %s" if tenant else ""
    sql = f"SELECT {expr}, count(*) FROM (SELECT ({', '.join(cols)})::text AS row_text FROM {table} {where}) s"
    return conn.execute(sql, (tenant,) if tenant else ()).fetchone()
