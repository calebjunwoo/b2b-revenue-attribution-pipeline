"""REV-006: deterministic matching only. unknown/conflicted are held; confidence is never overstated."""
import pytest


def _attr(conn, tenant, et):
    return {r[0]: r[1:] for r in conn.execute(
        "SELECT entity_id, status, confidence_level, attribution_key, reason, channel, campaign_id FROM staging.attribution "
        "WHERE tenant_id=%s AND entity_type=%s", (tenant, et))}


@pytest.mark.parametrize("tenant", ["tenant1", "tenant2"])
@pytest.mark.parametrize("et,key", [("contact", "contact_attribution"), ("person", "person_attribution"), ("deal", "deal_attribution")])
def test_sql_matches_independent_oracle(conn, expected, tenant, et, key):
    got = {k: v[:4] for k, v in _attr(conn, tenant, et).items()}
    exp = {k: tuple(v) for k, v in expected[tenant][key].items()}
    assert got.keys() == exp.keys()
    diff = {k: (got[k], exp[k]) for k in got if got[k] != exp[k]}
    assert not diff, list(diff.items())[:5]


def test_golden_cases(conn, golden):
    contacts = _attr(conn, "tenant1", "contact")
    persons = _attr(conn, "tenant1", "person")
    deals = _attr(conn, "tenant1", "deal")
    pinfo = {r[0]: r[1:] for r in conn.execute(
        "SELECT person_id, contact_count, lead_created_date_local::text, to_char(lead_created_date_local,'YYYY-MM'), "
        "mql_date_local::text, sql_date_local::text FROM staging.persons WHERE tenant_id='tenant1'")}
    dinfo = {r[0]: r[1:] for r in conn.execute(
        "SELECT deal_id::text, currency, amount_base_at_close, to_char(closed_date_local,'YYYY-MM'), pipeline "
        "FROM staging.deals WHERE tenant_id='tenant1'")}
    person_of = dict(conn.execute("SELECT contact_id::text, person_id FROM staging.contacts WHERE tenant_id='tenant1'").fetchall())
    failures = []
    for case in golden:
        ref, e = str(case["ref"]), case["expected"]
        if case["kind"] == "contact":
            row = contacts.get(ref)
        elif case["kind"] == "person":
            row = persons.get(person_of.get(ref))
        else:
            row = deals.get(ref)
        if e.get("excluded"):
            if row is not None:
                failures.append((ref, "should be excluded"))
            continue
        status, level, _key, reason, channel, campaign = row
        actual = {"status": status, "level": level, "reason": reason, "channel": channel, "campaign_id": campaign}
        if case["kind"] == "person":
            cc, ld, lm, md, sd = pinfo[person_of[ref]]
            actual.update(contact_count=cc, lead_date=ld, lead_month=lm, mql_date=md, sql_date=sd)
        if case["kind"] == "deal":
            ccy, base_k, wm, pipe = dinfo[ref]
            actual.update(currency=ccy, amount_base=base_k, won_month=wm, pipeline=pipe)
        for k, v in e.items():
            if actual.get(k) != v:
                failures.append((case["kind"], ref, k, "expected", v, "got", actual.get(k), case["note"]))
    assert not failures, failures
    assert len(golden) >= 35


def test_only_deterministic_methods(conn):
    kinds = {r[0] for r in conn.execute("SELECT DISTINCT match_kind FROM staging.identity_matches")}
    assert kinds == {"deterministic"}
    models = {r[0] for r in conn.execute("SELECT DISTINCT model FROM staging.attribution")}
    assert models == {"deterministic_v1"}


def test_no_overclaimed_confidence(conn):
    # a direct contact must have click_view evidence
    n = conn.execute("""
        SELECT count(*) FROM staging.attribution a
        WHERE a.entity_type='contact' AND a.confidence_level='direct'
          AND NOT EXISTS (SELECT 1 FROM staging.identity_matches m WHERE m.tenant_id=a.tenant_id
                          AND m.source_ref='contact:'||a.entity_id AND m.method='gclid_click_view')""").fetchone()[0]
    assert n == 0
    # a contact with a campaign must have an evidence row for that campaign
    n = conn.execute("""
        SELECT count(*) FROM staging.attribution a
        WHERE a.entity_type='contact' AND a.campaign_id IS NOT NULL
          AND NOT EXISTS (SELECT 1 FROM staging.identity_matches m WHERE m.tenant_id=a.tenant_id
                          AND m.source_ref='contact:'||a.entity_id AND m.target_ref='campaign:'||a.campaign_id)""").fetchone()[0]
    assert n == 0
    # unknown/conflicted have no channel or campaign (CHECK constraint + check)
    n = conn.execute("SELECT count(*) FROM staging.attribution WHERE status<>'attributed' AND (campaign_id IS NOT NULL OR channel IS NOT NULL)").fetchone()[0]
    assert n == 0
    # aggregate_only has no campaign (a UTM alone never confirms a specific ad)
    n = conn.execute("SELECT count(*) FROM staging.attribution WHERE confidence_level='aggregate_only' AND campaign_id IS NOT NULL").fetchone()[0]
    assert n == 0


def test_unknown_and_conflicted_are_all_in_unmatched_pool(conn):
    n = conn.execute("""
        SELECT count(*) FROM staging.attribution a WHERE a.entity_type IN ('person','deal') AND a.status IN ('unknown','conflicted')
          AND NOT EXISTS (SELECT 1 FROM mart.unmatched_pool u WHERE u.tenant_id=a.tenant_id
                          AND u.entity_ref = a.entity_type||':'||a.entity_id AND u.reason = a.reason)""").fetchone()[0]
    assert n == 0
    counts = dict(conn.execute(
        "SELECT status, count(*) FROM staging.attribution WHERE tenant_id='tenant1' AND entity_type='person' GROUP BY 1").fetchall())
    assert counts["unknown"] > 0 and counts["conflicted"] > 0 and counts["attributed"] > 0
