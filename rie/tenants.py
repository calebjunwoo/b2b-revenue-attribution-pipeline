"""Synthetic tenant definitions (fixture-only; no real accounts).

Every account ID, portal ID and property ID is fake. Nothing connects to a real Google Ads / GA4 / HubSpot
account.
"""
from datetime import date

DATA_START = date(2026, 8, 1)
DATA_END = date(2026, 11, 15)  # last fetch date (tenant local date, inclusive)

TENANTS = {
    "tenant1": {
        "name": "Synthetic B2B SaaS Pty Ltd (fixture)",
        "base_currency": "AUD",
        "reporting_timezone": "Australia/Melbourne",
        "portal_id": 9000001,
        "ga4_property_id": "300000001",
        "ads_accounts": [
            {
                "id": "1110000001",
                "currency": "AUD",
                "timezone": "Australia/Melbourne",
                "campaigns": [
                    ("2001", "Brand Search AU"),
                    ("2002", "Generic Search AU"),
                    ("2003", "Competitor Search AU"),
                ],
            },
            {
                "id": "1110000002",
                "currency": "USD",
                "timezone": "America/Los_Angeles",
                "campaigns": [
                    ("2101", "Generic Search US"),
                    ("2102", "Retargeting US"),
                ],
            },
        ],
        # ad days left out on purpose (for completeness tests)
        "missing_ads_rows": [("2003", date(2026, 8, 20)), ("2101", date(2026, 10, 12))],
    },
    "tenant2": {
        "name": "Isolation Test Co (fixture)",
        "base_currency": "AUD",
        "reporting_timezone": "Australia/Melbourne",
        "portal_id": 9000002,
        "ga4_property_id": "300000002",
        "ads_accounts": [
            {
                "id": "2220000001",
                "currency": "AUD",
                "timezone": "Australia/Melbourne",
                # deliberately reuses tenant1's campaign names (isolation test)
                "campaigns": [("7001", "Brand Search AU"), ("7002", "Generic Search AU")],
            }
        ],
        "missing_ads_rows": [],
    },
}

FX_CURRENCIES = {"USD": 1.52, "NZD": 0.91}  # starting rates (→ AUD). JPY is left out on purpose

# Marks synthetic fixture tenants (to tell them apart in API warnings and real-account smoke tests)
for _t in TENANTS.values():
    _t.setdefault("synthetic", True)


def load_local_tenants(path=None):
    """Reads real-account tenant settings (no secrets) from config/tenants.local.json and adds them to TENANTS. The file is never committed."""
    import json
    from pathlib import Path
    p = Path(path) if path else Path(__file__).resolve().parent.parent / "config" / "tenants.local.json"
    if not p.exists():
        return []
    added = []
    for tid, cfg in json.loads(p.read_text(encoding="utf-8")).items():
        if tid in ("tenant1", "tenant2"):
            raise ValueError("local tenant id must not reuse fixture tenant ids")
        cfg = dict(cfg)
        cfg["synthetic"] = False
        cfg.setdefault("missing_ads_rows", [])
        TENANTS[tid] = cfg
        added.append(tid)
    return added
