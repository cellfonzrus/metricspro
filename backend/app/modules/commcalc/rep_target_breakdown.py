"""EVERY REP WORKING A SCOPE, BESIDE THE SCOPE'S OWN BASELINE GOAL (§COMMCALC-92).

OWNER (the owner, 2026-12-03), verbatim: *"under daily targets, when the targets are exported for the
store level there should be an option to export the target for all reps working in the market or
company or the store to dsiaplay with the store or the company targets whichever is the baseline,
make this as apriorotytuy"*.

★ THIS MODULE COMPUTES NEITHER THE SHARE NOR THE FOOTING ★ — both already have a home.
`commcalc/proportional_split` owns "what fraction of this scope's scheduled hours is this person's"
(on CONCRETE hours, with a BASIS, §COMMCALC-89) and "do these parts add up" (`largest_remainder` /
`largest_remainder_cents`). A second copy of either would be the duplicate defect the house rules
forbid, and on this surface it would be visible: the whole point of printing rep goals BESIDE the
baseline they divide is that the reader adds the column up.

What this module adds is the two facts those functions do not answer:

1. **WHICH PEOPLE a scope's goal is divided between, and what the absent ones cost.** A rep whose
   shifts were never published is not in the numerator AND not in the denominator — the store's
   concrete hours are the hours it actually published — so the measured reps' shares still sum to 1
   and the baseline is fully apportioned between them. Nobody's goal was raised to cover the
   absence; there was no slice to raise it by. What the absence costs is VISIBILITY, so the person
   is carried with a NULL goal, a basis and a reason, and named on the block. `unapportioned` is the
   part of the baseline no measured person holds — non-zero when a scope published no hours at all,
   or published hours under no name this caller handed over.

2. **THE SCOPE ROLL-UP.** A market's or the company's baseline is the SUM OF ITS STORES' OWN
   baselines, and the rep goals under it are the same rep rows re-grouped — never re-derived. So the
   column adds up to the figure at the bottom at every scope, which is what "whichever is the
   baseline" asks for. A store with no saved goal is SHOWN, carries no figure, and contributes
   nothing (§CORE-17.3m: a row with no provenance states no number).

★ THE UNIT VOCABULARY IS A REQUIRED ARGUMENT ★ (the 2026-10-30 directive). `units` has NO default:
a caller that has not asked the org which categories it counts, and in what, cannot produce a
breakdown at all, and a category the org has not declared is REFUSED by name rather than apportioned
in another tenant's words. The module names no category of its own.

PURE. Every function takes its data as an argument.

Proof + lock: `backend/harness_rep_target_breakdown.py`.
"""
from app.modules.commcalc import proportional_split as _prop_split

#: The unit word that means "whole things" rather than money. Asked of `targets_engine.target_units`
#: by every caller; restated here only as the value to compare against, never as a category list.
COUNT_UNIT = "count"


def _whole_unit_keys(monthly, units):
    return tuple(sorted(k for k in (monthly or {}) if units.get(k) == COUNT_UNIT))


def store_block(*, store_code, label, market, monthly, hours_by_rep, units,
                store_hours=None, has_target_row=True, extra_by_rep=None):
    """ONE store's baseline and the goal of every person working it. PURE.

    `monthly`      {category: goal} — the store's own saved monthly goals, in the tenant's own
                   vocabulary. `{}` for a store with no saved row: it is listed and carries nothing.
    `hours_by_rep` {person: hours} — `None` hours where the schedule holds NO row for that person
                   (unknown), `0.0` where it holds an empty one (a measured zero). That distinction
                   is load-bearing and `targets_engine.scope_hours_by_day` preserves it by returning
                   `{}` rather than `{day: 0.0}`.
    `units`        {category: 'count' | 'dollars'} — REQUIRED, the tenant's own declared axis.
    `store_hours`  the scope's total concrete hours. Defaults to the sum of the measured people's
                   hours; pass the store's own figure when the schedule may hold hours under a name
                   the caller did not hand over, so the gap is REPORTED as `unapportioned` instead of
                   silently inflating everybody's share.
    `extra_by_rep` {person: {…}} merged onto that person's row (achieved figures, conversion). Never
                   read by this module.
    """
    units = dict(units or {})
    monthly = {k: v for k, v in (monthly or {}).items()}
    undeclared = sorted(k for k in monthly if k not in units)
    if undeclared:
        raise ValueError(
            "This business has not declared the category " + ", ".join(undeclared) +
            ", so the unit it is counted in is unknown and no rep goal can be derived from it. "
            "Declare it on Count Fields, then reopen this report.")

    hours_by_rep = dict(hours_by_rep or {})
    measured_hours = [h for h in hours_by_rep.values() if h is not None]
    den = store_hours if store_hours is not None else (sum(measured_hours) if measured_hours else 0.0)

    # THE SHARE AND ITS BASIS — asked of the one home, per person, so this block and the Daily
    # Targets drill-down cannot show one rep two different fractions of the same store.
    spread = _prop_split.shares_for_scope(hours_by_rep, den)
    shares = {p: s["share"] for p, s in spread["shares"].items()}

    # THE PARTS THAT FOOT — also the one home. `apportion` takes only the measured people.
    parts = _prop_split.apportion(monthly, shares,
                                  whole_units=_whole_unit_keys(monthly, units))

    reps = []
    for person in sorted(hours_by_rep):
        s = spread["shares"][person]
        got = parts.get(person) or {}
        reps.append({
            "rep": person,
            # FULL PRECISION, as the share that was actually apportioned — a surface rounds for
            # display. Rounding it here would print a fraction that does not reproduce the goal
            # beside it, which on this report is the one thing a reader checks.
            "share": s["share"],
            "basis": s["basis"],
            "reason": s["reason"],
            "scheduled_hours": s["person_hours"],
            # A goal per declared category, or None for a person whose share could not be measured.
            # None is NOT 0.0 — a goal of zero reads as "you have nothing to hit" and that is how
            # this class hides (§COMMCALC-89.3).
            "targets": {k: (got[k] if k in got else None) for k in sorted(monthly)},
            **((extra_by_rep or {}).get(person) or {}),
        })

    apportioned = {k: _sum_parts(reps, k, units) for k in sorted(monthly)}
    unapportioned = {k: _residual(monthly[k], apportioned[k], units.get(k)) for k in sorted(monthly)}
    return {
        "store_code": store_code, "label": label, "market": market,
        "has_target_row": bool(has_target_row),
        "baseline": {k: monthly[k] for k in sorted(monthly)},
        "reps": reps,
        "apportioned": apportioned,
        "unapportioned": unapportioned,
        "share_total": spread["share_total"],
        "basis": spread["basis"],
        "measured": spread["measured"],
        "unmeasured": spread["unmeasured"],
        # TRUE only when every penny and every whole unit of the baseline is held by somebody. A
        # block that does not foot says so rather than letting the reader discover it by adding up.
        "foots": bool(monthly) and all(v == 0 for v in unapportioned.values()),
        "scheduled_hours": den,
    }


def _sum_parts(reps, key, units):
    total = sum(r["targets"][key] for r in reps if r["targets"].get(key) is not None)
    return int(total) if units.get(key) == COUNT_UNIT else round(total, 2)


def _residual(goal, held, unit):
    diff = (goal or 0) - (held or 0)
    return int(round(diff)) if unit == COUNT_UNIT else round(diff, 2)


def rollup(blocks, *, scope, units, group=""):
    """ONE scope's baseline, the rep goals under it, and what it could not measure. PURE.

    The baseline is the SUM of the blocks' own baselines and the rep total is the SUM of their own
    rep rows: nothing is re-derived from hours here, so a market or company figure can never
    disagree with the store figures printed above it.
    """
    units = dict(units or {})
    keys = sorted({k for b in blocks for k in (b.get("baseline") or {})})
    baseline, rep_total = {}, {}
    for k in keys:
        baseline[k] = _round_for(sum((b.get("baseline") or {}).get(k, 0) for b in blocks), units.get(k))
        rep_total[k] = _round_for(sum((b.get("apportioned") or {}).get(k, 0) for b in blocks),
                                  units.get(k))
    unapportioned = {k: _residual(baseline[k], rep_total[k], units.get(k)) for k in keys}
    unmeasured = []
    for b in blocks:
        for u in (b.get("unmeasured") or []):
            unmeasured.append({**u, "store_code": b.get("store_code"), "store": b.get("label")})
    return {
        "scope": scope, "group": group,
        "stores": [b.get("label") or b.get("store_code") for b in blocks],
        "store_count": len(blocks),
        "rep_count": sum(len(b.get("reps") or []) for b in blocks),
        "baseline": baseline, "rep_total": rep_total, "unapportioned": unapportioned,
        "unmeasured": sorted(unmeasured, key=lambda u: (str(u.get("store") or ""),
                                                        str(u.get("person") or ""))),
        # A store with no saved goal is NAMED here rather than counted as a zero, because "nobody
        # set a target" and "the target is zero" are different facts and only one of them is a
        # management problem (§CORE-17.3m).
        "stores_without_goal": sorted(b.get("label") or b.get("store_code") for b in blocks
                                      if not b.get("has_target_row")),
        "foots": bool(keys) and all(v == 0 for v in unapportioned.values()),
    }


def _round_for(v, unit):
    return int(round(v)) if unit == COUNT_UNIT else round(v, 2)


def rollup_by_market(blocks, *, units):
    """One roll-up per market, in market order. Every market's baseline adds back up to the
    company's, because both are sums of the same store blocks."""
    groups = {}
    for b in blocks:
        groups.setdefault(str(b.get("market") or ""), []).append(b)
    return [rollup(groups[m], scope="market", units=units, group=m) for m in sorted(groups)]
