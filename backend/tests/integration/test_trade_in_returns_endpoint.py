"""Integration: TRADE-IN RETURNS through the REAL app — the three tiers, every tenant, the deadline.

Real routing, real middleware, the real endpoint bodies — over the in-memory database double, with
conftest blocking every outbound socket. There is no staging Supabase, so "integration" here means
the app, not a real database (docs/TESTING.md).

WHAT THIS COVERS THAT THE HARNESS CANNOT (`backend/harness_trade_in_return.py` proves the parse, the
deadline rule and the fold, DB-free):

  • THE THREE TIERS THE OWNER ASKED FOR, end to end, against data that really does hold the other
    stores' devices — so a bound that is only checked where the data is absent cannot pass
    vacuously, which is this house's own 2026-11-30 lesson about exactly this kind of gate.
      – a REP sees the store(s) they worked and nothing else;
      – a MANAGER at market scope sees the org-unit subtree they are ASSIGNED, and no more;
      – an ADMIN (company-wide people_visibility) sees the whole company.
  • NO CROSS-TENANT READ. Each tenant's devices carry a word that appears in no other tenant's
    fixture, so a leak is unmistakable rather than inferred.
  • THE PICK CANNOT WIDEN THE BOUND (§COMMCALC-103.4). A bounded caller typing another store into the
    query gets nothing, not that store's devices.
  • THE DEADLINE REACHES THE WIRE WITH ITS BASIS, so the surface can tell the portal's own date from
    this company's cut-off day — and a device with neither date reads "no deadline" rather than being
    handed one.
  • THE EMPLOYEE DASHBOARD READS THE SAME ANSWER as the report, through the same one reader, for the
    same store. Two surfaces disagreeing about what is outstanding is the defect the single reader
    exists to prevent, and only a test that asks both can see it.
  • A TENANT'S DECLARED CUT-OFF WEEKDAY is honoured, and a tenant that declared nothing gets the
    house policy default — never another tenant's declaration.
  • A MISSING TABLE DEGRADES, loudly. Before migration 1149 is applied the report answers 200 with
    `available: false` and a reason, because a rep's dashboard may not 500 and an empty list that
    means "we could not look" is the one lie this feature must not tell.

    python3 -m pytest tests/integration/test_trade_in_returns_endpoint.py -q
"""
import pytest

PATH = "/api/v1/commcalc/trade-in-returns"
DASH = "/api/v1/core/employee-dashboard"

HOUSE = "00000000-0000-0000-0000-000000000001"
ORG_B = "00000000-0000-0000-0000-0000000000b2"
TENANTS = [HOUSE, ORG_B]

ADMIN, MANAGER, REP = "administrator", "district_manager", "sales_rep"

#: Each tenant's own stores. A manager is assigned to the FIRST only, a rep worked the FIRST only.
OWN_STORES = {HOUSE: ["B-1115", "B-2220"], ORG_B: ["LUX-NY-NOSTRAND", "LUX-CHI-KEDZIE"]}
#: A word carried on each tenant's devices and on nobody else's.
OWN_WORD = {HOUSE: "HOUSEWORD", ORG_B: "OTHERWORD"}

#: A Monday, so "the following Friday" is unambiguous in every assertion below.
TODAY = "2026-12-07"
FRIDAY = "2026-12-11"


def _device(org, store, ref, *, due=None, traded=TODAY, received=None, status="Pending"):
    return {"id": f"{org[-2:]}{ref}", "org_id": org, "source_id": "SRC1",
            "portal_key": "trade_in_return", "report_key": "unified",
            "reference": ref, "reference_key": ref.lower(),
            "imei": f"35693803564{ref[-4:]}", "imei_key": f"35693803564{ref[-4:]}",
            "device_label": f"Handset {OWN_WORD[org]}",
            "store_code": store, "store_key": store.lower().replace("-", " "),
            "store_label": f"{store} Street",
            "employee_name": "Arora, Tanish", "employee_key": "arora tanish",
            "trade_date": traded, "due_date": due, "received_date": received,
            "status": status, "status_key": status.lower(), "tracking": None, "value": 120.0,
            "source_line": {}}


def _returns():
    """Every tenant owes devices at EVERY one of its stores, so a bound is tested where data exists."""
    rows = []
    for org, stores in OWN_STORES.items():
        for n, store in enumerate(stores):
            rows.append(_device(org, store, f"C-{org[-2:]}-{n}-DECL", due="2026-12-09"))
            rows.append(_device(org, store, f"C-{org[-2:]}-{n}-BLANK", due=None))
            rows.append(_device(org, store, f"C-{org[-2:]}-{n}-NODATE", due=None, traded=None))
            rows.append(_device(org, store, f"C-{org[-2:]}-{n}-GOTIT", due="2026-11-28",
                                received="2026-11-26", status="Received"))
    return rows


def _roles():
    rows = []
    for i, org in enumerate(TENANTS):
        rows += [
            # people_visibility 'all' is what makes a role company-wide. The owner's "regional
            # manager sees the whole company like the admins" is THIS, set by an admin on the role —
            # never a branch on the role's NAME, which RULE TWO forbids and which this house has
            # measured cannot tell a DM from an RM anyway.
            {"id": f"r{i}a", "org_id": org, "name": ADMIN,
             "permissions": {"scope": "all", "people_visibility": "all",
                             "modules": ["admin", "commissions"]}},
            {"id": f"r{i}m", "org_id": org, "name": MANAGER,
             "permissions": {"scope": "market", "people_visibility": "span",
                             "modules": ["commissions"]}},
            {"id": f"r{i}r", "org_id": org, "name": REP,
             "permissions": {"scope": "self", "people_visibility": "self"}},
        ]
    return rows


def _app_users():
    rows = []
    for i, org in enumerate(TENANTS):
        for who in (ADMIN, MANAGER, REP):
            rows.append({"id": f"u{i}{who}", "org_id": org, "auth_id": f"{i}-{who}",
                         "employee_id": f"E{i}{who}", "role": who, "is_active": True,
                         "full_name": f"{who} of {org[-2:]}", "email": f"{i}{who}@example.com",
                         # The rep's own store is deliberately NOT granted here: `caller_scope`
                         # resolves a self-scoped login from EVIDENCE (where they were scheduled or
                         # clocked in), which is the 2026-10-05 directive. The shift below is that
                         # evidence.
                         "store_code": "", "market": ""})
    return rows


def _employees():
    rows = []
    for i, org in enumerate(TENANTS):
        for who in (ADMIN, MANAGER, REP):
            rows.append({"id": f"e{i}{who}", "org_id": org, "employee_id": f"E{i}{who}",
                         "name": f"{who} of {org[-2:]}", "home_store": OWN_STORES[org][0],
                         "epay_salesperson": "", "pay_rate": 20, "is_active": True})
    return rows


def _shifts():
    """The rep's EVIDENCE: a shift at their own store, and nowhere else."""
    # `is_deleted: False` is not decoration: `core.scope.WORKED_AT_SOURCES` filters the roster on it,
    # so a shift without the column is no evidence at all and the rep resolves NO store — which looks
    # like a bound working and is really a fixture that proved nothing.
    return [{"id": f"s{i}", "org_id": org, "employee_id": f"E{i}{REP}",
             "store_code": OWN_STORES[org][0], "shift_date": TODAY, "is_deleted": False,
             "start_time": "10:00", "end_time": "18:00"}
            for i, org in enumerate(TENANTS)]


def _stores():
    return [{"org_id": org, "store_code": code, "address": f"{code} Street",
             "market": "Market %s" % code, "is_active": True}
            for org, codes in OWN_STORES.items() for code in codes]


@pytest.fixture
def wired(monkeypatch, fake_supabase):
    """Two tenants, each with two stores, devices at both, and three logins each."""
    import app.modules.core.router as core_router
    from app.modules.commcalc import router as commcalc_router

    # `storeops.router.sb()` is `get_supabase().schema("storeops")` — so the GETTER is what gets
    # pointed at the double, never `sb` itself. Replacing `sb` hands storeops a client bound to the
    # PUBLIC schema, every `app_users` read comes back empty, and the symptom is a 403 that looks
    # like a gate working rather than a fixture mis-wired. Found the slow way; written down here.
    for mod in ("app.modules.commcalc.router.get_supabase",
                "app.modules.commcalc.router.sb",
                "app.modules.storeops.router.get_supabase"):
        monkeypatch.setattr(mod, lambda: fake_supabase, raising=False)
    monkeypatch.setattr(core_router, "sb", lambda: fake_supabase, raising=False)
    monkeypatch.setattr(core_router, "get_supabase", lambda: fake_supabase, raising=False)
    holder = {"auth": f"0-{ADMIN}"}
    monkeypatch.setattr(core_router, "_uid_from_token", lambda *a, **k: holder["auth"])
    # TODAY IS THE TENANT'S, and the one home for it is pinned here so these assertions are about
    # the deadline rule rather than about the day the suite happens to run (§COMMCALC-53).
    from datetime import date as _date
    monkeypatch.setattr("app.modules.notify.report_filters.business_today",
                        lambda tz="": _date.fromisoformat(TODAY))
    for name in ("_ACFG_CACHE", "_CFG_CACHE"):
        cache = getattr(commcalc_router, name, None)
        if isinstance(cache, dict):
            cache.clear()

    # RBAC ENFORCEMENT IS ON, which is the PRODUCTION shape (`storeops.app_config.rbac_enabled` is
    # true on the live database). Without this row `caller_scope` returns None — unrestricted — and
    # every bound assertion below would pass against a report that bounds nobody. A test of a gate
    # has to run with the gate switched on.
    fake_supabase.seed("storeops.app_config", [{"id": 1, "org_id": HOUSE, "rbac_enabled": True}])
    fake_supabase.seed("storeops.roles", _roles())
    fake_supabase.seed("storeops.app_users", _app_users())
    fake_supabase.seed("storeops.employees", _employees())
    fake_supabase.seed("storeops.stores", _stores())
    fake_supabase.seed("storeops.shifts", _shifts())
    fake_supabase.seed("storeops.tenants", [{"org_id": o} for o in TENANTS])
    fake_supabase.seed("commcalc.trade_in_return", _returns())
    # THE ORG TREE, as the platform's one span RPC. A manager is assigned to their tenant's FIRST
    # store and to nothing else; every other login is assigned nothing — so a manager's reach is a
    # real assignment and a rep's is real evidence, which is the pair the owner's three tiers rest on.
    def _span(params):
        eid = str((params or {}).get("p_employee_id") or "")
        org = str((params or {}).get("p_org_id") or "")
        if MANAGER in eid and org in OWN_STORES:
            return [{"store_code": OWN_STORES[org][0]}]
        return []
    for name in ("org_span_for_manager", "storeops.org_span_for_manager"):
        fake_supabase.seed_rpc(name, _span)
    fake_supabase.holder = holder
    return fake_supabase


def _as(wired, org, who):
    wired.holder["auth"] = f"{TENANTS.index(org)}-{who}"
    return {"authorization": "Bearer t", "x-active-org": org}


def _get(api_client, wired, org, who=ADMIN, **params):
    return api_client.get(PATH, params={"org_id": org, **params}, headers=_as(wired, org, who))


def _rows(api_client, wired, org, who=ADMIN, **params):
    r = _get(api_client, wired, org, who, **params)
    assert r.status_code == 200, r.text
    return r.json()


def _stores_in(body):
    return {str(r.get("store_code") or "").upper() for r in body["rows"]}


# ── the route exists where it is documented ──────────────────────────────────────────────────────
def test_the_route_is_registered_at_its_documented_path(app_module):
    from app.core.path_redact import route_templates
    assert PATH in set(route_templates(app_module))


# ── the three tiers the owner asked for ─────────────────────────────────────────────────────────
@pytest.mark.parametrize("org", TENANTS)
def test_an_admin_sees_the_whole_company(wired, api_client, org):
    body = _rows(api_client, wired, org, ADMIN)
    assert _stores_in(body) == {s.upper() for s in OWN_STORES[org]}, (
        "a company-wide role must reach every store that owes a device")
    assert body["bounded"] is False, "and the answer must say it was not bounded"


@pytest.mark.parametrize("org", TENANTS)
def test_a_rep_sees_only_the_store_they_worked(wired, api_client, org):
    body = _rows(api_client, wired, org, REP)
    assert _stores_in(body) == {OWN_STORES[org][0].upper()}, (
        "a self-scoped login is bounded to the store its EVIDENCE names — the second store's "
        "devices really are in the table, so this cannot pass vacuously")
    assert body["bounded"] is True


@pytest.mark.parametrize("org", TENANTS)
def test_a_manager_sees_the_stores_assigned_to_them(wired, api_client, org):
    """A manager at market scope reaches the ORG-UNIT SUBTREE they are assigned, and no further.

    The assignment is read through the platform's one span (`org_span_for_manager` over explicit
    `storeops.org_managers` rows), which the fixture seeds as the real RPC rather than stubbing the
    helper that reads it — never `employees.org_unit_id`, which says where a person is PLACED rather
    than what they are responsible for.
    """
    assigned = OWN_STORES[org][0]
    body = _rows(api_client, wired, org, MANAGER)
    assert _stores_in(body) == {assigned.upper()}
    assert body["bounded"] is True


# ── no tenant's devices reach another tenant ────────────────────────────────────────────────────
@pytest.mark.parametrize("org", TENANTS)
def test_no_other_tenants_devices_are_served(wired, api_client, org):
    body = _rows(api_client, wired, org, ADMIN)
    blob = " ".join(str(r.get("device_label") or "") for r in body["rows"])
    assert OWN_WORD[org] in blob, "this tenant's own devices are served"
    for other, word in OWN_WORD.items():
        if other != org:
            assert word not in blob, f"{other}'s devices leaked into {org}'s report"


# ── the pick narrows the bound and can never widen it (§COMMCALC-103.4) ─────────────────────────
def test_a_bounded_caller_cannot_type_another_store_into_the_url(wired, api_client):
    other = OWN_STORES[HOUSE][1]
    body = _rows(api_client, wired, HOUSE, REP, store=other)
    assert body["rows"] == [], (
        "the bound is the server's and the pick is the caller's: picking a store outside the bound "
        "must serve nothing, never that store's devices")


def test_the_pick_narrows_an_unbounded_caller(wired, api_client):
    one = OWN_STORES[HOUSE][1]
    body = _rows(api_client, wired, HOUSE, ADMIN, store=one)
    assert _stores_in(body) == {one.upper()}


# ── the deadline, on the wire, with its basis ───────────────────────────────────────────────────
@pytest.mark.parametrize("org", TENANTS)
def test_the_deadline_and_its_basis_reach_the_wire(wired, api_client, org):
    body = _rows(api_client, wired, org, ADMIN)
    by = {r["reference"]: r for r in body["rows"]}
    decl = by[f"C-{org[-2:]}-0-DECL"]
    blank = by[f"C-{org[-2:]}-0-BLANK"]
    nodate = by[f"C-{org[-2:]}-0-NODATE"]
    assert decl["due_effective"] == "2026-12-09" and decl["due_basis"] == "declared"
    assert decl["due_declared"] is True
    assert blank["due_effective"] == FRIDAY and blank["due_basis"] == "following", (
        "no due date, traded on a Monday -> the following Friday (the owner's own sentence)")
    assert blank["due_declared"] is False, (
        "and the surface must be able to say the portal never gave this date")
    assert nodate["due_effective"] is None and nodate["due_basis"] == "undated"
    assert nodate["due_state"] == "no_deadline", "never 'scheduled', which reads as handled"
    assert body["undated"] >= 1, "the undated devices are COUNTED, so nobody has to notice them"


@pytest.mark.parametrize("org", TENANTS)
def test_a_received_device_is_off_the_list_and_counted(wired, api_client, org):
    body = _rows(api_client, wired, org, ADMIN)
    assert f"C-{org[-2:]}-0-GOTIT" not in {r["reference"] for r in body["rows"]}
    assert body["received"] >= 1, "the list shrinking must be visible, not silent"
    whole = _rows(api_client, wired, org, ADMIN, include_done=True)
    assert f"C-{org[-2:]}-0-GOTIT" in {r["reference"] for r in whole["rows"]}


def test_the_list_is_ordered_soonest_first_with_no_deadline_last(wired, api_client):
    body = _rows(api_client, wired, HOUSE, ADMIN)
    dues = [r["due_effective"] for r in body["rows"]]
    dated = [d for d in dues if d]
    assert dated == sorted(dated), "a send-back list read top-down is the job"
    assert all(d is None for d in dues[len(dated):]), (
        "a device with no deadline sorts LAST: it needs a human, not shipping today")


# ── the tenant's own cut-off weekday, and the house POLICY default ──────────────────────────────
def test_a_tenant_may_declare_its_own_cut_off_weekday(wired, api_client):
    wired.seed("commcalc.accessory_config",
               [{"org_id": HOUSE, "trade_in_return_due_weekday": 0}])
    body = _rows(api_client, wired, HOUSE, ADMIN)
    by = {r["reference"]: r for r in body["rows"]}
    assert by["C-01-0-BLANK"]["due_effective"] == "2026-12-14", (
        "a tenant that ships on Mondays gets the following Monday — config, not code")


def test_a_tenant_that_declared_nothing_gets_the_house_policy(wired, api_client):
    """ORG_B declares no config row at all, and must still get a deadline.

    This is the permitted kind of house default: a POLICY (when we ship), never a VOCABULARY. The
    2026-10-30 ban is on defaulting one tenant's own WORDS behind another's read, and nothing here
    does that — ORG_B's column wording comes from ORG_B's source row or from nothing.
    """
    body = _rows(api_client, wired, ORG_B, ADMIN)
    by = {r["reference"]: r for r in body["rows"]}
    assert by["C-b2-0-BLANK"]["due_effective"] == FRIDAY


def test_one_tenants_declared_weekday_never_reaches_another(wired, api_client):
    wired.seed("commcalc.accessory_config",
               [{"org_id": HOUSE, "trade_in_return_due_weekday": 0}])
    other = _rows(api_client, wired, ORG_B, ADMIN)
    by = {r["reference"]: r for r in other["rows"]}
    assert by["C-b2-0-BLANK"]["due_effective"] == FRIDAY, (
        "the house org's declaration must not answer for another tenant")


# ── the employee dashboard reads the SAME answer, through the same one reader ───────────────────
@pytest.mark.parametrize("org", TENANTS)
def test_the_dashboard_widget_agrees_with_the_report_for_that_store(wired, api_client, org):
    """Two surfaces answering "what must this store send back" must agree BY CONSTRUCTION.

    They do because there is one reader. This test is what notices if a second query appears: it
    compares the rep's own widget against the report filtered to that same store.
    """
    r = api_client.get(DASH, params={"employee_id": f"E{TENANTS.index(org)}{REP}", "org_id": org},
                       headers=_as(wired, org, REP))
    assert r.status_code == 200, r.text
    widget = r.json().get("trade_in_returns") or {}
    assert widget.get("available") is not False
    assert widget.get("bounded") is True, (
        "a rep's widget is bounded to their own store — an unbounded widget would show them every "
        "store's devices, and `None` is what unbounded looks like in that reader's contract")
    report = _rows(api_client, wired, org, REP)
    assert ({x["reference"] for x in widget.get("rows") or []}
            == {x["reference"] for x in report["rows"]})
    assert "trade_in_returns" in (r.json().get("widgets") or {}), (
        "and it is a widget an admin can switch off per role, like every other one")


def test_the_widget_is_bounded_when_there_is_no_evidence_of_where_they_worked(wired, api_client):
    """An employee whose stores cannot be resolved gets an EMPTY bound, never an unbounded read.

    This is the falsy-empty-set trap in the place it would cost most: `None` means unrestricted in
    the reader's contract, so handing it a falsy value for "we do not know" would show one rep every
    store's devices. The bound is EVIDENCE (`core.scope.worked_store_codes`), so the way to have none
    is to have been nowhere — which is a real state: live, 7 of the 71 self-visibility logins have
    neither a shift nor a punch anywhere.
    """
    wired.seed("storeops.shifts", [])
    r = api_client.get(DASH, params={"employee_id": f"E0{REP}", "org_id": HOUSE},
                       headers=_as(wired, HOUSE, REP))
    assert r.status_code == 200, r.text
    widget = r.json().get("trade_in_returns") or {}
    assert widget.get("bounded") is True and (widget.get("rows") or []) == []


def test_a_home_store_pin_is_not_what_the_widget_is_bounded_by(wired, api_client):
    """The CONTROL on the security pass's M1, and on owner directive §14x.

    The first cut of the dashboard block read `employees.home_store`, which is a SECOND answer to
    "which stores may this login see" and fails WIDE for anyone still pinned to a store they have
    left. Blanking the pin must change nothing, because the pin is not the basis; put the pin back as
    the basis and this test goes red while the rep's list empties.
    """
    wired.seed("storeops.employees", [dict(e, home_store="") for e in _employees()])
    r = api_client.get(DASH, params={"employee_id": f"E0{REP}", "org_id": HOUSE},
                       headers=_as(wired, HOUSE, REP))
    assert r.status_code == 200, r.text
    widget = r.json().get("trade_in_returns") or {}
    assert widget.get("bounded") is True
    assert (widget.get("rows") or []) != [], (
        "the rep worked a store and that store owes devices; a blanked pin must not take them away")


def test_the_reps_own_card_carries_only_what_the_card_draws(wired, api_client):
    """A widget a tenant switches off still ships its rows, so the rep's copy is narrowed.

    The reader returns the colleague who took each device in and the credit it was worth. The card
    renders neither. So those fields are not in the rep's payload at all — the report screen, which
    managers open, keeps the whole row.
    """
    r = api_client.get(DASH, params={"employee_id": f"E0{REP}", "org_id": HOUSE},
                       headers=_as(wired, HOUSE, REP))
    assert r.status_code == 200, r.text
    rows = (r.json().get("trade_in_returns") or {}).get("rows") or []
    assert rows, "the fixture must give the rep something, or this test proves nothing"
    for r_ in rows:
        assert "employee_name" not in r_ and "value" not in r_, (
            "a confined rep's dashboard payload carries no colleague's name and no trade-in value")
        assert r_.get("due_effective") is not None or r_.get("due_basis") == "undated", (
            "and it still carries the deadline and where the deadline came from, which is the "
            "whole point of the card")
    report = _rows(api_client, wired, HOUSE, ADMIN)
    assert any("value" in x for x in report["rows"]), (
        "the manager's report is NOT narrowed — the narrowing is the rep payload's, not the reader's")


# ── before the migration lands, it degrades loudly ──────────────────────────────────────────────
def test_a_missing_table_is_reported_and_never_an_empty_measurement(wired, api_client, monkeypatch):
    from app.modules.commcalc import trade_in_return_board as board

    def _boom(*a, **k):
        raise RuntimeError('relation "commcalc.trade_in_return" does not exist')

    monkeypatch.setattr(board, "read_rows", _boom)
    body = _rows(api_client, wired, HOUSE, ADMIN)
    assert body["available"] is False
    assert body["rows"] == []
    assert body.get("unavailable_reason"), (
        "an empty list that means 'we could not look' must say so — that is the one lie this "
        "feature cannot afford to tell a rep")
    assert any("not a measurement" in n for n in body["notes"])


# ── the cross-tenant persona (added by this PR's security pass) ──────────────────────────────────
#
# `org_id` is a plain query parameter whenever MULTI_TENANT_ENFORCE is off, and `caller_scope`
# answers None for a token it finds no `app_users` row for — so an admin of one tenant asking for
# another tenant's org_id fell down the unprovisioned path and was served that tenant's ENTIRE list
# with `bounded: false`. These two tests are the house rule's "ship the cross-tenant tests WITH it",
# and they are the control on the membership gate in `_trade_in_return_keyset`: delete that gate and
# both of them go red with another company's stores in the body.
@pytest.mark.parametrize("org,other", [(HOUSE, ORG_B), (ORG_B, HOUSE)])
def test_an_admin_of_one_tenant_asking_for_anothers_org_id_gets_nothing(wired, api_client, org, other):
    """Signed in as `other`'s administrator, asking for `org`."""
    r = api_client.get(PATH, params={"org_id": org}, headers=_as(wired, other, ADMIN))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["rows"] == [], (
        "a caller this company has no record of is not its administrator — being unknown here must "
        "deny, and the unprovisioned path answering 'unrestricted' is how it served everything")
    assert body["bounded"] is True, (
        "and the answer must SAY it was bounded: `bounded: false` on this request is the leak "
        "announcing itself")
    assert OWN_WORD[org] not in r.text, (
        "not one device of the asked tenant may appear anywhere in the body, the diagnostics and "
        "the notes included")


@pytest.mark.parametrize("org,other", [(HOUSE, ORG_B), (ORG_B, HOUSE)])
def test_a_manager_of_one_tenant_cannot_pick_anothers_store(wired, api_client, org, other):
    """The pick may narrow a bound; it may never reach across one."""
    r = api_client.get(PATH, params={"org_id": org, "store": OWN_STORES[org][0]},
                       headers=_as(wired, other, MANAGER))
    assert r.status_code == 200, r.text
    assert r.json()["rows"] == [] and OWN_WORD[org] not in r.text
