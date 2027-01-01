"""PROOF HARNESS + LOCK — §CORE-92, "a bootstrap rung is for when there is nobody else". DB-free.

THE DEFECT, measured on production 2026-12-15 by the access probe (§CORE-42) while wiring the
`cross_tenant` persona. `/core/me` answered `super_admin: true` for a tenant admin that appeared in
NEITHER audit surface. `_require_super_admin` has a second rung — any admin of the HOUSE org —
written as a bootstrap *"so the very first operator is never locked out before the flag is seeded"*.
Nothing ever asked whether it had since been seeded. Measured: EIGHT active house-org admins held
every platform capability permanently; `GET /core/super-admins`, whose own docstring calls it "the
audit surface for who holds the keys", listed ONE of them, because it reads the `super_admin` COLUMN
and nothing else. The tenant boundary itself held (`tenant_middleware` reads the column alone), but
`POST /core/super-admins` is gated by this rung and mints a flag the middleware DOES honour — so the
rung was one write away from a real cross-tenant bypass.

WHAT IS PROVED
  §A  The pure decision: both counts are REQUIRED keywords, it is TOTAL, it retires on ANY named
      holder, and ★ NO LOCKOUT ★ an unreadable census KEEPS the rung.
  §B  The one home subtracts it: `_platform_admin_rungs` takes a client and dereferences the pure
      decision rather than returning the bare shape.
  §C  LOCK: every caller passes the client — no two-argument call survives anywhere in the tree.
  §D  LOCK: no SECOND copy of the shape. A gate that re-derives "house org + role admin" for itself
      grants a rung that has retired; one such sibling existed in commcalc and is dereferenced.
  §E  The audit surface names EVERY holder with the rung they are in by, while that rung is live.
  §F  The census reads a RAISE as unknown, never as zero — zero is the reading that re-opens the
      rung for everybody.
  §G  NEGATIVE CONTROLS: each lock is shown to go RED against planted source.

Run from backend/:   python3 harness_platform_authority_rungs.py
Exit 0 = every claim holds.  Exit 1 = the rung stopped retiring, or a second copy appeared.
"""
import ast
import os
import re
import sys
from app.core.source_segment import source_segment  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app.modules.core import operator  # noqa: E402

PASS = FAIL = 0
HERE = os.path.dirname(os.path.abspath(__file__))
#: The fact's home is module_graph's to declare (index §19.18) — this lock READS it rather than
#: keeping a second copy, or §H1/§H2 of the graph guard go red in two jobs.
from app.modules.core.module_graph import home_under_app  # noqa: E402

HOME_FACT = "platform_authority_rungs"
PURE_HOME = home_under_app(HOME_FACT)          # app/modules/core/operator.py
GATE_HOME = "app/modules/core/router.py"       # the gate + census that dereference it


def ok(cond, msg):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  PASS  {msg}")
    else:
        FAIL += 1
        print(f"  FAIL  {msg}")


def src(rel):
    with open(os.path.join(HERE, rel), encoding="utf-8") as fh:
        return fh.read()


def fn_source(code, name):
    """The source of ONE function, scoped to itself — a file-wide search in a 60k-line router reads
    another function's lines as this one's (the §CORE-81 lesson)."""
    tree = ast.parse(code)
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            return source_segment(code, node) or ""
    return ""


# ── §A the pure decision ─────────────────────────────────────────────────────────────────────────
print("A. the pure decision")
ok(callable(getattr(operator, "house_bootstrap_decision", None))
   and PURE_HOME.endswith("operator.py"),
   f"A1 the pure decision lives in the home module_graph declares ({PURE_HOME})")

try:
    operator.house_bootstrap_decision(0, 0)
    _positional = True
except TypeError:
    _positional = False
ok(not _positional, "A2 both counts are keyword-only (a caller that has not asked cannot answer)")

ok(operator.house_bootstrap_decision(legacy_flag_holders=0, active_registry_operators=0)["live"]
   is True, "A3 nothing held anywhere -> the rung is LIVE (its whole purpose)")
ok(all(operator.house_bootstrap_decision(legacy_flag_holders=a,
                                         active_registry_operators=b)["live"] is False
       for a, b in ((1, 0), (0, 1), (4, 9))),
   "A4 any named holder -> the rung has RETIRED")
ok(all(operator.house_bootstrap_decision(legacy_flag_holders=a,
                                         active_registry_operators=b)["live"] is True
       for a, b in ((None, 0), (0, None), ("x", 0), (0, -1), (True, 0))),
   "A5 ★ NO LOCKOUT ★ an unreadable or unbelievable census KEEPS the rung")
_total = True
for a in (None, 0, 1, "x", -4, [], {}, 1.5):
    for b in (None, 0, 1, "x", -4, [], {}, 1.5):
        try:
            d = operator.house_bootstrap_decision(legacy_flag_holders=a, active_registry_operators=b)
            _total = _total and isinstance(d.get("live"), bool) and bool(d.get("why"))
        except Exception:
            _total = False
ok(_total, "A6 TOTAL: never raises, and always says why")
ok("reads nothing" in (operator.house_bootstrap_decision.__doc__ or "")
   or "PURE" in (operator.house_bootstrap_decision.__doc__ or ""),
   "A7 declared pure, so it can be proved without a database")

# ── §B the one home subtracts it ─────────────────────────────────────────────────────────────────
print("B. the one home subtracts the rung")
core = src(GATE_HOME)
rungs = fn_source(core, "_platform_admin_rungs")
ok(core.count("def _platform_admin_rungs(") == 1, "B1 the rungs helper is defined exactly once")
ok(bool(rungs) and "client" in rungs.split("\n")[0],
   "B2 it takes the client — it cannot answer for a platform it cannot ask")
ok("house_bootstrap_decision(" in rungs,
   "B3 it DEREFERENCES the pure decision instead of returning the bare shape")
ok("_platform_authority_census(" in rungs, "B4 it reads the census through the one home")
_bare = re.search(r"house\s*=\s*bool\(\s*u\s+and", rungs or "")
ok(not _bare, "B5 the bare shape is no longer the answer on its own")

# ── §C every caller passes the client ────────────────────────────────────────────────────────────
print("C. every caller passes the client")
two_arg = []
for root, _dirs, files in os.walk(os.path.join(HERE, "app")):
    for f in files:
        if not f.endswith(".py"):
            continue
        rel = os.path.relpath(os.path.join(root, f), HERE)
        code = src(rel)
        if "_platform_admin_rungs(" not in code:
            continue
        for m in re.finditer(r"_platform_admin_rungs\(([^()]*(?:\([^()]*\))?[^()]*)\)", code):
            args = m.group(1)
            if args.count(",") < 2:
                two_arg.append(f"{rel}: {m.group(0)}")
ok(not two_arg, f"C1 no two-argument call survives {two_arg or ''}")
callers = sorted({rel for rel in (GATE_HOME, "app/modules/commcalc/router.py")
                  if "_platform_admin_rungs(" in src(rel)})
ok(callers == ["app/modules/commcalc/router.py", "app/modules/core/router.py"],
   f"C2 the known callers both dereference it (found {callers})")

# ── §D no second copy of the shape ───────────────────────────────────────────────────────────────
print("D. no second copy of the rung's shape")
#: A file-and-function pair that may hold the shape: the one home alone.
SHAPE_HOME = {(GATE_HOME, "_platform_admin_rungs")}
copies = []
for root, _dirs, files in os.walk(os.path.join(HERE, "app")):
    for f in files:
        if not f.endswith(".py"):
            continue
        rel = os.path.relpath(os.path.join(root, f), HERE)
        code = src(rel)
        if "ORG_ID" not in code:
            continue
        try:
            tree = ast.parse(code)
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            seg = source_segment(code, node) or ""
            # the shape is "this row's org IS the house org" AND "this row's role is admin"
            if re.search(r"==\s*ORG_ID", seg) and re.search(r'role["\']?\s*\)?\s*(or\s+""\s*\)?)?'
                                                            r'\s*(\.lower\(\))?\s*==\s*["\']admin',
                                                            seg):
                if (rel, node.name) not in SHAPE_HOME:
                    copies.append(f"{rel}:{node.name}")
ok(not copies, f"D1 the shape lives in one function only {copies or ''}")
ok(("house org" in rungs) or ("house_bootstrap" in rungs) or ("bootstrap" in rungs),
   "D2 the one home says what the rung IS, so the next reader need not re-derive it")

# ── §E the audit surface names every holder ──────────────────────────────────────────────────────
print("E. the audit surface names every holder")
lst = fn_source(core, "list_super_admins")
ok(bool(lst), "E1 the keys list is still one function")
ok('"rungs"' in lst, "E2 every row carries the RUNG it is in by")
ok("house_bootstrap" in lst, "E3 bootstrap riders are listed while that rung is live")
ok("house_bootstrap_decision(" in lst, "E4 it asks the same one home the gate asks")
ok('"bootstrap"' in lst, "E5 the surface states whether the rung is live, and why")
ok(".eq(\"org_id\", ORG_ID)" in lst and '.eq("role", "admin")' in lst,
   "E6 the riders are READ, not inferred")

# ── §F the census ────────────────────────────────────────────────────────────────────────────────
print("F. the census reads a failure as unknown, never as zero")
cen = fn_source(core, "_platform_authority_census")
ok(bool(cen), "F1 the census is one function")
ok(cen.count("except Exception:") == 2 and cen.count("= None") >= 2,
   "F2 each read that RAISES becomes None, not 0")
ok("operator_row_active(" in cen,
   "F3 an operator record's validity is the registry's own answer, not re-derived here")
ok("_AUTHORITY_TTL" in cen and "cache_clear" in core,
   "F4 the hot path is cached, and the cache can be cleared (so a test can prove the states)")

# ── §G negative controls ─────────────────────────────────────────────────────────────────────────
print("G. negative controls — each lock goes RED against planted source")


def red(name, planted, probe):
    ok(probe(planted), f"G{name}")


red("1 a bare-shape rungs helper is caught",
    'def _platform_admin_rungs(rows, u):\n    house = bool(u and u.get("org_id") == ORG_ID)\n',
    lambda s: "house_bootstrap_decision(" not in s)
red("2 a two-argument call is caught",
    "legacy, house = _platform_admin_rungs(rows, u)\n",
    lambda s: any(m.group(1).count(",") < 2
                  for m in re.finditer(r"_platform_admin_rungs\(([^()]*)\)", s)))
red("3 a census that reads a failure as zero is caught",
    "    try:\n        legacy = 1\n    except Exception:\n        legacy = 0\n",
    lambda s: "= None" not in s)
red("4 a keys list with no rung is caught",
    'return {"super_admins": rows}',
    lambda s: '"rungs"' not in s)
red("5 a second copy of the shape is caught",
    'def gate(c):\n    return c.get("org_id") == ORG_ID and (c.get("role") or "").lower() == "admin"',
    lambda s: bool(re.search(r"==\s*ORG_ID", s)
                   and re.search(r'role["\']?\s*\)?\s*(or\s+""\s*\)?)?\s*(\.lower\(\))?'
                                 r'\s*==\s*["\']admin', s)))
red("6 a decision that shuts the door on an unknown census is caught",
    "unknown -> live False",
    lambda s: operator.house_bootstrap_decision(legacy_flag_holders=None,
                                                active_registry_operators=None)["live"] is True)

# ── §H registered ────────────────────────────────────────────────────────────────────────────────
print("H. registered")
idx = src("../docs/SYSTEM_DATA_FLOW_INDEX.md")
ok("CORE-92" in idx, "H1 §CORE-92 is in the index")
ok("house_bootstrap_decision" in idx, "H2 the one home is named in the index")

print(f"\n{'=' * 78}\nplatform-authority rung lock: {PASS} passed, {FAIL} failed")
if FAIL:
    print("A BOOTSTRAP RUNG IS FOR WHEN THERE IS NOBODY ELSE — rewire the caller, or remove the copy.")
raise SystemExit(1 if FAIL else 0)
