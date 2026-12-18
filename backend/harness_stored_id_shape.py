"""PROOF HARNESS + LOCK — §CORE-71, "a gate refuses an id it cannot store". DB-free, network-free.

THE DEFECT, measured on production 2026-12-06 by the access probe's blast-radius sweep (§CORE-42,
run 341, module `chat`). Of the 186 id-keyed GET operations the platform serves, 172 answered a
confined employee an honest `403` and SIX answered `{"detail":"A system error occurred. Reference:
…"}` — three chat paths, two helpdesk, one hr. The discriminator was Postgres' own cast: a
uuid-shaped value reached the gate, anything else made PostgREST refuse the filter, the client raise,
and HardeningMiddleware mask it. Nothing leaked — it fails closed — but THE GATE DID NOT ANSWER, and
a gate whose refusal depends on the store being reachable is not the gate the harnesses prove.

WHAT IS PROVED
  §A  The one home answers the shape question, is TOTAL (never raises, on any input of any type),
      and mirrors Postgres' parser rather than Python's.
  §B  The refusal carries NO existence oracle: an unstorable id and an unknown one get one answer.
  §C  ★ NO LOCKOUT ★ — the guard refuses a SHAPE, so a storable id is still put to the store.
  §D  LOCK: every caller DEREFERENCES the one home, named chokepoint by named chokepoint. The
      subject set is the exact set, never a lower bound, so adding a sibling cannot satisfy it.
  §F  LOCK: ★ the COVERAGE half ★ — the whole module tree is swept and RATCHETED, so a module
      nobody has looked at reds the build instead of waiting for an access-probe run to measure it.
  §E  LOCK: no second copy — no module re-implements the cast, and no by-id read in these three
      modules bypasses its guarded chokepoint.

Run from backend/:   python3 harness_stored_id_shape.py
Exit 0 = every claim holds.  Exit 1 = a caller stopped asking, or a second copy appeared.
"""
import ast
import collections
import glob
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app.core import stored_id  # noqa: E402

PASS = FAIL = 0
HERE = os.path.dirname(os.path.abspath(__file__))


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
    with open(os.path.join(HERE, rel)) as fh:
        return fh.read()


def body_of(source, name):
    """The source of one function — a claim about a chokepoint must read THAT chokepoint, not the
    file (a-check-must-read-the-file-it-asks-about: a whole-file search passes vacuously)."""
    marker = f"def {name}("
    if marker not in source:
        return ""
    return source.split(marker, 1)[1].split("\ndef ", 1)[0]


# ── §A the one home ──────────────────────────────────────────────────────────────────────────────
section("§A  the one home answers the shape question and never raises")

STORABLE = ["55c5df6e-0f26-4cca-967b-485bd629c678",          # dashed
            "55c5df6e0f264cca967b485bd629c678",              # bare hex — Postgres casts it
            "55C5DF6E-0F26-4CCA-967B-485BD629C678",          # case is not the question
            "{55c5df6e-0f26-4cca-967b-485bd629c678}"]        # the braced form Postgres accepts
UNSTORABLE = ["zzz-not-an-id", "123", "general", "", "   ", "{channel_id}", "' or 1=1--",
              "55c5df6e-0f26-4cca-967b-485bd629c67",         # one short
              "urn:uuid:55c5df6e-0f26-4cca-967b-485bd629c678",  # uuid.UUID takes it, Postgres does not
              None, 7, [], {}, b"55c5df6e0f264cca967b485bd629c678"]

for v in STORABLE:
    ok(stored_id.can_name_a_stored_row(v) is True, f"A1 storable: {v!r}")
for v in UNSTORABLE:
    ok(stored_id.can_name_a_stored_row(v) is False, f"A2 unstorable: {v!r}")


class _Hostile:
    def __str__(self):
        raise RuntimeError("no")

    def __repr__(self):
        raise RuntimeError("no")


ok(stored_id.can_name_a_stored_row(_Hostile()) is False,
   "A3 TOTAL: a value that raises when read is refused, not propagated")
ok(stored_id.can_name_a_stored_row("55c5df6e-0f26-4cca-967b-485bd629c678", kind="text") is False,
   "A4 an UNDECLARED key shape cannot be vouched for")
ok(stored_id.KINDS == ("uuid",),
   "A5 the declared shapes are exactly the ones this module speaks for")

# Negative control: the predicate must not be a constant.
ok(len({stored_id.can_name_a_stored_row(v) for v in STORABLE + UNSTORABLE}) == 2,
   "A6 negative control: the predicate discriminates (not a constant True/False)")


# ── §B no existence oracle ───────────────────────────────────────────────────────────────────────
section("§B  the refusal carries no existence oracle")

CHAT = src("app/modules/chat/router.py")
_is_member = body_of(CHAT, "_is_member")
ok("return False" in _is_member and "can_name_a_stored_row" in _is_member,
   "B1 chat answers the membership question FALSE for an unstorable id — the unknown-channel answer")
ok("HTTPException" not in _is_member,
   "B2 the shape refusal does not raise its own distinguishable error inside the predicate")
_require = body_of(CHAT, "_require_channel_member")
ok("403" in _require and _require.count("HTTPException") == 1,
   "B3 ONE refusal leaves _require_channel_member, so malformed and not-yours are one answer")


# ── §C no lockout ────────────────────────────────────────────────────────────────────────────────
section("§C  ★ NO LOCKOUT ★ the guard refuses a shape, not a conversation")

ok(stored_id.can_name_a_stored_row("55c5df6e-0f26-4cca-967b-485bd629c678") is True,
   "C1 a storable id is NOT refused by the one home, so the store is still asked")
ok("eq(\"channel_id\", channel_id)" in _is_member,
   "C2 a storable id still reaches the store's own membership filter")


# ── §D the lock: every caller dereferences ───────────────────────────────────────────────────────
section("§D  LOCK — every caller dereferences the one home")

HELPDESK = src("app/modules/helpdesk/router.py")
HR = src("app/modules/hr/router.py")
POS = src("app/modules/pos/router.py")
RECOVERY = src("app/modules/recovery/router.py")

# The EXACT subject set. A bare lower bound ("at least 3 callers") would be satisfied by adding a
# sibling while one of these stopped asking — the exact set cannot be (harness_subject_set_lock B1).
CHOKEPOINTS = {
    ("app/modules/chat/router.py", "_is_member"),
    ("app/modules/chat/router.py", "_channel_row"),
    ("app/modules/chat/router.py", "_message_in_channel"),
    ("app/modules/chat/router.py", "leave_channel"),
    ("app/modules/helpdesk/router.py", "_rows_by_id"),
    ("app/modules/hr/router.py", "_doc_row"),
    ("app/modules/hr/router.py", "_onboarding_row"),
    # pos, added by access-probe run 352 (2026-12-17, index §POS-21). The 2026-12-06 sweep measured
    # a CONFINED REP and pos refuses that caller at the door, so its sixteen masked 500s were
    # invisible to it; they were measured as the non-confined admin the gate does NOT refuse. Two
    # named guards, because one of these routes answers an unknown id with an empty list, not a 404.
    ("app/modules/pos/router.py", "_stored_or_404"),
    ("app/modules/pos/router.py", "_stored_or_empty"),
    ("app/modules/pos/router.py", "_load_sale"),
    ("app/modules/pos/router.py", "_sale_with_items"),
    ("app/modules/pos/router.py", "_customer_row"),
    ("app/modules/pos/router.py", "_customer_or_404"),
    ("app/modules/pos/router.py", "_activation_row"),
    # recovery, added by access-probe run 353 (2026-12-18, index §CORE-102). Same shape as pos: every
    # /recovery route refuses a confined employee at the door, so only the tenant ADMIN could see it,
    # and `GET /recovery/claims/123` + `.../123/document` answered a masked 500 on production. ONE
    # chokepoint, because all four by-id operations (two reads, a PATCH and a send) read the claim.
    ("app/modules/recovery/router.py", "_claim_or_404"),
    ("app/modules/recovery/router.py", "_claim_lines"),
}
ok(len(CHOKEPOINTS) == 16,
   "D0 the subject set is exact — the six the sweep measured, hr's shared row read and pos's two\n      guards with the five shared readers behind them, and recovery's claim chokepoint and line\n      reader — not a lower bound a new sibling could satisfy while one of these stopped asking")
_D_GUARDS = ("can_name_a_stored_row", "_onboarding_row", "_channel_row", "_rows_by_id",
             "_stored_or_404", "_stored_or_empty", "_claim_or_404")
for rel, fn in sorted(CHOKEPOINTS):
    fn_src = body_of(src(rel), fn)
    ok(bool(fn_src), f"D1 {rel}::{fn} still exists (a renamed chokepoint is an un-wired one)")
    ok(any(g in fn_src for g in _D_GUARDS),
       f"D2 {rel}::{fn} ASKS the one home (directly or through a named guard that does)")

for rel, source in (("chat", CHAT), ("helpdesk", HELPDESK), ("hr", HR), ("pos", POS),
                    ("recovery", RECOVERY)):
    ok("from app.core import stored_id" in source,
       f"D3 {rel} imports the one home at module level (not inside a branch)")


# ── §E the lock: no second copy, no by-id filter around the guard ───────────────────────────────
section("§E  LOCK — no second copy of the cast, and no id filter outside a guarded function")

for rel, source in (("chat", CHAT), ("helpdesk", HELPDESK), ("hr", HR), ("pos", POS),
                    ("recovery", RECOVERY)):
    ok("def _is_uuid" not in source,
       f"E1 {rel} holds no private copy of the cast")
    ok("invalid input syntax" not in source,
       f"E2 {rel} does not match on the store's error text instead of asking the shape")

# The reachability claim, mechanically: EVERY filter on an id column whose value is a
# caller-supplied path variable must sit in a function that either asks the one home itself or
# calls a named guard that does. A text search of the FILE would pass vacuously once one guard
# exists anywhere in it (a-check-must-read-the-file-it-asks-about), so this reads each function.
GUARDS = ("can_name_a_stored_row", "_require_channel_member", "_rows_by_id", "_onboarding_row",
          "_channel_row", "_doc_row", "_is_member",
          # pos's two guards and the shared readers that ask them, each pinned above as a chokepoint
          "_stored_or_404", "_stored_or_empty", "_load_sale", "_sale_with_items", "_customer_row",
          "_customer_or_404", "_activation_row",
          # recovery's chokepoint and the line reader every renderer goes through
          "_claim_or_404", "_claim_lines")
ID_FILTERS = (
    ('.eq("id", channel_id)', "chat"), ('.eq("channel_id", channel_id)', "chat"),
    ('.eq("id", message_id)', "chat"), ('.eq("message_id", message_id)', "chat"),
    ('.eq("id", tid)', "helpdesk"), ('.eq("id", aid)', "helpdesk"),
    ('.eq("ticket_id", tid)', "helpdesk"), ('.eq("task_id", task_id)', "hr"),
    # pos: every id-column filter whose value is a caller-supplied path variable, reads AND the
    # by-id writes the probe never sends. A write that crashes on an uncastable id is the same
    # defect; it was found by sweeping the module rather than by measuring it, and says so.
    ('.eq("id", sale_id)', "pos"), ('.eq("sale_id", sale_id)', "pos"),
    ('.eq("id", act_id)', "pos"), ('.eq("activation_id", act_id)', "pos"),
    ('.eq("id", customer_id)', "pos"), ('.eq("customer_id", customer_id)', "pos"),
    ('.eq("id", transfer_id)', "pos"), ('.eq("transfer_id", transfer_id)', "pos"),
    ('.eq("id", import_id)', "pos"), ('.eq("id", order_id)', "pos"),
    # recovery: the claim row itself and its lines, read by the two GETs, the PATCH and the send
    ('.eq("id", claim_id)', "recovery"), ('.eq("claim_id", claim_id)', "recovery"),
)
FILES = {"chat": ("app/modules/chat/router.py", CHAT),
         "helpdesk": ("app/modules/helpdesk/router.py", HELPDESK),
         "hr": ("app/modules/hr/router.py", HR),
         "pos": ("app/modules/pos/router.py", POS),
         "recovery": ("app/modules/recovery/router.py", RECOVERY)}

FN = re.compile(r"^def ([a-zA-Z_][\w]*)\(", re.M)
checked = 0
for needle, module in ID_FILTERS:
    rel, source = FILES[module]
    names = [m.group(1) for m in FN.finditer(source)]
    for name in names:
        fn_src = body_of(source, name)
        if needle not in fn_src:
            continue
        checked += 1
        ok(any(g in fn_src for g in GUARDS),
           f"E3 {rel}::{name} filters on {needle} without asking the shape or a guard")
ok(checked >= len(ID_FILTERS),
   f"E4 anti-vacuity: every declared id filter was located in a function ({checked} found)")

# The one home is the only implementation in the tree.
_core = src("app/core/stored_id.py")
ok(_core.count("def _is_uuid") == 1 and _core.count("uuid.UUID(") == 1,
   "E5 exactly one implementation of the cast, in the one home")
ok("def can_name_a_stored_row" in _core and _core.count("def can_name_a_stored_row") == 1,
   "E6 one public predicate")


# ── §F the lock that catches the NEXT module ─────────────────────────────────────────────────────
section("§F  COVERAGE — nobody-has-looked is a red build, not a quiet gap")

# ★ THE ABSENCE §D CANNOT SEE ★ §D and §E pin that a WIRED caller never stops asking. Neither can
# name a module that never STARTED. Every module wired so far — chat, helpdesk and hr in 2026-12-06,
# pos in run 352, recovery in run 353 — was found by an access-probe run measuring production, i.e.
# by the outside measurement rather than by CI, which is the §CORE-88 shape: LOOK FOR THE ABSENCE.
#
# So this sweeps the WHOLE module tree mechanically and ratchets it. For every route function it
# finds each `.eq("<column>", <name>)` whose value is one of that route's OWN path parameters, and
# asks whether the function reaches the one home — directly, or through any function in the same
# file that does (resolved as a fixpoint over the call graph, never a hand-kept guard list, which
# would be the second copy this file exists to forbid).
#
# The counts below are a CEILING, not an approval. They are what the tree held when recovery was
# wired. A module may appear here with work left because this sweep cannot know a column's TYPE: a
# `store_code`, a `period` or an integer key holds "general" perfectly well, and refusing it would
# invent a refusal the store never asked for (the §A4 rule, one level up). What the ratchet
# guarantees is that the number can only go DOWN, and that a module the sweep has never seen cannot
# appear without somebody deciding what its number should be.
UNGUARDED_BY_MODULE = {
    "account": 4, "approvals": 1, "asset": 9, "billing": 3, "chat": 0, "closing": 7,
    "commcalc": 67, "core": 14, "crm": 11, "helpdesk": 5, "hr": 21, "marketing": 10,
    "notify": 4, "payables": 2, "pos": 19, "recovery": 0, "referral": 1, "remediation": 2,
    "storeops": 42, "storevisit": 14, "supply": 0, "vision": 5,
}


def _route_path_params(node):
    """The path parameters of the route this function serves — {} when it serves none."""
    params = set()
    for dec in node.decorator_list:
        if isinstance(dec, ast.Call) and isinstance(dec.func, ast.Attribute) and dec.args:
            first = dec.args[0]
            if isinstance(first, ast.Constant) and isinstance(first.value, str):
                params |= set(re.findall(r"\{(\w+)\}", first.value))
    return params


def _called_names(node):
    out = set()
    for n in ast.walk(node):
        if isinstance(n, ast.Call):
            fn = n.func
            if isinstance(fn, ast.Name):
                out.add(fn.id)
            elif isinstance(fn, ast.Attribute):
                out.add(fn.attr)
    return out


def _unguarded_counts():
    """module -> how many of its route functions filter on their own path id without asking."""
    counts = collections.Counter()
    modules = set()
    for path in sorted(glob.glob(os.path.join(HERE, "app/modules/*/*.py"))):
        module = path.split(os.sep + "app" + os.sep + "modules" + os.sep)[1].split(os.sep)[0]
        modules.add(module)
        try:
            tree = ast.parse(open(path, encoding="utf-8").read())
        except Exception:
            continue
        fns = [n for n in ast.walk(tree)
               if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
        calls = {n.name: _called_names(n) for n in fns}
        guarded = {name for name, c in calls.items() if "can_name_a_stored_row" in c}
        changed = True
        while changed:                      # a caller of a guard is guarded, transitively
            changed = False
            for name, c in calls.items():
                if name not in guarded and (c & guarded):
                    guarded.add(name)
                    changed = True
        for fn in fns:
            params = _route_path_params(fn)
            if not params or fn.name in guarded:
                continue
            for n2 in ast.walk(fn):
                if (isinstance(n2, ast.Call) and isinstance(n2.func, ast.Attribute)
                        and n2.func.attr == "eq" and len(n2.args) == 2):
                    col, val = n2.args
                    if (isinstance(col, ast.Constant) and isinstance(val, ast.Name)
                            and val.id in params):
                        counts[module] += 1
                        break
    return counts, modules


_counts, _modules = _unguarded_counts()

# ANTI-VACUITY, by POSITIVE CONTROL and SET MEMBERSHIP — never `len(derived) >= N`, which is the
# bare lower bound on a derived set that §CORE-10 forbids and `harness_subject_set_lock` §B1 reports.
# The exact-set claim lives in F5; what these two add is that the sweep READ something and that its
# call-graph fixpoint actually classifies, rather than answering "guarded" to everything.
ok({"recovery", "chat", "commcalc", "storeops"} <= _modules,
   f"F0 anti-vacuity: the sweep parsed the module tree — a sweep that read nothing would satisfy "
   f"every per-module check below without opening a file (saw: {len(_modules)} modules)")
ok(_counts["recovery"] == 0 and _counts["storeops"] > 0,
   f"F0b anti-vacuity: the classifier DISCRIMINATES — recovery's by-id routes resolve to the one "
   f"home through its guard while storeops' still do not ({_counts['storeops']}), so the fixpoint "
   f"is not answering 'guarded' to everything")

for module in sorted(_modules):
    ok(module in UNGUARDED_BY_MODULE,
       f"F1 module '{module}' has never been looked at for §CORE-71 — decide its number "
       f"(it currently holds {_counts[module]} route functions that filter on their own path id "
       f"without asking the one home) rather than leaving the gap for an access-probe run to find")

for module, pinned in sorted(UNGUARDED_BY_MODULE.items()):
    found = _counts[module]
    ok(found <= pinned,
       f"F2 {module}: {found} unguarded route functions, ratchet allows {pinned} — a NEW by-id "
       f"route must ask app.core.stored_id, never add to the untouched surface")
    ok(found >= pinned,
       f"F3 {module}: {found} unguarded, ratchet still says {pinned} — the ratchet went stale; "
       f"lower the pin in the same change that fixed it, or the next regression hides inside it")

ok(UNGUARDED_BY_MODULE.get("recovery") == 0 and _counts["recovery"] == 0,
   "F4 recovery, the module run 353 measured, holds no by-id route that skips the one home")
ok(set(UNGUARDED_BY_MODULE) == _modules,
   "F5 the ratchet names exactly the modules that exist — a deleted module leaves no stale pin "
   "behind for a future one to inherit")


print(f"\n{'=' * 78}\nstored-id shape lock: {PASS} passed, {FAIL} failed")
if FAIL:
    print("A GATE THAT CANNOT ANSWER IS NOT A GATE — rewire the caller or remove the second copy.")
raise SystemExit(1 if FAIL else 0)
