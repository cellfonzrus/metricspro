"""Integration: WHO HOLDS THE PLATFORM KEYS — through the REAL app (index §CORE-92).

Real routing, the real gate, the real handler body, over the in-memory database double
(docs/TESTING.md — there is no staging Supabase, so "integration" means the app, not a database).

Found by the daily access probe on 2026-12-15: `/core/me` reported `super_admin: true` for a tenant
admin that appeared in NEITHER audit surface. `_require_super_admin` has a second rung — any admin
of the HOUSE org — written as a bootstrap *"so the very first operator is never locked out before
the flag is seeded"*, and nothing ever asked whether it had since been seeded.

WHAT THIS COVERS THAT THE UNIT TEST CANNOT (it proves the pure condition):

  • THE GATE ACTUALLY SUBTRACTS IT. A house-org admin is refused a platform surface once somebody
    else holds authority by a rung a screen can name.
  • ★ NO LOCKOUT ★ With authority held by nobody at all, the same caller is let in — the rung's
    whole purpose, and the direction this must fail in.
  • THE AUDIT SURFACE NAMES EVERY HOLDER. `GET /core/super-admins` calls itself *"the audit surface
    for who holds the keys"* and read ONE column, so a bootstrap holder was invisible to the only
    screen that exists to find them. A holder nobody can name cannot be revoked.
  • A TENANT'S OWN ADMIN IS NOT A PLATFORM ADMIN, in either state.

    python3 -m pytest tests/integration/test_who_holds_the_platform_keys.py -q
"""
import pytest

URL = "/api/v1/core/super-admins"
HOUSE = "00000000-0000-0000-0000-000000000001"
ORG_B = "00000000-0000-0000-0000-0000000000b2"

FLAGGED = "flagged-uid"        # holds the legacy super_admin column — a NAMED rung
HOUSE_ADMIN = "house-uid"      # admin of the house org, no flag — the bootstrap rider
TENANT_ADMIN = "tenant-uid"    # admin of another tenant — never platform, in any state


def _users():
    return [
        {"id": 1, "auth_id": FLAGGED, "org_id": HOUSE, "email": "named.holder@example.com",
         "full_name": "Named Holder", "role": "admin", "is_active": True, "super_admin": True},
        {"id": 2, "auth_id": HOUSE_ADMIN, "org_id": HOUSE, "email": "house.admin@example.com",
         "full_name": "House Admin", "role": "admin", "is_active": True, "super_admin": False},
        {"id": 3, "auth_id": TENANT_ADMIN, "org_id": ORG_B, "email": "tenant.admin@example.com",
         "full_name": "Tenant Admin", "role": "admin", "is_active": True, "super_admin": False},
    ]


@pytest.fixture()
def wired(monkeypatch, fake_supabase):
    from app.modules.core import router as core_router
    holder = {"auth": FLAGGED}
    monkeypatch.setattr(core_router, "sb", lambda: fake_supabase, raising=False)
    monkeypatch.setattr(core_router, "get_supabase", lambda: fake_supabase, raising=False)
    monkeypatch.setattr(core_router, "_uid_from_token", lambda *a, **k: holder["auth"])
    core_router._platform_authority_census.cache_clear()
    fake_supabase.seed("storeops.app_users", _users())
    fake_supabase.seed("core.platform_operator", [])
    fake_supabase.holder = holder
    return fake_supabase


def _as(wired, uid):
    wired.holder["auth"] = uid
    return {"Authorization": "Bearer t"}


def _no_named_holder(wired):
    """Strip the only NAMED rung, leaving a platform nobody can get into except by the bootstrap."""
    rows = [{**r, "super_admin": False} for r in _users()]
    wired.seed("storeops.app_users", rows)
    from app.modules.core import router as core_router
    core_router._platform_authority_census.cache_clear()


# ── the gate ─────────────────────────────────────────────────────────────────────────────────────
def test_a_house_org_admin_is_refused_once_somebody_else_holds_authority(wired, api_client):
    r = api_client.get(URL, headers=_as(wired, HOUSE_ADMIN))
    assert r.status_code == 403, r.text


def test_the_named_holder_is_still_let_in(wired, api_client):
    assert api_client.get(URL, headers=_as(wired, FLAGGED)).status_code == 200


def test_no_lockout_when_nobody_at_all_holds_authority(wired, api_client):
    """★ The rung's purpose. With no flag and no operator record anywhere, the house admin is the
    only way in and must stay in."""
    _no_named_holder(wired)
    assert api_client.get(URL, headers=_as(wired, HOUSE_ADMIN)).status_code == 200


def test_another_tenants_admin_is_never_a_platform_admin(wired, api_client):
    assert api_client.get(URL, headers=_as(wired, TENANT_ADMIN)).status_code == 403
    _no_named_holder(wired)
    assert api_client.get(URL, headers=_as(wired, TENANT_ADMIN)).status_code == 403


def test_an_active_operator_record_also_retires_the_rung(wired, api_client):
    """The registry is the model this platform is moving TO, so a record there must retire the
    bootstrap exactly as the legacy flag does."""
    _no_named_holder(wired)
    wired.seed("core.platform_operator", [{"id": 1, "auth_id": "someone-else", "email":
                                           "op@example.com", "operator_role": "owner",
                                           "is_active": True, "expires_at": None}])
    from app.modules.core import router as core_router
    core_router._platform_authority_census.cache_clear()
    assert api_client.get(URL, headers=_as(wired, HOUSE_ADMIN)).status_code == 403


# ── the audit surface ────────────────────────────────────────────────────────────────────────────
def test_the_list_names_the_flag_holder_with_its_rung(wired, api_client):
    rows = api_client.get(URL, headers=_as(wired, FLAGGED)).json()["super_admins"]
    named = [r for r in rows if r["email"] == "named.holder@example.com"]
    assert named, rows
    assert "flag" in named[0]["rungs"]


def test_a_bootstrap_holder_is_on_the_list_while_the_rung_is_live(wired, api_client):
    """A holder no screen can name cannot be revoked — which is how 8 of them went unnoticed."""
    _no_named_holder(wired)
    rows = api_client.get(URL, headers=_as(wired, HOUSE_ADMIN)).json()["super_admins"]
    riders = [r for r in rows if r["email"] == "house.admin@example.com"]
    assert riders, rows
    assert "house_bootstrap" in riders[0]["rungs"]


def test_a_retired_rung_puts_nobody_on_the_list(wired, api_client):
    rows = api_client.get(URL, headers=_as(wired, FLAGGED)).json()["super_admins"]
    assert all("house_bootstrap" not in (r.get("rungs") or []) for r in rows), rows
    assert all(r["email"] != "house.admin@example.com" for r in rows), rows


def test_the_surface_says_whether_the_bootstrap_is_live_and_why(wired, api_client):
    body = api_client.get(URL, headers=_as(wired, FLAGGED)).json()
    assert body["bootstrap"]["live"] is False
    assert body["bootstrap"]["why"]


def test_another_tenants_admin_is_on_no_list(wired, api_client):
    _no_named_holder(wired)
    rows = api_client.get(URL, headers=_as(wired, HOUSE_ADMIN)).json()["super_admins"]
    assert all(r["email"] != "tenant.admin@example.com" for r in rows), rows


# ── the census does not trust the client it is given ─────────────────────────────────────────────
def test_a_client_that_ignores_its_filter_cannot_retire_the_rung(monkeypatch):
    """★ A LOCKOUT WEARING THE FIX'S NAME ★ — the census asks for the FLAGGED rows, but if the
    client hands back every row regardless (an in-memory double does exactly that, and it is how
    this was caught in CI), every login would read as a key holder and the rung would retire for
    everybody. The filter is sent AND the answer is re-checked, so the count is the truth."""
    from app.modules.core import router as core_router

    class _Blind:
        """Answers every read with every row, filters ignored."""
        def __init__(self, rows): self._rows = rows
        def schema(self, _name): return self
        def table(self, _name): return self
        def select(self, *_a, **_k): return self
        def eq(self, *_a, **_k): return self
        def order(self, *_a, **_k): return self
        def execute(self): return type("R", (), {"data": self._rows})()

    core_router._platform_authority_census.cache_clear()
    census = core_router._platform_authority_census(_Blind(_users()))
    assert census["legacy"] == 1, census          # one row really carries the flag, not three
    core_router._platform_authority_census.cache_clear()
