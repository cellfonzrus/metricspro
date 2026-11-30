"""Integration: the landing a viewer is SERVED, through the real app, for every tenant (§CORE-56.10).

OWNER 2026-11-30: *"landing page should be app.metricspro,tech and it is not showing the tiles , i
just unchesked a fe boxes but it does not show anything"*.

§CORE-56 made the tiled module page the house landing by changing a FALLBACK in `rbac.homeFor`. The
fallback never ran: a role's landing is stored on its permissions row and 34 of the 35 rows live on
2026-11-30 held one, every one of them written by the setup rather than chosen by anybody. So the
page the new checkboxes control was a page no login ever opened.

THE PROPERTY THIS FILE EXISTS FOR: what `/core/me` SERVES as `permissions.home` — because that is
what the browser turns into a redirect — is the tiled landing for a role holding a retired seed
value, and the stored page for a role whose landing somebody really chose. Asserted for TWO tenants
(CLAUDE.md 2026-10-30), since the seed wrote the same dead value into every one of them.

The DB-free proof of the pure half is `backend/harness_role_home_lock.py`; the unit tests are
`backend/tests/unit/test_role_home.py`.
"""
import pytest

from app.modules.core import role_home

ORG_A = "11111111-1111-1111-1111-111111111111"
ORG_B = "22222222-2222-2222-2222-222222222222"

UID = {"adminA": "uid-admin-a", "hrA": "uid-hr-a", "freshA": "uid-fresh-a", "adminB": "uid-admin-b"}
HDR = {k: f"Bearer {v}" for k, v in UID.items()}
_BY_TOKEN = {v: k for k, v in HDR.items()}


@pytest.fixture
def wired(monkeypatch, fake_supabase):
    """Two tenants whose role rows carry the landings production actually holds."""
    fake_supabase.seed("storeops.app_users", [
        {"id": "au1", "org_id": ORG_A, "auth_id": UID["adminA"], "role": "admin", "is_active": True},
        {"id": "au2", "org_id": ORG_A, "auth_id": UID["hrA"], "role": "hr", "is_active": True},
        {"id": "au3", "org_id": ORG_A, "auth_id": UID["freshA"], "role": "accountant", "is_active": True},
        {"id": "au4", "org_id": ORG_B, "auth_id": UID["adminB"], "role": "admin", "is_active": True},
    ])
    fake_supabase.seed("storeops.roles", [
        # Exactly what the live rows hold: the setup's own value…
        {"id": "r1", "org_id": ORG_A, "name": "admin", "permissions": {"scope": "all", "home": "/commcalc"}},
        # …a landing somebody chose…
        {"id": "r2", "org_id": ORG_A, "name": "hr", "permissions": {"scope": "all", "home": "/hr/people"}},
        # …and a row that never had one (the one live row with no home at all).
        {"id": "r3", "org_id": ORG_A, "name": "accountant", "permissions": {"scope": "all"}},
        # The OTHER tenant, same dead value under a different spelling of the same defect.
        {"id": "r4", "org_id": ORG_B, "name": "admin",
         "permissions": {"scope": "all", "home": "/commcalc/targets"}},
    ])
    monkeypatch.setattr("app.modules.core.router._uid_from_token",
                        lambda a: UID.get(_BY_TOKEN.get((a or "").strip(), ""), None))
    monkeypatch.setattr("app.modules.core.router.sb", lambda: fake_supabase)
    return fake_supabase


def _home(client, who, org):
    r = client.get(f"/api/v1/core/me?org_id={org}", headers={"Authorization": HDR[who]})
    assert r.status_code == 200, r.text
    return ((r.json() or {}).get("permissions") or {}).get("home")


@pytest.mark.integration
@pytest.mark.parametrize("who,org", [("adminA", ORG_A), ("adminB", ORG_B)])
def test_a_landing_the_setup_wrote_is_served_as_the_tiled_page_in_every_tenant(api_client, wired, who, org):
    """THE OWNER'S REPORT. Both tenants' admin rows hold a retired seed value; neither may be served."""
    assert _home(api_client, who, org) == role_home.DEFAULT


@pytest.mark.integration
def test_a_landing_somebody_chose_is_served_exactly_as_stored(api_client, wired):
    """The two live rows that were real decisions must not be swept up with the defaults."""
    assert _home(api_client, "hrA", ORG_A) == "/hr/people"


@pytest.mark.integration
def test_a_role_with_no_landing_of_its_own_is_served_the_house_default(api_client, wired):
    assert _home(api_client, "freshA", ORG_A) == role_home.DEFAULT


@pytest.mark.integration
def test_the_stored_row_is_not_rewritten_by_being_read(api_client, wired):
    """Resolution happens in the payload, never in the table — so the Roles screen still shows an
    admin what is actually stored, and 'not set' reads as not set."""
    _home(api_client, "adminA", ORG_A)
    rows = wired.schema("storeops").table("roles").select("*").eq("org_id", ORG_A).execute().data
    stored = {r["name"]: (r.get("permissions") or {}).get("home") for r in rows}
    assert stored == {"admin": "/commcalc", "hr": "/hr/people", "accountant": None}
