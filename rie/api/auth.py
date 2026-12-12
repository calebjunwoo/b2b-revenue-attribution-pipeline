"""Bearer token → principal (user, tenant, role).

- Raw tokens are never stored; only sha256 hashes are compared.
- Development (RIE_ENV != production): dev tokens for the synthetic tenants are allowed. Production: only RIE_API_TOKENS_FILE (JSON: sha256 → principal).
- The tenant comes only from the token. A request parameter cannot choose the tenant.
"""
import hashlib
import hmac
import json
import os
from dataclasses import dataclass

ROLES = {"viewer": 1, "analyst": 2, "admin": 3}


@dataclass(frozen=True)
class Principal:
    user: str
    tenant: str
    role: str

    def can(self, need: str) -> bool:
        return ROLES[self.role] >= ROLES[need]


DEV_TOKENS = {
    "dev-viewer-tenant1": Principal("dev.viewer", "tenant1", "viewer"),
    "dev-analyst-tenant1": Principal("dev.analyst", "tenant1", "analyst"),
    "dev-admin-tenant1": Principal("dev.admin", "tenant1", "admin"),
    "dev-analyst-tenant2": Principal("dev.analyst2", "tenant2", "analyst"),
}


def _sha(t: str) -> str:
    return hashlib.sha256(t.encode()).hexdigest()


def _table():
    table = {}
    if os.environ.get("RIE_ENV", "dev") != "production":
        table.update({_sha(k): v for k, v in DEV_TOKENS.items()})
    path = os.environ.get("RIE_API_TOKENS_FILE")
    if path:
        for h, p in json.loads(open(path, encoding="utf-8").read()).items():
            if p["role"] not in ROLES:
                raise ValueError("bad role in tokens file")
            table[h] = Principal(p["user"], p["tenant"], p["role"])
    return table


def resolve(token: str | None) -> Principal | None:
    if not token:
        return None
    h = _sha(token)
    for k, p in _table().items():
        if hmac.compare_digest(k, h):
            return p
    return None
