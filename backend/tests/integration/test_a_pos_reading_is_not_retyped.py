"""Integration: the POS bill-pay cash READING reaches the rep's form, and it is each tenant's own.

OWNER REPORT 2026-12-09, from a cash reconciliation at store 559 for 2026-11-09: the rep declared
$422.00 of bill-pay cash against $342.37 on the POS screen, and every pickup and deposit gap below
it was unreadable as a result.

THE CLASS. A closing asks for two different KINDS of fact and the form treats them the same:

  · `t_cash` is a COUNT — only a human can make it, by counting the envelope;
  · `epay_on_cash` is a READING of how much of that cash was rung as a bill payment — only the POS
    can make it, so a rep typing it is copying a screen or guessing.

The fix is not a better way to collect the typed number; it is to stop asking for a reading. The
reading's one home already existed and is the TENANT'S OWN declaration
(`commcalc.router._billpay_sales_by_store_day` over `exec_metric_config`'s bill_payment rules,
folded by `commcalc.metric_recon.pos_billpay_cash`, which adds the customer service-fee cash leg).

WHAT THIS COVERS THAT THE HARNESS CANNOT. `harness_closing_pos_billpay.py` proves the fold and locks
the wiring by reading the source. This proves the ENDPOINT answers — real routing, the real router
body, the real declared classification, over the in-memory database double, with conftest blocking
every outbound socket — and that **each tenant is answered from its OWN declared words**, which is
the 2026-10-30 rule's requirement and the thing a single-tenant fixture cannot show.
"""
import pytest

ORG_A = "ba084e25-adcf-4d4d-9cc5-d3728775513f"       # one tenant, one POS vocabulary
ORG_B = "854f6d7b-6590-4e4d-88ab-646f560d4f4c"       # another tenant, a different vocabulary

STORE_A, STORE_B = "559", "7710"
DAY = "2026-11-09"
PERIOD = "November 2026"

URL = "/api/v1/closing/pos-billpay"

#: Each tenant's OWN word for a bill payment, declared on its own `exec_metric_config` row. They are
#: deliberately different: a tenant answered out of the other tenant's vocabulary is the defect the
#: owner's 2026-10-30 directive names, and a fixture where both spell it the same cannot see it.
WORD = {ORG_A: "bill payments", ORG_B: "walk in payments"}


def _sale(org, store, pdesc, ext, tender, i, dept=None):
    return {"org_id": org, "id": f"{org[-2:]}-{i}", "period": PERIOD,
            "store": store, "store_code": store, "salesperson": "Rep One",
            "trans_date": DAY, "trans_id": f"T{org[-2:]}{i}",
            "department": dept or WORD[org], "category": dept or WORD[org],
            "product_desc": pdesc, "quantity": 1, "ext_price": ext,
            "tender_type": tender}


@pytest.fixture
def wired(monkeypatch, fake_supabase):
    from app.modules.closing import router as closing_router
    from app.modules.commcalc import router as commcalc_router
    for mod in (closing_router, commcalc_router):
        for attr in ("get_supabase", "sb"):
            monkeypatch.setattr(f"{mod.__name__}.{attr}", lambda: fake_supabase, raising=False)
    fake_supabase.seed("commcalc.raw_sales", [
        # Tenant A, store 559: $300.00 of bill-pay cash plus a $42.37 card line that must NOT land
        # in the cash leg — the whole point of the declared tender split.
        _sale(ORG_A, STORE_A, "boost rtr payment", 300.0, "Cash", 1),
        _sale(ORG_A, STORE_A, "boost rtr payment", 42.37, "Credit Card", 2),
        # ... and a handset sale, which is not a bill payment in anybody's vocabulary.
        _sale(ORG_A, STORE_A, "iphone 15", 899.0, "Cash", 3, dept="handsets"),
        # Tenant B, its own word, its own figure.
        _sale(ORG_B, STORE_B, "carrier top up 40", 125.50, "Cash", 4),
    ])
    fake_supabase.seed("commcalc.store_mapping", [
        {"org_id": ORG_A, "store_code": STORE_A, "store_address": STORE_A,
         "market": "M1", "is_active": True},
        {"org_id": ORG_B, "store_code": STORE_B, "store_address": STORE_B,
         "market": "M1", "is_active": True},
    ])
    fake_supabase.seed("commcalc.exec_metric_config", [
        {"org_id": org, "bucket": "bill_payment", "applicable": True, "basis": "count",
         "carrier": None, "rules": {"category": [WORD[org]]}} for org in (ORG_A, ORG_B)])
    return fake_supabase


def ask(api_client, org, store, day=DAY):
    r = api_client.get(URL, params={"org_id": org, "store_code": store, "close_date": day})
    assert r.status_code == 200, r.text
    return r.json()


def test_the_endpoint_answers_with_the_pos_reading(wired, api_client):
    """The figure the rep would otherwise retype comes back from the server."""
    body = ask(api_client, ORG_A, STORE_A)
    assert body["store_code"] == STORE_A and body["close_date"] == DAY
    assert body["billpay_cash"] is not None, \
        "a store-day with declared bill-pay cash lines must produce a figure"
    assert body["basis"] == "feed"


def test_the_cash_leg_excludes_the_card_leg(wired, api_client):
    """$300.00 of cash, not $342.37 of cash-and-card: the declared tender split is the point."""
    assert ask(api_client, ORG_A, STORE_A)["billpay_cash"] == 300.0


def test_a_handset_sale_is_not_a_bill_payment(wired, api_client):
    """The $899 cash handset line must not reach the bill-pay leg."""
    assert ask(api_client, ORG_A, STORE_A)["billpay_cash"] < 899.0


def test_every_tenant_is_answered_from_its_own_declared_words(wired, api_client):
    """The 2026-10-30 rule: each tenant's own vocabulary, measured against its own feed shape."""
    assert ask(api_client, ORG_B, STORE_B)["billpay_cash"] == 125.50


def test_one_tenants_declaration_never_leaks_into_the_others_read(wired, api_client):
    """Tenant A's words must not place tenant B's lines, and no tenant sees the other's stores."""
    assert ask(api_client, ORG_A, STORE_B)["billpay_cash"] in (None, 0.0), \
        "tenant A must not be answered about tenant B's store"
    assert ask(api_client, ORG_B, STORE_A)["billpay_cash"] in (None, 0.0), \
        "tenant B must not be answered about tenant A's store"


def test_absence_is_not_zero(wired, api_client):
    """A day the feed has not answered for is None and says so, never a $0.00 a rep would accept."""
    body = ask(api_client, ORG_A, STORE_A, day="2026-11-10")
    assert body["billpay_cash"] is None, "a day with no feed rows must not read as no bill-pay cash"
    assert body["basis"] == "none", "and the response must say which side answered"


def test_a_store_that_was_not_named_is_not_guessed(wired, api_client):
    """No store code: no figure. Never the first store the feed happens to hold."""
    body = api_client.get(URL, params={"org_id": ORG_A}).json()
    assert body["billpay_cash"] is None and body["basis"] == "none"


def test_the_reading_never_carries_the_count_the_close_gate_protects(wired, api_client):
    """The gate tells a rep the DIRECTION of a cash mismatch and never the amount. A reading has no
    second opinion, so pre-filling it is not a loophole — but widening this response into the count
    would be, which is why the shape is asserted here as well as locked in the harness."""
    body = ask(api_client, ORG_A, STORE_A)
    forbidden = {"t_cash", "t_credit", "store_cash", "variance", "expected", "pos_cash",
                 "acc_sale", "total", "has_data"}
    assert not (forbidden & set(body)), f"leaked: {sorted(forbidden & set(body))}"
