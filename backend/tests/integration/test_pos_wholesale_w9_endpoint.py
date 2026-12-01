"""Integration: the wholesale W-9 gate, the request email and the customer's return link (§POS-16).

Real routing, the real router bodies, the real one home, over the in-memory database double with
conftest blocking every outbound socket.

WHAT THIS COVERS THAT THE UNIT TESTS CANNOT.

  * `pos.checkout` stores the figures it is handed (mig 725). So a till could send
    `tax_total: 0` on a customer with no certificate, or omit the `tax_exempt_basis` on a sale it
    charged no tax for, and be obeyed. These tests send exactly those bodies.
  * The admin override must come from the CALLER's own rights, never from a body field claiming
    them — the one thing only the wiring can get wrong.
  * The public return endpoints are the only anonymous surface this feature adds. The assertions
    that matter are the ones about what they DON'T answer: a dead token and a live one for another
    customer must be indistinguishable, and nothing about the customer may leak to a caller holding
    a token that is not theirs.
  * Three tenants, each with its own declaration, and the negative: one org's policy must not reach
    another's till.
"""
import datetime as dt

import pytest

HOUSE = "00000000-0000-0000-0000-000000000001"
ORG_B = "22222222-2222-2222-2222-222222222222"
ORG_C = "33333333-3333-3333-3333-333333333333"
STORE = "B-1115"
WHOLESALE_ID = "cccccccc-cccc-cccc-cccc-cccccccccccc"
RETAIL_ID = "dddddddd-dddd-dddd-dddd-dddddddddddd"
CHECKOUT = "/api/v1/pos/sales/checkout"
TOKEN = "a-live-token-value-nobody-can-guess"

ITEM = {"product_id": "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa", "description": "Case",
        "qty": 1, "unit_price": 100.00, "tax_rate": 0.08875, "tax_value": 8.88,
        "extended_price": 108.88}


def _customers(org):
    return [
        {"id": WHOLESALE_ID, "org_id": org, "account_type": "Wholesale",
         "company_name": "A Shop", "email": "buyer@example.test", "first_name": "Dana"},
        {"id": RETAIL_ID, "org_id": org, "account_type": "Personal",
         "first_name": "A", "last_name": "Customer", "email": "a@example.test"},
    ]


@pytest.fixture
def wired(monkeypatch, fake_supabase, app_module):
    from app.modules.pos import router as pos_router

    calls = []

    def _checkout(params):
        calls.append(params)
        return {"id": "s-1", "transaction_id": 9001, "org_id": params.get("p_org")}

    fake_supabase.seed_rpc("pos.checkout", _checkout)
    # WHICH STORE IS THIS SALE FOR (§POS-14) runs before this gate and refuses a store the caller
    # cannot ring at, so every org under test needs its own store on the roster. Seeded per org so a
    # tenant case cannot pass by borrowing another tenant's store.
    fake_supabase.seed("storeops.stores", [
        {"id": f"s-{i}", "org_id": org, "store_code": STORE, "address": "1 Example Ave",
         "market": "Brooklyn", "is_active": True}
        for i, org in enumerate((HOUSE, ORG_B, ORG_C))])
    monkeypatch.setattr("app.modules.pos.router._caller_login_store", lambda *a, **k: "")
    monkeypatch.setattr("app.modules.pos.router._caller_store_keyset", lambda *a, **k: None)
    fake_supabase.seed("pos.customers", _customers(HOUSE) + _customers(ORG_B) + _customers(ORG_C))
    fake_supabase.seed("pos.customer_tax_doc", [])
    # ORG_B refreshes a W-9 every 12 months; ORG_C does not block a sale without one.
    fake_supabase.seed("pos.pos_settings", [
        {"org_id": ORG_B, "store_code": None, "key": "w9_valid_months", "value": 12},
        {"org_id": ORG_C, "store_code": None, "key": "w9_block_sale", "value": False},
    ])
    monkeypatch.setattr("app.modules.pos.router.get_supabase", lambda: fake_supabase)
    app_module.dependency_overrides[pos_router._require_pos_access] = lambda: None
    monkeypatch.setattr("app.modules.pos.router._caller_employee", lambda *a, **k: "E240")
    monkeypatch.setattr("app.modules.pos.router._caller_ctx",
                        lambda *a, **k: {"super_admin": False, "perms": {}, "role": "cashier"})
    yield fake_supabase, calls
    app_module.dependency_overrides.clear()


def _admin(monkeypatch):
    monkeypatch.setattr("app.modules.pos.router._caller_ctx",
                        lambda *a, **k: {"super_admin": True, "perms": {}, "role": "admin"})


def _received(org, received="2026-05-01", **over):
    row = {"id": "d-1", "org_id": org, "customer_id": WHOLESALE_ID, "kind": "w9",
           "status": "received", "received_at": received, "expires_at": None,
           "return_token": None, "token_expires_at": None}
    row.update(over)
    return row


def _body(customer=WHOLESALE_ID, **over):
    sale = {"store_code": STORE, "customer_id": customer, "total": 108.88, "subtotal": 100.00,
            "tax_total": 8.88, "date": "2026-10-30"}
    sale.update(over.pop("sale", {}))
    return {"sale": sale, "items": [dict(ITEM, **over.pop("item", {}))],
            "payments": [{"payment_method": "cash", "amount": sale["total"]}]}


# ── what the screen is told ─────────────────────────────────────────────────────────────────────
def test_the_register_is_told_the_customers_w9_state_and_where_the_blank_form_is(api_client, wired):
    r = api_client.get(f"/api/v1/pos/customers/{WHOLESALE_ID}/w9", params={"org_id": HOUSE})
    assert r.status_code == 200
    j = r.json()
    assert j["wholesale"] is True
    assert j["w9_status"] == "missing"
    assert j["blocked"] is True
    assert j["form_url"].startswith("https://")
    assert j["override_available"] is False          # a cashier


def test_an_admin_is_told_an_override_is_available_to_them(api_client, wired, monkeypatch):
    _admin(monkeypatch)
    j = api_client.get(f"/api/v1/pos/customers/{WHOLESALE_ID}/w9", params={"org_id": HOUSE}).json()
    assert j["override_available"] is True and j["blocked"] is True


def test_a_retail_customer_is_not_dragged_into_any_of_this(api_client, wired):
    j = api_client.get(f"/api/v1/pos/customers/{RETAIL_ID}/w9", params={"org_id": HOUSE}).json()
    assert j["wholesale"] is False and j["blocked"] is False and j["tax_exempt"] is False


# ── the gate at the till ────────────────────────────────────────────────────────────────────────
def test_a_wholesale_sale_without_a_w9_is_refused_and_nothing_is_written(api_client, wired):
    db, calls = wired
    r = api_client.post(CHECKOUT, params={"org_id": HOUSE}, json=_body())
    assert r.status_code == 400 and "W-9" in r.json()["detail"]
    assert calls == []


def test_a_cashier_cannot_override_by_claiming_it_in_the_body(api_client, wired):
    db, calls = wired
    r = api_client.post(CHECKOUT, params={"org_id": HOUSE},
                        json=_body(sale={"w9_override": True, "w9_override_by": "E240"}))
    assert r.status_code == 400
    assert calls == []


def test_an_admin_override_lets_the_sale_through_as_a_TAXABLE_sale_and_names_the_admin(
        api_client, wired, monkeypatch):
    db, calls = wired
    _admin(monkeypatch)
    r = api_client.post(CHECKOUT, params={"org_id": HOUSE}, json=_body(sale={"w9_override": True}))
    assert r.status_code == 200, r.text
    sale = calls[-1]["p_sale"]
    assert sale["w9_override_by"] == "E240"          # the CALLER, never a body field
    assert sale["tax_exempt_basis"] in (None, "")
    assert float(sale["tax_total"]) == pytest.approx(8.88)


def test_a_current_w9_sells_tax_free_and_the_sale_records_why(api_client, wired):
    db, calls = wired
    db.seed("pos.customer_tax_doc", [_received(HOUSE)])
    body = _body(sale={"tax_total": 0}, item={"tax_rate": 0, "tax_value": 0, "extended_price": 100.0})
    body["sale"]["total"] = 100.0
    body["payments"][0]["amount"] = 100.0
    r = api_client.post(CHECKOUT, params={"org_id": HOUSE}, json=body)
    assert r.status_code == 200, r.text
    assert calls[-1]["p_sale"]["tax_exempt_basis"] == "w9_on_file"


def test_a_till_that_charges_tax_on_an_exempt_sale_is_refused_rather_than_obeyed(api_client, wired):
    """The exemption and the rate are one answer (§POS-16). A sale that claims the exemption and
    charges tax anyway is a disagreement the server must not store either side of."""
    db, calls = wired
    db.seed("pos.customer_tax_doc", [_received(HOUSE)])
    r = api_client.post(CHECKOUT, params={"org_id": HOUSE}, json=_body())   # tax_total 8.88
    assert r.status_code == 400 and "tax" in r.json()["detail"].lower()
    assert calls == []


def test_a_retail_tax_total_that_disagrees_with_the_lines_is_NOT_this_gates_business(api_client, wired):
    """THE REGRESSION FOR A GATE I ALMOST SHIPPED. An earlier revision refused any sale whose
    `tax_total` disagreed with its own lines. That reads as prudent and is wrong: the server
    resolves the rate itself (§POS-14), so a till holding a stale rate sends a figure that
    legitimately differs, and refusing it would stop a register from ringing anything. This gate's
    job is the EXEMPTION, not arithmetic: a retail sale goes through and the disagreement is left to
    the tax rule that owns it."""
    db, calls = wired
    body = _body(customer=RETAIL_ID, sale={"tax_total": 0})      # lines still carry 8.88
    r = api_client.post(CHECKOUT, params={"org_id": HOUSE}, json=body)
    assert r.status_code == 200, r.text
    assert len(calls) == 1


def test_a_genuinely_non_taxable_sale_is_accepted(api_client, wired):
    db, calls = wired
    body = _body(customer=RETAIL_ID, sale={"tax_total": 0, "total": 100.0},
                 item={"tax_rate": 0, "tax_value": 0, "extended_price": 100.0})
    body["payments"][0]["amount"] = 100.0
    r = api_client.post(CHECKOUT, params={"org_id": HOUSE}, json=body)
    assert r.status_code == 200, r.text
    assert calls[-1]["p_sale"]["tax_exempt_basis"] in (None, "")


def test_a_retail_sale_with_tax_goes_through_exactly_as_before(api_client, wired):
    db, calls = wired
    r = api_client.post(CHECKOUT, params={"org_id": HOUSE}, json=_body(customer=RETAIL_ID))
    assert r.status_code == 200, r.text
    assert calls[-1]["p_sale"]["tax_exempt_basis"] in (None, "")
    assert calls[-1]["p_sale"]["w9_override_by"] in (None, "")


def test_a_sale_with_no_customer_at_all_is_untouched_by_this(api_client, wired):
    db, calls = wired
    body = _body(customer=None)
    body["sale"]["customer_id"] = None
    r = api_client.post(CHECKOUT, params={"org_id": HOUSE}, json=body)
    assert r.status_code == 200, r.text


# ── each tenant's own policy ────────────────────────────────────────────────────────────────────
def test_each_tenant_judges_its_own_w9_by_its_own_refresh_period(api_client, wired):
    db, _calls = wired
    db.seed("pos.customer_tax_doc", [_received(HOUSE, received="2024-06-01"),
                                     _received(ORG_B, received="2024-06-01")])
    house = api_client.get(f"/api/v1/pos/customers/{WHOLESALE_ID}/w9",
                           params={"org_id": HOUSE}).json()
    orgb = api_client.get(f"/api/v1/pos/customers/{WHOLESALE_ID}/w9",
                          params={"org_id": ORG_B}).json()
    assert house["w9_status"] == "current" and house["blocked"] is False
    assert orgb["w9_status"] == "expired" and orgb["blocked"] is True


def test_a_tenant_that_does_not_block_still_charges_tax(api_client, wired):
    db, calls = wired
    j = api_client.get(f"/api/v1/pos/customers/{WHOLESALE_ID}/w9", params={"org_id": ORG_C}).json()
    assert j["blocked"] is False and j["tax_exempt"] is False
    r = api_client.post(CHECKOUT, params={"org_id": ORG_C}, json=_body())
    assert r.status_code == 200, r.text
    assert calls[-1]["p_sale"]["tax_exempt_basis"] in (None, "")


def test_one_tenants_certificate_does_not_make_anothers_sale_tax_free(api_client, wired):
    """The negative control that pins the mechanism: the SAME customer id, a certificate filed
    under the house org, and ORG_B's till must still be blocked."""
    db, calls = wired
    db.seed("pos.customer_tax_doc", [_received(HOUSE)])
    j = api_client.get(f"/api/v1/pos/customers/{WHOLESALE_ID}/w9", params={"org_id": ORG_B}).json()
    assert j["w9_status"] == "missing" and j["blocked"] is True
    assert api_client.post(CHECKOUT, params={"org_id": ORG_B}, json=_body()).status_code == 400


# ── confirming receipt, and asking for one ──────────────────────────────────────────────────────
def test_confirming_receipt_records_who_confirmed_it_and_unblocks_the_sale(api_client, wired):
    db, _calls = wired
    r = api_client.post(f"/api/v1/pos/customers/{WHOLESALE_ID}/w9/confirm",
                        params={"org_id": HOUSE}, json={})
    assert r.status_code == 200, r.text
    row = [d for d in db.rows("pos.customer_tax_doc") if d["org_id"] == HOUSE][0]
    assert row["status"] == "received" and row["confirmed_by"] == "E240"
    assert row["received_at"]
    assert r.json()["decision"]["blocked"] is False
    assert r.json()["decision"]["tax_exempt"] is True


def test_asking_for_a_w9_mints_a_single_use_link_and_emails_the_form(api_client, wired, monkeypatch):
    db, _calls = wired
    sent = {}

    async def _send(to, subject, html, attachments=None, from_name=None, **kw):
        sent.update({"to": to, "subject": subject, "html": html})
        return "mid-1"

    monkeypatch.setattr("app.modules.notify.channels.email_resend.send_email", _send)
    monkeypatch.setattr("app.modules.notify.channels.email_resend.is_configured", lambda: True)
    r = api_client.post(f"/api/v1/pos/customers/{WHOLESALE_ID}/w9/request",
                        params={"org_id": HOUSE}, json={})
    assert r.status_code == 200, r.text
    assert sent["to"] == "buyer@example.test"
    row = [d for d in db.rows("pos.customer_tax_doc") if d["org_id"] == HOUSE][0]
    assert row["status"] == "requested" and len(row["return_token"]) > 20
    assert row["return_token"] in sent["html"]
    assert "irs.gov" in sent["html"] or "https://" in sent["html"]
    # the token must not come back to the screen that asked — the link does, the raw token's
    # value is the credential and belongs only in the customer's mailbox
    assert row["return_token"] not in r.text.replace(r.json().get("link", ""), "")


def test_a_request_with_no_address_asks_for_one_rather_than_minting_a_dead_link(api_client, wired):
    db, _calls = wired
    db.seed("pos.customers", [{"id": WHOLESALE_ID, "org_id": HOUSE, "account_type": "Wholesale",
                               "company_name": "A Shop", "email": ""}])
    r = api_client.post(f"/api/v1/pos/customers/{WHOLESALE_ID}/w9/request",
                        params={"org_id": HOUSE}, json={})
    assert r.status_code == 400 and "email" in r.json()["detail"].lower()
    assert db.rows("pos.customer_tax_doc") == []


# ── the public return link (the only anonymous surface) ─────────────────────────────────────────
# ★ "LIVE" IS A FACT ABOUT THE CLOCK, NOT A DATE (fixed 2026-12-01) ★
# This fixture meant "a token that is still usable" and SAID "2026-12-01T00:00:00". At midnight UTC
# on 2026-12-01 that stopped being a future date, so three tests of the only ANONYMOUS surface in
# the POS module began failing on a commit that had not changed — main's integration job was green
# at 23:29 on 2026-11-30 and red on the same SHA the next morning. A calendar literal standing in
# for "not yet expired" is a test that is scheduled to fail; the endpoint under test reads the real
# clock (`w9.token_live(doc, now=...)`), so the fixture must too.
# The UNIT tests are deliberately left alone: they inject a fixed `NOW`, which is what makes a date
# literal correct THERE. The rule is about who owns the clock, not about literals.
_DAY = dt.timedelta(days=1)


def _iso(when):
    return when.replace(microsecond=0).isoformat()


def _live_doc(org=HOUSE, token=TOKEN, expires=None):
    """A row whose return link is still usable. `expires` defaults to a day from NOW, derived, so
    this fixture cannot expire by sitting still."""
    return {"id": "d-1", "org_id": org, "customer_id": WHOLESALE_ID, "kind": "w9",
            "status": "requested", "received_at": None, "expires_at": None,
            "return_token": token,
            "token_expires_at": expires if expires is not None
            else _iso(dt.datetime.now() + _DAY)}


def test_the_live_fixture_is_actually_live_whenever_this_runs(api_client, wired):
    """★ THE LOCK ★ Fails the build the day somebody writes a date back into `_live_doc`. The three
    tests below all assert 200/400 and would merely go red together with no hint of the cause, which
    is exactly what happened on 2026-12-01 — so the cause gets an assertion of its own."""
    from app.modules.pos import wholesale_w9 as _w9

    assert _w9.token_live(_live_doc(), now=dt.datetime.now()) is True, \
        "_live_doc() is not live right now — its expiry is a literal again, not derived"
    # And the armed control: the helper really can produce a dead row, so the check above is not
    # true for every input it could be handed.
    assert _w9.token_live(_live_doc(expires=_iso(dt.datetime.now() - _DAY)),
                          now=dt.datetime.now()) is False


def test_the_customer_sees_only_who_is_asking_and_what_to_do(api_client, wired):
    db, _calls = wired
    db.seed("pos.customer_tax_doc", [_live_doc()])
    r = api_client.get(f"/api/v1/pos/public/w9/{TOKEN}")
    assert r.status_code == 200
    j = r.json()
    assert j["form_url"].startswith("https://")
    assert "pdf" in [f.lower() for f in j["accepted_formats"]]
    # nothing about the customer's record travels to an anonymous caller
    for leak in ("org_id", "customer_id", "email", "id"):
        assert leak not in j


def test_a_dead_token_and_an_unknown_one_are_indistinguishable(api_client, wired):
    db, _calls = wired
    db.seed("pos.customer_tax_doc", [_live_doc(expires=_iso(dt.datetime.now() - _DAY))])
    expired = api_client.get(f"/api/v1/pos/public/w9/{TOKEN}")
    unknown = api_client.get("/api/v1/pos/public/w9/not-a-token-at-all")
    assert expired.status_code == unknown.status_code == 404
    assert expired.json() == unknown.json()


def test_the_customer_can_send_the_form_back_and_it_lands_as_submitted_not_received(
        api_client, wired, monkeypatch):
    """A customer's own upload must NOT buy the exemption: the owner's wording is that tax-free
    follows *the user confirming they received the filled out W-9*."""
    db, _calls = wired
    db.seed("pos.customer_tax_doc", [_live_doc()])
    monkeypatch.setattr("app.modules.pos.router._store_tax_doc_file",
                        lambda *a, **k: {"path": "p/1.pdf", "format": "pdf"})
    r = api_client.post(f"/api/v1/pos/public/w9/{TOKEN}/upload",
                        files={"file": ("w9.pdf", b"%PDF-1.7\nsigned", "application/pdf")})
    assert r.status_code == 200, r.text
    row = db.rows("pos.customer_tax_doc")[0]
    assert row["status"] == "submitted"
    assert row["submitted_at"]
    assert row["return_token"] is None              # one use, then the door closes
    assert row["file_path"] == "p/1.pdf"
    j = api_client.get(f"/api/v1/pos/customers/{WHOLESALE_ID}/w9",
                       params={"org_id": HOUSE}).json()
    assert j["w9_status"] == "missing" and j["tax_exempt"] is False


def test_a_file_that_is_not_what_it_claims_is_refused(api_client, wired):
    db, _calls = wired
    db.seed("pos.customer_tax_doc", [_live_doc()])
    r = api_client.post(f"/api/v1/pos/public/w9/{TOKEN}/upload",
                        files={"file": ("w9.pdf", b"#!/bin/sh\nrm -rf /", "application/pdf")})
    assert r.status_code == 400
    assert db.rows("pos.customer_tax_doc")[0]["status"] == "requested"


def test_only_the_customers_return_link_is_anonymous():
    from app.core import tenant_middleware as tm
    assert tm._is_public("/api/v1/pos/public/w9/abc") is True
    # and nothing else under /pos is
    for guarded in ("/api/v1/pos/sales/checkout", "/api/v1/pos/customers", "/api/v1/pos/public",
                    f"/api/v1/pos/customers/{WHOLESALE_ID}/w9"):
        assert tm._is_public(guarded) is False, guarded
