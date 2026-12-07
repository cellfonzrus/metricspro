"""The cash a DM actually collected has ONE home, and it asks every door the figure can enter by.

OWNER REPORT 2026-12-07, verbatim: *"On the cash pick up screen for boost when Rajiv updates that
he picked up 190 instead of 210 the system still captures 210 and the 3 way recon reflects 210
where as the 3 way recon and all related reports should show the actual cash picked by the dm or
the management, this is for 11/24 for 559 broadway store check and fix platform wide."*

MEASURED IN PRODUCTION (B-559, 2026-11-24, Radhika, house org) before the fix:

    daily_closing.t_cash          210.00   the rep's declaration — and the X-report agrees
    cash_pickup.amount             41.97   the envelope snapshot, 'pos' basis
    cash_pickup.deposit_amount    190.00   what Rajiv recorded  <-- READ BY NOBODY
    cash_pickup.actual_picked_amount  None the only field the readers asked

THE CLASS. "How much cash was actually collected" can be recorded at FOUR doors — the DM's count
at pickup (`actual_picked_amount`, mig 949), management's later count (`envelope_count.
counted_amount`, mig 936), the deposit/hand-over record (`deposit_amount`, mig 089/942), and the
rep's own declaration as the fallback. Every reader asked `actual_picked_amount` alone, through
`has_actual`, so a figure entered at any other door read as ABSENT and the surface fell back to
the declaration. Platform-wide that is 88 `cash_pickup` rows and 55 `billpay_pickup` rows whose
recorded figure nothing reads (measured 2026-12-07).

So the fix is one home — `collected_figures` / `collected_total` — that asks every door, NAMES
which one answered, and never lets an unmeasured declaration pass itself off as a measurement.
"""
import pytest

from app.modules.closing import pickup_actual as PA


#: The live row, as production holds it.
LIVE_B559 = {"store_code": "B-559", "close_date": "2026-11-24", "employee_name": "Radhika",
             "amount": 41.97, "amount_basis": "pos", "actual_picked_amount": None,
             "deposit_amount": 190.0, "disposition": "deposited", "picked_up_by": "Gerardo"}
LIVE_DECLARED_DRAWER = 210.0


class TestEveryDoorIsAsked:
    def test_the_dm_count_at_pickup_answers_first(self):
        f = PA.collected_figures({"amount": 300.0, "actual_picked_amount": 290.0,
                                  "deposit_amount": 280.0})
        assert f["amount"] == 290.0
        assert f["source"] == PA.COLLECTED_FROM_PICKUP_COUNT
        assert f["measured"] is True

    def test_a_deposit_record_answers_when_nobody_counted_at_pickup(self):
        f = PA.collected_figures(LIVE_B559)
        assert f["amount"] == 190.0, "Rajiv's figure, not the envelope snapshot"
        assert f["source"] == PA.COLLECTED_FROM_DEPOSIT
        assert f["measured"] is True

    def test_managements_own_count_answers_when_it_is_the_only_one(self):
        f = PA.collected_figures({"amount": 100.0}, mgmt_counted=96.0)
        assert f["amount"] == 96.0
        assert f["source"] == PA.COLLECTED_FROM_MGMT_COUNT
        assert f["measured"] is True

    def test_the_declaration_is_the_last_resort_and_says_it_is_not_measured(self):
        f = PA.collected_figures({"amount": 210.0})
        assert f["amount"] == 210.0
        assert f["source"] == PA.COLLECTED_FROM_DECLARED
        assert f["measured"] is False

    def test_a_pickup_count_outranks_managements_later_count(self):
        """Both are real counts; this one is the cash PICKED UP, which is what the surface asks."""
        f = PA.collected_figures({"amount": 100.0, "actual_picked_amount": 99.0}, mgmt_counted=98.0)
        assert f["amount"] == 99.0
        assert f["source"] == PA.COLLECTED_FROM_PICKUP_COUNT

    def test_every_door_is_reported_beside_the_answer(self):
        f = PA.collected_figures(LIVE_B559, mgmt_counted=188.0)
        assert f["declared"] == 41.97
        assert f["counted"] is None
        assert f["mgmt_counted"] == 188.0
        assert f["deposited"] == 190.0


class TestAbsenceIsNeverAZeroAndZeroIsNeverAbsence:
    @pytest.mark.parametrize("blank", [None, "", "   "])
    def test_a_blank_figure_at_a_door_does_not_answer(self, blank):
        f = PA.collected_figures({"amount": 55.0, "actual_picked_amount": blank,
                                  "deposit_amount": blank})
        assert f["source"] == PA.COLLECTED_FROM_DECLARED
        assert f["amount"] == 55.0

    def test_a_recorded_zero_IS_a_measurement(self):
        """An empty bag is a fact somebody recorded, not a missing answer."""
        f = PA.collected_figures({"amount": 55.0, "actual_picked_amount": 0})
        assert f["amount"] == 0.0
        assert f["source"] == PA.COLLECTED_FROM_PICKUP_COUNT
        assert f["measured"] is True

    def test_a_row_with_nothing_at_all_reports_no_figure_rather_than_zero(self):
        f = PA.collected_figures({})
        assert f["amount"] is None
        assert f["measured"] is False
        assert f["source"] == PA.COLLECTED_FROM_DECLARED


class TestBothWireShapes:
    def test_the_list_endpoints_spelling_is_understood(self):
        """`/closing/pickups` names the snapshot `cash` and the count `actual_amount`."""
        f = PA.collected_figures({"cash": 41.97, "actual_amount": 40.0})
        assert f["declared"] == 41.97
        assert f["amount"] == 40.0
        assert f["source"] == PA.COLLECTED_FROM_PICKUP_COUNT


class TestWhatTheSurfaceSays:
    def test_the_label_names_the_door_the_figure_came_in_by(self):
        assert "deposit" in PA.collected_figures(LIVE_B559)["label"].lower()
        assert "pickup" in PA.collected_figures(
            {"amount": 9.0, "actual_picked_amount": 9.0})["label"].lower()

    def test_an_unmeasured_row_says_nobody_counted_it(self):
        lbl = PA.collected_figures({"amount": 210.0})["label"].lower()
        assert "declared" in lbl
        assert "counted" in lbl


class TestTheTotal:
    ROWS = [
        {"amount": 100.0, "actual_picked_amount": 90.0},     # counted
        {"amount": 50.0, "deposit_amount": 45.0},            # deposit door
        {"amount": 30.0},                                    # nobody measured it
    ]

    def test_the_collected_total_takes_the_measured_figure_at_each_door(self):
        t = PA.collected_total(self.ROWS)
        assert t["collected_total"] == 165.0        # 90 + 45 + 30
        assert t["measured_total"] == 135.0         # 90 + 45
        assert t["measured_rows"] == 2
        assert t["unmeasured_rows"] == 1

    def test_the_declared_total_is_reported_beside_it_so_the_gap_is_visible(self):
        t = PA.collected_total(self.ROWS)
        assert t["declared_total"] == 180.0
        assert t["measured_vs_declared"] == -15.0   # 135 − 150, over the measured rows only

    def test_a_total_over_nothing_is_absent_not_zero(self):
        t = PA.collected_total([])
        assert t["collected_total"] is None
        assert t["measured_total"] is None
        assert t["measured_rows"] == 0

    def test_each_door_is_counted_so_a_surface_can_say_where_the_figures_came_from(self):
        t = PA.collected_total(self.ROWS)
        assert t["by_source"][PA.COLLECTED_FROM_PICKUP_COUNT] == 1
        assert t["by_source"][PA.COLLECTED_FROM_DEPOSIT] == 1
        assert t["by_source"][PA.COLLECTED_FROM_DECLARED] == 1


class TestTheShortOverVerdictIsNotTouched:
    """A DEPOSIT is not a count of the bag, so it may never feed the short/over accusation.

    `row_variance` compares a COUNT against the envelope on the same basis. A deposit can
    legitimately differ from the pickup (the DM keeps change back), and 5 live `cash_pickup` rows
    carry both figures with different values. Letting the deposit into the variance would invent a
    shortage out of an ordinary float.
    """
    def test_a_deposit_only_row_still_has_no_pickup_variance(self):
        assert PA.row_variance(LIVE_B559) is None
        assert PA.has_actual(LIVE_B559) is False

    def test_but_it_does_have_a_collected_figure(self):
        assert PA.collected_figures(LIVE_B559)["measured"] is True


class TestTheDifferenceRefusesACROSSBases:
    """A whole-bag figure minus a NETTED envelope is not a variance — it is the netting.

    Found while verifying the fix against production: B-559 on 2026-11-24 collected $190.00 against
    a stored envelope of $41.97, whose `amount_basis` is `pos` — the envelope had the bill-pay cash
    netted out of it, and the bag did not. The first draft of `collected_total` reported that as
    `measured_vs_declared` +$148.03, which is the exact defect `pickup_actual.row_variance` already
    refuses (§48.9 / the 2026-10-10 basis gate). `billpay_netting.count_comparable` is the one home
    for that judgement, so the difference asks it rather than holding an opinion.
    """
    NETTED = {"amount": 41.97, "amount_basis": "pos", "deposit_amount": 190.0}
    WHOLE = {"amount": 200.0, "amount_basis": "none", "actual_picked_amount": 190.0}

    def test_a_netted_envelope_is_left_out_of_the_difference(self):
        t = PA.collected_total([self.NETTED])
        assert t["measured_vs_declared"] is None
        assert t["incomparable_rows"] == 1

    def test_a_comparable_envelope_still_gets_its_difference(self):
        t = PA.collected_total([self.WHOLE])
        assert t["measured_vs_declared"] == -10.0
        assert t["incomparable_rows"] == 0

    def test_a_mixed_day_reports_only_the_comparable_part_and_says_how_many_it_left_out(self):
        t = PA.collected_total([self.NETTED, self.WHOLE])
        assert t["measured_vs_declared"] == -10.0
        assert t["incomparable_rows"] == 1
        assert t["collected_total"] == 380.0, "both figures still count as collected"

    def test_the_collected_figure_itself_is_never_withheld_over_a_basis(self):
        """The basis gates the COMPARISON, never the measurement — the money was collected."""
        f = PA.collected_figures(self.NETTED)
        assert f["amount"] == 190.0
        assert f["comparable"] is False
