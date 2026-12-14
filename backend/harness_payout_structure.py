"""HARNESS — payout_structure.py (the employee-facing Payout Structure PDF).

The risk in this document is not that it crashes: it is that it prints a WRONG RATE on a page an employee
reads as policy. Every section below targets a specific way that could happen, and the fixtures are taken
from LUXELINK'S REAL ROWS (measured 2026-08-11) rather than invented, so a passing harness means the real
document is right.

  A. Trap ① — `amount` and `pct` are both populated; only the one the engine reads may be printed.
  B. Trap ② — `contains` is a substring test, `in` is a list. Confusing them broadens a rule.
  C. Trap ③ — "per unit" resolves through the mig-260 pay gate; a tender rule pays once per DEVICE.
  D. Zero-rate and non-qualifying rules never appear in the pay table.
  E. Honest degradation — empty plan, unassigned plan, inactive plan, missing config.
  F. Exclusions carry their own operator vocabulary (word/prefix/suffix).
  G. The PDF actually renders, escapes markup, and survives hostile text.
  J. Trap ④ — a plan's MULTI-MONTH schedule is part of what it pays.
  H. ARMED negative control — a deliberately wrong expectation MUST fail, or this harness proves nothing.

Run: python3 harness_payout_structure.py     (no DB, no network — pure fixtures)
"""
import sys
import os

# Anchored to THIS FILE's directory so the harness runs identically from `backend/` and
# from the repo root (commit 564c171f).
_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)

from app.modules.commcalc import payout_structure as ps   # noqa: E402
from app.modules.commcalc import plan_pay_gate as gate    # noqa: E402

PASS, FAIL = [], []

# ── reportlab: SKIP (loudly) vs PRODUCT DEFECT ───────────────────────────────────────────────────
# This file used to die on `ModuleNotFoundError: No module named 'reportlab'`. Before making it
# tolerate that, the question that actually matters was answered: does the PRODUCT need reportlab at
# runtime, and is the deployment missing it?
#
#   It needs it   — app/modules/notify/render.py::build_pdf and three other shipped modules import
#                   reportlab lazily inside the render call. Those are live code paths, not tests.
#   It declares it — backend/requirements.txt line 13, `reportlab>=4.2.0`, uncommented.
#   It installs it — backend/Dockerfile: `RUN pip install --no-cache-dir -r requirements.txt`.
#
# So the deployed image HAS reportlab and there is no production defect here. What is missing is
# this HARNESS CONTAINER's copy (it is short 7 declared deps: uvicorn, reportlab, pdfplumber, segno,
# anthropic, playwright, pywebpush). That is an environment gap, and a skip is the honest answer.
#
# But a blanket `try: import reportlab / except: pass` would ALSO stay quiet on the day someone adds
# a shipped import of a package nobody declared — the real, dangerous version of this failure. So
# the gate below distinguishes the two, and only ONE of them is a skip:
#   installed              -> RUN the PDF assertions for real.
#   missing but DECLARED   -> SKIP, counted and printed in the summary. Never a silent pass.
#   missing and UNDECLARED -> FAIL loudly: shipped code importing a package the deployment does not
#                             install is a production defect, and this harness will say so.
SKIPPED = []


def _pdf_backend():
    """('run' | 'skip' | 'defect', message) for the reportlab PDF backend."""
    import importlib.util
    installed = importlib.util.find_spec("reportlab") is not None
    req = os.path.join(_HERE, "requirements.txt")
    declared = False
    try:
        for line in open(req, encoding="utf-8"):
            line = line.strip()
            if line and not line.startswith("#") and line.split("[")[0].split("=")[0] \
                    .split(">")[0].split("<")[0].strip().lower() == "reportlab":
                declared = True
                break
    except OSError:
        pass
    if installed:
        return "run", "reportlab present"
    if declared:
        return "skip", ("reportlab is DECLARED in backend/requirements.txt and installed by the "
                        "Dockerfile, but is absent from THIS container — environment gap, not a "
                        "product defect. Install it to run these assertions: pip install reportlab")
    return "defect", ("PRODUCT DEFECT: shipped code imports reportlab but backend/requirements.txt "
                      "does not declare it — the deployed image would 500 on every PDF export")


PDF_MODE, PDF_WHY = _pdf_backend()


def skip(name, why):
    SKIPPED.append(name)
    print(f"  SKIP {name}\n       {why}")




def check(label, got, want):
    if got == want:
        PASS.append(label)
    else:
        FAIL.append(f"{label}\n      got:  {got!r}\n      want: {want!r}")


def check_in(label, needle, hay):
    if needle in hay:
        PASS.append(label)
    else:
        FAIL.append(f"{label}\n      {needle!r} not found in {hay!r}")


def check_not_in(label, needle, hay):
    if needle not in hay:
        PASS.append(label)
    else:
        FAIL.append(f"{label}\n      {needle!r} WAS found in {hay!r} (must not be)")


def section(t):
    print(f"\n── {t}")


# ── REAL LUXELINK ROWS (measured 2026-08-11 via sbsql against commcalc.commission_rule) ────────────
R_NY_ACC = {"label": "Accessories", "match_field": "accessory", "match_op": "equals",
            "match_value": "yes", "qualifies": True, "payout_kind": "pct_price",
            "amount": "10.0", "pct": "0.1", "tiered": False, "sort": 1}
R_NY_ACT = {"label": "Activations", "match_field": "category", "match_op": "equals",
            "match_value": "KittedBranded", "qualifies": True, "payout_kind": "flat_per_unit",
            "amount": "10.0", "pct": "0.0", "tiered": False, "sort": 0}
R_CHI_ACC = {"label": "accessory", "match_field": "accessory", "match_op": "equals",
             "match_value": "yes", "qualifies": True, "payout_kind": "pct_price",
             "amount": "0.175", "pct": "0.175", "tiered": False, "sort": 0}
R_CHI_EDGE = {"label": "edge", "match_field": "tender_type", "match_op": "contains",
              "match_value": "Credit Card; TW Financing Prepaid", "qualifies": True,
              "payout_kind": "flat_per_unit", "amount": "25.0", "pct": "0.0", "sort": 1}
R_CHI_UPG = {"label": "upgrade", "match_field": "contract_type", "match_op": "equals",
             "match_value": "Upgrade", "qualifies": True, "payout_kind": "flat_per_unit",
             "amount": "0.0", "pct": "0.0", "sort": 7}
R_DM_VHI = {"label": "VHI", "match_field": "product_desc", "match_op": "contains",
            "match_value": "Verizon Home Internet", "qualifies": True,
            "payout_kind": "flat_per_unit", "amount": "2.0", "pct": "0.0", "sort": 1}

# ══════════════════════════════════════════════════════════════════════════════════════════════════
section("A. TRAP ① — the rate printed is the rate the ENGINE reads (amount vs pct)")

# The single most dangerous row in the tenant: amount=10.0 AND pct=0.1 on a pct_price rule.
# commission_engine._line_payout reads `pct` -> 10% of price. Printing `amount` would promise $10/unit.
rate, zero = ps.describe_rate(R_NY_ACC)
check("A1 NY accessory prints the pct the engine uses", rate, "10% of the sale price")
check_not_in("A2 NY accessory NEVER prints the decoy $10.00 amount", "$10", rate)
check("A3 NY accessory is not flagged zero-pay", zero, False)

check("A4 Chicago accessory = 17.5% of sale price", ps.describe_rate(R_CHI_ACC)[0],
      "17.5% of the sale price")
check("A5 flat_per_unit reads `amount`", ps.describe_rate(R_NY_ACT)[0], "$10.00")
check("A6 flat_per_unit $25 edge", ps.describe_rate(R_CHI_EDGE)[0], "$25.00")

# Every pct_* kind must read pct, and every flat kind must read amount. A decoy is planted in the
# unread field of each so a swapped read is caught, not merely a wrong format.
for kind, basis in (("pct_gp", "of gross profit"), ("pct_price", "of the sale price"),
                    ("pct_price_over_cost", "of the margin (sale price less cost)"),
                    ("pct_mrc", "of the monthly plan charge")):
    r = {"payout_kind": kind, "pct": "0.05", "amount": "999.0"}
    check(f"A7.{kind} reads pct, ignores the $999 decoy", ps.describe_rate(r)[0], f"5% {basis}")
r_flat = {"payout_kind": "flat", "amount": "100.0", "pct": "0.99"}
check("A8 flat bonus reads amount, ignores the 99% decoy", ps.describe_rate(r_flat)[0], "$100.00 bonus")

check("A9 money() always carries cents", ps.money(25), "$25.00")
check("A10 pct() trims trailing zeros", ps.pct(0.10), "10%")
check("A11 pct() keeps real decimals", ps.pct(0.175), "17.5%")

section("B. TRAP ② — `contains` is a substring, `in` is a list")

cond = ps.describe_condition(R_CHI_EDGE)
check("B1 contains renders as a single literal string", cond,
      'Payment method contains “Credit Card; TW Financing Prepaid”')
check_not_in("B2 a contains value is NEVER split into 'any of'", "any of", cond)

r_in = dict(R_CHI_EDGE, match_op="in", match_value="Cash,Credit Card")
check("B3 `in` renders as a list", ps.describe_condition(r_in),
      'Payment method is any of: “Cash”, “Credit Card”')
r_in1 = dict(R_CHI_EDGE, match_op="in", match_value="Cash")
check("B4 a one-value `in` reads naturally", ps.describe_condition(r_in1), 'Payment method is “Cash”')
check("B5 equals is exact", ps.describe_condition(R_CHI_UPG), 'Contract type is “Upgrade”')
check("B6 accessory=yes reads as a category", ps.describe_condition(R_NY_ACC),
      "Any item classified as an accessory")
check("B7 accessory=no is negated, not dropped",
      ps.describe_condition(dict(R_NY_ACC, match_value="no")),
      "Any item NOT classified as an accessory")
check("B8 match_field=any covers everything",
      ps.describe_condition({"match_field": "any"}), "Every sale line")
check("B9 an unknown field is humanized, never dropped",
      ps.describe_condition({"match_field": "weird_new_field", "match_op": "equals", "match_value": "x"}),
      'Weird new field is “x”')
check("B10 a blank match_value is stated, not silently rendered as everything",
      ps.describe_condition({"match_field": "category", "match_op": "equals", "match_value": ""}),
      "Category (no value set)")

section("C. TRAP ③ — frequency comes from the pay gate, not from the words 'per unit'")

# Under the code defaults (which ARE the owner's 2026-08-01 ruling), a flat_per_unit rule matching on
# tender_type collapses to one payment per DEVICE. This is the 8x$25 overpayment fix.
freq, note = ps.describe_frequency(R_CHI_EDGE)
check("C1 a tender-matched flat rule pays once per device", freq, "Once per device")
check("C2 ... and carries the explanatory footnote", bool(note and "accessories" in note), True)

freq2, note2 = ps.describe_frequency(R_DM_VHI)
check("C3 a product-matched flat rule pays per item", freq2, "Each qualifying item")
check("C4 ... with no dedup footnote", note2, None)

check("C5 a pct rule is never deduped", ps.describe_frequency(R_NY_ACC)[0], "Each qualifying item")
check("C6 a flat bonus is once per period", ps.describe_frequency(r_flat)[0], "Once per pay period")
check("C7 an explicit per-rule unit_basis wins",
      ps.describe_frequency(dict(R_DM_VHI, unit_basis="per_transaction"))[0], "Once per transaction")

# The document must follow a tenant that has RECONFIGURED the gate, not the code default.
off = {"enabled": False, "auto_txn_level_fields": ["tender_type"], "default_basis": "per_device"}
check("C8 gate disabled by the tenant => per line, and the doc says so",
      ps.describe_frequency(R_CHI_EDGE, off)[0], "Each qualifying item")
custom = dict(gate.UNIT_DEFAULTS, default_basis="per_transaction")
check("C9 tenant's own default_basis is honoured",
      ps.describe_frequency(R_CHI_EDGE, custom)[0], "Once per transaction")

# Independent confirmation that C1 is the ENGINE's answer and not this module's opinion.
check("C10 resolve_unit_basis agrees (same resolver the payout uses)",
      gate.resolve_unit_basis(R_CHI_EDGE, gate.UNIT_DEFAULTS), ("per_device", "auto_txn_field"))

section("D. Zero-rate and non-qualifying rules stay OUT of the pay table")

plan_chi = {"id": "p1", "name": "Total Employee Comp Chicago", "is_active": True,
            "rules": [R_CHI_ACC, R_CHI_EDGE, R_CHI_UPG], "tiers": [],
            "assignments": [{"scope": "employee", "scope_value": f"Rep {i}"} for i in range(32)]}
doc = ps.build_doc([plan_chi], tenant_name="Luxelink Wireless LLC", generated_at="August 11, 2026", as_of=None)
p = doc["plans"][0]
paid = {i["what"] for i in p["pay_items"]}
unpaid = {i["what"] for i in p["no_pay_items"]}
check("D1 the $0 upgrade rule is not presented as paying", "Upgrade" in paid, False)
check("D2 ... it is disclosed as not paying", "Upgrade" in unpaid, True)
check("D3 the paying rules are listed", paid, {"Accessory", "Edge"})
check("D4 a $0 rule says why",
      p["no_pay_items"][0]["why"], "Currently set to zero — earns no incentive.")

nq = dict(R_DM_VHI, qualifies=False, label="tracked only")
doc_nq = ps.build_doc([dict(plan_chi, rules=[R_CHI_ACC, nq])], as_of=None)
check("D5 qualifies=false is disclosed as tracking-only",
      doc_nq["plans"][0]["no_pay_items"][0]["why"], "Tracked for reporting only — does not pay.")
check("D6 ... and never in the pay table",
      [i["what"] for i in doc_nq["plans"][0]["pay_items"]], ["Accessory"])

# Presentation of the tenant's own shorthand labels must never RENAME their products.
check("D7 an all-lowercase label is sentence-cased", ps.display_label("accessory"), "Accessory")
check("D8 an acronym is left alone (Title-case would give 'Vhi')", ps.display_label("VHI"), "VHI")
check("D9 ... and so is FIOS", ps.display_label("FIOS"), "FIOS")
check("D10 a mixed-case label is untouched", ps.display_label("edge Financing"), "edge Financing")
check("D11 an empty label is safe", ps.display_label(None), "")
check("D12 a labelless rule falls back to its condition, not a blank cell",
      ps.build_doc([dict(plan_chi, rules=[dict(R_NY_ACT, label="")])], as_of=None)["plans"][0]["pay_items"][0]["what"],
      "Category is “KittedBranded”")

section("E. Honest degradation")

empty = {"id": "p2", "name": "Total Comp Sales manager", "is_active": True, "rules": [], "tiers": [],
         "assignments": [{"scope": "employee", "scope_value": "Jose Utrera"}]}
d_empty = ps.build_doc([empty], as_of=None)
check("E1 a plan with no rules warns that it pays nothing",
      any("earns $0.00" in w for w in d_empty["plans"][0]["warnings"]), True)
check("E2 ... and shows no pay rows", d_empty["plans"][0]["pay_items"], [])

unassigned = dict(plan_chi, assignments=[])
check("E3 an unassigned plan is called out",
      any("not assigned to anyone" in w for w in ps.build_doc([unassigned], as_of=None)["plans"][0]["warnings"]),
      True)

inactive = dict(plan_chi, id="p3", name="Zzz Paused", is_active=False)
d_ord = ps.build_doc([inactive, plan_chi], as_of=None)
check("E4 inactive plans sort last, not hidden", [x["name"] for x in d_ord["plans"]],
      ["Total Employee Comp Chicago", "Zzz Paused"])
check("E5 inactive is flagged", d_ord["plans"][1]["active"], False)

tiered_no_table = dict(plan_chi, rules=[dict(R_CHI_ACC, tiered=True)])
check("E6 a tier-scaled rule with no tier table is explained",
      any("no tiers configured" in w for w in ps.build_doc([tiered_no_table], as_of=None)["plans"][0]["warnings"]),
      True)

check("E7 assignments summarise headcount", p["applies"]["lines"][0], "32 named employees")
check("E8 singular reads correctly", ps.describe_assignments(
    [{"scope": "employee", "scope_value": "Jose Utrera"}])["lines"][0], "1 named employee")
check("E9 a default-scope plan explains precedence", ps.describe_assignments(
    [{"scope": "default", "scope_value": None}])["lines"],
    ["Everyone not covered by a more specific plan"])
check("E10 store scope is named", ps.describe_assignments(
    [{"scope": "store", "scope_value": "957"}])["lines"], ["Store: 957"])

check("E11 plan_id filter renders one plan only",
      [x["name"] for x in ps.build_doc([plan_chi, empty], plan_id="p2", as_of=None)["plans"]],
      ["Total Comp Sales manager"])
check("E12 no plans at all still produces a document", ps.build_doc([], as_of=None)["plans"], [])

# The multi-plan precedence bullet must appear only when it is TRUE for this tenant.
check("E13 precedence explained when >1 plan",
      any("takes precedence" in b for b in ps.build_doc([plan_chi, empty], as_of=None)["how_it_works"]), True)
check("E14 ... and not claimed when there is one plan",
      any("takes precedence" in b for b in ps.build_doc([plan_chi], as_of=None)["how_it_works"]), False)

section("F. Rule scope + exclusion vocabulary")

scoped = dict(R_NY_ACT, applies_scope_kind="market", applies_scope_value="New York")
check("F1 a scoped rule discloses where it applies", ps.describe_rule_scope(scoped),
      "Market: New York")
check("F2 the RAW value is displayed, not the canonicalised match key",
      ps.describe_rule_scope(dict(R_NY_ACT, applies_scope_kind="store",
                                  applies_scope_value="957 Pennsylvania Ave")),
      "Store: 957 Pennsylvania Ave")
check("F3 an unscoped rule shows nothing", ps.describe_rule_scope(R_NY_ACT), None)

rtr = gate.DEFAULT_EXCLUSIONS[0]
check("F4 the seeded RTR exclusion is word-anchored in words", ps.describe_exclusion_condition(rtr),
      "Product name contains the word “RTR”")
check_not_in("F5 ... and never reads as a plain equality", "is “RTR”",
             ps.describe_exclusion_condition(rtr))
check("F6 prefix op", ps.describe_exclusion_condition(
    {"match_field": "sku", "match_op": "prefix", "match_value": "AC-"}),
    "SKU starts with “AC-”")
check("F7 suffix op", ps.describe_exclusion_condition(
    {"match_field": "sku", "match_op": "suffix", "match_value": "-RF"}), "SKU ends with “-RF”")

d_exc = ps.build_doc([plan_chi], exclusions=[rtr], as_of=None)
check("F8 exclusions reach the document", d_exc["never_pays"][0]["condition"],
      "Product name contains the word “RTR”")
check("F9 a disabled exclusion is dropped",
      ps.build_doc([plan_chi], exclusions=[dict(rtr, enabled=False)], as_of=None)["never_pays"], [])

section("G. Tiers")

tier_plan = dict(plan_chi, base_tier_metric="activations", tier_below_min_multiplier=0.5,
                 tiers=[{"min_count": 0, "multiplier": 1, "metric": "activations"},
                        {"min_count": 30, "multiplier": 1.25, "metric": "activations"}])
t = ps.build_doc([tier_plan], as_of=None)["plans"][0]["tiers"]
check("G1 tier metric surfaces", t["metric"], "activations")
check("G2 base tier reads as full rate", t["rows"][0]["effect"], "full rate")
check("G3 an uplift is expressed as a percentage", t["rows"][1]["effect"],
      "25% more than the base rate")
check("G4 multiplier formatting", t["rows"][1]["multiplier"], "1.25x")
check("G5 below-minimum multiplier disclosed", t["below"], "0.5x")
check("G6 a downgrade tier is worded as less",
      ps.describe_tiers({"tiers": [{"min_count": 5, "multiplier": 0.8}]})["rows"][0]["effect"],
      "20% less than the base rate")

section("J. TRAP ④ — the multi-month schedule is part of what the plan pays")
import json as _json_j   # noqa: E402  (the model is also served as JSON)
GATE_PAID = ("Paid only if the carrier is still paying us on that line when the month falls due.")

# LUXELINK'S REAL ROWS, measured live 2026-11-16: plan 1e53d090 "Total Employee Comp Chicago" carries
# schedule "3MR Commission Payment" — 5% of MRC in month 1, nothing in month 2, 13% in month 3, on
# every premium/BYOD activation, gated from month 2 on the carrier still paying.
SCHED = {"id": "s1", "plan_id": "p1", "name": "3MR Commission Payment", "num_months": 3,
         "trigger_match_field": "activation_bucket", "trigger_match_op": "in",
         "trigger_match_value": "premium,byod", "gate_mode": "paid_residual",
         "gate_from_month": 2, "clawback_enabled": False, "effective_from": "2026-07-01",
         "effective_to": None, "eligible_sale_periods": [], "is_active": True}
LINES = {"s1": [{"schedule_id": "s1", "month_index": 1, "payout_kind": "pct_mrc", "mrc_pct": "0.05",
                 "flat_amount": "0"},
                {"schedule_id": "s1", "month_index": 2, "payout_kind": "flat", "flat_amount": "0",
                 "mrc_pct": "0"},
                {"schedule_id": "s1", "month_index": 3, "payout_kind": "pct_mrc", "mrc_pct": "0.13",
                 "flat_amount": "0"}]}
# The $0 activation rule the schedule actually pays for, alongside the $0 UPGRADE rule it does not.
R_CHI_ACT0 = {"label": "activation", "match_field": "activation_bucket", "match_op": "in",
              "match_value": "premium,byod", "qualifies": True, "payout_kind": "flat_per_unit",
              "amount": "0.0", "pct": "0.0", "sort": 2}

ins = ps.describe_installments([SCHED], LINES, "p1")
check("J1 the schedule attached to this plan is described", len(ins), 1)
check("J2 ... with its horizon", ins[0]["horizon_text"],
      "Paid over 3 months, starting the month of the sale")
check("J3 ... and its trigger, in the rule vocabulary", ins[0]["trigger"],
      "Activation type is any of: “premium”, “byod”")
check("J4 month 1 prints mrc_pct, not flat_amount", ins[0]["months"][0]["rate"],
      "5% of the monthly plan charge")
check("J5 month 3 prints its own rate", ins[0]["months"][2]["rate"],
      "13% of the monthly plan charge")
check("J6 a zero month is SHOWN, not dropped", [m["month"] for m in ins[0]["months"]],
      ["Month 1", "Month 2", "Month 3"])
check("J7 ... and marked as paying nothing", ins[0]["months"][1]["pays"], False)
# gate_from_month=2: month 1 is unconditional, months 2+ carry the gate. Printing the gate on month 1
# would invent a condition; omitting it from months 2-3 would promise money the engine withholds.
check("J8 month 1 is unconditional when the gate starts at month 2",
      ins[0]["months"][0]["condition"], "Paid regardless.")
check("J9 month 2 carries the paid gate", ins[0]["months"][1]["condition"],
      GATE_PAID)
check("J10 the effective window is stated", ins[0]["window"],
      "Applies to sales made on or after 2026-07-01")

# A schedule belonging to ANOTHER plan never leaks into this one (the multi-tenant/multi-plan rule).
check("J11 another plan's schedule is not described here",
      ps.describe_installments([dict(SCHED, plan_id="other")], LINES, "p1"), [])
check("J12 an INACTIVE schedule is left out",
      ps.describe_installments([dict(SCHED, is_active=False)], LINES, "p1"), [])
check("J13 a schedule with no configured month still says so",
      ps.describe_installments([SCHED], {}, "p1")[0]["warnings"],
      ["No month is configured on this schedule yet, so it pays nothing today."])
check("J14 a short schedule is disclosed, not silently truncated",
      ps.describe_installments([SCHED], {"s1": LINES["s1"][:1]}, "p1")[0]["warnings"],
      ["This schedule runs for 3 months but only 1 is configured."])
check("J15 an all-zero schedule pays nothing and says so",
      ps.describe_installments([SCHED], {"s1": [dict(LINES["s1"][1], month_index=i) for i in (1, 2, 3)]},
                               "p1")[0]["pays"], False)

# ── the sentence a $0 rule gets. THIS is the defect the section exists for.
plan_j = dict(plan_chi, rules=[R_CHI_ACC, R_CHI_ACT0, R_CHI_UPG])
d_before = ps.build_doc([plan_j], as_of=None)
d_after = ps.build_doc([plan_j], schedules=[SCHED], installment_lines=LINES, as_of=None)
why_before = {i["what"]: i["why"] for i in d_before["plans"][0]["no_pay_items"]}
why_after = {i["what"]: i["why"] for i in d_after["plans"][0]["no_pay_items"]}
check("J16 without the schedule, the $0 activation reads as earning nothing",
      why_before["Activation"], "Currently set to zero — earns no incentive.")
check("J17 WITH the schedule, it says the pay arrives later", why_after["Activation"],
      "Earns nothing at the time of sale. This plan pays these sales over several months instead "
      "— see “Paid over several months” below.")
# CONSERVATIVE: the UPGRADE rule is not covered by a premium/byod trigger, so its sentence is unchanged.
# Over-promising pay is the dangerous direction, so an unproven overlap must NOT be excused.
check("J18 a $0 rule the schedule does NOT cover keeps its honest sentence",
      why_after["Upgrade"], "Currently set to zero — earns no incentive.")
check("J19 the matcher helper is conservative on a different field",
      ps.trigger_covers(SCHED, R_CHI_UPG), False)
check("J20 ... and True for an overlapping value set", ps.trigger_covers(SCHED, R_CHI_ACT0), True)
check("J21 a trigger of 'any' covers every rule",
      ps.trigger_covers(dict(SCHED, trigger_match_field="any"), R_CHI_UPG), True)
check("J22 an all-zero schedule cannot excuse a zero rule",
      {i["what"]: i["why"] for i in ps.build_doc(
          [plan_j], schedules=[SCHED],
          installment_lines={"s1": [dict(LINES["s1"][1], month_index=i) for i in (1, 2, 3)]}
      , as_of=None)["plans"][0]["no_pay_items"]}["Activation"],
      "Currently set to zero — earns no incentive.")

# The model and the opening explainer.
check("J23 the plan carries its schedules in the model", len(d_after["plans"][0]["installments"]), 1)
check("J24 a tenant with NO schedule is byte-identical to before",
      ps.build_doc([plan_j], generated_at="x", as_of=None) ==
      ps.build_doc([plan_j], schedules=[], installment_lines={}, generated_at="x", as_of=None), True)
check_in("J25 the explainer mentions multi-month pay when a plan has it",
         "paid over several months", " ".join(d_after["how_it_works"]).lower())
check_not_in("J26 ... and does not when no plan has it",
             "paid over several months", " ".join(d_before["how_it_works"]).lower())
# A plan whose ONLY pay is the schedule must not be warned as paying nothing.
plan_only = dict(plan_chi, rules=[R_CHI_ACT0])
check("J27 a plan paid only through its schedule is not called empty",
      any("no paying items" in w for w in ps.build_doc(
          [plan_only], schedules=[SCHED], installment_lines=LINES, as_of=None)["plans"][0]["warnings"]), False)
check("J28 ... but with no schedule it IS warned about",
      any("currently pay" in w for w in ps.build_doc([plan_only], as_of=None)["plans"][0]["warnings"]), True)
check("J28b ... and that warning goes away once the schedule pays",
      any("currently pay" in w for w in ps.build_doc(
          [plan_only], schedules=[SCHED], installment_lines=LINES, as_of=None)["plans"][0]["warnings"]), False)
check("J29 the Boost document carries the key, empty (one model, one renderer)",
      ps.build_boost_doc({}, (), tenant_name="House")["plans"][0]["installments"], [])
check("J30 the model with schedules is still JSON-serialisable",
      isinstance(_json_j.dumps(d_after), str), True)


section("H. The PDF renders, and hostile text cannot break it")

hostile = dict(R_DM_VHI, label="Tom & Jerry <b>bonus</b>",
               match_value="A&B <script>alert(1)</script> Ω")
h_doc = ps.build_doc([dict(plan_chi, rules=[hostile], notes="Notes with <tags> & ampersands")],
                     tenant_name="Ampersand & Co <Ltd>", exclusions=[rtr], as_of=None)

if PDF_MODE == "defect":
    FAIL.append("H0 reportlab is imported by shipped code but NOT declared in requirements.txt "
                f"— {PDF_WHY}")
elif PDF_MODE == "skip":
    for _n in ("H1 output is a real PDF", "H2 ... of a plausible size", "H3 ... and is terminated",
               "H4 markup in tenant/product/label text renders instead of crashing",
               "H5 an empty document still renders",
               "H5b a plan with a multi-month schedule renders",
               "H5c ... and is longer than the same plan without it"):
        skip(_n, PDF_WHY)
else:
    pdf = ps.render_pdf(doc)
    check("H1 output is a real PDF", pdf[:5], b"%PDF-")
    check("H2 ... of a plausible size", len(pdf) > 3000, True)
    check("H3 ... and is terminated", pdf.rstrip()[-5:], b"%%EOF")
    h_pdf = ps.render_pdf(h_doc)
    check("H4 markup in tenant/product/label text renders instead of crashing", h_pdf[:5], b"%PDF-")
    check("H5 an empty document still renders", ps.render_pdf(ps.build_doc([], as_of=None))[:5], b"%PDF-")
    # Trap ④: the multi-month section must reach the page, not just the model.
    check("H5b a plan with a multi-month schedule renders",
          ps.render_pdf(d_after)[:5], b"%PDF-")
    check("H5c ... and is longer than the same plan without it",
          len(ps.render_pdf(d_after)) > len(ps.render_pdf(d_before)), True)

# Reportlab-INDEPENDENT half of the same guarantee, so a missing PDF backend can never take the
# whole hostile-text proof down with it. Note what is NOT claimed here: `build_doc` is PURE by
# design (module docstring: "everything above render_pdf is pure"), so hostile text SURVIVES it
# verbatim — escaping is `render_pdf`'s job, applied as the text reaches reportlab's Paragraph.
check("H4b (backend-independent) the hostile document builds at all — the pure layer does not choke "
      "on markup, it carries it",
      "<script>" in repr(h_doc) and bool(h_doc["plans"]), True)
_ps_src = open(os.path.join(_HERE, "app/modules/commcalc/payout_structure.py"),
               encoding="utf-8").read()
_render_body = _ps_src.split("def render_pdf")[1]
check("H4c (backend-independent) render_pdf escapes all three Paragraph metacharacters before any "
      "tenant text reaches reportlab",
      all(pat in _render_body for pat in ('.replace("&", "&amp;")',
                                          '.replace("<", "&lt;")',
                                          '.replace(">", "&gt;")')), True)
check("H4d (backend-independent) …and the tenant name specifically goes through it",
      "Paragraph(esc(tenant)" in _render_body, True)

check("H6 filename is slugged and dated", ps.filename_for(doc),
      "luxelink-wireless-llc-payout-structure-august-11-2026.pdf")
check("H7 filename survives an empty tenant", ps.filename_for({"tenant": "", "generated_at": ""}),
      "payout-structure.pdf")

# The document model must be JSON-safe: the endpoint also serves it as JSON for the on-screen preview.
import json  # noqa: E402
check("H8 the document model is JSON-serialisable", isinstance(json.dumps(doc), str), True)

section("I. ARMED negative control — these MUST fail if the checks are real")

_p_before, _f_before = len(PASS), len(FAIL)
check("I-armed rate", ps.describe_rate(R_NY_ACC)[0], "$10.00 per unit")       # the WRONG answer
check("I-armed frequency", ps.describe_frequency(R_CHI_EDGE)[0], "Each qualifying item")
armed_failed = len(FAIL) - _f_before
if armed_failed == 2:
    FAIL[:] = FAIL[:_f_before]
    PASS.append("I1 negative control fired on both wrong expectations (checks are live)")
else:
    FAIL.append(f"I1 NEGATIVE CONTROL DID NOT FIRE — {armed_failed}/2 wrong answers were accepted. "
                f"The assertions above prove nothing.")

section("K. The \u201cIncluded in this plan but not paid\u201d SECTION is gone from the page")

# OWNER INSTRUCTION 2026-12-09: *"remove the whole included in this plan but not paid"*. The employee
# -facing document must not carry a section listing what the plan does NOT pay.
#
# ★ WHAT IS REMOVED IS THE RENDERING, NOT THE FACT. `build_doc` still computes `no_pay_items` — the
# API and the Plans screen still disclose a $0 / tracking-only rule, and the "none of this plan's
# items currently pay" warning still depends on it. Deleting the model to clear this section would
# take the disclosure away from every surface, so K3 fails the build if anyone does.

_NO_PAY_HEADING = "Included in this plan but not paid"

_ps_src_j = open(os.path.join(_HERE, "app/modules/commcalc/payout_structure.py"),
                 encoding="utf-8").read()
check("K1 the section heading appears nowhere in the module",
      _NO_PAY_HEADING in _ps_src_j, False)
# NEGATIVE CONTROL for K1: the same search, for a heading that IS still rendered. If this does not
# find it, K1's `False` proves nothing — a typo in the needle would pass it vacuously.
check("K1b negative control — the same search DOES find a heading that is still rendered",
      "What never earns incentive" in _ps_src_j, True)

check("K3 the model still carries no_pay_items, so the disclosure survives on every other surface",
      [i["what"] for i in doc["plans"][0]["no_pay_items"]], ["Upgrade"])

if PDF_MODE != "run":
    skip("K2 a plan with unpaid items renders no bigger than one without them", PDF_WHY)
else:
    import copy as _copy_j
    _doc_with = doc                                  # plan_chi carries the $0 upgrade rule
    assert _doc_with["plans"][0]["no_pay_items"], "fixture no longer has unpaid items"
    _doc_without = _copy_j.deepcopy(doc)
    for _pl in _doc_without["plans"]:
        _pl["no_pay_items"] = []
    # Behavioural, not textual: if the section still reached the page, the document carrying unpaid
    # items would be LONGER than the identical document with them stripped.
    check("K2 a plan with unpaid items renders no bigger than one without them",
          len(ps.render_pdf(_doc_with)) == len(ps.render_pdf(_doc_without)), True)

section("L. A PLAN OUTSIDE ITS DATE WINDOW IS NOT A PLAN THAT PAYS")

# OWNER-REPORTED, 2026-12-14, verbatim: *"i was just cheking the active comision structure it has a
# double dipping for sales reps, there shoudl be only one plan - LuxeLink Performance Plan ... These
# are discontinued - NY / Luxelink Comp and Total Employee Comp Chicago"*.
#
# ★ THE CLASS: "WHICH PLANS PAY THIS TENANT" HAD A FIFTH HOME, AND IT WAS THE ONE EMPLOYEES READ. ★
# index §COMMCALC-113 found four plan-selection paths and taught them `plan_in_force`. The DOCUMENT
# was not one of the four, because it selects nothing — it only DESCRIBES. It was therefore the last
# surface still answering the question with `is_active` alone, and on a tenant that has followed the
# cutover procedure correctly that is reliably the WRONG question: ruling 4 (2026-11-30) requires a
# retired plan to stay SWITCHED ON so its accrued 3MR installments pay to term, and DATING it is how
# it stops taking new work. So the better a tenant follows the procedure, the more certainly this
# document tells its employees they are on plans that stopped paying.
#
# MEASURED LIVE 2026-12-14, org 854f6d7b-… — the rows below are those real rows:
#   LuxeLink Performance Plan     active, effective_from 2026-12-01, no end   -> pays December
#   NY / Luxelink Comp            active, effective_to   2026-11-30           -> DOES NOT pay December
#   Total Employee Comp Chicago   active, effective_to   2026-11-30           -> DOES NOT pay December
# and the engine agrees: `router._resolve_plan_by_rep` for December 2026 returns 35 reps on the
# Performance Plan and 0 on either retired plan. No rep was ever paid twice. The double dip was in
# the DOCUMENT only — which is exactly the dangerous direction for a page employees read as policy.
#
# ★ NO SECOND COPY OF THE DATE RULE. ★ The predicate is `commission_engine.plan_governs_date`, the
# same one the resolver, the exec-MTD override and the installment engine ask. L7 fails the build if
# this module grows its own comparison instead.

_PLAN_NEW = {"id": "pnew", "name": "LuxeLink Performance Plan", "is_active": True,
             "effective_from": "2026-12-01", "effective_to": None,
             "rules": [dict(R_NY_ACC, id="rn1", label="Accessories")],
             "assignments": [{"scope": "default"}]}
_PLAN_RETIRED = {"id": "pold", "name": "Total Employee Comp Chicago", "is_active": True,
                 "effective_from": None, "effective_to": "2026-11-30",
                 "rules": [dict(R_CHI_ACC, id="ro1", label="Accessory")],
                 "assignments": [{"scope": "market", "scope_value": "Chicago"}]}
_BOTH = [_PLAN_NEW, _PLAN_RETIRED]

_dec = ps.build_doc(_BOTH, as_of="2026-12-31", generated_at="December 14, 2026")
check("L1 a plan whose window closed before the date is NOT listed as paying",
      [p["name"] for p in _dec["plans"]], ["LuxeLink Performance Plan"])
check("L2 it is reported, not silently dropped — name and end date both stated",
      [(r["name"], r["ends"]) for r in _dec["retired_plans"]],
      [("Total Employee Comp Chicago", "2026-11-30")])
check("L3 the note says accrued multi-month pay still arrives under the retired plan",
      any("still paid" in (r.get("why") or "") for r in _dec["retired_plans"]), True)
check("L4 the document states the date its answer is good for",
      _dec["as_of"], "2026-12-31")

# THE CONTROL THAT MATTERS AS MUCH AS THE FIX — the same two plans, asked about NOVEMBER, must give
# the OPPOSITE answer. A filter that always hides the old plan would pass L1 and be just as wrong.
_nov = ps.build_doc(_BOTH, as_of="2026-11-30", generated_at="December 14, 2026")
check("L5 asked about November, the retired plan pays and the new one does not",
      [p["name"] for p in _nov["plans"]], ["Total Employee Comp Chicago"])
check("L5b and the November document reports the NOT-YET-STARTED plan, with its start date",
      [(r["name"], r["starts"]) for r in _nov["retired_plans"]],
      [("LuxeLink Performance Plan", "2026-12-01")])

# UNDATED PLANS GOVERN EVERY DATE — the manager plans (`Total Comp DM`, `Total Comp Sales manager`)
# carry no window on purpose, and dating them would drop their people onto the rep plan.
_undated = dict(_PLAN_NEW, id="pu", name="Total Comp DM", effective_from=None, effective_to=None)
check("L6 a plan with no window is described on every date",
      [p["name"] for p in ps.build_doc([_undated], as_of="2026-12-31")["plans"]], ["Total Comp DM"])

# as_of=None is "the caller is not asking a dated question" — byte-identical to the pre-fix document.
check("L6b as_of=None restores the undated document exactly",
      [p["name"] for p in ps.build_doc(_BOTH, as_of=None)["plans"]],
      ["LuxeLink Performance Plan", "Total Employee Comp Chicago"])

# ── L7 THE LOCK: the question cannot stop being asked ────────────────────────────────────────────
import ast as _ast_l
import inspect as _insp_l

_sig_l = _insp_l.signature(ps.build_doc)
_as_of_l = _sig_l.parameters.get("as_of")
check("L7a build_doc takes as_of",  _as_of_l is not None, True)
check("L7b it is KEYWORD-ONLY, so it can never be filled by position",
      _as_of_l is not None and _as_of_l.kind == _insp_l.Parameter.KEYWORD_ONLY, True)
check("L7c it has NO DEFAULT — a caller that has not asked the date cannot answer",
      _as_of_l is not None and _as_of_l.default is _insp_l.Parameter.empty, True)

# L7d — ONE COPY OF THE DATE RULE. This module may read a plan's `effective_*` fields only to PRINT
# them (the retired-plan note); the COMPARISON belongs to commission_engine.plan_governs_date. A
# text search would be fooled by a docstring, so the AST is walked instead: no Compare node in this
# module may have a plan `effective_*` lookup on either side.
_tree_l = _ast_l.parse(_ps_src_j)


def _is_eff_lookup(node):
    """True for `<x>.get("effective_from"|"effective_to")` — the plan-date fields."""
    return (isinstance(node, _ast_l.Call) and isinstance(node.func, _ast_l.Attribute)
            and node.func.attr == "get" and node.args
            and isinstance(node.args[0], _ast_l.Constant)
            and str(node.args[0].value).startswith("effective_"))


_eff_compares = [n for n in _ast_l.walk(_tree_l) if isinstance(n, _ast_l.Compare)
                 and any(_is_eff_lookup(s) for s in [n.left] + list(n.comparators))]
check("L7d no second copy of the plan-date comparison lives here", _eff_compares, [])
check("L7e negative control — the walker DOES see effective_* lookups at all (so L7d is not vacuous)",
      any(_is_eff_lookup(n) for n in _ast_l.walk(_tree_l)), True)
check("L7f the one home is dereferenced by name",
      "plan_governs_date" in _ps_src_j, True)

# L8 — EVERY CALLER IN SHIPPED CODE PASSES IT. A required keyword-only argument already makes an
# omission a TypeError at runtime; this fails the BUILD instead, before anyone downloads a wrong PDF.
_APP_L = os.path.join(_HERE, "app")
_callers_l, _missing_l = [], []
for _root, _dirs, _files in os.walk(_APP_L):
    for _fn in _files:
        if not _fn.endswith(".py"):
            continue
        _path = os.path.join(_root, _fn)
        try:
            _t = _ast_l.parse(open(_path, encoding="utf-8").read())
        except SyntaxError:
            continue
        for _n in _ast_l.walk(_t):
            if isinstance(_n, _ast_l.Call) and isinstance(_n.func, _ast_l.Attribute) \
                    and _n.func.attr == "build_doc":
                _rel = os.path.relpath(_path, _HERE)
                _callers_l.append(_rel)
                if not any(k.arg == "as_of" for k in _n.keywords):
                    _missing_l.append(f"{_rel}:{_n.lineno}")
check("L8a every shipped build_doc call passes as_of=", _missing_l, [])
# ★ THE SWEEP DECLARES ITS SUBJECTS, it does not bound their count (index §CORE-10). A `>= 2` here
# would stay green on the day the sweep stopped seeing a caller, which is the one failure it exists to
# catch. Naming them means a caller that leaves the set — or a new one nobody registered — says so.
_CALLERS_EXPECTED = {
    "app/modules/commcalc/router.py",            # the Payout Structure document endpoint
    "app/modules/commcalc/commission_drilldown.py",  # a rep's earnings laid out as declared (§COMMCALC-117)
}
check("L8b the shipped callers of build_doc are exactly the declared set",
      sorted(set(_callers_l)), sorted(_CALLERS_EXPECTED))

# ══════════════════════════════════════════════════════════════════════════════════════════════════
print(f"\n{'=' * 78}")
for f in FAIL:
    print(f"  ✗ {f}")
print(f"  PASS {len(PASS)} / {len(PASS) + len(FAIL)}")
if SKIPPED:
    print(f"  SKIPPED {len(SKIPPED)} (NOT passed): {', '.join(SKIPPED)}")
    print(f"  reason: {PDF_WHY}")
print(f"{'=' * 78}")
sys.exit(1 if FAIL else 0)
