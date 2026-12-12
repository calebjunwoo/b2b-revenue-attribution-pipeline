import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "fixtures"
MIGRATIONS = ROOT / "migrations"
SQL_DIR = ROOT / "sql"
APP_ROLE = "rie_app"


def database_url() -> str:
    """App connection (rie_app, RLS applied). Load, transform and connectors always use it."""
    return os.environ.get("RIE_DATABASE_URL", f"postgresql://{APP_ROLE}@/revenue_engine")


def admin_database_url() -> str:
    """Owner connection. Used only for migrations and test setup."""
    return os.environ.get("RIE_ADMIN_DATABASE_URL", "postgresql:///revenue_engine")


def seed() -> int:
    return int(os.environ.get("RIE_SEED", "42"))
