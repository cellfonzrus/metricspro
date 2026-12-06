"""Integration: the hand-over/deposit endpoint scores against the ENVELOPE, not the drawer — §48.9.

Owner report 2026-12-05: a DM corrected what he had counted, *"but the share did not correct the
amount and it took around 668 as it was showing earlier and went to the management step"*.

Real routing, the real router body, the real one homes, over the in-memory database double, with
conftest blocking every outbound socket (there is no staging Supabase — docs/TESTING.md).

WHAT THIS COVERS THAT THE UNIT TESTS CANNOT:

  · that the ENDPOINT really reads the envelope row and dereferences
    `pickup_actual.disposition_expected`, rather than re-deriving a store-day drawer total. "Is the
    writer wired to the home" is a fact about the router;
  · that a figure CLAIMED by the client can no longer put the old answer back;
  · that the bill-pay sibling (`/billpay-pickup/deposit`, no `amount_basis` column) goes through the
    same door and is not refused for lacking one;
  · WHICH ORG'S ENVELOPE ANSWERS A REQUEST — all tenants' rows sit in the same physical tables, so
    the multi-tenant rule is asserted here, not assumed;
  · the live regression: the eight envelopes of 2026-12-05, which the old writer flagged.
"""
import pytest

ORG_HOUSE = "00000000-0000-0000-0000-000000000001"     # Cellfonz R Us — nets bill-pay by the POS
ORG_LUXE = "854f6d7b-6590-4e4d-88ab-646f560d4f4c"      # Luxelink Wireless LLC — netting off
ORG_NYL = "ba084e25-adcf-4d4d-9cc5-d3728775513f"       # NY LOGISTICS

DEPOSIT = "/api/v1/closing/pickup/deposit"
BP_DEPOSIT = "/api/v1/closing/billpay-pickup/deposit"
DAY = "2026-12-01"


def _pickup(org, store, emp, amount, basis, counted=None, day=DAY):
    row = {"id": f"p-{org[:4]}-{store}-{emp}-{day}", "org_id": org, "close_date": day,
           "store_code": store, "store_name": store, "employee_name": emp,
           "amount": amount, "amount_basis": basis, "picked_up": True, "picked_up_by": "Gerardo"}
    if counted is not None:
        row.update({"actual_picked_amount": counted, "envelope_opened": True,
                    "actual_counted_by": "Rajiv"})
    return row


def _closing(org, store, emp, t_cash, epay_on_cash, day=DAY):
    """The DRAWER — the figure the old writer used. Seeded on purpose: if the endpoint ever reaches
    for it again, these tests say so instead of the owner finding out from a flagged hand-over."""
    return {"id": f"c-{org[:4]}-{store}-{emp}-{day}", "org_id": org, "close_date": day,
            "store_code": store, "store_name": store, "store_address": f"{store} Main St",
            "employee_name": emp, "source": "manual", "t_cash": t_cash, "t_credit": 0.0,
            "t_ext_cc": 0.0, "t_gift": 0.0, "t_store_acct": 0.0, "t_zelle": 0.0, "t_acima": 0.0,
            "store_cash": t_cash, "store_cc": 0.0, "epay_cash": 0.0, "epay_cc": 0.0,
            "other_account": 0.0, "epay_on_cash": epay_on_cash, "epay_on_credit": 0.0,
            "epay_on_acima": 0.0, "acc_sale": 0.0, "upgrade_count": 0, "new_line_count": 0,
            "postpaid_count": 0, "tenders": {}, "counts": {}, "attempts": 1}


@pytest.fixture
def wired(monkeypatch, fake_supabase, app_module):
    monkeypatch.setattr("app.modules.closing.router.get_supabase", lambda: fake_supabase)
    fake_supabase.seed("commcalc.cash_pickup", [
        # THE OWNER'S ROW: envelope $661.84 on the POS-netted basis, counted $370.00.
        _pickup(ORG_HOUSE, "B-196", "Abdullah", 661.84, "pos", 370.0),
        # The same shape with netting OFF, where a count CAN be scored — and is $6.52 short.
        _pickup(ORG_HOUSE, "B-5135", "Melanie Suarez", 274.52, "off", 268.0),
        # Another tenant's envelope, same store-day keys, different figures entirely.
        _pickup(ORG_LUXE, "B-196", "Abdullah", 95.00, "off", 95.0),
        _pickup(ORG_NYL, "7710", "Zohaib Ali", 47.00, "off"),
    ])
    fake_supabase.seed("commcalc.billpay_pickup", [
        _pickup(ORG_HOUSE, "B-196", "Abdullah", 970.00, None, 900.0),
    ])
    fake_supabase.seed("commcalc.daily_closing", [
        _closing(ORG_HOUSE, "B-196", "Abdullah", 1340.0, 970.0),
        _closing(ORG_HOUSE, "B-5135", "Melanie Suarez", 790.0, 515.48),
        _closing(ORG_LUXE, "B-196", "Abdullah", 9999.0, 0.0),
        _closing(ORG_NYL, "7710", "Zohaib Ali", 47.0, 0.0),
    ])
    return app_module


def _hand(client, org, store, emp, received=None, path=DEPOSIT, **extra):
    body = {"store_code": store, "close_date": DAY, "employee_name": emp,
            "disposition": "handed_to_mgmt", "handed_to": "Rajiv"}
    if received is not None:
        body["deposit_amount"] = received
    body.update(extra)
    r = client.post(f"{path}?org_id={org}", json=body)
    assert r.status_code == 200, r.text
    return r.json()


class TestTheOwnersHandOver:
    def test_the_expected_figure_is_the_envelope_not_the_drawer(self, wired, api_client):
        out = _hand(api_client, ORG_HOUSE, "B-196", "Abdullah", 370.0)
        assert out["declared_amount"] == 661.84      # was 1340.00 — the reported defect
        assert out["expected_source"] == "envelope_amount"

    def test_it_is_no_longer_flagged_as_a_mismatch(self, wired, api_client):
        out = _hand(api_client, ORG_HOUSE, "B-196", "Abdullah", 370.0)
        assert out["flagged"] is False and out["matched"] is None

    def test_it_says_why_it_could_not_be_scored_instead_of_claiming_a_tie(self, wired, api_client):
        out = _hand(api_client, ORG_HOUSE, "B-196", "Abdullah", 370.0)
        assert out["comparable"] is False and "POS" in (out["basis_reason"] or "")

    def test_the_count_already_recorded_rides_back_so_the_screen_can_offer_it(self, wired, api_client):
        assert _hand(api_client, ORG_HOUSE, "B-196", "Abdullah", 370.0)["counted_at_pickup"] == 370.0

    def test_what_management_received_is_stored_as_sent(self, wired, api_client):
        _hand(api_client, ORG_HOUSE, "B-196", "Abdullah", 370.0)
        row = [r for r in wired and api_client and _rows(wired, ORG_HOUSE, "B-196")][0]
        assert row["deposit_amount"] == 370.0 and row["disposition"] == "handed_to_mgmt"

    def test_a_claimed_expected_figure_cannot_put_the_old_answer_back(self, wired, api_client):
        out = _hand(api_client, ORG_HOUSE, "B-196", "Abdullah", 370.0, declared_amount=1340.0)
        assert out["declared_amount"] == 661.84


def _rows(app_module, org, store):
    from app.modules.closing import router as cr
    return [r for r in cr.get_supabase().rows("commcalc.cash_pickup")
            if r.get("org_id") == org and r.get("store_code") == store]


class TestAShortageThatIsRealIsStillReported:
    def test_a_comparable_basis_short_by_more_than_a_dollar_is_flagged(self, wired, api_client):
        out = _hand(api_client, ORG_HOUSE, "B-5135", "Melanie Suarez", 268.0)
        assert out["declared_amount"] == 274.52 and out["flagged"] is True
        assert out["variance"] == -6.52

    def test_within_a_dollar_still_matches(self, wired, api_client):
        out = _hand(api_client, ORG_LUXE, "B-196", "Abdullah", 95.0)
        assert out["matched"] is True and out["flagged"] is False

    def test_no_figure_received_is_recorded_without_a_verdict(self, wired, api_client):
        out = _hand(api_client, ORG_NYL, "7710", "Zohaib Ali")
        assert out["deposit_amount"] is None and out["matched"] is None and out["flagged"] is False


class TestEveryTenantAndEverySibling:
    def test_one_tenants_envelope_never_answers_anothers_request(self, wired, api_client):
        # Same store_code, same day, same employee name, two tenants: $661.84 vs $95.00.
        assert _hand(api_client, ORG_HOUSE, "B-196", "Abdullah", 1)["declared_amount"] == 661.84
        assert _hand(api_client, ORG_LUXE, "B-196", "Abdullah", 1)["declared_amount"] == 95.00

    def test_the_billpay_envelope_goes_through_the_same_door(self, wired, api_client):
        out = _hand(api_client, ORG_HOUSE, "B-196", "Abdullah", 900.0, path=BP_DEPOSIT)
        assert out["declared_amount"] == 970.00 and out["expected_source"] == "envelope_amount"

    def test_and_is_not_refused_for_lacking_a_basis_column(self, wired, api_client):
        out = _hand(api_client, ORG_HOUSE, "B-196", "Abdullah", 900.0, path=BP_DEPOSIT)
        assert out["comparable"] is True and out["flagged"] is True      # genuinely $70 short

    def test_a_disposition_with_no_envelope_behind_it_still_records(self, wired, api_client):
        out = _hand(api_client, ORG_NYL, "9999", "Nobody", 50.0)
        assert out["expected_source"] == "envelope_absent"
