"""The Gross Profit report QUOTES the books' net income; it never re-derives one.

OWNER REPORT 2026-12-12: *"gross profit numbers still dont match up with teh account module or the
p&l they are all 3 different numbers for net income for cellfonzr us"*.

Measured read-only the same day, house org October 2026: the P&L report and the Account module
publish the SAME figure to the cent (-28,442.30 — the Account module reads the very snapshot the
P&L reads), and the Gross Profit report publishes -10,757.30, which is not net income at all: it
books no device cost, so a month that lost $20,476 on devices cannot show it.

THE CLASS: a report that prints its own figure in a column headed net profit, while the finance
module's producer already declares itself *"the figure every other report must QUOTE instead of
deriving profit a second way"* (`account.statement_engine.profit_by_store`). The weekly review was
wired to that authority in §COMMCALC-76; the GP page never was. So the fix is not a new number —
it is the authority quoted, the difference named, and an ABSENCE that stays an absence.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from app.modules.commcalc import gp_report  # noqa: E402


CONS = {"net_income": -28442.30, "computed_at": "2026-12-10T23:19:14+00:00"}
BY_STORE = {
    "1 S 60th street": {"net_income": 6568.73, "computed_at": "2026-12-10T23:19:14+00:00"},
    "103 Fulton Ave": {"net_income": -5724.76, "computed_at": "2026-12-10T23:19:14+00:00"},
}


class TestTheBooksFigureIsQuoted:
    def test_the_consolidated_net_income_is_quoted_not_recomputed(self):
        basis, _rows = gp_report.net_income_basis(
            -10757.30, {"consolidated": CONS, "by_store": BY_STORE},
            ("1 S 60th street", "103 Fulton Ave"))
        assert basis["pl_basis"] == -28442.30
        assert basis["gp_basis"] == -10757.30

    def test_the_difference_is_published_so_nobody_subtracts_on_screen(self):
        basis, _rows = gp_report.net_income_basis(
            -10757.30, {"consolidated": CONS, "by_store": BY_STORE}, ())
        # gp - pl: the GP figure reads 17,685.00 higher than the books'.
        assert basis["difference"] == 17685.00

    def test_the_note_names_both_figures_and_why_they_differ(self):
        basis, _rows = gp_report.net_income_basis(
            -10757.30, {"consolidated": CONS, "by_store": BY_STORE}, ())
        note = basis["note"]
        assert "-$10,757.30" in note and "-$28,442.30" in note
        assert "device" in note.lower()

    def test_each_store_row_quotes_its_own_statement(self):
        _basis, rows = gp_report.net_income_basis(
            -10757.30, {"consolidated": CONS, "by_store": BY_STORE},
            ("1 S 60th street", "103 Fulton Ave"))
        assert rows["1 S 60th street"] == 6568.73
        assert rows["103 Fulton Ave"] == -5724.76

    def test_the_pull_date_of_the_books_rides_along(self):
        basis, _rows = gp_report.net_income_basis(
            -10757.30, {"consolidated": CONS, "by_store": BY_STORE}, ())
        assert basis["pl_computed_at"] == "2026-12-10T23:19:14+00:00"


class TestAnAbsenceStaysAnAbsence:
    def test_a_month_the_books_have_not_computed_quotes_nothing(self):
        basis, rows = gp_report.net_income_basis(
            41949.18, {"consolidated": None, "by_store": {}}, ("103 Fulton Ave",))
        assert basis["pl_basis"] is None
        assert basis["difference"] is None
        assert rows == {}
        assert "not been computed" in basis["note"]

    def test_a_caller_that_handed_over_nothing_says_so_and_claims_nothing(self):
        basis, rows = gp_report.net_income_basis(100.0, None, ("103 Fulton Ave",))
        assert basis["pl_basis"] is None and basis["difference"] is None
        assert rows == {}
        assert basis["note"]
        assert "not read" in basis["note"] or "was not" in basis["note"]

    def test_a_store_with_no_statement_scope_is_named_never_zeroed(self):
        basis, rows = gp_report.net_income_basis(
            -10757.30, {"consolidated": CONS, "by_store": BY_STORE},
            ("1 S 60th street", "103 Fulton Ave", "228 N Wood Ave"))
        assert "228 N Wood Ave" not in rows          # absent, NOT 0.00
        assert basis["stores_with_no_statement"] == ["228 N Wood Ave"]
        assert basis["stores_quoted"] == 2
        assert "228 N Wood Ave" in basis["note"] or "1 store" in basis["note"]

    def test_zero_net_income_is_a_figure_and_is_quoted(self):
        basis, rows = gp_report.net_income_basis(
            500.0, {"consolidated": {"net_income": 0.0, "computed_at": "x"},
                    "by_store": {"a": {"net_income": 0.0, "computed_at": "x"}}}, ("a",))
        assert basis["pl_basis"] == 0.0            # NOT None — the books measured zero
        assert rows["a"] == 0.0
        assert basis["difference"] == 500.0


class TestTheQuoteIsCaseTolerantButNeverGuesses:
    def test_a_store_spelled_in_another_case_is_the_same_store(self):
        _b, rows = gp_report.net_income_basis(
            0.0, {"consolidated": CONS,
                  "by_store": {"2701 Germantown Ave": {"net_income": 12.0, "computed_at": "x"}}},
            ("2701 Germantown ave",))
        assert rows["2701 Germantown ave"] == 12.0

    def test_two_different_stores_never_fold_onto_one(self):
        _b, rows = gp_report.net_income_basis(
            0.0, {"consolidated": CONS,
                  "by_store": {"103 Fulton Ave": {"net_income": 1.0, "computed_at": "x"},
                               "103 Fulton Avenue": {"net_income": 2.0, "computed_at": "x"}}},
            ("103 Fulton Ave", "103 Fulton Avenue"))
        assert rows["103 Fulton Ave"] == 1.0
        assert rows["103 Fulton Avenue"] == 2.0
