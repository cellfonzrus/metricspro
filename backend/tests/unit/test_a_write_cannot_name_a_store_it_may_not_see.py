"""§CORE-104 — a record's store span is the SERVER's answer, never the request's.

Found by the daily access probe (index §CORE-42) on 2026-12-19 while probing `referral`: every
READ in the house resolves the caller's reporting keyset and refuses a foreign store, and the
WRITE that creates the record took `store_code` straight from the request body. A store-scoped
caller refused `GET /referral/referrals/{id}` for store B could still CREATE a referral stamped
`store_code: B`, and then could not see what they had filed.

These tests are the DECISION, DB-free. The route-level halves live in
tests/integration/test_a_write_cannot_name_a_store_it_may_not_see_endpoint.py.
"""
import pytest

from app.core import filing_span as fs


KS = {"B-101", "B-102"}


# ── ★ THE HOLE ★ ─────────────────────────────────────────────────────────────────────────────
def test_a_bounded_caller_cannot_file_against_a_store_outside_its_span():
    v = fs.filing_verdict(KS, "B-999", own_store="B-101", unnamed=fs.UNNAMED_ALLOW)
    assert v["allowed"] is False
    assert v["basis"] == fs.BASIS_OUTSIDE
    assert v["refusal"] == fs.REFUSAL


def test_the_refusal_never_echoes_the_store_back():
    """Echoing the code confirms to the asker that it exists — the same reason §POS-21 withholds it."""
    v = fs.filing_verdict(KS, "B-999", own_store="B-101", unnamed=fs.UNNAMED_ALLOW)
    assert "B-999" not in v["refusal"]


# ── ★ NO LOCKOUT ★ — equal weight, and these are the proof ──────────────────────────────────
def test_an_unrestricted_caller_is_unaffected_and_keeps_the_store_it_asked_for():
    v = fs.filing_verdict(None, "B-999", own_store="", unnamed=fs.UNNAMED_ALLOW)
    assert v["allowed"] is True
    assert v["basis"] == fs.BASIS_UNRESTRICTED
    assert v["store"] == "B-999"


def test_a_bounded_caller_keeps_every_store_it_can_already_see():
    for store in sorted(KS):
        v = fs.filing_verdict(KS, store, own_store="B-101", unnamed=fs.UNNAMED_ALLOW)
        assert v["allowed"] is True, store
        assert v["basis"] == fs.BASIS_IN_SPAN
        assert v["store"] == store


def test_an_omitted_store_still_falls_back_to_the_callers_own():
    """Today's behaviour at referral/crm (`body.store_code or caller.store_code`) is preserved
    exactly, so nobody's existing form stops working."""
    v = fs.filing_verdict(KS, "", own_store="B-102", unnamed=fs.UNNAMED_ALLOW)
    assert v["allowed"] is True
    assert v["basis"] == fs.BASIS_OWN_STORE
    assert v["store"] == "B-102"


def test_an_org_level_row_may_name_no_store_when_the_caller_states_that_policy():
    v = fs.filing_verdict(KS, "", own_store="", unnamed=fs.UNNAMED_ALLOW)
    assert v["allowed"] is True
    assert v["basis"] == fs.BASIS_UNNAMED
    assert v["store"] == ""


def test_a_record_that_must_name_a_store_refuses_an_unplaceable_caller():
    """Under UNNAMED_REQUIRE a caller the server cannot place is refused rather than filed
    storeless — the silent fall-through §CORE-90 names, written as a stated policy instead."""
    v = fs.filing_verdict(KS, "", own_store="", unnamed=fs.UNNAMED_REQUIRE)
    assert v["allowed"] is False
    assert v["basis"] == fs.BASIS_UNPLACEABLE


def test_the_own_store_fill_in_is_not_part_of_the_policy():
    """Both policies fill in the caller's own store — that is what every wired site already did."""
    for policy in (fs.UNNAMED_ALLOW, fs.UNNAMED_REQUIRE):
        v = fs.filing_verdict(KS, "", own_store="B-102", unnamed=policy)
        assert v["allowed"] is True, policy
        assert v["basis"] == fs.BASIS_OWN_STORE
        assert v["store"] == "B-102"


# ── the policy cannot default, and own_store cannot come from the request ───────────────────
def test_the_unnamed_policy_is_required_and_has_no_house_default():
    with pytest.raises(TypeError):
        fs.filing_verdict(KS, "B-101", own_store="B-101")  # type: ignore[call-arg]


def test_an_unknown_unnamed_policy_is_refused_rather_than_guessed():
    with pytest.raises(ValueError):
        fs.filing_verdict(KS, "B-101", own_store="B-101", unnamed="whatever")


def test_own_store_is_required_so_a_caller_cannot_forget_to_ask_the_server():
    with pytest.raises(TypeError):
        fs.filing_verdict(KS, "B-101", unnamed=fs.UNNAMED_ALLOW)  # type: ignore[call-arg]


# ── normalisation is NOT respelled here — it dereferences the read bound's one home ──────────
def test_case_and_whitespace_match_the_way_a_keyset_matches():
    """The MATCH is case-insensitive because `scope.in_keyset` is; the stored STRING is left exactly
    as `store_bound.store_of` normalises it (strip only). This file deliberately does NOT re-case
    what it stores: "how is a store code spelled" is a separate open question with its own known
    defect (a lower-case code read as a phantom store), and answering it here would be the second
    spelling this whole change exists to forbid."""
    for asked in (" b-101 ", "B-101", "b-101", " B-101"):
        v = fs.filing_verdict(KS, asked, own_store="B-101", unnamed=fs.UNNAMED_ALLOW)
        assert v["allowed"] is True, asked
        assert v["basis"] == fs.BASIS_IN_SPAN
        assert v["store"] == asked.strip()


def test_an_empty_bound_is_not_the_same_fact_as_no_bound():
    """`scope_keyset` returns the EMPTY set for scope 'self' — deny-all, never unrestricted.
    The §COMMCALC-103.4 trap: two facts wearing one shape."""
    assert fs.filing_verdict(set(), "B-101", own_store="B-101",
                             unnamed=fs.UNNAMED_ALLOW)["allowed"] is False
    assert fs.filing_verdict(None, "B-101", own_store="B-101",
                             unnamed=fs.UNNAMED_ALLOW)["allowed"] is True


# ── the one raiser ──────────────────────────────────────────────────────────────────────────
def test_the_raiser_returns_the_resolved_store_and_never_the_asked_one():
    assert fs.require_filing_store(KS, "", own_store="B-102",
                                   unnamed=fs.UNNAMED_ALLOW) == "B-102"


def test_the_raiser_raises_403_carrying_the_one_refusal():
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as e:
        fs.require_filing_store(KS, "B-999", own_store="B-101", unnamed=fs.UNNAMED_ALLOW)
    assert e.value.status_code == 403
    assert fs.REFUSAL in str(e.value.detail)
