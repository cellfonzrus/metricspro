"""Unit: the EARNED-commission basis of a multi-month installment (index §COMMCALC-91).

The 50/50 the owner ordered on 2026-11-30 — *"50% in month 1, 50% in month 3"* on the EARNED
commission — turns on three facts, and each one is a defect if it goes the other way:

  1. a kind the engine cannot price must REFUSE, because the fallback it replaced paid `flat_amount`
     (i.e. $0.00) in silence on a money path;
  2. the two halves must pay the sale ONCE — a percentage of earned commission is a SPLIT of dollars
     the plan's own rules already pay at activation, so paying both is 200%;
  3. an earned figure nobody stated must read as UNRESOLVED, never as $0.00 earned.

Cross-tenant throughout (owner 2026-10-30): the same assertions are made for two tenants whose plans
have different shapes, and one tenant's schedule may never defer the other's lines.
"""
import pytest

from app.modules.commcalc import plan_line_earned as PLE
from app.modules.commcalc import commission_engine as CE

# ── two tenants, two shapes ───────────────────────────────────────────────────────────────────────
# Tenant A pays flat dollars per device box on a TIERED rule and splits them 50/50.
# Tenant B pays a percentage of price on an UNTIERED rule and splits them 25/75 over four months.
# Neither tenant's vocabulary is the other's, and neither is the house's.
RULE_A = {"id": "a-box", "match_field": "box_class", "match_op": "in", "match_value": "phone",
          "qualifies": True, "payout_kind": "flat_per_unit", "amount": 8.0, "pct": 0.0,
          "tiered": True}
RULE_B = {"id": "b-acc", "match_field": "department", "match_op": "equals", "match_value": "widgets",
          "qualifies": True, "payout_kind": "pct_price", "amount": 0.0, "pct": 0.10,
          "tiered": False}

#: The trigger is the ACTIVATION TYPE, not `box_class`: `box_class` is a synthetic the plan engine
#: stamps and the multi-month engine does not, so a schedule triggered on it cannot be split on both
#: sides and `schedule_can_defer` refuses it (asserted below). The plan's RULES may still be
#: box_class-based — only the TRIGGER is constrained.
SCHED_A = {"id": "s-a", "plan_id": "p-a", "is_active": True, "num_months": 3,
           "trigger_match_field": "activation_bucket", "trigger_match_op": "in",
           "trigger_match_value": "premium,byod",
           "gate_mode": "paid_residual", "gate_from_month": 2}
LINES_A = {"s-a": [{"month_index": 1, "payout_kind": "pct_earned", "earned_pct": 0.5},
                   {"month_index": 3, "payout_kind": "pct_earned", "earned_pct": 0.5}]}

SCHED_B = {"id": "s-b", "plan_id": "p-b", "is_active": True, "num_months": 4,
           "trigger_match_field": "department", "trigger_match_op": "equals",
           "trigger_match_value": "widgets", "gate_mode": "paid_residual", "gate_from_month": 2}
LINES_B = {"s-b": [{"month_index": 1, "payout_kind": "pct_earned", "earned_pct": 0.25},
                   {"month_index": 4, "payout_kind": "pct_earned", "earned_pct": 0.75}]}

ROW_A = {"trans_id": "TA", "mdn": "5550001", "serial_1": "900001", "box_class": "phone",
         "activation_bucket": "premium", "department": "handsets", "ext_price": 575.0}
ROW_B = {"trans_id": "TB", "mdn": "5550002", "serial_1": "900002", "box_class": "",
         "activation_bucket": "", "department": "widgets", "ext_price": 120.0}


def _preview(rows_rules_mult):
    """A `commission_engine.preview(detail=True)`-shaped result carrying deferred lines."""
    by_rep = []
    for mult, items in rows_rules_mult:
        by_rep.append({"tier_multiplier": mult, "rules": [
            {"rule_id": rule["id"], "tiered": rule["tiered"], "lines": [
                {"trans_id": row["trans_id"], "mdn": row["mdn"], "imei": row["serial_1"],
                 "amount": 0.0, "suppressed": True, "suppressed_by": PLE.SUPPRESS_CODE,
                 "would_have_paid": would}]}
            for (row, rule, would) in items]})
    return {"by_rep": by_rep}


def _earned(chain, index):
    return PLE.earned_for_chain(chain, index,
                                trans_id_of=lambda r: r.get("trans_id"),
                                mdn_of=lambda r: r.get("mdn"),
                                serial_of=lambda r: r.get("serial_1"))


# ── 1. the refusal that replaced the silent fallback ──────────────────────────────────────────────
@pytest.mark.parametrize("kind", ["pct_gross", "earned", "pctearned", "flat_per_unit", "percent"])
def test_a_payout_kind_the_engine_cannot_price_is_refused_not_paid_as_flat(kind):
    with pytest.raises(PLE.UnknownInstallmentPayoutKind) as exc:
        PLE.normalize_kind(kind)
    # the refusal must be actionable: it names what was asked for AND what is available
    assert kind in str(exc.value)
    for known in PLE.INSTALLMENT_PAYOUT_KINDS:
        assert known in str(exc.value)


@pytest.mark.parametrize("given,want", [
    (None, "flat"), ("", "flat"), ("   ", "flat"),
    ("flat", "flat"), (" PCT_MRC ", "pct_mrc"), ("Pct_Earned", "pct_earned")])
def test_the_historic_default_and_the_known_kinds_still_read(given, want):
    assert PLE.normalize_kind(given) == want


@pytest.mark.parametrize("iline,stated", [
    ({"payout_kind": "pct_earned"}, False),          # the column does not exist yet
    ({"earned_pct": None}, False),                   # NULL is not a rate
    ({"earned_pct": ""}, False),
    ({"earned_pct": 0}, True),                       # deliberately zero IS a statement
    ({"earned_pct": 0.5}, True)])
def test_an_absent_rate_is_unstated_and_a_zero_rate_is_stated(iline, stated):
    assert PLE.rate_is_stated(iline) is stated


# ── 2. the split pays the sale once ───────────────────────────────────────────────────────────────
def test_tenant_a_fifty_fifty_pays_the_sale_once_with_its_own_multiplier():
    trigs = PLE.deferring_triggers([SCHED_A], LINES_A, "p-a")
    assert len(trigs) == 1
    assert PLE.line_is_deferred(ROW_A, trigs, matches=CE._rule_matches)
    would = CE._line_payout(ROW_A, RULE_A, {}, {}, {})
    assert would == 8.0
    idx = PLE.earned_index(_preview([(1.15, [(ROW_A, RULE_A, would)])]))
    earned, basis, n = _earned([ROW_A], idx)
    assert (basis, n) == (PLE.BASIS_PLAN_ENGINE, 1)
    assert earned == 9.2                                    # $8.00 x the rep's own 1.15
    m1, m3 = LINES_A["s-a"]
    assert PLE.month_amount(m1, earned) == 4.6
    assert PLE.month_amount(m3, earned) == 4.6
    assert round(PLE.month_amount(m1, earned) + PLE.month_amount(m3, earned), 2) == earned


def test_tenant_b_twentyfive_seventyfive_pays_its_own_sale_once_and_is_not_scaled():
    trigs = PLE.deferring_triggers([SCHED_B], LINES_B, "p-b")
    would = CE._line_payout(ROW_B, RULE_B, {}, {}, {})
    assert would == 12.0                                    # 10% of $120.00
    assert PLE.line_is_deferred(ROW_B, trigs, matches=CE._rule_matches)
    # the rep's multiplier is 2.0 and the rule is UNTIERED, so it must NOT be applied
    idx = PLE.earned_index(_preview([(2.0, [(ROW_B, RULE_B, would)])]))
    earned, basis, _ = _earned([ROW_B], idx)
    assert (earned, basis) == (12.0, PLE.BASIS_PLAN_ENGINE)
    m1, m4 = LINES_B["s-b"]
    assert (PLE.month_amount(m1, earned), PLE.month_amount(m4, earned)) == (3.0, 9.0)
    assert round(PLE.month_amount(m1, earned) + PLE.month_amount(m4, earned), 2) == earned


def test_one_tenants_schedule_never_defers_another_tenants_lines():
    a_trigs = PLE.deferring_triggers([SCHED_A], LINES_A, "p-a")
    b_trigs = PLE.deferring_triggers([SCHED_B], LINES_B, "p-b")
    assert not PLE.line_is_deferred(ROW_B, a_trigs, matches=CE._rule_matches)
    assert not PLE.line_is_deferred(ROW_A, b_trigs, matches=CE._rule_matches)
    # and a plan id that is not theirs defers nothing at all
    assert PLE.deferring_triggers([SCHED_A, SCHED_B], {**LINES_A, **LINES_B}, "p-other") == ()


def test_one_tenants_earned_dollars_are_never_credited_to_another_tenants_chain():
    idx = PLE.earned_index(_preview([(1.0, [(ROW_A, RULE_A, 8.0)])]))
    earned, basis, n = _earned([ROW_B], idx)
    assert (earned, basis, n) == (0.0, PLE.BASIS_UNRESOLVED, 0)


# ── 3. default OFF, and the refusals ──────────────────────────────────────────────────────────────
@pytest.mark.parametrize("scheds,lines", [
    ([], {}),
    ([{**SCHED_A, "is_active": False}], LINES_A),
    ([SCHED_A], {"s-a": [{"month_index": 1, "payout_kind": "pct_mrc", "mrc_pct": 0.05},
                         {"month_index": 3, "payout_kind": "flat", "flat_amount": 2.0}]}),
])
def test_a_plan_with_no_active_earned_month_defers_nothing(scheds, lines):
    assert PLE.deferring_triggers(scheds, lines, "p-a") == ()


@pytest.mark.parametrize("rule,code", [
    ({"id": "x", "qualifies": True, "payout_kind": "flat", "amount": 100.0}, PLE.REFUSE_FLAT_ONCE),
    ({"id": "banded", "qualifies": True, "payout_kind": "pct_price"}, PLE.REFUSE_RATIO_BAND),
    ({"id": "y", "qualifies": False, "payout_kind": "flat_per_unit"}, PLE.REFUSE_NOT_QUALIFYING),
])
def test_a_rule_whose_dollars_cannot_be_split_is_refused_with_a_reason(rule, code):
    ok, why = PLE.rule_is_deferrable(rule, {"banded"})
    assert (ok, why) == (False, code)
    assert len(PLE.REFUSE_DETAIL[why]) > 40          # a person-readable reason, in one place


def test_a_per_line_rule_is_splittable_with_and_without_a_ratio_ladder():
    assert PLE.rule_is_deferrable(RULE_A, {"banded"}) == (True, None)
    assert PLE.rule_is_deferrable(RULE_A, set()) == (True, None)


def test_a_line_the_plan_engine_did_not_defer_contributes_nothing():
    pv = {"by_rep": [{"tier_multiplier": 1.0, "rules": [{"tiered": True, "lines": [
        {"trans_id": "TA", "mdn": "5550001", "imei": "900001",
         "suppressed_by": "excluded", "would_have_paid": 99.0}]}]}]}
    assert PLE.earned_index(pv) == {}


def test_a_preview_without_per_line_detail_yields_no_earned_figure_rather_than_zero():
    assert PLE.earned_index({"by_rep": [{"tier_multiplier": 1.0, "rules": [{"tiered": True}]}]}) == {}
    assert PLE.earned_index({}) == {}
    assert PLE.earned_index(None) == {}


# ── 4. the two sides must select the SAME lines, or neither does ──────────────────────────────────
@pytest.mark.parametrize("field", PLE.TRIGGER_FIELDS_NOT_SHARED)
def test_a_schedule_triggered_on_a_field_only_the_plan_engine_resolves_is_refused(field):
    """`accessory` and `box_class` are stamped by the plan engine and NOT by the multi-month engine,
    so a split triggered on one would hold the activation pay back and never pay it out."""
    sched = {**SCHED_A, "trigger_match_field": field}
    assert PLE.schedule_can_defer(sched) == (False, PLE.REFUSE_TRIGGER_FIELD)
    assert PLE.deferring_triggers([sched], LINES_A, "p-a") == ()
    # still LISTED, so the engines can report it rather than silently ignoring it
    assert len(PLE.splitting_schedules([sched], LINES_A, "p-a")) == 1


@pytest.mark.parametrize("field", ["any", "activation_bucket", "contract_type", "department",
                                   "category", "product_desc", "sku", "trans_type"])
def test_a_schedule_triggered_on_a_shared_field_can_be_split(field):
    assert PLE.schedule_can_defer({**SCHED_A, "trigger_match_field": field}) == (True, None)


def test_a_contract_type_trigger_is_matched_on_the_row_the_installment_engine_would_see():
    """The plan engine stamps `_ct_resolved` for a tenant whose contract types are 'mapped'; the
    multi-month engine does not. Matching WITH the stamp would hold back lines the schedule never
    pays for, which costs the employee money in silence."""
    trig = ({"match_field": "contract_type", "match_op": "equals", "match_value": "premium"},)
    mapped_only = {"trans_id": "T5", "mdn": "", "serial_1": "1", "contract_type": "",
                   "_ct_resolved": "premium"}
    assert not PLE.line_is_deferred(mapped_only, trig, matches=CE._rule_matches)
    raw = {**mapped_only, "contract_type": "premium"}
    assert PLE.line_is_deferred(raw, trig, matches=CE._rule_matches)
