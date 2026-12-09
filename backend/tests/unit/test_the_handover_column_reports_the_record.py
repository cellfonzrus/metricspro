"""OWNER REPORT 2026-12-08 (store B-559, 2026-11-05), relayed verbatim:

    *"Check cash pick for 559! from 11/5 it shows collecting declared 25.94 vs declared — what does
    that mean I don't see a figure of 25.94 on dm verify I see 25.94 under handed over under cash
    deposit recon - what is going on"*

MEASURED IN PRODUCTION, `commcalc.cash_pickup` row `c111d360` (B-559 / 2026-11-05, Harsh Shah):
`amount` **25.94** (`amount_basis` 'pos'), `declared_amount` 25.94, `disposition`
'handed_to_mgmt', `deposit_amount` **0.00**, `actual_picked_amount` NULL, `deposit_flagged` true.
So the envelope EXPECTED $25.94 and the hand-over record says $0.00 was handed over — and the
column headed "Handed over" was showing the $25.94.

TWO DEFECTS, ONE CLASS: **a figure on a surface must name the side it is compared with, and a
column named for an EVENT must report what was recorded at that event.**

1. The pickup screen's chip worded the comparison ITSELF — a hard-coded "vs declared" — so on the
   house org, where `pickup_billpay_net_source` is now 'declared', the chip named the side the
   figure already WAS and never named the POS it actually disagreed with. One home now words it.
2. `deposit_accountability.day_accountability` summed the envelope's DECLARED snapshot (`amount`)
   into every disposition state, so "Deposited" and "Handed over" reported the expectation. This is
   the door question §48.10 already answered for the pickup lists and the 3-way recon; this reader
   was left on the declaration.
"""
import pytest

from app.modules.closing import billpay_netting as bn
from app.modules.closing.deposit_accountability import day_accountability

#: The live row, verbatim from production.
LIVE_B559 = {
    "store_code": "B-559", "close_date": "2026-11-05", "employee_name": "Harsh Shah",
    "amount": 25.94, "amount_basis": "pos", "actual_picked_amount": None,
    "picked_up": True, "picked_up_by": "Gerardo", "disposition": "handed_to_mgmt",
    "deposit_amount": 0.0, "declared_amount": 25.94, "deposit_flagged": True,
    "deposit_slip_path": None, "mgmt_confirmed": False,
}


def _net(source, declared, pos):
    return bn.net_store_day([{"key": "k", "t_cash": 300.0, "epay_on_cash": declared}],
                            pos_billpay_cash=pos, enabled=True, source=source)


class TestTheChipNamesTheOtherSide:
    def test_on_the_pos_basis_the_gap_is_against_the_declaration(self):
        res = _net("pos", 1081.0, 1037.81)
        assert res["pos_disagrees"] is True
        assert bn.pos_gap_phrase(res) == "vs declared"

    def test_on_the_declared_basis_the_gap_is_against_the_pos(self):
        """THE DEFECT. The house org nets the rep's DECLARED figure, so the figure on screen IS the
        declaration and the gap is the POS disagreeing with it."""
        res = _net("declared", 221.0, 195.06)
        assert res["basis"] == "declared"
        assert res["pos_disagrees"] is True
        assert bn.pos_gap_phrase(res) == "vs POS"

    def test_the_phrase_never_names_the_basis_in_force(self):
        for src, declared, pos in (("pos", 1081.0, 1037.81), ("declared", 221.0, 195.06)):
            res = _net(src, declared, pos)
            assert src not in (bn.pos_gap_phrase(res) or "").lower()

    def test_no_gap_no_phrase(self):
        assert bn.pos_gap_phrase(_net("declared", 100.0, 100.0)) is None

    def test_netting_off_or_no_pos_figure_has_no_phrase(self):
        assert bn.pos_gap_phrase(bn.net_store_day(
            [{"key": "k", "t_cash": 300.0, "epay_on_cash": 10.0}], enabled=False)) is None
        assert bn.pos_gap_phrase(_net("pos", 10.0, None)) is None
        assert bn.pos_gap_phrase(None) is None


class TestTheHandedOverColumnReportsTheRecord:
    def test_the_live_row_reports_the_zero_that_was_recorded(self):
        rows, _ = day_accountability([LIVE_B559])
        r = rows[0]
        assert r["handed_collected"]["collected_total"] == 0.0
        assert r["handed_collected"]["measured_rows"] == 1
        assert r["handed_collected"]["by_source"]["deposit_record"] == 1

    def test_the_declared_total_is_untouched_beside_it(self):
        """The expectation is still reported — it is what the envelope was supposed to hold, and the
        board shows both. Nothing above the collected keys moved."""
        rows, summary = day_accountability([LIVE_B559])
        assert rows[0]["handed_total"] == 25.94
        assert rows[0]["picked_total"] == 25.94
        assert summary["handed_total"] == 25.94

    def test_an_uncounted_handover_falls_back_to_the_declaration_and_says_so(self):
        row = dict(LIVE_B559, deposit_amount=None, declared_amount=None)
        rows, _ = day_accountability([row])
        hc = rows[0]["handed_collected"]
        assert hc["collected_total"] == 25.94
        assert hc["measured_rows"] == 0 and hc["unmeasured_rows"] == 1
        assert hc["by_source"]["declared_envelope"] == 1

    def test_a_count_at_pickup_wins_over_the_deposit_record(self):
        rows, _ = day_accountability([dict(LIVE_B559, actual_picked_amount=20.0)])
        hc = rows[0]["handed_collected"]
        assert hc["collected_total"] == 20.0
        assert hc["by_source"]["counted_at_pickup"] == 1

    def test_the_deposited_state_asks_the_same_door(self):
        row = dict(LIVE_B559, disposition="deposited", deposit_slip_path="s.pdf",
                   deposit_amount=190.0, amount=41.97, declared_amount=41.97,
                   close_date="2026-11-24")
        rows, _ = day_accountability([row])
        assert rows[0]["deposited_total"] == 41.97          # the declaration, unchanged
        assert rows[0]["deposited_collected"]["collected_total"] == 190.0
        assert rows[0]["handed_collected"]["collected_total"] is None

    def test_an_undisposed_envelope_has_its_own_collected_total(self):
        rows, _ = day_accountability([dict(LIVE_B559, disposition=None, deposit_amount=None,
                                           actual_picked_amount=35.0)])
        assert rows[0]["undisposed_collected"]["collected_total"] == 35.0

    def test_an_unpicked_envelope_is_in_none_of_them(self):
        rows, _ = day_accountability([dict(LIVE_B559, picked_up=False)])
        for k in ("deposited_collected", "handed_collected", "undisposed_collected"):
            assert rows[0][k]["collected_total"] is None

    def test_an_empty_state_is_absent_never_zero(self):
        rows, _ = day_accountability([LIVE_B559])
        assert rows[0]["deposited_collected"]["collected_total"] is None
        assert rows[0]["undisposed_collected"]["collected_total"] is None

    def test_the_summary_carries_the_recorded_totals(self):
        rows, summary = day_accountability([
            LIVE_B559,
            dict(LIVE_B559, store_code="B-117", deposit_amount=230.0, amount=233.7,
                 declared_amount=233.7),
            dict(LIVE_B559, store_code="B-652", disposition="deposited",
                 deposit_slip_path="s.pdf", deposit_amount=190.0, amount=41.97),
        ])
        assert summary["handed_collected_total"] == 230.0       # 0.00 + 230.00
        assert summary["deposited_collected_total"] == 190.0
        assert summary["handed_total"] == 259.64                # 25.94 + 233.70, unchanged

    def test_the_green_rule_is_untouched(self):
        rows, _ = day_accountability([dict(LIVE_B559, disposition="deposited",
                                           deposit_slip_path="s.pdf", deposit_amount=0.0)])
        assert rows[0]["green"] is True
        rows, _ = day_accountability([LIVE_B559])
        assert rows[0]["green"] is False                       # handed, not yet confirmed
