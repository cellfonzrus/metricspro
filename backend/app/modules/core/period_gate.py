"""THE LANDING GATE for a month period — one home, every module (index §CORE-65).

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

Every writer that stamps a caller-supplied `period` onto the rows it inserts calls `landing_period`
BEFORE it writes anything (so a refusal can never half-land a month), and stores what it returns —
the canonical spelling. A writer that stamps its own literal instead is the defect returning, and
`harness_period_one_spelling.py` §J fails the build on one.
"""
from fastapi import HTTPException

from app.modules.account import _period as _pd


def landing_period(period):
    """The period a LANDING may stamp on the rows it inserts: the CANONICAL spelling ('October
    2026'), or a 400 naming the missing year. A blank period, and a string that is not a month
    period at all ('Q3'), pass through exactly as before — this changes nothing for them.

    The question itself is not answered here: `_period.incomplete_period_reason` and
    `_period.canonical_period` are dereferenced, never re-derived. One fact, one home."""
    reason = _pd.incomplete_period_reason(period)
    if reason:
        raise HTTPException(400, reason)
    return _pd.canonical_period(period) if period else period
