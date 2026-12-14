"""Integration: PER-UNIT SPIFF UNITS through the REAL app — which record paid, and who may read it.

Real routing, real middleware, the real endpoint body — over the in-memory database double, with
conftest blocking every outbound socket. There is no staging Supabase, so "integration" here means
the app, not a real database (docs/TESTING.md).

WHAT THIS COVERS THAT `harness_spiff_units.py` CANNOT (it proves the counting, DB-free):

  • THE REPORT CARRIES THE RECORD TO THE WIRE. A rep paid per unit must be able to see whether the
    number came from the store's sales report or from what they typed at closing — the whole point of
    §COMMCALC-123 is that the two can differ, and a figure whose basis the reader cannot see invites
    the wrong one being trusted.
  • A SPIFF NOTHING COULD ANSWER IS A ROW, not an absence. `record_key: 'none'` reaches the screen
    with its reason, because a declaration that paid nobody must be visible or it reads as a tenant
    who never declared it.
  • WHO MAY READ IT. The endpoint serves only what `GET /commissions/{period}` served that caller, so
    a self-scoped rep sees their OWN spiff rows and no coworker's pay, and no caller reaches another
    tenant's — the two leaks a per-rep money report is for.
  • THE ALLOW-LIST LETS THE RECORD THROUGH. `payout_audience` strips every field not named on it, and
    that is how the achievement award's own record (§COMMCALC-122) reached nobody. A test that only
    read the table would not have seen it.
  • AN EMPTY REPORT SAYS WHICH KIND OF EMPTY IT IS.

    python3 -m pytest tests/integration/test_spiff_units_endpoint.py -q
"""
import pytest

PATH = "/api/v1/commcalc/spiff-units/{period}"
URL = "/api/v1/commcalc/spiff-units/December%202026"
PERIOD = "December 2026"

HOUSE = "00000000-0000-0000-0000-000000000001"
ORG_B = "00000000-0000-0000-0000-0000000000b2"
TENANTS = [HOUSE, ORG_B]

ADMIN, REP = "administrator", "sales_rep"

#: Each tenant's own store and its own rep. The spiff NAMES are each tenant's own words, so a leak
#: is unmistakable rather than inferred.
OWN_STORE = {HOUSE: "B-1115", ORG_B: "LUX-NY-NOSTRAND"}
OWN_REP = {HOUSE: "Arora, Tanish", ORG_B: "Naima, Khan"}
OWN_SPIFF = {HOUSE: "HOUSEWORD thing", ORG_B: "OTHERWORD thing"}


def _detail(org):
    """One spiff answered by the sales report, one by the rep's own declaration, one answered by
    NOTHING — the three verdicts the report must be able to show."""
    return [
        {"name": OWN_SPIFF[org], "rate": 5, "units": 3.0, "record": "feed",
         "source": "product:kit", "answered": True, "why": "counted from the sales report",
         "amount": 15.0},
        {"name": OWN_SPIFF[org] + " two", "rate": 10, "units": 4.0, "record": "declaration",
         "source": "metric:thing_two", "answered": True,
         "why": "counted from what the rep declared at closing", "amount": 40.0},
        {"name": OWN_SPIFF[org] + " three", "rate": 20, "units": 0.0, "record": "none",
         "source": "", "answered": False,
         "why": "not measured — nobody declared that category for this person", "amount": 0.0},
    ]


def _comm_rows():
    rows = []
    for i, org in enumerate(TENANTS):
        # The rep who is also a LOGIN below, and a coworker who is not — so a self-scoped caller
        # being served one row is a bound and not an artefact of there being only one row.
        for who in (OWN_REP[org], "Coworker of %s" % org[-2:]):
            rows.append({
                "id": "c%s%s" % (i, who[:4]), "org_id": org, "period": PERIOD,
                "period_month": 12, "period_year": 2026,
                "epay_salesperson": who, "storeops_name": who, "store": OWN_STORE[org],
                "tier": 1.0, "tier_source": "dlar", "kpis_met": 7, "total_kpis": 7,
                "premium_acts": 1, "byod_acts": 0, "upgrade_acts": 0,
                "premium_comm": 5, "byod_comm": 0, "upgrade_comm": 0, "acc_comm": 0,
                "setup_fee_comm": 0, "trade_in_comm": 0, "acima_comm": 0,
                "custom_comm": 55.0, "subtotal": 60.0, "total_payout": 60.0,
                # THE CARRIER'S OWN MONEY sits on the stored row and is on no audience's allow-list.
                # It is seeded deliberately so the leak assertion below is not vacuous.
                "boost_commission": 999.0, "boost_reimbursement": 888.0,
                "custom_spiff_detail": _detail(org),
            })
    return rows


def _roles():
    rows = []
    for i, org in enumerate(TENANTS):
        rows += [
            {"id": "r%sa" % i, "org_id": org, "name": ADMIN,
             "permissions": {"scope": "all", "people_visibility": "all",
                             "modules": ["admin", "commissions"]}},
            {"id": "r%sr" % i, "org_id": org, "name": REP,
             "permissions": {"scope": "self", "people_visibility": "self",
                             "modules": ["commissions"]}},
        ]
    return rows


def _app_users():
    rows = []
    for i, org in enumerate(TENANTS):
        for who in (ADMIN, REP):
            rows.append({"id": "u%s%s" % (i, who), "org_id": org, "auth_id": "%s-%s" % (i, who),
                         "employee_id": "E%s%s" % (i, who), "role": who, "is_active": True,
                         "full_name": OWN_REP[org] if who == REP else "%s of %s" % (who, org[-2:]),
                         "email": "%s%s@example.com" % (i, who),
                         "store_code": OWN_STORE[org], "market": ""})
    return rows


def _employees():
    rows = []
    for i, org in enumerate(TENANTS):
        for who in (ADMIN, REP):
            rows.append({"id": "e%s%s" % (i, who), "org_id": org, "employee_id": "E%s%s" % (i, who),
                         "name": OWN_REP[org] if who == REP else "%s of %s" % (who, org[-2:]),
                         "home_store": OWN_STORE[org],
                         # What makes the self-scoped login the SAME PERSON as the pay row.
                         "epay_salesperson": OWN_REP[org] if who == REP else "",
                         "pay_rate": 20, "is_active": True})
    return rows


@pytest.fixture
def wired(monkeypatch, fake_supabase):
    import app.modules.core.router as core_router
    from app.modules.commcalc import router as commcalc_router

    for mod in ("app.modules.commcalc.router.get_supabase",
                "app.modules.commcalc.router.sb",
                "app.modules.storeops.router.get_supabase"):
        monkeypatch.setattr(mod, lambda: fake_supabase, raising=False)
    monkeypatch.setattr(core_router, "sb", lambda: fake_supabase, raising=False)
    monkeypatch.setattr(core_router, "get_supabase", lambda: fake_supabase, raising=False)
    holder = {"auth": "0-%s" % ADMIN}
    monkeypatch.setattr(core_router, "_uid_from_token", lambda *a, **k: holder["auth"])
    for name in ("_ACFG_CACHE", "_CFG_CACHE"):
        cache = getattr(commcalc_router, name, None)
        if isinstance(cache, dict):
            cache.clear()

    # RBAC ENFORCEMENT IS ON, which is the production shape. Without it `caller_scope` returns
    # unrestricted and every bound assertion below would pass against a report that bounds nobody.
    fake_supabase.seed("storeops.app_config", [{"id": 1, "org_id": HOUSE, "rbac_enabled": True}])
    fake_supabase.seed("storeops.roles", _roles())
    fake_supabase.seed("storeops.app_users", _app_users())
    fake_supabase.seed("storeops.employees", _employees())
    fake_supabase.seed("storeops.stores", [{"org_id": o, "store_code": OWN_STORE[o],
                                            "address": OWN_STORE[o], "market": "M-" + o[-2:],
                                            "is_active": True} for o in TENANTS])
    fake_supabase.seed("storeops.tenants", [{"org_id": o} for o in TENANTS])
    fake_supabase.seed("commcalc.rep_commissions", _comm_rows())
    fake_supabase.holder = holder
    return fake_supabase


def _as(wired, org, who):
    wired.holder["auth"] = "%d-%s" % (TENANTS.index(org), who)
    return {"authorization": "Bearer t", "x-active-org": org}


def _body(api_client, wired, org, who=ADMIN, **params):
    r = api_client.get(URL, params={"org_id": org, **params}, headers=_as(wired, org, who))
    assert r.status_code == 200, r.text
    return r.json()


# ── the route exists where it is documented ──────────────────────────────────────────────────────
def test_the_route_is_registered_at_its_documented_path(app_module):
    from app.core.path_redact import route_templates
    assert PATH in set(route_templates(app_module))


# ── the record reaches the wire ──────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("org", TENANTS)
def test_every_declared_spiff_is_a_row_with_the_record_that_answered(wired, api_client, org):
    body = _body(api_client, wired, org)
    mine = [r for r in body["rows"] if r["rep"] == OWN_REP[org]]
    assert len(mine) == 3, "one row per declared spiff, including the one nothing answered"
    assert {r["record_key"] for r in mine} == {"feed", "declaration", "none"}
    assert all(r["record"] for r in mine), "each record reaches the screen in words, not as a code"


@pytest.mark.parametrize("org", TENANTS)
def test_a_spiff_nothing_answered_is_shown_with_its_reason_not_as_a_measured_zero(wired, api_client, org):
    body = _body(api_client, wired, org)
    none_rows = [r for r in body["rows"] if r["record_key"] == "none"]
    assert none_rows, "a declaration that paid nobody must be visible"
    assert all(r["units"] == 0.0 and r["amount"] == 0.0 for r in none_rows)
    assert all("not measured" in r["why"] for r in none_rows)
    assert body["unanswered"] == len(none_rows)


@pytest.mark.parametrize("org", TENANTS)
def test_the_money_is_the_engine_s_and_is_not_recomputed_here(wired, api_client, org):
    body = _body(api_client, wired, org)
    assert body["paid"] == round(sum(r["amount"] for r in body["rows"]), 2)
    assert body["paid"] == 110.0, "two reps x (15 + 40 + 0)"


# ── who may read it ──────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("org", TENANTS)
def test_a_rep_sees_their_own_spiff_rows_and_no_coworkers(wired, api_client, org):
    body = _body(api_client, wired, org, REP)
    assert {r["rep"] for r in body["rows"]} == {OWN_REP[org]}, (
        "a self-scoped rep may read their own pay and nobody else's")


@pytest.mark.parametrize("org", TENANTS)
def test_no_caller_reaches_another_tenants_spiffs(wired, api_client, org):
    body = _body(api_client, wired, org)
    other = [o for o in TENANTS if o != org][0]
    blob = repr(body)
    assert OWN_SPIFF[other].split()[0] not in blob, "another tenant's own words must not appear"
    assert OWN_REP[other] not in blob
    assert OWN_STORE[other] not in blob


@pytest.mark.parametrize("org", TENANTS)
def test_the_carrier_s_own_money_is_on_no_row_of_this_report(wired, api_client, org):
    """§6m — carrier commission is for management's eyes only, and this report inherits that by
    being served from the one read rather than from the table."""
    blob = repr(_body(api_client, wired, org))
    assert "999" not in blob and "888" not in blob


def test_an_unauthenticated_caller_is_refused(api_client, wired, monkeypatch):
    """★ The middleware's enforcement is gated by MULTI_TENANT_ENFORCE, which is UNSET locally. ★

    Without this line the request falls through with the caller's own `?org_id=` honoured and this
    money report answers 200 to a stranger — which is the 2026-07-14 hole the middleware closed, not
    a hole in this endpoint. Asserting the refusal WITHOUT switching enforcement on would have passed
    vacuously in the other direction, so it is switched on here deliberately."""
    monkeypatch.setenv("MULTI_TENANT_ENFORCE", "1")
    r = api_client.get(URL, params={"org_id": HOUSE})
    assert r.status_code in (401, 403), r.text


# ── the two kinds of empty ───────────────────────────────────────────────────────────────────────
def test_a_period_with_no_pay_rows_says_nothing_was_declared(wired, api_client):
    r = api_client.get("/api/v1/commcalc/spiff-units/January%202020",
                       params={"org_id": HOUSE}, headers=_as(wired, HOUSE, ADMIN))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["rows"] == [] and body["notice"], "an empty report must say which kind of empty"
