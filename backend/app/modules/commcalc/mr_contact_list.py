"""SCREEN 5 — WHO TO CONTACT, AND WHAT RECORD SAYS SO (index §COMMCALC-145.5). PURE: no client, no
network, no clock.

OWNER ASK 2027-01-01: a report to assess how many customers to contact or have make those bill
payments to reach the desired band, with the evidence for each line stated on the page, and the
option of checking the per-line link if it arrives later.

★ THE DEFECT THIS EXISTS TO AVOID IS A LIST OF PHONE NUMBERS NOBODY CAN STAND BEHIND. The carrier's
measured file states SHARES by activation month, so a count at a depth is a real, checkable fact and
the identity of the lines behind it is not in any feed this platform holds for that company. A join
invented to produce names would hand a confident, wrong list to someone about to ring customers. So
the list states its GRAIN and never pretends to a finer one.

★ TWO GRAINS, ONE SHAPE. When a company's feed can name a line, the rows ARE lines. When it cannot,
the rows are a location and a depth with a COUNT, and each row carries the sentence saying why it is
not a name. The caller renders one table either way, so the day the carrier supplies the key the
surface gets finer with no new screen — which is the "option of checking the link later" the owner
asked for, built as a dereference rather than as a second report.

★ WHETHER A FEED CAN NAME A LINE IS NOT DECIDED HERE. It is `residual_gap`'s declaration, read
through `residual_gap.shape_answers`, which is also what the residual watchdog reads. Two answers to
"can this company's data name a phone line" is the duplicate the house rules forbid.

★ AND THE COUNTS ARE THE PLANNER'S, NOT A SECOND FUNNEL. `mr_bracket_plan.plan_by_location` already
decides how many payments each location needs and out of which depths; this module turns that into
who to contact and what backs it. A second funnel would drift from the planner on the first change.
"""
from collections import namedtuple

from app.modules.commcalc import mr_bracket as _mb
from app.modules.commcalc import mr_bracket_plan as _plan
from app.modules.commcalc import residual_gap as _rg

#: The two grains, named so a surface never has to test a feed shape itself.
PER_LINE = "per_line"
PER_DEPTH = "per_depth"

#: What a PER_DEPTH row can be stood behind with, in a manager's words. Deliberately NOT a table or
#: column name (index §19.38): the reader is the person about to make the calls.
DEPTH_EVIDENCE = ("the carrier's own measured file states how many of this location's activations "
                  "reached each number of replenishments, so the count is the carrier's figure and "
                  "not ours")

#: Said when the grain is PER_DEPTH and a reader asks why there are no numbers. The feed-specific
#: half comes from `residual_gap`, which measured it; this half says what to do about it.
NO_NAMES_NOTE = ("so this list says how many lines to reach at each location, not which ones. Ask "
                 "the carrier for a replenishment report carrying the line it was paid for, and the "
                 "same screen will name them.")

#: Said when a location needs nobody: distinct from a location that needs people and has no pool.
NOTHING_NEEDED = "this location is already in the band being aimed at, so there is nobody to contact."

#: Said when the months have run out on every line a location holds.
OUT_OF_REACH = ("the months left in the quarter are fewer than the payments these lines still need, "
                "so contacting them cannot move this location's band this quarter.")

Row = namedtuple("Row", "location grain depth lines payments_each payments evidence why")
Row.__new__.__defaults__ = (None,) * 2


def grain(shape) -> str:
    """PER_LINE only when the tenant's own feed family can name a line. DEREFERENCES the declaration.

    An unknown shape answers PER_DEPTH, because `shape_answers` answers False for one — a shape this
    version has never heard of must never buy a finer grain than it can prove.
    """
    return PER_LINE if _rg.shape_answers(shape) else PER_DEPTH


def why_no_names(shape) -> str:
    """The whole sentence a PER_DEPTH surface prints: the measured reason, then what to ask for.

    Empty when the feed CAN name a line, so a caller renders it or renders nothing — the shape
    `unanswerable_note` already set, rather than a second convention.
    """
    measured = _rg.unanswerable_note(shape)
    return ("%s %s" % (measured.rstrip(), NO_NAMES_NOTE)) if measured else ""


def rows_from_plan(plans, *, shape, labels=None):
    """One row per location per depth, out of the PLANNER's own answer. PURE.

    `plans` is `mr_bracket_plan.plan_by_location`'s mapping. Nothing is recounted: `by_depth` already
    says how many lines at each distance the cheapest path spends, and the payments for a row are
    that line count times its distance — the only arithmetic here, and it is the planner's own
    breakdown restated per row rather than a second route to the total.

    ★ A LOCATION THAT NEEDS NOBODY STILL GETS A ROW, with `why` saying which of the two it is: one
    already in the band, and one whose remaining months cannot reach any of its lines, are different
    things to tell the person holding the phone.
    """
    g = grain(shape)
    out = []
    for location in sorted(plans, key=str):
        p = plans[location]
        label = (labels or {}).get(location) or location
        if p.already_there:
            out.append(Row(label, g, None, 0, None, 0, "", NOTHING_NEEDED))
            continue
        if not p.reachable or not p.by_depth:
            out.append(Row(label, g, None, 0, None, 0, "",
                           p.why or OUT_OF_REACH))
            continue
        for depth in sorted(p.by_depth, key=int):
            lines = p.by_depth[depth]
            out.append(Row(label, g, int(depth), lines, int(depth),
                           lines * int(depth), DEPTH_EVIDENCE, None))
    return out


def totals(rows):
    """(lines, payments) over the rows, so a surface never adds them a second way."""
    return (sum(r.lines for r in rows), sum(r.payments for r in rows))


def contact_list(retention_rows, *, policies, grid, year, quarter, store_size_key, target_bracket,
                 months_left, shape, labels=None, price_per_payment=None):
    """THE WHOLE ANSWER: the planner's plan, turned into who to contact and what backs each row.

    Refuses in words rather than returning an empty list that reads as 'nobody to contact': a band
    nobody declared, a file nobody loaded and a location nobody measured are different absences and
    each keeps its own sentence (owner directive 2026-10-30).
    """
    try:
        plans = _plan.plan_by_location(
            retention_rows, policies=policies, grid=grid, year=year, quarter=quarter,
            store_size_key=store_size_key, target_bracket=target_bracket, months_left=months_left,
            price_per_payment=price_per_payment)
    except _mb.NotDeclared as e:
        return {"grain": grain(shape), "rows": [], "lines": None, "payments": None,
                "why_no_names": why_no_names(shape), "notice": str(e)}
    rows = rows_from_plan(plans, shape=shape, labels=labels)
    lines, payments = totals(rows)
    return {"grain": grain(shape), "rows": [r._asdict() for r in rows],
            "lines": lines, "payments": payments,
            "why_no_names": why_no_names(shape), "notice": ""}
