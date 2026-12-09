"""Integration: the Cash Deposit Recon board's "Deposited" and "Handed over" columns report what
was RECORDED at that door, for every tenant — not the envelope's declared snapshot.

OWNER REPORT 2026-12-08, verbatim: *"Check cash pick for 559! from 11/5 it shows collecting
declared 25.94 vs declared — what does that mean I don't see a figure of 25.94 on dm verify I see
25.94 under handed over under cash deposit recon - what is going on"*.

MEASURED IN PRODUCTION (`commcalc.cash_pickup` row `c111d360`, B-559 / 2026-11-05, Harsh Shah,
house org): `amount` 25.94 on an `amount_basis` of 'pos', `disposition` 'handed_to_mgmt',
`deposit_amount` **0.00**, `actual_picked_amount` NULL. The hand-over record says $0.00 and the
column headed "Handed over" showed $25.94. The same store's earlier days show the same shape —
11/02 recorded $2.00 against a $4.66 envelope, 11/03 $230.00 against $233.70, 11/04 $80.00 against
$81.46 — so the board was reporting the expectation on every one of them.

WHAT THIS COVERS THAT THE UNIT TESTS CANNOT: that the ENDPOINT is wired to the one home
(`pickup_actual.collected_total`, §48.10) rather than asking a door of its own; that the declared
totals and the GREEN rule are untouched; and WHICH ORG'S envelopes answer a request, since every
tenant's rows share these physical tables.
"""
import pytest

ORG_HOUSE = "00000000-0000-0000-0000-000000000001"     # Cellfonz R Us ("boost" in the report)
ORG_LUXE = "854f6d7b-6590-4e4d-88ab-646f560d4f4c"      # Luxelink Wireless LLC
ORG_NYL = "ba084e25-adcf-4d4d-9cc5-d3728775513f"       # NY LOGISTICS
ORG_VZONE = "f4f1c16e-2acf-4221-854a-c29a605754a7"     # Vzone — no pickups at all
ORGS = (ORG_HOUSE, ORG_LUXE, ORG_NYL, ORG_VZONE)

BOARD = "/api/v1/closing/deposit-accountability"
DAY = "2026-11-05"

#: The live row, verbatim.
LIVE_DECLARED = 25.94
LIVE_HANDED = 0.0


def _row(org, store, emp, amount, *, basis="pos", disposition="handed_to_mgmt",
         deposit_amount=None, slip=None, counted=None, day=DAY, confirmed=False):
    r = {"id": f"p-{org[:4]}-{store}-{day}", "org_id": org, "close_date": day,
         "store_code": store, "employee_name": emp, "amount": amount, "amount_basis": basis,
         "picked_up": True, "picked_up_by": "Gerardo", "disposition": disposition,
         "declared_amount": amount, "mgmt_confirmed": confirmed}
    if deposit_amount is not None:
        r["deposit_amount"] = deposit_amount
    if slip:
        r["deposit_slip_path"] = slip
    if counted is not None:
        r.update({"actual_picked_amount": counted, "envelope_opened": True})
    return r


@pytest.fixture
def wired(monkeypatch, fake_supabase, app_module):
    monkeypatch.setattr("app.modules.closing.router.get_supabase", lambda: fake_supabase)
    fake_supabase.seed("storeops.stores", [
        {"org_id": o, "store_code": c, "address": f"{c} Broadway", "market": "Brooklyn",
         "is_active": True}
        for o in ORGS for c in ("B-559", "B-117", "7710")
    ])
    fake_supabase.seed("commcalc.cash_pickup", [
        # THE OWNER'S ROW: handed to management, $0.00 recorded, $25.94 declared.
        _row(ORG_HOUSE, "B-559", "Harsh Shah", LIVE_DECLARED, deposit_amount=LIVE_HANDED),
        # Deposited with a slip, $190.00 recorded against a $41.97 envelope (the 11/24 shape).
        _row(ORG_HOUSE, "B-117", "Radhika", 41.97, disposition="deposited",
             deposit_amount=190.0, slip="s.pdf"),
        # Another tenant, SAME store-day key, different figures entirely.
        _row(ORG_LUXE, "B-559", "Naima", 777.0, deposit_amount=700.0),
        # A count at pickup, which outranks every later door.
        _row(ORG_NYL, "7710", "Zohaib Ali", 50.0, basis="off", counted=47.0),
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
    def test_handed_over_reports_the_zero_that_was_recorded(self, wired, api_client):
        r = _day(_board(api_client, ORG_HOUSE), "B-559")
        assert r["handed_collected"]["collected_total"] == LIVE_HANDED, \
            "the board showed 25.94 under 'Handed over' before this change"
        assert r["handed_collected"]["measured_rows"] == 1
        assert r["handed_collected"]["by_source"]["deposit_record"] == 1

    def test_the_declared_expectation_is_still_reported_beside_it(self, wired, api_client):
        r = _day(_board(api_client, ORG_HOUSE), "B-559")
        assert r["handed_total"] == LIVE_DECLARED
        assert r["picked_total"] == LIVE_DECLARED

    def test_the_green_rule_is_untouched(self, wired, api_client):
        """Handed and not yet confirmed is not accounted — a number never decided that."""
        assert _day(_board(api_client, ORG_HOUSE), "B-559")["green"] is False


class TestTheOtherDoors:
    def test_the_deposited_column_asks_the_same_door(self, wired, api_client):
        r = _day(_board(api_client, ORG_HOUSE), "B-117")
        assert r["deposited_total"] == 41.97                      # the declaration, unchanged
        assert r["deposited_collected"]["collected_total"] == 190.0

    def test_a_count_at_pickup_outranks_the_later_doors(self, wired, api_client):
        r = _day(_board(api_client, ORG_NYL), "7710")
        assert r["handed_collected"]["collected_total"] == 47.0
        assert r["handed_collected"]["by_source"]["counted_at_pickup"] == 1

    def test_a_state_with_no_envelopes_is_absent_never_zero(self, wired, api_client):
        r = _day(_board(api_client, ORG_HOUSE), "B-559")
        assert r["deposited_collected"]["collected_total"] is None
        assert r["undisposed_collected"]["collected_total"] is None


class TestEveryTenant:
    @pytest.mark.parametrize("org", ORGS)
    def test_every_tenant_gets_the_keys(self, wired, api_client, org):
        p = _board(api_client, org)
        assert "handed_collected_total" in p["summary"]
        assert "deposited_collected_total" in p["summary"]
        for row in p["rows"]:
            for k in ("deposited_collected", "handed_collected", "undisposed_collected"):
                assert k in row

    def test_one_tenants_record_never_answers_anothers_request(self, wired, api_client):
        assert _day(_board(api_client, ORG_LUXE), "B-559")["handed_collected"][
            "collected_total"] == 700.0
        assert _day(_board(api_client, ORG_HOUSE), "B-559")["handed_collected"][
            "collected_total"] == LIVE_HANDED

    def test_a_tenant_with_no_pickups_reads_as_absent(self, wired, api_client):
        p = _board(api_client, ORG_VZONE)
        assert p["rows"] == []
        assert p["summary"]["handed_collected_total"] is None

    def test_the_summary_totals_the_recorded_side(self, wired, api_client):
        s = _board(api_client, ORG_HOUSE)["summary"]
        assert s["handed_collected_total"] == 0.0
        assert s["deposited_collected_total"] == 190.0
        assert s["handed_total"] == LIVE_DECLARED                 # unchanged
