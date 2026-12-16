"""THE OPERATOR CONSOLE HAS A DOOR OF ITS OWN — the pure decisions (§CORE-93).

OWNER DIRECTIVE 2026-12-16: *"may be be built a super admin dashboard with its own login rather than
a part of main functioning platform and a link from there to log in to whichever tenant is required"*.

The console (owner directive 2026-09-05, index §22) already replaces the tenant chrome and already
carries the audited way into a tenant. What it never had is a DOOR: being signed into the tenant
application was enough to open it, so "its own login" was the one half of the separation that was
never built.

These tests are the pure half. They are written BEFORE the code (project standard 2026-10-28) and
every one of them fails until `operator.console_signin_decision` /
`operator.console_requirement_decision` exist.

★ THE PROPERTY THAT MATTERS MOST IS NO-LOCKOUT ★ — this is the owner's own account on a live
platform, and the requirement is access-cutting, so §default-off and §kill-switch below are the
first two things proved.
"""
from datetime import datetime, timedelta, timezone

import pytest

from app.modules.core import operator as OP

NOW = datetime(2026, 12, 16, 12, 0, 0, tzinfo=timezone.utc)
AUTHORITY = {"is_operator": True, "capabilities": ["tenant.enter"], "sources": ["registry"]}


def _session(*, minutes_left=30, ended=False):
    return {
        "id": "11111111-1111-4111-8111-111111111111",
        "actor_auth_id": "auth-1",
        "started_at": (NOW - timedelta(minutes=5)).isoformat(),
        "expires_at": (NOW + timedelta(minutes=minutes_left)).isoformat(),
        "ended_at": (NOW - timedelta(minutes=1)).isoformat() if ended else None,
    }


# ── §DEFAULT-OFF — nothing changes on the day this ships ────────────────────────────────────────
class TestTheRequirementIsOffByDefault:
    def test_the_default_policy_does_not_require_a_console_session(self):
        assert OP.POLICY_DEFAULTS["require_console_session"] is False

    def test_a_database_that_never_heard_of_this_feature_requires_nothing(self):
        # The no-lockout proof's first half: an absent policy row is POLICY_DEFAULTS, and
        # POLICY_DEFAULTS describes today's behaviour.
        d = OP.console_requirement_decision(policy=None, session=None, now=NOW)
        assert d["required"] is False
        assert d["allowed"] is True
        assert d["code"] == "not_required"

    @pytest.mark.parametrize("session", [None, _session(), _session(ended=True), {}, "garbage"])
    @pytest.mark.parametrize("failed", [True, False])
    def test_with_the_requirement_off_every_input_is_allowed(self, session, failed):
        d = OP.console_requirement_decision(policy={"require_console_session": False},
                                            session=session, session_lookup_failed=failed, now=NOW)
        assert d["allowed"] is True
        assert d["required"] is False


# ── §KILL-SWITCH — the owner can always get back in to turn it off ──────────────────────────────
class TestTheOwnerCanNeverBeLockedOut:
    POLICY = {"require_console_session": True}

    @pytest.mark.parametrize("path", [
        "/api/v1/core/operator/console/sign-in",   # the door itself
        "/api/v1/core/operator/console/session",   # asking whether a session is open
        "/api/v1/core/operator/policy",            # ★ THE KILL SWITCH ★
        "/api/v1/core/operator/me",                # the shell's identity bootstrap
        "/api/v1/core/me",
    ])
    def test_the_door_the_switch_and_identity_are_exempt(self, path):
        d = OP.console_requirement_decision(policy=self.POLICY, session=None, path=path, now=NOW)
        assert d["allowed"] is True, f"{path} must never be gated or the owner cannot turn this off"
        assert d["code"] == "exempt"

    def test_an_exempt_path_is_exempt_even_when_the_ledger_is_unreadable(self):
        d = OP.console_requirement_decision(policy=self.POLICY, session=None,
                                            path="/api/v1/core/operator/policy",
                                            session_lookup_failed=True, now=NOW)
        assert d["allowed"] is True

    def test_is_console_exempt_agrees_with_the_decision(self):
        assert OP.is_console_exempt("/api/v1/core/operator/policy") is True
        assert OP.is_console_exempt("/api/v1/core/operator/roster") is False


# ── §IT ACTUALLY BITES — with the switch on, no session means no console ────────────────────────
class TestWithTheSwitchOnTheDoorIsReal:
    POLICY = {"require_console_session": True}
    GATED = "/api/v1/core/operator/roster"

    def test_an_active_session_opens_the_console(self):
        d = OP.console_requirement_decision(policy=self.POLICY, session=_session(),
                                            path=self.GATED, now=NOW)
        assert d == {"required": True, "allowed": True, "code": "ok", "message": ""}

    @pytest.mark.parametrize("session,code", [
        (None, "console_session_required"),
        (_session(minutes_left=-1), "console_session_expired"),
        (_session(ended=True), "console_session_ended"),
    ])
    def test_no_open_session_is_refused_with_its_own_reason(self, session, code):
        d = OP.console_requirement_decision(policy=self.POLICY, session=session,
                                            path=self.GATED, now=NOW)
        assert d["required"] is True
        assert d["allowed"] is False
        assert d["code"] == code
        # Each state has its OWN sentence: one sentence covering several states with different
        # remedies is the §COMMCALC-74 defect.
        assert d["message"] and d["message"] != ""

    def test_the_three_refusals_do_not_share_a_sentence(self):
        msgs = {OP.console_requirement_decision(policy=self.POLICY, session=s, path=self.GATED,
                                                now=NOW)["message"]
                for s in (None, _session(minutes_left=-1), _session(ended=True))}
        assert len(msgs) == 3

    def test_an_unreadable_session_ledger_is_refused_not_waved_through(self):
        # FAIL-CLOSED: an unrecorded console sign-in is exactly what this setting exists to prevent.
        d = OP.console_requirement_decision(policy=self.POLICY, session=None, path=self.GATED,
                                            session_lookup_failed=True, now=NOW)
        assert d["allowed"] is False
        assert d["code"] == "console_ledger_unreadable"

    def test_an_unparseable_expiry_is_expired_never_active(self):
        s = dict(_session(), expires_at="not a timestamp")
        d = OP.console_requirement_decision(policy=self.POLICY, session=s, path=self.GATED, now=NOW)
        assert d["allowed"] is False


# ── §SIGN-IN — who may open a session, for how long, and how often they may try ─────────────────
class TestOpeningAConsoleSession:
    def test_an_operator_may_open_one(self):
        d = OP.console_signin_decision(authority=AUTHORITY, now=NOW)
        assert d["allowed"] is True
        assert d["code"] == "ok"

    def test_a_non_operator_may_not(self):
        d = OP.console_signin_decision(authority={"is_operator": False, "capabilities": []}, now=NOW)
        assert d["allowed"] is False
        assert d["code"] == "not_an_operator"

    def test_no_authority_at_all_may_not(self):
        assert OP.console_signin_decision(authority=None, now=NOW)["allowed"] is False

    def test_the_session_is_time_boxed_from_policy(self):
        d = OP.console_signin_decision(authority=AUTHORITY,
                                       policy={"console_session_minutes": 45}, now=NOW)
        assert d["minutes"] == 45
        assert d["expires_at"] == (NOW + timedelta(minutes=45)).isoformat()

    @pytest.mark.parametrize("asked,expected", [(1, 5), (10_000, 720), (0, 60), (-5, 60), ("x", 60)])
    def test_a_requested_length_is_clamped_to_the_band(self, asked, expected):
        # A console session can never be unbounded and can never be absurd, whatever is asked for.
        d = OP.console_signin_decision(authority=AUTHORITY, minutes=asked, now=NOW)
        assert d["minutes"] == expected

    def test_too_many_failed_attempts_refuses_the_door(self):
        # Security checklist item 4 (rate limiting) decided HERE, not in the route, so every caller
        # of the door inherits it.
        d = OP.console_signin_decision(authority=AUTHORITY, recent_failures=5, now=NOW)
        assert d["allowed"] is False
        assert d["code"] == "too_many_attempts"

    def test_the_attempt_ceiling_is_policy_not_a_literal(self):
        d = OP.console_signin_decision(authority=AUTHORITY, recent_failures=3,
                                       policy={"console_max_attempts": 3}, now=NOW)
        assert d["allowed"] is False
        d2 = OP.console_signin_decision(authority=AUTHORITY, recent_failures=3,
                                        policy={"console_max_attempts": 9}, now=NOW)
        assert d2["allowed"] is True

    def test_the_decision_never_carries_a_credential(self):
        # A password is verified by the I/O layer and never reaches, or returns from, the decision.
        d = OP.console_signin_decision(authority=AUTHORITY, now=NOW)
        blob = repr(d).lower()
        for needle in ("password", "secret", "token", "credential"):
            assert needle not in blob


# ── §POLICY — the new keys behave like every other key of this policy ───────────────────────────
class TestThePolicyKeysAreOrdinaryPolicyKeys:
    def test_garbage_falls_back_to_the_default_for_every_new_key(self):
        pol = OP.effective_policy({"require_console_session": "banana",
                                   "console_session_minutes": "many",
                                   "console_max_attempts": None})
        assert pol["require_console_session"] is False
        assert pol["console_session_minutes"] == OP.POLICY_DEFAULTS["console_session_minutes"]
        assert pol["console_max_attempts"] == OP.POLICY_DEFAULTS["console_max_attempts"]

    def test_a_string_boolean_is_read_like_the_other_boolean_keys(self):
        assert OP.effective_policy({"require_console_session": "true"})["require_console_session"] is True

    def test_the_session_length_is_clamped_into_its_band(self):
        assert OP.effective_policy({"console_session_minutes": 99999})["console_session_minutes"] == 720
        assert OP.effective_policy({"console_session_minutes": 1})["console_session_minutes"] == 5


# ── §PROOF — the server decides that a human re-authenticated, from claims it verified itself ───
class TestProvingTheHumanSignedInAgain:
    """The password never reaches the application server. The browser re-authenticates with the
    identity provider directly; the provider's own token then CARRIES the proof, and the server reads
    it from a token whose signature it has just had validated. `amr` ("authentication methods
    reference") names the method and the moment — and it survives a token REFRESH unchanged, which is
    exactly why a fresh `iat` on its own proves nothing."""

    def claims(self, *, method="password", age_seconds=10):
        at = int((NOW - timedelta(seconds=age_seconds)).timestamp())
        return {"iat": int(NOW.timestamp()), "amr": [{"method": method, "timestamp": at}]}

    def test_a_recent_password_authentication_is_proof(self):
        d = OP.console_proof_decision(claims=self.claims(), now=NOW)
        assert d["proved"] is True
        assert d["method"] == "password"

    def test_an_old_authentication_is_not_proof(self):
        # The operator signed in this morning and has been in the tenant app since: that is the very
        # state this door exists to refuse.
        d = OP.console_proof_decision(claims=self.claims(age_seconds=6 * 3600), now=NOW)
        assert d["proved"] is False
        assert d["code"] == "stale_authentication"

    def test_a_refreshed_token_is_not_proof(self):
        # A rotated refresh token mints a brand-new `iat` without anybody typing anything.
        c = {"iat": int(NOW.timestamp()), "amr": [{"method": "password",
                                                   "timestamp": int((NOW - timedelta(hours=9)).timestamp())}]}
        assert OP.console_proof_decision(claims=c, now=NOW)["proved"] is False

    @pytest.mark.parametrize("method", ["password", "otp", "mfa", "totp", "oauth"])
    def test_any_real_authentication_method_counts(self, method):
        assert OP.console_proof_decision(claims=self.claims(method=method), now=NOW)["proved"] is True

    @pytest.mark.parametrize("claims", [None, {}, "garbage", {"iat": 1}, {"amr": []},
                                        {"amr": "password"}, {"amr": [{"method": "password"}]}])
    def test_claims_that_do_not_say_are_refused_never_guessed(self, claims):
        # NOTHING DECLARED MEANS NOTHING IDENTIFIED. A token that cannot say when its human last
        # authenticated does not get the benefit of the doubt.
        d = OP.console_proof_decision(claims=claims, now=NOW)
        assert d["proved"] is False
        assert d["code"] in ("no_authentication_claim", "stale_authentication")

    def test_the_window_is_configurable_and_bounded(self):
        c = self.claims(age_seconds=400)
        assert OP.console_proof_decision(claims=c, now=NOW, max_age_seconds=600)["proved"] is True
        assert OP.console_proof_decision(claims=c, now=NOW, max_age_seconds=60)["proved"] is False
        # An absurd window cannot be ASKED FOR: it is clamped to CONSOLE_PROOF_MAX_SECONDS, so an
        # authentication older than that ceiling is refused however wide a window the caller requests.
        # A door with a one-day freshness window is not a door.
        old = self.claims(age_seconds=OP.CONSOLE_PROOF_MAX_SECONDS + 60)
        assert OP.console_proof_decision(claims=old, now=NOW, max_age_seconds=99999)["proved"] is False
        assert OP.CONSOLE_PROOF_MAX_SECONDS <= 900

    def test_a_future_timestamp_is_not_proof(self):
        c = self.claims(age_seconds=-3600)   # clock skew, or a forged claim
        assert OP.console_proof_decision(claims=c, now=NOW)["proved"] is False

    def test_the_decision_never_returns_the_claims_themselves(self):
        d = OP.console_proof_decision(claims=self.claims(), now=NOW)
        assert set(d) == {"proved", "code", "message", "method", "age_seconds"}
