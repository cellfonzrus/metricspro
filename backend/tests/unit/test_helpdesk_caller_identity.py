"""Unit: the pure rule behind "whose helpdesk ticket is this" (index §CORE-77).

The DB-free proof lives in `harness_helpdesk_ticket_identity.py` (the house convention for pure
logic, and the one CI runs as a gate). This file is the pytest mirror the project's TDD rule asks
for, and it is deliberately NOT a second copy of the rule: it imports the same one home.
"""
import pytest

from app.modules.helpdesk import caller as who

REP = {"email": "Rep.One@Example.Test", "role": "sales_rep"}
MGR = {"email": "mgr@example.test", "role": "dm"}
OWN = {"requester_email": "rep.one@example.test"}
THEIRS = {"requester_email": "colleague@example.test"}


@pytest.fixture
def rep():
    return who.ticket_identity(REP, True, asked_agent=False)


@pytest.fixture
def rep_lying():
    return who.ticket_identity(REP, True, asked_agent=True)


@pytest.fixture
def mgr():
    return who.ticket_identity(MGR, False, asked_agent=True)


def test_a_confined_caller_cannot_claim_agent(rep_lying):
    assert rep_lying["authority"] is False
    assert rep_lying["is_agent"] is False


def test_an_email_is_compared_in_one_case(rep):
    assert rep["email"] == "rep.one@example.test"
    assert who.owns(rep, OWN) is True


def test_a_rep_does_not_own_a_colleagues_ticket(rep, rep_lying):
    assert who.owns(rep, THEIRS) is False
    assert who.may_reach(rep, THEIRS) is False
    assert who.may_reach(rep_lying, THEIRS) is False


def test_the_bound_ignores_the_clients_word(rep):
    assert who.requester_bound(rep, "colleague@example.test") == "rep.one@example.test"
    assert who.requester_bound(rep, "") == "rep.one@example.test"


def test_a_new_ticket_is_filed_under_the_callers_own_address(rep, mgr):
    assert who.requester_stamp(rep, "colleague@example.test") == "rep.one@example.test"
    # an agent may raise one on somebody's behalf
    assert who.requester_stamp(mgr, "colleague@example.test") == "colleague@example.test"


def test_a_manager_keeps_authority_when_the_browser_asks_for_the_employee_view():
    """★ NO LOCKOUT ★ — authority is the server's answer alone; `is_agent` only shapes the view."""
    portal = who.ticket_identity(MGR, False, asked_agent=False)
    assert portal["authority"] is True
    assert portal["is_agent"] is False
    assert who.may_reach(portal, THEIRS) is True
    assert who.requester_bound(portal, "") == "mgr@example.test"


def test_an_unidentifiable_token_reaches_nothing():
    blank = {"email": "", "authority": False, "is_agent": False}
    assert who.owns(blank, {"requester_email": ""}) is False
    assert who.may_reach(blank, THEIRS) is False
    assert who.requester_bound(blank, "colleague@example.test") == ""
    assert who.requester_stamp(blank, "colleague@example.test") == ""


def test_no_token_at_all_is_unrestricted():
    """An in-process sweep, a cron or a harness sends no header and keeps today's behaviour."""
    assert who.ticket_identity(None, True) is None
    assert who.may_reach(None, THEIRS) is True
    assert who.requester_bound(None, "sweep@example.test") == "sweep@example.test"


def test_a_ticket_with_no_requester_is_owned_by_nobody(rep):
    assert who.owns(rep, {"requester_email": None}) is False
    assert who.owns(rep, {}) is False
