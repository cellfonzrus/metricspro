"""Unit: the months the carrier never paid, and the portal check that has to come first.

    "803 paid with no residual - are they a part of the 1179 , the it could be the customer never
     paid a bill , make the dashboard for these lines where we never got paid the second to the 7
     mo th commision witha checkbox agains it ... if they are checked off then it should create a
     discrepancy statement based on the expected commission and ready to export"
                                                                     (owner ask 2026-12-16)

Pure logic over fixtures. No app, no I/O, no database. The exhaustive proof is
`backend/harness_never_paid_months.py`; what is here is the handful of facts a reader of
`tests/unit/` should see without opening a harness, and the three that would make this report WRONG
rather than merely noisy:

  · a month the feed has not reached is NOT a missing month — reporting one invents six claims per
    line, on every line, forever;
  · a claim nobody priced is None and sorts LAST, never 0.00 — a zero in a carrier's amount column is
    a claim for nothing (§COMMCALC-22); and
  · a line somebody checked and found the customer never paid produces NO claim, with the reason
    recorded. That is the owner's own reading of what the 803 might be.
"""
import pytest

from app.modules.commcalc import never_paid_months as M
from app.modules.commcalc import carrier_expected_comp as CEC


def line(**kw):
    base = {"mdn": "2155550143", "imei": "35000000000001", "subscriber_id": "SUB-1",
            "customer_plan": "A plan", "store_address": "1115 Market St", "store_code": "B-1115",
            "rep": "A salesperson", "residual_months": [], "residual_paid": 0.0,
            "end_dated": False, "status": "", "first_seen": 202601, "last_seen": 202612,
            "feed_latest": 202612, "activation": {"period": 202601, "amount": 25.0}}
    base.update(kw)
    return base


def test_a_month_the_feed_has_not_reached_is_not_a_claim():
    young = M.months_of_life(line(first_seen=202610, feed_latest=202612))
    assert young["missing_count"] == 2, "months 2 and 3 of life were reached and unpaid"
    assert young["not_yet_due_count"] == 4, "months 4..7 do not exist yet"
    assert all(m["state"] in M.MONTH_STATES for m in young["months"])


def test_the_window_is_the_owners_range_and_a_tenant_can_declare_another():
    assert M.ladder_window() == (2, 7), "the owner's own 'second to the 7 mo th'"
    assert M.ladder_window({"month_from": 2, "month_to": 13}) == (2, 13)
    assert M.ladder_window({"month_from": 9, "month_to": 2}) == (2, 7), "nonsense cannot silence it"


def test_nothing_is_claimed_until_somebody_has_looked():
    rows = M.build([line()], resolve=lambda n, p: 7.5)
    assert rows[0]["claim_due"] is False
    assert rows[0]["claim"]["amount"] is None
    assert "nobody has checked this line" in rows[0]["claim_reason"]


def test_a_checked_qualifying_line_is_priced_from_the_declared_structure():
    rows = M.build([line()], verifications={"2155550143": {"checked": True, "qualifies": "yes"}},
                   resolve=lambda n, p: 7.5)
    assert rows[0]["claim_due"] is True
    assert rows[0]["claim"]["amount"] == 45.0, "six missing months at the declared rate"
    assert rows[0]["claim"]["fully_priced"] is True


def test_the_customer_never_paid_produces_no_claim_and_says_why():
    """The owner's own reading of what these lines might be. It is answered by the CHECK, not guessed
    at by the report, and the answer suppresses the claim instead of pricing it at zero."""
    rows = M.build([line()], verifications={"2155550143": {
        "checked": True, "customer_paid": "no", "qualifies": "unknown",
        "note": "no payment after the first month"}}, resolve=lambda n, p: 7.5)
    assert rows[0]["claim_due"] is False
    assert rows[0]["claim"]["amount"] is None, "never 0.00 — a zero is a claim for nothing"
    assert "did not make the payments" in rows[0]["claim_reason"]


def test_an_undeclared_rate_prices_None_and_sorts_last():
    """§COMMCALC-22 at the rate grain, and §COMMCALC-130's own posture: a rate nobody declared cannot
    size a claim, and 0.00 there reads as "the carrier owes nothing"."""
    ver = {"checked": True, "qualifies": "yes"}
    rows = M.build([line(mdn="A"), line(mdn="B")],
                   verifications={"A": ver, "B": ver},
                   resolve=lambda n, p: 7.5 if n < 5 else None)
    assert rows[0]["claim"]["amount"] == 22.5 and rows[0]["claim"]["unpriced_months"] == [5, 6, 7]
    unpriced = M.build([line(mdn="C")], verifications={"C": ver}, resolve=lambda n, p: None)
    assert unpriced[0]["claim"]["amount"] is None
    assert unpriced[0]["claim"]["note"] == M.NOT_PRICED
    both = M.build([line(mdn="D"), line(mdn="E")],
                   verifications={"D": ver, "E": ver},
                   resolve=lambda n, p: 7.5 if n == 2 else None)
    assert [r["line_key"] for r in both] == ["D", "E"], "priced first, and nothing sorts as a zero"


def test_the_one_rate_home_is_the_resolver_and_it_answers_None_for_an_undeclared_rate():
    """The resolver this report is handed is `carrier_expected_comp.resolve` and nothing else; proved
    here on the real one so the two can never answer differently about an absence."""
    assert CEC.rate_value([], component="anything", as_of="2026-05-01") is None


def test_the_owners_first_question_is_measured_not_asserted():
    assert M.overlap(["1", "2"], ["3"])["both_count"] == 0
    assert M.overlap(["1", "2"], ["2"])["both_count"] == 1, "an overlap would be counted and named"
    assert "measured on every run" in M.OVERLAP_NOTE


def test_every_pertinent_detail_travels_with_the_row():
    """*"details to be drilled in which store when what phone was sold rep etc"* — carried, never
    looked up a second time."""
    r = M.build([line()], resolve=None)[0]
    for k in ("mdn", "imei", "subscriber_id", "customer_plan", "store_address", "store_code",
              "rep", "activation_period", "activation_amount"):
        assert r[k] not in (None, ""), k


def test_an_absent_check_is_not_a_negative_answer():
    v = M.verification_of(None)
    assert v["checked"] is False
    assert v["customer_paid"] == M.ANSWER_UNKNOWN and v["qualifies"] == M.ANSWER_UNKNOWN
    assert M.verification_of({"qualifies": "probably"})["qualifies"] == M.ANSWER_UNKNOWN


@pytest.mark.parametrize("window", [(2, 7), (2, 3), (3, 12)])
def test_a_tenants_declared_window_is_the_window_measured(window):
    lo, hi = window
    l = M.months_of_life(line(), params={"month_from": lo, "month_to": hi})
    assert [m["month_of_life"] for m in l["months"]] == list(range(lo, hi + 1))
