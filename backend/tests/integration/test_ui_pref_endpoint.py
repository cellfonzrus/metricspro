"""Integration: a person's own UI preference, through the REAL app, for every tenant (§CORE-56).

OWNER 2026-11-29: *"a checkbox against each module on the left will either display that tile or hide
that tile to reduce clutter and make the left module bar collapsible"*. The checkbox has to be
remembered per PERSON, which is what `GET`/`PUT /api/v1/core/ui-pref` do.

THE PROPERTY THIS FILE EXISTS FOR. The route takes no user and no org — both come from the request's
own token — so there is no shape of this API that reads or writes somebody else's choice. That is
asserted here against the real FastAPI app, with four logins across TWO TENANTS (CLAUDE.md,
2026-10-30: a feature works for every tenant and never leaks between them), including the same
EMAIL-less login being a member of both, which is the case a per-user table gets wrong.

The unit proof of the pure half is `backend/harness_user_ui_pref.py`.
"""
import pytest

ORG_A = "11111111-1111-1111-1111-111111111111"
ORG_B = "22222222-2222-2222-2222-222222222222"

UID = {"adminA": "uid-admin-a", "repA": "uid-rep-a", "adminB": "uid-admin-b", "both": "uid-both"}
HDR = {k: f"Bearer {v}" for k, v in UID.items()}
_BY_TOKEN = {v: k for k, v in HDR.items()}

DEFAULT = {"hidden_modules": [], "sidebar_pinned": True}


@pytest.fixture
def wired(monkeypatch, fake_supabase):
    """RBAC on, two tenants, and the ui-pref routes reading the in-memory double.

    `uid-both` is a member of BOTH tenants — the login a per-user preference table gets wrong, by
    storing one answer for a person whose module list differs per company.
    """
    fake_supabase.seed("storeops.app_users", [
        {"id": "au1", "org_id": ORG_A, "auth_id": UID["adminA"], "role": "admin", "is_active": True},
        {"id": "au2", "org_id": ORG_A, "auth_id": UID["repA"], "role": "sales_rep", "is_active": True},
        {"id": "au3", "org_id": ORG_B, "auth_id": UID["adminB"], "role": "admin", "is_active": True},
        {"id": "au4", "org_id": ORG_A, "auth_id": UID["both"], "role": "admin", "is_active": True},
        {"id": "au5", "org_id": ORG_B, "auth_id": UID["both"], "role": "admin", "is_active": True},
    ])
    fake_supabase.seed("storeops.roles", [
        {"id": "r1", "org_id": ORG_A, "name": "admin", "permissions": {"scope": "all"}},
        {"id": "r2", "org_id": ORG_A, "name": "sales_rep", "permissions": {"scope": "self"}},
        {"id": "r3", "org_id": ORG_B, "name": "admin", "permissions": {"scope": "all"}},
    ])
    monkeypatch.setattr("app.modules.core.router._uid_from_token",
                        lambda a: UID.get(_BY_TOKEN.get((a or "").strip(), ""), None))
    monkeypatch.setattr("app.modules.core.router.get_supabase", lambda: fake_supabase)
    return fake_supabase


def _get(client, who, key="landing", org=None):
    h = {"Authorization": HDR[who]}
    if org:
        h["x-active-org"] = org
    return client.get(f"/api/v1/core/ui-pref?key={key}", headers=h)


def _put(client, who, value, key="landing", org=None):
    h = {"Authorization": HDR[who]}
    if org:
        h["x-active-org"] = org
    return client.put("/api/v1/core/ui-pref", json={"key": key, "value": value}, headers=h)


# ── who may call at all ──────────────────────────────────────────────────────────────────────────
@pytest.mark.integration
def test_no_token_is_401(api_client, wired):
    assert api_client.get("/api/v1/core/ui-pref?key=landing").status_code == 401
    assert api_client.put("/api/v1/core/ui-pref",
                          json={"key": "landing", "value": {}}).status_code == 401


@pytest.mark.integration
def test_an_unknown_preference_key_is_refused_not_stored(api_client, wired):
    assert _get(api_client, "adminA", key="evil").status_code == 400
    assert _put(api_client, "adminA", {}, key="evil").status_code == 400
    # …and nothing was written under it.
    assert not [r for r in wired.rows("core.user_ui_pref") if r.get("pref_key") == "evil"]


# ── the default, before anything is saved ────────────────────────────────────────────────────────
@pytest.mark.integration
def test_nothing_saved_reads_as_todays_behaviour(api_client, wired):
    r = _get(api_client, "adminA")
    assert r.status_code == 200
    assert r.json() == {"key": "landing", "value": DEFAULT, "stored": False}


@pytest.mark.integration
def test_a_rep_gets_the_same_default_as_an_admin(api_client, wired):
    """No role gate: this decides only which of the tiles a person can ALREADY open their own
    landing draws. A rep refused here would land on a page they cannot configure."""
    assert _get(api_client, "repA").json()["value"] == DEFAULT


# ── a save, and who can see it ───────────────────────────────────────────────────────────────────
@pytest.mark.integration
def test_a_save_is_normalized_and_read_back(api_client, wired):
    r = _put(api_client, "adminA",
             {"hidden_modules": ["Finance", "Finance", 7, ""], "sidebar_pinned": False, "evil": 1})
    assert r.status_code == 200
    assert r.json()["value"] == {"hidden_modules": ["Finance"], "sidebar_pinned": False}
    back = _get(api_client, "adminA").json()
    assert back == {"key": "landing", "value": {"hidden_modules": ["Finance"], "sidebar_pinned": False},
                    "stored": True}


@pytest.mark.integration
def test_one_persons_choice_is_invisible_to_everyone_else(api_client, wired):
    _put(api_client, "adminA", {"hidden_modules": ["Finance"]})
    # another person, same tenant
    assert _get(api_client, "repA").json() == {"key": "landing", "value": DEFAULT, "stored": False}
    # an admin of the OTHER tenant
    assert _get(api_client, "adminB").json() == {"key": "landing", "value": DEFAULT, "stored": False}


@pytest.mark.integration
def test_one_login_in_two_tenants_keeps_a_choice_per_tenant(api_client, wired):
    """The module list differs per company, so the choice must too — a single per-user row would
    hide a module in one tenant because it was hidden in the other."""
    _put(api_client, "both", {"hidden_modules": ["Finance"]}, org=ORG_A)
    _put(api_client, "both", {"hidden_modules": ["Payroll & HR"]}, org=ORG_B)
    assert _get(api_client, "both", org=ORG_A).json()["value"]["hidden_modules"] == ["Finance"]
    assert _get(api_client, "both", org=ORG_B).json()["value"]["hidden_modules"] == ["Payroll & HR"]


@pytest.mark.integration
def test_a_second_save_replaces_the_choice(api_client, wired):
    _put(api_client, "adminA", {"hidden_modules": ["Finance"]})
    _put(api_client, "adminA", {"hidden_modules": ["Assets"]})
    assert _get(api_client, "adminA").json()["value"]["hidden_modules"] == ["Assets"]
    mine = [r for r in wired.rows("core.user_ui_pref")
            if r.get("user_id") == UID["adminA"] and r.get("org_id") == ORG_A]
    assert len(mine) == 1, mine


@pytest.mark.integration
def test_the_request_cannot_name_another_user_or_org(api_client, wired):
    """The ONLY inputs are the token and the acting membership. A caller that smuggles a user_id or
    an org_id — in the body or the query — must still write its OWN row and nothing else."""
    r = api_client.put("/api/v1/core/ui-pref?org_id=" + ORG_B + "&user_id=" + UID["repA"],
                       json={"key": "landing", "value": {"hidden_modules": ["Finance"]},
                             "user_id": UID["repA"], "org_id": ORG_B},
                       headers={"Authorization": HDR["adminA"]})
    assert r.status_code == 200
    rows = wired.rows("core.user_ui_pref")
    assert len(rows) == 1, rows
    assert rows[0]["user_id"] == UID["adminA"] and rows[0]["org_id"] == ORG_A
    assert _get(api_client, "repA").json()["stored"] is False


@pytest.mark.integration
def test_an_untrusted_active_org_cannot_reach_a_tenant_the_login_is_not_in(api_client, wired):
    """`x-active-org` is a hint, re-verified against the login's memberships on every request. An
    admin of tenant A naming tenant B falls back to their own membership rather than writing there."""
    _put(api_client, "adminA", {"hidden_modules": ["Finance"]}, org=ORG_B)
    rows = wired.rows("core.user_ui_pref")
    assert len(rows) == 1 and rows[0]["org_id"] == ORG_A, rows
    assert _get(api_client, "adminB").json()["stored"] is False


# ── the table not being there yet (migration 1139 unapplied) ─────────────────────────────────────
@pytest.mark.integration
def test_the_table_missing_reads_as_the_default_and_a_save_says_so(api_client, wired, monkeypatch):
    """The feature works before the migration is applied: the landing draws every tile, and a save
    REPORTS that it did not happen rather than pretending it did (§19.41)."""
    import app.modules.core.user_ui_pref as U

    def _boom(*_a, **_k):
        raise RuntimeError('relation "core.user_ui_pref" does not exist')

    monkeypatch.setattr(U, "read_pref", lambda *a, **k: {"value": U.default_for("landing"),
                                                         "stored": False})
    monkeypatch.setattr(U, "write_pref", _boom)
    assert _get(api_client, "adminA").json() == {"key": "landing", "value": DEFAULT, "stored": False}
    r = _put(api_client, "adminA", {"hidden_modules": ["Finance"]})
    assert r.status_code == 503
    assert "could not be saved" in r.json()["detail"]
    # …and the refusal names NO schema, table or database error. That is §19.36 / §19.38: the
    # boundary in `app/core/setup_notice.py` rewrites a customer-facing sentence that carries one,
    # which would take this sentence's useful half with it. The real text goes to the log.
    for internal in ("user_ui_pref", "relation", "core.", "does not exist"):
        assert internal not in r.json()["detail"], r.json()["detail"]


# ── viewing as an employee does not rewrite their settings ───────────────────────────────────────
@pytest.mark.integration
def test_viewing_as_an_employee_reads_their_landing_but_cannot_save_to_it(api_client, wired,
                                                                          monkeypatch):
    """Raised by the security pass on this PR. `_uid_from_token` resolves to the TARGET while an
    admin is impersonating — the one swap that makes the whole app render as them. That is right for
    the READ (an admin checking what a rep sees should see the rep's own landing) and wrong for the
    WRITE: an admin who unticks a module while viewing as somebody would silently change that
    person's saved choices, and they would have no idea why their app moved."""
    from app.core import impersonation

    # The rep's own saved choice, made by the rep.
    _put(api_client, "repA", {"hidden_modules": ["Finance"]})

    monkeypatch.setattr(impersonation, "is_impersonating", lambda: True)
    # The admin's token now resolves to the rep, exactly as the real swap does.
    monkeypatch.setattr("app.modules.core.router._uid_from_token",
                        lambda a: UID["repA"] if (a or "").strip() == HDR["adminA"]
                        else UID.get(_BY_TOKEN.get((a or "").strip(), "")))

    # READ: the admin sees what the rep sees.
    seen = api_client.get("/api/v1/core/ui-pref?key=landing",
                          headers={"Authorization": HDR["adminA"]})
    assert seen.status_code == 200
    assert seen.json()["value"]["hidden_modules"] == ["Finance"]

    # WRITE: refused, and the rep's row is untouched.
    r = api_client.put("/api/v1/core/ui-pref",
                       json={"key": "landing", "value": {"hidden_modules": []}},
                       headers={"Authorization": HDR["adminA"]})
    assert r.status_code == 503
    assert "viewing as another person" in r.json()["detail"]
    rows = [x for x in wired.rows("core.user_ui_pref") if x["user_id"] == UID["repA"]]
    assert len(rows) == 1 and rows[0]["value"]["hidden_modules"] == ["Finance"], rows
