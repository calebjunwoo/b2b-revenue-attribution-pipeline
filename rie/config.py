import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "fixtures"
MIGRATIONS = ROOT / "migrations"
SQL_DIR = ROOT / "sql"


def database_url() -> str:
    return os.environ.get("RIE_DATABASE_URL", "postgresql:///revenue_engine")


def seed() -> int:
    return int(os.environ.get("RIE_SEED", "42"))
