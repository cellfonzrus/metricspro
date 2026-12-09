"""UNIT: where a figure has sub-cent parts, the authority is the sum rounded ONCE at the total.

OWNER RULING 2026-12-09, on a decision card, option A *"Round once, at the total"* — asked after the
last 2c between the Gross Profit report's expenses and the P&L's was traced to this and nothing else.
His reason, as recommended: the ledger's own sum is the money, and rounding each part first
accumulates error. The consequence he was shown and accepted: P&L line totals shift by a few cents on
some tenants, and store rows may not add up exactly to the total displayed.

THE MECHANISM, measured on production (Cellfonz R Us, October 2026). `rep_commissions.total_payout`
carries SUB-CENT tails on 26 of 28 stores; the raw October sum is **9,829.7185**. One ledger then
yields three different figures depending on where the rounding happens:

    round(sum of rows)                       9,829.72   <- the money, and what the GP report shows
    sum of per-store rounded cells           9,829.71
    the P&L's own figure                     9,829.70

`coa.add()` rounded TWICE on the way in — `round(amt, 2)` on each incoming row, and again on each
store cell — so 45 rows' worth of half-cent error reached the line total. `engine._scoped` already
rounds ONCE at the end, correctly; it was being handed cells that had already lost the cents.

THE CLASS: *rounding is a presentation step, and a presentation step performed inside an accumulator
is arithmetic.* Round at the boundary where a figure is shown, never on the way into a total.

    python3 -m pytest tests/unit/test_round_once_at_the_total.py -q
"""
import pytest

from app.modules.account import engine as eng
# The booking home sits one layer BELOW `engine`, because `coa` books through it and `coa` must
# stay importable with nothing but the pure calculator installed (§ACCOUNT-09).
from app.modules.account import pl_booking as plb


# The live shape, in the small: four stores whose commission carries sub-cent tails, chosen because
# the two bases GENUINELY disagree by a cent. Most triples do not — which is why this class of defect
# shows up as "the reports agree most months" and then does not, and why the premise is asserted
# below rather than assumed.
CELLS = {"S-1": 195.9727, "S-2": 72.5889, "S-3": 489.5938, "S-4": 422.1943}
EXACT = round(sum(CELLS.values()), 2)                                  # 1,180.35 — the money
SUM_OF_ROUNDED = round(sum(round(v, 2) for v in CELLS.values()), 2)    # 1,180.34 — a cent lost


def _line(by_store, company_wide=0.0):
    return {"by_store": dict(by_store), "company_wide": company_wide,
            "detail": {}, "detail_by_store": {}, "detail_company_wide": {}}


class TestTheFixtureReallyDisagrees:
    """If these two ever stop differing the tests below prove nothing, so the premise is asserted."""

    def test_the_two_bases_give_different_answers(self):
        assert EXACT != SUM_OF_ROUNDED
        assert abs(EXACT - SUM_OF_ROUNDED) == pytest.approx(0.01)


class TestTheConsolidatedTotalIsTheMoney:

    def test_a_consolidated_read_rounds_once_over_the_unrounded_cells(self):
        amt, _ = eng._scoped(_line(CELLS), None, False)
        assert amt == pytest.approx(EXACT)

    def test_it_is_not_the_sum_of_per_store_rounded_figures(self):
        amt, _ = eng._scoped(_line(CELLS), None, False)
        assert amt != pytest.approx(SUM_OF_ROUNDED)

    def test_company_wide_money_joins_the_total_unrounded_too(self):
        amt, _ = eng._scoped(_line(CELLS, company_wide=0.2550), None, True)
        assert amt == pytest.approx(round(sum(CELLS.values()) + 0.2550, 2))


class TestAScopeIsRoundedOnceToo:

    def test_a_single_store_scope_rounds_its_own_cell_once(self):
        amt, _ = eng._scoped(_line(CELLS), {"S-1"}, False)
        assert amt == pytest.approx(round(CELLS["S-1"], 2))

    def test_a_two_store_scope_rounds_their_sum_once_not_each_part(self):
        amt, _ = eng._scoped(_line(CELLS), {"S-1", "S-2"}, False)
        assert amt == pytest.approx(round(CELLS["S-1"] + CELLS["S-2"], 2))

    def test_the_scopes_may_not_add_up_to_the_total_and_that_is_the_accepted_cost(self):
        """OWNER-ACCEPTED on the card: store rows may not add up exactly to the total shown. It is
        stated here so nobody later 'fixes' the total to make the rows add up, which is the very
        defect this ruling settles."""
        total, _ = eng._scoped(_line(CELLS), None, False)
        parts = sum(eng._scoped(_line(CELLS), {s}, False)[0] for s in CELLS)
        assert total != pytest.approx(parts)
        assert abs(round(total - parts, 2)) <= 0.02


class TestNothingMovesWhenThereAreNoSubCentParts:
    """Every tenant and line whose money is already in whole cents must read byte-identically."""

    WHOLE = {"S-1": 100.25, "S-2": 50.10, "S-3": 0.05}

    def test_a_consolidated_total_is_unchanged(self):
        amt, _ = eng._scoped(_line(self.WHOLE), None, False)
        assert amt == pytest.approx(150.40)

    def test_and_the_parts_still_add_up_to_it(self):
        total, _ = eng._scoped(_line(self.WHOLE), None, False)
        parts = sum(eng._scoped(_line(self.WHOLE), {s}, False)[0] for s in self.WHOLE)
        assert total == pytest.approx(parts)

    def test_an_empty_line_is_zero_not_an_error(self):
        assert eng._scoped(_line({}), None, True)[0] == 0.0


# ──────────────────────────────────────────────────────────────────────────────────────────────────
# THE ACCUMULATOR IS WHERE THE CENTS WERE LOST.
#
# `engine._scoped` above was already right: it rounds ONCE at the end. It was being handed cells that
# had already lost the cents, because `coa.add()` rounded TWICE on the way in — `round(amt, 2)` on
# each incoming row and again on each store cell. So "how money accumulates into a line" and "how a
# line is read under a scope" are one pair of facts and belong in one home; `book` is the other half
# of `_scoped`.
# ──────────────────────────────────────────────────────────────────────────────────────────────────
ROWS = [("S-1", 195.9727), ("S-2", 72.5889), ("S-3", 489.5938), ("S-4", 422.1943)]
# The same money arriving as TWO rows for one store, which is the live shape: 45 commission rows over
# 28 stores. Each row rounded on the way in is 45 chances to lose half a cent.
SPLIT_ROWS = [("S-1", 97.9863), ("S-1", 97.9864), ("S-2", 72.5889),
              ("S-3", 489.5938), ("S-4", 422.1943)]


def _booked(rows, resolve=None):
    line = _line({})
    for store, amt in rows:
        plb.book(line, store, amt, resolve_store=resolve)
    return line


class TestMoneyAccumulatesUnrounded:

    def test_a_cell_keeps_the_sub_cent_tail_it_was_given(self):
        line = _booked(ROWS)
        assert line["by_store"]["S-1"] == pytest.approx(195.9727, abs=1e-9)

    def test_so_the_consolidated_total_is_the_money(self):
        amt, _ = eng._scoped(_booked(ROWS), None, False)
        assert amt == pytest.approx(EXACT)

    def test_and_not_a_cent_short_as_it_was_before(self):
        amt, _ = eng._scoped(_booked(ROWS), None, False)
        assert amt != pytest.approx(SUM_OF_ROUNDED)

    def test_two_rows_for_one_store_lose_nothing_between_them(self):
        """The live shape. Rounding each row on the way in is how 45 rows paid for 28 stores."""
        amt, _ = eng._scoped(_booked(SPLIT_ROWS), None, False)
        assert amt == pytest.approx(EXACT)

    def test_money_with_no_store_accumulates_unrounded_too(self):
        line = _line({})
        plb.book(line, None, 0.1275)
        plb.book(line, None, 0.1275)
        amt, _ = eng._scoped(line, None, True)
        assert amt == pytest.approx(round(0.2550, 2))

    def test_the_store_key_is_still_canonicalised_on_the_way_in(self):
        """One physical store must never split across spellings — the existing contract, kept."""
        line = _booked([("s-1", 10.0), ("S-1", 5.0)], resolve=lambda v: str(v).upper())
        assert line["by_store"] == {"S-1": pytest.approx(15.0)}

    def test_a_zero_books_nothing_and_raises_nothing(self):
        line = _booked([("S-1", 0.0), ("S-2", None)])
        assert line["by_store"] == {}

    def test_a_sub_cent_amount_is_not_a_zero(self):
        """`if not amt` after rounding to 2 threw away anything under half a cent. It is real money
        and belongs in the total, which is the whole point of this ruling."""
        line = _booked([("S-1", 0.004), ("S-1", 0.004)])
        assert line["by_store"].get("S-1") == pytest.approx(0.008, abs=1e-9)

    def test_a_drill_label_accrues_with_the_dollars_it_describes(self):
        """The drill-down accrual is INJECTED, so this module stays import-free of `coa` — and the
        real one is used here rather than a stand-in, because a stand-in would prove only that the
        argument is passed."""
        from app.modules.account.coa import accrue_detail
        line = _line({})
        plb.book(line, "S-1", 195.9727, detail_label="Commission",
                 accrue_detail=accrue_detail)
        assert round(line["detail"]["Commission"], 4) == pytest.approx(195.9727)
        assert round(line["detail_by_store"]["S-1"]["Commission"], 4) == pytest.approx(195.9727)

    def test_the_detail_carries_the_unrounded_dollar_too(self):
        """Σ detail_by_store + detail_company_wide == detail is `accrue_detail`'s identity; it holds
        only if every grain is incremented by the SAME figure this line was booked with."""
        from app.modules.account.coa import accrue_detail
        line = _line({})
        for store, amt in ROWS:
            plb.book(line, store, amt, detail_label="Commission",
                     accrue_detail=accrue_detail)
        assert round(line["detail"]["Commission"], 2) == pytest.approx(EXACT)
