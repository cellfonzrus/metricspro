"""WHAT DID THIS SOLD LINE **EARN**, AND WHO SAYS SO — one home for the earned-commission basis of a
multi-month installment (`payout_kind='pct_earned'`, migration 1143, index §COMMCALC-91).

════════════════════════════════════════════════════════════════════════════════════════════════════
THE RULING THIS SERVES
════════════════════════════════════════════════════════════════════════════════════════════════════
Owner 2026-11-30: *"a 2-installment option — 50% in month 1, 50% in month 3"*, on the EARNED
COMMISSION, switchable, default OFF. Owner 2026-12-02, on why the second half waits for month 3:
*"the split of 50% for the 3rd mnth is basedon the fact that we get paid the 3rd month commission on
those lines as it was calculating if we get paid or not, if we dont get paid then teh employee does
not get paid thier commission eiher"* — and, on a decision card that stated the consequence ("on all
evidence so far the second half would never pay at all"), he chose **"Require a month-3 carrier
residual"**. That gate ALREADY EXISTS and is the default: `gate_mode='paid_residual'` with
`gate_from_month=2`. NOTHING in this module gates anything; `sale_installment_engine` keeps the one
gate it has always had.

════════════════════════════════════════════════════════════════════════════════════════════════════
THE ONE THING THAT IS GENUINELY NEW — AND THE TWO TRAPS IT WALKS PAST
════════════════════════════════════════════════════════════════════════════════════════════════════
`plan_installment_line` could say "flat $X" (`flat_amount`) or "X% of the monthly plan charge"
(`mrc_pct`). It could not say "X% of what this sale EARNED". `earned_pct` (mig 1143) is that column.

**TRAP ① — A SILENT FALLBACK ON A MONEY PATH.** `sale_installment_engine._line_amount` read
*anything that is not `pct_mrc`* as flat, so an unrecognised `pct_earned` would have paid
`flat_amount` — £0.00 — and said nothing. `normalize_kind` below REFUSES an unknown kind
(`UnknownInstallmentPayoutKind`) and the engine reports the refusal instead of paying a number nobody
configured. `harness_pct_earned_installments.py` §C fails the build if the fallback returns.

**TRAP ② — PAYING THE SAME MONEY TWICE.** A percentage of the EARNED commission is a SPLIT of money
the plan's own rules already pay at activation, not money on top of it. 50% in month 1 + 50% in
month 3, with the activation still paying 100%, is 200%. So a schedule that pays a percentage of
earned commission DEFERS the activation pay of the very lines it will pay for — through the pay
gate's existing suppression machinery (`plan_pay_gate.SUPPRESS_LABELS`), which already exists to say
"this line matched, it paid nothing, and here is why". The two sides share ONE predicate,
`line_is_deferred` below, so the set of lines suppressed at activation and the set contributing to
the earned basis are the SAME set by construction, not by coincidence. The identity

    Σ (earned basis of the installment chains)  ==  Σ (activation pay the deferral suppressed)

is asserted in `harness_pct_earned_installments.py` §E.

════════════════════════════════════════════════════════════════════════════════════════════════════
WHERE THE EARNED NUMBER COMES FROM — READ, NEVER RECOMPUTED
════════════════════════════════════════════════════════════════════════════════════════════════════
The index already named the precondition (§COMMCALC-87): *"a percentage of EARNED commission needs
the per-line rule payout factored out of the plan engine first and a second copy of rule arithmetic
on a money path is the duplicate defect."*

So there is no second copy. `commission_engine.preview()` is THE place a sale line becomes dollars —
the same matcher, the same `_line_payout`, the same pay gate, the same tier basis and multiplier —
and `earned_index()` below READS the figures that run reported, exactly as `payout_accrual` reads
them for the daily accrual rather than keeping its own pay math. Per deferred line the engine already
publishes `would_have_paid` (the dollars the suppression threw away) and per rep it publishes
`tier_multiplier`; `earned_index` composes them the one way the engine composes its own total —
a tiered rule's dollars are scaled, an untiered rule's are not.

**WHAT IS REFUSED, AND WHY THAT IS THE HONEST ANSWER.** A rule carrying its own RATIO BAND (a
`commission_tier` row with `rule_id` + `tier_pct`, mig 1142 — LuxeLink's 8%/12%/16% accessory ladder
is one) is priced from a band whose basis is the rep's PAID set. Deferring such a line would move the
basis of the band that prices it, so `rule_is_deferrable` refuses it: the line keeps paying at
activation exactly as today and the refusal is REPORTED by name. Absence of a statable basis is a
finding, never a quiet zero.

MULTI-TENANT: nothing here reads a database, names a carrier, a tenant, a product or a month count.
Every input is a row the caller already read org-scoped. PURE — no I/O anywhere in this file.
"""
from app.modules.commcalc.calculator import safe_float
# Only for the NAME of the box-class match field — the one home for that word. `plan_productivity`
# is pure and imports nothing from the engine, so this adds no cycle.
from app.modules.commcalc import plan_productivity as _pp

# ── the installment payout vocabulary, in ONE place ──────────────────────────────────────────────
# `sale_installment_engine._line_amount`, `payout_structure.describe_installment_month`, the plan
# editor's dropdown and the proof harness all dereference these names. A fourth kind is added HERE
# and nowhere else.
KIND_FLAT = "flat"
KIND_PCT_MRC = "pct_mrc"
KIND_PCT_EARNED = "pct_earned"
INSTALLMENT_PAYOUT_KINDS = (KIND_FLAT, KIND_PCT_MRC, KIND_PCT_EARNED)

# The column each kind is priced from — the same discipline as `payout_structure`'s trap ①: a surface
# that DESCRIBES a month must read the field the engine PRICES it from.
KIND_RATE_FIELD = {KIND_FLAT: "flat_amount", KIND_PCT_MRC: "mrc_pct", KIND_PCT_EARNED: "earned_pct"}

# The pay-gate suppression code for "paid through a multi-month schedule instead of at activation".
SUPPRESS_CODE = "deferred_installments"

# Basis names stamped on `sale_installment_ledger.earned_basis` (mig 1143). Every row says where its
# earned figure came from, so a $0.00 and an unmeasured $0.00 are never the same row.
BASIS_PLAN_ENGINE = "plan_engine_deferred"      # read from the plan engine's own deferred figures
BASIS_UNRESOLVED = "earned_unresolved"          # the plan engine deferred nothing for this chain

# Why a matched line may NOT be deferred into a schedule (reported, never silent).
REFUSE_RATIO_BAND = "rule_priced_by_ratio_band"
REFUSE_FLAT_ONCE = "rule_pays_once_per_rep"
REFUSE_NOT_QUALIFYING = "rule_does_not_qualify"
REFUSE_TRIGGER_FIELD = "trigger_field_not_shared"

# ★ THE TWO MATCH FIELDS THE TWO ENGINES DO NOT EVALUATE THE SAME WAY, AND WHY THAT IS FATAL HERE.
# A split only balances if the lines held back at activation are EXACTLY the lines the schedule will
# pay for. `accessory` and `box_class` are SYNTHETIC: the plan engine stamps them on each row (from
# the tenant's accessory classifier and its declared box departments), and `sale_installment_engine`
# stamps NEITHER — it stamps only `activation_bucket`, and only when a schedule uses it. So a
# schedule triggering on one of these two would match in the plan engine and match NOTHING in the
# installment engine: the activation pay would be held back and no installment would ever pay it.
# Both sides therefore REFUSE such a schedule outright and name it. `contract_type` is handled a
# different way — see `line_is_deferred`.
TRIGGER_FIELDS_NOT_SHARED = ("accessory", _pp.BOX_CLASS_FIELD)

# The row stamp a `contract_type` trigger must NOT see — see `line_is_deferred`.
CT_RESOLVED_STAMP = "_ct_resolved"

# The reason text each refusal is reported with. ONE home, so the engine's drill-down, the proof
# harness and the index all read the same sentence.
REFUSE_DETAIL = {
    REFUSE_RATIO_BAND: ("is priced by its own ratio band, whose basis is the rep's PAID set — "
                        "deferring its dollars into the multi-month schedule would move the basis "
                        "that prices them"),
    REFUSE_FLAT_ONCE: ("pays a flat bonus ONCE per rep, not per line, so no part of it belongs to "
                       "any one sold line and none of it can be split by line"),
    REFUSE_NOT_QUALIFYING: ("does not qualify for commission, so it pays nothing at activation and "
                            "has nothing to split"),
    REFUSE_TRIGGER_FIELD: ("is triggered on a match field the multi-month engine does not resolve, so "
                           "the lines held back at activation would never be the lines the schedule "
                           "pays for — trigger it on the activation type or a POS column instead"),
}


class UnknownInstallmentPayoutKind(ValueError):
    """An installment month names a payout kind this engine cannot price.

    Raised rather than falling back, because the fallback was `flat_amount` — i.e. £0.00 paid in
    silence on a money path. The caller turns this into a reported refusal; nothing pays.
    """


def normalize_kind(v, *, default=KIND_FLAT):
    """The lower-cased installment payout kind, or raise. PURE.

    A blank / missing kind is the historic default (`flat`) — every row written before mig 1143 and
    every row the editor writes without touching the field. Anything else must be a kind this engine
    actually prices.
    """
    k = str(v or "").strip().lower()
    if not k:
        return default
    if k not in INSTALLMENT_PAYOUT_KINDS:
        raise UnknownInstallmentPayoutKind(
            f"installment payout_kind '{k}' is not one of {', '.join(INSTALLMENT_PAYOUT_KINDS)} — "
            f"refusing to price it (the historic fallback paid flat_amount, i.e. $0.00, in silence)")
    return k


def is_pct_earned(v):
    """Does this installment month pay a percentage of the EARNED commission? PURE.
    Never raises — a kind it cannot read is simply not this one, and `normalize_kind` is what
    refuses it where the money is priced."""
    return str(v or "").strip().lower() == KIND_PCT_EARNED


# ── WHICH SCHEDULES SPLIT EARNED COMMISSION, AND WHICH LINES THEY SPLIT ──────────────────────────
def schedule_splits_earned(sched_id, lines_by):
    """True when ANY month of this schedule pays a percentage of earned commission. PURE.

    This is DERIVED, not a second flag beside it: "does this schedule defer the activation pay"
    and "does this schedule pay a percentage of earned commission" are ONE fact, and two columns
    for one fact is how the two sides come to disagree.
    """
    return any(is_pct_earned(ln.get("payout_kind")) for ln in (lines_by.get(sched_id) or []))


def trigger_of(sched):
    """The schedule's trigger as a `commission_rule`-shaped matcher. PURE.

    Same three keys `sale_installment_engine` passes to `_rule_matches` when it decides which sold
    lines start a chain — written once here so the deferral can never select a different set than
    the schedule itself pays for.
    """
    return {"match_field": (sched or {}).get("trigger_match_field"),
            "match_op": (sched or {}).get("trigger_match_op"),
            "match_value": (sched or {}).get("trigger_match_value")}


def schedule_can_defer(sched):
    """(ok, reason) — can this schedule's trigger select the SAME lines on both sides? PURE.

    Consulted by BOTH sides, which is the whole point: the plan engine will not hold a line back
    unless this says yes, and the installment engine will not pay a `pct_earned` month unless this
    says yes. One predicate, so the two can never disagree about which schedules are splittable —
    and a refusal costs nobody a cent, because it leaves the activation paying in full.
    """
    f = str((sched or {}).get("trigger_match_field") or "any").strip().lower()
    if f in TRIGGER_FIELDS_NOT_SHARED:
        return False, REFUSE_TRIGGER_FIELD
    return True, None


def deferring_triggers(scheds, lines_by, plan_id):
    """The triggers of THIS plan's active, SPLITTABLE schedules that pay a percentage of earned. PURE.

    () for every plan that has none — which is every plan of every tenant until somebody configures
    `pct_earned`. That empty tuple is what makes the whole feature inert by construction.
    """
    return tuple(trigger_of(s) for s in splitting_schedules(scheds, lines_by, plan_id)
                 if schedule_can_defer(s)[0])


def splitting_schedules(scheds, lines_by, plan_id):
    """THIS plan's active schedules that pay a percentage of earned commission, splittable or not.
    PURE — the caller reports the ones `schedule_can_defer` refuses."""
    pid = str(plan_id)
    return tuple(s for s in (scheds or [])
                 if str(s.get("plan_id")) == pid and s.get("is_active", True)
                 and schedule_splits_earned(s.get("id"), lines_by or {}))


def line_is_deferred(row, triggers, *, matches):
    """Is this sold line's activation pay paid THROUGH a schedule instead? PURE.

    `matches` is `commission_engine._rule_matches` passed in by the caller — the engine's OWN trigger
    predicate, never a second implementation of it. (It is an argument rather than an import so this
    module stays importable by the engine without a cycle, and so the harness can prove the predicate
    it is given is the engine's.)

    ★ THE `_ct_resolved` STAMP IS REMOVED BEFORE MATCHING. `_rule_matches` lets a
    `match_field='contract_type'` rule match the RESOLVED activation bucket as well as the raw value,
    for a tenant whose `plan_ct_resolution` is 'mapped' — and the plan engine stamps that, while
    `sale_installment_engine` does not. Matching WITH the stamp would hold back lines the schedule
    will never pay for, which costs the employee real money in silence. So the trigger is evaluated
    on the row the installment engine would see.
    """
    if CT_RESOLVED_STAMP in (row or {}):
        row = {k: v for k, v in row.items() if k != CT_RESOLVED_STAMP}
    return any(matches(row, t) for t in (triggers or ()))


def rule_is_deferrable(rule, banded_rule_ids):
    """(ok, reason) — may THIS rule's dollars be deferred into a schedule? PURE.

    Three refusals, and each one exists because the alternative is money moving silently:

      • a rule priced by its own RATIO BAND (`banded_rule_ids` = `plan_productivity
        .pct_banded_rule_ids(plan['tiers'])`, the one home for what a `tier_pct` row means, passed
        in and never re-derived here) — the band is selected from the rep's PAID set, so deferring
        the line would move the basis of the very ladder that prices it;
      • a `flat` rule — it pays once per REP, so the plan engine attributes no dollars to any line
        and the deferred figure would be $0.00 while the rep lost the whole bonus;
      • a rule that does not qualify — it pays nothing at activation, so there is nothing to split,
        and suppressing its lines would only make a drill-down say "withheld" about $0.00.

    Each refusal leaves the rule paying EXACTLY as it does today and is reported by name.
    """
    if not bool((rule or {}).get("qualifies", True)):
        return False, REFUSE_NOT_QUALIFYING
    if str((rule or {}).get("payout_kind") or "").strip().lower() == KIND_FLAT:
        return False, REFUSE_FLAT_ONCE
    if str((rule or {}).get("id")) in (banded_rule_ids or set()):
        return False, REFUSE_RATIO_BAND
    return True, None


# ── READING THE PLAN ENGINE'S OWN EARNED FIGURES ─────────────────────────────────────────────────
def line_key(trans_id, mdn, imei):
    """The identity a deferred line is looked up by. PURE.

    (trans_id, mdn, imei) and nothing softer: a line either HAS a deferred-earned record or it does
    not. Keying on anything fuzzier would let one activation's earned dollars be spent on another's.
    """
    return (str(trans_id or "").strip(),
            str(mdn or "").replace(".0", "").strip(),
            str(imei or "").replace(".0", "").strip())


def earned_index(preview_result):
    """{line_key: {'earned', 'rules', 'tier_multiplier'}} from ONE `commission_engine.preview(detail=True)`.

    The engine publishes, per deferred line, the dollars its suppression threw away
    (`would_have_paid`), and per rep the `tier_multiplier` it applied to its tiered dollars. This
    composes them the one way the engine composes its own total — scaling a TIERED rule's dollars and
    leaving an untiered rule's alone — and invents no arithmetic of its own. PURE.

    A preview taken WITHOUT `detail=True` carries no per-line rows, so this returns {} rather than a
    plausible-looking zero; the caller reports that as an unresolved basis.
    """
    out = {}
    for rep_row in ((preview_result or {}).get("by_rep") or []):
        mult = safe_float(rep_row.get("tier_multiplier"))
        if not mult:
            mult = 1.0
        for rb in (rep_row.get("rules") or []):
            scale = mult if rb.get("tiered") else 1.0
            for ldet in (rb.get("lines") or []):
                if ldet.get("suppressed_by") != SUPPRESS_CODE:
                    continue
                key = line_key(ldet.get("trans_id"), ldet.get("mdn"), ldet.get("imei"))
                rec = out.setdefault(key, {"earned": 0.0, "rules": 0, "tier_multiplier": mult})
                rec["earned"] = round(rec["earned"]
                                      + safe_float(ldet.get("would_have_paid")) * scale, 2)
                rec["rules"] += 1
    return out


def earned_for_chain(chain_lines, index, *, trans_id_of, mdn_of, serial_of):
    """(earned, basis, lines_counted) for ONE installment chain. PURE.

    The chain's own lines are looked up in the index by identity and summed, so an activation is
    credited with exactly the dollars the plan engine deferred for ITS lines. A chain with no deferred
    line at all resolves to `BASIS_UNRESOLVED` and is REPORTED — never paid as $0.00, because a
    percentage of an unknown number is not zero, it is unknown. A chain whose rules genuinely pay
    nothing (an upgrade at $0.00 a unit) resolves with the plan-engine basis and a $0.00 earned
    figure, which is a different and true statement.
    """
    total, n = 0.0, 0
    for ln in (chain_lines or []):
        rec = index.get(line_key(trans_id_of(ln), mdn_of(ln), serial_of(ln)))
        if rec is None:
            continue
        total += safe_float(rec.get("earned"))
        n += 1
    if n == 0:
        return 0.0, BASIS_UNRESOLVED, 0
    return round(total, 2), BASIS_PLAN_ENGINE, n


def rate_is_stated(iline):
    """Does this month actually CARRY an `earned_pct`? PURE.

    A row read back from a database where migration 1143 has not run has no such key at all — and a
    missing rate read as 0.0 would pay $0.00 in silence, which is the exact trap this whole module
    exists to close. Absent key = the rate was never stated = REFUSE. A key present and set to 0 is
    a tenant saying "this month pays nothing", which is a different and honest answer.
    """
    if "earned_pct" not in (iline or {}):
        return False
    v = (iline or {}).get("earned_pct")
    # `or ""` would be WRONG here: 0 is falsy, and a rate the tenant deliberately set to zero is
    # stated. Only None / blank is unstated.
    return v is not None and str(v).strip() != ""


def month_amount(iline, earned):
    """`earned_pct` × the earned commission, for one installment month. PURE.

    Reads `earned_pct` and NOTHING else, which is the field `payout_structure` must describe and the
    plan editor must round-trip — the trap that has erased money config three times here (§19.18).
    """
    return round(safe_float((iline or {}).get("earned_pct")) * safe_float(earned), 2)
