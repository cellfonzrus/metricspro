"""OWNER REPORT 2026-12-09 (store B-559, 2026-11-09), relayed verbatim:

    *"Check the cash deposit reconciliation for 11/09 for 559 I just entered 1256 from Rajiv's
    login as the cash picked up thr system still shows 1335.63 , 2 issues why is it not saving the
    amount entered as what was picked up and second the system should show where the discrepancy is
    coming from not just 79.63 short , the details of cash should be listed below where it is store
    cash or epay cash"*

MEASURED IN PRODUCTION (`commcalc.cash_pickup` row `b234875d`, B-559 / 2026-11-09, house org):
`amount` 1335.63, `actual_picked_amount` **1256.0**, `envelope_opened` true, `picked_up_by`
'Rajiv'. **The 1,256.00 saved.** The board showed 1,335.63 because its "Picked up" column reports
the DECLARED envelope — the §48.11 defect, one column over.

THE SECOND ASK IS THE ONE THAT NEEDS NEW DATA: a difference of $79.63 is not traceable from a
single number. The parts of the expected figure — the whole drawer, the bill-pay (ePay) cash taken
out of it on whichever basis, and the store cash that leaves — live in `GET /closing/pickups`,
which derives them through `billpay_netting.net_store_day`. The accountability board never saw
them, and re-deriving an envelope here would be the sibling derivation the house rules forbid, so
the board READS that one derivation and folds it.
"""
import pytest

from app.modules.closing.deposit_accountability import day_accountability, expected_breakdown

#: What `GET /closing/pickups` reports for the owner's envelope, by its own key names.
PARTS_559 = {"total_cash": 1335.63, "billpay_cash": 0.0, "billpay_basis": "none",
             "store_cash": 1335.63, "envelope_expected": 1335.63, "note": None}
#: An envelope whose drawer really was split, so the breakdown has something to explain.
PARTS_SPLIT = {"total_cash": 1326.0, "billpay_cash": 1081.0, "billpay_basis": "declared",
               "store_cash": 245.0, "envelope_expected": 245.0,
               "note": "declared bill-pay cash is collected on the bill-pay screen"}


def _row(store="B-559", day="2026-11-09", amount=1335.63, counted=1256.0, parts=None, **kw):
    r = {"store_code": store, "close_date": day, "employee_name": "Sunethri", "amount": amount,
         "amount_basis": "off", "picked_up": True, "picked_up_by": "Rajiv",
         "actual_picked_amount": counted, "envelope_opened": True, "disposition": None}
    if parts is not None:
        r["expected_parts"] = parts
    r.update(kw)
    return r


class TestTheCountIsTheCollectedFigure:
    def test_the_days_collected_total_is_rajivs_count_not_the_declaration(self):
        rows, _ = day_accountability([_row()])
        assert rows[0]["collected"]["collected_total"] == 1256.0
        assert rows[0]["picked_total"] == 1335.63         # the declaration, still reported
        assert rows[0]["envelopes"][0]["pickup_variance"] == -79.63


class TestTheBreakdownReachesTheBoard:
    def test_each_envelope_carries_the_parts_it_was_given(self):
        rows, _ = day_accountability([_row(parts=PARTS_559)])
        assert rows[0]["envelopes"][0]["expected_parts"] == PARTS_559

    def test_an_envelope_with_no_parts_says_so_rather_than_inventing_them(self):
        rows, _ = day_accountability([_row()])
        assert rows[0]["envelopes"][0]["expected_parts"] is None

    def test_the_day_folds_the_parts_of_every_envelope_that_left_the_store(self):
        rows, _ = day_accountability([_row(parts=PARTS_SPLIT),
                                      _row(parts=PARTS_SPLIT, amount=245.0, counted=245.0)])
        b = rows[0]["expected_breakdown"]
        assert b["total_cash"] == 2652.0
        assert b["billpay_cash"] == 2162.0
        assert b["store_cash"] == 490.0
        assert b["envelopes"] == 2 and b["missing_parts"] == 0

    def test_it_names_which_basis_the_billpay_figure_came_from(self):
        rows, _ = day_accountability([_row(parts=PARTS_SPLIT), _row(parts=PARTS_559)])
        assert rows[0]["expected_breakdown"]["bases"] == {"declared": 1, "none": 1}

    def test_an_unpicked_envelope_is_not_in_the_breakdown(self):
        rows, _ = day_accountability([_row(parts=PARTS_SPLIT, picked_up=False)])
        assert rows[0]["expected_breakdown"]["total_cash"] is None


class TestExpectedBreakdownIsPure:
    def test_no_parts_at_all_reads_as_ABSENT_never_as_zero(self):
        b = expected_breakdown([_row(), _row()])
        assert b["total_cash"] is None and b["billpay_cash"] is None and b["store_cash"] is None
        assert b["envelopes"] == 0 and b["missing_parts"] == 2

    def test_a_partial_fold_reports_how_many_it_could_not_explain(self):
        b = expected_breakdown([_row(parts=PARTS_559), _row()])
        assert b["total_cash"] == 1335.63
        assert b["envelopes"] == 1 and b["missing_parts"] == 1

    def test_an_empty_set_is_absent_too(self):
        b = expected_breakdown([])
        assert b["total_cash"] is None and b["envelopes"] == 0 and b["bases"] == {}

    def test_a_missing_part_within_a_block_is_not_a_zero(self):
        """A block that carries a drawer and no bill-pay figure must not report $0.00 of ePay cash —
        nobody said there was none."""
        b = expected_breakdown([_row(parts={"total_cash": 100.0})])
        assert b["total_cash"] == 100.0
        assert b["billpay_cash"] is None and b["store_cash"] is None
