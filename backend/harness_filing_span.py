"""PROOF HARNESS + LOCK — §CORE-104, "a write names its own store span". DB-free, network-free.

THE DEFECT, found on production 2026-12-19 by the access probe's blast-radius sweep (§CORE-42, run
354, module `referral`). The module's door was sound: a stranger 401 and both confined reps 403
`not_your_access` on all six reads, and 33 malformed record ids all answered one honest 404. Then
the sweep asked what a tenant's signed-in staff can DO there, and found that
`referral.router._referral_in_span` — a proper one home for "which referral may this caller touch",
which refuses a referral whose store sits outside the caller's reporting span — stood three lines
from `create_referral` writing::

    "store_code": body.store_code or (caller or {}).get("store_code"),

**THE CLASS: a span is ASKED of the read and TAKEN FROM THE REQUEST on the write.** A store-scoped
manager refused the READ of store B's referral could still CREATE one stamped `store_code: B` — a
commission payable, an approval routed to store B's manager's inbox, a row in store B's funnel —
and then could not see what they had filed, because the read bound correctly hid it. The door is
locked and the mail slot is not. Same shape as §COMMCALC-103.4 and §POS-21, one step earlier.

MEASURED BEFORE ANYTHING WAS FIXED, from the AST of the whole module tree: **62 write routes across
12 modules let the request name the store on the row they create, and 59 consulted no span
vocabulary at all.** Eight carried no role gate either. That inventory is §E's ratchet.

★ A FIRST, NARROWER PASS FOUND ONLY 26, AND THIS LOCK CAUGHT ITS OWN BLIND SPOT. ★ Asking whether
the written dict's value mentions `body` or `payload` cannot see a handler that parks the request's
value in a LOCAL and writes the local — §CORE-81's exact trap, one class later. `_local_assignments`
follows a bare local one level, scoped to its own function. It was not reasoned out: moving
`create_expense_line`'s store into a local made §D4 (*the sweep still sees every wired route*) go
red, which is a vacuity check earning its place.

HONEST LIMIT, STATED IN THE CONTROL ITSELF: the exposure is code- and test-proved and was NEVER
demonstrated against production, because proving it means WRITING a row into live books and the
probe may not. Neither probe account could show it either way — both reps are refused at the
module door, and the cross-tenant account is unrestricted, so for it no store is "outside my span".

WHAT IS PROVED
  §A  The one home answers the filing question, is TOTAL, and ★ NO LOCKOUT ★ — an unrestricted
      caller is untouched and a bounded caller keeps every store it can already see.
  §B  The policy cannot default and the caller's own store cannot come from the request.
  §C  No second copy: the comparison is `scope.in_keyset` dereferenced, the normalisation is
      `store_bound.store_of`, and exactly ONE raiser in the platform carries the refusal.
  §D  LOCK: every WIRED route dereferences the one home, named route by named route, as an exact
      set — so adding a sibling cannot satisfy it.
  §E  LOCK: ★ the COVERAGE half ★ — the whole module tree is swept and RATCHETED per module, so a
      module nobody has looked at reds the build instead of waiting for the next probe run. The
      shape §CORE-102 proved: an allowlist cannot name what never started.
  §F  Anti-vacuity + six controls: the sweep can go red, does not over-catch a store the SERVER
      resolved, and sees all three shapes again when the store is parked in a LOCAL first. The
      totals are PINNED EXACTLY, never as a lower bound (§CORE-82.5, enforced by
      `harness_subject_set_lock.py`), and the per-module pin is cross-checked against the total.

Run from backend/:   python3 harness_filing_span.py
Exit 0 = every claim holds.  Exit 1 = a caller stopped asking, or an unasked write appeared.
"""
import ast
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app.core import filing_span as fs  # noqa: E402

PASS = FAIL = 0
HERE = os.path.dirname(os.path.abspath(__file__))
MODULES = os.path.join(HERE, "app", "modules")


def ok(cond, msg):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  ✗ {msg}")


def section(name):
    print(f"\n{name}")


def src(rel):
    with open(os.path.join(HERE, rel), encoding="utf-8") as fh:
        return fh.read()


# ══════════════════════════════════════════════════════════════════════════════════════════════
# THE SWEEP — one derivation, used by §E and by the negative control, never two copies of it
# ══════════════════════════════════════════════════════════════════════════════════════════════
WRITE_DECORATORS = (".post(", ".put(", ".patch(")
SPAN_TOKENS = ("require_filing_store", "may_file", "filing_verdict",   # the one home
               "in_keyset", "scope_keyset", "rows_in_span", "record_verdict",
               "_in_keyset", "_require_record_store", "bounded_markets")
STORE_KEYS = ("store_code", "market")
# A dict VALUE that could carry the request's own answer. `store_code` / `market` as a bare name is
# included because a handler routinely parks the request value in a local of the same name first —
# the §CORE-81 lesson, one level down: ask what REACHES the column, not what it is spelled.
REQUEST_SHAPED = ("body", "payload", "store_code", "market")


def _local_assignments(fn: ast.AST) -> dict:
    """`name -> the source of what was assigned to it`, for plain-name locals of THIS function only.

    §CORE-81's trap, one class later: a handler routinely parks the request's value in a local and
    writes the LOCAL into the row (`_filing_store = ...` / `store_code = body.store_code`), which no
    key-name scan can see. Scoped to the function because `commcalc/router.py` is 60k lines and a
    file-wide taint map reports a different function's names (the fault §CORE-81 found by RUNNING
    its own lock).
    """
    out = {}
    for node in ast.walk(fn):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    out[target.id] = ast.unparse(node.value)
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.value:
            out[node.target.id] = ast.unparse(node.value)
    return out


def _function_names_a_request_store(fn: ast.AST) -> bool:
    """Does a written dict in this function carry a request-shaped value into a store column?"""
    locals_ = _local_assignments(fn)
    for node in ast.walk(fn):
        if not isinstance(node, ast.Dict):
            continue
        for key, value in zip(node.keys, node.values):
            if not (isinstance(key, ast.Constant) and key.value in STORE_KEYS):
                continue
            rendered = ast.unparse(value)
            # Follow a bare local ONE level to whatever it was assigned — enough for the shape
            # handlers actually use, and it cannot loop.
            if isinstance(value, ast.Name) and value.id in locals_:
                rendered = f"{rendered} = {locals_[value.id]}"
            if any(tok in rendered for tok in REQUEST_SHAPED):
                return True
    return False


def _writes_to_a_table(fn: ast.AST) -> bool:
    return any(isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
               and n.func.attr in ("insert", "update", "upsert")
               for n in ast.walk(fn))


def sweep(root: str = MODULES) -> list:
    """Every write ROUTE whose row carries a request-named store. `asks` says whether the function
    consults ANY span vocabulary at all — deliberately generous, because the guarantee this lock
    gives is DIRECTION (the count may only fall), not a claim that every `asks` is correct."""
    found = []
    for dirpath, _dirs, files in os.walk(root):
        for name in sorted(files):
            if not name.endswith(".py"):
                continue
            path = os.path.join(dirpath, name)
            try:
                tree = ast.parse(open(path, encoding="utf-8").read())
            except (SyntaxError, UnicodeDecodeError):
                continue
            for fn in ast.walk(tree):
                if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                decorators = [ast.unparse(d) for d in fn.decorator_list]
                if not any(tok in d for d in decorators for tok in WRITE_DECORATORS):
                    continue
                if not _writes_to_a_table(fn):
                    continue
                if not _function_names_a_request_store(fn):
                    continue
                body = ast.unparse(fn)
                found.append({
                    "module": os.path.relpath(path, root).split(os.sep)[0],
                    "file": os.path.relpath(path, root),
                    "fn": fn.name,
                    "asks": any(tok in body for tok in SPAN_TOKENS),
                })
    return found


def unasked_by_module(rows) -> dict:
    out = {}
    for r in rows:
        if not r["asks"]:
            out[r["module"]] = out.get(r["module"], 0) + 1
    return out


# `python3 harness_filing_span.py --measure` prints today's per-module debt and exits, so whoever
# pays some of it down can re-pin §E from the sweep's OWN derivation instead of a second script.
if "--measure" in sys.argv:
    _rows = sweep()
    print(f"write routes carrying a request-named store: {len(_rows)}")
    print("unasked, per module:")
    for _m, _n in sorted(unasked_by_module(_rows).items()):
        print(f"    {_m}: {_n}")
    sys.exit(0)


# ══════════════════════════════════════════════════════════════════════════════════════════════
# §A  the one home, and ★ NO LOCKOUT ★
# ══════════════════════════════════════════════════════════════════════════════════════════════
section("§A  the one home answers the filing question, and NO LOCKOUT is proved not asserted")

KS = {"B-101", "B-102"}

ok(fs.filing_verdict(KS, "B-999", own_store="B-101",
                     unnamed=fs.UNNAMED_ALLOW)["allowed"] is False,
   "A1 a bounded caller cannot file against a store outside its span")
ok(fs.filing_verdict(KS, "B-999", own_store="B-101",
                     unnamed=fs.UNNAMED_ALLOW)["basis"] == fs.BASIS_OUTSIDE,
   "A2 the refusal names its basis")
ok("B-999" not in fs.filing_verdict(KS, "B-999", own_store="B-101",
                                    unnamed=fs.UNNAMED_ALLOW)["refusal"],
   "A3 the refusal carries no existence oracle — it never echoes the store back")

# ★ NO LOCKOUT ★ — a defect of equal weight, so each rung is a check of its own.
ok(fs.filing_verdict(None, "B-999", own_store="",
                     unnamed=fs.UNNAMED_ALLOW) == {"allowed": True,
                                                   "basis": fs.BASIS_UNRESTRICTED,
                                                   "store": "B-999", "refusal": ""},
   "A4 NO LOCKOUT: an unrestricted caller is untouched and keeps the store it named")
for store in sorted(KS):
    v = fs.filing_verdict(KS, store, own_store="B-101", unnamed=fs.UNNAMED_ALLOW)
    ok(v["allowed"] and v["basis"] == fs.BASIS_IN_SPAN and v["store"] == store,
       f"A5 NO LOCKOUT: a bounded caller keeps {store}, which it can already see")
ok(fs.filing_verdict(KS, "", own_store="B-102",
                     unnamed=fs.UNNAMED_ALLOW)["store"] == "B-102",
   "A6 NO LOCKOUT: an omitted store still fills in from the caller's own, as every site already did")
ok(fs.filing_verdict(KS, "", own_store="B-102",
                     unnamed=fs.UNNAMED_REQUIRE)["store"] == "B-102",
   "A7 the own-store fill-in is NOT part of the policy — it happens under both")
ok(fs.filing_verdict(KS, "", own_store="", unnamed=fs.UNNAMED_ALLOW)["allowed"] is True,
   "A8 an org-level row may name no store when the caller states that policy")
ok(fs.filing_verdict(KS, "", own_store="", unnamed=fs.UNNAMED_REQUIRE)["basis"]
   == fs.BASIS_UNPLACEABLE,
   "A9 a record that must name a store refuses an unplaceable caller rather than filing it blank")

# TOTAL — a gate that raises on a hostile value is a gate that did not answer (§CORE-71's lesson).
for hostile in (None, 7, [], {}, b"B-101", True, 0.0):
    try:
        fs.filing_verdict(KS, hostile, own_store=None, unnamed=fs.UNNAMED_ALLOW)
        ok(True, f"A10 total on {hostile!r}")
    except Exception as exc:                                     # noqa: BLE001
        ok(False, f"A10 raised on {hostile!r}: {type(exc).__name__}")

ok(fs.filing_verdict(set(), "B-101", own_store="", unnamed=fs.UNNAMED_ALLOW)["allowed"] is False
   and fs.filing_verdict(None, "B-101", own_store="", unnamed=fs.UNNAMED_ALLOW)["allowed"] is True,
   "A11 an EMPTY bound is deny-all and `None` is unrestricted — two facts, one shape")


# ══════════════════════════════════════════════════════════════════════════════════════════════
# §B  the policy cannot default, and own_store cannot come from the request
# ══════════════════════════════════════════════════════════════════════════════════════════════
section("§B  neither policy argument may default")

try:
    fs.filing_verdict(KS, "B-101", own_store="B-101")            # type: ignore[call-arg]
    ok(False, "B1 `unnamed` defaulted — a policy nobody stated was answered anyway")
except TypeError:
    ok(True, "B1 `unnamed` is required")

try:
    fs.filing_verdict(KS, "B-101", unnamed=fs.UNNAMED_ALLOW)     # type: ignore[call-arg]
    ok(False, "B2 `own_store` defaulted — a caller could forget to ask the server")
except TypeError:
    ok(True, "B2 `own_store` is required")

try:
    fs.filing_verdict(KS, "B-101", own_store="", unnamed="whatever")
    ok(False, "B3 an unknown policy was guessed at instead of refused")
except ValueError:
    ok(True, "B3 an unknown policy is refused, never guessed")

home = src(os.path.join("app", "core", "filing_span.py"))
ok("UNNAMED_POLICIES = (" in home and home.count("UNNAMED_POLICIES") >= 2,
   "B4 the policy set is declared once and checked against")


# ══════════════════════════════════════════════════════════════════════════════════════════════
# §C  no second copy, and exactly ONE raiser
# ══════════════════════════════════════════════════════════════════════════════════════════════
section("§C  no second copy of the comparison, and one raiser platform-wide")

ok("from app.core.scope import in_keyset" in home,
   "C1 the comparison is `scope.in_keyset` dereferenced, not respelled")
ok("from app.modules.pos.store_bound import REFUSAL, store_of" in home,
   "C2 the normalisation AND the refusal sentence are `store_bound`'s, dereferenced — so a store code "
   "is spelled one way and a refused manager reads one sentence, reading or filing")
ok(f'"{fs.REFUSAL}"' not in home and f"'{fs.REFUSAL}'" not in home,
   "C2b the one home does not RESPELL the refusal it imports — a twin sentence is the next divergence")
ok(".upper()" not in home and ".lower()" not in home,
   "C3 the one home does not re-case a store code — that is a separate open question and a second "
   "answer to it here is the very thing this change forbids")

raiser = home.split("def require_filing_store(", 1)[1] if "def require_filing_store(" in home else ""
ok("HTTPException(403" in raiser, "C4 the one raiser raises 403")
ok(home.count("HTTPException(") == 1,
   "C5 exactly one raiser in the one home — a second would be a second sentence for one refusal")

# Nobody else may carry this refusal: one sentence, one home.
elsewhere = []
for dirpath, _dirs, files in os.walk(os.path.join(HERE, "app")):
    for name in files:
        if not name.endswith(".py"):
            continue
        path = os.path.join(dirpath, name)
        # `store_bound.py` OWNS the sentence (§POS-21) and `filing_span.py` imports it. Any THIRD
        # file carrying it is a copy, which is what this check exists to find.
        if os.path.basename(path) in ("filing_span.py", "store_bound.py"):
            continue
        try:
            text = open(path, encoding="utf-8").read()
        except (OSError, UnicodeDecodeError):
            continue
        if fs.REFUSAL in text or fs.UNPLACEABLE_REFUSAL in text:
            elsewhere.append(os.path.relpath(path, HERE))
ok(not elsewhere, f"C6 the refusal is spelled nowhere else: {elsewhere}")


# ══════════════════════════════════════════════════════════════════════════════════════════════
# §D  LOCK — every WIRED route still dereferences the one home (an EXACT set)
# ══════════════════════════════════════════════════════════════════════════════════════════════
section("§D  LOCK: a wired caller never stops asking")

WIRED = {
    ("referral/router.py", "create_referral"): fs.UNNAMED_ALLOW,
    ("crm/router.py", "create_lead"): fs.UNNAMED_ALLOW,
    ("closing/router.py", "create_expense_line"): fs.UNNAMED_ALLOW,
    ("storeops/router.py", "record_salary_advance"): fs.UNNAMED_ALLOW,
    ("storevisit/router.py", "create_visit"): fs.UNNAMED_REQUIRE,
}


def _fn_source(rel, fn_name):
    """The source of ONE function — a claim about a route must read THAT route, never the file
    (a-check-must-read-the-file-it-asks-about: a whole-file search passes vacuously)."""
    tree = ast.parse(src(os.path.join("app", "modules", rel)))
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == fn_name:
            return ast.unparse(node)
    return ""


for (rel, fn_name), policy in sorted(WIRED.items()):
    body = _fn_source(rel, fn_name)
    ok(bool(body), f"D0 {rel}::{fn_name} still exists")
    ok("require_filing_store(" in body,
       f"D1 {rel}::{fn_name} dereferences the one raiser")
    ok(f"UNNAMED_{policy.upper()}" in body,
       f"D2 {rel}::{fn_name} states its unplaceable-write policy ({policy})")
    ok("own_store=" in body,
       f"D3 {rel}::{fn_name} hands the SERVER's answer for the caller's own store")

swept = sweep()
wired_rows = [r for r in swept if (r["file"], r["fn"]) in WIRED]
ok(len(wired_rows) == len(WIRED),
   f"D4 the sweep still sees every wired route ({len(wired_rows)} of {len(WIRED)}) — a wired route "
   f"that drops out of the sweep is a check passing vacuously")
ok(all(r["asks"] for r in wired_rows),
   "D5 every wired route reads as ASKING in the sweep's own eyes")


# ══════════════════════════════════════════════════════════════════════════════════════════════
# §E  LOCK — the COVERAGE half: the whole tree, ratcheted per module
# ══════════════════════════════════════════════════════════════════════════════════════════════
section("§E  LOCK: the ratchet — a module nobody looked at reds the build")

# Measured 2026-12-19 on commit 68f1f2b, AFTER the five routes above were wired, and AFTER the sweep
# learned to follow a local (§CORE-81's trap): parking the request's value in a local before writing
# it hid NINETEEN more routes from a key-name scan, which is why the first pin read 43/37 and the
# honest one reads 62/54. The lock found that in its OWN subject when `create_expense_line` moved
# its store out of the dict literal — §D4 went red rather than passing vacuously, which is the check
# earning its place. Each entry is the
# number of write routes in that module that still carry a request-named store WITHOUT asking any
# span question. These may only go DOWN. An unlisted module reds §E1 rather than passing silently —
# the §CORE-102 shape: an allowlist cannot name a module that never started.
#
# WHY SOME ARE DELIBERATELY NOT ZERO YET, so the next reader does not take the pin for approval:
#   • hr/router.py::hr_create_employee carries `store_code`/`market` into the app_users SCOPE GRANT,
#     not into a record's own span. That is a privilege question, not a filing question, and wiring
#     it to this gate would answer the wrong one. It needs its own change.
#   • core/router.py::record_failure writes a diagnostic log line, not tenant data.
#   • The rest are real and unwired: they were measured, not excused, and the ratchet is what makes
#     the next change pay them down instead of forgetting them.
RATCHET = {
    "asset": 2,
    "closing": 10,
    "commcalc": 11,
    "core": 3,
    "helpdesk": 1,
    "hr": 1,
    "pos": 6,
    "storeops": 12,
    "storevisit": 2,
    "vision": 6,
}

measured = unasked_by_module(swept)

unknown = sorted(set(measured) - set(RATCHET))
ok(not unknown,
   f"E1 a module the lock has never seen carries an unasked write: {unknown} — measure it and pin it")

grew = {m: (measured.get(m, 0), pinned) for m, pinned in RATCHET.items()
        if measured.get(m, 0) > pinned}
ok(not grew, f"E2 no module grew a new unasked write (measured, pinned): {grew}")

stale = {m: (measured.get(m, 0), pinned) for m, pinned in RATCHET.items()
         if measured.get(m, 0) < pinned}
ok(not stale,
   f"E3 a pin is stale — the debt was paid and the ratchet must be lowered (measured, pinned): "
   f"{stale}")

ok(set(RATCHET) == set(measured),
   f"E4 the pin names exactly the modules that carry debt — extra: "
   f"{sorted(set(RATCHET) - set(measured))}")


# ══════════════════════════════════════════════════════════════════════════════════════════════
# §F  anti-vacuity and a negative control
# ══════════════════════════════════════════════════════════════════════════════════════════════
section("§F  the sweep can see, and the sweep can go red")

ok(os.path.isdir(MODULES), "F1 the module tree is where the sweep looks")
# PINNED EXACTLY, never a lower bound (§CORE-82.5: a bare `>=` on a set derived from the code goes
# blind the moment the code grows). This counts every write route carrying a request-named store,
# ASKING OR NOT, so it moves when a write route is added or removed anywhere — re-measure with
# `--measure`, satisfy yourself the new route is accounted for, and re-pin BOTH numbers.
SWEPT_TOTAL = 62
UNASKED_TOTAL = 54
ok(len(swept) == SWEPT_TOTAL,
   f"F2 the sweep sees exactly the population it was pinned against (found {len(swept)}, pinned "
   f"{SWEPT_TOTAL}) — re-measure with --measure and re-pin, having checked the new route")
ok(sum(measured.values()) == UNASKED_TOTAL,
   f"F3 the unasked debt is exactly as pinned (found {sum(measured.values())}, pinned "
   f"{UNASKED_TOTAL}) — it must agree with the per-module ratchet above")
ok(sum(RATCHET.values()) == UNASKED_TOTAL,
   "F3b the per-module pin and the total pin cannot disagree — two copies of one count is the very "
   "defect this harness exists to forbid")

# The negative control: a planted route that names a request store and asks nothing MUST be seen.
PLANTED = '''
@router.post("/planted")
def planted_write(body: dict, authorization: str = Header(default="")):
    row = {"org_id": org_id, "store_code": body.get("store_code")}
    return sb().table("whatever").insert(row).execute()
'''
planted_tree = ast.parse(PLANTED)
planted_fn = next(n for n in ast.walk(planted_tree)
                  if isinstance(n, ast.FunctionDef))
ok(_writes_to_a_table(planted_fn) and _function_names_a_request_store(planted_fn),
   "F4 negative control: a planted unasked write is SEEN by the sweep's own predicates")

ASKING = PLANTED.replace('body.get("store_code")',
                         'require_filing_store(scope_keyset(authorization, org_id), '
                         'body.get("store_code"), own_store="", unnamed=UNNAMED_ALLOW)')
asking_fn = next(n for n in ast.walk(ast.parse(ASKING)) if isinstance(n, ast.FunctionDef))
ok(any(tok in ast.unparse(asking_fn) for tok in SPAN_TOKENS),
   "F5 negative control: the same route, wired, reads as ASKING")

# And the over-catch control: a write that names a store the SERVER resolved is not a finding.
SERVER_NAMED = '''
@router.post("/server-named")
def server_write(authorization: str = Header(default="")):
    row = {"org_id": org_id, "store_code": caller_store_from_token(authorization)}
    return sb().table("whatever").insert(row).execute()
'''
server_fn = next(n for n in ast.walk(ast.parse(SERVER_NAMED)) if isinstance(n, ast.FunctionDef))
ok(not _function_names_a_request_store(server_fn),
   "F6 over-catch control: a store the SERVER resolved is not counted as a request-named one")

# ★ The pass that found a route hiding in its own subject: a store parked in a LOCAL first. ★
PARKED = '''
@router.post("/parked")
def parked_write(body: dict, authorization: str = Header(default="")):
    chosen = body.get("store_code")
    row = {"org_id": org_id, "store_code": chosen}
    return sb().table("whatever").insert(row).execute()
'''
parked_fn = next(n for n in ast.walk(ast.parse(PARKED)) if isinstance(n, ast.FunctionDef))
ok(_function_names_a_request_store(parked_fn),
   "F7 a request store PARKED IN A LOCAL before it is written is still SEEN (§CORE-81's trap)")

PARKED_SERVER = PARKED.replace('body.get("store_code")',
                               'caller_store_from_token(authorization)')
parked_server_fn = next(n for n in ast.walk(ast.parse(PARKED_SERVER))
                        if isinstance(n, ast.FunctionDef))
ok(not _function_names_a_request_store(parked_server_fn),
   "F8 over-catch control: a local assigned from the SERVER is still not counted")

PARKED_ASKED = PARKED.replace('body.get("store_code")',
                              'require_filing_store(scope_keyset(authorization, org_id), '
                              'body.get("store_code"), own_store="", unnamed=UNNAMED_ALLOW)')
parked_asked_fn = next(n for n in ast.walk(ast.parse(PARKED_ASKED))
                       if isinstance(n, ast.FunctionDef))
ok(_function_names_a_request_store(parked_asked_fn)
   and any(tok in ast.unparse(parked_asked_fn) for tok in SPAN_TOKENS),
   "F9 the same route, wired through a local, is seen AND reads as asking")


print("\n" + "=" * 78)
print(f"filing span lock: {PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
