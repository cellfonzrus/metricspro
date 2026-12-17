"""§STOREOPS-22 — WHERE A SALARY BELONGS IS A DECLARATION, NOT A SIDE EFFECT OF A SCHEDULE.

Owner directive 2026-12-17, on a decision card: a market manager's pay is "company overhead, no
store". Before this, `payroll_salary.allocate_across_stores` had no rung that could say so — a
person the org assigned nothing landed on whichever store they happened to be scheduled into
(measured live: Dixit Chauhan's $8,000 fell entirely on QV in November, where he logged no hours at
all, and split Ave U / Lefferts in October off 23 scheduled hours).

These tests are the claim; they were written first and were red against `main`.
"""
import datetime as _dt

from app.modules.storeops import payroll_salary as ps


# ── THE DECLARATION ITSELF ───────────────────────────────────────────────────────────────────────
def test_the_declaration_has_one_reader():
    """Only the declared word 'company' means company; everything else is today's ladder."""
    assert ps.allocation_is_company({"pay_allocation": ps.ALLOCATION_COMPANY}) is True
    assert ps.allocation_is_company({"pay_allocation": " Company "}) is True   # trimmed, case-folded
    assert ps.allocation_is_company({"pay_allocation": ps.ALLOCATION_STORES}) is False


def test_an_absent_declaration_is_not_a_declaration():
    """A roster row from a database where the column does not exist yet, a blank, and a value this
    platform does not know must ALL keep the money exactly where it is today. A pay path may never
    move a dollar because a column is missing."""
    for row in ({}, {"pay_allocation": None}, {"pay_allocation": ""},
                {"pay_allocation": "   "}, {"pay_allocation": "somewhere-else"}):
        assert ps.allocation_is_company(row) is False, row


# ── THE RUNG ─────────────────────────────────────────────────────────────────────────────────────
def test_company_wide_pay_lands_on_no_store():
    """The whole figure goes to the one sentinel `storeops/labour_cost` already books company-wide,
    so the money stays on the wages line and no store carries any of it."""
    got = ps.allocate_across_stores({}, 8000.0, "QV", company_wide=True)
    assert got == {ps.UNASSIGNED_STORE: 8000.0}


def test_company_wide_beats_the_hours_and_the_home_store():
    """★ THE WHOLE POINT ★ — hours worked, a home store, even an assigned coverage set do not place
    this person's pay. Rung 0 is above all three, because the owner declared the ANSWER, not an
    input to it."""
    hours = {"Ave U": 17.0, "Lefferts": 6.0}
    assert ps.allocate_across_stores(hours, 8175.83, "QV", company_wide=True) == {
        ps.UNASSIGNED_STORE: 8175.83}
    assert ps.allocate_across_stores(hours, 8175.83, "QV", covered=["QV", "Utica", "Nostrand"],
                                     company_wide=True) == {ps.UNASSIGNED_STORE: 8175.83}


def test_the_rung_is_off_by_default():
    """Byte-for-byte today's answers when nothing is declared — the three existing rungs."""
    assert ps.allocate_across_stores({}, 8000.0, "QV") == {"QV": 8000.0}
    assert ps.allocate_across_stores({}, 8000.0, None) == {ps.UNASSIGNED_STORE: 8000.0}
    assert ps.allocate_across_stores({"A": 1.0, "B": 1.0}, 100.0, "QV") == {"A": 50.0, "B": 50.0}
    assert ps.allocate_across_stores({"Grand": 160.0}, 1000.0, "Diversey",
                                     covered=["Grand", "Cicero"]) == {"Grand": 500.0,
                                                                      "Cicero": 500.0}


def test_a_company_declaration_still_foots_to_the_cent():
    """A rung that loses a cent would take real money off the books."""
    for amount in (8000.0, 7912.09, 0.01, 1234.567):
        got = ps.allocate_across_stores({"A": 3.0}, amount, "A", company_wide=True)
        assert round(sum(got.values()), 2) == round(float(amount), 2)


# ── THE PATH THAT USES IT ────────────────────────────────────────────────────────────────────────
def _employee(**over):
    row = {"employee_id": "E173", "name": "A Market Manager", "pay_basis": "monthly",
           "pay_amount": 8000.0, "home_store": "QV", "is_active": True}
    row.update(over)
    return row


def _settings():
    """The shape `core.router.pay_period_for` reads — weekly periods, the house default."""
    return {"work_week_start_dow": 0, "pay_period_type": "weekly", "payday_dow": 4,
            "payday_weeks_after": 1, "biweekly_anchor": None}


def test_apply_to_by_store_reads_the_declaration():
    """The override asks the roster row itself, so no caller can forget to pass it."""
    lo, hi = _dt.date(2026, 11, 1), _dt.date(2026, 12, 1)
    emp = _employee(pay_allocation=ps.ALLOCATION_COMPANY)
    out = ps.apply_to_by_store({"QV": {"store_code": "QV", "hours": 194.49, "amount": 1172.25}},
                               [emp], {}, {}, _settings(), lo, hi)
    assert round(out.get(ps.UNASSIGNED_STORE, {}).get("amount", 0.0), 2) > 0
    # QV keeps its own staff's dollars and gains none of the salary.
    assert round(out["QV"]["amount"], 2) == 1172.25


def test_without_the_declaration_the_salary_still_lands_on_the_home_store():
    """The regression that proves the default is untouched: this is the measured November shape."""
    lo, hi = _dt.date(2026, 11, 1), _dt.date(2026, 12, 1)
    out = ps.apply_to_by_store({"QV": {"store_code": "QV", "hours": 194.49, "amount": 1172.25}},
                               [_employee()], {}, {}, _settings(), lo, hi)
    assert ps.UNASSIGNED_STORE not in out
    assert round(out["QV"]["amount"], 2) > 1172.25


def test_the_hours_stay_on_the_store_that_worked_them():
    """Hours are a fact about where somebody stood; only the DOLLARS are declared away. The owner's
    2026-07-27 directive ('hours columns still display') is not reopened by this change."""
    lo, hi = _dt.date(2026, 11, 1), _dt.date(2026, 12, 1)
    emp = _employee(pay_allocation=ps.ALLOCATION_COMPANY)
    out = ps.apply_to_by_store({"QV": {"store_code": "QV", "hours": 194.49, "amount": 0.0}},
                               [emp], {"E173": {"QV": 12.0}}, {"E173": {"QV": 0.0}},
                               _settings(), lo, hi)
    assert out["QV"]["hours"] == 194.49
    assert round(out["QV"]["amount"], 2) == 0.0
