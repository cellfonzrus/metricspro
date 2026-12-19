#!/usr/bin/env python3
"""PROOF + LOCK: a picker offers only what the caller's bound reaches (index §CORE-103).

OWNER REPORT 2026-12-19, verbatim: *"The sales rep on boost are able to see correct action plans and
daily goals I checked suanny and Soumya they were able tonsee all stores and not there targets or
action plan, check and fix"*.

Measured on production that day by running the real resolvers as two self-scoped Boost reps: their
report ROWS were narrowed (5 stores, 1 store) and the STORE and MARKET pick-lists beside them offered
all 29 house stores and all 4 markets. `GET /core/filter-options`, the shared option source, resolved
the caller's bound and handed it to its `managers` list alone.

DB-FREE. §A proves the pure fold; §B–§F are the LOCKS that fail the build if the design un-wires — a
second copy of the intersection, a truthiness test on the bound, a wired caller that stops asking, or
an option list composed in a new place without being bounded. Every lock carries a NEGATIVE CONTROL,
so a `True` here cannot be vacuous.

Run: python3 harness_offerable_options.py
"""
import ast
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app.core import offerable_options as OO            # noqa: E402
from app.modules.core import module_graph as _GRAPH     # noqa: E402

ROOT = os.path.dirname(os.path.abspath(__file__))
PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  FAIL {name}" + (f"  [{detail}]" if detail else ""))


# WHERE THIS FACT LIVES IS NOT THIS LOCK'S TO DECLARE (the §CORE-86 rule): `module_graph` is the one
# home for "which file owns which fact", so this lock DEREFERENCES it rather than keeping a path
# literal. A registry written and then not read is not a fix at all (index §19.18).
FACT = _GRAPH.FACTS["offerable_options"]
HOME = os.path.join(ROOT, FACT["homes"][0])
SRC = open(HOME, encoding="utf-8").read()
TREE = ast.parse(SRC)


def strip_comments(text):
    """Source with its `#` comments removed, so a lock cannot be satisfied by PROSE describing the
    very thing it forbids ([[a-lock-that-reads-prose-is-not-a-lock]])."""
    out = []
    for line in text.splitlines():
        cut, q = len(line), None
        for i, ch in enumerate(line):
            if q:
                if ch == q:
                    q = None
            elif ch in "\"'":
                q = ch
            elif ch == "#":
                cut = i
                break
        out.append(line[:cut])
    return "\n".join(out)


def code_of(text):
    """Executable source only: comments stripped FIRST, then docstrings."""
    code = strip_comments(text)
    try:
        t = ast.parse(code)
    except SyntaxError:                                  # pragma: no cover - the file parses above
        return code
    spans = set()
    for node in ast.walk(t):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            body = node.body
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
                    and isinstance(body[0].value.value, str):
                spans.update(range(body[0].lineno, (body[0].end_lineno or body[0].lineno) + 1))
    return "\n".join(l for i, l in enumerate(code.splitlines(), 1) if i not in spans)


CODE = code_of(SRC)

print("§A  THE PURE FOLD")
STORES = [
    {"store": "3565 Broadway", "market": "NYC", "also_known_as": ["B-3565"]},
    {"store": "4712 White Plains Rd", "market": "NYC", "also_known_as": ["B-4712"]},
    {"store": "1 S 60th Street", "market": "PA", "also_known_as": ["B-60TH"]},
]
check("A1 an unbounded caller is offered every store, unchanged",
      OO.offerable_store_options(STORES, None) == STORES)
check("A2 a bound reaching one store offers one store",
      [o["store"] for o in OO.offerable_store_options(STORES, {"B-4712"})] == ["4712 White Plains Rd"])
check("A3 any spelling of a store binds it (code OR address)",
      OO.offerable_store_options(STORES, {"3565 broadway"}) ==
      OO.offerable_store_options(STORES, {"B-3565"}))
check("A4 an EMPTY bound is exhaustive and offers nothing",
      OO.offerable_store_options(STORES, set()) == []
      and OO.offerable_person_options([{"id": "A"}], set()) == [])
check("A5 markets follow the stores that survived",
      OO.offerable_market_options(
          ["LI", "NYC", "PA"], OO.offerable_store_options(STORES, {"B-60TH"}), {"B-60TH"}) == ["PA"])
check("A6 an unbounded caller keeps the whole canonical market vocabulary",
      OO.offerable_market_options(["LI", "NYC", "PA"], [], None) == ["LI", "NYC", "PA"])
# HONEST LIMIT, written down rather than papered over: the comparison is `manager_filter.fold_key`
# — trimmed and case-folded, NOT a word-order fold. That is sufficient and correct here because the
# allowed name set a caller is narrowed against is built from the very rows the options are built
# from (`rep_eids`), so the two sides carry the same spelling by construction; `person_identity` is
# the home for folding a feed's spelling of a name onto a roster's, and this is not that question.
check("A7 people are narrowed on a case-folded key",
      [o["id"] for o in OO.offerable_person_options(
          [{"id": "Suanny Hidalgo"}, {"id": "Nafisha Alam"}], {"suanny hidalgo"})] ==
      ["Suanny Hidalgo"])
for junk in ([{}, None, {"store": ""}], [], None):
    try:
        OO.offerable_store_options(junk, {"B-1"})
        OO.offerable_person_options(junk, {"x"})
        OO.offerable_market_options(junk, junk, None)
        check(f"A8 nothing raises on {junk!r}", True)
    except Exception as e:                               # pragma: no cover - that IS the failure
        check(f"A8 nothing raises on {junk!r}", False, repr(e))

print("§B  THE HOME IS PURE — no database, no module tree")
check("B1 imports nothing from app.modules",
      not re.search(r"^\s*(from|import)\s+app\.modules", CODE, re.M))
check("B2 performs no I/O", not re.search(r"\.table\(|\.execute\(|\.rpc\(|\bsb\(\)|requests\.", CODE))
check("B3 negative control — the purity sweep can go red",
      bool(re.search(r"\.table\(|\.execute\(", "x = client.table('stores').execute()")))

print("§C  NO SECOND COPY OF THE INTERSECTION")
check("C1 the narrowing is DEREFERENCED from the home that owns it",
      "from app.core.manager_filter import" in CODE and "narrow_to_bound" in CODE)
check("C2 the home keeps no private fold of its own",
      "def fold_key" not in CODE and "def narrow_to_bound" not in CODE)
# A truthiness test on the bound is the §COMMCALC-103.4 / [[bound-and-filter-are-two-facts]] defect:
# an empty set is falsy, so `if bound:` reads "you may see nothing" as "nothing was asked".
check("C3 the bound is compared with `is None`, never read for truthiness",
      not re.search(r"\bif\s+bound\s*:", CODE) and not re.search(r"\bif\s+not\s+bound\s*:", CODE)
      and "bound is None" in CODE)
check("C4 negative control — a truthiness test WOULD be caught",
      bool(re.search(r"\bif\s+bound\s*:", "    if bound:\n        return rows")))
check("C5 the public surface is EQUAL to a named set, so a second fold cannot appear unnamed",
      set(OO.__all__) == {"store_spellings", "store_is_offerable", "offerable_store_options",
                          "offerable_market_options", "offerable_person_options"},
      str(sorted(OO.__all__)))

print("§D  EVERY WIRED CALLER STILL ASKS")
# The subject set is the registry's own `callers` map, so this lock cannot drift from the graph.
for path, names in sorted(FACT["callers"].items()):
    full = os.path.join(ROOT, path)
    src = code_of(open(full, encoding="utf-8").read()) if os.path.exists(full) else ""
    check(f"D {path} dereferences the home", bool(src) and any(n in src for n in names),
          f"expected one of {names}")
check("D0 negative control — an un-wired file WOULD be caught",
      not any(n in "def f():\n    return []" for n in ("_offerable", "offerable_options")))

print("§E  THE SURFACES THE OWNER REPORTED, NAMED")
# These four handlers are the ones measured on production 2026-12-19. Named explicitly because a
# ratchet guarantees DIRECTION and these four must never regress at all.
WIRED = {
    "app/modules/core/router.py": ("offerable_store_options", "offerable_market_options",
                                   "offerable_person_options", "schedule_emp_ids"),
    "app/modules/commcalc/router.py": ("offerable_store_options", "offerable_market_options",
                                       "store_is_offerable", "REP_UNMATCHED_HINT"),
}
for path, needles in sorted(WIRED.items()):
    src = code_of(open(os.path.join(ROOT, path), encoding="utf-8").read())
    for n in needles:
        check(f"E {path} :: {n}", n in src)
# ONE WORDING for the lockout sentence, read by all three targets screens — three copies of a
# sentence are three things to update when the rep-merge screen is renamed.
_cc = code_of(open(os.path.join(ROOT, "app/modules/commcalc/router.py"), encoding="utf-8").read())
check("E9 the lockout sentence has ONE definition",
      len(re.findall(r"^REP_UNMATCHED_HINT\s*=", _cc, re.M)) == 1)
check("E10 no screen carries its own copy of that sentence",
      _cc.count("could be matched to your name") == 1, str(_cc.count("could be matched to your name")))
check("E10b the sentence states the fact and makes the remedy conditional",
      "If you did sell this month" in _cc and "could be matched to your name" in _cc)
# AND NO PAGE MAY CARRY ITS OWN COPY. Two pages held the lockout sentence in TSX, one of them
# asserting a cause the platform has not established, printed BESIDE the server's own `setup_hint`.
# The remaining occurrence is `/my/targets`, a different endpoint whose payload does not serve a
# sentence and whose own wording asserts nothing false — recorded in the index, not blanked here.
_FRONT = os.path.join(os.path.dirname(ROOT), "frontend", "src", "app")
_tsx_copies = []
for dirpath, _d, files in os.walk(_FRONT):
    for f in files:
        if f.endswith(".tsx") and "targets" in dirpath:
            txt = open(os.path.join(dirpath, f), encoding="utf-8").read()
            if "merge your name spellings" in txt.lower():
                _tsx_copies.append(os.path.relpath(os.path.join(dirpath, f), _FRONT))
check("E10c no targets page carries its own copy of the lockout sentence", not _tsx_copies,
      f"copies in {_tsx_copies}")
check("E10d negative control — the page sweep can go red",
      "merge your name spellings" in "Ask an admin to merge your name spellings.".lower())
check("E11 all three targets screens read it",
      len(re.findall(r"REP_UNMATCHED_HINT", _cc)) >= 4,
      str(len(re.findall(r"REP_UNMATCHED_HINT", _cc))))

print("§F  THE RATCHET — an option list composed somewhere new cannot stay unbounded")
# §CORE-102's lesson: an ALLOWLIST cannot name a module that never STARTED, so the sweep derives its
# own subject set from the module tree. A function is a SUBJECT when it composes a dict literal whose
# keys name a filter option list (`stores` + `markets`) — that is what a picker is served as here.
# HONEST LIMIT, written down: this cannot know whether a given option list is reachable by a bounded
# caller at all, so a handler serving an admin-only universe counts too. The ratchet guarantees
# DIRECTION, not completeness.
OPTION_KEYS = {"stores", "markets"}


def composes_options(fn: ast.AST) -> bool:
    for node in ast.walk(fn):
        if isinstance(node, ast.Dict):
            keys = {k.value for k in node.keys
                    if isinstance(k, ast.Constant) and isinstance(k.value, str)}
            if OPTION_KEYS <= keys:
                return True
    return False


def asks_the_home(fn_src: str) -> bool:
    return any(n in fn_src for n in ("offerable_store_options", "offerable_market_options",
                                     "store_is_offerable", "narrow_to_bound", "bound_store_opts"))


# BASELINE measured 2026-12-19 on this branch. A module absent from this map REDS the build (F1); a
# count may only go DOWN (F2); a pin that is too generous REDS too (F3).
BASELINE = {}
counts: dict = {}
mod_root = os.path.join(ROOT, "app", "modules")
for dirpath, _dirs, files in os.walk(mod_root):
    for f in sorted(files):
        if not f.endswith(".py"):
            continue
        rel = os.path.relpath(os.path.join(dirpath, f), ROOT)
        try:
            text = open(os.path.join(dirpath, f), encoding="utf-8").read()
            t = ast.parse(text)
        except Exception:                                # pragma: no cover - unparseable file
            continue
        lines = text.splitlines()
        for node in ast.walk(t):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            if not composes_options(node):
                continue
            body = "\n".join(lines[node.lineno - 1:(node.end_lineno or node.lineno)])
            if asks_the_home(code_of(body) if body.strip() else ""):
                continue
            counts[rel.split(os.sep)[2] if len(rel.split(os.sep)) > 2 else rel] = \
                counts.get(rel.split(os.sep)[2] if len(rel.split(os.sep)) > 2 else rel, 0) + 1

PIN_PATH = os.path.join(ROOT, "harness_offerable_options_pin.txt")
if os.path.exists(PIN_PATH):
    for line in open(PIN_PATH, encoding="utf-8"):
        line = line.split("#")[0].strip()
        if line:
            mod, n = line.rsplit("=", 1)
            BASELINE[mod.strip()] = int(n)

unseen = sorted(set(counts) - set(BASELINE))
check("F1 no module composes option lists without ever having been looked at", not unseen,
      f"unpinned: {unseen}")
worse = sorted(m for m, n in counts.items() if n > BASELINE.get(m, 0))
check("F2 no module's unbounded option-list count went UP", not worse,
      "; ".join(f"{m} {BASELINE.get(m, 0)}->{counts[m]}" for m in worse))
stale = sorted(m for m, n in BASELINE.items() if n > counts.get(m, 0))
check("F3 no pin is stale (a count that fell must be re-pinned)", not stale,
      "; ".join(f"{m} pinned {BASELINE[m]}, now {counts.get(m, 0)}" for m in stale))
check("F0 anti-vacuity — the sweep actually walked the module tree and found subjects",
      sum(counts.values()) + sum(BASELINE.values()) > 0 and os.path.isdir(mod_root))

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
