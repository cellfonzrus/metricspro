#!/usr/bin/env python3
"""PROOF: a rep is told WHICH BANDS THEY ARE ON, never a multiplier dressed as a score.

OWNER ASK (2026-12-09), verbatim: *"teh rep commision is showing 100% as thier tier on luxelink it
shoudl show whioch accessory tier they fall under and which activatiomn tier they fall under till
todays date ... and the employee dashboard shoudl show them how far they are from reaching teh top
tier"*.

★ THE CLASS: "100%" WAS NOT A SCORE, IT WAS A NOT-APPLICABLE PRINTED AS ONE ★
`calculator.py` writes `tier: 1.0, tier_source: 'plan'` for every rep of a PLAN tenant, with the
comment "A PLAN TENANT IS NOT KPI-TIERED". That 1.0 is the identity element of a multiplication the
plan engine does not use — it is the platform saying *this question does not apply here*. Nine
surfaces printed it as `Math.round(tier * 100) + '%'`, so a LuxeLink rep read "tier 100%" and a
manager read a full score where there was no score at all. Meanwhile the rep's REAL standing — which
of the plan's productivity bands and which of its accessory bands they are in — was already measured
by the pay path and shown on exactly one page.

THE FIX IS A SHARED ANSWER, NOT NINE REPAIRED STRINGS. `plan_tier_targets.tier_display` is the one
home for "what tier is this rep on, in words", and it gives THREE answers because there are three
cases, which is why no surface may decide for itself:

  · a KPI-tiered tenant — the stored `tier` IS a score and is shown as the percentage it always was
  · a plan tenant WITH ratio ladders — one band per ladder, numbered, with the figure behind it
  · a plan tenant with NO ladders — SAID SO. Never "100%", never "0%", never a borrowed ladder
    (owner directive 2026-10-30: nothing declared means nothing identified, and the surface says so)

★ AND THE TOP BAND, which nothing could answer before ★ `select_next_tier` named the band above you;
nobody named the LAST one. "How far am I from the top" therefore had no home and a dashboard that
answered it would have compared thresholds itself. `plan_productivity.select_top_tier` is its
sibling, and it differs from the other two on purpose: it returns the band even for an UNMEASURED
rep, because *what is the highest band on my plan* is answerable when *where am I* is not.

DB-FREE. Every band in this file is hand-built; no threshold here comes from any tenant.
Lock: `backend/harness_rep_tier_display_lock.py`. Index §COMMCALC-114.
"""
import sys

sys.path.insert(0, __file__.rsplit("/", 1)[0])

from app.modules.commcalc import plan_productivity as PP  # noqa: E402
from app.modules.commcalc import plan_tier_targets as TT  # noqa: E402

FAILED = []


def ok(label, cond):
    print(("  ok   " if cond else "  FAIL ") + label)
    if not cond:
        FAILED.append(label)


def band(min_ratio, mult=None, pct=None, label=None, rule_id=None, metric="boxes_per_100_hours"):
    return {"min_ratio": min_ratio, "multiplier": mult, "tier_pct": pct, "label": label,
            "rule_id": rule_id, "ratio_metric": metric}


# Three productivity bands and three accessory bands, in the SHAPE LuxeLink declares (thresholds
# invented here, so this file proves the mechanism and not one tenant's numbers).
PROD = [band(0, mult=0.75, label="under 20"), band(20, mult=1.00, label="20 to 29.99"),
        band(30, mult=1.15, label="30 or more")]
ACC = [band(0, pct=0.08, rule_id="r1", metric="accessory_dollars_per_box"),
       band(15, pct=0.10, rule_id="r1", metric="accessory_dollars_per_box"),
       band(25, pct=0.12, rule_id="r1", metric="accessory_dollars_per_box")]
PROD_LADDER = TT.ladder(PROD, metric_key="boxes_per_100_hours")
ACC_LADDER = TT.ladder(ACC, metric_key="accessory_dollars_per_box", rule_id="r1")


def measured(value):
    return {"basis": PP.MEASURED, "value": value, "reason": PP.REASONS[PP.MEASURED]}


def unmeasured(basis=PP.NOT_MEASURED_NO_DENOMINATOR):
    return {"basis": basis, "value": None, "reason": PP.REASONS[basis]}


print("\n§A  select_top_tier — the band nothing could name before")
_top, _why = PP.select_top_tier(PROD, 24.0, PP.MEASURED)
ok("A1 the top band is the HIGHEST threshold, not the last row written",
   _top is not None and _top.get("min_ratio") == 30 and _why == PP.MEASURED)
ok("A2 order of the rows does not decide it",
   PP.select_top_tier(list(reversed(PROD)), 24.0, PP.MEASURED)[0].get("min_ratio") == 30)
_t2, _w2 = PP.select_top_tier(PROD, None, PP.NOT_MEASURED_NO_DENOMINATOR)
ok("A3 ★ an UNMEASURED rep is still told what the top band is, with their own basis as the reason "
   "— 'what is the highest band' is answerable when 'where am I' is not",
   _t2 is not None and _t2.get("min_ratio") == 30 and _w2 == PP.NOT_MEASURED_NO_DENOMINATOR)
ok("A4 no ladder yields no band and says which fact that is",
   PP.select_top_tier([], 24.0, PP.MEASURED) == (None, PP.NO_RATIO_TIERS))
ok("A5 a rep ON the top band is still told the top band (it is not 'next')",
   PP.select_top_tier(PROD, 44.0, PP.MEASURED)[0].get("min_ratio") == 30)
ok("A6 the top band and select_tier agree for a rep above every threshold",
   PP.select_top_tier(PROD, 44.0, PP.MEASURED)[0] is PP.select_tier(PROD, 44.0, PP.MEASURED)[0])
ok("A7 rows with no min_ratio are not bands and cannot be the top",
   PP.select_top_tier([{"min_count": 99, "multiplier": 2.0}], 1.0, PP.MEASURED)
   == (None, PP.NO_RATIO_TIERS))

print("\n§B  standing() now carries the TOP band and the distance to it")
st = TT.standing(PROD_LADDER, measured(24.0))
ok("B1 a measured rep on band 2 of 3 is told the top is band 3",
   st["tier"] == 2 and (st.get("top") or {}).get("tier") == 3)
ok("B2 at_top is False for them, and the gap is in the ladder's own ratio unit",
   st.get("at_top") is False and st.get("to_top_ratio") == 6.0)
_sttop = TT.standing(PROD_LADDER, measured(31.0))
ok("B3 ★ a rep ON the top band has at_top True and NO gap — not 0 dressed as a target",
   _sttop["tier"] == 3 and _sttop.get("at_top") is True and _sttop.get("to_top_ratio") is None)
_stun = TT.standing(PROD_LADDER, unmeasured())
ok("B4 ★ an unmeasured rep is told the top band but NEVER a distance to it — nothing is estimated "
   "in place of a measurement",
   (_stun.get("top") or {}).get("tier") == 3 and _stun.get("to_top_ratio") is None
   and _stun.get("at_top") is None)
# A ladder with NO floor band — PROD's lowest threshold is 0, so on it nobody can be below the
# lowest and the BELOW_LOWEST_TIER branch is unreachable.
PROD_NOFLOOR = TT.ladder(PROD[1:], metric_key="boxes_per_100_hours")
_stlow = TT.standing(PROD_NOFLOOR, measured(5.0))
ok("B5 a measured rep under every band still gets both targets",
   _stlow["basis"] == PP.BELOW_LOWEST_TIER and _stlow["to_next_ratio"] == 15.0
   and _stlow.get("to_top_ratio") == 25.0 and _stlow.get("at_top") is False
   and _stlow.get("of") == 2)
_stnone = TT.standing([], measured(24.0))
ok("B6 no ladder: no top, no gap, and the no-bands sentence",
   _stnone.get("top") is None and _stnone.get("to_top_ratio") is None
   and _stnone["message"] == TT.NO_LADDER_MESSAGE)
ok("B7 a one-band ladder makes that band BOTH current and top, with no next",
   (lambda s: s["tier"] == 1 and (s.get("top") or {}).get("tier") == 1 and s.get("next") is None
    and s.get("at_top") is True)(TT.standing(TT.ladder([band(0, mult=1.0)],
                                                       metric_key="boxes_per_100_hours"),
                                             measured(4.0))))

ok("B8 ★ the share of the way to the top band is SERVED, so no progress bar is computed twice "
   "and ends up disagreeing with itself",
   TT.standing(PROD_LADDER, measured(24.0))["to_top_pct"] == 0.8
   and TT.standing(PROD_LADDER, measured(31.0))["to_top_pct"] == 1.0
   and TT.standing(PROD_LADDER, unmeasured())["to_top_pct"] is None
   and TT.standing([], measured(24.0))["to_top_pct"] is None)
ok("B9 a single-band ladder has nothing to climb, so a measured rep is ALL the way there — not a "
   "division by zero and not 0%",
   TT.standing(TT.ladder([band(0, mult=1.0)], metric_key="boxes_per_100_hours"),
               measured(4.0))["to_top_pct"] == 1.0)
ok("B10 the share never exceeds 1 for a rep far above the top band",
   TT.standing(PROD_LADDER, measured(900.0))["to_top_pct"] == 1.0)

print("\n§C  tier_display — THE THREE ANSWERS, and the 100% that must never come back")
PLAN_ROW = {"rep": "A", "plan_name": "LuxeLink Performance Plan",
            "standing": TT.standing(PROD_LADDER, measured(24.0)),
            "quantities": {"boxes": 38, "scheduled_hours": 158.0},
            "rule_standings": [{"rule": "Accessories", "metric_key": "accessory_dollars_per_box",
                                "standing": TT.standing(ACC_LADDER, measured(16.0))}]}
d = TT.tier_display(PLAN_ROW, stored_tier=1.0, tier_source="plan")
ok("C1 a plan tenant with ladders reports kind 'bands', never the stored tier",
   d["kind"] == TT.DISPLAY_BANDS)
ok("C2 ★ the owner's two bands are BOTH named, each numbered within its own ladder",
   len(d["bands"]) == 2 and d["bands"][0]["tier"] == 2 and d["bands"][0]["of"] == 3
   and d["bands"][1]["tier"] == 2 and d["bands"][1]["of"] == 3)
ok("C3 each band says what it pays WITH — a productivity band a multiplier, an accessory band a "
   "percentage — read from PAYS_WITH rather than guessed from which column is filled in",
   d["bands"][0]["pays_with"] == TT.PAYS_WITH[TT.PLAN_WIDE]
   and d["bands"][0]["pays"] == 1.00
   and d["bands"][1]["pays_with"] == TT.PAYS_WITH[TT.RULE_SCOPED]
   and d["bands"][1]["pays"] == 0.10)
ok("C4 ★ NO band, headline or badge prints the stored tier as a percentage",
   "100%" not in (d["headline"] + d["badge"] + str(d["bands"])))
ok("C5 the figure behind each band travels with it, so a reader can check the band themselves",
   d["bands"][0]["value"] == 24.0 and d["bands"][1]["value"] == 16.0)
ok("C6 the badge is short enough for a table cell and names both ladders",
   len(d["badge"]) <= 40 and d["badge"].count("2") == 2 and "Accessories" in d["badge"])
ok("C7 the headline is a sentence a rep can read, and names the top band they are reaching for",
   "3" in d["headline"] and d["bands"][0]["at_top"] is False)

_kpi = TT.tier_display({"standing": TT.standing([], unmeasured(PP.NO_RATIO_TIERS))},
                       stored_tier=0.75, tier_source="dlar")
ok("C8 ★ a KPI-tiered tenant keeps the percentage it always had — the stored tier IS a score there, "
   "and this fix must not take it away",
   _kpi["kind"] == TT.DISPLAY_KPI and "75%" in _kpi["badge"] and _kpi["stored_tier"] == 0.75)

_nold = TT.tier_display({"standing": TT.standing([], measured(24.0)), "rule_standings": []},
                        stored_tier=1.0, tier_source="plan")
ok("C9 ★ a plan tenant with NO ladders is TOLD SO — not 100%, not 0%, not another tenant's bands "
   "(owner directive 2026-10-30)",
   _nold["kind"] == TT.DISPLAY_NO_LADDER and _nold["message"] == TT.NO_LADDER_MESSAGE
   and "%" not in _nold["badge"] and not _nold["bands"])

_unm = TT.tier_display({"standing": TT.standing(PROD_LADDER, unmeasured()),
                        "rule_standings": []}, stored_tier=1.0, tier_source="plan")
ok("C10 ★ a rep the ladder could not measure is shown their basis and NO band number — a data gap "
   "is not a performance result",
   _unm["kind"] == TT.DISPLAY_BANDS and _unm["bands"][0]["tier"] is None
   and _unm["bands"][0]["measured"] is False
   and _unm["bands"][0]["message"] == PP.REASONS[PP.NOT_MEASURED_NO_DENOMINATOR]
   and "%" not in _unm["badge"])
ok("C11 and that rep is still told how many bands there are to aim at",
   _unm["bands"][0]["of"] == 3 and (_unm["bands"][0].get("top") or {}).get("tier") == 3)

_at = TT.tier_display({"standing": TT.standing(PROD_LADDER, measured(31.0)),
                       "rule_standings": []}, stored_tier=1.0, tier_source="plan")
ok("C12 a rep on the top band is told they are there, rather than shown a target of 0",
   _at["bands"][0]["at_top"] is True and _at["bands"][0]["to_top_ratio"] is None
   and _at["bands"][0]["to_top_pct"] == 1.0)

print("\n§D  the words live HERE, so nine surfaces cannot each invent their own")
ok("D1 every reason a band carries is one of plan_productivity's own, verbatim",
   all((b.get("message") in PP.REASONS.values()) or b.get("message") == TT.NO_LADDER_MESSAGE
       for row in (d, _unm, _nold, _at) for b in (row["bands"] or [])))
ok("D2 the three display kinds are spelled once and are distinct",
   len({TT.DISPLAY_BANDS, TT.DISPLAY_KPI, TT.DISPLAY_NO_LADDER}) == 3)
ok("D3 tier_display is PURE — the same row twice gives the same answer and the row is not mutated",
   TT.tier_display(PLAN_ROW, stored_tier=1.0, tier_source="plan") == d
   and "tier_display" not in PLAN_ROW)
ok("D4 ★ a caller that hands no tier_source cannot be answered with a percentage: unknown provenance "
   "is NOT a licence to print the stored number",
   "%" not in TT.tier_display({"standing": TT.standing(PROD_LADDER, measured(24.0))},
                              stored_tier=1.0, tier_source=None)["badge"])

print("\n§E  negative controls — each check above can go red")
ok("E1 a ladder whose top band were read as the last ROW would fail A2",
   TT.ladder(list(reversed(PROD)), metric_key="boxes_per_100_hours")[-1]["min_ratio"] == 30)
ok("E2 printing the stored tier would fail C4",
   "100%" in f"{round(1.0 * 100)}%")
ok("E3 a no-ladder tenant falling back to PROD would fail C9",
   TT.tier_display({"standing": TT.standing(PROD_LADDER, measured(24.0))},
                   stored_tier=1.0, tier_source="plan")["kind"] == TT.DISPLAY_BANDS)

print()
if FAILED:
    print(f"FAILED {len(FAILED)} check(s):")
    for f in FAILED:
        print("  - " + f)
    sys.exit(1)
print("ALL CHECKS PASSED (rep tier display, index §COMMCALC-114)")
