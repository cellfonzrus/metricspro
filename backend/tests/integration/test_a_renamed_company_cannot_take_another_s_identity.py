"""Integration: creating or renaming a company refuses a name or an address another company
already holds, and the sub-tenant lookup refuses an ambiguous one (index §CORE-107).

OWNER DIRECTIVE 2026-12-22. The house tenant was renamed `Cellfonz R Us` -> `Cellular Services`
precisely so the old name could be given to a NEW, separate multi-carrier company in January 2027.
That makes two companies one typo apart, which is why these refusals exist:

  · `POST /core/tenants` derived a slug from the name and asked nobody whether it was taken.
  · `PATCH /core/tenants/{org}` renamed without checking, and could not change the slug at all —
    so a rename left the company findable under the name it no longer has.
  · `commcalc/agency.lookup_sub_tenant` took the FIRST active row matching a slug, on a column with
    no unique index. That lookup links one company as another's sub-agency.

Company names here are FIXTURE DATA about this platform's live tenants — the permitted kind
(CLAUDE.md) — never a vocabulary the code matches on.
"""
import pytest

HOUSE = "00000000-0000-0000-0000-000000000001"
OTHER = "854f6d7b-6590-4e4d-88ab-646f560d4f4c"
SUPER = "Bearer super"


@pytest.fixture
def wired(monkeypatch, fake_supabase):
    """Two live companies — the renamed house tenant, still addressed `cellfonzrus`, and one other —
    with a super-admin login and every reader the endpoints touch on the double."""
    monkeypatch.setattr("app.modules.core.router._uid_from_token",
                        lambda a: "uid-super" if (a or "").strip() == SUPER else None)
    monkeypatch.setattr("app.modules.core.router._memberships",
                        lambda client, uid: [{"org_id": HOUSE, "auth_id": uid, "super_admin": True,
                                              "role": "admin", "is_active": True}] if uid else [])
    for dotted in ("app.modules.core.router.get_supabase", "app.modules.commcalc.agency.get_supabase"):
        monkeypatch.setattr(dotted, lambda: fake_supabase, raising=False)
    monkeypatch.setattr("app.modules.core.router.sb", lambda: fake_supabase, raising=False)

    fake_supabase.seed("storeops.tenants", [
        {"org_id": HOUSE, "name": "Cellular Services", "slug": "cellfonzrus", "is_active": True},
        {"org_id": OTHER, "name": "Luxelink Wireless LLC", "slug": "luxelink-wireless-llc",
         "is_active": True},
    ])
    return fake_supabase


def _tenant(db, org):
    return next(r for r in db.rows("storeops.tenants") if r["org_id"] == org)


# ══ CREATE refuses an identity somebody holds ════════════════════════════════════════════════════
def test_a_new_company_cannot_take_a_name_a_live_company_has(api_client, wired):
    r = api_client.post("/api/v1/core/tenants",
                        json={"name": "Cellular Services", "admin_email": "a@example.test"},
                        headers={"Authorization": SUPER})
    assert r.status_code == 409
    assert "already called" in r.json().get("detail", "")
    assert len(wired.rows("storeops.tenants")) == 2, "nothing was created"


def test_a_new_company_cannot_take_an_address_a_live_company_has(api_client, wired):
    r = api_client.post("/api/v1/core/tenants",
                        json={"name": "Something Else", "slug": "cellfonzrus",
                              "admin_email": "a@example.test"},
                        headers={"Authorization": SUPER})
    assert r.status_code == 409
    assert "already uses the address" in r.json().get("detail", "")


def test_the_old_name_is_free_for_january(api_client, wired, monkeypatch):
    """THE POINT OF THE RENAME. `Cellfonz R Us` is nobody's now, so creating it must go through —
    the refusals above must not have made the vacated name unusable."""
    monkeypatch.setattr("app.modules.core.router._create_or_link_auth",
                        lambda admin, email, pw: ("auth-1", True, None))
    monkeypatch.setattr("app.modules.core.router.get_supabase_admin", lambda: object(), raising=False)
    r = api_client.post("/api/v1/core/tenants",
                        json={"name": "Cellfonz R Us", "admin_email": "new@example.test"},
                        headers={"Authorization": SUPER})
    assert r.status_code == 200, r.text
    made = next(t for t in wired.rows("storeops.tenants") if t["name"] == "Cellfonz R Us")
    assert made["slug"] == "cellfonz-r-us", "its own address, derived in the one home"
    assert made["org_id"] != HOUSE


# ══ RENAME is not RE-IDENTIFYING ═════════════════════════════════════════════════════════════════
def test_a_rename_leaves_the_address_alone(api_client, wired):
    """The slug keys the agency lookup, so a new name must not silently re-point it."""
    r = api_client.patch(f"/api/v1/core/tenants/{HOUSE}", json={"name": "Cellular Services Inc"},
                         headers={"Authorization": SUPER})
    assert r.status_code == 200, r.text
    row = _tenant(wired, HOUSE)
    assert row["name"] == "Cellular Services Inc"
    assert row["slug"] == "cellfonzrus", "unchanged unless asked for by name"


def test_a_rename_cannot_take_another_company_s_name(api_client, wired):
    r = api_client.patch(f"/api/v1/core/tenants/{HOUSE}", json={"name": "Luxelink Wireless LLC"},
                         headers={"Authorization": SUPER})
    assert r.status_code == 409
    assert _tenant(wired, HOUSE)["name"] == "Cellular Services", "not written"


def test_a_company_may_be_saved_under_its_own_name(api_client, wired):
    """Excluding the row from its own collision check is the difference between a guard and a
    deadlock: re-saving the same name must still work."""
    r = api_client.patch(f"/api/v1/core/tenants/{HOUSE}", json={"name": "Cellular Services"},
                         headers={"Authorization": SUPER})
    assert r.status_code == 200, r.text


def test_the_address_can_be_changed_deliberately_and_is_folded(api_client, wired):
    r = api_client.patch(f"/api/v1/core/tenants/{HOUSE}", json={"slug": "Cellular Services"},
                         headers={"Authorization": SUPER})
    assert r.status_code == 200, r.text
    assert _tenant(wired, HOUSE)["slug"] == "cellular-services"


def test_the_address_cannot_be_changed_to_one_in_use(api_client, wired):
    r = api_client.patch(f"/api/v1/core/tenants/{HOUSE}", json={"slug": "luxelink-wireless-llc"},
                         headers={"Authorization": SUPER})
    assert r.status_code == 409
    assert _tenant(wired, HOUSE)["slug"] == "cellfonzrus"


def test_the_address_cannot_be_blanked(api_client, wired):
    r = api_client.patch(f"/api/v1/core/tenants/{HOUSE}", json={"slug": "   "},
                         headers={"Authorization": SUPER})
    assert r.status_code == 400
    assert _tenant(wired, HOUSE)["slug"] == "cellfonzrus"


def test_a_stranger_cannot_rename_a_company(api_client, wired):
    """The gate is unchanged and still first: no token, no rename."""
    r = api_client.patch(f"/api/v1/core/tenants/{HOUSE}", json={"name": "Whatever"})
    assert r.status_code in (401, 403)
    assert _tenant(wired, HOUSE)["name"] == "Cellular Services"


# ══ the LOOKUP refuses an ambiguous identity ══════════════════════════════════════════════════════
def test_an_ambiguous_slug_resolves_to_no_company(wired):
    """THE DEFECT. Two rows answering to one slug used to resolve to whichever came back first —
    and this lookup is the door to a cross-org roster pull."""
    from app.modules.commcalc import agency
    wired.seed("storeops.tenants", wired.rows("storeops.tenants") + [
        {"org_id": "ffffffff-0000-0000-0000-00000000000f", "name": "Cellfonz R Us",
         "slug": "cellfonzrus", "is_active": True}])
    out = agency.lookup_sub_tenant(wired, OTHER, "cellfonzrus")
    assert out == {"ok": True, "tenant": None}, "refused, and reads exactly like a miss"


def test_an_unambiguous_slug_still_resolves(wired):
    from app.modules.commcalc import agency
    out = agency.lookup_sub_tenant(wired, OTHER, "cellfonzrus")
    assert (out.get("tenant") or {}).get("org_id") == HOUSE
    assert (out.get("tenant") or {}).get("name") == "Cellular Services"
