#!/usr/bin/env python3
"""LOCK — AN ENDPOINT'S ORG IS A QUERY PARAM, NEVER A `Form` FIELD.

OWNER, 2026-12-02, verbatim: *"That data source was not found for this company."* — trying to deliver
NY LOGISTICS' mapped sales report by hand.

THE DEFECT, and it is one character of API surface. `POST /commcalc/pos-report/upload` declared

    org_id: str = Form(ORG_ID)          # ORG_ID == "00000000-0000-0000-0000-000000000001"

FastAPI populates a `Form(...)` parameter from the MULTIPART BODY **only**: a query string or a header
of the same name does not reach it. The platform's tenant middleware scopes a request by rewriting the
QUERY STRING, and the browser client already sent the right thing — `lib/client.substituteHouseOrg`
swaps the house literal in the query for the active tenant. None of that could reach a form field. So
the parameter fell back to its default, the HOUSE ORG LITERAL, for every caller, and the handler then
looked up the tenant's own `data_source` row under the house org and answered "not found for this
company".

**The door therefore only ever worked for the one tenant whose org id IS the house default.** Measured
2026-12-02: `commcalc.portal_metric_day` is empty for EVERY org and NY LOGISTICS has zero
`upload_trace` rows, which is consistent with this and not with an ingest that failed.

THE CLASS, named so nobody re-derives it: **a parameter whose value the platform supplies must be
declared where the platform can reach it.** This is not about orgs alone — it is about a default that
is a real, valid-looking value. `Form(ORG_ID)` cannot error; it answers confidently with the house
org, which is also a real tenant (`storeops.tenants` → "Cellfonz R Us"), so nothing anywhere looked
wrong. Compare §CORE-56's *"a default copied into data is no longer a default"*.

IT WAS ALREADY KNOWN AND WRITTEN DOWN. `POST /commcalc/hotsheet/upload`, in the same file, carries:

    org_id: str = ORG_ID,   # query param (NOT Form) so tenant middleware can rewrite it; Form fields
                            # are unreachable to it

A comment is not a lock. 600 endpoints in that file declare `org_id: str = ORG_ID`; exactly one did
not, and that one was the only multipart door a non-house tenant needed. Hence this file.

WHY AN AST. A text search for `Form(ORG_ID)` matches the explanatory COMMENTS that the fix itself
adds, so it would pass or fail for the wrong reason (and this repo has been bitten by comment
handling before — see the comment-strip-order trap). This reads the real signatures: every route
handler's `org_id`-shaped parameter, and what its default actually is.

DB-FREE, stdlib only. Run: python3 backend/harness_org_is_never_a_form_field.py
"""
from __future__ import annotations

import ast
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent
APP = ROOT / "app"

# The parameter names that carry a TENANT the platform is responsible for scoping. `org_id` is the
# platform's own name for it; the others are the spellings a handler might reach for.
ORG_PARAMS = {"org_id", "orgid", "org", "tenant_id", "active_org"}
# The FastAPI markers that read from the request BODY, which the tenant middleware cannot rewrite.
BODY_MARKERS = {"Form", "Body", "File"}

fails: list[str] = []
checked = 0


def _marker(default):
    """`Form(...)` / `Body(...)` → its name; anything else → None."""
    if isinstance(default, ast.Call):
        f = default.func
        name = f.id if isinstance(f, ast.Name) else (f.attr if isinstance(f, ast.Attribute) else None)
        if name in BODY_MARKERS:
            return name
    return None


def _is_route(fn):
    for d in fn.decorator_list:
        node = d.func if isinstance(d, ast.Call) else d
        if isinstance(node, ast.Attribute) and node.attr in (
                "get", "post", "put", "patch", "delete", "head", "options"):
            return True
    return False


def main():
    global checked
    for path in sorted(APP.rglob("*.py")):
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except SyntaxError as e:
            fails.append(f"{path.relative_to(ROOT)}: does not parse ({e})")
            continue
        for fn in ast.walk(tree):
            if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)) or not _is_route(fn):
                continue
            args = fn.args
            # line up positional/kw-only parameters with their defaults
            pairs = list(zip(args.args[len(args.args) - len(args.defaults):], args.defaults))
            pairs += [(a, d) for a, d in zip(args.kwonlyargs, args.kw_defaults) if d is not None]
            for a, d in pairs:
                if a.arg.lower() not in ORG_PARAMS:
                    continue
                checked += 1
                m = _marker(d)
                if m:
                    fails.append(
                        f"{path.relative_to(ROOT)}:{a.lineno}: route `{fn.name}` takes its tenant as "
                        f"`{a.arg}: ... = {m}(...)`. FastAPI fills a {m} parameter from the request BODY "
                        f"only, and the tenant middleware scopes a request by rewriting the QUERY STRING "
                        f"— so this silently resolves to its DEFAULT (the house org) for every caller, "
                        f"and the endpoint works for exactly one tenant. Declare it as a query parameter: "
                        f"`{a.arg}: str = ORG_ID`.")

    # ── NEGATIVE CONTROLS — the exact defect this was written for, and two near misses ────────────
    # A lock nobody has seen go red is not a lock. Each control is parsed the same way a real file is.
    def judge(src):
        out = []
        for fn in ast.walk(ast.parse(src)):
            if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)) or not _is_route(fn):
                continue
            ar = fn.args
            pr = list(zip(ar.args[len(ar.args) - len(ar.defaults):], ar.defaults))
            pr += [(a, d) for a, d in zip(ar.kwonlyargs, ar.kw_defaults) if d is not None]
            out += [a.arg for a, d in pr if a.arg.lower() in ORG_PARAMS and _marker(d)]
        return out

    controls = [
        # Z1 — the real defect, verbatim in shape.
        ("Z1 the shipped defect", True, "@router.post('/x')\n"
         "async def h(file: UploadFile = File(...), org_id: str = Form(ORG_ID)): pass\n"),
        # Z2 — the correct shape must NOT red, or the lock would block every upload endpoint.
        ("Z2 the correct shape", False, "@router.post('/x')\n"
         "async def h(file: UploadFile = File(...), org_id: str = ORG_ID): pass\n"),
        # Z3 — a keyword-only tenant, the shape that slips past a positional-only reader.
        ("Z3 a keyword-only tenant", True, "@router.post('/x')\n"
         "async def h(*, a: int = 1, tenant_id: str = Form('x')): pass\n"),
        # Z4 — a plain function with the same signature is NOT a route and must not red.
        ("Z4 not a route", False, "def helper(org_id: str = Form('x')): pass\n"),
    ]
    for label, should_red, src in controls:
        red = bool(judge(src))
        if red != should_red:
            fails.append(f"CONTROL {label}: expected {'RED' if should_red else 'GREEN'}, got "
                         f"{'RED' if red else 'GREEN'} — the lock does not do what this file claims")

    if not checked:
        print("FAIL — the lock found NO tenant parameter on any route, so it is anchored on names that "
              "no longer exist and would pass vacuously. Re-point it before trusting it.")
        return 1
    if fails:
        print(f"FAIL — {len(fails)} route(s) take their tenant where the platform cannot set it:\n")
        for f in fails:
            print("  · " + f)
        return 1
    print(f"PASS — all {checked} tenant parameter(s) on {APP.name}'s routes are query parameters the "
          f"tenant middleware can rewrite, so a multipart upload lands under the company the caller is "
          f"actually looking at.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
