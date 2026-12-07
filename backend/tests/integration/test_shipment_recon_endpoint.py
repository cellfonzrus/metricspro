"""INTEGRATION: GET /commcalc/shipment-recon through the REAL app, for EVERY tenant.

Index §COMMCALC-102. Owner 2026-12-07: the carrier's weekly invoice must be reviewable "and also
tied in to teh employee commission bnased on the shipments for next day . 2day etc and also for
payment purposes".

Real routing, the real endpoint body, over the in-memory database double with conftest blocking
every outbound socket. "Integration" here means the app, not a real database (docs/TESTING.md).

WHAT THIS PINS THAT THE UNIT TESTS CANNOT:

  · THE DECLARATIONS ARE ACTUALLY FETCHED. The endpoint reads three separate config homes — the
    declared metric catalog, the invoice source's own wording and the till source's own wording.
    A pure reconciler nobody hands the real rows to is the §19.18 defect this house has paid for
    three times, and only a test over the real reads proves they are being fetched at all.
  · EVERY TENANT, in its OWN words. Two tenants declare different services under different feed
    wordings, and neither tenant's declaration may identify the other's lines — nor may one
    tenant's invoice or sales rows appear in the other's answer.
  · THE WINDOW IS A FILTER, not a suggestion: a charge outside it is absent from the answer.
  · THE STANDARD FILTERS REACH THE QUERY. A store filter narrows what names a store, and the
    response SAYS when it could not narrow a line rather than letting the filter read as "that
    store shipped nothing".
  · A TENANT THAT HAS DECLARED NOTHING is told so, and gets no rows — never another tenant's words.
"""
import pytest

RECON = "/api/v1/commcalc/shipment-recon"

ORG_A = "00000000-0000-0000-0000-0000000000a1"   # declares next-day and ground, in its own wording
ORG_B = "00000000-0000-0000-0000-0000000000b2"   # declares ONE service, under different words
ORG_C = "00000000-0000-0000-0000-0000000000c3"   # declares nothing at all

WINDOW = {"date_from": "2026-12-01", "date_to": "2026-12-05"}

# ── THE DECLARATIONS. Every one of these is a ROW, never a name in code (RULE TWO), and the three
# tenants differ precisely so one tenant's answer leaking into another is visible.
DATA_SOURCES = [
    {"org_id": ORG_A, "id": "src-a-inv", "processor": "supplier_invoice",
     "portal_calibration": {"line_map": {"Next Day Air": "postpaid_count",
                                         "Ground Residential": "ground"}}},
    {"org_id": ORG_A, "id": "src-a-pos", "processor": "pos_report",
     "portal_calibration": {"line_map": {"NDA": "postpaid_count",
                                         "Ground Residential": "ground",
                                         "Labels": "printing"}}},
    {"org_id": ORG_B, "id": "src-b-inv", "processor": "supplier_invoice",
     "portal_calibration": {"line_map": {"EXPRESS 1": "air_express"}}},
    {"org_id": ORG_B, "id": "src-b-pos", "processor": "pos_report",
     "portal_calibration": {"line_map": {"EXP": "air_express"}}},
]

INVOICE_LINES = [
    # ORG A, inside the window: two next-day billed on the 1st, one ground on the 2nd.
    {"org_id": ORG_A, "charge_date": "2026-12-01", "service": "Next Day Air", "amount": 77.29,
     "quantity": 1, "invoice_number": "A-1"},
    {"org_id": ORG_A, "charge_date": "2026-12-01", "service": "Next Day Air", "amount": 64.10,
     "quantity": 1, "invoice_number": "A-1"},
    {"org_id": ORG_A, "charge_date": "2026-12-02", "service": "Ground Residential", "amount": 12.40,
     "quantity": 1, "invoice_number": "A-1"},
    # ORG A, OUTSIDE the window — must not appear.
    {"org_id": ORG_A, "charge_date": "2026-11-20", "service": "Next Day Air", "amount": 999.99,
     "quantity": 1, "invoice_number": "A-0"},
    # ORG B's own, in its own wording.
    {"org_id": ORG_B, "charge_date": "2026-12-01", "service": "EXPRESS 1", "amount": 30.00,
     "quantity": 1, "invoice_number": "B-1"},
]

SALES = [
    {"org_id": ORG_A, "trans_date": "2026-12-01", "product_desc": "NDA", "quantity": 2,
     "ext_price": 150.0, "salesperson": "399641", "store": "A-1"},
    # one MORE ground rung than billed
    {"org_id": ORG_A, "trans_date": "2026-12-02", "product_desc": "Ground Residential",
     "quantity": 2, "ext_price": 30.0, "salesperson": "771", "store": "A-1"},
    # declared, rung, and never billed by this carrier
    {"org_id": ORG_A, "trans_date": "2026-12-02", "product_desc": "Labels", "quantity": 10,
     "ext_price": 14.41, "salesperson": "771", "store": "A-1"},
    # nobody declared this one
    {"org_id": ORG_A, "trans_date": "2026-12-02", "product_desc": "24x06x18 Art Box", "quantity": 1,
     "ext_price": 5.0, "salesperson": "771", "store": "A-1"},
    {"org_id": ORG_B, "trans_date": "2026-12-01", "product_desc": "EXP", "quantity": 1,
     "ext_price": 40.0, "salesperson": "B99", "store": "B-1"},
]

INVOICES = [
    {"org_id": ORG_A, "source_id": "src-a-inv", "invoice_number": "A-1",
     "invoice_date": "2026-12-05", "due_date": "2026-12-22", "charges_this_period": 153.79,
     "amount_outstanding": 0.0, "total_outstanding": 153.79, "lines_read": 3,
     "lines_amount": 153.79, "crosscheck_ok": True, "crosscheck_gap": 0.0},
    {"org_id": ORG_B, "source_id": "src-b-inv", "invoice_number": "B-1",
     "invoice_date": "2026-12-05", "charges_this_period": 30.0, "lines_read": 1,
     "lines_amount": 30.0, "crosscheck_ok": True, "crosscheck_gap": 0.0},
]

STORES = [{"org_id": ORG_A, "store_code": "A-1", "address": "A-1", "market": "Brooklyn",
           "is_active": True},
          {"org_id": ORG_A, "store_code": "A-2", "address": "A-2", "market": "Queens",
           "is_active": True},
          {"org_id": ORG_B, "store_code": "B-1", "address": "B-1", "market": "Elsewhere",
           "is_active": True}]

CATALOGS = {
    ORG_A: [{"key": "postpaid_count", "label": "Next day shipments"},
            {"key": "ground", "label": "Ground shipments"},
            {"key": "printing", "label": "Printing"}],
    ORG_B: [{"key": "air_express", "label": "Air express"}],
    ORG_C: [],
}


@pytest.fixture
def wired(monkeypatch, fake_supabase):
    for mod in ("app.modules.commcalc.router.get_supabase",
                "app.modules.commcalc.router.sb",
                "app.modules.storeops.router.get_supabase"):
        monkeypatch.setattr(mod, lambda: fake_supabase, raising=False)
    # THE DECLARED METRIC CATALOG is built by `closing.router._metric_catalog` over several closing
    # tables; this test is about the reconciliation, so the catalog is stubbed PER ORG — and that is
    # also the sharpest form of the cross-tenant assertion, because each org is handed only its own.
    monkeypatch.setattr("app.modules.commcalc.pos_report_sweep._catalog",
                        lambda _client, org_id: CATALOGS.get(org_id, []), raising=False)
    fake_supabase.seed("commcalc.data_source", DATA_SOURCES)
    fake_supabase.seed("commcalc.supplier_invoice_line", INVOICE_LINES)
    fake_supabase.seed("commcalc.raw_sales", SALES)
    fake_supabase.seed("commcalc.supplier_invoice", INVOICES)
    fake_supabase.seed("storeops.stores", STORES)
    return fake_supabase


def _get(api_client, org, **params):
    qs = "&".join("%s=%s" % (k, v) for k, v in dict(WINDOW, **params).items())
    r = api_client.get("%s?org_id=%s&%s" % (RECON, org, qs))
    assert r.status_code == 200, r.text
    return r.json()


def _row(out, day, key):
    return next(r for r in out["rows"] if r["day"] == day and r["metric_key"] == key)


def test_the_declarations_are_fetched_and_both_sides_agree_on_a_service(wired, api_client):
    """The invoice says 'Next Day Air', the till says 'NDA', and they are one service only because
    each SOURCE's own line_map was actually read off the database."""
    out = _get(api_client, ORG_A)
    r = _row(out, "2026-12-01", "postpaid_count")
    assert (r["billed_count"], r["sold_count"]) == (2, 2)
    assert r["verdict"] == "match"
    assert r["metric_label"] == "Next day shipments"
    assert r["billed_amount"] == 141.39


def test_a_gap_is_signed_from_the_till_side(wired, api_client):
    out = _get(api_client, ORG_A)
    r = _row(out, "2026-12-02", "ground")
    assert (r["billed_count"], r["sold_count"], r["gap"]) == (1, 2, 1)
    assert r["verdict"] == "sold_not_billed"


def test_the_window_is_a_filter(wired, api_client):
    out = _get(api_client, ORG_A)
    assert all(r["day"] >= "2026-12-01" for r in out["rows"])
    assert out["summary"]["billed_amount"] == 153.79, "the 999.99 charge outside the window is absent"
    assert out["filters"]["date_from"] == "2026-12-01"


def test_what_the_report_cannot_see_travels_with_it(wired, api_client):
    out = _get(api_client, ORG_A)
    from app.modules.commcalc import shipment_recon as sr
    assert sr.GRAIN_NOTE in out["notes"], "the count-match grain is stated on every answer"
    assert sr.UNDECLARED_NOTE in out["notes"]
    assert sr.NOT_BILLED_NOTE in out["notes"]
    assert sr.NO_INVOICE_NOTE not in out["notes"] and sr.NO_POS_NOTE not in out["notes"]
    labels = {u["label"] for u in out["unmatched"]}
    assert "24x06x18 Art Box" in labels, "a till line nobody declared is named, never counted"
    assert {r["metric_key"] for r in out["not_billed_by_carrier"]} == {"printing"}


def test_the_invoices_to_pay_come_back_with_their_own_crosscheck(wired, api_client):
    out = _get(api_client, ORG_A)
    (inv,) = out["invoices"]
    assert inv["invoice_number"] == "A-1"
    assert (inv["charges_this_period"], inv["total_outstanding"]) == (153.79, 153.79)
    assert inv["crosscheck_ok"] is True
    assert all(i["org_id"] == ORG_A for i in out["invoices"])


def test_every_tenant_is_answered_in_its_own_words(wired, api_client):
    """ORG B's service is 'EXPRESS 1' on the invoice and 'EXP' on the till, and its catalog calls
    the metric something else again. It must reconcile — and ORG A's words must not reach it."""
    out = _get(api_client, ORG_B)
    (r,) = out["rows"]
    assert (r["metric_key"], r["metric_label"]) == ("air_express", "Air express")
    assert (r["billed_count"], r["sold_count"], r["verdict"]) == (1, 1, "match")
    assert out["summary"]["billed_amount"] == 30.0, "ORG A's charges are absent"
    assert {i["invoice_number"] for i in out["invoices"]} == {"B-1"}


def test_no_tenants_rows_reach_another_tenants_answer(wired, api_client):
    a, b = _get(api_client, ORG_A), _get(api_client, ORG_B)
    assert {r["metric_key"] for r in a["rows"]}.isdisjoint({r["metric_key"] for r in b["rows"]})
    assert "EXPRESS 1" not in {u["label"] for u in a["unmatched"]}
    assert "24x06x18 Art Box" not in {u["label"] for u in b["unmatched"]}
    assert all(x["salesperson"] != "B99" for x in a["by_rep"])


def test_a_tenant_that_declares_nothing_is_told_so(wired, api_client):
    """Owner 2026-10-30: nothing declared means nothing identified, and the surface says so."""
    from app.modules.commcalc import shipment_recon as sr
    out = _get(api_client, ORG_C)
    assert out["rows"] == []
    assert sr.NOTHING_DECLARED_NOTE in out["notes"]
    assert out["summary"]["declared_metrics"] == 0


def test_a_rep_count_is_the_tills_own(wired, api_client):
    out = _get(api_client, ORG_A)
    reps = {r["salesperson"]: r for r in out["by_rep"]}
    assert reps["399641"]["counts"]["postpaid_count"] == 2
    assert reps["771"]["counts"]["ground"] == 2
    assert all("billed_count" not in r for r in out["by_rep"])


def test_a_store_filter_narrows_and_says_what_it_could_not_narrow(wired, api_client):
    """The carrier statement names no store, so the filter cannot narrow its lines — and the answer
    says that rather than letting the filter read as 'that store shipped nothing'."""
    from app.modules.commcalc import shipment_recon as sr
    out = _get(api_client, ORG_A, store="A-2")
    assert sr.STORE_UNKNOWN_NOTE in out["notes"]
    assert out["summary"]["sold_count"] == 0, "no till line belongs to the store that was picked"
    assert out["summary"]["billed_count"] > 0, "the invoice's store-less lines are still shown"
    kept = _get(api_client, ORG_A, store="A-1")
    assert kept["summary"]["sold_count"] > 0


def test_the_window_has_a_ceiling_and_a_malformed_bound_is_no_bound(wired, api_client):
    """FOUND IN THIS CHANGE'S OWN SECURITY REVIEW. The first draft computed its own window with no
    ceiling, so `?date_from=1900-01-01` would have paged every invoice line and every sales row the
    company has into memory. The window is now `date_window.resolve_window` — one home, inclusive
    ends, a validating `day()` and a `MAX_DAYS` clamp."""
    from app.modules.commcalc import date_window as dw
    r = api_client.get("%s?org_id=%s&date_from=1900-01-01&date_to=2026-12-05" % (RECON, ORG_A))
    assert r.status_code == 200, r.text
    f = r.json()["filters"]
    start, end = f["date_from"], f["date_to"]
    assert start > "1900-01-01", "a 126-year scan is clamped, not trusted"
    span = (dw.date.fromisoformat(end) - dw.date.fromisoformat(start)).days + 1
    assert span <= dw.MAX_DAYS, "the ceiling is the one home's, not a number written here"
    from app.modules.commcalc import shipment_recon as sr
    assert sr.WINDOW_CLAMPED_NOTE in r.json()["notes"], "the narrowing is said, never silent"
    junk = api_client.get("%s?org_id=%s&date_from=not-a-date" % (RECON, ORG_A))
    assert junk.status_code == 200, "a malformed bound is NO bound, never a bound made of junk"
    assert junk.json()["filters"]["date_from"]


def test_a_market_filter_binds_through_the_canonical_resolver(wired, api_client):
    out = _get(api_client, ORG_A, market="Brooklyn")
    assert out["summary"]["sold_count"] > 0
    away = _get(api_client, ORG_A, market="Queens")
    assert away["summary"]["sold_count"] == 0
