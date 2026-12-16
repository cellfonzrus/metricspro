"""Unit: the residual gap — the owner's two commission-discrepancy flags of 2026-12-15.

    "Commission received in 1st month but not in any of the following month even after the payment
     was made and the line is active in system - this can be found by the residual report
     Commission received for a certain number but residual not received"

Pure logic over fixtures shaped like the live residual feed. No app, no I/O, no database.

SCOPE. The exhaustive proof is `backend/harness_residual_gap.py` (71 checks, with its own negative
controls) and the four-surface label lock is `backend/harness_flag_label_one_home.py`. What is here
is the handful of facts a reader of `tests/unit/` should see without opening a harness, and the two
things that would make this flag WRONG rather than merely noisy:

  · a residual ROW is not a residual PAYMENT — the feed carries every active subscriber every month
    whether a cent was paid or not, so counting rows invents a payment that never happened and
    counting nothing invents a gap that is not there, and
  · a feed that cannot answer the question must raise NOTHING and SAY SO. Measured 2026-12-16: on a
    master-agent-fed tenant the trailing-month payments are real ($529,043.19 over 24,330 rows) and
    not one of them names the phone line it was paid for, so a silent zero there would tell a whole
    company its carrier owes it nothing.
"""
import pytest

from app.modules.commcalc import residual_gap as M
from app.modules.commcalc import flag_registry as REG

HOUSE = REG.default_params(M.V_NEVER)


def line(**kw):
    base = {"mdn": "2155550143", "rep": "Arora, Tanish", "store_code": "B-1115",
            "store_address": "1115 Market St", "residual_months": [], "residual_paid": 0.0,
            "end_dated": False, "status": "", "first_seen": 202603, "last_seen": 202612,
            "feed_latest": 202612, "activation": {},
            "period": "December 2026", "period_month": 12, "period_year": 2026}
    base.update(kw)
    return base


# ── The two verdicts, on the owner's own conditions. ─────────────────────────────────────────────
def test_paid_in_the_first_month_and_never_again_while_the_line_is_live():
    found, _ = M.assess([line(residual_months=[202603], residual_paid=4.25)], params=HOUSE)
    assert [f["flag_type"] for f in found] == [M.V_STOPPED]
    assert "2026-03" in found[0]["description"] and "4.25" in found[0]["description"]


def test_an_activation_commission_with_no_residual_in_any_month():
    found, _ = M.assess([line(activation={"period": 202604, "amount": 10.5})], params=HOUSE)
    assert [f["flag_type"] for f in found] == [M.V_NEVER]


def test_a_line_still_being_paid_is_not_a_finding():
    found, _ = M.assess([line(residual_months=[202603, 202611], residual_paid=9.0)], params=HOUSE)
    assert found == []


def test_one_line_never_raises_two_findings():
    """One mechanism, two verdicts — not two derivations that can both fire on one line."""
    found, _ = M.assess([line(residual_months=[202603], residual_paid=1.0,
                              activation={"period": 202603, "amount": 8.0})], params=HOUSE)
    assert len(found) == 1


# ── A row is not a payment. ──────────────────────────────────────────────────────────────────────
def test_a_line_present_every_month_and_paid_nothing_is_not_an_accusation():
    found, _ = M.assess([line(residual_months=[], last_seen=202612)], params=HOUSE)
    assert found == [], "nobody was promised anything on this line"


# ── Every tenant, measured against its OWN feed — and neither tenant's answer leaking. ───────────
@pytest.mark.parametrize("shape", [M.ORDER_LINKED, M.NO_FEED, "a-shape-nobody-declared"])
def test_a_feed_that_cannot_answer_raises_nothing_and_says_so(shape):
    hot = [line(residual_months=[202603], activation={"period": 202603, "amount": 9.0})]
    found, summary = M.assess(hot, params=HOUSE, shape=shape)
    assert found == []
    assert summary["answers"] is False
    assert len(summary["note"]) > 40, "a zero with no sentence is the silent zero this rule forbids"


def test_the_feed_that_can_answer_carries_no_excuse():
    hot = [line(residual_months=[202603], activation={"period": 202603, "amount": 9.0})]
    found, summary = M.assess(hot, params=HOUSE, shape=M.PER_NUMBER)
    assert len(found) == 1 and summary["note"] == ""


def test_one_tenants_status_vocabulary_never_answers_for_another():
    """A carrier status word is a tenant's own vocabulary (owner directive 2026-10-30)."""
    hot = [line(residual_months=[202603], status="ACTIVE")]
    with_decl, _ = M.assess(hot, params=HOUSE, live_statuses=["ACTIVE"])
    other_decl, _ = M.assess(hot, params=HOUSE, live_statuses=["PORTED-OUT"])
    assert len(with_decl) == 1, "the tenant that calls this status live gets its finding"
    assert other_decl == [], "the tenant that does not, does not"
    assert REG.default_params(M.V_STOPPED)["live_statuses"] == [], "and the house declares none"


# ── An absence a business rule explains is not a finding. ────────────────────────────────────────
def test_a_line_that_ended_explains_its_own_missing_residual():
    found, summary = M.assess([line(activation={"period": 202604, "amount": 12.0},
                                    end_dated=True)], params=HOUSE)
    assert found == []
    assert summary["explained_by_end_date"] == 1, "the explanation is counted, never dropped"


def test_a_line_nothing_can_place_is_reported_as_not_measured():
    found, summary = M.assess([line(activation={"period": 202604, "amount": 12.0},
                                    last_seen=None, feed_latest=None)], params=HOUSE)
    assert found == [] and summary["live_not_measured"] == 1


def test_too_early_to_tell_is_not_a_finding():
    found, _ = M.assess([line(residual_months=[202612], feed_latest=202612)], params=HOUSE)
    assert found == []


def test_the_waiting_period_is_the_tenants_to_set():
    hot = [line(residual_months=[202611], feed_latest=202612)]
    assert M.assess(hot, params={"min_months_after": 3})[0] == []
    assert len(M.assess(hot, params={"min_months_after": 1})[0]) == 1
