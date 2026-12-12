"""Real-account connection setup, run by the user. (CI never runs it.)

    .venv/bin/python -m rie.auth.setup init-tenant --tenant live1   # non-secret settings such as account IDs → config/tenants.local.json
    .venv/bin/python -m rie.auth.setup google --tenant live1        # Google OAuth consent (Ads + GA4 read)
    .venv/bin/python -m rie.auth.setup hubspot --tenant live1       # register the HubSpot access token
    .venv/bin/python -m rie.auth.setup status --tenant live1        # what is stored (values are never shown)
    .venv/bin/python -m rie.auth.setup remove --tenant live1        # delete from the Keychain

- Secrets are read with getpass (hidden) and stored only in the Keychain. They are never written to files, logs or the screen.
- Google consent uses PKCE, a loopback (127.0.0.1) redirect and a state check. The access token received is discarded; only the refresh token is stored.
"""
from __future__ import annotations

import argparse
import base64
import getpass
import hashlib
import http.server
import json
import secrets
import sys
import threading
import urllib.parse
import webbrowser
from pathlib import Path

from rie.auth.keychain import SECRET_NAMES, SecretStore
from rie.config import ROOT

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
# Least privilege: GA4 uses the read-only scope. Google Ads has no read-only scope, so adwords is the only one
# (checked 2026-11-23) → give the account user 'Read only' access, and the code allows only SELECT searches (live_http.py).
GOOGLE_SCOPES = ["https://www.googleapis.com/auth/adwords", "https://www.googleapis.com/auth/analytics.readonly"]
HUBSPOT_SCOPES = ["crm.objects.contacts.read", "crm.objects.deals.read", "crm.schemas.contacts.read", "crm.schemas.deals.read"]
LOCAL_CONFIG = ROOT / "config" / "tenants.local.json"


def pkce_pair():
    verifier = base64.urlsafe_b64encode(secrets.token_bytes(48)).rstrip(b"=").decode()
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


def build_auth_url(client_id, redirect_uri, state, challenge):
    q = {"client_id": client_id, "redirect_uri": redirect_uri, "response_type": "code", "scope": " ".join(GOOGLE_SCOPES),
         "access_type": "offline", "prompt": "consent", "code_challenge": challenge, "code_challenge_method": "S256",
         "state": state, "include_granted_scopes": "false"}
    return f"{AUTH_URL}?{urllib.parse.urlencode(q)}"


class _Callback(http.server.BaseHTTPRequestHandler):
    result: dict = {}

    def do_GET(self):  # noqa: N802
        q = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
        if urllib.parse.urlsplit(self.path).path != "/callback":
            self.send_response(404); self.end_headers(); return
        type(self).result = {k: v[0] for k, v in q.items()}
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write("<p>Consent received. You can close this window and return to the terminal.</p>".encode())

    def log_message(self, *a):  # keep the query (authorization code) out of the console
        pass


def wait_for_code(timeout=300):
    srv = http.server.HTTPServer(("127.0.0.1", 0), _Callback)
    srv.timeout = timeout
    _Callback.result = {}
    return srv


def exchange_code(store: SecretStore, tenant, client_id, client_secret, code, verifier, redirect_uri, token_request=None):
    from rie.connectors.live_http import oauth_token_request
    data = (token_request or oauth_token_request)({
        "client_id": client_id, "client_secret": client_secret, "code": code, "code_verifier": verifier,
        "redirect_uri": redirect_uri, "grant_type": "authorization_code"})
    granted = set(data.get("scope", "").split())
    if "https://www.googleapis.com/auth/analytics.readonly" not in granted or "https://www.googleapis.com/auth/adwords" not in granted:
        raise RuntimeError("consent did not grant both scopes; rerun and allow Google Ads and Analytics (read-only)")
    extra = granted - set(GOOGLE_SCOPES) - {"openid"}
    if extra:
        raise RuntimeError(f"unexpected extra scopes were granted ({len(extra)}); revoke and rerun")
    if "refresh_token" not in data:
        raise RuntimeError("no refresh token returned; remove the app grant at myaccount.google.com/permissions and rerun")
    fps = {"google_client_id": store.set(tenant, "google_client_id", client_id),
           "google_client_secret": store.set(tenant, "google_client_secret", client_secret),
           "google_refresh_token": store.set(tenant, "google_refresh_token", data["refresh_token"])}
    return fps  # the access token is discarded, not stored


def cmd_google(store, tenant, inp=input, secret_inp=getpass.getpass, open_browser=webbrowser.open, out=print):
    out("Enter the Google OAuth client (type: desktop app). The secret is not shown on screen.")
    client_id = inp("Client ID: ").strip()
    client_secret = secret_inp("Client secret (hidden): ").strip()
    verifier, challenge = pkce_pair()
    state = secrets.token_urlsafe(24)
    srv = wait_for_code()
    redirect_uri = f"http://127.0.0.1:{srv.server_address[1]}/callback"
    url = build_auth_url(client_id, redirect_uri, state, challenge)
    out("Opening the Google consent screen in your browser. Requested access: Google Ads and Google Analytics, read-only.")
    out("If it does not open, open this address yourself (it contains no secrets):\n" + url)
    open_browser(url)
    t = threading.Thread(target=srv.handle_request, daemon=True)
    t.start()
    t.join(srv.timeout + 5)
    srv.server_close()
    res = _Callback.result
    if not res:
        raise SystemExit("Consent did not finish in time. Run it again.")
    if not secrets.compare_digest(res.get("state", ""), state):
        raise SystemExit("state mismatch — stopping (another request may have mixed in).")
    if "error" in res:
        raise SystemExit(f"Consent refused or failed: {res['error']}")
    fps = exchange_code(store, tenant, client_id, client_secret, res["code"], verifier, redirect_uri)
    out("Saved to the Keychain: " + ", ".join(f"{k} (fp {v})" for k, v in fps.items()))
    out("Google Ads developer tokens ended on 2026-09-09 and are not needed. To read production accounts this Cloud project "
        "needs Explorer access or higher (docs/connect-real-accounts.md 3-1).")


def cmd_hubspot(store, tenant, secret_inp=getpass.getpass, out=print):
    out("Paste the HubSpot service key (Development > Keys > Service keys); input is hidden. Required scopes: " + ", ".join(HUBSPOT_SCOPES))
    out("An existing legacy private app token works the same way.")
    out("Do not use a token with write (.write) scopes.")
    tok = secret_inp("HubSpot access token: ").strip()
    if not tok:
        raise SystemExit("Empty value — nothing saved")
    out(f"Saved to the Keychain: hubspot_access_token (fp {store.set(tenant, 'hubspot_access_token', tok)})")


def cmd_init_tenant(tenant, inp=input, out=print, path=LOCAL_CONFIG):
    if tenant in ("tenant1", "tenant2"):
        raise SystemExit("tenant1/tenant2 are reserved for synthetic data. Use another name (for example live1).")
    out("Only non-secret account settings are asked. They are saved to config/tenants.local.json (git-ignored).")
    digits = lambda s: "".join(ch for ch in s if ch.isdigit())
    cfg = {
        "name": inp("Company / display name: ").strip() or tenant,
        "base_currency": (inp("Reporting currency (e.g. AUD): ").strip() or "AUD").upper(),
        "reporting_timezone": inp("Reporting time zone (e.g. Australia/Melbourne): ").strip() or "Australia/Melbourne",
        "ga4_property_id": digits(inp("GA4 property ID (digits): ")),
        "portal_id": int(digits(inp("HubSpot portal(hub) ID: ")) or 0),
        "login_customer_id": digits(inp("Google Ads manager (MCC) account ID — press Enter if you do not go through an MCC: ")) or None,
        "ads_accounts": [],
    }
    for cid in [digits(x) for x in inp("Google Ads customer IDs (comma-separated, dashes optional): ").split(",") if digits(x)]:
        cfg["ads_accounts"].append({"id": cid, "currency": (inp(f"  {cid} account currency: ").strip() or cfg["base_currency"]).upper(),
                                    "timezone": inp(f"  {cid} account time zone: ").strip() or cfg["reporting_timezone"], "campaigns": []})
    from zoneinfo import ZoneInfo
    ZoneInfo(cfg["reporting_timezone"])
    data = json.loads(path.read_text()) if path.exists() else {}
    data[tenant] = cfg
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    out(f"Saved: {path} (tenant {tenant})")


def main(argv=None, store=None):
    ap = argparse.ArgumentParser(prog="python -m rie.auth.setup")
    ap.add_argument("command", choices=["init-tenant", "google", "hubspot", "status", "remove"])
    ap.add_argument("--tenant", required=True)
    a = ap.parse_args(argv)
    store = store or SecretStore()
    if a.command == "init-tenant":
        cmd_init_tenant(a.tenant)
    elif a.command == "google":
        cmd_google(store, a.tenant)
    elif a.command == "hubspot":
        cmd_hubspot(store, a.tenant)
    elif a.command == "status":
        for k, v in store.status(a.tenant).items():
            print(f"{k:28} {v}")
    elif a.command == "remove":
        for n in SECRET_NAMES:
            print(n, "deleted" if store.delete(a.tenant, n) else "not present")


if __name__ == "__main__":
    sys.exit(main())
