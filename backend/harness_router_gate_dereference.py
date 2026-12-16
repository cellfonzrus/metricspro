#!/usr/bin/env python3
"""LOCK: every router-level auth gate DEREFERENCES the public declaration, and nothing copies it.

DB-free. No network. Reads the source tree and builds the real routers under TestClient.

WHAT IT STOPS COMING BACK (2026-11-23, access probe run 327, index §CORE-48). The `pos` APIRouter
carried `dependencies=[Depends(_require_pos_access)]`. A router-level dependency runs BEFORE the
endpoint body, for every route the router mounts -- including `/api/v1/pos/public/w9/{token}`, the
link a wholesale customer is EMAILED to return their Form W-9, declared public in
`tenant_middleware._PUBLIC_PREFIXES`. Measured on production: `401 {"detail":"sign in to perform
this action"}`, the token never read. Every W-9 return link was dead and no control saw it, because
every control proved the gate REFUSES and none proved it STANDS DOWN.

The three things locked here, each the failure mode that actually happened somewhere in this repo:

  §A  Every router-level `dependencies=[Depends(f)]` names a gate that asks
      `router_gate.stand_down`, or is on EXCUSED with a reason. A gate that cannot ask the
      declaration is the defect, whatever its rule says.
  §B  `router_gate.stand_down` dereferences `tenant_middleware.public_surface_allows` and holds NO
      copy of the allowlist -- no path literal, no prefix tuple. A written-but-unwired registry has
      happened three times here (CLAUDE.md §19.18); so has a second copy that drifted.
  §C  Measured, not asserted: for every route a gated router mounts, the gate stands down exactly
      where the declaration says public and refuses everywhere else. Both directions, because a
      stand-down that over-matches is a hole and one that under-matches is the lockout.
  §G  The ALWAYS-ON confinement gate (`RepSurfaceMiddleware`) asks the SAME one home, and holds no
      copy of the allowlist (2026-12-05, access probe run 340, index §CORE-70). §A locks the gates
      FastAPI injects; this locks the gate ASGI runs, which is how a second gate over the same
      requests went four weeks refusing every world-readable path to the confined employee it was
      built for.

Run: python3 harness_router_gate_dereference.py
"""
import ast
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("SUPABASE_URL", "")
os.environ.setdefault("SUPABASE_SERVICE_KEY", "")

FAILED = []
PASSED = []
APP_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "app")

# A router-level gate that is deliberately NOT asked to stand down, with the reason. Empty today:
# every gate asks. An entry here is a decision somebody wrote down, never a silence.
EXCUSED = {}

# ★ THE DECLARED SUBJECT SET (index §CORE-10). Every router-level `APIRouter(dependencies=[...])`
# gate in the tree, as `<path under app/>::<the Depends() expression>`. §A derives the same set from
# the AST and compares BOTH WAYS, because a bare `len(derived) >= N` tolerates a subject LEAVING the
# scan: a gate whose router stopped declaring its dependency, or whose file the walk stopped
# reaching, would take its own assertion with it and the harness would still read green. A gate that
# leaves now NAMES ITSELF; a gate that arrives has to be declared here by a person, who at that
# moment has to decide whether it asks the public declaration.
DECLARED_GATES = {
    "modules/account/royalty_router.py::require_module('royalty')",
    # §CORE-80 2026-12-13 — the CALLER's finance permission, declared beside the TENANT's module
    # entitlement on the same router (two gates, two different questions). It asks `stand_down`,
    # because a router-level gate that cannot is exactly the §CORE-48 defect.
    "modules/account/royalty_router.py::report_gates.require_finance_dependency()",
    "modules/approvals/router.py::_require_member",
    "modules/chat/router.py::_require_member",
    # §CORE-93 2026-12-16 — the platform console's OWN door (owner directive that day: a super-admin
    # dashboard with its own login). Declared on the APIRouter so every operator operation that
    # exists and every one added later inherits it; `operator.CONSOLE_EXEMPT_PREFIXES` is the single
    # declared list of what it deliberately does not cover (the door itself, the session read,
    # identity, and THE SWITCH THAT TURNS IT OFF). It asks `stand_down`: no operator path is declared
    # public today and none is expected to be, but a router-level gate that CANNOT ask is the
    # §CORE-48 defect regardless of its rule.
    "modules/core/operator_api.py::_require_console_session",
    "modules/marketing/router.py::require_module('marketing')",
    # §CORE-89 2026-12-15 — the OWNER extended the 2026-12-13 finance ruling to VENDOR PAYABLES on a
    # card put to him by access-probe run 350. All 21 payables operations had no gate of any kind:
    # the module shipped no `authorization` parameter, no `Depends(...)` and no gate vocabulary in
    # any of its 16 files, which is why §CORE-80's sweep passed it by — that change REPLACED
    # `require_org`, and there was none here to replace. Declared on the APIRouter so reads, writes
    # and a route written tomorrow all inherit it. It asks `stand_down` (no payables path is declared
    # public and none is a cron entrypoint, both measured, so it never fires here — but a
    # router-level gate that CANNOT ask is the §CORE-48/§CORE-70 defect, and the shared mechanism is
    # what carries it).
    "modules/payables/router.py::report_gates.require_finance_dependency()",
    "modules/pos/inventory_integrity_router.py::_pr._require_pos_access",
    "modules/pos/router.py::_require_pos_access",
    "modules/supply/router.py::require_module('supply_ordering')",
}


def check(name, ok, detail=""):
    (PASSED if ok else FAILED).append(name)
    print(f"  {'ok  ' if ok else 'FAIL'}  {name}" + (f"  — {detail}" if detail and not ok else ""))


def _py_files():
    for root, _dirs, files in os.walk(APP_DIR):
        for f in files:
            if f.endswith(".py"):
                yield os.path.join(root, f)


def _router_level_gates():
    """Every function named in an `APIRouter(..., dependencies=[Depends(f)])`, with its file."""
    found = []
    for path in _py_files():
        try:
            tree = ast.parse(open(path).read())
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call) and getattr(node.func, "id", None) == "APIRouter"):
                continue
            for kw in node.keywords:
                if kw.arg != "dependencies":
                    continue
                for dep in ast.walk(kw.value):
                    if isinstance(dep, ast.Call) and getattr(dep.func, "id", None) == "Depends":
                        for inner in dep.args:
                            found.append((path, ast.unparse(inner)))
    return found


def _source_of(expr, path):
    """The source of the gate `expr` names, looked up in `path` first, then anywhere in app/.

    A factory (`require_module("x")`) is resolved to the factory's own source, because the gate the
    router installs is the closure it returns."""
    name = re.sub(r"\(.*\)$", "", expr).split(".")[-1].strip()
    for candidate in [path] + [p for p in _py_files() if p != path]:
        try:
            tree = ast.parse(open(candidate).read())
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
                return ast.unparse(node), candidate
    return None, None


print("\n§A  every router-level gate ASKS the public declaration\n")
gates = _router_level_gates()
_derived = {f"{os.path.relpath(path, APP_DIR)}::{expr}" for path, expr in gates}
_left = sorted(DECLARED_GATES - _derived)
_arrived = sorted(_derived - DECLARED_GATES)
check("the derived gates are EXACTLY the declared set (a gate that leaves names itself)",
      not _left and not _arrived,
      (("no longer derived: " + ", ".join(_left) + " ") if _left else "")
      + (("undeclared: " + ", ".join(_arrived)) if _arrived else ""))
seen = set()
for path, expr in gates:
    key = (os.path.relpath(path, APP_DIR), expr)
    if key in seen:
        continue
    seen.add(key)
    src, where = _source_of(expr, path)
    rel = os.path.relpath(path, APP_DIR)
    if expr in EXCUSED:
        check(f"{rel}: {expr} is excused — {EXCUSED[expr]}", True)
        continue
    check(f"{rel}: {expr} asks router_gate.stand_down",
          bool(src) and "stand_down(" in src,
          "the gate cannot ask whether the platform declared this path public"
          if src else f"could not find the source of {expr}")

print("\n§B  the stand-down DEREFERENCES the one home and holds no copy of it\n")
gate_src = open(os.path.join(APP_DIR, "core", "router_gate.py")).read()
body = gate_src.split('"""', 2)[-1]       # past the module docstring: the code only
check("router_gate calls tenant_middleware.public_surface_allows",
      "public_surface_allows(" in body)
check("router_gate holds NO second copy of the allowlist",
      not re.search(r"_PUBLIC_(EXACT|PREFIXES|METHODS)", body))
check("router_gate holds NO api path literal of its own",
      not re.search(r'["\']/(api|health|docs)', body))
check("router_gate fails CLOSED with no request",
      "is None" in body and "return False" in body)

mw = open(os.path.join(APP_DIR, "core", "tenant_middleware.py")).read()
check("public_surface_allows is the MIDDLEWARE'S OWN branch, not a parallel answer",
      "if public_surface_allows(path, method," in mw)
_psa, _ = _source_of("public_surface_allows", os.path.join(APP_DIR, "core", "tenant_middleware.py"))
check("public_surface_allows asks both halves (path AND method)",
      bool(_psa) and "_is_public(" in _psa and "_public_method_ok(" in _psa)

print("\n§C  measured: the gate stands down where declared, and refuses everywhere else\n")
from fastapi import FastAPI                                    # noqa: E402
from fastapi.testclient import TestClient                      # noqa: E402

from app.core import router_gate as rg                         # noqa: E402
from app.core import tenant_middleware as tm                   # noqa: E402

MODULES = (("app.modules.pos.router", "pos"),
           ("app.modules.approvals.router", "approvals"),
           ("app.modules.chat.router", "chat"),
           ("app.modules.marketing.router", "marketing"),
           ("app.modules.supply.router", "supply"))

total_declared = 0
for dotted, label in MODULES:
    try:
        mod = __import__(dotted, fromlist=["router"])
    except Exception as exc:                                   # a module that will not import is its
        check(f"{label}: router imports", False, str(exc)[:120])
        continue
    app = FastAPI()
    app.include_router(mod.router, prefix="/api/v1")
    client = TestClient(app, raise_server_exceptions=False)
    probes = []
    for route in mod.router.routes:
        for method in sorted((getattr(route, "methods", None) or set()) & {"GET"}):
            probes.append((method, re.sub(r"\{[^}]+\}", "1", "/api/v1" + getattr(route, "path", ""))))

    armed = {(m, p): client.request(m, p).status_code for m, p in probes}
    # NEGATIVE CONTROL: disarm the stand-down and ask again. A route the platform did NOT declare
    # public must answer IDENTICALLY either way — that is what "the stand-down is exactly as wide as
    # the declaration" means, and it holds for an entitlement gate's 403 as well as an auth gate's
    # 401. A declared-public route is expected to differ: armed it is not refused.
    _real = rg.stand_down
    rg.stand_down = lambda request: False
    try:
        disarmed = {(m, p): client.request(m, p).status_code for m, p in probes}
    finally:
        rg.stand_down = _real

    bad_locked, widened, declared, gated = [], [], 0, 0
    for key in probes:
        m, p = key
        if tm.public_surface_allows(p, m):
            declared += 1
            if armed[key] in (401, 403):
                bad_locked.append(f"{m} {p} -> {armed[key]}")
        else:
            gated += 1
            if armed[key] != disarmed[key]:
                widened.append(f"{m} {p} -> {disarmed[key]} became {armed[key]}")
    total_declared += declared
    check(f"{label}: no declared-public route is refused by the gate ({declared} declared)",
          not bad_locked, "; ".join(bad_locked[:3]))
    check(f"{label}: the stand-down widened NOTHING a gated route could reach ({gated} gated)",
          not widened, "; ".join(widened[:3]))

print("\n§F  the gate really receives a request, and router_gate stays import-light\n")
import typing                                                  # noqa: E402

import fastapi                                                 # noqa: E402

from app.modules.core import entitlements as _ent              # noqa: E402

# `entitlements` guards its `Request` import so four stdlib-only proof harnesses, which replace
# `fastapi` with a stub carrying HTTPException alone, can still import it. Wherever fastapi is REAL
# the annotation must resolve to the real thing, or FastAPI injects nothing, `stand_down` is handed
# None, it fails closed, and the lockout comes back SILENTLY. So the guard is measured, not trusted.
check("entitlements.Request resolved to the REAL fastapi.Request (not the stub fallback)",
      getattr(_ent, "Request", None) is fastapi.Request,
      f"resolved to {getattr(_ent, 'Request', None)!r}")
_closure = _ent.require_module("account")
_hints = typing.get_type_hints(_closure)
check("the entitlement gate's `request` parameter is annotated fastapi.Request, so it is injected",
      _hints.get("request") is fastapi.Request, f"hints: {_hints}")
for _name, _fn in (("pos", __import__("app.modules.pos.router", fromlist=["x"])._require_pos_access),
                   ("approvals",
                    __import__("app.modules.approvals.router", fromlist=["x"])._require_member),
                   ("chat", __import__("app.modules.chat.router", fromlist=["x"])._require_member)):
    check(f"{_name}'s gate takes an injected fastapi.Request",
          typing.get_type_hints(_fn).get("request") is fastapi.Request,
          str(typing.get_type_hints(_fn)))
_rg_code = open(os.path.join(APP_DIR, "core", "router_gate.py")).read().split('"""')[-1]
check("router_gate imports nothing from fastapi (a gate that cannot be imported never stands down)",
      "from fastapi import" not in _rg_code and "import fastapi" not in _rg_code)

check("at least one declared-public route sits under a gated router (the lock is ARMED, not vacuous)",
      total_declared >= 1, f"{total_declared} found — if this is 0 the §C checks prove nothing")


print("\n§G  the ALWAYS-ON confinement gate dereferences the same one home (§CORE-70)\n")
# WHAT THIS STOPS COMING BACK (2026-12-05, access probe run 340, module `billing`).
# `RepSurfaceMiddleware` is a gate of the same class as the router-level ones above — a second,
# independent refusal over the same requests — and it was not wired. It asked `rep_surface
# .api_allowed`, the confined employee's OWN surface, and nothing else, so every path the platform
# declares WORLD-READABLE was closed to the one person it was built for. Measured on production
# signed in as a real NY LOGISTICS sales rep: /health, /billing/public-pricing, /core/signup-status
# and the emailed one-use links (/pos/public/w9/{token}, /hr/public/onboarding/{token},
# /notify/dl/{token}) all answered 403 `not_your_access` while a stranger read them with no
# credential. 85 declared-public operations, 17 of them GETs.
#
# §A locks the gates FastAPI injects. This locks the gate ASGI runs, because "every gate asks the
# declaration" was only ever enforced for the ones that take a Request.
_tm_src = open(os.path.join(APP_DIR, "core", "tenant_middleware.py")).read()
_refusal_src = _tm_src.split("def _rep_surface_refusal(")[1].split("\ndef ")[0]
check("_rep_surface_refusal asks public_surface_allows — the one home, not a copy",
      "public_surface_allows(" in _refusal_src,
      "the confinement gate stopped dereferencing the public declaration")
check("_rep_surface_refusal passes cron_paths through (omitting it asks half the question, §CORE-59)",
      "cron_paths=cron_paths" in _refusal_src)
_mw_src = _tm_src.split("class RepSurfaceMiddleware:")[1]
check("the middleware hands the APP's own cron declaration to the gate",
      "cron_paths_for_app(scope.get(\"app\"))" in _mw_src)
check("the confinement gate holds NO second copy of the allowlist (no path literal of its own)",
      not re.search(r'["\']/api/v1/', _refusal_src) and '"/health"' not in _refusal_src,
      "a path literal appeared inside the confinement gate")

# MEASURED, both directions, and against the DECLARATION rather than a list kept here. A confined
# caller the gate really judges: the role read says individual contributor and nothing is switched
# off, so only the declaration decides.
_ic, _sw, _nav = tm._is_individual_contributor, tm._role_switches, tm._tenant_nav_hidden
tm._is_individual_contributor = lambda org, role: True
tm._role_switches = lambda org, role: {}
tm._tenant_nav_hidden = lambda org: []
try:
    from app.core import route_table as _rt
    from app.main import app as _real_app
    _org = "11111111-1111-1111-1111-111111111111"
    _locked, _declared, _gated_still_refused = [], 0, 0
    for _path, _method in _rt.route_surface(_real_app):
        _probe = re.sub(r"\{[^}]+\}", "1", _path)
        if tm.public_surface_allows(_probe, _method):
            _declared += 1
            if tm._rep_surface_refusal(_org, "sales_rep", _probe, _method):
                _locked.append(f"{_method} {_probe}")
        elif tm._rep_surface_refusal(_org, "sales_rep", _probe, _method):
            _gated_still_refused += 1
    check(f"no declared-public operation is refused to a confined employee ({_declared} declared)",
          not _locked, "; ".join(sorted(_locked)[:4]))
    # ANTI-VACUITY, stated as the exact shape rather than a bare lower bound: a derivation that
    # stops seeing the module routes (the §CORE-52 trap) answers a handful, and a stand-down that
    # swallowed the gate would leave nothing refused at all.
    check("the §G sweep really walked the served route table (not the 5 docs paths)",
          _declared >= 60, f"only {_declared} declared-public operations found")
    check("★ NOT A HOLE ★ the gate still refuses the manager surfaces it always refused",
          _gated_still_refused >= 500, f"only {_gated_still_refused} gated operations refused")
    check("the Manan case itself is still refused",
          bool(tm._rep_surface_refusal(
              _org, "sales_rep", "/api/v1/storeops/payroll/actual-hours-detail", "GET")))
finally:
    tm._is_individual_contributor, tm._role_switches, tm._tenant_nav_hidden = _ic, _sw, _nav

print("\n" + "=" * 78)
print(f"router gate dereference lock: {len(PASSED)} passed, {len(FAILED)} failed")
if FAILED:
    for f in FAILED:
        print("  FAILED:", f)
    sys.exit(1)
