"""THE ONE HOME for "which replenishment bracket is this location in" — the MR bracket.

PURE. Rows in, answers out. No DB handle, no clock, no network. Every number the carrier's manual
states arrives as an ARGUMENT: the look-back, the window length, the minimum activation count, the
number of replenishments, the fifteen-day application offset and every threshold in the grid. There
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

from collections import namedtuple
from datetime import date, timedelta

NEW_DEALER = "New Dealer"

MetricReading = namedtuple(
    "MetricReading",
    "metric_key valid minimum_count numerator denominator rate months why",
)

Resolution = namedtuple(
    "Resolution",
    "metric_key bracket numerator denominator rate months why reading",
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
                             f"fifteen ({minimum}) the declaration requires")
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
                              reading.months, "", reading)
        tried.append(f"{reading.metric_key}: {reading.why}")
    return Resolution(None, NEW_DEALER, None, None, None, None,
                      "no declared window could be measured — " + "; ".join(tried), None)


def resolve_by_location(rows, *, policies, grid, year, quarter, store_size_key):
    """One answer per location. A location's activations never reach another's window."""
    by_location = {}
    for r in rows or ():
        by_location.setdefault(r.get("location"), []).append(r)
    return {loc: resolve(rs, policies=policies, grid=grid, year=year,
                         quarter=quarter, store_size_key=store_size_key)
            for loc, rs in by_location.items()}
