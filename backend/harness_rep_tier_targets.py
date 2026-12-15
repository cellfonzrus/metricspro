"""THE PROOF — a rep's tier target is the plan's own tier row, or it is a second copy that will lie.

Drives the REAL `commcalc/plan_tier_targets` and the REAL `commcalc/plan_productivity` over
in-memory tier rows. DB-FREE: nothing here touches Supabase, so it runs in CI.

    python3 backend/harness_rep_tier_targets.py

OWNER ASK (2026-12-02): *"in teh system what the targets wil be based on tier 1 2 and 3 to
make it easy for the reps to understand."*

WHAT THIS HAS TO PROVE, and why each one is here rather than asserted in prose:

  §A  THE LADDER IS THE PLAN'S OWN ROWS. Move the thresholds in the rows and every target moves with
      them, with no code change — which is the whole claim. Measured live 2026-12-02: the LuxeLink
      rows read 0 / 20 / 30 after the owner raised the bar from 15 / 25, so the ladder this surface
      shows must be 20 / 30 purely because the rows say so.
  §B  THE ASK IS IN BOXES, AND IT CEILS. 160 scheduled hours at 20 per 100 is 32 boxes, not 31.2 and
      not 31 — a rounded-down target is a target that does not pay.
  §C  A REP WHO CANNOT BE MEASURED IS TOLD SO, with NO fabricated gap. 12 of LuxeLink's 35 October
      reps join to no shift row; `to_next_ratio` and the box ask must both be None for them.
  §D  A TENANT WITH NO RATIO TIERS GETS THE EMPTY LADDER AND THE MESSAGE — never LuxeLink's 20/30.
      The 2026-10-30 directive, in the place it would most plausibly be violated.
  §E  CROSS-TENANT NON-LEAK. Two tenants' ladders, read in both orders, each answering with its own
      thresholds and neither reachable from the other's read.
  §F  THE LABEL REGRESSION — the live defect of 2026-12-02, reproduced. `min_ratio` 0/20/30 under
      labels saying 15/25 must be REPORTED, and the corrected labels must be silent.
  §G  THE PDF TIE-OUT. Every figure printed in `LuxeLink_Rep_Targets_2026-12.pdf` and
      `LuxeLink_Employee_Commission_Structure_2026-12.pdf` is reproduced from the tier rows, so the
      paper a rep is handed and the screen they log into cannot disagree.
  §H  THE MANAGER ROSTER names the unmeasured and counts them.
  §J  THE COUNT TRAVELS ON THE BAND (owner directive 2026-12-14), so the employee dashboard and the
      portal — which render `tier_display.bands` — print the SAME number `/my/targets` prints, in
      boxes for the plan ladder and in accessory dollars for the rule ladder, with every refusal of
      §C surviving one layer further out.
  §Z  AN ARMED NEGATIVE CONTROL: six deliberately wrong expectations that MUST fail. A harness that
      cannot fail proves nothing.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("SUPABASE_URL", "http://localhost")
os.environ.setdefault("SUPABASE_SERVICE_KEY", "test")
os.environ.setdefault("SUPABASE_KEY", "test")

from app.modules.commcalc import plan_productivity as PP      # noqa: E402
from app.modules.commcalc import plan_tier_targets as T       # noqa: E402

PASS, FAIL = [], []


def ok(name, cond, detail=""):
    (PASS if cond else FAIL).append(name if cond else f"{name}{(' — ' + detail) if detail else ''}")


# ── THE FIXTURES: LuxeLink's own live rows, and a second tenant's deliberately different ones ────
BOXES = "boxes_per_100_hours"
ACC = "accessory_dollars_per_box"
ACC_RULE = "af88961a-2dea-4296-9f7e-195c48950d9b"

METRICS = {
    BOXES: {"metric_key": BOXES, "label": "Boxes per 100 scheduled hours",
            "numerator": "boxes", "denominator": "scheduled_hours", "scale": 100.0},
    ACC: {"metric_key": ACC, "label": "Accessory dollars per box",
          "numerator": "accessory_dollars", "denominator": "boxes", "scale": 1.0},
}

# LuxeLink, exactly as the live rows read on 2026-12-02 AFTER the bar was raised and the labels fixed.
LUX_TIERS = [
    {"rule_id": None, "ratio_metric": BOXES, "min_ratio": 0.00, "multiplier": 0.75, "tier_pct": None,
     "label": "Productivity x0.75 — under 20 boxes per 100 scheduled hours"},
    {"rule_id": None, "ratio_metric": BOXES, "min_ratio": 20.00, "multiplier": 1.00, "tier_pct": None,
     "label": "Productivity x1.00 — 20 to 29.99 boxes per 100 hours"},
    {"rule_id": None, "ratio_metric": BOXES, "min_ratio": 30.00, "multiplier": 1.15, "tier_pct": None,
     "label": "Productivity x1.15 — 30 or more boxes per 100 hours"},
    {"rule_id": ACC_RULE, "ratio_metric": ACC, "min_ratio": 0.00, "multiplier": 1, "tier_pct": 0.08,
     "label": "Accessories 8% — under $60 of accessories per box"},
    {"rule_id": ACC_RULE, "ratio_metric": ACC, "min_ratio": 60.00, "multiplier": 1, "tier_pct": 0.12,
     "label": "Accessories 12% — $60.00 to $89.99 per box"},
    {"rule_id": ACC_RULE, "ratio_metric": ACC, "min_ratio": 90.00, "multiplier": 1, "tier_pct": 0.16,
     "label": "Accessories 16% — $90.00 or more per box"},
]
LUX_PLAN = {"id": "lux-plan", "tier_ratio_metric": BOXES, "tier_below_min_multiplier": 0.75}

# A SECOND TENANT, whose ladder is a different SHAPE as well as different numbers: four bands, a
# different metric scale in use, and thresholds that do not overlap LuxeLink's at all. If any
# LuxeLink number can be reached from this tenant's read, §E fails.
OTHER_TIERS = [
    {"rule_id": None, "ratio_metric": BOXES, "min_ratio": 0.00, "multiplier": 0.50, "tier_pct": None,
     "label": "Band A"},
    {"rule_id": None, "ratio_metric": BOXES, "min_ratio": 5.00, "multiplier": 0.90, "tier_pct": None,
     "label": "Band B"},
    {"rule_id": None, "ratio_metric": BOXES, "min_ratio": 11.00, "multiplier": 1.05, "tier_pct": None,
     "label": "Band C"},
    {"rule_id": None, "ratio_metric": BOXES, "min_ratio": 40.00, "multiplier": 2.00, "tier_pct": None,
     "label": "Band D"},
]
OTHER_PLAN = {"id": "other-plan", "tier_ratio_metric": BOXES, "tier_below_min_multiplier": None}


def q(boxes, hours, acc=0.0, declared=True):
    return {"boxes": boxes, "accessory_dollars": acc, "scheduled_hours": hours,
            "boxes_declared": declared}


def standing_for(tiers, plan_metric, quantities, *, rule_id=None, metrics=METRICS):
    rows = T.ladder(tiers, metric_key=plan_metric, rule_id=rule_id)
    m = PP.measure(metrics.get(plan_metric), quantities)
    return rows, T.standing(rows, m), m


# ── §A THE LADDER IS THE PLAN'S OWN ROWS ─────────────────────────────────────────────────────────
lux = T.ladder(LUX_TIERS, metric_key=BOXES)
ok("A1 three plan-wide bands", len(lux) == 3, str(len(lux)))
ok("A2 numbered 1,2,3 in threshold order", [b["tier"] for b in lux] == [1, 2, 3], str(lux))
ok("A3 thresholds are the live 0/20/30", [b["min_ratio"] for b in lux] == [0.0, 20.0, 30.0],
   str([b["min_ratio"] for b in lux]))
ok("A4 multipliers are the live 0.75/1.00/1.15",
   [b["multiplier"] for b in lux] == [0.75, 1.0, 1.15], str([b["multiplier"] for b in lux]))
ok("A5 plan-wide bands pay with the multiplier", T.PAYS_WITH[lux[0]["kind"]] == "multiplier")
ok("A6 a plan-wide band carries no tier_pct", all(b["tier_pct"] is None for b in lux))

acc = T.ladder(LUX_TIERS, metric_key=ACC, rule_id=ACC_RULE)
ok("A7 three accessory bands", len(acc) == 3, str(len(acc)))
ok("A8 accessory thresholds 0/60/90", [b["min_ratio"] for b in acc] == [0.0, 60.0, 90.0])
ok("A9 accessory bands pay with tier_pct", T.PAYS_WITH[acc[0]["kind"]] == "tier_pct")
ok("A10 accessory rates 8/12/16%", [b["tier_pct"] for b in acc] == [0.08, 0.12, 0.16])
ok("A11 the plan-wide ladder does not contain the accessory rows",
   all(b["min_ratio"] not in (60.0, 90.0) for b in lux))
ok("A12 the accessory ladder does not contain the plan-wide rows",
   all(b["min_ratio"] not in (20.0, 30.0) for b in acc))

# THE CLAIM ITSELF: move the rows, and every target moves. These are the OLD 15/25 rows.
old_rows = [dict(t, min_ratio=({0.0: 0.0, 20.0: 15.0, 30.0: 25.0}.get(t["min_ratio"], t["min_ratio"])))
            for t in LUX_TIERS if t["rule_id"] is None]
old = T.ladder(old_rows, metric_key=BOXES)
ok("A13 the old rows yield the old ladder, with no code change",
   [b["min_ratio"] for b in old] == [0.0, 15.0, 25.0], str([b["min_ratio"] for b in old]))
ok("A14 and the box ask moves with it: 160h tier 2 was 24, is now 32",
   T.units_for_ratio(old[1]["min_ratio"], 160, scale=100.0) == 24
   and T.units_for_ratio(lux[1]["min_ratio"], 160, scale=100.0) == 32)
ok("A15 metric definition is read from the vocabulary, not the rows",
   (T.ladder_metric(lux, METRICS) or {}).get("scale") == 100.0)
ok("A16 a ladder whose metric the org has not declared has no definition",
   T.ladder_metric(lux, {}) is None)

# ── §B THE ASK IS IN BOXES, AND IT CEILS ─────────────────────────────────────────────────────────
ok("B1 160h -> tier 2 needs 32 boxes", T.units_for_ratio(20.0, 160, scale=100.0) == 32)
ok("B2 160h -> tier 3 needs 48 boxes", T.units_for_ratio(30.0, 160, scale=100.0) == 48)
ok("B3 it CEILS: 157h at 20/100 is 31.4 -> 32, never 31",
   T.units_for_ratio(20.0, 157, scale=100.0) == 32)
ok("B4 an exact boundary does not ceil past itself", T.units_for_ratio(20.0, 100, scale=100.0) == 20)
ok("B5 the lowest band is a floor nobody has to reach", T.units_for_ratio(0.0, 160, scale=100.0) == 0)
ok("B6 more_units_needed subtracts WHOLE boxes: 31 of 32 needs 1",
   T.more_units_needed(20.0, 31, 160, scale=100.0) == 1)
ok("B7 a rep already past the band needs 0, never a negative",
   T.more_units_needed(20.0, 40, 160, scale=100.0) == 0)
ok("B8 a rep at exactly the band needs 0", T.more_units_needed(20.0, 32, 160, scale=100.0) == 0)
ok("B9 the accessory ladder asks in DOLLARS on the same helper: 30 boxes at $90 = $2,700",
   T.units_for_ratio(90.0, 30, scale=1.0) == 2700)
ok("B10 and $60 a box on 30 boxes is $1,800", T.units_for_ratio(60.0, 30, scale=1.0) == 1800)

# ── §C A REP WHO CANNOT BE MEASURED IS TOLD SO, WITH NO FABRICATED GAP ───────────────────────────
for label, quantities in (("no hours row at all", q(35, None)),
                          ("zero hours", q(35, 0)),
                          ("negative hours", q(35, -8))):
    rows, st, m = standing_for(LUX_TIERS, BOXES, quantities)
    ok(f"C {label}: basis is not_measured_no_denominator",
       st["basis"] == PP.NOT_MEASURED_NO_DENOMINATOR, str(st["basis"]))
    ok(f"C {label}: NO tier is claimed", st["tier"] is None and st["current"] is None)
    ok(f"C {label}: NO ratio gap is fabricated", st["to_next_ratio"] is None)
    ok(f"C {label}: NO box ask is fabricated",
       T.more_units_needed(20.0, quantities["boxes"], quantities["scheduled_hours"],
                           scale=100.0) is None)
    ok(f"C {label}: the rep is still shown the first band to aim at",
       (st["next"] or {}).get("tier") == 1)
    ok(f"C {label}: and the message explains it is a data gap, not a result",
       "data gap" in str(st["message"]))

rows, st, _m = standing_for(LUX_TIERS, BOXES, q(0, None, declared=False))
ok("C7 an org that declared no box departments is unmeasurable, not zero",
   st["basis"] == PP.NOT_MEASURED_VOCABULARY_UNDECLARED, str(st["basis"]))
ok("C8 a rep with 0 boxes and real hours IS measured, at 0.0 — a measured zero is not a gap",
   standing_for(LUX_TIERS, BOXES, q(0, 160))[1]["value"] == 0.0)

# ── §D A TENANT WITH NO RATIO TIERS GETS THE EMPTY LADDER AND THE MESSAGE ────────────────────────
for label, tiers in (("no tiers at all", []),
                     ("None", None),
                     ("count tiers only", [{"rule_id": None, "min_count": 10, "multiplier": 1.2}])):
    rows = T.ladder(tiers, metric_key=BOXES)
    st = T.standing(rows, PP.measure(METRICS[BOXES], q(35, 160)))
    ok(f"D {label}: the ladder is EMPTY", rows == [], str(rows))
    ok(f"D {label}: basis says there is no ladder", st["basis"] == T.NO_LADDER, str(st["basis"]))
    ok(f"D {label}: no tier and no next band are invented",
       st["tier"] is None and st["next"] is None and st["current"] is None)
    ok(f"D {label}: the surface is given words to say so",
       "No performance bands are configured" in str(st["message"]))
    ok(f"D {label}: and NO LuxeLink threshold is reachable",
       "20" not in str(rows) and "30" not in str(rows))
ok("D5 the table of a missing ladder has no band cells",
   all(not r["bands"] for r in T.targets_table([], [80, 160], scale=100.0)))

# ── §E CROSS-TENANT NON-LEAK ─────────────────────────────────────────────────────────────────────
for order in ("lux first", "other first"):
    seq = [("lux", LUX_TIERS), ("other", OTHER_TIERS)]
    if order == "other first":
        seq.reverse()

    got = {}
    for who, tiers in seq:
        rows = T.ladder(tiers, metric_key=BOXES)
        got[who] = {"thresholds": [b["min_ratio"] for b in rows],
                    "standing": T.standing(rows, PP.measure(METRICS[BOXES], q(18, 160)))}
    ok(f"E {order}: LuxeLink answers with its own 0/20/30",
       got["lux"]["thresholds"] == [0.0, 20.0, 30.0], str(got["lux"]["thresholds"]))
    ok(f"E {order}: the other tenant answers with its own 0/5/11/40",
       got["other"]["thresholds"] == [0.0, 5.0, 11.0, 40.0], str(got["other"]["thresholds"]))
    # THE SAME REP FIGURE lands in a DIFFERENT band for each tenant, which is the non-leak made
    # observable rather than asserted: 11.25 boxes/100h is tier 1 at LuxeLink and tier 3 elsewhere.
    ok(f"E {order}: 11.25/100h is LuxeLink tier 1", got["lux"]["standing"]["tier"] == 1)
    ok(f"E {order}: 11.25/100h is the other tenant's tier 3", got["other"]["standing"]["tier"] == 3)
    ok(f"E {order}: neither read contains the other's thresholds",
       not (set(got["lux"]["thresholds"]) & {5.0, 11.0, 40.0})
       and not (set(got["other"]["thresholds"]) & {20.0, 30.0}))
    ok(f"E {order}: and the box ask differs accordingly",
       T.units_for_ratio(got["lux"]["thresholds"][1], 160, scale=100.0) == 32
       and T.units_for_ratio(got["other"]["thresholds"][1], 160, scale=100.0) == 8)

# ── §F THE LABEL REGRESSION — the live defect of 2026-12-02 ──────────────────────────────────────
STALE = [
    {"rule_id": None, "ratio_metric": BOXES, "min_ratio": 0.00, "multiplier": 0.75, "tier_pct": None,
     "label": "Productivity x0.75 — under 15 boxes per 100 scheduled hours"},
    {"rule_id": None, "ratio_metric": BOXES, "min_ratio": 20.00, "multiplier": 1.00, "tier_pct": None,
     "label": "Productivity x1.00 — 15 to 24.99 boxes per 100 hours"},
    {"rule_id": None, "ratio_metric": BOXES, "min_ratio": 30.00, "multiplier": 1.15, "tier_pct": None,
     "label": "Productivity x1.15 — 25 or more boxes per 100 hours"},
]
bad = T.label_disagreements(STALE)
ok("F1 the stale 15/25 labels on 20/30 rows ARE reported", len(bad) >= 1, str(bad))
ok("F2 all three stale rows are named, including the one reps read as their target",
   {d["min_ratio"] for d in bad} == {0.0, 20.0, 30.0}, str([d["min_ratio"] for d in bad]))
ok("F3 the report says the payout is unaffected",
   all("payout itself is unaffected" in d["reason"] for d in bad))
ok("F4 the CORRECTED labels are silent", T.label_disagreements(LUX_TIERS) == [],
   str(T.label_disagreements(LUX_TIERS)))
ok("F5 a label stating a percentage as 12 against tier_pct 0.12 is NOT reported",
   T.label_disagreements([t for t in LUX_TIERS if t["rule_id"]]) == [])
ok("F6 a blank label is not a disagreement",
   T.label_disagreements([dict(t, label=None) for t in LUX_TIERS]) == [])
ok("F7 a label with no numbers at all is not a disagreement",
   T.label_disagreements(OTHER_TIERS) == [], str(T.label_disagreements(OTHER_TIERS)))
ok("F8 a label mentioning the band ABOVE as well as its own is not reported",
   T.label_disagreements([dict(LUX_TIERS[1], label="x1.00 — 20 to 29.99, then 30 pays x1.15")]) == [])
ok("F9 two ladders are judged separately, so an accessory $60 never excuses a box 20 label",
   len(T.label_disagreements(STALE + [t for t in LUX_TIERS if t["rule_id"]])) >= 1)
ok("F10 a label is REPORTED, never rewritten",
   all(d["label"] == s["label"] for d, s in zip(bad, [t for t in STALE if t["min_ratio"] != 0.0])
       if d["min_ratio"] == s["min_ratio"]))

# ── §G THE PDF TIE-OUT ───────────────────────────────────────────────────────────────────────────
# LuxeLink_Rep_Targets_2026-12.pdf, "Your target in boxes — find your scheduled hours".
PDF_TABLE = {80: (16, 24, 2160), 100: (20, 30, 2700), 120: (24, 36, 3240),
             140: (28, 42, 3780), 160: (32, 48, 4320), 180: (36, 54, 4860)}
table = {r["denominator"]: r for r in T.targets_table(lux, sorted(PDF_TABLE), scale=100.0)}
for hours, (t2, t3, acc16) in PDF_TABLE.items():
    cells = {c["tier"]: c["units"] for c in table[hours]["bands"]}
    ok(f"G {hours}h -> tier 2 = {t2} boxes (PDF)", cells.get(2) == t2, str(cells))
    ok(f"G {hours}h -> tier 3 = {t3} boxes (PDF)", cells.get(3) == t3, str(cells))
    # "Accessories for 16% at tier 3" = the tier-3 box count at the top accessory threshold.
    ok(f"G {hours}h -> ${acc16} of accessories for 16% at tier 3 (PDF)",
       T.units_for_ratio(acc[2]["min_ratio"], cells.get(3), scale=1.0) == acc16)
ok("G7 the table omits tier 1, the floor nobody has to reach",
   all(1 not in {c["tier"] for c in r["bands"]} for r in table.values()))

# LuxeLink_Employee_Commission_Structure_2026-12.pdf, "A worked example": 30 boxes, 10 BYOD lines,
# $2,400 of accessories = $80 a box -> the 12% band; then the three hour figures.
WORKED = [(160, 18.75, 0.75), (120, 25.0, 1.0), (100, 30.0, 1.15)]
for hours, ratio, mult in WORKED:
    rows2, st2, m2 = standing_for(LUX_TIERS, BOXES, q(30, hours, acc=2400.0))
    ok(f"G worked {hours}h -> {ratio} boxes/100h (PDF)", abs(m2["value"] - ratio) < 1e-9,
       str(m2["value"]))
    ok(f"G worked {hours}h -> x{mult} (PDF)", (st2["current"] or {}).get("multiplier") == mult
       or (st2["basis"] == PP.MEASURED and st2["current"]["multiplier"] == mult), str(st2))
_accm = PP.measure(METRICS[ACC], q(30, 160, acc=2400.0))
_accst = T.standing(acc, _accm)
ok("G worked: $2,400 over 30 boxes is $80 a box (PDF)", abs(_accm["value"] - 80.0) < 1e-9)
ok("G worked: $80 a box is the 12% band (PDF)", _accst["current"]["tier_pct"] == 0.12)
ok("G worked: and $10 a box more reaches 16%",
   T.more_units_needed(acc[2]["min_ratio"], 2400.0, 30, scale=1.0) == 300)
# The PDF's own prose: "Work more boxes in the same hours and you move up a tier."
rows3, st3, _ = standing_for(LUX_TIERS, BOXES, q(30, 160, acc=2400.0))
ok("G the 160h rep is told how many more boxes reach tier 2",
   T.more_units_needed(st3["next"]["min_ratio"], 30, 160, scale=100.0) == 2, str(st3["next"]))
ok("G and the tier-3 rep has no next band to reach",
   standing_for(LUX_TIERS, BOXES, q(50, 160))[1]["next"] is None)

# ── §H THE MANAGER ROSTER ────────────────────────────────────────────────────────────────────────
roster_in = []
for name, boxes, hours in (("Kellie, Mark", 69, 255.0), ("Chauhan, Dixit", 4, 23.0),
                           ("Vega, Carlos", 41, None), ("Cabrera, Natasha", 35, None),
                           ("Romero, Brenda", 0, None)):
    quantities = q(boxes, hours)
    rows4, st4, _ = standing_for(LUX_TIERS, BOXES, quantities)
    roster_in.append({"rep": name, "store": "s", "market": "m",
                      "quantities": quantities, "standing": st4})
roster = T.unmeasured_roster(roster_in)
ok("H1 the three unmeasured reps are named", roster["count"] == 3, str(roster["count"]))
ok("H2 the two measured reps are counted, not listed", roster["measured"] == 2)
ok("H3 the share is visible at a glance", roster["total"] == 5)
ok("H4 an unmeasured rep WHO SOLD carries their box count, so the manager can rank them",
   {r["rep"]: r["boxes"] for r in roster["reps"]}.get("Vega, Carlos") == 41)
ok("H5 the message states the count and that nobody was penalised",
   "3 of 5" in str(roster["message"]) and "neither rewarded nor penalised" in str(roster["message"]))
ok("H6 every listed rep carries a REASON, never a bare flag",
   all(r["reason"] and "data gap" in r["reason"] for r in roster["reps"]))
ok("H7 a plan with no ladder lists nobody as unmeasured — there is nothing to measure against",
   T.unmeasured_roster([{"rep": "x", "standing": T.standing([], PP.measure(METRICS[BOXES], q(1, 1)))}]
                       )["count"] == 0)
ok("H8 bases are counted so the roster says WHY, not just how many",
   roster["by_basis"].get(PP.NOT_MEASURED_NO_DENOMINATOR) == 3, str(roster["by_basis"]))
ok("H9 an empty roster is empty, not an error",
   T.unmeasured_roster([])["count"] == 0 and T.unmeasured_roster(None)["message"] is None)

# ── §I DETERMINISM AND ORDER-INDEPENDENCE ────────────────────────────────────────────────────────
import random                                                   # noqa: E402
shuf = list(LUX_TIERS)
random.Random(7).shuffle(shuf)
ok("I1 the ladder is order-independent",
   T.ladder(shuf, metric_key=BOXES) == T.ladder(LUX_TIERS, metric_key=BOXES))
ok("I2 and so is the disagreement report",
   sorted(str(d) for d in T.label_disagreements(shuf))
   == sorted(str(d) for d in T.label_disagreements(LUX_TIERS)))
ok("I3 repeated calls are identical",
   T.ladder(LUX_TIERS, metric_key=BOXES) == T.ladder(LUX_TIERS, metric_key=BOXES))
ok("I4 the module writes nothing into the rows it is given",
   LUX_TIERS[1]["min_ratio"] == 20.00 and "tier" not in LUX_TIERS[1])

# ── §J THE COUNT TRAVELS ON THE BAND, SO EVERY SURFACE PRINTS THE SAME NUMBER ────────────────────
# OWNER DIRECTIVE 2026-12-14: *"these targets should be shown in employee dashboards also"*, after
# *"how does the productivity per hour calculated in terms of numbers for easy understanding of sales
# reps rather than doing per hour"*. The employee dashboard and the portal render
# `tier_display.bands`, which carried RATIOS only, so a rep read "14.78 more to the top tier" while
# `/my/targets` told the SAME rep "21 more boxes". One question, two surfaces, two answers.
def rep_row(tiers, quantities, *, plan_metric=BOXES, rule_metric=None, metrics=METRICS):
    """A `router.rep_tier_targets` rep row, built the way the endpoint builds one."""
    _rows, st, _m = standing_for(tiers, plan_metric, quantities, metrics=metrics)
    row = {"rep": "Kellie, Mark", "plan_name": "p", "quantities": quantities, "standing": st,
           "metric": metrics.get(plan_metric), "rule_standings": []}
    if rule_metric:
        _rr, rst, _rm = standing_for(tiers, rule_metric, quantities, rule_id=ACC_RULE,
                                     metrics=metrics)
        row["rule_standings"].append({"rule_id": ACC_RULE, "rule": "Accessories",
                                      "metric_key": rule_metric,
                                      "metric": metrics.get(rule_metric), "standing": rst})
    return row


def disp(tiers, quantities, **kw):
    return T.tier_display(rep_row(tiers, quantities, **kw), stored_tier=1.0, tier_source="plan")


# Kellie Mark's own live December figures, measured in production 2026-12-14: 138.0 scheduled hours,
# 21 boxes, band 1 of 3 at 15.22 — the rep whose dashboard sentence the owner was reading.
KELLIE = q(21, 138.0)
_kb = disp(LUX_TIERS, KELLIE)["bands"][0]
ok("J1 the band carries HOW MANY MORE BOXES, not only a ratio distance",
   _kb["more_units_needed"] == 7, str(_kb.get("more_units_needed")))
ok("J2 …and the TOTAL the band asks for on this rep's own scheduled hours",
   _kb["units_for_next"] == 28, str(_kb.get("units_for_next")))
ok("J3 the TOP band's two figures travel beside them",
   (_kb["units_for_top"], _kb["more_units_to_top"]) == (42, 21),
   str((_kb.get("units_for_top"), _kb.get("more_units_to_top"))))
ok("J4 the quantity is NAMED, so a count is never printed with the wrong noun",
   (_kb["unit_kind"], _kb["unit_noun"]) == ("boxes", "boxes"), str(_kb.get("unit_kind")))
ok("J5 the denominator travels with its own value and noun, so the sentence can say ON WHAT",
   (_kb["denominator_kind"], _kb["denominator_value"], _kb["denominator_noun"])
   == ("scheduled_hours", 138.0, "scheduled hours"), str(_kb.get("denominator_value")))
ok("J6 ★ the SENTENCE is composed on the server, in boxes, exactly once",
   _kb["count_sentence"] == ("You need 7 more boxes (28 in total on 138 scheduled hours) to reach "
                            "tier 2 of 3. The top tier 3 of 3 needs 21 more boxes (42 in total)."),
   repr(_kb.get("count_sentence")))
ok("J7 …and the HEADLINE carries it, because the browser composes nothing",
   "7 more boxes (28 in total on 138 scheduled hours)" in disp(LUX_TIERS, KELLIE)["headline"],
   disp(LUX_TIERS, KELLIE)["headline"])
ok("J8 the per-hour ratio is still there — the count is ADDED, nothing a surface reads is removed",
   round(_kb["to_top_ratio"], 2) == 14.78 and round(_kb["to_next_ratio"], 2) == 4.78,
   str(_kb.get("to_top_ratio")))

# ★ THE REFUSALS SURVIVE ★ — the whole §COMMCALC-87.4 point, now one layer further out.
_nb = disp(LUX_TIERS, q(41, None))["bands"][0]
ok("J9 a rep with NO scheduled hours gets None for every count — never a fabricated target",
   all(_nb[k] is None for k in ("units_for_next", "more_units_needed", "units_for_top",
                                "more_units_to_top")), str(_nb))
ok("J10 …and NO sentence, keeping the 'could not be measured' words",
   _nb["count_sentence"] is None and "not measured" in disp(LUX_TIERS, q(41, None))["headline"])
ok("J11 …and never a 0, which would read as a target already met",
   0 not in (_nb["more_units_needed"], _nb["more_units_to_top"]))
_tb = disp(LUX_TIERS, q(50, 160.0))["bands"][0]
ok("J12 a rep ALREADY on the top band has no distance to it — None, not 0",
   _tb["at_top"] is True and _tb["more_units_to_top"] is None and _tb["count_sentence"] is None,
   str(_tb.get("more_units_to_top")))
ok("J13 a tenant with NO ladder gets no bands and the message, never a count",
   disp([], q(21, 138.0))["bands"] == []
   and disp([], q(21, 138.0))["headline"] == T.NO_LADDER_MESSAGE)
ok("J14 an org that has declared no box vocabulary cannot be given a box count",
   disp(LUX_TIERS, q(21, 138.0, declared=False))["bands"][0]["count_sentence"] is None)

# ★ A DOLLAR BAND IS NOT A BOX BAND ★ — why the served fields are `units_*`, not `boxes_*`.
_accb = [b for b in disp(LUX_TIERS, q(30, 160.0, acc=2400.0), rule_metric=ACC)["bands"]
         if b["kind"] == T.RULE_SCOPED][0]
ok("J15 the accessory band counts ACCESSORY DOLLARS, not boxes",
   (_accb["unit_kind"], _accb["unit_noun"]) == ("accessory_dollars", "accessory dollars"),
   str(_accb.get("unit_kind")))
ok("J16 …over BOXES as its denominator, which is a different quantity from the other ladder's",
   (_accb["denominator_kind"], _accb["denominator_value"]) == ("boxes", 30),
   str(_accb.get("denominator_kind")))
ok("J17 …and its count is the PDF's own $300 more to 16%", _accb["more_units_to_top"] == 300,
   str(_accb.get("more_units_to_top")))
ok("J18 no band ever asks a rep for 'more boxes' when what it counts is dollars — the denominator "
   "may well BE boxes, and says so, but the ask is in the numerator's own noun",
   "more accessory dollars" in str(_accb["count_sentence"])
   and "more boxes" not in str(_accb["count_sentence"]), str(_accb["count_sentence"]))
ok("J19 each band is identified by its OWN rule, so a caller dereferences rather than counting",
   [b["rule_id"] for b in disp(LUX_TIERS, q(30, 160.0, acc=2400.0), rule_metric=ACC)["bands"]]
   == [None, ACC_RULE])

ok("J20 one more unit is SINGULAR — '1 more box', never '1 more boxs'",
   "1 more box (" in str(disp(LUX_TIERS, q(31, 160.0))["bands"][0]["count_sentence"]),
   str(disp(LUX_TIERS, q(31, 160.0))["bands"][0]["count_sentence"]))
ok("J21 every quantity this engine can measure has a noun, so no sentence is ever withheld for want "
   "of a word",
   all(T.unit_noun(k) for k in set(PP.RATIO_NUMERATORS) | set(PP.RATIO_DENOMINATORS)),
   str([k for k in set(PP.RATIO_NUMERATORS) | set(PP.RATIO_DENOMINATORS) if not T.unit_noun(k)]))
ok("J22 a quantity with no noun yields NO sentence rather than one with a placeholder in it",
   T.unit_noun("widgets") is None)

# ★ ONE HOME ★ — the band's count IS `units_for_ratio` / `more_units_needed`, not a second copy.
ok("J23 the band's figures equal the one-home helpers called directly",
   (_kb["units_for_next"], _kb["more_units_needed"])
   == (T.units_for_ratio(20.0, 138.0, scale=100.0),
       T.more_units_needed(20.0, 21, 138.0, scale=100.0)))
# The OLD 15/25 rows: 15.22 per 100 is band 2 there, so the next band is 25 and the ask is 35 boxes
# — a different target from the 28 the live 20/30 rows ask for, purely because the rows differ.
_ob24 = disp(old_rows, KELLIE)["bands"][0]
ok("J24 move the plan's own rows and the COUNT moves with them, with no code change",
   (_ob24["units_for_next"], _ob24["more_units_needed"])
   == (T.units_for_ratio(25.0, 138.0, scale=100.0), T.more_units_needed(25.0, 21, 138.0, scale=100.0))
   == (35, 14) and _ob24["more_units_needed"] != _kb["more_units_needed"],
   str((_ob24.get("units_for_next"), _ob24.get("more_units_needed"))))

# ★ CROSS-TENANT NON-LEAK, ON THE COUNT ITSELF (owner rule 2026-10-30) ★
_ob = disp(OTHER_TIERS, q(5, 160.0))["bands"][0]
ok("J25 the second tenant's count comes from ITS OWN thresholds (band B at 5 per 100)",
   _ob["units_for_next"] == T.units_for_ratio(5.0, 160.0, scale=100.0) == 8,
   str(_ob.get("units_for_next")))
ok("J26 …and is not LuxeLink's 32, which is what the SAME 160 hours ask for on LuxeLink's rows",
   _ob["units_for_next"] != 32
   and disp(LUX_TIERS, q(5, 160.0))["bands"][0]["units_for_next"] == 32,
   str(_ob.get("units_for_next")))
ok("J27 reading the two in either order changes neither",
   disp(OTHER_TIERS, q(5, 160.0))["bands"][0]["count_sentence"] == _ob["count_sentence"]
   and disp(LUX_TIERS, KELLIE)["bands"][0]["count_sentence"] == _kb["count_sentence"])
ok("J28 the second tenant's sentence names its own band count (4 bands, not 3)",
   "of 4" in str(_ob["count_sentence"]) and "of 3" not in str(_ob["count_sentence"]),
   str(_ob["count_sentence"]))

# ── §Z ARMED NEGATIVE CONTROL — these MUST fail, or this harness proves nothing ──────────────────
NEG = []


def neg(name, cond):
    NEG.append((name, cond))


neg("Z1 a rounded-DOWN box ask would pass", T.units_for_ratio(20.0, 157, scale=100.0) == 31)
neg("Z2 an unmeasured rep fabricating a gap would pass",
    standing_for(LUX_TIERS, BOXES, q(35, None))[1]["to_next_ratio"] is not None)
neg("Z3 an empty ladder yielding LuxeLink's thresholds would pass",
    [b["min_ratio"] for b in T.ladder([], metric_key=BOXES)] == [0.0, 20.0, 30.0])
neg("Z4 the other tenant reading LuxeLink's band would pass",
    T.standing(T.ladder(OTHER_TIERS, metric_key=BOXES),
               PP.measure(METRICS[BOXES], q(18, 160)))["tier"] == 1)
neg("Z5 the stale labels passing silently would pass", T.label_disagreements(STALE) == [])
neg("Z6 a measured zero reading as a data gap would pass",
    standing_for(LUX_TIERS, BOXES, q(0, 160))[1]["basis"] != PP.MEASURED)
neg("Z7 the dashboard band carrying no count at all would pass",
    disp(LUX_TIERS, KELLIE)["bands"][0].get("count_sentence") is None)
neg("Z8 an unmeasured rep being handed a box count would pass",
    disp(LUX_TIERS, q(41, None))["bands"][0]["more_units_needed"] is not None)
neg("Z9 a rep on the top band being told they are 0 boxes away would pass",
    disp(LUX_TIERS, q(50, 160.0))["bands"][0]["more_units_to_top"] == 0)
neg("Z10 the accessory band's count being named in BOXES would pass",
    disp(LUX_TIERS, q(30, 160.0, acc=2400.0), rule_metric=ACC)["bands"][1]["unit_kind"] == "boxes")
neg("Z11 the headline keeping the ratio alone, with no count in it, would pass",
    "more boxes" not in disp(LUX_TIERS, KELLIE)["headline"])

for nm, cond in NEG:
    ok(f"NEG {nm} -> correctly FAILS", not cond)

print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
for f in FAIL:
    print("  FAIL", f)
sys.exit(1 if FAIL else 0)
