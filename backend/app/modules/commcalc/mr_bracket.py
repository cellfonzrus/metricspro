"""THE ONE HOME for "which replenishment bracket is this location in" — the MR bracket.

PURE. Rows in, answers out. No DB handle, no clock, no network. Every number the carrier's manual
states arrives as an ARGUMENT: the look-back, the window length, the minimum activation count, the
number of replenishments, the application offset and every threshold in the grid. There
is not one of them in this file's body, and the proof harness fails the build if one appears.

OWNER ASK 2027-01-01: *"We need to now build this into the platform in a generic way so all the
tenants can use some form of it, keep the months for payout predefined it changeable from the
dashboard ... use everything from thr manual to build a proper workflow nothing should be random"*.

THE CLASS THIS ANSWERS, named as a class and not as an instance (owner directive 2026-09-20). The
general fact is not "one carrier introduced a bracket". It is that A CARRIER CAN MAKE OUR RATE
DEPEND ON HOW LONG OUR CUSTOMERS KEEP PAYING, measured over a window it defines, and nothing in the
platform could express that. A second carrier doing the same thing with four months instead of
seven, or a two-month window, or a twenty-activation floor, is the SAME mechanism with different
rows — so the mechanism takes rows.

ONE RATE HOME, NOT TWO. This module decides WHICH card applies; it holds no rate and never prices
anything. The rate stays on `commcalc.carrier_expected_comp` (migs 1165/1174/1180), which gains
`bracket` in its key exactly as 1180 gave it `rung`. A bracket resolved here is passed to
`rung_expectation_detail` as an argument. The day this module starts carrying a percentage is the
day the platform has two rate homes, which is the defect the house rules forbid.

RULE TWO, AND THE 2026-10-30 DIRECTIVE. No carrier, tenant or product name appears here. The
thresholds, the ladder and the store-size bands are a tenant's own declarations, and they are
REQUIRED arguments with no house vocabulary behind them: a caller that has not asked the org cannot
answer. Nothing declared raises `NotDeclared` in words rather than returning a plausible-looking
zero, because zero is exactly what this question returns when it is asked wrong.

THE FALLBACK IS AN ORDER, NOT A CHOICE. The policies are tried in the sequence given. A location
must not be able to be measured on whichever window happens to pay it best; the manual's Chart 1
footnote 2 fixes the order, and `resolve` walks it.

POOLED, NEVER AVERAGED. The ratio is one numerator over one denominator across the whole window,
which is what the manual's numerator/denominator wording says. Averaging the months gives a
different bracket often enough to matter: one live location pools to 57.1% (the top band) and
averages to 56.3% (the band below).

MONEY POSTURE: this resolves. It writes nothing and moves nothing.
"""

import math
from collections import namedtuple
from datetime import date, timedelta

NEW_DEALER = "New Dealer"

#: Whether a bracket is set per door or per the carrier's sub-agent identifier.
#:
#: THE ONE HOME FOR THIS VOCABULARY, mirroring migration 1184's own CHECK constraint so the editor
#: cannot offer a value the database will refuse, and the database cannot hold one the resolver
#: cannot read. It is two values because the current manual leaves the question open, which is why
#: it is a row at all rather than an assumption.
MEASURED_AT = ("location", "subagent_id")

MetricReading = namedtuple(
    "MetricReading",
    "metric_key valid minimum_count numerator denominator rate months why",
)

Resolution = namedtuple(
    "Resolution",
    "metric_key bracket numerator denominator rate months why reading tried",
)
# `tried` defaults to empty so every existing caller keeps working unchanged. It carries, in order,
# the reason each EARLIER window was skipped — Screen 2 has to be able to say why a location fell to
# its second metric, and "it just did" is not an answer a person can act on.
Resolution.__new__.__defaults__ = ((),)

Distance = namedtuple("Distance", "next_bracket next_floor lines_short why")

# ---- Screen 1's two shapes. Both are derived; neither carries a number of its own.
PlannedWindow = namedtuple("PlannedWindow", "metric_key months replenishments_required minimum_required")
QuarterPlan = namedtuple("QuarterPlan", "year quarter starts ends applies_from applies_to decided windows")
ExampleStep = namedtuple("ExampleStep", "month activations excluded counted reached")
WorkedExample = namedtuple(
    "WorkedExample",
    "metric_key months steps minimum_count minimum_required meets_minimum numerator denominator "
    "rate bracket band_floor next_bracket next_floor why",
)

# ---- Screen 1's two shapes. Both are derived; neither carries a number of its own.
PlannedWindow = namedtuple("PlannedWindow", "metric_key months replenishments_required minimum_required")
QuarterPlan = namedtuple("QuarterPlan", "year quarter starts ends applies_from applies_to decided windows")
ExampleStep = namedtuple("ExampleStep", "month activations excluded counted reached")
WorkedExample = namedtuple(
    "WorkedExample",
    "metric_key months steps minimum_count minimum_required meets_minimum numerator denominator "
    "rate bracket band_floor next_bracket next_floor why",
)


class NotDeclared(Exception):
    """Asked for something no declaration covers. Never raised in place of a measurement."""


# ------------------------------------------------------------------ calendar, from the policy

def _int(value, field):
    if value is None:
        raise NotDeclared(f"the policy states no {field}")
    try:
        return int(value)
    except (TypeError, ValueError):
        raise NotDeclared(f"the policy's {field} is not a whole number: {value!r}")


def _shift(year, month, months):
    """Move a calendar month by a signed number of months."""
    index = (year * 12 + (month - 1)) + months
    return index // 12, index % 12 + 1


def quarter_start(year, quarter):
    if quarter not in (1, 2, 3, 4):
        raise NotDeclared(f"{quarter!r} is not a calendar quarter")
    return date(year, 3 * (quarter - 1) + 1, 1)


def quarter_end(year, quarter):
    nxt = quarter_start(*_next_quarter(year, quarter))
    return nxt - timedelta(days=1)


def _next_quarter(year, quarter):
    return (year + 1, 1) if quarter == 4 else (year, quarter + 1)


def window_months(policy, *, year, quarter):
    """The calendar months the window covers, earliest first.

    The manual counts from the COMMENCEMENT of the measuring quarter, not from its end and not
    from today. Both the distance back and the length of the window are declared.
    """
    if not policy:
        raise NotDeclared("no window policy was declared")
    back = _int(policy.get("lookback_months"), "lookback_months")
    length = _int(policy.get("window_months"), "window_months")
    if length < 1:
        raise NotDeclared("a window of no months cannot be measured")
    start = quarter_start(year, quarter)
    y, m = _shift(start.year, start.month, -back)
    out = []
    for step in range(length):
        out.append(_shift(y, m, step))
    return out


def application_window(policy, *, year, quarter):
    """When the bracket earned in this quarter prices activations: (first day, last day).

    The offset is declared in days, because that is how the contract states it.
    """
    if not policy:
        raise NotDeclared("no window policy was declared")
    offset = _int(policy.get("apply_offset_days"), "apply_offset_days")
    begins = quarter_end(year, quarter) + timedelta(days=offset)
    ny, nm = _next_quarter(year, quarter)
    ends = quarter_end(ny, nm) + timedelta(days=offset) - timedelta(days=1)
    return begins, ends


def governing_quarter(policy, *, on):
    """THE INVERSE: which measured quarter's bracket prices an activation on this date.

    Screen 3 exists because of this direction. The bracket attaches to the ACTIVATION, not to the
    payment, so one payment month carries trailing rungs from several activation months and those
    months can have been priced by different quarters' brackets. Answering that needs the inverse of
    `application_window`, and deriving it at the surface would be a SECOND copy of a convention that
    already has a home — the trap `commission_legs` already avoided by giving one measured
    convention two named directions (`period_of_leg` and `leg_month_from_dates`) instead of letting a
    report compute the other way round. The tests prove the two are mutual inverses over every
    quarter of two years, which is the only thing that keeps them from drifting apart.

    Derived entirely from the declaration: the offset is the tenant's, and the quarter boundaries are
    facts about the calendar.
    """
    if not policy:
        raise NotDeclared("no window policy was declared, so no quarter prices this activation")
    offset = _int(policy.get("apply_offset_days"), "apply_offset_days")
    # The band that contains `on` begins at some quarter end plus the offset. Step back from the
    # quarter `on` falls in until the band that starts there is not in the future, and no further:
    # the offset is declared in days and can be longer than a quarter, so this walks rather than
    # assuming it lands one quarter back.
    y, q = on.year, (on.month - 1) // 3 + 1
    while True:
        begins, ends = application_window(policy, year=y, quarter=q)
        if begins > on:
            q -= 1
            if q < 1:
                y, q = y - 1, 4
            continue
        if ends < on:
            y, q = _next_quarter(y, q)
            continue
        return y, q


# ------------------------------------------------------------------ the measurement

def _rows_in_window(rows, months):
    wanted = set(months)
    for r in rows or ():
        key = (r.get("year"), r.get("month"))
        if key in wanted:
            yield r


def measure(rows, *, policy, year, quarter):
    """Read ONE metric over ONE window for ONE location's rows.

    `minimum_count` is every activation, because a category excluded from the RATIO may still
    count towards the floor — the carrier's own wording, and the tenant's own category list. The
    denominator takes those same activations LESS the ones the policy excludes from the ratio,
    and the numerator is how many of the remainder reached the required replenishments.
    """
    if not policy:
        raise NotDeclared("no window policy was declared")
    metric_key = policy.get("metric_key")
    if not metric_key:
        raise NotDeclared("the policy states no metric_key")
    required = _int(policy.get("replenishments_required"), "replenishments_required")
    minimum = _int(policy.get("min_activations"), "min_activations")
    months = window_months(policy, year=year, quarter=quarter)

    total = 0
    denominator = 0
    numerator = 0
    for r in _rows_in_window(rows, months):
        acts = int(r.get("activations") or 0)
        excluded = int(r.get("ratio_excluded") or 0)
        total += acts
        denominator += acts - excluded
        reached = r.get("reached") or {}
        numerator += int(reached.get(required) or reached.get(str(required)) or 0)

    if total < minimum:
        return MetricReading(metric_key, False, total, numerator, denominator, None, months,
                             f"{total} activations in the window, against the minimum of "
                             f"{minimum} the declaration requires")
    if denominator <= 0:
        return MetricReading(metric_key, False, total, numerator, denominator, None, months,
                             "every activation in the window is excluded from the ratio")
    return MetricReading(metric_key, True, total, numerator, denominator,
                         numerator / denominator, months, "")


# ------------------------------------------------------------------ the grid

def _bands(grid, *, store_size_key, metric_key):
    bands = []
    for g in grid or ():
        if g.get("store_size_key") != store_size_key:
            continue
        floor = (g.get("min_rate") or {}).get(metric_key)
        if floor is None:
            continue
        bands.append((float(floor), g.get("bracket")))
    if not bands:
        raise NotDeclared(
            f"no bracket is declared for store size {store_size_key!r} on {metric_key}")
    bands.sort(key=lambda b: b[0], reverse=True)
    return bands


def bracket_for(reading, *, grid, store_size_key):
    """The bracket a measured rate falls in, read off the declared grid and nowhere else."""
    bands = _bands(grid, store_size_key=store_size_key, metric_key=reading.metric_key)
    if reading.rate is None:
        raise NotDeclared("a window that was not measured has no bracket")
    for floor, bracket in bands:
        if reading.rate >= floor:
            return bracket
    raise NotDeclared("the declared grid has no band this rate falls in")


# ------------------------------------------------------------------ the fallback order

def resolve(rows, *, policies, grid, year, quarter, store_size_key):
    """Walk the declared policies IN ORDER and take the first window that can be measured."""
    if not policies:
        raise NotDeclared("no window policy was declared for this org and carrier")
    for policy in policies:
        _bands(grid, store_size_key=store_size_key,
               metric_key=policy.get("metric_key"))          # refuses before measuring
    tried = []
    for policy in policies:
        reading = measure(rows, policy=policy, year=year, quarter=quarter)
        if reading.valid:
            return Resolution(reading.metric_key,
                              bracket_for(reading, grid=grid, store_size_key=store_size_key),
                              reading.numerator, reading.denominator, reading.rate,
                              reading.months, "", reading, tuple(tried))
        tried.append(f"{reading.metric_key}: {reading.why}")
    return Resolution(None, NEW_DEALER, None, None, None, None,
                      "no declared window could be measured — " + "; ".join(tried), None,
                      tuple(tried))


def resolve_by_location(rows, *, policies, grid, year, quarter, store_size_key):
    """One answer per location. A location's activations never reach another's window."""
    by_location = {}
    for r in rows or ():
        by_location.setdefault(r.get("location"), []).append(r)
    return {loc: resolve(rs, policies=policies, grid=grid, year=year,
                         quarter=quarter, store_size_key=store_size_key)
            for loc, rs in by_location.items()}


# ------------------------------------------------------------------ Screen 1: the calendar

def calendar(*, policies, year, quarter, count, today=None):
    """THE WINDOW CALENDAR: for each of `count` quarters from (year, quarter), what is measured and
    when that measurement prices activations.

    This is the whole reason the first screen exists. A bracket is earned in one quarter, over a
    window that ENDED months before that quarter began, and it prices activations in a band of dates
    that starts AFTER the quarter closes. Three different date ranges, none of them the one a reader
    assumes, which is why it is drawn rather than described.

    `decided` says whether the quarter has closed. An open quarter's ratio can still RISE — the test
    is whether a line reaches its replenishments BY QUARTER END, not whether it is alive in some
    month — so a figure from an open quarter is a reading, never a verdict. A screen that does not
    distinguish the two invites someone to plan against a number that is still moving.

    Every date here is derived from the declaration. Nothing is typed.
    """
    if not policies:
        raise NotDeclared("no window policy was declared, so there is no calendar to draw")
    if int(count) < 1:
        raise NotDeclared("a calendar of no quarters shows nothing")

    plans = []
    y, q = int(year), int(quarter)
    for _ in range(int(count)):
        windows = []
        for policy in policies:
            windows.append(PlannedWindow(
                policy.get("metric_key"),
                window_months(policy, year=y, quarter=q),
                _int(policy.get("replenishments_required"), "replenishments_required"),
                _int(policy.get("min_activations"), "min_activations"),
            ))
        # The application band is a property of the QUARTER, so it is read off the first declared
        # policy and asserted to agree with the rest: two policies that price different date bands
        # for one quarter is a contradiction in the declaration, not something to average away.
        begins, ends = application_window(policies[0], year=y, quarter=q)
        for policy in policies[1:]:
            if application_window(policy, year=y, quarter=q) != (begins, ends):
                raise NotDeclared(
                    f"the declared policies disagree about when the {y} Q{q} bracket applies; "
                    "one quarter cannot price two different bands of dates")
        closes = quarter_end(y, q)
        plans.append(QuarterPlan(y, q, quarter_start(y, q), closes, begins, ends,
                                 None if today is None else closes < today, windows))
        y, q = _next_quarter(y, q)
    return plans


# ------------------------------------------------------------------ Screen 1: the worked example

def worked_example(rows, *, policy, grid, year, quarter, store_size_key):
    """THE RULE WORKED THROUGH ON THE TENANT'S OWN MEASURED ROWS — month by month, then pooled.

    NOTHING HERE IS INVENTED. An example that makes up activations to illustrate the arithmetic is
    simulated data on a page that otherwise shows measurements, and a reader cannot tell which is
    which. So this takes the same rows `measure` takes, and when there are none it says so and shows
    nothing rather than filling the space.

    ONE PATH, NOT TWO. The totals come from `measure` and the band from `bracket_for` — the same two
    functions every other screen reads — so this screen cannot disagree with Screen 2 about what a
    location's ratio is. Re-deriving the arithmetic here to "show the steps" is exactly the duplicate
    the house rules forbid: the per-month steps below are a BREAKDOWN of that one measurement, and
    the tests assert the breakdown sums to it.

    WHY POOLED IS SHOWN AS POOLED. One numerator over one denominator across the window, which is
    the manual's own wording. Averaging the months is a different number often enough to change the
    band, so the example shows the pooling explicitly rather than leaving a reader to assume a mean.
    """
    if not policy:
        raise NotDeclared("no window policy was declared")
    required = _int(policy.get("replenishments_required"), "replenishments_required")
    months = window_months(policy, year=year, quarter=quarter)
    # Asked FIRST, so a size band nobody declared is refused before any figure is shown: a tenant
    # seeing steps and then an error has already read numbers it cannot act on.
    bands = _bands(grid, store_size_key=store_size_key, metric_key=policy.get("metric_key"))

    steps = []
    for month in months:
        for r in rows or ():
            if (r.get("year"), r.get("month")) != month:
                continue
            acts = int(r.get("activations") or 0)
            excluded = int(r.get("ratio_excluded") or 0)
            reached = r.get("reached") or {}
            steps.append(ExampleStep(
                month, acts, excluded, acts - excluded,
                int(reached.get(required) or reached.get(str(required)) or 0)))

    reading = measure(rows, policy=policy, year=year, quarter=quarter)
    base = dict(metric_key=reading.metric_key, months=months, steps=steps,
                minimum_count=reading.minimum_count,
                minimum_required=_int(policy.get("min_activations"), "min_activations"),
                numerator=reading.numerator, denominator=reading.denominator, rate=reading.rate)

    if not steps:
        return WorkedExample(**base, meets_minimum=False, bracket=None, band_floor=None,
                             next_bracket=None, next_floor=None,
                             why="no activation of this tenant's falls in the window, so there is "
                                 "nothing to work through")
    if not reading.valid:
        return WorkedExample(**base, meets_minimum=False, bracket=None, band_floor=None,
                             next_bracket=None, next_floor=None, why=reading.why)

    bracket = bracket_for(reading, grid=grid, store_size_key=store_size_key)
    # `bands` is sorted floor-descending by `_bands`, so the band above is the entry before this one.
    floors = [f for f, _ in bands]
    here = next(i for i, (_, b) in enumerate(bands) if b == bracket)
    above = bands[here - 1] if here > 0 else None
    return WorkedExample(**base, meets_minimum=True, bracket=bracket, band_floor=floors[here],
                         next_bracket=None if above is None else above[1],
                         next_floor=None if above is None else above[0],
                         why="")


# ------------------------------------------------------------------ Screen 2: how far to the next

def distance_to(reading, *, grid, store_size_key):
    """HOW MANY MORE LINES would put this measurement in the band above — in WHOLE lines.

    Rounded UP, because a part of a customer cannot replenish: at a floor of 0.57 over a denominator
    of 238 the line to clear is 136, not 135.66, and rounding down would report a location as having
    arrived one line before it has.

    A window that could not be measured has NO distance, not a distance of zero. Zero reads as "you
    are there", which is the opposite of what an unmeasurable window means.
    """
    bands = _bands(grid, store_size_key=store_size_key, metric_key=reading.metric_key)
    if reading.rate is None or not reading.denominator:
        return Distance(None, None, None,
                        reading.why or "this window could not be measured, so it has no distance "
                                       "to a band above")
    here = None
    for index, (floor, _bracket) in enumerate(bands):
        if reading.rate >= floor:
            here = index
            break
    if here is None or here == 0:
        return Distance(None, None, None, "")
    floor, bracket = bands[here - 1]
    needed = math.ceil(floor * reading.denominator)
    return Distance(bracket, floor, max(0, needed - reading.numerator), "")


# ------------------------------------------------------- what an editor of the grid must show

def bracket_columns(*, policies, grid):
    """The metric columns a grid row has, read off what this ORG declared and nowhere else.

    ★ THE VOCABULARY IS THE TENANT'S, AND IT IS A REQUIRED ARGUMENT (owner directive 2026-10-30).
    A grid row states a floor per metric, and which metrics exist is the tenant's own contract: one
    carrier measures a seven-month ratio and a four-month one, the next will measure something else
    with other names. So there is no house list behind this and no default — a caller that has not
    asked the org cannot answer, which is the whole point of taking both declarations as keyword
    arguments with nothing behind them.

    THE POLICIES LEAD, IN THEIR DECLARED ORDER. `sort_order` is already the fallback ORDER the
    resolver walks, so the editor shows the columns in the same order the measurement tries them;
    a reader comparing the two screens sees one sequence, not two. A metric that appears only in the
    grid is appended after them rather than dropped, because a floor already declared for a metric
    the policy no longer names is still a row an admin has to be able to see and correct.

    NOTHING DECLARED MEANS NO COLUMNS, and the surface says so rather than offering a grid to fill
    in against metrics nobody named. An editor that invents its own column is an editor that can
    write a floor against a metric the measurement will never read.
    """
    ordered = []
    for p in sorted(policies or (), key=lambda r: (r.get("sort_order") or 0, r.get("metric_key") or "")):
        key = p.get("metric_key")
        if key and key not in ordered:
            ordered.append(key)
    extra = []
    for g in grid or ():
        for key in sorted((g.get("min_rate") or {}).keys()):
            if key not in ordered and key not in extra:
                extra.append(key)
    return tuple(ordered + extra)
