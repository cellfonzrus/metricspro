#!/usr/bin/env python3
"""PROOF + LOCK: the generalized Manager report filter (app/core/manager_filter.py, index §CORE-85).

OWNER DIRECTIVE 2026-12-14, verbatim: *"i need all sales report under sales report, mtd report,
finance reports to have another filter by dm/ market manager/ regionL MAAGER , SO GEENRALIZED TO
MANAGER AND A SELECTED MANAGER WHEN SELECTED should show all thier emmployees under them, so
logically first search for all reports and then add these to all reports one by one dont leave it
to chance"*.

DB-FREE. Sections A–E prove the pure fold; F–K are the LOCKS that fail the build if the design
un-wires — a second copy of coverage, a placement read as responsibility, a truthiness test on the
bound, or a caller that stops dereferencing a one home. Every lock carries a NEGATIVE CONTROL, so a
`True` here cannot be vacuous.

Run: python3 harness_manager_filter.py
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app.core import manager_filter as MF            # noqa: E402

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  FAIL {name}" + (f"  [{detail}]" if detail else ""))


# WHERE THIS FACT LIVES IS NOT THIS LOCK'S TO DECLARE. `module_graph` is the one home for "which
# file owns which fact", so this lock DEREFERENCES it rather than keeping a path literal of its own
# — a registry written and then not read is not a fix at all (index 19.18), and a lock with its own
# copy is the first thing to drift when the home moves. H1/H2 of the module-graph guard fail the
# build if this ever goes back to a literal.
from app.modules.core import module_graph as _GRAPH  # noqa: E402

HOMES = tuple(os.path.join(os.path.dirname(os.path.abspath(__file__)), h)
              for h in _GRAPH.FACTS["manager_filter"]["homes"])
HOME = HOMES[0]
SRC = open(HOME, encoding="utf-8").read()


def code_of(text):
    """Source with comments and docstrings stripped — prose naming a column is not a read of it."""
    out = re.sub(r'"""[\s\S]*?"""', "", text)
    return re.sub(r"^\s*#.*$", "", out, flags=re.M)


CODE = code_of(SRC)

# ══ A. THE BOUND AND THE PICK ARE TWO FACTS ════════════════════════════════════════════════════
check("A1 an absent bound (None) is unbounded", MF.narrow_to_bound(["B-1"], None) == ["B-1"])
check("A2 an EMPTY bound is exhaustive and keeps nothing — not 'no bound'",
      MF.narrow_to_bound(["B-1"], []) == [] and MF.narrow_to_bound(["B-1"], set()) == [])
check("A3 a bound narrows", MF.narrow_to_bound(["B-1", "B-2"], ["B-2"]) == ["B-2"])
check("A4 and can never widen — a key outside the offered set cannot be conjured",
      MF.narrow_to_bound(["B-1"], ["B-1", "B-9"]) == ["B-1"])
check("A5 comparison folds case and padding, because one store has several spellings",
      MF.narrow_to_bound([" b-1115 "], ["B-1115"]) == ["b-1115"])
check("A6 one store is counted once however many ways it is spelled",
      MF.narrow_to_bound(["B-1", "b-1"], None) == ["B-1"])

# ══ B. AN ENTRY ════════════════════════════════════════════════════════════════════════════════
e = MF.manager_entry(employee_id="E007", name="Ismail", title="Market Manager",
                     store_keys=["B-1", "B-2"], people=["Ana"], bound_store_keys=["B-1"])
check("B1 the entry carries the BOUNDED store set", e["stores"] == ["B-1"] and e["store_count"] == 1)
check("B2 the title is a sublabel, never the subject — one control for every rung",
      e["sublabel"] == "Market Manager")
check("B3 an unnamed assignment is still offered, under its id",
      MF.manager_entry(employee_id="E9", name="", store_keys=["S"])["label"] == "E9")
check("B4 a manager wholly outside the bound is not offered",
      [x["id"] for x in MF.manager_entries(
          [{"employee_id": "E1", "stores": ["B-1"]}, {"employee_id": "E2", "stores": ["B-9"]}],
          bound_store_keys=["B-1"])] == ["E1"])
check("B5 nothing declared means nothing identified", MF.manager_entries([]) == [])

# ══ C. THE ORG-TREE GAP IS REPORTED, NEVER HIDDEN ══════════════════════════════════════════════
ents = MF.manager_entries([{"employee_id": "E1", "name": "A", "stores": ["B-1"]}])
check("C1 a store no assignment reaches is named", MF.unreached_store_keys(ents, ["B-1", "PA-1"])
      == ["PA-1"])
check("C2 a covered roster reports no gap", MF.unreached_store_keys(ents, ["b-1"]) == [])

# ══ D. EVERY DECLARED SPELLING OF ONE PERSON ═══════════════════════════════════════════════════
# Rows accrue under the FEED's spelling, so a manager's people must carry the declared aliases.
got = MF._expand_declared_spellings(["Abdul Kakar"], {"ABDUL K": "Abdul Kakar"})
check("D1 a declared alias of one of their people is included", "ABDUL K" in got)
check("D2 and the roster spelling is kept", "Abdul Kakar" in got)
check("D3 a person nobody linked is NOT dragged in",
      "Someone Else" not in MF._expand_declared_spellings(
          ["Abdul Kakar"], {"ABDUL K": "Abdul Kakar", "SOMEONE E": "Someone Else"}))
check("D4 no names in, no names out", MF._expand_declared_spellings([], {"A": "B"}) == [])

# ══ E. PURE ABOVE THE BANNER ═══════════════════════════════════════════════════════════════════
banner = SRC.index("I/O — everything below reads the database")
pure = code_of(SRC[:banner])
check("E1 the pure half opens no client", not re.search(r"\.table\(|\.rpc\(|\.schema\(", pure),
      [ln for ln in pure.split("\n") if re.search(r"\.table\(|\.rpc\(", ln)])
check("E2 and imports nothing from app", not re.search(r"^\s*from app\.|^\s*import app\.", pure, re.M))
# NEGATIVE CONTROL: the same searches must fire on the I/O half, or E1/E2 prove nothing.
io_half = code_of(SRC[banner:])
check("E1b negative control — the client search finds the I/O half's reads",
      bool(re.search(r"\.table\(", io_half)))

# ══ F. LOCK: COVERAGE IS THE ASSIGNMENT, NEVER THE PLACEMENT ═══════════════════════════════════
# `employees.org_unit_id` says where a person is PLACED. Reading it as responsibility put ~$135,000
# a year of ordinary store pay onto stores those people never worked at (§STOREOPS-11); the same
# wrong read here puts another manager's stores on this manager's report.
check("F1 the module never reads org_unit_id", "org_unit_id" not in CODE,
      [ln for ln in CODE.split("\n") if "org_unit_id" in ln])
check("F2 and asks the coverage ladder NOT to seed from a placement",
      "seed_from_placement=False" in CODE)
check("F2b negative control — the search would notice the True form",
      "seed_from_placement=False" not in "coverage_for(ctx, e, cfg, seed_from_placement=True)")
check("F3 coverage comes from the explicit assignment table", "org_managers" in CODE)

# ══ G. LOCK: ONE HOME FOR EACH FACT, DEREFERENCED AND NOT COPIED ═══════════════════════════════
for fact, needle in (("the coverage ladder", "overhead_allocation"),
                     ("who works under a store set", "reporting_employee_ids"),
                     ("every spelling of one store", "org_store_options"),
                     ("declared same-person links", "rep_canon_map"),
                     ("the same-person fold", "declared_identities")):
    check(f"G1 {fact} is dereferenced, not re-derived", needle in CODE, needle)
check("G2 it spells no evidence table of its own — a third kind of evidence lands in the "
      "registry or in neither",
      not re.search(r'table\(\s*["\'](?:shifts|timelog)', CODE),
      [ln for ln in CODE.split("\n") if re.search(r'table\(\s*["\'](shifts|timelog)', ln)])
check("G2b negative control — that search finds a private evidence read",
      bool(re.search(r'table\(\s*["\'](?:shifts|timelog)', 'so.table("shifts").select("x")')))

# ══ H. LOCK: THE BOUND IS NEVER READ FOR TRUTHINESS ════════════════════════════════════════════
# `if bound:` reads "may see nothing" as "no bound at all" and serves everything — the class of
# [[bound-and-filter-are-two-facts]]. The only legitimate test is against None.
TRUTHY = re.compile(r"if\s+(?:not\s+)?bound(?:_store_keys)?\s*[:)]")
check("H1 no truthiness test on the bound anywhere in the module", not TRUTHY.search(CODE),
      [ln for ln in CODE.split("\n") if TRUTHY.search(ln)])
check("H2 the bound is compared with None", re.search(r"bound\s+is\s+None", CODE) is not None)
check("H1b negative control — the search finds the forbidden shape",
      bool(TRUTHY.search("    if bound:\n        pass")))

# ══ I. LOCK: NO SECOND COPY OF THIS FOLD ═══════════════════════════════════════════════════════
# Two things must stay true, and each is checked against the tree rather than asserted:
#   I1  the fold's own functions exist in exactly ONE file — a second definition anywhere is the
#       divergence the house rules forbid, and it is the only shape a copy can take;
#   I2  the coverage LADDER (`overhead_allocation.coverage_for`, the one home for manager -> stores)
#       has exactly the callers it is known to have. A new caller is not forbidden — it is
#       REVIEWED: adding one means deciding, deliberately, whether it should ask this module
#       instead. A caller that silently stops asking the ladder is the un-wiring §19.18 keeps
#       producing, and it would pass every other check here.
APP = os.path.dirname(os.path.dirname(HOME))          # .../app
PY_FILES = [os.path.join(r, f)
            for r, _d, fs in os.walk(APP) if "__pycache__" not in r
            for f in sorted(fs) if f.endswith(".py")]
for fn in ("narrow_to_bound", "manager_entry", "manager_entries", "unreached_store_keys",
           "manager_coverage", "_expand_declared_spellings"):
    homes = [os.path.relpath(p, APP) for p in PY_FILES
             if re.search(rf"^def {fn}\(", open(p, encoding="utf-8").read(), re.M)]
    check(f"I1 {fn} is defined in exactly one file", homes == ["core/manager_filter.py"], str(homes))
# I1 negative control: the same search must FIND the definitions it is asserting about, or a typo
# in the pattern would make every line above pass by finding nothing anywhere.
check("I1b negative control \u2014 the definition search really locates this module's own functions",
      bool(re.search(r"^def manager_coverage\(", SRC, re.M)))

LADDER_CALLERS = {
    "modules/storeops/overhead_allocation.py",   # the ladder's own home + `gather`
    "modules/storeops/router.py",                # payroll-by-store, seed_from_placement=False
    "core/manager_filter.py",                    # this module
}
actual = {os.path.relpath(p, APP) for p in PY_FILES
          if re.search(r"coverage_for\(", code_of(open(p, encoding="utf-8").read()))}
check("I2 the coverage ladder has exactly its reviewed callers",
      actual == LADDER_CALLERS, f"unexpected={sorted(actual - LADDER_CALLERS)} "
                                f"missing={sorted(LADDER_CALLERS - actual)}")
check("I2b negative control \u2014 the caller search finds a real call",
      bool(re.search(r"coverage_for\(", "codes, how = _oa.coverage_for(ctx, e, cfg)")))

# ══ J. LOCK: THE OPTION SOURCE STILL ASKS FOR THE BOUND ════════════════════════════════════════
# The endpoint is where the bound enters. If it stops asking `scope_keyset`, every caller is served
# every manager — the leak this design exists to prevent, and it would pass every test above.
EP = open(os.path.join(os.path.dirname(HOME), "..", "modules", "core", "router.py"),
          encoding="utf-8").read()
fo = re.search(r"def filter_options\(.*?(?=\n@router|\ndef )", EP, re.S)
fo = code_of(fo.group(0) if fo else "")
check("J1 the option source takes the caller's token", "authorization" in fo)
check("J2 and resolves the server's bound FROM THAT TOKEN — importing the resolver is not calling "
      "it, and `bound = None` beside a live import would pass a looser check",
      re.search(r"_?scope_keyset\(\s*authorization", fo) is not None,
      [ln for ln in fo.split("\n") if "bound" in ln])
check("J3 and hands that bound to the one home", "bound_store_keys=" in fo
      and "manager_coverage" in fo)
check("J3b negative control — the searches notice their absence",
      "scope_keyset" not in "def filter_options(org_id: str = ORG_ID):\n    return {}")

# ══ K. THE SENTENCE A TENANT WITH NO ASSIGNMENTS READS ═════════════════════════════════════════
check("K1 an empty control is explained rather than left blank",
      "administrator" in MF.COVERAGE_NONE_NOTE.lower() and len(MF.COVERAGE_NONE_NOTE) > 40)

print(f"\n  manager_filter: {PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
