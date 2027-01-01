"""INTEGRATION: an unscheduled tap at the rep's OWN store is held and a manager is asked — §STOREOPS-23.

OWNER REPORT 2026-12-30: *"vadim was tgrying to clock in ny logistics but he was not on schdule it
dit not come ot me for approval"*. Measured read-only against production that evening: that rep's
home store is an allowed clock-in store whether or not he is on the schedule, so the block-and-hold
of migration 915 could not fire for him — his tenant had never produced a single pending clock-in,
while another tenant produced and resolved 41 in December alone. OWNER DIRECTIVE 2026-12-30: hold it
and notify me.

WHAT THE UNIT TESTS CANNOT SEE, AND THIS IS THE WHOLE DEFECT. `clock_in_policy.decide` can be handed
a policy and two sets directly. It cannot see whether the ROUTE asks it — and the rule was not
missing from anybody's head, it was missing from the punch path, which asked the kiosk's PICKER SET
instead. So these send a real tap to the real route and assert what lands in `storeops.timelog` and
`storeops.pending_clockin`.

§D is the one that would otherwise bite in production: both hosts auto-deploy from `main` while a
migration waits for the owner, so between the merge and the SQL this code runs against a database
with no `clock_in_schedule_policy` column at all. §D proves the punch path is byte-identical to
today's in that window rather than refusing somebody over a column that does not exist yet.

MULTI-TENANT (project rule 2026-10-30). Every case runs for three tenant shapes: one that has
DECLARED `scheduled_only`, one that has declared nothing (every tenant on the day this ships), and
one that has declared `allowed_stores` explicitly — so a declaration leaking between tenants shows
up as a held punch rather than as silence.
"""
import pytest

from app.modules.storeops import clock_in_policy as cp

ASKED = "11111111-2222-3333-4444-555555555555"     # declared scheduled_only — the owner's tenant shape
UNDECLARED = "00000000-0000-0000-0000-000000000001"  # the house org: no declaration at all
EXPLICIT = "99999999-8888-7777-6666-555555555555"   # declared allowed_stores in so many words

CLOCK_IN = "/api/v1/storeops/timeclock/clock-in"
ALLOWED_STORES = "/api/v1/storeops/timeclock/allowed-stores"

#: Each tenant's OWN store code and rep, in its own spelling — never the house org's.
STORE_OF = {ASKED: "7710", UNDECLARED: "B-1115", EXPLICIT: "V-01"}
EMP_OF = {ASKED: "E299", UNDECLARED: "E029", EXPLICIT: "V001"}
ALL_ORGS = (ASKED, UNDECLARED, EXPLICIT)
TODAY = "2026-12-30"

TENANTS = [
    {"id": "t1", "org_id": ASKED, "clock_in_schedule_policy": cp.POLICY_SCHEDULED_ONLY},
    {"id": "t2", "org_id": UNDECLARED},                       # the column exists, the row says nothing
    {"id": "t3", "org_id": EXPLICIT, "clock_in_schedule_policy": cp.POLICY_ALLOWED_STORES},
]
EMPLOYEES = [
    {"id": 299, "org_id": ASKED, "employee_id": "E299", "name": "A Rep", "home_store": "7710",
     "is_active": True},
    {"id": 29, "org_id": UNDECLARED, "employee_id": "E029", "name": "B Rep", "home_store": "B-1115",
     "is_active": True},
    {"id": 1, "org_id": EXPLICIT, "employee_id": "V001", "name": "C Rep", "home_store": "V-01",
     "is_active": True},
]
STORES = [{"id": i + 1, "org_id": org, "store_code": STORE_OF[org], "is_active": True,
           "address": f"{i + 1} Example Ave", "market": "M"}
          for i, org in enumerate(ALL_ORGS)]


@pytest.fixture
def wired(monkeypatch, fake_supabase, app_module):
    """The storeops reads pointed at the double, the caller's identity pinned, and every migration
    this feature does not own declared ABSENT — so what is under test is the policy gate and not the
    geofence/permission machinery around it."""
    import app.modules.storeops.router as r

    monkeypatch.setattr(r, "sb", lambda: fake_supabase.schema("storeops"))
    monkeypatch.setattr(r, "get_supabase", lambda: fake_supabase)
    holder = {"org": ASKED}
    monkeypatch.setattr(r, "_caller_identity",
                        lambda *a, **k: (holder["org"], EMP_OF[holder["org"]]))
    monkeypatch.setattr(r, "scope_keyset", lambda *a, **k: None)
    monkeypatch.setattr(r, "_timeclock_432_present", lambda: False)
    monkeypatch.setattr(r, "_punch_geo_present", lambda: False)
    monkeypatch.setattr(r, "_pending_clockin_present", lambda: True)   # migration 915 IS applied
    monkeypatch.setattr(r, "_scheduled_start_utc", lambda *a, **k: None)
    monkeypatch.setattr(r, "_missed_closing_notice", lambda *a, **k: None)
    monkeypatch.setattr(r, "_upload_selfie", lambda *a, **k: None)
    # The business day is pinned, so a test does not drift onto another date overnight.
    from datetime import timezone as _tz
    monkeypatch.setattr(r, "_biz_tz_for_store", lambda *a, **k: _tz.utc)
    # The notification is fire-and-forget and sends email; record WHO would be asked instead.
    asked: list = []
    monkeypatch.setattr(r, "_notify_pending_clockin_managers",
                        lambda org, pending, start, deeplink: asked.append(
                            {"org_id": org, "employee_id": pending.get("employee_id"),
                             "store_code": pending.get("store_code")}) or "req-1")

    fake_supabase.seed("storeops.tenants", [dict(t) for t in TENANTS])
    fake_supabase.seed("storeops.employees", [dict(e) for e in EMPLOYEES])
    fake_supabase.seed("storeops.stores", [dict(s) for s in STORES])
    fake_supabase.seed("storeops.app_users", [])
    fake_supabase.seed("storeops.shifts", [])
    fake_supabase.seed("storeops.timelog", [])
    fake_supabase.seed("storeops.pending_clockin", [])
    fake_supabase.holder = holder
    fake_supabase.asked = asked
    yield fake_supabase
    app_module.dependency_overrides.clear()


@pytest.fixture(autouse=True)
def _pin_today(monkeypatch):
    """Pin "today" so a seeded shift on TODAY is the shift the gate reads."""
    import app.modules.storeops.router as r
    from datetime import datetime, timezone
    fixed = datetime(2026, 12, 30, 17, 0, 0, tzinfo=timezone.utc)

    class _DT(datetime):
        @classmethod
        def now(cls, tz=None):
            return fixed.astimezone(tz) if tz else fixed

    monkeypatch.setattr(r, "datetime", _DT)


def _as(wired, org):
    wired.holder["org"] = org
    return org


def _tap(wired, api_client, org, store=None):
    _as(wired, org)
    return api_client.post(CLOCK_IN, params={"org_id": org},
                           json={"store_code": store or STORE_OF[org], "device": "kiosk"})


def _shift(org, *, store=None, date=TODAY):
    return {"id": 1, "org_id": org, "employee_id": EMP_OF[org], "employee_name": "A Rep",
            "store_code": store or STORE_OF[org], "shift_date": date, "start_time": "11:00",
            "end_time": "16:00", "scheduled_hours": 5, "is_deleted": False, "status": "scheduled"}


def _punches(wired, org):
    return [r for r in wired.rows("storeops.timelog") if r.get("org_id") == org]


def _pendings(wired, org):
    return [r for r in wired.rows("storeops.pending_clockin") if r.get("org_id") == org]


# ── §A. the defect: an unscheduled tap at the rep's OWN store ────────────────────────────────────
def test_A1_a_tenant_that_asked_holds_an_unscheduled_tap_at_the_reps_own_store(wired, api_client):
    """THE REPORTED DEFECT. Red before the gate dereferenced the policy: the tap opened a punch."""
    res = _tap(wired, api_client, ASKED)
    assert res.status_code == 200
    body = res.json()
    assert body["success"] is False
    assert body["status"] == "pending_schedule_approval"
    assert body["hold_reason"] == cp.HOLD_NOT_ON_SCHEDULE
    assert _punches(wired, ASKED) == []            # NO time accrues
    assert len(_pendings(wired, ASKED)) == 1       # and the request exists


def test_A2_the_held_tap_asks_the_stores_manager(wired, api_client):
    """A hold nobody is told about is worse than no hold: the owner's report was the notification."""
    _tap(wired, api_client, ASKED)
    assert wired.asked == [{"org_id": ASKED, "employee_id": "E299", "store_code": "7710"}]
    assert _pendings(wired, ASKED)[0]["status"] == "pending"


def test_A3_a_shift_here_today_opens_the_punch_as_it_always_did(wired, api_client):
    wired.seed("storeops.shifts", [_shift(ASKED)])
    res = _tap(wired, api_client, ASKED)
    assert res.json()["success"] is True
    assert len(_punches(wired, ASKED)) == 1
    assert _pendings(wired, ASKED) == []


def test_A4_a_shift_on_another_day_does_not_open_today(wired, api_client):
    wired.seed("storeops.shifts", [_shift(ASKED, date="2026-12-29")])
    assert _tap(wired, api_client, ASKED).json()["status"] == "pending_schedule_approval"
    assert _punches(wired, ASKED) == []


# ── §B. nothing moves for a tenant that has declared nothing ─────────────────────────────────────
@pytest.mark.parametrize("org", [UNDECLARED, EXPLICIT])
def test_B1_an_undeclared_tenant_still_opens_an_unscheduled_tap_at_the_own_store(wired, api_client, org):
    res = _tap(wired, api_client, org)
    assert res.json()["success"] is True
    assert len(_punches(wired, org)) == 1
    assert _pendings(wired, org) == []


@pytest.mark.parametrize("org", ALL_ORGS)
def test_B2_every_tenant_still_holds_a_tap_at_a_store_that_is_not_theirs(wired, api_client, org):
    """The gate migration 915 already had, under every policy — nothing here narrows it."""
    res = _tap(wired, api_client, org, store="SOMEWHERE-ELSE")
    assert res.json()["success"] is False
    assert _punches(wired, org) == []


# ── §C. one tenant's declaration never reaches another's gate ────────────────────────────────────
def test_C1_the_declaration_is_read_per_tenant_in_one_request_each(wired, api_client):
    held = _tap(wired, api_client, ASKED).json()
    through = _tap(wired, api_client, UNDECLARED).json()
    assert held["status"] == "pending_schedule_approval"
    assert through["success"] is True
    assert _punches(wired, ASKED) == []
    assert len(_punches(wired, UNDECLARED)) == 1


def test_C2_a_tenant_with_no_row_at_all_reads_as_the_house_default(wired, api_client):
    wired.seed("storeops.tenants", [t for t in TENANTS if t["org_id"] != UNDECLARED])
    assert _tap(wired, api_client, UNDECLARED).json()["success"] is True


# ── §D. DEPLOY ORDER: the column does not exist yet ──────────────────────────────────────────────
def test_D1_an_unmigrated_database_behaves_exactly_as_today(wired, api_client, monkeypatch):
    """Between the merge and the owner applying 1181 there is no such column. A rep must not be
    refused over it — and a tenant that asked to be held simply is not held YET."""
    import app.modules.storeops.router as r
    real_sb = r.sb

    def _no_such_column():
        class _S:
            def table(self, name):
                t = real_sb().table(name)
                if name != "tenants":
                    return t
                raise RuntimeError('column tenants.clock_in_schedule_policy does not exist')
        return _S()

    monkeypatch.setattr(r, "sb", _no_such_column)
    assert _tap(wired, api_client, ASKED).json()["success"] is True
    assert len(_punches(wired, ASKED)) == 1


# ── §E. NO LOCKOUT: a read that could not be made never costs a rep their punch ──────────────────
def test_E1_an_unreadable_schedule_opens_the_punch(wired, api_client, monkeypatch):
    import app.modules.storeops.router as r
    monkeypatch.setattr(r, "_scheduled_clock_stores", lambda *a, **k: None)
    assert _tap(wired, api_client, ASKED).json()["success"] is True


def test_E2_a_rep_with_no_home_store_and_no_shift_is_held_not_crashed(wired, api_client):
    wired.seed("storeops.employees", [{**e, "home_store": None} if e["org_id"] == ASKED else e
                                      for e in EMPLOYEES])
    res = _tap(wired, api_client, ASKED)
    assert res.status_code == 200
    assert res.json()["status"] == "pending_schedule_approval"


# ── §F. the kiosk's warning comes from the same answer as the gate ───────────────────────────────
def test_F1_the_picker_still_offers_the_own_store_and_says_it_needs_approval(wired, api_client):
    _as(wired, ASKED)
    body = api_client.get(ALLOWED_STORES, params={"org_id": ASKED}).json()
    assert body["stores"] == ["7710"]              # never narrowed: the tap must reach the server
    assert body["needs_approval"] == ["7710"]
    assert body["clock_in_policy"] == cp.POLICY_SCHEDULED_ONLY


def test_F2_a_scheduled_store_needs_no_approval(wired, api_client):
    wired.seed("storeops.shifts", [_shift(ASKED)])
    _as(wired, ASKED)
    body = api_client.get(ALLOWED_STORES, params={"org_id": ASKED}).json()
    assert body["needs_approval"] == []


@pytest.mark.parametrize("org", [UNDECLARED, EXPLICIT])
def test_F3_an_undeclared_tenants_picker_warns_about_nothing(wired, api_client, org):
    _as(wired, org)
    body = api_client.get(ALLOWED_STORES, params={"org_id": org}).json()
    assert body["stores"] == [STORE_OF[org].upper()]
    assert body["needs_approval"] == []


def test_F4_what_the_picker_warns_about_is_what_the_route_holds(wired, api_client):
    """One answer, two surfaces: a warning the route would not honour is the drift this forbids."""
    for org in ALL_ORGS:
        _as(wired, org)
        warned = api_client.get(ALLOWED_STORES, params={"org_id": org}).json()["needs_approval"]
        for store in api_client.get(ALLOWED_STORES, params={"org_id": org}).json()["stores"]:
            wired.seed("storeops.timelog", [])
            wired.seed("storeops.pending_clockin", [])
            held = _tap(wired, api_client, org, store=store).json().get("success") is False
            assert held == (store in warned), f"{org} {store}: warning and gate disagree"
