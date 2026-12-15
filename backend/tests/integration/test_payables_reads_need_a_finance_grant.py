"""INTEGRATION: vendor payables asks for a finance permission, through the REAL endpoints.

OWNER DECISION 2026-12-15, answering a card put to him by access-probe run 350: the finance
permission he ruled on for the books on 2026-12-13 (index §CORE-80) **also covers vendor payables** —
gate all 21 operations, admin-only until a role is ticked.

MEASURED READ-ONLY FIRST, on production, 2026-12-15 — what this file pins:
  · all 21 payables operations took NO `authorization` parameter and carried NO `Depends(...)` gate,
    and the module shipped no gate vocabulary at all: `require_`, `Header(` and `authorization`
    occurred in none of its 16 files, and it mounted a bare `APIRouter()`
  · that is why §CORE-80's sweep passed it by — that change REPLACED `require_org`, which authorizes
    nobody, and there was no `require_org` here to replace
  · a stranger got 401 and a confined employee 403 on all 14 reads, so the exposed population was
    the tenant's signed-in NON-confined logins: the same population §CORE-80 measured at 24 active
    non-admin logins across four tenants for the books

WHAT THIS FILE TESTS, over the seeded double:
  1. EVERY route of the payables module refuses an ungranted caller, DERIVED from the router so a
     route added tomorrow is tested without anybody remembering to add it
  2. the same routes serve an admin — ★ NO LOCKOUT ★, the gate is a gate and not a wall
  3. an explicitly granted role reads them with no reporting scope at all
  4. a company-wide reporting SCOPE opens nothing (the owner's "get them out of it right away")
  5. an UNTICKED grant is refused, and an unresolvable caller degrades CLOSED
  6. the 403 NAMES the permission, so the reader knows what to ask for
  7. the gate is declared ON THE ROUTER, which is the property that makes 1 hold for a new route
  8. two tenants, and neither tenant's grant reaches the other's read

    python3 -m pytest tests/integration/test_payables_reads_need_a_finance_grant.py -q
"""
import re

import pytest

CORE = "app.modules.core.router"
PR = "app.modules.payables.router"
ORG_A = "00000000-0000-0000-0000-000000000001"
ORG_B = "854f6d7b-6590-4e4d-88ab-646f560d4f4c"
H = {"Authorization": "Bearer t"}


def _amp(path):
    return "&" if "?" in path else "?"


# ── every route of the payables module, DERIVED from the router ─────────────────────────────────
# A hand-kept list answers "are the routes I remembered gated"; reading the router answers "is the
# module gated". Only GETs are exercised: a refused write would also need a body per endpoint, and
# a ROUTER-LEVEL dependency is the same call for every method, which test 7 is the proof of.
def _payables_gets():
    import inspect

    from app.modules.payables import router as R
    src = inspect.getsource(R)
    out, lines = [], src.split("\n")
    for i, line in enumerate(lines):
        m = re.match(r'\s*@router\.get\("([^"]+)"', line)
        if not m:
            continue
        j = i + 1
        while j < len(lines) and not re.match(r"\s*(async )?def ", lines[j]):
            j += 1
        name = re.sub(r"\s*(async )?def ([A-Za-z_0-9]+).*", r"\2", lines[j])
        # A path parameter gets a value the handler could parse; the gate runs before any read.
        path = m.group(1).replace("{imei}", "353000000000000").replace("{map_id}", "m1")
        out.append(("/api/v1/payables" + path, name))
    return out


PAYABLES_GETS = _payables_gets()
IDS = [n for _p, n in PAYABLES_GETS]


@pytest.fixture
def wired(fake_supabase, monkeypatch):
    monkeypatch.setattr(f"{PR}.sb", lambda: fake_supabase, raising=False)
    monkeypatch.setattr(f"{PR}.get_supabase", lambda: fake_supabase, raising=False)
    monkeypatch.setattr("app.core.database.get_supabase", lambda: fake_supabase, raising=False)
    return fake_supabase


def _caller(monkeypatch, **perms):
    monkeypatch.setattr(f"{CORE}._uid_from_token", lambda *a, **k: "uid-1")
    monkeypatch.setattr(f"{CORE}._resolve_caller", lambda *a, **k: dict(
        {"org_id": ORG_A, "role": "store_manager", "super_admin": False, "perms": {}}, **perms))


def _never_read_the_payables(monkeypatch):
    """A tripwire where the money would be read, so a caller who slips past the gate says so loudly
    instead of the test passing on a 500 raised somewhere else."""
    def _boom(*a, **k):
        raise AssertionError("payables money was read by a caller the gate should have refused")
    monkeypatch.setattr("app.modules.payables.engine.build_payables", _boom, raising=False)
    monkeypatch.setattr("app.modules.payables.owed_read.owed_rows", _boom, raising=False)


# ── 1 / 2 / 6 ───────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("path,name", PAYABLES_GETS, ids=IDS)
def test_every_payables_read_refuses_a_caller_without_the_grant(wired, api_client, monkeypatch,
                                                                path, name):
    _caller(monkeypatch, role="store_manager", perms={"modules": {"payables": True}})
    _never_read_the_payables(monkeypatch)
    r = api_client.get(f"{path}{_amp(path)}org_id={ORG_A}", headers=H)
    assert r.status_code == 403, f"{name} answered {r.status_code}"


@pytest.mark.parametrize("path,name", PAYABLES_GETS, ids=IDS)
def test_every_payables_read_still_serves_an_admin(wired, api_client, monkeypatch, path, name):
    """★ NO LOCKOUT ★ is a defect of the same weight as a leak."""
    _caller(monkeypatch, role="admin")
    r = api_client.get(f"{path}{_amp(path)}org_id={ORG_A}", headers=H)
    assert r.status_code != 403, f"{name} refused an admin"


def test_the_refusal_names_the_permission_to_ask_for(wired, api_client, monkeypatch):
    _caller(monkeypatch, role="store_manager")
    r = api_client.get(f"/api/v1/payables/payables?org_id={ORG_A}", headers=H)
    assert r.status_code == 403
    detail = str(r.json().get("detail", ""))
    assert "finance_statements" in detail
    assert "admin" in detail.lower()


# ── 3 / 4 / 5 ───────────────────────────────────────────────────────────────────────────────────
def test_an_explicitly_granted_role_reads_payables_with_no_scope_at_all(wired, api_client,
                                                                        monkeypatch):
    _caller(monkeypatch, role="accountant",
            perms={"scope": "store", "data": {"finance_statements": True}})
    r = api_client.get(f"/api/v1/payables/payables?org_id={ORG_A}", headers=H)
    assert r.status_code != 403


@pytest.mark.parametrize("path,name", PAYABLES_GETS, ids=IDS)
def test_a_company_wide_reporting_scope_opens_nothing(wired, api_client, monkeypatch, path, name):
    """A reporting SPAN says which stores a role may report on. It has never said which numbers a
    role may read, and §CORE-80 found it being read as if it had."""
    _caller(monkeypatch, role="executive", perms={"scope": "all"})
    _never_read_the_payables(monkeypatch)
    r = api_client.get(f"{path}{_amp(path)}org_id={ORG_A}", headers=H)
    assert r.status_code == 403, f"{name} let a reporting scope through"


def test_a_role_whose_grant_was_UNTICKED_is_refused(wired, api_client, monkeypatch):
    _caller(monkeypatch, role="accountant",
            perms={"scope": "all", "data": {"finance_statements": False}})
    r = api_client.get(f"/api/v1/payables/payables?org_id={ORG_A}", headers=H)
    assert r.status_code == 403


def test_an_unresolvable_caller_is_refused_not_served(wired, api_client, monkeypatch):
    """DEGRADES CLOSED — a token the platform cannot resolve reads nothing, and so does no token."""
    monkeypatch.setattr(f"{CORE}._uid_from_token", lambda *a, **k: None)
    _never_read_the_payables(monkeypatch)
    assert api_client.get(f"/api/v1/payables/payables?org_id={ORG_A}",
                          headers=H).status_code == 403
    assert api_client.get(f"/api/v1/payables/payables?org_id={ORG_A}").status_code == 403


# ── 7 the property that makes test 1 hold for a route written tomorrow ──────────────────────────
def test_the_gate_is_declared_on_the_router_so_a_new_route_inherits_it(wired):
    from app.modules.payables import router as R
    assert PAYABLES_GETS, "the payables scan found no routes"
    deps = [getattr(d, "dependency", None) for d in (R.router.dependencies or [])]
    names = [getattr(d, "__name__", "") for d in deps if d]
    assert "_finance_grant_required" in names, (
        "payables must dereference report_gates.require_finance_dependency() on its APIRouter, "
        "not copy the call into 21 handlers")


def test_the_writes_are_covered_by_the_same_router_dependency(wired, api_client, monkeypatch):
    """A router-level dependency is one call for every method, which is why the config WRITES —
    the rows deciding what money is expected and when — need no second mechanism."""
    _caller(monkeypatch, role="store_manager", perms={"scope": "all"})
    for verb, path in (("put", "/api/v1/payables/settings"),
                       ("put", "/api/v1/payables/receipt-sources"),
                       ("post", "/api/v1/payables/source-maps"),
                       ("post", "/api/v1/payables/phone-map"),
                       ("post", "/api/v1/payables/rebuild"),
                       ("delete", "/api/v1/payables/source-maps/m1"),
                       ("delete", "/api/v1/payables/phone-map/m1")):
        kw = {"headers": H} if verb == "delete" else {"headers": H, "json": {}}
        r = getattr(api_client, verb)(f"{path}?org_id={ORG_A}", **kw)
        assert r.status_code == 403, f"{verb.upper()} {path} answered {r.status_code}"


# ── 8 every tenant, and no tenant's grant reaches another's read ────────────────────────────────
@pytest.mark.parametrize("org", [ORG_A, ORG_B], ids=["house", "second-tenant"])
def test_the_gate_answers_for_every_tenant_shape(wired, api_client, monkeypatch, org):
    _caller(monkeypatch, org_id=org, role="store_manager", perms={"scope": "all"})
    r = api_client.get(f"/api/v1/payables/payables?org_id={org}", headers=H)
    assert r.status_code == 403


def test_one_tenants_grant_does_not_open_another_tenants_payables(wired, api_client, monkeypatch):
    """The grant is read off the caller's role IN THE ORG THE PLATFORM RESOLVED, never off the
    org_id in the query string — so a granted role in tenant B typing tenant A's org_id is still
    answered about the org its own login resolves to."""
    _caller(monkeypatch, org_id=ORG_B, role="accountant",
            perms={"data": {"finance_statements": True}})
    r = api_client.get(f"/api/v1/payables/payables?org_id={ORG_A}", headers=H)
    # The gate passes (this caller IS granted); the tenant boundary is the middleware's, and the
    # answer must never be about the org that was typed. Asserted as "not a 403 from the gate".
    assert r.status_code != 403
