"""Integration: every screen on the commcalc IMPORT SURFACE asks what the caller may do.

Index §COMMCALC-95. Owner, 2026-12-03, in reply to being told that this module's RBAC was enforced
in the browser only: *"Fix it"*.

WHAT ONLY THE WIRING CAN PROVE, and why each claim is here rather than in the DB-free lock
(`harness_commcalc_import_authority.py`, which measures the SOURCE):

  · the READ is refused through the real app, with the real middleware and the real routing — the
    defect was that a signed-in member could `curl` the GET beside a gated Save and read the mailbox
    address, the IMAP/FTP host, the portal URL and the filename rules;
  · the decision is the REAL one: `can_edit_setting` is not patched here, so what is asserted is the
    product's own precedence (super-admin, then the explicit per-role grant or deny, then scope);
  · ★ an explicit DENY beats the role ★ — the rep_surface lesson (§CORE-33.6): a grant is a ceiling,
    never a floor, and an admin whose role denies `import_health` is refused;
  · ★ it holds for EVERY TENANT ★ (owner directive 2026-10-30) — the same six claims are asserted
    against three orgs, and one tenant's grant never answers another tenant's request;
  · an unresolvable membership store is a 503, never a silent allow (the fail-closed posture of
    finding H3, 2026-08-06);
  · and ★ NO LOCKOUT ★: a member who holds the right still gets their own config back.
"""
import pytest

#: Three tenants, because a feature that works for one is not finished (owner directive 2026-10-30).
ORGS = {
    "house": "00000000-0000-0000-0000-000000000001",
    "second": "ba084e25-adcf-4d4d-9cc5-d3728775513f",
    "third": "c1d2e3f4-5a6b-7c8d-9e0f-112233445566",
}

#: The surface's READ screens — the half that asked nobody until this change. Each is a GET whose
#: sibling PUT has asked `_require_import_admin` since 2026-08-06.
READS = [
    "/api/v1/commcalc/email-sweep/config",
    "/api/v1/commcalc/ftp-sweep/config",
    "/api/v1/commcalc/dlar/sweep/config",
    "/api/v1/commcalc/b2b/sweep/config",
    "/api/v1/commcalc/epay/sweep/config",
    "/api/v1/commcalc/vip/sweep/config",
    "/api/v1/commcalc/data-sources",
]

GATE = "app.modules.core.router"


def _caller(org, *, role="employee", perms=None, super_admin=False):
    return {"org_id": org, "role": role, "super_admin": super_admin, "perms": perms or {}}


@pytest.fixture
def as_caller(monkeypatch, fake_supabase):
    """Resolve any bearer token to the caller we name — the REAL gate then decides.

    Only the two steps that need a database are replaced (which login the token is, and which
    membership row it has). `_can_edit_setting` is deliberately left alone: the point of this file is
    that the product's own precedence refuses the read, not that a stub does.
    """
    def _install(caller, *, store_errors=False):
        # The gate hands `_resolve_caller` a client, so `sb()` must not be the thing that fails:
        # on a bare test environment it raises "supabase_key is required", the gate's own
        # fail-closed `except` turns that into 503, and every refusal test would pass for the WRONG
        # reason — a 503 proves nothing about whether the right was checked.
        monkeypatch.setattr("app.modules.commcalc.router.sb", lambda: fake_supabase, raising=False)
        monkeypatch.setattr("app.modules.commcalc.router.get_supabase", lambda: fake_supabase,
                            raising=False)
        monkeypatch.setattr(f"{GATE}._uid_from_token",
                            lambda auth: ("uid-1" if (auth or "").strip() else None), raising=False)

        def _resolve(_client, _uid, active_org=None):
            if store_errors:
                raise RuntimeError("membership store down")
            return caller
        monkeypatch.setattr(f"{GATE}._resolve_caller", _resolve, raising=False)
    return _install


def _get(api_client, path, org, token="Bearer t"):
    headers = {"Authorization": token} if token else {}
    return api_client.get(path, params={"org_id": org}, headers=headers)


# ── 1. the routes are registered where the screens call them ─────────────────────────────────────
@pytest.mark.parametrize("path", READS)
def test_each_read_screen_is_registered_at_its_documented_path(app_module, path):
    from app.core.path_redact import route_templates
    assert path in set(route_templates(app_module))


# ── 2. the reported defect: a signed-in member with no right is refused, on every tenant ─────────
@pytest.mark.parametrize("tenant", sorted(ORGS))
@pytest.mark.parametrize("path", READS)
def test_a_member_without_the_right_cannot_read_the_connection(api_client, as_caller, tenant, path):
    """★ THE DEFECT ★ — this returned 200 and the mailbox/host/portal rules with it."""
    as_caller(_caller(ORGS[tenant]))
    assert _get(api_client, path, ORGS[tenant]).status_code == 403


@pytest.mark.parametrize("path", READS)
def test_a_stranger_carrying_no_token_is_refused(api_client, as_caller, path):
    as_caller(_caller(ORGS["house"]))
    assert _get(api_client, path, ORGS["house"], token="").status_code == 401


@pytest.mark.parametrize("tenant", sorted(ORGS))
def test_an_admin_whose_role_DENIES_the_setting_is_refused(api_client, as_caller, tenant):
    """A grant is a CEILING, never a floor (§CORE-33.6). The explicit deny beats the admin role."""
    as_caller(_caller(ORGS[tenant], role="admin", perms={"scope": "all",
                                                         "settings": {"import_health": False}}))
    assert _get(api_client, READS[0], ORGS[tenant]).status_code == 403


# ── 3. ★ NO LOCKOUT ★ — everyone who may see it still sees it, on every tenant ───────────────────
@pytest.mark.parametrize("tenant", sorted(ORGS))
@pytest.mark.parametrize("path", READS)
def test_a_member_holding_the_right_is_let_through(api_client, as_caller, tenant, path):
    as_caller(_caller(ORGS[tenant], perms={"settings": {"import_health": True}}))
    assert _get(api_client, path, ORGS[tenant]).status_code not in (401, 403)


@pytest.mark.parametrize("tenant", sorted(ORGS))
def test_a_full_scope_admin_and_a_super_admin_are_let_through(api_client, as_caller, tenant):
    as_caller(_caller(ORGS[tenant], role="admin", perms={"scope": "all"}))
    assert _get(api_client, READS[0], ORGS[tenant]).status_code not in (401, 403)
    as_caller(_caller(ORGS[tenant], super_admin=True))
    assert _get(api_client, READS[0], ORGS[tenant]).status_code not in (401, 403)


# ── 4. one tenant's grant never answers another tenant's request ─────────────────────────────────
@pytest.mark.parametrize("path", READS)
def test_a_grant_in_one_tenant_does_not_unlock_another_tenants_connection(api_client, as_caller, path):
    """The caller holds `import_health` in the SECOND tenant and asks for the HOUSE org's config.

    Asserted as "not 200": whichever layer answers — the tenant middleware's org rewrite or the
    gate — the one thing that must never happen is this tenant's connection being served to a login
    whose only grant lives in another. This is the claim the 2026-10-30 directive requires of every
    tenant-scoped read.
    """
    as_caller(_caller(ORGS["second"], perms={"settings": {"import_health": True}}))
    assert _get(api_client, path, ORGS["house"]).status_code != 200


# ── 5. fail-closed: "can't tell" is never a yes ──────────────────────────────────────────────────
def test_an_unreadable_membership_store_is_a_503_not_an_allow(api_client, as_caller):
    as_caller(_caller(ORGS["house"], super_admin=True), store_errors=True)
    assert _get(api_client, READS[0], ORGS["house"]).status_code == 503


# ── 6. the cron entrypoints keep their own principal (§CORE-59) ──────────────────────────────────
def test_the_nightly_sweep_entrypoint_was_not_given_a_user_gate(api_client, as_caller):
    """Gating a pg_cron entrypoint on a person's right would stop the sweep for every tenant.

    The run secret is the principal there, so a tokenless POST must NOT be refused with the
    settings gate's 401/403 — it is answered by the sweep's own secret check.
    """
    as_caller(_caller(ORGS["house"]))
    res = api_client.post("/api/v1/commcalc/email-sweep/run-due",
                          params={"org_id": ORGS["house"]}, json={})
    # It IS refused — by the run secret's own check ({"detail": "forbidden"}), which is the right
    # principal for a pg_cron caller. What must never appear is the SETTINGS gate's refusal, which
    # would mean a person's right had been put in front of every tenant's nightly sweep (§CORE-59).
    assert "import connections" not in res.text, res.text


# ── 7. ★ NO LOCKOUT for a MULTI-TENANT operator ★ — the hazard of the tenant test above ──────────
# The tenant test refuses a caller whose resolved membership is not the org being asked about. That
# would be a LOCKOUT if the membership were resolved as the login's DEFAULT tenant, because an
# operator who runs two companies would be refused on the one that is not their default — the exact
# "a security fix takes a screen away" failure the house weighs equally with the leak. The gate
# therefore resolves `active_org=org_id`, and these two tests are the proof, run through the REAL
# `_resolve_caller` over real membership rows rather than a stubbed caller.
MULTI_UID = "uid-two-companies"


@pytest.fixture
def two_company_login(monkeypatch, fake_supabase):
    monkeypatch.setattr(f"{GATE}._uid_from_token",
                        lambda auth: (MULTI_UID if (auth or "").strip() else None), raising=False)
    monkeypatch.setattr("app.modules.commcalc.router.sb", lambda: fake_supabase, raising=False)
    monkeypatch.setattr("app.modules.commcalc.router.get_supabase", lambda: fake_supabase,
                        raising=False)
    fake_supabase.seed("storeops.app_users", [
        # The DEFAULT tenant is the house org, and the right is NOT granted there.
        {"auth_id": MULTI_UID, "org_id": ORGS["house"], "role": "viewer",
         "is_default_org": True, "created_at": "2026-01-01", "super_admin": False},
        # The second tenant is where this operator is the one who runs the imports.
        {"auth_id": MULTI_UID, "org_id": ORGS["second"], "role": "import_operator",
         "is_default_org": False, "created_at": "2026-02-01", "super_admin": False},
    ])
    fake_supabase.seed("storeops.roles", [
        {"org_id": ORGS["house"], "name": "viewer", "permissions": {}},
        {"org_id": ORGS["second"], "name": "import_operator",
         "permissions": {"settings": {"import_health": True}}},
    ])
    return fake_supabase


def test_a_two_company_operator_is_let_through_on_the_company_they_run(api_client, two_company_login):
    """★ NO LOCKOUT ★ — and it fails if the gate resolves the DEFAULT membership instead of this one."""
    assert _get(api_client, READS[0], ORGS["second"]).status_code not in (401, 403)


def test_the_same_login_is_refused_on_the_company_where_it_holds_nothing(api_client, two_company_login):
    assert _get(api_client, READS[0], ORGS["house"]).status_code == 403


def test_the_same_login_is_refused_on_a_company_it_does_not_belong_to(api_client, two_company_login):
    """The leak the tenant test closes: `?org_id=` naming a tenant this login has no row in."""
    assert _get(api_client, READS[0], ORGS["third"]).status_code == 403
