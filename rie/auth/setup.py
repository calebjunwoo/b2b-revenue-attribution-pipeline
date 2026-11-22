"""실계정 연결 준비 — 사용자가 직접 실행하는 스크립트. (Claude/CI 는 실행하지 않는다)

    .venv/bin/python -m rie.auth.setup init-tenant --tenant live1   # 계정 ID 등 비밀 아닌 설정 → config/tenants.local.json
    .venv/bin/python -m rie.auth.setup google --tenant live1        # Google OAuth 동의 (Ads + GA4 읽기)
    .venv/bin/python -m rie.auth.setup hubspot --tenant live1       # HubSpot 액세스 토큰 등록
    .venv/bin/python -m rie.auth.setup status --tenant live1        # 무엇이 저장됐는지 (값은 안 보여 줌)
    .venv/bin/python -m rie.auth.setup remove --tenant live1        # Keychain 에서 삭제

- 비밀값은 getpass 로 입력받아(화면에 안 보임) Keychain 에만 저장. 파일·로그·화면에 출력하지 않는다.
- Google 동의는 PKCE + loopback(127.0.0.1) 리디렉션 + state 확인. 받은 access token 은 버리고 refresh token 만 저장.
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
# 최소 권한: GA4 는 읽기 전용 scope. Google Ads 는 읽기 전용 scope 가 없어 adwords scope 가 유일
# (2026-11-23 확인) → 계정 사용자 권한을 '읽기 전용'으로 주고, 코드는 SELECT 검색만 허용(live_http.py).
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
        self.wfile.write("<p>동의가 처리되었습니다. 이 창을 닫고 터미널로 돌아가세요.</p>".encode())

    def log_message(self, *a):  # 쿼리(인가 코드)를 콘솔에 남기지 않음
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
    return fps  # access token 은 저장하지 않고 버린다


def cmd_google(store, tenant, inp=input, secret_inp=getpass.getpass, open_browser=webbrowser.open, out=print):
    out("Google OAuth 클라이언트(유형: 데스크톱 앱) 정보를 입력하세요. 보안 비밀은 화면에 표시되지 않습니다.")
    client_id = inp("클라이언트 ID: ").strip()
    client_secret = secret_inp("클라이언트 보안 비밀 (입력 숨김): ").strip()
    verifier, challenge = pkce_pair()
    state = secrets.token_urlsafe(24)
    srv = wait_for_code()
    redirect_uri = f"http://127.0.0.1:{srv.server_address[1]}/callback"
    url = build_auth_url(client_id, redirect_uri, state, challenge)
    out("브라우저에서 Google 동의 화면을 엽니다. 요청 권한: Google Ads, Google Analytics 읽기 전용.")
    out("자동으로 열리지 않으면 이 주소를 직접 여세요 (비밀값 없음):\n" + url)
    open_browser(url)
    t = threading.Thread(target=srv.handle_request, daemon=True)
    t.start()
    t.join(srv.timeout + 5)
    srv.server_close()
    res = _Callback.result
    if not res:
        raise SystemExit("시간 안에 동의가 끝나지 않았습니다. 다시 실행하세요.")
    if not secrets.compare_digest(res.get("state", ""), state):
        raise SystemExit("state 불일치 — 중단합니다 (다른 요청이 섞였을 수 있음).")
    if "error" in res:
        raise SystemExit(f"동의 거부/오류: {res['error']}")
    fps = exchange_code(store, tenant, client_id, client_secret, res["code"], verifier, redirect_uri)
    out("Keychain 에 저장됨: " + ", ".join(f"{k} (fp {v})" for k, v in fps.items()))
    out("Google Ads developer token 은 2026-09-09 에 종료되어 필요 없습니다. 운영 계정을 읽으려면 이 Cloud 프로젝트가 "
        "Explorer 이상 접근 수준이어야 합니다 (docs/connect-real-accounts.md 3-1).")


def cmd_hubspot(store, tenant, secret_inp=getpass.getpass, out=print):
    out("HubSpot service key(Development > Keys > Service keys)를 붙여 넣으세요 (입력 숨김). 필요한 scope: " + ", ".join(HUBSPOT_SCOPES))
    out("기존 legacy private app 토큰도 같은 방식으로 쓸 수 있습니다.")
    out("쓰기(.write) scope 가 있는 토큰은 쓰지 마세요.")
    tok = secret_inp("HubSpot 액세스 토큰: ").strip()
    if not tok:
        raise SystemExit("빈 값 — 저장하지 않음")
    out(f"Keychain 에 저장됨: hubspot_access_token (fp {store.set(tenant, 'hubspot_access_token', tok)})")


def cmd_init_tenant(tenant, inp=input, out=print, path=LOCAL_CONFIG):
    if tenant in ("tenant1", "tenant2"):
        raise SystemExit("tenant1/tenant2 는 합성 데이터용 이름입니다. 다른 이름(예: live1)을 쓰세요.")
    out("비밀이 아닌 계정 설정만 묻습니다. 결과는 config/tenants.local.json (git 제외)에 저장됩니다.")
    digits = lambda s: "".join(ch for ch in s if ch.isdigit())
    cfg = {
        "name": inp("회사/표시 이름: ").strip() or tenant,
        "base_currency": (inp("보고 기준 통화 (예: AUD): ").strip() or "AUD").upper(),
        "reporting_timezone": inp("보고 타임존 (예: Australia/Melbourne): ").strip() or "Australia/Melbourne",
        "ga4_property_id": digits(inp("GA4 property ID (숫자): ")),
        "portal_id": int(digits(inp("HubSpot portal(hub) ID: ")) or 0),
        "login_customer_id": digits(inp("Google Ads 관리자(MCC) 계정 ID — MCC 를 거치지 않으면 Enter: ")) or None,
        "ads_accounts": [],
    }
    for cid in [digits(x) for x in inp("Google Ads 고객 ID (쉼표로 여러 개, 하이픈 무관): ").split(",") if digits(x)]:
        cfg["ads_accounts"].append({"id": cid, "currency": (inp(f"  {cid} 계정 통화: ").strip() or cfg["base_currency"]).upper(),
                                    "timezone": inp(f"  {cid} 계정 타임존: ").strip() or cfg["reporting_timezone"], "campaigns": []})
    from zoneinfo import ZoneInfo
    ZoneInfo(cfg["reporting_timezone"])
    data = json.loads(path.read_text()) if path.exists() else {}
    data[tenant] = cfg
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    out(f"저장됨: {path} (tenant {tenant})")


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
