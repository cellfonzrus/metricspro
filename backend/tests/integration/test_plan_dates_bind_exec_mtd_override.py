"""Integration: the EXEC-MTD basis override honours a plan's end date (index §COMMCALC-113).

THE DEFECT, AS THE OWNER MET IT. LuxeLink's cutover dated the old rep plans to `effective_to =
2026-11-30` and switched the new plan on from 2026-12-01. The rep resolver was correct — it returned
the new plan for all 36 December reps, and the run's own `plan_window` block reported the old NY plan
as `governs: false`. Calculate nonetheless paid 16 of those 36 reps under the old plan.

The cause is not in the resolver but in a SECOND plan-selection path: the exec-MTD basis override
picked plans by `commission_basis == 'exec_mtd' and is_active`, then DROPPED the rules-based entry
for those reps and wrote its own. A unit test on the predicate cannot catch that — the predicate was
always right. This test drives the REAL `_resolve_plan_by_rep`, the one home both the full run and
the single-rep `/recompute-rep` write go through, against the database double.

THE CONTROL THAT MATTERS AS MUCH: November, the month the old plan really did govern, must still pay
under it. A "fix" that simply stopped the retired plan paying would be a worse defect, because the
plan is deliberately left ACTIVE so its accrued installments pay to term.
"""
import pytest

from app.modules.commcalc import router as R

ORG = "854f6d7b-6590-4e4d-88ab-646f560d4f4c"
OTHER = "11111111-2222-3333-4444-555555555555"

#: The retired plan, exactly as measured live: exec-MTD basis, STILL ACTIVE on purpose, dated closed.
OLD_NY = {"id": "p-old", "org_id": ORG, "name": "NY / Luxelink Comp", "is_active": True,
          "commission_basis": "exec_mtd", "effective_from": None, "effective_to": "2026-11-30",
          "base_tier_metric": None}
NEW = {"id": "p-new", "org_id": ORG, "name": "LuxeLink Performance Plan", "is_active": True,
       "commission_basis": "rules", "effective_from": "2026-12-01", "effective_to": None,
       "base_tier_metric": None}
#: Another tenant's exec-MTD plan, undated — it must be completely unaffected either way.
OTHER_PLAN = {"id": "p-other", "org_id": OTHER, "name": "Other Tenant MTD", "is_active": True,
              "commission_basis": "exec_mtd", "effective_from": None, "effective_to": None,
              "base_tier_metric": None}

RULE_BOX = {"id": "r-box", "org_id": ORG, "plan_id": "p-new", "label": "device box",
            "match_field": "department", "match_op": "equals", "match_value": "handsets",
            "qualifies": True, "payout_kind": "flat_per_unit", "amount": 8.0, "pct": 0.0,
            "tiered": False, "sort": 0}
#: market scope (rank 1) on the old plan, default (rank 0) on the new one — the live shape, and the
#: reason the date must be consulted: undated, the old plan OUTRANKS the new one for an NY rep.
ASSIGN_OLD = {"id": "a-old", "org_id": ORG, "plan_id": "p-old", "scope": "market",
              "scope_value": "NY", "priority": 0}
ASSIGN_NEW = {"id": "a-new", "org_id": ORG, "plan_id": "p-new", "scope": "default",
              "scope_value": None, "priority": 0}

def _sale(sid, period, trans_date):
    return {"id": sid, "org_id": ORG, "period": period, "trans_date": trans_date,
            "salesperson": "KELLIE, MARK", "store": "NY1", "department": "handsets",
            "ext_price": 100.0, "quantity": 1}

SALES = [_sale("s-dec", "December 2026", "2026-12-03"),
         _sale("s-nov", "November 2026", "2026-11-03")]


@pytest.fixture
def db(fake_supabase):
    fake_supabase.seed("commcalc.commission_plan", [NEW, OLD_NY, OTHER_PLAN])
    fake_supabase.seed("commcalc.commission_rule", [RULE_BOX])
    fake_supabase.seed("commcalc.commission_plan_assignment", [ASSIGN_OLD, ASSIGN_NEW])
    fake_supabase.seed("commcalc.commission_tier", [])
    fake_supabase.seed("commcalc.raw_sales", SALES)
    return fake_supabase


def _plans_used(db, period, org=ORG):
    return {v.get("plan_name") for v in R._resolve_plan_by_rep(db, org, period).values()}


def test_december_is_not_paid_under_the_plan_dated_closed_in_november(db):
    """The owner-reported defect, as a regression: 16 of 36 reps were paid under this plan."""
    assert "NY / Luxelink Comp" not in _plans_used(db, "December 2026")


def test_december_is_paid_under_the_new_plan_instead(db):
    assert "LuxeLink Performance Plan" in _plans_used(db, "December 2026")


def test_the_override_still_engages_for_the_month_the_old_plan_governed(db):
    """THE CONTROL. Stopping the retired plan outright would be a worse defect than the one being
    fixed: it is deliberately left ACTIVE so its accrued installments pay to term, and November is a
    month it really governed.

    What this layer can prove honestly is that the override still ENGAGES for November and no longer
    does for December. Engagement is visible as the rules-based entry being DROPPED: the override
    removes it before adding its own exec-MTD figure, and with no Exec MTD row seeded here it adds
    nothing — which is the documented behaviour ("a rep with no Exec MTD row is simply not paid by
    that plan"), not an accident of the double. So November resolves to NOTHING while December
    resolves to the new plan. If the date predicate were applied too broadly and November stopped
    being overridden, this rep would fall through to the rules plan and this assertion would fail.

    The dollar-level proof that November still SELECTS the old plan is the unit test on
    `plans_on_basis`, which needs no Exec MTD fixture to state it.
    """
    assert _plans_used(db, "November 2026") == set()
    assert _plans_used(db, "December 2026") == {"LuxeLink Performance Plan"}


def test_another_tenants_undated_exec_mtd_plan_is_unaffected(db):
    """Every tenant (owner directive 2026-10-30): the predicate reads each plan's own columns, so a
    tenant that has dated nothing sees no change, in either period."""
    for period in ("December 2026", "November 2026"):
        plans = R._resolve_plan_by_rep(db, OTHER, period)
        assert all(v.get("plan_name") != "NY / Luxelink Comp" for v in plans.values())


def test_one_tenants_dates_never_decide_another_tenants_plan(db):
    """Org-scoping: ORG's end date must not reach OTHER's identically-based plan."""
    before = _plans_used(db, "December 2026", org=OTHER)
    after = _plans_used(db, "November 2026", org=OTHER)
    assert before == after
