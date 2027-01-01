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

AND THE OWNER HAS SINCE RULED THAT NO DAY IS DECLARED AT ALL (2026-12-19). The carrier pays a fixed
number of days after an EVENT, not on a day of the month: rung 1 within three to ten days of the
activation, and every later rung once the subscriber has paid that month's bill. That is why the
measured spread looked like noise — it is one date per subscriber, anchored on that subscriber's own
billing day, seen in aggregate. So the day convention stays (the billing day IS the anniversary) and a
declared LAG in days carries each rung forward to when the money clears. The lag may push a rung into
the following month and is deliberately not clamped back: a line activated on the 28th is billed on
the 28th and paid in the next month, and pretending otherwise is the inaccuracy this report exists to
remove. It also explains the collection gap better than anything else does — a rung waits on a
stranger paying a bill, and the ones who stop paying produce no rung at all.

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

from app.modules.commcalc import carrier_expected_comp as cec
from app.modules.commcalc import commission_legs as _legs
from app.modules.commcalc import data_lineage_registry as _lineage

#: THE PROMISE VOCABULARY IS NOT SPELLED HERE. Which money the carrier owes and which it may withdraw
#: is a property of the DECLARATION, so these are dereferenced from its one home rather than copied —
#: a second spelling here is exactly the future divergence the index rules forbid.
KIND_CONTRACTUAL = cec.KIND_CONTRACTUAL
KIND_SPF = cec.KIND_SPF
KIND_UNSTATED = cec.KIND_UNSTATED

#: HOW THE DAY-OF-MONTH IS CHOSEN. One home for the three placements; a caller never spells one.
DAY_ANNIVERSARY = "anniversary"   # the activation's own day-of-month, clamped to the month's length
DAY_MONTH_END = "month_end"       # the last day of the month the rung falls in
DAY_FIXED = "fixed_day"           # a day the carrier names, clamped the same way
DAY_CONVENTIONS = (DAY_ANNIVERSARY, DAY_MONTH_END, DAY_FIXED)

#: HOW LONG AFTER THAT DAY THE MONEY ACTUALLY MOVES. OWNER RULING 2026-12-19, verbatim: *"we are
#: not decalring a fixed day as the first commission comes within 10-3 days of the date a line is
#: activated and the second month is paid when after the customer pays the second bill and there
#: on."* So the carrier pays on no calendar day at all; it pays a fixed number of days after an EVENT,
#: and the event is different for the first rung than for the ones after it:
#:
#:   · rung 1 is paid a few days after the ACTIVATION itself — the line is sold, the carrier checks
#:     it, the money follows. Nothing waits on a subscriber.
#:   · every later rung is paid after THAT MONTH'S BILL IS PAID. The bill falls on the subscriber's
#:     own billing day, which is the activation's day-of-month, so `DAY_ANNIVERSARY` already lands on
#:     the right day — the lag carries it forward to when the payment has cleared and settled.
#:
#: Two lags, because one event is the sale and the other is a stranger paying a bill, and they do not
#: take the same number of days. Both are DECLARED; neither has a house default, because a lag is a
#: term of this company's own contract. A ladder that declares no lag is dated on the bare convention
#: and says so (`LAG_NOT_DECLARED_NOTE`) rather than quietly reading as "paid on the billing day".
FIRST_RUNG_LAG = "first_rung_lag_days"
LATER_RUNG_LAG = "later_rung_lag_days"
LAG_FIELDS = (FIRST_RUNG_LAG, LATER_RUNG_LAG)

#: HOW A RUNG IS PRICED. `pct_mrc` multiplies the line's list MRC; `flat` ignores it. These are
#: `carrier_expected_comp`'s own spellings, dereferenced rather than re-invented.
RATE_PCT_MRC = "pct_mrc"
RATE_FLAT = "flat"
RATE_TYPES = (RATE_PCT_MRC, RATE_FLAT)

#: The fields a ladder MUST carry. Absence is never a declaration (§STOREOPS-22): a ladder missing
#: any one of these is not a partial ladder to be filled in with assumptions, it is no ladder.
LADDER_FIELDS = ("first_rung", "last_rung", "rate_type", "value", "day_convention")

#: The fields a ladder must carry when it STEPS — one rate per rung instead of one rate (§COMMCALC-141).
#: `rungs` is {rung number: {value, rate_type, commission_kind, …}}, read from the declaration home
#: and never built here. A stepped ladder needs no top-level rate at all, which is the point: there
#: is no single rate to put there, and inventing one is how 0% rungs came to read as 75% ones.
STEPPED_LADDER_FIELDS = ("first_rung", "last_rung", "rungs", "day_convention")

#: Every rung of a stepped ladder must price itself.
RUNG_FIELDS = ("value", "rate_type")

WITHDRAWABLE_NOTE = (
    "Part of this forecast is INCENTIVE FUNDING, not commission the agreement obliges the carrier to "
    "pay. The carrier may withdraw it on the notice its manual states, so it is shown apart from the "
    "money that is owed. Read the owed figure as the floor and the total as the ceiling.")

UNSTATED_KIND_NOTE = (
    "Part of this forecast rests on rates that do not say whether the carrier is obliged to pay them "
    "or may stop paying them at will. Those amounts are shown apart from both, because counting them "
    "as owed would claim something nobody has stated. State each rate's kind on Carrier Expected "
    "Comp and they move into the right column.")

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

BILL_PAID_NOTE = (
    "A trailing month is not paid on a schedule — it is paid after the subscriber pays that month's "
    "bill. So a projected date is 'the billing day, plus the declared days it takes that payment to "
    "clear', and a line whose subscriber stops paying simply stops producing rungs. That is the "
    "larger part of the gap between a projected total and what arrives.")

LAG_NOT_DECLARED_NOTE = (
    "No payment lag is declared, so each rung is dated on the billing day itself. The carrier pays a "
    "few days after the event, not on it, so these dates run early — declare the lag on Carrier "
    "Expected Comp to place them where the money actually lands.")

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


def lag_for_rung(ladder, leg_month):
    """The declared lag in days that applies to rung `leg_month`, or None when none is declared.

    ONE home for "which of the two lags is this rung's", because the answer is not the same for every
    rung and a caller that chose for itself would be the second opinion. Rung 1 waits on the
    ACTIVATION; every later rung waits on a SUBSCRIBER PAYING A BILL. A ladder that starts at rung 2
    has no rung 1, so `FIRST_RUNG_LAG` is simply unused there rather than wrong.
    """
    if not isinstance(ladder, dict):
        return None
    try:
        n = int(leg_month)
    except (TypeError, ValueError):
        return None
    return _f(ladder.get(FIRST_RUNG_LAG if n <= 1 else LATER_RUNG_LAG))


def rung_date(activation_date, leg_month, *, convention, fixed_day=None, lag_days=None):
    """ISO date on which rung `leg_month` of a line activated on `activation_date` is expected, or
    None when any input cannot answer. PURE.

    The MONTH is `commission_legs.period_of_leg` and is not computed here. The DAY is the declared
    convention. An unknown convention, a `DAY_FIXED` with no day, an unusable date and a rung below 1
    all return None rather than a guess — a projected receipt on a date nobody can justify is worse
    than no projected receipt.

    `lag_days` is then ADDED as plain day arithmetic, and it is allowed to cross into the next month.
    That is the point rather than a flaw: a line activated on the 28th has its rungs billed on the
    28th, and a payment that takes a week to clear lands in the following month. The rung still
    BELONGS to its own period — `period_of_leg` decides that and the lag never moves it — but the cash
    arrives when it arrives. Clamping the lag back inside the period month would put money on a day it
    has never been paid on, which is the whole defect this report exists to stop.

    A lag of None means none is declared, and the bare convention date is returned (see
    `LAG_NOT_DECLARED_NOTE`). A negative lag is refused rather than used to date a rung BEFORE the
    event it waits on.
    """
    act = _date(activation_date)
    if act is None:
        return None
    period = _legs.period_of_leg(activation_date, leg_month)
    if not period:
        return None
    year, month = int(period[:4]), int(period[5:7])
    if convention == DAY_ANNIVERSARY:
        base = _clamped(year, month, act.day)
    elif convention == DAY_MONTH_END:
        base = _clamped(year, month, 31)
    elif convention == DAY_FIXED:
        day = _f(fixed_day)
        if day is None or day < 1:
            return None
        base = _clamped(year, month, day)
    else:
        return None
    lag = _f(lag_days)
    if lag is None:
        return base.isoformat()
    if lag < 0:
        return None
    return (base + datetime.timedelta(days=int(lag))).isoformat()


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


def ladder_steps(ladder):
    """True when this ladder declares a rate PER RUNG. One test, so the pricing loop, the totals and
    any screen cannot each decide for themselves whether a ladder steps."""
    return bool(isinstance(ladder, dict) and ladder.get("rungs"))


def rung_rate(ladder, n):
    """The {value, rate_type, commission_kind, …} that prices rung `n`, or None.

    ONE home for "what is this rung worth", because a stepped ladder and a flat one answer it
    differently and a caller that chose for itself would be the second opinion. A flat ladder answers
    the same rate for every rung — which is what every ladder did before §COMMCALC-141, so nothing
    that reads a flat ladder moves.
    """
    if not isinstance(ladder, dict):
        return None
    if ladder_steps(ladder):
        return (ladder.get("rungs") or {}).get(n)
    if ladder.get("value") is None or ladder.get("rate_type") is None:
        return None
    return {"value": ladder.get("value"), "rate_type": ladder.get("rate_type"),
            "commission_kind": ladder.get("commission_kind") or KIND_UNSTATED}


def _rung_is_declared(spec):
    if not isinstance(spec, dict):
        return False
    if any(spec.get(f) is None for f in RUNG_FIELDS):
        return False
    return spec.get("rate_type") in RATE_TYPES


def ladder_is_declared(ladder):
    """True only when every field a projection needs is present. One test, so the endpoint, the
    report and the lock cannot each hold their own opinion of 'declared enough'.

    A STEPPED ladder is judged on its rungs instead of on a single rate: it carries no one rate, and
    requiring one would force a caller to pick a rung's rate to stand for the whole ladder — the
    flattening this section exists to stop.
    """
    if not isinstance(ladder, dict):
        return False
    fields = STEPPED_LADDER_FIELDS if ladder_steps(ladder) else LADDER_FIELDS
    for f in fields:
        if ladder.get(f) is None:
            return False
    if ladder_steps(ladder):
        rungs = ladder["rungs"]
        if not isinstance(rungs, dict) or not all(
                _rung_is_declared(v) for v in rungs.values()):
            return False
        if ladder.get("day_convention") not in DAY_CONVENTIONS:
            return False
        try:
            first, last = int(ladder["first_rung"]), int(ladder["last_rung"])
        except (TypeError, ValueError):
            return False
        return 1 <= first <= last
    if ladder.get("day_convention") not in DAY_CONVENTIONS:
        return False
    if ladder.get("rate_type") not in RATE_TYPES:
        return False
    try:
        first, last = int(ladder["first_rung"]), int(ladder["last_rung"])
    except (TypeError, ValueError):
        return False
    return 1 <= first <= last


def ladder_from_rungs(rows, *, carrier_id, components, first_rung, last_rung, as_of,
                      day_convention, fixed_day=None, product=None, plan_category=None,
                      first_rung_lag_days=None, later_rung_lag_days=None, bracket=None):
    """A STEPPED ladder, resolved rung by rung out of the declaration home, or None when no rung of it
    is declared.

    `components` is ORDERED and is the caller's, because one rate card spells a ladder across several
    of the carrier's own component words — this manual's months 2 and 3 arrive as a New Activation
    Commission and months 4 to 6 as a New Activation SPF, and only the tenant's own statement says
    which words those are. The first component that can price a rung answers it; a rung no component
    prices is simply absent from the ladder, never a zero, because "the contract pays nothing here"
    and "nobody declared it" are different facts and only the first is a figure.

    NOTHING IS DERIVED HERE. Every value, rate type and promise is read from
    `commcalc.carrier_expected_comp` through its own resolver; this function chooses no rate and
    invents no kind.

    `bracket` is handed straight to that resolver, which has ranked rows by bracket since
    §COMMCALC-144 — so a carrier that conditions the ladder on a retention bracket is answered by the
    SAME precedence that answers every other dimension of the key, and this function still chooses
    nothing. A caller that asks no bracket is answered by the rows that name none, which is how every
    declaration made before the bracket existed keeps its meaning and how a caller that has not
    resolved a location's bracket gets an absence instead of someone else's rate.
    """
    rungs = {}
    for n in range(int(first_rung), int(last_rung) + 1):
        for comp in components or ():
            res = cec.resolve(rows, component=comp, product=product, plan_category=plan_category,
                              as_of=as_of, carrier_id=carrier_id, rung=n, bracket=bracket)
            if res is None:
                continue
            rungs[n] = {"value": _f(res.value), "rate_type": res.rate_type,
                        "commission_kind": res.commission_kind,
                        "spf_notice_days": res.spf_notice_days,
                        "spf_ends_on": res.spf_ends_on,
                        "component_key": res.component_key}
            break
    if not rungs:
        return None
    lad = {"first_rung": min(rungs), "last_rung": max(rungs), "rungs": rungs,
           "day_convention": day_convention, "fixed_day": fixed_day,
           FIRST_RUNG_LAG: _f(first_rung_lag_days), LATER_RUNG_LAG: _f(later_rung_lag_days)}
    return lad if ladder_is_declared(lad) else None


def ladder_from_declaration(resolved, *, first_rung, day_convention, fixed_day=None,
                            first_rung_lag_days=None, later_rung_lag_days=None):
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
           "day_convention": day_convention, "fixed_day": fixed_day,
           FIRST_RUNG_LAG: _f(first_rung_lag_days), LATER_RUNG_LAG: _f(later_rung_lag_days)}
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
            "first_rung_lag_days": None, "later_rung_lag_days": None,
            "contractual_total": None, "withdrawable_total": None, "unstated_total": None,
            "note": NOT_DECLARED_NOTE, "spread_note": SPREAD_NOTE,
            "bill_paid_note": BILL_PAID_NOTE, "lag_note": None,
            "withdrawable_note": None, "unstated_kind_note": None}
    if not ladder_is_declared(ladder):
        return base

    first, last = int(ladder["first_rung"]), int(ladder["last_rung"])
    convention, fixed_day = ladder["day_convention"], ladder.get("fixed_day")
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
        # EVERY RUNG IS PRICED BY ITS OWN DECLARED RATE. On a flat ladder `rung_rate` answers the same
        # rate for each one, so this loop reproduces the previous arithmetic exactly; on a stepped one
        # it is the whole point. A ladder none of whose rungs can be priced is the SAME unpriced
        # activation it was before — the figure is still refused rather than guessed at zero.
        priced = {}
        for n in range(first, last + 1):
            spec = rung_rate(ladder, n)
            if spec is None:
                continue
            amt = rung_amount(a.get("mrc"), rate_type=spec.get("rate_type"),
                              value=spec.get("value"))
            if amt is not None:
                priced[n] = (round(amt * count, 2),
                             spec.get("commission_kind") or KIND_UNSTATED)
        if not priced:
            unpriced_n += count
            continue
        for n in range(first, last + 1):
            if n not in priced:
                continue
            amount, kind = priced[n]
            iso = rung_date(act, n, convention=convention, fixed_day=fixed_day,
                            lag_days=lag_for_rung(ladder, n))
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
                         "commission_kind": kind,
                         "activation_date": _legs._parse_loose_date(act), "count": count})

    rows.sort(key=lambda r: (r["date"], r["rung"]))
    # THE SPLIT IS A FOLD OF THE ROWS, never a second pass over the activations (§CORE-17.3h): the
    # three parts are taken from the same rows the reader can see, so they cannot disagree with the
    # total they add up to.
    _by_kind = {KIND_CONTRACTUAL: 0.0, KIND_SPF: 0.0, KIND_UNSTATED: 0.0}
    for _r in rows:
        _by_kind[_r.get("commission_kind") or KIND_UNSTATED] = round(
            _by_kind.get(_r.get("commission_kind") or KIND_UNSTATED, 0.0) + _r["amount"], 2)
    return {"declared": True, "rows": rows,
            "total": round(sum(r["amount"] for r in rows), 2),
            "contractual_total": _by_kind[KIND_CONTRACTUAL],
            "withdrawable_total": _by_kind[KIND_SPF],
            "unstated_total": _by_kind[KIND_UNSTATED],
            "withdrawable_note": WITHDRAWABLE_NOTE if _by_kind[KIND_SPF] else None,
            "unstated_kind_note": UNSTATED_KIND_NOTE if _by_kind[KIND_UNSTATED] else None,
            "already_due_rows": already_n, "already_due_amount": round(already_amt, 2),
            "out_of_span_rows": outside_n, "out_of_span_amount": round(outside_amt, 2),
            "undated_rows": undated_n, "unpriced_rows": unpriced_n,
            "first_rung": first, "last_rung": last,
            "first_rung_lag_days": _f(ladder.get(FIRST_RUNG_LAG)),
            "later_rung_lag_days": _f(ladder.get(LATER_RUNG_LAG)),
            "note": None, "spread_note": SPREAD_NOTE,
            "bill_paid_note": BILL_PAID_NOTE,
            # The lag that MATTERS is the one for the rungs this ladder actually has: a ladder
            # starting at rung 2 is fully dated without a first-rung lag, and nagging about a lag it
            # never uses would train the reader to ignore the notice.
            "lag_note": None if all(
                lag_for_rung(ladder, n) is not None for n in range(first, last + 1)
            ) else LAG_NOT_DECLARED_NOTE}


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
