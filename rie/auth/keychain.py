"""macOS Keychain store (python keyring → Security framework; secrets are never passed as command-line arguments).

Service name 'rie-revenue-engine', account name '<tenant>/<secret name>'.
Values are never printed. For checking, only the first 8 characters of the sha256 fingerprint are shown.
"""
from __future__ import annotations

import hashlib

import keyring

SERVICE = "rie-revenue-engine"
SECRET_NAMES = {
    "google_client_id": "Google OAuth client ID (desktop app)",
    "google_client_secret": "Google OAuth client secret",
    "google_refresh_token": "Google refresh token (saved automatically after consent)",
    "hubspot_access_token": "HubSpot service key (read-only scopes, pat-... format)",
}


class MissingSecret(RuntimeError):
    pass


def fingerprint(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()[:8]


class SecretStore:
    def __init__(self, backend=None):
        self.kr = backend or keyring

    def _account(self, tenant, name):
        if name not in SECRET_NAMES:
            raise KeyError(name)
        return f"{tenant}/{name}"

    def set(self, tenant: str, name: str, value: str) -> str:
        if not value or not value.strip():
            raise ValueError(f"{name} is empty")
        self.kr.set_password(SERVICE, self._account(tenant, name), value.strip())
        return fingerprint(value.strip())

    def get(self, tenant: str, name: str, required: bool = True) -> str | None:
        v = self.kr.get_password(SERVICE, self._account(tenant, name))
        if v is None and required:
            raise MissingSecret(f"Keychain has no '{name}' for tenant '{tenant}'. "
                                f"Run: python -m rie.auth.setup {'hubspot' if name.startswith('hubspot') else 'google'} --tenant {tenant}")
        return v

    def delete(self, tenant: str, name: str) -> bool:
        try:
            self.kr.delete_password(SERVICE, self._account(tenant, name))
            return True
        except keyring.errors.PasswordDeleteError:
            return False

    def status(self, tenant: str) -> dict:
        out = {}
        for n in SECRET_NAMES:
            v = self.get(tenant, n, required=False)
            out[n] = f"stored (fp {fingerprint(v)})" if v else "missing"
        return out

    def ref(self, tenant: str, name: str) -> str:
        return f"keychain://{SERVICE}/{self._account(tenant, name)}"
