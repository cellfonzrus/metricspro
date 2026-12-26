"""Canonical period handling for the finance module (account / payables / billing).

The recurring finance bug is the period-spelling duality: uploads across the app store the same
month under two spellings — the daily-sales / ePay path writes the month-NAME form ("June 2026")
while compute is invoked with the numeric form ("2026-06"). A Supabase filter that queries only
ONE spelling silently returns no rows → the retail P&L came out $0 (fixed once in `coa.build_inputs`,
commit 458d5ec). `coa`, `recon`, and `residual_subs` each re-implemented this — three independent
copies plus two divergent `parse_period`s — so every new filter risked forgetting the other spelling.

This is the single source of truth. Every period-filtered query in the finance tree routes its
`.in_("period", …)` value through `period_keys()`, and every finance module parses a period string
through `parse_period()`. It is deliberately module-local (NOT in `core/**`) so it unblocks the
finance tree without a shared-file escalation.
"""

_MONTHS = ["", "January", "February", "March", "April", "May", "June", "July",
           "August", "September", "October", "November", "December"]
# every spelling of a month name a person types: the full name, its 3-letter abbreviation, 'sept'
_MONTH_LOOKUP = {m.lower(): i for i, m in enumerate(_MONTHS) if m}
_MONTH_LOOKUP.update({m[:3].lower(): i for i, m in enumerate(_MONTHS) if m})
_MONTH_LOOKUP["sept"] = 9


def parse_period(period: str):
    """'June 2026' -> (6, 2026). Also accepts the numeric 'YYYY-MM' form.

    Returns (month, year); (0, 0) when unparseable. Robust across BOTH spellings — unlike the
    month-name-only `commcalc.calculator.parse_period`, the numeric form is parsed correctly
    (that variant returned month=1 for '2026-06'). Behaviour is byte-identical to the previous
    `coa.parse_period` (which this replaces as the finance-wide canonical parser).

    Since 2026-09-22 (index §30.15) an ABBREVIATED month name ('Aug 2026', 'aug 2026', 'Sept 2026')
    and a one-digit month ('2026-8') parse too — a spelling the platform accepted at a landing must
    be one it can read back. Everything that parsed before parses to the same answer."""
    p = (period or "").strip().lower()
    if "-" in p and p.split("-")[0].isdigit():
        y, m = p.split("-")[:2]
        try:
            return int(m), int(y)
        except ValueError:
            return 0, 0
    parts = p.split()
    mo = _MONTH_LOOKUP.get(parts[0], 0) if parts else 0
    yr = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 0
    return mo, yr


# THREE ANSWERS, NOT TWO (owner report 2026-12-03, index §CORE-66). `parse_period` answers
# (month, year), and a month with NO year comes back as (10, 0) — indistinguishable, to every
# `1 <= pm <= 12 and py` test in this file, from 'Q3' or ''. So the period box reading `october`
# was stored verbatim AND reported canonical by the very function whose job is to call that an
# orphan: 1,320 commission rows of one tenant, $255,756.67, matched by no reader, so that month's
# P&L read zero revenue and zero cost while the data sat in the table.
# "Does this string name a month?" and "is this a period a landing may store?" are two
# questions and this is the one home that tells them apart. Nothing here invents a year: a
# statement booked to a month its own file never named is the same defect wearing a hat.
SHAPE_MONTH = "month"                  # complete — canonical_period gives the stored spelling
SHAPE_MONTH_NO_YEAR = "month_no_year"  # names a month, no year — INCOMPLETE, never storable
SHAPE_NOT_A_PERIOD = "not_a_period"    # 'Q3', '', 'FY26' — not a month period; left alone


def period_shape(period):
    """THE ONE answer to "what kind of period string is this": `SHAPE_MONTH`,
    `SHAPE_MONTH_NO_YEAR` or `SHAPE_NOT_A_PERIOD`. `canonical_period`, `is_canonical_period` and
    `incomplete_period_reason` all dereference it, and so must every landing door — a caller that
    re-derives the test from `parse_period` re-opens the hole above. PURE."""
    pm, py = parse_period(str(period or "").strip())
    if not 1 <= pm <= 12:
        return SHAPE_NOT_A_PERIOD
    return SHAPE_MONTH if py else SHAPE_MONTH_NO_YEAR


def canonical_period(period):
    """THE ONE spelling of a month-period the platform STORES: the month-NAME form ('August 2026' —
    the first entry `period_keys` lists). A string that is not a month-period (or is blank) comes
    back stripped, unchanged: this never invents a period. Every ledger landing canonicalises through
    this (commission_ledger.canonical_period dereferences it), so 'Aug 2026' / 'aug 2026' / '2026-08'
    typed at an upload all land as 'August 2026' and every reader finds them (index §30.15).

    An INCOMPLETE month ('october') also comes back unchanged — there is no year to spell it with
    and one is never guessed. It is `is_canonical_period` that must not bless it, and the landing
    doors that must refuse it (`incomplete_period_reason`)."""
    raw = str(period or "").strip()
    if period_shape(raw) == SHAPE_MONTH:
        pm, py = parse_period(raw)
        return f"{_MONTHS[pm]} {py}"
    return raw


def is_canonical_period(period):
    """True when `period` is spelled exactly the way canonical_period would store it (or is not a
    month-period at all). A stored spelling that is NOT canonical is an ORPHAN no period_keys()
    reader finds — the class of the 'aug 2026' copies (index §30.15).

    A month with NO year is an orphan too, and the loudest kind: it is matched by no reader AND
    there is no spelling of it that would be (index §CORE-66). It used to pass this test through the
    "not a month period at all" branch; it no longer does."""
    raw = str(period or "").strip()
    if period_shape(raw) == SHAPE_MONTH_NO_YEAR:
        return False
    return canonical_period(raw) == raw


def incomplete_period_reason(period):
    """The sentence a LANDING door refuses with when the period names a month but no year, else ''.
    The year is asked for, never guessed — see `period_shape`. Every writer that stamps a `period`
    onto the rows it inserts dereferences this before it writes anything (index §CORE-66)."""
    raw = str(period or "").strip()
    if period_shape(raw) != SHAPE_MONTH_NO_YEAR:
        return ""
    pm, _ = parse_period(raw)
    return (f"The period {raw!r} names a month but no year, so nothing would ever find these rows "
            f"again — every report looks the month up by year. Add the year "
            f"(e.g. '{_MONTHS[pm]} 2026'). Nothing was imported.")


def unreadable_period_reason(period):
    """The sentence a READ door refuses with when `period` is not a month period at all, else ''.

    The READ half of §CORE-66 (access probe run 361, 2026-12-26, module `account`). A landing
    refuses a month with no year because nothing would ever find the rows again;
    a READ has the mirror problem — there is nothing for it to look up — and until this existed it
    asked the store anyway, because `period_keys` keeps the caller's literal verbatim (its own
    contract: a query may never lose a row). Measured on production, that produced TWO wrong
    answers from one missing question: `'abc'` came back as a $0 P&L marked `computed: false`, and
    `"' or 1=1--"` came back as a masked 500, because PostgREST's `in.(…)` grammar cannot carry
    every spelling unquoted. A zero is the one that hides, zero being a plausible figure.

    A BLANK period is not an unreadable one — several reads use it for "every period" — so it comes
    back with no reason, exactly as `incomplete_period_reason` leaves it alone. The three answers
    are `period_shape`'s, dereferenced, never re-derived."""
    raw = str(period or "").strip()
    if not raw or period_shape(raw) != SHAPE_NOT_A_PERIOD:
        return ""
    return (f"The period {raw!r} does not name a month, so there is nothing to look up "
            f"(use YYYY-MM, e.g. '2026-11', or a month name with its year, e.g. 'November 2026').")


def period_keys(period):
    """Every period-string spelling a `.in_("period", …)` filter must match for `period`:
    the month-name form ('June 2026' — the CANONICAL spelling, listed FIRST), the zero-padded
    numeric form ('2026-06'), PLUS the literal input string when it is neither.

    This ONLY EVER ADDS the missing spelling — the caller's literal input is always kept, so a
    query that already matched a set of rows never loses one; it can only pick up the same month
    written under the other spelling (the whole point of the fix). The ORDER is deterministic since
    2026-09-22 (canonical first) so `period_keys(p)[0]` is the spelling a landing stores; as the
    value of an IN clause the order is irrelevant. Superset of the previous per-file constructions:
      • coa.build_inputs  {period} | {month-name}          → adds numeric
      • recon._period_keys {period} | {month-name}          → adds numeric
      • residual._recent_labels {month-name, numeric}        → identical (per month)
    """
    raw = str(period or "").strip() if period is not None else period
    pm, py = parse_period(raw or "")
    if 1 <= pm <= 12 and py:
        keys = [f"{_MONTHS[pm]} {py}", f"{py}-{pm:02d}"]
        for lit in (period, raw):
            if lit not in keys:
                keys.append(lit)
        return keys
    return [period] if period == raw else [period, raw]


def recent_period_keys(latest_y, latest_m, n):
    """The last `n` months ending at (latest_y, latest_m), flattened to every spelling via
    `period_keys` — for a bounded multi-month `.in_("period", …)` sweep (residual_subs' fallback
    aggregation). Byte-identical set to the previous `_recent_labels` (month-name + 'YYYY-MM'
    per month); order is irrelevant to an IN clause."""
    out, y, m = [], latest_y, latest_m
    for _ in range(max(1, n)):
        out.extend(period_keys(f"{y}-{m:02d}"))
        m -= 1
        if m == 0:
            m, y = 12, y - 1
    return out


def month_range(period_from, period_to=None, max_months=None):
    """THE ONE month enumeration: every month from `period_from` to `period_to` INCLUSIVE, oldest first,
    each in the canonical stored spelling ('July 2026'). Either spelling is accepted on the way in (the
    `parse_period` rules); a missing `period_to` is the single month `period_from`.

    Raises ValueError — never guesses — on an unparseable bound, a reversed range, or more than
    `max_months` months (None = no cap). Callers that loop a per-month computation over a range
    (the Rep Incentive month range, the discrepancy appeals period filter) enumerate through this, so
    no two ranges can disagree about which months a window holds. PURE."""
    pf = str(period_from or "").strip()
    pt = str(period_to or "").strip() or pf
    m0, y0 = parse_period(pf)
    m1, y1 = parse_period(pt)
    if not (1 <= m0 <= 12 and y0):
        raise ValueError(f"not a month period: {period_from!r} (use YYYY-MM)")
    if not (1 <= m1 <= 12 and y1):
        raise ValueError(f"not a month period: {period_to!r} (use YYYY-MM)")
    n = (y1 - y0) * 12 + (m1 - m0) + 1
    if n < 1:
        raise ValueError("the from-month is after the to-month")
    if max_months is not None and n > max_months:
        raise ValueError(f"month range too long: {n} months (max {max_months})")
    out = []
    for i in range(n):
        yy, mm = y0 + (m0 - 1 + i) // 12, (m0 - 1 + i) % 12 + 1
        out.append(f"{_MONTHS[mm]} {yy}")
    return out
