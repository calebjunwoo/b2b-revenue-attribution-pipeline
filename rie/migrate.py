"""Apply SQL migrations in order. Re-running is a no-op (tracked in ops.schema_migrations)."""
import hashlib

from rie.config import MIGRATIONS
from rie.db import connect_admin


def apply_migrations(conn=None) -> list[str]:
    own = conn is None
    conn = conn or connect_admin()
    applied = []
    with conn.transaction():
        conn.execute("CREATE SCHEMA IF NOT EXISTS ops")
        conn.execute(
            "CREATE TABLE IF NOT EXISTS ops.schema_migrations ("
            " version text PRIMARY KEY, checksum text NOT NULL, applied_at timestamptz NOT NULL DEFAULT now())"
        )
        # prevent concurrent runs
        conn.execute("SELECT pg_advisory_xact_lock(hashtext('rie.migrations'))")
        done = dict(conn.execute("SELECT version, checksum FROM ops.schema_migrations").fetchall())
        for path in sorted(MIGRATIONS.glob("*.sql")):
            body = path.read_text(encoding="utf-8")
            checksum = hashlib.sha256(body.encode()).hexdigest()
            if path.stem in done:
                if done[path.stem] != checksum:
                    raise RuntimeError(f"migration {path.name} changed after being applied")
                continue
            conn.execute(body)
            conn.execute("INSERT INTO ops.schema_migrations (version, checksum) VALUES (%s, %s)", (path.stem, checksum))
            applied.append(path.stem)
    if own:
        conn.close()
    return applied


if __name__ == "__main__":
    print("applied:", apply_migrations() or "nothing (up to date)")
