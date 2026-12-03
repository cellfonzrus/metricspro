#!/usr/bin/env python3
"""PROOF + LOCK — a multi-month installment may pay a percentage of the EARNED commission, and the
50/50 split pays a sale ONCE (index §COMMCALC-91, migration 1143).

DB-free, network-free, stdlib only. Run: `python3 backend/harness_pct_earned_installments.py`

THE RULING
  Owner 2026-11-30: *"a 2-installment option — 50% in month 1, 50% in month 3"*, on the EARNED
  COMMISSION, switchable, default OFF. Owner 2026-12-02 on the second half: *"the split of 50% for
  the 3rd mnth is basedon the fact that we get paid the 3rd month commission on those lines ... if we
  dont get paid then teh employee does not get paid thier commission eiher"* — and, shown the
  consequence ("on all evidence so far the second half would never pay at all"), he chose "Require a
  month-3 carrier residual". That gate already existed; §I proves nothing here replaced it.

THE TWO DEFECT CLASSES THIS PINS
  ①  A SILENT FALLBACK ON A MONEY PATH. `_line_amount` read *anything that is not pct_mrc* as flat,
     so an unrecognised `pct_earned` month would have paid `flat_amount` — $0.00 — in silence.
  ②  PAYING THE SAME MONEY TWICE. A percentage of EARNED commission is a SPLIT of dollars the plan's
     own rules already pay at activation. 50% + 50% on top of a full activation payment is 200%.

SECTIONS
  §A  DEFAULT OFF — inert by construction, and the flat / pct_mrc arithmetic byte-identical
  §B  the 50/50 arithmetic, on the real shape of the plan it was ordered for
  §C  defect ① — an unknown kind REFUSES, and the fallback cannot come back
  §D  the DELETE-THEN-INSERT round trip — a column not written back is erased
  §E  defect ② — THE IDENTITY: Σ earned basis == Σ activation pay the deferral suppressed
  §F  the refusals, each one a reported finding rather than a quiet zero
  §G  the UN-WIRING LOCK — one vocabulary, one trigger matcher, one earned figure
  §H  purity and RULE TWO — no carrier, tenant, product or month count in code
  §I  the month-3 gate is REUSED, not rewritten
  §J  the migration — additive, inert, granted, revertible
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app.modules.commcalc import plan_line_earned as PLE            # noqa: E402
from app.modules.commcalc import commission_engine as CE            # noqa: E402
from app.modules.commcalc import sale_installment_engine as SIE     # noqa: E402
from app.modules.commcalc import plan_pay_gate as GATE              # noqa: E402
from app.modules.commcalc import payout_structure as PS             # noqa: E402

PASS = FAIL = 0
_FAILED = []


def ok(label, cond, extra=None):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok   {label}")
    else:
        FAIL += 1
        _FAILED.append(label)
        print(f"  FAIL {label}" + (f"  -> {extra!r}" if extra is not None else ""))


def eq(a, b, label):
    ok(label, a == b, None if a == b else {"got": a, "want": b})


HERE = os.path.dirname(os.path.abspath(__file__))
PLE_PATH = os.path.join(HERE, "app/modules/commcalc/plan_line_earned.py")
CE_PATH = os.path.join(HERE, "app/modules/commcalc/commission_engine.py")
SIE_PATH = os.path.join(HERE, "app/modules/commcalc/sale_installment_engine.py")
ROUTER_PATH = os.path.join(HERE, "app/modules/commcalc/router.py")
GATE_PATH = os.path.join(HERE, "app/modules/commcalc/plan_pay_gate.py")
PS_PATH = os.path.join(HERE, "app/modules/commcalc/payout_structure.py")
MIG_PATH = os.path.join(HERE, "../database/migrations/1143_installment_pct_earned.sql")
PAGE_PATH = os.path.join(HERE, "../frontend/src/app/(platform)/commcalc/plan-installments/page.tsx")


def src(path):
    with open(path, "r", encoding="utf-8") as fh:
        return fh.read()


def code_only(text):
    """Source with comments and docstrings stripped, so a LOCK matches real code, never prose."""
    out = re.sub(r'"""(?:.|\n)*?"""', '""', text)
    out = re.sub(r"'''(?:.|\n)*?'''", '""', out)
    return "\n".join(re.sub(r"#.*$", "", ln) for ln in out.splitlines())


PLE_SRC, PLE_CODE = src(PLE_PATH), code_only(src(PLE_PATH))
CE_CODE = code_only(src(CE_PATH))
SIE_CODE = code_only(src(SIE_PATH))
ROUTER_CODE = code_only(src(ROUTER_PATH))
GATE_CODE = code_only(src(GATE_PATH))
PS_CODE = code_only(src(PS_PATH))
MIG = src(MIG_PATH)
PAGE = src(PAGE_PATH)

# ── THE FIXTURE: the shape of the plan this was ordered for, with its own words removed ──────────
# Measured from the live plan 2026-12-02 (four tiered flat_per_unit rules + one rule priced by its
# own ratio band), with every tenant, carrier and product name replaced by a neutral token: RULE TWO
# applies to a fixture too, and a fixture carrying a tenant's vocabulary is how a test starts
# certifying one tenant's answer as the house answer.
RULE_BOX = {"id": "r-box", "label": "device box", "match_field": "box_class", "match_op": "in",
            "match_value": "phone,tablet", "qualifies": True,
            "payout_kind": "flat_per_unit", "amount": 8.0, "pct": 0.0, "tiered": True}
RULE_LINE = {"id": "r-line", "label": "home internet line", "match_field": "box_class",
             "match_op": "in", "match_value": "home_internet", "qualifies": True,
             "payout_kind": "flat_per_unit", "amount": 4.0, "pct": 0.0, "tiered": True}
RULE_UPGRADE = {"id": "r-upg", "label": "upgrade", "match_field": "contract_type", "match_op": "in",
                "match_value": "upgrade", "qualifies": True,
                "payout_kind": "flat_per_unit", "amount": 0.0, "pct": 0.0, "tiered": False}
RULE_BANDED = {"id": "r-band", "label": "banded percentage", "match_field": "accessory",
               "match_op": "equals", "match_value": "yes", "qualifies": True,
               "payout_kind": "pct_price", "amount": 0.0, "pct": 0.08, "tiered": True}
RULE_FLAT_ONCE = {"id": "r-once", "label": "monthly bonus", "match_field": "any",
                  "match_op": "equals", "match_value": None, "qualifies": True,
                  "payout_kind": "flat", "amount": 100.0, "pct": 0.0, "tiered": False}
RULE_NOT_QUAL = {"id": "r-nq", "label": "counted, not paid", "match_field": "any",
                 "match_op": "equals", "match_value": None, "qualifies": False,
                 "payout_kind": "flat_per_unit", "amount": 25.0, "pct": 0.0, "tiered": False}

BANDED_IDS = {"r-band"}          # what plan_productivity.pct_banded_rule_ids() returns for it

SCHED_5050 = {"id": "s-5050", "plan_id": "p1", "num_months": 3, "is_active": True,
              "trigger_match_field": "activation_bucket", "trigger_match_op": "in",
              "trigger_match_value": "premium,byod",
              "gate_mode": "paid_residual", "gate_from_month": 2}
LINES_5050 = {"s-5050": [{"month_index": 1, "payout_kind": "pct_earned", "earned_pct": 0.5},
                         {"month_index": 3, "payout_kind": "pct_earned", "earned_pct": 0.5}]}

SCHED_3MR = {"id": "s-3mr", "plan_id": "p1", "num_months": 3, "is_active": True,
             "trigger_match_field": "activation_bucket", "trigger_match_op": "in",
             "trigger_match_value": "premium,byod",
             "gate_mode": "paid_residual", "gate_from_month": 2}
LINES_3MR = {"s-3mr": [{"month_index": 1, "payout_kind": "pct_mrc", "mrc_pct": 0.05},
                       {"month_index": 2, "payout_kind": "flat", "flat_amount": 0},
                       {"month_index": 3, "payout_kind": "pct_mrc", "mrc_pct": 0.13}]}

DEVICE_LINE = {"trans_id": "T1", "mdn": "", "serial_1": "355001", "box_class": "phone",
               "activation_bucket": "premium", "product_desc": "handset", "ext_price": 575.0,
               "gp": 120.0}
PLAN_LINE_ROW = {"trans_id": "T1", "mdn": "5551234567", "serial_1": "", "box_class": "",
                 "activation_bucket": "premium", "product_desc": "rate plan", "ext_price": 65.0,
                 "gp": 0.0}

# ─────────────────────────────────────────────────────────────────────────────────────────────────
print("\n§A DEFAULT OFF — inert by construction")
eq(PLE.deferring_triggers([SCHED_3MR], LINES_3MR, "p1"), (),
   "A1 a schedule with no pct_earned month defers NOTHING")
eq(PLE.deferring_triggers([], {}, "p1"), (), "A2 no schedules at all defers nothing")
eq(PLE.deferring_triggers([SCHED_5050], LINES_5050, "OTHER-PLAN"), (),
   "A3 another plan's schedule never defers this plan's lines")
eq(PLE.deferring_triggers([dict(SCHED_5050, is_active=False)], LINES_5050, "p1"), (),
   "A4 an INACTIVE schedule defers nothing")
ok("A5 a plan that defers nothing is selected by a plan-engine branch that cannot run",
   "_dtrig = _defer_by_plan.get(" in CE_CODE and "if _dtrig and _matched:" in CE_CODE)
ok("A6 the deferral map starts EMPTY and only a pct_earned schedule fills it",
   "_defer_by_plan, _defer_refused, _defer_trigger_fields = {}, [], set()" in CE_CODE
   and "_ple.splitting_schedules(" in CE_CODE and "_ple.schedule_can_defer(" in CE_CODE)
eq(SIE._line_amount(DEVICE_LINE, {"payout_kind": "flat", "flat_amount": 12.5}, {}, None),
   (12.5, 0.0, "flat"), "A7 a flat month is priced exactly as before")
eq(SIE._line_amount(DEVICE_LINE, {"payout_kind": "pct_mrc", "mrc_pct": 0.13}, {}, None,
                    mrc_override=(65.0, "plan_line")),
   (8.45, 65.0, "plan_line"), "A8 a pct_mrc month is priced exactly as before")
eq(SIE._line_amount(DEVICE_LINE, {}, {}, None), (0.0, 0.0, "flat"),
   "A9 a month with NO kind at all is the historic flat default")
eq(PLE.normalize_kind(None), PLE.KIND_FLAT, "A10 a missing kind normalizes to flat")
eq(PLE.normalize_kind("  PCT_MRC "), PLE.KIND_PCT_MRC, "A11 a kind is read case/space-insensitively")
ok("A12 the earned-basis preview is built LAZILY, so a tenant with no pct_earned month reads nothing",
   "_earned_idx_cache = {}" in SIE_CODE
   and SIE_CODE.index("if _ikind == _ple.KIND_PCT_EARNED")
   < SIE_CODE.rindex("_earned_index_for(sale_period),"))

print("\n§B THE 50/50 — the arithmetic, on the shape it was ordered for")
M1, M3 = LINES_5050["s-5050"][0], LINES_5050["s-5050"][1]
eq(PLE.month_amount(M1, 8.0), 4.0, "B1 month 1 pays half of an $8 box")
eq(PLE.month_amount(M3, 8.0), 4.0, "B2 month 3 pays the other half")
eq(round(PLE.month_amount(M1, 8.0) + PLE.month_amount(M3, 8.0), 2), 8.0,
   "B3 the two halves are the WHOLE earned commission, never more")
eq(PLE.month_amount(M1, 0.0), 0.0, "B4 half of a $0.00 earning is $0.00, which is a true statement")
ok("B5 the half is rounded to the cent",
   PLE.month_amount(M1, 9.20) == 4.6 and PLE.month_amount(M1, 7.0) == 3.5
   and len(str(PLE.month_amount(M1, 9.21)).split(".")[-1]) <= 2)
eq(SIE._line_amount(DEVICE_LINE, M1, {}, None, earned=(8.0, PLE.BASIS_PLAN_ENGINE)),
   (4.0, 0.0, PLE.BASIS_PLAN_ENGINE),
   "B6 the engine prices a pct_earned month from the earned figure and stamps its BASIS")
eq(SIE._line_amount(DEVICE_LINE, M1, {}, None, mrc_override=(65.0, "plan_line"),
                    earned=(8.0, PLE.BASIS_PLAN_ENGINE))[0], 4.0,
   "B7 a resolved MRC cannot leak into a pct_earned month — it is priced off EARNED, not the plan")
eq(PLE.month_amount({"month_index": 2, "payout_kind": "pct_earned", "earned_pct": 0}, 8.0), 0.0,
   "B8 a 0% month pays nothing (a 50/0/50 writes month 2 as absent or zero)")
eq(PS.describe_installment_month(M1), ("50% of the commission this sale earned", False),
   "B9 the employee-facing document describes the month from `earned_pct`, the field that prices it")
eq(PS.describe_installment_month({"payout_kind": "pct_earned", "earned_pct": 0})[1], True,
   "B10 a month paying nothing is SHOWN as paying nothing, not dropped")

print("\n§C DEFECT ① — an unknown payout kind REFUSES, and the fallback cannot come back")
for bad in ("pct_gross", "percent_earned", "pctearned", "earned", "pct_mrc_x", "flat_per_unit"):
    raised = False
    try:
        PLE.normalize_kind(bad)
    except PLE.UnknownInstallmentPayoutKind:
        raised = True
    ok(f"C1 normalize_kind({bad!r}) RAISES rather than falling back", raised)
_msg = ""
try:
    PLE.normalize_kind("pct_gross")
except PLE.UnknownInstallmentPayoutKind as _e:
    _msg = str(_e)
ok("C2 the refusal NAMES every kind the engine can price, so the operator can fix it",
   all(k in _msg for k in PLE.INSTALLMENT_PAYOUT_KINDS) and "pct_gross" in _msg)
_refused = None
try:
    SIE._line_amount(DEVICE_LINE, {"payout_kind": "pct_gross", "flat_amount": 0}, {}, None)
except PLE.UnknownInstallmentPayoutKind as _e:
    _refused = str(_e)
ok("C3 _line_amount REFUSES an unknown kind instead of paying flat_amount ($0.00 in silence)",
   _refused is not None and "pct_gross" in (_refused or ""))
ok("C4 THE DEAD FALLBACK IS GONE: no branch reads `!= pct_mrc` off a raw payout_kind string",
   'payout_kind") or "flat").strip().lower()\n    if kind != "pct_mrc"' not in SIE_CODE)
ok("C5 the kind is normalized through the one home before anything is priced",
   "kind = _ple.normalize_kind(iline.get(\"payout_kind\"))" in SIE_CODE)
ok("C6 the engine turns the refusal into a REPORTED finding, not a crashed run",
   '"type": "installment_payout_kind_unknown"' in SIE_CODE
   and "except _ple.UnknownInstallmentPayoutKind as _ke:" in SIE_CODE)
ok("C7 a refused month writes NO ledger row and pays nothing (it `continue`s)",
   re.search(r'installment_payout_kind_unknown(?:.|\n){0,2200}?\n\s+continue\n', SIE_CODE) is not None)
ok("C8 a pct_earned month with NO stated rate is refused too (the column may not exist yet)",
   '"type": "installment_earned_rate_unstated"' in SIE_CODE
   and "not _ple.rate_is_stated(iline)" in SIE_CODE)
eq(PLE.rate_is_stated({"payout_kind": "pct_earned"}), False,
   "C9 an absent earned_pct KEY is an unstated rate, never 0%")
eq(PLE.rate_is_stated({"earned_pct": None}), False, "C10 a NULL earned_pct is unstated")
eq(PLE.rate_is_stated({"earned_pct": 0}), True,
   "C11 a rate the tenant SET to zero is stated — a different, honest answer")

print("\n§D THE DELETE-THEN-INSERT ROUND TRIP — a column not written back is erased")
ok("D1 `earned_pct` is round-tripped by the schedule writer's explicit column list",
   '"earned_pct": safe_float(ln.get("earned_pct"))' in ROUTER_CODE)
_wr = ROUTER_CODE[ROUTER_CODE.index("def _installment_lines("):]
_wr = _wr[:_wr.index("def _write_installment_schedule(")]
for col in ("month_index", "payout_kind", "flat_amount", "mrc_pct", "mrc_source", "earned_pct"):
    ok(f"D2 the writer still lists `{col}` (anything missing here is wiped on the next Save)",
       f'"{col}"' in _wr)
ok("D3 the insert degrades when the rate column does not exist yet, rather than 500-ing a save",
   "if k != 'earned_pct'" in ROUTER_CODE)
ok("D4 the plan editor offers the kind, so the config is reachable from its own surface",
   'value="pct_earned"' in PAGE)
ok("D5 the plan editor round-trips the rate (a field the browser never sends is never saved)",
   "earned_pct: ''" in PAGE and "earned_pct: e.target.value" in PAGE)
ok("D6 the editor says in words that this SPLITS the pay rather than adding to it",
   "does not add to it" in PAGE)

print("\n§E DEFECT ② — THE IDENTITY: what the split pays == what the activation held back")
# The plan engine's side: which lines it suppresses, and the dollars it does not pay for them.
TRIGS = PLE.deferring_triggers([SCHED_5050], LINES_5050, "p1")
ok("E1 a pct_earned schedule DOES defer its plan's lines", len(TRIGS) == 1)
CHAIN = [DEVICE_LINE, PLAN_LINE_ROW]
PLAN_RULES = [RULE_BOX, RULE_LINE, RULE_UPGRADE]
MULT = 1.15                     # the rep's own productivity multiplier, as the engine reported it
suppressed_total = 0.0
suppressed_lines = []
for _rule in PLAN_RULES:
    _dok, _ = PLE.rule_is_deferrable(_rule, BANDED_IDS)
    if not _dok:
        continue
    for _row in CHAIN:
        if not CE._rule_matches(_row, _rule):
            continue
        if not PLE.line_is_deferred(_row, TRIGS, matches=CE._rule_matches):
            continue
        _would = CE._line_payout(_row, _rule, {}, {}, {})
        _scale = MULT if _rule.get("tiered") else 1.0
        suppressed_total += round(_would * _scale, 2)
        suppressed_lines.append((_row, _rule, _would))
eq(round(suppressed_total, 2), 9.2,
   "E2 the activation holds back $8.00 x 1.15 on the one device line that matched")
eq(len(suppressed_lines), 1,
   "E3 exactly ONE line of the activation is held back — the rate-plan line matches no paying rule")
# The installment engine's side: the same figures, read back out of a preview-shaped result.
PREVIEW = {"by_rep": [{"rep": "A", "tier_multiplier": MULT, "rules": [
    {"rule_id": _rule.get("id"), "tiered": _rule.get("tiered"), "lines": [
        {"trans_id": _row.get("trans_id"), "mdn": _row.get("mdn"), "imei": _row.get("serial_1"),
         "amount": 0.0, "suppressed": True, "suppressed_by": PLE.SUPPRESS_CODE,
         "would_have_paid": _would}]}
    for (_row, _rule, _would) in suppressed_lines]}]}
IDX = PLE.earned_index(PREVIEW)
earned, basis, n = PLE.earned_for_chain(
    CHAIN, IDX, trans_id_of=lambda r: r.get("trans_id"), mdn_of=lambda r: r.get("mdn"),
    serial_of=lambda r: r.get("serial_1"))
eq(basis, PLE.BASIS_PLAN_ENGINE, "E4 the earned figure names the plan engine as its basis")
eq(earned, round(suppressed_total, 2),
   "E5 ★ THE IDENTITY — the earned basis IS the activation pay the deferral suppressed")
eq(round(PLE.month_amount(M1, earned) + PLE.month_amount(M3, earned), 2), round(earned, 2),
   "E6 ★ the two halves pay that sale ONCE — never 200%, never 150%")
eq(PLE.month_amount(M1, earned), 4.6, "E7 month 1 of this activation pays $4.60")
eq(n, 1, "E8 one line of the chain carried the deferred dollars")
ok("E9 the plan engine's SUPPRESSION is what feeds would_have_paid (one source, not two)",
   '_would = _line_payout(row, rule, mrc_by_mdn, mrc_by_sub, cost_by_pid)' in CE_CODE
   and 'ldet["would_have_paid"] = round(_would, 2)' in CE_CODE)
ok("E10 the suppression is applied OUTSIDE the switchable pay gate, so it cannot be turned off",
   CE_CODE.index("_dtrig = _defer_by_plan.get(")
   > CE_CODE.index('if len(_guard["unit"]["notes"]) < _GUARD_CAP:')
   and "if _gate is not None and _matched:" in CE_CODE)
ok("E11 the untiered rule's dollars are NOT scaled (an untiered line keeps its own amount)",
   PLE.earned_index({"by_rep": [{"tier_multiplier": 2.0, "rules": [
       {"tiered": False, "lines": [{"trans_id": "T9", "mdn": "", "imei": "1",
                                    "suppressed_by": PLE.SUPPRESS_CODE,
                                    "would_have_paid": 5.0}]}]}]})[("T9", "", "1")]["earned"] == 5.0)
ok("E12 a preview taken WITHOUT per-line detail yields NO earned figures (never a plausible zero)",
   PLE.earned_index({"by_rep": [{"tier_multiplier": 1.0, "rules": [{"tiered": True}]}]}) == {})
ok("E13 a line the plan engine did NOT defer contributes nothing to the basis",
   PLE.earned_index({"by_rep": [{"tier_multiplier": 1.0, "rules": [
       {"tiered": True, "lines": [{"trans_id": "T8", "mdn": "", "imei": "2",
                                   "suppressed_by": "excluded", "would_have_paid": 99.0}]}]}]}) == {})

print("\n§F THE REFUSALS — each one a reported finding, never a quiet zero")
eq(PLE.rule_is_deferrable(RULE_BANDED, BANDED_IDS), (False, PLE.REFUSE_RATIO_BAND),
   "F1 a rule priced by its OWN ratio band cannot be split (deferring moves its own basis)")
eq(PLE.rule_is_deferrable(RULE_FLAT_ONCE, BANDED_IDS), (False, PLE.REFUSE_FLAT_ONCE),
   "F2 a flat once-per-rep bonus cannot be split by line")
eq(PLE.rule_is_deferrable(RULE_NOT_QUAL, BANDED_IDS), (False, PLE.REFUSE_NOT_QUALIFYING),
   "F3 a rule that does not qualify has nothing to split")
eq(PLE.rule_is_deferrable(RULE_BOX, BANDED_IDS), (True, None),
   "F4 a tiered flat-per-unit rule IS splittable — its dollars belong to one line")
eq(PLE.rule_is_deferrable(RULE_BOX, set()), (True, None),
   "F5 with no ratio ladder at all, the same rule is still splittable")
for code in (PLE.REFUSE_RATIO_BAND, PLE.REFUSE_FLAT_ONCE, PLE.REFUSE_NOT_QUALIFYING):
    ok(f"F6 the refusal {code!r} has a plain-language reason in ONE place",
       code in PLE.REFUSE_DETAIL and len(PLE.REFUSE_DETAIL[code]) > 40)
ok("F7 a refused rule is NAMED to the operator by the plan engine",
   '"code": _dwhy' in CE_CODE and '_ple.REFUSE_DETAIL.get(_dwhy' in CE_CODE)
ok("F8 a refused rule keeps paying at activation EXACTLY as today (nothing is blocked for it)",
   "if _dok:" in CE_CODE)
ok("F9 a refusal is only reported for a rule the schedule's trigger actually covers",
   "and any(_ple.line_is_deferred(_row, _dtrig, matches=_rule_matches)" in CE_CODE)
_un_earned, _un_basis, _un_n = PLE.earned_for_chain(
    CHAIN, {}, trans_id_of=lambda r: r.get("trans_id"), mdn_of=lambda r: r.get("mdn"),
    serial_of=lambda r: r.get("serial_1"))
eq((_un_earned, _un_basis, _un_n), (0.0, PLE.BASIS_UNRESOLVED, 0),
   "F10 a chain the plan engine deferred nothing for resolves UNRESOLVED, not $0.00 earned")
ok("F11 an unresolved basis pays NOTHING and is reported by name",
   '"type": "earned_basis_unresolved"' in SIE_CODE)
_raised = False
try:
    SIE._line_amount(DEVICE_LINE, M1, {}, None, earned=None)
except PLE.UnknownInstallmentPayoutKind:
    _raised = True
ok("F12 pricing a pct_earned month with no basis at all RAISES rather than paying 50% of nothing",
   _raised)
ok("F13 the run REPORTS what the split did and what it refused",
   '"earned_guard"' in SIE_CODE and '"refused_unresolved_basis"' in SIE_CODE
   and '"refused_unknown_payout_kind"' in SIE_CODE)
ok("F14 the earned_guard key is ABSENT for a tenant that configured no pct_earned month",
   "if (n_earned_resolved or n_earned_unresolved or n_kind_refused) else {}" in SIE_CODE)

print("\n§G THE UN-WIRING LOCK — one vocabulary, one trigger matcher, one earned figure")
eq(PLE.INSTALLMENT_PAYOUT_KINDS, ("flat", "pct_mrc", "pct_earned"),
   "G1 the installment payout vocabulary is exactly these three kinds")
eq(set(PLE.KIND_RATE_FIELD), set(PLE.INSTALLMENT_PAYOUT_KINDS),
   "G2 every kind names the column it is priced from")
eq(PLE.KIND_RATE_FIELD[PLE.KIND_PCT_EARNED], "earned_pct",
   "G3 pct_earned is priced from `earned_pct` and nothing else")
for name, code in (("sale_installment_engine", SIE_CODE), ("commission_engine", CE_CODE),
                   ("payout_structure", PS_CODE)):
    ok(f"G4 {name} DEREFERENCES the vocabulary rather than spelling a kind",
       "plan_line_earned" in code)
ok("G5 no caller spells the literal 'pct_earned' in code — it is read from the one home",
   all('"pct_earned"' not in c and "'pct_earned'" not in c
       for c in (SIE_CODE, CE_CODE, PS_CODE, GATE_CODE)))
ok("G6 the suppression CODE lives in the earned home; the pay gate owns only its MEANING",
   "SUPPRESS_CODE = " in PLE_CODE and "_PLE_DEFERRED" in GATE_CODE
   and "SUPPRESS_CODE = " not in GATE_CODE)
eq(GATE.SUPPRESS_LABELS[PLE.SUPPRESS_CODE][:5], "Paid ",
   "G7 the suppression a person reads about has a sentence, not a code")
ok("G8 the deferral and the earned basis share ONE trigger predicate",
   "def line_is_deferred(" in PLE_CODE
   and CE_CODE.count("_ple.line_is_deferred(") >= 1 and "matches=_rule_matches" in CE_CODE)
ok("G9 the trigger matcher is the ENGINE's own, passed in — never re-implemented here",
   "matches(row, t)" in PLE_CODE
   and not re.search(r'def line_is_deferred(?:.|\n){0,600}?match_op', PLE_CODE))
ok("G10 the earned figure is READ from the plan engine, never recomputed",
   "from app.modules.commcalc.commission_engine import preview as _plan_preview" in SIE_CODE
   and "_ple.earned_index(_pv)" in SIE_CODE)
ok("G11 nothing in the earned home computes a rate into dollars itself",
   "_line_payout" not in PLE_CODE)
ok("G12 the schedule loader is dereferenced by the plan engine, not copied into it",
   "from app.modules.commcalc.sale_installment_engine import _load_schedules as _ld_scheds" in CE_CODE
   and CE_CODE.count("plan_installment_schedule") == 0)
ok("G13 the ledger write carries the earned provenance adaptively, in its own tier",
   'extra1143 = ("earned_at_pay", "earned_basis")' in SIE_CODE
   and '("extended1143", cols + extra + extra308 + extra1143)' in SIE_CODE)
ok("G14 the earned columns are added to a ledger row ONLY for a pct_earned month",
   'ledger_row["earned_basis"] = _earned[1]' in SIE_CODE
   and 'if _earned is not None and not _flat["active"]:' in SIE_CODE)
ok("G15 a row the CATEGORY FLAT payout took over carries NO earned basis, and says so",
   '"type": "installment_earned_split_overridden_by_flat_category"' in SIE_CODE)

print("\n§H PURITY and RULE TWO")
ok("H1 the earned home reads no database", not re.search(r"\.schema\(|\.table\(|client", PLE_CODE))
ok("H2 the earned home has no clock", "datetime" not in PLE_CODE and "date.today" not in PLE_CODE)
ok("H3 the earned home imports nothing from the engine (no cycle)",
   "commission_engine" not in PLE_CODE)
BANNED = ("boost", "total wireless", "luxelink", "cellfonz", "verizon", "t-mobile", "chicago",
          "iphone", "vhi", "ondigo", "sanjot")
_low = PLE_CODE.lower()
for w in BANNED:
    ok(f"H4 no carrier/tenant/product/person name in code: {w!r}", w not in _low)
ok("H5 no month count is hard-coded (no `== 3`, no `month_index == 1` branch)",
   not re.search(r"month_index\s*==\s*\d", PLE_CODE))
ok("H6 the percentages are CONFIG, not code: no 0.5 literal anywhere in the home",
   "0.5" not in PLE_CODE)
ok("H7 the 50/50 shape is expressible as rows, with no month-2 row required",
   [l["month_index"] for l in LINES_5050["s-5050"]] == [1, 3])

print("\n§I THE MONTH-3 GATE IS REUSED, NOT REWRITTEN")
ok("I1 the gate the owner chose is the schedule's existing paid_residual mode",
   SCHED_5050["gate_mode"] == "paid_residual" and SCHED_5050["gate_from_month"] == 2)
ok("I2 nothing in the earned home gates anything",
   not re.search(r"gate|residual|withheld", PLE_CODE, re.I))
ok("I3 the engine's gate dispatch is untouched — still the four modes it always had",
   "def _gate_met(sale_line, mi_index, gate_mode):" in SIE_CODE)
ok("I4 a gated-off month still emits the two existing withheld flags",
   '"flag_type": "INSTALLMENT_WITHHELD_UNPAID"' in SIE_CODE
   and '"flag_type": "SOLD_LINE_NOT_PAYING"' in SIE_CODE)
ok("I5 the earned basis is resolved BEFORE the gate, so a withheld month still records what it owed",
   SIE_CODE.index("_ple.earned_for_chain(") < SIE_CODE.index("gate_met, mi_row = _gate_met("))
ok("I6 the migration states that it adds no gate",
   "already exists" in MIG.lower() and "paid_residual" in MIG)

print("\n§K THE TWO SIDES SELECT THE SAME LINES, OR NEITHER DOES")
eq(PLE.TRIGGER_FIELDS_NOT_SHARED, ("accessory", "box_class"),
   "K1 exactly the two synthetic match fields the multi-month engine does not stamp")
for f in PLE.TRIGGER_FIELDS_NOT_SHARED:
    eq(PLE.schedule_can_defer({**SCHED_5050, "trigger_match_field": f}),
       (False, PLE.REFUSE_TRIGGER_FIELD),
       f"K2 a schedule triggered on {f!r} cannot be split, on EITHER side")
for f in ("any", "activation_bucket", "contract_type", "department", "category", "product_desc",
          "sku", "trans_type", "tender_type"):
    ok(f"K3 a schedule triggered on {f!r} CAN be split",
       PLE.schedule_can_defer({**SCHED_5050, "trigger_match_field": f}) == (True, None))
ok("K4 a refused schedule contributes no trigger, so the plan engine holds nothing back",
   PLE.deferring_triggers([{**SCHED_5050, "trigger_match_field": "accessory"}], LINES_5050, "p1") == ())
ok("K5 ...and it is still LISTED as splitting, so the engine can report it",
   len(PLE.splitting_schedules([{**SCHED_5050, "trigger_match_field": "accessory"}],
                               LINES_5050, "p1")) == 1)
ok("K6 BOTH sides consult the ONE predicate",
   CE_CODE.count("_ple.schedule_can_defer(") >= 1 and SIE_CODE.count("_ple.schedule_can_defer(") >= 1)
ok("K7 the multi-month engine REFUSES such a month by name rather than paying the sale twice",
   '"type": "installment_earned_split_not_splittable"' in SIE_CODE)
ok("K8 the plan engine REPORTS the refused schedule rather than half-applying it",
   '"refused": list(_defer_refused)' in CE_CODE)
# the activation-bucket stamp: a trigger on it must be stamped like a rule on it, or the deferral
# matches nothing while the split pays anyway — the sale paid at activation AND across the months.
ok("K9 an earned-split trigger on the activation bucket forces the plan engine's bucket stamp",
   '"activation_bucket" in _defer_trigger_fields' in CE_CODE
   and CE_CODE.index("_defer_trigger_fields = {}, [], set()")
   < CE_CODE.index('"activation_bucket" in _defer_trigger_fields'))
# the mapped-contract-type stamp: the plan engine resolves it, the multi-month engine does not.
_ct_row = {"trans_id": "T5", "mdn": "", "serial_1": "1", "contract_type": "",
           "_ct_resolved": "premium"}
_ct_trig = ({"match_field": "contract_type", "match_op": "equals", "match_value": "premium"},)
ok("K10 a `contract_type` trigger is matched on the row the multi-month engine would see",
   not PLE.line_is_deferred(_ct_row, _ct_trig, matches=CE._rule_matches))
ok("K11 ...and the raw value still matches, so nothing legitimate is lost",
   PLE.line_is_deferred({**_ct_row, "contract_type": "premium"}, _ct_trig, matches=CE._rule_matches))
ok("K12 the stripped stamp is named in ONE place",
   PLE.CT_RESOLVED_STAMP == "_ct_resolved" and "_ct_resolved" not in PLE_CODE.replace(
       'CT_RESOLVED_STAMP = "_ct_resolved"', ""))

print("\n§J THE MIGRATION — additive, inert, granted, revertible")
ok("J1 it only ADDs columns, never drops or rewrites one",
   "ADD COLUMN IF NOT EXISTS" in MIG and "DROP COLUMN" not in MIG.split("-- REVERT:")[0])
for col in ("earned_pct", "earned_at_pay", "earned_basis"):
    ok(f"J2 `{col}` is added", f"IF NOT EXISTS {col}" in MIG)
ok("J3 the rate defaults to 0, so no configured month changes meaning",
   "earned_pct NUMERIC NOT NULL DEFAULT 0" in MIG)
ok("J4 the provenance columns are NULLable, so every existing ledger row stays valid",
   "earned_at_pay NUMERIC;" in MIG and "earned_basis  TEXT;" in MIG)
ok("J5 it GRANTS what it touches, to service_role ONLY",
   "GRANT SELECT, INSERT, UPDATE, DELETE ON commcalc.plan_installment_line  TO service_role;" in MIG
   and "GRANT SELECT, INSERT, UPDATE, DELETE ON commcalc.sale_installment_ledger TO service_role;" in MIG
   and "TO anon" not in MIG and "TO authenticated" not in MIG)
ok("J6 it carries a REVERT note that puts the months back before dropping the rate",
   "-- REVERT:" in MIG and "SET payout_kind='flat' WHERE payout_kind='pct_earned'" in MIG)
ok("J7 it says out loud that it is money-touching and needs approval",
   "MONEY-TOUCHING" in MIG and "approval" in MIG)
ok("J8 every column it adds carries a COMMENT saying what it means",
   MIG.count("COMMENT ON COLUMN") == 3)

# ─────────────────────────────────────────────────────────────────────────────────────────────────
print(f"\n{'=' * 78}")
print(f"  {PASS} passed, {FAIL} failed")
if _FAILED:
    print("  FAILED:")
    for f in _FAILED:
        print(f"    - {f}")
print(f"{'=' * 78}")
sys.exit(1 if FAIL else 0)
