"""REV-002: 합성 데이터가 재현 가능하고, 요구한 데이터 문제를 실제로 포함하는지."""
import json
from collections import Counter, defaultdict

from rie.config import FIXTURES
from rie.generate import FILES, generate_all


def _files(root):
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file() and p.name != "expected_kpis.json" and "api_responses" not in p.parts}


def test_same_seed_same_bytes(tmp_path):
    generate_all(42, tmp_path / "a")
    generate_all(42, tmp_path / "b")
    assert _files(tmp_path / "a") == _files(tmp_path / "b")


def test_committed_fixtures_match_seed_42(tmp_path):
    generate_all(42, tmp_path)
    committed = {k: v for k, v in _files(FIXTURES).items()}
    assert _files(tmp_path) == committed


def test_different_seed_differs(tmp_path):
    generate_all(42, tmp_path / "a")
    generate_all(7, tmp_path / "b")
    a, b = _files(tmp_path / "a"), _files(tmp_path / "b")
    assert a["tenant1/hubspot_contacts.jsonl"] != b["tenant1/hubspot_contacts.jsonl"]


def _rows(name, tenant="tenant1"):
    return [json.loads(l) for l in (FIXTURES / tenant / f"{name}.jsonl").read_text().splitlines()]


def test_contains_required_edge_cases():
    contacts = _rows("hubspot_contacts")
    latest = {}
    for r in contacts:
        latest[r["contact_id"]] = r
    assert 990 <= len(latest) <= 1100, "tenant1 ≈ 1,000 contacts"
    props = [r["props_json"] for r in latest.values()]
    # 누락 UTM
    assert sum(1 for p in props if not p.get("utm_source") and not p.get("utm_campaign")) > 200
    # 중복 contact (이메일 정규화 기준)
    emails = Counter(p["email"].strip().lower() for p in props if p.get("email"))
    assert sum(1 for n in emails.values() if n > 1) >= 20
    # 재수집 스냅샷 (같은 contact_id 여러 행)
    assert len(contacts) > len(latest)
    # association 1:N 과 N:M
    assoc = _rows("hubspot_associations")
    per_deal, per_contact = defaultdict(set), defaultdict(set)
    for a in assoc:
        per_deal[a["deal_id"]].add(a["contact_id"])
        per_contact[a["contact_id"]].add(a["deal_id"])
    assert any(len(v) > 1 for v in per_deal.values()), "deal with many contacts"
    assert any(len(v) > 1 for v in per_contact.values()), "contact with many deals"
    # 다중 통화 (환율 없는 JPY 포함)
    deals = _rows("hubspot_deals")
    assert {"AUD", "USD", "NZD", "JPY"} <= {d["currency"] for d in deals}
    assert "JPY" not in {f["from_ccy"] for f in _rows("fx_rates")}
    # 날짜 경계 (UTC 와 멜버른 날짜의 월이 다른 레코드)
    assert any(r["created_at"].startswith("2026-09-30T14") for r in contacts)
    assert any(d["closed_at"] and d["closed_at"].startswith("2026-10-31T13") for d in deals)
    # 고아 association
    assert 99999999 in {a["contact_id"] for a in assoc}
    # 두 계정 통화/타임존
    ads = _rows("ads_campaign_daily")
    assert {(r["account_currency"], r["account_timezone"]) for r in ads} == {("AUD", "Australia/Melbourne"), ("USD", "America/Los_Angeles")}


def test_no_real_looking_personal_data():
    for t in ("tenant1", "tenant2"):
        for r in _rows("hubspot_contacts", t):
            e = r["props_json"].get("email")
            if e:
                assert e.strip().lower().endswith(("@example.com", "@example.org")), e
            assert "phone" not in r["props_json"]


def test_manifest_hashes():
    import hashlib
    for t in ("tenant1", "tenant2"):
        m = json.loads((FIXTURES / t / "manifest.json").read_text())
        for name in FILES:
            body = (FIXTURES / t / f"{name}.jsonl").read_bytes()
            assert hashlib.sha256(body).hexdigest() == m["files"][name]["sha256"]
