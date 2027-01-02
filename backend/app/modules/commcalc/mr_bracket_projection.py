"""SCREEN 3 — what a month's commission comes to once each activation is priced by the bracket IT
earned (index §COMMCALC-145.3).

OWNER DIRECTIVE 2027-01-01: a report linking the retention windows of each of the previous quarters,
as the carrier's manual defines them, to assess the projected commission for a given month. (The
owner's own words name his carrier's two metrics; they are this tenant's vocabulary and the lock
below forbids them here, so the ask is paraphrased and the verbatim quote lives on the endpoint that
serves it, where the response boundary neutralises it.)

★ WHY THIS CANNOT BE A FILTER ON THE PROJECTION THAT ALREADY EXISTS. The bracket attaches to the
ACTIVATION, not to the payment: a carrier's own worked example pays the bracket "for Activations
which occur in the following calendar quarter". So one payment month carries trailing rungs from
several activation months, and those months can have been priced by DIFFERENT quarters' brackets —
a month's figure is a sum over cohorts at different rates. `/payables/projected-receipts` holds one
set of ladders for the whole tenant and cannot express that, which is why the answer is a composition
and not a parameter.

★ THIS MODULE COMPUTES NO MONEY. Not one multiplication of a rate by a price happens here. The dates
and the amounts are `payables.projected_receipts.project`'s, the ladder is
`projected_receipts.ladder_from_rungs`' resolution of the tenant's own rows, the bracket is
`commcalc.mr_bracket.resolve`'s, and which quarter prices an activation is
`mr_bracket.governing_quarter`'s. What is added is the FOLD: grouping each location's activations by
the quarter that prices them, asking for that quarter's ladder, and summing what comes back. A
second arithmetic over the same inputs is the duplicate the house rules forbid, and on money it is
the one that eventually disagrees.

★ THE DUPLICATE CHECK THAT SHAPED IT, and the defect it turned up. `rung` was given to the rate home
in §COMMCALC-141 and `bracket` in §COMMCALC-144 — and the ladder the two readers of "which declared
ladder prices rung n" actually read did not CARRY the bracket. Two brackets of one component is what
a bracket grid IS, so without it they read as one declaration stated twice, and the precedence that
exists to stop a window rate and a rung rate summing to 150% of a plan would instead have priced
every location at whichever bracket won the tie. Fixed in the same change, for both readers, with
the bracket ranked by the same `_precedence` that ranks every other dimension.

★ AN ABSENCE IS NAMED, NEVER PRICED. A location with no retention rows is listed under
`unmeasured_locations` and contributes nothing; a bracket nothing declares a rate for contributes
nothing and says so. Falling back to another location's bracket, or to the unbracketed rate, would
put a confident figure on a question nobody answered — and zero is the plausible-looking answer this
question returns when asked wrong.
"""
from app.modules.commcalc import mr_bracket as _mb

#: Said when the tenant has declared the bracket rule but no rate conditioned on it — a real and
#: ordinary state while a carrier's new card is being entered, and a different fact from either of
#: the two below.
NO_BRACKET_RATE_NOTE = (
    "no commission rate has been declared against a retention bracket, so this report cannot price "
    "an activation by the bracket it earned. The rates on the rate card still apply; they are "
    "projected by the tenant-wide forecast instead."
)

#: Said when no bracket rule exists at all.
NOT_DECLARED_NOTE = (
    "no retention-bracket rule has been declared for this company, so no quarter prices an "
    "activation and there is nothing for this report to resolve."
)

#: Said when the rule exists and the measurement does not. Deliberately NOT the same sentence: a rule
#: nobody wrote and a file nobody loaded are different things to go and do.
NO_MEASUREMENT_NOTE = (
    "the retention-bracket rule is declared, but no measured retention has been loaded for this "
    "company, so no location can be placed in a bracket and nothing here can be priced."
)


def _quarter_key(year, quarter):
    return "%dQ%d" % (int(year), int(quarter))


def _iso(value):
    """A date from whatever the activation read handed over, or None.

    Dates arrive as ISO strings from the feed and as dates from a caller holding them already; both
    are accepted and nothing else is guessed.
    """
    if value is None:
        return None
    if hasattr(value, "year") and hasattr(value, "month") and hasattr(value, "day"):
        return value
    import datetime
    try:
        return datetime.date.fromisoformat(str(value).split("T")[0].strip())
    except ValueError:
        return None


def _span(rows):
    """(components, first rung, last rung) as the tenant's OWN rows state them.

    Every one of the three is read off the declaration. A component list typed here would be one
    tenant's vocabulary standing behind a house default, which is the thing the owner's 2026-10-30
    directive bans outright; a rung range typed here would be a contract fact in code.
    """
    comps, first, last = [], None, None
    for r in rows or ():
        comp = r.get("component_key")
        if comp and comp not in comps:
            comps.append(comp)
        for field in ("first_month", "rung"):
            n = r.get(field)
            if n is None:
                continue
            try:
                n = int(n)
            except (TypeError, ValueError):
                continue
            first = n if first is None else min(first, n)
            last = n if last is None else max(last, n)
        n = r.get("duration_months")
        if n is not None:
            try:
                last = int(n) if last is None else max(last, int(n))
            except (TypeError, ValueError):
                pass
    return tuple(comps), first, last


def project(activations, *, retention_rows, ladder_rows, policies, grid, store_size_key,
            start, end, as_of=None, carrier_id=None, day_convention=None, fixed_day=None,
            first_rung_lag_days=None, later_rung_lag_days=None, override_bracket=None):
    """PURE. What is still coming in [start, end], each activation priced by the bracket it earned.

    `activations` is {location: [{date, mrc, count}, ...]} — the caller's read, injected, so this
    module acquires no source of its own, exactly as `projected_receipts.project` takes its own.

    Returns {declared, rows, total, contractual_total, withdrawable_total, unstated_total,
    by_quarter, brackets, unmeasured_locations, unpriced_brackets, note, spread_note}. `total` is
    None when there is no answer and is otherwise the sum of `rows` — never a second arithmetic over
    the same inputs (§CORE-17.3h).

    ★ `override_bracket` IS A WHAT-IF AND SAYS SO ON EVERY ROW IT TOUCHES. Screen 4 needs to know
    what a month WOULD pay at a band a location has not reached, and answering that with a second
    composition would give the platform two figures for one question that could drift apart. So the
    one composer takes the band as an argument instead, and `what_if` rides on every row and on the
    answer, because a projected figure at a band nobody has reached is not a forecast and nothing
    may present it as one. The MEASUREMENT is unaffected: `brackets` still reports where each
    location actually stands, so the two are side by side rather than one hiding the other.
    """
    from app.modules.payables import projected_receipts as _proj

    blank = {"declared": False, "rows": [], "total": None, "contractual_total": None,
             "withdrawable_total": None, "unstated_total": None, "by_quarter": [],
             "brackets": {}, "unmeasured_locations": [], "unpriced_brackets": [],
             "what_if": bool(override_bracket), "priced_at_bracket": override_bracket,
             "spread_note": _proj.SPREAD_NOTE}
    if not policies:
        return dict(blank, note=NOT_DECLARED_NOTE)
    if not ladder_rows:
        return dict(blank, note=_proj.NOT_DECLARED_NOTE)
    if not retention_rows:
        return dict(blank, note=NO_MEASUREMENT_NOTE)

    components, first_rung, last_rung = _span(ladder_rows)
    if not components or first_rung is None or last_rung is None:
        return dict(blank, note=_proj.NOT_DECLARED_NOTE)

    # WHICH QUARTER PRICES A DATE IS A PROPERTY OF THE QUARTER, so it is read off the first declared
    # policy — and `mr_bracket.calendar` already refuses a declaration whose policies disagree about
    # the band, so the two surfaces cannot hold different opinions about it.
    window_policy = policies[0]

    # Retention rows are grouped by location once. A location's activations never reach another
    # location's window, which is the same rule `resolve_by_location` states.
    by_location = {}
    for r in retention_rows or ():
        by_location.setdefault(r.get("location"), []).append(r)

    rows, brackets, unmeasured, unpriced = [], {}, [], []
    kinds = {"contractual_total": 0.0, "withdrawable_total": 0.0, "unstated_total": 0.0}
    for location, acts in sorted((activations or {}).items(), key=lambda kv: str(kv[0])):
        measured = by_location.get(location)
        if not measured:
            unmeasured.append(location)
            continue
        # Each activation is filed under the quarter whose bracket prices it.
        by_quarter = {}
        for act in acts or ():
            when = _iso(act.get("date"))
            if when is None:
                continue
            year, quarter = _mb.governing_quarter(window_policy, on=when)
            by_quarter.setdefault((year, quarter), []).append(act)
        for (year, quarter), quarter_acts in sorted(by_quarter.items()):
            try:
                res = _mb.resolve(measured, policies=policies, grid=grid, year=year,
                                  quarter=quarter, store_size_key=store_size_key)
            except _mb.NotDeclared:
                unmeasured.append(location)
                continue
            key = _quarter_key(year, quarter)
            brackets.setdefault(location, {})[key] = {
                "bracket": res.bracket, "metric_key": res.metric_key, "rate": res.rate,
                "why": res.why, "tried": list(res.tried or ())}
            priced_at = override_bracket or res.bracket
            lad = _proj.ladder_from_rungs(
                ladder_rows, carrier_id=carrier_id, components=components,
                first_rung=first_rung, last_rung=last_rung, as_of=as_of,
                day_convention=day_convention, fixed_day=fixed_day,
                first_rung_lag_days=first_rung_lag_days,
                later_rung_lag_days=later_rung_lag_days, bracket=priced_at)
            if lad is None:
                pair = (priced_at, key)
                if pair not in unpriced:
                    unpriced.append(pair)
                continue
            got = _proj.project(quarter_acts, ladder=lad, start=start, end=end, as_of=as_of)
            for row in got.get("rows") or ():
                rows.append(dict(row, location=location, bracket=priced_at,
                                 standing_bracket=res.bracket,
                                 what_if=bool(override_bracket and override_bracket != res.bracket),
                                 metric_key=res.metric_key, activation_quarter=key))
            for field in kinds:
                kinds[field] = round(kinds[field] + (got.get(field) or 0.0), 2)

    if not rows:
        note = NO_BRACKET_RATE_NOTE if unpriced else None
        return dict(blank, declared=True, note=note, brackets=brackets,
                    unmeasured_locations=sorted(set(unmeasured), key=str),
                    unpriced_brackets=[list(p) for p in unpriced])

    rows.sort(key=lambda r: (str(r.get("date")), str(r.get("location")), int(r.get("rung") or 0)))
    per_quarter = {}
    for row in rows:
        cell = per_quarter.setdefault(row["activation_quarter"],
                                     {"activation_quarter": row["activation_quarter"],
                                      "amount": 0.0, "count": 0, "brackets": set()})
        cell["amount"] = round(cell["amount"] + (row.get("amount") or 0.0), 2)
        cell["count"] += int(row.get("count") or 0)
        cell["brackets"].add(row.get("bracket"))
    return {"declared": True,
            "what_if": bool(override_bracket),
            "priced_at_bracket": override_bracket,
            "rows": rows,
            "total": round(sum(r.get("amount") or 0.0 for r in rows), 2),
            "by_quarter": [dict(c, brackets=sorted(x for x in c["brackets"] if x))
                           for c in sorted(per_quarter.values(),
                                           key=lambda c: c["activation_quarter"])],
            "brackets": brackets,
            "unmeasured_locations": sorted(set(unmeasured), key=str),
            "unpriced_brackets": [list(p) for p in unpriced],
            "note": NO_BRACKET_RATE_NOTE if unpriced else None,
            "spread_note": _proj.SPREAD_NOTE,
            **kinds}
