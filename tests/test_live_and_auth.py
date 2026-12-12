"""Real-account readiness: the live transport is off by default, allowlist-only and never exposes secrets; the auth script stores only in the Keychain.
No real network or real Keychain is used (a urlopen stand-in and an in-memory keyring)."""
import io
import json
import logging
import urllib.error
import urllib.parse

import keyring.backend
import pytest

from rie.auth import setup
from rie.auth.keychain import SERVICE, SecretStore
from rie.connectors.base import Request, TransportDisabled
from rie.connectors.live_http import (ENABLE_ENV, EndpointNotAllowed, GoogleAuth, HubSpotAuth, LiveHttpTransport,
                                      check_allowed)

SECRETS = {"google_client_id": "1234-abc.apps.googleusercontent.com", "google_client_secret": "GOCSPX-supersecret",
           "google_refresh_token": "1//0g-refresh-secret",
           "hubspot_access_token": "pat-na1-11111111-2222-3333-4444-555555555555"}


class MemoryKeyring(keyring.backend.KeyringBackend):
    priority = 1

    def __init__(self):
        self.d = {}

    def set_password(self, service, user, pw):
        self.d[(service, user)] = pw

    def get_password(self, service, user):
        return self.d.get((service, user))

    def delete_password(self, service, user):
        if (service, user) not in self.d:
            raise keyring.errors.PasswordDeleteError(user)
        del self.d[(service, user)]


@pytest.fixture
def store():
    s = SecretStore(MemoryKeyring())
    for k, v in SECRETS.items():
        s.set("live1", k, v)
    return s


class FakeResp(io.BytesIO):
    def __init__(self, status, body, headers):
        super().__init__(body.encode())
        self.status, self.headers = status, headers

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


class Opener:
    """Stand-in for urllib.request.urlopen. No real network."""

    def __init__(self, status=200, body='{"results": []}', headers=None):
        self.calls, self.status, self.body = [], status, body
        self.headers = headers or {"Date": "Mon, 23 Nov 2026 01:00:00 GMT"}

    def __call__(self, req, timeout=None):
        self.calls.append(req)
        if req.full_url == "https://oauth2.googleapis.com/token":
            return FakeResp(200, json.dumps({"access_token": "ya29.access-secret", "expires_in": 3599}), {})
        if self.status >= 400:
            raise urllib.error.HTTPError(req.full_url, self.status, "x", self.headers, io.BytesIO(self.body.encode()))
        return FakeResp(self.status, self.body, self.headers)


def _transport(store, monkeypatch, opener):
    monkeypatch.setenv(ENABLE_ENV, "1")
    return LiveHttpTransport(google=GoogleAuth(store, "live1", "9998887777", opener=opener), hubspot=HubSpotAuth(store, "live1"),
                             opener=opener, sleep=lambda s: None)


ADS = Request("POST", "https://googleads.googleapis.com/v26/customers/1234567890/googleAds:search",
              body={"query": "SELECT campaign.id FROM campaign WHERE segments.date = '2026-11-01'"},
              headers=(("Authorization", "Bearer fake-placeholder"),))


def test_live_transport_off_by_default(store, monkeypatch):
    monkeypatch.delenv(ENABLE_ENV, raising=False)
    with pytest.raises(TransportDisabled):
        LiveHttpTransport(hubspot=HubSpotAuth(store, "live1"))
    monkeypatch.setenv(ENABLE_ENV, "true")  # only exactly "1" is accepted
    with pytest.raises(TransportDisabled):
        LiveHttpTransport(hubspot=HubSpotAuth(store, "live1"))


@pytest.mark.parametrize("req", [
    Request("POST", "https://googleads.googleapis.com/v26/customers/1234567890/googleAds:mutate", body={"operations": []}),
    Request("POST", "https://googleads.googleapis.com/v26/customers/1234567890/offlineUserDataJobs:create", body={}),
    Request("POST", "https://googleads.googleapis.com/v26/customers/1234567890/googleAds:search", body={"query": "DELETE campaign"}),
    Request("PATCH", "https://api.hubapi.com/crm/v3/objects/contacts/90001", body={"properties": {}}),
    Request("POST", "https://api.hubapi.com/crm/v3/objects/contacts", body={"properties": {}}),
    Request("DELETE", "https://api.hubapi.com/crm/v3/objects/deals/1"),
    Request("POST", "https://api.hubapi.com/crm/v3/objects/contacts/batch/upsert", body={}),
    Request("POST", "https://datamanager.googleapis.com/v1/events:ingest", body={}),
    Request("GET", "https://example.com/"),
])
def test_writes_and_unknown_hosts_never_leave_the_process(store, monkeypatch, req):
    opener = Opener()
    t = _transport(store, monkeypatch, opener)
    with pytest.raises(EndpointNotAllowed):
        t.send(req)
    assert opener.calls == []


def test_live_ads_request_uses_keychain_auth_not_adapter_header(store, monkeypatch, caplog):
    caplog.set_level(logging.DEBUG)
    opener = Opener()
    t = _transport(store, monkeypatch, opener)
    resp = t.send(ADS)
    assert resp.status == 200 and resp.headers["Date"] == "2026-11-23T01:00:00.000Z"
    token_call, api_call = opener.calls
    assert urllib.parse.parse_qs(token_call.data.decode())["grant_type"] == ["refresh_token"]
    h = {k.lower(): v for k, v in api_call.header_items()}
    assert h["authorization"] == "Bearer ya29.access-secret" and "developer-token" not in h
    assert h["login-customer-id"] == "9998887777"
    assert json.loads(api_call.data)["query"].startswith("SELECT")
    text = "\n".join(r.getMessage() for r in caplog.records)
    for v in [*SECRETS.values(), "ya29.access-secret"]:
        assert v not in text and v not in repr(t.google)


def test_access_token_is_cached(store, monkeypatch):
    opener = Opener()
    t = _transport(store, monkeypatch, opener)
    t.send(ADS); t.send(ADS)
    assert sum(1 for c in opener.calls if "oauth2" in c.full_url) == 1


def test_hubspot_throttle_and_http_errors_become_responses(store, monkeypatch):
    sleeps, now = [], [0.0]
    opener = Opener(status=429, body='{"status":"error"}', headers={"Retry-After": "2", "Date": "Mon, 23 Nov 2026 01:00:00 GMT"})
    monkeypatch.setenv(ENABLE_ENV, "1")
    t = LiveHttpTransport(hubspot=HubSpotAuth(store, "live1"), opener=opener, clock=lambda: now[0], sleep=sleeps.append)
    req = Request("POST", "https://api.hubapi.com/crm/v3/objects/contacts/search", body={"limit": 1})
    r1, r2 = t.send(req), t.send(req)
    assert r1.status == 429 and r1.headers["Retry-After"] == "2"
    assert sleeps == [0.25]  # stays under the 5-per-second limit
    h = {k.lower(): v for k, v in opener.calls[0].header_items()}
    assert h["authorization"] == f"Bearer {SECRETS['hubspot_access_token']}"


def test_missing_secret_message_has_no_values():
    s = SecretStore(MemoryKeyring())
    with pytest.raises(Exception, match="rie.auth.setup hubspot --tenant live1"):
        s.get("live1", "hubspot_access_token")


def test_status_shows_fingerprints_only(store, capsys):
    setup.main(["status", "--tenant", "live1"], store=store)
    out = capsys.readouterr().out
    assert "stored (fp " in out and all(v not in out for v in SECRETS.values())


def test_hubspot_setup_stores_in_keychain_and_prints_no_secret(capsys):
    s = SecretStore(MemoryKeyring())
    setup.cmd_hubspot(s, "live1", secret_inp=lambda prompt: "  pat-na1-abcdefgh-0000  ")
    out = capsys.readouterr().out
    assert s.get("live1", "hubspot_access_token") == "pat-na1-abcdefgh-0000"
    assert "pat-na1-abcdefgh" not in out and "fp " in out and "crm.objects.deals.read" in out


def test_google_consent_url_is_minimal_and_pkce():
    v, c = setup.pkce_pair()
    url = setup.build_auth_url("cid.apps.googleusercontent.com", "http://127.0.0.1:5555/callback", "st4te", c)
    q = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
    assert q["scope"] == ["https://www.googleapis.com/auth/adwords https://www.googleapis.com/auth/analytics.readonly"]
    assert q["code_challenge_method"] == ["S256"] and q["state"] == ["st4te"] and q["redirect_uri"][0].startswith("http://127.0.0.1:")
    assert "client_secret" not in url and v not in url


def test_google_code_exchange_keeps_only_refresh_token():
    s = SecretStore(MemoryKeyring())
    seen = {}

    def token_request(form):
        seen.update(form)
        return {"access_token": "ya29.drop-me", "refresh_token": "1//keep-me", "expires_in": 3599,
                "scope": " ".join(setup.GOOGLE_SCOPES)}
    fps = setup.exchange_code(s, "live1", "cid", "GOCSPX-x", "code123", "verifier", "http://127.0.0.1:1/callback", token_request)
    assert seen["code_verifier"] == "verifier" and seen["grant_type"] == "authorization_code"
    assert s.get("live1", "google_refresh_token") == "1//keep-me"
    assert "ya29.drop-me" not in s.kr.d.values() and set(fps) == {"google_client_id", "google_client_secret", "google_refresh_token"}


@pytest.mark.parametrize("scope", ["https://www.googleapis.com/auth/analytics.readonly",
                                   " ".join(setup.GOOGLE_SCOPES + ["https://www.googleapis.com/auth/analytics.edit"])])
def test_google_exchange_rejects_wrong_scopes(scope):
    s = SecretStore(MemoryKeyring())
    with pytest.raises(RuntimeError):
        setup.exchange_code(s, "live1", "cid", "sec", "c", "v", "r",
                            lambda f: {"access_token": "a", "refresh_token": "1//r", "scope": scope})
    assert s.kr.d == {}


def test_callback_server_does_not_log_codes(capsys):
    assert setup._Callback.log_message(None, "%s", "code=secret") is None


def test_init_tenant_writes_local_config_without_secrets(tmp_path):
    answers = iter(["Real Co", "aud", "Australia/Melbourne", "123456789", "4455667", "", "111-222-3333", "AUD", "Australia/Sydney"])
    path = tmp_path / "tenants.local.json"
    setup.cmd_init_tenant("live1", inp=lambda p: next(answers), out=lambda *a: None, path=path)
    cfg = json.loads(path.read_text())["live1"]
    assert cfg["ads_accounts"][0]["id"] == "1112223333" and cfg["base_currency"] == "AUD" and cfg["portal_id"] == 4455667
    assert not any(k in path.read_text() for k in ("token", "secret", "password"))
    with pytest.raises(SystemExit):
        setup.cmd_init_tenant("tenant1", inp=lambda p: "", out=lambda *a: None, path=path)


def test_keychain_service_name_is_project_scoped():
    assert SERVICE == "rie-revenue-engine"


def test_no_mcc_means_no_login_customer_id_header(store, monkeypatch):
    opener = Opener()
    monkeypatch.setenv(ENABLE_ENV, "1")
    t = LiveHttpTransport(google=GoogleAuth(store, "live1", None, opener=opener), opener=opener, sleep=lambda s: None)
    t.send(ADS)
    h = {k.lower(): v for k, v in opener.calls[-1].header_items()}
    assert "login-customer-id" not in h and "developer-token" not in h


def test_test_access_level_error_maps_to_clear_guidance(app, tmp_path):
    from rie import smoke
    from rie.connectors.base import RetryPolicy
    from rie.connectors.fake_apis import FakeGoogleAds, FakeTransport
    t = FakeTransport(FakeGoogleAds("tenant2", test_access_only=True))
    path, ok, res = smoke.run("tenant2", "google_ads", days=2, transport=t, conn=app, out_dir=tmp_path,
                              retry=RetryPolicy(sleep=lambda s: None))
    text = path.read_text()
    assert not ok and res.error_code == "google_ads_project_not_approved"
    assert "Explorer" in text and "CLOUD_PROJECT_NOT_APPROVED_FOR_PRODUCTION" in text
