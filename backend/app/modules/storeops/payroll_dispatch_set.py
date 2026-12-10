"""ONE HOME: which rows of a payroll period are being paid, and for every other row, WHY NOT.

OWNER REPORT 2026-12-09, verbatim: *"Payroll report to payroll company is not getting transmitted
thru email for ny logirtiocs, also the payroll report for teh pdf to be downloaded shoudl only be
for eth people whoia re checked off as to be paid ,, the report comes for all people whoa re int eh
system, fix asap"*.

THE CLASS, not the instance: **what the person CHECKS OFF on the payroll board was not the thing
that got paid.** Two unrelated facts each answered "who is being paid in this period", and they
disagreed:

  (a) the tick boxes — which the PDF/Excel export bar ignored (it exported every row of the period)
      and which the dispatch request ignored (it sent no `employee_ids` at all);
  (b) the two-stage DM+HR approval state — which dispatch REQUIRED and the export never mentioned.

So the downloadable document printed everyone, the email sent nobody, and neither population was the
one the reviewer had ticked. Worse, when nothing could be sent the server already knew why (it
returned `held` and `unroutable`) and the screen threw both away, narrating a refusal as a send:
"Sent 0 employee(s) to 0 payer(s)". That silent-empty is the house's recurring defect — a missed gate
is not a zero, and a population nobody measured is not a population.

This module is the ONE answer. Every caller — the dispatch endpoint that emails the payer, the
preview endpoint the board's export bar reads, and any future scheduled send — dereferences it, so
the PDF and the email are the same population from the same source by construction.

RULES THIS MODULE ENFORCES BY ITS SHAPE
  · `selection`, `visible` and `routing` are REQUIRED keyword arguments with NO defaults. A caller
    that has not asked the board who was ticked cannot answer "who is being paid" (house rule: a
    default that stands in for the caller's own facts is banned — it is how one population silently
    became another).
  · An excluded row is NAMED with a reason, never dropped. Nothing is ever quietly absent.
  · An empty included set is a FIRST-CLASS answer carrying its reasons in words, so no surface can
    report a send it did not make.
  · No tenant vocabulary, no carrier/tenant branch, no org literal: it decides over the rows it is
    given. Pure, stdlib-only, DB-free, so it is provable without a database.
"""
from __future__ import annotations

from typing import Any, Iterable, Mapping, Sequence

#: How the included set was chosen. `checked` = the reviewer ticked rows; `all_payable` = nothing was
#: ticked, so every payable row of the period is being paid. Stated on screen so nobody guesses.
SELECTION_CHECKED = "checked"
SELECTION_ALL_PAYABLE = "all_payable"

#: Why a row of the period is NOT in the population being paid. Every exclusion carries one of these.
NOT_ON_SCREEN = "not_on_screen"
NOT_SELECTED = "not_selected"
NOT_PAYABLE = "not_payable"
UNROUTABLE = "unroutable"
NOT_ON_BOARD = "not_on_board"

#: Reasons in the order a row is tested against them. The FIRST gate a row fails is the reason
#: reported, so the answer is the first thing the reviewer would have to change.
REASON_ORDER = (NOT_ON_BOARD, NOT_ON_SCREEN, NOT_SELECTED, NOT_PAYABLE, UNROUTABLE)

#: The words a human reads. One home for these too: the PDF subtitle, the Excel sheet, the screen
#: banner and the dispatch response all print the SAME sentence for the same reason.
REASON_WORDS = {
    NOT_ON_BOARD: "ticked, but not on this board for this pay period",
    NOT_ON_SCREEN: "filtered out of the view this was taken from",
    NOT_SELECTED: "not ticked to be paid",
    NOT_PAYABLE: "not approved yet — the DM and then HR must approve, or an admin must override",
    UNROUTABLE: "nobody to send it to",
}


def _ids(v: Iterable[Any] | None) -> set[str] | None:
    """A set of trimmed ids, or None for "the caller is not narrowing by this".

    An empty iterable is NOT None: "nothing is ticked" and "the caller did not ask about ticking"
    are different facts, and collapsing them is how a selection became everybody.
    """
    if v is None:
        return None
    return {str(x).strip() for x in v if str(x).strip()}


def selection_mode(selection: Iterable[Any] | None) -> str:
    """`checked` when anything is ticked, otherwise `all_payable`.

    THE STATED SEMANTICS (owner 2026-12-09): the ticked rows when anything is ticked; otherwise every
    payable row. A board that has nothing ticked is a board that means "the whole approved period",
    which is what HR pressing Send on an untouched screen has always meant.
    """
    ids = _ids(selection)
    return SELECTION_CHECKED if ids else SELECTION_ALL_PAYABLE


def _route_of(routing: Mapping[str, Mapping[str, Any]], eid: str) -> Mapping[str, Any]:
    r = routing.get(eid)
    return r if isinstance(r, Mapping) else {}


def build(
    rows: Sequence[Mapping[str, Any]],
    *,
    selection: Iterable[Any] | None,
    visible: Iterable[Any] | None,
    routing: Mapping[str, Mapping[str, Any]],
) -> dict:
    """The population being paid for one payroll period, and every exclusion by name.

    `rows`      — the board's rows for the period, as `payroll_approval.list_approvals` returns them
                  (already org-scoped, span-scoped and pay-gated by that endpoint; this module adds
                  no read of its own and so can leak nothing).
    `selection` — REQUIRED: the employee ids ticked on the board. `None` or empty means nothing was
                  ticked, which selects every payable row (see `selection_mode`).
    `visible`   — REQUIRED: the employee ids the view was narrowed to (a chip, a tab), or `None` for
                  the whole period. A row filtered off the screen is excluded BY NAME, never dropped,
                  so "what you see is what exports" never becomes "what exports is a mystery".
    `routing`   — REQUIRED: `{employee_id: {"email": str|None, "label": str|None, "why": str|None}}`,
                  resolved by the caller (payer resolution is I/O; the decision is not). A row with
                  no email is excluded as `unroutable` carrying the caller's own `why`.

    Returns a dict that is both the answer and the explanation:
        selection_mode, selected_count, included[], groups[], excluded[], excluded_counts{},
        included_empty, summary, reason_words{}
    """
    want_sel = _ids(selection)
    want_vis = _ids(visible)
    by_id: dict[str, Mapping[str, Any]] = {}
    for r in rows:
        eid = str(r.get("employee_id") or "").strip()
        if eid:
            by_id.setdefault(eid, r)

    included: list[Mapping[str, Any]] = []
    excluded: list[dict] = []

    def exclude(row: Mapping[str, Any], eid: str, reason: str, why: str | None = None) -> None:
        excluded.append({
            "employee_id": eid,
            "name": row.get("name") or eid,
            "store": row.get("store") or "",
            "reason": reason,
            "why": why or REASON_WORDS[reason],
        })

    # A ticked id with no row on this board is REPORTED, not silently forgotten: it means the board
    # moved under the reviewer (a filter changed, the period changed) and the tick no longer refers
    # to anything payable.
    for eid in sorted(want_sel or set()):
        if eid not in by_id:
            exclude({}, eid, NOT_ON_BOARD)

    for eid, row in by_id.items():
        if want_vis is not None and eid not in want_vis:
            exclude(row, eid, NOT_ON_SCREEN)
            continue
        if want_sel and eid not in want_sel:
            exclude(row, eid, NOT_SELECTED)
            continue
        if not row.get("payable"):
            exclude(row, eid, NOT_PAYABLE)
            continue
        route = _route_of(routing, eid)
        email = (route.get("email") or "").strip() if route.get("email") else ""
        if not email:
            exclude(row, eid, UNROUTABLE,
                    route.get("why") or "no payer with an email address is configured for this store"
                                        " — set a default payer under “Who pays”")
            continue
        included.append(row)

    included.sort(key=lambda r: (str(r.get("store") or ""), str(r.get("name") or "")))
    excluded.sort(key=lambda r: (REASON_ORDER.index(r["reason"]), r["store"], r["name"]))

    # Grouped by the RESOLVED recipient, not by payer id: two stores routed to "their own DM" are two
    # different people and must never be blended into one statement.
    groups: dict[str, dict] = {}
    for row in included:
        eid = str(row.get("employee_id") or "").strip()
        route = _route_of(routing, eid)
        email = str(route.get("email") or "").strip()
        g = groups.setdefault(email, {"to": email, "label": route.get("label") or email, "rows": []})
        g["rows"].append(row)
    group_list = []
    for email in sorted(groups):
        g = groups[email]
        group_list.append({
            "to": g["to"], "label": g["label"], "rows": g["rows"],
            "employees": len(g["rows"]),
            "hours": round(sum(_f(r.get("hours_effective")) for r in g["rows"]), 2),
            # `pay_effective` is ABSENT, not zero, for a caller the pay gate withholds money from
            # (payroll_approval._strip_pay). Summing it as 0.00 would print a $0.00 payroll as if it
            # were a measured figure, so a group with no pay visible reports None.
            "pay": (round(sum(_f(r.get("pay_effective")) for r in g["rows"]), 2)
                    if any("pay_effective" in r for r in g["rows"]) else None),
        })

    counts: dict[str, int] = {}
    for x in excluded:
        counts[x["reason"]] = counts.get(x["reason"], 0) + 1

    out = {
        "selection_mode": SELECTION_CHECKED if want_sel else SELECTION_ALL_PAYABLE,
        "selected_count": len(want_sel or set()),
        "included": included,
        "included_count": len(included),
        "groups": group_list,
        "excluded": excluded,
        "excluded_counts": counts,
        "included_empty": not included,
        "reason_words": dict(REASON_WORDS),
    }
    out["summary"] = summary(out)
    return out


def _f(v: Any) -> float:
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def summary(result: Mapping[str, Any]) -> str:
    """One sentence a human can act on, for the PDF subtitle, the screen banner and the API answer.

    An empty population says SO, with its reasons — it never reads as a send. "Sent 0 employee(s) to
    0 payer(s)" was the defect; this is what replaces it.
    """
    counts = result.get("excluded_counts") or {}
    bits = [f"{counts[r]} {REASON_WORDS[r]}" for r in REASON_ORDER if counts.get(r)]
    tail = (" · ".join(bits)) if bits else ""
    n = int(result.get("included_count") or 0)
    how = ("the rows ticked to be paid" if result.get("selection_mode") == SELECTION_CHECKED
           else "every approved row of this pay period (nothing was ticked)")
    if not n:
        return ("Nobody is being paid from this pay period"
                + (f" — {tail}" if tail else " — there are no rows in it")
                + ".")
    head = f"{n} employee(s) being paid — {how}"
    if tail:
        head += f". Not included: {tail}"
    return head + "."


def excluded_rows_for_export(result: Mapping[str, Any]) -> list[dict]:
    """The exclusions as plain export rows, so the downloaded document NAMES who it left out.

    The document and the email are one population; this is the other half of saying so.
    """
    return [{"employee_id": x["employee_id"], "name": x["name"], "store": x["store"],
             "reason": x["reason"], "why": x["why"]} for x in (result.get("excluded") or [])]
