"""Integration: a cron door with a second path still refuses a caller who carries nothing.

Index §CORE-68. Found by the house security pass on 2026-12-04, measured against production.

THE DEFECT, as it was reproduced on the live host (read-only, deliberately shaped to stop at the
pre-effect guard rather than spend a tenant's portal password):

    POST /api/v1/commcalc/data-sources/sweep/run-due?org_id=      ->  400 {"detail":"org_id required"}
    POST /api/v1/commcalc/email-sweep/run-due?org_id=  (control)  ->  403 {"detail":"forbidden"}

A 400 is the HANDLER speaking, so the request crossed the middleware with no token — these paths are
allowlisted public so the JWT-less scheduler can reach them (§CORE-48/50/59) — and entered the body,
where the no-secret branch called `require_org`, which checks only that an org id is NON-EMPTY and
authenticates nobody. Naming any org in the query string then ran that tenant's data-source sweep,
which signs into their carrier and vendor portals with their STORED passwords and returns the pull
results inline.

★ THE CLASS: verifying a credential is not the same as refusing without it. ★ `harness_public_
allowlist_lock.py` §H already proved every cron door VERIFIES the secret through the one home; it
never asked what the door does when the answer is no. The DB-free half of this fix is that lock's new
§I, which names any cron door that neither refuses nor can reach the caller.

WHAT ONLY THE WIRING CAN PROVE, and so is here:

  · the refusal happens through the REAL app, the real middleware and the real routing — the whole
    defect was that the middleware's auth requirement is deliberately absent on this path, so a
    source-level reading of the handler alone cannot tell you what a stranger gets;
  · the sweep NEVER RUNS: the refusal is raised before `sb()` is reached, proved by leaving the
    database unconfigured and asserting the status is the gate's and not a 500/503;
  · ★ NO CRON LOCKOUT ★ — the scheduler, which carries the house run secret and no token at all,
    still gets through; that is the half a careless fix breaks, and 37 pg_cron jobs depend on it;
  · ★ it holds for EVERY TENANT ★ (owner directive 2026-10-30) — a stranger naming any of three orgs
    is refused, and the refusal does not depend on which org was named;
  · and the SIBLINGS: the other cron doors on the same surface are asserted to refuse too, so this
    is the class and not the one route the pass happened to find.
"""
import pytest

#: Three tenants, because a feature that works for one is not finished (owner directive 2026-10-30).
ORGS = (
    "00000000-0000-0000-0000-000000000001",
    "ba084e25-adcf-4d4d-9cc5-d3728775513f",
    "c1d2e3f4-5a6b-7c8d-9e0f-112233445566",
)

#: The door the pass found.
SUBJECT = "/api/v1/commcalc/data-sources/sweep/run-due"

#: Its siblings on the same import surface — each already refused, and must keep refusing.
SIBLINGS = (
    "/api/v1/commcalc/email-sweep/run-due",
    "/api/v1/commcalc/ftp-sweep/run-due",
    "/api/v1/commcalc/dlar/sweep/run-due",
    "/api/v1/commcalc/b2b/sweep/run-due",
    "/api/v1/commcalc/epay/sweep/run-due",
    "/api/v1/commcalc/vip/sweep/run-due",
)

#: A refusal, not a crash and not a success. 400 is what the defect returned, so it is NOT here.
REFUSED = (401, 403)


def _post(api_client, path, org, *, secret=None):
    headers = {"X-Notify-Secret": secret} if secret is not None else {}
    return api_client.post(path, params={"org_id": org}, headers=headers)


# ── 1. the door is where the pass measured it ────────────────────────────────────────────────────
def test_the_door_is_registered_at_the_path_the_pass_probed(app_module):
    from app.core.path_redact import route_templates
    assert SUBJECT in set(route_templates(app_module))


def test_the_door_is_public_so_the_scheduler_can_reach_it(app_module):
    """The premise of the whole finding: the middleware does NOT authenticate this path.

    If this ever stops being true the defect becomes unreachable — but so does the scheduler, which
    would be an outage, so the fix must not be "make it private". Asserted so that a future change
    to the allowlist shows up here as a decision rather than as a silently redundant test.
    """
    from app.core import tenant_middleware as tm
    assert tm._is_public(SUBJECT, cron_paths=tm.cron_paths_for_app(app_module))


# ── 2. ★ THE DEFECT ★ — a stranger carrying nothing at all, on every tenant ──────────────────────
@pytest.mark.parametrize("org", ORGS)
def test_a_stranger_with_no_credential_at_all_is_refused(api_client, org):
    """Returned 400 "org_id required" (the handler) before this change, and ran the sweep when a
    real org id was supplied."""
    assert _post(api_client, SUBJECT, org).status_code in REFUSED


@pytest.mark.parametrize("org", ORGS)
def test_a_stranger_with_a_WRONG_secret_is_refused(api_client, org):
    assert _post(api_client, SUBJECT, org, secret="not-the-secret").status_code in REFUSED


@pytest.mark.parametrize("org", ORGS)
def test_a_stranger_with_an_EMPTY_secret_is_refused(api_client, org):
    """The empty header is its own case: a verifier that compares two empty strings says yes."""
    assert _post(api_client, SUBJECT, org, secret="").status_code in REFUSED


def test_the_refusal_does_not_depend_on_which_org_was_NAMED(api_client):
    """Org-scoping is not authentication. A stranger is refused for every org, including the house
    org that the handler's own parameter defaults to."""
    seen = {_post(api_client, SUBJECT, o).status_code for o in ORGS}
    assert seen <= set(REFUSED), seen


def test_a_stranger_is_AUTHENTICATED_before_the_request_is_VALIDATED(api_client):
    """★ Found by re-probing production after the fix landed. ★

    §CORE-68's first fix read

        if not cron:
            require_org(org_id)
            _require_import_admin(authorization, org_id)

    so a credential-less caller who named NO org still got `400 org_id required` — the handler
    answering a question about the request's SHAPE before asking who was making it. The access is
    closed either way, because any real org id reaches the gate, but two things were wrong with the
    order: a 400 tells a stranger their request was accepted into the body, and it left the finding
    unverifiable from outside without naming a real tenant, which would have spent a portal password.

    Authenticate, then validate. Asserted for the shapes a prober actually sends.
    """
    for params in ({"org_id": ""}, {}):
        r = api_client.post(SUBJECT, params=params)
        assert r.status_code in REFUSED, (params, r.status_code, r.text)
        assert r.status_code != 400, (params, r.text)


def test_the_sweep_never_runs_so_no_portal_password_is_spent(api_client):
    """The refusal is raised BEFORE the handler reaches the database or a browser.

    With no Supabase configured, a handler that got as far as `sb()` would raise and surface as 500
    or 503. A refusal status is therefore evidence that nothing downstream was touched — which is
    what "no credential was spent" means here.
    """
    assert _post(api_client, SUBJECT, ORGS[0]).status_code in REFUSED


# ── 3. the siblings — the class, not the instance ────────────────────────────────────────────────
@pytest.mark.parametrize("path", SIBLINGS)
@pytest.mark.parametrize("org", ORGS)
def test_every_sibling_cron_door_also_refuses_a_stranger(api_client, path, org):
    assert _post(api_client, path, org).status_code in REFUSED


# ── 4. ★ NO CRON LOCKOUT ★ — the scheduler still gets in ─────────────────────────────────────────
def test_the_scheduler_carrying_the_house_secret_is_NOT_refused(api_client, monkeypatch):
    """The half a careless fix breaks: 37 pg_cron jobs present this secret and no token.

    The secret is verified through its one home and NOTHING here is stubbed: the rotation secret
    `NOTIFY_RUN_SECRET_NEXT` is a documented second valid value that `run_secret._configured_secrets`
    reads from the environment on every call, so the real `hmac.compare_digest` runs against a real
    configured secret. Patching the verifier instead would prove only that a stub returns True.

    What is asserted is only that the request is not REFUSED; it may still fail downstream for want
    of a database, and that is a different question from whether it was let in.
    """
    monkeypatch.setenv("NOTIFY_RUN_SECRET_NEXT", "s3cr3t-for-this-test")
    from app.core.run_secret import verify_notify_secret
    assert verify_notify_secret("s3cr3t-for-this-test") is True, "the premise: the secret is live"
    assert verify_notify_secret("not-it") is False, "and only that value"
    r = _post(api_client, SUBJECT, ORGS[0], secret="s3cr3t-for-this-test")
    assert r.status_code not in REFUSED, r.text


def test_an_import_admin_asking_interactively_is_NOT_refused(api_client, monkeypatch, fake_supabase):
    """The branch's REASON for existing survives: a person on the Imports screen may still ask.

    They now have to be someone — the same right the screen's own Save has asked since 2026-08-06
    (§COMMCALC-96) — rather than merely supplying an org id.
    """
    monkeypatch.setattr("app.modules.commcalc.router.sb", lambda: fake_supabase, raising=False)
    monkeypatch.setattr("app.modules.commcalc.router.get_supabase", lambda: fake_supabase,
                        raising=False)
    monkeypatch.setattr("app.modules.core.router._uid_from_token",
                        lambda auth: ("uid-1" if (auth or "").strip() else None), raising=False)
    monkeypatch.setattr("app.modules.core.router._resolve_caller",
                        lambda _c, _u, active_org=None: {
                            "org_id": ORGS[0], "role": "admin", "super_admin": False,
                            "perms": {"settings": {"import_health": True}}},
                        raising=False)
    r = api_client.post(SUBJECT, params={"org_id": ORGS[0]},
                        headers={"Authorization": "Bearer t"})
    assert r.status_code not in REFUSED, r.text
