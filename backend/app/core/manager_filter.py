"""WHICH MANAGER IS THIS ROW UNDER — the one home for the generalized Manager report filter.

OWNER DIRECTIVE 2026-12-14, verbatim: *"i need all sales report under sales report, mtd report,
finance reports to have another filter by dm/ market manager/ regionL MAAGER , SO GEENRALIZED TO
MANAGER AND A SELECTED MANAGER WHEN SELECTED should show all thier emmployees under them, so
logically first search for all reports and then add these to all reports one by one dont leave it
to chance"*.

ONE GENERALIZED SUBJECT, NOT THREE. A district manager, a market manager and a regional manager are
the same question asked at three rungs of one tree, and a filter per title would be per-tenant code
by another name (RULE TWO): a tenant that spells the rung "Area Lead" would get no filter at all.
So the subject of this filter is *a person who has been ASSIGNED responsibility for part of the org
tree*, whatever their title, and the title is only a sublabel the reader sees.

WHAT COVERAGE IS, AND WHAT IT IS NOT
------------------------------------
Coverage comes ONLY from explicit assignment rows (`storeops.org_managers`, resolved by the RPC
`storeops.org_span_for_manager`, index §13), dereferenced through
`storeops.overhead_allocation.coverage_for(..., seed_from_placement=False)` — the existing one home
for that ladder. It is NEVER `storeops.employees.org_unit_id`: that column says where a person is
PLACED, and reading a placement as responsibility put roughly $135,000 a year of ordinary store pay
onto ten stores those people never worked at (index §STOREOPS-11). The same wrong reading here would
put another manager's stores on this manager's report.

The PEOPLE under a manager are `core.scope.reporting_employee_ids` over that store set — home store
UNION where they actually worked — so a borrowed rep is under the manager of the store they covered,
which is the whole reason a narrow assignment is usable at all.

A PICK NARROWS AND CAN NEVER WIDEN
----------------------------------
Every entry this module hands out is INTERSECTED with the caller's own bound before it leaves the
server (`narrow_to_bound`), and a manager whose coverage falls entirely outside that bound is not
offered at all. A bound of `None` means unbounded (an administrator); an EMPTY bound is exhaustive
and means the caller may read nothing — the `bound_markets` pair-shaped trap of
[[bound-and-filter-are-two-facts]], which is why `narrow_to_bound` never reads a bound's truthiness.

NOTHING DECLARED MEANS NOTHING IDENTIFIED. A tenant with no assignment rows gets an EMPTY manager
list and the surface says so; it never falls back to titles, to placements, or to another tenant's
tree (owner directive 2026-10-30).

PURE unless a function's name says otherwise: everything above the I/O banner is stdlib-only and
proven DB-free by `backend/harness_manager_filter.py`.
"""

from __future__ import annotations

from typing import Iterable, Optional

__all__ = [
    "fold_key", "narrow_to_bound", "manager_entry", "manager_entries",
    "unreached_store_keys", "COVERAGE_NONE_NOTE",
]

#: What a surface says when a tenant has named no manager at all. Stated, never implied by a blank
#: dropdown: an empty control reads as "this feature is broken", and the fix is a setup step.
COVERAGE_NONE_NOTE = (
    "No manager assignments exist for this company yet, so there is nobody to filter by. "
    "An administrator assigns managers to org units under Configuration → Org chart."
)


def fold_key(v) -> str:
    """The comparison key for a store spelling or a person's name: trimmed, case-folded.

    Case is folded because `storeops.stores.store_code` and `commcalc.store_mapping.store_address`
    are known to differ in capitalisation for the SAME store, and a bound that fails on
    capitalisation is not a bound (the `b-1115` phantom-store class, index §ACCOUNT-02)."""
    return ("" if v is None else str(v)).strip().lower()


def narrow_to_bound(keys: Iterable, bound: Optional[Iterable]) -> list:
    """`keys` narrowed to `bound`, as a sorted list of the KEYS' own spellings.

    `bound is None`  -> unbounded: every key survives (an administrator).
    `bound` empty    -> EXHAUSTIVE and empty: nothing survives. Deliberately not a truthiness test —
                        "may read nothing" and "no bound at all" are two facts, and collapsing them
                        is exactly how a caller's filter replaces the server's bound.

    Spellings returned are the KEYS', because those are what the report's rows carry; comparison is
    folded. Pure."""
    ks = [str(k).strip() for k in (keys or []) if str(k or "").strip()]
    # Dedupe on the folded key, keeping the first spelling seen, so one store cannot be counted twice.
    seen: dict = {}
    for k in ks:
        seen.setdefault(fold_key(k), k)
    if bound is None:
        return sorted(seen.values(), key=lambda s: s.lower())
    allowed = {fold_key(b) for b in (bound or []) if fold_key(b)}
    return sorted((v for f, v in seen.items() if f in allowed), key=lambda s: s.lower())


def manager_entry(*, employee_id, name=None, title=None, store_keys=(), people=(),
                  people_ids=(), markets=(), store_groups: Optional[Iterable] = None,
                  bound_store_keys: Optional[Iterable] = None) -> dict:
    """ONE manager, as the shared filter bar consumes it.

    `{id, label, sublabel, stores, reps, store_count, rep_count}`. `stores` are every spelling of
    every store they cover that the caller may also see; `reps` are the people under them. Both are
    already narrowed to the caller's bound, so the browser is never handed a key it may not use.

    ★ `store_count` COUNTS PHYSICAL STORES, NEVER SPELLINGS ★. A store reaches this platform under
    both its code and its address (live: 19 house stores arrive as 39 spellings), and a dropdown
    reading "39 stores" for a manager of 19 is a figure the reader will carry away and act on.
    `store_groups` is the spellings grouped per physical store (`core.scope.org_store_options`'s
    `also_known_as`); absent, each key is assumed to be its own store, which is right for a caller
    that has already folded them.

    `label` falls back to the employee id when the roster has no name — an unnamed manager is still
    a real assignment, and dropping them would silently shrink the list. Pure."""
    eid = str(employee_id or "").strip()
    nm = str(name or "").strip()
    groups = [list(g) for g in (store_groups or [])] or [[k] for k in (store_keys or [])]
    stores = narrow_to_bound(store_keys, bound_store_keys)
    # PEOPLE ARE NOT NARROWED BY THE STORE BOUND. A bound is a set of STORES; a person is not a
    # store, and intersecting names against store spellings would empty the set for every caller.
    # The people set is already derived from the bounded store set upstream, so it is bounded by
    # construction — see `manager_coverage` below, which is what feeds it.
    reps = narrow_to_bound(people, None)
    # THE SAME PEOPLE, BY THE IDENTIFIER A REPORT MAY BE KEYED ON. Most reports print a person's
    # NAME, and the names above are what they match. A few are keyed on `employee_id` (the CRM
    # activity report prints that column verbatim), and a NAME compared with an ID matches nothing
    # at all — a control offered on such a report would be silent, which the directive forbids more
    # plainly than it forbids a missing control. The ids cost nothing: `reporting_employee_ids`
    # already returns them and this is the set they came from.
    rep_ids = narrow_to_bound(people_ids, None)
    survived = {fold_key(s) for s in stores}
    # THE MARKETS OF THE STORES THAT SURVIVED THE BOUND, never of the whole span: several reports
    # are market-grained (they carry a market column and no store column), and judging a market cell
    # against store spellings would empty every one of them. Markets are derived from the bounded
    # store set upstream, so this cannot name a market the caller may not read.
    mkts = narrow_to_bound(markets, None)
    return {
        "id": eid,
        "label": nm or eid,
        "sublabel": str(title or "").strip(),
        "stores": stores,
        "reps": reps,
        "rep_ids": rep_ids,
        "markets": mkts,
        # One physical store, counted once, however many ways the tenant spells it.
        "store_count": sum(1 for g in groups if any(fold_key(k) in survived for k in g)),
        "rep_count": len(reps),
        "market_count": len(mkts),
    }


def manager_entries(rows: Iterable[dict], *, bound_store_keys: Optional[Iterable] = None) -> list:
    """Every assigned manager, bounded, ordered by the label the reader sees.

    `rows` are already-read assignment facts: `{employee_id, name, title, stores, people}`. A
    manager whose coverage is entirely OUTSIDE the caller's bound is DROPPED — offering them would
    disclose that the person manages something, and picking them would produce an empty report the
    reader cannot explain. A manager with no coverage at all is dropped for the same reason, and the
    gap is reported separately by `unreached_store_keys` rather than hidden. Pure."""
    out = []
    for r in rows or []:
        e = manager_entry(
            employee_id=(r or {}).get("employee_id"),
            name=(r or {}).get("name"),
            title=(r or {}).get("title"),
            store_keys=(r or {}).get("stores") or (),
            store_groups=(r or {}).get("store_groups"),
            markets=(r or {}).get("markets") or (),
            people=(r or {}).get("people") or (),
            people_ids=(r or {}).get("people_ids") or (),
            bound_store_keys=bound_store_keys,
        )
        if not e["id"]:
            continue
        if not e["stores"] and not e["reps"]:
            continue
        out.append(e)
    out.sort(key=lambda e: (e["label"].lower(), e["id"]))
    return out


def unreached_store_keys(entries: Iterable[dict], all_store_keys: Iterable) -> list:
    """Stores NO manager's assignment reaches, in the roster's own spelling.

    A gap in the org tree, not a bug — live on 2026-12-14 the house org's nine Pennsylvania stores
    carried no org unit, so no span reached them. It is REPORTED so a reader can see why picking
    every manager still does not account for the company, and so nobody "fixes" it in code. Pure."""
    covered = {fold_key(s) for e in (entries or []) for s in (e.get("stores") or [])}
    seen: dict = {}
    for k in (all_store_keys or []):
        s = str(k or "").strip()
        if s and fold_key(s) not in covered:
            seen.setdefault(fold_key(s), s)
    return sorted(seen.values(), key=lambda s: s.lower())


# ═══════════════════════════════════════════════════════════════════════════════════════════════
# I/O — everything below reads the database. Nothing above this banner does.
# ═══════════════════════════════════════════════════════════════════════════════════════════════

def _expand_declared_spellings(names: Iterable, aliases: dict) -> list:
    """Every DECLARED spelling of each of these people, in the spelling each was first seen in.

    `aliases` is `{alias_UPPER: canonical}` — the one home `money_path_inputs.rep_canon_map`
    returns. Grouping is `core.person_identity.declared_identities`, which walks the whole CHAIN of
    declarations rather than one hop, because production's alias rows disagree about which spelling
    is canonical and one hop then answers two different things for one person (§CORE-33.5b).

    It GROUPS and never splits: two names a human never linked stay two people however their letters
    fall. So this can widen a manager's people only by spellings somebody DECLARED to be that same
    person — never by a second person. Degrades to the names it was given."""
    given = [str(n).strip() for n in (names or []) if str(n or "").strip()]
    if not given:
        return []
    try:
        from app.modules.core import person_identity as _pi
    except Exception as e:                                      # pragma: no cover - import guard
        print(f"WARN manager_filter person_identity unavailable: {e}")
        return given
    links = {str(k).strip().upper(): str(v).strip()
             for k, v in (aliases or {}).items() if str(k or "").strip()}
    universe = list(given) + list(links.keys()) + list(links.values())
    # The spelling each UPPER form was first seen in, so a selection still matches a picker option.
    display: dict = {}
    for n in universe:
        display.setdefault(str(n).strip().upper(), str(n).strip())
    try:
        groups = _pi.declared_identities(universe, links) or {}
    except Exception as e:                                      # pragma: no cover - fold guard
        print(f"WARN manager_filter declared_identities failed: {e}")
        return given
    mine = {groups.get(n.upper()) for n in given}
    mine.discard(None)
    out = [display.get(nm, nm) for nm, ident in groups.items() if ident in mine]
    return narrow_to_bound(out + given, None)


def manager_coverage(client, org_id: str, *, bound_store_keys: Optional[Iterable] = None,
                     since: str = None, until: str = None) -> dict:
    """`{"managers": [...], "unreached_stores": [...], "note": str}` for one org.

    DEREFERENCES, NEVER RE-DERIVES:
      * who is assigned to what  -> `storeops.overhead_allocation.org_coverage_context` +
        `coverage_for(..., seed_from_placement=False)` (RPC `org_span_for_manager`, index §13)
      * who works under those stores -> `core.scope.reporting_employee_ids`
      * every spelling of one store  -> `core.scope.org_store_options` (`also_known_as`), because a
        report row may carry the address where the roster carries the code
        ([[one-store-vocabulary-every-report]]).

    Best-effort per source, exactly like `GET /core/filter-options` around it: a missing table or an
    unapplied migration degrades THAT half to empty and never 500s a working report. An empty
    manager list is an honest answer; a wrong one is not."""
    managers: list = []
    roster_keys: list = []
    try:
        so = client.schema("storeops")
        emps = (so.table("employees").select("employee_id,name,role,is_active")
                .eq("org_id", org_id).limit(20000).execute().data) or []
    except Exception as e:                                      # pragma: no cover - I/O guard
        print(f"WARN manager_filter employees read failed: {e}")
        emps = []
    try:
        assigned = {str((r or {}).get("employee_id") or "").strip()
                    for r in ((client.schema("storeops").table("org_managers")
                               .select("employee_id").eq("org_id", org_id)
                               .limit(20000).execute().data) or [])}
        assigned.discard("")
    except Exception as e:                                      # pragma: no cover - I/O guard
        print(f"WARN manager_filter org_managers read failed: {e}")
        assigned = set()

    # Every spelling of every store, so a manager's span (which speaks store_code) also carries the
    # ADDRESS a report row is keyed on, and the MARKET each spelling sits in, for the reports that
    # are market-grained. Both through `core.scope`'s canonical union — never off `stores.market`
    # alone, which cannot name the market of a store that lives only in `store_mapping` (§13a).
    spellings: dict = {}
    market_of: dict = {}
    try:
        from app.core import scope as _scope
        for o in (_scope.org_store_options(client, org_id) or []):
            group = [o.get("store")] + list(o.get("also_known_as") or [])
            group = [str(g).strip() for g in group if str(g or "").strip()]
            mkt = str(o.get("market") or "").strip()
            for g in group:
                spellings.setdefault(fold_key(g), group)
                if mkt:
                    market_of.setdefault(fold_key(g), mkt)
            roster_keys.extend(group)
    except Exception as e:                                      # pragma: no cover - I/O guard
        print(f"WARN manager_filter store vocabulary read failed: {e}")

    # The declared same-person links, read ONCE for the org (not once per manager).
    aliases: dict = {}
    try:
        from app.modules.commcalc import money_path_inputs as _mpi
        aliases = _mpi.rep_canon_map(client, org_id) or {}
    except Exception as e:                                      # pragma: no cover - I/O guard
        print(f"WARN manager_filter alias map read failed: {e}")

    if assigned:
        try:
            from app.modules.storeops import overhead_allocation as _oa
            from app.core import scope as _scope
            cfg = _oa.resolve_config(None)
            ctx = _oa.org_coverage_context(client, org_id, cfg)
            for e in emps:
                eid = str(e.get("employee_id") or "").strip()
                if eid not in assigned:
                    continue
                codes, _how = _oa.coverage_for(ctx, e, cfg, client=client, org_id=org_id,
                                               seed_from_placement=False)
                keys: list = []
                groups: list = []
                seen_group: set = set()
                for c in codes or []:
                    group = spellings.get(fold_key(c)) or [c]
                    keys.extend(group)
                    # One physical store contributes ONE group, even when its own code and its
                    # address both appear in the span — otherwise the count double-counts it.
                    gk = tuple(sorted(fold_key(g) for g in group))
                    if gk not in seen_group:
                        seen_group.add(gk)
                        groups.append(group)
                bounded = narrow_to_bound(keys, bound_store_keys)
                people: list = []
                people_ids: list = []
                if bounded:
                    try:
                        # `core.scope.in_keyset` compares `_up(v)`, so a keyset is UPPER-CASED —
                        # handing it folded keys would match nothing and silently empty the set.
                        ids = _scope.reporting_employee_ids(
                            client, org_id, {str(k).strip().upper() for k in bounded},
                            since=since, until=until) or set()
                    except Exception as ex:                     # pragma: no cover - I/O guard
                        print(f"WARN manager_filter people read failed: {ex}")
                        ids = set()
                    by_id = {str(x.get("employee_id") or "").strip(): (x.get("name") or "").strip()
                             for x in emps}
                    people = [by_id.get(str(i), "") for i in ids]
                    people = [p for p in people if p]
                    # EVERY SPELLING OF ONE PERSON, or the filter drops their rows. Commission and
                    # sales rows accrue under the FEED's spelling of a name, not the roster's
                    # ([[alias-table-state-2026-11-29]]), so a manager's people must carry the
                    # declared aliases too. One home for "has somebody SAID these are the same
                    # person": `core.person_identity.declared_identities`, chain-walked, over the
                    # one home for the links themselves (`money_path_inputs.rep_canon_map`).
                    people = _expand_declared_spellings(people, aliases)
                    # The ids BEHIND those people, kept beside the names for the reports keyed on
                    # `employee_id`. Not expanded: an alias is a spelling of a NAME, and an id has
                    # exactly one spelling.
                    people_ids = sorted(str(i).strip() for i in ids if str(i or "").strip())
                mkts = sorted({market_of.get(fold_key(k)) for k in bounded
                               if market_of.get(fold_key(k))})
                managers.append({"employee_id": eid, "name": e.get("name"),
                                 "title": e.get("role"), "stores": keys,
                                 "store_groups": groups, "markets": mkts, "people": people,
                                 "people_ids": people_ids})
        except Exception as e:                                  # pragma: no cover - I/O guard
            print(f"WARN manager_filter coverage read failed: {e}")

    entries = manager_entries(managers, bound_store_keys=bound_store_keys)
    return {
        "managers": entries,
        "unreached_stores": unreached_store_keys(
            entries, narrow_to_bound(roster_keys, bound_store_keys)),
        "note": "" if entries else COVERAGE_NONE_NOTE,
    }
