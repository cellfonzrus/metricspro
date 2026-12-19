"""ONE home for "given an activation, on what date does the carrier pay each rung, and how much".

Index §PAYABLES-04. Lock: `backend/harness_projected_receipts.py`.

OWNER ASK 2026-12-19, verbatim: *"i need to know the date of expected commision when we will get paid
based on the activation date and also with a date range report what amount im getting paid on a
certain days for teh date range selected"*.

WHAT WAS MISSING, AND IT WAS NOT THE CALENDAR. §PAYABLES-02 and §PAYABLES-03 already build the
day-by-day grid and already date money correctly — but both of their inputs READ A FEED, so the
calendar can only ever show money that has already posted. Asked for next March it is empty, and an
empty March reads as "nothing is coming". The gap is a FORWARD leg: a trailing ladder that has been
earned and not yet paid exists in no feed, because the carrier has not written it down yet.

TWO FACTS DECIDE A PROJECTED RECEIPT, AND NEITHER IS THIS MODULE'S TO INVENT:

  · WHICH MONTH pays rung n of a line activated on date D. That convention already had a home —
    `commcalc.commission_legs` — asked from the other direction (`leg_month_from_dates`). This module
    dereferences its inverse, `period_of_leg`. Deriving `activation month + (n-1)` here would have
    been a second copy of a measured convention, free to disagree with the first the moment either
    moved. The lock proves they are mutual inverses.
  · WHAT THE RUNG IS WORTH — the rate, the first and last rung, and the day-of-month convention. All
    four are the TENANT'S OWN CONTRACT and arrive as a declaration (`commcalc.carrier_expected_comp`,
    §COMMCALC-130, whose `duration_months` this is the first reader of). There is NO house default
    behind any of them: a trailing residual rate is not a policy a platform may hold an opinion
    about, and a tenant that has declared nothing gets a sentence saying so, never a figure. That is
    the 2026-10-30 multi-tenant directive applied to money rather than to vocabulary.

THE DAY WITHIN THE MONTH IS A CONVENTION AND THE SURFACE MUST SAY SO. Measured live over 23,925
rung-bearing payment rows: every rung settles about 1.4 days after it posts, and posting is spread
across ALL 31 days of its month, median day 13 to 14 — there is no payout day to find. So any single
date this module prints is a placement, not a statement, and `SPREAD_NOTE` travels with the answer.
Three placements are offered because three are defensible, and which one applies is DECLARED:
anniversary (the subscriber's own billing day, the default nowhere and the declaration everywhere),
month end, or a fixed day the carrier names.

A RUNG THAT HAS ALREADY FALLEN DUE IS NOT PROJECTED. The declared receipt feed MEASURES money that
has landed; projecting the same rung on top of it would put one dollar on the calendar twice. Rungs
at or before `as_of` are therefore held back — counted and reported, never silently dropped, because
"this rung was due in August and no payment matching it ever arrived" is itself a finding.

NOTHING IS NETTED, ROUNDED AWAY OR MERGED. Money that cannot be dated, money that cannot be priced
and money falling outside the window asked for are each counted on their own line. A projection that
quietly discarded the lines it could not handle would print a total that looks whole.

THE NAME IS DELIBERATE, BECAUSE A NEARBY ONE IS TAKEN. `commcalc/expected_commission.py` (mig 258)
already owns the words "expected commission" for a DIFFERENT fact in the OPPOSITE direction of money:
what this company owes its REP for a sale's installment months, and whether a month may be promoted
from expected to earned on the rep's ledger. It carries a `from_month`/`to_month` window of its own
and that window is the REP'S, not the carrier's. This module projects money coming IN from the
carrier, keyed on an activation cohort rather than on a sale's trans_id, and it sits beside
`expected_receipts` (what the feed MEASURED) as its forward twin: measured receipts, projected
receipts. Neither consumes the other and the index records the pair so the next reader does not have
to re-derive the difference (§PAYABLES-04.1).

PURE: no I/O, no DB handle, no clock of its own (`as_of` is an argument — a module that read the
system clock would answer differently on two days from the same inputs and no test could pin it), and
no carrier, tenant or product name (RULE TWO).
"""
import calendar
import datetime

from app.modules.commcalc import commission_legs as _legs
from app.modules.commcalc import data_lineage_registry as _lineage

#: HOW THE DAY-OF-MONTH IS CHOSEN. One home for the three placements; a caller never spells one.
DAY_ANNIVERSARY = "anniversary"   # the activation's own day-of-month, clamped to the month's length
DAY_MONTH_END = "month_end"       # the last day of the month the rung falls in
DAY_FIXED = "fixed_day"           # a day the carrier names, clamped the same way
DAY_CONVENTIONS = (DAY_ANNIVERSARY, DAY_MONTH_END, DAY_FIXED)

#: HOW A RUNG IS PRICED. `pct_mrc` multiplies the line's list MRC; `flat` ignores it. These are
#: `carrier_expected_comp`'s own spellings, dereferenced rather than re-invented.
RATE_PCT_MRC = "pct_mrc"
RATE_FLAT = "flat"
RATE_TYPES = (RATE_PCT_MRC, RATE_FLAT)

#: The fields a ladder MUST carry. Absence is never a declaration (§STOREOPS-22): a ladder missing
#: any one of these is not a partial ladder to be filled in with assumptions, it is no ladder.
LADDER_FIELDS = ("first_rung", "last_rung", "rate_type", "value", "day_convention")

NOT_DECLARED_NOTE = (
    "No trailing-commission schedule is declared for this company, so no future commission can be "
    "projected. The rate, the first and last month paid, and which day of the month the carrier pays "
    "on are this company's own contract — the platform will not assume them. Declare them on "
    "Carrier Expected Comp and this report fills in.")

SPREAD_NOTE = (
    "The day shown for a projected payment is a convention, not a date the carrier has stated. "
    "Measured from this company's own feed, a month's commission arrives spread across the whole "
    "month rather than on one payout day, so read a projected day as 'in this month, around here'.")

CEILING_NOTE = (
    "A projected figure is what the declared contract ENTITLES this company to, not what experience "
    "says arrives. On the one company with enough history to measure, trailing commission has been "
    "landing at roughly 71% to 75% of the declared entitlement, mostly because many activated lines "
    "carry no trailing schedule at all. Read a projected total as a ceiling and compare it with the "
    "measured side before committing to it.")

ALREADY_DUE_NOTE = (
    "Months that have already fallen due are not projected here — what actually arrived is on the "
    "measured side of the calendar. They are counted separately so a month that fell due and was "
    "never paid is visible rather than absent.")


def _date(v):
    """A `datetime.date` from a date-ish value, or None. The loose parse is the one in
    `commission_legs` (both ISO and US spellings occur in these feeds); this only narrows it to a
    date object so day arithmetic can happen."""
    s = _legs._parse_loose_date(v)
    if not s:
        return None
    try:
        return datetime.date.fromisoformat(s)
    except ValueError:
        return None


def _f(v):
    if v is None or isinstance(v, bool):
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _clamped(year, month, day):
    """`day` inside (year, month), or that month's last day when it has no such day. CLAMPING, never
    rolling: 31 January's second rung belongs in February, and rolling it into March would move the
    money a whole rung up a ladder whose rungs are months."""
    last = calendar.monthrange(year, month)[1]
    return datetime.date(year, month, min(int(day), last))


def rung_date(activation_date, leg_month, *, convention, fixed_day=None):
    """ISO date on which rung `leg_month` of a line activated on `activation_date` is expected, or
    None when any input cannot answer. PURE.

    The MONTH is `commission_legs.period_of_leg` and is not computed here. The DAY is the declared
    convention. An unknown convention, a `DAY_FIXED` with no day, an unusable date and a rung below 1
    all return None rather than a guess — a projected receipt on a date nobody can justify is worse
    than no projected receipt.
    """
    act = _date(activation_date)
    if act is None:
        return None
    period = _legs.period_of_leg(activation_date, leg_month)
    if not period:
        return None
    year, month = int(period[:4]), int(period[5:7])
    if convention == DAY_ANNIVERSARY:
        return _clamped(year, month, act.day).isoformat()
    if convention == DAY_MONTH_END:
        return _clamped(year, month, 31).isoformat()
    if convention == DAY_FIXED:
        day = _f(fixed_day)
        if day is None or day < 1:
            return None
        return _clamped(year, month, day).isoformat()
    return None


def list_mrc(raw, *, basis, gross_up=None):
    """ONE home for "turn the figure this feed's MRC column holds into the price the declared rate is
    written against", or None when it cannot be turned.

    A rate is declared against the LIST price a subscriber is billed, because that is the number the
    contract is written in and the number the owner says out loud. A feed may state something lower —
    `data_lineage_registry.MRC_BASIS_NET` — because the carrier has already taken its own cut out.
    Applying a list rate to a net figure is wrong by exactly that cut, in silence, which is why this
    conversion is a named function with tests rather than a division somewhere in a read.

    `gross_up` is the DECLARED share of list the net figure represents (0.915 for a carrier keeping
    8.5%), and it is the tenant's own contract, so there is no default: a net basis with nothing
    declared returns None and the surface says the rate cannot be applied. A list basis ignores
    `gross_up` entirely — a conversion nobody needs must not be applied by accident.
    """
    val = _f(raw)
    if val is None:
        return None
    if basis == _lineage.MRC_BASIS_LIST:
        return round(val, 2)
    if basis == _lineage.MRC_BASIS_NET:
        g = _f(gross_up)
        if g is None or not (0 < g <= 1):
            return None
        return round(val / g, 2)
    return None


def rung_amount(mrc, *, rate_type, value):
    """What one rung of one line is worth under the declared rate, or None when it cannot be priced.

    A `pct_mrc` rate over a line whose plan price we do not hold returns None and NOT 0.00: zero
    would read as "this line earns nothing", which is a different and false claim about the carrier's
    obligation. A `flat` rate needs no MRC at all.
    """
    val = _f(value)
    if val is None:
        return None
    if rate_type == RATE_FLAT:
        return round(val, 2)
    if rate_type == RATE_PCT_MRC:
        base = _f(mrc)
        if not base:                       # None or 0.00 — neither prices a percentage
            return None
        return round(base * val, 2)
    return None


def ladder_is_declared(ladder):
    """True only when every field a projection needs is present. One test, so the endpoint, the
    report and the lock cannot each hold their own opinion of 'declared enough'."""
    if not isinstance(ladder, dict):
        return False
    for f in LADDER_FIELDS:
        if ladder.get(f) is None:
            return False
    if ladder.get("day_convention") not in DAY_CONVENTIONS:
        return False
    if ladder.get("rate_type") not in RATE_TYPES:
        return False
    try:
        first, last = int(ladder["first_rung"]), int(ladder["last_rung"])
    except (TypeError, ValueError):
        return False
    return 1 <= first <= last


def ladder_from_declaration(resolved, *, first_rung, day_convention, fixed_day=None):
    """A ladder dict from a `carrier_expected_comp` resolution, or None when it declares too little.

    `duration_months` is the LAST rung — §COMMCALC-130 recorded that column as declared and read by
    nobody, and this is its first reader. `first_rung` is the caller's because one component's ladder
    starts at rung 1 (a first-month commission) and another's at rung 2 (a trailing residual that
    begins only once the first month is paid some other way), and the component knows which it is.
    """
    if resolved is None:
        return None
    value = _f(getattr(resolved, "value", None))
    duration = getattr(resolved, "duration_months", None)
    try:
        last = int(duration)
    except (TypeError, ValueError):
        return None
    lad = {"first_rung": first_rung, "last_rung": last,
           "rate_type": getattr(resolved, "rate_type", None), "value": value,
           "day_convention": day_convention, "fixed_day": fixed_day}
    return lad if ladder_is_declared(lad) else None


def project(activations, *, ladder, start, end, as_of=None):
    """PURE: the dated rungs an activation set still has coming, inside [start, end] inclusive.

    Returns {declared, rows, total, already_due_rows, already_due_amount, out_of_span_rows,
    out_of_span_amount, undated_rows, unpriced_rows, first_rung, last_rung, note, spread_note}.

    `activations` are {date, mrc, count} — the caller's read, injected, so this module acquires no
    source of its own. `rows` carry date / rung / amount / activation_date / count and are sorted by
    date then rung, so a day's figure is the sum of the rows a reader can see under it.

    `total` is None when nothing is declared — the one case where there is no answer — and otherwise
    the sum of `rows`, never a second arithmetic over the same inputs (§CORE-17.3h).
    """
    base = {"declared": False, "rows": [], "total": None,
            "already_due_rows": 0, "already_due_amount": 0.0,
            "out_of_span_rows": 0, "out_of_span_amount": 0.0,
            "undated_rows": 0, "unpriced_rows": 0,
            "first_rung": None, "last_rung": None,
            "note": NOT_DECLARED_NOTE, "spread_note": SPREAD_NOTE}
    if not ladder_is_declared(ladder):
        return base

    first, last = int(ladder["first_rung"]), int(ladder["last_rung"])
    convention, fixed_day = ladder["day_convention"], ladder.get("fixed_day")
    rate_type, value = ladder["rate_type"], ladder["value"]
    s, e, cut = _date(start), _date(end), _date(as_of)

    rows = []
    already_n, already_amt = 0, 0.0
    outside_n, outside_amt = 0, 0.0
    undated_n, unpriced_n = 0, 0

    for a in activations or []:
        if not a:
            continue
        act = a.get("date")
        count = int(a.get("count") or 1)
        if _date(act) is None:
            undated_n += count
            continue
        per_rung = rung_amount(a.get("mrc"), rate_type=rate_type, value=value)
        if per_rung is None:
            unpriced_n += count
            continue
        amount = round(per_rung * count, 2)
        for n in range(first, last + 1):
            iso = rung_date(act, n, convention=convention, fixed_day=fixed_day)
            if iso is None:
                undated_n += count
                continue
            d = datetime.date.fromisoformat(iso)
            if cut is not None and d <= cut:
                already_n += count
                already_amt += amount
                continue
            if (s is not None and d < s) or (e is not None and d > e):
                outside_n += count
                outside_amt += amount
                continue
            rows.append({"date": iso, "rung": n, "amount": amount,
                         "activation_date": _legs._parse_loose_date(act), "count": count})

    rows.sort(key=lambda r: (r["date"], r["rung"]))
    return {"declared": True, "rows": rows,
            "total": round(sum(r["amount"] for r in rows), 2),
            "already_due_rows": already_n, "already_due_amount": round(already_amt, 2),
            "out_of_span_rows": outside_n, "out_of_span_amount": round(outside_amt, 2),
            "undated_rows": undated_n, "unpriced_rows": unpriced_n,
            "first_rung": first, "last_rung": last,
            "note": None, "spread_note": SPREAD_NOTE}


def by_day(projection):
    """{iso date: {amount, count, rungs}} folded from a projection's own rows — the shape the calendar
    takes. Folded from `rows` and never recomputed from the activations, so the grid and the total
    cannot disagree."""
    out = {}
    for r in (projection or {}).get("rows") or []:
        e = out.setdefault(r["date"], {"amount": 0.0, "count": 0, "rungs": set()})
        e["amount"] = round(e["amount"] + r["amount"], 2)
        e["count"] += int(r.get("count") or 1)
        e["rungs"].add(r["rung"])
    return {k: {"amount": v["amount"], "count": v["count"], "rungs": sorted(v["rungs"])}
            for k, v in out.items()}
