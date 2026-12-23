"""EVERY TRAILING PAYMENT NAMES THE ACTIVATION MONTH THAT EARNED IT (index §COMMCALC-140).

OWNER, 2026-12-22, reading the per-store Commission Received report: *"i need to see in teh m2-m6
columns the amount of money paid for the activations done in the previous months, for a given store,
the actiuvaiton done in january are m1 and the commisison recd for the same nunmber in feb is m2 and
so forth so if the foirst month the mrc is 50 we got paid $25 and the second month we got paid $37.5,
so if we did 100 activaiton in januray on $50 plans then comm for jan should be 2500 and feb should
be 3750 now in march the comm i sshoukd receive should be m1 for feb and m2 for feb and m3 for jan
and so forth for the following months"*.

THE DEFECT, REPRODUCED: `test_the_window_total_is_six_cohorts` — the report's M1..M6 columns are
summed over the whole window, so one column reads as one month's pay when it is as many cohorts' pay
as the window is long. The owner's own arithmetic is `test_the_owners_hundred_activations`.

DB-FREE. Every rule here is pure: the activation month is `commission_legs.cohort_period_of`'s, the
rung vocabulary is `commission_legs`', the price of a rung is the TENANT'S declaration priced by
`payables.projected_receipts`, and the fold holds no rate, no month count and no gross-up.
"""
import pytest

from app.modules.commcalc import commission_cohort as CO
from app.modules.commcalc import commission_legs as LEGS
from app.modules.payables import projected_receipts as PROJ

pytestmark = pytest.mark.unit

NOV, OCT, SEP, AUG, JUL, JUN = ("November 2026", "October 2026", "September 2026",
                                "August 2026", "July 2026", "June 2026")
WINDOW = [JUN, JUL, AUG, SEP, OCT, NOV]


def _store(key, store, months, market="NY", code=""):
    """One `commission_leg_store_trend.pivot` row — the shape this fold consumes and does not
    recompute. `months` is {label: {rung key: $}}."""
    return {"store_key": key, "store": store, "store_code": code, "market": market,
            "unattributed": key == "",
            "months": {lab: {"period": lab, "ladder": dict(lad)} for lab, lad in months.items()}}


# ── 1. THE CONVENTION, ASKED THE THIRD WAY ───────────────────────────────────────────────────────
def test_rung_one_is_the_activation_month_itself():
    assert LEGS.cohort_period_of(NOV, 1) == "2026-11"


def test_a_rung_counts_back_n_minus_one_months():
    assert LEGS.cohort_period_of(NOV, 2) == "2026-10"
    assert LEGS.cohort_period_of(NOV, 4) == "2026-08"
    assert LEGS.cohort_period_of(NOV, 6) == "2026-06"


def test_either_spelling_of_a_month_resolves_to_one_month():
    assert LEGS.cohort_period_of("2026-11", 3) == LEGS.cohort_period_of(NOV, 3)


def test_it_is_the_exact_inverse_of_the_forward_convention():
    """`period_of_leg` and `cohort_period_of` are two directions of ONE measured convention, so a
    round trip must land where it started for every rung — a one-rung drift is a whole month of
    money on the wrong cohort."""
    for n in range(1, 13):
        for day in ("2026-01-15", "2026-08-31", "2026-12-01"):
            paid = LEGS.period_of_leg(day, n)
            assert LEGS.cohort_period_of(paid, n) == day[:7]


def test_an_unusable_input_is_none_and_never_a_guessed_month():
    for bad in [(None, 2), ("not a month", 2), (NOV, None), (NOV, 0), (NOV, "x")]:
        assert LEGS.cohort_period_of(*bad) is None


# ── 2. THE DEFECT THE OWNER REPORTED ─────────────────────────────────────────────────────────────
def test_the_window_total_is_six_cohorts():
    """THE REGRESSION. $1,000 of M2 in each of six payment months is SIX cohorts' money, not one
    month's. The old column said 6,000 and named no month; the fold must name six."""
    rows = [_store("s1", "Store One", {lab: {"2": 1000.0} for lab in WINDOW})]
    got = CO.fold(WINDOW, rows)
    m2 = [c for c in got["cells"] if c["rung"] == "2"]
    assert len(m2) == 6
    assert sorted(c["activation_month"] for c in m2) == [
        "2026-05", "2026-06", "2026-07", "2026-08", "2026-09", "2026-10"]
    assert got["totals"]["received"] == 6000.0


def test_the_owners_hundred_activations():
    """OWNER'S OWN ARITHMETIC: 100 activations on $50 plans, rung 1 at 50% and rung 2 at 75% ->
    $2,500 in the activation month and $3,750 the month after."""
    def expected_for(rung, list_mrc, lines):
        rate = {"1": 0.50, "2": 0.75}.get(rung)
        if rate is None:
            return None, CO.WHY_NO_SCHEDULE
        return PROJ.rung_amount(list_mrc, rate_type=PROJ.RATE_PCT_MRC, value=rate), None

    rows = [_store("s1", "Store One", {JUL: {"1": 2500.0}, AUG: {"2": 3750.0}})]
    got = CO.fold([JUL, AUG], rows, cohorts={("s1", "2026-07"): {"lines": 100, "list_mrc": 5000.0}},
                  expected_for=expected_for, first_activation_month="2026-07")
    by = {(c["rung"]): c for c in got["cells"]}
    assert by["1"]["activation_month"] == "2026-07" and by["1"]["expected"] == 2500.0
    assert by["2"]["activation_month"] == "2026-07" and by["2"]["expected"] == 3750.0
    assert by["1"]["realisation"] == 100.0 and by["2"]["realisation"] == 100.0


def test_both_shapes_fold_from_the_same_grain():
    """The cohort grid and the payment grid are two shapes of ONE fold, so they must carry the same
    money to the cent — a second derivation would be free to disagree."""
    rows = [_store("s1", "Store One", {OCT: {"2": 100.0, "3": 50.0}, NOV: {"2": 200.0}})]
    got = CO.fold([OCT, NOV], rows)
    assert round(sum(r["received"] for r in got["cohort_rows"]), 2) == 350.0
    assert round(sum(r["received"] for r in got["payment_rows"]), 2) == 350.0
    assert got["totals"]["received"] == 350.0


def test_a_payment_row_names_the_cohort_each_column_came_from():
    """The owner's own reading: a payment month's M2..M6 columns each say WHICH activation month
    earned them."""
    rows = [_store("s1", "Store One", {NOV: {"2": 10.0, "6": 60.0}})]
    got = CO.fold([NOV], rows)
    row = next(r for r in got["payment_rows"] if r["payment_period"] == NOV)
    assert row["rungs"]["2"]["activation_month"] == "2026-10"
    assert row["rungs"]["6"]["activation_month"] == "2026-06"


# ── 3. NOTHING DECLARED MEANS NOTHING EXPECTED, AND THE CELL SAYS SO ─────────────────────────────
def test_no_declaration_is_a_sentence_and_never_a_zero():
    rows = [_store("s1", "Store One", {NOV: {"2": 100.0}})]
    got = CO.fold([NOV], rows, cohorts={("s1", "2026-10"): {"lines": 10, "list_mrc": 500.0}},
                  first_activation_month="2026-06")
    cell = got["cells"][0]
    assert cell["expected"] is None and cell["realisation"] is None
    assert cell["why"] == CO.WHY_NO_SCHEDULE
    assert "declared no commission schedule" in CO.WHY_TEXT[cell["why"]]


def test_a_rung_outside_the_declared_ladder_is_unknown_not_zero():
    """The live declaration starts at rung 2 and runs to rung 6: rung 1 is NOT declared, so M1's
    expectation is unknown. Reading it as 0.00 would say the carrier owes nothing for a first
    month."""
    lad = {"first_rung": 2, "last_rung": 6, "rate_type": PROJ.RATE_PCT_MRC, "value": 0.75,
           "day_convention": PROJ.DAY_ANNIVERSARY}
    assert PROJ.ladder_is_declared(lad)

    def expected_for(rung, list_mrc, lines):
        try:
            n = int(rung)
        except (TypeError, ValueError):
            return None, CO.WHY_NO_MONTH
        if not (lad["first_rung"] <= n <= lad["last_rung"]):
            return None, CO.WHY_NO_SCHEDULE
        return PROJ.rung_amount(list_mrc, rate_type=lad["rate_type"], value=lad["value"]), None

    rows = [_store("s1", "Store One", {NOV: {"1": 500.0, "2": 300.0}})]
    got = CO.fold([NOV], rows,
                  cohorts={("s1", "2026-11"): {"lines": 20, "list_mrc": 1000.0},
                           ("s1", "2026-10"): {"lines": 20, "list_mrc": 1000.0}},
                  expected_for=expected_for, first_activation_month="2026-06")
    by = {c["rung"]: c for c in got["cells"]}
    assert by["1"]["expected"] is None and by["1"]["why"] == CO.WHY_NO_SCHEDULE
    assert by["2"]["expected"] == 750.0 and by["2"]["realisation"] == 40.0


def test_an_unpriced_cohort_is_unknown_not_zero():
    def expected_for(rung, list_mrc, lines):
        amt = PROJ.rung_amount(list_mrc, rate_type=PROJ.RATE_PCT_MRC, value=0.75)
        return (amt, None) if amt is not None else (None, CO.WHY_UNPRICED)

    rows = [_store("s1", "Store One", {NOV: {"2": 100.0}})]
    got = CO.fold([NOV], rows, cohorts={("s1", "2026-10"): {"lines": 10, "list_mrc": None}},
                  expected_for=expected_for, first_activation_month="2026-06")
    assert got["cells"][0]["expected"] is None
    assert got["cells"][0]["why"] == CO.WHY_UNPRICED


# ── 4. THE TWO LIMITS, IN WORDS, NAMING THE CELLS THEY TOUCH ─────────────────────────────────────
def test_a_cohort_older_than_the_statement_cannot_be_completed():
    """MEASURED LIVE: the activation statement starts June 2026, so November's M6 sits on a cohort
    the statement's first month, and anything before it has no activation record at all."""
    rows = [_store("s1", "Store One", {NOV: {"6": 600.0, "12": 90.0}})]
    got = CO.fold([NOV], rows, first_activation_month="2026-06")
    by = {c["rung"]: c for c in got["cells"]}
    assert by["12"]["activation_month"] == "2025-12"
    assert by["12"]["why"] == CO.WHY_BEFORE_FEED
    lim = {l["limit"]: l for l in got["limits"]}
    assert lim[CO.WHY_BEFORE_FEED]["cells"] == 1
    assert lim[CO.WHY_BEFORE_FEED]["received"] == 90.0
    assert lim[CO.WHY_BEFORE_FEED]["months"] == ["2025-12"]


def test_the_statements_first_month_is_flagged_as_part_loaded():
    rows = [_store("s1", "Store One", {NOV: {"6": 600.0}})]
    got = CO.fold([NOV], rows, first_activation_month="2026-06")
    lim = {l["limit"]: l for l in got["limits"]}
    assert lim["activation_statement_first_month"]["cells"] == 1
    assert "part-loaded" in lim["activation_statement_first_month"]["note"]


def test_a_missing_cohort_month_is_named_not_guessed():
    """MEASURED LIVE on store 957: the activation statement carries June and August but no JULY for
    that store, so November's M5 has no cohort to sit against."""
    rows = [_store("s1", "Store One", {NOV: {"5": 1755.0}})]
    got = CO.fold([NOV], rows, cohorts={("s1", "2026-06"): {"lines": 70, "list_mrc": 2204.07}},
                  expected_for=lambda *_a: (999.0, None), first_activation_month="2026-06")
    cell = got["cells"][0]
    assert cell["activation_month"] == "2026-07"
    assert cell["expected"] is None and cell["why"] == CO.WHY_NO_COHORT
    assert any(l["limit"] == CO.WHY_NO_COHORT for l in got["limits"])


def test_a_rung_that_names_no_month_belongs_to_no_cohort():
    rows = [_store("s1", "Store One", {NOV: {LEGS.LADDER_UNKNOWN: 687.50}})]
    got = CO.fold([NOV], rows, first_activation_month="2026-06")
    cell = got["cells"][0]
    assert cell["activation_month"] is None
    assert cell["rung"] == CO.UNLABELLED_KEY
    assert cell["why"] == CO.WHY_NO_MONTH
    assert cell["received"] == 687.50


def test_the_line_match_limit_travels_with_every_answer():
    got = CO.fold([NOV], [_store("s1", "Store One", {NOV: {"2": 1.0}})])
    assert "different order numbers" in got["line_match_note"]


def test_no_limit_is_claimed_when_no_cell_is_affected():
    rows = [_store("s1", "Store One", {NOV: {"2": 100.0}})]
    got = CO.fold([NOV], rows, cohorts={("s1", "2026-10"): {"lines": 5, "list_mrc": 200.0}},
                  expected_for=lambda *_a: (150.0, None), first_activation_month="2026-01")
    assert got["limits"] == []


# ── 5. MONEY WITH NO STORE IS ITSELF, AND A PARTIAL MONTH IS MARKED ─────────────────────────────
def test_money_matching_no_store_keeps_its_own_row():
    rows = [_store("", "(No store matched)", {NOV: {"2": 25.0}}),
            _store("s1", "Store One", {NOV: {"2": 75.0}})]
    got = CO.fold([NOV], rows)
    un = [c for c in got["cells"] if c["unattributed"]]
    assert len(un) == 1 and un[0]["received"] == 25.0
    assert got["totals"]["received"] == 100.0


def test_a_partial_payment_month_is_marked_on_its_cells():
    rows = [_store("s1", "Store One", {NOV: {"2": 10.0}})]
    got = CO.fold([NOV], rows, partials=[NOV])
    assert got["cells"][0]["partial"] is True


# ── 6. THE RUNG COLUMNS COME FROM THE DATA ───────────────────────────────────────────────────────
def test_a_rung_the_feed_carries_is_a_column_and_nothing_counts_to_six():
    rows = [_store("s1", "Store One", {NOV: {"2": 1.0, "9": 1.0}})]
    got = CO.fold([NOV], rows)
    assert got["rungs"] == ["2", "9"]


def test_a_rung_owed_but_never_paid_is_still_a_column():
    """The whole point of the expected side: a cohort that was owed a rung and paid nothing must be
    a visible row, not an absent one."""
    rows = [_store("s1", "Store One", {NOV: {"2": 0.0}, OCT: {"2": 50.0}})]
    got = CO.fold([OCT, NOV], rows,
                  cohorts={("s1", "2026-10"): {"lines": 10, "list_mrc": 400.0},
                           ("s1", "2026-09"): {"lines": 10, "list_mrc": 400.0}},
                  expected_for=lambda *_a: (300.0, None), first_activation_month="2026-01")
    assert "2" in got["rungs"]
    paid_nov = next(c for c in got["cells"] if c["activation_month"] == "2026-10")
    assert paid_nov["expected"] == 300.0 and paid_nov["received"] == 0.0
    assert paid_nov["realisation"] == 0.0


# ── 7. NO RATE, NO MONTH COUNT AND NO GROSS-UP LIVES IN THIS MODULE ─────────────────────────────
def test_the_fold_holds_no_rate_and_no_month_count():
    """AST-BASED, deliberately. Prose may EXPLAIN a measured rate (and this module's docstring does,
    quoting the owner); a LITERAL may not be the thing the code multiplies by. The same distinction
    §COMMCALC-139's lock already draws."""
    import ast
    import inspect
    tree = ast.parse(inspect.getsource(CO))
    nums = [n.value for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, (int, float))
            and not isinstance(n.value, bool)]
    for banned in (0.915, 0.75, 0.5, 0.25, 6, 12):
        assert banned not in nums, f"{banned} is config, not code (RULE TWO)"
    assert not [n for n in ast.walk(tree)
                if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "range"], \
        "a rung ladder is the data's, never a range()"


# ── 8. THE HEADLINE RATIO COMPARES LIKE WITH LIKE ────────────────────────────────────────────────
def test_realisation_is_taken_over_the_cells_that_have_both_sides():
    """MEASURED LIVE 2026-12-22: 386 of 575 cells on the MA-fed tenant have no expected figure at all
    (rungs outside the declared ladder, cohorts older than the statement). Dividing ALL the received
    money by the expected figure of SOME of it read as 178% — a comparison of two populations, not an
    over-payment. The ratio must be taken over the cells that have both."""
    rows = [_store("s1", "Store One", {NOV: {"1": 1000.0, "2": 300.0}})]
    got = CO.fold([NOV], rows,
                  cohorts={("s1", "2026-11"): {"lines": 10, "list_mrc": 800.0},
                           ("s1", "2026-10"): {"lines": 10, "list_mrc": 800.0}},
                  expected_for=lambda rung, mrc, lines: (
                      (600.0, None) if rung == "2" else (None, CO.WHY_NO_SCHEDULE)),
                  first_activation_month="2026-06")
    t = got["totals"]
    assert t["received"] == 1300.0
    assert t["received_compared"] == 300.0 and t["expected"] == 600.0
    assert t["realisation"] == 50.0
    assert t["received_without_expected"] == 1000.0
    assert t["cells_compared"] == 1 and t["cells_without_expected"] == 1
    row = got["payment_rows"][0]
    assert row["realisation"] == 50.0 and row["received"] == 1300.0


def test_a_company_with_no_statement_is_told_once_not_a_thousand_times():
    """MEASURED LIVE: the house org has no activation statement on this feed at all, which produced
    999 separate 'that month is missing' cells. The absent FEED is one fact and is said once."""
    rows = [_store("s1", "Store One", {lab: {"2": 10.0, "3": 10.0} for lab in WINDOW})]
    got = CO.fold(WINDOW, rows, cohorts={}, expected_for=lambda *_a: (5.0, None),
                  first_activation_month=None)
    assert {c["why"] for c in got["cells"]} == {CO.WHY_NO_STATEMENT}
    lims = {l["limit"] for l in got["limits"]}
    assert lims == {CO.WHY_NO_STATEMENT}
    assert "no activation statement loaded at all" in CO.WHY_TEXT[CO.WHY_NO_STATEMENT]


# ── 9. OWED MONEY AND WITHDRAWABLE MONEY ARE TWO ANSWERS, NOT ONE (§COMMCALC-141 → §COMMCALC-142) ─
#: One detail in the shape `carrier_expected_comp.rung_expectation_detail` answers in, so the fold is
#: proved against the callback's real contract and not against a convenience of the test.
def _detail(total, *, contractual=0.0, withdrawable=0.0, unstated=0.0, why=None):
    kinds = tuple(k for k, v in (("contractual", contractual), ("spf", withdrawable),
                                 ("unstated", unstated)) if v)
    return {"total": total, "why": why, "contractual": contractual, "withdrawable": withdrawable,
            "unstated": unstated, "kinds": kinds}


def test_an_expected_figure_says_how_much_of_itself_is_owed():
    """THE DEFECT THIS SECTION REPRODUCES: the owner saw ONE 'expected' figure that silently mixed
    money the carrier owes under the agreement with money it may withdraw on notice. Measured live
    1 Nov–18 Dec 2026, $65,743.68 contractual against $70,955.74 of incentive funding."""
    rows = [_store("s1", "Store One", {NOV: {"2": 900.0, "5": 400.0}})]
    got = CO.fold([NOV], rows,
                  cohorts={("s1", "2026-10"): {"lines": 20, "list_mrc": 1000.0},
                           ("s1", "2026-07"): {"lines": 20, "list_mrc": 1000.0}},
                  expected_for=lambda rung, mrc, lines: (
                      _detail(750.0, contractual=750.0) if rung == "2"
                      else _detail(750.0, withdrawable=750.0)),
                  first_activation_month="2026-01")
    by = {c["rung"]: c for c in got["cells"]}
    assert by["2"]["expected"] == 750.0
    assert by["2"]["contractual"] == 750.0 and by["2"]["withdrawable"] == 0.0
    assert by["5"]["expected"] == 750.0
    assert by["5"]["contractual"] == 0.0 and by["5"]["withdrawable"] == 750.0
    t = got["totals"]
    assert t["expected"] == 1500.0
    assert t["contractual_total"] == 750.0 and t["withdrawable_total"] == 750.0
    assert t["withdrawable_share"] == 50.0


def test_the_parts_always_sum_to_the_expected_figure():
    rows = [_store("s1", "Store One", {NOV: {"2": 100.0}})]
    got = CO.fold([NOV], rows, cohorts={("s1", "2026-10"): {"lines": 10, "list_mrc": 500.0}},
                  expected_for=lambda *_a: _detail(600.0, contractual=200.0, withdrawable=250.0,
                                                   unstated=150.0),
                  first_activation_month="2026-01")
    c = got["cells"][0]
    assert round(c["contractual"] + c["withdrawable"] + c["unstated"], 2) == c["expected"]
    t = got["totals"]
    assert round(t["contractual_total"] + t["withdrawable_total"]
                 + t["unstated_total"], 2) == t["expected"]


def test_an_unstated_promise_is_never_counted_as_owed():
    """DIRECTIVE 2026-10-30 / §STOREOPS-22: silence is not a declaration. A rung whose kind nobody
    stated is its own figure and is folded into neither the owed side nor the withdrawable one."""
    rows = [_store("s1", "Store One", {NOV: {"2": 100.0}})]
    got = CO.fold([NOV], rows, cohorts={("s1", "2026-10"): {"lines": 10, "list_mrc": 500.0}},
                  expected_for=lambda *_a: _detail(375.0, unstated=375.0),
                  first_activation_month="2026-01")
    t = got["totals"]
    assert t["unstated_total"] == 375.0
    assert t["contractual_total"] == 0.0 and t["withdrawable_total"] == 0.0
    assert got["cells"][0]["kinds"] == ["unstated"]
    assert got["unstated_kind_note"] and "nobody has stated" in got["unstated_kind_note"].lower()


def test_a_callback_that_states_no_promise_states_no_promise():
    """A two-value callback carries no kinds at all, so its money is UNSTATED — not quietly owed.
    The §COMMCALC-140 callers that answer `(amount, why)` keep working and keep their meaning."""
    rows = [_store("s1", "Store One", {NOV: {"2": 100.0}})]
    got = CO.fold([NOV], rows, cohorts={("s1", "2026-10"): {"lines": 10, "list_mrc": 500.0}},
                  expected_for=lambda *_a: (375.0, None), first_activation_month="2026-01")
    c = got["cells"][0]
    assert c["expected"] == 375.0
    assert c["unstated"] == 375.0 and c["contractual"] == 0.0 and c["withdrawable"] == 0.0


def test_a_cell_with_no_expected_figure_has_no_parts_either():
    """`None` is not zero anywhere on this report: a cell nobody declared a rate for must not read as
    '$0.00 owed, $0.00 withdrawable', which is a statement about a contract."""
    rows = [_store("s1", "Store One", {NOV: {"2": 100.0}})]
    got = CO.fold([NOV], rows, cohorts={("s1", "2026-10"): {"lines": 10, "list_mrc": 500.0}},
                  expected_for=lambda *_a: _detail(None, why=CO.WHY_NO_SCHEDULE),
                  first_activation_month="2026-01")
    c = got["cells"][0]
    assert c["expected"] is None and c["why"] == CO.WHY_NO_SCHEDULE
    assert c["contractual"] is None and c["withdrawable"] is None and c["unstated"] is None
    assert c["kinds"] == []
    assert got["totals"]["contractual_total"] is None
    assert got["totals"]["withdrawable_total"] is None


def test_zero_is_still_an_answer_with_the_parts_beside_it():
    """A rung DECLARED at 0% answers 0.00 and stays comparable — the one truthiness test in this
    module guards the realisation division alone (§COMMCALC-141)."""
    rows = [_store("s1", "Store One", {NOV: {"2": 100.0}})]
    got = CO.fold([NOV], rows, cohorts={("s1", "2026-10"): {"lines": 10, "list_mrc": 500.0}},
                  expected_for=lambda *_a: _detail(0.0, contractual=0.0),
                  first_activation_month="2026-01")
    c = got["cells"][0]
    assert c["expected"] == 0.0 and c["why"] is None
    assert c["contractual"] == 0.0 and c["realisation"] is None
    assert got["totals"]["cells_compared"] == 1
    assert got["totals"]["withdrawable_share"] is None


def test_the_notice_the_carrier_must_give_is_named_in_words():
    """The owner reads this report, so the figure says what it MEANS: money that can be withdrawn on
    five days' written notice. The number of days is the declaration's, never this module's."""
    rows = [_store("s1", "Store One", {NOV: {"5": 400.0}})]
    got = CO.fold([NOV], rows, cohorts={("s1", "2026-07"): {"lines": 20, "list_mrc": 1000.0}},
                  expected_for=lambda *_a: _detail(750.0, withdrawable=750.0),
                  first_activation_month="2026-01", withdrawable_notice_days=5)
    note = got["withdrawable_note"]
    assert note and "5 days" in note and "notice" in note.lower()
    assert got["withdrawable_notice_days"] == 5


def test_an_undeclared_notice_period_is_said_rather_than_invented():
    rows = [_store("s1", "Store One", {NOV: {"5": 400.0}})]
    got = CO.fold([NOV], rows, cohorts={("s1", "2026-07"): {"lines": 20, "list_mrc": 1000.0}},
                  expected_for=lambda *_a: _detail(750.0, withdrawable=750.0),
                  first_activation_month="2026-01")
    assert got["withdrawable_notice_days"] is None
    assert "how much notice" in got["withdrawable_note"].lower()


def test_no_promise_note_is_claimed_when_no_cell_carries_one():
    rows = [_store("s1", "Store One", {NOV: {"2": 100.0}})]
    got = CO.fold([NOV], rows, cohorts={("s1", "2026-10"): {"lines": 10, "list_mrc": 500.0}},
                  expected_for=lambda *_a: _detail(375.0, contractual=375.0),
                  first_activation_month="2026-01")
    assert got["withdrawable_note"] is None and got["unstated_kind_note"] is None


def test_the_rows_carry_the_split_on_both_shapes():
    rows = [_store("s1", "Store One", {NOV: {"2": 900.0, "5": 400.0}})]
    got = CO.fold([NOV], rows,
                  cohorts={("s1", "2026-10"): {"lines": 20, "list_mrc": 1000.0},
                           ("s1", "2026-07"): {"lines": 20, "list_mrc": 1000.0}},
                  expected_for=lambda rung, mrc, lines: (
                      _detail(750.0, contractual=750.0) if rung == "2"
                      else _detail(750.0, withdrawable=750.0)),
                  first_activation_month="2026-01")
    for shape in ("cohort_rows", "payment_rows"):
        assert round(sum(r["contractual"] or 0 for r in got[shape]), 2) == 750.0, shape
        assert round(sum(r["withdrawable"] or 0 for r in got[shape]), 2) == 750.0, shape
    pay = got["payment_rows"][0]
    assert pay["rungs"]["2"]["contractual"] == 750.0
    assert pay["rungs"]["5"]["withdrawable"] == 750.0


def test_two_cohorts_of_one_rung_sum_their_parts_rather_than_overwrite():
    """The payment shape folds several payment months into one rung column; the split must add up
    exactly as `received` and `expected` do."""
    rows = [_store("s1", "Store One", {OCT: {"2": 100.0}, NOV: {"2": 100.0}})]
    got = CO.fold([OCT, NOV], rows,
                  cohorts={("s1", "2026-09"): {"lines": 20, "list_mrc": 1000.0},
                           ("s1", "2026-10"): {"lines": 20, "list_mrc": 1000.0}},
                  expected_for=lambda *_a: _detail(750.0, contractual=500.0, withdrawable=250.0),
                  first_activation_month="2026-01")
    cell = got["cohort_rows"][0]["rungs"]["2"] if len(got["cohort_rows"]) == 1 else None
    assert got["totals"]["contractual_total"] == 1000.0
    assert got["totals"]["withdrawable_total"] == 500.0
    assert cell is None or cell["contractual"] == 500.0
