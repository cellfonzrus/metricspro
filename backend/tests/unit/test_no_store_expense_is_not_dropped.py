"""UNIT: an expense the books place at NO store is still an expense.

OWNER 2026-12-09, of the last 52c between the Gross Profit report's expenses and the P&L's:
*"Make it exact , again if the source is same , the report and how the data is processed cannot be
different for 2 different reports , there has to be a different formula or way being used ,
investigate and fix platform wide"*.

THE DEFECT, measured against production (Cellfonz R Us, October 2026). The month's payroll holds
**$0.54 attributable to no store** -- somebody on the payroll with no home store -- and
`labour_coverage.measured_fill` reports it as `unattributed` precisely so that no reader loses it.
`labour_actuals.as_expense_rows` therefore emits it as a row with a BLANK `store_code`, and the P&L
books it company-wide. The Gross Profit report's expense fold was an INLINE loop:

    for e in expenses:
        code = str(e.get('store_code') or '').strip()
        if code:                      # <- a blank code is skipped, silently
            exp_by_code[code] = ...

so those dollars reached no bucket, no total and no note. GP read 310,514.76 where the P&L read
310,515.30.

THE CLASS, and why this is not a rounding question: *a sum of per-store parts silently drops
whatever the books place at no store.* The platform already has ONE home for this fold --
`commcalc/expenses_effective.totals_by_store`, whose own docstring says a row with no store "is kept
under '' rather than dropped -- the money is visible on a row of its own instead of vanishing" --
and names the GP report among the readers that had re-spelled it. Every other reader (the expenses
trend, the Sales Comparison, the takeover evaluation) dereferences it. The GP report kept a private
copy, and the private copy is the one that lost money. Same class as the Month Review's company
total (§COMMCALC-103.9): a total re-derived by summing the parts loses the lines that belong to no
part.

    python3 -m pytest tests/unit/test_no_store_expense_is_not_dropped.py -q
"""
import pytest

from app.modules.commcalc.gp_report import calc_gp_report
from app.modules.commcalc import expenses_effective as ef

PERIOD = "October 2026"

MAPPING = [
    {"store_code": "S-1", "store_address": "1 First Ave", "salesforce_id": "SF-1",
     "market": "NY", "is_active": True},
    {"store_code": "S-2", "store_address": "2 Second Ave", "salesforce_id": "SF-2",
     "market": "NY", "is_active": True},
]
SALES = [
    {"store": "1 First Ave", "department": "Ondigo", "gp": 100.0, "ext_price": 100.0,
     "product_desc": "case", "salesperson": "rep1", "category": "", "product_id": "", "sku": ""},
    {"store": "2 Second Ave", "department": "Ondigo", "gp": 50.0, "ext_price": 50.0,
     "product_desc": "case", "salesperson": "rep2", "category": "", "product_id": "", "sku": ""},
]

# The live shape: two stores' own salary rows, and the month's unattributable pay on a blank code,
# exactly as `labour_actuals.as_expense_rows` emits it.
NO_STORE = 0.54
EXPENSES = [
    {"store_code": "S-1", "expense_name": "Employee Salaries", "amount": 1000.0,
     "source_key": "labour_actual"},
    {"store_code": "S-2", "expense_name": "Employee Salaries", "amount": 500.0,
     "source_key": "labour_actual"},
    {"store_code": "", "expense_name": "Employee Salaries", "amount": NO_STORE,
     "source_key": "labour_actual"},
]
SHEET_TOTAL = round(sum(float(r["amount"]) for r in EXPENSES), 2)      # 1500.54
PER_STORE_TOTAL = round(SHEET_TOTAL - NO_STORE, 2)                     # 1500.00


def _report(expenses=None, **kw):
    return calc_gp_report(SALES, [], [], [], list(EXPENSES if expenses is None else expenses),
                          [], MAPPING, PERIOD, **kw)


class TestTheOneHomeAlreadyAnswersThis:
    """The shared fold is not being changed here — it is being READ. These pin the contract the GP
    report must stop contradicting, so a future change to the home cannot silently take the fix with
    it."""

    def test_the_shared_fold_keeps_the_no_store_row_under_the_empty_key(self):
        folded = ef.totals_by_store(EXPENSES)
        assert folded[""] == pytest.approx(NO_STORE)

    def test_the_shared_fold_loses_not_one_cent_of_the_sheet(self):
        assert round(sum(ef.totals_by_store(EXPENSES).values()), 2) == SHEET_TOTAL


class TestTheGpReportLosesNothing:

    def test_the_no_store_money_is_published_as_its_own_term(self):
        t = _report()["totals"]
        assert t["exp_no_store"] == pytest.approx(NO_STORE)

    def test_the_pl_basis_expense_figure_carries_it(self):
        """THE OWNER'S FIGURE. `expenses_pl_basis` is the one number that is meant to equal the
        P&L's operating expenses, so it is the one that must hold every dollar the books hold."""
        t = _report()["totals"]
        assert t["expenses_pl_basis"] == pytest.approx(
            round(t["exp_total"] + t["rep_pay"] + t["opex_off_the_sheet"] + NO_STORE, 2))

    def test_the_pl_basis_figure_equals_the_whole_sheet_when_there_is_nothing_else(self):
        """With no rep pay and no off-sheet opex, the P&L basis IS the expense sheet — all of it,
        including the row that belongs to no store. This is the 52c, in the small."""
        t = _report()["totals"]
        assert t["expenses_pl_basis"] == pytest.approx(SHEET_TOTAL)

    def test_the_terms_name_it_so_a_reader_can_take_the_figure_apart(self):
        terms = _report()["totals"]["expenses_pl_basis_terms"]
        assert terms["no_store_expense"] == pytest.approx(NO_STORE)
        assert round(sum(float(v) for v in terms.values()), 2) == pytest.approx(SHEET_TOTAL)

    def test_the_note_says_it_in_words_rather_than_leaving_a_reader_to_subtract(self):
        note = _report()["totals"]["expenses_pl_basis_note"]
        assert "no store" in note.lower()

    def test_the_rows_say_which_expense_names_the_money_sits_under(self):
        """NAMED, never a bare figure: the fix for a store-identity gap is a mapping row, and a
        reader cannot ask for one without knowing what the money is."""
        by_line = _report()["totals"]["exp_no_store_by_line"]
        assert by_line == {"Employee Salaries": pytest.approx(NO_STORE)}


class TestTheLongStandingColumnsAreUnmoved:
    """A reader has compared `exp_total` month to month for a year. The no-store money is published
    BESIDE it, never folded into it: `exp_total` is defined as the sum of the store rows, and money
    that belongs to no store cannot honestly appear in a per-store sum."""

    def test_exp_total_is_still_exactly_the_sum_of_the_store_rows(self):
        r = _report()
        assert r["totals"]["exp_total"] == pytest.approx(
            round(sum(x["exp_total"] for x in r["store_rows"]), 2))

    def test_exp_total_does_not_include_the_no_store_money(self):
        assert _report()["totals"]["exp_total"] == pytest.approx(PER_STORE_TOTAL)

    def test_no_store_row_ever_collects_the_blank_bucket(self):
        """The defect this must not introduce: a store whose code resolved to '' would otherwise
        swallow every unattributable dollar on the platform."""
        for row in _report()["store_rows"]:
            assert row["exp_total"] != pytest.approx(NO_STORE)

    def test_net_profit_per_store_is_unmoved(self):
        with_blank = {r["store"]: r["net_profit"] for r in _report()["store_rows"]}
        without = {r["store"]: r["net_profit"]
                   for r in _report([e for e in EXPENSES if e["store_code"]])["store_rows"]}
        assert with_blank == without


class TestNothingInventedWhenThereIsNoSuchMoney:
    """Every tenant and month WITHOUT unattributable pay must read byte-identically to before."""

    def test_a_sheet_with_every_row_on_a_store_publishes_zero_not_a_phantom(self):
        t = _report([e for e in EXPENSES if e["store_code"]])["totals"]
        assert t["exp_no_store"] == 0.0
        assert t["exp_no_store_by_line"] == {}

    def test_and_its_pl_basis_figure_is_what_it_was_before_this_change(self):
        t = _report([e for e in EXPENSES if e["store_code"]])["totals"]
        assert t["expenses_pl_basis"] == pytest.approx(PER_STORE_TOTAL)

    def test_the_note_does_not_mention_a_term_the_month_does_not_have(self):
        note = _report([e for e in EXPENSES if e["store_code"]])["totals"][
            "expenses_pl_basis_note"]
        assert "no store" not in note.lower()

    def test_an_empty_sheet_raises_nothing_and_claims_nothing(self):
        t = _report([])["totals"]
        assert t["exp_no_store"] == 0.0
        assert t["expenses_pl_basis"] == pytest.approx(
            round(t["exp_total"] + t["rep_pay"] + t["opex_off_the_sheet"], 2))


class TestWhitespaceIsNotAStoreCode:
    """`'   '` is a blank code wearing a hat. The private loop `.strip()`ped before testing; the
    shared fold strips too, so this must keep behaving the same way rather than inventing a store
    named three spaces."""

    def test_a_whitespace_code_is_the_no_store_bucket(self):
        rows = [{"store_code": "   ", "expense_name": "Rent", "amount": 7.0}]
        t = _report(rows)["totals"]
        assert t["exp_no_store"] == pytest.approx(7.0)
        assert t["exp_total"] == pytest.approx(0.0)


# ──────────────────────────────────────────────────────────────────────────────────────────────────
# THE SECOND DIVERGENCE, found by measuring the first fix on production (§ACCOUNT-03.11).
#
# Booking the no-store dollar unconditionally closed Cellfonz R Us OCTOBER to 2c and pushed
# SEPTEMBER out by 54c, because the P&L does not always book it: where the sheet already holds a
# real payroll figure it withholds the cell and REPORTS it, since it cannot be shown to be absent
# from the figures already counted. That rule is sound. The defect was that the two readers asked
# DIFFERENT questions about one dollar -- the P&L "is there an entered payroll figure", the labour
# path "did anything get suppressed" -- so some month was always going to disagree.
# ──────────────────────────────────────────────────────────────────────────────────────────────────
from app.modules.commcalc import labour_coverage as lc
from app.modules.commcalc import labour_actuals as la

SALARY_NAME = "Employee Salaries"
VOCAB = {"payroll_names": [SALARY_NAME]}
ACTUAL = {"halves": [la.SALARY], "measured": {la.SALARY: True},
          "by_half_store": {la.SALARY: {"": NO_STORE, "S-1": 10.0}}}
ENTERED = [{"store_code": "S-9", "expense_name": SALARY_NAME, "amount": 500.0}]


def _codes(rows):
    return sorted((r["store_code"], round(float(r["amount"]), 2)) for r in rows)


class TestWhetherTheNoStoreDollarBooksHasOneHome:

    def test_with_nothing_it_could_be_inside_it_books(self):
        d = lc.unattributed_booking({"unattributed_amount": NO_STORE, "suppressed": []}, [], [])
        assert d["books"] is True
        assert d["booked"] == pytest.approx(NO_STORE) and d["withheld"] == 0.0

    def test_an_entered_payroll_figure_withholds_it(self):
        d = lc.unattributed_booking({"unattributed_amount": NO_STORE, "suppressed": []},
                                    ENTERED, [SALARY_NAME])
        assert d["books"] is False
        assert d["withheld"] == pytest.approx(NO_STORE) and d["booked"] == 0.0

    def test_a_suppressed_store_withholds_it_too(self):
        """The condition the labour path used on its own. It is kept — the union of the two is what
        'nothing it could already be inside' means — so neither reader loses a guard it had."""
        d = lc.unattributed_booking({"unattributed_amount": NO_STORE, "suppressed": ["S-1"]},
                                    [], [])
        assert d["books"] is False

    def test_it_is_never_silently_dropped_it_is_reported_with_its_reason(self):
        d = lc.unattributed_booking({"unattributed_amount": NO_STORE, "suppressed": []},
                                    ENTERED, [SALARY_NAME])
        assert f"{NO_STORE:,.2f}" in d["why"] and "not booked" in d["why"].lower()

    def test_no_such_money_is_not_a_withholding(self):
        d = lc.unattributed_booking({"unattributed_amount": 0.0, "suppressed": []}, ENTERED,
                                    [SALARY_NAME])
        assert d["books"] is False and d["amount"] == 0.0 and d["withheld"] == 0.0
        assert "no store" in d["why"].lower()

    def test_a_zero_placeholder_payroll_row_is_not_an_entered_figure(self):
        """The guard `coa` has always kept: a tenant that pre-creates its rows at zero has entered
        no payroll, and treating the placeholder as a figure would withhold real cost."""
        assert lc.entered_payroll_exists(
            [{"expense_name": SALARY_NAME, "amount": 0.0}], [SALARY_NAME]) is False

    def test_a_negative_correction_IS_an_entered_figure(self):
        assert lc.entered_payroll_exists(
            [{"expense_name": SALARY_NAME, "amount": -25.0}], [SALARY_NAME]) is True

    def test_a_producer_sent_exact_gross_is_one_too_whatever_it_is_named(self):
        assert lc.entered_payroll_exists(
            [{"expense_name": "anything", "source_key": "payroll_gross", "amount": 9.0}], []) is True

    def test_a_row_outside_the_tenants_payroll_vocabulary_is_not_one(self):
        assert lc.entered_payroll_exists(
            [{"expense_name": "Rent", "amount": 500.0}], [SALARY_NAME]) is False


class TestBothReadersMakeTheSameDecision:
    """THE REGRESSION THAT MATTERS. Not that each is right in isolation — that neither can answer
    differently from the other for the same month."""

    def test_the_labour_rows_book_the_cell_exactly_when_the_home_says_to(self):
        for entered in ([], ENTERED):
            plan = la.salary_fill_plan(ACTUAL, VOCAB, entered)
            expected = lc.unattributed_booking(plan, entered, VOCAB["payroll_names"])["books"]
            got = ("", NO_STORE) in _codes(la.as_expense_rows(ACTUAL, VOCAB, entered,
                                                              halves=[la.SALARY]))
            assert got is expected, entered

    def test_the_cell_is_withheld_from_the_gp_rows_when_a_payroll_figure_is_entered(self):
        assert ("", NO_STORE) not in _codes(
            la.as_expense_rows(ACTUAL, VOCAB, ENTERED, halves=[la.SALARY]))

    def test_and_booked_when_none_is(self):
        assert ("", NO_STORE) in _codes(
            la.as_expense_rows(ACTUAL, VOCAB, [], halves=[la.SALARY]))

    def test_the_per_store_cells_are_untouched_by_the_decision_either_way(self):
        """A withheld company-wide cell must never cost a store its own measured labour."""
        for entered in ([], ENTERED):
            rows = _codes(la.as_expense_rows(ACTUAL, VOCAB, entered, halves=[la.SALARY]))
            assert ("S-1", 10.0) in rows, entered
