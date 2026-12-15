"""HOW FAR A STORE AND A PERSON ARE FROM THEIR OWN TARGET, STATED ONCE (index §COMMCALC-126).

OWNER ASK 2026-12-15: *"…and how many activations away from target accessories and activations"*, of
the store / employee summary report.

★ THIS MODULE SUBTRACTS NOTHING OF ITS OWN ★ — and that is the whole of its design. Every figure it
returns is a DEREFERENCE:

  · a STORE's "to go" is the `need` that `targets_engine.compute_scope` already publishes on every
    targets surface, carried through untouched. Re-deriving it here would be a second answer to a
    question the Daily Targets page already prints, and the first month the two treated a goal of
    zero (or an over-achieved one) differently, the report and the page would disagree in front of
    the reader who was comparing them.
  · a PERSON's "to go" is `targets_engine.rate_to_close` — THE one home for "what is still owed" —
    over the goal `rep_target_breakdown` → `proportional_split` apportioned from their store's
    baseline by their share of its published scheduled hours (§COMMCALC-89/92), and the achieved
    figure the same payload carries.

So nothing here apportions a goal, takes a share, sums hours, decides a unit or performs a
subtraction. The locks in `harness_store_employee_summary.py` §E fail the build if any of those
start to happen here.

★ THE UNIT VOCABULARY IS A REQUIRED ARGUMENT ★ (owner directive 2026-10-30). `units` has NO default:
a caller that has not asked the company which categories it counts, and in what, cannot produce a
gap at all, and a category the company has not declared is REFUSED BY NAME rather than answered in
another company's words. This module names no category.

★ ABSENT IS NOT ZERO ★ (the same directive). A store with no saved goal, and a person whose shifts
were never published so no goal could be apportioned to them, both carry `None` with the reason
stated — never a 0 that reads as "on target" or as "needs nothing".

PURE. Every function takes its data as an argument; there is no I/O in this file.
"""
from app.modules.commcalc import targets_engine as _te
from app.modules.commcalc.calculator import safe_float

#: What one measurement of a scope's gap looks like, so every caller reads the same three keys.
#: `goal` and `achieved` travel BESIDE `need` on purpose: a reader who cannot check the subtraction
#: has to take it on trust, and this figure is the one people argue about.
CELL_KEYS = ("goal", "achieved", "need")

#: The person-level facts carried through from the apportionment, so a blank says WHY it is blank.
PERSON_KEYS = ("basis", "reason", "stores", "scheduled_hours")


def _blank_cell():
    return {k: None for k in CELL_KEYS}


def _goal_or_none(v):
    """A saved goal, or None when there is none to be a gap FROM.

    A stored 0 is not a target of zero — it is the absence of one, which is how
    `targets_engine.attainment_pct` has always read it. Returning 0.0 here would print "0 to go" for
    a store nobody has set a goal for, which reads as on target.
    """
    f = safe_float(v)
    return f if f > 0 else None


def _refuse_undeclared(categories, units, *, what):
    undeclared = sorted(c for c in categories if c not in (units or {}))
    if undeclared:
        raise ValueError(
            "This business has not declared the category " + ", ".join(undeclared) +
            f", so {what} cannot be measured against a target. Declare it on Count Fields, then "
            "reopen this report.")


def _cell_from_scope(m):
    """One scope's {goal, achieved, need} from a targets-summary category block. PURE.

    The block already carries `need`, so it is CARRIED (see the module docstring). This is the one
    reader of that shape in this module, so a store cell and the company cell cannot be built two
    different ways.
    """
    goal = _goal_or_none((m or {}).get("monthly"))
    ach = (m or {}).get("achieved_mtd")
    return {"goal": goal,
            "achieved": (None if ach is None else round(safe_float(ach), 2)),
            "need": (None if goal is None else round(safe_float((m or {}).get("need")), 2))}


def company_needs(summary):
    """{category: {goal, achieved, need}} for the whole selection — the TOTAL row's target cells.

    Dereferenced from `targets_engine.aggregate_stores`, which the targets summary already publishes
    as `collective`: a store's goal summed across the stores that survived the reader's filters. A
    second roll-up here would be a second answer to "what is the company's goal", and the reader can
    see both figures at once — the column adds up to the bottom of it, or the report is wrong.

    `need` is Σ of the stores' own needs: a store already over its target contributes nothing, which
    is "what these stores still collectively owe" rather than a net of the ahead against the behind.
    """
    cats = ((summary or {}).get("collective") or {}).get("categories") or {}
    return {cat: _cell_from_scope(m) for cat, m in cats.items()}


def store_needs(summary):
    """{STORE LABEL (upper): {category: {goal, achieved, need}}} from a targets-summary payload.

    `summary` is the `GET /commcalc/targets/{period}/summary` response — the one endpoint that owns a
    store's baseline and its month-to-date achievement. Its `categories` block ALREADY carries
    `need`, so this function carries it rather than subtracting again (see the module docstring).

    Keyed on the store's display address upper-cased, falling back to its code, because that is the
    spelling the summary report's own rows carry. A payload this cannot read yields {} rather than a
    row of zeros: the report then prints "not measured" and says the targets read failed.
    """
    out = {}
    for st in ((summary or {}).get("stores") or []):
        label = str(st.get("address") or st.get("store_code") or "").strip().upper()
        if not label:
            continue
        cell = out.setdefault(label, {})
        for cat, m in ((st.get("categories") or {}).items()):
            cell[cat] = _cell_from_scope(m)
    return out


def person_needs(people, *, units):
    """{person key: {category: {goal, achieved, need}, basis, reason, stores, scheduled_hours}}.

    `people` is what `router._prod_person_targets` hands over — each person's apportioned goal and
    achieved figure per category, already folded across every store they worked, keyed on the same
    canonical rep key the reports fold on. ★ The fold happens THERE, not here ★: a second copy of
    "which spellings are one person" is the §COMMCALC-76.11 defect, where 84 rows named 40 people.

    THE SUBTRACTION HAPPENS ONCE, AFTER THE PARTS ARE ADDED. A person working two stores holds one
    goal and one achieved figure (summed by the caller), and the gap is taken over that pair — a sum
    of per-store gaps would double-count every store where they are already ahead.
    """
    units = dict(units or {})
    out = {}
    for key, cell in (people or {}).items():
        tg = dict((cell or {}).get("targets") or {})
        ach = dict((cell or {}).get("achieved") or {})
        _refuse_undeclared(set(tg) | set(ach), units, what="a person's progress")
        row = {k: (cell or {}).get(k) for k in PERSON_KEYS}
        for cat in units:
            goal = _goal_or_none(tg.get(cat))
            have = ach.get(cat)
            if goal is None or have is None:
                # No goal to go towards, or no measurement of what was done — either way there is no
                # gap to state, and stating 0 would answer a question nobody could answer.
                c = _blank_cell()
                c["goal"] = goal
                c["achieved"] = (None if have is None else round(safe_float(have), 2))
                row[cat] = c
                continue
            closed = _te.rate_to_close(goal, have, 0)
            row[cat] = {"goal": closed["goal"], "achieved": closed["achieved"],
                        "need": closed["need"]}
        out[key] = row
    return out


def bind_spellings(cells, spellings):
    """Let a row find its cell WHATEVER the feed called the store or the person. PURE.

    `cells` is a `{KEY: cell}` map from this module; `spellings` is `{OTHER SPELLING: KEY}` from the
    platform's own same-store / same-person homes (`statement_filter.store_filter_keys`,
    `router._rep_canon_map`). Every spelling that resolves to a key the map holds is bound to THAT
    SAME cell object, so a report row keyed on the feed's spelling reads the goal belonging to the
    roster's spelling.

    WHY THE BROWSER IS NOT HANDED THE ALIAS MAP INSTEAD: a page that joins two payloads by guessing
    that two strings are one row is the §COMMCALC-76.11 defect (84 rows named 40 people). The bridge
    is server knowledge, so it is applied on the server and the page looks a row up by its own label.

    An existing key is NEVER overwritten — a real measured cell always beats an alias of one.
    """
    out = dict(cells or {})
    for spelling, key in (spellings or {}).items():
        s = str(spelling or "").strip().upper()
        k = str(key or "").strip().upper()
        if not s or s in out:
            continue
        if k in out:
            out[s] = out[k]
    return out


def report(summary, people, *, units, degraded_reason=None):
    """The whole response body the summary report's target columns are drawn from.

    `units` is the company's own declared axis, carried through so the browser can label each column
    in the company's words and in the unit it declared — never in a list this file keeps.
    `degraded_reason` is set when the targets read failed: the columns then say they could not be
    measured, which is a different statement from "nothing to go".
    """
    return {
        "categories": sorted(units or {}),
        "units": dict(units or {}),
        "by_store": store_needs(summary),
        "totals": company_needs(summary),
        "by_employee": person_needs(people, units=units),
        "degraded": bool(degraded_reason),
        "degraded_reason": (str(degraded_reason) if degraded_reason else None),
        # A target is a MONTH's figure. The counts on this report follow the reader's day range; this
        # one cannot, and a column that means two things without saying so is how two surfaces stop
        # reconciling (§CORE-85).
        "basis": "The goal is this month's. 'To go' compares it with the month-to-date achievement, "
                 "so it does not narrow with a day range.",
    }
