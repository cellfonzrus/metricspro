"""INTEGRATION: GET /core/filter-options serves the Manager filter's options, for EVERY tenant.

OWNER DIRECTIVE 2026-12-14: every report under the Sales, MTD and Finance groups gets one more
filter — Manager, one control for DM / market manager / regional manager — and picking a manager
shows the people under them and their stores.

This is the option SOURCE, so it is also the security boundary: whatever the browser is handed is
what a pick can narrow to, and nothing a report shows can come from a key that is not here.

WHAT THIS PINS, each one otherwise a live defect:

  · ONE TENANT'S MANAGERS NEVER REACH ANOTHER'S. Three tenants with three vocabularies; no store,
    person or manager of one may appear in another's options (project rule 2026-10-30).
  · THE PICK CAN ONLY NARROW. A store-bounded caller is offered only managers whose coverage
    intersects their own bound, and each entry is cut down to that intersection — never the
    manager's whole span.
  · COVERAGE IS THE ASSIGNMENT, NOT THE PLACEMENT. An employee PLACED under a unit but never
    ASSIGNED to it is not a manager here, however senior their title reads
    ([[org-unit-id-is-not-coverage]]).
  · A TENANT THAT HAS ASSIGNED NOBODY IS TOLD SO. Empty list plus the sentence naming the setup
    step — never a silent empty dropdown.
  · THE PEOPLE UNDER A MANAGER CARRY EVERY DECLARED SPELLING, because sales and commission rows
    accrue under the FEED's spelling of a name, not the roster's.
  · A STORE NO ASSIGNMENT REACHES IS REPORTED, not hidden (live: the house org's PA stores).
"""
import pytest

OPTIONS = "/api/v1/core/filter-options"

HOUSE = "00000000-0000-0000-0000-000000000001"
ORG_B = "00000000-0000-0000-0000-0000000000b2"
ORG_C = "00000000-0000-0000-0000-0000000000b3"
TENANTS = [HOUSE, ORG_B, ORG_C]

#: Each tenant's own stores, spelled so a leak between tenants is unmistakable.
OWN_STORES = {
    HOUSE: ["B-1598", "B-2101"],
    ORG_B: ["LUX-CHI-KEDZIE", "LUX-NY-AVENUEU"],
    ORG_C: ["VZ-900"],
}
#: A store under NO org unit — nobody's span reaches it (the live PA shape).
UNREACHED = {HOUSE: "B-PA-1", ORG_B: "LUX-ORPHAN", ORG_C: "VZ-ORPHAN"}

ADMIN, DM, REP = "admin", "district_manager", "rep"
#: ASSIGNED to a unit, but the org's own span RPC resolves nothing for them. The EXPLICIT
#: assignment still answers, through that unit's own subtree — that is the assignment, not a
#: placement. §B4 pins it, because an RPC that degrades to empty must not silently un-manage
#: somebody the org has named.
SPANLESS = "spanless"
#: The assigned manager, and a PLACED-but-unassigned senior person who must NOT be offered.
MGR, PLACED = "mgr", "placed"


def _roles():
    rows = []
    for i, org in enumerate(TENANTS):
        rows += [
            {"id": f"r{i}a", "org_id": org, "name": ADMIN,
             "permissions": {"scope": "all", "modules": ["admin", "commissions"]}},
            # A store-scoped caller: bounded by the server to their own store.
            {"id": f"r{i}d", "org_id": org, "name": DM,
             "permissions": {"scope": "store", "modules": ["commissions"]}},
            {"id": f"r{i}r", "org_id": org, "name": REP, "permissions": {"scope": "self"}},
        ]
    return rows


def _app_users():
    rows = []
    for i, org in enumerate(TENANTS):
        for who, role in ((ADMIN, ADMIN), (DM, DM), (REP, REP)):
            rows.append({"id": f"u{i}{who}", "org_id": org, "auth_id": f"{i}-{who}",
                         "employee_id": f"E{i}{who}", "role": role, "is_active": True,
                         "store_code": OWN_STORES[org][0],
                         "full_name": f"{who} of {org[-2:]}", "email": f"{i}{who}@example.com"})
    return rows


def _employees():
    rows = []
    for i, org in enumerate(TENANTS):
        rows += [
            {"id": 100 + i, "org_id": org, "employee_id": f"E{i}{MGR}",
             "name": f"Manager {org[-2:]}", "role": "Market Manager", "is_active": True,
             "home_store": OWN_STORES[org][0]},
            # PLACED under the unit, never ASSIGNED to it. Senior-sounding title on purpose.
            {"id": 200 + i, "org_id": org, "employee_id": f"E{i}{PLACED}",
             "name": f"Placed {org[-2:]}", "role": "Regional Manager", "is_active": True,
             "home_store": OWN_STORES[org][0], "org_unit_id": f"unit-{i}"},
            # One rank-and-file person under the manager's first store.
            {"id": 400 + i, "org_id": org, "employee_id": f"E{i}{SPANLESS}",
             "name": f"Spanless {org[-2:]}", "role": "District Manager", "is_active": True,
             "home_store": OWN_STORES[org][0], "org_unit_id": f"unit-{i}"},
            {"id": 300 + i, "org_id": org, "employee_id": f"E{i}rep1",
             "name": f"Rep One {org[-2:]}", "role": "Sales", "is_active": True,
             "home_store": OWN_STORES[org][0]},
        ]
    return rows


def _stores():
    rows = []
    for i, org in enumerate(TENANTS):
        for code in OWN_STORES[org]:
            rows.append({"org_id": org, "store_code": code, "address": f"{code} Street",
                         "market": f"Market {org[-2:]}", "is_active": True,
                         "org_unit_id": f"unit-{i}"})
        rows.append({"org_id": org, "store_code": UNREACHED[org],
                     "address": f"{UNREACHED[org]} Street", "market": f"Market {org[-2:]}",
                     "is_active": True})
    return rows


@pytest.fixture
def wired(monkeypatch, fake_supabase):
    import app.modules.core.router as core_router

    for mod in ("app.modules.commcalc.router.get_supabase", "app.modules.commcalc.router.sb",
                "app.modules.storeops.router.get_supabase"):
        monkeypatch.setattr(mod, lambda: fake_supabase, raising=False)
    monkeypatch.setattr(core_router, "sb", lambda: fake_supabase, raising=False)
    monkeypatch.setattr(core_router, "get_supabase", lambda: fake_supabase, raising=False)
    holder = {"auth": f"0-{ADMIN}"}
    monkeypatch.setattr(core_router, "_uid_from_token", lambda *a, **k: holder["auth"])

    fake_supabase.seed("storeops.roles", _roles())
    fake_supabase.seed("storeops.app_users", _app_users())
    fake_supabase.seed("storeops.employees", _employees())
    fake_supabase.seed("storeops.stores", _stores())
    # The org TREE itself. Seeded so §B4 is a real test: without it the placement rung has no
    # subtree to answer with, and "the placement did not become coverage" would be true because
    # nothing could have answered at all.
    fake_supabase.seed("storeops.org_units",
                       [{"id": f"unit-{i}", "org_id": org, "parent_id": None,
                         "name": f"Unit {org[-2:]}", "level_rank": 2}
                        for i, org in enumerate(TENANTS)])
    fake_supabase.seed("storeops.tenants", [{"org_id": o} for o in TENANTS])
    # RBAC ENFORCEMENT ON. Without this row `caller_scope` is unrestricted for everybody, and §D's
    # bounded-caller tests would pass vacuously against an unbounded server.
    fake_supabase.seed("storeops.app_config", [{"id": 1, "rbac_enabled": True}])
    # THE ASSIGNMENT — the only thing that makes somebody a manager here.
    fake_supabase.seed("storeops.org_managers",
                       [r for i, org in enumerate(TENANTS) for r in (
                           {"id": f"m{i}", "org_id": org, "unit_id": f"unit-{i}",
                            "employee_id": f"E{i}{MGR}"},
                           {"id": f"m{i}s", "org_id": org, "unit_id": f"unit-{i}",
                            "employee_id": f"E{i}{SPANLESS}"})])
    # The declared same-person links: the feed spells one rep's name differently from the roster.
    fake_supabase.seed("commcalc.name_map",
                       [{"org_id": org, "epay_salesperson": f"REP1 {org[-2:]}",
                         "storeops_name": f"Rep One {org[-2:]}"} for org in TENANTS])

    # THE DM'S OWN BOUND IS EVIDENCE, NEVER THE PIN (§14w): `caller_scope` resolves a store-scoped
    # login from where they were actually scheduled or clocked in, so a login with a store_code and
    # no shift is bounded to NOTHING. One shift at their own store is what makes them a bounded —
    # rather than a blanked — caller, which is the case §D exists to test.
    fake_supabase.seed("storeops.shifts",
                       [{"id": f"s{i}", "org_id": org, "employee_id": f"E{i}{DM}",
                         "store_code": OWN_STORES[org][0], "shift_date": "2026-12-01",
                         "is_deleted": False}
                        for i, org in enumerate(TENANTS)])

    _span = {(i, f"E{i}{MGR}"): list(OWN_STORES[org]) for i, org in enumerate(TENANTS)}

    def _org_span(params):
        org = str((params or {}).get("p_org_id") or "")
        eid = str((params or {}).get("p_employee_id") or "")
        key = (TENANTS.index(org) if org in TENANTS else -1, eid)
        return [{"store_code": c} for c in _span.get(key, [])]

    fake_supabase.seed_rpc("org_span_for_manager", _org_span)
    fake_supabase.holder = holder
    return fake_supabase


def _as(wired, org, who):
    wired.holder["auth"] = f"{TENANTS.index(org)}-{who}"
    return {"authorization": "Bearer t", "x-active-org": org}


def _opts(api_client, wired, org, who=ADMIN):
    r = api_client.get(OPTIONS, params={"org_id": org}, headers=_as(wired, org, who))
    assert r.status_code == 200, r.text
    return r.json()


# ── §A the options are served at all ──────────────────────────────────────────────────────────────
@pytest.mark.parametrize("org", TENANTS)
def test_A1_the_endpoint_serves_a_managers_list(wired, api_client, org):
    d = _opts(api_client, wired, org)
    assert "managers" in d and isinstance(d["managers"], list)


@pytest.mark.parametrize("org", TENANTS)
def test_A2_the_assigned_manager_is_offered(wired, api_client, org):
    ids = [m["id"] for m in _opts(api_client, wired, org)["managers"]]
    assert f"E{TENANTS.index(org)}{MGR}" in ids


@pytest.mark.parametrize("org", TENANTS)
def test_A3_the_entry_states_its_own_coverage(wired, api_client, org):
    """The count is of PHYSICAL STORES. Each store here reaches the endpoint as a code AND an
    address, so a count of spellings would read double and the reader would act on it."""
    m = _opts(api_client, wired, org)["managers"][0]
    assert m["store_count"] == len(OWN_STORES[org]) and m["store_count"] > 0
    assert m["label"] and m["sublabel"] == "Market Manager"


# ── §B coverage is the ASSIGNMENT, never the placement ────────────────────────────────────────────
@pytest.mark.parametrize("org", TENANTS)
def test_B1_a_placed_but_unassigned_person_is_not_a_manager(wired, api_client, org):
    ids = [m["id"] for m in _opts(api_client, wired, org)["managers"]]
    assert f"E{TENANTS.index(org)}{PLACED}" not in ids


@pytest.mark.parametrize("org", TENANTS)
def test_B4_an_explicit_assignment_answers_even_when_the_span_rpc_does_not(wired, api_client, org):
    """The RPC degrades to empty on an unapplied migration or a read error. The ASSIGNMENT is still
    on the record, so the manager is still a manager — resolved through the subtree of the unit
    they were explicitly given. (What must never answer is a PLACEMENT, which §B1 pins.)"""
    got = {m["id"]: m for m in _opts(api_client, wired, org)["managers"]}
    eid = f"E{TENANTS.index(org)}{SPANLESS}"
    assert eid in got, list(got)
    assert got[eid]["store_count"] == len(OWN_STORES[org]), got[eid]


@pytest.mark.parametrize("org", TENANTS)
def test_B2_removing_the_assignment_removes_the_manager(wired, api_client, org):
    wired.seed("storeops.org_managers", [])
    assert _opts(api_client, wired, org)["managers"] == []


@pytest.mark.parametrize("org", TENANTS)
def test_B3_a_tenant_with_no_assignment_is_told_the_setup_step(wired, api_client, org):
    wired.seed("storeops.org_managers", [])
    d = _opts(api_client, wired, org)
    assert "administrator" in (d.get("managers_note") or "").lower()


# ── §C one tenant's managers never reach another's ────────────────────────────────────────────────
@pytest.mark.parametrize("org", TENANTS)
def test_C1_no_other_tenants_manager_is_offered(wired, api_client, org):
    ids = {m["id"] for m in _opts(api_client, wired, org)["managers"]}
    foreign = {f"E{i}{MGR}" for i in range(len(TENANTS)) if TENANTS[i] != org}
    assert not (ids & foreign)


@pytest.mark.parametrize("org", TENANTS)
def test_C2_no_other_tenants_store_rides_in_on_a_manager(wired, api_client, org):
    reached = {s.strip().upper() for m in _opts(api_client, wired, org)["managers"]
               for s in m["stores"]}
    foreign = {c.upper() for o in TENANTS if o != org for c in OWN_STORES[o]}
    assert not (reached & foreign)


@pytest.mark.parametrize("org", TENANTS)
def test_C3_nor_another_tenants_person(wired, api_client, org):
    people = {p.strip().upper() for m in _opts(api_client, wired, org)["managers"]
              for p in m["reps"]}
    foreign = {f"REP ONE {o[-2:]}".upper() for o in TENANTS if o != org}
    assert not (people & foreign)


# ── §D the pick can only NARROW ───────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("org", [o for o in TENANTS if len(OWN_STORES[o]) > 1])
def test_D1_a_bounded_caller_is_offered_only_their_own_slice_of_a_span(wired, api_client, org):
    """A store-scoped login sees the manager, but cut down to the ONE store they may read."""
    d = _opts(api_client, wired, org, who=DM)
    assert d["managers"], "the manager who covers this caller's store must still be offered"
    allowed = OWN_STORES[org][0].upper()
    for m in d["managers"]:
        # Every spelling served belongs to the ONE store this caller may read, and the count is of
        # STORES rather than spellings.
        assert m["store_count"] == 1, m
        assert all(allowed in s.upper() or s.upper() in allowed or s.upper().startswith(allowed)
                   for s in m["stores"]), m["stores"]
        assert not any(OWN_STORES[org][1].upper() in s.upper() for s in m["stores"]), m["stores"]


@pytest.mark.parametrize("org", TENANTS)
def test_D2_an_administrator_is_bounded_by_nothing_and_sees_the_whole_span(wired, api_client, org):
    m = _opts(api_client, wired, org, who=ADMIN)["managers"][0]
    assert {s.upper() for s in m["stores"]} >= {c.upper() for c in OWN_STORES[org]}


# ── §E every declared spelling of one person ──────────────────────────────────────────────────────
@pytest.mark.parametrize("org", TENANTS)
def test_E1_the_people_carry_the_feeds_spelling_too(wired, api_client, org):
    people = {p.strip().upper() for m in _opts(api_client, wired, org)["managers"]
              for p in m["reps"]}
    assert f"REP ONE {org[-2:]}".upper() in people, people
    assert f"REP1 {org[-2:]}".upper() in people, "the feed's spelling of the same person is missing"


# ── §E2 the same people, by the identifier a report may be keyed on (§CORE-87) ────────────────────
@pytest.mark.parametrize("org", TENANTS)
def test_E2_the_entry_carries_the_employee_ids_behind_those_people(wired, api_client, org):
    """A few reports print `employee_id` rather than a name (the CRM activity report does), and a
    name compared with an id matches NOTHING — the control would be offered and silent."""
    for m in _opts(api_client, wired, org)["managers"]:
        assert "rep_ids" in m, m
        assert all(isinstance(i, str) and i.strip() for i in m["rep_ids"]), m["rep_ids"]
    ids = {i for m in _opts(api_client, wired, org)["managers"] for i in m["rep_ids"]}
    assert ids, "the people are known by name, so their ids are known too"


@pytest.mark.parametrize("org", TENANTS)
def test_E3_nor_another_tenants_employee_id(wired, api_client, org):
    ids = {i for m in _opts(api_client, wired, org)["managers"] for i in m["rep_ids"]}
    foreign = {f"E{TENANTS.index(o)}rep1" for o in TENANTS if o != org}
    assert not (ids & foreign), (ids, foreign)


@pytest.mark.parametrize("org", TENANTS)
def test_E4_an_id_is_never_alias_expanded(wired, api_client, org):
    """An alias is a spelling of a NAME. An id has exactly one spelling, and a second one would be
    a key nobody can match."""
    for m in _opts(api_client, wired, org)["managers"]:
        assert len(m["rep_ids"]) == len(set(m["rep_ids"])), m["rep_ids"]


# ── §F a store no assignment reaches is reported ──────────────────────────────────────────────────
@pytest.mark.parametrize("org", TENANTS)
def test_F1_the_org_tree_gap_is_named(wired, api_client, org):
    d = _opts(api_client, wired, org)
    assert any(UNREACHED[org].upper() in s.upper() for s in d["unreached_stores"]), \
        d["unreached_stores"]


@pytest.mark.parametrize("org", TENANTS)
def test_F2_a_covered_store_is_not_reported_as_a_gap(wired, api_client, org):
    d = _opts(api_client, wired, org)
    covered = {c.upper() for c in OWN_STORES[org]}
    assert not ({s.upper() for s in d["unreached_stores"]} & covered)


# ── §G the rest of the option source is unchanged ─────────────────────────────────────────────────
@pytest.mark.parametrize("org", TENANTS)
def test_G1_stores_markets_and_reps_still_come_back(wired, api_client, org):
    d = _opts(api_client, wired, org)
    assert d["stores"] and d["markets"] and d["reps"]
