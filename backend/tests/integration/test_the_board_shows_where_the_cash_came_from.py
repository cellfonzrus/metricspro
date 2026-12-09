"""Integration: the Cash Deposit Recon board carries the PARTS of each envelope's expected cash —
the whole drawer, the bill-pay (ePay) cash taken out of it and on which basis, and the store cash
left to collect — for every tenant, read from the ONE place that derives them.

OWNER REPORT 2026-12-09, verbatim: *"Check the cash deposit reconciliation for 11/09 for 559 I just
entered 1256 from Rajiv's login as the cash picked up thr system still shows 1335.63 , 2 issues why
is it not saving the amount entered as what was picked up and second the system should show where
the discrepancy is coming from not just 79.63 short , the details of cash should be listed below
where it is store cash or epay cash"*.

MEASURED IN PRODUCTION (`commcalc.cash_pickup` row `b234875d`, B-559 / 2026-11-09, house org):
`amount` 1335.63, `actual_picked_amount` **1256.0**, `picked_up_by` 'Rajiv'. The count SAVED; the
board reported the declared envelope.

WHAT THIS COVERS THAT THE UNIT TESTS CANNOT: that the board's parts come from the pickup list's own
derivation (so the two screens cannot disagree about one envelope), that a tenant with no bill-pay
declaration reads the whole drawer as store cash rather than a fabricated split, and WHICH org's
envelope answers a request.
"""
import pytest

ORG_HOUSE = "00000000-0000-0000-0000-000000000001"
ORG_LUXE = "854f6d7b-6590-4e4d-88ab-646f560d4f4c"
ORG_NYL = "ba084e25-adcf-4d4d-9cc5-d3728775513f"
ORG_VZONE = "f4f1c16e-2acf-4221-854a-c29a605754a7"
ORGS = (ORG_HOUSE, ORG_LUXE, ORG_NYL, ORG_VZONE)

BOARD = "/api/v1/closing/deposit-accountability"
PICKUPS = "/api/v1/closing/pickups"
DAY = "2026-11-09"

#: The owner's own figures.
LIVE_DRAWER = 1335.63
LIVE_COUNTED = 1256.0


def _closing(org, store, emp, t_cash, epay_on_cash=0.0, day=DAY):
    return {"id": f"c-{org[:4]}-{store}-{emp}-{day}", "org_id": org, "close_date": day,
            "store_code": store, "store_name": store, "store_address": f"{store} Broadway",
            "employee_name": emp, "source": "manual", "t_cash": t_cash, "t_credit": 0.0,
            "t_ext_cc": 0.0, "t_gift": 0.0, "t_store_acct": 0.0, "t_zelle": 0.0, "t_acima": 0.0,
            "store_cash": t_cash, "store_cc": 0.0, "epay_cash": 0.0, "epay_cc": 0.0,
            "other_account": 0.0, "epay_on_cash": epay_on_cash, "epay_on_credit": 0.0,
            "epay_on_acima": 0.0, "acc_sale": 0.0, "upgrade_count": 0, "new_line_count": 0,
            "postpaid_count": 0, "tenders": {}, "counts": {}, "attempts": 1}


def _pickup(org, store, emp, amount, counted=None, day=DAY):
    r = {"id": f"p-{org[:4]}-{store}-{day}", "org_id": org, "close_date": day,
         "store_code": store, "employee_name": emp, "amount": amount, "amount_basis": "off",
         "picked_up": True, "picked_up_by": "Rajiv", "disposition": None}
    if counted is not None:
        r.update({"actual_picked_amount": counted, "envelope_opened": True,
                  "actual_counted_by": "Rajiv"})
    return r


@pytest.fixture
def wired(monkeypatch, fake_supabase, app_module):
    monkeypatch.setattr("app.modules.closing.router.get_supabase", lambda: fake_supabase)
    fake_supabase.seed("storeops.stores", [
        {"org_id": o, "store_code": c, "address": f"{c} Broadway", "market": "Brooklyn",
         "is_active": True}
        for o in ORGS for c in ("B-559", "B-652", "7710")
    ])
    fake_supabase.seed("commcalc.daily_closing", [
        # THE OWNER'S STORE-DAY: no bill-pay declared, so the whole drawer is store cash.
        _closing(ORG_HOUSE, "B-559", "Sunethri", LIVE_DRAWER),
        # A drawer that really was split — the breakdown has something to explain.
        _closing(ORG_HOUSE, "B-652", "Radhika", 1326.0, 1081.0),
        _closing(ORG_LUXE, "B-559", "Naima", 500.0, 100.0),
        _closing(ORG_NYL, "7710", "Zohaib Ali", 47.0),
    ])
    fake_supabase.seed("commcalc.cash_pickup", [
        _pickup(ORG_HOUSE, "B-559", "Sunethri", LIVE_DRAWER, counted=LIVE_COUNTED),
        _pickup(ORG_HOUSE, "B-652", "Radhika", 1326.0),
        _pickup(ORG_LUXE, "B-559", "Naima", 500.0),
        _pickup(ORG_NYL, "7710", "Zohaib Ali", 47.0, counted=47.0),
    ])
    fake_supabase.seed("commcalc.billpay_pickup", [])
    return app_module


def _board(client, org, day=DAY):
    r = client.get(f"{BOARD}?start={day}&end={day}&org_id={org}")
    assert r.status_code == 200, r.text
    return r.json()


def _day(payload, code):
    for row in payload["rows"]:
        if row["store_code"] == code:
            return row
    raise AssertionError(f"{code} not in {[r['store_code'] for r in payload['rows']]}")


class TestTheOwnersRow:
    def test_the_count_rajiv_entered_is_the_collected_figure(self, wired, api_client):
        r = _day(_board(api_client, ORG_HOUSE), "B-559")
        assert r["collected"]["collected_total"] == LIVE_COUNTED, \
            "the board showed the declared 1335.63 before this change"
        assert r["picked_total"] == LIVE_DRAWER

    def test_the_difference_is_traceable_to_its_parts(self, wired, api_client):
        p = _day(_board(api_client, ORG_HOUSE), "B-559")["expected_breakdown"]
        assert p["total_cash"] == LIVE_DRAWER
        assert p["store_cash"] == LIVE_DRAWER        # nothing was declared as bill-pay cash
        assert p["billpay_cash"] == 0.0
        assert p["envelopes"] == 1 and p["missing_parts"] == 0

    def test_the_envelope_carries_its_own_parts_too(self, wired, api_client):
        e = _day(_board(api_client, ORG_HOUSE), "B-559")["envelopes"][0]
        assert e["expected_parts"]["total_cash"] == LIVE_DRAWER
        assert e["expected_parts"]["store_cash"] == LIVE_DRAWER
        assert e["actual_picked_amount"] == LIVE_COUNTED


class TestTheSplitIsExplained:
    def test_a_split_drawer_reports_each_part_and_names_the_basis(self, wired, api_client):
        p = _day(_board(api_client, ORG_HOUSE), "B-652")["expected_breakdown"]
        assert p["total_cash"] == 1326.0
        assert p["billpay_cash"] == 1081.0
        assert p["store_cash"] == 245.0
        assert p["bases"] == {"declared": 1}

    def test_the_board_and_the_pickup_list_cannot_disagree(self, wired, api_client):
        """The parts come from the pickup list's own derivation, not from a second one here."""
        pu = api_client.get(f"{PICKUPS}?date={DAY}&org_id={ORG_HOUSE}").json()
        e = next(x for x in pu["envelopes"] if x["store_code"] == "B-652")
        parts = _day(_board(api_client, ORG_HOUSE), "B-652")["envelopes"][0]["expected_parts"]
        assert parts["total_cash"] == e["cash_gross"]
        assert parts["billpay_cash"] == e["cash_billpay_used"]
        assert parts["store_cash"] == e["cash_sales"]
        assert parts["billpay_basis"] == e["cash_sales_basis"]


class TestEveryTenant:
    @pytest.mark.parametrize("org", ORGS)
    def test_every_tenant_gets_the_block(self, wired, api_client, org):
        for row in _board(api_client, org)["rows"]:
            assert "expected_breakdown" in row
            for e in row["envelopes"]:
                assert "expected_parts" in e

    def test_one_tenants_parts_never_answer_anothers_request(self, wired, api_client):
        assert _day(_board(api_client, ORG_LUXE), "B-559")["expected_breakdown"]["total_cash"] == 500.0
        assert _day(_board(api_client, ORG_HOUSE), "B-559")["expected_breakdown"]["total_cash"] == LIVE_DRAWER

    def test_a_tenant_with_no_pickups_has_no_rows_to_explain(self, wired, api_client):
        assert _board(api_client, ORG_VZONE)["rows"] == []

    def test_a_tenant_that_declares_no_billpay_is_not_given_a_split(self, wired, api_client):
        p = _day(_board(api_client, ORG_NYL), "7710")["expected_breakdown"]
        assert p["total_cash"] == 47.0 and p["store_cash"] == 47.0
        assert p["bases"] == {"none": 1}
