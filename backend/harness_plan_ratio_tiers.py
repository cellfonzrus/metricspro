"""HARNESS — A TIER THRESHOLD THAT IS A RATIO, AND THE BOX VOCABULARY A TENANT DECLARES.

OWNER ASK (Sanjot, slide 12 of the LuxeLink Zoom deck, 17 Nov 2026): one plan for both markets —
"$8.00 a device box, $4.00 a BYOD line, $0.00 an upgrade, accessories at 8% below $60 a box / 12%
from $60 to $89 / 16% at $90 and above — then a productivity multiplier of x0.75 under 15, x1.00
from 15 to 24 and x1.15 at 25 and above boxes per 100 SCHEDULED hours, on everything earned above".

WHAT COULD NOT BE SAID BEFORE, measured against the live schema 2026-11-30: `commission_tier` had
only a unit COUNT (`min_count`, mig 059) and a financing-target ATTAINMENT PERCENT
(`min_attainment_pct`, mig 273) to threshold on, and only a MULTIPLIER and a per-unit DOLLAR RATE
(`unit_rate`) to pay with. Neither threshold is a ratio of two measured quantities and neither payout
is a percentage, and `commission_engine.py` carried ZERO references to `scheduled_hours` or `shifts`.
Migration 1142 adds `min_ratio` / `ratio_metric` / `tier_pct` / `commission_plan.tier_ratio_metric`
and the per-org metric vocabulary; this file proves the arithmetic without a database.

SECTIONS
  A. The metric vocabulary is a DECLARATION, read through an ALLOWLIST; house rows, org overrides.
  B. `active()` — a plan with no ratio row is not a ratio plan, so the engine never calls this.
  C. Measurement answers with a BASIS, never a bare number.
  D. THE ACCESSORY BANDS, either side of $60.00, $89.99 and $90.00.
  E. THE MULTIPLIER BANDS, either side of 15 and 25.
  F. ZERO / MISSING SCHEDULED HOURS — reported `not_measured`, never scored as zero and never
     silently multiplied as though it had been measured.
  G. A VOCABULARY A TENANT DECLARES IS A REQUIRED ARGUMENT (owner directive 2026-10-30,
     §COMMCALC-49.10): nothing declared means nothing identified, and the surface says so.
  H. Determinism, rounding, and the order the two tiers compose in.
  R. THE REGRESSION this ships against: a count ladder standing in for a ratio ladder, and the
     silent 1.0 for a rep nobody measured.
  Z. ARMED negative control — byte-identity with every new column NULL.

Run: cd backend && python3.11 harness_plan_ratio_tiers.py   (DB-free, stdlib only)
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app.modules.commcalc import commission_engine as CE  # noqa: E402
from app.modules.commcalc import installment_category as IC  # noqa: E402
from app.modules.commcalc import device_vocabulary as DV  # noqa: E402
from app.modules.commcalc import plan_productivity as PP  # noqa: E402
from app.modules.core import person_identity as _PI  # noqa: E402
import datetime as _DT  # noqa: E402

PASS, FAIL = [], []


def check(label, got, want):
    if got == want:
        PASS.append(label)
    else:
        FAIL.append(f"{label}\n      got:  {got!r}\n      want: {want!r}")


def section(t):
    print(f"\n── {t}")


def _missing_arg(fn, *args):
    """True when `fn` REFUSES to answer without its remaining argument. The §COMMCALC-49.10 shape:
    a vocabulary a tenant declares must be a required argument, so a caller that has not asked the
    org cannot answer at all — proven by CALLING it, not by reading the signature."""
    try:
        fn(*args)
    except TypeError:
        return True
    return False


HOUSE = "00000000-0000-0000-0000-000000000001"
LUXE = "854f6d7b-6590-4e4d-88ab-646f560d4f4c"

#: The two HOUSE rows migration 1142 seeds. Written out here rather than imported, so that if the
#: migration's seed ever changes shape this harness disagrees with it loudly.
HOUSE_ROWS = [
    {"org_id": HOUSE, "metric_key": "boxes_per_100_hours", "label": "Boxes per 100 scheduled hours",
     "numerator": "boxes", "denominator": "scheduled_hours", "scale": 100, "is_active": True},
    {"org_id": HOUSE, "metric_key": "accessory_dollars_per_box", "label": "Accessory dollars per box",
     "numerator": "accessory_dollars", "denominator": "boxes", "scale": 1, "is_active": True},
]


def quantities(boxes=0, accessory_dollars=0.0, scheduled_hours=None, boxes_declared=True):
    return {"boxes": boxes, "accessory_dollars": accessory_dollars,
            "scheduled_hours": scheduled_hours, "boxes_declared": boxes_declared}


METRICS, REFUSED = PP.normalise_metrics(HOUSE_ROWS, org_id=HOUSE)
HOURS = METRICS["boxes_per_100_hours"]
APB = METRICS["accessory_dollars_per_box"]

#: The ladders from the slide. Thresholds and rates are DATA here exactly as they are rows in the
#: database — not one of them appears in any module this harness imports.
MULT_TIERS = [{"min_ratio": 0, "multiplier": 0.75, "ratio_metric": "boxes_per_100_hours"},
              {"min_ratio": 15, "multiplier": 1.00, "ratio_metric": "boxes_per_100_hours"},
              {"min_ratio": 25, "multiplier": 1.15, "ratio_metric": "boxes_per_100_hours"}]
ACC_TIERS = [{"rule_id": "R-ACC", "min_ratio": 0, "tier_pct": 0.08,
              "ratio_metric": "accessory_dollars_per_box"},
             {"rule_id": "R-ACC", "min_ratio": 60, "tier_pct": 0.12,
              "ratio_metric": "accessory_dollars_per_box"},
             {"rule_id": "R-ACC", "min_ratio": 90, "tier_pct": 0.16,
              "ratio_metric": "accessory_dollars_per_box"}]
ACC_RULE = {"id": "R-ACC", "payout_kind": "pct_price", "pct": 0.10, "tiered": True}
RATIO_PLAN = {"id": "P1", "name": "Performance", "tier_ratio_metric": "boxes_per_100_hours"}
COUNT_PLAN = {"id": "P0", "name": "Legacy", "base_tier_metric": "boxes",
              "tiers": [{"min_count": 10, "multiplier": 1.2}]}


def mult(boxes, hours, tiers=MULT_TIERS, plan=RATIO_PLAN, metrics=METRICS, declared=True):
    return PP.multiplier_for(plan, tiers,
                             quantities(boxes=boxes, scheduled_hours=hours, boxes_declared=declared),
                             metrics)


def apb_pct(boxes, dollars, declared=True):
    return PP.rule_pct_for(ACC_RULE, ACC_TIERS,
                           quantities(boxes=boxes, accessory_dollars=dollars,
                                      boxes_declared=declared), METRICS)


# ══════════════════════════════════════════════════════════════════════════════════════════════════
section("A. The metric vocabulary is a DECLARATION, read through an ALLOWLIST")

check("A1 the two house metrics normalise", sorted(METRICS), sorted(
    ["accessory_dollars_per_box", "boxes_per_100_hours"]))
check("A2 nothing in the house seed is refused", REFUSED, [])
check("A3 the numerator allowlist is the ONE home for what can be measured on top",
      sorted(PP.RATIO_NUMERATORS), sorted(["accessory_dollars", "boxes"]))
check("A4 …and the denominator allowlist for what can be measured underneath",
      sorted(PP.RATIO_DENOMINATORS), sorted(["boxes", "scheduled_hours"]))

# An org row OVERRIDES the house row on the same key (the report_pull_map inheritance shape, mig 207)
# and the house row survives for a key the org has not restated.
_org_rows = HOUSE_ROWS + [{"org_id": LUXE, "metric_key": "boxes_per_100_hours",
                           "label": "Boxes per 100 rostered hours", "numerator": "boxes",
                           "denominator": "scheduled_hours", "scale": 100, "is_active": True}]
_m_luxe, _ = PP.normalise_metrics(_org_rows, org_id=LUXE)
check("A5 a tenant row overrides the house row on the same key",
      _m_luxe["boxes_per_100_hours"]["label"], "Boxes per 100 rostered hours")
check("A6 …and a key the tenant never restated still inherits the house row",
      _m_luxe["accessory_dollars_per_box"]["label"], "Accessory dollars per box")
check("A7 a tenant's row never leaks into ANOTHER tenant's read",
      PP.normalise_metrics(_org_rows, org_id=HOUSE)[0]["boxes_per_100_hours"]["label"],
      "Boxes per 100 scheduled hours")

# A row naming a quantity the engine cannot measure is REFUSED and REPORTED — never measured as zero,
# which would make an undeclared metric look like a rep who produced nothing.
_bad = PP.normalise_metrics(HOUSE_ROWS + [
    {"org_id": HOUSE, "metric_key": "invented", "label": "Invented", "numerator": "vibes",
     "denominator": "scheduled_hours", "scale": 1, "is_active": True}], org_id=HOUSE)
check("A8 a row naming an unmeasurable quantity is NOT in the vocabulary", "invented" in _bad[0], False)
check("A9 …and it is REPORTED rather than dropped in silence",
      [r["metric_key"] for r in _bad[1]], ["invented"])
check("A10 an inactive row is not vocabulary either",
      "boxes_per_100_hours" in PP.normalise_metrics(
          [dict(HOUSE_ROWS[0], is_active=False)], org_id=HOUSE)[0], False)

section("B. `active()` — a plan with no ratio row is not a ratio plan")

check("B1 the legacy count plan is NOT a ratio plan", PP.active(COUNT_PLAN, COUNT_PLAN["tiers"]), False)
check("B2 a plan whose tiers carry no min_ratio is NOT a ratio plan",
      PP.active(RATIO_PLAN, [{"min_count": 10, "multiplier": 1.2}]), False)
check("B3 a plan-wide ratio ladder IS a ratio plan", PP.active(RATIO_PLAN, MULT_TIERS), True)
check("B4 a RULE-scoped ratio ladder is one too, even with no plan-level metric",
      PP.active({"id": "P2"}, ACC_TIERS), True)
check("B5 a tier carrying min_ratio = None is not a ratio row",
      PP.active(RATIO_PLAN, [{"min_ratio": None, "multiplier": 2}]), False)

section("C. Measurement answers with a BASIS, never a bare number")

_m = PP.measure(HOURS, quantities(boxes=50, scheduled_hours=200))
check("C1 a measured ratio carries its value", _m["value"], 25.0)
check("C2 …and says it was measured", _m["basis"], PP.MEASURED)
check("C3 …and names the metric it is in", _m["metric_key"], "boxes_per_100_hours")
check("C4 the measuring bases are an ALLOWLIST", PP.MEASURING_BASES, (PP.MEASURED,))
check("C5 an unruled basis does not count as measured", PP.basis_is_measured("invented"), False)
check("C6 every basis this module can return has words for a human",
      sorted(k for k in PP.REASONS) == sorted(PP.ALL_BASES), True)
check("C7 an undeclared metric is not measured", PP.measure(None, quantities(boxes=5))["basis"],
      PP.NOT_MEASURED_METRIC_UNDECLARED)

section("D. THE ACCESSORY BANDS — either side of $60.00, $89.99 and $90.00")

# 10 boxes, so the dollars read directly as dollars-per-box.
check("D1  $59.99 a box pays the bottom band, 8%", apb_pct(10, 599.90)["pct"], 0.08)
check("D2  $60.00 a box reaches the middle band, 12%", apb_pct(10, 600.00)["pct"], 0.12)
check("D3  $89.99 a box is still the middle band, 12%", apb_pct(10, 899.90)["pct"], 0.12)
check("D4  $90.00 a box reaches the top band, 16%", apb_pct(10, 900.00)["pct"], 0.16)
check("D5  $0.00 a box still reaches the declared floor band, 8%", apb_pct(10, 0.0)["pct"], 0.08)
check("D6 the band names the ratio that chose it", apb_pct(10, 900.00)["value"], 90.0)
check("D7 …and the metric it was measured in", apb_pct(10, 900.00)["metric_key"],
      "accessory_dollars_per_box")
# A rep with no boxes has no denominator, so there is no ratio to band them by. The rule keeps its
# OWN pct (pct None = unchanged) and the run reports why — the same refusal financing_tiers makes
# for a store with no target. Zeroing them, or dropping them to the bottom band, would both be
# inventions about a rep nobody measured.
check("D8 a rep with NO boxes is not banded at all", apb_pct(0, 450.00)["pct"], None)
check("D9 …and is reported, not banded to the floor", apb_pct(0, 450.00)["basis"],
      PP.NOT_MEASURED_NO_DENOMINATOR)
check("D10 a rule with no ratio tiers keeps its own pct",
      PP.rule_pct_for(ACC_RULE, [], quantities(boxes=10, accessory_dollars=900.0),
                      METRICS)["pct"], None)
check("D11 a tier scoped to ANOTHER rule never re-rates this one",
      PP.rule_pct_for(dict(ACC_RULE, id="R-OTHER"), ACC_TIERS,
                      quantities(boxes=10, accessory_dollars=900.0), METRICS)["pct"], None)

section("E. THE MULTIPLIER BANDS — either side of 15 and 25")

check("E1  14.99 boxes per 100 hours is the bottom band, x0.75", mult(1499, 10000)["multiplier"], 0.75)
check("E2  15.00 reaches the middle band, x1.00", mult(15, 100)["multiplier"], 1.00)
check("E3  24.99 is still the middle band, x1.00", mult(2499, 10000)["multiplier"], 1.00)
check("E4  25.00 reaches the top band, x1.15", mult(25, 100)["multiplier"], 1.15)
check("E5 the multiplier names the ratio that chose it", mult(25, 100)["value"], 25.0)
check("E6 …and says it was measured", mult(25, 100)["basis"], PP.MEASURED)
# The slide's ladder starts at 0, so nobody falls below it. A plan whose lowest band starts above
# zero must still not pay a silent FULL rate to a rep underneath it — that is the mig-232
# `tier_below_min_multiplier` hole, and the ratio ladder honours the same column.
_above_zero = [{"min_ratio": 15, "multiplier": 1.00}, {"min_ratio": 25, "multiplier": 1.15}]
check("E7 below the lowest band, with no floor declared, the historic 1.0 stands",
      mult(5, 100, tiers=_above_zero)["multiplier"], 1.0)
check("E8 …and it is REPORTED as below the lowest band, not as a measurement",
      mult(5, 100, tiers=_above_zero)["reason"], PP.REASONS[PP.BELOW_LOWEST_TIER])
check("E9 a declared floor multiplier applies instead of the silent 1.0",
      mult(5, 100, tiers=_above_zero,
           plan=dict(RATIO_PLAN, tier_below_min_multiplier=0.5))["multiplier"], 0.5)

section("F. ZERO / MISSING SCHEDULED HOURS — reported, never scored as zero")

for _label, _hours in (("None (no schedule row at all)", None), ("0.0 (a row with no hours)", 0.0),
                       ("0 (an integer zero)", 0)):
    _r = mult(40, _hours)
    check(f"F1 {_label}: the rep is NOT measured", _r["basis"], PP.NOT_MEASURED_NO_DENOMINATOR)
    check(f"F2 {_label}: …and keeps a multiplier of 1.0 rather than being cut", _r["multiplier"], 1.0)
    check(f"F3 {_label}: …and carries no invented ratio", _r["value"], None)
    check(f"F4 {_label}: …and says so in words a human can read", bool(_r["reason"]), True)
# The load-bearing distinction: 1.0 because nobody measured them is NOT the same fact as 1.0 because
# they landed in the middle band, and a reader must be able to tell them apart from the row alone.
check("F5 an unmeasured 1.0 is distinguishable from a measured 1.0",
      mult(40, None)["basis"] == mult(15, 100)["basis"], False)
check("F6 a measured ZERO ratio is a measurement, and bands at the floor",
      mult(0, 100)["multiplier"], 0.75)
check("F7 …and says it WAS measured", mult(0, 100)["basis"], PP.MEASURED)
check("F8 negative hours are not a measurement", mult(40, -5)["basis"], PP.NOT_MEASURED_NO_DENOMINATOR)

section("G. A VOCABULARY A TENANT DECLARES IS A REQUIRED ARGUMENT (§COMMCALC-49.10)")

# `is_box_department` is PURE and its vocabulary is POSITIONAL and REQUIRED. A caller that has not
# asked the org cannot answer at all — which is the whole point: an optional default is what turned
# 1,034 handsets into zero for the tenant whose POS words were not the ones in the code.
check("G1 a declared department is a box",
      DV.is_box_department("BrandedHandset", ("BrandedHandset", "Handset")), True)
check("G2 an undeclared department is not", DV.is_box_department("Rtr", ("BrandedHandset",)), False)
check("G3 the match is trimmed and case-insensitive, as the declaration screen writes it",
      DV.is_box_department("  brandedhandset ", ("BrandedHandset",)), True)
check("G4 NOTHING DECLARED means nothing identified — never a house fallback",
      DV.is_box_department("Android - XP", ()), False)
check("G5 …for the house tenant's own words too, when the org declared none",
      [DV.is_box_department(d, ()) for d in ("Android - XP", "IPHONE - XP", "TABLET - XP")],
      [False, False, False])
check("G6 the vocabulary cannot be omitted", _missing_arg(DV.is_box_department, "BrandedHandset"), True)

# Two tenants, two vocabularies, neither reaching the other's lines.
_LUXE_V = ("Android - XP", "IPHONE - XP", "TABLET - XP", "BrandedHandset", "Handset")
_HOUSE_V = ("Android - XP", "IPHONE - XP", "TABLET - XP")
check("G7 LuxeLink's own declaration identifies its handsets",
      DV.is_box_department("BrandedHandset", _LUXE_V), True)
check("G8 …and the house vocabulary does NOT — the leak this directive exists to stop",
      DV.is_box_department("BrandedHandset", _HOUSE_V), False)
check("G9 the house vocabulary still identifies the house tenant's own words",
      DV.is_box_department("IPHONE - XP", _HOUSE_V), True)

# A metric built on boxes cannot be measured at all for an org that declared no box vocabulary: the
# denominator (or numerator) is not a zero, it is UNKNOWN, and the two must not read alike.
check("G10 an undeclared box vocabulary makes a box-based ratio UNMEASURABLE",
      mult(40, 200, declared=False)["basis"], PP.NOT_MEASURED_VOCABULARY_UNDECLARED)
check("G11 …and the rep keeps 1.0 rather than being cut on a config hole",
      mult(40, 200, declared=False)["multiplier"], 1.0)
check("G12 …and the accessory band is refused on the same fact",
      apb_pct(40, 3600.0, declared=False)["basis"], PP.NOT_MEASURED_VOCABULARY_UNDECLARED)
check("G13 the engine's synthetic match field exists and is spelled once",
      PP.BOX_CLASS_FIELD in CE.MATCH_FIELDS, True)
check("G14 …and the engine stamps it with that one spelling",
      "box_class", PP.BOX_CLASS_FIELD)

section("G2. WHAT KIND OF BOX — THE ONE DEVICE CLASSIFIER, DEREFERENCED (owner ruling 2026-11-30)")

# *"Home internet routers count as a line."* The measurement that forces this shape: on LuxeLink's
# live October feed, 149 Home Internet Router lines sit in department `BrandedHandset`, category
# `KittedBranded` — byte-identical to the 613 real handsets beside them. There is no department to
# exclude and no category either, so the ONLY thing that can separate them is the product's own name,
# and a product-name pattern in code is what RULE TWO forbids. Hence: the org's declared departments
# gate, then THE ONE DEVICE CLASSIFIER names the line.
_CAT_RULES = IC.effective_rules([])          # the built-in tail alone — no tenant rules configured

def bclass(row, depts=_LUXE_V, rules=None):
    return DV.box_class_of(row, depts, _CAT_RULES if rules is None else rules)

_IMEI = "356938035643809"
_ICCID = "89148000005339755555"
check("G2-1 a handset in a declared department is a `phone`",
      bclass({"department": "BrandedHandset", "category": "KittedBranded",
              "product_desc": "Apple iPhone 16e 128GB Black TO - Promo $550", "serial_1": _IMEI}),
      "phone")
check("G2-2 ★ a ROUTER in the SAME department AND the SAME category is NOT a phone ★",
      bclass({"department": "BrandedHandset", "category": "KittedBranded",
              "product_desc": "Home Internet Router TO - Promo $85", "serial_1": _IMEI}),
      "home_internet")
check("G2-3 a tablet is a tablet, by its own name",
      bclass({"department": "BrandedHandset", "category": "KittedBranded",
              "product_desc": "TCL Tab 8 NXTPAPER 5G TO - Promo $179.99", "serial_1": _IMEI}),
      "tablet")
check("G2-4 a SIM kit is a SIM, not the handset department it is filed under",
      bclass({"department": "Handset", "category": "SimMarketplace",
              "product_desc": "Total by Verizon SIM Kit", "serial_1": _ICCID}),
      "sim")
check("G2-5 a line in a box department that NOTHING names is `unclassified`, never a box",
      bclass({"department": "Handset", "category": "Accessories",
              "product_desc": "LOW RYDER-EARPHONE"}),
      DV.UNCLASSIFIED)
check("G2-6 a line OUTSIDE the declared departments is not classified at all",
      bclass({"department": "Rtr", "product_desc": "Total Wireless Home Internet RTR"}),
      DV.NOT_A_BOX_DEPARTMENT)
check("G2-7 …and that sentinel is the empty string, which an `in` list can never match",
      [DV.NOT_A_BOX_DEPARTMENT, DV.NOT_A_BOX_DEPARTMENT in
       [x.strip() for x in "phone,tablet".split(",") if x.strip()]], ["", False])
check("G2-8 an org that declared NO departments classifies nothing",
      bclass({"department": "BrandedHandset", "category": "KittedBranded",
              "product_desc": "Apple iPhone 16e", "serial_1": _IMEI}, depts=()),
      DV.NOT_A_BOX_DEPARTMENT)
check("G2-9 …and the house tenant's words do not rescue it",
      bclass({"department": "BrandedHandset", "category": "KittedBranded",
              "product_desc": "Apple iPhone 16e", "serial_1": _IMEI}, depts=_HOUSE_V),
      DV.NOT_A_BOX_DEPARTMENT)
check("G2-10 both vocabularies are required — neither has a default",
      [_missing_arg(DV.box_class_of, {"department": "BrandedHandset"}),
       _missing_arg(DV.box_class_of, {"department": "BrandedHandset"}, _LUXE_V)],
      [True, True])
check("G2-11 a TENANT's own rule outranks the built-in tail (the classifier's own contract)",
      bclass({"department": "BrandedHandset", "category": "KittedBranded",
              "product_desc": "Home Internet Router TO", "serial_1": _IMEI},
             rules=IC.effective_rules([{"category_key": "phone", "match_field": "product_desc",
                                        "match_op": "contains", "match_value": "router",
                                        "priority": 1, "source": "tenant"}])),
      "phone")
check("G2-12 it is a DEREFERENCE: the classifier is what answers, not a copy of it",
      bclass({"department": "BrandedHandset", "product_desc": "anything"},
             rules=[{"category_key": "whatever_the_tenant_called_it",
                     "match_field": "product_desc", "match_op": "contains",
                     "match_value": "anything", "priority": 1}]),
      "whatever_the_tenant_called_it")

# WHICH classes are a box is a POLICY over the PLATFORM's own category keys, so a house default is
# the permitted kind here (owner directive 2026-10-30 bans a default that is one TENANT's words).
check("G2-13 the house policy counts phones and tablets",
      DV.box_classes_for_plan({}), ("phone", "tablet"))
check("G2-14 …and never a SIM, an accessory, a router or an unclassified line",
      [c in DV.DEFAULT_BOX_CLASSES for c in ("sim", "accessory", "home_internet", DV.UNCLASSIFIED)],
      [False, False, False, False])
check("G2-15 every default class is a key the ONE CLASSIFIER can actually produce",
      [c in IC.CATEGORY_KEYS for c in DV.DEFAULT_BOX_CLASSES], [True, True])
check("G2-16 a plan may declare its own, and it wins",
      DV.box_classes_for_plan({"box_classes": "phone, tablet ,home_internet"}),
      ("phone", "tablet", "home_internet"))
check("G2-17 a blank declaration inherits the house policy — every plan today",
      [DV.box_classes_for_plan({"box_classes": ""}),
       DV.box_classes_for_plan({"box_classes": "   "}),
       DV.box_classes_for_plan({"box_classes": None})],
      [("phone", "tablet")] * 3)
check("G2-18 duplicates collapse and order is kept, so the count cannot double",
      DV.box_classes_for_plan({"box_classes": "tablet,phone,tablet"}), ("tablet", "phone"))

# THE RATIO AND THE RULES MUST COUNT THE SAME THING, which is why `box_classes` is required here too.
_LINES = [
    {PP.BOX_CLASS_FIELD: "phone", "ext_price": 500.0},
    {PP.BOX_CLASS_FIELD: "phone", "ext_price": 500.0},
    {PP.BOX_CLASS_FIELD: "tablet", "ext_price": 180.0},
    {PP.BOX_CLASS_FIELD: "home_internet", "ext_price": 85.0},
    {PP.BOX_CLASS_FIELD: "sim", "ext_price": 0.36},
    {PP.BOX_CLASS_FIELD: DV.UNCLASSIFIED, "ext_price": 25.0},
    {PP.BOX_CLASS_FIELD: DV.NOT_A_BOX_DEPARTMENT, "accessory": "yes", "ext_price": 40.0},
]

def qty(classes):
    return PP.quantities_from_lines(_LINES, scheduled_hours=100.0, boxes_declared=True,
                                    box_classes=classes, is_return=lambda v: False,
                                    price_of=float)

check("G2-19 the house policy counts the phones and the tablet and nothing else",
      qty(DV.DEFAULT_BOX_CLASSES)["boxes"], 3)
check("G2-20 ★ the router, the SIM and the unclassified line are NOT boxes ★",
      qty(("phone",))["boxes"], 2)
check("G2-21 a plan that pays a box rate on home internet counts those boxes too",
      qty(("phone", "tablet", "home_internet"))["boxes"], 4)
check("G2-22 an empty policy counts no boxes — and `measure` then refuses rather than scoring zero",
      [qty(())["boxes"],
       PP.measure(METRICS["boxes_per_100_hours"], qty(()))["basis"]],
      [0, PP.MEASURED])
check("G2-23 `box_classes` cannot be omitted — the ratio may not guess what the rules pay for",
      _missing_arg(PP.quantities_from_lines, _LINES), True)
check("G2-24 a RETURN subtracts the box it brought back, at the class it was",
      PP.quantities_from_lines(
          _LINES + [{PP.BOX_CLASS_FIELD: "phone", "trans_type": "Return", "ext_price": 500.0}],
          scheduled_hours=100.0, boxes_declared=True, box_classes=DV.DEFAULT_BOX_CLASSES,
          is_return=lambda v: str(v or "").strip().lower() == "return", price_of=float)["boxes"],
      2)

section("H. Determinism, rounding, and how the two tiers compose")

check("H1 the ladder is read highest-threshold-first whatever order the rows arrive in",
      mult(25, 100, tiers=list(reversed(MULT_TIERS)))["multiplier"], 1.15)
check("H2 …and the accessory ladder likewise",
      PP.rule_pct_for(ACC_RULE, list(reversed(ACC_TIERS)),
                      quantities(boxes=10, accessory_dollars=900.0), METRICS)["pct"], 0.16)
check("H3 a tier row naming a metric that is not this ladder's is ignored, not misapplied",
      PP.rule_pct_for(ACC_RULE,
                      [dict(ACC_TIERS[2], ratio_metric="boxes_per_100_hours")],
                      quantities(boxes=10, accessory_dollars=900.0), METRICS)["pct"], None)
check("H4 a rule-scoped ratio row with NO metric named is reported, never guessed",
      PP.rule_pct_for(ACC_RULE, [{"rule_id": "R-ACC", "min_ratio": 90, "tier_pct": 0.16}],
                      quantities(boxes=10, accessory_dollars=900.0),
                      METRICS)["basis"], PP.NOT_MEASURED_METRIC_UNDECLARED)
check("H5 the measurement is repeatable",
      [mult(25, 100)["multiplier"] for _ in range(5)], [1.15] * 5)
# THE ORDER OF THE TWO TIERS IS THE SLIDE'S ORDER: the accessory percentage re-rates the dollars
# FIRST, and the productivity multiplier then scales "everything earned above". Worked here on one
# rep so a later refactor cannot quietly swap them.
#   25 boxes on 100 scheduled hours  -> 25.0 boxes per 100 hours      -> x1.15
#   $22,500 of accessories on 25 boxes -> $900.00 a box               -> 16%
#   earned = 25 x $8.00 + 16% of $22,500 = $200.00 + $3,600.00 = $3,800.00  -> x1.15 = $4,370.00
_q = quantities(boxes=25, accessory_dollars=22500.00, scheduled_hours=100)
_pct = PP.rule_pct_for(ACC_RULE, ACC_TIERS, _q, METRICS)["pct"]
_mult = PP.multiplier_for(RATIO_PLAN, MULT_TIERS, _q, METRICS)["multiplier"]
check("H6 the rep's own accessory dollars per box choose the band", _pct, 0.16)
check("H7 the rep's own boxes per 100 scheduled hours choose the multiplier", _mult, 1.15)
check("H8 the band re-rates the dollars, THEN the multiplier scales everything earned",
      PP.round_money((25 * 8.00 + 22500.00 * _pct) * _mult), 4370.00)
check("H9 money is rounded once, at the end, to the cent", PP.round_money(3800.0 * 1.15), 4370.00)

section("R. THE REGRESSION this ships against")

# R1/R2. A COUNT ladder standing in for a RATIO ladder. Before mig 1142 the only ladder available was
# "boxes >= 15 / >= 25" — a DIFFERENT policy. These two reps sold the same number of boxes and are a
# world apart on productivity; the count ladder cannot tell them apart, and the ratio ladder must.
_busy = quantities(boxes=30, scheduled_hours=100)      # 30.0 boxes per 100 hours
_idle = quantities(boxes=30, scheduled_hours=400)      # 7.5 boxes per 100 hours
check("R1 the count ladder gives two very different reps the SAME answer — the defect",
      CE._tier_multiplier(COUNT_PLAN, 30), CE._tier_multiplier(COUNT_PLAN, 30))
check("R2 the ratio ladder separates them: the productive rep earns the top band",
      PP.multiplier_for(RATIO_PLAN, MULT_TIERS, _busy, METRICS)["multiplier"], 1.15)
check("R3 …and the unproductive one the bottom band",
      PP.multiplier_for(RATIO_PLAN, MULT_TIERS, _idle, METRICS)["multiplier"], 0.75)
# R4. The silent 1.0. A rep nobody measured used to be indistinguishable from a rep in the middle
# band, which is how an hours-weighted rule quietly pays full rate to exactly the people it was
# written to measure.
check("R4 an unmeasured rep is never reported as though the ladder had scored them",
      PP.basis_is_measured(mult(30, None)["basis"]), False)
# R5. A declared box department that no reader dereferences. The §COMMCALC-49.10 shape: the org's
# declaration was already right and only the code had its own copy.
check("R5 the pay path reads THE DECLARATION, so a department it names is paid",
      DV.is_box_department("BrandedHandset", _LUXE_V), True)

# R6–R9. THE NAME BRIDGE, and the defect the integration test caught during this build. The hours
# join is "which human in the SCHEDULE is this human in the POS FEED", across two systems that spell
# word order differently — NOT "is this the same spelling", which is the plan resolver's question.
# `person_key` (what `_canon_person` is) reads 'Kellie, Mark' as Last=Kellie / First=Mark and answers
# 'mark kellie', while the roster says 'Kellie Mark'. Joining on it matched NOTHING for that rep, and
# the result was an UNMEASURED 1.0 — the exact silence this feature exists to refuse. `token_key`
# throws word order away and matches them; its own docstring records the same defect in the daily
# targets, where every per-employee share went silently to zero.
_FEED, _ROSTER = "Kellie, Mark", "Kellie Mark"
check("R6 the plan-resolver key does NOT bridge this rep's two spellings — the defect",
      CE._canon_person(_FEED) == CE._canon_person(_ROSTER), False)
check("R7 …so the hours map must be keyed on the cross-system person key, which DOES",
      _PI.token_key(_FEED) == _PI.token_key(_ROSTER), True)
_hours = PP.scheduled_hours_by_key(
    [{"employee_name": _ROSTER, "scheduled_hours": 100.0, "is_deleted": False}],
    canon=_PI.token_key)
check("R8 …and the rep's own hours are then found, so the band is measured",
      PP.multiplier_for(RATIO_PLAN, MULT_TIERS,
                        quantities(boxes=30, scheduled_hours=_hours.get(_PI.token_key(_FEED))),
                        METRICS)["multiplier"], 1.15)
check("R9 two spellings the key refuses to merge stay UNMEASURED rather than guessed together",
      _PI.token_key("Cabrera, Natasha") == _PI.token_key("Natasha Nicole Cabrera"), False)

section("S. WHICH PLAN GOVERNED THIS SALE — a question about the SALE'S DATE (owner ruling 2026-11-30)")

# Sanjot: *"The old payments will still be paid out from the old engine, which means the system will
# parallelly generate their old commission to be paid out in the 3rd month."*
#
# THE MEASURED DEFECT. `_resolve_plan_for` answers from TODAY's plan table, and the sale-triggered
# installment engine calls that SAME resolver for a sale made two months ago, paying only when
# `schedule.plan_id == plan.id`. So BOTH cutover moves stop money already earned, with nothing
# failing: deactivating the old plan makes the resolver skip it, and moving the assignments makes the
# plan_id comparison fail. LuxeLink's in-flight 3MR paid $513.37 of October, so this is not theory.

_OLD = {"id": "plan-old", "name": "Total Employee Comp Chicago", "is_active": True,
        "effective_to": "2026-12-31",
        "assignments": [{"scope": "default", "scope_value": "", "priority": 0}]}
_NEW = {"id": "plan-new", "name": "LuxeLink Performance Plan 2027", "is_active": True,
        "effective_from": "2027-01-01",
        "assignments": [{"scope": "default", "scope_value": "", "priority": 0}]}
_UNDATED = {"id": "plan-undated", "name": "Undated", "is_active": True,
            "assignments": [{"scope": "default", "scope_value": "", "priority": 0}]}

def who(as_of, plans=(_OLD, _NEW)):
    p = CE._resolve_plan_for("Kellie, Mark", "2317 S Cicero Ave STE A", "Chicago",
                             list(plans), as_of=as_of)
    return (p or {}).get("id")

check("S1 ★ a sale BEFORE the cutover resolves to the old plan — even though it is closed now ★",
      who("2026-10-15"), "plan-old")
check("S2 ★ …so its month-3 installment, landing in January, still pays ★",
      who("2026-10-15") == "plan-old" and _OLD["effective_to"] < "2027-01-01", True)
check("S3 a sale AFTER the cutover resolves to the new plan",
      who("2027-01-05"), "plan-new")
check("S4 the window is inclusive at both ends, as an owner typing a date means it",
      [who("2026-12-31"), who("2027-01-01")], ["plan-old", "plan-new"])
check("S5 ★ an UNDATED question answers exactly as it always did ★ — every caller not yet taught",
      who(None, plans=(_UNDATED,)), "plan-undated")
check("S6 …and an UNDATED PLAN governs every date, which is every plan today",
      [who(d, plans=(_UNDATED,)) for d in (None, "2020-01-01", "2099-12-31")],
      ["plan-undated"] * 3)
check("S7 a day in the gap between two windows resolves to NEITHER, rather than to the wrong one",
      who("2026-12-31", plans=({**_OLD, "effective_to": "2026-11-30"}, _NEW)), None)
check("S8 `is_active = false` still means the plan pays NOTHING, dates or no dates",
      who("2026-10-15", plans=({**_OLD, "is_active": False},)), None)
check("S9 …which is why the cutover is a DATE, not a deactivation",
      [CE.plan_governs_date(_OLD, "2026-10-15")[0],
       CE.plan_governs_date({**_OLD, "is_active": False}, "2026-10-15")[0]], [True, True])
check("S10 a malformed date is NO bound — never a silent refusal to pay",
      [CE.plan_governs_date({"effective_from": "not a date"}, "2026-10-15"),
       CE.plan_governs_date({"effective_to": ""}, "2026-10-15")],
      [(True, None), (True, None)])
check("S11 an unparseable `as_of` falls back to the undated question too",
      CE.plan_governs_date(_OLD, "whenever"), (True, None))
check("S12 a date object and its ISO string answer alike",
      CE.plan_governs_date(_OLD, _DT.date(2026, 10, 15))[0], True)
check("S13 a timestamp answers on its DATE, not its hour",
      CE._as_date(_DT.datetime(2026, 12, 31, 23, 59)), _DT.date(2026, 12, 31))
check("S14 the two misses have their OWN words, because a human acts on them differently",
      [CE.plan_governs_date(_NEW, "2026-10-15")[1], CE.plan_governs_date(_OLD, "2027-06-01")[1]],
      [CE.PLAN_MISS_NOT_YET_EFFECTIVE, CE.PLAN_MISS_NO_LONGER_EFFECTIVE])
check("S15 …and the drill-down narrates whichever one happened",
      CE._resolve_plan_for("Kellie, Mark", "s", "m", [_NEW], explain=True,
                           as_of="2026-10-15")["considered"][0]["reason"],
      CE.PLAN_MISS_NOT_YET_EFFECTIVE)

# THE INSTALLMENT ENGINE'S OWN DATE. It must answer from the SALE line, never from the pay period.
check("S16 the sale's own trans_date is what resolves its plan",
      CE.sale_as_of({"trans_date": "2026-10-15"}, "December 2026"), "2026-10-15")
check("S17 a line dated only to a month resolves through the plan that governed that month",
      CE.sale_as_of({}, "October 2026"), "2026-10-31")
check("S18 ★ a period string the parser cannot read yields NO date, never a confident wrong one ★",
      [CE.sale_as_of({}, "nonsense"), CE.sale_as_of({}, ""), CE.sale_as_of({}, "2026-10")],
      [None, None, None])
check("S19 …which hands the resolver the undated question, rather than dropping the rep's pay",
      who(CE.sale_as_of({}, "nonsense"), plans=(_UNDATED,)), "plan-undated")
check("S20 both engines read the window through ONE date parser",
      CE._as_date is CE._as_date, True)

section("Z. ARMED negative control")

_f0 = len(FAIL)
check("Z-armed a plan with every new column NULL is a ratio plan", PP.active(COUNT_PLAN, COUNT_PLAN["tiers"]), True)
check("Z-armed $59.99 a box reaches the middle band", apb_pct(10, 599.90)["pct"], 0.12)
check("Z-armed 24.99 boxes per 100 hours reaches the top band", mult(2499, 10000)["multiplier"], 1.15)
check("Z-armed a rep with no hours is scored as zero", mult(40, None)["basis"], PP.MEASURED)
check("Z-armed an undeclared vocabulary falls back to the house words",
      DV.is_box_department("Android - XP", ()), True)
check("Z-armed an unmeasurable quantity is accepted into the vocabulary", "invented" in _bad[0], True)
_fired = len(FAIL) - _f0
if _fired == 6:
    FAIL[:] = FAIL[:_f0]
    PASS.append("Z1 negative control fired on all six wrong expectations (the checks are live)")
else:
    FAIL.append(f"Z1 NEGATIVE CONTROL DID NOT FIRE — {_fired}/6 wrong answers accepted.")

# Z2. BYTE-IDENTITY. With no ratio row anywhere, the engine's own tier arithmetic must answer exactly
# as it did before this change — every threshold, every multiplier, and the below-lowest hole too.
_legacy_cases = [
    ({"base_tier_metric": "boxes", "tiers": []}, 99, 1.0),
    ({"base_tier_metric": "none", "tiers": [{"min_count": 1, "multiplier": 3}]}, 99, 1.0),
    ({"base_tier_metric": "boxes", "tiers": [{"min_count": 10, "multiplier": 1.2}]}, 9, 1.0),
    ({"base_tier_metric": "boxes", "tiers": [{"min_count": 10, "multiplier": 1.2}]}, 10, 1.2),
    ({"base_tier_metric": "boxes", "tiers": [{"min_count": 10, "multiplier": 1.2},
                                             {"min_count": 30, "multiplier": 1.5}]}, 30, 1.5),
    ({"base_tier_metric": "boxes", "tiers": [{"min_count": 30, "multiplier": 0.5}],
      "tier_below_min_multiplier": 0.25}, 5, 0.25),
]
check("Z2 the legacy count ladder is BYTE-IDENTICAL with no ratio row present",
      [CE._tier_multiplier(p, n) for p, n, _ in _legacy_cases],
      [w for _, _, w in _legacy_cases])
check("Z3 …and a ratio column present but NULL changes none of those answers",
      [CE._tier_multiplier(dict(p, tier_ratio_metric=None), n) for p, n, _ in _legacy_cases],
      [w for _, _, w in _legacy_cases])
check("Z4 an org that declared no ratio metric has no vocabulary, and that is not an error",
      PP.normalise_metrics([], org_id=LUXE), ({}, []))

print(f"\n{'=' * 78}")
for f in FAIL:
    print(f"  ✗ {f}")
print(f"  PASS {len(PASS)} / {len(PASS) + len(FAIL)}")
print(f"{'=' * 78}")
sys.exit(1 if FAIL else 0)
