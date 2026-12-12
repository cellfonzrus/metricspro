"""Integration: the HR onboarding audit trail records the human the SERVER resolved.

Index §CORE-79. Found by the adversarial access probe (§CORE-42) on 2026-12-12, module `hr`. The
probe's own verdict was clean — anon got 401 on all 21 HR reads, both NY LOGISTICS reps got 403 on
every manager screen — so the next question was what those surfaces RECORD, and the answer was:
whatever the caller says.

    POST /api/v1/hr/onboarding/employee/E1/advance
      {"to_status": "docs_verified", "actor": "Somebody Else"}

    storeops.onboarding_event.actor  ->  "Somebody Else"

The browser computed the actor (`actor: user?.full_name || user?.email || 'HR'`,
`frontend/.../hr/onboarding/[employeeId]/page.tsx`) and the server wrote it down, then printed it
back as "by {e.actor}". Anybody who can reach the route — with curl rather than the screen — could
attribute a compliance override, a document verification or a deleted signed form to a colleague.

These tests drive the REAL app, the real middleware and the real handler over the in-memory database
double. Only the Supabase TOKEN VERIFICATION is replaced (no test may perform one); the identity the
middleware publishes from it, and everything the handler does with it, is the product's own.

MULTI-TENANT (project rule 2026-10-30): asserted for three orgs, each with its own hire and its own
admin, and one test asserts one tenant's admin uid never lands on another tenant's audit row.
"""
import pytest

HOUSE = "00000000-0000-0000-0000-000000000001"
TENANTS = (HOUSE, "00000000-0000-0000-0000-0000000000a2", "00000000-0000-0000-0000-0000000000a3")
#: Each tenant's own admin uid and hire, so a mix-up shows as the WRONG UID, not only a wrong count.
ADMIN = {org: f"1111111{i}-1111-4111-8111-111111111111" for i, org in enumerate(TENANTS, start=1)}
HIRE = {org: f"E{i}00" for i, org in enumerate(TENANTS, start=1)}

#: What the attacker types. Never acceptable in the actor column.
CLAIM = "Somebody Else"


@pytest.fixture
def wired(monkeypatch, fake_supabase):
    """The real app with a verified admin login, over the database double."""
    monkeypatch.setenv("MULTI_TENANT_ENFORCE", "1")
    monkeypatch.setattr("app.modules.hr.router._so",
                        lambda: fake_supabase.schema("storeops"), raising=False)
    monkeypatch.setattr("app.modules.hr.router.get_supabase", lambda: fake_supabase, raising=False)
    # Display resolution reads app_users; the double holds no row, so a uid stays a uid — which is
    # what makes the assertions below readable.
    monkeypatch.setattr("app.core.actors.get_supabase", lambda: fake_supabase, raising=False)
    return fake_supabase


def _as(monkeypatch, org):
    """Make the next request a verified admin of `org` — the middleware's own resolution, stubbed
    at the one point a test cannot perform (the Supabase token verification)."""
    monkeypatch.setattr(
        "app.core.tenant_middleware._resolve_identity",
        lambda token: (True, False, (org,), org, {org: {"role": "admin", "twofa_enabled": False}},
                       ADMIN[org]))


def _advance(api_client, org, body):
    return api_client.post(f"/api/v1/hr/onboarding/employee/{HIRE[org]}/advance",
                           params={"org_id": org}, json=body,
                           headers={"Authorization": "Bearer test-token"})


def _events(fake_supabase, org):
    rows = (fake_supabase.schema("storeops").table("onboarding_event").select("*")
            .eq("org_id", org).execute().data) or []
    return rows


# ── 1. ★ THE DEFECT ★ — the claim does not reach the column, on every tenant ─────────────────────
@pytest.mark.parametrize("org", TENANTS)
def test_a_claimed_actor_is_not_what_the_audit_row_says(wired, api_client, monkeypatch, org):
    _as(monkeypatch, org)
    r = _advance(api_client, org, {"to_status": "docs_verified", "actor": CLAIM})
    assert r.status_code == 200, r.text
    rows = _events(wired, org)
    assert rows, "the transition recorded nothing at all"
    actors = {row.get("actor") for row in rows}
    assert CLAIM not in actors, actors


@pytest.mark.parametrize("org", TENANTS)
def test_the_audit_row_names_the_login_the_middleware_verified(wired, api_client, monkeypatch, org):
    _as(monkeypatch, org)
    assert _advance(api_client, org, {"to_status": "docs_verified", "actor": CLAIM}).status_code == 200
    assert {row.get("actor") for row in _events(wired, org)} == {ADMIN[org]}


def test_an_override_cannot_be_attributed_to_somebody_else(wired, api_client, monkeypatch):
    """The worst instance: an out-of-order move is recorded as an OVERRIDE, and that is the row an
    audit would read."""
    _as(monkeypatch, HOUSE)
    assert _advance(api_client, HOUSE, {"to_status": "docs_verified", "actor": CLAIM,
                                        "reason": "rush hire"}).status_code == 200
    overrides = [r for r in _events(wired, HOUSE) if r.get("is_override")]
    assert overrides, "no override row was written"
    assert all(r.get("actor") == ADMIN[HOUSE] for r in overrides)


# ── 2. one tenant's human never lands on another tenant's row ────────────────────────────────────
def test_one_tenants_admin_is_never_the_actor_on_anothers_row(wired, api_client, monkeypatch):
    for org in TENANTS:
        _as(monkeypatch, org)
        assert _advance(api_client, org, {"to_status": "docs_verified", "actor": CLAIM}).status_code == 200
    for org in TENANTS:
        foreign = {ADMIN[o] for o in TENANTS if o != org}
        assert not ({r.get("actor") for r in _events(wired, org)} & foreign)


# ── 3. ★ NO LOCKOUT ★ — the transition still happens, and the trail is still readable ────────────
@pytest.mark.parametrize("org", TENANTS)
def test_the_transition_itself_still_works(wired, api_client, monkeypatch, org):
    _as(monkeypatch, org)
    r = _advance(api_client, org, {"to_status": "docs_verified", "actor": CLAIM})
    assert r.status_code == 200 and r.json().get("workflow_status") == "docs_verified", r.text


@pytest.mark.parametrize("org", TENANTS)
def test_the_events_read_still_answers_and_carries_an_actor(wired, api_client, monkeypatch, org):
    """A gate must not take a screen away: the trail is still served, and still says who."""
    _as(monkeypatch, org)
    assert _advance(api_client, org, {"to_status": "docs_verified", "actor": CLAIM}).status_code == 200
    r = api_client.get(f"/api/v1/hr/onboarding/employee/{HIRE[org]}/events",
                       params={"org_id": org}, headers={"Authorization": "Bearer test-token"})
    assert r.status_code == 200, r.text
    evs = r.json().get("events") or []
    assert evs and all(e.get("actor") for e in evs), evs
