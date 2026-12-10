"""UNIT: a rep is shown WHICH BANDS THEY ARE ON, and never a not-applicable printed as 100%.

Owner 2026-12-09: *"teh rep commision is showing 100% as thier tier on luxelink it shoudl show
whioch accessory tier they fall under and which activatiomn tier they fall under till todays date
... and the employee dashboard shoudl show them how far they are from reaching teh top tier"*.

Every threshold here is invented in this file. No tenant's ladder appears, so these tests prove the
mechanism and would keep passing if LuxeLink re-banded tomorrow. Index §COMMCALC-116.
"""
import pytest

from app.modules.commcalc import plan_productivity as PP
from app.modules.commcalc import plan_tier_targets as TT


def band(min_ratio, mult=None, pct=None, label=None, rule_id=None,
         metric="boxes_per_100_hours"):
    return {"min_ratio": min_ratio, "multiplier": mult, "tier_pct": pct, "label": label,
            "rule_id": rule_id, "ratio_metric": metric}


PROD = [band(0, mult=0.75), band(20, mult=1.00), band(30, mult=1.15)]
ACC = [band(0, pct=0.08, rule_id="r1", metric="accessory_dollars_per_box"),
       band(15, pct=0.10, rule_id="r1", metric="accessory_dollars_per_box"),
       band(25, pct=0.12, rule_id="r1", metric="accessory_dollars_per_box")]


@pytest.fixture()
def prod_ladder():
    return TT.ladder(PROD, metric_key="boxes_per_100_hours")


@pytest.fixture()
def acc_ladder():
    return TT.ladder(ACC, metric_key="accessory_dollars_per_box", rule_id="r1")


def measured(v):
    return {"basis": PP.MEASURED, "value": v, "reason": PP.REASONS[PP.MEASURED]}


def unmeasured(basis=PP.NOT_MEASURED_NO_DENOMINATOR):
    return {"basis": basis, "value": None, "reason": PP.REASONS[basis]}


# ── select_top_tier ──────────────────────────────────────────────────────────────────────────────
def test_top_tier_is_the_highest_threshold_not_the_last_row():
    assert PP.select_top_tier(PROD, 24.0, PP.MEASURED)[0]["min_ratio"] == 30
    assert PP.select_top_tier(list(reversed(PROD)), 24.0, PP.MEASURED)[0]["min_ratio"] == 30


def test_top_tier_is_named_for_an_unmeasured_rep_with_their_own_basis():
    """THE POINT OF THE FUNCTION: the highest band is a fact about the PLAN, so it is answerable
    when the rep's own figure is not — unlike `select_next_tier`, which refuses."""
    top, why = PP.select_top_tier(PROD, None, PP.NOT_MEASURED_NO_DENOMINATOR)
    assert top["min_ratio"] == 30
    assert why == PP.NOT_MEASURED_NO_DENOMINATOR
    assert PP.select_next_tier(PROD, None, PP.NOT_MEASURED_NO_DENOMINATOR)[0] is None


def test_no_ladder_has_no_top_band():
    assert PP.select_top_tier([], 1.0, PP.MEASURED) == (None, PP.NO_RATIO_TIERS)
    assert PP.select_top_tier([{"min_count": 9, "multiplier": 2}], 1.0, PP.MEASURED) == (
        None, PP.NO_RATIO_TIERS)


def test_top_tier_agrees_with_select_tier_above_every_threshold():
    assert (PP.select_top_tier(PROD, 99.0, PP.MEASURED)[0]
            is PP.select_tier(PROD, 99.0, PP.MEASURED)[0])


# ── standing(): the distance to the top ──────────────────────────────────────────────────────────
def test_standing_carries_top_band_and_distance(prod_ladder):
    st = TT.standing(prod_ladder, measured(24.0))
    assert (st["tier"], st["of"]) == (2, 3)
    assert st["top"]["tier"] == 3
    assert st["at_top"] is False
    assert st["to_top_ratio"] == 6.0


def test_a_rep_on_the_top_band_has_no_distance_not_a_zero_one(prod_ladder):
    st = TT.standing(prod_ladder, measured(31.0))
    assert st["at_top"] is True
    assert st["to_top_ratio"] is None, "0.0 would read as a target they have yet to hit"


def test_unmeasured_rep_gets_the_top_band_but_never_a_distance(prod_ladder):
    st = TT.standing(prod_ladder, unmeasured())
    assert st["top"]["tier"] == 3
    assert st["to_top_ratio"] is None
    assert st["at_top"] is None, "False would assert something we cannot know"


def test_below_every_band_still_gets_both_targets():
    lad = TT.ladder(PROD[1:], metric_key="boxes_per_100_hours")
    st = TT.standing(lad, measured(5.0))
    assert st["basis"] == PP.BELOW_LOWEST_TIER
    assert (st["to_next_ratio"], st["to_top_ratio"], st["of"]) == (15.0, 25.0, 2)


def test_single_band_ladder_is_both_current_and_top():
    lad = TT.ladder([band(0, mult=1.0)], metric_key="boxes_per_100_hours")
    st = TT.standing(lad, measured(4.0))
    assert st["tier"] == 1 and st["top"]["tier"] == 1
    assert st["next"] is None and st["at_top"] is True


def test_no_ladder_standing_says_so(prod_ladder):
    st = TT.standing([], measured(24.0))
    assert st["top"] is None and st["of"] == 0
    assert st["message"] == TT.NO_LADDER_MESSAGE


# ── tier_display(): the three answers ────────────────────────────────────────────────────────────
def plan_row(prod_ladder, acc_ladder, prod_value=24.0, acc_value=16.0):
    return {"rep": "A", "plan_name": "Plan",
            "standing": TT.standing(prod_ladder, measured(prod_value)),
            "rule_standings": [{"rule": "Accessories",
                                "standing": TT.standing(acc_ladder, measured(acc_value))}]}


def test_plan_tenant_with_ladders_shows_both_bands(prod_ladder, acc_ladder):
    d = TT.tier_display(plan_row(prod_ladder, acc_ladder), stored_tier=1.0, tier_source="plan")
    assert d["kind"] == TT.DISPLAY_BANDS
    assert [(b["what"], b["tier"], b["of"]) for b in d["bands"]] == [
        ("Productivity", 2, 3), ("Accessories", 2, 3)]
    assert d["bands"][0]["pays_with"] == "multiplier" and d["bands"][0]["pays"] == 1.00
    assert d["bands"][1]["pays_with"] == "tier_pct" and d["bands"][1]["pays"] == 0.10


@pytest.mark.parametrize("src", ["plan", None, "", "PLAN"])
def test_the_stored_tier_is_never_printed_as_a_percentage(prod_ladder, acc_ladder, src):
    """THE REPORTED DEFECT. `tier` 1.0 with `tier_source` 'plan' is a NOT-APPLICABLE, and an absent
    source is not a licence to print it either."""
    d = TT.tier_display(plan_row(prod_ladder, acc_ladder), stored_tier=1.0, tier_source=src)
    assert "100%" not in (d["badge"] + d["headline"] + str(d["bands"]))


def test_kpi_tiered_tenant_keeps_its_percentage():
    """Every feature is for every tenant, and so is every repair: the house org's stored tier IS a
    score, and this fix must not take it away."""
    d = TT.tier_display({"standing": TT.standing([], unmeasured(PP.NO_RATIO_TIERS))},
                        stored_tier=0.75, tier_source="dlar")
    assert d["kind"] == TT.DISPLAY_KPI
    assert d["badge"] == "75%" and d["stored_tier"] == 0.75


def test_plan_tenant_with_no_ladders_is_told_so_not_shown_a_number():
    d = TT.tier_display({"standing": TT.standing([], measured(24.0)), "rule_standings": []},
                        stored_tier=1.0, tier_source="plan")
    assert d["kind"] == TT.DISPLAY_NO_LADDER
    assert "%" not in d["badge"] and d["bands"] == []
    assert d["message"] == TT.NO_LADDER_MESSAGE


def test_an_unmeasured_rep_gets_no_band_number_and_no_percentage(prod_ladder):
    d = TT.tier_display({"standing": TT.standing(prod_ladder, unmeasured()),
                         "rule_standings": []}, stored_tier=1.0, tier_source="plan")
    b = d["bands"][0]
    assert b["tier"] is None and b["measured"] is False and b["of"] == 3
    assert b["message"] == PP.REASONS[PP.NOT_MEASURED_NO_DENOMINATOR]
    assert "%" not in d["badge"]


def test_one_tenants_ladder_never_reaches_another(prod_ladder):
    """A caller handed no ladder cannot be answered with somebody else's (owner 2026-10-30)."""
    d = TT.tier_display({"standing": TT.standing([], measured(99.0)), "rule_standings": []},
                        stored_tier=1.0, tier_source="plan")
    assert d["bands"] == [] and "3" not in d["badge"]


def test_tier_display_is_pure_and_does_not_mutate_its_row(prod_ladder, acc_ladder):
    row = plan_row(prod_ladder, acc_ladder)
    before = str(row)
    d1, d2 = (TT.tier_display(row, stored_tier=1.0, tier_source="plan") for _ in range(2))
    assert d1 == d2 and str(row) == before


def test_every_band_message_comes_from_plan_productivity(prod_ladder, acc_ladder):
    """The words live in ONE home, so nine surfaces cannot each invent their own."""
    d = TT.tier_display(plan_row(prod_ladder, acc_ladder), stored_tier=1.0, tier_source="plan")
    allowed = set(PP.REASONS.values()) | {TT.NO_LADDER_MESSAGE}
    assert all(b["message"] in allowed for b in d["bands"])


def test_the_share_of_the_way_to_the_top_is_served_not_computed_by_a_surface(prod_ladder):
    """A progress bar is what a rep-facing surface is most tempted to work out for itself, and the
    moment two surfaces do it they disagree about what "nearly there" means."""
    assert TT.standing(prod_ladder, measured(24.0))["to_top_pct"] == 0.8
    assert TT.standing(prod_ladder, measured(31.0))["to_top_pct"] == 1.0
    assert TT.standing(prod_ladder, measured(900.0))["to_top_pct"] == 1.0, "never over 1"
    assert TT.standing(prod_ladder, unmeasured())["to_top_pct"] is None
    assert TT.standing([], measured(24.0))["to_top_pct"] is None


def test_a_single_band_ladder_has_nothing_to_climb():
    lad = TT.ladder([band(0, mult=1.0)], metric_key="boxes_per_100_hours")
    assert TT.standing(lad, measured(4.0))["to_top_pct"] == 1.0, "not a 0/0, and not 0%"
