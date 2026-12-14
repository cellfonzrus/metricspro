"""UNIT — a SUPPRESSED line's dollars are scaled exactly as a PAID line's are (§COMMCALC-124).

★ THE CLASS, stated once. `would_have_paid` is the engine's PRE-TIER figure, and a rule's dollars
are scaled by the rep's tier multiplier ONLY when that rule is `tiered`. Three modules already knew
that privately — `commission_engine.accessory_slice`, `plan_line_earned` and `earnings_as_declared`
— and `pay_simulator._suppression_of` summed the raw column, so on the one live tenant with a
deferring schedule (19 of 34 November reps at x0.75) every tiered rule's "paid later" figure was
overstated by a third. A figure that is too BIG is the dangerous direction here: it is the number a
rep decides their month on.

These tests drive the real `_suppression_of` and assert it agrees, to the cent, with
`plan_line_earned`'s fold over the SAME engine-shaped payload — so the two cannot drift apart
without failing the build.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from app.modules.commcalc import pay_simulator as ps  # noqa: E402
from app.modules.commcalc import plan_line_earned as ple  # noqa: E402


SUPPRESS = ple.SUPPRESS_CODE


def _line(trans_id, would, *, suppressed=True):
    """An engine-shaped line detail.

    A line that was NOT suppressed carries NEITHER `suppressed` NOR `suppressed_by` and has its
    dollars in `amount` — the engine writes all three together (commission_engine ~l.2583), so a
    fixture that sets `suppressed_by` while saying `suppressed: False` is a shape production cannot
    produce, and proving anything against it proves nothing.
    """
    if not suppressed:
        return {"trans_id": trans_id, "mdn": "", "imei": "", "amount": would}
    return {"trans_id": trans_id, "mdn": "", "imei": "", "amount": 0.0,
            "suppressed": True, "suppressed_by": SUPPRESS,
            "suppressed_reason": "Paid across this plan's instalment schedule",
            "would_have_paid": would}


def _rule(rule_id, *, tiered, lines):
    return {"rule_id": rule_id, "label": f"rule {rule_id}", "tiered": tiered,
            "payout": 0.0, "lines": lines}


def test_a_tiered_rules_deferred_dollars_are_scaled_by_the_multiplier():
    rb = _rule("r1", tiered=True, lines=[_line("t1", 8.0), _line("t2", 8.0)])
    out = ps._suppression_of(rb, tier_multiplier=0.75)
    assert out["suppressed_lines"] == 2
    # 16.00 pre-tier, and this rep is paid at three quarters of it.
    assert out["deferred_amount"] == 12.0


def test_an_untiered_rule_is_not_scaled_even_for_a_tiered_rep():
    rb = _rule("r2", tiered=False, lines=[_line("t3", 8.0)])
    out = ps._suppression_of(rb, tier_multiplier=0.75)
    assert out["deferred_amount"] == 8.0


def test_the_multiplier_is_required_so_a_caller_cannot_forget_it():
    rb = _rule("r3", tiered=True, lines=[_line("t4", 8.0)])
    try:
        ps._suppression_of(rb)
    except TypeError:
        return
    raise AssertionError(
        "_suppression_of must REQUIRE tier_multiplier: a caller that has not asked the engine what "
        "this rep's multiplier is must not be able to answer what a suppressed line earned.")


def test_a_missing_or_zero_multiplier_is_one_not_zero():
    rb = _rule("r4", tiered=True, lines=[_line("t5", 8.0)])
    # The engine writes 1.0 for a rep nothing tiered; a None or 0.0 must never zero the figure.
    assert ps._suppression_of(rb, tier_multiplier=None)["deferred_amount"] == 8.0
    assert ps._suppression_of(rb, tier_multiplier=0.0)["deferred_amount"] == 8.0


def test_it_agrees_to_the_cent_with_plan_line_earned_over_one_payload():
    """THE ANTI-DIVERGENCE CLAIM. Two modules read the same engine output for the same question."""
    rep_row = {
        "tier_multiplier": 0.75,
        "rules": [
            _rule("r1", tiered=True, lines=[_line("t1", 8.0), _line("t2", 12.0)]),
            _rule("r2", tiered=False, lines=[_line("t3", 5.0)]),
            _rule("r3", tiered=True, lines=[_line("t4", 3.0),
                                            _line("t5", 99.0, suppressed=False)]),
        ],
    }
    mine = round(sum(ps._suppression_of(rb, tier_multiplier=rep_row["tier_multiplier"])
                     ["deferred_amount"] for rb in rep_row["rules"]), 2)
    theirs = round(sum(v["earned"] for v in
                       ple.earned_index({"by_rep": [rep_row]}).values()), 2)
    assert mine == theirs, f"pay_simulator says {mine}, plan_line_earned says {theirs}"
    # And the figure is really tier-scaled, so neither side passes by both being raw.
    assert mine != round(8.0 + 12.0 + 5.0 + 3.0, 2)


def test_the_two_agree_on_scale_but_not_on_scope_and_that_is_deliberate():
    """The SCALE is shared; the SET of lines is not, on purpose.

    `plan_line_earned` answers one narrow question — what a line deferred into an INSTALMENT
    schedule earned — so it filters on that one suppression code. The simulator reports whatever the
    engine suppressed, under the engine's own reason, because a rep asking "why is this $0" is owed
    the answer whichever gate produced it. Asserted here so the difference is a decision on the
    record, not a coincidence of the fixtures above.
    """
    gated = {"trans_id": "g1", "mdn": "", "imei": "", "amount": 0.0, "suppressed": True,
             "suppressed_by": "excluded", "suppressed_reason": "Excluded by the plan",
             "would_have_paid": 20.0}
    rep_row = {"tier_multiplier": 0.75,
               "rules": [_rule("r1", tiered=True, lines=[gated])]}
    mine = ps._suppression_of(rep_row["rules"][0], tier_multiplier=0.75)
    assert mine["deferred_amount"] == 15.0 and mine["suppressed_reason"] == "Excluded by the plan"
    assert ple.earned_index({"by_rep": [rep_row]}) == {}


def test_an_unsuppressed_line_contributes_nothing():
    rb = _rule("r5", tiered=True, lines=[_line("t6", 50.0, suppressed=False)])
    out = ps._suppression_of(rb, tier_multiplier=0.75)
    assert out["deferred_amount"] == 0.0 and out["suppressed_lines"] == 0
    assert out["suppressed_reason"] is None


def test_the_suppressed_predicate_has_one_home_and_the_simulator_reads_it():
    """★ "IS THIS LINE SUPPRESSED" IS THE INVERSE OF A RULING THAT ALREADY HAS A HOME.

    `payout_audience.is_paid_line` is THE paid-line predicate, and `harness_payout_audience_lock` (c)
    forbids any other module filtering on `suppressed` for itself — correctly: a second reader of the
    engine's verdict is a future divergence about whose money is whose. `_suppression_of` asked the
    narrower question "did the engine suppress THIS line, so that it carries `would_have_paid`",
    which `is_paid_line` does not answer (it also returns False for a line that merely failed
    `qualifies` or priced to nothing, and such a line defers nothing). So the home gained the
    sibling rather than the simulator keeping a private copy.
    """
    from app.modules.commcalc import payout_audience as pa
    assert hasattr(pa, "is_suppressed_line")
    # A suppressed line: the engine said so, and carries what it would have paid.
    assert pa.is_suppressed_line(_line("t1", 8.0)) is True
    # A line that simply did not qualify is NOT suppressed — it defers nothing.
    assert pa.is_suppressed_line({"qualifies": False, "amount": 0.0}) is False
    # A paid line is not suppressed, and the two predicates never both say yes.
    paid = _line("t2", 8.0, suppressed=False)
    assert pa.is_suppressed_line(paid) is False and pa.is_paid_line(paid) is True
    # And the simulator DEREFERENCES it rather than reading the column itself.
    import inspect
    src = inspect.getsource(ps._suppression_of)
    assert "is_suppressed_line" in src, "_suppression_of must ask the one home"
    assert '.get("suppressed")' not in src, "_suppression_of must not read the column itself"
