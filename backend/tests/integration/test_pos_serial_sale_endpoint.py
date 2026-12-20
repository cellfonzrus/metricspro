"""Integration: a serial is a fact about WHICH UNIT, and the checkout now asks it (index §POS-26).

OWNER ASK 2026-12-19, verbatim: *"when an item is set up with the option of a serial , then it should
give the option of scanning the imei number while making a sale … everytime a sale is made and the item
is not in the inventory then the sales rep willhave to first receive then sell, the sale in the mean
time will be suspended fo the employee to come back and do it … in case the sales rep just makes that
receipt where the imei is in the system but the code of that item is used it should be flagged the
sales rep told not to make that sale an offered the product which was related to that imei"*.

Real routing, the real router bodies, the real one home — over the in-memory database double, with
conftest blocking every outbound socket. There is no staging Supabase, so "integration" here means the
app, not a real database (docs/TESTING.md).

WHAT THESE COVER THAT THE UNIT TESTS CANNOT. `tests/unit/test_pos_serial_sale.py` hands
`serial_sale.verdict` a product row, a scan and a unit directly. It cannot see whether the ENDPOINTS
go and READ those three things — which is the entire defect: mig 725's trigger knew how to move a unit
and never asked which unit the line named. So these drive the real endpoints and assert

  * `POST /pos/sales/checkout` REFUSES a cart the gate refuses, with the one home's own sentence;
  * the refusal names the product the IMEI really is, and says whether to suspend;
  * a tenant that has declared nothing rings exactly what it rings today — byte-identical;
  * the admin's per-item opt-out is honoured even while the company tracks;
  * `GET /pos/inventory/by-serial` pulls the item a scan names and asks the store bound (§POS-21);
  * the pre-flight and the checkout agree, because they dereference ONE shared read.

MULTI-TENANT (project rule, 2026-10-30). Three orgs with DIFFERENT declarations: one that does not
track at all, one that tracks, and one that tracks but exempted the item. A fixture where every tenant
declares the same thing cannot see a declaration leak.
"""
import pytest

TRACK = "track_serial_numbers"

OFF = "00000000-0000-0000-0000-000000000001"       # declares nothing — today's behaviour
ON = "11111111-2222-3333-4444-555555555555"        # tracks every unit
EXEMPT = "99999999-8888-7777-6666-555555555555"    # tracks, but this item is the admin's exception
ORGS = (OFF, ON, EXEMPT)

CHECK = "/api/v1/pos/sales/serial-check"
CHECKOUT = "/api/v1/pos/sales/checkout"
BY_SERIAL = "/api/v1/pos/inventory/by-serial"

STORE = {OFF: "B-1115", ON: "L-01", EXEMPT: "V-01"}
#: A short DISTINCT key per tenant. Deriving one from the uuid's tail collided for two of these orgs
#: in the §POS-23 fixture and silently double-counted one tenant's rows into another's answer — the
#: exact cross-tenant confusion these tests exist to catch, found in the fixture first.
TAG = {OFF: "of", ON: "on", EXEMPT: "ex"}

PHONE = {org: f"p-phone-{TAG[org]}" for org in ORGS}
OTHER = {org: f"p-other-{TAG[org]}" for org in ORGS}
CASE = {org: f"p-case-{TAG[org]}" for org in ORGS}

ON_HAND = {org: f"3569380356438{i:02d}" for i, org in enumerate(ORGS)}      # a live unit of PHONE
FOREIGN = {org: f"3569380356439{i:02d}" for i, org in enumerate(ORGS)}     # a live unit of OTHER
SOLD = {org: f"3569380356440{i:02d}" for i, org in enumerate(ORGS)}        # a unit already sold
NOWHERE = "999999999999999"                                                # in nobody's inventory

SETTINGS = [{"org_id": ON, "store_code": None, "key": TRACK, "value": True},
            {"org_id": EXEMPT, "store_code": None, "key": TRACK, "value": True}]

PRODUCTS = []
for _o in ORGS:
    PRODUCTS += [
        {"id": PHONE[_o], "org_id": _o, "short_name": "A17 128GB", "inventory_type": "serial",
         "serial_exempt": _o == EXEMPT},
        {"id": OTHER[_o], "org_id": _o, "short_name": "A17 256GB", "inventory_type": "serial",
         "serial_exempt": False},
        {"id": CASE[_o], "org_id": _o, "short_name": "Clear case", "inventory_type": "standard",
         "serial_exempt": False},
    ]

UNITS = []
for _o in ORGS:
    UNITS += [
        {"id": f"u-hand-{TAG[_o]}", "org_id": _o, "serial_number": ON_HAND[_o],
         "imei": ON_HAND[_o], "product_id": PHONE[_o], "status": "in_stock",
         "store_code": STORE[_o]},
        {"id": f"u-foreign-{TAG[_o]}", "org_id": _o, "serial_number": FOREIGN[_o],
         "imei": FOREIGN[_o], "product_id": OTHER[_o], "status": "in_stock",
         "store_code": STORE[_o]},
        {"id": f"u-sold-{TAG[_o]}", "org_id": _o, "serial_number": SOLD[_o], "imei": SOLD[_o],
         "product_id": PHONE[_o], "status": "sold", "store_code": STORE[_o]},
    ]


@pytest.fixture
def wired(monkeypatch, fake_supabase, app_module):
    """Every POS read pointed at the double and the sign-in gate lifted, with a recorder in place of
    `pos.checkout`. That RPC is plpgsql and mig 1175 proves its own half; what is under test here is
    whether the gate lets a cart REACH it."""
    from app.modules.pos import router as pos_router
    monkeypatch.setattr("app.modules.pos.router.get_supabase", lambda: fake_supabase)
    app_module.dependency_overrides[pos_router._require_pos_access] = lambda: None
    monkeypatch.setattr("app.modules.pos.router._caller_ctx",
                        lambda *a, **k: {"super_admin": True, "perms": {}, "role": "admin"})
    monkeypatch.setattr("app.modules.pos.router._caller_employee", lambda *a, **k: "E240")
    monkeypatch.setattr("app.modules.pos.router._caller_store_keyset", lambda *a, **k: None)
    # WHICH STORE IS THIS SALE FOR (§POS-14) runs BEFORE the serial gate and refuses a store the
    # caller cannot ring at, so every org under test needs its own store on the roster. Seeded per
    # org so a tenant case cannot pass by borrowing another tenant's store.
    fake_supabase.seed("storeops.stores", [
        {"id": f"s-{TAG[org]}", "org_id": org, "store_code": STORE[org],
         "address": "1 Example Ave", "market": "Brooklyn", "is_active": True} for org in ORGS])
    monkeypatch.setattr("app.modules.pos.router._caller_login_store", lambda *a, **k: "")
    fake_supabase.seed("pos.pos_settings", SETTINGS)
    fake_supabase.seed("pos.products", PRODUCTS)
    fake_supabase.seed("pos.inventory_serial", UNITS)
    rung = []
    fake_supabase.seed_rpc("pos.checkout",
                           lambda params: (rung.append(params) or
                                           {"sale": {"id": "new-sale"}, "items": [], "payments": []}))
    fake_supabase.rung = rung
    yield fake_supabase
    app_module.dependency_overrides.clear()


def line(org, product=None, serial=""):
    return {"product_id": product or PHONE[org], "serial_number": serial, "qty": 1,
            "unit_price": 100.0, "description": "A17 128GB"}


def ring(api_client, org, items, store=None):
    return api_client.post(CHECKOUT, json={
        "sale": {"store_code": store or STORE[org], "total": 100.0},
        "items": items, "payments": [{"payment_method": "cash", "amount": 100.0}]},
        params={"org_id": org})


def preflight(api_client, org, items, store=None):
    r = api_client.post(CHECK, json={"store_code": store or STORE[org], "items": items},
                        params={"org_id": org})
    assert r.status_code == 200, r.text
    return r.json()


# ── the routes exist where they are documented ────────────────────────────────────────────────────
def test_the_new_routes_are_registered(app_module):
    from app.core.path_redact import route_templates
    served = set(route_templates(app_module))
    assert CHECK in served and BY_SERIAL in served


# ── §A. a tenant that declared nothing rings exactly what it rings today ───────────────────────────
def test_A1_an_org_that_does_not_track_sells_a_serial_that_is_in_nobody_s_inventory(wired, api_client):
    """★ NO LOCKOUT ★ and the owner's own scoping: Boost and Total run this as a secondary system."""
    r = ring(api_client, OFF, [line(OFF, serial=NOWHERE)])
    assert r.status_code == 200, r.text
    assert len(wired.rung) == 1


def test_A2_an_org_that_does_not_track_sells_a_serial_belonging_to_another_product(wired, api_client):
    r = ring(api_client, OFF, [line(OFF, serial=FOREIGN[OFF])])
    assert r.status_code == 200, r.text


def test_A3_an_org_that_does_not_track_sells_a_serial_product_with_no_serial_at_all(wired, api_client):
    r = ring(api_client, OFF, [line(OFF)])
    assert r.status_code == 200, r.text


def test_A4_its_preflight_says_so_rather_than_staying_silent(wired, api_client):
    body = preflight(api_client, OFF, [line(OFF, serial=NOWHERE)])
    assert body["tracks_serials"] is False
    assert body["blocked"] is False


# ── §B. the four refusals, on the org that asked for tracking ─────────────────────────────────────
def test_B1_a_tracked_item_with_no_serial_is_refused(wired, api_client):
    r = ring(api_client, ON, [line(ON)])
    assert r.status_code == 400
    d = r.json()["detail"]
    assert d["code"] == "serial_blocked"
    assert d["reasons"][0]["verdict"] == "serial_required"
    assert wired.rung == []          # nothing reached the money path


def test_B2_a_serial_in_inventory_under_another_product_is_refused_and_NAMES_it(wired, api_client):
    """★ THE OWNER'S CASE — 'offered the product which was related to that imei'."""
    r = ring(api_client, ON, [line(ON, serial=FOREIGN[ON])])
    assert r.status_code == 400
    d = r.json()["detail"]
    assert d["reasons"][0]["verdict"] == "wrong_product"
    assert d["reasons"][0]["offer_product_id"] == OTHER[ON]
    assert "A17 256GB" in d["message"]
    assert wired.rung == []


def test_B3_a_serial_in_nobody_s_inventory_suspends_the_sale_to_be_received_first(wired, api_client):
    """★ 'the sale in the mean time will be suspended fo the employee to come back and do it'."""
    r = ring(api_client, ON, [line(ON, serial=NOWHERE)])
    assert r.status_code == 400
    d = r.json()["detail"]
    assert d["reasons"][0]["verdict"] == "receive_first"
    assert d["suspend"] is True
    assert d["reasons"][0]["receive"] == {"product_id": PHONE[ON], "serial_number": NOWHERE}


def test_B4_a_unit_already_sold_is_refused_and_not_offered_for_receiving(wired, api_client):
    r = ring(api_client, ON, [line(ON, serial=SOLD[ON])])
    assert r.status_code == 400
    d = r.json()["detail"]
    assert d["reasons"][0]["verdict"] == "not_on_hand"
    assert d["suspend"] is False
    assert d["reasons"][0]["receive"] is None


def test_B5_a_live_unit_of_this_product_sells(wired, api_client):
    r = ring(api_client, ON, [line(ON, serial=ON_HAND[ON])])
    assert r.status_code == 200, r.text
    assert len(wired.rung) == 1


def test_B6_a_standard_line_beside_a_good_serial_line_does_not_block_the_sale(wired, api_client):
    r = ring(api_client, ON, [line(ON, serial=ON_HAND[ON]), line(ON, product=CASE[ON])])
    assert r.status_code == 200, r.text


def test_B7_one_serial_may_not_be_rung_twice_on_one_sale(wired, api_client):
    r = ring(api_client, ON, [line(ON, serial=ON_HAND[ON]), line(ON, serial=ON_HAND[ON])])
    assert r.status_code == 400
    assert [x["verdict"] for x in r.json()["detail"]["reasons"]] == ["duplicate_in_cart"]


# ── §C. the admin's per-item opt-out, the owner's own exception ────────────────────────────────────
def test_C1_an_exempt_item_sells_with_no_serial_even_though_the_company_tracks(wired, api_client):
    """*"the admin should be able to make a specific item to not be tracked even if the company says
    serial tracking, this is to give a receipt to the customer"*."""
    r = ring(api_client, EXEMPT, [line(EXEMPT)])
    assert r.status_code == 200, r.text


def test_C2_the_exemption_is_per_ITEM_not_per_company(wired, api_client):
    """The same tenant's NON-exempt item is still asked about — or the opt-out would be a switch."""
    r = ring(api_client, EXEMPT, [line(EXEMPT, product=OTHER[EXEMPT])])
    assert r.status_code == 400
    assert r.json()["detail"]["reasons"][0]["verdict"] == "serial_required"


def test_C3_one_tenant_s_exemption_does_not_reach_another(wired, api_client):
    """The leak this fixture exists to catch: ON's phone is the same shape as EXEMPT's."""
    r = ring(api_client, ON, [line(ON)])
    assert r.status_code == 400


# ── §D. the pre-flight and the checkout are ONE answer ────────────────────────────────────────────
@pytest.mark.parametrize("serial,expected", [
    ("", "serial_required"), (NOWHERE, "receive_first"),
])
def test_D1_the_preflight_gives_the_same_verdict_the_checkout_enforces(wired, api_client, serial,
                                                                      expected):
    body = preflight(api_client, ON, [line(ON, serial=serial)])
    assert body["lines"][0]["verdict"] == expected
    r = ring(api_client, ON, [line(ON, serial=serial)])
    assert r.json()["detail"]["reasons"][0]["verdict"] == expected


def test_D2_the_preflight_writes_nothing(wired, api_client):
    preflight(api_client, ON, [line(ON, serial=ON_HAND[ON])])
    assert wired.rung == []


def test_D3_the_preflight_says_whether_the_cart_should_be_held(wired, api_client):
    body = preflight(api_client, ON, [line(ON, serial=NOWHERE)])
    assert body["suspend"] is True and body["blocked"] is True
    assert body["message"]


# ── §E. scan to pull ──────────────────────────────────────────────────────────────────────────────
def test_E1_a_scan_names_the_item_it_belongs_to(wired, api_client):
    """*"if the sales person just scans the imei or the sim number then the related item will be
    pulled and updated in the register"*."""
    r = api_client.get(BY_SERIAL, params={"org_id": ON, "serial": ON_HAND[ON]})
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["found"] is True and b["sellable"] is True
    assert b["product"]["id"] == PHONE[ON]
    assert "A17 128GB" in b["message"]


def test_E2_a_scan_nobody_received_is_an_honest_absence_not_an_error(wired, api_client):
    r = api_client.get(BY_SERIAL, params={"org_id": ON, "serial": NOWHERE})
    assert r.status_code == 200
    assert r.json()["found"] is False and r.json()["unit"] is None


def test_E3_a_sold_unit_is_found_and_reported_unsellable(wired, api_client):
    b = api_client.get(BY_SERIAL, params={"org_id": ON, "serial": SOLD[ON]}).json()
    assert b["found"] is True and b["sellable"] is False


def test_E4_a_scan_is_matched_on_the_imei_column_too(wired, api_client):
    b = api_client.get(BY_SERIAL, params={"org_id": ON, "serial": f"  {ON_HAND[ON]}  "}).json()
    assert b["found"] is True


def test_E5_an_id_no_column_can_hold_is_an_absence_and_not_a_masked_500(wired, api_client):
    """§CORE-71: a gate that cannot answer is not a gate."""
    for junk in ("123", "' or 1=1--"):
        r = api_client.get(BY_SERIAL, params={"org_id": ON, "serial": junk})
        assert r.status_code == 200, (junk, r.text)
        assert r.json()["found"] is False


def test_E6_an_empty_scan_is_refused_rather_than_answered(wired, api_client):
    assert api_client.get(BY_SERIAL, params={"org_id": ON, "serial": "   "}).status_code == 400


def test_E7_one_tenant_s_scan_never_finds_another_tenant_s_unit(wired, api_client):
    """Cross-tenant: ON's own on-hand serial, asked for as EXEMPT."""
    b = api_client.get(BY_SERIAL, params={"org_id": EXEMPT, "serial": ON_HAND[ON]}).json()
    assert b["found"] is False


# ── §F. the store bound (§POS-21) ─────────────────────────────────────────────────────────────────
def test_F1_a_caller_outside_the_unit_s_store_span_is_refused(wired, api_client, monkeypatch):
    monkeypatch.setattr("app.modules.pos.router._caller_store_keyset", lambda *a, **k: {"OTHER"})
    r = api_client.get(BY_SERIAL, params={"org_id": ON, "serial": ON_HAND[ON]})
    assert r.status_code == 403, r.text


def test_F2_a_bounded_caller_inside_the_span_is_served(wired, api_client, monkeypatch):
    monkeypatch.setattr("app.modules.pos.router._caller_store_keyset",
                        lambda *a, **k: {STORE[ON]})
    r = api_client.get(BY_SERIAL, params={"org_id": ON, "serial": ON_HAND[ON]})
    assert r.status_code == 200, r.text


def test_F3_the_preflight_refuses_a_store_the_caller_may_not_see(wired, api_client, monkeypatch):
    monkeypatch.setattr("app.modules.pos.router._caller_store_keyset", lambda *a, **k: {"OTHER"})
    r = api_client.post(CHECK, json={"store_code": STORE[ON], "items": [line(ON)]},
                        params={"org_id": ON})
    assert r.status_code == 403, r.text
