"""Unit (§CORE-66.7): a READ refuses a period that names no month, instead of asking the store.

Measured on production `92588d9` by access probe run 361 (2026-12-26, module `account`), signed in
as the probe's own tenant admin. Six money reads took the caller's `{period}` straight into
`_period.period_keys()` -> `.in_("period", [...])`:

    GET /api/v1/account/credit-memos/october            -> 200  {"credit_memos": [], "count": 0}
    GET /api/v1/account/pl/abc                          -> 200  {"computed": false, ... all zero}
    GET /api/v1/account/credit-memos/' or 1=1--         -> 500  {"detail":"A system error ..."}

TWO wrong answers from ONE missing question. `period_keys` keeps the caller's literal verbatim (its
documented contract — a query may never lose a row), so a string that names no month becomes a
filter VALUE: PostgREST answers "no rows" for most of them and REFUSES the filter outright for the
ones whose spelling its `in.(...)` grammar cannot carry unquoted. A zero P&L and a masked 500 are
both the route failing to ANSWER, and the zero is the one that hides — zero is a plausible figure.

The class, not the instance: **a read whose period names no month must refuse, because there is
nothing for it to look up.** The question already has one home — `_period.period_shape` — and the
refusal now has one too, beside the landing refusal §CORE-66 built for writers.

Nothing that answers today loses its answer: a period that reaches real rows parses to
SHAPE_MONTH by construction (`period_keys` only builds the canonical spellings for those).
"""
import pytest
from fastapi import HTTPException

from app.modules.account import _period as pd
from app.modules.core import period_gate


# Every spelling measured on production that answered 200-with-zeros or a masked 500.
NAMES_NO_MONTH = ("abc", "null", "Q3", "FY26", "-1", "99999999", "0000-00", "2026-13",
                  "' or 1=1--", "or 1=1--", "1=1--", "not.is.null", "in.(2026-11,2026-10)",
                  "\x00", "*")
NAMES_A_MONTH_NO_YEAR = ("october", "Oct", "sept", "DECEMBER")
# the spellings a real caller sends: the picker's month-name form and the numeric form
READABLE = ("2026-11", "November 2026", "november 2026", "Nov 2026", "2026-8", "2026-11--")


def test_the_reason_is_a_sentence_for_every_unreadable_spelling():
    for p in NAMES_NO_MONTH:
        reason = pd.unreadable_period_reason(p)
        assert reason, f"{p!r} names no month and must get a reason"
        assert "YYYY-MM" in reason, "the sentence names the spelling to type"


def test_a_readable_period_gets_no_reason():
    for p in READABLE:
        assert pd.unreadable_period_reason(p) == "", f"{p!r} is readable"


def test_a_blank_period_is_left_alone():
    """A blank period is 'no filter', not a bad one — `/royalty/reports?period=` lists every
    report. Refusing it would be a LOCKOUT, which is a defect of equal weight."""
    for p in ("", "   ", None):
        assert pd.unreadable_period_reason(p) == ""
        assert period_gate.refuse_unreadable_period(p) == p


def test_the_read_gate_refuses_with_a_400_and_never_guesses():
    for p in NAMES_NO_MONTH:
        with pytest.raises(HTTPException) as e:
            period_gate.refuse_unreadable_period(p)
        assert e.value.status_code == 400
        assert "YYYY-MM" in str(e.value.detail)


def test_the_read_gate_refuses_a_month_with_no_year_through_the_landing_sentence():
    """One gate, both halves of the question: a month with no year is unfindable for the same
    reason, and its sentence (which asks for the year) already has a home."""
    for p in NAMES_A_MONTH_NO_YEAR:
        with pytest.raises(HTTPException) as e:
            period_gate.refuse_unreadable_period(p)
        assert e.value.status_code == 400
        assert "names a month but no year" in str(e.value.detail)


def test_a_readable_period_passes_through_byte_for_byte():
    """The gate REFUSES and nothing else — it must not respell, or a caller that splits on '-'
    (`storeops/pto_accrual.month_bounds`) breaks on a refusal that was never about it."""
    for p in READABLE:
        assert period_gate.refuse_unreadable_period(p) == p


def test_the_gate_dereferences_the_one_home_and_re_derives_nothing():
    import inspect
    src = inspect.getsource(period_gate.refuse_unreadable_period)
    assert "unreadable_period_reason" in src
    assert "incomplete_period_reason" in src or "refuse_incomplete_period" in src
    assert "parse_period" not in src, "the shape question has one home; this asks it"
    assert "period_shape" not in src, "asking the shape here is the second copy"


def test_the_reason_home_asks_the_shape_and_spells_no_month_table():
    import inspect
    src = inspect.getsource(pd.unreadable_period_reason)
    assert "period_shape" in src, "the three answers have one home"
    assert "January" not in src and "october" not in src.lower().replace("october'", "")
