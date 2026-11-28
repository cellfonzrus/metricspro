"""ONE HOME — does a route in ANY module ASK WHO IS CALLING?

Index §CORE-55. Built 2026-11-28 by the daily security pass (§CORE-42), which probed `storevisit`
and found seven visit-lifecycle WRITE routes that take no `authorization` parameter at all — while
the sibling router in the SAME module asks on every one of its writes.

WHY THIS FILE EXISTS, and it is not the same defect as the routes it finds.
`storeops/route_authority.py` asked exactly this question one day earlier (§STOREOPS-07.8, PR #762)
and answered it correctly — for storeops, and only ever for storeops. Its `_module_dir()` returned
`os.path.dirname(__file__)`, so the sweep was NAILED to the directory it happened to live in and
could not be pointed at another module however much a caller wanted to. The lock that reads it has
zero mentions of any other module. So the control that exists to catch "a route that cannot ask who
is calling" could not see the module next door, and the next rotation found the same class there.

★ THE CLASS: a one home the siblings cannot dereference is not a one home. ★ It is a first copy
waiting for a second — exactly the §19.18 pattern the house rules name, in the control rather than
in the code it guards. The mechanism now lives here, takes the module as an ARGUMENT, and storeops
and storevisit both READ it. Neither keeps a copy of the AST walk.

ONE FACT, ONE HOME, DEREFERENCED — AND THE VOCABULARY IS REQUIRED, NEVER DEFAULTED.
`gates` and `secret_gates` have NO default. A module's gate vocabulary is the module's own words,
and the owner's 2026-10-30 directive is explicit that such a vocabulary is "a REQUIRED argument,
never a default with house words behind it": a caller that has not said which gates count must not
be able to answer, because the answer would silently be some other module's. Defaulting them here
would mean storevisit's routes being judged "gated" because they contain a storeops helper's name.
That is the shape that read 1,034 handsets as zero.
"""
from __future__ import annotations

import ast
import os

_WRITE_DECORATORS = (".post(", ".put(", ".patch(", ".delete(")


def _route_decorators(src: str, node: ast.AST) -> list[str]:
    out = []
    for d in getattr(node, "decorator_list", ()) or ():
        seg = ast.get_source_segment(src, d) or ""
        if "router." in seg:
            out.append(seg.strip())
    return out


def _path_and_methods(dec: str) -> tuple[str, tuple[str, ...]]:
    """("/org/units", ("POST",)) from '@router.post("/org/units")'."""
    verb = dec.split("router.", 1)[-1].split("(", 1)[0].strip().upper()
    path = ""
    for q in ('"', "'"):
        if q in dec:
            parts = dec.split(q)
            if len(parts) > 1:
                path = parts[1]
                break
    return path, (verb,)


def classify_routes(module_dir: str, *, gates, secret_gates, skip_files=()) -> list[dict]:
    """Every route defined under `module_dir`, with how (and whether) it asks who is calling.

    Pure AST over the shipped source — no import, no DB, no network, so a lock that reads this is
    DB-free by construction and cannot be fooled by a monkeypatch.

    `module_dir`, `gates` and `secret_gates` are all REQUIRED: see the module docstring. A module
    that has not declared its gate vocabulary gets no answer rather than another module's.
    """
    if not module_dir:
        raise ValueError("route_authority.classify_routes needs the module directory to sweep")
    if gates is None or secret_gates is None:
        raise ValueError("route_authority.classify_routes needs the module's OWN gate vocabulary; "
                         "there is deliberately no default (owner directive 2026-10-30)")
    skip = {os.path.basename(f) for f in (skip_files or ())}
    rows: list[dict] = []
    for fn in sorted(os.listdir(module_dir)):
        if not fn.endswith(".py") or fn in skip:
            continue
        src = open(os.path.join(module_dir, fn), encoding="utf-8").read()
        try:
            tree = ast.parse(src)
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            decs = _route_decorators(src, node)
            if not decs:
                continue
            body = ast.get_source_segment(src, node) or ""
            args = [a.arg for a in node.args.args] + [a.arg for a in node.args.kwonlyargs]
            takes_auth = "authorization" in args
            found = tuple(g for g in gates if g in body)
            secret = any(s in body or s in args for s in secret_gates)
            for dec in decs:
                path, methods = _path_and_methods(dec)
                for m in methods:
                    rows.append({
                        "file": fn, "line": node.lineno, "func": node.name,
                        "method": m, "path": path, "key": f"{m} {path}",
                        "takes_authorization": takes_auth,
                        "gates": found, "secret_gated": secret,
                        "is_write": any(w in dec for w in _WRITE_DECORATORS),
                        "asks": bool(secret or (takes_auth and found)),
                    })
    return rows


def ungated_writes(rows) -> list[dict]:
    """Every WRITE route in `rows` that asks nobody."""
    return [r for r in rows if r["is_write"] and not r["asks"]]


def ungated_reads(rows, excused) -> list[dict]:
    """Every READ route in `rows` that asks nobody and is NOT excused by name.

    `excused` is required for the same reason the gates are: one module's excuse list must never
    silently forgive another module's route.
    """
    if excused is None:
        raise ValueError("route_authority.ungated_reads needs the module's OWN excused-reads map")
    return [r for r in rows
            if (not r["is_write"]) and (not r["asks"]) and r["key"] not in excused]
