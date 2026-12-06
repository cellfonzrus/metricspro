"""Unit: a deposit or hand-over is scored against THE ENVELOPE's expected cash — index §48.9.

Owner report 2026-12-05, verbatim: *"Rajiv just tried to update the cash at 5135 before picking up
and corrected the amount but the share did not correct the amount and it took around 668 as it was
showing earlier and went to the management step"*.

The pure half of the fix: `pickup_actual.disposition_expected` / `disposition_match` are the one
home for "what figure is this disposition scored against, and may it be scored at all", and
`reported_figures` / `reported_total` are the one home for what a pickup summary SAYS. The live rows
that proved the defect are replayed in §THE LIVE ROWS below — they are the regression.
"""
import pytest

from app.modules.closing import pickup_actual as pa


def _env(amount, basis="off", counted=None, **kw):
    row = {"amount": amount, "amount_basis": basis}
    if counted is not None:
        row["actual_picked_amount"] = counted
    row.update(kw)
    return row


class TestTheExpectedFigureIsTheEnvelopes:
    def test_it_is_the_envelopes_own_amount(self):
        assert pa.disposition_expected(_env(274.52), "cash_pickup")["amount"] == 274.52

    def test_it_names_where_it_came_from(self):
        e = pa.disposition_expected(_env(274.52), "cash_pickup")
        assert e["source"] == pa.EXPECTED_FROM_ENVELOPE

    def test_an_absent_envelope_has_no_expected_figure_and_says_so(self):
        e = pa.disposition_expected(None, "cash_pickup")
        assert e["amount"] is None and e["source"] == pa.EXPECTED_ENVELOPE_ABSENT and e["reason"]

    def test_a_missing_snapshot_is_absence_not_zero(self):
        e = pa.disposition_expected({"amount_basis": "off"}, "cash_pickup")
        assert e["amount"] is None and e["comparable"] is False

    def test_a_zero_snapshot_is_a_figure(self):
        assert pa.disposition_expected(_env(0), "cash_pickup")["amount"] == 0.0

    def test_it_carries_the_count_already_recorded_so_a_caller_can_offer_the_correction(self):
        assert pa.disposition_expected(_env(661.84, counted=370), "cash_pickup")["counted"] == 370.0

    def test_no_count_recorded_is_none_never_zero(self):
        assert pa.disposition_expected(_env(661.84), "cash_pickup")["counted"] is None

    def test_the_basis_comes_from_the_one_home_and_the_billpay_sibling_is_never_refused(self):
        # billpay_pickup has no amount_basis column by construction — it must still be comparable.
        e = pa.disposition_expected({"amount": 500.0}, "billpay_pickup")
        assert e["comparable"] is True and e["amount_basis"] == "off"

    def test_a_pos_netted_envelope_cannot_be_scored_and_the_reason_is_stated(self):
        e = pa.disposition_expected(_env(661.84, basis="pos"), "cash_pickup")
        assert e["comparable"] is False and "POS" in e["reason"]


class TestTheVerdictRefusesRatherThanAccuses:
    def test_a_short_handover_on_a_comparable_basis_is_flagged(self):
        v = pa.disposition_match(pa.disposition_expected(_env(274.52), "cash_pickup"), 268.0)
        assert (v["matched"], v["flagged"], v["variance"]) == (False, True, -6.52)

    def test_within_a_dollar_is_a_match(self):
        v = pa.disposition_match(pa.disposition_expected(_env(139.23), "cash_pickup"), 140.0)
        assert v["matched"] is True and v["flagged"] is False

    def test_an_uncomparable_basis_is_neither_flagged_nor_matched(self):
        v = pa.disposition_match(pa.disposition_expected(_env(661.84, basis="pos"), "cash_pickup"),
                                 370.0)
        assert v["matched"] is None and v["flagged"] is False and v["reason"]

    def test_no_figure_received_is_not_a_shortage(self):
        v = pa.disposition_match(pa.disposition_expected(_env(274.52), "cash_pickup"), None)
        assert v["matched"] is None and v["flagged"] is False

    def test_a_blank_figure_received_is_not_a_zero(self):
        v = pa.disposition_match(pa.disposition_expected(_env(274.52), "cash_pickup"), "")
        assert v["matched"] is None and v["flagged"] is False

    def test_zero_received_on_a_comparable_basis_is_a_real_finding(self):
        v = pa.disposition_match(pa.disposition_expected(_env(274.52), "cash_pickup"), 0)
        assert v["flagged"] is True and v["variance"] == -274.52


class TestTheLiveRows:
    """The eight envelopes Rajiv counted and handed over on 2026-12-05, as production stored them.

    `stored` is what the hand-over wrote as the expected figure before this fix — the whole declared
    drawer — and `flagged` is what it concluded. Seven of the eight were accusations of a shortage
    that was the bill-payment cash collected on the other screen.
    """
    LIVE = [
        # store, day, envelope, basis, counted, drawer-that-was-used
        ("B-196", "2026-11-30", 274.52, "pos", 268.0, 715.00),
        ("B-196", "2026-12-01", 661.84, "pos", 370.0, 1340.00),
        ("B-196", "2026-12-02", 380.40, "pos", 373.0, 1606.00),
        ("B-196", "2026-12-03", 300.69, "pos", 300.0, 1200.00),
        ("B-652", "2026-11-30", 20.00, "pos", 25.0, 321.00),
        ("B-652", "2026-12-01", 288.19, "pos", 245.0, 1326.00),
        ("B-652", "2026-12-02", 11.00, "pos", 11.0, 380.47),
        ("B-652", "2026-12-03", 139.23, "pos", 140.0, 1071.00),
    ]

    @pytest.mark.parametrize("store,day,envelope,basis,counted,drawer", LIVE)
    def test_the_expected_figure_is_the_envelope_not_the_drawer(
            self, store, day, envelope, basis, counted, drawer):
        e = pa.disposition_expected(_env(envelope, basis=basis, counted=counted), "cash_pickup")
        assert e["amount"] == envelope
        assert e["amount"] != drawer

    @pytest.mark.parametrize("store,day,envelope,basis,counted,drawer", LIVE)
    def test_none_of_them_is_flagged_any_more(self, store, day, envelope, basis, counted, drawer):
        e = pa.disposition_expected(_env(envelope, basis=basis, counted=counted), "cash_pickup")
        assert pa.disposition_match(e, counted)["flagged"] is False

    @pytest.mark.parametrize("store,day,envelope,basis,counted,drawer", LIVE)
    def test_and_the_old_comparison_really_did_accuse_them(
            self, store, day, envelope, basis, counted, drawer):
        # The defect, asserted rather than described: scored against the drawer, each reads short.
        assert abs(counted - drawer) > pa.DISPOSITION_TOLERANCE


class TestWhatTheShareSays:
    def test_a_counted_envelope_reports_the_count(self):
        f = pa.reported_figures({"amount": 661.84, "actual_amount": 370})
        assert (f["figure"], f["counted_wins"], f["declared"]) == (370.0, True, 661.84)

    def test_an_uncounted_envelope_reports_the_snapshot(self):
        f = pa.reported_figures({"amount": 661.84})
        assert (f["figure"], f["counted_wins"], f["counted"]) == (661.84, False, None)

    def test_either_wire_spelling_of_the_count_is_read(self):
        assert pa.reported_figures({"cash": 50, "actual_picked_amount": 44})["figure"] == 44.0

    def test_a_counted_zero_is_a_count_not_an_absence(self):
        f = pa.reported_figures({"amount": 100, "actual_amount": 0})
        assert f["counted_wins"] is True and f["figure"] == 0.0

    def test_the_totals_report_both_and_name_how_many_were_counted(self):
        t = pa.reported_total([{"amount": 661.84, "actual_amount": 370}, {"amount": 20.0}])
        assert t == {"declared_total": 681.84, "figure_total": 390.0,
                     "counted_total": 370.0, "counted_rows": 1}

    def test_nobody_counted_anything_is_absence_never_a_zero_total(self):
        t = pa.reported_total([{"amount": 5.0}])
        assert t["counted_total"] is None and t["counted_rows"] == 0

    def test_tonights_batch_reports_the_two_totals_the_owner_needed_to_see(self):
        items = ([{"amount": a, "actual_amount": c} for _, _, a, _, c, _ in TestTheLiveRows.LIVE]
                 + [{"amount": 4.66}, {"amount": 36.94}, {"amount": 0.0}, {"amount": 115.23}])
        t = pa.reported_total(items)
        assert t["counted_rows"] == 8
        assert t["counted_total"] == 1732.0        # what was actually in the bags
        assert t["declared_total"] == 2232.70      # what the share used to announce alone
