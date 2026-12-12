"""GA4 Data API read-only adapter → raw.ga4_reports.

Request: POST https://analyticsdata.googleapis.com/v1beta/properties/{pid}:runReport (one day at a time, limit/offset).
Response metadata (timeZone, currencyCode, thresholding flag) is copied onto every row of that response.
[to confirm] the key event metric name format (`keyEvents:<event>`), the thresholding metadata field name, and quota usage.
Incremental: a next-date cursor, plus re-requesting lookback_days on a new run after completion (recent data settles late).
"""
from __future__ import annotations

import copy
from datetime import date, timedelta

from rie.connectors.base import Credentials, Request, RetryPolicy, RetryStats, Unit

HOST = "https://analyticsdata.googleapis.com"
REPORT = "daily_acquisition_v1"
DIMENSIONS = ["date", "sessionSource", "sessionMedium", "sessionCampaignName"]
METRICS = ["sessions", "keyEvents:generate_lead"]


class GA4Adapter:
    source = "connector:ga4"
    raw_tables = ("ga4_reports",)

    def __init__(self, tenant, property_id, transport, start: date, until: date, creds: Credentials,
                 page_size=10000, lookback_days=3, retry: RetryPolicy | None = None):
        self.tenant, self.property_id, self.transport = tenant, property_id, transport
        self.start, self.until, self.creds = start, until, creds
        self.page_size, self.lookback_days = page_size, lookback_days
        self.retry = retry or RetryPolicy()
        self.stats = RetryStats()
        self.last_quota = None

    def units(self, prev):
        if prev is None:
            cur = {"next": self.start.isoformat(), "offset": 0, "complete": False}
        else:
            cur = copy.deepcopy(prev)
            if prev.get("complete"):
                cur = {"next": max(self.start, date.fromisoformat(prev["next"]) - timedelta(days=self.lookback_days)).isoformat(),
                       "offset": 0, "complete": False}
        day = date.fromisoformat(cur["next"])
        while day <= self.until:
            body = {"dateRanges": [{"startDate": day.isoformat(), "endDate": day.isoformat()}],
                    "dimensions": [{"name": n} for n in DIMENSIONS], "metrics": [{"name": n} for n in METRICS],
                    "limit": self.page_size, "offset": cur["offset"], "returnPropertyQuota": True,
                    "orderBys": [{"dimension": {"dimensionName": n}} for n in DIMENSIONS]}
            resp = self.retry.send(self.transport, Request(
                "POST", f"{HOST}/v1beta/properties/{self.property_id}:runReport", body=body,
                headers=(("Authorization", f"Bearer {self.creds.token}"),)), self.stats)
            data = resp.json()
            self.last_quota = data.get("propertyQuota")
            meta = data.get("metadata", {})
            md = {"subject_to_thresholding": bool(meta.get("subjectToThresholding", False)),
                  "time_zone": meta.get("timeZone"), "currency_code": meta.get("currencyCode")}
            dn = [h["name"] for h in data.get("dimensionHeaders", [])]
            mn = [h["name"] for h in data.get("metricHeaders", [])]
            rows = []
            for r in data.get("rows", []):
                dv = {n: v["value"] for n, v in zip(dn, r["dimensionValues"])}
                mv = {n: int(v["value"]) for n, v in zip(mn, r["metricValues"])}
                d = dv.pop("date")
                rows.append({"tenant_id": self.tenant, "property_id": self.property_id, "property_timezone": md["time_zone"],
                             "requested_report": REPORT, "date_local": f"{d[:4]}-{d[4:6]}-{d[6:]}",
                             "dimension_json": dv, "metric_json": mv, "report_metadata": md,
                             "requested_at": resp.headers.get("Date")})
            got = cur["offset"] + len(data.get("rows", []))
            if got < int(data.get("rowCount", 0)) and data.get("rows"):
                cur["offset"] = got
            else:
                day += timedelta(days=1)
                cur["next"], cur["offset"] = day.isoformat(), 0
            yield Unit({"ga4_reports": rows}, copy.deepcopy(cur), resp.headers.get("Date"))

    def finalize(self, cursor):
        c = copy.deepcopy(cursor)
        c["complete"] = True
        return c
