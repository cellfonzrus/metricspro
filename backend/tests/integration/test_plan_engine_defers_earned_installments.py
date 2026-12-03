"""Integration: the plan engine must HOLD BACK the lines an earned-split schedule will pay for.

Index §COMMCALC-90. This is the money half of the 50/50, and the one a unit test cannot reach: it
needs the real `commission_engine.preview()` reading real `commission_plan` / `commission_rule` /
`plan_installment_schedule` / `plan_installment_line` rows out of the database double
(docs/TESTING.md — there is no staging Supabase).

THE DEFECT IT REPRODUCES AS A REGRESSION. A percentage of EARNED commission is a SPLIT of dollars
the plan's own rules already pay at activation. With the schedule configured and nothing held back,
the rep is paid the full activation amount AND 50% + 50% in the installments — 200% of the sale. The
first assertion below is that the activation pay goes to $0.00 for exactly those lines, and that the
dollars held back are REPORTED rather than vanishing.

AND THE DEFAULT-OFF CONTROL. The same fixtures with a `pct_mrc` schedule instead of a `pct_earned`
one must pay EXACTLY as the engine always has — nothing held back, no `deferred` section at all.
"""
import pytest

from app.modules.commcalc import commission_engine as CE

ORG = "854f6d7b-6590-4e4d-88ab-646f560d4f4c"
OTHER = "11111111-2222-3333-4444-555555555555"
PERIOD = "October 2026"

PLAN = {"id": "p-1", "org_id": ORG, "name": "Split Plan", "is_active": True,
        "base_tier_metric": None}
PLAN_OTHER = {"id": "p-2", "org_id": OTHER, "name": "Other Tenant Plan", "is_active": True,
              "base_tier_metric": None}

#: $8.00 per matching device line, and a flat once-per-rep bonus that CANNOT be split by line.
RULE_BOX = {"id": "r-box", "org_id": ORG, "plan_id": "p-1", "label": "device box",
            "match_field": "department", "match_op": "equals", "match_value": "handsets",
            "qualifies": True, "payout_kind": "flat_per_unit", "amount": 8.0, "pct": 0.0,
            "tiered": False, "sort": 0}
RULE_BONUS = {"id": "r-bonus", "org_id": ORG, "plan_id": "p-1", "label": "monthly bonus",
              "match_field": "any", "match_op": "equals", "match_value": None,
              "qualifies": True, "payout_kind": "flat", "amount": 50.0, "pct": 0.0,
              "tiered": False, "sort": 1}
RULE_OTHER = {"id": "r-other", "org_id": OTHER, "plan_id": "p-2", "label": "device box",
              "match_field": "department", "match_op": "equals", "match_value": "handsets",
              "qualifies": True, "payout_kind": "flat_per_unit", "amount": 8.0, "pct": 0.0,
              "tiered": False, "sort": 0}

ASSIGN = {"id": "a-1", "org_id": ORG, "plan_id": "p-1", "scope": "default", "scope_value": None,
          "priority": 0}
ASSIGN_OTHER = {"id": "a-2", "org_id": OTHER, "plan_id": "p-2", "scope": "default",
                "scope_value": None, "priority": 0}

SCHED_EARNED = {"id": "s-1", "org_id": ORG, "plan_id": "p-1", "name": "50/50 on earned",
                "num_months": 3, "trigger_match_field": "department", "trigger_match_op": "equals",
                "trigger_match_value": "handsets", "gate_mode": "paid_residual",
                "gate_from_month": 2, "clawback_enabled": False, "effective_from": None,
                "effective_to": None, "eligible_sale_periods": [], "is_active": True}
LINES_EARNED = [
    {"id": "l-1", "org_id": ORG, "schedule_id": "s-1", "month_index": 1,
     "payout_kind": "pct_earned", "earned_pct": 0.5, "mrc_pct": 0, "flat_amount": 0},
    {"id": "l-3", "org_id": ORG, "schedule_id": "s-1", "month_index": 3,
     "payout_kind": "pct_earned", "earned_pct": 0.5, "mrc_pct": 0, "flat_amount": 0}]
LINES_MRC = [
    {"id": "l-1", "org_id": ORG, "schedule_id": "s-1", "month_index": 1,
     "payout_kind": "pct_mrc", "earned_pct": 0, "mrc_pct": 0.05, "flat_amount": 0},
    {"id": "l-3", "org_id": ORG, "schedule_id": "s-1", "month_index": 3,
     "payout_kind": "pct_mrc", "earned_pct": 0, "mrc_pct": 0.13, "flat_amount": 0}]

SALES = [
    {"org_id": ORG, "period": PERIOD, "trans_id": "T1", "trans_date": "2026-10-05",
     "salesperson": "ALI", "store": "Store One", "department": "handsets",
     "category": "phones", "product_desc": "a handset", "mdn": "5550001", "serial_1": "900001",
     "ext_price": 575.0, "gp": 100.0, "voided": None, "trans_type": "Sale"},
    {"org_id": ORG, "period": PERIOD, "trans_id": "T1", "trans_date": "2026-10-05",
     "salesperson": "ALI", "store": "Store One", "department": "airtime",
     "category": "plans", "product_desc": "a rate plan", "mdn": "5550001", "serial_1": "",
     "ext_price": 65.0, "gp": 0.0, "voided": None, "trans_type": "Sale"},
]
SALES_OTHER = [
    {"org_id": OTHER, "period": PERIOD, "trans_id": "X1", "trans_date": "2026-10-06",
     "salesperson": "BEA", "store": "Store Nine", "department": "handsets",
     "category": "phones", "product_desc": "a handset", "mdn": "5559999", "serial_1": "999999",
     "ext_price": 400.0, "gp": 80.0, "voided": None, "trans_type": "Sale"},
]


def _seed(fake, lines):
    fake.seed("commcalc.commission_plan", [PLAN, PLAN_OTHER])
    fake.seed("commcalc.commission_rule", [RULE_BOX, RULE_BONUS, RULE_OTHER])
    fake.seed("commcalc.commission_plan_assignment", [ASSIGN, ASSIGN_OTHER])
    fake.seed("commcalc.commission_tier", [])
    fake.seed("commcalc.plan_installment_schedule", [SCHED_EARNED])
    fake.seed("commcalc.plan_installment_line", lines)
    fake.seed("commcalc.raw_sales", SALES + SALES_OTHER)
    return fake


@pytest.fixture
def earned(fake_supabase):
    return _seed(fake_supabase, LINES_EARNED)


@pytest.fixture
def mrc(fake_supabase):
    return _seed(fake_supabase, LINES_MRC)


def _rep(result, name="ALI"):
    return next((r for r in (result.get("by_rep") or []) if r["rep"].upper() == name), None)


def test_the_activation_pay_of_the_split_lines_is_held_back(earned):
    out = CE.preview(earned, ORG, PERIOD, detail=True)
    rep = _rep(out)
    assert rep is not None, out.get("note")
    box = next(r for r in rep["rules"] if r["rule_id"] == "r-box")
    assert box["matched_lines"] == 1                      # the line still SHOWS
    assert box["payout"] == 0.0                           # and pays nothing at activation
    line = box["lines"][0]
    assert line["suppressed"] is True
    assert line["suppressed_by"] == "deferred_installments"
    assert line["would_have_paid"] == 8.0                 # the earned figure, published
    assert line["amount"] == 0.0


def test_the_dollars_held_back_are_reported_not_vanished(earned):
    out = CE.preview(earned, ORG, PERIOD, detail=True)
    gate = out.get("pay_gate") or {}
    assert gate.get("deferred", {}).get("lines") == 1
    assert gate["deferred"]["amount_suppressed"] == 8.0
    assert gate["deferred"]["by_rep"].get("ALI") == 8.0


def test_the_once_per_rep_bonus_is_refused_by_name_and_still_paid(earned):
    """A flat bonus belongs to no single line, so it cannot be split — it must keep paying in full
    and say so, rather than being held back and paying the rep $0.00 for it."""
    out = CE.preview(earned, ORG, PERIOD, detail=True)
    rep = _rep(out)
    bonus = next(r for r in rep["rules"] if r["rule_id"] == "r-bonus")
    assert bonus["payout"] == 50.0
    refused = (out.get("pay_gate") or {}).get("deferred", {}).get("refused") or []
    codes = {(r.get("rule_id"), r.get("code")) for r in refused}
    assert ("r-bonus", "rule_pays_once_per_rep") in codes
    assert any("once per rep" in (r.get("detail") or "").lower() for r in refused)


def test_only_the_lines_the_trigger_covers_are_held_back(earned):
    """The rate-plan line of the same activation matches no paying rule and is not in the split."""
    out = CE.preview(earned, ORG, PERIOD, detail=True)
    rep = _rep(out)
    box = next(r for r in rep["rules"] if r["rule_id"] == "r-box")
    assert [l["product"] for l in box["lines"]] == ["a handset"]


def test_another_tenants_schedule_never_holds_back_this_tenants_pay(earned):
    """ORG's schedule must not reach OTHER's plan — OTHER pays its $8.00 at activation as always."""
    out = CE.preview(earned, OTHER, PERIOD, detail=True)
    rep = _rep(out, "BEA")
    assert rep is not None, out.get("note")
    box = next(r for r in rep["rules"] if r["rule_id"] == "r-other")
    assert box["payout"] == 8.0
    assert not (box["lines"][0].get("suppressed"))
    assert ((out.get("pay_gate") or {}).get("deferred") or {}).get("lines", 0) == 0


# ── THE DEFAULT-OFF CONTROL ──────────────────────────────────────────────────────────────────────
def test_a_pct_mrc_schedule_holds_nothing_back_and_pays_exactly_as_before(mrc):
    out = CE.preview(mrc, ORG, PERIOD, detail=True)
    rep = _rep(out)
    box = next(r for r in rep["rules"] if r["rule_id"] == "r-box")
    assert box["payout"] == 8.0
    assert not box["lines"][0].get("suppressed")
    gate = out.get("pay_gate") or {}
    assert (gate.get("deferred") or {}).get("lines", 0) == 0
    assert (gate.get("deferred") or {}).get("refused") in (None, [])


def test_the_rep_total_differs_by_exactly_the_split_amount(earned):
    """The one number that matters: the activation pay drops by the dollars the split will pay, and
    by nothing else. The SAME fixtures are read twice — once with the earned split configured and
    once with a pct_mrc schedule in its place — so nothing but the month rows differs."""
    with_split = _rep(CE.preview(earned, ORG, PERIOD, detail=True))["total_payout"]
    earned.seed("commcalc.plan_installment_line", LINES_MRC)
    without = _rep(CE.preview(earned, ORG, PERIOD, detail=True))["total_payout"]
    assert round(without - with_split, 2) == 8.0
    assert without == 58.0          # $8.00 device line + the $50.00 once-per-rep bonus
    assert with_split == 50.0       # the bonus alone; the $8.00 is waiting in the schedule


def test_a_schedule_triggered_on_a_field_only_this_engine_resolves_holds_nothing_back(fake_supabase):
    """THE DOUBLE-PAY HOLE, CLOSED. `box_class` is stamped by the plan engine and NOT by the
    multi-month engine, so a split triggered on it would hold the activation pay back here and never
    pay it out there. Both sides consult ONE predicate and refuse it — nothing is held back, the
    plan pays in full, and the schedule is REPORTED by name."""
    fake = _seed(fake_supabase, LINES_EARNED)
    fake.seed("commcalc.plan_installment_schedule",
              [{**SCHED_EARNED, "trigger_match_field": "box_class",
                "trigger_match_op": "in", "trigger_match_value": "phone,tablet"}])
    out = CE.preview(fake, ORG, PERIOD, detail=True)
    rep = _rep(out)
    box = next(r for r in rep["rules"] if r["rule_id"] == "r-box")
    assert box["payout"] == 8.0                     # paid in full at activation
    assert not box["lines"][0].get("suppressed")
    gate = out.get("pay_gate") or {}
    assert (gate.get("deferred") or {}).get("lines", 0) == 0
    refused = (gate.get("deferred") or {}).get("refused") or []
    assert any(r.get("code") == "trigger_field_not_shared" for r in refused), refused
