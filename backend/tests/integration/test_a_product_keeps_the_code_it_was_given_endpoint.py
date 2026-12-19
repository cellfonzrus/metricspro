"""Integration (§POS-22): `POST /pos/products` takes the code the caller names — or refuses it.

The unit proof pins the rules. This pins that the ENDPOINT reaches for them, which is the whole
defect: `product_code` was never missing from anybody's head, it was missing from the router's
`PRODUCT_FIELDS` whitelist, so a caller who named 1212 was answered 200 with a different number.
A dropped field answers 200, which is why only a test that looks at the ROW can catch it.

MULTI-TENANT (project rule 2026-10-30). Every case runs for two tenants with different catalogs,
including the per-tenant collision that makes one tenant's free code another's taken one — and the
tenant with an EMPTY catalog, which is what every company looks like on its first day.
"""
import pytest

HOUSE = "00000000-0000-0000-0000-000000000001"     # a catalog with a high ceiling
OTHER = "f4f1c16e-2acf-4221-854a-c29a605754a7"     # its own catalog, its own taken codes
BARE = "99999999-8888-7777-6666-555555555555"      # no products at all
PATH = "/api/v1/pos/products"

PRODUCTS = [
    {"id": "p1", "org_id": HOUSE, "product_code": 8473, "short_name": "Top of the catalog",
     "inventory_type": "standard", "system_category": "Regular", "is_active": True},
    {"id": "p2", "org_id": HOUSE, "product_code": 3721, "short_name": "Bundle 1",
     "inventory_type": "standard", "system_category": "Accessory", "is_active": True},
    {"id": "p3", "org_id": OTHER, "product_code": 1212, "short_name": "Already 1212 here",
     "inventory_type": "standard", "system_category": "Regular", "is_active": True},
]
SYSTEM_CATEGORIES = [
    {"id": f"sc{i}", "org_id": org, "name": name, "is_active": True}
    for i, (org, name) in enumerate(
        [(o, n) for o in (HOUSE, OTHER, BARE) for n in ("Accessory", "Cell Phone", "Regular",
                                                        "Service")])
]


@pytest.fixture
def wired(monkeypatch, fake_supabase, app_module):
    from app.modules.pos import router as pos_router
    monkeypatch.setattr("app.modules.pos.router.get_supabase", lambda: fake_supabase)
    app_module.dependency_overrides[pos_router._require_pos_access] = lambda: None
    monkeypatch.setattr("app.modules.pos.router._caller_ctx",
                        lambda *a, **k: {"super_admin": True, "perms": {}, "role": "admin"})
    fake_supabase.seed("pos.products", PRODUCTS)
    fake_supabase.seed("pos.system_categories", SYSTEM_CATEGORIES)
    yield fake_supabase
    app_module.dependency_overrides.clear()


def _post(api_client, body, org=HOUSE):
    return api_client.post(f"{PATH}?org_id={org}", json=body)


# ── the code the caller names is the code the product gets ────────────────────────────────────────
def test_a_named_code_reaches_the_row(api_client, wired):
    """The owner's own ask: item 1212. A 200 carrying a different number is the old defect."""
    r = _post(api_client, {"short_name": "Phone bundle", "product_code": 1212,
                           "system_category": "Regular"})
    assert r.status_code == 200, r.text
    assert r.json()["product"]["product_code"] == 1212


def test_a_blank_code_is_left_for_the_database_to_number(api_client, wired):
    """Unchanged behaviour: the create path must not start sending a code of its own."""
    r = _post(api_client, {"short_name": "Unnumbered", "system_category": "Regular"})
    assert r.status_code == 200, r.text
    landed = [r for r in wired.rows("pos.products") if r.get("short_name") == "Unnumbered"]
    assert landed, "the product did not land"
    assert "product_code" not in landed[0], \
        "a blank code must not be written — the identity column assigns it"


def test_a_code_that_is_not_a_number_is_refused_before_anything_is_written(api_client, wired):
    before = len(wired.rows("pos.products"))
    r = _post(api_client, {"short_name": "Junk code", "product_code": "twelve-twelve"})
    assert r.status_code == 400
    assert "whole number" in r.json()["detail"]
    assert len(wired.rows("pos.products")) == before, "a refused create must write nothing"


def test_a_code_this_tenant_already_holds_is_refused_and_names_what_holds_it(api_client, wired):
    r = _post(api_client, {"short_name": "Second Bundle 1", "product_code": 3721})
    assert r.status_code == 400
    assert "Bundle 1" in r.json()["detail"]


def test_a_code_above_the_ceiling_is_refused(api_client, wired):
    """The shared identity would reach it later and collide on an unrelated create."""
    r = _post(api_client, {"short_name": "Too high", "product_code": 99999})
    assert r.status_code == 400
    assert "collide" in r.json()["detail"]


# ── per-tenant: one tenant's free code is another's taken one ─────────────────────────────────────
def test_the_same_code_is_free_for_one_tenant_and_taken_for_the_other(api_client, wired):
    assert _post(api_client, {"short_name": "Phone bundle", "product_code": 1212,
                              "system_category": "Regular"}, org=HOUSE).status_code == 200
    refused = _post(api_client, {"short_name": "Phone bundle", "product_code": 1212,
                                 "system_category": "Regular"}, org=OTHER)
    assert refused.status_code == 400
    assert "Already 1212 here" in refused.json()["detail"]


def test_a_tenant_with_an_empty_catalog_is_told_why_it_cannot_name_a_code(api_client,
                                                                         monkeypatch,
                                                                         fake_supabase,
                                                                         app_module):
    """Nothing declared means nothing identified, and the surface says so (owner 2026-10-30)."""
    from app.modules.pos import router as pos_router
    monkeypatch.setattr("app.modules.pos.router.get_supabase", lambda: fake_supabase)
    app_module.dependency_overrides[pos_router._require_pos_access] = lambda: None
    monkeypatch.setattr("app.modules.pos.router._caller_ctx",
                        lambda *a, **k: {"super_admin": True, "perms": {}, "role": "admin"})
    fake_supabase.seed("pos.products", [])
    fake_supabase.seed("pos.system_categories", SYSTEM_CATEGORIES)
    try:
        r = _post(api_client, {"short_name": "First ever", "product_code": 1212}, org=BARE)
        assert r.status_code == 400
        assert "no products yet" in r.json()["detail"]
        # …and with no code named, the same tenant's first product still lands.
        assert _post(api_client, {"short_name": "First ever", "product_code": "",
                                  "system_category": "Regular"}, org=BARE).status_code == 200
    finally:
        app_module.dependency_overrides.clear()


# ── an edit may not renumber ──────────────────────────────────────────────────────────────────────
def test_an_edit_may_not_move_a_products_code(api_client, wired):
    r = api_client.patch(f"{PATH}/p2?org_id={HOUSE}", json={"product_code": 1300})
    assert r.status_code == 400
    assert "cannot be renumbered" in r.json()["detail"]


def test_an_edit_that_round_trips_the_code_it_was_shown_is_allowed(api_client, wired):
    """A form that carries the field back must not be refused for carrying it unchanged."""
    r = api_client.patch(f"{PATH}/p2?org_id={HOUSE}",
                         json={"product_code": 3721, "short_name": "Bundle One"})
    assert r.status_code == 200, r.text
    assert r.json()["product"]["product_code"] == 3721
    assert r.json()["product"]["short_name"] == "Bundle One"
