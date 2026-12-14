"""PAYOUT STRUCTURE document — the employee-facing statement of HOW COMMISSION IS EARNED.

Owner directive 2026-08-11: _"i need payout structure to be communicated as the first pdf, make it in a
professional format"_ — a document you can hand an employee that says, in plain English, what pays, at what
rate, how often, and what never pays. A companion per-employee breakdown (what YOU earned, line by line)
is a separate document; this one is the STRUCTURE, not the statement.

READ-ONLY BY CONSTRUCTION. Nothing here writes, and nothing here computes pay. It RE-STATES the tenant's
own configuration (`commcalc.commission_plan` + its rules / tiers / assignments, migration 059 and the
later 232/260/261 columns) in the words an employee can act on. It therefore cannot move a payout — but it
CAN misinform, which is the whole risk of the document and the reason for the rules below.

FIVE TRAPS THIS MODULE EXISTS TO AVOID — each one would print a WRONG RATE on a document employees rely on:

  ① `amount` AND `pct` are BOTH populated on real rows, and only one of them is read.
     `commission_engine._line_payout` reads `pct` for every pct_* kind and `amount` for the flat kinds.
     Luxelink's live data proves this is not theoretical: the NY accessory rule carries `amount=10.0` AND
     `pct=0.1` — the engine pays **10% of the sale price**, so a document that printed `amount` would tell
     every NY employee they earn $10.00 per accessory. `describe_rate()` reads the field the ENGINE reads,
     and nothing else.

  ② `contains` is a SUBSTRING test, not a list.
     Luxelink's `edge` rule is `tender_type contains "Credit Card; TW Financing Prepaid"` — one literal
     string, semicolons and all. Rendering it as "any of: Credit Card, TW Financing Prepaid" would describe
     a rule that pays on every credit-card sale. Only `in` is a list (comma-separated, per mig 059).

  ③ "per unit" does NOT mean "per line".
     Migration 260's pay gate collapses a `flat_per_unit` rule that matches on a TRANSACTION-level field
     (the tender) to **one payment per device** — that fix exists because one financed sale paid 8 x $25.
     The frequency column comes from `plan_pay_gate.resolve_unit_basis()`, the SAME resolver the engine
     calls, so this document can never drift from the arithmetic. It is not re-implemented here.

  ④ A PLAN DOES NOT PAY ONLY AT THE SALE.
     A plan can carry a `plan_installment_schedule` (mig 201, index §8) that pays the SAME sale over
     several later months. Until 2026-11-16 this document read `commission_rule` and nothing else, so a
     plan whose activation rule is $0.00 at the sale and pays a three-month residual was described to its
     employees as paying **nothing** for an activation — and the rule was filed under "does not pay" with
     the sentence "Currently set to zero — earns no incentive". Measured live that day: LuxeLink's
     Chicago plan (`1e53d090`), schedule "3MR Commission Payment", 5% of MRC in month 1, 0% in month 2,
     13% in month 3 on every premium/BYOD activation. `describe_installments()` states the schedule, and
     a zero-rate rule on a plan that carries one is no longer told it earns nothing. THE SCHEDULE IS PART
     OF THE PLAN'S PAY, so any surface describing what a plan pays must read both.

  ⑤ A PLAN THAT IS SWITCHED ON IS NOT A PLAN THAT PAYS.
     A plan carries a DATE WINDOW (`effective_from` / `effective_to`, mig 1142) as well as a switch, and
     a retired plan is deliberately LEFT SWITCHED ON so its accrued multi-month installments pay to term
     (OWNER DIRECTIVE 2026-11-30, ruling 4) — dating it is how it stops taking new work. Until
     2026-12-14 this document asked `is_active` and nothing else, so on a tenant that had followed the
     cutover procedure CORRECTLY it printed every retired plan as if it still paid. Measured live that
     day on LuxeLink: the PDF listed five plans, two of them (`NY / Luxelink Comp`,
     `Total Employee Comp Chicago`) dated to `2026-11-30`, which the owner read — rightly — as the same
     rep being paid by two structures at once. The pay engine was never wrong (`_resolve_plan_by_rep`
     for December 2026: 35 reps on the new plan, 0 on either retired plan); the DOCUMENT was. So
     `build_doc` now takes a REQUIRED `as_of` and asks `commission_engine.plan_governs_date` — the one
     home the resolver, the exec-MTD override and the installment engine already ask (index
     §COMMCALC-113). A plan outside its window is REPORTED in `retired_plans`, never silently dropped:
     an employee with accrued installments must still be told which plan services them.

PURITY: everything above `render_pdf` is pure (no DB, no reportlab) so the English is unit-testable against
fixtures — see backend/harness_payout_structure.py. `render_pdf` imports reportlab lazily, the same way
notify/render.py does, so importing this module never costs the PDF stack.

MULTI-TENANT: the caller passes org-scoped rows; `build_doc` holds no org constant and reads no client.
"""
from datetime import datetime, timezone

from app.modules.commcalc import plan_pay_gate as _gate
# §COMMCALC-91 — the installment payout vocabulary has one home; this document never spells a kind.
from app.modules.commcalc import plan_line_earned as _ple
# ★ THE PLAN DATE WINDOW HAS ONE HOME (trap ⑤, index §COMMCALC-113). This module PRINTS a plan's
# `effective_*` dates; it never compares them — `plan_governs_date` is the same predicate the resolver,
# the exec-MTD override and the installment engine ask, so the document cannot describe a plan the
# engine would not pay. Harness section L7d fails the build if a second comparison appears here.
from app.modules.commcalc.commission_engine import plan_governs_date

# ── vocabulary ────────────────────────────────────────────────────────────────────────────────────
# How each match_field reads to a human. Keys are commission_engine.MATCH_FIELDS; an unknown field falls
# back to a humanized version of its own name rather than being dropped (a rule the reader can't see is
# worse than one described awkwardly).
FIELD_LABELS = {
    "contract_type": "Contract type",
    "tender_type": "Payment method",
    "department": "Department",
    "category": "Category",
    "product_desc": "Product name",
    "sku": "SKU",
    "trans_type": "Transaction type",
    "accessory": "Accessory classification",
    "activation_bucket": "Activation type",
    "any": "Every sale line",
}

# How the pay gate's unit basis reads to a human (mig 260). These are the employee-facing consequences of
# `plan_pay_gate.UNIT_BASES`.
BASIS_LABELS = {
    "per_line": "Each qualifying item",
    "per_device": "Once per device",
    "per_transaction": "Once per transaction",
    "per_event": "Once per activation / upgrade",
}

BASIS_FOOTNOTES = {
    "per_device": ("Paid once for each device on the sale. The other items on the same receipt "
                   "(accessories, rate plans, activation fees) do not each earn this amount."),
    "per_transaction": "Paid once for the whole sale, however many items are on the receipt.",
    "per_event": ("Paid once for each activation or upgrade (one per phone line on the sale). The rate-plan, "
                  "rebate and tracking lines of that same activation do not each earn this amount."),
}

SCOPE_LABELS = {"employee": "Employee", "store": "Store", "market": "Market", "default": "Everyone"}

# How a schedule's PAID GATE (`plan_installment_schedule.gate_mode`, mig 201) reads to a human. An
# unknown mode falls back to the honest "there is a condition we cannot describe" rather than silently
# promising the money — a document that over-promises pay is the dangerous direction.
GATE_LABELS = {
    "none": "Paid whether or not the line is still active.",
    "paid_residual": "Paid only if the carrier is still paying us on that line when the month falls due.",
    "active_status": "Paid only while the line is still active with the carrier.",
    "nonzero_residual": "Paid only when the carrier residual on that line is above zero.",
}
GATE_UNKNOWN = "Paid only when the plan's qualifying condition is met in that month."


def month_word(i):
    """1 -> 'Month 1'. The document numbers months rather than naming calendar months, because the
    month a sale falls in is the employee's own sale month, not a fixed calendar month. PURE."""
    return f"Month {int(_f(i)) or 1}"



def _s(v):
    return "" if v is None else str(v).strip()


def _f(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        try:
            return float(_s(v).replace("$", "").replace(",", "").replace("%", ""))
        except (TypeError, ValueError):
            return 0.0


def money(v):
    """$1,234.50 — two decimals, always. Pay documents do not round to whole dollars."""
    return f"${_f(v):,.2f}"


def pct(v):
    """0.175 -> '17.5%'. Trailing zeros trimmed so 0.10 reads '10%', not '10.00%'."""
    n = _f(v) * 100.0
    s = f"{n:,.2f}".rstrip("0").rstrip(".")
    return f"{s or '0'}%"


def _quote(v):
    return f'“{_s(v)}”'


def display_label(v):
    """An admin's rule label, presented. Tenants type them as working shorthand ('accessory', 'twp',
    'edge2'), and a pay document in all-lowercase reads as a draft. Only the FIRST character is raised, and
    only when the label carries no capitals of its own — Title-casing would turn 'VHI' into 'Vhi' and
    'FIOS' into 'Fios', renaming the tenant's own products. PURE."""
    s = _s(v)
    if not s or any(c.isupper() for c in s):
        return s
    return s[0].upper() + s[1:]


# ── ① condition: which sales a rule matches ───────────────────────────────────────────────────────
def describe_condition(rule):
    """One sentence naming exactly which sale lines this rule matches. PURE.

    Mirrors `commission_engine._rule_matches` operator-for-operator: `equals` is exact (case-insensitive),
    `contains` is a SUBSTRING of the whole stored value, `in` is a comma-separated list. Trap ② — do not
    "helpfully" split a `contains` value on its separators; that describes a different, broader rule.
    """
    field = (_s(rule.get("match_field")) or "any").lower()
    op = (_s(rule.get("match_op")) or "equals").lower()
    val = _s(rule.get("match_value"))

    if field == "any":
        return "Every sale line"

    # The synthetic classifiers read as a plain English category rather than a field/value comparison.
    if field == "accessory":
        return ("Any item classified as an accessory" if val.lower() in ("yes", "true", "1")
                else "Any item NOT classified as an accessory")
    if field == "activation_bucket" and op == "equals" and val:
        return f"{val.title()} activations"

    label = FIELD_LABELS.get(field) or field.replace("_", " ").capitalize()
    if not val:
        return f"{label} (no value set)"
    if op == "in":
        opts = [x.strip() for x in val.split(",") if x.strip()]
        if len(opts) == 1:
            return f"{label} is {_quote(opts[0])}"
        return f"{label} is any of: {', '.join(_quote(o) for o in opts)}"
    if op == "contains":
        return f"{label} contains {_quote(val)}"
    return f"{label} is {_quote(val)}"


# ── ② rate: what one match earns ──────────────────────────────────────────────────────────────────
def describe_rate(rule):
    """(rate_text, pays_nothing) for one rule. PURE.

    Trap ① — reads the SAME field `commission_engine._line_payout` reads for that payout_kind: `pct` for
    every pct_* kind, `amount` for flat_per_unit / flat. The unread field is ignored even when populated.

    `pays_nothing` is True when the rate that WILL be read is zero, so the caller can move the rule to the
    "does not pay" section instead of printing "$0.00 per unit" in a pay table.
    """
    kind = (_s(rule.get("payout_kind")) or "flat_per_unit").lower()
    amt, p = _f(rule.get("amount")), _f(rule.get("pct"))
    if kind == "pct_gp":
        return f"{pct(p)} of gross profit", p == 0
    if kind == "pct_price":
        return f"{pct(p)} of the sale price", p == 0
    if kind == "pct_price_over_cost":
        return f"{pct(p)} of the margin (sale price less cost)", p == 0
    if kind == "pct_mrc":
        return f"{pct(p)} of the monthly plan charge", p == 0
    if kind == "flat":
        return f"{money(amt)} bonus", amt == 0
    return money(amt), amt == 0   # flat_per_unit — the frequency column says per what


def describe_frequency(rule, ucfg=None):
    """(frequency_text, footnote_or_None) — HOW OFTEN the rate is paid. PURE.

    Trap ③ — delegates to `plan_pay_gate.resolve_unit_basis`, the resolver the engine itself uses, so the
    document and the payout can never disagree about whether a rule pays per line or per device.
    """
    kind = (_s(rule.get("payout_kind")) or "flat_per_unit").lower()
    if kind == "flat":
        return "Once per pay period", None
    if kind != "flat_per_unit":
        # A %-of-basis rule reads each line's own price/GP/MRC and is never deduped (see resolve_unit_basis).
        return "Each qualifying item", None
    basis, _src = _gate.resolve_unit_basis(rule, ucfg if ucfg is not None else _gate.UNIT_DEFAULTS)
    return BASIS_LABELS.get(basis, BASIS_LABELS["per_line"]), BASIS_FOOTNOTES.get(basis)


def describe_rule_scope(rule):
    """'Applies to' text when a rule is scoped to a store/market/employee (mig 261 ③), else None. PURE.

    Printing this is not optional: an unscoped-looking $10 activation rule that in fact applies only to NY
    is precisely the complaint that created the feature.

    `_gate.rule_scope` is authoritative for WHETHER a rule is scoped, but it returns values run through
    `_canon` (lower-cased, punctuation flattened) for MATCHING. Displaying those would print
    "957 pennsylvania ave" where the admin typed "957 Pennsylvania Ave", so the text is rebuilt from the
    raw column and the resolver is used only for the decision.
    """
    kind, vals = _gate.rule_scope(rule)
    if not kind or not vals:
        return None
    raw = rule.get("applies_scope_value")
    shown = [_s(v) for v in (raw if isinstance(raw, (list, tuple)) else _s(raw).split(",")) if _s(v)]
    return f"{SCOPE_LABELS.get(kind, kind.title())}: {', '.join(shown or vals)}"


# Exclusion rows (mig 261) use a WIDER operator vocabulary than commission rules — `word`, `prefix` and
# `suffix` exist because 'RTR' is a 3-letter token and a plain `contains` would exclude 'CARTRIDGE'.
# Routing them through describe_condition would print 'is "RTR"' for a word-anchored match.
def describe_exclusion_condition(rule):
    """One sentence naming which lines an exclusion row removes from pay. PURE."""
    op = (_s(rule.get("match_op")) or "word").lower()
    field = (_s(rule.get("match_field")) or "").lower()
    val = _s(rule.get("match_value"))
    label = FIELD_LABELS.get(field) or field.replace("_", " ").capitalize()
    if not val:
        return f"{label} (no value set)"
    if op == "word":
        return f"{label} contains the word {_quote(val)}"
    if op == "prefix":
        return f"{label} starts with {_quote(val)}"
    if op == "suffix":
        return f"{label} ends with {_quote(val)}"
    return describe_condition(rule)


# ── ③ who a plan applies to ───────────────────────────────────────────────────────────────────────
def describe_assignments(assignments):
    """{'lines': [...], 'people': [...], 'is_default': bool} for a plan's assignment rows. PURE.

    Grouped by scope in the engine's own precedence order (employee > store > market > default) so the
    document explains the same hierarchy `_resolve_plan_for` applies.
    """
    by_scope = {}
    for a in assignments or []:
        scope = (_s(a.get("scope")) or "default").lower()
        val = _s(a.get("scope_value"))
        by_scope.setdefault(scope, [])
        if val:
            by_scope[scope].append(val)
    lines, people = [], sorted(by_scope.get("employee", []), key=lambda s: s.lower())
    if people:
        lines.append(f"{len(people)} named employee{'s' if len(people) != 1 else ''}")
    for scope in ("store", "market"):
        vals = sorted(by_scope.get(scope, []), key=lambda s: s.lower())
        if vals:
            lines.append(f"{SCOPE_LABELS[scope]}: {', '.join(vals)}")
    is_default = "default" in by_scope
    if is_default:
        lines.append("Everyone not covered by a more specific plan")
    return {"lines": lines, "people": people, "is_default": is_default}


def describe_tiers(plan):
    """{'metric','rows','below'} tier table, or None when the plan does not tier. PURE."""
    tiers = sorted(plan.get("tiers") or [], key=lambda t: _f(t.get("min_count")))
    if not tiers:
        return None
    metric = _s(plan.get("base_tier_metric")) or _s((tiers[0] or {}).get("metric")) or "qualifying units"
    rows = []
    for t in tiers:
        mult = _f(t.get("multiplier"))
        rows.append({
            "label": _s(t.get("label")) or f"{int(_f(t.get('min_count')))}+ {metric}",
            "min_count": int(_f(t.get("min_count"))),
            "multiplier": f"{mult:g}x",
            "effect": ("full rate" if mult == 1 else
                       f"{pct(mult - 1)} more than the base rate" if mult > 1 else
                       f"{pct(1 - mult)} less than the base rate"),
        })
    below = plan.get("tier_below_min_multiplier")
    return {"metric": metric, "rows": rows,
            "below": (f"{_f(below):g}x" if below is not None else None)}


# ── the document ──────────────────────────────────────────────────────────────────────────────────

# ── ⑤ multi-month installments: what the plan pays AFTER the sale ─────────────────────────────────
def describe_installment_month(line):
    """(rate_text, pays_nothing) for ONE installment month. PURE.

    Reads the field the ENGINE reads for that `payout_kind` — `mrc_pct` for `pct_mrc`, `flat_amount`
    for `flat` — the same discipline as `describe_rate` (trap ①). A month configured at zero is
    SHOWN, not dropped: "nothing in month 2" is a fact an employee planning a month needs, and a
    hidden month would make a three-month schedule read as a two-month one.
    """
    kind = (_s(line.get("payout_kind")) or "flat").lower()
    if kind == "pct_mrc":
        p = _f(line.get("mrc_pct"))
        return f"{pct(p)} of the monthly plan charge", p == 0
    # §COMMCALC-91 — a month may pay a share of the commission the SALE ITSELF earned (the 50/50
    # split). Reads `earned_pct`, the field the engine prices it from (trap ①), and an unstated rate
    # reads as paying nothing — which it does, because the engine refuses the month outright.
    if kind == _ple.KIND_PCT_EARNED:
        p = _f(line.get("earned_pct"))
        return f"{pct(p)} of the commission this sale earned", p == 0
    amt = _f(line.get("flat_amount"))
    return money(amt), amt == 0


def _plan_scheds(schedules, plan_id, paying):
    """The raw schedule rows behind the PAYING described schedules of one plan. PURE. A schedule every
    month of which is zero cannot excuse a zero rule — it pays nothing either."""
    ids = {_s(i.get("id")) for i in (paying or [])}
    return [x for x in (schedules or []) if _s(x.get("id")) in ids
            and _s(x.get("plan_id")) == _s(plan_id)]


def describe_installments(schedules, lines_by_schedule, plan_id):
    """Every ACTIVE multi-month schedule attached to ONE plan, as document rows. PURE.

    `schedules`         : commcalc.plan_installment_schedule rows (any org-scoped subset)
    `lines_by_schedule` : {schedule_id: [plan_installment_line rows]}
    `plan_id`           : the plan being described

    An inactive schedule is left out entirely — unlike an inactive PLAN, which is shown and labelled,
    because an employee can be assigned to a paused plan but cannot be "assigned" to a paused
    schedule. A schedule with no line rows is still listed, with its horizon and the warning that no
    month is configured, because the silent alternative is a plan that pays less than the document
    implies with nothing on the page to explain it.
    """
    out = []
    want = _s(plan_id)
    for sch in sorted(schedules or [], key=lambda x: _s(x.get("name")).lower()):
        if not bool(sch.get("is_active", True)):
            continue
        if want and _s(sch.get("plan_id")) != want:
            continue
        n = int(_f(sch.get("num_months")) or 1)
        lines = sorted((lines_by_schedule or {}).get(sch.get("id")) or [],
                       key=lambda x: _f(x.get("month_index")))
        gate_from = int(_f(sch.get("gate_from_month")) or 1)
        gate_mode = (_s(sch.get("gate_mode")) or "none").lower()
        gate_text = GATE_LABELS.get(gate_mode, GATE_UNKNOWN)

        months, every_zero = [], True
        for ln in lines:
            idx = int(_f(ln.get("month_index")) or 1)
            rate, zero = describe_installment_month(ln)
            every_zero = every_zero and zero
            gated = (gate_mode != "none") and (idx >= gate_from)
            months.append({"month": month_word(idx), "month_index": idx, "rate": rate,
                           "pays": not zero,
                           "condition": gate_text if gated else "Paid regardless."})

        # The trigger is described by the SAME matcher vocabulary a rule uses (one home), by handing
        # describe_condition the rule-shaped view of the schedule's trigger_* columns.
        trigger = describe_condition({"match_field": sch.get("trigger_match_field"),
                                      "match_op": sch.get("trigger_match_op"),
                                      "match_value": sch.get("trigger_match_value")})

        warnings = []
        if not months:
            warnings.append("No month is configured on this schedule yet, so it pays nothing today.")
        elif len(months) < n:
            warnings.append(f"This schedule runs for {n} months but only {len(months)} "
                            f"{'is' if len(months) == 1 else 'are'} configured.")
        if months and every_zero:
            warnings.append("Every month on this schedule is currently set to zero.")

        out.append({
            "id": _s(sch.get("id")),
            "name": _s(sch.get("name")) or "Multi-month payment",
            "trigger": trigger,
            "horizon": n,
            "horizon_text": (f"Paid over {n} months, starting the month of the sale"
                             if n != 1 else "Paid in the month of the sale"),
            "months": months,
            "clawback": bool(sch.get("clawback_enabled")),
            "window": _window_text(sch),
            "warnings": warnings,
            "pays": any(m["pays"] for m in months),
        })
    return out


def _match_values(op, val):
    """The set of values a matcher accepts, lowercased. `in` is a comma-separated LIST; `equals` and
    `contains` are ONE value, semicolons and all (trap ②). PURE."""
    v = _s(val).lower()
    if not v:
        return set()
    if (_s(op) or "equals").lower() == "in":
        return {x.strip() for x in v.split(",") if x.strip()}
    return {v}


def trigger_covers(sch, rule):
    """Does this schedule's trigger cover the sale lines THIS rule matches? PURE.

    Used for one thing only: deciding whether a rule that pays $0.00 at the sale is a rule that earns
    nothing, or a rule whose pay arrives over later months. It is deliberately CONSERVATIVE — it
    answers True only for a trigger of `any`, or the same field with an overlapping value set. An
    unproven overlap answers False, so the document says "earns no incentive" rather than promising
    money a schedule may not pay. Over-promising pay is the dangerous direction.
    """
    field = (_s(sch.get("trigger_match_field")) or "any").lower()
    if field == "any":
        return True
    if field != (_s(rule.get("match_field")) or "any").lower():
        return False
    svals = _match_values(sch.get("trigger_match_op"), sch.get("trigger_match_value"))
    rvals = _match_values(rule.get("match_op"), rule.get("match_value"))
    return bool(svals and rvals and (svals & rvals))


def _window_text(sch):
    """The schedule's own effective window, or None when it has no floor and no ceiling. PURE.

    `eligible_sale_periods` OVERRIDES the date window in the engine (mig 201), so it is described
    first and the dates are not also printed — a document that showed both would describe a window
    the engine does not apply."""
    periods = [p for p in (sch.get("eligible_sale_periods") or []) if _s(p)]
    if periods:
        return "Applies to sales in: " + ", ".join(_s(p) for p in periods)
    lo, hi = _s(sch.get("effective_from")), _s(sch.get("effective_to"))
    if lo and hi:
        return f"Applies to sales made between {lo} and {hi}"
    if lo:
        return f"Applies to sales made on or after {lo}"
    if hi:
        return f"Applies to sales made on or before {hi}"
    return None


def build_doc(plans, tenant_name="", gate_cfg=None, exclusions=None, generated_at=None, plan_id=None,
              schedules=None, installment_lines=None, *, as_of):
    """Turn a tenant's plan configuration into the payout-structure DOCUMENT MODEL. PURE — no I/O.

    `plans`      : commission_engine._load_plans() output (plan dicts with nested rules/tiers/assignments)
    `gate_cfg`   : plan_pay_gate.load_gate_config() output; None => the code defaults (which ARE the
                   owner's rule — see mig 260's header), so an unconfigured tenant is described correctly.
    `exclusions` : plan_pay_gate.load_exclusions() output — what NEVER pays, for any plan.
    `plan_id`    : render one plan only (a per-plan handout) instead of the whole book.
    `schedules`  : commcalc.plan_installment_schedule rows for the org (trap ④). Omitted/empty => the
                   document is byte-identical to before for a tenant that configures no schedule.
    `installment_lines` : {schedule_id: [plan_installment_line rows]}, as sale_installment_engine
                   ._load_schedules returns them — this module never reads them itself.
    `as_of`      : REQUIRED keyword — the day this document answers for, as an ISO date (usually the
                   last day of the period being described, which is how `commission_engine.period_as_of`
                   bounds a period). A plan whose date window does not cover it is NOT described as
                   paying; it is reported in `retired_plans` instead. `None` means the caller is not
                   asking a dated question and every plan governs — byte-identically what this document
                   did before 2026-12-14. It has NO DEFAULT on purpose (trap ⑤): the defect this fixes
                   was a caller that could not ask the question, so a caller that has not asked must
                   not be able to answer.

    The model is deliberately literal: every string an employee will read is decided HERE, where it can be
    tested, not in the renderer.
    """
    ucfg = ((gate_cfg or {}).get("unit_basis") or _gate.UNIT_DEFAULTS)
    # "%-d" is a glibc extension — it raises on non-glibc platforms. Built explicitly instead so the
    # document renders the same everywhere it might run.
    _now = datetime.now(timezone.utc)
    when = generated_at or f"{_now.strftime('%B')} {_now.day}, {_now.year}"

    sel = [p for p in (plans or []) if not plan_id or _s(p.get("id")) == _s(plan_id)]
    # ★ TRAP ⑤ — OUTSIDE ITS WINDOW IS NOT "PAYS". A plan whose date window does not cover `as_of` is
    # taken OUT of the book and reported separately. `is_active` is deliberately NOT part of this test:
    # a paused plan is still listed (last, and labelled) because an employee assigned to one has to be
    # able to see why they are earning nothing, and that is a different question from "has this plan's
    # window closed". `plan_governs_date` is the one home; nothing is compared here.
    retired = []
    for p in sel:
        ok, _why = plan_governs_date(p, as_of)
        if ok:
            continue
        starts, ends = _s(p.get("effective_from")) or None, _s(p.get("effective_to")) or None
        retired.append({
            "name": _s(p.get("name")) or "Untitled plan",
            "starts": starts,
            "ends": ends,
            # WHY AN EMPLOYEE IS TOLD, rather than the plan just vanishing: a rep moved off a retired
            # plan still receives that plan's accrued multi-month installments to term (the whole
            # reason it is left switched on), and a plan that has not started yet is about to govern
            # their pay. Both are facts they act on.
            "why": ("Sales made while this plan was in effect are still paid out under it, including "
                    "any months of a multi-month payout that have not fallen due yet."
                    if ends else
                    "This plan has not started yet. Sales from its start date are paid under it."),
        })
    sel = [p for p in sel if plan_governs_date(p, as_of)[0]]
    # Inactive plans are listed last and LABELLED rather than hidden: an employee assigned to a paused plan
    # must be able to see why they are earning nothing.
    sel.sort(key=lambda p: (not bool(p.get("is_active", True)), _s(p.get("name")).lower()))
    retired.sort(key=lambda r: r["name"].lower())

    out_plans, footnotes = [], []
    for p in sel:
        pay_items, no_pay_items, warnings = [], [], []
        for r in sorted(p.get("rules") or [], key=lambda x: (_f(x.get("sort")), _s(x.get("label")))):
            cond = describe_condition(r)
            rate, zero = describe_rate(r)
            freq, note = describe_frequency(r, ucfg)
            what = display_label(r.get("label")) or cond
            scope = describe_rule_scope(r)
            qualifies = bool(r.get("qualifies", True))
            if note and note not in footnotes:
                footnotes.append(note)
            # ★ `rule_id` — WHICH RULE THIS SENTENCE DESCRIBES (2026-12-10, index §COMMCALC-117) ★
            # Carried so a rep's earnings can be laid out AGAINST this declaration, joined on the
            # rule's identity rather than on its label: two rules may share a label, and a renamed
            # rule must keep its money. Display is unaffected — no renderer reads it.
            if not qualifies:
                no_pay_items.append({"rule_id": _s(r.get("id")), "what": what, "condition": cond,
                                     "why": "Tracked for reporting only — does not pay."})
            elif zero:
                # `_rule` rides along only until the installment pass below, which needs the matcher
                # to decide whether this rule's pay arrives later. It is removed before the model is
                # returned, so the document contract is unchanged.
                no_pay_items.append({"rule_id": _s(r.get("id")), "what": what, "condition": cond,
                                     "_rule": r,
                                     "why": "Currently set to zero — earns no incentive."})
            else:
                pay_items.append({"rule_id": _s(r.get("id")), "what": what, "condition": cond,
                                  "rate": rate, "frequency": freq,
                                  "scope": scope, "tiered": bool(r.get("tiered"))})

        installments = describe_installments(schedules, installment_lines, p.get("id"))
        paying_scheds = [i for i in installments if i["pays"]]
        for it in no_pay_items:
            _r = it.pop("_rule", None)
            # Trap ④: a rule that pays nothing AT THE SALE is not a rule that pays nothing, when the
            # same plan pays the SAME sale lines over later months. The sentence changes only where a
            # schedule actually covers that rule's lines; the rule still sits in the "not paid"
            # section, because it genuinely earns nothing on the day.
            if _r is not None and any(trigger_covers(_sch, _r) for _sch in _plan_scheds(
                    schedules, p.get("id"), paying_scheds)):
                it["why"] = ("Earns nothing at the time of sale. This plan pays these sales over "
                             "several months instead — see “Paid over several months” below.")

        applies = describe_assignments(p.get("assignments"))
        tiers = describe_tiers(p)
        if any(i["tiered"] for i in pay_items) and not tiers:
            # A rule flagged tiered with no tier table pays its base rate — say so rather than implying a
            # multiplier the plan cannot apply.
            warnings.append("Some items are marked as tier-scaled, but this plan has no tiers configured, "
                            "so they pay at the base rate shown.")
        if not pay_items and not any(i["pays"] for i in installments):
            warnings.append("This plan has no paying items configured. Anyone assigned to it earns "
                            "$0.00 in plan incentive." if not no_pay_items else
                            "None of this plan's items currently pay.")
        if not applies["lines"]:
            warnings.append("This plan is not assigned to anyone yet.")

        out_plans.append({
            "id": _s(p.get("id")),
            "name": _s(p.get("name")) or "Untitled plan",
            "active": bool(p.get("is_active", True)),
            "applies": applies,
            "pay_items": pay_items,
            "no_pay_items": no_pay_items,
            "tiers": tiers,
            "installments": installments,
            "notes": _s(p.get("notes")) or None,
            "warnings": warnings,
        })

    never = []
    for e in (exclusions or []):
        if not bool(e.get("enabled", True)):
            continue
        never.append({"label": _s(e.get("label")) or _s(e.get("code")),
                      "condition": describe_exclusion_condition(e),
                      "reason": _s(e.get("reason")) or None})

    return {
        "title": "Incentive Payout Structure",
        "tenant": _s(tenant_name),
        "generated_at": when,
        "plans": out_plans,
        "as_of": _s(as_of) or None,
        "retired_plans": retired,
        "never_pays": never,
        "footnotes": footnotes,
        "how_it_works": _how_it_works(out_plans),
    }


def _how_it_works(out_plans):
    """The opening explainer. Built FROM the resolved plans, so it never claims something the tenant's own
    configuration does not do. PURE."""
    bullets = [
        "Incentive is calculated from the sales recorded in the point-of-sale system. Every sale line is "
        "checked against the rules of the plan you are assigned to.",
        "When a line matches a rule, it earns that rule's rate. A single sale can earn from more than one "
        "rule — for example a device and its accessories.",
    ]
    if len(out_plans) > 1:
        bullets.append("More than one plan exists. The plan assigned to you personally takes precedence "
                       "over a plan assigned to your store, then your market, then the company default.")
    if any(p.get("installments") for p in out_plans):
        bullets.append("Some sales are paid over several months rather than all at once. The schedule "
                       "below says how much falls in each month and what has to stay true for it to be "
                       "paid.")
    if any(p["tiers"] for p in out_plans):
        bullets.append("Some plans pay more once you pass a volume tier. The tier you reach applies to the "
                       "items marked as tier-scaled.")
    bullets.append("Returned, voided and refunded sales do not earn incentive. Chargebacks are deducted "
                   "from the payout for the period in which they are applied.")
    return bullets


# ══════════════════════════════════════════════════════════════════════════════════════════════════
# THE SECOND ENGINE — the Boost KPI-tier model (owner directive 2026-10-05)
# ══════════════════════════════════════════════════════════════════════════════════════════════════
# Everything above describes the configurable Commission Plans engine. MetricsPro pays through TWO
# engines, and a tenant on the OTHER one — the Boost KPI-tier model in `calculator.calc_rep_commissions`
# — has no `commission_plan` rows at all (measured live 2026-10-05: org `…0001`, 0 plans), so the
# document above described nothing their employees are paid by and the endpoint 400'd. That is the
# class defect: *the employee payout-structure document knew only one of the two pay engines*.
#
# `build_boost_doc` emits the SAME document model as `build_doc`, so `render_pdf`, `filename_for` and
# the `fmt=json` on-screen preview are reused unchanged — one renderer, one download name, one
# contract. Every rate and every tier threshold is dereferenced from `boost_terms`, the ONE home the
# pay engine itself now reads, so this document cannot print a rate the engine does not pay.
#
# WHAT THIS DOCUMENT DELIBERATELY OMITS: how the rates have MOVED from month to month. The owner's
# directive is explicit — *"keep how the commission has moved as a second module on that page so the
# pdf is not the same, this pdf could also be used to share with employees"*. Rate history is a
# management view; it is served by `GET /commcalc/payout-terms/history` and rendered on the Boost
# Rates page, never inside the handout. A document that is safe to give an employee stays that way by
# containing only the terms in force.

# The three activation buckets the Boost engine pays on, in the order they appear on a payout row.
# `premium` is `line_class.BUCKET_OF`'s activation + port, so its wording is DERIVED from
# `line_class.CLASS_LABELS` rather than written out again here.
def _bucket_labels():
    """Employee-facing wording for the three paying buckets. Dereferences `line_class.CLASS_LABELS`
    (`premium` = activation + port, per `line_class.BUCKET_OF`) so the words an employee reads cannot
    drift from the classes the engine actually counts. PURE."""
    from app.modules.commcalc import line_class as _lc
    cl = _lc.CLASS_LABELS
    return {
        "premium": (f'{cl["activation"]} — a new line on a device '
                    f'({cl["port"].split("(")[0].strip().lower()} counts as one)'),
        "byod": f'{cl["byod"]} — the customer brings their own phone',
        "upgrade": f'{cl["upgrade"]} — an existing line moving to a new device',
    }


# Where a KPI is actually MEASURED decides whether an employee can move it alone. Derived from
# `kpi_failing`'s two feed maps (`grain_of`), never a list written out here — a tenant that defines an
# eighth metric gets the right answer without this module changing.
_GRAIN_WORDS = {"rep": "your own numbers", "store": "your store", None: "entered by your manager"}


def build_boost_doc(cfg, kpi_defs, tenant_name="", period="", generated_at=None, engine_label="",
                    declared_in=""):
    """The Boost KPI-tier engine's configuration as the payout-structure DOCUMENT MODEL. PURE — no I/O.

    `cfg`       : one `commcalc.payout_config` row for the period (dict; `{}` = the house defaults,
                  which ARE what an unconfigured tenant is paid by, so the document is still correct).
    `kpi_defs`  : `kpi_failing.resolve_defs(...)` output — the tenant's OWN registry when it has one,
                  the built-in seven otherwise. The same tuple the pay engine scores against.
    `period`    : the period the config row is for ("October 2026"), printed so nobody reads a stale
                  handout as current.
    `declared_in`: the period whose row these rates were actually DECLARED in (`boost_terms.
                  config_in_force`'s answer). When it is not `period`, the document SAYS the rates were
                  carried forward and from which month — an employee must never read an inherited rate
                  as one declared for the month on the cover (§COMMCALC-109).

    Every number here is read through `boost_terms`, which the pay engine reads too. Nothing is
    recomputed and nothing is rounded for display beyond `money()` / `pct()`.
    """
    from app.modules.commcalc import boost_terms as _bt
    from app.modules.commcalc import kpi_failing as _kpi
    from app.modules.commcalc import kpi_gate as _kg      # the qualification gate's declaration

    G = _bt.resolve_terms(cfg or {})
    targets = _bt.resolve_kpi_targets(cfg or {}, kpi_defs or ())
    labels = _bucket_labels()

    _now = datetime.now(timezone.utc)
    when = generated_at or f"{_now.strftime('%B')} {_now.day}, {_now.year}"

    # ── ① what pays ───────────────────────────────────────────────────────────────────────────────
    # A term whose resolved rate is ZERO is NOT dropped — it moves to `no_pay_items` and is labelled,
    # exactly as `build_doc` treats a zeroed rule. An employee who sells upgrades all month must be
    # able to see that upgrades pay nothing this period, rather than find the line missing.
    pay_items, no_pay_items, warnings, footnotes = [], [], [], []

    # `tiered=False` on every term is deliberate and is NOT "these do not scale". In this engine the
    # tier multiplies the WHOLE subtotal, so per-row "tier-scaled" badges — which exist to tell a plan
    # employee WHICH of their items scale — would imply the others do not. The ladder below says it
    # once, for everything.
    def _term(what, condition, rate_value, rate_text, frequency, scope="", tiered=False):
        item = {"what": what, "condition": condition, "rate": rate_text,
                "frequency": frequency, "scope": scope, "tiered": bool(tiered)}
        if _f(rate_value) == 0.0:
            no_pay_items.append({"what": what, "condition": condition,
                                 "why": "Currently set to zero — earns no incentive."})
        else:
            pay_items.append(item)

    _byod_rate = _f(G["byod_flat"]) + _f(G["byod_extra"])
    _byod_cond = labels["byod"]
    if _f(G["byod_extra"]) != 0.0:
        _byod_cond += (f' — base {money(G["byod_flat"])} plus a '
                       f'{money(G["byod_extra"])} BYOD spiff')
    _term("Premium activation", labels["premium"], G["premium_flat"], money(G["premium_flat"]),
          "Once per transaction")
    _term("BYOD activation", _byod_cond, _byod_rate, money(_byod_rate), "Once per transaction")
    _term("Upgrade", labels["upgrade"], G["upgrade_flat"], money(G["upgrade_flat"]),
          "Once per transaction")
    _term("Accessories",
          "Any sale line classified as an accessory — paid on the selling price, not the profit",
          G["acc_rate"], f'{pct(G["acc_rate"])} of the sale', "Each qualifying item")
    _term("Device set-up fee", "A set-up fee charged on the sale", G["setup_rate"],
          f'{pct(G["setup_rate"])} of the fee', "Each fee collected")
    _term("Trade-in", "A trade-in recorded on the carrier pay detail", G["trade_in_spiff"],
          money(G["trade_in_spiff"]), "Once per trade-in")
    _term("Acima lease", "A transaction tendered to Acima", G["acima_spiff"],
          money(G["acima_spiff"]), "Once per transaction")
    for cs in (G["custom_spiffs"] or []):
        name = display_label((cs or {}).get("name"))
        if not name:
            continue
        _term(f"Spiff: {name}", f"A sale line in the {_quote(name)} category or department",
              (cs or {}).get("rate"), money((cs or {}).get("rate")), "Each qualifying item")

    # ── ② the KPI table — the bar, and who can move it ────────────────────────────────────────────
    kpi_rows = []
    for (k, label, _col, _dflt) in (kpi_defs or ()):
        if k not in targets:
            # No stored target AND no default: the pay engine does not score it, so the document does
            # not print a bar. Saying "target 0" would tell an employee they had already met it.
            continue
        grain = _GRAIN_WORDS.get(_kpi.grain_of(k), _GRAIN_WORDS[None])
        kpi_rows.append({"label": display_label(label), "target": f"{_f(targets[k]):g} or better",
                         "grain": grain})
    if any(r["grain"] == _GRAIN_WORDS["store"] for r in kpi_rows):
        footnotes.append(
            "Some of the measures above are recorded for your whole store rather than for you "
            "individually, so everyone working that store shares them.")
    footnotes.append(
        "A measure that has not been reported for the period is not counted against you: it is left "
        "out of both the score and the total, so you may see a score out of fewer than "
        f"{len(kpi_rows)}.")

    # ── ③ the tier ladder ─────────────────────────────────────────────────────────────────────────
    # Rendered through the SAME `tiers` slot the plan engine uses — `min_count` reads as "N or more",
    # which is exactly how the engine compares `kpis_met`. `heading` renames the section for this
    # engine; `build_doc` omits it and keeps its own wording.
    total_scored = len(kpi_rows)
    tiers = None
    if G["straight"]:
        warnings.append("This period is paid straight-line: the measures above are tracked, but the "
                        "amounts shown are paid in full without a tier multiplier.")
    else:
        tiers = {
            "heading": f"Your tier — how many of the {total_scored} measures you hit",
            "metric": f"measures met (out of {total_scored})",
            "rows": [
                {"label": "Full rate", "min_count": int(G["t100"]), "multiplier": "100%",
                 "effect": "You are paid the full amount earned above."},
                {"label": "Reduced", "min_count": int(G["t75"]), "multiplier": pct(G["t75pct"]),
                 "effect": f'You are paid {pct(G["t75pct"])} of the amount earned above.'},
            ],
            "below": pct(G["t50pct"]),
            # Said once, here, because it is true of every line above — see `_term`'s note on why no
            # row carries a per-item "tier-scaled" badge in this engine.
            "applies_to_all": True,
        }
        if int(G["t100"]) > total_scored > 0:
            warnings.append(
                f'The full rate requires {int(G["t100"])} measures to be met, but only {total_scored} '
                f'are currently measured, so the full rate cannot be reached this period.')

    # ── ③b THE QUALIFICATION GATE — printed because it decides whether ANY of the above is paid ──
    # OWNER DIRECTIVE 2026-12-11 (§COMMCALC-120). The employee-facing document exists so that nobody
    # is paid by terms they were never told; a gate that can take the whole month to nothing and is
    # not in the document is the worst possible omission. Every word below is DERIVED from the same
    # declaration the engine reads (`kpi_gate.policy` over this period's governing config row) and
    # from the tenant's own metric labels — nothing is written out twice, so the document cannot
    # describe a gate that is not in force.
    _gate = _kg.policy(cfg)
    if _gate["enabled"]:
        _labels = {k: display_label(l) for (k, l, _c, _d) in (kpi_defs or ())}
        _unknown = [m["metric_key"] for m in _gate["metrics"] if m["metric_key"] not in targets]
        _named = [(_labels.get(m["metric_key"]) or m["metric_key"])
                  + (f' at {_f(m["threshold"]):g} or better' if m["threshold"] is not None
                     else " at its target above")
                  for m in _gate["metrics"] if m["metric_key"] in targets]
        if not _gate["metrics"] or _unknown:
            warnings.append(
                "A qualification requirement is switched on for this period but is not finished, so "
                "nothing is being withheld: the amounts above are paid on the tier alone. An "
                "administrator has one setting left to complete.")
        else:
            _floor = pct(_gate["floor"]) if _gate["floor"] else "nothing at all"
            footnotes.append(
                "Before any of the amounts above is paid you must reach "
                + "; ".join(_named)
                + ". Reach them all and your tier below is paid as normal. Miss one and the whole "
                  f"month pays {_floor}."
                + (" A measure with no figure reported for you counts as a miss."
                   if _gate["unmeasured"] == _kg.UNMEASURED_BLOCK
                   else " A measure with no figure reported for you is left out of this requirement."))

    if G["acc_target_on"]:
        footnotes.append(
            "An accessory target applies. If your accessory profit for the period is below your share "
            "of your store's target, your tier is capped at "
            f'{pct(G["t75pct"])} even when you meet enough measures for the full rate.')

    applies_line = f"Everyone paid on the {engine_label or 'Boost'} rates" + (
        f" for {period}" if period else "")
    plan = {
        "id": "boost",
        "name": (f"{engine_label or 'Boost'} commission" + (f" — {period}" if period else "")),
        "active": True,
        "applies": {"lines": [applies_line]},
        "pay_items": pay_items,
        "no_pay_items": no_pay_items,
        "tiers": tiers,
        # The Boost engine has no plan_installment_schedule (it has no commission_plan rows at all),
        # so the key is present and EMPTY rather than absent: one document model, one renderer.
        "installments": [],
        "kpis": ({"heading": "What you are measured on",
                  "note": "Each measure is compared with its target for the period. "
                          "How many you meet sets your tier below.",
                  "rows": kpi_rows} if kpi_rows else None),
        "notes": None,
        "warnings": warnings,
    }
    if not pay_items:
        plan["warnings"].insert(0, "No paying items are configured for this period. Anyone paid on "
                                   "these rates earns $0.00.")

    _declared_in = _s(declared_in)
    if _declared_in and _declared_in != (_s(period) or None):
        footnotes.append(f"These rates were last changed in {_declared_in} and still apply. "
                         f"Nothing was declared separately for {_s(period)}.")

    return {
        "title": "Incentive Payout Structure",
        "tenant": _s(tenant_name),
        "generated_at": when,
        "period": _s(period) or None,
        # WHICH MONTH DECLARED THESE RATES (§COMMCALC-109). Equal to `period` for a month with its own
        # row; an earlier month when they were carried forward; None when nothing was ever declared and
        # the house defaults apply.
        "terms_declared_in": _declared_in or None,
        "plans": [plan],
        "never_pays": [
            {"label": "Voided sales", "condition": "A sale marked void in the point-of-sale system",
             "reason": "The sale did not complete."},
            {"label": "Returns", "condition": "A transaction recorded as a return",
             "reason": "The sale was reversed."},
        ],
        "footnotes": footnotes,
        "how_it_works": _boost_how_it_works(G, total_scored),
    }


def _boost_how_it_works(G, total_scored):
    """The opening explainer, built FROM the resolved terms so it never claims something this tenant's
    own configuration does not do. PURE."""
    bullets = [
        "Your incentive is worked out in two steps. First you earn an amount for each thing you sell "
        "— that total is your subtotal. Then your subtotal is multiplied by your tier.",
        "Every activation, accessory, set-up fee, trade-in and lease you write is checked against the "
        "rates below. A single sale can earn from more than one rate — for example a phone and its "
        "accessories.",
    ]
    if not G["straight"]:
        bullets.append(
            f"Your tier comes from how many of the {total_scored} measures you meet for the period. "
            "It is applied to everything you earned, not to one item.")
    bullets.append("Returned, voided and refunded sales do not earn incentive. Chargebacks are "
                   "deducted from the payout for the period in which they are applied.")
    return bullets


# ── PDF rendering ─────────────────────────────────────────────────────────────────────────────────
# Colors are defined once here so the document reads as one system across sections.
_INK = (0.13, 0.16, 0.22)        # body text
_NAVY = (0.11, 0.20, 0.36)       # headers / rules
_MUTED = (0.45, 0.50, 0.58)      # captions
_BAND = (0.94, 0.96, 0.98)       # zebra + callout fill
_WARN = (0.72, 0.42, 0.05)       # advisory text


def render_pdf(doc):
    """Render the document model to PDF bytes. reportlab is imported lazily (notify/render.py pattern)."""
    from io import BytesIO
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_RIGHT
    from reportlab.lib.pagesizes import LETTER
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.units import inch
    from reportlab.platypus import (SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle,
                                    HRFlowable)

    def C(rgb):
        return colors.Color(*rgb)

    def esc(v):
        """reportlab Paragraph parses mini-markup — a product name with & or < would crash the render or
        silently eat text. Same escaping notify/render.py learned to apply (harness_export_xss_upload)."""
        return (_s(v).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))

    buf = BytesIO()
    margin = 0.75 * inch
    page_w, page_h = LETTER
    avail = page_w - 2 * margin

    ss = getSampleStyleSheet()
    st_title = ParagraphStyle("t", parent=ss["Title"], fontName="Helvetica-Bold", fontSize=22,
                              textColor=C(_NAVY), alignment=0, spaceAfter=2, leading=26)
    st_tenant = ParagraphStyle("tn", parent=ss["Normal"], fontName="Helvetica-Bold", fontSize=12,
                               textColor=C(_INK), spaceAfter=1, leading=15)
    st_meta = ParagraphStyle("m", parent=ss["Normal"], fontSize=8.5, textColor=C(_MUTED), leading=12)
    st_h2 = ParagraphStyle("h2", parent=ss["Heading2"], fontName="Helvetica-Bold", fontSize=13,
                           textColor=C(_NAVY), spaceBefore=14, spaceAfter=5, leading=16)
    st_h3 = ParagraphStyle("h3", parent=ss["Normal"], fontName="Helvetica-Bold", fontSize=9.5,
                           textColor=C(_INK), spaceBefore=8, spaceAfter=3, leading=12)
    st_body = ParagraphStyle("b", parent=ss["Normal"], fontSize=9.5, textColor=C(_INK), leading=13.5,
                             spaceAfter=4)
    st_bullet = ParagraphStyle("bu", parent=st_body, leftIndent=12, bulletIndent=2, spaceAfter=3)
    st_cap = ParagraphStyle("c", parent=ss["Normal"], fontSize=8.5, textColor=C(_MUTED), leading=11.5,
                            spaceAfter=3)
    st_warn = ParagraphStyle("w", parent=st_cap, textColor=C(_WARN))
    st_cell = ParagraphStyle("cl", parent=ss["Normal"], fontSize=8.8, textColor=C(_INK), leading=11.5)
    st_cell_b = ParagraphStyle("clb", parent=st_cell, fontName="Helvetica-Bold")
    st_cell_r = ParagraphStyle("clr", parent=st_cell, alignment=TA_RIGHT, fontName="Helvetica-Bold")
    st_head = ParagraphStyle("hd", parent=ss["Normal"], fontSize=8, fontName="Helvetica-Bold",
                             textColor=colors.white, leading=10)
    st_head_r = ParagraphStyle("hdr", parent=st_head, alignment=TA_RIGHT)
    # The plan-identity band that rides on top of each rate table and repeats across page breaks.
    st_band_title = ParagraphStyle("bt", parent=ss["Normal"], fontSize=12.5, fontName="Helvetica-Bold",
                                   textColor=colors.white, leading=15)
    st_band_sub = ParagraphStyle("bs", parent=ss["Normal"], fontSize=8, textColor=C((0.72, 0.79, 0.88)),
                                 leading=11)

    title = _s(doc.get("title")) or "Incentive Payout Structure"
    tenant = _s(doc.get("tenant"))

    def on_page(canvas, _doc):
        """Footer: page numbers + the standing caveat that this describes configuration, not an amount owed."""
        canvas.saveState()
        canvas.setFont("Helvetica", 7.5)
        canvas.setFillColor(C(_MUTED))
        canvas.drawString(margin, margin * 0.55,
                          f"{tenant + ' — ' if tenant else ''}{title}")
        canvas.drawRightString(page_w - margin, margin * 0.55, f"Page {canvas.getPageNumber()}")
        canvas.restoreState()

    pdf = SimpleDocTemplate(buf, pagesize=LETTER, leftMargin=margin, rightMargin=margin,
                            topMargin=margin, bottomMargin=margin * 0.9,
                            title=f"{title}{' — ' + tenant if tenant else ''}",
                            author=tenant or "MetricsPro", subject=title)

    story = []
    # ── masthead ──
    if tenant:
        story.append(Paragraph(esc(tenant), st_tenant))
    story.append(Paragraph(esc(title), st_title))
    _per = _s(doc.get("period"))
    story.append(Paragraph(
        (f"Pay period {esc(_per)} &nbsp;·&nbsp; " if _per else "")
        + f"Effective as configured on {esc(doc.get('generated_at'))}", st_meta))
    story.append(Spacer(1, 6))
    story.append(HRFlowable(width="100%", thickness=1.6, color=C(_NAVY), spaceAfter=10))

    story.append(Paragraph("How your incentive works", st_h2))
    for b in doc.get("how_it_works") or []:
        story.append(Paragraph(esc(b), st_bullet, bulletText="•"))

    def table(data, widths, aligns=None, header_rows=1):
        """`header_rows` header lines are painted navy and REPEAT on every page the table spans."""
        h = header_rows
        t = Table(data, colWidths=widths, repeatRows=h, hAlign="LEFT")
        style = [
            ("BACKGROUND", (0, 0), (-1, h - 1), C(_NAVY)),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ("LEFTPADDING", (0, 0), (-1, -1), 7),
            ("RIGHTPADDING", (0, 0), (-1, -1), 7),
            ("ROWBACKGROUNDS", (0, h), (-1, -1), [colors.white, C(_BAND)]),
            ("LINEBELOW", (0, h - 1), (-1, -2), 0.4, colors.Color(0.86, 0.88, 0.91)),
        ]
        t.setStyle(TableStyle(style + (aligns or [])))
        return t

    for plan in doc.get("plans") or []:
        title_txt = esc(plan["name"]) + ("" if plan["active"] else "  (not active)")
        applies = plan["applies"]["lines"]
        applies_txt = ("Applies to: " + esc(", ".join(applies))) if applies else ""

        if plan["pay_items"]:
            # The plan's NAME and who it applies to are the table's first two header rows, and all three
            # header rows repeat (repeatRows=3). A long plan may therefore split across pages without ever
            # leaving rates standing under no plan name — which reads as the WRONG plan's rates — and
            # without forcing a half-empty page to keep the block whole.
            rows = [
                [Paragraph(title_txt, st_band_title), "", "", ""],
                [Paragraph(applies_txt, st_band_sub), "", "", ""],
                [Paragraph("What pays", st_head), Paragraph("When it applies", st_head),
                 Paragraph("Rate", st_head_r), Paragraph("How often", st_head)],
            ]
            for it in plan["pay_items"]:
                cond = esc(it["condition"])
                if it["scope"]:
                    cond += f"<br/><font size=7.5 color='#6b7280'>Only for {esc(it['scope'])}</font>"
                rate = esc(it["rate"]) + ("<br/><font size=7 color='#6b7280'>tier-scaled</font>"
                                          if it["tiered"] else "")
                rows.append([Paragraph(esc(it["what"]), st_cell_b), Paragraph(cond, st_cell),
                             Paragraph(rate, st_cell_r), Paragraph(esc(it["frequency"]), st_cell)])
            story.append(Spacer(1, 12))
            story.append(table(
                rows, [avail * 0.21, avail * 0.37, avail * 0.20, avail * 0.22],
                [("ALIGN", (2, 0), (2, -1), "RIGHT"),
                 ("SPAN", (0, 0), (-1, 0)), ("SPAN", (0, 1), (-1, 1)),
                 ("BACKGROUND", (0, 0), (-1, 1), C(_NAVY)),
                 ("TOPPADDING", (0, 1), (-1, 1), 0), ("BOTTOMPADDING", (0, 0), (-1, 0), 1)],
                header_rows=3))
        else:
            story.append(Paragraph(title_txt, st_h2))
            if applies_txt:
                story.append(Paragraph(applies_txt, st_cap))

        # The KPI table (the Boost engine's "what you are measured on"). Plan documents carry no
        # `kpis` key, so this renders for them exactly as before: not at all.
        kp = plan.get("kpis")
        if kp:
            story.append(Paragraph(esc(kp.get("heading") or "What you are measured on"), st_h3))
            if kp.get("note"):
                story.append(Paragraph(esc(kp["note"]), st_cap))
            rows = [[Paragraph("Measure", st_head), Paragraph("Target", st_head),
                     Paragraph("Measured on", st_head)]]
            for r in kp["rows"]:
                rows.append([Paragraph(esc(r["label"]), st_cell_b), Paragraph(esc(r["target"]), st_cell),
                             Paragraph(esc(r["grain"]), st_cell)])
            story.append(table(rows, [avail * 0.38, avail * 0.27, avail * 0.35]))

        if plan["tiers"]:
            # `heading` lets an engine name its own ladder ("Your tier — how many of the 7 measures
            # you hit"); the plan engine omits it and keeps the volume-tier wording it always had.
            story.append(Paragraph(
                esc(plan["tiers"].get("heading")
                    or f"Volume tiers — based on {plan['tiers']['metric']}"), st_h3))
            rows = [[Paragraph("Tier", st_head), Paragraph("Reach", st_head),
                     Paragraph("Multiplier", st_head_r), Paragraph("Effect", st_head)]]
            for t in plan["tiers"]["rows"]:
                rows.append([Paragraph(esc(t["label"]), st_cell_b),
                             Paragraph(f"{t['min_count']} or more", st_cell),
                             Paragraph(esc(t["multiplier"]), st_cell_r),
                             Paragraph(esc(t["effect"]), st_cell)])
            story.append(table(rows, [avail * 0.28, avail * 0.22, avail * 0.18, avail * 0.32],
                               [("ALIGN", (2, 0), (2, -1), "RIGHT")]))
            if plan["tiers"]["below"]:
                _what = ("everything you earned above pays"
                         if plan["tiers"].get("applies_to_all") else "tier-scaled items pay")
                story.append(Paragraph(f"Below the first tier, {_what} "
                                       f"{esc(plan['tiers']['below'])} of the base rate.", st_cap))

        # Multi-month schedules (trap ④). A plan document with no schedule carries an empty list, so
        # this renders for it exactly as before: not at all.
        for ins in plan.get("installments") or []:
            story.append(Paragraph("Paid over several months — " + esc(ins["name"]), st_h3))
            _lead = esc(ins["trigger"]) + ". " + esc(ins["horizon_text"]) + "."
            if ins.get("window"):
                _lead += " " + esc(ins["window"]) + "."
            story.append(Paragraph(_lead, st_cap))
            if ins["months"]:
                rows = [[Paragraph("When", st_head), Paragraph("Amount", st_head_r),
                         Paragraph("What has to be true", st_head)]]
                for m in ins["months"]:
                    rows.append([Paragraph(esc(m["month"]), st_cell_b),
                                 Paragraph(esc(m["rate"]), st_cell_r),
                                 Paragraph(esc(m["condition"]), st_cell)])
                story.append(table(rows, [avail * 0.18, avail * 0.22, avail * 0.60],
                                   [("ALIGN", (1, 0), (1, -1), "RIGHT")]))
            if ins["clawback"]:
                story.append(Paragraph("If the line is cancelled, an amount already paid on it can be "
                                       "taken back.", st_cap))
            for w in ins["warnings"]:
                story.append(Paragraph(esc(w), st_warn))

        # OWNER INSTRUCTION 2026-12-09: the employee-facing document does not carry a section
        # listing what the plan does NOT pay. `plan["no_pay_items"]` is still BUILT — the API, the
        # Plans screen and the "none of this plan's items currently pay" warning all read it, and
        # `harness_payout_structure.py` §K3 fails the build if the model is deleted to clear this
        # section. Only the page stopped printing it.

        if plan["notes"]:
            story.append(Paragraph(esc(plan["notes"]), st_cap))
        for w in plan["warnings"]:
            story.append(Paragraph(esc(w), st_warn))

    # ★ TRAP ⑤ — the plans NOT in effect on this date. Reported rather than hidden, because a rep moved
    # off a retired plan still receives its accrued multi-month installments to term, and that is a fact
    # they act on. It is deliberately NOT a plan section: no rates are restated, so it cannot be read as
    # a second structure paying them.
    if doc.get("retired_plans"):
        story.append(Paragraph("Plans not in effect on this date", st_h2))
        story.append(Paragraph(
            "These plans do not pay on sales made now. They are listed so you can see what happened to "
            "pay you were already earning.", st_cap))
        rows = [[Paragraph("Plan", st_head), Paragraph("In effect", st_head),
                 Paragraph("What this means for you", st_head)]]
        for r in doc["retired_plans"]:
            if r.get("ends"):
                window = f"Ended {esc(r['ends'])}"
            elif r.get("starts"):
                window = f"Starts {esc(r['starts'])}"
            else:
                window = "—"
            rows.append([Paragraph(esc(r["name"]), st_cell_b), Paragraph(window, st_cell),
                         Paragraph(esc(r.get("why") or "—"), st_cell)])
        story.append(table(rows, [avail * 0.26, avail * 0.18, avail * 0.56]))

    if doc.get("never_pays"):
        story.append(Paragraph("What never earns incentive", st_h2))
        story.append(Paragraph("These apply to every plan, regardless of the rules above.", st_cap))
        rows = [[Paragraph("Excluded", st_head), Paragraph("When it applies", st_head),
                 Paragraph("Reason", st_head)]]
        for e in doc["never_pays"]:
            rows.append([Paragraph(esc(e["label"]), st_cell_b), Paragraph(esc(e["condition"]), st_cell),
                         Paragraph(esc(e["reason"] or "—"), st_cell)])
        story.append(table(rows, [avail * 0.24, avail * 0.44, avail * 0.32]))

    if doc.get("footnotes"):
        story.append(Paragraph("Notes", st_h2))
        for n in doc["footnotes"]:
            story.append(Paragraph(esc(n), st_bullet, bulletText="•"))

    story.append(Spacer(1, 10))
    story.append(HRFlowable(width="100%", thickness=0.6, color=colors.Color(0.8, 0.83, 0.87),
                            spaceAfter=6))
    story.append(Paragraph(
        "This document describes the incentive structure as configured on the date shown. It is not a "
        "statement of earnings and does not create an entitlement to any amount. Your own earnings for a "
        "period are shown on your individual incentive statement.", st_cap))

    pdf.build(story, onFirstPage=on_page, onLaterPages=on_page)
    return buf.getvalue()


def filename_for(doc):
    """A stable, readable download name: tenant + document + date."""
    parts = [p for p in [_s(doc.get("tenant")), "payout-structure", _s(doc.get("generated_at"))] if p]
    slug = "-".join(parts).lower()
    keep = [c if (c.isalnum() or c == "-") else "-" for c in slug]
    out = "".join(keep)
    while "--" in out:
        out = out.replace("--", "-")
    return (out.strip("-") or "payout-structure") + ".pdf"
