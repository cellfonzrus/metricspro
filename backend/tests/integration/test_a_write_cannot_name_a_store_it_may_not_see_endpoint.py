"""Integration: a WRITE cannot name a store the caller may not see (index §CORE-104).

WHAT THIS COVERS THAT THE UNIT TESTS CANNOT. `tests/unit/test_a_write_cannot_name_a_store_it_may_not_see.py`
hands the one home a keyset and a store code and checks the answer. It cannot see whether the ROUTES
reach for it, and that is the whole defect: every READ in the house resolves the caller's reporting
span and refuses a foreign store, while the writes took `store_code` straight from the request body.
So these send a real request naming another store and assert a 403 instead of a stored row — and
send the caller's OWN store and assert the row still lands, because ★ NO LOCKOUT ★ carries the same
weight as a leak.

MULTI-TENANT (project rule, 2026-10-30). Every case runs for orgs of different shapes: a tenant with
several stores and a single-store tenant. One tenant's store must never be filable from another
tenant's request, and the refusal must never echo the store code back (an echo confirms it exists).
"""
import pytest

HOUSE = "00000000-0000-0000-0000-000000000001"
SOLO = "11111111-2222-3333-4444-555555555555"

MINE = "B-1598"
THEIRS = "B-2001"
SOLO_STORE = "L-01"

REFUSAL = "that store is outside your reporting span"


@pytest.fixture
def referral_wired(monkeypatch, fake_supabase, app_module):
    """referral/create_referral — today's probe module, and where the class was found."""
    monkeypatch.setattr("app.modules.referral.router.get_supabase", lambda: fake_supabase)
    monkeypatch.setattr("app.modules.referral.router._seed", lambda *a, **k: None)
    monkeypatch.setattr(
        "app.modules.referral.router._caller",
        lambda *a, **k: {"org_id": HOUSE, "role": "manager", "super_admin": False, "perms": {},
                         "id": "u-1", "employee_id": "E240", "store_code": MINE, "market": "NYC",
                         "email": "m@example.com"})
    fake_supabase.seed("core.referral", [])
    fake_supabase.seed("core.referral_audit", [])
    fake_supabase.seed("core.referral_config", [])
    yield fake_supabase
    app_module.dependency_overrides.clear()


def _scoped(monkeypatch, keys):
    monkeypatch.setattr("app.modules.referral.router._keyset",
                        lambda *a, **k: set(keys) if keys is not None else None)


def _create(api_client, org_id, store_code):
    return api_client.post("/api/v1/referral/referrals", params={"org_id": org_id},
                           json={"referrer_name": "Ref Errer", "referrer_phone": "5551230000",
                                 "store_code": store_code})


# ── §A. ★ THE MEASURED HOLE ★ — a scoped caller filing into a store it cannot read ──────────────
def test_A1_a_scoped_caller_cannot_create_a_referral_for_another_store(referral_wired, api_client,
                                                                       monkeypatch):
    _scoped(monkeypatch, {MINE})
    res = _create(api_client, HOUSE, THEIRS)
    assert res.status_code == 403, f"{res.status_code} {res.text[:300]}"
    assert REFUSAL in res.text


def test_A2_nothing_is_stored_when_the_write_is_refused(referral_wired, api_client, monkeypatch):
    """A 403 that still left a row behind would be the defect wearing a status code."""
    _scoped(monkeypatch, {MINE})
    _create(api_client, HOUSE, THEIRS)
    rows = referral_wired.rows("core.referral")
    assert not [r for r in rows if (r.get("store_code") or "") == THEIRS], rows


def test_A3_the_refusal_never_echoes_the_store_back(referral_wired, api_client, monkeypatch):
    _scoped(monkeypatch, {MINE})
    res = _create(api_client, HOUSE, THEIRS)
    assert THEIRS not in res.text


def test_A4_another_tenants_store_is_not_filable_either(referral_wired, api_client, monkeypatch):
    _scoped(monkeypatch, {MINE})
    res = _create(api_client, HOUSE, SOLO_STORE)
    assert res.status_code == 403 and REFUSAL in res.text


# ── §B. ★ NO LOCKOUT ★ — equal weight, so each rung gets its own case ───────────────────────────
def test_B1_the_callers_own_store_still_lands(referral_wired, api_client, monkeypatch):
    _scoped(monkeypatch, {MINE})
    res = _create(api_client, HOUSE, MINE)
    assert res.status_code == 200, f"{res.status_code} {res.text[:300]}"
    assert res.json()["referral"]["store_code"] == MINE


def test_B2_an_unrestricted_caller_may_still_name_any_store(referral_wired, api_client, monkeypatch):
    """An admin files for whichever store they like — that is the job, and it must not change."""
    _scoped(monkeypatch, None)
    res = _create(api_client, HOUSE, THEIRS)
    assert res.status_code == 200, f"{res.status_code} {res.text[:300]}"
    assert res.json()["referral"]["store_code"] == THEIRS


def test_B3_an_omitted_store_still_fills_in_from_the_caller(referral_wired, api_client, monkeypatch):
    """Exactly what `body.store_code or caller.store_code` did — no existing form stops working."""
    _scoped(monkeypatch, {MINE})
    res = api_client.post("/api/v1/referral/referrals", params={"org_id": HOUSE},
                          json={"referrer_name": "Ref Errer", "referrer_phone": "5551230001"})
    assert res.status_code == 200, f"{res.status_code} {res.text[:300]}"
    assert res.json()["referral"]["store_code"] == MINE


def test_B4_a_single_store_tenant_may_file_its_one_store(referral_wired, api_client, monkeypatch):
    _scoped(monkeypatch, {SOLO_STORE})
    monkeypatch.setattr(
        "app.modules.referral.router._caller",
        lambda *a, **k: {"org_id": SOLO, "role": "manager", "super_admin": False, "perms": {},
                         "id": "u-2", "employee_id": "E999", "store_code": SOLO_STORE,
                         "market": "CHI", "email": "s@example.com"})
    res = _create(api_client, SOLO, SOLO_STORE)
    assert res.status_code == 200, f"{res.status_code} {res.text[:300]}"
    assert res.json()["referral"]["store_code"] == SOLO_STORE


# ── §C. the span is asked of the SERVER, never read back out of the request ─────────────────────
def test_C1_a_deny_all_scope_cannot_file_against_a_named_store(referral_wired, api_client,
                                                               monkeypatch):
    """`scope_keyset` returns the EMPTY set for scope 'self'. Empty is deny-all, not unrestricted —
    the §COMMCALC-103.4 trap, and the one a careless `if not keyset` would walk straight into."""
    _scoped(monkeypatch, set())
    res = _create(api_client, HOUSE, MINE)
    assert res.status_code == 403 and REFUSAL in res.text


# ── §D. A SECOND WIRED ROUTE, IN ANOTHER MODULE ────────────────────────────────────────────────
# Why this section exists: §A–§C exercise the referral route alone, and the first push of this change
# shipped `POST /closing/expense` calling `scope_keyset` WITHOUT importing it — a NameError on every
# expense line, caught by CI's undefined-names lock and by nothing here. A one home wired into five
# modules needs more than one module's route exercised, or the wiring is a claim and not a
# measurement.
CLOSED_DAY = "2026-12-16"
EXPENSE = "/api/v1/closing/expense"
# A real uuid: `closing_expense_category.id` is a uuid column, and a double minting "cat-1" would
# prove the gate against an id the database could never hold (§CORE-71.5b).
CATEGORY = "aa000000-0000-4000-8000-000000000001"


@pytest.fixture
def closing_wired(monkeypatch, fake_supabase, api_client):
    monkeypatch.setattr("app.modules.closing.router.get_supabase", lambda: fake_supabase)
    fake_supabase.seed("storeops.stores", [
        {"id": f"h-{MINE}", "org_id": HOUSE, "store_code": MINE,
         "address": f"{MINE} Main St", "market": "NYC", "is_active": True},
        {"id": f"h-{THEIRS}", "org_id": HOUSE, "store_code": THEIRS,
         "address": f"{THEIRS} Main St", "market": "NYC", "is_active": True},
    ])
    fake_supabase.seed("commcalc.closing_expense_category", [
        {"id": CATEGORY, "org_id": HOUSE, "name": "Cleaning", "is_active": True},
    ])
    for table in ("commcalc.store_mapping", "commcalc.store_aliases", "commcalc.daily_closing",
                  "commcalc.closing_expense", "commcalc.closing_attempt",
                  "storeops.tenants", "storeops.employees"):
        fake_supabase.seed(table, [])
    return api_client


def _expense(client, store_code):
    return client.post(f"{EXPENSE}?org_id={HOUSE}", json={
        "close_date": CLOSED_DAY, "store_code": store_code, "amount": 25.0,
        "description": "Cleaning", "category_id": CATEGORY})


def _closing_scoped(monkeypatch, keys):
    monkeypatch.setattr("app.modules.storeops.router.scope_keyset",
                        lambda *a, **k: set(keys) if keys is not None else None)


def test_D1_an_expense_line_cannot_be_filed_against_another_store(closing_wired, monkeypatch):
    """A store expense line lands in that store's P&L, so naming a store you cannot see is the
    money-shaped form of the same defect."""
    _closing_scoped(monkeypatch, {MINE})
    res = _expense(closing_wired, THEIRS)
    assert res.status_code == 403, f"{res.status_code} {res.text[:300]}"
    assert REFUSAL in res.text


def test_D2_the_callers_own_store_still_files(closing_wired, monkeypatch):
    """★ NO LOCKOUT ★ — and the regression for the NameError: a 500 here fails this case."""
    _closing_scoped(monkeypatch, {MINE})
    res = _expense(closing_wired, MINE)
    assert res.status_code != 500, f"500 — the route raised: {res.text[:300]}"
    assert res.status_code == 200, f"{res.status_code} {res.text[:300]}"


def test_D3_an_unrestricted_caller_may_still_file_for_any_store(closing_wired, monkeypatch):
    _closing_scoped(monkeypatch, None)
    res = _expense(closing_wired, THEIRS)
    assert res.status_code != 500, f"500 — the route raised: {res.text[:300]}"
    assert res.status_code == 200, f"{res.status_code} {res.text[:300]}"
