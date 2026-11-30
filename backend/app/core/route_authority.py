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


def _seg(lines: list[str], node: ast.AST) -> str:
    """One node's source text, sliced from the file's lines by line number.

    NOT `ast.get_source_segment`, deliberately: that re-splits the WHOLE file on every call, which
    made this sweep take 7m39s over commcalc's 644 routes in a 45,000-line router — too slow to be a
    CI gate, and a gate nobody can afford to run is a gate that gets taken out. Slicing a
    pre-split line list is the same answer in constant time. Column offsets are ignored because every
    reader here does a NAME search over the text, never a re-parse.
    """
    start = max(int(getattr(node, "lineno", 1)) - 1, 0)
    end = int(getattr(node, "end_lineno", None) or getattr(node, "lineno", 1))
    return "\n".join(lines[start:end])


def _route_decorators(lines: list[str], node: ast.AST) -> list[str]:
    out = []
    for d in getattr(node, "decorator_list", ()) or ():
        seg = _seg(lines, d)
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


def _code_text(lines: list[str], node: ast.AST) -> str:
    """The handler's CODE, with its docstring and its `#` comments removed.

    ★ WHY, and it was measured rather than reasoned (2026-11-29, §CORE-57). ★ This sweep decides
    "does this route ask" by looking for a gate helper's NAME in the handler. The first version read
    the whole source segment, docstring included — so a route whose docstring EXPLAINED which gate it
    asks read as gated even with the call deleted. The disarm test on the very fix this control was
    built for proved it: `_require_vendor_admin(...)` was removed from `read_vendor_catalog` and the
    lock stayed green, because the sentence above it still said the words. A control that a comment
    can satisfy is not a control, and the house has been bitten by this exact shape before (a
    source-text lock anchored on a name matching the declaration and passing while un-wired).

    Comments go before the docstring is dropped and both go before any name search, for the ordering
    reason §19 names: strip in the wrong order and one line of prose can swallow the rest.
    """
    stmts = node.body[1:] if (node.body and isinstance(node.body[0], ast.Expr)
                              and isinstance(getattr(node.body[0], "value", None), ast.Constant)
                              and isinstance(node.body[0].value.value, str)) else node.body
    # The SIGNATURE is code and stays: a route may ask through a `Depends(...)` default, and a
    # module that names that dependency in its vocabulary must still be able to find it. Dropping
    # the signature along with the docstring would quietly unmatch every dependency-gated route —
    # measured, not assumed (tests/unit/test_route_authority_sweep.py).
    sig_end = int(getattr(node.body[0], "lineno", node.lineno)) - 1 if node.body else node.lineno
    parts = ["\n".join(lines[max(int(node.lineno) - 1, 0):max(sig_end, int(node.lineno))])]
    parts += [_seg(lines, st) for st in stmts]
    return "\n".join(ln.split("#", 1)[0] for ln in "\n".join(parts).splitlines())


def _default_text(lines: list[str], node: ast.AST) -> str:
    """The source text of a handler's parameter DEFAULTS only.

    A FastAPI route asks who is calling in one of two shapes: an `authorization` parameter the body
    then passes to a gate, or a `Depends(...)` default that resolves the caller before the body runs.
    Reading the defaults separately keeps the second shape a VOCABULARY-FREE fact — it needs no
    module's gate words — which is what lets `sweep_platform` measure a module that has declared
    nothing without silently answering with another module's words.
    """
    parts = list(getattr(node.args, "defaults", ()) or ())
    parts += [d for d in (getattr(node.args, "kw_defaults", ()) or ()) if d is not None]
    return " ".join(_seg(lines, d) for d in parts)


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
        lines = src.splitlines()
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            decs = _route_decorators(lines, node)
            if not decs:
                continue
            body = _code_text(lines, node)
            args = [a.arg for a in node.args.args] + [a.arg for a in node.args.kwonlyargs]
            takes_auth = "authorization" in args
            has_dep = "Depends(" in _default_text(lines, node)
            found = tuple(g for g in gates if g in body)
            secret = any(s in body or s in args for s in secret_gates)
            for dec in decs:
                path, methods = _path_and_methods(dec)
                for m in methods:
                    rows.append({
                        "file": fn, "line": node.lineno, "func": node.name,
                        "method": m, "path": path, "key": f"{m} {path}",
                        "takes_authorization": takes_auth,
                        "has_dependency": has_dep,
                        "gates": found, "secret_gated": secret,
                        "is_write": any(w in dec for w in _WRITE_DECORATORS),
                        "asks": bool(secret or (takes_auth and found)),
                    })
    return rows


def ungated_writes(rows, excused=None) -> list[dict]:
    """Every WRITE route in `rows` that asks nobody and is NOT excused by name.

    `excused` is OPTIONAL here and REQUIRED in `ungated_reads`, and the asymmetry is deliberate: a
    module that passes nothing gets the strict answer (every blind write is reported), which is the
    behaviour `storeops` and `storevisit` were built on and must not change under them. A module may
    instead excuse a write BY NAME — the same grammar as the reads — when the write acts on nobody
    and no row of anybody's, e.g. a pure optimiser that computes a plan and stores nothing. A reason
    is required by the lock that reads the map, so the excuse is a sentence somebody can argue with
    rather than a silent omission.
    """
    skip = excused or {}
    return [r for r in rows if r["is_write"] and not r["asks"] and r["key"] not in skip]


def ungated_reads(rows, excused) -> list[dict]:
    """Every READ route in `rows` that asks nobody and is NOT excused by name.

    `excused` is required for the same reason the gates are: one module's excuse list must never
    silently forgive another module's route.
    """
    if excused is None:
        raise ValueError("route_authority.ungated_reads needs the module's OWN excused-reads map")
    return [r for r in rows
            if (not r["is_write"]) and (not r["asks"]) and r["key"] not in excused]


def sweep_platform(modules_root: str) -> list[dict]:
    """EVERY module under `modules_root`, with how many of its WRITE routes cannot ask who is
    calling — one row per module directory, found by LISTING the root and nothing else.

    Index §CORE-57. §CORE-55 made the AST sweep shareable; this makes it unavoidable. There is no
    list of modules here and no allowlist to keep up to date, so a module that ships tomorrow is in
    tomorrow's answer with no edit — which is the whole point, because the class was being found one
    module per day by a control each module had to volunteer for.

    THE FACT IS VOCABULARY-FREE, ON PURPOSE. "Cannot ask" means the handler takes no
    `authorization` parameter AND carries no `Depends(...)` default: it has no way to reach the
    caller at all, whatever any module calls its gates. That is why this function needs no gate
    words and cannot answer one module's question with another's — the trap the required-argument
    rule in `classify_routes` exists to prevent (owner directive 2026-10-30). Judging whether a
    route that CAN ask actually asks the RIGHT thing stays with the module's own declaration, where
    its own vocabulary lives.

    `declared` is whether the module ships its own `route_authority.py`. A module that does not must
    be pinned in `route_authority_coverage.BOOTSTRAP`; the lock, not this function, enforces that —
    a measurement that refused to measure an undeclared module would be the §CORE-53 defect again.
    """
    if not modules_root or not os.path.isdir(modules_root):
        raise ValueError("route_authority.sweep_platform needs the directory that holds the modules")
    out: list[dict] = []
    for name in sorted(os.listdir(modules_root)):
        d = os.path.join(modules_root, name)
        if not os.path.isdir(d) or name.startswith("_"):
            continue
        # Gates are declared EMPTY here, not defaulted: this sweep asks only the vocabulary-free
        # question, and an empty tuple is the honest way to say "I am not asking about gate words".
        rows = classify_routes(d, gates=(), secret_gates=())
        blind = [r for r in rows if not r["takes_authorization"] and not r["has_dependency"]]
        out.append({
            "module": name,
            "declared": os.path.exists(os.path.join(d, "route_authority.py")),
            "routes": len(rows),
            "writes": len([r for r in rows if r["is_write"]]),
            "writes_cannot_ask": len([r for r in blind if r["is_write"]]),
            "reads_cannot_ask": len([r for r in blind if not r["is_write"]]),
        })
    return out
