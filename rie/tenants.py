"""Synthetic tenant definitions (fixture-only; no real accounts).

모든 계정 ID, 포털 ID, property ID는 가짜 값이다. 실제 Google Ads / GA4 / HubSpot
계정과 연결되지 않는다.
"""
from datetime import date

DATA_START = date(2026, 8, 1)
DATA_END = date(2026, 11, 15)  # 마지막 수집일 (tenant 로컬 날짜 기준, 포함)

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
        # 의도적으로 빠뜨린 광고 일자 행 (completeness 테스트용)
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
                # tenant1 과 같은 캠페인 이름을 일부러 사용 (격리 테스트)
                "campaigns": [("7001", "Brand Search AU"), ("7002", "Generic Search AU")],
            }
        ],
        "missing_ads_rows": [],
    },
}

FX_CURRENCIES = {"USD": 1.52, "NZD": 0.91}  # 시작 환율 (→ AUD). JPY 는 의도적으로 없음
