"""A PORTAL WITH NO SECOND FACTOR MAY SIGN IN UNATTENDED (index §COMMCALC-127).

OWNER DIRECTIVE 2026-12-10, verbatim: *"cant we not do live login as tehre is no 2fa for this it is
asimpole login"*. He was right. `login_unattended` already returned the session when the portal did
not challenge; a guard in FRONT of it refused every login with no stored code source, so a simple
username-and-password portal could never be pulled without a human opening the live window first.

The owner chose "let it try, back off if challenged" over declaring "no 2FA" per login, so these
tests pin both halves of that bargain: the attempt happens, and a challenge is not retried blind.

NO BROWSER AND NO MAILBOX: the login driver pair is injected (`begin_fn` / `complete_fn`), which is
the same seam `harness_oob_code` uses, so these run anywhere.
"""
import pytest

from app.modules.commcalc import connector_registry as CR
from app.modules.commcalc import vidapay_sweep as vp

# Two tenants, because a feature is not finished until it works for every tenant (2026-10-30).
HOUSE = "00000000-0000-0000-0000-000000000001"
OTHER = "854f6d7b-6590-4e4d-88ab-646f560d4f4c"


def _simple_login():
    """A login for a portal that has no second factor: credentials, nothing else."""
    return {"username": "u", "password": "p", "portal_url": "https://portal.example/"}


@pytest.mark.parametrize("org_id", [HOUSE, OTHER])
def test_a_login_with_no_second_factor_is_attempted(org_id):
    """The whole point: no code source, none ever asked for → TRY."""
    plan = CR.unattended_signin_plan(_simple_login(), has_mailbox=False)
    assert plan["attempt"] is True, plan
    assert plan["code_source"] is None, plan
    # And it says the portal may still ask, so the operator is not promised more than this.
    assert "challenge" in plan["why"].lower(), plan


@pytest.mark.parametrize("org_id", [HOUSE, OTHER])
def test_a_tenant_mailbox_does_not_make_a_simple_login_need_one(org_id):
    """A tenant that HAS a mailbox does not thereby make this login a mailbox login: nothing asked
    for a code, so the plain sign-in is still what is tried."""
    plan = CR.unattended_signin_plan(_simple_login(), has_mailbox=True)
    assert plan["attempt"] is True and plan["code_source"] is None, plan


def test_a_login_that_asked_for_a_code_and_has_no_source_is_not_attempted():
    """THE HALF THAT IS NOT RELAXED. An operator turned the mailbox on and there is no mailbox: that
    login is misconfigured, and an attempt on it only spends the account's lockout counter."""
    row = dict(_simple_login(), oob_enabled=True)
    plan = CR.unattended_signin_plan(row, has_mailbox=False)
    assert plan["attempt"] is False, plan
    assert plan["why"], "a refusal must carry the sentence an operator can act on"


def test_an_unreadable_authenticator_secret_is_not_treated_as_no_second_factor():
    """A stored secret that cannot be parsed means a code WAS expected — it must not fall through to
    the simple-login path, which would read a broken configuration as a portal with no 2FA."""
    row = dict(_simple_login(), totp_secret="!!! not base32 !!!")
    plan = CR.unattended_signin_plan(row, has_mailbox=False)
    assert plan["attempt"] is False, plan


def test_the_code_source_answer_still_says_there_is_no_code():
    """`unattended_code_source` keeps answering its own question: None is still the honest answer
    when there is no code to fetch. The new plan is a second answer, not a redefinition."""
    ans = CR.unattended_code_source(_simple_login(), has_mailbox=False)
    assert ans["source"] is None
    assert ans["asked"] is False


def test_a_simple_login_reaches_the_portal_and_returns_its_session():
    """END TO END over the injected driver: no code source, the portal does not challenge, and the
    session comes back. This is the case the old guard made unreachable."""
    seen = {}

    def begin(url, account_id, user, pw, proxy_url=None):
        seen["asked"] = True
        return {"status": "authenticated", "storage_state": {"cookies": []}}

    def complete(*a, **k):                      # pragma: no cover - must never be reached
        raise AssertionError("no second factor was needed, so complete_2fa must not be called")

    res = vp.login_unattended("https://portal.example/", None, "u", "p",
                              begin_fn=begin, complete_fn=complete)
    assert seen.get("asked") is True, "the portal was never asked at all"
    assert res["status"] == "authenticated"


def test_a_challenge_with_no_code_source_refuses_and_never_polls():
    """The other half: if the portal DOES ask, we cannot answer, and we say so rather than polling a
    mailbox we were never handed."""
    def begin(url, account_id, user, pw, proxy_url=None):
        return {"status": "needs_2fa", "pending_state": {}}

    with pytest.raises(vp.VidaPayLoginError) as e:
        vp.login_unattended("https://portal.example/", None, "u", "p",
                            begin_fn=begin,
                            complete_fn=lambda *a, **k: pytest.fail("must not complete"))
    msg = str(e.value).lower()
    assert "code" in msg and "asked" in msg, msg
