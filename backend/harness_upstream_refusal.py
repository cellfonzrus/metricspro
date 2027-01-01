#!/usr/bin/env python3
"""LOCK — WHOSE REFUSAL WAS THIS (index §CORE-110, access-probe run 362, 2026-12-27). DB-free.

    python3 harness_upstream_refusal.py

WHAT IT HOLDS. `app/core/upstream_refusal.py` is the ONE home for "did the control in FRONT of the
data API refuse this request, rather than the platform failing". Every error MASKER — the place an
unplaceable exception becomes an HTTP answer — must ASK it, and nobody may answer it a second time.

WHY A LOCK AND NOT A TEST. The defect was invisible to 300+ harnesses and every test, because no
test builds an exception it has never seen. What goes wrong NEXT is structural: a third masker is
written and does not ask (§CORE-88's shape — LOOK FOR THE ABSENCE), or somebody copies the two-fact
test into a module "just for this route" and the two copies drift (CLAUDE.md's duplicate defect).
§D sweeps the WHOLE backend tree for maskers rather than checking a hand-kept list, so a masker
nobody told this file about REDS THE BUILD instead of passing silently.

ASKED OF THE TREE, NEVER OF PROSE. §CORE-32 forbids tokenising (PEP 701 blinds that to f-strings)
and a grep of raw source is satisfied by a comment (the §CORE-105.6c lesson: an absence claim read a
file whose code had been thrown away and a planted second copy did not red). Every check here walks
`ast` and reads string VALUES through `harnesslib.py_string_parts`.
"""
import ast
import os
import sys
from app.core.source_segment import source_segment  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from app.modules.core.module_graph import home_under_app        # noqa: E402
import harnesslib                                               # noqa: E402

APP = os.path.join(HERE, "app")
HOME_REL = home_under_app("upstream_refusal")                   # the graph is the one home for the ruling
HOME = os.path.join(APP, HOME_REL)

# The maskers, by the file and the function that holds each. A masker is "the function that turns an
# exception it could not place into an HTTP answer". Both were wired in the same change, because one
# of two fixed is the same defect wearing a hat.
WIRED = {
    "main.py": ("dispatch", "_log_system_error", "_refusal_before_our_own_5xx"),
    os.path.join("modules", "core", "router.py"): ("_masked_500",),
}

# How a caller may spell the dereference. A caller ASKS; it never re-derives.
ASKS = ("upstream_refusal.classify", "_ur.classify")

# The sentence a masker answers a GENUINE crash with. §D finds maskers by this fact about the code,
# not by their names: any function that builds it is a masker.
MASKED_SENTENCE = "A system error occurred"

fails, checks = [], 0


def ok(label, cond, why=""):
    global checks
    checks += 1
    if not cond:
        fails.append(f"{label}: {why}")


def src(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def py_files(root):
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d != "__pycache__"]
        for fn in filenames:
            if fn.endswith(".py"):
                yield os.path.join(dirpath, fn)


def calls_in(node):
    """Every dotted call name reachable from `node` (`a.b.c(...)` -> "a.b.c")."""
    out = set()
    for n in ast.walk(node):
        if isinstance(n, ast.Call):
            parts, f = [], n.func
            while isinstance(f, ast.Attribute):
                parts.append(f.attr)
                f = f.value
            if isinstance(f, ast.Name):
                parts.append(f.id)
                out.add(".".join(reversed(parts)))
    return out


def docstring_nodes(node):
    """Every node that IS a docstring in this subtree. ★ THE TRAP THIS LOCK FELL INTO FIRST ★ — four
    §CORE-71 chokepoints NAME the masked sentence in their prose, explaining the very defect they
    fixed. A sweep that reads a function's strings without dropping its docstring reports all four as
    unwired maskers, and the next person relaxes the check instead of the sweep (§CORE-105.6c's
    lesson in the other direction: a prose match is not a code match)."""
    out = set()
    for n in ast.walk(node):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Module)):
            body = getattr(n, "body", None) or []
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
                    and isinstance(body[0].value.value, str):
                out.add(id(body[0].value))
    return out


def code_strings_of(node):
    """Every string literal of this subtree that is CODE — docstrings dropped, f-string parts kept."""
    skip = docstring_nodes(node)
    out = []
    for n in ast.walk(node):
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in skip:
            out.append(n.value)
        elif isinstance(n, ast.JoinedStr):
            out.extend(v.value for v in n.values
                       if isinstance(v, ast.Constant) and isinstance(v.value, str))
    return out


def functions(tree):
    return {n.name: n for n in ast.walk(tree)
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}


# ── §A the one home exists, is where the graph says, and answers the question ─────────────────────
ok("A1 the home is where the module graph says", os.path.isfile(HOME), f"missing {HOME_REL}")
home_src = src(HOME) if os.path.isfile(HOME) else ""
home_tree = ast.parse(home_src) if home_src else ast.parse("")
home_fns = functions(home_tree)
ok("A2 `classify` is the question callers ask", "classify" in home_fns, "no classify()")
for name in ("REFUSED", "RATE_LIMITED", "UNREACHABLE", "SENTENCES", "SEVERITIES"):
    ok(f"A3 the home declares {name}", name in home_src)

# ── §B the home is PURE: no I/O, no app imports, nothing that can fail on the error path ─────────
_home_imports = set()
for n in ast.walk(home_tree):
    if isinstance(n, ast.Import):
        _home_imports.update(a.name for a in n.names)
    elif isinstance(n, ast.ImportFrom):
        _home_imports.add(n.module or "")
ok("B1 the home imports no app module", not any(m.startswith("app") for m in _home_imports),
   f"imports {sorted(m for m in _home_imports if m.startswith('app'))}")
for banned in ("requests", "urllib", "httpx", "socket", "supabase", "postgrest"):
    ok(f"B2 the home does not import {banned}", banned not in _home_imports)
_home_calls = calls_in(home_tree)
for banned in ("open", "print", "get_supabase"):
    ok(f"B3 the home never calls {banned} on the error path", banned not in _home_calls)
ok("B4 `classify` cannot raise for any input",
   any(isinstance(n, ast.Try) for n in ast.walk(home_fns.get("classify", ast.parse("")))),
   "classify() has no try/except — a classifier fault would replace the real error")

# ── §C every WIRED masker dereferences the one home ───────────────────────────────────────────────
for rel, fn_names in WIRED.items():
    path = os.path.join(APP, rel)
    ok(f"C0 {rel} exists", os.path.isfile(path))
    if not os.path.isfile(path):
        continue
    tree = ast.parse(src(path))
    fns = functions(tree)
    asked_anywhere = False
    for fn in fn_names:
        ok(f"C1 {rel}:{fn} is present", fn in fns, "the masker was renamed — re-aim, never relax")
        if fn in fns:
            if calls_in(fns[fn]) & set(ASKS):
                asked_anywhere = True
    ok(f"C2 {rel} asks the one home", asked_anywhere,
       f"no function of {sorted(fn_names)} calls {ASKS} — the masker stopped asking")
    # The answer it builds must be able to differ from 500, or asking changes nothing.
    ok(f"C3 {rel} can answer a status the verdict chose",
       'verdict["status"]' in src(path) or "verdict['status']" in src(path),
       "asks the home and then answers 500 regardless")

# ── §D ★ LOOK FOR THE ABSENCE ★ every masker in the tree is a WIRED one ───────────────────────────
# A masker is any function whose CODE (strings read from the tree, comments invisible) builds the
# masked sentence. A new one that does not ask reds the build here, which is the half a caller
# ratchet can never cover.
found = {}
for path in py_files(APP):
    rel = os.path.relpath(path, APP)
    try:
        tree = ast.parse(src(path))
    except SyntaxError:
        continue
    for name, fn in functions(tree).items():
        if any(MASKED_SENTENCE in t for t in code_strings_of(fn)):
            found.setdefault(rel, set()).add(name)
ok("D0 the sweep found the maskers at all (anti-vacuity)", bool(found),
   "no function builds the masked sentence — the sweep is reading the wrong tree")
for rel, names in sorted(found.items()):
    declared = set(WIRED.get(rel, ()))
    unknown = {n for n in names if n not in declared}
    ok(f"D1 every masker in {rel} is declared", not unknown,
       f"{sorted(unknown)} build the masked answer and this lock was never told — wire them to "
       f"app/{HOME_REL} and add them to WIRED, or the next refusal is a crash again")

# ── §E no SECOND copy of the two-fact test ────────────────────────────────────────────────────────
# The detection is "a BARE three-digit HTTP status AND an edge-shaped payload", and it is the PAIR
# that makes it. ★ ONE NEEDLE ALONE IS EMISSION, NOT DETECTION ★ — `sale_receipt` and two sibling
# renderers WRITE `<!doctype`, and `core/rate_limit` + `portal_backoff` WRITE "Too Many Requests"
# because the platform does its own throttling. Forbidding either alone red-flags five innocent
# files, and the fix for that is a sharper question, never a shorter list.
MARKUP_NEEDLES = ("<!doctype", "<html")
PHRASE_NEEDLES = ("forbidden", "too many requests", "service unavailable", "gateway timeout")
for path in py_files(APP):
    rel = os.path.relpath(path, APP)
    if rel == HOME_REL:
        continue
    try:
        low = " ".join(t for _ln, t in harnesslib.py_string_parts(src(path))).lower()
    except Exception:
        continue
    both = ([n for n in MARKUP_NEEDLES if n in low], [n for n in PHRASE_NEEDLES if n in low])
    ok(f"E1 no second edge-payload test in {rel}", not (both[0] and both[1]),
       f"holds markup {both[0]} AND reason phrases {both[1]} — that pair IS the test; "
       f"ask app/{HOME_REL} instead of answering it twice")

# ── §F the categories a masker files under come FROM the home ─────────────────────────────────────
for rel in WIRED:
    path = os.path.join(APP, rel)
    if not os.path.isfile(path):
        continue
    body = " ".join(t for _ln, t in harnesslib.py_string_parts(src(path)))
    for literal in ("blocked_upstream", "rate_limited_upstream", "data_store_unreachable"):
        ok(f"F1 {rel} does not hard-code the category {literal}", literal not in body,
           "the category is READ from the verdict, never typed beside it")

# ── §R ★ §CORE-111 ★ THE HOME IS ASKED OF THE CAUSE CHAIN, AND OF A HANDLER'S OWN 5xx ─────────────
# §CORE-110's home was reached from the outermost frame only, so a route doing
# `except Exception as e: raise HTTPException(500, str(e))` answered for itself and the home was
# never asked — measured on production `e539afe`, 24 filtered reads over 6 modules, 11 echoing the
# upstream page. Two things must not un-wire: the chain walk, and the app-level handler that asks.
_home_tree = ast.parse(home_src) if home_src else ast.parse("")
_home_funcs = functions(_home_tree)

ok("R1 the home walks the cause chain", "_chain" in _home_funcs,
   "classify answered of ONE exception object again — a catching handler then hides the refusal")
_chain_node = _home_funcs.get("_chain")
_chain_src = source_segment(home_src, _chain_node) if _chain_node is not None else ""
# ★ READ THE CODE, NOT THE PROSE ★ The first draft of R2 searched the whole source segment, so
# dropping the `__context__` hop while the docstring still EXPLAINED it passed the lock — the
# `a-lock-that-reads-prose-is-not-a-lock` trap, inside the very check written to prevent un-wiring.
# `code_strings_of` drops docstrings, and both spellings reach `getattr` as code strings.
_chain_code_strings = code_strings_of(_chain_node) if _chain_node is not None else []
for spelling in ("__cause__", "__context__"):
    ok(f"R2 the chain walk reads {spelling}", spelling in _chain_code_strings,
       "`raise X from e` sets __cause__ and a bare `raise X` sets __context__; one spelling is half "
       "the question (the `_fields` lesson, one level out). Asked of CODE strings, never the docstring")
ok("R3 the chain walk is bounded", "_CHAIN_DEPTH" in _chain_src and "range(" in _chain_src,
   "an unbounded walk makes the classifier the fault it exists to prevent")
ok("R4 the chain walk cannot loop on a cycle", "seen" in _chain_src and "id(" in _chain_src,
   "__context__ can point back; without identity-tracking this hangs on the error path")
ok("R5 `classify` asks the chain, not the object", "_chain(" in (
    source_segment(home_src, _home_funcs["classify"]) if "classify" in _home_funcs else ""),
   "classify stopped dereferencing _chain — the §CORE-111 defect restored verbatim")

_main_src = src(os.path.join(APP, "main.py")) if os.path.isfile(os.path.join(APP, "main.py")) else ""
_main_funcs = functions(ast.parse(_main_src)) if _main_src else {}
ok("R6 the app asks the home about a handler's OWN 5xx", "_refusal_before_our_own_5xx" in _main_funcs,
   "without it, every handler that catches its own exception opts out of the one home")
_h = source_segment(_main_src, _main_funcs["_refusal_before_our_own_5xx"]) if \
    "_refusal_before_our_own_5xx" in _main_funcs else ""
ok("R7 that handler asks the one home", any(a in _h for a in ASKS),
   "it must ASK `upstream_refusal.classify`, never re-derive whose refusal it was")
ok("R8 that handler is registered as an exception handler",
   "@app.exception_handler(StarletteHTTPException)" in _main_src,
   "an unregistered handler is a function nobody calls — the un-wiring that reds nothing else")
ok("R9 ★ NO LOCKOUT ★ it may only reach a 5xx", "status >= 500" in _h,
   "a 4xx the platform chose must read exactly as before; widening this takes screens away")
ok("R10 that handler never echoes the handler's own detail",
   "exc.detail" not in _h and "str(exc)" not in _h,
   "`detail` is SENTENCES[...] by construction — copying the handler's message restores the leak")

# ── §S ★ §CORE-112 ★ A 5xx WE CHOSE MAY NOT QUOTE THE EXCEPTION THAT CAUSED IT ───────────────────
# §CORE-111 pinned this as the next class: `HTTPException(500, f"… {type(e).__name__}: {e}")` hands
# the caller the exception's own text whether or not anybody upstream refused anything. MEASURED on
# production `ff8ce37`, 2026-12-29 (access probe run 364): `/commcalc/payout-schedule/preview` and
# `/account/liabilities-due` answered `ValueError: invalid literal for int() with base 10: 'or'` and
# `ValueError: Invalid isoformat string: …` while 15 sibling reads answered the masked sentence.
# What must not un-wire: the one home that compares a detail with its cause chain, and the same
# handler asking it when nobody refused anything.
ok("S1 the home answers whether a detail quotes its cause", "quotes_its_cause" in _home_funcs,
   "without it the 5xx answer path can only recognise sentence SHAPES somebody enumerated")
_q_node = _home_funcs.get("quotes_its_cause")
_q_strings = code_strings_of(_q_node) if _q_node is not None else []
_q_src = source_segment(home_src, _q_node) if _q_node is not None else ""
ok("S2 it is derived from the exception, not from a list of words",
   "_chain(" in _q_src and "detail" in _q_strings,
   "a needle list of exception names goes stale the day somebody raises a new one (RULE TWO)")
ok("S3 it compares the class name as well as the text",
   "__name__" in _q_src,
   "the two measured leaks interpolate `{type(e).__name__}: {e}`; the text alone misses the half "
   "where the class name is the only internal fact that travelled")
ok("S4 a coincidence is not a quotation", "_QUOTE_MIN" in _q_src,
   "str(e) of '' or 'x' appears in almost any sentence; without a floor every 5xx is masked")
# ★ ASKED OF THE CALL, NOT OF THE SEGMENT ★ The first draft of S5 searched `_h` (the handler's raw
# source), and the comment block above the call NAMES `quotes_its_cause` — so replacing the call with
# a literal `False` left this check green. The `a-lock-that-reads-prose-is-not-a-lock` trap, in the
# check written to prevent un-wiring, for the second consecutive section (§CORE-111's own R2 met it).
_h_node = _main_funcs.get("_refusal_before_our_own_5xx")
_h_calls = {ast.unparse(n.func) for n in ast.walk(_h_node) if isinstance(n, ast.Call)} if _h_node else set()
_h_tests = {ast.unparse(n) for n in ast.walk(_h_node) if isinstance(n, ast.Compare)} if _h_node else set()
ok("S5 the 5xx answer path asks that home", "upstream_refusal.quotes_its_cause" in _h_calls,
   "the handler stopped dereferencing it — the §CORE-112 defect restored verbatim. Asked of the CALL "
   "node: the comment above it names the function, so a source search passes with the call removed")
# The guard has to be on THAT branch. `status >= 500` also appears on the `classify` line, so asking
# the function for the phrase anywhere passes with this branch left ungated.
_guarded = any("upstream_refusal.quotes_its_cause" in ast.unparse(n.test)
               and "status >= 500" in ast.unparse(n.test)
               for n in ast.walk(_h_node) if isinstance(n, ast.If)) if _h_node else False
ok("S6 ★ NO LOCKOUT ★ that branch itself is reached only for a 5xx", _guarded,
   "a 4xx the platform chose, and a 5xx sentence the platform WROTE, must read exactly as before")
# Counted over STRING VALUES in the tree, never raw source — line 88's comment explains the sentence
# and a raw count would read that as a second copy (`a-lock-that-reads-prose-is-not-a-lock`).
_main_strings = [t for n in ast.walk(ast.parse(_main_src)) if isinstance(n, ast.Constant)
                 and isinstance(n.value, str) for t in [n.value]] if _main_src else []
ok("S7 the masked sentence has one home in main.py", "_masked_detail" in _main_funcs
   and sum("A system error occurred." in t for t in _main_strings) == 1,
   "the unhandled path and the handled path must answer the SAME words, or a caller can tell which "
   "frame answered; two copies is how they drift")
ok("S8 both answer paths use it", _main_src.count("_masked_detail(") >= 2,
   "one path left on its own literal is the duplicate this check exists to prevent")

print(f"\nupstream refusal lock: {checks - len(fails)} passed, {len(fails)} failed")
for f in fails:
    print("  FAIL", f)
sys.exit(1 if fails else 0)
