"""Google Ads read-only adapter → raw.ads_campaign_daily, raw.ads_click_view.

Request: POST {host}/{version}/customers/{cid}/googleAds:search, body={"query": GAQL, "pageToken": ...}
Headers: Authorization: Bearer <oauth>, developer-token, and login-customer-id when going through an MCC.
[to confirm] the API version to use, whether the page size is fixed, and how far back click_view can be queried.

Incremental: a next-date cursor per account and stream. Campaign metrics re-read lookback_days when a new run starts from
a completed cursor, to pick up late conversion restatements (new fetched_at snapshots). click_view is queried one day at a time.
"""
from __future__ import annotations

import copy
from datetime import date, timedelta

from rie.connectors.base import Credentials, Request, RetryPolicy, RetryStats, Unit

HOST = "https://googleads.googleapis.com"
API_VERSION = "v26"  # checked 2026-11-23: v26.2 is the latest (release notes). Check again before connecting

CAMPAIGN_QUERY = ("SELECT customer.currency_code, customer.time_zone, campaign.id, campaign.name, campaign.status, "
                  "segments.date, metrics.cost_micros, metrics.clicks, metrics.impressions, metrics.conversions "
                  "FROM campaign WHERE segments.date = '{day}'")
CLICK_QUERY = "SELECT click_view.gclid, campaign.id, segments.date FROM click_view WHERE segments.date = '{day}'"


class GoogleAdsAdapter:
    source = "connector:google_ads"
    raw_tables = ("ads_campaign_daily", "ads_click_view")

    def __init__(self, tenant, accounts, transport, start: date, until: date, creds: Credentials,
                 login_customer_id=None, lookback_days=3, retry: RetryPolicy | None = None):
        self.tenant, self.accounts, self.transport = tenant, sorted(accounts), transport
        self.start, self.until, self.creds = start, until, creds
        self.login_customer_id, self.lookback_days = login_customer_id, lookback_days
        self.retry = retry or RetryPolicy()
        self.stats = RetryStats()

    def _headers(self):
        h = [("Authorization", f"Bearer {self.creds.token}")]  # no developer token (ended 2026-09-09)
        if self.login_customer_id:
            h.append(("login-customer-id", self.login_customer_id))
        return tuple(h)

    def initial_cursor(self, prev: dict | None) -> dict:
        if prev is None:
            return {"complete": False, "accounts": {a: {"campaign": {"next": self.start.isoformat(), "token": None},
                                                         "click": {"next": self.start.isoformat(), "token": None}}
                                                     for a in self.accounts}}
        cur = copy.deepcopy(prev)
        for a in self.accounts:
            cur["accounts"].setdefault(a, {"campaign": {"next": self.start.isoformat(), "token": None},
                                           "click": {"next": self.start.isoformat(), "token": None}})
        if prev.get("complete"):
            for a in self.accounts:
                c = cur["accounts"][a]["campaign"]
                c["next"] = max(self.start, date.fromisoformat(c["next"]) - timedelta(days=self.lookback_days)).isoformat()
                c["token"] = None
            cur["complete"] = False
        return cur

    def units(self, prev):
        cur = self.initial_cursor(prev)
        for acct in self.accounts:
            for stream in ("campaign", "click"):
                st = cur["accounts"][acct][stream]
                day = date.fromisoformat(st["next"])
                while day <= self.until:
                    q = (CAMPAIGN_QUERY if stream == "campaign" else CLICK_QUERY).format(day=day.isoformat())
                    body = {"query": q}
                    if st["token"]:
                        body["pageToken"] = st["token"]
                    resp = self.retry.send(self.transport, Request(
                        "POST", f"{HOST}/{API_VERSION}/customers/{acct}/googleAds:search", body=body, headers=self._headers()),
                        self.stats)
                    data = resp.json()
                    fetched_at = resp.headers.get("Date")
                    rows = [self._campaign_row(acct, r, fetched_at) if stream == "campaign" else self._click_row(acct, r, fetched_at)
                            for r in data.get("results", [])]
                    tok = data.get("nextPageToken")
                    if tok:
                        st["token"] = tok
                    else:
                        st["token"] = None
                        day += timedelta(days=1)
                        st["next"] = day.isoformat()
                    table = "ads_campaign_daily" if stream == "campaign" else "ads_click_view"
                    yield Unit({table: rows}, copy.deepcopy(cur), fetched_at)

    def finalize(self, cursor):
        c = copy.deepcopy(cursor)
        c["complete"] = True
        return c

    def _campaign_row(self, acct, r, fetched_at):
        m = r["metrics"]
        return {"tenant_id": self.tenant, "ads_account_id": acct,
                "account_currency": r["customer"]["currencyCode"], "account_timezone": r["customer"]["timeZone"],
                "campaign_id": str(r["campaign"]["id"]), "campaign_name": r["campaign"]["name"],
                "campaign_status": r["campaign"].get("status"), "date_local": r["segments"]["date"],
                "cost_micros": int(m.get("costMicros", 0)), "clicks": int(m.get("clicks", 0)),
                "impressions": int(m.get("impressions", 0)), "conversions": str(m.get("conversions", 0)),
                "fetched_at": fetched_at}

    def _click_row(self, acct, r, fetched_at):
        return {"tenant_id": self.tenant, "ads_account_id": acct, "gclid": r["clickView"]["gclid"],
                "campaign_id": str(r["campaign"]["id"]), "click_date_local": r["segments"]["date"], "fetched_at": fetched_at}
