"""Unit: the bill-pay netting SAYS when the closing's declaration disagrees — on BOTH sources.

Owner report 2026-12-05 (B-652 · 2026-12-01), verbatim: *"Dec 1st 652 sunstroke declared total cash
of 288 but the break is as not showing proper between the eBay cash and the store cash, apparently
the total of 288 was right, but the store cash should have been 247 or something, but it kept on
showing 288"*.

MEASURED THROUGH THE REAL ENDPOINT (`closing.router.closing_pickups`, house org, 2026-12-01,
read-only): drawer **$1,326.00**, POS bill-pay cash **$1,037.81** netted out, envelope **$288.19** —
while the closing declared **$1,081.00** of bill-pay cash, which leaves **$245.00**, and $245.00 is
exactly what the DM counted in the bag. The $43.19 difference was reported NOWHERE, because
`pos_gap` / `pos_disagrees` were computed on the 'declared' source only — not on the 'pos' source
the house org actually uses.

The AMOUNT is unchanged: it is still the POS figure (owner 2026-09-08, *"not as declared by the
employee but as CALCULATED BY THE POS"*), and `cash_pickup_config.pickup_billpay_net_source` is the
one place that choice lives. What changes is that the disagreement is stated.
"""
import pytest

from app.modules.closing import billpay_netting as bn

LIVE_DRAWER = 1326.00     # B-652 · 2026-12-01, t_cash
LIVE_POS = 1037.81        # the POS bill-pay cash the endpoint netted
LIVE_DECLARED = 1081.00   # epay_on_cash on the closing
LIVE_ENVELOPE = 288.19    # what the screen showed
LIVE_COUNTED = 245.00     # what the DM counted — the declared-basis figure


def _one(pos=LIVE_POS, declared=LIVE_DECLARED, drawer=LIVE_DRAWER, source="pos"):
    return bn.net_store_day([{"key": "k", "t_cash": drawer, "epay_on_cash": declared}],
                            pos_billpay_cash=pos, enabled=True, source=source)


class TestTheOwnersRow:
    def test_the_envelope_figure_is_unchanged_the_amount_is_still_the_pos_figure(self):
        assert _one()["rows"]["k"]["net"] == LIVE_ENVELOPE

    def test_the_declaration_would_have_left_what_the_dm_actually_counted(self):
        assert _one(source="declared")["rows"]["k"]["net"] == LIVE_COUNTED

    def test_the_gap_is_now_measured_on_the_pos_source(self):
        assert _one()["pos_gap"] == 43.19 and _one()["pos_disagrees"] is True

    def test_and_the_envelope_says_so_in_one_sentence(self):
        note = bn.envelope_note(_one(), "k")
        assert "$43.19" in note and "MORE" in note and "declaration leaves in it" in note

    def test_the_sentence_names_the_figure_that_was_netted_too(self):
        assert "$1,037.81" in bn.envelope_note(_one(), "k")


class TestTheGapHasOneDefinitionOnBothSources:
    @pytest.mark.parametrize("source", ["pos", "declared"])
    def test_declared_minus_pos_whichever_source_nets(self, source):
        assert _one(source=source)["pos_gap"] == 43.19

    @pytest.mark.parametrize("source", ["pos", "declared"])
    def test_agreement_is_not_a_disagreement(self, source):
        r = _one(pos=LIVE_DECLARED, source=source)
        assert r["pos_gap"] == 0.0 and r["pos_disagrees"] is False

    def test_a_declaration_BELOW_the_pos_figure_is_stated_in_its_own_direction(self):
        note = bn.envelope_note(_one(declared=900.0), "k")
        assert "LESS" in note and "$137.81" in note

    def test_no_pos_figure_is_NOT_a_disagreement_nobody_checked(self):
        r = bn.net_store_day([{"key": "k", "t_cash": LIVE_DRAWER, "epay_on_cash": LIVE_DECLARED}],
                             pos_billpay_cash=None, enabled=True, source="pos")
        assert r["basis"] == "none" and r["pos_gap"] is None and r["pos_disagrees"] is False

    def test_netting_switched_off_says_nothing_about_a_gap(self):
        r = bn.net_store_day([{"key": "k", "t_cash": LIVE_DRAWER, "epay_on_cash": LIVE_DECLARED}],
                             pos_billpay_cash=LIVE_POS, enabled=False, source="pos")
        assert r["basis"] == "off" and r["pos_gap"] is None and bn.envelope_note(r, "k") is None


class TestNothingElseMoved:
    def test_the_netted_total_and_the_unallocated_spill_are_untouched(self):
        r = _one()
        assert r["netted_total"] == LIVE_POS and r["unallocated"] == 0.0

    def test_a_two_rep_day_still_splits_by_the_declarations(self):
        r = bn.net_store_day([{"key": "a", "t_cash": 600.0, "epay_on_cash": 300.0},
                              {"key": "b", "t_cash": 400.0, "epay_on_cash": 100.0}],
                             pos_billpay_cash=400.0, enabled=True, source="pos")
        assert r["rows"]["a"]["billpay_netted"] == 300.0
        assert r["rows"]["b"]["billpay_netted"] == 100.0
        assert r["pos_gap"] == 0.0

    def test_the_pos_spilling_past_every_declaration_still_reports_unallocated(self):
        r = bn.net_store_day([{"key": "a", "t_cash": 100.0, "epay_on_cash": 50.0}],
                             pos_billpay_cash=400.0, enabled=True, source="pos")
        assert r["unallocated"] == 300.0 and r["pos_gap"] == -350.0
        assert "more bill-pay cash passed through" in bn.envelope_note(r, "a")
