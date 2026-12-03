"""Integration: assigning MODULES AND SUBMODULES to a KIND OF TENANT, through the REAL app (§CORE-65).

OWNER (2026-12-03): *"add all modules and sthier submodules in tenant gates for super admin to choose
which ones to allow which tenant by the type of tenant not by the name of the tenant, for example we
have boost / total / verizon and ups , in superadmin it should be a part of teh tenant setup work flow
which will check off which modules are assosictaed with what kind of tenant, if the tenant is ups then
the designated ups module will be assigned , it will be very simliar to our roles module but for the
tenants type rather than the emplioyees"*.

The grid itself is pure frontend logic, proven by `frontend/src/lib/__tests__/tenant-type-surface.test.ts`
(the one home that FOLDS the two grains). This pins what a REAL request lands on:

  · a non-super-admin cannot read or write the business-type assignment AT ALL — it spans tenants;
  · the payload says whether the MODULE REGISTRY was actually read, so the screen can never report
    "assignable" from a house fallback (CLAUDE.md 2026-10-30: nothing declared means nothing
    identified, and the surface says so);
  · the payload carries each type's `nav_hidden`, so the submodule grain is answerable;
  · a module key the frontend gates on reaches its registry row through the ONE alias home
    (`entitlements.canonical_module_key`) rather than 404ing as an unknown module;
  · a write for ONE business type moves that type only — the other type's answer is untouched;
  · a module scope that comes to cover every type collapses back to "every type".

TWO BUSINESS TYPES throughout, because one type's assignment reading as another's is the defect class
this work exists to close.
"""
import pytest

ORG_A = "11111111-1111-1111-1111-111111111111"
SUPER, PLAIN = "Bearer super", "Bearer plain"
UID = {SUPER: "uid-super", PLAIN: "uid-plain"}

TYPE_X = "type_x"          # the default type
TYPE_Y = "type_y"          # a second, non-default type


@pytest.fixture
def wired(monkeypatch, fake_supabase):
    """One super admin, one ordinary admin, two business types and a small module registry."""
    monkeypatch.setattr("app.modules.core.router._uid_from_token",
                        lambda a: UID.get((a or "").strip()))
    monkeypatch.setattr("app.modules.core.router._memberships",
                        lambda client, uid: [
                            {"org_id": ORG_A, "auth_id": uid, "super_admin": uid == "uid-super",
                             "role": "admin", "is_active": True}])
    for dotted in ("app.modules.core.entitlements.get_supabase",
                   "app.modules.core.router.get_supabase"):
        monkeypatch.setattr(dotted, lambda: fake_supabase, raising=False)
    monkeypatch.setattr("app.modules.core.router.sb", lambda: fake_supabase, raising=False)

    fake_supabase.seed("storeops.tenants", [
        {"org_id": ORG_A, "name": "Tenant A", "is_active": True, "vertical": TYPE_Y}])
    fake_supabase.seed("core.tenant_vertical", [
        {"key": TYPE_X, "label": "Type X", "is_default": True, "uses_carriers": True,
         "nav_hidden": [], "closing_hidden": [], "sort_order": 10, "is_active": True},
        {"key": TYPE_Y, "label": "Type Y", "is_default": False, "uses_carriers": False,
         # one EXACT entry and one BARE entry, the two shapes href_hidden reads differently
         "nav_hidden": ["/commcalc/gp$", "/commcalc/vip"], "closing_hidden": [],
         "sort_order": 20, "is_active": True}])
    # The registry as a database that HAS migration 700 holds it. `account` is the canonical spelling
    # of the key the frontend nav gates on as `accounts` — the alias this file pins.
    fake_supabase.seed("core.module_catalog", [
        {"key": "commissions", "label": "Commissions", "sort_order": 10, "applies_to_vertical": []},
        {"key": "account", "label": "Accounting", "sort_order": 20, "applies_to_vertical": []},
        {"key": "vip", "label": "VIP", "sort_order": 30, "applies_to_vertical": [TYPE_X]}])
    from app.main import app
    from fastapi.testclient import TestClient
    return TestClient(app)


def _payload(client, auth=SUPER):
    return client.get("/api/v1/core/verticals/admin", headers={"Authorization": auth})


# ── authority ─────────────────────────────────────────────────────────────────────────────────────
def test_only_a_super_admin_may_read_the_assignment(wired):
    assert _payload(wired, PLAIN).status_code in (401, 403)
    assert _payload(wired, "").status_code in (401, 403)


def test_only_a_super_admin_may_write_the_assignment(wired):
    r = wired.put("/api/v1/core/module-verticals/commissions",
                  json={"vertical": TYPE_Y, "include": False},
                  headers={"Authorization": PLAIN})
    assert r.status_code in (401, 403)


# ── the payload the grid needs ────────────────────────────────────────────────────────────────────
def test_the_payload_says_whether_the_module_registry_was_read(wired):
    body = _payload(wired).json()
    assert body["module_registry_ready"] is True
    assert {m["key"] for m in body["modules"]} == {"commissions", "account", "vip"}


def test_an_unreadable_module_registry_is_never_reported_as_read(wired, fake_supabase):
    """The fallback catalog is a HOUSE list. Reporting it as the registry would let the screen mark a
    module assignable on a database that holds no registry at all."""
    fake_supabase.seed("core.module_catalog", [])
    body = _payload(wired).json()
    assert body["module_registry_ready"] is False


def test_the_payload_carries_each_type_nav_hidden_for_the_submodule_grain(wired):
    body = _payload(wired).json()
    by_key = {v["key"]: v for v in body["verticals"]}
    assert by_key[TYPE_X]["nav_hidden"] == []
    assert sorted(by_key[TYPE_Y]["nav_hidden"]) == ["/commcalc/gp$", "/commcalc/vip"]


def test_the_payload_reports_each_module_scope(wired):
    body = _payload(wired).json()
    scopes = {m["key"]: m["applies_to_vertical"] for m in body["modules"]}
    assert scopes["commissions"] == []          # every type
    assert scopes["vip"] == [TYPE_X]            # one type only


# ── the alias: a nav module key reaches its registry row ──────────────────────────────────────────
def test_the_nav_spelling_of_a_module_reaches_its_registry_row(wired):
    """The frontend nav and the Roles screen gate on `accounts`; the registry row is `account`. One
    alias home (`entitlements.canonical_module_key`) answers that, and this endpoint asks it — before
    this, the nav spelling 404'd as an unknown module."""
    r = wired.put("/api/v1/core/module-verticals/accounts",
                  json={"vertical": TYPE_Y, "include": False},
                  headers={"Authorization": SUPER})
    assert r.status_code == 200, r.text
    assert r.json()["module"] == "account"
    assert r.json()["applies_to_vertical"] == [TYPE_X]


def test_an_unknown_module_is_still_refused(wired):
    r = wired.put("/api/v1/core/module-verticals/not_a_module",
                  json={"vertical": TYPE_Y, "include": False},
                  headers={"Authorization": SUPER})
    assert r.status_code == 404


def test_an_unknown_business_type_is_refused(wired):
    r = wired.put("/api/v1/core/module-verticals/commissions",
                  json={"vertical": "no_such_type", "include": False},
                  headers={"Authorization": SUPER})
    assert r.status_code == 400


# ── one type at a time ────────────────────────────────────────────────────────────────────────────
def test_excluding_a_module_from_one_type_leaves_the_other_type_holding_it(wired):
    r = wired.put("/api/v1/core/module-verticals/commissions",
                  json={"vertical": TYPE_Y, "include": False},
                  headers={"Authorization": SUPER})
    assert r.status_code == 200, r.text
    assert r.json()["applies_to_vertical"] == [TYPE_X]
    from app.modules.core import verticals as V
    scopes = {m["key"]: m["applies_to_vertical"] for m in _payload(wired).json()["modules"]}
    assert V.module_applies(scopes["commissions"], TYPE_X) is True
    assert V.module_applies(scopes["commissions"], TYPE_Y) is False


def test_including_a_module_for_every_type_collapses_back_to_every_type(wired):
    r = wired.put("/api/v1/core/module-verticals/vip",
                  json={"vertical": TYPE_Y, "include": True},
                  headers={"Authorization": SUPER})
    assert r.status_code == 200, r.text
    # Both types listed → '{}' (every type), so a type created LATER gets the module too.
    assert r.json()["applies_to_vertical"] == []


# ── the submodule grain writes through the type's own row ─────────────────────────────────────────
def test_hiding_a_submodule_for_one_type_writes_only_that_type(wired):
    r = wired.put(f"/api/v1/core/verticals/{TYPE_Y}",
                  json={"nav_hidden": ["/commcalc/gp$", "/commcalc/vip", "/commcalc/kpi$"]},
                  headers={"Authorization": SUPER})
    assert r.status_code == 200, r.text
    by_key = {v["key"]: v for v in _payload(wired).json()["verticals"]}
    assert "/commcalc/kpi$" in by_key[TYPE_Y]["nav_hidden"]
    assert by_key[TYPE_X]["nav_hidden"] == []


def test_a_malformed_submodule_entry_is_refused_not_silently_dropped(wired):
    r = wired.put(f"/api/v1/core/verticals/{TYPE_Y}",
                  json={"nav_hidden": ["not a page address"]},
                  headers={"Authorization": SUPER})
    assert r.status_code == 400
