"""Integration: the Payout Structure endpoint must not describe a RETIRED plan as one that pays.

Real routing, the real endpoint body, over the in-memory database double (docs/TESTING.md — there is
no staging Supabase). What this covers that the unit tests cannot: that the ENDPOINT asks the dated
question at all. `build_doc` can filter perfectly and still be handed no date.

OWNER-REPORTED 2026-12-14: *"i was just cheking the active comision structure it has a double dipping
for sales reps, there shoudl be only one plan - LuxeLink Performance Plan … These are discontinued -
NY / Luxelink Comp and Total Employee Comp Chicago"*.

★ THE SHAPE THAT MAKES THIS HIDE. OWNER DIRECTIVE 2026-11-30 (ruling 4) requires a retired plan to be
LEFT `is_active=true` so its accrued multi-month installments pay to term — DATING it is how it stops
taking new work. So a tenant that has followed the cutover procedure CORRECTLY is exactly the tenant
whose document listed retired plans as live. The rows below are LuxeLink's real rows, measured live
2026-12-14.

Two tenants of different shapes, because a feature is for every tenant (owner 2026-10-30): one
mid-cutover and one whose single plan carries no window at all, and neither tenant's plans may appear
in the other's document.
"""
import pytest

ORG_A = "854f6d7b-6590-4e4d-88ab-646f560d4f4c"     # mid-cutover: one new plan, two retired, one undated
ORG_B = "11111111-2222-3333-4444-555555555555"     # one plan, no date window at all
PATH = "/api/v1/commcalc/commission-plans/payout-structure"

# LuxeLink's real plan rows (measured live 2026-12-14).
P_NEW = {"id": "p-new", "org_id": ORG_A, "name": "LuxeLink Performance Plan", "is_active": True,
         "effective_from": "2026-12-01", "effective_to": None}
P_NY = {"id": "p-ny", "org_id": ORG_A, "name": "NY / Luxelink Comp", "is_active": True,
        "effective_from": None, "effective_to": "2026-11-30"}
P_CHI = {"id": "p-chi", "org_id": ORG_A, "name": "Total Employee Comp Chicago", "is_active": True,
         "effective_from": None, "effective_to": "2026-11-30"}
# Undated ON PURPOSE: dating the manager plans would drop their managers onto the rep plan through
# its default-scope assignment.
P_DM = {"id": "p-dm", "org_id": ORG_A, "name": "Total Comp DM", "is_active": True,
        "effective_from": None, "effective_to": None}
P_B = {"id": "p-b", "org_id": ORG_B, "name": "Other Tenant Comp", "is_active": True,
       "effective_from": None, "effective_to": None}

def _rule(rid, org, plan, label):
    return {"id": rid, "org_id": org, "plan_id": plan, "label": label,
            "match_field": "accessory", "match_op": "equals", "match_value": "yes",
            "qualifies": True, "payout_kind": "pct_price", "amount": 0.1, "pct": 0.1, "sort": 0}

RULES = [_rule("r-new", ORG_A, "p-new", "Accessories"), _rule("r-ny", ORG_A, "p-ny", "Accessories"),
         _rule("r-chi", ORG_A, "p-chi", "Accessory"), _rule("r-dm", ORG_A, "p-dm", "Accessories"),
         _rule("r-b", ORG_B, "p-b", "Accessories")]

#: `engine_mode='plan'` is what puts a tenant on the Commission Plans engine (mig 303).
CARRIERS = [{"id": "c-a", "org_id": ORG_A, "name": "Total", "code": "TOTAL",
             "is_default": True, "engine_mode": "plan"},
            {"id": "c-b", "org_id": ORG_B, "name": "Total", "code": "TOTAL",
             "is_default": True, "engine_mode": "plan"}]


@pytest.fixture
def wired(monkeypatch, fake_supabase):
    monkeypatch.setattr("app.modules.commcalc.router.get_supabase", lambda: fake_supabase)
    fake_supabase.seed("commcalc.carrier", CARRIERS)
    fake_supabase.seed("commcalc.commission_plan", [P_NEW, P_NY, P_CHI, P_DM, P_B])
    fake_supabase.seed("commcalc.commission_rule", RULES)
    return fake_supabase


def _names(body):
    return [p["name"] for p in body["plans"]]


def test_the_route_is_registered(app_module):
    from app.core.path_redact import route_templates
    assert PATH in set(route_templates(app_module))


def test_a_december_document_lists_only_the_plans_in_effect(wired, api_client):
    r = api_client.get(PATH, params={"fmt": "json", "org_id": ORG_A, "period": "December 2026"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["as_of"] == "2026-12-31"
    assert _names(body) == ["LuxeLink Performance Plan", "Total Comp DM"]


def test_the_retired_plans_are_reported_rather_than_silently_dropped(wired, api_client):
    """A rep moved off a retired plan still receives its accrued installments to term, so the plan
    must still be NAMED — just never as one that pays on a sale made now."""
    body = api_client.get(PATH, params={"fmt": "json", "org_id": ORG_A,
                                        "period": "December 2026"}).json()
    assert [(x["name"], x["ends"]) for x in body["retired_plans"]] == [
        ("NY / Luxelink Comp", "2026-11-30"),
        ("Total Employee Comp Chicago", "2026-11-30"),
    ]
    assert all("still paid out under it" in x["why"] for x in body["retired_plans"])


def test_november_gives_the_opposite_answer(wired, api_client):
    """★ THE CONTROL THAT MATTERS AS MUCH AS THE FIX. A document that always hid the old plans would
    pass the two tests above and be just as wrong: November WAS paid under them."""
    body = api_client.get(PATH, params={"fmt": "json", "org_id": ORG_A,
                                        "period": "November 2026"}).json()
    assert body["as_of"] == "2026-11-30"
    assert _names(body) == ["NY / Luxelink Comp", "Total Comp DM", "Total Employee Comp Chicago"]
    assert [(x["name"], x["starts"]) for x in body["retired_plans"]] == [
        ("LuxeLink Performance Plan", "2026-12-01")]


def test_with_no_period_the_document_answers_for_today(wired, api_client):
    import datetime
    body = api_client.get(PATH, params={"fmt": "json", "org_id": ORG_A}).json()
    assert body["as_of"] == datetime.date.today().isoformat()


def test_a_period_that_names_no_month_asks_no_dated_question(wired, api_client):
    """`"2026-12"` parses to a month but NAMES none, so `period_as_of` refuses to bound it (index
    §CORE-66). The document then restores the undated reading rather than guessing a date."""
    body = api_client.get(PATH, params={"fmt": "json", "org_id": ORG_A, "period": "2026-12"}).json()
    assert body["as_of"] is None
    assert len(body["plans"]) == 4 and body["retired_plans"] == []


def test_an_undated_plan_is_described_on_every_date(wired, api_client):
    """The second tenant's shape: one plan, no window. Its document must be unaffected."""
    for period in ("", "December 2026", "November 2026"):
        body = api_client.get(PATH, params={"fmt": "json", "org_id": ORG_B,
                                            "period": period}).json()
        assert _names(body) == ["Other Tenant Comp"], period
        assert body["retired_plans"] == [], period


def test_no_tenants_plans_reach_the_others_document(wired, api_client):
    """A tenant-scoped read is where cross-tenant leakage lives."""
    a = api_client.get(PATH, params={"fmt": "json", "org_id": ORG_A,
                                     "period": "December 2026"}).json()
    b = api_client.get(PATH, params={"fmt": "json", "org_id": ORG_B,
                                     "period": "December 2026"}).json()
    a_all = set(_names(a)) | {x["name"] for x in a["retired_plans"]}
    b_all = set(_names(b)) | {x["name"] for x in b["retired_plans"]}
    assert a_all & b_all == set()
    assert "Other Tenant Comp" not in a_all
