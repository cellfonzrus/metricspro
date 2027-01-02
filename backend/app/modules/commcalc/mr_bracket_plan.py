"""SCREEN 4 — how many payments reach the bracket the user wants, and which of them can arrive in
time (index §COMMCALC-145.4).

OWNER DIRECTIVE 2027-01-01: a report assessing how many customers to contact, or to have make a
replenishment, to reach a bracket the user chooses.

★ THE FUNNEL, AND WHY THE ANSWER IS NOT "LINES SHORT x ONE PAYMENT". A line already several
replenishments in needs fewer payments to reach the required depth than a line that has made one. So
the cheapest way to close a numerator gap takes the DEEPEST lines first, and the number of PAYMENTS
is not the number of LINES. Every "how many do we need" answer that multiplies a line count by one is
understating the cost, and that is the shape this module exists to replace.

★ AND A LINE CANNOT BE REACHED ONCE THE MONTHS HAVE RUN OUT. A replenishment happens once a month, so
a line five payments short of the depth with three months left in the quarter cannot get there at any
price. Counting it would put a figure on a plan nobody can execute — and a plan that cannot be
executed is worse than no plan, because it reads as one.

★ NOTHING HERE INVENTS WHAT A REPLENISHMENT COSTS. The price per payment is the caller's, and with no
price there is no cost — never 0.00, which would read as "free". A price of 0.00 is a FIGURE and is
kept as one; the two are different claims and only one of them is an absence.

★ WHAT THIS MODULE IS NOT. It is not a second measurement. The ratio, the bands and the window are
`commcalc.mr_bracket`'s, read through `measure` and `_bands`, so this screen cannot disagree with
Screen 2 about where a location stands. What it adds is the per-depth POOL, which `measure` folds
away because the ratio only needs the one depth the policy requires.

MONEY POSTURE: this plans. It writes nothing and moves nothing.
"""
import math
from collections import namedtuple

from app.modules.commcalc import mr_bracket as _mb

Plan = namedtuple(
    "Plan",
    "target_bracket target_floor metric_key numerator_now numerator_needed denominator "
    "lines_short payments_needed by_depth unreachable_lines reachable already_there cost why",
)
# Every field that is a count or a figure defaults to None rather than 0, because this module's whole
# subject is the difference between "nothing is needed" and "nobody could work it out".
Plan.__new__.__defaults__ = (None,) * 2


def funnel(rows, *, policy, year, quarter):
    """{payments short: how many lines are exactly that many short} over the window.

    The carrier's file states, for each depth, how many of a month's activations reached it. A line
    that reached depth d but not d+1 is exactly (required - d) payments short, so the pool at each
    distance is the DIFFERENCE between two of the file's own columns. Nothing is modelled: every
    number here is one column minus the next.

    ★ A DEPTH THE FILE DOES NOT CARRY IS ABSENT FROM THIS POOL, never an empty one. A month that has
    not reached a depth has not churned at it either (§COMMCALC-145.2), and a zero here would claim
    there are no lines to work with when the truth is that nobody has said.
    """
    if not policy:
        raise _mb.NotDeclared("no window policy was declared, so there is no pool to read")
    required = _mb._int(policy.get("replenishments_required"), "replenishments_required")
    months = _mb.window_months(policy, year=year, quarter=quarter)

    pool = {}
    for r in _mb._rows_in_window(rows, months):
        reached = r.get("reached") or {}

        def at(depth):
            if depth in reached:
                return reached[depth]
            return reached.get(str(depth))

        for depth in range(required - 1, 0, -1):
            here, above = at(depth), at(depth + 1)
            if here is None or above is None:
                continue
            short = required - depth
            pool[short] = pool.get(short, 0) + max(0, int(here) - int(above))
    return pool


def _floor_of(grid, *, store_size_key, metric_key, bracket):
    for band_floor, band in _mb._bands(grid, store_size_key=store_size_key, metric_key=metric_key):
        if band == bracket:
            return band_floor
    raise _mb.NotDeclared(
        "no band called %r is declared for this store size on this metric, so there is no target to "
        "plan towards" % (bracket,))


def plan(rows, *, policy, grid, year, quarter, store_size_key, target_bracket, months_left,
         price_per_payment=None):
    """What it takes for ONE location to reach ONE declared band.

    `months_left` is the caller's, because how much of the quarter remains is a fact about TODAY and
    a forecast may not assume one (§COMMCALC-109 — 'now' is not a date this module gets to pick).

    The numerator to clear is ROUNDED UP: at a floor of 0.44 over a denominator of 300 the line is
    132, not 131.99, and rounding down reports arrival one line before it has happened. Same reason
    `distance_to` rounds up, and the same direction.
    """
    reading = _mb.measure(rows, policy=policy, year=year, quarter=quarter)
    target_floor = _floor_of(grid, store_size_key=store_size_key,
                             metric_key=reading.metric_key, bracket=target_bracket)
    base = dict(target_bracket=target_bracket, target_floor=target_floor,
                metric_key=reading.metric_key, numerator_now=reading.numerator,
                denominator=reading.denominator, by_depth={}, unreachable_lines=0)
    if not reading.valid or not reading.denominator:
        return Plan(**base, numerator_needed=None, lines_short=None, payments_needed=None,
                    reachable=False, already_there=False, cost=None,
                    why=reading.why or "this window could not be measured, so there is nothing to "
                                       "plan towards")

    needed = math.ceil(target_floor * reading.denominator)
    short = max(0, needed - reading.numerator)
    base.update(numerator_needed=needed, lines_short=short)
    if short == 0:
        return Plan(**base, payments_needed=0, reachable=True, already_there=True,
                    cost=(None if price_per_payment is None else 0.0), why="")

    # THE DEEPEST LINES FIRST — and only the ones whose remaining payments fit in the months left.
    pool = funnel(rows, policy=policy, year=year, quarter=quarter)
    taken, payments, remaining = {}, 0, short
    for distance in sorted(pool):
        if remaining <= 0:
            break
        if distance > int(months_left):
            continue                  # cannot arrive in time at any price — counted below, not used
        take = min(remaining, int(pool[distance]))
        if take <= 0:
            continue
        taken[distance] = take
        payments += take * distance
        remaining -= take
    unreachable = sum(int(n) for d, n in pool.items() if d > int(months_left))
    base.update(by_depth=taken, unreachable_lines=unreachable)

    if remaining > 0:
        return Plan(**base, payments_needed=None, reachable=False, already_there=False, cost=None,
                    why="%d more line(s) must reach the required depth than the window holds lines "
                        "that can still get there in the months remaining, so this band cannot be "
                        "reached from here" % remaining)
    return Plan(**base, payments_needed=payments, reachable=True, already_there=False,
                cost=(None if price_per_payment is None
                      else round(payments * float(price_per_payment), 2)),
                why="")


def plan_by_location(rows, *, policies, grid, year, quarter, store_size_key, target_bracket,
                     months_left, price_per_payment=None):
    """One plan per location, each measured on the window that GOVERNS that location.

    The governing window is `mr_bracket.resolve`'s answer and not this module's: a location measured
    on its second metric must be planned on that same metric, or the screen would cost a gap against
    a window the carrier is not using. A location's activations never reach another's window, which
    is the rule `resolve_by_location` already states.
    """
    by_location = {}
    for r in rows or ():
        by_location.setdefault(r.get("location"), []).append(r)
    out = {}
    for location, own in by_location.items():
        res = _mb.resolve(own, policies=policies, grid=grid, year=year, quarter=quarter,
                          store_size_key=store_size_key)
        governing = next((p for p in policies if p.get("metric_key") == res.metric_key), None)
        if governing is None:
            out[location] = Plan(target_bracket=target_bracket, target_floor=None,
                                 metric_key=res.metric_key, numerator_now=None,
                                 numerator_needed=None, denominator=None, lines_short=None,
                                 payments_needed=None, by_depth={}, unreachable_lines=0,
                                 reachable=False, already_there=False, cost=None, why=res.why)
            continue
        out[location] = plan(own, policy=governing, grid=grid, year=year, quarter=quarter,
                             store_size_key=store_size_key, target_bracket=target_bracket,
                             months_left=months_left, price_per_payment=price_per_payment)
    return out
