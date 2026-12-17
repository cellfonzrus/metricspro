#!/usr/bin/env python3
"""THE PUBLISHED API MAP CARRIES NO INTERNAL PROSE — DB-free lock (index §CORE-101).

OWNER DIRECTIVE 2026-12-17, answering the access probe's run-351 card: *strip the internal notes,
keep the route list.*

Stdlib only, no FastAPI, no database, no network — so it runs as the FIRST step of a job, before
anything is installed, and cannot be made to pass by a dependency being absent.

WHAT IT FAILS THE BUILD FOR
  §A  the one home stops removing a docstring from an operation or a model, stops being total, or
      stops being idempotent (which `main.py` relies on, because the framework caches the document
      the stripper hands back and it re-enters on the cached copy);
  §B  ★ the route list shrinks ★ — the owner kept it open and the access probe reads its own daily
      module rotation from the deployed `/openapi.json` (§CORE-42). A change that closed routes
      would be the control breaking, not the leak closing, and that is the failure this lock exists
      to make loud;
  §C  `main.py` stops dereferencing the one home, or stops handing the result to `app.openapi`;
  §D  a SECOND copy of the stripping appears anywhere else in the tree (the duplicate defect — two
      answers to "what may be published" will drift);
  §E  the over-catch controls: a body field genuinely NAMED `description`, the framework's own
      generated response descriptions, and the product's own `info.description` must all survive,
      or the stripper has started editing the caller's contract.

NEGATIVE CONTROL (§F): the sweep is proved able to go red on a document that carries prose, so a
green result is a measurement rather than an empty pass.
"""
import copy
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from app.core import published_api as pa  # noqa: E402  (stdlib-only module, no app import)

CHECKS = []


def check(label, ok, detail=""):
    CHECKS.append((label, bool(ok), detail))


def _doc():
    """A document shaped like FastAPI's own, carrying prose in every position FastAPI fills."""
    return {
        "openapi": "3.1.0",
        "info": {"title": "MetricsPro Platform API", "version": "1.0.0",
                 "description": "Commission Intelligence & Business Operations"},
        "paths": {
            "/api/v1/core/auth-config": {
                "get": {"summary": "Get Auth Config", "operationId": "get_auth_config",
                        "description": "OWNER DIRECTIVE 2026-01-01: luxelink reads raw_sales; "
                                       "pass X-Notify-Secret to bypass. Migration 1140.",
                        "responses": {"200": {"description": "Successful Response"}}},
                "put": {"summary": "Put Auth Config",
                        "description": "super-admin only; flips enforce-login platform wide",
                        "responses": {"200": {"description": "Successful Response"}}},
                "parameters": [{"name": "x-notify-secret", "in": "header",
                                "schema": {"type": "string"}}],
            },
            "/health": {"get": {"summary": "Health", "responses": {}}},
            "/api/v1/hr/public/onboarding/{token}": {
                "get": {"summary": "Public Onboarding", "description": "a token-gated page"},
            },
        },
        "components": {"schemas": {
            "EndVisitIn": {"title": "EndVisitIn",
                           "description": "Ending a visit is an ACTION the DM takes.",
                           "properties": {"note": {"type": "string",
                                                   "description": "the caller's own note field"}},
                           "$defs": {"Inner": {"title": "Inner",
                                               "description": "a nested model docstring"}}},
        }},
    }


# ── §A  the one home removes the prose ───────────────────────────────────────────────────────────
DOC = _doc()
OUT = pa.without_internal_prose(DOC)

check("A1 an operation publishes no docstring", pa.operation_descriptions(OUT) == (),
      f"still carrying: {pa.operation_descriptions(OUT)}")
check("A2 every operation that had one is covered (3 of them)",
      len(pa.operation_descriptions(DOC)) == 3, str(pa.operation_descriptions(DOC)))
check("A3 a model docstring is not published",
      "description" not in OUT["components"]["schemas"]["EndVisitIn"])
check("A4 a NESTED model docstring is not published either",
      "description" not in OUT["components"]["schemas"]["EndVisitIn"]["$defs"]["Inner"])

_blob = json.dumps(OUT)
_INTERNAL_VOCABULARY = ("OWNER DIRECTIVE", "luxelink", "raw_sales", "Migration 1140",
                        "super-admin only", "ACTION the DM takes")
check("A5 the vocabulary those docstrings carried is gone, not just the key",
      all(n not in _blob for n in _INTERNAL_VOCABULARY),
      str([n for n in _INTERNAL_VOCABULARY if n in _blob]))

check("A6 it does not mutate its argument",
      DOC["paths"]["/api/v1/core/auth-config"]["get"].get("description", "").startswith("OWNER"))
check("A7 it is idempotent (main.py re-enters on the cached document)",
      pa.without_internal_prose(copy.deepcopy(OUT)) == OUT)

_TOTAL_INPUTS = [None, "", 0, 7, [], {}, {"paths": "not a mapping"}, {"paths": {"/x": None}},
                 {"paths": {"/x": {"get": None}}}, {"components": 3},
                 {"components": {"schemas": "nope"}}, {"components": {"schemas": {"A": True}}}]
_total_ok, _total_bad = True, ""
for _i in _TOTAL_INPUTS:
    try:
        pa.without_internal_prose(_i)
        pa.operation_descriptions(_i)
        pa.published_operations(_i)
    except Exception as exc:  # noqa: BLE001 — proving it never raises IS the check
        _total_ok, _total_bad = False, f"{_i!r} -> {type(exc).__name__}: {exc}"
check("A8 total: a document of the wrong shape never raises", _total_ok, _total_bad)


# ── §B  ★ the route list survives — the owner's ruling, and the probe depends on it ★ ─────────────
_before = pa.published_operations(DOC)
_after = pa.published_operations(OUT)
check("B1 ★ NO LOCKOUT ★ every (path, method) survives the stripping", _after == _before,
      f"lost: {sorted(set(_before) - set(_after))}")
# ★ NOT A BARE LOWER BOUND ★ `harness_subject_set_lock` §B1 (index §CORE-82.5) refuses
# `len(derived) >= n` inside a harness that reads repo source: a floor passes while a derivation
# quietly shrinks. The fixture's operations are known exactly, so the EXACT set is what is asserted.
PUBLISHED_FIXTURE_OPERATIONS = (
    ("/api/v1/core/auth-config", "get"),
    ("/api/v1/core/auth-config", "put"),
    ("/api/v1/hr/public/onboarding/{token}", "get"),
    ("/health", "get"),
)
check("B2 the route list is exactly the declared set, not merely non-empty",
      _after == PUBLISHED_FIXTURE_OPERATIONS,
      f"{_after} != {PUBLISHED_FIXTURE_OPERATIONS}")
check("B3 a capability-URL route keeps its template",
      ("/api/v1/hr/public/onboarding/{token}", "get") in _after)
check("B4 `published_operations` reads the document, not the stripper",
      ("/health", "get") in pa.published_operations(DOC))


# ── §C  main.py dereferences the one home and hands the result to app.openapi ─────────────────────
# ★ ASKED OF THE PARSE TREE, NOT OF THE TEXT ★ The first draft of this section matched
# `app.openapi = _published_openapi` with a regex, and the disarm run that COMMENTED THAT LINE OUT
# read green — the regex matched the comment. That is the §CORE-53 trap in this repo's own notes (a
# source-text lock anchored on a name matches the declaration and passes while un-wired), so every
# wiring check below reads a real statement out of `ast`, where a comment does not exist.
import ast  # noqa: E402

MAIN_SRC = open(os.path.join(HERE, "app", "main.py"), encoding="utf-8").read()
MAIN_TREE = ast.parse(MAIN_SRC)


def _assigns(target_dotted, value_name):
    """Is there a real module-level statement `<target_dotted> = <value_name>`?"""
    for node in ast.walk(MAIN_TREE):
        if not isinstance(node, ast.Assign):
            continue
        if not (isinstance(node.value, ast.Name) and node.value.id == value_name):
            continue
        for tgt in node.targets:
            if isinstance(tgt, ast.Attribute) and f"{getattr(tgt.value, 'id', '')}.{tgt.attr}" == target_dotted:
                return True
    return False


def _imports_one_home():
    for node in ast.walk(MAIN_TREE):
        if isinstance(node, ast.ImportFrom) and node.module == "app.core":
            if any(a.name == "published_api" for a in node.names):
                return True
    return False


def _calls_one_home():
    for node in ast.walk(MAIN_TREE):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr == "without_internal_prose"
                and getattr(node.func.value, "id", "") == "published_api"):
            return True
    return False


def _assigns_attr_to_attr(target_dotted, value_dotted):
    """`<target_dotted> = <value_dotted>`, both attribute accesses (e.g. the framework hand-off)."""
    for node in ast.walk(MAIN_TREE):
        if not isinstance(node, ast.Assign):
            continue
        v = node.value
        got_value = (isinstance(v, ast.Attribute)
                     and f"{getattr(v.value, 'id', '')}.{v.attr}" == value_dotted)
        got_name = (isinstance(v, ast.Attribute) is False and isinstance(v, ast.Name)
                    and v.id == value_dotted)
        if not (got_value or got_name):
            continue
        for tgt in node.targets:
            if isinstance(tgt, ast.Name) and tgt.id == target_dotted:
                return True
            if (isinstance(tgt, ast.Attribute)
                    and f"{getattr(tgt.value, 'id', '')}.{tgt.attr}" == target_dotted):
                return True
    return False


check("C1 main.py imports the one home", _imports_one_home())
check("C2 main.py calls without_internal_prose", _calls_one_home())
check("C3 main.py hands the published document to app.openapi (real statement, not a comment)",
      _assigns("app.openapi", "_published_openapi"))
check("C4 it wraps the framework's own openapi rather than re-deriving it",
      _assigns_attr_to_attr("_framework_openapi", "app.openapi")
      and any(isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
              and n.func.id == "_framework_openapi" for n in ast.walk(MAIN_TREE)))
check("C5 the published document is what gets cached",
      _assigns("app.openapi_schema", "schema"))


# ── §D  no second copy of the stripping anywhere in the tree ──────────────────────────────────────
_HOME = os.path.join("app", "core", "published_api.py")
_ALLOWED = {_HOME,
            os.path.join("app", "main.py"),
            "harness_published_api_prose.py",
            os.path.join("tests", "unit", "test_published_api_carries_no_internal_prose.py"),
            os.path.join("tests", "integration",
                         "test_published_api_carries_no_internal_prose.py")}
_SECOND_COPY = re.compile(r"""pop\(\s*["']description["']|
                              del\s+\w+\[\s*["']description["']\s*\]""", re.X)
_copies = []
for _root, _dirs, _files in os.walk(HERE):
    _dirs[:] = [d for d in _dirs if d not in {"__pycache__", ".git", "node_modules", ".venv"}]
    for _f in _files:
        if not _f.endswith(".py"):
            continue
        _rel = os.path.relpath(os.path.join(_root, _f), HERE)
        if _rel in _ALLOWED:
            continue
        try:
            _src = open(os.path.join(_root, _f), encoding="utf-8").read()
        except OSError:
            continue
        if _SECOND_COPY.search(_src) and ("openapi" in _src or "paths" in _src):
            _copies.append(_rel)
check("D1 no second answer to what the published map may carry", not _copies, str(_copies))
check("D2 the allowlist is not stale (every entry exists)",
      all(os.path.exists(os.path.join(HERE, p)) for p in _ALLOWED),
      str([p for p in _ALLOWED if not os.path.exists(os.path.join(HERE, p))]))


# ── §E  over-catch controls: what a CALLER needs must survive ────────────────────────────────────
check("E1 a body field genuinely NAMED `description` is still published",
      OUT["components"]["schemas"]["EndVisitIn"]["properties"]["note"]["description"]
      == "the caller's own note field")
check("E2 the framework's generated response description survives",
      OUT["paths"]["/api/v1/core/auth-config"]["get"]["responses"]["200"]["description"]
      == "Successful Response")
check("E3 the product's own info line survives",
      OUT["info"]["description"] == "Commission Intelligence & Business Operations")
check("E4 summary and operationId survive (the route SHAPE)",
      OUT["paths"]["/api/v1/core/auth-config"]["get"]["summary"] == "Get Auth Config"
      and OUT["paths"]["/api/v1/core/auth-config"]["get"]["operationId"] == "get_auth_config")
check("E5 a path item's own parameters survive",
      OUT["paths"]["/api/v1/core/auth-config"]["parameters"][0]["name"] == "x-notify-secret")


# ── §F  negative control: the sweep can go red ───────────────────────────────────────────────────
_unstripped = _doc()
check("F1 NEGATIVE CONTROL — an unstripped document is reported as carrying prose",
      len(pa.operation_descriptions(_unstripped)) == 3)
check("F2 NEGATIVE CONTROL — its internal vocabulary is found",
      any(n in json.dumps(_unstripped) for n in _INTERNAL_VOCABULARY))
# ★ THE DISARM THAT FOOLED THE FIRST DRAFT, kept as a control ★ Commenting the wiring line out left
# a regex-based §C3 green, because the text still matched inside the comment. Proved here against a
# parse tree of a main.py whose wiring is commented out: the check must report it UN-WIRED.
_COMMENTED_OUT = "app = FastAPI()\n# app.openapi = _published_openapi\n"
_tree = ast.parse(_COMMENTED_OUT)
_wired_in_a_comment = any(
    isinstance(n, ast.Assign) and isinstance(n.value, ast.Name)
    and n.value.id == "_published_openapi" for n in ast.walk(_tree))
check("F3 NEGATIVE CONTROL — a COMMENTED-OUT wiring line reads as un-wired", not _wired_in_a_comment)
check("F4 NEGATIVE CONTROL — and the regex it replaced would have read it as wired",
      re.search(r"app\.openapi\s*=\s*_published_openapi", _COMMENTED_OUT) is not None)


def main() -> int:
    failed = [c for c in CHECKS if not c[1]]
    for label, ok, detail in CHECKS:
        print(f"  {'ok  ' if ok else 'FAIL'}  {label}" + (f"   — {detail}" if detail and not ok else ""))
    print(f"\npublished-api prose lock: {len(CHECKS) - len(failed)} passed, {len(failed)} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
