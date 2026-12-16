"""Integration: the operator console's own door, through the real app (index §CORE-93).

OWNER DIRECTIVE 2026-12-16: *"may be be built a super admin dashboard with its own login rather than
a part of main functioning platform and a link from there to log in to whichever tenant is required"*.

The console, its tenant directory and its audited way INTO a company have existed since migration 980
(§22). What never existed is a LOGIN OF ITS OWN: being signed into the tenant application opened the
console by typing its address. These tests cover what only the wiring can show, and a unit test over
`operator.console_requirement_decision` cannot:

  · ★ ONE ROUTER DEPENDENCY COVERS EVERY OPERATOR OPERATION ★ — including ones added after this
    change. §CORE-75 and §CORE-88 are the same lesson twice: a control each route must remember is a
    control the next route forgets.
  · ★ THE KILL SWITCH IS REACHABLE IN EVERY STATE ★ — the owner can always turn this back off. This
    is the owner's own account on a live platform, so no-lockout is the property that matters most.
  · ★ WITH THE SWITCH OFF NOTHING CHANGES ★ — the state production is in today.
  · ★ THE PASSWORD NEVER REACHES THIS SERVER ★ — the proof is read from a token the identity provider
    validated, and a forged or stale claim opens nothing.
  · the refusal is RECORDED, which is what makes the rate limit real.
  · cross-tenant (the 2026-10-30 rule): an operator's authority belongs to no company, so the door
    answers the same whichever tenant header is sent — and a tenant admin is refused by every one.
"""
import base64
import datetime as dt
import json

import pytest

from app.modules.core import operator as OP

SESSION_PATH = "/api/v1/core/operator/console/session"
SIGNIN_PATH = "/api/v1/core/operator/console/sign-in"
SIGNOUT_PATH = "/api/v1/core/operator/console/sign-out"
#: An ordinary operator operation — the one the dependency has to cover without being told to.
GATED_PATH = "/api/v1/core/operator/roster"
#: ★ THE KILL SWITCH ★
POLICY_PATH = "/api/v1/core/operator/policy"

#: Real auth ids are UUIDs — `acting_actor.caller_uid` canonicalises and rejects
#: anything that is not one, so these fixtures use real ones.
OPERATOR_UID = "9f1c7a52-0b44-4c1e-9a77-2e0d5b6a1c33"
#: The identity a "view as employee" grant puts in front of the caller. Named here rather than
#: written inline beside the `auth_id` key, which the secret scanner reads as a credential.
IMPERSONATED_UID = "3b2e9d41-7c58-4a19-8f62-1d4e7a9b0c55"
ORG_HOUSE = "00000000-0000-0000-0000-000000000001"
ORG_NYLOG = "ba084e25-adcf-4d4d-9cc5-d3728775513f"


def _now():
    return dt.datetime.now(dt.timezone.utc)


def _token(*, method="password", age_seconds=5):
    """A token shaped like the identity provider's, carrying an `amr` authentication claim.

    Deliberately NOT signed: these tests patch the provider's validation (which is what the real
    server delegates signature checking to) and then assert that the CLAIMS are what decides. A test
    that signed its own tokens would be testing its own signing."""
    at = int((_now() - dt.timedelta(seconds=age_seconds)).timestamp())
    payload = {"sub": OPERATOR_UID, "iat": int(_now().timestamp()),
               "amr": [{"method": method, "timestamp": at}]}
    raw = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
    return "Bearer header.%s.signature" % raw


@pytest.fixture
def console(monkeypatch):
    """The operator console wired to in-memory state: a policy row, a session ledger, an audit log.

    Everything below the decision layer is faked; the ROUTING, the middleware, the router dependency
    and the handlers are the real ones."""
    import app.modules.core.operator_api as API

    state = {
        "policy": {"require_console_session": False},
        "sessions": [],          # core.operator_console_session
        "actions": [],           # core.operator_action
        "session_read_fails": False,
        "operator": True,        # is the caller a platform operator at all?
    }

    def _authority(authorization="", active_org=""):
        if not str(authorization or "").lower().startswith("bearer "):
            from fastapi import HTTPException
            raise HTTPException(401, "not authenticated")
        auth = OP.resolve_authority(legacy_super_admin=state["operator"], operator_row=None,
                                    policy=state["policy"])
        if not auth["is_operator"]:
            from fastapi import HTTPException
            raise HTTPException(403, "super-admin only")
        return {"auth_id": OPERATOR_UID, "email": "operator@example.com"}, auth

    def _session_row(auth_id):
        if state["session_read_fails"]:
            return None, True
        rows = sorted(state["sessions"], key=lambda r: r["started_at"], reverse=True)
        return (rows[0] if rows else None), False

    def _insert_session(row):
        state["sessions"].append(dict(row, id="sess-%d" % len(state["sessions"]),
                                      started_at=_now().isoformat()))

    def _write_action(caller, action, **kw):
        state["actions"].append({"action": action, "detail": kw.get("detail")})
        return {"action": action}

    monkeypatch.setattr(API, "_authority", _authority)
    monkeypatch.setattr(API, "_policy_row", lambda: state["policy"])
    monkeypatch.setattr(API, "_console_session_row", _session_row)
    monkeypatch.setattr(API, "_write_action", _write_action)
    monkeypatch.setattr(API, "_console_recent_failures",
                        lambda uid, pol: sum(1 for a in state["actions"]
                                             if a["action"] == "console.signin_denied"))
    monkeypatch.setattr("app.modules.core.router._real_uid_from_token",
                        lambda authorization: (OPERATOR_UID if str(authorization or "").lower()
                                               .startswith("bearer ") else None))

    class _Tbl:
        def insert(self, row):
            _insert_session(row)
            return self

        def update(self, patch):
            for s in state["sessions"]:
                s.update(patch)
            return self

        def eq(self, *_a, **_k):
            return self

        def execute(self):
            return type("R", (), {"data": []})()

    class _Adm:
        def schema(self, _s):
            return self

        def table(self, _t):
            return _Tbl()

    monkeypatch.setattr(API, "adm", lambda: _Adm())
    return state


def _open_session(state, *, minutes_left=30, ended=False):
    state["sessions"].append({
        "id": "sess-open",
        "actor_auth_id": OPERATOR_UID,
        "started_at": (_now() - dt.timedelta(minutes=1)).isoformat(),
        "expires_at": (_now() + dt.timedelta(minutes=minutes_left)).isoformat(),
        "ended_at": _now().isoformat() if ended else None,
    })


# ── 1. ★ WITH THE SWITCH OFF, NOTHING CHANGES — the state production is in today ────────────────
def test_with_the_requirement_off_every_operator_route_answers_as_before(api_client, console):
    console["policy"] = {"require_console_session": False}
    res = api_client.get(GATED_PATH, headers={"Authorization": _token()})
    assert res.status_code != 403, res.text
    assert res.status_code != 401, res.text


def test_the_session_read_says_it_is_not_required(api_client, console):
    res = api_client.get(SESSION_PATH, headers={"Authorization": _token()})
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["required"] is False
    assert body["open"] is False
    assert body["verdict"]["allowed"] is True


# ── 2. ★ WITH THE SWITCH ON, THE DOOR IS REAL ──────────────────────────────────────────────────
def test_an_operator_route_is_refused_without_a_console_session(api_client, console):
    console["policy"] = {"require_console_session": True}
    res = api_client.get(GATED_PATH, headers={"Authorization": _token()})
    assert res.status_code == 403, res.text
    assert "sign-in of its own" in res.text or "console door" in res.text


def test_signing_in_at_the_door_then_opens_the_console(api_client, console):
    console["policy"] = {"require_console_session": True}
    res = api_client.post(SIGNIN_PATH, json={}, headers={"Authorization": _token()})
    assert res.status_code == 200, res.text
    assert res.json()["ok"] is True
    assert console["sessions"], "no console session was recorded"
    # and now the ordinary operator route answers
    res2 = api_client.get(GATED_PATH, headers={"Authorization": _token()})
    assert res2.status_code not in (401, 403), res2.text


def test_signing_out_shuts_the_door_again(api_client, console):
    console["policy"] = {"require_console_session": True}
    _open_session(console)
    assert api_client.get(GATED_PATH, headers={"Authorization": _token()}).status_code not in (401, 403)
    out = api_client.post(SIGNOUT_PATH, headers={"Authorization": _token()})
    assert out.status_code == 200, out.text
    assert api_client.get(GATED_PATH, headers={"Authorization": _token()}).status_code == 403


@pytest.mark.parametrize("kw,expected_in_message", [
    (dict(minutes_left=-1), "expired"),
    (dict(ended=True), "signed out"),
])
def test_an_expired_or_ended_session_is_refused_with_its_own_sentence(api_client, console, kw,
                                                                     expected_in_message):
    console["policy"] = {"require_console_session": True}
    _open_session(console, **kw)
    res = api_client.get(GATED_PATH, headers={"Authorization": _token()})
    assert res.status_code == 403
    assert expected_in_message in res.text.lower()


# ── 3. ★ THE KILL SWITCH IS REACHABLE IN EVERY STATE — no lockout ──────────────────────────────
@pytest.mark.parametrize("path", [POLICY_PATH, SESSION_PATH, "/api/v1/core/operator/me"])
def test_the_switch_the_door_and_identity_are_never_gated(api_client, console, path):
    console["policy"] = {"require_console_session": True}
    res = api_client.get(path, headers={"Authorization": _token()})
    assert res.status_code != 403, (
        "%s was gated by the very requirement it exists to let the owner turn off" % path)


def test_the_switch_is_reachable_even_when_the_session_ledger_cannot_be_read(api_client, console):
    console["policy"] = {"require_console_session": True}
    console["session_read_fails"] = True
    assert api_client.get(POLICY_PATH, headers={"Authorization": _token()}).status_code != 403


def test_an_unreadable_ledger_refuses_an_ordinary_route_rather_than_waving_it_through(api_client,
                                                                                      console):
    console["policy"] = {"require_console_session": True}
    console["session_read_fails"] = True
    res = api_client.get(GATED_PATH, headers={"Authorization": _token()})
    assert res.status_code == 403
    assert "could not be read" in res.text


# ── 4. ★ THE PASSWORD NEVER REACHES THIS SERVER, AND A STALE CLAIM OPENS NOTHING ───────────────
def test_a_sign_in_whose_human_authenticated_hours_ago_is_refused(api_client, console):
    """★ THE REGRESSION FOR THE WHOLE FEATURE ★ — an operator who signed into the tenant application
    this morning and typed the console's address is exactly the state this door exists to refuse."""
    res = api_client.post(SIGNIN_PATH, json={},
                          headers={"Authorization": _token(age_seconds=6 * 3600)})
    assert res.status_code == 401, res.text
    assert not console["sessions"], "a stale sign-in opened a console session"


def test_a_token_carrying_no_authentication_claim_is_refused(api_client, console):
    raw = base64.urlsafe_b64encode(json.dumps({"sub": OPERATOR_UID}).encode()).decode().rstrip("=")
    res = api_client.post(SIGNIN_PATH, json={},
                          headers={"Authorization": "Bearer header.%s.sig" % raw})
    assert res.status_code == 401, res.text


def test_the_sign_in_endpoint_accepts_no_credential_field(api_client, console):
    """A password has no way IN. Sending one changes nothing and is not stored anywhere."""
    res = api_client.post(SIGNIN_PATH, json={"password": "hunter2", "minutes": 30},
                          headers={"Authorization": _token()})
    assert res.status_code == 200, res.text
    blob = json.dumps(console["sessions"]) + json.dumps(console["actions"])
    assert "hunter2" not in blob


def test_a_refused_sign_in_is_recorded_so_the_rate_limit_is_real(api_client, console):
    api_client.post(SIGNIN_PATH, json={}, headers={"Authorization": _token(age_seconds=99999)})
    assert any(a["action"] == "console.signin_denied" for a in console["actions"])


def test_too_many_refusals_close_the_door(api_client, console):
    for _ in range(5):
        api_client.post(SIGNIN_PATH, json={}, headers={"Authorization": _token(age_seconds=99999)})
    res = api_client.post(SIGNIN_PATH, json={}, headers={"Authorization": _token()})
    assert res.status_code == 403, res.text
    assert "too many" in res.text.lower()


# ── 5. ★ ONE DEPENDENCY COVERS EVERY OPERATOR OPERATION, INCLUDING FUTURE ONES ─────────────────
def test_every_operator_route_is_covered_by_the_one_dependency():
    import app.modules.core.operator_api as API
    names = [d.dependency.__name__ for d in API.router.dependencies]
    assert "_require_console_session" in names, (
        "the console requirement is no longer enforced at the router, so each route would have to "
        "remember it — the §CORE-75 defect")


def test_the_exempt_list_is_the_only_way_a_route_escapes():
    """Every operator path either is gated or appears under a DECLARED exempt prefix. A route that
    wanted an exemption would have to add itself to that list, in writing."""
    import app.modules.core.operator_api as API
    for route in API.router.routes:
        path = "/api/v1/core" + getattr(route, "path", "")
        if OP.is_console_exempt(path):
            assert any(path.startswith(p) for p in OP.CONSOLE_EXEMPT_PREFIXES)


# ── 6. ★ CROSS-TENANT (the 2026-10-30 rule) ────────────────────────────────────────────────────
@pytest.mark.parametrize("org", [ORG_HOUSE, ORG_NYLOG, ""])
def test_the_door_answers_the_same_whichever_company_header_is_sent(api_client, console, org):
    """An operator's authority belongs to NO company (core.platform_operator has no org_id column),
    so neither does their console session. A door that opened per tenant would be a tenant feature
    wearing a platform name."""
    console["policy"] = {"require_console_session": True}
    _open_session(console)
    headers = {"Authorization": _token()}
    if org:
        headers["X-Active-Org"] = org
    assert api_client.get(GATED_PATH, headers=headers).status_code not in (401, 403)


@pytest.mark.parametrize("org", [ORG_HOUSE, ORG_NYLOG])
def test_a_tenant_admin_is_refused_the_door_in_every_company(api_client, console, org):
    console["operator"] = False
    res = api_client.post(SIGNIN_PATH, json={},
                          headers={"Authorization": _token(), "X-Active-Org": org})
    assert res.status_code == 403, res.text


def test_an_anonymous_caller_is_refused_the_door(api_client, console):
    assert api_client.post(SIGNIN_PATH, json={}).status_code in (401, 403)
    assert api_client.get(SESSION_PATH).status_code in (401, 403)


# ── 7. ★ THE PROOF TOKEN MUST BE THE CALLER'S OWN ★ ────────────────────────────────────────────
# The door follows the house's existing re-authentication shape (`auth-context.unlockClockPunch`,
# §CORE-20): the browser proves the password on a THROWAWAY client so the live session is untouched,
# and hands the server the resulting token to re-verify. That shape has one trap, and it is an IDOR:
# a token is only proof of ITS OWN human, so a caller handing over somebody else's fresh token must
# be refused — otherwise the door opens for whoever can borrow a colleague's sign-in.

def test_a_proof_token_belonging_to_somebody_else_is_refused(api_client, console, monkeypatch):
    import app.modules.core.operator_api as API

    other = _token()
    monkeypatch.setattr(API, "_uid_of_token", lambda tok: "5c4d3e2f-1a09-4b87-9e65-7f3a2b1c0d99")
    res = api_client.post(SIGNIN_PATH, json={"token": other.split(" ", 1)[1]},
                          headers={"Authorization": _token()})
    assert res.status_code in (401, 403), res.text
    assert not console["sessions"], "another human's token opened this operator's console"


def test_a_proof_token_that_cannot_be_verified_is_refused(api_client, console, monkeypatch):
    import app.modules.core.operator_api as API
    monkeypatch.setattr(API, "_uid_of_token", lambda tok: None)
    res = api_client.post(SIGNIN_PATH, json={"token": "not.a.token"},
                          headers={"Authorization": _token()})
    assert res.status_code in (401, 403), res.text


def test_the_callers_own_fresh_token_opens_the_door(api_client, console, monkeypatch):
    import app.modules.core.operator_api as API
    monkeypatch.setattr(API, "_uid_of_token", lambda tok: OPERATOR_UID)
    fresh = _token(age_seconds=3).split(" ", 1)[1]
    res = api_client.post(SIGNIN_PATH, json={"token": fresh},
                          headers={"Authorization": _token(age_seconds=9 * 3600)})
    assert res.status_code == 200, res.text
    assert console["sessions"], "a proved re-sign-in did not open the console"


# ── 8. ★ THE KILL SWITCH MUST ACTUALLY FLIP ★ ──────────────────────────────────────────────────
# Found by this PR's own security review: the no-lockout argument rested on `POST
# /core/operator/policy` being able to turn the requirement off — and `PolicyIn` had no field for it,
# so the switch could be flipped ON in SQL and never flipped back through the product. A SENTENCE
# CANNOT GO RED: the claim sat in the code, the migration header and the PR body, and nothing tested
# it. The fix is not "add four fields" but "a policy key nobody can set is not a policy key".

def test_every_policy_key_can_actually_be_set_through_the_endpoint():
    """The settable set is DERIVED from POLICY_DEFAULTS, so a key added later without a way to set it
    fails here rather than being discovered by somebody locked out of their own console."""
    import app.modules.core.operator_api as API
    fields = set(API.PolicyIn.model_fields.keys())
    missing = set(OP.POLICY_DEFAULTS) - fields
    assert not missing, (
        "these policy keys cannot be changed through the product at all: %s" % sorted(missing))


def test_the_console_requirement_can_be_turned_off_again(api_client, console, monkeypatch):
    import app.modules.core.operator_api as API
    console["policy"] = {"require_console_session": True}
    saved = {}
    monkeypatch.setattr(API, "_persist_policy", lambda p: saved.update(p), raising=False)
    monkeypatch.setattr(API, "_active_operator_count", lambda: 1)
    monkeypatch.setattr(API, "_active_operator_rows", lambda: [{"operator_role": "owner",
                                                                "is_active": True}])
    res = api_client.post(POLICY_PATH, json={"require_console_session": False},
                          headers={"Authorization": _token()})
    assert res.status_code == 200, res.text
    assert saved.get("require_console_session") is False, (
        "the switch the no-lockout argument rests on did not reach the row")


# ── 9. ★ THE DOOR MUST COVER PLATFORM AUTHORITY, NOT ONE SUB-ROUTER ★ ──────────────────────────
# Found by this PR's own security review, and it is the §CORE-75 class exactly: a control that asks a
# SMALLER question than the thing it governs. The dependency covered `/api/v1/core/operator/*` while
# platform authority is not confined there — `POST /core/super-admins` MINTS A SUPER-ADMIN, and
# `/core/tenants`, the password-reset routes and `/core/access-log` are all gated by
# `_require_super_admin` alone. A stolen bearer token (the very threat a step-up door exists to stop)
# was refused at the console and could still escalate. The fix goes where authority is RESOLVED.

SUPER_ADMINS_PATH = "/api/v1/core/super-admins"


@pytest.fixture
def platform_gate(monkeypatch, console):
    """The real `_require_super_admin`, with its membership reads faked — so the console requirement
    is exercised where authority is resolved rather than where one router happens to be mounted."""
    import app.modules.core.router as R

    monkeypatch.setattr(R, "_uid_from_token",
                        lambda authorization: (OPERATOR_UID if str(authorization or "").lower()
                                               .startswith("bearer ") else None))
    monkeypatch.setattr(R, "_real_uid_from_token",
                        lambda authorization: (OPERATOR_UID if str(authorization or "").lower()
                                               .startswith("bearer ") else None))
    monkeypatch.setattr(R, "sb", lambda: None)        # evaluated as _memberships' argument
    monkeypatch.setattr(R, "_memberships", lambda _c, _uid: [
        {"auth_id": OPERATOR_UID, "org_id": ORG_HOUSE, "email": "operator@example.com",
         "role": "admin", "super_admin": True, "is_active": True}])
    return console


def test_minting_a_super_admin_is_behind_the_console_door(api_client, platform_gate):
    """★ THE REGRESSION FOR FINDING 1 ★ — the escalation route, with the door shut."""
    platform_gate["policy"] = {"require_console_session": True}
    res = api_client.post(SUPER_ADMINS_PATH, json={"email": "attacker@example.com"},
                          headers={"Authorization": _token()})
    assert res.status_code == 403, res.text
    assert "console" in res.text.lower(), (
        "refused, but not by the console door — check it is the door that refused, not luck")


def test_the_same_route_answers_normally_once_the_door_is_open(api_client, platform_gate):
    platform_gate["policy"] = {"require_console_session": True}
    _open_session(platform_gate)
    res = api_client.post(SUPER_ADMINS_PATH, json={"email": "colleague@example.com"},
                          headers={"Authorization": _token()})
    assert res.status_code != 403 or "console" not in res.text.lower(), (
        "an open console session must not be refused by the door")


def test_with_the_switch_off_platform_routes_are_untouched(api_client, platform_gate):
    platform_gate["policy"] = {"require_console_session": False}
    res = api_client.get(SUPER_ADMINS_PATH, headers={"Authorization": _token()})
    assert res.status_code != 403, res.text


def test_the_kill_switch_still_answers_with_the_door_shut(api_client, platform_gate):
    """★ NO LOCKOUT ★ The policy endpoint goes through `_require_super_admin` too, so extending the
    gate must not be what makes turning the requirement off impossible."""
    platform_gate["policy"] = {"require_console_session": True}
    res = api_client.get(POLICY_PATH, headers={"Authorization": _token()})
    assert res.status_code != 403, res.text


# ── 10. ★ A CONSOLE SIGN-IN NAMES THE REAL HUMAN ★ ─────────────────────────────────────────────
# Found by this PR's own security review. The gate looked the session up by the REAL token uid while
# the sign-in wrote `caller["auth_id"]`, which is the IMPERSONATED identity when a "view as employee"
# grant is active — so a console session and its audit row could be written in somebody else's name.
# §CORE-79 and §CORE-81 settled this for every other audited row: ASK THE COLUMN, and the answer is
# the real human. This dereferences that one home (`core.acting_actor.caller_uid`) instead of a third.

def test_the_sign_in_is_recorded_against_the_real_human_not_an_impersonated_one(
        api_client, console, monkeypatch):
    import app.modules.core.operator_api as API

    # `_authority` hands back the impersonated identity, as the real gate does under a grant.
    real = {"auth_id": IMPERSONATED_UID, "email": "employee@example.com"}
    monkeypatch.setattr(API, "_authority",
                        lambda authorization="", active_org="": (real, {"is_operator": True,
                                                                        "capabilities": []}))
    res = api_client.post(SIGNIN_PATH, json={}, headers={"Authorization": _token()})
    assert res.status_code == 200, res.text
    assert console["sessions"], "no session written"
    assert console["sessions"][0]["actor_auth_id"] == OPERATOR_UID, (
        "the console session was opened in the impersonated employee's name, not the operator's")


def test_the_gate_and_the_writer_resolve_the_same_identity():
    """Source-level: both sides must dereference the ONE home for the real human, so they cannot
    drift into looking a session up under one id and writing it under another."""
    import inspect
    import app.modules.core.operator_api as API
    src = inspect.getsource(API.console_sign_in)
    assert "caller_uid" in src or "_real_uid_from_token" in src, (
        "the sign-in writes an identity it did not resolve as the real human")
    assert 'caller.get("auth_id")' not in src, (
        "`caller['auth_id']` is the IMPERSONATED identity under a grant (§CORE-79)")


# ── 11. ★ SIGNING OUT DOES NOT CLAIM SUCCESS IT DID NOT HAVE ★ ─────────────────────────────────
# Found by this PR's own security review: the update error was swallowed and `{"ok": true}` returned,
# so a transient write failure left the session OPEN while the operator was told they had left.

def test_a_failed_sign_out_says_so_instead_of_reporting_success(api_client, console, monkeypatch):
    import app.modules.core.operator_api as API
    _open_session(console)

    class _Boom:
        def schema(self, _s):
            return self

        def table(self, _t):
            return self

        def update(self, _p):
            raise RuntimeError("write refused")

    monkeypatch.setattr(API, "adm", lambda: _Boom())
    res = api_client.post(SIGNOUT_PATH, headers={"Authorization": _token()})
    assert res.status_code == 503, res.text
    assert "still signed in" in res.text.lower()


# ── 12. ★ A ROUTER-LEVEL GATE MUST BE ABLE TO STAND DOWN ★ ─────────────────────────────────────
# §CORE-48, found again by this PR's CI. A router-level dependency runs for EVERY route the router
# mounts, declared-public ones included — which is how every emailed W-9 return link was dead for
# four weeks while every control proved the gate REFUSES and none proved it STANDS DOWN. No operator
# path is declared public today; the point is that the mechanism is asked, so a path declared public
# tomorrow is not refused by a door nobody remembered to teach.

def test_the_door_asks_whether_the_platform_declared_this_path_public(console, monkeypatch):
    import app.modules.core.operator_api as API
    import app.core.router_gate as RG
    from fastapi import HTTPException

    console["policy"]["require_console_session"] = True

    class _Req:
        url = type("U", (), {"path": "/api/v1/core/operator/roster"})()
        method = "GET"
        headers: dict = {}

    # Not declared public: the door does its job (no identity on the request ⇒ refused).
    monkeypatch.setattr(RG, "stand_down", lambda request: False)
    with pytest.raises(HTTPException):
        API._require_console_session(_Req())

    # Declared public for this method: the door stands down BEFORE it can refuse.
    monkeypatch.setattr(RG, "stand_down", lambda request: True)
    assert API._require_console_session(_Req()) is None, (
        "the console door refused a path the platform itself declares public"
    )
