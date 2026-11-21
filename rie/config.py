import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "fixtures"
MIGRATIONS = ROOT / "migrations"
SQL_DIR = ROOT / "sql"
APP_ROLE = "rie_app"


def database_url() -> str:
    """앱 연결 (rie_app, RLS 적용). 적재·변환·커넥터는 항상 이 연결을 쓴다."""
    return os.environ.get("RIE_DATABASE_URL", f"postgresql://{APP_ROLE}@/revenue_engine")


def admin_database_url() -> str:
    """소유자 연결. 마이그레이션과 테스트 초기화에만 사용."""
    return os.environ.get("RIE_ADMIN_DATABASE_URL", "postgresql:///revenue_engine")


def seed() -> int:
    return int(os.environ.get("RIE_SEED", "42"))
