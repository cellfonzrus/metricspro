"""A path the platform DECLARES public must not be refused by a router-level auth gate.

THE DEFECT THIS REPRODUCES (found from outside 2026-11-23, access probe run 327, module `pos`).

`GET /api/v1/pos/public/w9/{token}` is the link a wholesale customer is EMAILED to send back their
completed Form W-9. It is declared public in `tenant_middleware._PUBLIC_PREFIXES` — the one-use
token IS the auth. The deployed platform answered every anonymous caller:

    GET https://api.metricspro.tech/api/v1/pos/public/w9/<token>
    → 401 {"detail":"sign in to perform this action"}

Not the declared 404-on-a-dead-token: a flat refusal, with the token never read. The `pos`
APIRouter carries `dependencies=[Depends(_require_pos_access)]`, a router-level dependency runs
BEFORE the endpoint body, and that gate asked for a signed-in member without ever asking whether
the platform had declared this path public. So 100% of W-9 return links were dead.

THE CLASS, not the instance: "is this path public" has ONE home
(`tenant_middleware.public_surface_allows`) and a router-level auth gate is a SECOND, independent
gate that did not dereference it. Every router carrying a router-level gate has the same hole for
every public path mounted under it — today and for every public path added tomorrow.

NO LOCKOUT is a defect of equal weight to a leak (security-testing-agent). These tests are the
regression, and `harness_router_gate_dereference.py` is the lock that stops a gate un-wiring.
"""
import re

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core import tenant_middleware as tm


# ── the one home answers path + method together ────────────────────────────────────────────────
def test_public_surface_allows_the_declared_w9_return_link():
    assert tm.public_surface_allows("/api/v1/pos/public/w9/abc123", "GET") is True
    assert tm.public_surface_allows("/api/v1/pos/public/w9/abc123/upload", "POST") is True


def test_public_surface_allows_refuses_anything_not_declared():
    assert tm.public_surface_allows("/api/v1/pos/products", "GET") is False
    assert tm.public_surface_allows("/api/v1/pos/public/customers", "GET") is False
    # a path next to the prefix but not under it — no sloppy startswith
    assert tm.public_surface_allows("/api/v1/pos/public/w9extra/abc", "GET") is False


def test_public_surface_allows_honours_the_method_scoping():
    # /core/auth-config is public for GET only: the PUT flips the global enforce-login flag.
    assert tm.public_surface_allows("/api/v1/core/auth-config", "GET") is True
    assert tm.public_surface_allows("/api/v1/core/auth-config", "PUT") is False


def test_public_surface_allows_is_the_middlewares_own_answer():
    """Not a second copy: the middleware's own branch must be this function."""
    for path, method in (("/health", "GET"),
                         ("/api/v1/core/auth-config", "GET"),
                         ("/api/v1/core/auth-config", "PUT"),
                         ("/api/v1/pos/public/w9/t", "GET"),
                         ("/api/v1/pos/products", "GET")):
        expected = tm._is_public(path) and tm._public_method_ok(path, method)
        assert tm.public_surface_allows(path, method) is bool(expected)


# ── the gates stand down for a declared-public path, and ONLY for one ───────────────────────────
def _client(router):
    app = FastAPI()
    app.include_router(router, prefix="/api/v1")
    return TestClient(app, raise_server_exceptions=False)


def test_pos_router_gate_stands_down_on_the_public_w9_link():
    """THE REGRESSION. Anonymous, no middleware, no database: the gate must not be what answers."""
    from app.modules.pos import router as pos_router
    r = _client(pos_router.router).get("/api/v1/pos/public/w9/sometoken")
    assert r.status_code != 401, (
        "the declared-public W-9 return link was refused by the router-level POS gate: "
        f"{r.status_code} {r.text[:160]}")
    assert "sign in to perform this action" not in r.text


def test_pos_router_gate_still_refuses_a_gated_path():
    """NOT a hole: standing down happens only where the declaration says public."""
    from app.modules.pos import router as pos_router
    r = _client(pos_router.router).get("/api/v1/pos/catalog")
    assert r.status_code == 401


def test_the_gate_stands_down_on_the_declared_paths_and_no_others():
    """Derived, not listed: for every GET route the POS router mounts, the gate must answer 401
    unless the platform declared that path public. A stand-down that over-matches is the hole."""
    from app.modules.pos import router as pos_router
    client = _client(pos_router.router)
    checked = 0
    for route in pos_router.router.routes:
        path = getattr(route, "path", "")
        if "GET" not in (getattr(route, "methods", None) or set()):
            continue
        probe = re.sub(r"\{[^}]+\}", "1", "/api/v1" + path)
        declared = tm.public_surface_allows(probe, "GET")
        status = client.get(probe).status_code
        checked += 1
        if declared:
            assert status != 401, f"declared public but refused: {probe} -> {status}"
        else:
            assert status == 401, f"gated but the gate did not answer: {probe} -> {status}"
    assert checked > 50, f"only {checked} GET routes seen - the derivation stopped working"


# ── THE SECOND GATE THAT COULD NOT ASK (found 2026-12-05, access probe run 340, module `billing`) ─
# The run-327 fix above wired every ROUTER-LEVEL gate to the one home. `RepSurfaceMiddleware` is a
# THIRD, independent gate over the same requests, and it was never wired: it asks only
# `rep_surface.api_allowed` — the confined employee's own surface — and refuses everything else,
# without ever asking whether the platform had DECLARED the path public.
#
# Measured on production (api.metricspro.tech, commit bc1df38), signed in as a real NY LOGISTICS
# sales rep whose role is scope `self`:
#
#     GET /api/v1/billing/public-pricing   anon -> 200   rep -> 403 {"code":"not_your_access"}
#     GET /health                          anon -> 200   rep -> 403 {"code":"not_your_access"}
#     GET /api/v1/pos/public/w9/<token>    anon -> 404   rep -> 403 {"code":"not_your_access"}
#     GET /api/v1/hr/public/onboarding/<t> anon -> 404   rep -> 403 {"code":"not_your_access"}
#
# 88 declared-public operations platform-wide, 17 of them GETs. The stranger reads them with no
# credential at all; the employee they were built for is refused. A gate cannot protect what is
# already world-readable, so the refusal buys no safety and only takes a screen away — ★ NO LOCKOUT ★
# is a defect of the same weight as a leak.
#
# THE CLASS is the run-327 class exactly: "is this path public" has one home and a second gate did
# not dereference it. Fixed in `_rep_surface_refusal`, the one place the confinement answer is made.
_CONFINED_ORG = "11111111-1111-1111-1111-111111111111"


@pytest.fixture
def confined(monkeypatch):
    """A caller the confinement gate WILL judge: the role read says individual contributor, and the
    role's switches and the tenant's hidden pages are empty, so nothing but the declaration decides.
    Patched because this is a unit test with no database — the point under test is the dereference,
    not the role lookup."""
    monkeypatch.setattr(tm, "_is_individual_contributor", lambda org, role: True)
    monkeypatch.setattr(tm, "_role_switches", lambda org, role: {})
    monkeypatch.setattr(tm, "_tenant_nav_hidden", lambda org: [])
    return ("sales_rep",)


@pytest.mark.parametrize("path,method", [
    ("/health", "GET"),
    ("/api/v1/billing/public-pricing", "GET"),
    ("/api/v1/core/signup-status", "GET"),
    ("/api/v1/core/password-policy/public", "GET"),
    ("/api/v1/pos/public/w9/a-token", "GET"),
    ("/api/v1/hr/public/onboarding/a-token", "GET"),
    ("/api/v1/notify/dl/a-token", "GET"),
])
def test_the_confinement_gate_stands_down_on_a_declared_public_path(confined, path, method):
    """THE REGRESSION, in the one place the confinement answer is made."""
    assert tm.public_surface_allows(path, method) is True, "fixture drift: not declared public"
    assert tm._rep_surface_refusal(_CONFINED_ORG, confined[0], path, method) is None, (
        f"a confined employee was refused the declared-public {method} {path}, "
        "which any stranger reads with no credential at all")


def test_the_confinement_gate_still_refuses_a_manager_screen(confined):
    """NOT a hole: standing down is exactly as wide as the public declaration and no wider."""
    assert tm.public_surface_allows("/api/v1/storeops/payroll/actual-hours-detail", "GET") is False
    assert tm._rep_surface_refusal(
        _CONFINED_ORG, confined[0], "/api/v1/storeops/payroll/actual-hours-detail", "GET")


def test_the_stand_down_honours_the_method_scoping(confined):
    """The declaration scopes by METHOD, and so must the stand-down: `billing/public-pricing` is
    declared public for GET and for nothing else, so a PUT at the same path is still this gate's to
    refuse. (Asked of a path the rep surface does not otherwise grant — `/core/auth-config` is in
    the rep allowlist path-wide because a rep needs its GET to sign in, so the confinement gate is
    not what decides its PUT; `_require_super_admin` in the handler is, §CORE-33.6.)"""
    assert tm.public_surface_allows("/api/v1/billing/public-pricing", "GET") is True
    assert tm.public_surface_allows("/api/v1/billing/public-pricing", "PUT") is False
    assert tm._rep_surface_refusal(_CONFINED_ORG, confined[0],
                                   "/api/v1/billing/public-pricing", "GET") is None
    assert tm._rep_surface_refusal(_CONFINED_ORG, confined[0],
                                   "/api/v1/billing/public-pricing", "PUT")


def test_no_declared_public_operation_is_refused_to_a_confined_employee(confined):
    """DERIVED, not listed: every (path, method) the platform declares public, asked of the gate.
    A public path added tomorrow is covered by this test with no edit."""
    import re

    from app.core import route_table
    from app.main import app as real_app

    refused, checked = [], 0
    for path, method in route_table.route_surface(real_app):
        probe = re.sub(r"\{[^}]+\}", "1", path)
        if not tm.public_surface_allows(probe, method):
            continue
        checked += 1
        if tm._rep_surface_refusal(_CONFINED_ORG, confined[0], probe, method):
            refused.append(f"{method} {probe}")
    # 88 declared-public operations on the deployed route table 2026-12-05. The floor is the
    # derivation's own tripwire — a sweep that finds a handful has stopped seeing the module routes
    # (the §CORE-52 trap), and a control that silently checks nothing reports green.
    assert checked >= 60, f"only {checked} declared-public operations found — derivation broken"
    assert not refused, (
        f"{len(refused)} declared-public operations refused to a confined employee: "
        + "; ".join(sorted(refused)[:12]))
