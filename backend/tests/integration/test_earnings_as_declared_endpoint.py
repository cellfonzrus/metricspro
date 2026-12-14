"""Integration: the real drill-down serves a rep's earnings laid out as the plan declares them.

Owner 2026-12-09: *"Rep Incentive Report does not clearly give how much comm a sales rep has enerned
based on the pdf we geenrated, make it simple exactly as we declared the commission it should be
displayed the same way"*. Index §COMMCALC-117.

A unit test on `lay_out` cannot reach this defect, because `lay_out` is new and was never wrong. What
was wrong is that the per-rep page composed its own list — so the test that matters drives the REAL
`commission_drilldown.explain_rep` over the database double, and checks the block it serves against
the REAL `payout_structure.build_doc` declaration for the same plan.
"""
import pytest

from app.modules.commcalc import commission_drilldown as DD
from app.modules.commcalc import commission_engine as CE
from app.modules.commcalc import commission_statement as CS
from app.modules.commcalc import payout_structure as PS

ORG = "854f6d7b-6590-4e4d-88ab-646f560d4f4c"
OTHER = "11111111-2222-3333-4444-555555555555"
PERIOD = "December 2026"

PLAN = {"id": "p1", "org_id": ORG, "name": "Example Plan", "is_active": True,
        "commission_basis": "rules", "effective_from": None, "effective_to": None,
        "base_tier_metric": None}
OTHER_PLAN = {"id": "p2", "org_id": OTHER, "name": "Other Tenant Plan", "is_active": True,
              "commission_basis": "rules", "effective_from": None, "effective_to": None,
              "base_tier_metric": None}

#: three paying rules and one tracked-only, in a deliberate sort order
RULES = [
    {"id": "r-first", "org_id": ORG, "plan_id": "p1", "label": "First item",
     "match_field": "department", "match_op": "equals", "match_value": "alpha", "qualifies": True,
     "payout_kind": "flat_per_unit", "amount": 8.0, "pct": 0.0, "tiered": False, "sort": 0},
    {"id": "r-second", "org_id": ORG, "plan_id": "p1", "label": "Second item",
     "match_field": "department", "match_op": "equals", "match_value": "beta", "qualifies": True,
     "payout_kind": "flat_per_unit", "amount": 4.0, "pct": 0.0, "tiered": False, "sort": 1},
    {"id": "r-third", "org_id": ORG, "plan_id": "p1", "label": "Third item",
     "match_field": "department", "match_op": "equals", "match_value": "gamma", "qualifies": True,
     "payout_kind": "flat_per_unit", "amount": 3.0, "pct": 0.0, "tiered": False, "sort": 2},
    {"id": "r-track", "org_id": ORG, "plan_id": "p1", "label": "Tracked only",
     "match_field": "department", "match_op": "equals", "match_value": "delta", "qualifies": False,
     "payout_kind": "flat_per_unit", "amount": 0.0, "pct": 0.0, "tiered": False, "sort": 3},
]
OTHER_RULE = {"id": "r-other", "org_id": OTHER, "plan_id": "p2", "label": "Other item",
              "match_field": "department", "match_op": "equals", "match_value": "alpha",
              "qualifies": True, "payout_kind": "flat_per_unit", "amount": 99.0, "pct": 0.0,
              "tiered": False, "sort": 0}

ASSIGN = [{"id": "a1", "org_id": ORG, "plan_id": "p1", "scope": "default", "scope_value": None,
           "priority": 0},
          {"id": "a2", "org_id": OTHER, "plan_id": "p2", "scope": "default", "scope_value": None,
           "priority": 0}]

REP = "DOE, JANE"
OTHER_REP = "ROE, RICHARD"


def sale(sid, org, rep, dept, price=100.0):
    return {"id": sid, "org_id": org, "period": PERIOD, "trans_date": "2026-12-03",
            "salesperson": rep, "store": "S1", "department": dept, "ext_price": price,
            "quantity": 1, "trans_id": sid}


@pytest.fixture
def db(fake_supabase):
    fake_supabase.seed("commcalc.commission_plan", [PLAN, OTHER_PLAN])
    fake_supabase.seed("commcalc.commission_rule", RULES + [OTHER_RULE])
    fake_supabase.seed("commcalc.commission_tier", [])
    fake_supabase.seed("commcalc.commission_plan_assignment", ASSIGN)
    fake_supabase.seed("commcalc.store_mapping", [
        {"id": "m1", "org_id": ORG, "store_code": "s1", "store_name": "S1", "market": "M",
         "is_active": True}])
    fake_supabase.seed("storeops.employees", [])
    # ONLY the first item sells. The second and third are declared and earn nothing — the whole point.
    fake_supabase.seed("commcalc.raw_sales", [sale("s1", ORG, REP, "alpha"),
                                              sale("s2", ORG, REP, "alpha"),
                                              sale("s9", OTHER, OTHER_REP, "alpha")])
    return fake_supabase


def served(db, org=ORG, rep=REP):
    out = DD.explain_rep(db, org, PERIOD, rep)
    return out, ((out.get("plan_component") or {}).get("as_declared"))


class TestTheServedLayout:
    def test_the_block_is_served_at_all(self, db):
        _out, ad = served(db)
        assert ad is not None, _out.get("note")

    def test_every_declared_item_is_present_in_the_plans_own_order(self, db):
        """★ The owner's defect, as a regression: the page used to carry only what paid, in the
        engine's payout order."""
        _out, ad = served(db)
        assert [i["rule_id"] for i in ad["items"]] == \
            ["r-first", "r-second", "r-third", "r-track"]

    def test_the_item_that_sold_is_priced_from_the_engine(self, db):
        _out, ad = served(db)
        first = next(i for i in ad["items"] if i["rule_id"] == "r-first")
        assert (first["units"], first["amount"], first["earned"]) == (2, 16.0, True)

    def test_the_declared_items_that_sold_nothing_are_present_at_zero(self, db):
        _out, ad = served(db)
        zeros = [i for i in ad["items"] if i["rule_id"] in ("r-second", "r-third")]
        assert [(i["amount"], i["earned"], i["pays"]) for i in zeros] == \
            [(0.0, False, True), (0.0, False, True)]

    def test_the_tracked_only_item_is_present_and_flagged(self, db):
        _out, ad = served(db)
        tracked = next(i for i in ad["items"] if i["rule_id"] == "r-track")
        assert tracked["pays"] is False and tracked["why"]

    def test_it_ties_to_the_engines_own_total(self, db):
        _out, ad = served(db)
        assert ad["ties"] is True and ad["discrepancy"] == 0.0
        assert ad["totals"]["engine_total"] == 16.0


class TestTheWordsAreTheHandoutsOwn:
    def test_each_served_string_is_identical_to_the_structure_documents(self, db):
        """One set of strings, printed twice — so a rate cannot read one way on the handout and
        another on the statement."""
        _out, ad = served(db)
        plans, _ready = CE._load_plans(db, ORG)
        declared = PS.build_doc(plans, plan_id="p1", as_of=None)["plans"][0]
        by_id = {i["rule_id"]: i for i in declared["pay_items"] + declared["no_pay_items"]}
        for item in ad["items"]:
            src = by_id[item["rule_id"]]
            for key in ("what", "condition"):
                assert item[key] == src[key]


class TestThePdfStatementPrintsTheSameLayout:
    def test_the_statement_model_carries_the_block(self, db):
        out, _ad = served(db)
        doc = CS.build_statement(out, tenant_name="Example", rep_name=REP, period=PERIOD)
        assert (doc.get("as_declared") or {}).get("items")

    def test_the_statements_earned_list_keeps_its_own_meaning(self, db):
        """`earned` means the rows that EARNED — the range CSV and the bucket rollup read it that
        way. The declaration layout was ADDED beside it, not substituted for it."""
        out, _ad = served(db)
        doc = CS.build_statement(out, tenant_name="Example", rep_name=REP, period=PERIOD)
        assert all(i.get("amount") not in ("$0.00", None) for i in doc["earned"])


class TestEveryTenant:
    def test_the_other_tenant_gets_its_own_declaration_and_figures(self, db):
        _out, ad = served(db, org=OTHER, rep=OTHER_REP)
        assert ad is not None
        assert [i["rule_id"] for i in ad["items"]] == ["r-other"]
        assert ad["items"][0]["amount"] == 99.0

    def test_one_tenants_declaration_never_appears_in_anothers_layout(self, db):
        _o1, a1 = served(db)
        _o2, a2 = served(db, org=OTHER, rep=OTHER_REP)
        assert not ({i["rule_id"] for i in a1["items"]} & {i["rule_id"] for i in a2["items"]})
        assert a1["plan_name"] == "Example Plan" and a2["plan_name"] == "Other Tenant Plan"

    def test_a_rep_with_no_plan_gets_no_layout_rather_than_an_empty_one(self, db):
        db.seed("commcalc.commission_plan_assignment", [])
        _out, ad = served(db)
        assert ad is None
