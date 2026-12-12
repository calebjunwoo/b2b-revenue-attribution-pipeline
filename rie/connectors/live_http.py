"""Live HTTP transport for read-only access to real accounts. Disabled by default.

Enabled only when both hold:
  1. The environment variable RIE_ENABLE_LIVE_HTTP=1
  2. The request matches the READ_ONLY_ENDPOINTS allowlist below (method + URL pattern)
Any other request is refused before it reaches the network. This is the only file in the repository that imports an external network library
(enforced by tests/test_safety.py).

Auth headers are added by this transport from Keychain secrets, not by the adapters → secrets never appear in Request objects or logs.
"""
from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field

from rie.connectors.base import Request, Response, TransportDisabled

log = logging.getLogger("rie.connectors.live")
ENABLE_ENV = "RIE_ENABLE_LIVE_HTTP"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"

READ_ONLY_ENDPOINTS = [
    ("POST", re.compile(r"^https://googleads\.googleapis\.com/v\d+/customers/\d{10}/googleAds:search$")),
    ("POST", re.compile(r"^https://analyticsdata\.googleapis\.com/v1beta/properties/\d+:runReport$")),
    ("POST", re.compile(r"^https://api\.hubapi\.com/crm/v3/objects/(contacts|deals)/search$")),
    ("GET", re.compile(r"^https://api\.hubapi\.com/crm/v3/objects/(contacts|deals)$")),
    ("POST", re.compile(r"^https://api\.hubapi\.com/crm/v4/associations/deals/contacts/batch/read$")),
]
GAQL_READ = re.compile(r"^\s*SELECT\s", re.I)
# Checked 2026-11-23: HubSpot search allows 5 requests/second per account, associations 100 per 10 seconds (Free/Starter) → 4 per second
MIN_INTERVAL = {"api.hubapi.com": 0.25, "googleads.googleapis.com": 0.0, "analyticsdata.googleapis.com": 0.0}


class EndpointNotAllowed(RuntimeError):
    pass


def is_enabled() -> bool:
    return os.environ.get(ENABLE_ENV) == "1"


def check_allowed(req: Request) -> None:
    if not any(req.method == m and p.match(req.url) for m, p in READ_ONLY_ENDPOINTS):
        raise EndpointNotAllowed(f"{req.method} {urllib.parse.urlsplit(req.url).path} is not on the read-only allowlist")
    if "googleAds:search" in req.url and not GAQL_READ.match((req.body or {}).get("query", "")):
        raise EndpointNotAllowed("Google Ads query must be a SELECT")


def _urlopen(opener, method, url, body: bytes | None, headers: dict, timeout) -> Response:
    r = urllib.request.Request(url, data=body, method=method, headers=headers)
    try:
        with opener(r, timeout=timeout) as resp:
            return Response(resp.status, resp.read().decode("utf-8"), dict(resp.headers.items()))
    except urllib.error.HTTPError as e:
        return Response(e.code, e.read().decode("utf-8", "replace"), dict(e.headers.items()) if e.headers else {})


def oauth_token_request(form: dict, opener=urllib.request.urlopen, timeout=30) -> dict:
    """Google OAuth token endpoint (only for the auth script and access token refresh). Response bodies are never logged."""
    resp = _urlopen(opener, "POST", GOOGLE_TOKEN_URL, urllib.parse.urlencode(form).encode(),
                    {"Content-Type": "application/x-www-form-urlencoded"}, timeout)
    if resp.status != 200:
        err = (json.loads(resp.body).get("error") if resp.body.startswith("{") else None) or "unknown"
        raise RuntimeError(f"OAuth token endpoint returned {resp.status} ({err})")
    return json.loads(resp.body)


@dataclass
class GoogleAuth:
    """Gets an access token from the Keychain's client_id / client_secret / refresh_token and caches it."""
    secrets: "object"  # rie.auth.keychain.SecretStore
    tenant: str
    login_customer_id: str | None = None
    opener: object = urllib.request.urlopen
    _token: str | None = field(default=None, repr=False)
    _exp: float = 0.0

    def access_token(self) -> str:
        if self._token is None or time.time() > self._exp - 60:
            data = oauth_token_request({
                "client_id": self.secrets.get(self.tenant, "google_client_id"),
                "client_secret": self.secrets.get(self.tenant, "google_client_secret"),
                "refresh_token": self.secrets.get(self.tenant, "google_refresh_token"),
                "grant_type": "refresh_token"}, self.opener)
            self._token, self._exp = data["access_token"], time.time() + int(data.get("expires_in", 3600))
        return self._token

    def headers(self, host: str) -> dict:
        h = {"Authorization": f"Bearer {self.access_token()}"}
        # Developer tokens ended on 2026-09-09 (ignored if sent) → not sent. The access level attaches to the OAuth client's Cloud project.
        # login-customer-id is only needed when going through an MCC (manager account).
        if host == "googleads.googleapis.com" and self.login_customer_id:
            h["login-customer-id"] = self.login_customer_id
        return h


@dataclass
class HubSpotAuth:
    secrets: "object"
    tenant: str

    def headers(self, host: str) -> dict:
        return {"Authorization": f"Bearer {self.secrets.get(self.tenant, 'hubspot_access_token')}"}


class LiveHttpTransport:
    def __init__(self, google: GoogleAuth | None = None, hubspot: HubSpotAuth | None = None,
                 opener=urllib.request.urlopen, timeout=30, clock=time.monotonic, sleep=time.sleep):
        if not is_enabled():
            raise TransportDisabled(f"live HTTP is off; set {ENABLE_ENV}=1 only after the user approves real-account access")
        self.google, self.hubspot, self.opener, self.timeout = google, hubspot, opener, timeout
        self.clock, self.sleep = clock, sleep
        self._last: dict[str, float] = {}
        self._lock = threading.Lock()
        self.requests = 0

    def _auth(self, host):
        if host in ("googleads.googleapis.com", "analyticsdata.googleapis.com"):
            if not self.google:
                raise EndpointNotAllowed("no Google credentials configured")
            return self.google.headers(host)
        if host == "api.hubapi.com":
            if not self.hubspot:
                raise EndpointNotAllowed("no HubSpot credentials configured")
            return self.hubspot.headers(host)
        raise EndpointNotAllowed(host)

    def send(self, req: Request) -> Response:
        if not is_enabled():
            raise TransportDisabled(f"{ENABLE_ENV} was turned off")
        check_allowed(req)
        u = urllib.parse.urlsplit(req.url)
        with self._lock:
            wait = MIN_INTERVAL.get(u.hostname, 0) - (self.clock() - self._last.get(u.hostname, -1e9))
            if wait > 0:
                self.sleep(wait)
            self._last[u.hostname] = self.clock()
        headers = {"Accept": "application/json", "User-Agent": "rie-readonly-connector/0.3", **self._auth(u.hostname)}
        url = req.url + ("?" + urllib.parse.urlencode(req.params) if req.params else "")
        body = None
        if req.body is not None:
            body = json.dumps(req.body).encode()
            headers["Content-Type"] = "application/json"
        self.requests += 1
        resp = _urlopen(self.opener, req.method, url, body, headers, self.timeout)
        resp.headers.setdefault("Date", resp.headers.get("date") or time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime()))
        if resp.headers["Date"] and not resp.headers["Date"][:4].isdigit():  # RFC 1123 → ISO
            from email.utils import parsedate_to_datetime
            resp.headers["Date"] = parsedate_to_datetime(resp.headers["Date"]).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        log.info("live %s %s -> %s", req.method, u.path, resp.status)  # path and status only
        return resp
