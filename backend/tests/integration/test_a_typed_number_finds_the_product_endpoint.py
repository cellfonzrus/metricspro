"""Integration (§POS-24): `GET /pos/products?search=<number>` returns the product with that CODE.

The defect, reported from a live register on 2026-12-19: *"the search for 121 returns a sim card
instead of the activation bundle"*. The search matched `short_name`, `full_name` and `upc` and never
`product_code`, and SIM cards carry their ICCID inside their name, so the digits of a catalog number
hit dozens of SIMs and never the product that bears the number. The rows below are shaped like the
real ones (names copied in form, not in brand) so the test fails for the reason production did.

MULTI-TENANT (project rule 2026-10-30): the same question is asked of three tenants with different
catalogs — one where another product's NAME carries the digits, one where it does not, and one whose
only product IS the coded one — and the cross-tenant case proves a code never reaches out of its own
company, which is the whole point of `UNIQUE (org_id, product_code)`.
"""
import pytest

HOUSE = "00000000-0000-0000-0000-000000000001"
OTHER = "f4f1c16e-2acf-4221-854a-c29a605754a7"
LEAN = "854f6d7b-6590-4e4d-88ab-646f560d4f4c"
PATH = "/api/v1/pos/products"


def _row(org, code, name, **kw):
    r = {"id": f"{org[:4]}-{code}", "org_id": org, "product_code": code, "short_name": name,
         "full_name": name, "upc": None, "inventory_type": "standard",
         "system_category": "Regular", "is_active": True, "retail_price": 0, "cost": 0}
    r.update(kw)
    return r


PRODUCTS = [
    # The house catalog: the coded product sits far BELOW the SIMs whose names carry its digits,
    # which is exactly why `order=product_code.desc` buried it.
    _row(HOUSE, 7863, "BM ATT DOP SIM - SIM Card # 890141073346627121 40"),
    _row(HOUSE, 7799, "Unified Dish Wireless Trio eUICC - SIM Card # 89105110011023081214"),
    _row(HOUSE, 3445, "BM TMO DOP SIM v3 - SIM Card # 8901240144766121765F"),
    _row(HOUSE, 1212, "Phone bundle"),
    _row(HOUSE, 1219, "Another numbered item"),
    # Another tenant: same code, its own product, no name carrying the digits.
    _row(OTHER, 1212, "Phone bundle"),
    _row(OTHER, 8473, "Top of this catalog"),
    # A lean catalog whose only coded product IS the one asked for.
    _row(LEAN, 1212, "Phone bundle"),
]


@pytest.fixture
def wired(monkeypatch, fake_supabase, app_module):
    from app.modules.pos import router as pos_router
    monkeypatch.setattr("app.modules.pos.router.get_supabase", lambda: fake_supabase)
    app_module.dependency_overrides[pos_router._require_pos_access] = lambda: None
    monkeypatch.setattr("app.modules.pos.router._caller_ctx",
                        lambda *a, **k: {"super_admin": True, "perms": {}, "role": "admin"})
    fake_supabase.seed("pos.products", PRODUCTS)
    fake_supabase.seed("pos.departments", [])
    fake_supabase.seed("pos.categories", [])
    yield fake_supabase
    app_module.dependency_overrides.clear()


def _search(api_client, term, org=HOUSE, **extra):
    q = "&".join([f"org_id={org}", f"search={term}"] + [f"{k}={v}" for k, v in extra.items()])
    r = api_client.get(f"{PATH}?{q}")
    assert r.status_code == 200, r.text
    return r.json()["products"]


# ── the reported defect ──────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("org", [HOUSE, OTHER, LEAN])
def test_the_exact_code_is_the_first_result_for_every_tenant(api_client, wired, org):
    rows = _search(api_client, "1212", org=org)
    assert rows, "a search for the code returned nothing at all"
    assert rows[0]["product_code"] == 1212
    assert rows[0]["short_name"] == "Phone bundle"


def test_a_partial_code_reaches_the_product_instead_of_the_sim_cards(api_client, wired):
    """The reported search, verbatim: 121."""
    rows = _search(api_client, "121")
    codes = [r["product_code"] for r in rows]
    assert 1212 in codes, "the coded product was not returned at all"
    assert codes[0] == 1212, f"a SIM card still came first: {rows[0]['short_name']!r}"


def test_the_sim_cards_are_still_found_by_their_own_digits(api_client, wired):
    """The code search ADDS a match; it must not take the name match away."""
    names = [r["short_name"] for r in _search(api_client, "121")]
    assert any("SIM" in n for n in names), "the name matches disappeared"


def test_a_long_barcode_is_still_a_name_and_upc_search(api_client, wired):
    """An ICCID typed into the box is not a catalog number — it must behave as it always did."""
    rows = _search(api_client, "89105110011023081214")
    assert [r["product_code"] for r in rows] == [7799]


# ── a code belongs to one company ────────────────────────────────────────────────────────────────
def test_a_code_never_reaches_out_of_its_own_company(api_client, wired):
    for org in (HOUSE, OTHER, LEAN):
        for r in _search(api_client, "1212", org=org):
            assert r["org_id"] == org, "another tenant's product was returned"


def test_a_code_no_tenant_holds_returns_no_coded_row(api_client, wired):
    assert all(r["product_code"] != 9999 for r in _search(api_client, "9999"))


# ── a word search is untouched ───────────────────────────────────────────────────────────────────
def test_a_word_search_still_works(api_client, wired):
    assert [r["product_code"] for r in _search(api_client, "Phone bundle")] == [1212]


def test_no_search_still_lists_the_catalog_newest_first(api_client, wired):
    rows = _search(api_client, "")
    assert [r["product_code"] for r in rows] == [7863, 7799, 3445, 1219, 1212]


# ── a filter in force still narrows a coded search ───────────────────────────────────────────────
def test_a_category_filter_still_excludes_the_coded_product(api_client, wired):
    """The rescue read carries the SAME equality filters: a filter must not be a door around itself."""
    rows = _search(api_client, "1212", system_category="Service")
    assert all(r["product_code"] != 1212 for r in rows), \
        "the coded product came back although the filter excludes it"


# ── the promise holds past the page cap ──────────────────────────────────────────────────────────
def test_the_coded_product_is_found_even_when_the_page_cap_cuts_it_off(api_client, wired,
                                                                      monkeypatch):
    """IF A PRODUCT WITH THAT CODE EXISTS IN THIS COMPANY, A SEARCH FOR THAT NUMBER RETURNS IT.

    The list is ordered `product_code desc` and capped, so in a catalog with thousands of
    higher-numbered name matches a low code could fall off the page and read as "no such product".
    The cap is squeezed here rather than seeding 6,561 rows: the mechanism is the same one.
    """
    from app.modules.pos import product_filters as pf
    monkeypatch.setattr(pf, "LIST_CAP", 2)
    rows = _search(api_client, "1212")
    assert rows[0]["product_code"] == 1212, \
        "the coded product was crowded off the page by higher-numbered name matches"


def test_the_rescue_never_duplicates_a_product_already_on_the_page(api_client, wired):
    codes = [r["product_code"] for r in _search(api_client, "1212")]
    assert codes.count(1212) == 1
