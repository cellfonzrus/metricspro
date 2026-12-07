"""Integration: the pickup list, its bill-pay sibling and the 3-WAY RECON report what was actually
collected — the figure the DM or management recorded, not the rep's declaration.

OWNER REPORT 2026-12-07, verbatim: *"On the cash pick up screen for boost when Rajiv updates that
he picked up 190 instead of 210 the system still captures 210 and the 3 way recon reflects 210
where as the 3 way recon and all related reports should show the actual cash picked by the dm or
the management, this is for 11/24 for 559 broadway store check and fix platform wide."*

MEASURED IN PRODUCTION before the fix (B-559, 2026-11-24, Radhika, house org): the rep declared
`t_cash` 210.00, the X-report agreed at 210.00, Rajiv's 190.00 was stored in
`cash_pickup.deposit_amount`, `actual_picked_amount` was NULL — and the 3-way recon's cash leg
returned 210.00 with no mention of the 190.00 anywhere in the payload. Platform-wide: 88
`cash_pickup` and 55 `billpay_pickup` rows carry a figure at that door and no pickup count.

Real routing, the real router bodies, the real one homes, over the in-memory database double, with
conftest blocking every outbound socket (there is no staging Supabase — docs/TESTING.md).

WHAT THIS COVERS THAT THE UNIT TESTS CANNOT:

  · that the three ENDPOINTS are wired to `pickup_actual.collected_figures` / `collected_total`,
    rather than each asking `actual_picked_amount` on its own again — the defect was never in the
    arithmetic, it was in which field the readers asked for;
  · that the 3-way recon's first three legs are UNCHANGED: the drawer really did hold 210.00, so
    rewriting the closing leg to 190.00 would turn a correct declaration into a false error;
  · WHICH ORG'S ENVELOPE ANSWERS A REQUEST — every tenant's rows share these physical tables;
  · that a tenant with no pickup rows at all still gets an honest answer rather than a zero.
"""
import pytest

ORG_HOUSE = "00000000-0000-0000-0000-000000000001"     # Cellfonz R Us ("boost" in the report)
ORG_LUXE = "854f6d7b-6590-4e4d-88ab-646f560d4f4c"      # Luxelink Wireless LLC
ORG_NYL = "ba084e25-adcf-4d4d-9cc5-d3728775513f"       # NY LOGISTICS
ORG_VZONE = "f4f1c16e-2acf-4221-854a-c29a605754a7"     # Vzone — declares no pickups at all
ORGS = (ORG_HOUSE, ORG_LUXE, ORG_NYL, ORG_VZONE)

PICKUPS = "/api/v1/closing/pickups"
BP_PICKUPS = "/api/v1/closing/billpay-pickups"
THREE_WAY = "/api/v1/closing/tender-recon-3way"
DAY = "2026-11-24"

#: The live figures, so a regression reads as the owner's own row.
LIVE_DRAWER = 210.0
LIVE_ENVELOPE = 41.97
LIVE_DEPOSIT = 190.0


def _pickup(org, store, emp, amount, basis="off", counted=None, deposited=None, day=DAY):
    row = {"id": f"p-{org[:4]}-{store}-{emp}-{day}", "org_id": org, "close_date": day,
           "store_code": store, "store_name": store, "employee_name": emp,
           "amount": amount, "amount_basis": basis, "picked_up": True, "picked_up_by": "Gerardo"}
    if counted is not None:
        row.update({"actual_picked_amount": counted, "envelope_opened": True,
                    "actual_counted_by": "Rajiv"})
    if deposited is not None:
        row.update({"deposit_amount": deposited, "disposition": "deposited"})
    return row


def _closing(org, store, emp, t_cash, epay_on_cash=0.0, day=DAY):
    return {"id": f"c-{org[:4]}-{store}-{emp}-{day}", "org_id": org, "close_date": day,
            "store_code": store, "store_name": store, "store_address": f"{store} Broadway",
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
        # THE OWNER'S ROW: nobody counted at pickup, Rajiv recorded 190.00 at the deposit door.
        _pickup(ORG_HOUSE, "B-559", "Radhika", LIVE_ENVELOPE, "pos", deposited=LIVE_DEPOSIT),
        # A count at pickup, on a comparable basis, $5 short of its envelope.
        _pickup(ORG_HOUSE, "B-151", "Rohit", 100.0, "off", counted=95.0),
        # Collected and nobody measured it: the declaration stands and SAYS it was never counted.
        _pickup(ORG_HOUSE, "B-117", "Rana", 60.0, "off"),
        # Another tenant, SAME store-day keys, different figures entirely.
        _pickup(ORG_LUXE, "B-559", "Radhika", 777.0, "off", deposited=700.0),
        _pickup(ORG_NYL, "7710", "Zohaib Ali", 47.0, "off", counted=47.0),
    ])
    fake_supabase.seed("commcalc.billpay_pickup", [
        _pickup(ORG_HOUSE, "B-559", "Radhika", 20.0, None, deposited=18.0),
    ])
    fake_supabase.seed("commcalc.daily_closing", [
        _closing(ORG_HOUSE, "B-559", "Radhika", LIVE_DRAWER, 20.0),
        _closing(ORG_HOUSE, "B-151", "Rohit", 100.0),
        _closing(ORG_HOUSE, "B-117", "Rana", 60.0),
        _closing(ORG_LUXE, "B-559", "Radhika", 777.0),
        _closing(ORG_NYL, "7710", "Zohaib Ali", 47.0),
    ])
    # Management's own later count of one envelope — the other door the owner named.
    fake_supabase.seed("commcalc.envelope_count", [
        {"id": "ec-1", "org_id": ORG_HOUSE, "closing_row_id": "c-0000-B-117-Rana-" + DAY,
         "store_code": "B-117", "close_date": DAY, "employee_name": "Rana",
         "expected_amount": 60.0, "counted_amount": 58.0, "variance": -2.0, "status": "short",
         "counted_by": "management", "basis": None},
    ])
    return app_module


def _envelopes(client, org, path=PICKUPS, day=DAY):
    r = client.get(f"{path}?date={day}&org_id={org}")
    assert r.status_code == 200, r.text
    return r.json()


def _store(payload, code):
    for s in payload["stores"]:
        if s["store_code"] == code:
            return s
    raise AssertionError(f"{code} not in {[s['store_code'] for s in payload['stores']]}")


class TestTheOwnersRow:
    def test_the_pickup_list_reports_rajivs_figure_not_the_declaration(self, wired, api_client):
        e = next(x for x in _envelopes(api_client, ORG_HOUSE)["envelopes"]
                 if x["store_code"] == "B-559")
        assert e["collected_amount"] == LIVE_DEPOSIT
        assert e["collected_measured"] is True
        assert e["collected_source"] == "deposit_record"

    def test_and_names_the_door_it_came_in_by(self, wired, api_client):
        e = next(x for x in _envelopes(api_client, ORG_HOUSE)["envelopes"]
                 if x["store_code"] == "B-559")
        assert "deposit" in e["collected_label"].lower()
        assert "190" in e["collected_label"]

    def test_the_three_way_recon_carries_the_collected_figure(self, wired, api_client):
        r = api_client.get(f"{THREE_WAY}?date={DAY}&org_id={ORG_HOUSE}")
        assert r.status_code == 200, r.text
        col = _store(r.json(), "B-559")["collected"]
        assert col["amount"] == LIVE_DEPOSIT, "the recon reflected 210.00 before this change"
        assert col["measured_envelopes"] == 1
        assert col["by_source"]["deposit_record"] == 1

    def test_the_declaration_legs_are_UNCHANGED_because_the_drawer_really_held_210(
            self, wired, api_client):
        """The rep was right and the X-report agreed. Rewriting this leg would blame her."""
        r = api_client.get(f"{THREE_WAY}?date={DAY}&org_id={ORG_HOUSE}")
        cash = next(t for t in _store(r.json(), "B-559")["tenders"] if t["tender"] == "cash")
        assert cash["closing"] == LIVE_DRAWER

    def test_the_recon_refuses_to_subtract_a_bag_from_a_netted_envelope(self, wired, api_client):
        """190.00 − 41.97 is the netting, not a shortage (the 2026-10-10 basis gate)."""
        r = api_client.get(f"{THREE_WAY}?date={DAY}&org_id={ORG_HOUSE}")
        col = _store(r.json(), "B-559")["collected"]
        assert col["measured_vs_declared"] is None
        assert col["incomparable_envelopes"] == 1


class TestTheOtherDoors:
    def test_a_count_at_pickup_still_wins_and_still_gets_its_difference(self, wired, api_client):
        e = next(x for x in _envelopes(api_client, ORG_HOUSE)["envelopes"]
                 if x["store_code"] == "B-151")
        assert e["collected_amount"] == 95.0
        assert e["collected_source"] == "counted_at_pickup"
        assert e["pickup_variance"] == -5.0

    def test_managements_own_count_answers_where_it_is_the_only_one(self, wired, api_client):
        e = next(x for x in _envelopes(api_client, ORG_HOUSE)["envelopes"]
                 if x["store_code"] == "B-117")
        assert e["collected_amount"] == 58.0
        assert e["collected_source"] == "counted_by_management"

    def test_the_billpay_sibling_goes_through_the_same_door(self, wired, api_client):
        e = next(x for x in _envelopes(api_client, ORG_HOUSE, BP_PICKUPS)["envelopes"]
                 if x["store_code"] == "B-559")
        assert e["collected_amount"] == 18.0
        assert e["collected_source"] == "deposit_record"


class TestTheTotals:
    def test_the_days_collected_total_takes_each_envelopes_own_figure(self, wired, api_client):
        t = _envelopes(api_client, ORG_HOUSE)
        # 190.00 (deposit) + 95.00 (counted) + 58.00 (management's count)
        assert t["collected_total"] == 343.0
        assert t["collected_measured_rows"] == 3
        assert t["collected_unmeasured_rows"] == 0

    def test_the_declared_total_is_reported_beside_it(self, wired, api_client):
        """The list's declared figure is the envelope it computes LIVE from the closing (`cash`),
        not the stored snapshot — so B-559 declares the whole 210.00 drawer here. Both totals are
        that same figure, which is the point: the collected total is the one that moved."""
        t = _envelopes(api_client, ORG_HOUSE)
        expected = round(LIVE_DRAWER + 100.0 + 60.0, 2)
        assert t["collected_declared_total"] == expected
        assert t["collected_cash"] == expected, "the declared side is unchanged"

    def test_the_count_only_tiles_are_unchanged_so_the_short_over_chips_still_mean_the_bag(
            self, wired, api_client):
        t = _envelopes(api_client, ORG_HOUSE)
        assert t["collected_actual"] == 95.0
        assert t["collected_actual_envelopes"] == 1
        assert t["collected_actual_missing"] == 2


class TestEveryTenant:
    @pytest.mark.parametrize("org", ORGS)
    def test_every_tenant_gets_the_collected_keys(self, wired, api_client, org):
        t = _envelopes(api_client, org)
        for k in ("collected_total", "collected_measured_rows",
                  "collected_unmeasured_rows", "collected_by_source"):
            assert k in t, f"{k} missing for {org}"

    def test_one_tenants_figure_never_answers_anothers_request(self, wired, api_client):
        luxe = next(x for x in _envelopes(api_client, ORG_LUXE)["envelopes"]
                    if x["store_code"] == "B-559")
        assert luxe["collected_amount"] == 700.0, "the house org's 190.00 must not leak"
        house = next(x for x in _envelopes(api_client, ORG_HOUSE)["envelopes"]
                     if x["store_code"] == "B-559")
        assert house["collected_amount"] == LIVE_DEPOSIT

    def test_a_tenant_that_declares_no_pickups_reads_as_absent_never_as_zero(
            self, wired, api_client):
        t = _envelopes(api_client, ORG_VZONE)
        assert t["collected_total"] is None
        assert t["collected_measured_total"] is None
        assert t["collected_measured_rows"] == 0

    def test_managements_count_does_not_cross_tenants_either(self, wired, api_client):
        """The envelope_count row is the house org's; Luxelink's same-key envelope must not see it."""
        luxe = next(x for x in _envelopes(api_client, ORG_LUXE)["envelopes"]
                    if x["store_code"] == "B-559")
        assert luxe["collected_source"] == "deposit_record"
