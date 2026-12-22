"""PROOF HARNESS + LOCK — §CORE-108, "a recorded position names who may see it". DB-free, network-free.

THE DEFECT, measured on production 2026-12-22 by the access probe's blast-radius sweep (§CORE-42,
run 357, rotation module `storevisit`, whose own door measured sound). Of the 545 plain reads this
platform serves across its operational modules, swept as a tenant admin, exactly ONE answered with a
person's coordinates — `GET /storeops/timeclock/list`, 384,430 bytes carrying non-null `gps_lat`,
`gps_lng`, `gps_accuracy_m` and their three clock-out twins — and `GET /marketing/events/{event_id}`
publishes a check-in's three the same way (code-proved; that tenant holds one check-in and it carries
no fix, so an empty table hid it).

KEEPING a position and DISCLOSING one are two halves of one promise. The first had a registry of
every relation that stores a fix, a platform-wide sweep and a lock (`core/geo_retention`, §CORE-31).
The second had a redactor with ONE caller, in `storevisit`, whose docstring said the question was
"answered here, once, for both reads" and whose index entry said the coordinates were "stripped from
any non-manager read". A sentence cannot go red (§CORE-88).

WHAT IS PROVED
  §A  The one home reads its columns from the retention registry, never from a copy, and an
      unregistered relation RAISES rather than being published.
  §B  The redaction keeps exactly what a PURGE keeps — the verdict and the distance — so a redacted
      row and a purged row are indistinguishable to every flag, report and export.
  §C  ★ NO LOCKOUT ★ — a manager sees every coordinate their span already reached, and a person
      always reads their own position back (§23.5).
  §D  Every disclosure argument must be STATED: no default may decide who sees a position.
  §E  LOCK: every READ of a registered relation dereferences the one home, named route by named
      route, as an EXACT set and never a lower bound.
  §F  LOCK: ★ the ABSENCE half ★ — the whole module tree is swept from `ast` and RATCHETED per
      module, so a module nobody has looked at reds the build instead of waiting for a probe run.
  §G  LOCK: no second copy — the coordinate column names are spelled in the one homes alone.

Run from backend/:   python3 harness_location_disclosure_lock.py
Exit 0 = every claim holds.  Exit 1 = a reader stopped asking, or a second copy appeared.
"""
import ast
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app.core import location_disclosure as ld            # noqa: E402
from app.modules.core import geo_retention as gr          # noqa: E402

PASS = FAIL = 0
HERE = os.path.dirname(os.path.abspath(__file__))
MODULES = os.path.join(HERE, "app", "modules")

#: How the one home is reached. A reader naming any of these has asked.
ONE_HOME_NEEDLES = ("location_disclosure", "_ldisc")

#: The READS that must ask, route path by route path. An EXACT set: adding a sibling cannot satisfy
#: it, and removing one is a build failure rather than a quiet un-wiring.
WIRED_READS = {
    ("storeops", "timeclock_list"),
    ("marketing", "get_event"),
    ("storevisit", "list_visits"),
    ("storevisit", "get_visit"),
}

#: The reads that do NOT ask, each with the reason it needs none — a REASONED INVENTORY, not a
#: ratchet count, so the set is EXACT: a read that starts publishing a position reds the build on
#: the day it appears rather than on the day a probe run lands on its module (§CORE-88: look for the
#: absence; §CORE-102's §F one step stricter). Every reason is proved non-stale by §F2 below, which
#: reads the function's own source: `narrow` must select NAMED columns and no coordinate among them,
#: `own_rows_only` must bind the caller's own employee id.
NOT_ASKED = {
    ("marketing", "checkin_retention"):
        ("narrow", "counts and purge dates only — `select('id,purge_after_date')`; the index entry "
                   "for GET /core/location-fixes/retention says COUNTS ONLY, never a coordinate"),
    ("marketing", "my_checkins"):
        ("own_rows_only", "§23.5's transparency promise — a person's OWN readings, bound to the "
                          "caller's employee_id server-side, and it is the one read that MUST show "
                          "a coordinate"),
    ("storeops", "staffing_heatmap"):
        ("narrow", "`select('clock_in,clock_out')` — the times, to count coverage; no fix column is "
                   "fetched at all"),
    ("storevisit", "get_visit_action"):
        ("projected", "reads the visit row to lift SIX named sign-off fields out of it; the row "
                      "itself is never returned, so no coordinate reaches the response"),
}

#: WHY a write is not in scope. A write returns the row the caller just made about THEMSELVES, or —
#: for a manager checking in a teammate whose phone is dead — a row only a manager may create. The
#: question this lock asks is a READ's. Stated here rather than left as an unexplained omission.
WRITE_EXEMPTION = ("a write returns the row its own caller just created; where it may create one "
                   "about somebody else the route's own gate already requires a manager")


def ok(cond, label):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print("FAIL %s" % label)


def _py_files():
    for root, _dirs, files in os.walk(MODULES):
        for f in files:
            if f.endswith(".py"):
                yield os.path.join(root, f)


def _module_of(path):
    rel = os.path.relpath(path, MODULES)
    return rel.split(os.sep)[0]


def _tables():
    return {e["table"] for e in gr.LOCATION_RELATIONS}


def _reads_a_position(body_src, tables):
    return any(('table("%s")' % t) in body_src or ("table('%s')" % t) in body_src for t in tables)


def _is_get_route(fn):
    for d in fn.decorator_list:
        src = ast.unparse(d)
        if src.startswith("router.get(") or ".get(" in src and "router" in src:
            return True
    return False


def _calls(fn):
    out = set()
    for n in ast.walk(fn):
        if isinstance(n, ast.Call):
            f = n.func
            if isinstance(f, ast.Name):
                out.add(f.id)
            elif isinstance(f, ast.Attribute):
                out.add(f.attr)
    return out


_ALL_FIX_COLS = {c for e in gr.LOCATION_RELATIONS for c in gr.fix_columns_for(e)}


def _string_literals(src):
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return set()
    return {n.value for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str)}


def _returns_a_whole_row(src):
    """Does this function hand a row it fetched straight back? Asked of the TREE: the names a
    `select("*")` chain is assigned to, against the names its `return` publishes — a text search
    would be satisfied by a mention in a docstring (§CORE-32)."""
    tree = ast.parse(src)
    rowy = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Assign) and 'select("*")' in ast.unparse(n.value):
            for t in n.targets:
                for sub in ast.walk(t):
                    if isinstance(sub, ast.Name):
                        rowy.add(sub.id)
        # `visit = v[0]` carries the row on
        if isinstance(n, ast.Assign) and isinstance(n.value, ast.Subscript):
            base = n.value.value
            if isinstance(base, ast.Name) and base.id in rowy:
                for t in n.targets:
                    for sub in ast.walk(t):
                        if isinstance(sub, ast.Name):
                            rowy.add(sub.id)
    for n in ast.walk(tree):
        if isinstance(n, ast.Return) and n.value is not None:
            for sub in ast.walk(n.value):
                if isinstance(sub, ast.Name) and sub.id in rowy:
                    return True
    return False


def _function_source(module, name):
    """The source of ONE function of ONE module, read from the tree — never a text search, which
    would match a mention of the name in prose (§CORE-32)."""
    for path in _py_files():
        if _module_of(path) != module:
            continue
        src = open(path, encoding="utf8").read()
        if name not in src:
            continue
        try:
            tree = ast.parse(src)
        except SyntaxError:
            continue
        for n in ast.walk(tree):
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name:
                return ast.unparse(n)
    return None


def sweep():
    """Every function in the module tree that READS a registered relation, and whether it asks.

    `asks` is resolved as a CALL-GRAPH FIXPOINT inside each file — a route that delegates to a
    helper which asks has asked — never a hand-kept list of helper names.
    """
    tables = _tables()
    found = {}
    for path in _py_files():
        src = open(path, encoding="utf8").read()
        if not any(t in src for t in tables):
            continue
        try:
            tree = ast.parse(src)
        except SyntaxError:
            continue
        fns = {n.name: n for n in ast.walk(tree)
               if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
        direct = {name: any(needle in ast.unparse(fn) for needle in ONE_HOME_NEEDLES)
                  for name, fn in fns.items()}
        asks = dict(direct)
        for _ in range(8):                       # fixpoint; depth here is 2, 8 is slack
            changed = False
            for name, fn in fns.items():
                if asks.get(name):
                    continue
                if any(asks.get(c) for c in _calls(fn)):
                    asks[name] = True
                    changed = True
            if not changed:
                break
        for name, fn in fns.items():
            if not _is_get_route(fn):
                continue
            if not _reads_a_position(ast.unparse(fn), tables):
                continue
            found[(_module_of(path), name)] = bool(asks.get(name))
    return found


# ═══════════════════════════════════════════════════════════════════════════════════════════════
print("§A  the columns come from the registry, never from a copy")
for entry in gr.LOCATION_RELATIONS:
    ok(ld.fix_columns(entry["relation"]) == gr.fix_columns_for(entry),
       "A1 %s columns are the registry's" % entry["relation"])
    ok(ld.fix_columns(entry["table"]) == gr.fix_columns_for(entry),
       "A2 %s is reachable by its table name" % entry["table"])
try:
    ld.fix_columns("storeops.not_registered_anywhere")
    ok(False, "A3 an unregistered relation must raise")
except LookupError:
    ok(True, "A3")
except Exception:
    ok(False, "A3 an unregistered relation raised the wrong thing")

_ROW = {c: 1.0 for e in gr.LOCATION_RELATIONS for c in gr.fix_columns_for(e)}

print("§B  a redacted row keeps exactly what a purge keeps")
for entry in gr.LOCATION_RELATIONS:
    kept = {"employee_id": "E1", "decision": "inside", "distance_m": 12, "hours": 8}
    row = {**{c: 1.0 for c in gr.fix_columns_for(entry)}, **kept}
    out = ld.visible_rows(entry["relation"], [row], may_see_all=False,
                          own_employee_ids=frozenset(), employee_field="employee_id")[0]
    ok(all(out[c] is None for c in gr.fix_columns_for(entry)),
       "B1 %s coordinates cleared" % entry["table"])
    ok(all(out[k] == v for k, v in kept.items()), "B2 %s verdict survives" % entry["table"])
    ok(row[gr.fix_columns_for(entry)[0]] == 1.0, "B3 %s input not mutated" % entry["table"])
# the purge clears the SAME columns it does — one posture, not two
for entry in gr.LOCATION_RELATIONS:
    ok(set(gr.cleared_columns(entry) if hasattr(gr, "cleared_columns") else gr.fix_columns_for(entry))
       == set(ld.fix_columns(entry["relation"])),
       "B4 %s purge and redaction clear one set" % entry["table"])

print("§C  ★ NO LOCKOUT ★")
row = {"employee_id": "E1", **{c: 1.0 for c in ld.fix_columns("timelog")}}
ok(ld.visible_rows("timelog", [row], may_see_all=True, own_employee_ids=frozenset(),
                   employee_field="employee_id")[0] == row, "C1 a manager sees everything")
own = ld.visible_rows("timelog", [row], may_see_all=False, own_employee_ids=frozenset({"E1"}),
                      employee_field="employee_id")[0]
ok(own["gps_lat"] == 1.0, "C2 a person reads their own position back")
ok(ld.caller_may_see_fixes("", "") is False, "C3 an unidentifiable caller is not a manager")
ok(ld.caller_own_employee_ids("", "") == frozenset(), "C4 and owns no row")

# ── §C5 ─ A PREDICATE MAY ONLY READ WHAT ITS IDENTITY READ ASKS FOR ───────────────────────────────
# MEASURED AGAINST THE DEPLOY, 2026-12-22, and it was ★ A LOCKOUT ★: the manager test inherited from
# `storevisit` compared `au["org_id"]`, and `_caller_app_user` selects
# `role,employee_id,market,store_code,store_codes` and nothing else — so the comparison answered
# "another tenant's membership" for EVERY caller and the Time Clock list blanked a manager's own map
# link. Invisible in storevisit, where no visit carries a fix. A key read off a row the query never
# fetched is not a strict check; it is a check that cannot pass, and no test with a hand-built double
# can see it, because the double carries whatever keys the test typed. Asked of BOTH TREES.
_identity_src = _function_source("storeops", "_caller_app_user")
ok(_identity_src is not None, "C5a the identity read was found")
_selected = set()
if _identity_src:
    # Only the arguments of a `.select(...)` call — a docstring listing the columns in prose is NOT
    # the query, and reading one would let the prose satisfy the check (§CORE-32).
    for _n in ast.walk(ast.parse(_identity_src)):
        if (isinstance(_n, ast.Call) and isinstance(_n.func, ast.Attribute)
                and _n.func.attr == "select"):
            for _a in _n.args:
                if isinstance(_a, ast.Constant) and isinstance(_a.value, str):
                    _selected |= {c.strip() for c in _a.value.split(",") if c.strip()}
ok(_selected, "C5b the identity read's selected columns were read from its tree")
_pred_src = None
_ld_tree = ast.parse(open(os.path.join(HERE, "app", "core", "location_disclosure.py"),
                          encoding="utf8").read())
for _n in ast.walk(_ld_tree):
    if isinstance(_n, ast.FunctionDef) and _n.name == "caller_may_see_fixes":
        _pred_src = _n
ok(_pred_src is not None, "C5c the predicate was found")
_read_keys = set()
if _pred_src is not None:
    for _n in ast.walk(_pred_src):
        if (isinstance(_n, ast.Call) and isinstance(_n.func, ast.Attribute)
                and _n.func.attr == "get" and isinstance(_n.func.value, ast.Name)
                and _n.func.value.id == "au" and _n.args
                and isinstance(_n.args[0], ast.Constant)):
            _read_keys.add(_n.args[0].value)
ok(_read_keys, "C5d the predicate reads at least one column off the identity row (anti-vacuity)")
ok(_read_keys <= _selected,
   "C5e the predicate reads %s, which the identity read does not select (it selects %s) — a check "
   "that cannot pass is a LOCKOUT, not a strict gate"
   % (sorted(_read_keys - _selected), sorted(_selected)))

print("§D  no default may decide who sees a position")
import inspect  # noqa: E402
_sig = inspect.signature(ld.visible_rows)
for _name in ("may_see_all", "own_employee_ids", "employee_field"):
    _p = _sig.parameters[_name]
    ok(_p.kind is inspect.Parameter.KEYWORD_ONLY and _p.default is inspect.Parameter.empty,
       "D1 %s must be stated" % _name)
_sig2 = inspect.signature(ld.visible_rows_for_caller)
for _name in ("authorization", "org_id", "employee_field"):
    ok(_sig2.parameters[_name].default is inspect.Parameter.empty,
       "D2 %s must be stated" % _name)

print("§E  every wired read dereferences the one home")
_FOUND = sweep()
ok(_FOUND, "E0 the sweep found reads at all (anti-vacuity)")
_asking = {k for k, v in _FOUND.items() if v}
ok(_asking == WIRED_READS,
   "E1 the asking set is exactly the wired set\n     asking:  %s\n     wired:   %s"
   % (sorted(_asking), sorted(WIRED_READS)))
for key in sorted(WIRED_READS):
    ok(_FOUND.get(key) is True, "E2 %s.%s stopped asking" % key)

print("§F  the absence half — every read swept, and every exemption reasoned")
_unasked = {k for k, v in _FOUND.items() if not v}
ok(_unasked == set(NOT_ASKED),
   "F1 a read of a stored position neither asks nor says why\n     unasked: %s\n     declared: %s"
   % (sorted(_unasked), sorted(NOT_ASKED)))
_SRC = {}
for _path in _py_files():
    _SRC[_module_of(_path)] = _SRC.get(_module_of(_path), "") + open(_path, encoding="utf8").read()
for (_mod, _fn), (_kind, _why) in sorted(NOT_ASKED.items()):
    ok(_kind in ("narrow", "own_rows_only", "projected"), "F2a %s.%s kind" % (_mod, _fn))
    ok(len(_why.split()) >= 6, "F2b %s.%s reason is words, not a shrug" % (_mod, _fn))
    _fnsrc = _function_source(_mod, _fn)
    ok(_fnsrc is not None, "F2c %s.%s was not found to read its reason against" % (_mod, _fn))
    if _fnsrc is None:
        continue
    if _kind == "narrow":
        ok('select("*")' not in _fnsrc and "select('*')" not in _fnsrc,
           "F2d %s.%s is declared narrow and selects everything" % (_mod, _fn))
        ok(not (_ALL_FIX_COLS & _string_literals(_fnsrc)),
           "F2e %s.%s is declared narrow and names a coordinate column" % (_mod, _fn))
    elif _kind == "projected":
        ok(not (_ALL_FIX_COLS & _string_literals(_fnsrc)),
           "F2g %s.%s is declared projected and names a coordinate column" % (_mod, _fn))
        ok(not _returns_a_whole_row(_fnsrc),
           "F2h %s.%s is declared projected and RETURNS the row it read" % (_mod, _fn))
    else:
        ok("employee_id" in _fnsrc, "F2f %s.%s is declared own-rows-only and binds no person"
           % (_mod, _fn))
ok(bool(WRITE_EXEMPTION.strip()), "F3 the write exemption states its reason")

print("§G  no second copy of the coordinate columns, and none of the blanking")
_ld_src = open(os.path.join(HERE, "app", "core", "location_disclosure.py"), encoding="utf8").read()
ok("strip_fix_columns" in _ld_src,
   "G0 the one home DELEGATES the blanking rather than keeping a second copy of it")
ok(not (_ALL_FIX_COLS & _string_literals(_ld_src)),
   "G0b the one home spells no coordinate column of its own")
_ALL_COLS = _ALL_FIX_COLS
_ONE_HOMES = {os.path.join(HERE, "app", "core", "location_disclosure.py"),
              os.path.join(MODULES, "core", "store_geofence.py"),
              os.path.join(MODULES, "core", "geo_retention.py")}
for path in _py_files():
    if path in _ONE_HOMES:
        continue
    src = open(path, encoding="utf8").read()
    try:
        tree = ast.parse(src)
    except SyntaxError:
        continue
    lits = {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
    # A capture path WRITES these columns by name and must; a lock on the write side is §CORE-31's.
    spelled = lits & _ALL_COLS
    if spelled and "/router.py" not in path.replace(os.sep, "/"):
        ok(False, "G1 %s spells %s outside the one homes" % (os.path.relpath(path, HERE), sorted(spelled)))
ok(True, "G1 swept")
ok(set(ld.ONE_HOME_ENTRY_POINTS) == {n for n in dir(ld)
                                     if not n.startswith("_") and callable(getattr(ld, n))
                                     and getattr(getattr(ld, n), "__module__", "") == ld.__name__},
   "G2 the module's public surface is exactly its declared entry points")

print()
print("=" * 78)
print("location disclosure lock: %d passed, %d failed" % (PASS, FAIL))
sys.exit(1 if FAIL else 0)
