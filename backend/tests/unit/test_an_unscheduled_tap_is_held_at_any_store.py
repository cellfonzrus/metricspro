"""UNIT: "may this person open a punch here today" is a POLICY question — §STOREOPS-23.

OWNER REPORT 2026-12-30: *"vadim was tgrying to clock in ny logistics but he was not on schdule it
dit not come ot me for approval"*. Measured read-only the same evening: that rep's home store is an
allowed clock-in store whether or not he is on the schedule, so the block-and-hold of migration 915
could never fire for him and no approval was ever raised — not for him, not for his tenant, not
once since the feature shipped. The owner's ruling: hold it and notify me.

WHAT THESE PIN, each one otherwise a live defect:
  · A1 IS THE DEFECT: under the declared policy, an unscheduled tap at the rep's OWN store is HELD.
  · Nothing moves for a tenant that has declared nothing (every tenant, on the day this ships).
  · A READ THAT COULD NOT BE MADE NEVER COSTS A REP THEIR PUNCH — and is not reported as permission.
  · An EMPTY schedule is a real answer and holds; an empty allowed set is a config gap and does not.
  · A policy nobody declared is not obeyed, and the answer always carries WHY.
  · The kiosk's warning and the server's gate are ONE answer.
"""
import pytest

from app.modules.storeops import clock_in_policy as cp

OWN = "7710"          # the rep's own store, folded
OTHER = "B-1115"      # somewhere they are not
ALLOWED = {OWN}       # home ∪ scheduled ∪ floater, as the picker builds it
NOTHING_SCHEDULED: set = set()


# ── §A. the defect: an unscheduled tap at one's OWN store ────────────────────────────────────────
def test_A1_scheduled_only_holds_an_unscheduled_tap_at_the_reps_own_store():
    v = cp.decide(policy=cp.POLICY_SCHEDULED_ONLY, store_code=OWN,
                  allowed_stores=ALLOWED, scheduled_stores=NOTHING_SCHEDULED)
    assert v.may_punch is False
    assert v.hold_reason == cp.HOLD_NOT_ON_SCHEDULE
    assert v.unknowable is False


def test_A2_scheduled_only_opens_the_punch_when_there_is_a_shift_here():
    v = cp.decide(policy=cp.POLICY_SCHEDULED_ONLY, store_code=OWN,
                  allowed_stores=ALLOWED, scheduled_stores={OWN})
    assert v.may_punch is True
    assert v.hold_reason is None


def test_A3_a_shift_somewhere_else_does_not_open_this_store():
    v = cp.decide(policy=cp.POLICY_SCHEDULED_ONLY, store_code=OWN,
                  allowed_stores=ALLOWED, scheduled_stores={OTHER})
    assert v.may_punch is False
    assert v.hold_reason == cp.HOLD_NOT_ON_SCHEDULE


# ── §B. nothing moves for a tenant that has declared nothing ─────────────────────────────────────
def test_B1_the_house_default_is_todays_posture():
    assert cp.HOUSE_DEFAULT_POLICY == cp.POLICY_ALLOWED_STORES


def test_B2_allowed_stores_lets_an_unscheduled_tap_at_the_own_store_through():
    v = cp.decide(policy=cp.POLICY_ALLOWED_STORES, store_code=OWN,
                  allowed_stores=ALLOWED, scheduled_stores=NOTHING_SCHEDULED)
    assert v.may_punch is True
    assert v.hold_reason is None
    assert v.unknowable is False


def test_B3_allowed_stores_still_holds_a_tap_somewhere_they_are_not():
    v = cp.decide(policy=cp.POLICY_ALLOWED_STORES, store_code=OTHER,
                  allowed_stores=ALLOWED, scheduled_stores=NOTHING_SCHEDULED)
    assert v.may_punch is False
    assert v.hold_reason == cp.HOLD_NOT_ALLOWED_STORE


def test_B4_an_undeclared_tenant_reads_as_the_house_default():
    assert cp.policy_for_rows([]) == cp.HOUSE_DEFAULT_POLICY
    assert cp.policy_for_rows(None) == cp.HOUSE_DEFAULT_POLICY
    assert cp.policy_for_rows([{}]) == cp.HOUSE_DEFAULT_POLICY
    assert cp.policy_for_rows([{"clock_in_schedule_policy": None}]) == cp.HOUSE_DEFAULT_POLICY


def test_B5_a_declared_policy_is_obeyed_however_it_is_cased():
    assert cp.policy_for_rows([{"clock_in_schedule_policy": "scheduled_only"}]) == cp.POLICY_SCHEDULED_ONLY
    assert cp.policy_for_rows([{"clock_in_schedule_policy": " Scheduled_Only "}]) == cp.POLICY_SCHEDULED_ONLY


def test_B6_a_word_nobody_declared_is_not_obeyed():
    assert cp.policy_for_rows([{"clock_in_schedule_policy": "whatever"}]) == cp.HOUSE_DEFAULT_POLICY
    with pytest.raises(ValueError):
        cp.decide(policy="whatever", store_code=OWN, allowed_stores=ALLOWED,
                  scheduled_stores=NOTHING_SCHEDULED)


# ── §C. NO LOCKOUT: a read that could not be made never costs a rep their punch ──────────────────
def test_C1_an_unreadable_schedule_lets_the_tap_through_and_says_so():
    v = cp.decide(policy=cp.POLICY_SCHEDULED_ONLY, store_code=OWN,
                  allowed_stores=ALLOWED, scheduled_stores=None)
    assert v.may_punch is True
    assert v.unknowable is True          # let through because we could not ask, NOT because allowed
    assert v.hold_reason is None


def test_C2_an_unreadable_allowed_set_lets_the_tap_through_as_it_does_today():
    for stores in (None, set()):
        v = cp.decide(policy=cp.POLICY_ALLOWED_STORES, store_code=OTHER,
                      allowed_stores=stores, scheduled_stores=NOTHING_SCHEDULED)
        assert v.may_punch is True
        assert v.unknowable is True


def test_C3_an_empty_schedule_is_an_answer_and_an_empty_allowed_set_is_not():
    """The asymmetry IS the feature: 'nothing is scheduled' is the case being held."""
    held = cp.decide(policy=cp.POLICY_SCHEDULED_ONLY, store_code=OWN,
                     allowed_stores=set(), scheduled_stores=set())
    assert held.may_punch is False and held.unknowable is False
    through = cp.decide(policy=cp.POLICY_ALLOWED_STORES, store_code=OWN,
                        allowed_stores=set(), scheduled_stores=set())
    assert through.may_punch is True and through.unknowable is True


# ── §D. the answer always carries WHY, and the question it answered ──────────────────────────────
def test_D1_every_verdict_names_the_policy_that_produced_it():
    for policy in cp.POLICIES:
        v = cp.decide(policy=policy, store_code=OWN, allowed_stores=ALLOWED,
                      scheduled_stores=NOTHING_SCHEDULED)
        assert v.policy == policy


def test_D2_a_held_tap_always_carries_a_declared_reason():
    for policy, scheduled, allowed in ((cp.POLICY_SCHEDULED_ONLY, set(), ALLOWED),
                                       (cp.POLICY_ALLOWED_STORES, set(), {OTHER})):
        v = cp.decide(policy=policy, store_code=OWN, allowed_stores=allowed,
                      scheduled_stores=scheduled)
        assert v.may_punch is False
        assert v.hold_reason in (cp.HOLD_NOT_ON_SCHEDULE, cp.HOLD_NOT_ALLOWED_STORE)


# ── §E. no argument may default, and an unfolded code is refused ─────────────────────────────────
def test_E1_a_caller_that_has_not_asked_cannot_answer():
    with pytest.raises(TypeError):
        cp.decide(store_code=OWN, allowed_stores=ALLOWED, scheduled_stores=set())   # no policy
    with pytest.raises(TypeError):
        cp.decide(policy=cp.POLICY_SCHEDULED_ONLY, store_code=OWN, allowed_stores=ALLOWED)
    with pytest.raises(TypeError):
        cp.decide(policy=cp.POLICY_SCHEDULED_ONLY, store_code=OWN, scheduled_stores=set())


def test_E2_an_unfolded_store_code_is_refused_not_folded():
    for bad in ("7710 ", "b-1115", " "):
        with pytest.raises(ValueError):
            cp.decide(policy=cp.POLICY_SCHEDULED_ONLY, store_code=bad, allowed_stores=ALLOWED,
                      scheduled_stores={OWN})
    with pytest.raises(ValueError):
        cp.decide(policy=cp.POLICY_SCHEDULED_ONLY, store_code="", allowed_stores=ALLOWED,
                  scheduled_stores={OWN})


# ── §F. the kiosk's warning and the server's gate are ONE answer ─────────────────────────────────
def test_F1_held_stores_names_exactly_what_decide_would_hold():
    offered = [OWN, OTHER, "B-1598"]
    for policy in cp.POLICIES:
        for scheduled in (set(), {OWN}, None):
            expected = [s for s in offered
                        if not cp.decide(policy=policy, store_code=s, allowed_stores=ALLOWED,
                                         scheduled_stores=scheduled).may_punch]
            assert cp.held_stores(policy=policy, store_codes=offered, allowed_stores=ALLOWED,
                                  scheduled_stores=scheduled) == sorted(expected)


def test_F2_under_the_declared_policy_the_warning_names_the_reps_own_store():
    assert cp.held_stores(policy=cp.POLICY_SCHEDULED_ONLY, store_codes=[OWN], allowed_stores=ALLOWED,
                          scheduled_stores=set()) == [OWN]
    assert cp.held_stores(policy=cp.POLICY_ALLOWED_STORES, store_codes=[OWN], allowed_stores=ALLOWED,
                          scheduled_stores=set()) == []
