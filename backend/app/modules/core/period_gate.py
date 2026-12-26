"""THE LANDING GATE for a month period — one home, every module (index §CORE-66).

Owner report 2026-12-03: a tenant's commission statement was committed with the period box reading
`october`. 1,320 rows and $255,756.67 of payout landed under the literal 'october' and were found
by NO reader — every report looks a month up as 'October 2026' / '2026-10' — so October's P&L read
$0 revenue and $0 COGS while the data sat in the table.

THE CLASS, not the instance. `account/_period.parse_period('october')` answers (10, 0): month
known, year ZERO. Every `1 <= pm <= 12 and py` test in the platform therefore read a string that
unmistakably names a month as "not a month period at all" — the branch whose whole purpose is to
leave 'Q3' and '' alone — so `canonical_period` stored it verbatim and `is_canonical_period`
declared it CORRECT, by the very function whose job is to call an unfindable spelling an orphan.
`account/_period.period_shape` now tells those two questions apart; this module is the one place
that turns its answer into a REFUSAL at a writer.

Why a refusal and not a repair: the year is never invented. A statement silently dated to this
year would be booked to a month its own file never named — the same defect wearing a hat. The
person is asked for the year, in a sentence that names the spelling to type.

Every writer that stamps a caller-supplied `period` onto the rows it inserts calls one of the two
functions below BEFORE it writes anything, so a refusal can never half-land a month. A writer that
answers the question with its own copy instead of dereferencing this module is the defect returning,
and `harness_period_one_spelling.py` §J fails the build on one.
"""
from fastapi import HTTPException

from app.modules.account import _period as _pd


def refuse_incomplete_period(period):
    """THE REFUSAL, and nothing else: a 400 naming the missing year when `period` names a month
    without one, otherwise the value handed in, BYTE FOR BYTE.

    This is the entry point every writer uses, because a gate that also RESPELLS the period is a
    second change riding along: the numeric form `'2026-10'` is what several landings hand on to
    their own helpers (`storeops/pto_accrual.month_bounds` splits on `-`), so canonicalising at the
    door would crash a caller the refusal was never about. Refusing is additive — it closes the hole
    and changes nothing else. A writer that wants the canonical spelling asks for it by calling
    `landing_period` below, which is the one door where that was already happening.

    The question itself is not answered here: `_period.incomplete_period_reason` is dereferenced,
    never re-derived. One fact, one home."""
    reason = _pd.incomplete_period_reason(period)
    if reason:
        raise HTTPException(400, reason)
    return period


def landing_period(period):
    """The refusal above, THEN the canonical spelling ('October 2026'). For the landing that
    already stored the canonical spelling before this gate existed — the commission ledger — so its
    behaviour is unchanged apart from the refusal. A blank period, and a string that is not a month
    period at all ('Q3'), pass through exactly as before.

    Every other door calls `refuse_incomplete_period`. The five ingest doors that store a
    non-canonical spelling are a measured §19.47 sibling, reported in the index, not quietly
    respelled here."""
    period = refuse_incomplete_period(period)
    return _pd.canonical_period(period) if period else period


def refuse_unreadable_period(period):
    """THE READ REFUSAL: a 400 when `period` names no month that a reader could find, otherwise the
    value handed in, BYTE FOR BYTE.

    `refuse_incomplete_period` above is the LANDING half — it stops a month with no year being
    STAMPED on rows. This is the READ half, found by access probe run 361 (2026-12-26, module
    `account`, index §CORE-66.7): six money reads took the caller's `{period}` into
    `_period.period_keys()` and on into `.in_("period", …)`, so a string that names no month became
    a filter value. `GET /account/pl/abc` answered a $0 statement and `GET /account/credit-memos/'
    or 1=1--` answered a masked 500 — the same route unable to ANSWER, twice over, and the zero is
    the dangerous one because zero looks like a figure.

    BOTH halves of the question are refused here, because a read cannot find either kind: a month
    with no year ('october') gets the LANDING sentence, which asks for the year, and a string that
    is no month at all ('abc', 'Q3') gets the read sentence. Each sentence has one home in
    `_period`; neither is re-derived, and no year is ever guessed.

    It REFUSES and nothing else — it never respells the period. A caller that hands the numeric
    form on to a helper which splits it on '-' must get back exactly what it passed in.

    ★ NO LOCKOUT ★ A blank period means "every period" at several reads and passes through. And no
    call that answers can stop answering: a period that reaches real rows parses as a month by
    construction, so this can only refuse a call that already answered zero or raised."""
    period = refuse_incomplete_period(period)
    reason = _pd.unreadable_period_reason(period)
    if reason:
        raise HTTPException(400, reason)
    return period
