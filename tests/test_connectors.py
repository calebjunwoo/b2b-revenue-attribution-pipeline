"""W3–W4 connector unit tests: transport disabled, retry/backoff limits, pagination, response contracts."""
import json

import pytest

from rie.config import FIXTURES
from rie.connectors.base import (Credentials, DisabledTransport, HttpError, Request, Response, RetryExhausted,
                                 RetryPolicy, RetryStats, TransportDisabled)
from rie.connectors.factory import build_adapters
from rie.connectors.fake_apis import (FakeGA4, FakeGoogleAds, FakeHubSpot, FakeTransport, always_after,
                                      record_samples, status_at)
from rie.connectors.ga4 import GA4Adapter
from rie.connectors.google_ads import GoogleAdsAdapter
from rie.connectors.hubspot import HubSpotAdapter
from rie.connectors.runner import run_sync
from rie.load import register_tenant
from rie.tenants import DATA_START


class Sleeps(list):
    def __call__(self, s):
        self.append(s)


def _drain(adapter, cursor=None):
    rows = {}
    for u in adapter.units(cursor):
        for k, v in u.rows.items():
            rows.setdefault(k, []).extend(v)
    return rows


def test_real_http_is_disabled_by_default():
    for a in build_adapters("tenant1"):
        with pytest.raises(TransportDisabled):
            next(iter(a.units(None)))


def test_disabled_transport_is_recorded_as_failed_run(app):
    register_tenant(app, "tenant1")
    res = run_sync(app, "tenant1", build_adapters("tenant1")[0])
    assert (res.status, res.error_code, res.rows_inserted) == ("failed", "transport_disabled", 0)


def test_retry_honours_retry_after_then_succeeds():
    sleeps = Sleeps()
    t = FakeTransport(FakeGA4("tenant1"), fault=status_at({0: 429, 1: 429}, retry_after="7"))
    a = GA4Adapter("tenant1", "300000001", t, DATA_START, DATA_START, Credentials("x"), retry=RetryPolicy(sleep=sleeps))
    rows = _drain(a)
    assert len(rows["ga4_reports"]) == 9
    # 9 rows = 3 fake pages of 4 rows + 2 retries after 429 = 5 requests
    assert sleeps == [7.0, 7.0] and a.stats.http_429 == 2 and a.stats.requests == 5


def test_retry_is_bounded_with_exponential_backoff():
    sleeps = Sleeps()
    t = FakeTransport(FakeGA4("tenant1"), fault=always_after(0, 429))
    policy = RetryPolicy(max_attempts=5, base_delay=1, max_delay=5, sleep=sleeps)
    a = GA4Adapter("tenant1", "300000001", t, DATA_START, DATA_START, Credentials("x"), retry=policy)
    with pytest.raises(RetryExhausted):
        _drain(a)
    assert len(t.log) == 5, "exactly max_attempts requests, no unlimited retry"
    assert sleeps == [1, 2, 4, 5]


def test_server_errors_retry_but_client_errors_do_not():
    sleeps = Sleeps()
    t = FakeTransport(FakeGA4("tenant1"), fault=status_at({0: 503}))
    assert len(_drain(GA4Adapter("tenant1", "300000001", t, DATA_START, DATA_START, Credentials("x"),
                                 retry=RetryPolicy(sleep=sleeps)))["ga4_reports"]) == 9
    t = FakeTransport(FakeGA4("tenant1"), fault=status_at({0: 403}))
    with pytest.raises(HttpError) as e:
        _drain(GA4Adapter("tenant1", "300000001", t, DATA_START, DATA_START, Credentials("x"), retry=RetryPolicy(sleep=sleeps)))
    assert e.value.status == 403 and len(t.log) == 1


@pytest.mark.parametrize("n", [0, 11])
def test_retry_policy_rejects_unbounded_settings(n):
    with pytest.raises(ValueError):
        RetryPolicy(max_attempts=n)


def test_missing_credentials_rejected_by_fake():
    t = FakeTransport(FakeHubSpot("tenant1"))
    resp = t.send(Request("POST", "https://api.hubapi.com/crm/v3/objects/contacts/search", body={}))
    assert resp.status == 401


def test_fake_transport_never_routes_elsewhere():
    t = FakeTransport(FakeHubSpot("tenant1"))
    with pytest.raises(AssertionError, match="external call"):
        t.send(Request("GET", "https://example.com/anything"))


@pytest.mark.parametrize("small,large", [(2, 1000)])
def test_google_ads_pagination_does_not_change_rows(small, large):
    def rows(page):
        t = FakeTransport(FakeGoogleAds("tenant1", page_size=page))
        a = GoogleAdsAdapter("tenant1", ["1110000001", "1110000002"], t, DATA_START, DATA_START.replace(day=5),
                             Credentials("x"), retry=RetryPolicy(sleep=Sleeps()))
        r = _drain(a)
        return sorted(json.dumps(x, sort_keys=True) for v in r.values() for x in v), t
    a, ta = rows(small)
    b, tb = rows(large)
    assert a == b and len(a) > 0
    assert any(req.body.get("pageToken") for req in ta.log) and not any(req.body.get("pageToken") for req in tb.log)


def test_hubspot_pagination_and_search_cap():
    t = FakeTransport(FakeHubSpot("tenant1", page_size=50))
    a = HubSpotAdapter("tenant1", 9000001, t, Credentials("x"), page_size=50, retry=RetryPolicy(sleep=Sleeps()))
    rows = _drain(a)
    assert len(rows["hubspot_contacts"]) == 1023 and len({r["contact_id"] for r in rows["hubspot_contacts"]}) == 1023
    assert any(req.body and req.body.get("after") for req in t.log)
    a.SEARCH_CAP = 100
    from rie.connectors.hubspot import SearchLimitExceeded
    with pytest.raises(SearchLimitExceeded):
        _drain(a)


def test_recorded_samples_are_current_and_parse():
    for p in sorted((FIXTURES / "api_responses").glob("*.json")):
        before = p.read_text()
        record_samples()
        assert p.read_text() == before, f"{p.name} out of date; run python -m rie.connectors.fake_apis --record"
    sample = json.loads((FIXTURES / "api_responses" / "google_ads_campaign_search.json").read_text())
    a = GoogleAdsAdapter("tenant1", ["1110000002"], None, DATA_START, DATA_START, Credentials("x"))
    parsed = [a._campaign_row("1110000002", r, "2026-11-20T00:00:00.000Z") for r in sample["body"]["results"]]
    assert {r["campaign_id"] for r in parsed} <= {"2101", "2102"}
    assert all(r["account_currency"] == "USD" and r["account_timezone"] == "America/Los_Angeles" for r in parsed)
    fx = [json.loads(l) for l in (FIXTURES / "tenant1" / "ads_campaign_daily.jsonl").read_text().splitlines()]
    latest = {}
    for r in fx:
        if r["date_local"] == "2026-10-12" and r["ads_account_id"] == "1110000002":
            latest.setdefault(r["campaign_id"], r)
            if r["fetched_at"] > latest[r["campaign_id"]]["fetched_at"]:
                latest[r["campaign_id"]] = r
    for r in parsed:
        assert r["cost_micros"] == latest[r["campaign_id"]]["cost_micros"]
        assert r["conversions"] == latest[r["campaign_id"]]["conversions"]
