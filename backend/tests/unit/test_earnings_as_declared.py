"""UNIT: a rep's earnings are laid out exactly as the plan declares them (index §COMMCALC-117).

Owner 2026-12-09: *"Rep Incentive Report does not clearly give how much comm a sales rep has enerned
based on the pdf we geenrated, make it simple exactly as we declared the commission it should be
displayed the same way"*.

Every label, rate and threshold here is invented in this file, so these tests prove the MECHANISM and
would keep passing if any tenant re-wrote its plan tomorrow.
"""
import pytest

from app.modules.commcalc import earnings_as_declared as EAD
from app.modules.commcalc import payout_structure as PS


def rule(rid, label, *, kind="flat_per_unit", amount=0.0, pct=0.0, tiered=False, qualifies=True,
         value="widgets", sort=0):
    return {"id": rid, "label": label, "payout_kind": kind, "amount": amount, "pct": pct,
            "tiered": tiered, "qualifies": qualifies, "match_field": "department",
            "match_op": "equals", "match_value": value, "sort": sort}


PLAN = {
    "id": "P1", "name": "Example Plan", "is_active": True,
    "assignments": [{"scope": "default", "scope_value": None, "priority": 0}], "tiers": [],
    "rules": [rule("r1", "First", amount=8.0, sort=0),
              rule("r2", "Second", kind="pct_gp", pct=0.1, tiered=True, sort=1),
              rule("r3", "Third", amount=4.0, sort=2),
              rule("r4", "Tracked only", amount=0.0, qualifies=False, sort=3)],
}


@pytest.fixture()
def declared():
    return PS.build_doc([PLAN], tenant_name="Example", as_of=None)["plans"][0]


def eng(rid, payout, units=1, tiered=False, label="x"):
    return {"rule_id": rid, "label": label, "payout": payout, "qualifying_units": units,
            "matched_lines": units, "tiered": tiered, "qualifies": True}


class TestTheDeclarationIsTheLayout:
    def test_the_order_is_the_plans_own_not_the_engines(self, declared):
        """The engine hands its rows payout-descending. The page must not."""
        out = EAD.lay_out(declared, [eng("r2", 150.0, 30, tiered=True), eng("r1", 80.0, 10)])
        assert [i["rule_id"] for i in out["items"]] == ["r1", "r2", "r3", "r4"]

    def test_the_words_are_the_declarations_copied(self, declared):
        out = EAD.lay_out(declared, [])
        for decl, item in zip(declared["pay_items"], out["items"]):
            for key in ("what", "condition", "rate", "frequency", "scope"):
                assert item[key] == decl[key]

    def test_the_join_is_on_identity_so_a_renamed_rule_keeps_its_money(self, declared):
        out = EAD.lay_out(declared, [eng("r1", 80.0, 10, label="renamed entirely")])
        got = next(i for i in out["items"] if i["rule_id"] == "r1")
        assert (got["units"], got["amount"]) == (10, 80.0)

    def test_a_declared_item_with_no_activity_is_present_at_zero(self, declared):
        """★ The owner's defect. 'I sold none of that' must not look like 'that is not in my plan'."""
        out = EAD.lay_out(declared, [eng("r1", 80.0, 10)])
        third = next(i for i in out["items"] if i["rule_id"] == "r3")
        assert (third["units"], third["amount"], third["earned"], third["pays"]) == (0, 0.0, False, True)

    def test_a_declared_item_that_does_not_pay_is_on_the_page_with_its_reason(self, declared):
        out = EAD.lay_out(declared, [])
        tracked = next(i for i in out["items"] if i["rule_id"] == "r4")
        assert tracked["pays"] is False
        assert "does not pay" in (tracked["why"] or "")

    def test_measured_at_zero_is_distinguishable_from_never_measured(self, declared):
        out = EAD.lay_out(declared, [eng("r3", 0.0, 0)])
        measured = next(i for i in out["items"] if i["rule_id"] == "r3")
        unmeasured = next(i for i in out["items"] if i["rule_id"] == "r1")
        assert measured["measured"] is True and measured["earned"] is False
        assert unmeasured["measured"] is False


class TestMoneyWithNoDeclaration:
    def test_an_earned_rule_the_plan_does_not_describe_is_reported(self, declared):
        out = EAD.lay_out(declared, [eng("ghost", 25.0, 2, label="Ghost")])
        assert [(u["rule_id"], u["amount"]) for u in out["undeclared"]] == [("ghost", 25.0)]

    def test_it_is_not_folded_into_a_declared_item(self, declared):
        out = EAD.lay_out(declared, [eng("ghost", 25.0, 2)])
        assert all(i["amount"] == 0.0 for i in out["items"])

    def test_a_row_with_no_rule_identity_is_reported_rather_than_attributed(self, declared):
        out = EAD.lay_out(declared, [{"label": "No id at all", "payout": 9.0, "matched_lines": 1}])
        assert len(out["undeclared"]) == 1 and out["undeclared"][0]["rule_id"] is None

    def test_the_bucket_is_empty_not_absent_when_there_is_nothing_undeclared(self, declared):
        assert EAD.lay_out(declared, [eng("r1", 8.0)])["undeclared"] == []


class TestItReconcilesOutLoud:
    def test_the_split_is_the_engines_own(self, declared):
        out = EAD.lay_out(declared, [eng("r1", 80.0, 10), eng("r2", 150.0, 30, tiered=True)],
                          tier_multiplier=1.15)
        assert (out["totals"]["base"], out["totals"]["tiered"]) == (80.0, 150.0)
        assert out["totals"]["declared"] == 252.5

    def test_the_multiplier_is_its_own_line(self, declared):
        out = EAD.lay_out(declared, [eng("r2", 100.0, 10, tiered=True)], tier_multiplier=0.75)
        assert out["totals"]["tier_multiplier"] == 0.75
        assert (out["totals"]["tiered"], out["totals"]["tiered_scaled"]) == (100.0, 75.0)

    def test_no_multiplier_scales_nothing(self, declared):
        """An unmeasured tier is not a tier of 1.0 quietly applied (the §COMMCALC-116 lesson)."""
        out = EAD.lay_out(declared, [eng("r2", 100.0, 10, tiered=True)])
        assert out["totals"]["tier_multiplier"] is None
        assert out["totals"]["declared"] == 100.0

    def test_a_setup_fee_is_its_own_line(self, declared):
        out = EAD.lay_out(declared, [eng("r1", 10.0)], setup_fee=5.0, engine_total=15.0)
        assert out["totals"]["setup_fee"] == 5.0 and out["ties"] is True

    def test_a_mismatch_is_stated_with_the_difference(self, declared):
        out = EAD.lay_out(declared, [eng("r1", 10.0)], engine_total=42.0)
        assert out["ties"] is False and out["discrepancy"] == 32.0

    def test_ties_is_none_when_no_total_was_handed_over(self, declared):
        """A check nobody ran is not a check that passed."""
        out = EAD.lay_out(declared, [eng("r1", 10.0)])
        assert out["ties"] is None and out["discrepancy"] is None

    def test_an_undeclared_amount_counts_toward_the_reconciliation(self, declared):
        """Otherwise a plan paying outside its declaration would still appear to tie."""
        out = EAD.lay_out(declared, [eng("r1", 10.0), eng("ghost", 5.0)], engine_total=15.0)
        assert out["ties"] is True


class TestEdgesAndEveryTenant:
    def test_an_empty_declaration_says_so_rather_than_implying_a_tie(self):
        out = EAD.lay_out({"name": "Empty", "pay_items": [], "no_pay_items": []}, [])
        assert (out["items"], out["undeclared"], out["totals"]["declared"]) == ([], [], 0.0)

    def test_none_inputs_do_not_raise(self):
        out = EAD.lay_out(None, None)
        assert out["items"] == [] and out["ties"] is None

    def test_a_non_numeric_payout_reads_as_zero_rather_than_raising(self, declared):
        out = EAD.lay_out(declared, [{"rule_id": "r1", "payout": "n/a", "matched_lines": 1}])
        assert next(i for i in out["items"] if i["rule_id"] == "r1")["amount"] == 0.0

    def test_two_rules_sharing_a_label_keep_separate_money(self):
        """Why the join may never fall back to the label."""
        plan = {**PLAN, "rules": [rule("a", "Same name", amount=5.0, sort=0),
                                  rule("b", "Same name", amount=7.0, sort=1)]}
        decl = PS.build_doc([plan], as_of=None)["plans"][0]
        out = EAD.lay_out(decl, [{"rule_id": "a", "payout": 5.0, "matched_lines": 1},
                                 {"rule_id": "b", "payout": 7.0, "matched_lines": 1}])
        assert [(i["rule_id"], i["amount"]) for i in out["items"]] == [("a", 5.0), ("b", 7.0)]

    def test_no_tenant_or_carrier_vocabulary_decides_the_layout(self):
        """RULE TWO + every tenant (owner directive 2026-10-30): renaming everything changes nothing
        structural, because the module reads only each plan's own declaration."""
        renamed = {**PLAN, "name": "zzz",
                   "rules": [{**r, "label": f"q{n}"} for n, r in enumerate(PLAN["rules"])]}
        decl = PS.build_doc([renamed], as_of=None)["plans"][0]
        out = EAD.lay_out(decl, [{"rule_id": "r1", "payout": 8.0, "matched_lines": 1}])
        assert [i["rule_id"] for i in out["items"]] == ["r1", "r2", "r3", "r4"]
        assert out["totals"]["declared"] == 8.0
