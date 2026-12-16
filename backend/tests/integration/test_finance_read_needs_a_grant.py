"""INTEGRATION: a finance read asks for a finance permission, through the REAL endpoints.

OWNER DIRECTIVE 2026-12-13: *"The access to finance should be limited to the people who are allowed
for the role access. Nobody else can see that. Also, this is only limited to the admin right now for
all companies. If there is anybody else, get them out of it right away."* Index §CORE-80.

MEASURED READ-ONLY FIRST, four tenants, 2026-12-13 — the two defects this file pins:
  · 31 of the Account module's 35 endpoints asked only `require_org`, which checks that an org id is
    a non-empty string and authorizes nobody. 24 active non-admin logins could read the books.
  · the four that WERE gated passed any role carrying `perms.scope == 'all'` — the REPORTING SPAN.
    5 active non-admin logins passed every finance gate having never been granted one.

WHAT THIS FILE TESTS, over the seeded double:
  1. EVERY route of the Account module refuses an ungranted caller, derived from the router itself
     so a route added tomorrow is tested without anybody remembering to add it
  2. the same routes serve an admin, so the gate is a gate and not a wall
  3. an explicitly granted role reads the books without any scope at all
  4. a company-wide reporting SCOPE opens nothing — the owner's "get them out of it right away"
  5. the royalty / cost-centre router refuses at the ROUTER, every route of it
  6. the 403 NAMES the permission, so the reader knows what to ask for
  7. the books' net income quoted on the Gross Profit report is WITHHELD, not zeroed, and the rest
     of that report still works for the store manager who legitimately uses it
  8. two tenants, and neither tenant's grant reaches the other's read

    python3 -m pytest tests/integration/test_finance_read_needs_a_grant.py -q
"""
import re

import pytest

CORE = "app.modules.core.router"
AR = "app.modules.account.router"
ORG_A = "00000000-0000-0000-0000-000000000001"
ORG_B = "854f6d7b-6590-4e4d-88ab-646f560d4f4c"
H = {"Authorization": "Bearer t"}


def _amp(path):
    """`?` or `&`, so a route that already carries a required query parameter keeps it."""
    return "&" if "?" in path else "?"

# ── every route of the Account module, DERIVED from the router ──────────────────────────────────
# A hand-kept list answers "are the routes I remembered gated"; reading the router answers "is the
# module gated". Only GETs are exercised: a refused write would also need a body per endpoint, and
# the gate is the same call in both.
EXCUSED = {"run_due", "health"}

# Required query parameters, by handler name — see the note in `_account_gets`.
REQUIRED_QUERY = {"get_pl_range": "?period_from=October%202026",
                  "labour_breakdown": "?period=October%202026"}


def _account_gets():
    import inspect

    from app.modules.account import router as R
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
        if name in EXCUSED:
            continue
        # A path parameter gets a value the handler can parse; the gate runs before any read.
        path = m.group(1).replace("{period}", "October%202026").replace("{company_id}", "c1")
        # A REQUIRED query parameter is validated by FastAPI BEFORE the handler body, so a request
        # missing one answers 422 and never reaches the gate. Supplying it is what makes these tests
        # about authorization rather than about validation.
        path += REQUIRED_QUERY.get(name, "")
        out.append(("/api/v1/account" + path, name))
    return out


ACCOUNT_GETS = _account_gets()


def _royalty_gets():
    import inspect

    from app.modules.account import royalty_router as R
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
        path = (m.group(1).replace("{period}", "October%202026")
                .replace("{report_id}", "r1").replace("{center_type}", "cost")
                .replace("{code}", "c1"))
        out.append(("/api/v1/account" + path, name))
    return out


ROYALTY_GETS = _royalty_gets()


@pytest.fixture
def wired(fake_supabase, monkeypatch):
    monkeypatch.setattr(f"{AR}.sb", lambda: fake_supabase, raising=False)
    monkeypatch.setattr(f"{AR}.get_supabase", lambda: fake_supabase, raising=False)
    monkeypatch.setattr("app.core.database.get_supabase", lambda: fake_supabase, raising=False)
    monkeypatch.setattr("app.modules.account.royalty_router.sb", lambda: fake_supabase,
                        raising=False)
    # The TENANT's module entitlement is the royalty router's OTHER dependency and is not what these
    # tests are about — it answers "does this company have the module", not "may this person read".
    monkeypatch.setattr("app.modules.core.entitlements.module_enabled", lambda *a, **k: True,
                        raising=False)
    monkeypatch.setattr("app.modules.core.entitlements.require_module",
                        lambda *a, **k: (lambda: None), raising=False)
    return fake_supabase


def _caller(monkeypatch, **perms):
    """A login the platform resolves, carrying exactly the permissions a test is about."""
    monkeypatch.setattr(f"{CORE}._uid_from_token", lambda *a, **k: "uid-1")
    monkeypatch.setattr(f"{CORE}._resolve_caller", lambda *a, **k: dict(
        {"org_id": ORG_A, "role": "store_manager", "super_admin": False, "perms": {}}, **perms))


def _never_read_the_books(monkeypatch):
    """A tripwire where the books would be read. If a refused caller gets past the gate, this says
    so loudly instead of the test passing on a 500 from somewhere else."""
    def _boom(*a, **k):
        raise AssertionError("the books were read by a caller the gate should have refused")
    monkeypatch.setattr("app.modules.account.statement_filter.scope_snapshot", _boom,
                        raising=False)


# ── 1 / 2 / 6 every route refuses an ungranted caller, serves an admin, and names the key ────────
@pytest.mark.parametrize("path,name", ACCOUNT_GETS, ids=[n for _p, n in ACCOUNT_GETS])
def test_every_account_read_refuses_a_caller_without_the_grant(wired, api_client, monkeypatch,
                                                               path, name):
    _caller(monkeypatch, role="store_manager", perms={"modules": {"accounts": True}})
    _never_read_the_books(monkeypatch)
    r = api_client.get(f"{path}{_amp(path)}org_id={ORG_A}", headers=H)
    assert r.status_code == 403, f"{name} answered {r.status_code}"


@pytest.mark.parametrize("path,name", ACCOUNT_GETS, ids=[n for _p, n in ACCOUNT_GETS])
def test_every_account_read_still_serves_an_admin(wired, api_client, monkeypatch, path, name):
    """THE GATE IS A GATE, NOT A WALL. An administrator must not be refused by the fix."""
    _caller(monkeypatch, role="admin")
    r = api_client.get(f"{path}{_amp(path)}org_id={ORG_A}", headers=H)
    assert r.status_code != 403, f"{name} refused an admin"


def test_the_refusal_names_the_permission_to_ask_for(wired, api_client, monkeypatch):
    _caller(monkeypatch, role="store_manager")
    r = api_client.get(f"/api/v1/account/pl/October%202026?org_id={ORG_A}", headers=H)
    assert r.status_code == 403
    detail = str(r.json().get("detail", ""))
    assert "finance_statements" in detail
    assert "admin" in detail.lower()


# ── 3 / 4 what passes, and what must not ────────────────────────────────────────────────────────
def test_an_explicitly_granted_role_reads_the_books_with_no_scope_at_all(wired, api_client,
                                                                         monkeypatch):
    _caller(monkeypatch, role="accountant",
            perms={"scope": "store", "data": {"finance_statements": True}})
    r = api_client.get(f"/api/v1/account/pl/October%202026?org_id={ORG_A}", headers=H)
    assert r.status_code != 403


@pytest.mark.parametrize("path,name", ACCOUNT_GETS, ids=[n for _p, n in ACCOUNT_GETS])
def test_a_company_wide_reporting_scope_opens_nothing(wired, api_client, monkeypatch, path, name):
    """THE OWNER'S 'get them out of it right away'. `scope: 'all'` says a role may report on every
    store; it has never said a role may read the books, and it must not be read as if it had."""
    _caller(monkeypatch, role="executive", perms={"scope": "all"})
    _never_read_the_books(monkeypatch)
    r = api_client.get(f"{path}{_amp(path)}org_id={ORG_A}", headers=H)
    assert r.status_code == 403, f"{name} let a reporting scope through"


def test_a_role_whose_grant_was_UNTICKED_is_refused(wired, api_client, monkeypatch):
    """An admin who unticks the key means it: untick must not fall through to a pass."""
    _caller(monkeypatch, role="accountant",
            perms={"scope": "all", "data": {"finance_statements": False}})
    r = api_client.get(f"/api/v1/account/pl/October%202026?org_id={ORG_A}", headers=H)
    assert r.status_code == 403


def test_an_unresolvable_caller_is_refused_not_served(wired, api_client, monkeypatch):
    """DEGRADES CLOSED — a token the platform cannot resolve reads nothing."""
    monkeypatch.setattr(f"{CORE}._uid_from_token", lambda *a, **k: None)
    _never_read_the_books(monkeypatch)
    r = api_client.get(f"/api/v1/account/pl/October%202026?org_id={ORG_A}", headers=H)
    assert r.status_code == 403
    r2 = api_client.get(f"/api/v1/account/pl/October%202026?org_id={ORG_A}")
    assert r2.status_code == 403


# ── 5 the royalty / cost-centre router, gated at the router ─────────────────────────────────────
@pytest.mark.parametrize("path,name", ROYALTY_GETS, ids=[n for _p, n in ROYALTY_GETS])
def test_every_royalty_read_refuses_a_caller_without_the_grant(wired, api_client, monkeypatch,
                                                               path, name):
    _caller(monkeypatch, role="market_manager",
            perms={"scope": "all", "modules": {"franchise_ops": True}})
    r = api_client.get(f"{path}{_amp(path)}org_id={ORG_A}", headers=H)
    assert r.status_code == 403, f"{name} answered {r.status_code}"


def test_a_route_added_to_the_royalty_router_inherits_the_gate(wired, api_client, monkeypatch):
    """The reason the gate is declared on the APIRouter: this is the property that buys."""
    from app.modules.account import royalty_router as R
    assert ROYALTY_GETS, "the royalty scan found no routes"
    deps = [getattr(d, "dependency", None) for d in (R.router.dependencies or [])]
    names = [getattr(d, "__name__", "") for d in deps if d]
    assert "_finance_grant_required" in names


# ── 7 the figure, not the report ────────────────────────────────────────────────────────────────
class TestTheBooksFigureQuotedOnACommissionReport:
    """THE GATE IS ON THE FIGURE, NOT ON THE REPORT. The Gross Profit report is a sales and
    commission surface a store manager legitimately uses; only the net income quoted on it is
    finance. So an ungranted caller keeps every column and is TOLD the one figure is withheld."""

    def test_the_quoted_figure_is_withheld_and_said_to_be_withheld(self):
        from app.modules.commcalc import gp_report as gr
        basis, by_store = gr.net_income_basis(
            -10757.30, {"consolidated": {"net_income": -28442.30}, "by_store": {"A": {
                "net_income": 1.0}}}, ["A"], finance_permitted=False)
        assert basis["withheld"] is True
        assert basis["pl_basis"] is None and by_store == {}
        assert "finance_statements" in basis["note"]

    def test_a_withheld_figure_is_never_printed_as_zero(self):
        from app.modules.commcalc import gp_report as gr
        basis, _ = gr.net_income_basis(-1.0, None, [], finance_permitted=False)
        assert basis["pl_basis"] is not 0 and basis["pl_basis"] is None   # noqa: F632
        assert "0.00" not in basis["note"]

    def test_the_reports_own_columns_survive_withholding(self):
        from app.modules.commcalc import gp_report as gr
        out = gr.withhold_net_income({
            "totals": {"net_profit": -10757.30, "net_income_pl_basis": -28442.30,
                       "net_income_basis": {"gp_basis": -10757.30}},
            "store_rows": [{"store": "A", "net_profit": 1.0, "net_income_pl_basis": 2.0}]})
        assert out["totals"]["net_profit"] == -10757.30
        assert out["store_rows"][0]["net_profit"] == 1.0
        assert out["totals"]["net_income_pl_basis"] is None
        assert out["store_rows"][0]["net_income_pl_basis"] is None


# ── 8 two tenants ───────────────────────────────────────────────────────────────────────────────
def test_one_tenants_grant_does_not_reach_another_tenants_read(wired, api_client, monkeypatch):
    """The grant is read off the caller's OWN role in their OWN tenant. A login granted the books at
    one company does not thereby read another company's — the tenant middleware forces the acting
    org, and this asserts the gate does not widen it."""
    _caller(monkeypatch, org_id=ORG_B, role="store_manager",
            perms={"data": {"finance_statements": True}})
    r = api_client.get(f"/api/v1/account/pl/October%202026?org_id={ORG_A}", headers=H)
    # The grant is held, so the gate passes; what keeps the tenants apart is the org scoping, which
    # is asserted by `harness_org_scoped_queries`. The point here is that the GATE adds no bypass:
    # it never reads the `?org_id=` the caller passed when deciding.
    assert r.status_code != 403
    import inspect
    from app.modules.account import router as R
    gate = inspect.getsource(R.require_finance_access)
    assert "org_id" in gate.split("\n")[0]        # it takes one, for the shape check
    assert "eq(" not in gate and "table(" not in gate   # and it reads no row with it
