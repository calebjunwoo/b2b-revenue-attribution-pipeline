"""MVP prohibitions: the code has no path that sends data out or changes accounts."""
import re

from rie.config import ROOT

NETWORK = re.compile(r"^\s*(import|from)\s+(requests|httpx|urllib\.request|http\.client|socket|aiohttp|google\.ads|googleapiclient|hubspot)\b", re.M)


NETWORK_ALLOWED = {"rie/connectors/live_http.py"}  # off by default + read-only allowlist


def test_network_clients_only_in_guarded_live_transport():
    offenders = [p.relative_to(ROOT).as_posix() for p in (ROOT / "rie").rglob("*.py")
                 if NETWORK.search(p.read_text(encoding="utf-8")) and p.relative_to(ROOT).as_posix() not in NETWORK_ALLOWED]
    assert offenders == []
    assert NETWORK.search((ROOT / "rie/connectors/live_http.py").read_text())


def test_no_secret_values_committed():
    pat = re.compile(r"(ya29\.[A-Za-z0-9_-]{20,}|1//0[A-Za-z0-9_-]{20,}|GOCSPX-[A-Za-z0-9_-]{20,}|pat-(na|eu)1-[0-9a-f]{8}-[0-9a-f]{4}-)")
    # excludes tests/ and docs/test_log.txt (test IDs contain deliberately fake token strings)
    files = [p for p in ROOT.rglob("*") if p.is_file() and not any(x in p.parts for x in (".venv", "node_modules", ".git", ".next", "tests"))
             and p.name != "test_log.txt"
             and p.suffix in (".py", ".ts", ".tsx", ".json", ".md", ".yml", ".example", ".txt")]
    hits = [p.name for p in files if pat.search(p.read_text(encoding="utf-8", errors="ignore"))]
    assert hits == []


def test_connections_are_fixture_only(conn):
    rows = conn.execute("SELECT DISTINCT status, secret_ref IS NULL FROM ops.connections").fetchall()
    assert rows == [("fixture_only", True)]


def test_no_write_scopes(conn):
    scopes = [r[0] for r in conn.execute("SELECT scope FROM ops.connections")]
    assert not any(re.search(r"\.write|manage|upload", s) for s in scopes)
