"""A TARGET IS PROPORTIONAL TO THE HOURS THE PERSON IS SCHEDULED — and the parts FOOT (§COMMCALC-89).

OWNER (the owner, 2026-12-02), verbatim: *"we have to create the employe targets in teh system based on
how many hours theya re schduled for a person with 30 hours cannot ahve the same target as the one
with 100 hours, the system was orriginally built around it and that is the USp for this platform and
we need ot keep it that way."*

He is right that the platform was built around it, and the arithmetic has been there since §CORE-17.3:
*"exactly one piece of arithmetic in the engine and it is monthly, spread over the scope's scheduled
hours"*. What was missing is this module: THE one place that turns a set of proportions into parts
that ADD BACK UP, and the one place that says a proportion could not be measured at all.

★ TWO FACTS, ONE HOME EACH ★

1. **PARTS THAT FOOT.** Proportional shares rounded independently do not sum to the whole. Measured
   live 2026-12-02 on LuxeLink's October targets, the per-rep accessory goals at Narragansett summed
   to $1,689.99 against a $1,690.00 store goal — a cent, which is cosmetic — and that is the SMALL
   half. `largest_remainder` (whole units) and `largest_remainder_cents` (money) take the floor of
   each exact share and hand the residue to the largest fractional remainders, so the parts always
   foot. The whole-unit rule already existed, privately, inside `accessory_order_plan`; it is MOVED
   here and dereferenced rather than copied, because a second copy of a footing rule is a second
   answer to "do these add up".

2. **A PROPORTION THAT COULD NOT BE MEASURED IS NOT A PROPORTION OF ZERO.** This is the §COMMCALC-87.4
   refusal, in the second place it bites. A rep with no row in the schedule has an UNKNOWN share of
   their store's goal, and apportioning the goal by a share of 0.0 hands them a target of $0 — which
   reads as "you have no goal to hit" rather than as "nobody recorded your hours". Twelve of
   LuxeLink's 35 October reps are in exactly that state and nine of them sold boxes. So `share_of`
   answers with a BASIS, drawn from `plan_productivity`'s own vocabulary rather than a second set of
   words, and a share it could not measure is None — never 0.0.

★ WHY THE SHARE IS CONCRETE HOURS AND THE SPREAD IS PROJECTED HOURS ★ — the defect this module
exists to fix, measured before it was written. `targets_engine.project_future_hours` fills a scope's
not-yet-scheduled days from its own weekday pattern, which is right for deciding WHICH DAYS a monthly
goal lands on. It was being applied INDEPENDENTLY to the rep's calendar and to the store's to decide
HOW MUCH of the goal is the rep's — and those two projections do not add up. A STORE has a concrete
shift on nearly every day, so it projects almost nothing; an individual REP works some days, so the
projector fills every matching weekday to month end. Each rep's numerator grows while the store's
denominator does not. Measured on LuxeLink, as at 15 October:

    store        Σ(rep share), concrete    Σ(rep share), projected
    Diversey              1.0000                   1.5756
    Grand                 1.0000                   1.5510
    957                   1.0000                   1.0414

So mid-month the reps of one store were collectively targeted at **158% of their store's own goal**,
and nobody could see it because nobody adds the rep targets up. CONCRETE hours sum to the store's
concrete hours exactly, in every store and at every date — which is why the SHARE is taken on them,
and projection stays where it belongs: on the per-day spread inside `compute_scope`.

PURE. Every function takes its data as an argument.

Proof: `backend/harness_employee_target_share.py`. Lock: the same file's §L checks.
"""
from app.modules.commcalc import plan_productivity as PP

#: The bases a share can carry. Drawn from `plan_productivity` rather than restated, because "we
#: could not measure this person" is ONE fact across the commission ladder and the target ladder, and
#: two vocabularies for it would eventually disagree about which reps are in it.
MEASURED = PP.MEASURED
#: The SCOPE has no scheduled hours at all, so there is nothing to apportion a share OF.
NOT_MEASURED_NO_DENOMINATOR = PP.NOT_MEASURED_NO_DENOMINATOR
#: This PERSON has no row in the scope's schedule, so their own share is unknown. Distinct from a
#: person scheduled zero hours, which IS a measurement and gives a share of 0.0 — the schedule
#: records a day for them and it is empty.
NOT_MEASURED_NO_PERSON_HOURS = "not_measured_no_person_hours"

MEASURING_BASES = (MEASURED,)

REASONS = dict(PP.REASONS)
REASONS[NOT_MEASURED_NO_PERSON_HOURS] = (
    "This person has no shift on the published schedule for this period, so the share of the goal "
    "that is theirs could not be measured and no target was set for them. They were not given the "
    "whole store's goal and they were not given a goal of zero. Publish their shifts, then reopen "
    "this page.")
REASONS[NOT_MEASURED_NO_DENOMINATOR] = (
    "No scheduled hours were published for this scope this period, so a goal cannot be divided "
    "between the people working it. Nothing was estimated in its place.")


def basis_is_measured(basis):
    """True only for a basis the ALLOWLIST names — the §66 posture, same as the pay path's."""
    return basis in MEASURING_BASES


def _f(v, default=0.0):
    return PP._f(v, default)


# ── THE SHARE ─────────────────────────────────────────────────────────────────────────────────────
def share_of(person_hours, scope_hours):
    """`{share, basis, reason, person_hours, scope_hours}` — ONE person's share of ONE scope. PURE.

    `person_hours` is None when the schedule holds NO row for them (unknown) and 0.0 when it holds a
    row that is empty (a measured zero). The caller must preserve that distinction, which is why
    `targets_engine.scope_hours_by_day` returning `{}` rather than `{day: 0.0}` is load-bearing.

    `share` is None on every non-measuring basis. It is never 0.0 as a stand-in for "unknown": a
    person genuinely scheduled nothing and a person the schedule forgot are different facts, and a
    reader must be able to tell them apart from the row alone.
    """
    def out(basis, share=None):
        return {"share": share, "basis": basis, "reason": REASONS[basis],
                "person_hours": person_hours, "scope_hours": scope_hours}

    den = PP._num_or_none(scope_hours)
    if den is None or den <= 0:
        return out(NOT_MEASURED_NO_DENOMINATOR)
    num = PP._num_or_none(person_hours)
    if num is None:
        return out(NOT_MEASURED_NO_PERSON_HOURS)
    return out(MEASURED, share=(num / den))


def shares_for_scope(hours_by_person, scope_hours):
    """`{person: share_of(...)}` for a whole scope, plus the roll-up. PURE.

    `{"shares": {...}, "measured": n, "unmeasured": [...], "share_total": x, "basis": …}`.

    `share_total` is REPORTED rather than assumed to be 1.0, because the defect this module was
    written for made it 1.58 and nothing said so. A caller that cares (every caller apportioning
    money) asserts on it; `harness_employee_target_share.py` asserts it for every live store shape.
    """
    out, unmeasured, total, measured = {}, [], 0.0, 0
    for person, hrs in sorted((hours_by_person or {}).items()):
        s = share_of(hrs, scope_hours)
        out[person] = s
        if basis_is_measured(s["basis"]):
            measured += 1
            total += s["share"]
        else:
            unmeasured.append({"person": person, "basis": s["basis"], "reason": s["reason"],
                               "person_hours": hrs})
    return {"shares": out, "measured": measured, "unmeasured": unmeasured,
            "share_total": round(total, 10),
            "basis": (MEASURED if measured else NOT_MEASURED_NO_DENOMINATOR)}


# ── PARTS THAT FOOT ───────────────────────────────────────────────────────────────────────────────
def largest_remainder(total, shares):
    """`total` WHOLE units split by `shares` so the parts SUM TO `total`. PURE.

    Moved here from `accessory_order_plan._largest_remainder` (which now dereferences it) so that
    "do these parts add up" has one answer. The floor of each exact share is taken first and the
    residue handed to the largest fractional remainders.
    """
    if not shares:
        return []
    exact = [total * s for s in shares]
    base = [int(e) for e in exact]
    residue = total - sum(base)
    order = sorted(range(len(shares)), key=lambda i: (-(exact[i] - base[i]), -shares[i], i))
    for i in range(residue):
        base[order[i % len(order)]] += 1
    return base


def largest_remainder_cents(total, shares):
    """`total` DOLLARS split by `shares` so the parts sum to `total` TO THE CENT. PURE.

    The money sibling. Rounding each share's dollars independently is what left LuxeLink's
    Narragansett rep goals a cent short of the store's $1,690.00; at a hundred stores and twelve
    months that is the kind of discrepancy somebody has to chase. Works in integer cents so the
    footing is exact rather than nearly exact.
    """
    if not shares:
        return []
    cents = int(round(_f(total) * 100))
    neg = cents < 0
    parts = largest_remainder(abs(cents), list(shares))
    return [round((-p if neg else p) / 100.0, 2) for p in parts]


def apportion(amount_by_key, shares_by_person, *, whole_units=()):
    """`{person: {key: part}}` — a scope's goals divided so each goal's parts FOOT. PURE.

    `shares_by_person` is {person: share} for the MEASURED people only; an unmeasured person is not
    given a part at all, because a part of zero is the silent cut this module exists to refuse.

    `whole_units` names the goals counted in whole things (activations, boxes) rather than money, so
    a rep is asked for 4 activations and not 4.14 — and the whole-unit rule still foots.

    ⚠ THE PARTS FOOT TO THE MEASURED SHARE OF THE GOAL, NOT TO THE WHOLE GOAL, whenever somebody
    could not be measured. That is deliberate and it is the honest arithmetic: handing the absent
    person's slice to the people who WERE measured would raise their targets because a third party's
    schedule was not published. The shortfall is reported by `shares_for_scope`, not absorbed.
    """
    people = [p for p, s in sorted((shares_by_person or {}).items()) if s is not None]
    if not people:
        return {}
    shares = [float(shares_by_person[p]) for p in people]
    out = {p: {} for p in people}
    for key, amount in sorted((amount_by_key or {}).items()):
        amt = _f(amount)
        if key in set(whole_units or ()):
            # A whole-unit goal is apportioned over the TOTAL share so the parts foot to the units
            # the measured people collectively owe, then handed out by largest remainder.
            owed = int(round(amt * sum(shares)))
            rel = [s / sum(shares) for s in shares] if sum(shares) else shares
            parts = largest_remainder(owed, rel)
        else:
            parts = largest_remainder_cents(amt * sum(shares),
                                            [s / sum(shares) for s in shares] if sum(shares)
                                            else shares)
        for p, part in zip(people, parts):
            out[p][key] = part
    return out
