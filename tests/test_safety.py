"""MVP 금지사항: 외부 전송/계정 변경 경로가 코드에 없다."""
import re

from rie.config import ROOT

NETWORK = re.compile(r"^\s*(import|from)\s+(requests|httpx|urllib\.request|http\.client|socket|aiohttp|google\.ads|googleapiclient|hubspot)\b", re.M)


def test_no_network_clients_in_package():
    offenders = [p.name for p in (ROOT / "rie").glob("*.py") if NETWORK.search(p.read_text(encoding="utf-8"))]
    assert offenders == []


def test_connections_are_fixture_only(conn):
    rows = conn.execute("SELECT DISTINCT status, secret_ref IS NULL FROM ops.connections").fetchall()
    assert rows == [("fixture_only", True)]


def test_no_write_scopes(conn):
    scopes = [r[0] for r in conn.execute("SELECT scope FROM ops.connections")]
    assert not any(re.search(r"\.write|manage|upload", s) for s in scopes)
