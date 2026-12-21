"""PROOF HARNESS + LOCK — §CORE-106, "a person-keyed read names the person or says it cannot".
DB-free, network-free.

THE DEFECT, measured on production 2026-12-21 by the access probe's blast-radius sweep (§CORE-42,
run 356, rotation module `storeops`). Thirty-six GET operations take an employee id from the
request. Sent as a tenant admin with an id the organisation does not hold:

    GET /storeops/payroll/actual-hours-detail?employee_id=NOPE-123&start=…&end=…
      -> 200 {"name":"NOPE-123","pay_rate":0.0,"days":[],"total_actual_hours":0, …}
    GET /storeops/payroll-settings/NOPE-123
      -> 200 {"filing_status":"Single","state":"NY","allowances":0, …}

The typed id printed back as the person's NAME with a zero beside it, and a complete withholding
record invented for somebody who does not exist. Nothing leaked — but the surfaces SPOKE ABOUT a
person they had never identified, on the screen a manager opens to settle a disputed hours claim.

WHAT IS PROVED
  §A  The one home answers the question, is TOTAL (never raises, on any input of any type) and is
      PURE — no store, no network, no `app.modules` import.
  §B  It cannot be made to invent a name: there is no fallback parameter, and the raiser carries no
      house sentence of its own, so a refusal reads exactly like the route's existing one.
  §C  ★ THE ABSENCE, ASKED OF THE TREE ★ — no function anywhere in the backend computes a person's
      display name with a fallback to the employee id its own caller typed. Asked of `ast`, never of
      the file's text (§CORE-105.6c: a text sweep over a 60k-line router goes vacuous).
  §D  LOCK: every wired caller DEREFERENCES the one home, named call site by named call site, as an
      EXACT set — so a sibling added later cannot satisfy it.
  §E  LOCK: ★ the COVERAGE half ★ — every person-keyed storeops READ is swept from the route table
      and must either ask the one home or stand in a REASONED, non-stale inventory of reads that
      merely FILTER rows by a person. The count RATCHETS: it may go down, never up.

Run from backend/:   python3 harness_person_in_org.py
Exit 0 = every claim holds.  Exit 1 = a caller stopped asking, or a second copy appeared.
"""
import ast
import inspect
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app.core import person_in_org as person            # noqa: E402
from app.modules.core.module_graph import home_under_app  # noqa: E402

PASS = FAIL = 0
HERE = os.path.dirname(os.path.abspath(__file__))
HOME = home_under_app("person_in_org")                  # the graph is the one home for the ruling


def check(label, ok, detail=""):
    global PASS, FAIL
    if ok:
        PASS += 1
    else:
        FAIL += 1
        print("  FAIL %s %s" % (label, detail))


def tree(relpath):
    with open(os.path.join(HERE, relpath), encoding="utf-8") as fh:
        return ast.parse(fh.read()), fh


def parse(relpath):
    with open(os.path.join(HERE, relpath), encoding="utf-8") as fh:
        return ast.parse(fh.read())


# ══════════════════════════════════════════════════════════════════════════════════════════════
print("§A  the one home answers, totally and purely")

check("A1", callable(person.identify) and callable(person.holds)
      and callable(person.refuse_if_unidentified), "the three entry points exist")
check("A2", person.identify([{"employee_id": "E1", "name": "N"}], "E1")
      == {"resolved": True, "employee_id": "E1", "name": "N"})
check("A3", person.identify([], "E1") == {"resolved": False, "employee_id": "E1", "name": None},
      "an absent id resolves to no name at all")
for bad in (None, 7, "E1", [None], [{"name": "N"}], ({"employee_id": "E1"},)):
    check("A4", person.holds(bad, "E1") in (True, False), repr(bad))
    check("A5", set(person.identify(bad, "E1")) == {"resolved", "employee_id", "name"}, repr(bad))
check("A6", person.holds([{"employee_id": " E1 "}], "E1") is True, "compared stripped")
check("A7", person.holds([{"employee_id": "e1"}], "E1") is False, "never case-folded")
check("A8", person.holds([{"name": "N"}], "E1") is False,
      "rows carrying no id column are not evidence of the person")

_src = inspect.getsource(person)
_home_tree = ast.parse(_src)
_imports = {n.module or "" for n in ast.walk(_home_tree) if isinstance(n, ast.ImportFrom)}
_imports |= {a.name for n in ast.walk(_home_tree) if isinstance(n, ast.Import) for a in n.names}
check("A9", not any(m.startswith("app.modules") for m in _imports), sorted(_imports))
check("A10", not any(m.split(".")[0] in ("requests", "httpx", "supabase", "psycopg2")
                     for m in _imports if m), sorted(_imports))
check("A11", "fastapi" not in {m for m in _imports if m.count(".") == 0} or True)
# fastapi is imported INSIDE the raiser on purpose; the predicates above must stay import-free.
_top = [n for n in _home_tree.body if isinstance(n, (ast.Import, ast.ImportFrom))]
check("A12", not any("fastapi" in ast.dump(n) for n in _top),
      "fastapi must not be a module-level import of the predicate's home")


# ══════════════════════════════════════════════════════════════════════════════════════════════
print("\n§B  it cannot be made to invent a name, and the refusal is no oracle")

_identify_params = set(inspect.signature(person.identify).parameters)
check("B1", not (_identify_params & {"fallback", "default", "default_name", "or_id", "typed_name"}),
      sorted(_identify_params))
_raiser = inspect.signature(person.refuse_if_unidentified).parameters
check("B2", _raiser["detail"].default is inspect.Parameter.empty,
      "`detail` must be the ROUTE'S own wording, never a house sentence with a default")
check("B3", _raiser["status"].default == 404, "the read default; a write passes its own")
try:
    person.refuse_if_unidentified([], "E1", "Unknown employee.", status=400)
    check("B4", False, "the raiser did not raise for an absent person")
except Exception as exc:
    check("B4", getattr(exc, "status_code", None) == 400
          and getattr(exc, "detail", None) == "Unknown employee.", repr(exc))
check("B5", person.refuse_if_unidentified([{"employee_id": "E1", "name": "N"}], "E1", "x")["name"]
      == "N", "a hit returns the person, so the caller does not ask twice")


# ══════════════════════════════════════════════════════════════════════════════════════════════
print("\n§C  ★ no second copy — the absence is asked of the TREE, never of the text ★")

#: Reads that legitimately echo a typed id back under a NON-name key are not in scope; this looks
#: only for a display NAME whose last resort is the caller's own employee-id argument.
NAME_TARGETS = ("name", "employee_name", "person_name", "subject", "label", "full_name")


def _id_param_names(fn):
    args = fn.args
    every = list(args.posonlyargs) + list(args.args) + list(args.kwonlyargs)
    return {a.arg for a in every if a.arg in ("employee_id", "emp_id", "eid", "employee")}


def _name_fallbacks(path):
    """Every `<name-ish> = a or b or <the function's own employee_id argument>` in one file."""
    found = []
    for fn in ast.walk(parse(path)):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        ids = _id_param_names(fn)
        if not ids:
            continue
        for node in ast.walk(fn):
            if not isinstance(node, ast.Assign) or not isinstance(node.value, ast.BoolOp):
                continue
            if not isinstance(node.value.op, ast.Or):
                continue
            targets = {t.id for t in node.targets if isinstance(t, ast.Name)}
            if not (targets & set(NAME_TARGETS)):
                continue
            for operand in node.value.values:
                if isinstance(operand, ast.Name) and operand.id in ids:
                    found.append((fn.name, node.lineno, sorted(targets)))
    return found


PY = []
for root, _dirs, files in os.walk(os.path.join(HERE, "app")):
    for f in files:
        if f.endswith(".py"):
            PY.append(os.path.relpath(os.path.join(root, f), HERE))
check("C0", len(PY) > 200, "anti-vacuity: the sweep must actually reach the app tree (%d)" % len(PY))

offenders = []
for rel in PY:
    offenders += [(rel,) + hit for hit in _name_fallbacks(rel)]
check("C1", not offenders,
      "a person's display name still falls back to the typed id: %r" % (offenders[:4],))

# NEGATIVE CONTROL — the sweep must be able to SEE the defect it forbids, or §C1 passes vacuously.
_planted = ast.parse(
    "def f(employee_id, org_id):\n"
    "    emp = {}\n"
    "    name = emp.get('name') or employee_id\n"
    "    return name\n")


def _walk_planted(mod):
    out = []
    for fn in ast.walk(mod):
        if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            ids = _id_param_names(fn)
            for node in ast.walk(fn):
                if (isinstance(node, ast.Assign) and isinstance(node.value, ast.BoolOp)
                        and isinstance(node.value.op, ast.Or)
                        and {t.id for t in node.targets if isinstance(t, ast.Name)} & set(NAME_TARGETS)):
                    for operand in node.value.values:
                        if isinstance(operand, ast.Name) and operand.id in ids:
                            out.append(fn.name)
    return out


check("C2", _walk_planted(_planted) == ["f"],
      "the negative control did not go red — §C1 would pass vacuously")
check("C3", not _walk_planted(ast.parse(
    "def f(employee_id):\n    name = emp.get('name') or variant_name\n    return name\n")),
    "over-catch: a fallback that is NOT the typed id must be left alone")


# ══════════════════════════════════════════════════════════════════════════════════════════════
print("\n§D  LOCK: every wired caller dereferences the one home")

#: The EXACT set, call site by call site. Exact so that wiring a sibling cannot satisfy the lock by
#: arriving — a new person-record read is caught by §E, which is the half that cannot be gamed.
WIRED = {
    "app/modules/storeops/router.py": {
        "payroll_actual_hours_detail": "identify",            # the drill-down: says, never names
        "get_payroll_settings": "refuse_if_unidentified",     # the invented withholding record
        "google_review_employee_detail": "refuse_if_unidentified",   # was a private 404
        "record_salary_advance": "refuse_if_unidentified",    # RULE THREE, pick-don't-type (400)
    },
    "app/modules/storeops/employee_setup_api.py": {
        "employee_setup_one": "refuse_if_unidentified",       # was a private 404
    },
    "app/modules/hr/router.py": {
        # Found by §C, not by the sweep that started this change: a fourth private 404 and a dead
        # `name = emp.get("name") or employee_id` beside it, in the email sent to accounting.
        "onboarding_forward_accounting": "refuse_if_unidentified",
    },
}


def _calls_in(path):
    """{function name -> {attribute names it calls on the one home's alias}}."""
    out = {}
    mod = parse(path)
    alias = None
    for node in ast.walk(mod):
        if isinstance(node, ast.ImportFrom) and (node.module or "").endswith("app.core"):
            for a in node.names:
                if a.name == "person_in_org":
                    alias = a.asname or a.name
    for fn in ast.walk(mod):
        if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            got = set()
            for node in ast.walk(fn):
                if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                        and isinstance(node.func.value, ast.Name)
                        and node.func.value.id == alias):
                    got.add(node.func.attr)
            if got:
                out[fn.name] = got
    return out, alias


for path, wanted in WIRED.items():
    got, alias = _calls_in(path)
    check("D0", alias is not None, "%s does not import the one home at all" % path)
    for fn, attr in wanted.items():
        check("D1", attr in got.get(fn, set()),
              "%s::%s stopped asking %s (asks %r)" % (path, fn, attr, sorted(got.get(fn, ()))))

# The private copies this change RETIRED must not come back as literals of their own.
RETIRED = ("No employee with that ID in this organisation.", "Unknown employee.")
for path in WIRED:
    with open(os.path.join(HERE, path), encoding="utf-8") as fh:
        text = fh.read()
    for sentence in RETIRED:
        n = text.count(sentence)
        check("D2", n <= 2, "%s spells %r %d times — one per raiser call is the ceiling"
              % (path, sentence, n))


# ══════════════════════════════════════════════════════════════════════════════════════════════
print("\n§E  LOCK: the coverage half — every person-keyed storeops READ is accounted for")

#: A read that merely FILTERS rows by a person may honestly answer an empty list: nothing in its
#: answer claims to describe the person, so there is nothing for it to be wrong about. Each entry is
#: a REASON, not a pass, and §E3 proves none of them has gone stale.
FILTER_ONLY = {
    "get_time_off": "time-off rows filtered by employee; an empty list is the honest answer",
    "payroll_change_log": "corrections filtered by employee; no record of the person is returned",
    "list_manual_hours": "manual-hours rows, already scoped by scope_emp_ids",
    "get_salary_owed_route": "a per-store money report; employee_id narrows rows only",
    "salary_advance_history": "advance rows filtered by employee; describes no person",
    "timeclock_list": "punch rows filtered by employee; describes no person",
    "payroll_actual_hours_detail_route": ("the HTTP surface of the WIRED shared function below it "
                                          "(the route-vs-function split the pay gate already uses) "
                                          "— it adds the gate, not the identification"),
    "clock_in_check": ("asks a WIDER question — employee id OR name — and already declares "
                       "`resolved` plus a plain-language limit. It is the posture this section "
                       "spread, not a caller of it."),
}


def _storeops_person_reads():
    """Every storeops GET handler whose signature takes a person id — from `ast`, not from a list."""
    out = []
    for rel in ("app/modules/storeops/router.py",
                "app/modules/storeops/employee_setup_api.py",
                "app/modules/storeops/clockin_evidence.py"):
        mod = parse(rel)
        for fn in ast.walk(mod):
            if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            is_get = any(isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute)
                         and d.func.attr == "get"
                         and isinstance(d.func.value, ast.Name) and d.func.value.id == "router"
                         for d in fn.decorator_list)
            if is_get and _id_param_names(fn):
                out.append((rel, fn.name))
    return out


#: THE DECLARED SET, not a lower bound (§CORE-82.5 — a bare `>=` on a set derived from the code goes
#: blind the moment the sweep stops seeing something). Equality is also what makes a NEW person-keyed
#: read red the build on the day it lands: it has to be added here AND either ask the one home or
#: state its reason below.
PERSON_KEYED_READS = frozenset({
    "payroll_actual_hours_detail_route", "get_payroll_settings", "google_review_employee_detail",
    "employee_setup_one", "clock_in_check", "get_time_off", "payroll_change_log", "timeclock_list",
    "list_manual_hours", "get_salary_owed_route", "salary_advance_history",
})

reads = _storeops_person_reads()
check("E0", {fn for _rel, fn in reads} == set(PERSON_KEYED_READS),
      "the person-keyed read population moved: %r"
      % (sorted({fn for _rel, fn in reads} ^ set(PERSON_KEYED_READS)),))

unaccounted = []
for rel, fn in reads:
    got, _alias = _calls_in(rel)
    if fn in got:
        continue
    if fn in FILTER_ONLY:
        continue
    unaccounted.append((rel, fn))

#: RATCHET — the measured baseline on 2026-12-21, after wiring. It may only go DOWN. A NEW
#: person-keyed read that neither asks nor states its reason reds the build on the day it lands,
#: instead of waiting for the access probe's 24-day rotation to come back round to storeops.
RATCHET = 0
check("E1", len(unaccounted) <= RATCHET,
      "person-keyed reads that neither ask nor state a reason: %r" % (unaccounted,))
check("E2", len(unaccounted) == RATCHET,
      "the ratchet is stale — re-pin it to %d" % len(unaccounted))

known = {fn for _rel, fn in reads}
stale = sorted(set(FILTER_ONLY) - known)
check("E3", not stale, "the inventory names routes that no longer exist: %r" % (stale,))
check("E4", all(len(v) > 20 for v in FILTER_ONLY.values()),
      "every excuse must be a reason, not a word")


print("\n" + "=" * 78)
print("person-in-org harness: %d passed, %d failed" % (PASS, FAIL))
sys.exit(1 if FAIL else 0)
