"""tenant 설정으로 어댑터 3개를 만든다. transport 를 주지 않으면 DisabledTransport (실제 전송 없음)."""
from rie.connectors.base import Credentials, DisabledTransport, RetryPolicy
from rie.connectors.ga4 import GA4Adapter
from rie.connectors.google_ads import GoogleAdsAdapter
from rie.connectors.hubspot import HubSpotAdapter
from rie.tenants import DATA_END, DATA_START, TENANTS


def build_adapters(tenant, transport=None, start=DATA_START, until=DATA_END, retry: RetryPolicy | None = None,
                   ads_page_hint=None, ga4_page_size=10000, hubspot_page_size=100):
    cfg = TENANTS[tenant]
    t = transport or DisabledTransport()
    mk = lambda: retry if retry is None else RetryPolicy(retry.max_attempts, retry.base_delay, retry.max_delay,
                                                         retry.retry_statuses, retry.sleep)
    return [
        GoogleAdsAdapter(tenant, [a["id"] for a in cfg["ads_accounts"]], t, start, until,
                         Credentials(f"secret://rie/{tenant}/google_ads"), retry=mk()),
        GA4Adapter(tenant, cfg["ga4_property_id"], t, start, until, Credentials(f"secret://rie/{tenant}/ga4"),
                   page_size=ga4_page_size, retry=mk()),
        HubSpotAdapter(tenant, cfg["portal_id"], t, Credentials(f"secret://rie/{tenant}/hubspot"),
                       page_size=hubspot_page_size, retry=mk()),
    ]
