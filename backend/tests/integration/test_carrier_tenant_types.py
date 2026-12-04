"""Integration: MODULES AND PAGES per CARRIER, through the REAL app (§CORE-69, mig 1145).

OWNER (2026-12-04): *"in teh super admin when setting up teh tenants individually for the specifica carrier,
we should have perminssions liekwe set up 2 categories as wireless and ups it shoudl also have verizon ,
boost cricket, total and whatever the user adds to allow them the reports or uploads they need or even
reporting , make it like we did for roles / config and ups and wireless"*. Asked whether a carrier should
decide only reports and uploads or modules and pages as well, the owner chose modules and pages as well.

The pure rules are proven DB-free by `backend/harness_carrier_tenant_types.py`. This pins what a REAL
request lands on:

  · a non-super-admin can neither read nor write the carrier assignment AT ALL — it spans tenants;
  · the payload carries the carriers the companies declare, each with whether it is CONFIGURED, so the
    screen can show a carrier nobody has set up without pretending it hides something;
  · a module kept from a carrier is not enabled for a tenant on that carrier — and IS still enabled for
    a tenant on another carrier, which is the defect class this work exists to close;
  · the carrier's hidden pages reach the tenant through the SAME `nav_hidden` the business type uses, so
    no frontend gate learns a new question;
  · the SINGLE-CARRIER rule holds through the real endpoint: a tenant declaring two carriers loses no
    page, and the payload says the answer is ambiguous rather than leaving an empty list to read as "none";
  · a write for one carrier moves that carrier only, and a scope covering every carrier collapses back.
"""
import pytest

ORG_A = "11111111-1111-1111-1111-111111111111"
ORG_B = "22222222-2222-2222-2222-222222222222"
SUPER, PLAIN = "Bearer super", "Bearer plain"
UID = {SUPER: "uid-super", PLAIN: "uid-plain"}

TYPE_X = "type_x"
CAR_1, CAR_2 = "carone", "cartwo"


@pytest.fixture
def wired(monkeypatch, fake_supabase):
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
        {"org_id": ORG_A, "name": "Company A", "is_active": True, "vertical": TYPE_X},
        {"org_id": ORG_B, "name": "Company B", "is_active": True, "vertical": TYPE_X}])
    fake_supabase.seed("core.tenant_vertical", [
        {"key": TYPE_X, "label": "Type X", "is_default": True, "uses_carriers": True,
         "nav_hidden": ["/type/only$"], "closing_hidden": [], "sort_order": 10, "is_active": True}])
    fake_supabase.seed("core.module_catalog", [
        {"key": "m_any", "label": "Any", "sort_order": 10,
         "applies_to_vertical": [], "applies_to_carrier": []},
        {"key": "m_car", "label": "One carrier", "sort_order": 20,
         "applies_to_vertical": [], "applies_to_carrier": [CAR_1]}])
    # The carrier VOCABULARY is what the companies declare — no seed table for it.
    fake_supabase.seed("commcalc.carrier", [
        {"org_id": ORG_A, "code": CAR_1, "name": "Car One", "is_default": True},
        {"org_id": ORG_B, "code": CAR_2, "name": "Car Two", "is_default": True}])
    fake_supabase.seed("core.carrier_surface", [
        {"key": CAR_1, "label": "Car One", "nav_hidden": ["/carrier/only$"],
         "is_active": True, "sort_order": 10}])
    from app.main import app
    from fastapi.testclient import TestClient
    return TestClient(app)


def _admin(client, auth=SUPER):
    return client.get("/api/v1/core/verticals/admin", headers={"Authorization": auth})


# ── authority ─────────────────────────────────────────────────────────────────────────────────────
def test_only_a_super_admin_may_write_a_module_carrier_scope(wired):
    r = wired.put("/api/v1/core/module-carriers/m_any",
                  json={"carrier": CAR_1, "include": False}, headers={"Authorization": PLAIN})
    assert r.status_code in (401, 403)


def test_only_a_super_admin_may_write_a_carrier_page_list(wired):
    r = wired.put(f"/api/v1/core/carrier-surfaces/{CAR_1}",
                  json={"nav_hidden": ["/x$"]}, headers={"Authorization": PLAIN})
    assert r.status_code in (401, 403)


# ── the payload the grid needs ────────────────────────────────────────────────────────────────────
def test_the_payload_carries_every_declared_carrier_as_a_subject(wired):
    body = _admin(wired).json()
    by_key = {c["key"]: c for c in body["carriers"]}
    assert set(by_key) == {CAR_1, CAR_2}
    assert by_key[CAR_1]["declared_by"] == 1 and by_key[CAR_2]["declared_by"] == 1


def test_the_payload_says_which_carriers_are_configured(wired):
    by_key = {c["key"]: c for c in _admin(wired).json()["carriers"]}
    assert by_key[CAR_1]["configured"] is True
    assert by_key[CAR_2]["configured"] is False, "a carrier nobody set up must not look configured"


def test_the_payload_says_whether_the_carrier_page_lists_could_be_read(wired, fake_supabase):
    assert _admin(wired).json()["carrier_registry_ready"] is True


def test_the_payload_reports_each_module_carrier_scope(wired):
    scopes = {m["key"]: m["applies_to_carrier"] for m in _admin(wired).json()["modules"]}
    assert scopes["m_any"] == []            # every carrier
    assert scopes["m_car"] == [CAR_1]       # one carrier only


# ── the gate: one carrier's answer is never another's ─────────────────────────────────────────────
def test_a_module_kept_from_a_carrier_is_not_enabled_for_a_tenant_on_it(wired):
    from app.modules.core import verticals as V
    from app.modules.core.router import sb
    client = sb()
    assert V.module_applies_to_tenant(client, ORG_A, "m_car") is True    # Company A is on CAR_1
    assert V.module_applies_to_tenant(client, ORG_B, "m_car") is False   # Company B is on CAR_2
    assert V.module_applies_to_tenant(client, ORG_B, "m_any") is True


def test_the_carrier_hidden_pages_ride_the_same_nav_hidden_the_type_uses(wired):
    from app.modules.core import verticals as V
    from app.modules.core.router import sb
    me_a = V.me_payload(sb(), ORG_A)
    assert "/type/only$" in me_a["nav_hidden"], "the business type's own list must survive"
    assert "/carrier/only$" in me_a["nav_hidden"], "the carrier's list must reach the same field"
    assert me_a["carrier"]["key"] == CAR_1 and me_a["carrier"]["source"] == "single_carrier"


def test_a_tenant_on_an_unconfigured_carrier_loses_no_page(wired):
    from app.modules.core import verticals as V
    from app.modules.core.router import sb
    me_b = V.me_payload(sb(), ORG_B)
    assert "/carrier/only$" not in me_b["nav_hidden"]
    assert me_b["nav_hidden"] == ["/type/only$"]


def test_two_declared_carriers_subtract_nothing_and_say_so(wired, fake_supabase):
    """The SINGLE-CARRIER rule through the real reader: no honest combination exists, so the platform
    withholds nothing and the payload says the answer is ambiguous."""
    fake_supabase.seed("commcalc.carrier", [
        {"org_id": ORG_A, "code": CAR_1, "name": "Car One", "is_default": True},
        {"org_id": ORG_A, "code": CAR_2, "name": "Car Two", "is_default": False}])
    from app.modules.core import verticals as V
    from app.modules.core.router import sb
    me = V.me_payload(sb(), ORG_A)
    assert "/carrier/only$" not in me["nav_hidden"]
    assert me["carrier"]["source"] == "ambiguous"
    assert sorted(me["carrier"]["declared"]) == [CAR_1, CAR_2]


# ── the writers ───────────────────────────────────────────────────────────────────────────────────
def test_excluding_a_module_from_one_carrier_leaves_the_other_carrier_holding_it(wired):
    r = wired.put("/api/v1/core/module-carriers/m_any",
                  json={"carrier": CAR_2, "include": False}, headers={"Authorization": SUPER})
    assert r.status_code == 200, r.text
    assert r.json()["applies_to_carrier"] == [CAR_1]


def test_including_a_module_for_every_carrier_collapses_back_to_every_carrier(wired):
    r = wired.put("/api/v1/core/module-carriers/m_car",
                  json={"carrier": CAR_2, "include": True}, headers={"Authorization": SUPER})
    assert r.status_code == 200, r.text
    assert r.json()["applies_to_carrier"] == []


def test_an_unknown_module_is_refused_on_the_carrier_axis(wired):
    r = wired.put("/api/v1/core/module-carriers/not_a_module",
                  json={"carrier": CAR_1, "include": False}, headers={"Authorization": SUPER})
    assert r.status_code == 404


def test_an_undeclared_carrier_is_refused(wired):
    r = wired.put("/api/v1/core/module-carriers/m_any",
                  json={"carrier": "no_such_carrier", "include": False}, headers={"Authorization": SUPER})
    assert r.status_code == 400


def test_hiding_a_page_for_one_carrier_writes_only_that_carrier(wired):
    r = wired.put(f"/api/v1/core/carrier-surfaces/{CAR_1}",
                  json={"nav_hidden": ["/carrier/only$", "/carrier/extra$"]},
                  headers={"Authorization": SUPER})
    assert r.status_code == 200, r.text
    by_key = {c["key"]: c for c in _admin(wired).json()["carriers"]}
    assert "/carrier/extra$" in by_key[CAR_1]["nav_hidden"]
    assert by_key[CAR_2]["nav_hidden"] == []


def test_a_carrier_page_list_may_be_written_before_any_company_runs_that_carrier(wired):
    r = wired.put(f"/api/v1/core/carrier-surfaces/{CAR_2}",
                  json={"nav_hidden": ["/carrier/two$"]}, headers={"Authorization": SUPER})
    assert r.status_code == 200, r.text
    by_key = {c["key"]: c for c in _admin(wired).json()["carriers"]}
    assert by_key[CAR_2]["configured"] is True


def test_a_malformed_page_entry_is_refused_not_silently_dropped(wired):
    r = wired.put(f"/api/v1/core/carrier-surfaces/{CAR_1}",
                  json={"nav_hidden": ["not a page address"]}, headers={"Authorization": SUPER})
    assert r.status_code == 400


# ── THE SIBLING, found by this change's own caller sweep ──────────────────────────────────────────
def test_the_entitlement_gate_itself_honours_the_carrier_axis(wired):
    """`effective_modules_by_rule` is what `require_module` enforces and what `tenant_modules` is
    synced from. It asked `hidden_modules` for the BUSINESS TYPE alone, so a module a super admin kept
    from a carrier would still have been entitled — half the decision enforced, which is the
    written-registry-with-un-wired-callers defect CLAUDE.md records happening three times."""
    from app.modules.core import entitlements as E
    from app.modules.core.router import sb
    client = sb()
    assert "m_car" in E.effective_modules_by_rule(client, ORG_A)      # Company A is on CAR_1
    assert "m_car" not in E.effective_modules_by_rule(client, ORG_B)  # Company B is on CAR_2
    assert "m_any" in E.effective_modules_by_rule(client, ORG_B)
