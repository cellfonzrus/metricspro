"""A REP'S PLAN IS ABOUT THE STORE THEY ARE STANDING IN, NOT THE ONE ON THEIR LOGIN.

OWNER, 2026-12-11: *"Natasha has clocked in to 1115 but on her action plan it shows only 2612 not
1115, check for all of that is the case"*.

WHAT HE WAS LOOKING AT, measured live the same day. The rep is pinned to `B-2612` on
`storeops.app_users.store_code`, while her December schedule, her time clock and her sales are all
at `B-1115`. The Daily Action Plan showed `B-2612`.

THE CAUSE IS A SECOND ANSWER, NOT A MISSING ONE. Three handlers ask "which stores is this rep's
surface about" twice in consecutive lines:

    ks = scope_keyset(authorization, org_id)          # the one home — EVIDENCE (§14x)
    is_self, self_ks = _caller_self_keyset(...)       # an older, PIN-only answer
    if is_self:
        ks = self_ks                                  # <- the pin overwrites the evidence

`storeops.caller_scope` has dereferenced `core.scope.visible_store_codes` since the owner's
2026-10-05 ruling §14x — *"the store pin is not desired, the employee shoudl have teh visibility in
the store they have been schduled and actually worked ... the concept of home store does not
apply"* — so the FIRST answer already names the store the clock names. The third line threw it
away. The pin is now a FLOOR for the case where the span home cannot answer at all, never a
replacement for its answer.

THE CLASS: **a static assignment is not a record of where somebody is.** Same shape as
[[decode-is-a-fact-about-the-bars]] and [[role-landing-default-copied-into-data]] — a registry was
written, and one caller kept its own copy. Measured across all four tenants on 2026-12-11: 31 of 96
rep logins had punched in at a store their own plan did not show (13 house, 18 LuxeLink, 0 NY
Logistics, 0 Vzone).

TWO TENANTS throughout, declaring the individual contributor through DIFFERENT config shapes
(`scope: self` vs `people_visibility: self` over a store scope) — both exist live, and a feature is
for every tenant (CLAUDE.md 2026-10-30).

★ NO LOCKOUT ★ is pinned as hard as the correction: a rep nobody scheduled anywhere sees no store
and is TOLD WHY. A silent blank page is the failure this class already produced once.
"""
import pytest

from app.modules.commcalc import targets_engine

ORG_A = "11111111-1111-1111-1111-111111111111"
ORG_B = "22222222-2222-2222-2222-222222222222"
PERIOD = "December 2026"
TODAY = "2026-12-11"

# PIN = the stale store on the login. CLOCK = where the schedule and the time clock put them.
PIN = {ORG_A: "A-2612", ORG_B: "B-2612"}
CLOCK = {ORG_A: "A-1115", ORG_B: "B-1115"}

UID = {"repA": "uid-rep-a", "repB": "uid-rep-b", "admA": "uid-adm-a", "unplacedA": "uid-unplaced-a"}
HDR = {k: f"Bearer {v}" for k, v in UID.items()}
_BY_TOKEN = {v: UID[k] for k, v in HDR.items()}

ME = "Nadia Alam"            # the rep under test, in both tenants
OTHER = "Marco Reyes"


def _targets(org):
    """A real monthly target on BOTH stores — a store with none is dropped by the handler before any
    scoping runs, so seeding one store would make every assertion below pass vacuously."""
    return [{"id": f"tg-{org[:4]}-{code}", "org_id": org, "period": PERIOD, "store_code": code,
             **{targets_engine.BUILTIN_TARGET_COLUMN[c]: v for c, v in
                (("activations", 100), ("upgrades", 50), ("accessories", 5000))}}
            for code in (PIN[org], CLOCK[org])]


@pytest.fixture
def wired(monkeypatch, fake_supabase):
    """RBAC on, two tenants, the REAL handlers reading the double.

    `_fetch_shifts` / `_fetch_actuals` are stubbed to return rows at BOTH stores in each tenant, so
    an unrestricted caller renders both and the only thing deciding what a REP sees is the scoping
    under test. The rows that DECIDE it — the role row, the app_user pin, the roster, the shift and
    the punch — are real seeded rows read by the real code."""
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

    shifts, actuals = {ORG_A: [], ORG_B: []}, {ORG_A: [], ORG_B: []}
    for org in (ORG_A, ORG_B):
        for code in (PIN[org], CLOCK[org]):
            for name in (ME, OTHER):
                shifts[org].append({"store_code": code, "employee_name": name,
                                    "shift_date": "2026-12-04", "scheduled_hours": 8.0})
                actuals[org].append({"store_code": code, "rep_name": name,
                                     "sale_date": "2026-12-04", "activations": 2, "upgrades": 1,
                                     "accessories_amount": 120.0, "bill_payments": 4, "boxes": 3})
    monkeypatch.setattr(cr, "_fetch_shifts",
                        lambda client, start, end, org_id, *a, **k: list(shifts.get(org_id, [])),
                        raising=False)
    monkeypatch.setattr(cr, "_fetch_actuals",
                        lambda client, org_id, *a, **k: list(actuals.get(org_id, [])),
                        raising=False)

    fake_supabase.seed_rpc("storeops.org_span_for_manager", lambda params: [])
    fake_supabase.seed("storeops.app_config", [{"id": 1, "rbac_enabled": True}])
    fake_supabase.seed("storeops.roles", [
        # Tenant A declares the individual contributor through `scope`, tenant B through
        # `people_visibility` over a store scope. Both shapes are live.
        {"id": "rA", "org_id": ORG_A, "name": "sales_rep", "permissions": {"scope": "self"}},
        {"id": "rB", "org_id": ORG_B, "name": "sales_rep",
         "permissions": {"scope": "store", "people_visibility": "self"}},
        {"id": "rAdm", "org_id": ORG_A, "name": "admin",
         "permissions": {"scope": "all", "people_visibility": "all"}},
    ])
    fake_supabase.seed("storeops.app_users", [
        # THE LIVE SHAPE: pinned to one store, working at another.
        {"id": "au-rep-a", "org_id": ORG_A, "auth_id": UID["repA"], "role": "sales_rep",
         "employee_id": "E282", "store_code": PIN[ORG_A], "store_codes": [PIN[ORG_A]],
         "market": "LI", "is_active": True},
        {"id": "au-rep-b", "org_id": ORG_B, "auth_id": UID["repB"], "role": "sales_rep",
         "employee_id": "F282", "store_code": PIN[ORG_B], "store_codes": [PIN[ORG_B]],
         "market": "Chicago", "is_active": True},
        {"id": "au-adm-a", "org_id": ORG_A, "auth_id": UID["admA"], "role": "admin",
         "employee_id": None, "is_active": True},
        # A real, linked, named rep nobody has scheduled and who has never punched anywhere.
        {"id": "au-unplaced-a", "org_id": ORG_A, "auth_id": UID["unplacedA"], "role": "sales_rep",
         "employee_id": "E999", "store_code": PIN[ORG_A], "store_codes": [PIN[ORG_A]],
         "is_active": True},
    ])
    fake_supabase.seed("storeops.employees", [
        {"id": "e1", "org_id": ORG_A, "employee_id": "E282", "name": ME,
         "home_store": PIN[ORG_A], "is_active": True},
        {"id": "e2", "org_id": ORG_B, "employee_id": "F282", "name": ME,
         "home_store": PIN[ORG_B], "is_active": True},
        {"id": "e3", "org_id": ORG_A, "employee_id": "E999", "name": "Unplaced Rep",
         "home_store": PIN[ORG_A], "is_active": True},
    ])
    fake_supabase.seed("storeops.stores", [
        {"id": f"s-{org[:4]}-{code}", "org_id": org, "store_code": code,
         "address": f"{code} Main St", "market": "M1", "is_active": True}
        for org in (ORG_A, ORG_B) for code in (PIN[org], CLOCK[org])])
    # THE EVIDENCE. A shift AND a punch at the CLOCK store, inside the period, for each tenant's rep.
    fake_supabase.seed("storeops.shifts", [
        {"id": f"sh-{org[:4]}", "org_id": org, "employee_id": eid, "employee_name": ME,
         "store_code": CLOCK[org], "shift_date": "2026-12-11", "scheduled_hours": 9.0,
         "is_deleted": False}
        for org, eid in ((ORG_A, "E282"), (ORG_B, "F282"))])
    fake_supabase.seed("storeops.timelog", [
        {"id": f"tl-{org[:4]}", "org_id": org, "employee_id": eid, "employee_name": ME,
         "store_code": CLOCK[org], "work_date": "2026-12-11",
         "clock_in": "2026-12-11T15:09:42+00:00", "clock_out": None}
        for org, eid in ((ORG_A, "E282"), (ORG_B, "F282"))])
    fake_supabase.seed("commcalc.targets", _targets(ORG_A) + _targets(ORG_B))
    return fake_supabase


def _plan(client, who, org, **qs):
    q = "".join(f"&{k}={v}" for k, v in qs.items())
    return client.get(f"/api/v1/commcalc/targets/{PERIOD}/action-plan"
                      f"?org_id={org}&today={TODAY}{q}", headers={"Authorization": HDR[who]})


def _summary(client, who, org, **qs):
    q = "".join(f"&{k}={v}" for k, v in qs.items())
    return client.get(f"/api/v1/commcalc/targets/{PERIOD}/summary"
                      f"?org_id={org}&today={TODAY}{q}", headers={"Authorization": HDR[who]})


def _codes(payload):
    return {str(s.get("store_code") or "").upper() for s in (payload.get("stores") or [])}


# ── THE OWNER'S REPORT ───────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("who,org", [("repA", ORG_A), ("repB", ORG_B)])
def test_the_plan_shows_the_store_the_rep_is_clocked_into(api_client, wired, who, org):
    """THE REGRESSION. 1115 is where she is; it must be on her plan."""
    r = _plan(api_client, who, org)
    assert r.status_code == 200, r.text
    assert CLOCK[org].upper() in _codes(r.json()), (
        f"the store she is clocked into is missing: {sorted(_codes(r.json()))}")


@pytest.mark.parametrize("who,org", [("repA", ORG_A), ("repB", ORG_B)])
def test_the_plan_does_not_show_a_pinned_store_she_never_worked(api_client, wired, who, org):
    """2612 is a stale pin: no shift, no punch, nothing of hers there this month. Showing it is what
    made the owner's screen wrong, so it is asserted and not merely left unasserted."""
    assert PIN[org].upper() not in _codes(_plan(api_client, who, org).json())


@pytest.mark.parametrize("who,org", [("repA", ORG_A), ("repB", ORG_B)])
def test_my_targets_agrees_with_the_plan(api_client, wired, who, org):
    """The sibling screen on the same page carried the identical three lines. One answer or two is
    the whole question here, so both are pinned."""
    r = _summary(api_client, who, org)
    assert r.status_code == 200, r.text
    assert CLOCK[org].upper() in _codes(r.json())
    assert PIN[org].upper() not in _codes(r.json())


# ── THE STORE CODE'S SPELLING IS NOT ITS IDENTITY ────────────────────────────────────────────────
def test_a_punch_recorded_in_lower_case_still_names_the_same_store(api_client, wired):
    """Live precedent: a lower-case `b-1115` on twelve July shifts became a phantom store holding
    $289 because one resolver compared store codes without folding case. The punch is written by a
    kiosk and its case is not a fact about the store."""
    wired.seed("storeops.timelog", [
        {"id": "tl-lower", "org_id": ORG_A, "employee_id": "E282", "employee_name": ME,
         "store_code": CLOCK[ORG_A].lower(), "work_date": "2026-12-11",
         "clock_in": "2026-12-11T15:09:42+00:00", "clock_out": None}])
    wired.seed("storeops.shifts", [])
    assert CLOCK[ORG_A].upper() in _codes(_plan(api_client, "repA", ORG_A).json())


# ── ★ NO LOCKOUT ★ ──────────────────────────────────────────────────────────────────────────────
def test_a_rep_nobody_scheduled_sees_no_store_and_is_told_why(api_client, wired):
    """"Sees nothing" is the safe failure and must never be a silent blank page. The pin is NOT
    promoted back into a grant for them — that is the defect — so what they get is the honest
    notice, which is also what every other store-keyed report already tells them."""
    r = _plan(api_client, "unplacedA", ORG_A)
    assert r.status_code == 200, r.text
    body = r.json()
    assert _codes(body) == set(), f"an unscheduled rep resolved a store: {sorted(_codes(body))}"
    assert (body.get("setup_hint") or "").strip(), "no store AND no explanation is the blank page"


# ── THE BOUNDARIES THAT MUST NOT MOVE ────────────────────────────────────────────────────────────
def test_an_admin_still_sees_every_store(api_client, wired):
    assert _codes(_plan(api_client, "admA", ORG_A).json()) == {PIN[ORG_A].upper(),
                                                               CLOCK[ORG_A].upper()}


def test_one_tenants_evidence_never_reaches_another_tenants_store(api_client, wired):
    """Tenant B's rep is clocked in at B-1115; tenant A holds A-1115 under the same market name. A
    keyset built from one tenant's punches may never match the other's rows."""
    for who, org, other in (("repA", ORG_A, ORG_B), ("repB", ORG_B, ORG_A)):
        codes = _codes(_plan(api_client, who, org).json())
        assert not (codes & {PIN[other].upper(), CLOCK[other].upper()}), (who, sorted(codes))


def test_a_rep_cannot_ask_for_a_store_they_do_not_work(api_client, wired):
    """`store_code=` is a filter, not a grant: the keyset still bounds it."""
    body = _plan(api_client, "repA", ORG_A, store_code=PIN[ORG_A]).json()
    assert _codes(body) == set(), sorted(_codes(body))
