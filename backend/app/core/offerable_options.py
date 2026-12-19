"""A PICKER OFFERS ONLY WHAT THE CALLER'S BOUND ALREADY REACHES — the one home for narrowing a
report's FILTER OPTIONS to the caller, index §CORE-103.

OWNER REPORT 2026-12-19, verbatim: *"The sales rep on boost are able to see correct action plans and
daily goals I checked suanny and Soumya they were able tonsee all stores and not there targets or
action plan, check and fix"*.

WHAT WAS MEASURED, before anything was written. Running the real resolvers against production as two
self-scoped Boost reps: their report ROWS were correctly narrowed — five stores for the rep whose
December shifts and punches put her at five, one store for the other — and the STORE and MARKET
dropdowns beside those rows offered all 29 house stores and all four markets. So the rows were the
fix of §COMMCALC-121 working exactly as designed, and the pickers were a second, wider answer to the
same question sitting one inch away from them on the screen.

THE CLASS, named rather than the instance (owner directive 2026-09-20). *A pick-list is a statement
about what the caller may reach, so it is bounded by the SAME bound that bounds the rows — and that
narrowing had FIVE private copies, of which exactly ONE was applied.* `GET /core/filter-options`, the
shared option source behind every adopter of `<StandardFilterBar>`, resolves the caller's bound and
hands it to its `managers` list alone (§CORE-86, 2026-12-14) while its `stores`, `markets` and
`reps` lists stay org-wide; the Daily Targets summary narrowed its REP options through
`payout_audience.mine_names` (flagged by §COMMCALC-121's own security pass) and left its store and
market options built from the whole roster; the Accessory Target Allocation plan bounds its store
options and accumulates its market options over the roster BEFORE the bound is applied. One dimension
fixed and its siblings not is the same defect wearing a hat.

NOTHING HERE RE-DERIVES THE NARROWING. `manager_filter.narrow_to_bound` has owned "these keys,
intersected with this bound" since §CORE-86 and is DEREFERENCED, never copied: `bound is None` is
unbounded (an administrator, or RBAC off), and an EMPTY bound is exhaustive and means the caller may
read nothing. That distinction is never a truthiness test, because an empty set is falsy and
`if bound:` reads "you may see nothing" as "nothing was asked" — the pair-shaped trap recorded in
[[bound-and-filter-are-two-facts]].

ONE STORE IS ONE STORE, HOWEVER THIS OPTION SPELLS IT. An option composed by
`core.scope.org_store_options` carries its other spellings in `also_known_as` (§CORE-87), and the
bound carries store CODES and ADDRESSES together (`storeops.router.scope_keyset` widens one to both).
So a store is offerable when ANY of its spellings is in the bound — asking only the display spelling
would hide a store the caller plainly works at because the bound happened to name its code.

A MARKET IS NOT ASKED SEPARATELY. It is offered when a store the caller MAY SEE carries it, derived
from the options that survived rather than filtered on its own — two independent narrowings of one
fact is how a market dropdown comes to offer an area whose every store has been taken away.

PURE and stdlib-only: no I/O, no database, no `app.modules` import. Proven DB-free by
`backend/harness_offerable_options.py`.
"""

from __future__ import annotations

from typing import Iterable, Optional

from app.core.manager_filter import fold_key, narrow_to_bound

__all__ = [
    "store_spellings", "store_is_offerable", "offerable_store_options",
    "offerable_market_options", "offerable_person_options",
]


def store_spellings(option) -> list:
    """Every spelling of the store this option names — its display key plus its `also_known_as`.

    The bound names stores by code AND by address, so an option must be offered its whole identity
    to be judged; judging the display spelling alone is how a store whose bound entry is its code
    disappears from its own picker."""
    if not isinstance(option, dict):
        return []
    out = [option.get("store"), option.get("store_code"), option.get("value"), option.get("label")]
    aka = option.get("also_known_as")
    if isinstance(aka, (list, tuple, set)):
        out.extend(aka)
    return [str(s).strip() for s in out if str(s or "").strip()]


def store_is_offerable(option, bound: Optional[Iterable]) -> bool:
    """Whether this ONE option may be offered. `bound is None` -> yes (unbounded)."""
    if bound is None:
        return True
    spellings = store_spellings(option)
    if not spellings:
        return False          # an option naming no store cannot be shown to be inside the bound
    return bool(narrow_to_bound(spellings, bound))


def offerable_store_options(options: Iterable, bound: Optional[Iterable]) -> list:
    """`options` narrowed to the stores this caller's bound reaches, ORDER AND SHAPE PRESERVED.

    `bound is None` returns the list unchanged (byte-identical for every administrator and every
    tenant with RBAC off). An EMPTY bound returns `[]`, because an empty bound is exhaustive."""
    rows = list(options or [])
    if bound is None:
        return rows
    return [o for o in rows if store_is_offerable(o, bound)]


def offerable_market_options(markets: Iterable, kept_store_options: Iterable,
                             bound: Optional[Iterable]) -> list:
    """The market labels a caller may be offered: those carried by a store they MAY SEE.

    `kept_store_options` is the ALREADY-NARROWED store list (this module's own output), so the two
    dimensions cannot disagree about which stores the caller reaches. `bound is None` returns the
    canonical vocabulary unchanged; an empty bound returns `[]`."""
    labels = [str(m).strip() for m in (markets or []) if str(m or "").strip()]
    if bound is None:
        return labels
    reachable = {fold_key(o.get("market")) for o in (kept_store_options or [])
                 if isinstance(o, dict) and str(o.get("market") or "").strip()}
    return [m for m in labels if fold_key(m) in reachable]


def offerable_person_options(options: Iterable, allowed: Optional[Iterable]) -> list:
    """`options` narrowed to the people this caller may read, ORDER AND SHAPE PRESERVED.

    `allowed is None` -> unbounded. An EMPTY allowed set returns `[]`. Membership is folded, so a
    roster's spelling and a feed's spelling of one name are one person — the same fold the bound
    itself is compared with, never a second one."""
    rows = [o for o in (options or []) if isinstance(o, dict)]
    if allowed is None:
        return rows
    allow = {fold_key(a) for a in (allowed or []) if fold_key(a)}
    out = []
    for o in rows:
        keys = {fold_key(o.get(k)) for k in ("id", "label", "value", "name")
                if str(o.get(k) or "").strip()}
        if keys & allow:
            out.append(o)
    return out
