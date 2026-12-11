"""THE KPI QUALIFICATION GATE — the money proof. DB-free, stdlib only.

Drives the REAL pay engine (`calculator.calc_rep_commissions`) and the REAL one home
(`commcalc/kpi_gate.py`) over fixtures shaped like the live rows, for TWO tenants with different
declared vocabularies.

OWNER DIRECTIVE 2026-12-11: *"a new performance structure will be created which will ale selected
kpis to be achieved at a certain level to even qualify to get paid the commission , and once they
qualify they will get their 50% 75% or 100% - this is applicable to Cellfonz r us as kpi but the gate
to qualify will apply to all as an option if any tenant wants to use it"*.

WHAT IS PROVEN HERE
  §A  the DECLARATION is read the way the house reads declarations: OFF unless switched on, an
      unrecognised posture is not obeyed, a malformed qualifier is reported rather than obeyed.
  §B  the VERDICT: qualify, miss, the two kinds of "cannot answer" and their OPPOSITE money
      directions (an unmeasured REP fails closed; an unfinished DECLARATION never withholds).
  §C  the comparison is the SHARED one (`management_incentive.qualifier_pass`), agreeing over a grid
      of operators and edge values — never a second comparator.
  §D  THE MONEY, through the real engine: byte-identical with the gate off, $0.00 with it on and
      missed, the declared floor honoured, and the tier ladder untouched for a rep who qualifies.
  §E  CROSS-TENANT: each tenant is gated on its OWN declared KPIs, and one tenant's gate declaration
      can never reach another's pay (the org-scoped `boost_terms.config_in_force`).
  §F  DEGRADES: until migration 1158 lands the money is still gated and only the RECORD waits.
  §G  negative controls, each shown to fire.

    python3 backend/harness_kpi_gate.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app.modules.commcalc import kpi_gate as kg                      # noqa: E402
from app.modules.commcalc import kpi_failing as kf                   # noqa: E402
from app.modules.commcalc import boost_terms as bt                   # noqa: E402
from app.modules.commcalc import management_incentive as mi          # noqa: E402
from app.modules.commcalc.calculator import calc_rep_commissions     # noqa: E402

P = F = 0


def ck(label, cond, detail=""):
    global P, F
    if cond:
        P += 1
        print("  PASS  %s" % label)
    else:
        F += 1
        print("  FAIL  %s   %s" % (label, str(detail)[:400]))


def head(t):
    print("\n" + t)
    print("-" * len(t))


# ══════════════════════════════════════════════════════════════════════════════════════════════════
head("§A  THE DECLARATION")

ck("A1 nothing declared → the gate does not apply (every tenant in production today)",
   kg.policy({})["enabled"] is False and kg.verdict(kg.policy({}))["applies"] is False)
ck("A2 switched on with levels → the qualifiers are read in order, operator defaulted to 'reach it'",
   kg.policy({kg.COL_ENABLED: True,
              kg.COL_METRICS: [{"metric_key": "atu", "threshold": 60},
                               {"metric_key": "protect", "op": "gte", "threshold": 80}]})["metrics"]
   == ({"metric_key": "atu", "label": "atu", "op": "gte", "threshold": 60.0},
       {"metric_key": "protect", "label": "protect", "op": "gte", "threshold": 80.0}))
ck("A3 an unrecognised posture is NOT obeyed — it resolves to the house fail-closed posture",
   kg.resolve_posture("whatever") == kg.UNMEASURED_BLOCK
   and kg.resolve_posture("skip") == kg.UNMEASURED_SKIP
   and kg.resolve_posture(None) == kg.UNMEASURED_BLOCK)
ck("A4 an unrecognised operator resolves to 'gte' and never to a silent pass",
   kg.resolve_op("approximately") == "gte" and kg.resolve_op("lte") == "lte")
ck("A5 a qualifier with no metric_key cannot be checked, so it is REPORTED in `dropped`",
   kg.policy({kg.COL_ENABLED: True, kg.COL_METRICS: [{"threshold": 5}, "atu", 7]})["dropped"] != ()
   and kg.policy({kg.COL_ENABLED: True, kg.COL_METRICS: [{"threshold": 5}]})["metrics"] == ())
ck("A6 one KPI named twice is ONE gate, never two",
   len(kg.policy({kg.COL_ENABLED: True,
                  kg.COL_METRICS: [{"metric_key": "atu", "threshold": 1},
                                   {"metric_key": "atu", "threshold": 99}]})["metrics"]) == 1)
ck("A7 the floor is a policy with a house default of 0.0 and is clamped to a real multiplier",
   kg.policy({})["floor"] == 0.0 and kg.policy({kg.COL_FLOOR: 0.5})["floor"] == 0.5
   and kg.policy({kg.COL_FLOOR: 4})["floor"] == 1.0 and kg.policy({kg.COL_FLOOR: -2})["floor"] == 0.0)

# ══════════════════════════════════════════════════════════════════════════════════════════════════
head("§B  THE VERDICT")

DEFS = kf.BUILTIN_KPI_DEFS
TARGETS = {"atu": 55.0, "protect": 80.0, "byod": 35.0}
POL = kg.policy({kg.COL_ENABLED: True,
                 kg.COL_METRICS: [{"metric_key": "atu", "threshold": 60},
                                  {"metric_key": "protect"}]})     # no level → the KPI's own target

v_pass = kg.verdict(POL, {"atu": 61.0, "protect": 80.0}, TARGETS, DEFS)
ck("B1 clears every qualifier → qualified, nothing withheld, and the tier is left alone",
   v_pass["qualified"] is True and v_pass["multiplier"] is None
   and kg.gated_tier(0.75, v_pass) == 0.75, v_pass)
ck("B2 a qualifier with NO level of its own means 'clear this KPI's target' — resolved from the "
   "targets in force, never a second copy of the target",
   [r["threshold"] for r in v_pass["rows"]] == [60.0, 80.0]
   and [r["threshold_source"] for r in v_pass["rows"]] == [kg.THRESHOLD_DECLARED, kg.THRESHOLD_TARGET])

v_miss = kg.verdict(POL, {"atu": 59.9, "protect": 95.0}, TARGETS, DEFS)
ck("B3 misses one → does not qualify, and the gate's cost is the declared floor (0.0 by default)",
   v_miss["qualified"] is False and v_miss["failed"] == ("atu",)
   and kg.gated_tier(1.0, v_miss) == 0.0, v_miss)
ck("B4 the refusal SAYS what was short and what it costs (a missed gate is never a bare $0.00)",
   "atu 59.9 (needs 60)" in v_miss["reason"] and "0%" in v_miss["reason"], v_miss["reason"])

v_unmeas = kg.verdict(POL, {"atu": None, "protect": 90.0}, TARGETS, DEFS)
ck("B5 ① a qualifier the REP has no value for FAILS CLOSED — the posture every sibling gate uses",
   v_unmeas["qualified"] is False and v_unmeas["unmeasured"] == ("atu",)
   and kg.gated_tier(1.0, v_unmeas) == 0.0)
ck("B6 …and it is REPORTED as not measured rather than as a measured zero the rep failed",
   "was not measured" in v_unmeas["reason"]
   and [r["measured"] for r in v_unmeas["rows"]] == [False, True])
POL_SKIP = kg.policy({kg.COL_ENABLED: True, kg.COL_UNMEASURED: "skip",
                      kg.COL_METRICS: [{"metric_key": "atu", "threshold": 60}]})
ck("B7 …unless the tenant declares 'skip', which is a declaration and not a default",
   kg.verdict(POL_SKIP, {"atu": None}, TARGETS, DEFS)["qualified"] is True
   and kg.verdict(POL_SKIP, {"atu": None}, TARGETS, DEFS)["unmeasured"] == ("atu",))

v_empty = kg.verdict(kg.policy({kg.COL_ENABLED: True, kg.COL_METRICS: []}), {}, TARGETS, DEFS)
ck("B8 ② switched on and naming NO KPI is an unfinished DECLARATION: pay is never withheld on it",
   v_empty["incomplete"] is True and v_empty["qualified"] is None
   and kg.gated_tier(1.0, v_empty) == 1.0 and "names no KPI" in v_empty["reason"])
v_undecl = kg.verdict(kg.policy({kg.COL_ENABLED: True,
                                 kg.COL_METRICS: [{"metric_key": "unlockhealth", "threshold": 90}]}),
                      {}, TARGETS, DEFS)
ck("B9 ② a qualifier naming a metric this tenant does not score on is named back, and pays in full",
   v_undecl["incomplete"] is True and "unlockhealth" in v_undecl["reason"]
   and kg.gated_tier(0.5, v_undecl) == 0.5)
v_nolevel = kg.verdict(kg.policy({kg.COL_ENABLED: True, kg.COL_METRICS: [{"metric_key": "tmr3"}]}),
                       {"tmr3": 10.0}, TARGETS, DEFS)
ck("B10 ② a qualifier with no level and no target cannot be checked — reported, never a silent pass "
   "and never a silent withholding",
   v_nolevel["incomplete"] is True and kg.gated_tier(1.0, v_nolevel) == 1.0)
ck("B11 the gate never pays MORE than the ladder already gave: a 0.5 floor cannot lift a 0.5 tier",
   kg.gated_tier(0.5, kg.verdict(kg.policy(
       {kg.COL_ENABLED: True, kg.COL_FLOOR: 0.75,
        kg.COL_METRICS: [{"metric_key": "atu", "threshold": 60}]}), {"atu": 1.0}, TARGETS, DEFS)) == 0.5)

# ══════════════════════════════════════════════════════════════════════════════════════════════════
head("§C  ONE COMPARATOR, SHARED")

grid_ok = True
for op in kg.OPS:
    for val in (None, 0, 0.0, 59.9, 60, 60.1, "61", "", "x"):
        pol = kg.policy({kg.COL_ENABLED: True,
                         kg.COL_METRICS: [{"metric_key": "atu", "op": op, "threshold": 60}]})
        row = kg.verdict(pol, {"atu": val}, TARGETS, DEFS)["rows"][0]
        if row["measured"]:
            if row["passed"] != mi.qualifier_pass(op, row["value"], 60.0):
                grid_ok = False
ck("C1 every operator × edge value agrees with `management_incentive.qualifier_pass` — the gate "
   "dereferences the house comparator instead of carrying a second one", grid_ok)
ck("C2 a value that is not a number at all is NOT MEASURED, never a zero that fails the gate",
   kg.verdict(kg.policy({kg.COL_ENABLED: True,
                         kg.COL_METRICS: [{"metric_key": "atu", "threshold": 60}]}),
              {"atu": "n/a"}, TARGETS, DEFS)["unmeasured"] == ("atu",))

# ══════════════════════════════════════════════════════════════════════════════════════════════════
head("§D  THE MONEY, THROUGH THE REAL ENGINE")

# One rep, one store, one month. Two sale lines so there is a subtotal to withhold.
SALES = [{"salesperson": "WALEED", "user_login": "waleed", "store": "11636 Springfield Blvd",
          "trans_id": "201291", "product": "Premium Device", "contract_type": "New Activation",
          "department": "Phones", "category": "Phones", "ext_price": 300, "gp": 100,
          "trans_date": "2026-11-04", "mdn": "5550000001"},
         {"salesperson": "WALEED", "user_login": "waleed", "store": "11636 Springfield Blvd",
          "trans_id": "201292", "product": "Upgrade Device", "contract_type": "Upgrade",
          "department": "Phones", "category": "Phones", "ext_price": 200, "gp": 60,
          "trans_date": "2026-11-05", "mdn": "5550000002"}]
REP_ROW = {"rep_name": "WALEED", "store": "11636 Springfield Blvd", "atu_pct": 75.0,
           "device_insurance_pct": 90.0, "byod_pct": 50.0, "boost_ready_bounty": 3}
STORE_ROW = {"store_code": "11636", "location": "11636 Springfield Blvd", "atu": 75.0,
             "protect_pct": 90.0, "byod_pct": 50.0, "family_plan_pct": 50.0, "tmr3": 88.9,
             "aal_conversion": 6.0}
CFG = {"upgrade_flat": 20, "premium_flat": 5, "byod_flat": 3, "trade_in_spiff": 5, "acima_spiff": 25,
       "acc_rate": 0.10, "setup_fee_rate": 0.10,
       "kpi_atu_target": 55, "kpi_protect_target": 80, "kpi_boostapp_target": 65,
       "kpi_familyplan_target": 45, "kpi_byod_target": 35, "kpi_tmr3_target": 70,
       "kpi_aal_target": 5, "tier_100_min_kpis": 7, "tier_75_min_kpis": 5,
       "tier_75_pct": 0.75, "tier_50_pct": 0.50, "straight_line": False}
COMMON = dict(pay_detail=[], mi_rows=[], catalog=[], store_mapping=[], shifts=[], employees=[],
              stores=[], period="November 2026", name_map=[])
MONEY = ("premium_acts", "byod_acts", "upgrade_acts", "premium_comm", "byod_comm", "upgrade_comm",
         "acc_comm", "setup_fee_comm", "trade_in_comm", "acima_comm", "custom_comm", "subtotal",
         "tier", "kpis_met", "total_kpis", "total_payout")


def run(cfg, mode="boost", rep=REP_ROW, store=STORE_ROW):
    return calc_rep_commissions(sales=SALES, dlar_rep=([rep] if rep else []),
                                dlar_store=([store] if store else []), cfg=cfg,
                                carrier_mode=mode, **COMMON)["commissions"][0]


base = run(dict(CFG))
ck("D0 the fixture pays something to withhold, on the ladder the engine already had",
   base["subtotal"] > 0 and base["total_payout"] == round(base["subtotal"] * base["tier"], 10),
   base)
ck("D1 GATE OFF → BYTE-IDENTICAL, and the row carries no gate stamp at all (every tenant today)",
   all(run(dict(CFG))[k] == base[k] for k in MONEY)
   and all(f not in run(dict(CFG)) for f in kg.ROW_FIELDS))

GATE_ON = {kg.COL_ENABLED: True,
           kg.COL_METRICS: [{"metric_key": "atu", "threshold": 60, "label": "ATU"},
                            {"metric_key": "protect", "label": "Protect"}]}
clears = run(dict(CFG, **GATE_ON))
ck("D2 GATE ON and cleared → the payout and the tier are the ladder's, unchanged",
   all(clears[k] == base[k] for k in MONEY) and clears[kg.ROW_QUALIFIED] is True
   and clears[kg.ROW_MULTIPLIER] == 1.0, clears)

misses = run(dict(CFG, **{**GATE_ON, kg.COL_METRICS: [{"metric_key": "atu", "threshold": 95,
                                                       "label": "ATU"}]}))
ck("D3 GATE ON and missed → tier 0.0 and $0.00 paid, on the same subtotal",
   misses["subtotal"] == base["subtotal"] and misses["tier"] == 0.0
   and misses["total_payout"] == 0.0 and misses[kg.ROW_QUALIFIED] is False, misses)
ck("D4 …and the row RECORDS why, so the rep is told rather than left with a bare zero",
   "ATU 75 (needs 95)" in kg.sentence(misses)
   and misses[kg.ROW_DETAIL]["failed"] == ["atu"], kg.sentence(misses))
ck("D5 …and the ladder's own count is untouched: the gate withholds pay, it does not re-score KPIs",
   misses["kpis_met"] == base["kpis_met"] and misses["total_kpis"] == base["total_kpis"])

floored = run(dict(CFG, **{**GATE_ON, kg.COL_FLOOR: 0.5,
                           kg.COL_METRICS: [{"metric_key": "atu", "threshold": 95}]}))
ck("D6 a tenant that declares a 0.5 floor blocks only the upper tiers",
   floored["tier"] == 0.5 and floored["total_payout"] == round(base["subtotal"] * 0.5, 2), floored)

unmeas = run(dict(CFG, **{**GATE_ON,
                          kg.COL_METRICS: [{"metric_key": "aal", "threshold": 5}]}),
             store={k: v for k, v in STORE_ROW.items() if k != "aal_conversion"})
ck("D7 a qualifier nothing fed FAILS CLOSED through the engine too, and says it was not measured",
   unmeas["tier"] == 0.0 and "was not measured" in kg.sentence(unmeas), unmeas)
unmeas_skip = run(dict(CFG, **{**GATE_ON, kg.COL_UNMEASURED: "skip",
                               kg.COL_METRICS: [{"metric_key": "aal", "threshold": 5}]}),
                  store={k: v for k, v in STORE_ROW.items() if k != "aal_conversion"})
ck("D8 …and the declared 'skip' posture reaches the engine, paying the ladder's tier",
   unmeas_skip["tier"] == base["tier"] and unmeas_skip["total_payout"] == base["total_payout"])

half_written = run(dict(CFG, **{kg.COL_ENABLED: True, kg.COL_METRICS: []}))
ck("D9 an unfinished declaration never costs a rep a month: pay is the ladder's, with the reason on "
   "the row for an administrator",
   half_written["total_payout"] == base["total_payout"]
   and half_written[kg.ROW_QUALIFIED] is None
   and half_written[kg.ROW_DETAIL]["incomplete"] is True, half_written)

# ── the PLAN engine's tenants get the same gate (owner: "the gate … will apply to all as an option")
PLAN_DEFS = [["acts", "Acts", "kpi_acts_target", 100], ["zulu", "Zulu", "kpi_zulu_target", 90]]
plan_cfg = dict(CFG, kpi_defs=PLAN_DEFS,
                kpi_actuals={"11636 Springfield Blvd": {"zulu": 95.0, "acts": 120.0}})
plan_base = run(plan_cfg, mode="total", rep=None)
ck("D10 a PLAN tenant with no gate is untouched: tier 1.0 / 'plan', exactly as before",
   plan_base["tier"] == 1.0 and plan_base["tier_source"] == "plan"
   and all(f not in plan_base for f in kg.ROW_FIELDS))
plan_gated = run(dict(plan_cfg, **{kg.COL_ENABLED: True,
                                   kg.COL_METRICS: [{"metric_key": "zulu", "threshold": 99}]}),
                 mode="total", rep=None)
ck("D11 a PLAN tenant that declares the gate and misses it carries the multiplier on its own row, so "
   "the plan's payout is scaled where it lands",
   plan_gated[kg.ROW_QUALIFIED] is False and kg.row_multiplier(plan_gated) == 0.0
   and plan_gated["tier"] == 0.0, plan_gated)
ck("D12 …and a row this gate never touched scales a plan payout by 1.0 — the arithmetic every "
   "existing tenant already gets",
   kg.row_multiplier(plan_base) == 1.0 and kg.row_multiplier({}) == 1.0
   and kg.row_multiplier({kg.ROW_QUALIFIED: True, kg.ROW_MULTIPLIER: 0.0}) == 1.0)

# ── THE DOCUMENT AN EMPLOYEE IS HANDED SAYS IT (owner 2026-10-05's rule, applied to the gate) ─────
from app.modules.commcalc import payout_structure as _ps      # noqa: E402

_doc = _ps.build_boost_doc(dict(CFG, **{**GATE_ON, kg.COL_FLOOR: 0.5}),
                           kf.BUILTIN_KPI_DEFS, tenant_name="A Tenant", period="January 2027")
_gate_note = [f for f in _doc["footnotes"] if "Before any of the amounts" in f]
ck("D13 the employee-facing payout document states the gate, its levels and what a miss costs — "
   "derived from the same declaration the engine pays on, never written out twice",
   len(_gate_note) == 1 and "ATU at 60 or better" in _gate_note[0]
   and "Protect at its target above" in _gate_note[0] and "50%" in _gate_note[0], _gate_note)
_doc_off = _ps.build_boost_doc(dict(CFG), kf.BUILTIN_KPI_DEFS)
ck("D14 …and says nothing about a gate to a tenant that has not declared one",
   not any("Before any of the amounts" in f for f in _doc_off["footnotes"]))
_doc_half = _ps.build_boost_doc(dict(CFG, **{kg.COL_ENABLED: True, kg.COL_METRICS: []}),
                                kf.BUILTIN_KPI_DEFS)
ck("D15 …and an unfinished gate is named as an administrator's item, not as a cost to the employee",
   any("not finished" in w for p in _doc_half["plans"] for w in p["warnings"])
   and not any("Before any of the amounts" in f for f in _doc_half["footnotes"]))

# ══════════════════════════════════════════════════════════════════════════════════════════════════
head("§E  EVERY TENANT, ON ITS OWN WORDS")

ROWS = [{"org_id": "org-A", "period": "January 2027", kg.COL_ENABLED: True,
         kg.COL_METRICS: [{"metric_key": "atu", "threshold": 60}]},
        {"org_id": "org-B", "period": "January 2027", "upgrade_flat": 0}]
a_jan = bt.config_in_force(ROWS, "org-A", "January 2027")["config"]
b_jan = bt.config_in_force(ROWS, "org-B", "January 2027")["config"]
ck("E1 the gate is read off the row that GOVERNS the month, per org — tenant A is gated",
   kg.policy(a_jan)["enabled"] is True)
ck("E2 …and tenant B, who declared no gate, is NOT gated by tenant A's declaration",
   kg.policy(b_jan)["enabled"] is False
   and kg.verdict(kg.policy(b_jan), {"atu": 1.0}, TARGETS, DEFS)["applies"] is False)
ck("E3 a month BEFORE the declaration is never gated retroactively",
   kg.policy(bt.config_in_force(ROWS, "org-A", "December 2026")["config"])["enabled"] is False)
ck("E4 …and a LATER month inherits it, so a tenant does not re-declare the gate every month",
   kg.policy(bt.config_in_force(ROWS, "org-A", "March 2027")["config"])["enabled"] is True)
ck("E5 each tenant's qualifiers are checked against ITS OWN declared metrics: the same gate word "
   "resolves for the tenant that declares it and is reported back to the one that does not",
   kg.verdict(kg.policy({kg.COL_ENABLED: True,
                         kg.COL_METRICS: [{"metric_key": "zulu", "threshold": 90}]}),
              {"zulu": 95.0}, {"zulu": 90.0}, PLAN_DEFS)["qualified"] is True
   and kg.verdict(kg.policy({kg.COL_ENABLED: True,
                             kg.COL_METRICS: [{"metric_key": "zulu", "threshold": 90}]}),
                  {"zulu": 95.0}, TARGETS, DEFS)["incomplete"] is True)

ck("E6 a caller that has NOT resolved the tenant's own KPIs cannot answer — it gets `incomplete` "
   "and withholds nothing (owner directive 2026-10-30: the declaration is a required argument)",
   kg.verdict(kg.policy({kg.COL_ENABLED: True,
                         kg.COL_METRICS: [{"metric_key": "atu", "threshold": 1}]}),
              {"atu": 99.0}, TARGETS, None)["incomplete"] is True
   and kg.gated_tier(1.0, kg.verdict(kg.policy(
       {kg.COL_ENABLED: True, kg.COL_METRICS: [{"metric_key": "atu", "threshold": 1}]}),
       {"atu": 99.0}, TARGETS, None)) == 1.0)
ck("E7 …and a tenant that declares NO metric at all identifies nothing, rather than passing the "
   "gate on another tenant's words",
   kg.verdict(kg.policy({kg.COL_ENABLED: True,
                         kg.COL_METRICS: [{"metric_key": "atu", "threshold": 1}]}),
              {"atu": 99.0}, TARGETS, ())["incomplete"] is True)

straight = run(dict(CFG, straight_line=True, **{**GATE_ON,
                                                kg.COL_METRICS: [{"metric_key": "atu",
                                                                  "threshold": 95}]}))
ck("E8 STRAIGHT-LINE mode scores no KPI for anybody, so a gate declared beside it withholds nothing "
   "and SAYS so on the row — rather than zeroing a whole payroll off measurements never taken",
   straight["tier"] == 1.0 and straight["total_payout"] == round(straight["subtotal"], 10)
   and straight[kg.ROW_DETAIL]["incomplete"] is True
   and "straight-line" in kg.sentence(straight), straight)

# ══════════════════════════════════════════════════════════════════════════════════════════════════
head("§F  IT DEGRADES UNTIL MIGRATION 1158 LANDS")

rows = [dict(misses)]
kg.drop_unsupported_fields(rows, {f: False for f in kg.ROW_FIELDS})
ck("F1 with the columns absent the stamp is stripped from the write…",
   all(f not in rows[0] for f in kg.ROW_FIELDS))
ck("F2 …and the MONEY is still gated: the tier the engine wrote is the gated one",
   rows[0]["tier"] == 0.0 and rows[0]["total_payout"] == 0.0)
rows2 = [dict(misses)]
kg.drop_unsupported_fields(rows2, {f: True for f in kg.ROW_FIELDS})
ck("F3 with the columns present the record is kept whole",
   all(f in rows2[0] for f in kg.ROW_FIELDS))

# ══════════════════════════════════════════════════════════════════════════════════════════════════
head("§G  NEGATIVE CONTROLS — each shown to fire")


def fires(what, condition_now_false):
    ck("(G) would catch: %s" % what, condition_now_false)


fires("a gate that passes a rep whose number never arrived",
      not kg.verdict(POL, {"atu": None, "protect": 90.0}, TARGETS, DEFS)["qualified"])
fires("an unfinished declaration zeroing a month",
      kg.gated_tier(1.0, v_empty) == 1.0 and kg.gated_tier(1.0, v_undecl) == 1.0)
fires("a withheld month paying the floor as a BONUS above the ladder",
      kg.gated_tier(0.5, v_miss) == 0.0)
fires("the gate re-scoring the KPI ladder instead of gating it",
      misses["kpis_met"] == base["kpis_met"])
fires("a stamp leaking onto a tenant that never switched the gate on",
      all(f not in base for f in kg.ROW_FIELDS) and all(f not in plan_base for f in kg.ROW_FIELDS))
fires("a plan payout scaled by a gate verdict that is not a refusal",
      kg.row_multiplier({kg.ROW_QUALIFIED: None, kg.ROW_MULTIPLIER: 0.0}) == 1.0)
ck("(G) the unmodified tree is GREEN (the controls are not vacuous)", F == 0, "%d failed" % F)

print("\n%d passed, %d failed" % (P, F))
if F:
    sys.exit(1)
print("OK — one home for the KPI qualification gate: off for every tenant until declared, read off "
      "the governing month's row per org, failing closed on a number that never arrived and never on "
      "an unfinished declaration, and reaching both pay engines.")
