"""Integration: the Sales Comparison keeps its COMPARE window when no carrier is picked.

THE DEFECT THIS PINS (found 2026-12-05 building the LuxeLink NY month-over-month pack, reported by
the owner 2026-12-06: *"fix th aparameter where the carrier is left blacnk as it has to be same
carrier as the other stores being a part of the same tenanat"*).

`GET /commcalc/sales-comparison` reads the comparison month's sale rows into a local, and then —
only when the caller passed no `carrier` — resolved the tenant's default carrier into a local of the
SAME NAME. The comparison window was overwritten by the carrier table's rows before any arithmetic
saw it, so every store × category read `previous = 0` and `overall.previous_txns` read the number of
carrier rows. Measured on live LuxeLink NY: 1,100 October transactions arrived as 1.

Nothing failed and nothing was logged, because `source_meta.compare` reports the READ, which was
healthy — the loss happens after it. That is the shape of the defect: a window that is read, counted
in the meta, and then thrown away.

WHY THE BLANK CARRIER IS THE CASE THAT MATTERS. A blank `carrier` is the DEFAULT state of the
screen, and the branch that resolves the tenant's single carrier is the branch that did the
overwriting — so a tenant with exactly one carrier, which is every tenant on this platform today,
was never protected by having one.
"""
import pytest

ORG = "00000000-0000-0000-0000-000000000001"
PATH = "/api/v1/commcalc/sales-comparison"


def _sale(trans_id, *, period, day, store="B-1115", department="Accessories",
          category="Accessories", product_desc="Screen protector", ext_price=40.0, gp=12.0):
    return {"org_id": ORG, "id": f"{period}-{trans_id}", "period": period,
            "period_month": int(period[5:7]), "period_year": int(period[:4]),
            "trans_id": trans_id, "trans_date": day, "store": store,
            "salesperson": "Arora, Tanish", "department": department, "category": category,
            "product_desc": product_desc, "contract_type": "", "ext_price": ext_price, "gp": gp,
            "voided": None, "trans_type": "Sale", "serial_1": "", "mdn": ""}


#: Two aligned full months, each with its own transactions, so a lost window is unmistakable:
#: November carries three receipts, October two.
BASE = [_sale("N-1", period="2026-11", day="2026-11-04"),
        _sale("N-2", period="2026-11", day="2026-11-09"),
        _sale("N-3", period="2026-11", day="2026-11-18")]
COMPARE = [_sale("O-1", period="2026-10", day="2026-10-06"),
           _sale("O-2", period="2026-10", day="2026-10-21")]

#: The tenant declares exactly ONE carrier, with a null `code` — the live shape (LuxeLink's row is
#: `{'name': 'Total Wireless', 'code': None, 'is_default': True}`), and the shape that sends the
#: endpoint down the single-carrier branch.
CARRIER = [{"org_id": ORG, "name": "Total Wireless", "code": None, "is_default": True,
            "id": "carrier-1"}]

#: The tenant's OWN accessory vocabulary, declared — never a house default standing in for it
#: (the 2026-10-30 rule). These rows are accessories because THIS org says `Accessories` is one.
ACCESSORY_CONFIG = [{"org_id": ORG, "departments": ["Accessories"], "categories": ["Accessories"],
                     "product_keywords": [], "box_departments": ["Handset"],
                     "setup_fee_keywords": []}]


@pytest.fixture
def wired(monkeypatch, fake_supabase):
    from app.modules.commcalc import router as commcalc_router
    monkeypatch.setattr("app.modules.commcalc.router.get_supabase", lambda: fake_supabase)
    for name in ("_ACFG_CACHE", "_CFG_CACHE"):
        cache = getattr(commcalc_router, name, None)
        if isinstance(cache, dict):
            cache.clear()
    fake_supabase.seed("commcalc.daily_sales_feed", BASE + COMPARE)
    fake_supabase.seed("commcalc.carrier", CARRIER)
    fake_supabase.seed("commcalc.accessory_config", ACCESSORY_CONFIG)
    return fake_supabase


def test_the_compare_window_survives_when_no_carrier_is_picked(wired, api_client):
    """THE REGRESSION. No `carrier` parameter at all — the screen's default state."""
    r = api_client.get(PATH, params={"period": "2026-11", "mode": "mom", "as_of_day": 0})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["compare_period"] == "2026-10"
    assert body["overall"]["current_txns"] == 3
    assert body["overall"]["previous_txns"] == 2, (
        "the comparison month's transactions were lost — this is the defect: the compare window "
        "was overwritten by the carrier lookup")
    accessory = [r_ for r_ in body["rows"] if r_["category_key"] == "accessory"]
    assert accessory, "no accessory row came back at all"
    assert accessory[0]["previous"] == 2
    assert accessory[0]["previous_rev"] == pytest.approx(80.0)


def test_an_explicitly_named_carrier_reads_the_same_compare_window(wired, api_client):
    """The carrier the tenant declares and a blank carrier must answer identically, because a blank
    carrier IS that carrier. Naming it was the workaround while the defect was live; it must now be
    indistinguishable from leaving it out."""
    blank = api_client.get(PATH, params={"period": "2026-11", "mode": "mom", "as_of_day": 0})
    named = api_client.get(PATH, params={"period": "2026-11", "mode": "mom", "as_of_day": 0,
                                         "carrier": "total"})
    assert blank.status_code == 200 and named.status_code == 200, (blank.text, named.text)
    assert blank.json()["overall"] == named.json()["overall"]
    assert blank.json()["active_carrier"] == named.json()["active_carrier"] == "total"


def test_the_read_meta_and_the_arithmetic_agree_about_the_compare_window(wired, api_client):
    """WHY NOBODY SAW IT: `source_meta.compare` describes the READ, and the read was always fine.
    A meta that says rows arrived while the arithmetic says the month was empty is the state this
    test forbids — the two must now be consistent for the blank-carrier call."""
    body = api_client.get(PATH, params={"period": "2026-11", "mode": "mom",
                                        "as_of_day": 0}).json()
    read_rows = body["source_meta"]["compare"]["shown_rows"]
    assert read_rows == len(COMPARE)
    assert body["overall"]["previous_txns"] == len({r["trans_id"] for r in COMPARE}), (
        f"the compare read reported {read_rows} rows and the report counted "
        f"{body['overall']['previous_txns']} transactions")
