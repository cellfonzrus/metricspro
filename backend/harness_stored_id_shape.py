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
import harnesslib as hl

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


_TREES = {}


def tree_of(source):
    """The module's AST, parsed once. An ABSENCE claim is asked of the TREE, never of the text."""
    if id(source) not in _TREES:
        _TREES[id(source)] = ast.parse(source)
    return _TREES[id(source)]


def defines(source, name):
    """True when the module defines a function called `name` (sync or async)."""
    return any(isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name
               for n in ast.walk(tree_of(source)))


def calls_attr(source, obj, attr):
    """True when the module CALLS `obj.attr(...)` anywhere — a cast is a call, not a word."""
    return any(isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == attr
               and isinstance(n.func.value, ast.Name) and n.func.value.id == obj
               for n in ast.walk(tree_of(source)))


def string_literals(source):
    """Every string literal of the module, docstrings LEFT OUT and comments invisible — ONE HOME.

    An absence lock must read CODE, never prose. §E2 asks whether a module matches on the STORE'S
    error text instead of asking the shape; commcalc's router carries the sentence
    `invalid input syntax for type uuid: "web"` in a COMMENT explaining a 2026 defect, and a raw
    text search called that a second copy. Keeping the comment is the point — it is the reason
    somebody will not reintroduce the bug — so the lock reads past it.

    ★ A FIRST DRAFT STRIPPED COMMENTS FROM THE TEXT AND SEARCHED WHAT WAS LEFT, AND THAT IS HOW AN
    ABSENCE LOCK GOES VACUOUS. ★ Tokenising is forbidden outright (§CORE-32: PEP 701 made a
    `tokenize.STRING` walk blind to f-strings, and that lock caught this file). Falling back to
    `harnesslib.py_code_only` — the right home for "the code of a Python source" — passed CI and was
    MEASURED to delete 1,450,631 of commcalc's 3,569,197 characters, 40% of the file: with 2,598
    `\"\"\"` occurrences in 50k lines the triple-quote pairs misalign, so §E1/§E2/§G11 were passing
    on a file whose code had largely been thrown away. The strings of a Python source have one home
    that is AST-based and f-string-aware, and comments are invisible to a tree — so the question is
    asked of the tree, and the answer cannot be vacuous.
    """
    return [text for _ln, text in hl.py_string_parts(source)]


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
# the six access-probe run 355 measured (2026-12-20, §CORE-105)
APPROVALS = src("app/modules/approvals/engine.py")
ASSET_PO = src("app/modules/asset/purchase_orders.py")
COMMCALC = src("app/modules/commcalc/router.py")
REMEDIATION = src("app/modules/remediation/router.py")
STOREVISIT = src("app/modules/storevisit/router.py")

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
    # ── the six modules access-probe run 355 measured (2026-12-20, index §CORE-105) ──────────────
    # Run 354 asked a MODULE-shaped question; 355 asked a PLATFORM-shaped one — all 189 id-keyed GET
    # operations swept AS THE TENANT ADMIN, the caller no module refuses at the door. ELEVEN
    # answered a masked 500 in six modules nobody had wired, three weeks after the one home existed.
    # Each column is a uuid, PROVED by the same path answering an honest 404 to a well-formed one.
    ("app/modules/approvals/engine.py", "get_request"),
    ("app/modules/asset/purchase_orders.py", "get_po"),
    ("app/modules/asset/purchase_orders.py", "update_po"),
    ("app/modules/asset/purchase_orders.py", "receive_po_line"),
    ("app/modules/commcalc/router.py", "_prospect_row"),
    ("app/modules/commcalc/router.py", "_data_source_id_or_404"),
    ("app/modules/helpdesk/router.py", "_load_case"),
    ("app/modules/helpdesk/router.py", "_load_fix_request"),
    ("app/modules/remediation/router.py", "_request_row"),
    ("app/modules/storevisit/router.py", "_visit_id_or_404"),
    ("app/modules/storevisit/router.py", "_visit_window"),
}
ok(len(CHOKEPOINTS) == 27,
   "D0 the subject set is exact — the six the sweep measured, hr's shared row read and pos's two\n      guards with the five shared readers behind them, recovery's claim chokepoint and line\n      reader, and the eleven run 355 measured across six modules — not a lower bound a new sibling\n      could satisfy while one of these stopped asking")
_D_GUARDS = ("can_name_a_stored_row", "refuse_if_unstorable",
             "_onboarding_row", "_channel_row", "_rows_by_id",
             "_stored_or_404", "_stored_or_empty", "_claim_or_404",
             "_visit_id_or_404", "_data_source_id_or_404", "_load_fix_request")
for rel, fn in sorted(CHOKEPOINTS):
    fn_src = body_of(src(rel), fn)
    ok(bool(fn_src), f"D1 {rel}::{fn} still exists (a renamed chokepoint is an un-wired one)")
    ok(any(g in fn_src for g in _D_GUARDS),
       f"D2 {rel}::{fn} ASKS the one home (directly or through a named guard that does)")

for rel, source in (("chat", CHAT), ("helpdesk", HELPDESK), ("hr", HR), ("pos", POS),
                    ("recovery", RECOVERY), ("approvals", APPROVALS), ("asset", ASSET_PO),
                    ("commcalc", COMMCALC), ("remediation", REMEDIATION),
                    ("storevisit", STOREVISIT)):
    ok("from app.core import stored_id" in source,
       f"D3 {rel} imports the one home at module level (not inside a branch)")


# ── §E the lock: no second copy, no by-id filter around the guard ───────────────────────────────
section("§E  LOCK — no second copy of the cast, and no id filter outside a guarded function")

for rel, source in (("chat", CHAT), ("helpdesk", HELPDESK), ("hr", HR), ("pos", POS),
                    ("recovery", RECOVERY), ("approvals", APPROVALS), ("asset", ASSET_PO),
                    ("commcalc", COMMCALC), ("remediation", REMEDIATION),
                    ("storevisit", STOREVISIT)):
    ok(not defines(source, "_is_uuid"),
       f"E1 {rel} holds no private copy of the cast")
    ok(not any("invalid input syntax" in t for t in string_literals(source)),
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
          "_claim_or_404", "_claim_lines",
          # run 355's eleven: the one raiser, and the named chokepoints that ask it
          "refuse_if_unstorable", "get_request", "_prospect_row", "_data_source_id_or_404",
          "_load_case", "_load_fix_request", "_request_row", "_visit_id_or_404")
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
    # run 355: one filter per measured module, on the column production proved is a uuid
    ('.eq("id", request_id)', "approvals"),
    ('.eq("id", po_id)', "asset"), ('.eq("po_id", po_id)', "asset"),
    ('.eq("id", prospect_id)', "commcalc"), ('.eq("id", sid)', "commcalc"),
    ('.eq("id", cid)', "helpdesk"), ('.eq("id", fid)', "helpdesk"),
    ('.eq("id", req_id)', "remediation"),
    ('.eq("id", visit_id)', "storevisit"), ('.eq("visit_id", visit_id)', "storevisit"),
)
FILES = {"chat": ("app/modules/chat/router.py", CHAT),
         "helpdesk": ("app/modules/helpdesk/router.py", HELPDESK),
         "hr": ("app/modules/hr/router.py", HR),
         "pos": ("app/modules/pos/router.py", POS),
         "recovery": ("app/modules/recovery/router.py", RECOVERY),
         "approvals": ("app/modules/approvals/engine.py", APPROVALS),
         "asset": ("app/modules/asset/purchase_orders.py", ASSET_PO),
         "commcalc": ("app/modules/commcalc/router.py", COMMCALC),
         "remediation": ("app/modules/remediation/router.py", REMEDIATION),
         "storevisit": ("app/modules/storevisit/router.py", STOREVISIT)}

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
# ★ LOWERED 2026-12-20 by access-probe run 355 (§CORE-105): 241 -> 211 ★ Thirty route functions in
# the six modules the run measured now ask the one home — approvals 1->0, asset 9->6, commcalc
# 67->56, helpdesk 5->2, remediation 2->0, storevisit 14->5. What is LEFT in those six is named in
# the PR and is deliberate: a column this sweep cannot type (`item_id`, `rule_id`, `assignment_id`,
# `vendor_id`, `borrowing_id`, `payment_id`, `schedule_id`, a canned-reply `rid`), never measured
# against production, where inventing a refusal the store never asked for would be the lockout this
# file weighs equally. Those are paid down when a run measures them, not guessed at.
UNGUARDED_BY_MODULE = {
    "account": 4, "approvals": 0, "asset": 6, "billing": 3, "chat": 0, "closing": 7,
    "commcalc": 56, "core": 14, "crm": 11, "helpdesk": 2, "hr": 21, "marketing": 10,
    "notify": 4, "payables": 2, "pos": 19, "recovery": 0, "referral": 1, "remediation": 0,
    "storeops": 42, "storevisit": 5, "supply": 0, "vision": 5,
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


#: The one home's two entry points. A function that reaches EITHER has asked the shape question.
#: ★ RE-AIMED 2026-12-20, not relaxed (§CORE-105) ★ — the sweep seeded only the PREDICATE, so the
#: new one raiser was invisible to it: six modules wired through `refuse_if_unstorable` still read
#: as untouched, and the ratchet would have gone stale pointing at work already done. A lock that
#: names ONE spelling of the thing it asks about is the §CORE-81 class, one level down.
ONE_HOME_ENTRY_POINTS = ("can_name_a_stored_row", "refuse_if_unstorable")


def _unguarded_counts():
    """module -> how many of its route functions filter on their own path id without asking.

    ★ THE CALL GRAPH IS PER MODULE, NOT PER FILE (2026-12-20) ★ — `approvals/router.py` reaches its
    chokepoint in `approvals/engine.py`, and a per-file fixpoint called that route unguarded while
    the question was in fact asked. A module is the unit a chokepoint belongs to."""
    counts = collections.Counter()
    modules = set()
    by_module = collections.defaultdict(list)
    for path in sorted(glob.glob(os.path.join(HERE, "app/modules/*/*.py"))):
        module = path.split(os.sep + "app" + os.sep + "modules" + os.sep)[1].split(os.sep)[0]
        modules.add(module)
        try:
            by_module[module].append(ast.parse(open(path, encoding="utf-8").read()))
        except Exception:
            continue
    for module, trees in by_module.items():
        fns = [n for tree in trees for n in ast.walk(tree)
               if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
        calls = {n.name: _called_names(n) for n in fns}
        guarded = {name for name, c in calls.items()
                   if c & set(ONE_HOME_ENTRY_POINTS)}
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


# ── §G the REFUSAL has a home too ────────────────────────────────────────────────────────────────
section("§G  the one raiser — wiring a module is one line, or the next module will not be wired")

# ★ WHY THIS SECTION EXISTS (§CORE-105, access-probe run 355, 2026-12-20) ★ The predicate had a home
# from 2026-12-06. The REFUSAL did not: chat wrote `_channel_row`, pos `_stored_or_404`, recovery
# `_claim_or_404`, each re-deciding the status and the wording. So wiring the next module meant
# writing the refusal again, and a module was only ever wired on the day an access-probe run landed
# on it — six in three weeks, while ELEVEN record-keyed reads in six other modules went on crashing.
# A predicate nobody can reach in one line is a predicate the next module will not ask.
import inspect                                                   # noqa: E402

_RAISER = getattr(stored_id, "refuse_if_unstorable", None)
ok(callable(_RAISER), "G1 the one raiser exists in the one home")

_sig = inspect.signature(_RAISER)
ok(_sig.parameters["detail"].default is inspect.Parameter.empty,
   "G2 `detail` is a REQUIRED argument — a house sentence behind it would make every route's "
   "refusal the same words, and a refusal that reads differently from 'no such row' is an oracle")
ok(_sig.parameters["kind"].kind is inspect.Parameter.KEYWORD_ONLY
   and _sig.parameters["status"].kind is inspect.Parameter.KEYWORD_ONLY,
   "G3 `kind` and `status` are keyword-only, so neither is ever passed by accident as the wording")

from fastapi import HTTPException as _HTTPException               # noqa: E402

ok(_RAISER("55c5df6e-0f26-4cca-967b-485bd629c678", "not found") is None,
   "G4 ★ NO LOCKOUT ★ a storable id passes through silently — the store is still asked")

_raised = None
try:
    _RAISER("123", "visit not found")
except _HTTPException as e:
    _raised = e
ok(_raised is not None and _raised.status_code == 404 and _raised.detail == "visit not found",
   "G5 an unstorable id raises the ROUTE'S OWN refusal, verbatim")

_status_raised = None
try:
    _RAISER("123", "you are not a member", status=403)
except _HTTPException as e:
    _status_raised = e
ok(_status_raised is not None and _status_raised.status_code == 403,
   "G6 the status is the route's own — a 403 route still answers 403, or the code is an oracle")

_kind_raised = False
try:
    _RAISER("55c5df6e-0f26-4cca-967b-485bd629c678", "no", kind="int8")
except _HTTPException:
    _kind_raised = True
ok(_kind_raised, "G7 an UNDECLARED key shape is refused rather than vouched for (§A4, through the raiser)")

ok("def can_name_a_stored_row" in _core and "except Exception" in body_of(
       _core, "can_name_a_stored_row"),
   "G8 the silent predicate SURVIVES the raiser — a chokepoint answering None (approvals, whose two "
   "callers refuse in different words) still has a total, non-raising question to ask")

# The sweep must know BOTH ways in, or a module wired through the raiser reads as untouched and the
# ratchet goes stale pointing at work already done. This is §CORE-81's class one level down: a lock
# that names ONE spelling of the thing it asks about.
ok(set(ONE_HOME_ENTRY_POINTS) == {"can_name_a_stored_row", "refuse_if_unstorable"},
   "G9 §F's sweep names exactly the one home's entry points — no more, and none missing")
_core_fns = {m.group(1) for m in re.finditer(r"^def (\w+)\(", _core, re.M)}
ok({n for n in _core_fns if not n.startswith("_")} == set(ONE_HOME_ENTRY_POINTS),
   f"G10 the one home's PUBLIC surface is exactly what §F sweeps for — a third entry point would be "
   f"invisible to the coverage half (found: {sorted(n for n in _core_fns if not n.startswith('_'))})")

# No module re-implements the raise. A private `_..._or_404` that asks the one home is a
# DEREFERENCE and is pinned in §D; what is forbidden is deciding the shape again beside it.
for rel, source in (("approvals", APPROVALS), ("asset", ASSET_PO), ("commcalc", COMMCALC),
                    ("remediation", REMEDIATION), ("storevisit", STOREVISIT)):
    ok(not calls_attr(source, "uuid", "UUID"),
       f"G11 {rel} does not cast a uuid itself to decide whether to refuse")

_core_raises = [n for n in ast.walk(ast.parse(_core)) if isinstance(n, ast.Raise)]
# ★ THE ORDER, learned the hard way on the day this shipped ★ A gate whose refusal is the caller's
# AUTHORITY must answer BEFORE the identifier's shape: a caller who may not be here is told that, and
# a malformed id must not turn a 403 into a 404 (which would tell an unauthorized stranger that their
# id was the wrong shape — a smaller oracle, but an oracle). The first draft put the shape check
# first and TWO existing suites went red for exactly that reason: `test_storevisit_route_authority`
# ("every visit write refuses an individual contributor") and the credential-reveal console. The
# shape question belongs immediately before the STORE, never before the gate.
_AUTHORITY_BEFORE_SHAPE = (
    ("app/modules/storevisit/router.py", "require_not_individual_contributor",
     "_visit_id_or_404", ("end_visit", "update_visit", "submit_visit", "upload_photo",
                          "save_action_items", "save_action_plan", "signoff")),
    ("app/modules/commcalc/router.py", "_require_import_admin",
     "_data_source_id_or_404", ("reveal_source_password", "delete_data_source", "run_data_source",
                                "data_source_login_start", "data_source_reports",
                                "save_data_source_reports")),
)
for rel, gate, shape, fns in _AUTHORITY_BEFORE_SHAPE:
    source = src(rel)
    for fn in fns:
        fn_src = body_of(source, fn)
        ok(bool(fn_src), f"G13 {rel}::{fn} still exists")
        if gate in fn_src and shape in fn_src:
            ok(fn_src.index(gate) < fn_src.index(shape),
               f"G13 {rel}::{fn} asks the SHAPE before the caller's AUTHORITY — a caller who may "
               f"not be here must be told that first, or a malformed id turns a 403 into a 404")
        else:
            ok(shape in fn_src,
               f"G13 {rel}::{fn} no longer asks the shape at all")

ok(len(_core_raises) == 1,
   f"G12 exactly one raise in the one home — the refusal has ONE wording decision, not two "
   f"(found {len(_core_raises)}). Counted from the AST, like every other absence claim here — a "
   f"text search is what went vacuous on commcalc (see `string_literals`)")


print(f"\n{'=' * 78}\nstored-id shape lock: {PASS} passed, {FAIL} failed")
if FAIL:
    print("A GATE THAT CANNOT ANSWER IS NOT A GATE — rewire the caller or remove the second copy.")
raise SystemExit(1 if FAIL else 0)
