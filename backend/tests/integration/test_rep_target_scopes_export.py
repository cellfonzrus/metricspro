"""EVERY REP WORKING A SCOPE, BESIDE THE SCOPE'S OWN BASELINE — through the REAL endpoint.

OWNER, 2026-12-03: *"under daily targets, when the targets are exported for the store level there
should be an option to export the target for all reps working in the market or company or the store
to dsiaplay with the store or the company targets whichever is the baseline"*.

`harness_rep_target_breakdown.py` proves the arithmetic DB-free. This file asserts the three things
only the wired endpoint can answer:

  1. The rep goals come back on `GET /targets/{period}/summary` at all three scopes, and at each one
     the rep column ADDS UP to the baseline printed beside it.
  2. **A rep sees only their own goal.** The breakdown is derived from the rows that survived the
     audience gate, so the leak `test_my_targets_is_the_viewers_own.py` closed cannot reopen through
     this new field — and a colleague's goal is not merely hidden from a dropdown, it is absent from
     the payload.
  3. **Both tenants, each measured against its OWN declarations** (CLAUDE.md 2026-10-30), including
     that one tenant's vocabulary never reaches the other's breakdown.

TWO MARKETS per tenant, because a market roll-up that is really the company roll-up would pass a
single-market fixture.
"""
import pytest

from app.modules.commcalc import targets_engine

ORG_A = "11111111-1111-1111-1111-111111111111"
ORG_B = "22222222-2222-2222-2222-222222222222"
PERIOD = "November 2026"

UID = {"repA": "uid-rep-a", "mgrA": "uid-mgr-a", "admA": "uid-adm-a",
       "repB": "uid-rep-b", "admB": "uid-adm-b"}
HDR = {k: f"Bearer {v}" for k, v in UID.items()}
_BY_TOKEN = {v: UID[k] for k, v in HDR.items()}

ME = "Diana Antunez"
OTHER = "Marco Reyes"
ABSENT = "Never Scheduled"       # sold, but nobody published their shifts

# Each tenant: two stores, two markets. The FIRST store of each carries the three people.
STORES = {ORG_A: [("S1", "North"), ("S2", "South")], ORG_B: [("T1", "East"), ("T2", "West")]}
GOAL = {"activations": 100, "upgrades": 50, "accessories": 5000}


@pytest.fixture
def wired(monkeypatch, fake_supabase):
    from app.modules.commcalc import router as cr

    monkeypatch.setattr("app.modules.storeops.router.sb",
                        lambda: fake_supabase.schema("storeops"), raising=False)
    monkeypatch.setattr("app.modules.commcalc.router.sb", lambda: fake_supabase, raising=False)
    for mod in ("app.modules.storeops.router", "app.modules.commcalc.router"):
        monkeypatch.setattr(f"{mod}.get_supabase", lambda: fake_supabase, raising=False)
    monkeypatch.setattr("app.modules.core.router._uid_from_token",
                        lambda a: _BY_TOKEN.get((a or "").strip()))
    monkeypatch.setattr(
        "app.core.tenant_middleware.caller_app_user_http",
        lambda uid, cols="*": next(
            (u for u in (fake_supabase.schema("storeops").table("app_users").select("*")
                         .execute().data or []) if u.get("auth_id") == uid), None))

    # KEYED BY ORG — the real reads are org-scoped and a stub that ignored `org_id` would hand one
    # tenant's people to the other and make every cross-tenant assertion here meaningless.
    shifts, actuals = {ORG_A: [], ORG_B: []}, {ORG_A: [], ORG_B: []}
    for org in (ORG_A, ORG_B):
        store = STORES[org][0][0]
        # ME on 80 hours, OTHER on 20: a 30-hour rep cannot carry a 100-hour rep's goal, and 80/20
        # is the ratio the breakdown must reproduce. ABSENT has no shift row at all.
        for name, hrs in ((ME, 80.0), (OTHER, 20.0)):
            shifts[org].append({"store_code": store, "employee_name": name,
                                "shift_date": "2026-11-03", "hours": hrs,
                                "scheduled_hours": hrs})
        for name in (ME, OTHER, ABSENT):
            actuals[org].append({"store_code": store, "rep_name": name, "sale_date": "2026-11-03",
                                 "activations": 1, "upgrades": 0, "accessories_amount": 10.0})
        # The second store of each tenant has one rep, so the market roll-ups differ.
        s2 = STORES[org][1][0]
        shifts[org].append({"store_code": s2, "employee_name": OTHER, "shift_date": "2026-11-04",
                            "hours": 10.0, "scheduled_hours": 10.0})
        actuals[org].append({"store_code": s2, "rep_name": OTHER, "sale_date": "2026-11-04",
                             "activations": 1, "upgrades": 0, "accessories_amount": 5.0})
    monkeypatch.setattr(cr, "_fetch_shifts",
                        lambda client, start, end, org_id, *a, **k: list(shifts.get(org_id, [])),
                        raising=False)
    monkeypatch.setattr(cr, "_fetch_actuals",
                        lambda client, org_id, *a, **k: list(actuals.get(org_id, [])),
                        raising=False)

    fake_supabase.seed_rpc("storeops.org_span_for_manager", lambda params: [])
    fake_supabase.seed("storeops.app_config", [{"id": 1, "rbac_enabled": True}])
    app_users, employees, roles, stores, targets = [], [], [], [], []
    for org, sfx in ((ORG_A, "A"), (ORG_B, "B")):
        home = STORES[org][0][0]
        app_users += [
            {"id": f"au-rep-{sfx}", "org_id": org, "auth_id": UID[f"rep{sfx}"],
             "role": "sales_rep", "employee_id": f"E100{sfx}", "is_active": True},
            {"id": f"au-adm-{sfx}", "org_id": org, "auth_id": UID[f"adm{sfx}"],
             "role": "admin", "employee_id": None, "is_active": True},
        ]
        employees += [
            {"id": f"1{sfx}", "org_id": org, "employee_id": f"E100{sfx}", "name": ME,
             "home_store": home, "is_active": True},
            {"id": f"2{sfx}", "org_id": org, "employee_id": f"E101{sfx}", "name": OTHER,
             "home_store": home, "is_active": True},
        ]
        roles += [
            # Tenant A declares the individual contributor through `scope`, tenant B through
            # `people_visibility`. Both shapes exist live, so both are tested.
            {"id": f"r1{sfx}", "org_id": org, "name": "sales_rep",
             "permissions": ({"scope": "self"} if sfx == "A"
                             else {"scope": "store", "people_visibility": "self"})},
            {"id": f"r3{sfx}", "org_id": org, "name": "admin",
             "permissions": {"scope": "all", "people_visibility": "all"}},
        ]
        for code, market in STORES[org]:
            stores.append({"id": f"st-{code}", "org_id": org, "store_code": code,
                           "address": f"{code} Street", "market": market, "is_active": True})
            targets.append({"id": f"tg-{code}", "org_id": org, "period": PERIOD,
                            "store_code": code,
                            # DEREFERENCED from the engine: a goal seeded under the short spelling
                            # sums to zero and the store drops out of the payload, so every
                            # assertion below would pass over nothing.
                            **{targets_engine.BUILTIN_TARGET_COLUMN[c]: v
                               for c, v in GOAL.items()}})
    app_users.append({"id": "au-mgr-a", "org_id": ORG_A, "auth_id": UID["mgrA"],
                      "role": "store_manager", "employee_id": "E200A",
                      "store_code": "S1", "is_active": True})
    employees.append({"id": "3A", "org_id": ORG_A, "employee_id": "E200A", "name": "The Manager",
                      "home_store": "S1", "is_active": True})
    roles.append({"id": "r2A", "org_id": ORG_A, "name": "store_manager",
                  "permissions": {"scope": "store", "people_visibility": "span"}})
    fake_supabase.seed("storeops.app_users", app_users)
    fake_supabase.seed("storeops.employees", employees)
    fake_supabase.seed("storeops.roles", roles)
    fake_supabase.seed("storeops.stores", stores)
    # THE SEEDED SHIFT ROWS ARE LOAD-BEARING SINCE §COMMCALC-121: which stores a rep's own surface
    # covers is resolved from where they were SCHEDULED or CLOCKED IN, not from the login pin or the
    # roster `home_store`. The hours above are stubbed into `_fetch_shifts` because the SHARE is what
    # those assertions are about; these rows are the same facts where the scope home reads them.
    # ABSENT still has none anywhere — that is what makes them absent.
    fake_supabase.seed("storeops.shifts", [
        {"id": f"sh-{sfx}-{code}", "org_id": org, "employee_id": eid, "employee_name": nm,
         "store_code": code, "shift_date": "2026-11-03", "scheduled_hours": 8.0,
         "is_deleted": False}
        for org, sfx in ((ORG_A, "A"), (ORG_B, "B"))
        for eid, nm, code in ((f"E100{sfx}", ME, STORES[org][0][0]),
                              (f"E101{sfx}", OTHER, STORES[org][0][0]),
                              (f"E101{sfx}", OTHER, STORES[org][1][0]))]
        + [{"id": "sh-mgr-a", "org_id": ORG_A, "employee_id": "E200A",
            "employee_name": "The Manager", "store_code": "S1", "shift_date": "2026-11-03",
            "scheduled_hours": 8.0, "is_deleted": False}])
    fake_supabase.seed("storeops.timelog", [
        {"id": f"tl-{sfx}", "org_id": org, "employee_id": f"E100{sfx}", "employee_name": ME,
         "store_code": STORES[org][0][0], "work_date": "2026-11-03",
         "clock_in": "2026-11-03T15:00:00+00:00", "clock_out": "2026-11-03T23:00:00+00:00"}
        for org, sfx in ((ORG_A, "A"), (ORG_B, "B"))])
    fake_supabase.seed("commcalc.targets", targets)
    return fake_supabase


def _summary(client, who, org, **qs):
    q = "".join(f"&{k}={v}" for k, v in qs.items())
    r = client.get(f"/api/v1/commcalc/targets/{PERIOD}/summary?org_id={org}&today=2026-11-10{q}",
                   headers={"Authorization": HDR[who]})
    assert r.status_code == 200, r.text
    return r.json()


def _reps(block):
    return {r["rep"]: r for r in (block or {}).get("reps") or []}


# ── 1. THE SCOPES EXIST, AND THEY FOOT ───────────────────────────────────────────────────────────
@pytest.mark.parametrize("who,org", [("admA", ORG_A), ("admB", ORG_B)])
def test_the_export_scopes_come_back_for_every_tenant(api_client, wired, who, org):
    scopes = _summary(api_client, who, org)["rep_target_scopes"]
    assert scopes["company"]["scope"] == "company"
    assert {m["group"] for m in scopes["markets"]} == {m for _, m in STORES[org]}, scopes["markets"]
    assert len(scopes["stores"]) == 2 and all(s["scope"] == "store" for s in scopes["stores"])


@pytest.mark.parametrize("who,org", [("admA", ORG_A), ("admB", ORG_B)])
def test_a_rep_on_eighty_hours_carries_four_times_the_goal_of_one_on_twenty(
        api_client, wired, who, org):
    """THE USP, measured through the endpoint: the goal follows the SCHEDULED hours."""
    d = _summary(api_client, who, org)
    first = [s for s in d["stores"] if s["store_code"] == STORES[org][0][0]][0]
    reps = _reps(first["rep_targets"])
    assert reps[ME]["targets"]["accessories"] == 4000.00, reps[ME]["targets"]
    assert reps[OTHER]["targets"]["accessories"] == 1000.00, reps[OTHER]["targets"]


@pytest.mark.parametrize("who,org", [("admA", ORG_A), ("admB", ORG_B)])
def test_the_rep_column_adds_up_to_the_baseline_at_every_scope(api_client, wired, who, org):
    """What a reader checks first, so it is asserted at every scope rather than only in the module."""
    d = _summary(api_client, who, org)
    scopes = d["rep_target_scopes"]
    for block in [scopes["company"]] + scopes["markets"] + scopes["stores"]:
        for cat, base in block["baseline"].items():
            assert block["rep_total"][cat] == base, (block["scope"], block["group"], cat,
                                                     block["rep_total"], block["baseline"])
        assert block["foots"] is True, (block["scope"], block["group"])


@pytest.mark.parametrize("who,org", [("admA", ORG_A), ("admB", ORG_B)])
def test_the_company_baseline_is_the_sum_of_its_markets(api_client, wired, who, org):
    scopes = _summary(api_client, who, org)["rep_target_scopes"]
    assert scopes["company"]["baseline"]["accessories"] == GOAL["accessories"] * 2
    assert (sum(m["baseline"]["accessories"] for m in scopes["markets"])
            == scopes["company"]["baseline"]["accessories"])


@pytest.mark.parametrize("who,org", [("admA", ORG_A), ("admB", ORG_B)])
def test_a_rep_the_schedule_forgot_is_named_and_carries_no_goal(api_client, wired, who, org):
    """§COMMCALC-89.3 carried through: a goal of $0 reads as "you have nothing to hit"."""
    d = _summary(api_client, who, org)
    first = [s for s in d["stores"] if s["store_code"] == STORES[org][0][0]][0]
    absent = _reps(first["rep_targets"])[ABSENT]
    assert absent["targets"]["accessories"] is None, absent
    assert absent["share"] is None and "shift" in absent["reason"]
    named = [u["person"] for u in d["rep_target_scopes"]["company"]["unmeasured"]]
    assert named == [ABSENT], named


# ── 2. WHOSE GOALS COME OUT OF THE DOOR ──────────────────────────────────────────────────────────
@pytest.mark.parametrize("who,org", [("repA", ORG_A), ("repB", ORG_B)])
def test_a_rep_reads_their_own_goal_and_no_colleagues(api_client, wired, who, org):
    """THE SECURITY PASS. The breakdown is derived AFTER the audience gate, so a colleague's goal is
    absent from the payload rather than merely hidden on the page."""
    d = _summary(api_client, who, org)
    for store in d["stores"]:
        reps = _reps(store["rep_targets"])
        assert OTHER not in reps, f"a colleague's goal reached a rep: {list(reps)}"
        assert ABSENT not in reps, f"a colleague's unmeasured row reached a rep: {list(reps)}"
        assert set(reps) <= {ME}, list(reps)
    assert [u["person"] for u in d["rep_target_scopes"]["company"]["unmeasured"]] == []


@pytest.mark.parametrize("who,org", [("repA", ORG_A), ("repB", ORG_B)])
def test_a_reps_own_goal_is_still_their_real_share(api_client, wired, who, org):
    """NO LOCKOUT. Narrowing the rows must not change the share: ME is 80 of the store's 100 hours
    whoever is asking, so a rep's own export matches the manager's for that rep."""
    mine = _summary(api_client, who, org)
    store = [s for s in mine["stores"] if s["store_code"] == STORES[org][0][0]][0]
    assert _reps(store["rep_targets"])[ME]["targets"]["accessories"] == 4000.00


def test_the_manager_of_that_store_still_sees_the_team(api_client, wired):
    d = _summary(api_client, "mgrA", ORG_A)
    store = [s for s in d["stores"] if s["store_code"] == "S1"][0]
    reps = _reps(store["rep_targets"])
    assert {ME, OTHER} <= set(reps), list(reps)


# ── 3. CROSS-TENANT ──────────────────────────────────────────────────────────────────────────────
def test_one_tenants_stores_and_reps_never_reach_the_others_breakdown(api_client, wired):
    a = _summary(api_client, "admA", ORG_A)["rep_target_scopes"]
    b = _summary(api_client, "admB", ORG_B)["rep_target_scopes"]
    assert {m["group"] for m in a["markets"]} == {"North", "South"}
    assert {m["group"] for m in b["markets"]} == {"East", "West"}
    assert set(a["company"]["stores"]) & set(b["company"]["stores"]) == set()
    # A tenant's company figure covers only its own two stores, never all four.
    for scopes in (a, b):
        assert scopes["company"]["store_count"] == 2, scopes["company"]["stores"]


def test_the_units_are_the_tenants_own_declared_vocabulary(api_client, wired):
    """The export labels every column from this payload, so the vocabulary must travel with it and
    must be the ORG's. Nothing declared would mean nothing identified, never house words."""
    for who, org in (("admA", ORG_A), ("admB", ORG_B)):
        units = _summary(api_client, who, org)["rep_target_scopes"]["units"]
        assert units["accessories"] == "dollars" and units["activations"] == "count", units
