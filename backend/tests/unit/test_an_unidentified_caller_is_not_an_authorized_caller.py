"""Unit: may a gate let through a caller the platform could not identify? (index §CORE-109)

Found by access-probe run 358 (2026-12-23), probing `supply`. `asset.purchase_orders
._require_po_admin` answered `if caller is None: return` — it ALLOWED — and it is the gate on
`POST /supply/vendors/{vendor_id}/catalog/read`, the act that opens a live browser session at the
vendor's ordering portal using the tenant's STORED password. With no `Authorization` header at all
`uid` is None, so `caller` is None, so the gate permitted; only the outer middleware's 401 stood in
front of it.

THE CLASS, not the instance: **whether an unidentified caller may act is a POLICY, and it was
written in code, privately, both ways, with nothing comparing an act's risk against its gate's
leniency.** Swept over the whole module tree there are only a handful of lenient answers and two of
them are DELIBERATE (§22's ★ NO LOCKOUT ★ trade — an unreadable roles table must never start
refusing requests that worked a second ago). So the fix is not "always refuse": it is that the
posture is DECLARED in one place, with a reason, and that an act which spends a stored credential
may never be declared lenient.

Three standings, because they are three different facts that were sharing one answer:
  · no token at all          -> 401, there is nobody to authorise
  · a token naming no row    -> 403, we know who you say you are and you hold nothing here
  · the lookup itself failed  -> the module's own declared trade (§22), untouched here
"""
import pytest
from fastapi import HTTPException

from app.core import caller_standing as cs


# ── the three standings ───────────────────────────────────────────────────────────────────────────
def test_no_token_is_its_own_standing():
    assert cs.standing(None, None) == cs.NO_TOKEN
    assert cs.standing("", None) == cs.NO_TOKEN


def test_a_token_that_names_no_row_is_not_the_same_standing_as_no_token():
    assert cs.standing("uid-1", None) == cs.UNKNOWN


def test_a_resolved_caller_is_resolved_however_empty_its_permissions():
    assert cs.standing("uid-1", {"role": "sales"}) == cs.RESOLVED
    assert cs.standing("uid-1", {}) == cs.RESOLVED, (
        "an EMPTY dict is a row that was found and holds nothing — it is not 'unidentified'. "
        "Reading it as unidentified is how `may_pick_any({})` became True (§CORE-72)"
    )


# ── the raiser ────────────────────────────────────────────────────────────────────────────────────
def test_the_raiser_refuses_a_caller_with_no_token_as_401():
    with pytest.raises(HTTPException) as e:
        cs.refuse_unknown_caller(None, None, no_token_detail="Sign in first.",
                                 unknown_detail="You hold nothing here.")
    assert e.value.status_code == 401
    assert e.value.detail == "Sign in first."


def test_the_raiser_refuses_an_unknown_caller_as_403_with_the_routes_own_sentence():
    with pytest.raises(HTTPException) as e:
        cs.refuse_unknown_caller("uid-1", None, no_token_detail="Sign in first.",
                                 unknown_detail="You hold nothing here.")
    assert e.value.status_code == 403
    assert e.value.detail == "You hold nothing here."


def test_the_raiser_lets_a_resolved_caller_past_and_decides_nothing_else():
    assert cs.refuse_unknown_caller("uid-1", {"role": "sales"}, no_token_detail="a",
                                    unknown_detail="b") is None


def test_neither_sentence_may_default():
    """A gate that has not said how it refuses gets no refusal — §CORE-55's required-argument rule.
    A house default here would put one route's wording on another's refusal and hand a caller an
    existence oracle for free."""
    with pytest.raises(TypeError):
        cs.refuse_unknown_caller(None, None)            # type: ignore[call-arg]
    with pytest.raises(TypeError):
        cs.refuse_unknown_caller(None, None, no_token_detail="a")   # type: ignore[call-arg]


# ── the declared registry ─────────────────────────────────────────────────────────────────────────
def test_every_declared_lenient_gate_carries_a_reason_somebody_can_argue_with():
    assert cs.LENIENT_BY_DESIGN, "an empty registry would make the ratchet below vacuous"
    for name, why in cs.LENIENT_BY_DESIGN.items():
        assert len(str(why).strip()) > 40, f"{name} is declared lenient with no reason behind it"


def test_a_pure_predicate_that_permits_a_none_caller_is_detected():
    assert cs.permits_unidentified(lambda caller: caller is None) is True
    assert cs.permits_unidentified(lambda caller: bool(caller)) is False


def test_a_predicate_that_raises_on_none_is_not_lenient_and_is_not_an_error():
    def strict(caller):
        return caller["role"] == "admin"          # TypeError on None
    assert cs.permits_unidentified(strict) is False


def test_the_ratchet_names_an_undeclared_lenient_predicate():
    faults = cs.undeclared_lenient({"mod.open_one": lambda caller: True,
                                   "mod.strict_one": lambda caller: bool(caller)},
                                  declared={})
    assert faults == ["mod.open_one"]


def test_the_ratchet_is_silent_once_the_lenient_one_is_declared_with_a_reason():
    faults = cs.undeclared_lenient({"mod.open_one": lambda caller: True},
                                   declared={"mod.open_one": "x" * 50})
    assert faults == []


def test_a_declaration_without_a_reason_does_not_excuse_anything():
    faults = cs.undeclared_lenient({"mod.open_one": lambda caller: True},
                                   declared={"mod.open_one": "   "})
    assert faults == ["mod.open_one"]


def test_a_stale_declaration_is_a_fault_of_its_own():
    """A gate named lenient that is no longer lenient keeps a live excuse alive for the next
    change — the §CORE-88 lesson, which is why the ratchet reads BOTH directions."""
    assert cs.stale_declarations({"mod.strict_one": lambda caller: bool(caller)},
                                 declared={"mod.strict_one": "x" * 50}) == ["mod.strict_one"]


# ── the substantive rule: leniency and spending a credential are incompatible ─────────────────────
def test_an_act_that_spends_a_stored_credential_may_never_be_declared_lenient():
    assert cs.CREDENTIAL_SPENDING_GATES, "an empty set makes the rule below vacuous"
    overlap = set(cs.CREDENTIAL_SPENDING_GATES) & set(cs.LENIENT_BY_DESIGN)
    assert not overlap, (
        f"{sorted(overlap)} guards an act that signs in at somebody else's system with the tenant's "
        f"stored password, and is declared to permit a caller we could not identify"
    )


# ── the answer's SHAPE is part of the question ───────────────────────────────────────────────────
def test_an_allow_verdict_is_read_from_its_allow_key_not_its_truthiness():
    """`control_box.ai_guard_decision(None)` answers `{"allow": False, …}` — a dict that is TRUTHY
    and REFUSES. Reading truthiness would have reported the platform's strictest gate as lenient."""
    assert cs.permits_unidentified(lambda caller: {"allow": False, "code": "x"}) is False
    assert cs.permits_unidentified(lambda caller: {"allow": True}) is True


def test_an_allowed_why_pair_is_read_from_its_first_element():
    assert cs.permits_unidentified(lambda caller: (True, "rbac off")) is True
    assert cs.permits_unidentified(lambda caller: (False, "no grant")) is False


def test_something_that_is_not_a_permission_answer_says_so_rather_than_permitting():
    """A label, a name, a list of orgs. `None` is 'this did not answer the question' — distinct from
    False, so an over-catch becomes a stated non-decision instead of noise that gets excused."""
    assert cs.permits_unidentified(lambda caller: "super-admin") is None
    assert cs.permits_unidentified(lambda caller: (["org-1"], "org-1")) is None
    assert cs.permits_unidentified(lambda caller: 7) is None


def test_the_ratchet_ignores_a_non_decision_rather_than_reporting_it():
    assert cs.undeclared_lenient({"mod.label": lambda caller: "a name"}, declared={}) == []


def test_every_non_decision_is_named_with_what_it_does_answer():
    for name, why in cs.NOT_A_DECISION.items():
        assert len(str(why).strip()) > 40, f"{name} is set aside with no reason behind it"


def test_the_two_inventories_never_name_the_same_function():
    overlap = set(cs.NOT_A_DECISION) & set(cs.LENIENT_BY_DESIGN)
    assert not overlap, f"{sorted(overlap)} is declared as both a decision and not one"
