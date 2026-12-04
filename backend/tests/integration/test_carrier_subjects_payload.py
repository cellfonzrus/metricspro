"""Integration: the super admin's grid can see WHICH CARRIERS are subjects, through the REAL app (§CORE-69).

OWNER (2026-12-04): *"in teh super admin when setting up teh tenants individually for the specifica carrier,
we should have perminssions liekwe set up 2 categories as wireless and ups it shoudl also have verizon ,
boost cricket, total and whatever the user adds to allow them the reports or uploads they need or even
reporting , make it like we did for roles / config and ups and wireless"*.

The carrier VOCABULARY is derived in the one frontend home (`tenant-type-surface.carrierSubjects`, proven by
`frontend/src/lib/__tests__/tenant-type-carriers.test.ts`). This pins what a REAL request lands on:

  · a non-super-admin cannot read the cross-company carrier list AT ALL — it spans tenants;
  · the payload carries the carrier rows the companies declare, so "whatever the user adds" needs no
    vocabulary table and no second list;
  · it carries NO org id and no other company column — a carrier name is the only cross-tenant fact the
    grid needs, and a super-admin screen is still not a licence to ship the rest;
  · the existing scopes (`applies_to_carrier` / `applies_to_vertical`) are on the same payload, so the grid
    reads one answer rather than joining two screens;
  · the write still goes through the ONE existing writer, and a write for one carrier moves that carrier only.
"""
import pytest

ORG_A = "11111111-1111-1111-1111-111111111111"
ORG_B = "22222222-2222-2222-2222-222222222222"
HOUSE = "00000000-0000-0000-0000-000000000001"
SUPER, PLAIN = "Bearer super", "Bearer plain"
UID = {SUPER: "uid-super", PLAIN: "uid-plain"}

CAR_1, CAR_2 = "carone", "cartwo"


@pytest.fixture
def wired(monkeypatch, fake_supabase):
    """One super admin, one ordinary admin, two companies declaring one carrier each, two house kinds."""
    for mod in ("app.modules.commcalc.setup_router", "app.modules.core.router"):
        monkeypatch.setattr(f"{mod}._uid_from_token", lambda a: UID.get((a or "").strip()), raising=False)
        monkeypatch.setattr(f"{mod}._memberships",
                            lambda client, uid: [
                                {"org_id": ORG_A, "auth_id": uid, "super_admin": uid == "uid-super",
                                 "role": "admin", "is_active": True}], raising=False)
        monkeypatch.setattr(f"{mod}.sb", lambda: fake_supabase, raising=False)
    for dotted in ("app.modules.commcalc.report_kinds.get_supabase",
                   "app.modules.core.entitlements.get_supabase"):
        monkeypatch.setattr(dotted, lambda: fake_supabase, raising=False)

    fake_supabase.seed("storeops.tenants", [
        {"org_id": ORG_A, "name": "Company A", "is_active": True, "vertical": None},
        {"org_id": ORG_B, "name": "Company B", "is_active": True, "vertical": None}])
    # The carrier rows the companies declare — the only place a carrier is named. One has NO CODE, the
    # shape live data actually holds (measured 2026-12-04), so the fallback to the name is exercised.
    fake_supabase.seed("commcalc.carrier", [
        {"org_id": ORG_A, "code": CAR_1, "name": "Car One", "is_default": True},
        {"org_id": ORG_B, "code": None, "name": "Car Two", "is_default": True}])
    fake_supabase.seed("commcalc.report_kind", [
        {"org_id": HOUSE, "key": "k_one", "label": "Kind One", "sort_order": 10, "is_active": True,
         "applies_to_carrier": [CAR_1], "applies_to_pos": [], "applies_to_vertical": [],
         "landing": "carrier_report", "defined_by": "house"},
        {"org_id": HOUSE, "key": "k_any", "label": "Kind Any", "sort_order": 20, "is_active": True,
         "applies_to_carrier": [], "applies_to_pos": [], "applies_to_vertical": [],
         "landing": "carrier_report", "defined_by": "house"}])
    from app.main import app
    from fastapi.testclient import TestClient
    return TestClient(app)


def _payload(client, auth=SUPER):
    return client.get("/api/v1/commcalc/report-kinds/house", headers={"Authorization": auth})


# ── authority ─────────────────────────────────────────────────────────────────────────────────────
def test_only_a_super_admin_may_read_the_carrier_subjects(wired):
    assert _payload(wired, PLAIN).status_code in (401, 403)
    assert _payload(wired, "").status_code in (401, 403)


# ── the payload the grid needs ────────────────────────────────────────────────────────────────────
def test_the_payload_carries_the_carriers_the_companies_declare(wired):
    body = _payload(wired).json()
    assert "carriers" in body, "the grid cannot show a carrier column it is never told about"
    pairs = {(c.get("code"), c.get("name")) for c in body["carriers"]}
    assert (CAR_1, "Car One") in pairs
    assert (None, "Car Two") in pairs, "a carrier row with no code must still reach the grid by its name"


def test_the_carrier_list_carries_no_company_identity(wired):
    """A super-admin screen is not a licence to ship every cross-tenant column. The grid needs the
    carrier vocabulary, not who runs it."""
    for c in _payload(wired).json()["carriers"]:
        assert set(c) <= {"code", "name"}, f"unexpected cross-tenant field: {sorted(set(c) - {'code', 'name'})}"


def test_the_same_payload_carries_each_kind_scope(wired):
    body = _payload(wired).json()
    scopes = {k["key"]: k["applies_to_carrier"] for k in body["kinds"]}
    assert scopes["k_one"] == [CAR_1]
    assert scopes["k_any"] == []            # every carrier


def test_a_duplicate_carrier_across_companies_is_not_two_subjects(wired, fake_supabase):
    fake_supabase.seed("commcalc.carrier", [
        {"org_id": ORG_A, "code": CAR_1, "name": "Car One", "is_default": True},
        {"org_id": ORG_B, "code": CAR_1, "name": "Car One", "is_default": True}])
    codes = [c.get("code") for c in _payload(wired).json()["carriers"]]
    assert codes.count(CAR_1) == 1, "the payload must de-duplicate, not make one carrier two columns"


# ── the write still goes through the one existing writer ──────────────────────────────────────────
def test_excluding_a_carrier_from_one_kind_leaves_the_other_kind_untouched(wired):
    r = wired.put("/api/v1/commcalc/report-kinds/house/k_one",
                  json={"applies_to_carrier": [CAR_2]}, headers={"Authorization": SUPER})
    assert r.status_code == 200, r.text
    scopes = {k["key"]: k["applies_to_carrier"] for k in _payload(wired).json()["kinds"]}
    assert scopes["k_one"] == [CAR_2]
    assert scopes["k_any"] == []


def test_only_a_super_admin_may_write_a_carrier_scope(wired):
    r = wired.put("/api/v1/commcalc/report-kinds/house/k_one",
                  json={"applies_to_carrier": [CAR_2]}, headers={"Authorization": PLAIN})
    assert r.status_code in (401, 403)
