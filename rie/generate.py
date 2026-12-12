"""Deterministic synthetic fixture generator.

    python -m rie.generate --seed 42            # tenant1(1,000 contacts) + tenant2
    python -m rie.generate --check              # rebuild with the same seed and compare file hashes

Principles
- The same seed produces byte-identical files (sort_keys JSON, sorted iteration, string seeds).
- No real people's emails or phone numbers: every email is example.com / example.org.
- Deliberate data problems: missing UTMs, duplicate contacts, conflicting sources, 1:N / N:M associations,
  multiple currencies (including JPY with no exchange rate), month and DST boundary times, orphan associations, archived records,
  re-fetched snapshots (reloads), missing ad days, and GA4 thresholding warnings.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import random
import sys
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

from rie.config import FIXTURES
from rie.tenants import DATA_END, DATA_START, FX_CURRENCIES, TENANTS

UTC = timezone.utc
FILES = [
    "ads_campaign_daily",
    "ads_click_view",
    "ga4_reports",
    "hubspot_contacts",
    "hubspot_deals",
    "hubspot_associations",
    "fx_rates",
]


def iso(dt: datetime) -> str:
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def days(start: date, end: date):
    d = start
    while d <= end:
        yield d
        d += timedelta(days=1)


class Gen:
    def __init__(self, tenant: str, seed: int, n_contacts: int):
        self.tenant = tenant
        self.cfg = TENANTS[tenant]
        self.rng = random.Random(f"{tenant}:{seed}")
        self.n_contacts = n_contacts
        self.tz = ZoneInfo(self.cfg["reporting_timezone"])
        self.portal = self.cfg["portal_id"]
        self.out = {k: [] for k in FILES}
        self.golden = []
        self.campaigns = {}  # campaign_id -> (account, name)
        for acct in self.cfg["ads_accounts"]:
            for cid, name in acct["campaigns"]:
                self.campaigns[cid] = (acct, name)
        self.campaign_ids = sorted(self.campaigns)
        self.cutoff = datetime.combine(DATA_END, time(23, 59), self.tz)
        self.fetch_at = iso(datetime(2026, 11, 16, 6, 0, tzinfo=UTC))
        self.next_contact = 100001
        self.next_deal = 50001
        self.persons = []  # random persons (dicts)

    # ------------------------------------------------------------------ helpers
    def local_dt(self, d: date, rng=None) -> datetime:
        rng = rng or self.rng
        # Only 07:00–21:59 → avoids times that do not exist on the DST start day (2026-10-04 02:00)
        t = time(rng.randint(7, 21), rng.randint(0, 59), rng.randint(0, 59))
        return datetime.combine(d, t, self.tz)

    def rand_day(self, start=DATA_START, end=DATA_END) -> date:
        return start + timedelta(days=self.rng.randint(0, (end - start).days))

    def gclid(self) -> str:
        return "EAIaIQ" + "".join(self.rng.choice("0123456789abcdefABCDEF") for _ in range(24))

    def click_row(self, gclid: str, campaign_id: str, when: datetime):
        acct, _ = self.campaigns[campaign_id]
        self.out["ads_click_view"].append(
            {
                "tenant_id": self.tenant,
                "ads_account_id": acct["id"],
                "gclid": gclid,
                "campaign_id": campaign_id,
                "click_date_local": when.astimezone(ZoneInfo(acct["timezone"])).date().isoformat(),
                "fetched_at": self.fetch_at,
            }
        )

    def contact_row(self, contact_id, props, created: datetime, updated: datetime, archived=False):
        p = dict(props)
        p["createdate"] = iso(created)
        p["lastmodifieddate"] = iso(updated)
        self.out["hubspot_contacts"].append(
            {
                "tenant_id": self.tenant,
                "portal_id": self.portal,
                "contact_id": contact_id,
                "props_json": p,
                "created_at": iso(created),
                "updated_at": iso(updated),
                "archived": archived,
                "fetched_at": self.fetch_at,
            }
        )

    def deal_row(self, deal_id, name, amount, currency, pipeline, stage, created, closed, updated, archived=False):
        props = {
            "dealname": name,
            "amount": amount,
            "deal_currency_code": currency,
            "pipeline": pipeline,
            "dealstage": stage,
            "createdate": iso(created),
            "closedate": iso(closed) if closed else None,
            "hs_lastmodifieddate": iso(updated),
        }
        self.out["hubspot_deals"].append(
            {
                "tenant_id": self.tenant,
                "portal_id": self.portal,
                "deal_id": deal_id,
                "props_json": props,
                "amount": amount,
                "currency": currency,
                "pipeline": pipeline,
                "stage": stage,
                "created_at": iso(created),
                "closed_at": iso(closed) if closed else None,
                "updated_at": iso(updated),
                "archived": archived,
                "fetched_at": self.fetch_at,
            }
        )

    def assoc(self, contact_id, deal_id, label=None):
        self.out["hubspot_associations"].append(
            {
                "tenant_id": self.tenant,
                "portal_id": self.portal,
                "contact_id": contact_id,
                "deal_id": deal_id,
                "association_type_id": 4,  # HubSpot contact_to_deal (default association)
                "association_label": label,
                "fetched_at": self.fetch_at,
            }
        )

    # ------------------------------------------------------------- ads / ga4
    def gen_ads(self):
        missing = set(self.cfg["missing_ads_rows"])
        for cid in self.campaign_ids:
            acct, name = self.campaigns[cid]
            for d in days(DATA_START, DATA_END):
                if (cid, d) in missing:
                    continue
                impressions = self.rng.randint(400, 6000)
                clicks = max(1, int(impressions * self.rng.uniform(0.02, 0.09)))
                cpc_micros = self.rng.randint(150, 600) * 10_000  # 1.50 – 6.00 (account currency)
                cost = clicks * cpc_micros
                conv = Decimal(clicks * self.rng.uniform(0.02, 0.08)).quantize(Decimal("0.01"))
                fetched = datetime.combine(d + timedelta(days=1), time(6, 0), UTC)
                row = {
                    "tenant_id": self.tenant,
                    "ads_account_id": acct["id"],
                    "account_currency": acct["currency"],
                    "account_timezone": acct["timezone"],
                    "campaign_id": cid,
                    "campaign_name": name,
                    "campaign_status": "ENABLED",
                    "date_local": d.isoformat(),
                    "cost_micros": cost,
                    "clicks": clicks,
                    "impressions": impressions,
                    "conversions": str(conv),
                    "fetched_at": iso(fetched),
                }
                self.out["ads_campaign_daily"].append(row)
                if self.rng.random() < 0.04:  # snapshot re-fetched after late conversions or cost recalculation
                    r2 = dict(row)
                    r2["cost_micros"] = cost + self.rng.randint(-5, 5) * 10_000
                    r2["conversions"] = str(conv + Decimal("1.00"))
                    r2["fetched_at"] = iso(fetched + timedelta(days=3))
                    self.out["ads_campaign_daily"].append(r2)
        # Ordinary clicks that did not become leads (most clicks in click_view are not leads)
        for _ in range(200 if self.tenant == "tenant1" else 20):
            cid = self.rng.choice(self.campaign_ids)
            self.click_row(self.gclid(), cid, self.local_dt(self.rand_day()))

    def gen_ga4(self):
        prop = self.cfg["ga4_property_id"]
        tz = self.cfg["reporting_timezone"]
        for d in days(DATA_START, DATA_END):
            dims = [("google", "cpc", self.campaigns[c][1]) for c in self.campaign_ids]
            dims += [
                ("google", "organic", "(organic)"),
                ("(direct)", "(none)", "(direct)"),
                ("newsletter", "email", "nov_newsletter"),
                ("linkedin", "paid_social", "abm_q4"),
            ]
            day_rows = []
            for src, med, camp in dims:
                sessions = self.rng.randint(20, 400)
                row = {
                    "tenant_id": self.tenant,
                    "property_id": prop,
                    "property_timezone": tz,
                    "requested_report": "daily_acquisition_v1",
                    "date_local": d.isoformat(),
                    "dimension_json": {"sessionSource": src, "sessionMedium": med, "sessionCampaignName": camp},
                    "metric_json": {"sessions": sessions, "keyEvents:generate_lead": self.rng.randint(0, max(1, sessions // 25))},
                    "report_metadata": {
                        "subject_to_thresholding": self.rng.random() < 0.03,
                        "time_zone": tz,
                        "currency_code": self.cfg["base_currency"],
                    },
                    "requested_at": iso(datetime.combine(d + timedelta(days=1), time(7, 0), UTC)),
                }
                day_rows.append(row)
                if (DATA_END - d).days < 3:  # the last 3 days have re-requested snapshots because of processing lag
                    r2 = json.loads(json.dumps(row))
                    r2["metric_json"]["sessions"] = sessions + self.rng.randint(1, 15)
                    r2["requested_at"] = iso(datetime.combine(DATA_END + timedelta(days=1), time(9, 0), UTC))
                    day_rows.append(r2)
            # thresholding is flagged per GA4 response (report) → every row of that date gets the same value (v2: per row → per day)
            thr = day_rows[0]["report_metadata"]["subject_to_thresholding"]  # decided by the day's first draw (about 3% of days)
            for r in day_rows:
                r["report_metadata"]["subject_to_thresholding"] = thr
            self.out["ga4_reports"].extend(day_rows)

    def gen_fx(self):
        for ccy, start in sorted(FX_CURRENCIES.items()):
            rate = start
            for d in days(DATA_START - timedelta(days=7), DATA_END + timedelta(days=5)):
                rate = rate * (1 + self.rng.uniform(-0.004, 0.004))
                self.out["fx_rates"].append(
                    {"rate_date": d.isoformat(), "from_ccy": ccy, "to_ccy": "AUD", "rate": f"{rate:.6f}", "provider": "synthetic_fixture"}
                )

    # ---------------------------------------------------------- evidence
    def utm_for(self, cid, style):
        name = self.campaigns[cid][1]
        if style == "id":
            camp = cid
        else:
            camp = self.rng.choice([name, name.lower(), name.upper(), f"  {name} ", name.replace(" ", "  ")])
        return {"utm_source": "google", "utm_medium": "cpc", "utm_campaign": camp}

    def evidence(self, profile, created):
        rng = self.rng
        props, cid = {}, None
        if profile == "direct":
            cid = rng.choice(self.campaign_ids)
            g = self.gclid()
            self.click_row(g, cid, created - timedelta(minutes=rng.randint(1, 600)))
            props["hs_google_click_id"] = g
            if rng.random() < 0.6:
                props.update(self.utm_for(cid, "name"))
            props["hs_analytics_source"] = "PAID_SEARCH"
        elif profile in ("declared_name", "declared_id"):
            cid = rng.choice(self.campaign_ids)
            props.update(self.utm_for(cid, "id" if profile == "declared_id" else "name"))
            props["hs_analytics_source"] = "PAID_SEARCH"
        elif profile == "declared_nonpaid":
            src, med, camp, hs = rng.choice(
                [
                    ("newsletter", "email", "nov_newsletter", "EMAIL_MARKETING"),
                    ("newsletter", "Email", "oct_newsletter", "EMAIL_MARKETING"),
                    ("linkedin", "paid_social", "abm_q4", "PAID_SOCIAL"),
                    ("partner_site", "referral", None, "REFERRALS"),
                    ("facebook", "social", "brand_awareness", "SOCIAL_MEDIA"),
                ]
            )
            props.update({"utm_source": src, "utm_medium": med, "hs_analytics_source": hs})
            if camp:
                props["utm_campaign"] = camp
        elif profile == "agg_utm":
            props.update({"utm_source": "google", "utm_medium": "cpc", "hs_analytics_source": "PAID_SEARCH"})
            if rng.random() < 0.5:
                name = self.campaigns[rng.choice(self.campaign_ids)][1]
                props["utm_campaign"] = name[:-1] + "x"  # typo → cannot be matched to a campaign for certain
        elif profile == "agg_gbraid":
            props.update({"gbraid": "0AAAAA" + "".join(rng.choice("0123456789ABCDEF") for _ in range(16)), "hs_analytics_source": "DIRECT_TRAFFIC"})
        elif profile == "agg_hs":
            props["hs_analytics_source"] = "PAID_SEARCH"
        elif profile == "unknown":
            props["hs_analytics_source"] = rng.choice(["ORGANIC_SEARCH", "DIRECT_TRAFFIC", "OFFLINE", "REFERRALS"])
        elif profile == "gclid_unverified":
            props["hs_google_click_id"] = "NOTFOUND" + self.gclid()  # click id not in click_view
            props["hs_analytics_source"] = rng.choice(["PAID_SEARCH", "OFFLINE"])
        elif profile == "conflict":
            cid = rng.choice(self.campaign_ids)
            other = rng.choice([c for c in self.campaign_ids if c != cid])
            g = self.gclid()
            self.click_row(g, cid, created - timedelta(minutes=rng.randint(1, 600)))
            props["hs_google_click_id"] = g
            props.update(self.utm_for(other, "name"))
            props["hs_analytics_source"] = "PAID_SEARCH"
        return props

    PROFILES = [
        ("direct", 0.28),
        ("declared_name", 0.14),
        ("declared_id", 0.05),
        ("declared_nonpaid", 0.10),
        ("agg_utm", 0.05),
        ("agg_gbraid", 0.02),
        ("agg_hs", 0.03),
        ("unknown", 0.28),
        ("gclid_unverified", 0.02),
        ("conflict", 0.03),
    ]

    def pick_profile(self):
        r, acc = self.rng.random(), 0.0
        for name, w in self.PROFILES:
            acc += w
            if r < acc:
                return name
        return "unknown"

    # ---------------------------------------------------------- random CRM
    def gen_random_crm(self):
        rng = self.rng
        n_companies = max(5, self.n_contacts // 3)
        contacts_made = 0
        n = 0
        while contacts_made < self.n_contacts:
            n += 1
            cid = self.next_contact
            self.next_contact += 1
            created = self.local_dt(self.rand_day())
            has_email = rng.random() > 0.03
            email = f"lead{n:05d}@{'example.com' if n % 2 else 'example.org'}" if has_email else None
            profile = self.pick_profile()
            props = {"company": f"Synthetic Co {rng.randint(1, n_companies):04d}"}
            if email:
                props["email"] = email
            props.update(self.evidence(profile, created))
            # funnel
            mql = created + timedelta(days=rng.uniform(0, 10)) if rng.random() < 0.45 else None
            sql_ = mql + timedelta(days=rng.uniform(1, 20)) if mql and rng.random() < 0.5 else None
            if mql and mql > self.cutoff:
                mql = sql_ = None
            if sql_ and sql_ > self.cutoff:
                sql_ = None
            stage = "salesqualifiedlead" if sql_ else "marketingqualifiedlead" if mql else "lead"
            drop_mql_date = mql is not None and rng.random() < 0.03  # missing stage-change history
            person = {"contact_ids": [cid], "created": created, "mql": mql, "sql": sql_, "company": props["company"]}
            self.persons.append(person)

            base = dict(props)
            base["lifecyclestage"] = stage
            base["hs_lifecyclestage_lead_date"] = iso(created)
            if mql and not drop_mql_date:
                base["hs_lifecyclestage_marketingqualifiedlead_date"] = iso(mql)
            if sql_:
                base["hs_lifecyclestage_salesqualifiedlead_date"] = iso(sql_)
            last_event = max(x for x in [created, mql, sql_] if x)
            archived = rng.random() < 0.01
            if sql_ and rng.random() < 0.3:
                # Earlier snapshot: the state before SQL. Only the latest snapshot should reach staging.
                old = {k: v for k, v in base.items() if k != "hs_lifecyclestage_salesqualifiedlead_date"}
                old["lifecyclestage"] = "marketingqualifiedlead"
                self.contact_row(cid, old, created, sql_ - timedelta(hours=1))
            if archived:
                self.contact_row(cid, base, created, last_event + timedelta(hours=1))
                self.contact_row(cid, base, created, last_event + timedelta(days=2), archived=True)
                person["archived_ids"] = [cid]
            else:
                self.contact_row(cid, base, created, last_event + timedelta(hours=1))
            contacts_made += 1

            # Duplicate contact (same email, case and whitespace variations)
            if email and contacts_made < self.n_contacts and rng.random() < 0.06:
                did = self.next_contact
                self.next_contact += 1
                dcreated = created + timedelta(days=rng.uniform(1, 20))
                if dcreated > self.cutoff:
                    dcreated = created + timedelta(hours=2)
                variant = rng.choice([email.upper(), f" {email} ", email.capitalize()])
                dprops = {"email": variant, "company": props["company"], "lifecyclestage": "lead", "hs_lifecyclestage_lead_date": iso(dcreated)}
                r = rng.random()
                if r < 0.3 and profile in ("direct", "declared_name", "declared_id") and props.get("utm_campaign") is not None:
                    dprops.update({k: props[k] for k in ("utm_source", "utm_medium", "utm_campaign")})
                elif r < 0.5:
                    other = rng.choice(self.campaign_ids)
                    dprops.update(self.utm_for(other, "name"))
                self.contact_row(did, dprops, dcreated, dcreated + timedelta(hours=1))
                person["contact_ids"].append(did)
                contacts_made += 1

    def gen_random_deals(self):
        rng = self.rng
        by_company = {}
        for p in self.persons:
            by_company.setdefault(p["company"], []).append(p)
        stages_open = ["appointmentscheduled", "qualifiedtobuy", "presentationscheduled", "decisionmakerboughtin", "contractsent"]
        for p in self.persons:
            if p["sql"]:
                start, prob = p["sql"], 0.75
            elif p["mql"]:
                start, prob = p["mql"], 0.06
            else:
                continue
            n_deals = 0
            while rng.random() < (prob if n_deals == 0 else 0.12):
                created = start + timedelta(days=rng.uniform(0, 14) + 30 * n_deals)
                if created > self.cutoff:
                    break
                n_deals += 1
                deal_id = self.next_deal
                self.next_deal += 1
                currency = rng.choices(["AUD", "USD", "NZD", "JPY"], [0.68, 0.20, 0.09, 0.03])[0]
                amt = Decimal(rng.randint(30, 900) * 100) + Decimal(rng.choice([0, 0, 0, 50])) / 100 * 100
                if currency == "JPY":
                    amt = amt * 100
                amount = None if rng.random() < 0.02 else f"{amt:.2f}"
                pipeline = "renewals" if rng.random() < 0.07 else "default"
                closed = created + timedelta(days=rng.uniform(7, 75))
                if closed <= self.cutoff:
                    stage = "closedwon" if rng.random() < 0.45 else "closedlost"
                else:
                    stage, closed = rng.choice(stages_open), None
                updated = (closed or created) + timedelta(hours=3)
                archived = rng.random() < 0.01
                if closed and rng.random() < 0.2:  # earlier snapshot (open)
                    self.deal_row(deal_id, f"Deal {deal_id}", amount, currency, pipeline, "contractsent", created, None, created + timedelta(hours=1))
                self.deal_row(deal_id, f"Deal {deal_id}", amount, currency, pipeline, stage, created, closed, updated, archived)
                contact = p["contact_ids"][0] if len(p["contact_ids"]) == 1 or rng.random() < 0.85 else p["contact_ids"][1]
                self.assoc(contact, deal_id)
                if rng.random() < 0.18:  # a colleague at the same company is linked to the deal too → N:M
                    mates = [m for m in by_company[p["company"]] if m is not p and m["created"] < created]
                    if mates:
                        self.assoc(rng.choice(mates)["contact_ids"][0], deal_id, "Decision maker")

    # ---------------------------------------------------------- golden cases
    def gen_golden(self):
        """Hand-defined mapping cases. Expected results (golden_cases.json) are written as 'intent', separately from the rule implementation."""
        T = lambda s: datetime.fromisoformat(s.replace("Z", "+00:00"))
        L = lambda s: datetime.fromisoformat(s).replace(tzinfo=self.tz)

        def contact(cid, created, ev, email=None, mql=None, sql_=None, stage=None, archived=False):
            props = {"company": "Golden Co"}
            if email:
                props["email"] = email
            props.update(ev)
            props["lifecyclestage"] = stage or ("salesqualifiedlead" if sql_ else "marketingqualifiedlead" if mql else "lead")
            props["hs_lifecyclestage_lead_date"] = iso(created)
            if mql:
                props["hs_lifecyclestage_marketingqualifiedlead_date"] = iso(mql)
            if sql_:
                props["hs_lifecyclestage_salesqualifiedlead_date"] = iso(sql_)
            upd = max(x for x in [created, mql, sql_] if x) + timedelta(hours=1)
            self.contact_row(cid, props, created, upd)
            if archived:
                self.contact_row(cid, props, created, upd + timedelta(days=1), archived=True)

        def exp(kind, ref, note, **e):
            self.golden.append({"kind": kind, "ref": ref, "note": note, "expected": e})

        utm = lambda camp, src="google", med="cpc": {"utm_source": src, "utm_medium": med, "utm_campaign": camp}

        g = "G01CLICKgolden000000001"
        self.click_row(g, "2001", L("2026-08-10T10:55:00"))
        contact(90001, L("2026-08-10T11:00:00"), {"hs_google_click_id": g, **utm("Brand Search AU"), "hs_analytics_source": "PAID_SEARCH"},
                "golden01@example.com", L("2026-08-12T10:00:00"), L("2026-08-20T10:00:00"))
        exp("contact", 90001, "gclid in click_view and matches the UTM", status="attributed", level="direct", channel="paid_search", campaign_id="2001")

        g = "G02CLICKgolden000000002"
        self.click_row(g, "2102", L("2026-08-15T14:50:00"))
        contact(90002, L("2026-08-15T15:00:00"), {"hs_google_click_id": g, "hs_analytics_source": "PAID_SEARCH"},
                "golden02@example.com", L("2026-08-16T10:00:00"), L("2026-08-25T10:00:00"))
        exp("contact", 90002, "gclid only, no UTM (USD/LA account campaign)", status="attributed", level="direct", channel="paid_search", campaign_id="2102")

        contact(90003, L("2026-08-20T13:00:00"), utm("  generic search AU "), "golden03@example.com", L("2026-08-22T10:00:00"), L("2026-09-01T10:00:00"))
        exp("contact", 90003, "UTM campaign name (case and whitespace variations)", status="attributed", level="declared", channel="paid_search", campaign_id="2002")

        contact(90004, L("2026-09-02T12:00:00"), utm("2003"), "golden04@example.com", L("2026-09-03T10:00:00"), L("2026-09-10T10:00:00"))
        exp("contact", 90004, "campaign id in the UTM", status="attributed", level="declared", channel="paid_search", campaign_id="2003")

        contact(90005, L("2026-09-03T12:00:00"), {"utm_source": "google", "utm_medium": "cpc"}, "golden05@example.com")
        exp("contact", 90005, "google/cpc but no campaign", status="attributed", level="aggregate_only", channel="paid_search", campaign_id=None)

        contact(90006, L("2026-09-04T12:00:00"), {"hs_analytics_source": "PAID_SEARCH"}, "golden06@example.com")
        exp("contact", 90006, "only HubSpot original source=PAID_SEARCH", status="attributed", level="aggregate_only", channel="paid_search", campaign_id=None)

        contact(90007, L("2026-09-05T12:00:00"), {"gbraid": "0AAAAAGOLDEN07", "hs_analytics_source": "DIRECT_TRAFFIC"}, "golden07@example.com")
        exp("contact", 90007, "gbraid only (individual clicks cannot be looked up)", status="attributed", level="aggregate_only", channel="paid_search", campaign_id=None)

        contact(90008, L("2026-09-06T12:00:00"), {"hs_analytics_source": "ORGANIC_SEARCH"}, "golden08@example.com")
        exp("contact", 90008, "no tracking evidence", status="unknown", level="unknown", channel=None, campaign_id=None, reason="no_tracking_evidence")

        contact(90009, L("2026-09-07T12:00:00"), {"hs_google_click_id": "G09-NOT-IN-CLICK-VIEW", "hs_analytics_source": "OFFLINE"}, "golden09@example.com")
        exp("contact", 90009, "gclid not in click_view", status="unknown", level="unknown", channel=None, campaign_id=None, reason="gclid_not_in_click_view")

        g = "G10CLICKgolden000000010"
        self.click_row(g, "2001", L("2026-09-08T11:50:00"))
        contact(90010, L("2026-09-08T12:00:00"), {"hs_google_click_id": g, **utm("Generic Search US")}, "golden10@example.com")
        exp("contact", 90010, "gclid campaign (2001) ≠ UTM campaign (2101)", status="conflicted", level="unknown", channel=None, campaign_id=None, reason="click_vs_utm_conflict")

        g = "G11CLICKgolden000000011"
        self.click_row(g, "2002", L("2026-09-10T11:50:00"))
        contact(90011, L("2026-09-10T12:00:00"), {"hs_google_click_id": g}, "golden11@example.com")
        contact(90111, L("2026-09-25T12:00:00"), utm("Generic Search AU"), "  GOLDEN11@Example.COM ")
        exp("person", 90011, "2 duplicate contacts, same campaign → one person, direct", status="attributed", level="direct", channel="paid_search", campaign_id="2002", contact_count=2, lead_month="2026-09")

        contact(90012, L("2026-09-11T12:00:00"), utm("Brand Search AU"), "golden12@example.com")
        contact(90112, L("2026-10-02T12:00:00"), utm("Generic Search US"), " Golden12@example.com")
        exp("person", 90012, "duplicate contacts disagree on campaign", status="conflicted", level="unknown", channel=None, campaign_id=None, reason="duplicate_contacts_disagree", contact_count=2)

        contact(90013, L("2026-09-12T12:00:00"), utm("nov_newsletter", "newsletter", "email"), "golden13@example.com", L("2026-09-13T10:00:00"), L("2026-09-20T10:00:00"))
        exp("contact", 90013, "non-ad channel UTM (email)", status="attributed", level="declared", channel="email", campaign_id=None)

        contact(90014, T("2026-09-30T14:30:00Z"), {}, "golden14@example.com")
        exp("person", 90014, "UTC 9/30 → Melbourne 10/1 00:30 (AEST)", lead_month="2026-10", lead_date="2026-10-01")
        contact(90015, T("2026-10-31T13:15:00Z"), {}, "golden15@example.com")
        exp("person", 90015, "UTC 10/31 → Melbourne 11/1 00:15 (AEDT, after DST)", lead_month="2026-11", lead_date="2026-11-01")
        contact(90016, T("2026-10-31T12:45:00Z"), {}, "golden16@example.com")
        exp("person", 90016, "UTC 10/31 12:45 → Melbourne 10/31 23:45", lead_month="2026-10", lead_date="2026-10-31")

        contact(90017, L("2026-09-15T12:00:00"), utm("Brand Search AU"), "golden17@example.com", archived=True)
        exp("contact", 90017, "archived (deleted) contact excluded from staging", excluded=True)

        contact(90018, L("2026-09-16T12:00:00"), {})
        contact(90118, L("2026-09-16T12:05:00"), {})
        exp("person", 90018, "no email → kept as separate people (no merge)", contact_count=1)
        exp("person", 90118, "no email → kept as separate people (no merge)", contact_count=1)

        contact(90019, L("2026-09-17T12:00:00"), utm("Brand Serch AU"), "golden19@example.com")
        exp("contact", 90019, "typo in campaign name → campaign cannot be confirmed", status="attributed", level="aggregate_only", channel="paid_search", campaign_id=None)

        contact(90020, L("2026-09-18T12:00:00"), {}, "golden20@example.com", None, L("2026-10-05T10:00:00"), stage="salesqualifiedlead")
        exp("person", 90020, "SQL stage but no MQL entry date → not counted as MQL", mql_date=None, sql_date="2026-10-05")

        # ---- deals
        def deal(did, amount, ccy, created, stage, closed=None, pipeline="default", archived=False, prior_open=False):
            if prior_open:
                self.deal_row(did, f"Golden {did}", amount, ccy, pipeline, "contractsent", created, None, created + timedelta(hours=1))
            upd = (closed or created) + timedelta(hours=3)
            self.deal_row(did, f"Golden {did}", amount, ccy, pipeline, stage, created, closed, upd, archived)

        deal(80001, "24000.00", "AUD", L("2026-09-01T12:00:00"), "closedwon", L("2026-10-15T14:00:00"), prior_open=True)
        self.assoc(90001, 80001)
        self.assoc(99999999, 80001)  # orphan association: contact does not exist
        exp("deal", 80001, "single contact (direct) + orphan association ignored", status="attributed", level="direct", channel="paid_search", campaign_id="2001", won_month="2026-10")

        deal(80002, "18000.00", "AUD", L("2026-09-15T12:00:00"), "presentationscheduled")
        self.assoc(90001, 80002)
        self.assoc(90003, 80002, "Decision maker")
        exp("deal", 80002, "N:M, linked contacts have different campaigns (2001 vs 2002)", status="conflicted", level="unknown", campaign_id=None, reason="associated_persons_disagree")

        deal(80003, "10000.00", "NZD", L("2026-10-01T12:00:00"), "closedwon", L("2026-10-28T12:00:00"))
        self.assoc(90111, 80003)
        exp("deal", 80003, "linked to a duplicate (non-primary) contact → attributed at person level", status="attributed", level="direct", channel="paid_search", campaign_id="2002", currency="NZD")

        deal(80004, "30000.00", "AUD", L("2026-09-20T12:00:00"), "closedlost", L("2026-10-10T12:00:00"))
        self.assoc(90008, 80004)
        self.assoc(90004, 80004)
        exp("deal", 80004, "unknown + declared(2003) → declared", status="attributed", level="declared", channel="paid_search", campaign_id="2003")

        deal(80005, "5000.00", "AUD", L("2026-10-05T12:00:00"), "closedwon", L("2026-10-25T12:00:00"))
        exp("deal", 80005, "no associations", status="unknown", level="unknown", campaign_id=None, reason="no_associated_contacts")

        deal(80006, "1500000.00", "JPY", L("2026-09-25T12:00:00"), "closedwon", L("2026-10-18T12:00:00"))
        self.assoc(90003, 80006)
        exp("deal", 80006, "JPY with no exchange rate → excluded from revenue totals", status="attributed", level="declared", campaign_id="2002", amount_base=None)

        deal(80007, None, "AUD", L("2026-09-26T12:00:00"), "closedwon", L("2026-10-22T12:00:00"))
        self.assoc(90004, 80007)
        exp("deal", 80007, "won but amount is NULL", status="attributed", level="declared", campaign_id="2003", amount_base=None)

        deal(80008, "50000.00", "AUD", L("2026-09-27T12:00:00"), "closedwon", L("2026-10-01T12:00:00"), archived=True)
        self.assoc(90013, 80008)
        exp("deal", 80008, "archived (deleted) deal excluded", excluded=True)

        deal(80009, "12000.00", "AUD", L("2026-10-01T12:00:00"), "closedwon", T("2026-10-31T13:30:00Z"))
        self.assoc(90013, 80009)
        exp("deal", 80009, "closed UTC 10/31 → Melbourne 11/1 (November revenue)", status="attributed", level="declared", channel="email", campaign_id=None, won_month="2026-11")

        deal(80010, "15000.00", "USD", L("2026-09-05T12:00:00"), "closedwon", L("2026-10-20T15:00:00"))
        self.assoc(90002, 80010)
        exp("deal", 80010, "won in USD, first deal of a 1:N", status="attributed", level="direct", campaign_id="2102", currency="USD")

        deal(80011, "8000.00", "USD", L("2026-10-01T12:00:00"), "qualifiedtobuy")
        self.assoc(90002, 80011)
        exp("deal", 80011, "second deal of a 1:N", status="attributed", level="direct", campaign_id="2102")

        deal(80012, "9000.00", "AUD", L("2026-10-08T12:00:00"), "decisionmakerboughtin")
        self.assoc(90005, 80012)
        self.assoc(90008, 80012)
        exp("deal", 80012, "aggregate_only + unknown → aggregate_only", status="attributed", level="aggregate_only", channel="paid_search", campaign_id=None)

        deal(80013, "7000.00", "AUD", L("2026-10-09T12:00:00"), "closedwon", L("2026-10-30T12:00:00"), pipeline="renewals")
        self.assoc(90006, 80013)
        exp("deal", 80013, "renewals pipeline → excluded from new-business KPIs", pipeline="renewals", status="attributed", level="aggregate_only")

        deal(80014, "11000.00", "AUD", L("2026-10-12T12:00:00"), "appointmentscheduled")
        self.assoc(90012, 80014)
        exp("deal", 80014, "linked to a conflicted person → conflicted", status="conflicted", level="unknown", campaign_id=None, reason="associated_person_conflicted")

        deal(80015, "4000.00", "AUD", L("2026-10-14T12:00:00"), "appointmentscheduled")
        self.assoc(90017, 80015)
        exp("deal", 80015, "linked only to an archived contact → unknown", status="unknown", level="unknown", campaign_id=None, reason="no_associated_contacts")

    # ---------------------------------------------------------------- run
    def run(self, golden: bool):
        self.gen_fx()
        self.gen_ads()
        self.gen_ga4()
        if golden:
            self.gen_golden()
        self.gen_random_crm()
        self.gen_random_deals()
        return self.out


def write_tenant(tenant: str, seed: int, n_contacts: int, out_dir: Path, golden: bool) -> dict:
    g = Gen(tenant, seed, n_contacts)
    data = g.run(golden)
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest = {"tenant_id": tenant, "seed": seed, "generator": "rie.generate v2", "files": {}}
    for name in FILES:
        rows = data[name]
        if name == "fx_rates" and tenant != "tenant1":
            rows = []  # fx is a global table: kept only in the tenant1 fixture
        body = "".join(json.dumps(r, sort_keys=True, ensure_ascii=False, separators=(",", ":")) + "\n" for r in rows)
        (out_dir / f"{name}.jsonl").write_text(body, encoding="utf-8")
        manifest["files"][name] = {"rows": len(rows), "sha256": hashlib.sha256(body.encode()).hexdigest()}
    (out_dir / "golden_cases.json").write_text(json.dumps(g.golden, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    return manifest


PLAN = [("tenant1", 1000, True), ("tenant2", 60, False)]


def generate_all(seed: int, root: Path = FIXTURES) -> dict:
    return {t: write_tenant(t, seed, n, root / t, golden) for t, n, golden in PLAN}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--out", type=Path, default=FIXTURES)
    a = ap.parse_args(argv)
    res = generate_all(a.seed, a.out)
    for t, m in res.items():
        print(t, {k: v["rows"] for k, v in m["files"].items()})


if __name__ == "__main__":
    sys.exit(main())
