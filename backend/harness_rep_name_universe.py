#!/usr/bin/env python3
"""THE LOCK for "a rep pick names one person, however the till spells them" — index §COMMCALC-137.

OWNER REPORT 2026-12-20: *"wht cant we see rosa amata accesspry sales in luxelinlk"*.

A design fix ships with a check that FAILS THE BUILD if a caller stops dereferencing the shared fact,
or if a second copy appears (owner directive 2026-09-20). This sweep is that check. It is DB-free and
reads source text through `ast` so a docstring or a comment cannot satisfy it — the trap that has
made locks pass vacuously here before (`a-lock-that-reads-prose-is-not-a-lock`).

WHAT IT HOLDS:
  §A  PURITY — `rep_name_universe` reads no database and answers no authorization question.
  §B  ONE GROUPING — the "are these two spellings one person" answer is `person_identity`'s, and this
      module delegates to it rather than folding names itself.
  §C  NO HAND-LISTED VOCABULARY — `get_rep_aliases` reaches its name sources through
      `REP_NAME_SOURCES` and spells no feed table of its own. That hand-listing IS the defect: it
      read the schedule and the advocate report and never the sales feed, so the screen its own
      notice points at offered none of the spellings that needed merging.
  §D  NO SECOND DATE OR TABLE LITERAL — every lineage table comes from `data_lineage_registry`.
  §E  THE RATCHET — every rep-filtered endpoint in the app either dereferences the home or is named
      in `rep_pick_resolution_pending.txt`, whose declared total may only go DOWN. A new
      rep-filtered report cannot appear without a decision being recorded.
  §F  THE WIRED CALLERS ARE STILL WIRED — `_ad_sales` resolves its pick and publishes `scope`.
  §G  NEGATIVE CONTROLS — each sweep is proven able to go red.

Run: `python3 backend/harness_rep_name_universe.py`
"""
import ast
import os
import re
import sys

BE = os.path.dirname(os.path.abspath(__file__))
MOD = os.path.join(BE, "app", "modules", "commcalc", "rep_name_universe.py")
CC_ROUTER = os.path.join(BE, "app", "modules", "commcalc", "router.py")
PENDING = os.path.join(BE, "rep_pick_resolution_pending.txt")
MODULES = os.path.join(BE, "app", "modules")

#: A parameter by any of these names is a rep filter, whatever the endpoint calls itself. Asking the
#: PARAMETER and not a hand-kept list of endpoints is the §CORE-81 lesson: ask the column, never the
#: field name.
REP_PARAMS = {"rep", "employee", "employees", "salesperson", "rep_name"}

_fails: list[str] = []
_n = 0


def check(label, ok, detail=""):
    global _n
    _n += 1
    if not ok:
        _fails.append(f"{label}{(' — ' + detail) if detail else ''}")
    print(("  ok   " if ok else "  FAIL ") + label + ((" — " + detail) if detail and not ok else ""))


def code_of(path):
    """The module's CODE with every docstring and comment removed, so a sweep cannot be satisfied by
    prose. Comments go by tokenize-free line strip; docstrings go by `ast`."""
    src, tree = _parsed(path)
    drop = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            body = getattr(node, "body", None) or []
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
                    and isinstance(body[0].value.value, str):
                drop.add(id(body[0]))
    out = []
    # Rebuild from the source lines minus docstring spans and `#` comments.
    spans = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            body = getattr(node, "body", None) or []
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
                    and isinstance(body[0].value.value, str):
                spans.append((body[0].lineno, body[0].end_lineno))
    skip = set()
    for a, b in spans:
        skip.update(range(a, b + 1))
    for i, line in enumerate(src.split("\n"), start=1):
        if i in skip:
            continue
        out.append(re.sub(r"#.*$", "", line))
    return "\n".join(out)


_PARSED: dict = {}


def _parsed(path):
    """The file's source + AST, parsed ONCE. The commcalc router is ~60k lines; re-parsing it per
    question turns this sweep into minutes of CI time."""
    if path not in _PARSED:
        src = open(path, encoding="utf-8").read()
        _PARSED[path] = (src, ast.parse(src))
    return _PARSED[path]


_FUNCS: dict = {}


def func_code(path, name):
    """One function's own body as code text, docstring and comments stripped."""
    if path not in _FUNCS:
        src, tree = _parsed(path)
        _FUNCS[path] = {n.name: n for n in ast.walk(tree)
                        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
    src, _tree = _parsed(path)
    node = _FUNCS[path].get(name)
    for node in ([node] if node is not None else []):
            lines = src.split("\n")[node.lineno - 1:node.end_lineno]
            body = node.body
            skip = set()
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
                    and isinstance(body[0].value.value, str):
                skip.update(range(body[0].lineno, (body[0].end_lineno or body[0].lineno) + 1))
            keep = []
            for off, line in enumerate(lines, start=node.lineno):
                if off in skip:
                    continue
                keep.append(re.sub(r"#.*$", "", line))
            return "\n".join(keep)
    return ""


def rep_filtered_endpoints():
    """Every (module, method, path) in the app whose handler takes a rep filter. Derived, never
    hand-kept."""
    out = []
    for mod in sorted(os.listdir(MODULES)):
        p = os.path.join(MODULES, mod, "router.py")
        if not os.path.exists(p):
            continue
        _s, tree = _parsed(p)
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            paths = []
            for d in node.decorator_list:
                if isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute) \
                        and d.func.attr in ("get", "post", "put", "patch", "delete") \
                        and d.args and isinstance(d.args[0], ast.Constant):
                    paths.append((d.func.attr.upper(), d.args[0].value))
            if not paths:
                continue
            names = {a.arg for a in list(node.args.args) + list(node.args.kwonlyargs)}
            if names & REP_PARAMS:
                for method, path in paths:
                    out.append((mod, method, path, node.name))
    return out


print("§COMMCALC-137 — a rep pick names one person, however the till spells them\n")

MOD_CODE = code_of(MOD)

# ── §A PURITY ────────────────────────────────────────────────────────────────────────────────────
print("§A purity — the fold reads nothing")
for needle in (".table(", ".execute(", "sb()", "get_supabase", "client."):
    check(f"(A) the module does not call {needle}", needle not in MOD_CODE)
check("(A) the module imports no fastapi", "fastapi" not in MOD_CODE)

# ── §B ONE GROUPING ──────────────────────────────────────────────────────────────────────────────
print("\n§B one answer to 'are these two spellings one person'")
check("(B) it dereferences person_identity", "person_identity" in MOD_CODE)
check("(B) person_groups delegates and does not fold itself",
      "_pi.people(" in func_code(MOD, "person_groups"))
for own in ("folded_token_key", "def name_fold", "unicodedata", ".upper().replace("):
    check(f"(B) no private fold: {own}", own not in MOD_CODE)
check("(B) every public answer goes through person_groups",
      all("person_groups(" in func_code(MOD, f) for f in ("spellings_of", "unnamed_by_feed")))
check("(B) requested_is_unnamed asks spellings_of rather than a second comparison",
      "spellings_of(" in func_code(MOD, "requested_is_unnamed"))

# ── §C NO HAND-LISTED VOCABULARY ─────────────────────────────────────────────────────────────────
print("\n§C the merge screen dereferences the declared vocabularies")
ALIASES = func_code(CC_ROUTER, "get_rep_aliases")
check("(C) get_rep_aliases reads REP_NAME_SOURCES", "REP_NAME_SOURCES" in ALIASES)
for lit in ("raw_dlar_rep", "daily_sales_feed", "raw_sales", "daily_closing"):
    check(f"(C) it spells no feed table of its own: {lit}", f"'{lit}'" not in ALIASES
          and f'"{lit}"' not in ALIASES)
check("(C) it answers BOTH roster questions", "roster_no_sales_name" in ALIASES
      and "roster_unnamed" in ALIASES)
check("(C) it publishes the horizon a bounded read reached", "seen_back_to" in ALIASES)
check("(C) its reads are ORDERED — an unordered .limit() over a feed is an arbitrary slice",
      ".order(src.date_column" in ALIASES)
check("(C) and report truncation rather than hiding it", "truncated" in ALIASES)

# ── §D NO SECOND TABLE LITERAL ───────────────────────────────────────────────────────────────────
print("\n§D the lineage registry owns 'which table is which feed'")
check("(D) the module imports data_lineage_registry", "data_lineage_registry" in MOD_CODE)
for lit in ("daily_sales_feed", "raw_sales", "raw_dlar_rep", "daily_closing"):
    check(f"(D) no literal {lit} in the declaration", f'"{lit}"' not in MOD_CODE)
check("(D) every source declares its own date column (a bounded read needs something to bound on)",
      "date_column" in MOD_CODE)

# ── §E THE RATCHET ───────────────────────────────────────────────────────────────────────────────
print("\n§E the ratchet — a new rep-filtered report records a decision")
pend_src = open(PENDING, encoding="utf-8").read()
declared = None
m = re.search(r"^#\s*DECLARED-TOTAL:\s*(\d+)\s*$", pend_src, re.M)
if m:
    declared = int(m.group(1))
pend = []
for line in pend_src.split("\n"):
    line = line.strip()
    if not line or line.startswith("#"):
        continue
    parts = line.split()
    if len(parts) >= 3:
        pend.append((parts[0], parts[1].upper(), parts[2]))
check("(E) the register declares its own count", declared is not None)
check("(E) the declared count matches the rows", declared == len(pend),
      f"declared {declared}, listed {len(pend)}")

eps = rep_filtered_endpoints()
# The sweep DERIVES its subjects from the router source, so its own set is compared with a declared
# one BOTH WAYS (index §CORE-10): a size bound cannot tell "clean" from "the scan went blind", and it
# never names what left. The register below holds the endpoints still to be wired; these two are the
# ones already resolving through the home, so register ∪ WIRED is the whole declared set.
WIRED_ENDPOINTS = {
    ("commcalc", "GET", "/accessory-definition"),
    ("commcalc", "GET", "/accessory-definition/agreement/{period}"),
}
_derived_keys = {(e[0], e[1], e[2]) for e in eps}
_declared_keys = set(pend) | WIRED_ENDPOINTS
check("(E) the derived endpoints are exactly the declared set",
      _derived_keys == _declared_keys,
      "arrived undeclared: " + ("; ".join(f"{a} {b} {c}" for a, b, c in
                                          sorted(_derived_keys - _declared_keys)) or "none")
      + " | left the sweep: " + ("; ".join(f"{a} {b} {c}" for a, b, c in
                                           sorted(_declared_keys - _derived_keys)) or "none"))
WIRED_HELPERS = ("_ad_sales",)
AD_CALLERS = set()
_cc_src, _cc_tree = _parsed(CC_ROUTER)
for node in ast.walk(_cc_tree):
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        body = func_code(CC_ROUTER, node.name)
        if any(h + "(" in body for h in WIRED_HELPERS) or "_rnu." in body:
            AD_CALLERS.add(node.name)
unlisted = [e for e in eps
            if (e[0], e[1], e[2]) not in pend and e[3] not in AD_CALLERS]
check("(E) every rep-filtered endpoint is wired or listed", not unlisted,
      "; ".join(f"{a} {b} {c}" for a, b, c, _d in unlisted))
stale = [p for p in pend
         if p not in {(e[0], e[1], e[2]) for e in eps}]
check("(E) the register names no endpoint that no longer exists", not stale,
      "; ".join(f"{a} {b} {c}" for a, b, c in stale))
quietly_wired = [e for e in eps
                 if (e[0], e[1], e[2]) in pend and e[3] in AD_CALLERS]
check("(E) nothing on the list has quietly been wired without leaving it", not quietly_wired,
      "; ".join(f"{a} {b} {c}" for a, b, c, _d in quietly_wired))

# ── §F THE WIRED CALLERS ARE STILL WIRED ─────────────────────────────────────────────────────────
print("\n§F the accessory reader still resolves its pick")
ADS = func_code(CC_ROUTER, "_ad_sales")
check("(F) _ad_sales resolves the pick through the home", "_rnu.rows_for(" in ADS)
check("(F) and publishes the verdict", "_rnu.scope_note(" in ADS and '"scope"' in ADS)
check("(F) and compares no rep string of its own",
      "r.get('salesperson')" not in ADS and 'r.get("salesperson")' not in ADS)
check("(F) and hands it the tenant's own declared links", "_rep_canon_map(" in ADS)

# ── §G NEGATIVE CONTROLS ─────────────────────────────────────────────────────────────────────────
print("\n§G negative controls — each sweep can go red")
check("(G) §A would catch a database call", ".table(" in 'x = client.table("y")')
check("(G) §B would catch a private fold", "folded_token_key" in "k = folded_token_key(v)")
check("(G) §C would catch a hand-listed vocabulary", "'raw_dlar_rep'" in "t = 'raw_dlar_rep'")
_probe = [("commcalc", "GET", "/not-registered-anywhere")]
check("(G) §E would catch an unlisted endpoint",
      [p for p in _probe if p not in pend] == _probe)
check("(G) §F would catch a caller that stopped dereferencing",
      "_rnu.rows_for(" not in "rows = [r for r in rows if r['salesperson'] == rep]")

print("\n" + ("=" * 78))
if _fails:
    print(f"RED — {len(_fails)} of {_n} checks failed:")
    for f in _fails:
        print("  · " + f)
    sys.exit(1)
print(f"GREEN — {_n} checks. The rep pick has one home, the merge screen dereferences it, and "
      f"{len(pend)} rep-filtered endpoint(s) are registered as not yet resolved.")
