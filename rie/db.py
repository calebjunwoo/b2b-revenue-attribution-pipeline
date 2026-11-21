import psycopg

from rie.config import APP_ROLE, admin_database_url, database_url


def connect(autocommit: bool = False) -> psycopg.Connection:
    """App connection. Refuses to run as a role that could bypass RLS."""
    conn = psycopg.connect(database_url(), autocommit=autocommit)
    row = conn.execute(
        "SELECT r.rolname, r.rolsuper, r.rolbypassrls FROM pg_roles r WHERE r.rolname = current_user").fetchone()
    if row is None or row[1] or row[2]:
        conn.close()
        raise RuntimeError(f"app connection must use a non-superuser, non-BYPASSRLS role (got {row and row[0]!r}); "
                           f"set RIE_DATABASE_URL to the {APP_ROLE} role")
    if not autocommit:
        conn.rollback()
    return conn


def connect_admin(autocommit: bool = False) -> psycopg.Connection:
    return psycopg.connect(admin_database_url(), autocommit=autocommit)


def set_tenant(conn, tenant: str) -> None:
    """Scope the current transaction to one tenant (RLS policy key)."""
    conn.execute("SELECT set_config('rie.tenant_id', %s, true)", (tenant,))
