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

OPERATOR_UID = "auth-operator-1"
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
    monkeypatch.setattr(API, "_uid_of_token", lambda tok: "auth-somebody-else")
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
