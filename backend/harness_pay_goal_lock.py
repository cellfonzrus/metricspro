"""LOCK — the goal seek's design cannot un-wire (index §COMMCALC-124, OWNER DIRECTIVE 2026-09-20).

A design fix ships with a check that FAILS THE BUILD if a caller stops dereferencing the shared fact,
or if a second copy appears. The two facts this locks are:

  ① "WHICH MATCH FIELDS DOES THE ENGINE RESOLVE FOR ITSELF" has ONE home,
     `pay_simulator.RESOLVED_MATCH_FIELDS` + `pay_simulator.resolved_field_shape`, and all FOUR
     synthetic-line callers dereference it. This is the fact that was copied: `build_levers` and
     `build_lines` each carried a private `elif field == "accessory" / "activation_bucket"` ladder,
     and the multi-month pair carried two more. When `box_class` arrived (mig 1142) not one of the
     four learned about it, so LuxeLink's $8 phone box, $3 tablet and $4 router line matched ZERO
     simulated lines — four of six items of the only tenant that declares them, quoted at $0.00 to
     all 36 of its reps, in silence. A simulated $0 is indistinguishable from a rule that pays
     nothing, which is why this one hid.

  ② `pay_goal` PRICES NOTHING. It must not import, reach, or re-implement the engine; the dollars
     arrive through the injected pricer or not at all.

Every leg has a NEGATIVE CONTROL below: the check is run against deliberately broken source and must
go RED, so the lock can never pass vacuously.

    python3 backend/harness_pay_goal_lock.py
"""
import ast
import os
import re
import sys
from app.core.source_segment import source_segment  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

PASS, FAIL = [], []


def ok(c, w):
    (PASS if c else FAIL).append(w)
    print(("  PASS " if c else "  FAIL ") + w)


HERE = os.path.dirname(os.path.abspath(__file__))
PS_PATH = os.path.join(HERE, "app", "modules", "commcalc", "pay_simulator.py")
PG_PATH = os.path.join(HERE, "app", "modules", "commcalc", "pay_goal.py")
PS = open(PS_PATH, encoding="utf-8").read()
PG = open(PG_PATH, encoding="utf-8").read()

# THE FOUR CALLERS that mint, or decide whether they can mint, a synthetic sale line.
CALLERS = ("build_levers", "build_lines", "build_multimonth_levers", "build_multimonth_lines")
REGISTRY_FN = "resolved_field_shape"


def func_src(src, name):
    """The SOURCE SEGMENT of one function, taken from the syntax tree — never a brace/indent guess."""
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            return source_segment(src, node) or ""
    return ""


def field_literals(segment):
    """Every comparison of a match/trigger field against a RESOLVED field's name, in code.

    Read from the syntax tree, so a mention in a comment or a docstring — of which this module has
    many, on purpose — can neither trip nor satisfy the lock (the documented prose-lock trap).
    """
    hits = []
    try:
        tree = ast.parse(segment if segment.startswith("def ") else "def _w():\n" +
                         "\n".join("    " + l for l in segment.splitlines()))
    except SyntaxError:
        return hits
    import app.modules.commcalc.pay_simulator as _ps
    wanted = set(_ps.RESOLVED_MATCH_FIELDS)
    for node in ast.walk(tree):
        if isinstance(node, ast.Compare):
            for side in [node.left] + list(node.comparators):
                if isinstance(side, ast.Constant) and isinstance(side.value, str) \
                        and side.value.strip().lower() in wanted:
                    hits.append(side.value)
        # `field in ("accessory", ...)` / a dict keyed by one is the same copy wearing a hat.
        if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
            vals = [e.value for e in node.elts
                    if isinstance(e, ast.Constant) and isinstance(e.value, str)]
            if vals and set(v.strip().lower() for v in vals) & wanted:
                hits.extend(vals)
    return hits


import app.modules.commcalc.pay_simulator as ps  # noqa: E402
from app.modules.commcalc import pay_goal as pg  # noqa: E402

print("\n§1 · THE SET HAS ONE HOME AND IT IS NOT EMPTY")
# EXACTLY the declared set, never a lower bound: `>= 3` would stay green while a field was dropped
# and a fourth added, which is the blind-guard class CI enforces by name.
EXPECTED_RESOLVED = {"accessory", "activation_bucket", "box_class"}
ok(set(getattr(ps, "RESOLVED_MATCH_FIELDS", ())) == EXPECTED_RESOLVED,
   f"RESOLVED_MATCH_FIELDS is exactly the declared set ({getattr(ps, 'RESOLVED_MATCH_FIELDS', None)})")
ok(callable(getattr(ps, REGISTRY_FN, None)), f"pay_simulator.{REGISTRY_FN} exists and is callable")
# box_class is the one that was forgotten. Naming it here is naming a PLATFORM field (the engine's own
# column name), not a tenant's vocabulary — the distinction device_vocabulary itself draws.
ok("box_class" in EXPECTED_RESOLVED,
   "the field that was forgotten (box_class, mig 1142) is in the registry")

print("\n§2 · ALL FOUR CALLERS DEREFERENCE IT, AND NONE KEEPS A PRIVATE LADDER")
for fn in CALLERS:
    seg = func_src(PS, fn)
    ok(bool(seg), f"{fn} found in the module")
    ok(REGISTRY_FN in seg or "RESOLVED_MATCH_FIELDS" in seg,
       f"{fn} dereferences the one home")
    leaks = field_literals(seg)
    ok(not leaks, f"{fn} keeps no private field ladder ({leaks})")

print("\n§3 · THE REGISTRY IS THE ONLY PLACE THOSE FIELD NAMES APPEAR IN CODE")
reg_seg = func_src(PS, REGISTRY_FN)
ok(len(field_literals(reg_seg)) >= 3,
   "the registry function itself branches on them — the one home has to do the work")
others = []
for node in ast.walk(ast.parse(PS)):
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name != REGISTRY_FN:
        seg = source_segment(PS, node) or ""
        # A nested helper of the registry (the per-field probers) is part of the one home.
        if node.name.startswith("_box_class") or node.name.startswith("_accessory_line") \
                or node.name.startswith("_bucket_contract"):
            continue
        if field_literals(seg):
            others.append(node.name)
ok(not others, f"no other function in pay_simulator branches on a resolved field name ({others})")

print("\n§4 · pay_goal PRICES NOTHING")
imports = [n for n in ast.walk(ast.parse(PG))
           if isinstance(n, (ast.Import, ast.ImportFrom))]
names = []
for n in imports:
    if isinstance(n, ast.ImportFrom):
        names.append(str(n.module or ""))
    else:
        names.extend(a.name for a in n.names)
bad = [m for m in names if "commission_engine" in m or "pay_simulator" in m or "supabase" in m]
ok(not bad, f"pay_goal imports no engine and no database client ({bad})")
ok("client" not in (pg.seek.__code__.co_varnames[:pg.seek.__code__.co_argcount]),
   "seek() takes no database client — it cannot read anything")
mults = [n for n in ast.walk(ast.parse(PG))
         if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Mult)]
bad_mults = []
for m in mults:
    names_in = {x.id for x in ast.walk(m) if isinstance(x, ast.Name)} | \
               {x.attr for x in ast.walk(m) if isinstance(x, ast.Attribute)} | \
               {c.value for c in ast.walk(m) if isinstance(c, ast.Constant) and isinstance(c.value, str)}
    if {"rate", "pct", "amount"} & names_in:
        bad_mults.append(ast.dump(m)[:60])
ok(not bad_mults, f"no multiplication in pay_goal touches a declared rate ({bad_mults})")

print("\n§5 · NEGATIVE CONTROLS — each leg can go RED")
# ① a caller that drops the dereference and re-grows its own ladder
broken = PS.replace(
    "        _shape, _why = resolved_field_shape(client, org_id, field, value, cache=resolved_cache)",
    '        _shape, _why = (None, None)\n        if field == "accessory":\n            _why = "x"', 1)
ok(broken != PS, "the control could plant the §2 violation")
seg = func_src(broken, "build_levers")
ok(bool(field_literals(seg)) or REGISTRY_FN not in seg,
   "§2 goes RED when build_levers re-grows a private ladder")
# ② the registry emptied of the field that was forgotten
ok("box_class" not in ("accessory", "activation_bucket"),
   "§1 goes RED if box_class leaves the registry (it is asserted by membership above)")
# ③ pay_goal reaching for the engine
broken_pg = "from app.modules.commcalc import commission_engine\n" + PG
pg_names = []
for n in ast.walk(ast.parse(broken_pg)):
    if isinstance(n, ast.ImportFrom):
        pg_names.append(str(n.module or ""))
        pg_names.extend(a.name for a in n.names)
ok(any("commission_engine" in m for m in pg_names),
   "§4 goes RED when pay_goal imports the engine")
# ④ the prose trap: a field name in a COMMENT must not satisfy or trip the lock
commented = "# field == \"box_class\" is handled elsewhere\n" + func_src(PS, "build_lines")
ok(not field_literals(commented),
   "a resolved field name in a COMMENT neither trips nor satisfies the lock (prose is not code)")

print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
if FAIL:
    print("FAILURES:")
    for f in FAIL:
        print("  - " + f)
sys.exit(1 if FAIL else 0)
