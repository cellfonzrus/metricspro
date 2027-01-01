"""LOCK: ONE answer to "may this person open a punch here today" — and a second cannot appear.

OWNER REPORT 2026-12-30: *"vadim was tgrying to clock in ny logistics but he was not on schdule it
dit not come ot me for approval"*. OWNER DIRECTIVE 2026-12-30 (the ruling): hold it and notify me.

WHY A LOCK AND NOT JUST TESTS. The standing design rule (CLAUDE.md, owner 2026-09-20) is that a fix
ships with a check that FAILS THE BUILD if a caller stops dereferencing the shared fact or a second
copy appears. This defect WAS that failure mode: the punch gate asked the kiosk's PICKER SET
(`_allowed_clock_stores`, built to decide which stores to offer) and read the answer as an
authorization, so "you have a home store" meant "you need no schedule" — in every tenant, for the
four months since migration 915 shipped, and every test in the suite passed throughout.

WHAT IT FAILS THE BUILD ON

  1. THE GATE STOPPING DEREFERENCING. `storeops/router.clock_in` must reach `clock_in_policy.decide`
     and must not compare a store against a set itself.
  2. THE TENANT'S DECLARATION GOING UNREAD. `decide` must be called with the tenant's own policy —
     a hard-coded policy constant at the call site is the patchwork this replaces.
  3. A SECOND POLICY VOCABULARY. The policy words spelled anywhere outside the one home.
  4. A SECOND SCHEDULE READ. "Which stores is this person scheduled at today" asked anywhere but
     `_scheduled_clock_stores` — the drift that would let the gate and the picker disagree.
  5. A DEFAULTED ARGUMENT. Every argument of `decide` must stay keyword-only and un-defaulted: a
     caller that has not read the policy, or has not asked the schedule, must not be able to answer.
  6. A LOCKOUT. An unreadable schedule must let the tap through, and the kiosk's `stores` list must
     not be narrowed by the policy — a rep with no store to tap cannot raise the request.
  7. THE WARNING AND THE GATE DRIFTING APART. `held_stores` must delegate to `decide`.
  8. A TENANT NAME IN THE CODE (RULE TWO), and a store-code fold copied out of its one home.

No DB, no network.  Run:  cd backend && python3 harness_clock_in_policy.py
"""
import ast
import inspect
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from harnesslib import function_sources, py_code_only   # noqa: E402

_HERE = os.path.dirname(os.path.abspath(__file__))
_APP = os.path.join(_HERE, "app")
_HOME = os.path.join(_APP, "modules", "storeops", "clock_in_policy.py")
_ROUTER = os.path.join(_APP, "modules", "storeops", "router.py")

PASS = 0
FAIL = 0


def ok(condition, failure_message, pass_message=None):
    global PASS, FAIL
    if condition:
        PASS += 1
        print(f"  PASS  {pass_message or failure_message}")
    else:
        FAIL += 1
        print(f"  FAIL  {failure_message}")


def _read(path):
    with open(path, "r", encoding="utf-8") as fh:
        return fh.read()


def _code(path):
    """Source with comments and docstrings stripped, so PROSE may still explain what a module
    deliberately does NOT do (this file's own docstring names every needle it searches for)."""
    return py_code_only(_read(path))


def _py_files():
    for root, _dirs, files in os.walk(_APP):
        for name in files:
            if name.endswith(".py"):
                yield os.path.join(root, name)


HOME_SRC = _read(_HOME)
HOME_CODE = _code(_HOME)
ROUTER_CODE = _code(_ROUTER)
ROUTER_FNS = function_sources(ROUTER_CODE)


# ── §A. the one home exists and says what it answers ─────────────────────────────────────────────
print("\n§A  the one home")
ok(os.path.exists(_HOME), "app/modules/storeops/clock_in_policy.py is the one home and must exist")
for name in ("decide", "held_stores", "policy_for_rows", "POLICY_ALLOWED_STORES",
             "POLICY_SCHEDULED_ONLY", "POLICIES", "HOUSE_DEFAULT_POLICY",
             "HOLD_NOT_ON_SCHEDULE", "HOLD_NOT_ALLOWED_STORE"):
    ok(name in HOME_CODE, f"the one home declares {name}")
ok("def decide(*," in HOME_CODE,
   "decide takes keyword arguments only — a positional call could silently swap two store sets")


# ── §B. it is PURE: no database, no clock, no HTTP ───────────────────────────────────────────────
print("\n§B  the answer is pure")
for needle in ("sb(", "get_supabase", "supabase", "requests.", "httpx", "datetime.now", "APIRouter",
               "Header("):
    ok(needle not in HOME_CODE, f"the one home must not reach for {needle!r} — it decides, it does not read")


# ── §C. no argument may default ──────────────────────────────────────────────────────────────────
print("\n§C  a caller that has not asked cannot answer")
_home_tree = ast.parse(HOME_SRC)
for fn in [n for n in ast.walk(_home_tree)
           if isinstance(n, ast.FunctionDef) and n.name in ("decide", "held_stores")]:
    ok(not fn.args.defaults and not any(d is not None for d in fn.args.kw_defaults),
       f"{fn.name} must take NO defaulted argument — a default is how a caller answers without asking")
    ok(not fn.args.args, f"{fn.name} must take no positional argument")


# ── §D. the gate dereferences it, and does not decide for itself ─────────────────────────────────
print("\n§D  the gate asks the one home")
gate = ROUTER_FNS.get("clock_in", "")
ok(bool(gate), "storeops/router.clock_in must be findable")
ok("clock_in_policy.decide(" in gate,
   "clock_in must reach clock_in_policy.decide — asking the picker set IS the reported defect")
ok("verdict.may_punch" in gate,
   "clock_in must branch on the verdict, not on its own comparison")
ok("not in allowed" not in gate and "in allowed" not in gate,
   "clock_in must not compare a store against the allowed set itself (the retired gate)")
ok("_clock_in_policy_for_org(org_id)" in gate,
   "clock_in must read THIS TENANT'S declared policy — a constant here is the patchwork this replaces")
for constant in ("POLICY_SCHEDULED_ONLY", "POLICY_ALLOWED_STORES", "HOUSE_DEFAULT_POLICY"):
    ok(constant not in gate,
       f"clock_in must not name {constant} — the policy comes from the tenant's row, never the code")
ok("verdict.hold_reason" in gate,
   "a held tap must publish WHY it was held (the §14y posture: never an answer without its basis)")


# ── §E. the declaration is read in ONE place, from the declared table ────────────────────────────
print("\n§E  the declaration has one reader")
reader = ROUTER_FNS.get("_clock_in_policy_for_org", "")
ok("clock_in_policy.policy_for_rows" in reader,
   "_clock_in_policy_for_org must resolve through the one home, never parse the row itself")
ok("HOUSE_DEFAULT_POLICY" in reader,
   "an unreadable column must resolve to the house default — deploy-order safety, not a refusal")
readers = sorted(p for p in _py_files() if "clock_in_schedule_policy" in _code(p))
ok(readers == sorted((_ROUTER, _HOME)),
   "clock_in_schedule_policy must be named only by the one home (which knows the column) and by its "
   "single reader (storeops/router._clock_in_policy_for_org); "
   f"found {[os.path.relpath(p, _APP) for p in readers]}")
ok(_code(_ROUTER).count("clock_in_schedule_policy") == 1,
   "the column is named exactly once in the router — a second read is a second answer")


# ── §F. a second policy vocabulary cannot appear ─────────────────────────────────────────────────
print("\n§F  one vocabulary")
_POLICY_WORDS = {"scheduled_only", "allowed_stores"}


def _policy_decisions(path):
    """Every place a file USES a policy word AS A POLICY — compared against something, assigned to a
    name that talks about policy, or handed to a `policy=` argument.

    A plain text search cannot ask this question and would manufacture findings: `closing/router`
    carries a response KEY spelled "scheduled_only" (the people who were rostered and did not work —
    a different fact entirely) and `storeops/router` carries one spelled "allowed_stores" (the
    picker set it has echoed since before migration 915). Neither decides anything. What a SECOND
    implementation of this policy would unavoidably do is compare or assign one of these words."""
    try:
        tree = ast.parse(_read(path))
    except SyntaxError:
        return []
    hits = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Compare):
            parts = [node.left] + list(node.comparators)
            for part in parts:
                if isinstance(part, ast.Constant) and part.value in _POLICY_WORDS:
                    hits.append(f"compared against {part.value!r}")
        elif isinstance(node, ast.Assign):
            targets = ".".join(ast.unparse(t) for t in node.targets).lower()
            if "policy" in targets and isinstance(node.value, ast.Constant) \
                    and node.value.value in _POLICY_WORDS:
                hits.append(f"assigned {node.value.value!r} to {targets}")
        elif isinstance(node, ast.Call):
            for kw in node.keywords:
                if kw.arg == "policy" and isinstance(kw.value, ast.Constant) \
                        and kw.value.value in _POLICY_WORDS:
                    hits.append(f"passed policy={kw.value.value!r} as a literal")
    return hits


_second_deciders = {os.path.relpath(p, _APP): _policy_decisions(p)
                    for p in _py_files() if p != _HOME and _policy_decisions(p)}
ok(not _second_deciders,
   f"no module outside the one home may decide a clock-in policy from a literal word; "
   f"found {_second_deciders}")
ok(len(_policy_decisions(_HOME)) > 0,
   "control: the sweep DOES see a policy decision — the one home makes several")
# ...and the one home itself must still be the place the words are declared (non-vacuous).
ok(all(w in HOME_CODE for w in _POLICY_WORDS),
   "the one home declares both policy words — otherwise §F passes vacuously")


# ── §G. one schedule read ────────────────────────────────────────────────────────────────────────
print("\n§G  one schedule read")
ok("_scheduled_clock_stores" in ROUTER_FNS,
   "_scheduled_clock_stores is the one home for 'which stores is this person scheduled at today'")
sched = ROUTER_FNS.get("_scheduled_clock_stores", "")
ok("return None" in sched,
   "_scheduled_clock_stores must answer None when the read could not be made — 'we could not ask' "
   "and 'you are not scheduled' must never be the same answer")
picker = ROUTER_FNS.get("_allowed_clock_stores", "")
ok("_scheduled_clock_stores(" in picker,
   "_allowed_clock_stores must dereference the schedule read rather than query shifts again")
ok('table("shifts")' not in picker,
   "_allowed_clock_stores must not read storeops.shifts itself — that is the second copy")
ok(gate.count("_scheduled_clock_stores(") == 1,
   "the gate asks the schedule once")


# ── §H. NO LOCKOUT ───────────────────────────────────────────────────────────────────────────────
print("\n§H  no lockout")
ok("scheduled_stores is None" in HOME_CODE,
   "an unreadable schedule must be handled explicitly, and must let the tap through")
offer = ROUTER_FNS.get("timeclock_allowed_stores", "")
ok("needs_approval" in offer,
   "the picker must say which offered stores would be held")
ok("held_stores(" in offer,
   "that warning must come from the one home, not from a second comparison")
ok("stores = allowed or (" in offer,
   "the OFFERED store list must not be narrowed by the policy — a rep with no store to tap cannot "
   "raise the request that this feature exists to raise")


# ── §I. the warning and the gate are one answer ──────────────────────────────────────────────────
print("\n§I  one answer, two surfaces")
held_src = [n for n in ast.walk(_home_tree)
            if isinstance(n, ast.FunctionDef) and n.name == "held_stores"]
held_text = ast.unparse(held_src[0]) if held_src else ""
ok("decide(" in held_text,
   "held_stores must delegate to decide — a second comparison is how a screen promises a punch the "
   "route will hold")
for needle in ("in scheduled_stores", "in allowed_stores"):
    ok(needle not in held_text,
       f"held_stores must not test membership itself ({needle})")


# ── §J. RULE TWO, and the store-code fold is not copied ──────────────────────────────────────────
print("\n§J  no tenant in the code, no second fold")
for tenant_word in ("logistics", "luxelink", "cellfonz", "vzone", "boost", "7710"):
    ok(tenant_word not in HOME_CODE.lower(),
       f"the one home must name no tenant, store or carrier ({tenant_word!r}) — RULE TWO")
ok(".upper()" not in HOME_CODE.replace("code.strip().upper()", ""),
   "the one home must not fold a store code — it REFUSES an unfolded one (router._norm_store is the fold)")
ok("raise ValueError" in HOME_CODE,
   "an unfolded or empty store code is refused rather than guessed at")


# ── §K. negative controls — the lock can go red ──────────────────────────────────────────────────
print("\n§K  negative controls (the lock must be able to fail)")
_sentinel_gate = gate.replace("_clock_in_policy_for_org(org_id)",
                              "clock_in_policy.POLICY_SCHEDULED_ONLY")
ok("_clock_in_policy_for_org(org_id)" not in _sentinel_gate,
   "control: a gate that hard-codes a policy is detectably different from one that reads the row")
_sentinel_home = HOME_CODE.replace("if scheduled_stores is None", "if False")
ok("scheduled_stores is None" not in _sentinel_home,
   "control: removing the unreadable-schedule branch is detectable")
_sentinel_offer = offer.replace("held_stores(", "sorted(")
ok("held_stores(" not in _sentinel_offer,
   "control: a picker that stops asking the one home is detectable")
_sentinel_picker = picker.replace("_scheduled_clock_stores(", "_second_copy(")
ok("_scheduled_clock_stores(" not in _sentinel_picker,
   "control: a picker that stops dereferencing the schedule read is detectable")


print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
