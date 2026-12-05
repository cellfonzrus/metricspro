"""WHO IS ASSESSED ON REP KPIs — one home (owner ruling 2026-12-05, index §COMMCALC-100).

Owner, 2026-12-05: *"Non selling manager is not assessed on kpi"*, having first said of the district
manager whose Carrier App % read 250%: *"disregard ismail as he is teh dm he might not have sold
anything but added the app"*.

THE QUESTION THIS MODULE OWNS, and the reason it is not seven private answers: **is this person
assessed on the rep KPI scorecard at all?** Six surfaces make a judgement about a person's KPI
performance — the failing-KPI report, the coaching card, the targets action plan, the HR KPI letter,
the rep's own commission screen and the productivity standards — and each of them folds a count, an
average or a "needs improvement" verdict. Before this, every one of them answered *everybody who has
a calculated commission row is assessed*, which is not a declaration anybody made: it is what falls
out of reading `rep_commissions`. A manager who adds apps at doors where he does not sell therefore
appeared in all six, at 250%, dragging every average he was folded into.

★ WHAT THIS DELIBERATELY DOES NOT TOUCH ★ **Pay.** The owner chose "reports only, pay unchanged"
on 2026-12-05, so the engine's KPI tier is left exactly as it is and `calc_rep_commissions` does not
import this module. An exempt person keeps the tier they already have, their stored `kpi_values` stay
written, and no period is re-scored. That is a POLICY choice and the one place to change it later;
the lock has a section that fails the build if a money path starts dereferencing this instead.

★ SILENCE IS ASSESSED ★ `ASSESSED_DEFAULT` is True, and a roster that declares nothing — including a
tenant whose `storeops.employees` has no `kpi_assessed` column yet — exempts nobody. The feature can
only ever take people OUT of a report, never add them, so a tenant that never touches it reads
exactly what it read before.

★ A DECLARATION THAT MATCHED NOBODY IS REPORTED, NEVER DROPPED ★ The roster spells a person however
HR typed them ("Ismail"), the KPI surfaces know them as the pay row spells them ("Ismail Khan"), and
on the house org 46 of 60 roster rows carry no POS login at all. So the two sides are bridged through
the ONE home for "has somebody SAID these are the same person" —
`core.person_identity.declared_identities`, chain-walked (§CORE-33.5b) — and a declaration that
reaches no scored name comes back in `unmatched` for the surface to print. It is NOT bridged by
`people()` or `loosely_same_person`: those forgive word order or containment, and a fuzzy match here
would hide the WRONG employee from their own coaching report. An unmatched declaration is a data
defect to report (fix the roster spelling, or declare the alias), never a reason to guess.
"""

from app.modules.core import person_identity as _pi

# The flag's absence, and a row that says nothing, both mean ASSESSED. See the module docstring.
ASSESSED_DEFAULT = True

# The column on `storeops.employees` (migration 1146) that carries the declaration, and the fields a
# roster row may spell the person's name in. Both are declared HERE so a caller cannot hold its own
# copy — the defect class §19.18 keeps re-living.
FLAG_COLUMN = "kpi_assessed"
NAME_FIELDS = ("name", "storeops_name", "full_name", "epay_salesperson")


def _upper(v) -> str:
    return str(v or "").strip().upper()


def _iterable(v):
    """`v` when it can be walked row by row, `()` otherwise. These functions run inside six read
    endpoints, so a caller handing over a number or a string must get an answer, not a traceback."""
    if isinstance(v, (list, tuple, set, frozenset)):
        return v
    return ()


def roster_name(row) -> str:
    """The UPPER spelling a roster row names its person by, '' when it names none. PURE."""
    if not isinstance(row, dict):
        return ""
    for f in NAME_FIELDS:
        s = _upper(row.get(f))
        if s:
            return s
    return ""


def declares_exempt(row) -> bool:
    """Does THIS roster row declare its person not assessed on rep KPIs? PURE.

    Only an explicit false is a declaration. `None`, a missing key (the column does not exist on this
    tenant yet) and any unreadable value all mean ASSESSED — the quiet answer is the one that changes
    nothing. A string is read because PostgREST hands booleans back as strings through some paths.
    """
    if not isinstance(row, dict) or FLAG_COLUMN not in row:
        return False
    v = row.get(FLAG_COLUMN)
    if v is None:
        return False
    if isinstance(v, bool):
        return v is False
    s = str(v).strip().lower()
    if s in ("false", "f", "0", "no", "off"):
        return True
    return False


def declared_not_assessed(roster) -> tuple:
    """Every roster spelling DECLARED not assessed, UPPER, sorted and deduped. PURE."""
    out = set()
    for row in _iterable(roster):
        if declares_exempt(row):
            nm = roster_name(row)
            if nm:
                out.add(nm)
    return tuple(sorted(out))


def resolve(roster, scored_names, links=None) -> dict:
    """WHO AMONG `scored_names` IS NOT ASSESSED. PURE, never raises.

    `roster` is `storeops.employees` rows, `scored_names` the names the surface is about to judge
    (whatever spelling its own rows carry), `links` the declared same-person pairs in
    `{alias_UPPER: canonical}` — the shape `money_path_inputs.rep_canon_map` returns.

    Returns `{"exempt": frozenset(UPPER scored names), "declared": (...), "unmatched": (...)}`.
    `exempt` is what a caller filters on; `unmatched` is every declaration that reached nobody in
    view and belongs on the payload, because a declaration nothing obeys is worse than none.
    """
    declared = declared_not_assessed(roster)
    scored = {s for s in (_upper(n) for n in _iterable(scored_names)) if s}
    if not declared:
        return {"exempt": frozenset(), "declared": (), "unmatched": ()}
    ids = _pi.declared_identities(sorted(scored | set(declared)),
                                 links if isinstance(links, dict) else {})
    exempt_ids = {ids[d] for d in declared if d in ids}
    exempt = frozenset(s for s in scored if ids.get(s) in exempt_ids)
    reached = {ids.get(s) for s in exempt}
    unmatched = tuple(d for d in declared if ids.get(d) not in reached)
    return {"exempt": exempt, "declared": declared, "unmatched": unmatched}


def is_assessed(name, exempt) -> bool:
    """Is this one person assessed? PURE. An empty `exempt` assesses everybody."""
    return _upper(name) not in (exempt or frozenset())


def split(rows, exempt, name_of=None) -> tuple:
    """`(assessed, excused)` over a surface's own rows, order preserved. PURE.

    Both halves are returned because a surface must be able to SAY who it left out: a count that
    quietly shrinks is the silent-partial defect this house keeps paying for.
    """
    pick = name_of if callable(name_of) else (lambda r: (r or {}).get("rep") if isinstance(r, dict) else r)
    assessed, excused = [], []
    for r in _iterable(rows):
        (assessed if is_assessed(pick(r), exempt) else excused).append(r)
    return assessed, excused


def payload(res, excused_rows=(), name_of=None) -> dict:
    """The block every surface puts on its response, so the page reads the same words everywhere.

    `not_assessed` names the people this surface left out; `declared_unmatched` names declarations
    that reached nobody here, which on a filtered report can simply mean the person is out of view —
    so the wording the pages use says *not in view*, never *wrong*.
    """
    pick = name_of if callable(name_of) else (lambda r: (r or {}).get("rep") if isinstance(r, dict) else r)
    names = []
    for r in _iterable(excused_rows):
        nm = pick(r)
        if nm and str(nm) not in names:
            names.append(str(nm))
    return {
        "not_assessed": names,
        "not_assessed_count": len(names),
        "declared_unmatched": list((res or {}).get("unmatched") or ()),
        # THE READ ITSELF FAILED, so this report cannot say nobody is exempt — it can only say it
        # could not look. Never conflated with an empty declaration, which is a real answer.
        "unavailable": bool((res or {}).get("unavailable")),
        "basis": "storeops.employees." + FLAG_COLUMN,
    }
