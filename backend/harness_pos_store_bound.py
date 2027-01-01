#!/usr/bin/env python3
"""THE LOCK for "may this caller see THIS store's POS record" (index §POS-21).

WHAT IT GUARDS, and why a lock and not a test. The rule was never missing from anybody's head: POS
resolved the caller's reporting span and dropped the rows outside it — in the COLLECTION reads. Its
by-id siblings answered from the id alone and did not even take an `authorization` parameter. So the
defect is not a wrong rule, it is a caller that stopped asking, and the only thing that catches that
is a check that fails the BUILD when it happens again.

It therefore asks four things:

  §A  the one home exists, decides, and never reads or raises
  §B  every POS read that touches a store-keyed table either DEREFERENCES the one home or is named
      in an EXCUSED inventory with a reason
  §C  the module holds exactly ONE raiser, and the store-key comparison is not respelled anywhere
      inside pos/
  §D  the excused inventory is non-stale, and the NULL-store policy cannot be answered by default

Stdlib only, on purpose: this runs as the static step of the employee-reach job, which installs no
requirements (the §CORE-75 trap — a lock that imports the app dies on ModuleNotFoundError, and an
`except` that SKIPS turns a dead lock green).

Run:  python3 backend/harness_pos_store_bound.py
      python3 backend/harness_pos_store_bound.py --disarm   # prove the sweep can go red
"""
import ast
import os
import re
import sys
from app.core.source_segment import source_segment  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
# The ruling has ONE home and the locks READ it (index §19.18) — a literal here is the copy this very
# file exists to forbid, and `module_graph` imports with no requirements installed, which this static
# step depends on.
from app.modules.core.module_graph import home_under_app       # noqa: E402

POS = os.path.join(HERE, "app", "modules", "pos")
HOME = os.path.join(HERE, "app", home_under_app("pos_record_store_bound"))
ROUTER = os.path.join(POS, "router.py")

# The pos tables whose rows BELONG to a store. A read of one of these answers "whose store's record
# is this", so it must ask the bound. Named here rather than derived because the question is about
# MEANING: `pos.customers` carries no store column at all and a customer shops at any of them.
STORE_KEYED_TABLES = (
    "sales", "sale_lines", "activations", "activation_notes", "trade_ins",
    "inventory_serial", "inventory_standard", "inventory_adjustments",
    "receipt_imports", "register_sessions", "held_sales", "special_orders",
    "store_transfers", "purchase_orders",
)

# Any name that means "the one home was asked". `_span_filter` is the collection form and delegates
# to it; `_require_record_store` / `_require_transfer_store` are the module's two raisers; `_sbound`
# is the home itself; `_working_span` and `_require_pos_perm` are the module's other gates, which
# bound a read by standing rather than by store.
DEREFERENCES = (
    "_sbound.", "_span_filter", "_require_record_store", "_require_transfer_store",
    "_caller_store_keyset", "_working_span", "_require_pos_perm", "_held_terminal",
)

# ── §B's EXCUSED inventory — each entry states WHY, and §D proves none of them is stale ──────────
# A reason is a SENTENCE, and the function must still exist. "Excused" never means "not checked".
EXCUSED = {
    "list_customers": "pos.customers carries no store column at all — a customer shops at any store "
                      "in the tenant, so the record belongs to the org and not to a store; the read "
                      "is org-scoped and `_require_member` gates it.",
    "get_customer": "the same org-level record as list_customers, by id; the PII reveal on it is "
                    "gated separately by _require_pos_perm.",
    "report_w9_status": "a W-9 is a property of the CUSTOMER (org-level), not of a store; the report "
                        "answers which certificates lapse when and names no store's figures.",
    "vendor_pull_orders": "the inbound VENDOR api — its caller is a vendor access token, not an "
                          "employee, and the read is bounded to that vendor's own key. A store span "
                          "is not a fact about a vendor.",
}

# ── §C3's excused COPY of the comparison, with the proof that keeps it honest ────────────────────
# `working_store._in_keyset` is a second spelling of `core.scope.in_keyset`, DECLARED as such and
# pinned by §E of its own harness, which RUNS both over the same rows. It is excused here rather than
# folded in because §E2 of that harness asserts the opposite design decision for §POS-14 — that the
# pure module imports nothing needing a client — and reversing a locked ruling in another section is
# not a security pass's business. ★ ITS STATED PREMISE IS STALE AND IS REPORTED, NOT PATCHED: measured
# 2026-12-17, `app.core.scope` imports with NO Supabase, fastapi or pydantic installed, so "cannot
# import without dragging a Supabase client into a pure module" is no longer true. Folding it in is a
# §POS-14 change, with §E/§H3 to re-aim (they would otherwise compare a function with itself and pass
# vacuously).
COPY_EXCUSED = {
    "working_store.py": (
        "a declared second spelling of core.scope.in_keyset whose agreement is PROVED by running "
        "both over the same rows, not asserted; folding it in reverses a locked §POS-14 decision",
        "harness_pos_working_store.py"),
}

# ★ TRIPWIRE PINS, deliberately exact ★ The store-keyed POS reads this sweep must find, and how many
# of them are keyed by id. Measured 2026-12-17. A bare lower bound here would pass while the sweep
# went blind, which is the §CORE-82.5 defect; when a POS read is added or removed, re-count by hand
# and re-pin. Lowering one to make a red go away is the one thing these must never be used for.
# 27 since 2026-12-19 (§POS-23): `GET /pos/register/close-sheet`, what a register has to count
# before it closes. RE-COUNTED, never arithmetic on the pin — the same sweep, with the same
# `_with_shared_reads` reach, was run over a WORKTREE OF origin/main and over this tree and the two
# sets differenced: ADDED exactly `/register/close-sheet`, REMOVED nothing. The by-id pin is
# unchanged because the new read is keyed on a session id in the QUERY, not in the path.
# 2026-12-20 (§POS-27): 27 -> 30. VERIFIED BY HAND, not widened — the same sweep run against a
# clean worktree of origin/main answers 27, and the difference is exactly the three new GET
# endpoints `/register/x-report`, `/register/z-report` and `/register/day-reports`. NOTHING was
# removed. (The pin moving UP is the expected direction when handlers are added; a pin that moves
# DOWN means the sweep lost sight of something — see §POS-23, where it went 26 -> 25 on a refactor.)
POS_STORE_KEYED_READS = 30
POS_STORE_KEYED_BY_ID = 7

FAILED = []


def check(ok, label):
    print(("  ok   " if ok else "  FAIL ") + label)
    if not ok:
        FAILED.append(label)
    return ok


def _src(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def _handlers(path, src):
    """Every decorated route handler in `path`: (methods, route, name, body)."""
    out = []
    for node in ast.walk(ast.parse(src)):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        routes = []
        for dec in node.decorator_list:
            if (isinstance(dec, ast.Call) and isinstance(dec.func, ast.Attribute)
                    and dec.func.attr in ("get", "post", "put", "patch", "delete")
                    and dec.args and isinstance(dec.args[0], ast.Constant)):
                routes.append((dec.func.attr.upper(), dec.args[0].value))
        if routes:
            out.append((routes, node.name, source_segment(src, node) or ""))
    return out


# ── §B's REACH THROUGH A SHARED READ (2026-12-19, §POS-23) ───────────────────────────────────────
# The sweep finds a store-keyed read by the `.table(...)` call in a HANDLER'S OWN BODY. That is
# exactly as far as it reaches, so moving a read into a shared helper takes it out of the sweep
# SILENTLY — the pin went 26 -> 25 when `register_drawer_cash` stopped re-deriving the drawer and
# started dereferencing `pos/register_count`, and a bare re-pin would have recorded the blindness as
# the new truth. ★ Same class as §CORE-82.5, which caught this file's lower bound. ★
#
# So a handler is read WITH the bodies of the module-level helpers it calls. The helpers are named,
# not discovered: a discovered set would quietly stop including one.
SHARED_READS = ("_register_session_row", "_register_payments", "_register_offered")


def _with_shared_reads(code, src):
    """A handler's body plus the bodies of the shared reads it calls, so a read that moved into a
    helper is still the handler's read as far as this sweep is concerned."""
    out = code
    for helper in SHARED_READS:
        if re.search(r"\b%s\s*\(" % helper, code):
            m = re.search(r"\ndef %s\(.*?(?=\n@router\.|\ndef )" % helper, src, re.S)
            if m:
                out += m.group(0)
    return out


def _code_only(src):
    """The file's CODE with every docstring and comment removed.

    An absence check that greps raw source is satisfied — or tripped — by prose that merely NAMES
    what it forbids, and this file's own header names all of it. Comments are stripped by `ast`
    (which never sees them) plus a line pass; `//`-before-`/* */` is the JS trap and does not arise
    in Python, but the ORDER still matters: strings first, then `#`.
    """
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if (isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
                and node.body and isinstance(node.body[0], ast.Expr)
                and isinstance(node.body[0].value, ast.Constant)
                and isinstance(node.body[0].value.value, str)):
            node.body = node.body[1:] or [ast.Pass()]
    return ast.unparse(ast.fix_missing_locations(tree))


def main(disarm=False):
    home_src, router_src = _src(HOME), _src(ROUTER)

    print("\n§A  the one home decides, and never reads or raises")
    home_tree = ast.parse(home_src)
    fns = {n.name for n in ast.walk(home_tree)
           if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
    for want in ("record_verdict", "record_verdict_any", "rows_in_span", "rows_in_span_any",
                 "allows", "store_of"):
        check(want in fns, f"§A1 the home answers `{want}`")
    names = set()
    for node in ast.walk(home_tree):
        if isinstance(node, ast.Name):
            names.add(node.id)
        elif isinstance(node, ast.Attribute):
            names.add(node.attr)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            names.add(getattr(node, "module", "") or "")
            names.update(a.name for a in node.names)
    for forbidden in ("get_supabase", "table", "HTTPException", "requests", "Header", "httpx"):
        check(forbidden not in names, f"§A2 the home never touches `{forbidden}`")
    check("in_keyset" in names,
          "§A3 the store-key comparison is core.scope's, not a second spelling of it")
    check("REFUSAL" in home_src and "{" not in re.search(
        r'REFUSAL = "([^"]*)"', home_src).group(1),
        "§A4 one refusal, a sentence, naming no store")

    print("\n§B  every store-keyed POS read asks the bound, or is excused by name")
    reads = []
    for fname in sorted(os.listdir(POS)):
        if not fname.endswith(".py"):
            continue
        path = os.path.join(POS, fname)
        src = _src(path)
        for routes, name, body in _handlers(path, src):
            if not any(m == "GET" for m, _ in routes):
                continue
            code = _with_shared_reads(body, src)
            tables = {t for t in re.findall(r'\.table\(\s*["\']([a-z_]+)["\']', code)
                      if t in STORE_KEYED_TABLES}
            if tables:
                reads.append((routes[0][1], name, sorted(tables), code))
    # ★ AN EXACT PIN, NOT A LOWER BOUND (§CORE-82.5, which caught this very file). A bare `>= 20` on
    # a set DERIVED from the code cannot tell "the sweep found them all" from "the sweep went blind
    # and still cleared the floor". Re-verify, then re-pin — never relax.
    check(len(reads) == POS_STORE_KEYED_READS,
          f"§B1 the sweep found {len(reads)} store-keyed POS reads, pinned "
          f"{POS_STORE_KEYED_READS} — re-count by hand and re-pin, never widen")
    unbound = []
    for route, name, tables, code in reads:
        if disarm and name == "get_sale":
            code = code.replace("_require_record_store", "pass  #")
        asked = any(d in code for d in DEREFERENCES)
        if not asked and name not in EXCUSED:
            unbound.append(f"{route} ({name}) reads {tables}")
    check(not unbound,
          "§B2 no store-keyed POS read answers from the id alone" +
          ("\n         " + "\n         ".join(unbound) if unbound else ""))
    by_id = [r for r in reads if "{" in r[0]]
    check(len(by_id) == POS_STORE_KEYED_BY_ID,
          f"§B3 the sweep reaches the BY-ID reads too ({len(by_id)}, pinned "
          f"{POS_STORE_KEYED_BY_ID}) — they are the half the bound was missing from")

    print("\n§C  one raiser, and the comparison respelled nowhere in pos/")
    raisers = re.findall(r'def (_require_\w*_store)\(', router_src)
    check(sorted(raisers) == ["_require_record_store", "_require_transfer_store"],
          f"§C1 the module holds exactly its two declared raisers, not {raisers}")
    router_code = _code_only(router_src)
    # `ast.unparse` normalises quotes, so the needle must match the UNPARSED form, not the source's.
    raised = (router_code.count("HTTPException(403, v['refusal'])")
              + router_code.count('HTTPException(403, v["refusal"])'))
    check(raised == len(raisers),
          f"§C2 the refusal is raised only by those {len(raisers)} raisers, from the home's own "
          f"verdict (found {raised})")
    copies = []
    for fname in sorted(os.listdir(POS)):
        if not fname.endswith(".py") or fname in ("store_bound.py",) or fname in COPY_EXCUSED:
            continue
        code = _code_only(_src(os.path.join(POS, fname)))
        if "in_keyset" in code:
            copies.append(fname)
    check(not copies,
          f"§C3 no file in pos/ spells the store-key comparison itself (found in {copies}) — a "
          "correct answer written at a caller is the next divergence")
    # An excused copy is only excused while its agreement is PROVED. Without this, the excuse is the
    # hole the rule exists to close.
    for fname, (why, proof) in sorted(COPY_EXCUSED.items()):
        check(len(why.split()) >= 10, f"§C3a the copy in `{fname}` states a reason, not a label")
        proof_src = _src(os.path.join(HERE, proof))
        check("_in_keyset" in proof_src and "in_keyset(k, v)" in proof_src,
              f"§C3b `{proof}` still RUNS both implementations over the same rows, so the copy in "
              f"`{fname}` cannot silently diverge")
    check("_sbound.rows_in_span" in router_code,
          "§C4 `_span_filter` DELEGATES to the home rather than holding its own predicate")

    print("\n§D  the excuses are non-stale, and the NULL policy cannot be defaulted")
    all_fn_names = set()
    for fname in sorted(os.listdir(POS)):
        if fname.endswith(".py"):
            all_fn_names |= {n.name for n in ast.walk(ast.parse(_src(os.path.join(POS, fname))))
                             if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
    for name, why in sorted(EXCUSED.items()):
        check(name in all_fn_names, f"§D1 excused `{name}` still exists")
        check(len(why.split()) >= 8, f"§D2 excused `{name}` states a reason, not a label")
    for fn in ("record_verdict", "record_verdict_any", "rows_in_span", "rows_in_span_any", "allows"):
        node = next(n for n in ast.walk(home_tree)
                    if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == fn)
        kwonly = {a.arg for a in node.args.kwonlyargs}
        has_default = any(d is not None for d in node.args.kw_defaults)
        check("null_store" in kwonly and not has_default,
              f"§D3 `{fn}` requires the NULL-store policy to be STATED (no default)")
    check("NULL_ALLOW" in router_src and "NULL_REFUSE" in router_src,
          "§D4 the router states the policy at its callers rather than inheriting a house guess")

    print("\n" + "=" * 78)
    print(f"pos store bound lock: {'FAILED ' + str(len(FAILED)) if FAILED else 'all checks passed'}")
    return 1 if FAILED else 0


if __name__ == "__main__":
    disarm = "--disarm" in sys.argv
    rc = main(disarm=disarm)
    if disarm:
        print("\n(disarm run: a FAILURE above is the PROOF the sweep works)")
        sys.exit(0 if rc else 1)
    sys.exit(rc)
