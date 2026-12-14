"""THE PAY GOAL SEEK — "I want to take home $X this month; how do I get there?"

OWNER DIRECTIVE 2026-12-14: *"the what if screen is meant for the sales rep see how much commission
they make, if it is not showing it for their commission then make a module for salesmen to simulate
thier numbers based on either how much tehy want ot take home as commission and show them how they
can achieve that, make it creative so they can asses if they want more upgrades or new or byod or
tablet or accessories to meet their target, or whatever makes upt hier comision, if any gets added
to teh commisison it shoud added it too"*.

★ WHY THIS IS AN EXTENSION AND NOT A NEW SCREEN. `/commcalc/whatif` is a MANAGEMENT tool (its nav row
is scoped ['all','market'], so a rep cannot open it at all). The rep-facing surface already exists:
`pay_simulator` — "What would I make?" — which runs the rep's real declared plan through the real
engine. It only ran FORWARDS: units in, dollars out. This module is the SAME declaration and the SAME
engine read BACKWARDS. Two screens answering "what does my plan pay me" is the duplicate defect the
index rules forbid, so there is one module pair and one set of levers.

★ THE ONE RULE THIS MODULE LIVES BY: **IT PRICES NOTHING.** Every dollar it reports came out of the
`pricer` it was handed, which is `pay_simulator.simulate` → `commission_engine.preview`. This module's
own arithmetic is limited to:
  • dividing a dollar GAP by a MEASURED dollars-per-unit to get a count of units, and
  • adding counts together.
It never multiplies a declared rate by a quantity — that is the duplicate formula that keeps quoting
last quarter's rules after a plan changes, and the pay simulator's own docstring already names it as
this feature family's documented failure mode.

★ EVERY ITEM IS THE TENANT'S OWN DECLARATION. A route may only move a lever that
`pay_simulator.build_levers` produced from that tenant's plan rules. There is no list of product kinds
in this file and there must never be one: a tenant that declares a new component (a new carrier
product, a new bonus) gets it in their routes with no code change, and a tenant that declares none is
told so rather than offered another tenant's words (OWNER DIRECTIVE 2026-10-30).

★ A MEASURED UNIT VALUE, NOT A MODELLED ONE. "What is one more of these worth?" is answered by asking
the engine for the rep's month with one more unit on that item alone and subtracting. That captures
the tier multiplier, the qualifier gates and the set-up fee exactly as they really pay, none of which
a rate column knows about. It costs one engine round trip per item, which is why the probe count is
capped and the cap is reported out loud (a request is one rep's month, not a load test).
"""
from __future__ import annotations

# ── budget. One request is one rep's month. ───────────────────────────────────────────────────────
# Items probed for a unit value (one engine round trip each). The most valuable items by the rep's
# own current mix are probed first, so a plan with many rules still answers.
MAX_PROBES = 10
# Routes composed and priced by the engine (one round trip each).
MAX_ROUTES = 5
# One correction pass per route: a composed mix can land short when crossing a tier step changes what
# every unit is worth. We re-price ONCE and then report honestly, rather than iterating to a promise.
MAX_CORRECTIONS = 1
MAX_ENGINE_CALLS = 1 + MAX_PROBES + MAX_ROUTES * (1 + MAX_CORRECTIONS)
# A route never proposes more than this many extra units of one item. Beyond it the honest answer is
# "this target is not reachable on this item alone", which is what the shortfall says.
MAX_ADD_PER_ITEM = 2000


def _f(v, default=0.0):
    try:
        if v is None:
            return default
        return float(v)
    except (TypeError, ValueError):
        return default


def _units(entry):
    return max(0, int(_f((entry or {}).get("units"), 0.0)))


def _pay_of(reply):
    """A pricer answers either a bare number or a dict carrying `pay`. Nothing here recomputes it."""
    if isinstance(reply, dict):
        for k in ("pay", "total", "this_month_total", "total_payout"):
            if k in reply:
                return round(_f(reply.get(k)), 2)
        return 0.0
    return round(_f(reply), 2)


def _deferred_of(reply, key=None):
    """★ WHAT THE ENGINE DEFERRED, if it said so. NOT the same fact as the pay.

    A plan can earn money on a sale and pay it across an instalment schedule rather than at the
    sale. The engine says so per rule, and reporting only the pay turns "earned, paid later" into
    "earned nothing" — the single most misleading thing this screen could tell a rep. Absent, it is
    None, which means UNKNOWN and never 0.00.
    """
    if not isinstance(reply, dict):
        return None, None
    per = reply.get("deferred_by_item")
    if key is not None and isinstance(per, dict) and key in per:
        row = per.get(key) or {}
        return round(_f(row.get("amount")), 2), (row.get("reason") or None)
    if "deferred" in reply:
        return round(_f(reply.get("deferred")), 2), (reply.get("deferred_reason") or None)
    return None, None


def candidates(levers):
    """The items a route may move: the simulatable levers, nothing else, in the plan's own order.

    An item the simulator cannot model is NOT a candidate and is NOT silently dropped — `seek`
    reports it under `excluded` with the lever's own note, so a rep can see that an item of their
    plan is missing from the routes and why."""
    out, excluded = [], []
    for lv in (levers or []):
        if lv.get("simulatable"):
            out.append(lv)
        else:
            excluded.append({"key": lv.get("key"), "label": lv.get("label"),
                             "reason": lv.get("note") or "This item cannot be modelled here yet."})
    return out, excluded


def _probe_order(levers, base_inputs):
    """Which items to spend the probe budget on when a plan has more rules than the budget allows.

    The rep's OWN current mix decides: an item they already sell is one they can sell more of, and it
    is their month we are modelling. Ties keep the plan's declared order, so the answer is stable."""
    def rank(pair):
        i, lv = pair
        cur = (base_inputs or {}).get(lv.get("key")) or lv.get("current") or {}
        return (-_units(cur), i)
    return [lv for _i, lv in sorted(enumerate(levers or []), key=rank)]


def unit_values(levers, base_inputs, pricer, *, baseline=None, budget=MAX_PROBES, calls=None):
    """What ONE more of each item is worth, measured by the engine.

    For each item: price the rep's month with one extra unit of that item and nothing else changed,
    and subtract the baseline. The difference is the engine's own answer, tier and gates included.
    An item whose extra unit pays nothing is reported with a note — never used as a denominator.
    """
    calls = calls if calls is not None else []
    base = {k: dict(v or {}) for k, v in (base_inputs or {}).items()}
    # The baseline reply is kept whole, not reduced to a number: the deferred figures below are a
    # DELTA against it, and a delta needs both ends from the same run.
    base_reply = pricer(base)
    calls.append("baseline")
    if baseline is None:
        baseline = _pay_of(base_reply)
    rows = []
    for lv in _probe_order(levers, base_inputs)[:max(0, int(budget))]:
        key = lv.get("key")
        probe = {k: dict(v) for k, v in base.items()}
        entry = dict(probe.get(key) or {})
        # Carry the item's own per-unit amount through: a percent item priced at $0 each pays nothing
        # no matter how many units are added, and that would read as "this item is worthless".
        if not entry:
            cur = lv.get("current") or {}
            entry = {"units": 0, "amount": _f(cur.get("amount"))}
        entry["units"] = _units(entry) + 1
        probe[key] = entry
        reply = pricer(probe)
        value = round(_pay_of(reply) - _f(baseline), 2)
        calls.append(key)
        # The SAME probe answers a second question: did the engine defer what this unit earned?
        probe_def, probe_reason = _deferred_of(reply, key)
        base_def, _br = _deferred_of(base_reply, key)
        deferred = (round(probe_def - _f(base_def), 2)
                    if probe_def is not None and base_def is not None else None)
        note = None
        if value <= 0:
            if deferred is not None and deferred > 0:
                # ★ EARNED, PAID LATER — the honest sentence, in the engine's own words.
                note = (probe_reason
                        or "This is earned on the sale but paid across your plan's schedule rather "
                           "than at the sale.")
            else:
                note = ("One more of these did not change your pay in this month's engine run, so a "
                        "route cannot use it to close a gap. It is still paid — check its "
                        "conditions.")
                if lv.get("amount_input") and _f(entry.get("amount")) <= 0:
                    note = ("This item pays a percentage, and no price per item is set, so one more "
                            "of them is worth nothing until you enter what it sells for.")
        rows.append({"key": key, "label": lv.get("label"), "unit_value": value,
                     # Its own named figure, beside the pay and never folded into it: this month's
                     # cheque and what a sale is worth over time are two different questions.
                     "deferred_value": deferred,
                     "deferred_reason": probe_reason,
                     "count_unit": lv.get("count_unit") or "units",
                     "payout_kind": lv.get("payout_kind"),
                     "tiered": bool(lv.get("tiered")),
                     "current_units": _units(base.get(key) or lv.get("current") or {}),
                     "measured": True, "note": note})
    return rows, round(_f(baseline), 2), calls


def _usable(unit_rows):
    return [u for u in unit_rows if _f(u.get("unit_value")) > 0]


def _add(base_inputs, adds):
    """base + the route's extra units. Counts only — no amount of money is touched."""
    out = {k: dict(v or {}) for k, v in (base_inputs or {}).items()}
    for key, extra in (adds or {}).items():
        entry = dict(out.get(key) or {"units": 0, "amount": 0.0})
        entry["units"] = _units(entry) + max(0, int(extra))
        out[key] = entry
    return out


def _units_for(gap, unit_value):
    """How many of an item close a dollar gap. The ONE division in this module, and it divides a
    MEASURED dollars-per-unit — never a declared rate."""
    v = _f(unit_value)
    if v <= 0:
        return 0
    n = gap / v
    whole = int(n)
    if n - whole > 1e-9:
        whole += 1                       # a part-sale is not a sale: round UP, never toward the target
    return max(0, min(whole, MAX_ADD_PER_ITEM))


def compose(unit_rows, gap, *, max_routes=MAX_ROUTES):
    """The candidate mixes. Pure counting over MEASURED unit values — no money is produced here.

    The routes are shapes of a CHOICE, which is what makes the screen worth having: the rep can see
    that the same target is reachable by selling fewer of a high-value item or more of an easy one,
    and decide which they would rather do. Every shape is derived; none is named after a product.
    """
    usable = sorted(_usable(unit_rows), key=lambda u: -_f(u["unit_value"]))
    if not usable or gap <= 0:
        return []
    routes = []

    def push(key, title, why, adds):
        adds = {k: int(v) for k, v in (adds or {}).items() if int(v) > 0}
        if not adds:
            return
        mix = tuple(sorted(adds.items()))
        if any(tuple(sorted(r["adds"].items())) == mix for r in routes):
            return
        routes.append({"key": key, "title": title, "why": why, "adds": adds})

    # 1. FEWEST SALES — everything on the item the engine pays most for per unit.
    top = usable[0]
    push("fewest_sales", "The fewest sales",
         f"Everything on {top['label']}, which pays you the most per {top['count_unit'][:-1] if top['count_unit'].endswith('s') else top['count_unit']}.",
         {top["key"]: _units_for(gap, top["unit_value"])})

    # 2. KEEP YOUR MIX — grow what the rep already sells, in the proportions they already sell it.
    #    Their own month is the most achievable shape there is.
    mixed = [u for u in usable if _f(u.get("current_units")) > 0]
    if mixed:
        total_cur = sum(_f(u["current_units"]) for u in mixed)
        per_unit_blend = sum(_f(u["unit_value"]) * _f(u["current_units"]) for u in mixed) / total_cur
        grow = _units_for(gap, per_unit_blend)
        adds, left = {}, grow
        for i, u in enumerate(mixed):
            share = (int(round(grow * _f(u["current_units"]) / total_cur))
                     if i < len(mixed) - 1 else left)
            adds[u["key"]] = max(0, share)
            left -= max(0, share)
        push("keep_my_mix", "More of the same",
             "Your current mix, grown in the same proportions you already sell in.", adds)

    # 3. SPREAD IT — an equal count of every item that pays. The widest shape, for a rep who would
    #    rather add a little everywhere than lean on one thing.
    if len(usable) > 1:
        blend = sum(_f(u["unit_value"]) for u in usable) / len(usable)
        each = _units_for(gap, blend * len(usable))
        if each > 0:
            push("spread", "A little of everything",
                 f"The same number of extra sales on each of your {len(usable)} paying items.",
                 {u["key"]: each for u in usable})

    # 4+. ONE ROUTE PER REMAINING ITEM — "all of it on this one", so the rep can read the real cost of
    #     choosing the item they find easiest to sell. This is where a newly declared component (a new
    #     carrier product, a new bonus) appears on its own with no code change.
    for u in usable[1:]:
        if len(routes) >= max_routes:
            break
        n = _units_for(gap, u["unit_value"])
        push(f"all_on:{u['key']}", f"All on {u['label']}",
             f"{n} more {u['count_unit']} of {u['label']} and nothing else changes.",
             {u["key"]: n})
    return routes[:max_routes]


def seek(levers, base_inputs, target, pricer, *, baseline=None, tier=None, calls=None):
    """THE ONE HOME for "what must I sell to take home $X".

    `pricer(inputs) -> {"pay": …}` must be the real engine (`pay_simulator.simulate`). Returns the
    measured unit values, the composed routes WITH the engine's price for each, and — when a route
    lands short — the shortfall, said plainly.
    """
    calls = calls if calls is not None else []
    want = _f(target, 0.0)
    cands, excluded = candidates(levers)
    out = {
        "ok": False, "target": round(want, 2), "baseline": None, "already_there": False,
        "reached": False, "routes": [], "unit_values": [], "excluded": excluded,
        "probe_budget": MAX_PROBES, "max_engine_calls": MAX_ENGINE_CALLS, "engine_calls": 0,
        "reason": None, "tier": tier,
        "engine": "pay_simulator.simulate → commission_engine.preview (read-only)",
    }
    if want <= 0:
        out["reason"] = ("Enter the amount you want to take home this month and I'll show you the "
                         "ways to get there.")
        return out
    if not cands:
        # NOTHING DECLARED MEANS NOTHING IDENTIFIED. An empty route list with no reason reads as
        # "you are already there", which is the opposite of the truth.
        out["reason"] = ("None of your plan's items can be modelled here yet, so there is no route "
                         "to show. "
                         + ("See the items listed below for why."
                            if excluded else
                            "Your plan has no items that pay on something you sell — ask an admin "
                            "to check it under Commission Plans."))
        return out

    unit_rows, base_pay, calls = unit_values(cands, base_inputs, pricer,
                                             baseline=baseline, calls=calls)
    out["unit_values"] = unit_rows
    out["baseline"] = base_pay
    gap = round(want - base_pay, 2)
    if gap <= 0:
        out.update(ok=True, already_there=True, reached=True, engine_calls=len(calls),
                   reason=(f"You are already at {want:,.2f} for this month — your plan is paying "
                           f"{base_pay:,.2f} on what you have sold so far."))
        return out
    out["gap"] = gap
    if not _usable(unit_rows):
        out["reason"] = ("None of your plan's items changed your pay when one more was added, so "
                         "there is no route to a higher number from here. The notes beside each "
                         "item say why.")
        out["engine_calls"] = len(calls)
        return out

    for route in compose(unit_rows, gap):
        inputs = _add(base_inputs, route["adds"])
        pay = _pay_of(pricer(inputs))
        calls.append(route["key"])
        # ONE correction pass. Crossing a tier step changes what every unit is worth, so a mix that
        # the measured values said was enough can land either side of the target. We scale the mix by
        # the miss and re-price ONCE — then report what the engine said, whatever it said.
        if pay < want and MAX_CORRECTIONS:
            short = want - pay
            gained = pay - base_pay
            if gained > 0:
                factor = 1.0 + (short / gained)
                bumped = {k: min(MAX_ADD_PER_ITEM, max(1, int(-(-v * factor // 1))))
                          for k, v in route["adds"].items()}
                if bumped != route["adds"]:
                    bumped_pay = _pay_of(pricer(_add(base_inputs, bumped)))
                    calls.append(route["key"] + "/2")
                    if bumped_pay > pay:
                        route["adds"], pay = bumped, bumped_pay
        reaches = pay >= want - 0.005
        item_by_key = {u["key"]: u for u in unit_rows}
        route.update({
            "pay": pay,
            "gain": round(pay - base_pay, 2),
            "reaches": bool(reaches),
            # SHORT IS SAID, never rounded away. A rep acts on this number.
            "shortfall": 0.0 if reaches else round(want - pay, 2),
            "total_extra_units": int(sum(route["adds"].values())),
            "items": [{"key": k, "label": (item_by_key.get(k) or {}).get("label") or k,
                       "extra_units": int(v),
                       "count_unit": (item_by_key.get(k) or {}).get("count_unit") or "units",
                       "unit_value": _f((item_by_key.get(k) or {}).get("unit_value")),
                       "from_units": int((item_by_key.get(k) or {}).get("current_units") or 0),
                       "to_units": int((item_by_key.get(k) or {}).get("current_units") or 0) + int(v)}
                      for k, v in route["adds"].items()],
            "inputs": inputs,
        })
        out["routes"].append(route)

    out["routes"].sort(key=lambda r: (not r["reaches"], r["total_extra_units"]))
    out["ok"] = True
    out["reached"] = any(r["reaches"] for r in out["routes"])
    out["engine_calls"] = len(calls)
    if not out["reached"]:
        best = max((r["pay"] for r in out["routes"]), default=base_pay)
        out["reason"] = (f"Nothing in your plan reaches {want:,.2f} this month — the best these "
                         f"routes get to is {best:,.2f}. Lower the target, or ask about an item your "
                         f"plan does not pay on yet.")
    return out
