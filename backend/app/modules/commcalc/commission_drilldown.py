"""Read-only 'how was this commission calculated' drill-down assembly (migration-free).

The owner needs to SEE why a per-rep number is what it is (or why it is $0) for tenants that pay from
TWO engines (Commission Plan + sale-triggered multi-month). This module ASSEMBLES an explanation. It is
strictly READ-ONLY: it writes nothing, changes no payout number, and never touches the live POST
/calculate path.

Every number is sourced from the SINGLE point of truth for that number — it never re-implements matching
or the paid gate, it only NARRATES them:
  • plan component  → commission_engine.preview(detail=True), whose per-rep resolution comes from
                      commission_engine._resolve_plan_for(explain=True) (the same fn the live calc uses).
  • multi-month     → sale_installment_engine.compute_sale_installments (the authoritative paid/held
                      ledger). The finer hold REASON is derived by re-reading the SAME raw_mi row via the
                      engine's own pure helpers (_mi_index/_match_mi) — a read, not a second gate.
  • MA cross-ref    → commcalc.raw_ma_commission (mig 083) by IMEI. For Total/MA-fed carriers the paid
                      gate matches raw_mi (ePay) while residuals arrive in the MA file, so this surfaces
                      "the MA file shows this line paid" next to a held installment — a diagnostic, NOT a
                      change to what pays.

Multi-tenant: org_id is passed through on EVERY read (caller supplies it from the query param). Degrades
to safe empties on any missing table / unapplied migration — never raises.
"""
import re

from app.modules.commcalc.calculator import safe_float
# ONE shared voided token set for pay + display (owner 2026-07-25) — see gp_report.VOID_TOKENS.
from app.modules.commcalc.gp_report import is_voided as _is_voided
from app.modules.commcalc.commission_engine import _norm_mdn, _canon_person
from app.modules.commcalc import pay_data_quality as _pdq


def _tok(s):
    """The name's word-set — one fact with one home: `core.person_identity.tokens` (§CORE-08)."""
    from app.modules.core import person_identity as _person_identity
    return _person_identity.tokens(s)


def _name_match(a, b):
    """rep-name match: canon-equal, else token subset either way (mirrors the commission-drill matcher)."""
    if _canon_person(a) == _canon_person(b):
        return True
    ta, tb = _tok(a), _tok(b)
    return bool(ta and tb) and (ta <= tb or tb <= ta)


# ── installment hold-reason narration (reuses the engine's pure gate helpers; never a second gate) ──
def _installment_reason(led_row, mi_row, stored=False):
    """(code, human text) for ONE ledger row's gate decision. led_row is the authoritative ledger row
    from compute_sale_installments; mi_row is the raw_mi row the engine's _match_mi found for the pay
    period (or None). This only NARRATES the ledger's own paid/held verdict — it computes no money.

    The held-reason is selected to match the ACTUAL gate criterion for the row's gate_mode:
      active_status    → criterion is Active           → line_inactive
      nonzero_residual → criterion is residual > 0      → residual_not_received (inactivity is NOT the
                          criterion in this mode, so we never label it line_inactive here)
      paid_residual    → criterion is Active AND resid  → line_inactive first, else residual_not_received

    `stored=True` marks a row read back from the PERSISTED sale_installment_ledger (device story). That
    table omits gate_kind (mig 201), so an activation-gated month-1 hold is indistinguishable from a
    dealer-not-paid hold when no raw_mi row matched — narrate it with REDUCED CONFIDENCE and point to the
    rep-explain view (which recomputes live and DOES carry gate_kind) for the precise reason. A proper
    `gate_kind` ledger column is the later fix (200-band; see handoff)."""
    status = str(led_row.get("status") or "").strip()
    gate_kind = str(led_row.get("gate_kind") or "").strip().lower()
    gate_mode = str(led_row.get("gate_mode") or "").strip().lower()
    if status == "paid":
        if gate_kind == "activation_payment":
            return "paid", "Month 1 paid: a first-month payment was collected at activation (activation-payment gate)."
        if gate_mode == "none":
            return "paid", "Paid: this schedule's gate is OFF (pure calendar) for this month."
        if led_row.get("matched_mi_period"):
            return "paid", "Paid: the line is active and receiving residual in the pay period (raw_mi matched)."
        return "paid", "Paid (ungated month)."
    # ── held ──
    if gate_kind == "activation_payment":   # only LIVE rows carry this (persisted ledger omits it)
        return ("activation_payment_missing",
                "Held: no qualifying first-month payment line was found on the activation transaction "
                "(month 1 is gated on the sale's own payment).")
    if mi_row is None:
        if stored:
            return ("held_stored",
                    "Held (stored ledger row): no matching raw_mi row and gate provenance is unavailable "
                    "for a persisted row — this could be dealer-not-paid OR no first-month payment. Open "
                    "this rep in Commission Explain for the precise, live reason.")
        return ("no_mi_match",
                "Held — dealer not shown paid on this line: no matching raw_mi residual row for this "
                "MDN/IMEI in the pay period. NOTE: for Total / MA-fed carriers residuals arrive in the MA "
                "file, not raw_mi — check the MA cross-reference below for this device.")
    active = str(mi_row.get("subscriber_status") or "").strip().lower().startswith("activ")
    resid = safe_float(mi_row.get("actual_mi_payout")) + safe_float(mi_row.get("actual_atu_payout"))
    if gate_mode == "active_status":
        return ("line_inactive",
                f"Held: gate 'active_status' — raw_mi row found but subscriber_status="
                f"'{mi_row.get('subscriber_status') or ''}' is not Active.")
    if gate_mode == "nonzero_residual":
        return ("residual_not_received",
                "Held: gate 'nonzero_residual' — raw_mi row found but no residual (MI+ATU) received for "
                "the pay period (Active status is not the criterion in this mode).")
    # paid_residual (default): Active AND residual > 0
    if not active:
        return ("line_inactive",
                f"Held: raw_mi row found but subscriber_status='{mi_row.get('subscriber_status') or ''}' "
                f"is not Active.")
    if resid <= 0:
        return ("residual_not_received",
                "Held: raw_mi row found and Active, but no residual (MI+ATU) has been received yet for "
                "the pay period.")
    return "withheld", "Held: gate not met."


# ── DISPLAY-ONLY data-quality annotation (owner report 2026-07-31) ─────────────────────────────────
# A %-of-GP payout is only as good as the GP it is paid on, and `commcalc.raw_sales` has NO cost
# column — cost is IMPLIED (ext_price - gp). When the POS catalog carries cost == retail the GP is $0
# and the payout is $0 by arithmetic; when cost is negative the GP (and the payout) inflate. Separately,
# `commission_rule.pct` is a FRACTION (0.10 = 10%) with no clamp on save, so a rate typed as a whole
# percent pays 100x. Both are INPUT problems the drill-down could not previously show, which is what
# made the accessory payouts look "inconsistent".
#
# EVERYTHING BELOW IS PRESENTATION. It computes no money, mutates nothing the preview returned (the
# annotated rules are NEW dicts), and is never imported by the calculate path.
def _annotate_plan_component(pc, cfg):
    """A COPY of the plan component with per-line `cost_flags`, per-rule `rate_flags`, and a
    `data_quality` roll-up. Returns `pc` unchanged when there is nothing to annotate."""
    if not isinstance(pc, dict) or not pc.get("rules"):
        return pc
    rules_out, flagged, n_lines, n_suspect = [], [], 0, 0
    rate_issues = []
    for rb in pc.get("rules") or []:
        kind = str(rb.get("payout_kind") or "").strip().lower()
        rf = _pdq.rate_flags(kind, rb.get("pct"), cfg)
        r2 = dict(rb)
        if rf:
            r2["rate_flags"] = rf
            r2["rate_flag_labels"] = [_pdq.RATE_FLAG_LABELS.get(c, c) for c in rf]
            rate_issues.append({"rule_id": rb.get("rule_id"), "label": rb.get("label"),
                                "payout_kind": kind, "pct": rb.get("pct"), "flags": rf,
                                "labels": r2["rate_flag_labels"]})
        if rb.get("lines"):
            # `implied_cost` is attached to EVERY matched line (raw_sales has no cost column and the
            # reader always wants it), but a line is only JUDGED when the rule's basis is actually
            # derived from cost — flagging a flat-per-unit line's GP would be noise, not honesty.
            judged = kind in _pdq.COST_BASED_KINDS
            lines_out = []
            for ln in rb.get("lines") or []:
                l2 = dict(ln)
                fl = _pdq.line_flags(ln.get("ext_price"), ln.get("gp"), cfg) if judged else []
                l2["implied_cost"] = _pdq.derived_cost(ln.get("ext_price"), ln.get("gp"))
                n_lines += 1 if judged else 0
                if fl:
                    n_suspect += 1
                    l2["cost_flags"] = fl
                    l2["cost_flag_labels"] = [_pdq.FLAG_LABELS.get(c, c) for c in fl]
                    flagged.append({"flags": fl, "ext_price": ln.get("ext_price"),
                                    "gp": ln.get("gp"), "amount": ln.get("amount")})
                lines_out.append(l2)
            r2["lines"] = lines_out
        rules_out.append(r2)
    out = dict(pc)
    out["rules"] = rules_out
    out["data_quality"] = {
        "enabled": bool(cfg.get("enabled", True)),
        "checked_lines": n_lines, "suspect_lines": n_suspect,
        "by_flag": _pdq.summarize(flagged),
        "rate_issues": rate_issues,
        "note": ("The monthly sales upload carries no cost column — a line's cost is implied as price minus GP. "
                 "Flagged lines are a SOURCE-DATA finding, not a calculation change: nothing here "
                 "alters what was paid."),
    }
    return out


def _installment_zero_note(row):
    """Plain-language reason a PAID multi-month installment still came out at $0, or None.

    The engine already reports this in its own `warnings` (type `mrc_unresolved`), but that list never
    reached the drill-down — so a %-of-MRC month with no identifiable rate-plan line rendered as a bare
    'Paid ... $0.00'. Read-only narration of the ledger row the engine produced."""
    kind = str(row.get("payout_kind") or "").strip().lower()
    amt = safe_float(row.get("amount"))
    if str(row.get("status") or "") != "paid" or amt > 0:
        return None
    if kind == "pct_mrc":
        if safe_float(row.get("mrc_at_pay")) <= 0:
            return ("Paid, but $0: this month pays a PERCENTAGE OF THE MONTHLY RATE PLAN and no "
                    "rate-plan line could be identified on this activation, so the MRC resolved to "
                    "$0.00. Fixed-wireless / home-internet and similar activations often carry the "
                    "plan inside the device line's own description, with no separate airtime line. "
                    "Map the plan's wording under Plan Installments -> MRC mapping (or add it to the "
                    "rate-plan line matcher) and the percentage will have something to pay on.")
        return ("Paid, but $0: this month pays a percentage of the monthly rate plan and the "
                "schedule's percentage for this month is 0.")
    if kind in ("flat", "flat_per_unit"):
        return ("Paid, but $0: this month's amount on the installment schedule is $0.00. Set it under "
                "Plan Installments -> the schedule's month rows.")
    return None


def _mi_ref(mi_row):
    """Identifying fields of the matched raw_mi row (or None) for the drill-down."""
    if not mi_row:
        return None
    return {
        "phone_number": mi_row.get("phone_number") or mi_row.get("mdn"),
        "subscriber_id": mi_row.get("subscriber_id"),
        "device_serial": mi_row.get("device_serial"),
        "subscriber_status": mi_row.get("subscriber_status"),
        "mi_payout": safe_float(mi_row.get("actual_mi_payout")),
        "atu_payout": safe_float(mi_row.get("actual_atu_payout")),
        "period": mi_row.get("period"),
    }


# ── MA cross-reference (mig 083 raw_ma_commission) — "the MA file says paid" ─────────────────────────
def _ma_norm(v):
    """Sign-normalize a raw_ma_commission money amount to a POSITIVE 'paid to dealer' figure. Payouts are
    stored NEGATIVE in this table (mig 083; e.g. spiff_m2=-48.75, rebate=-529.0), so we NEGATE — the SAME
    convention whatif._normalize_amount uses for MA money. A genuinely positive value (a charge/clawback)
    correctly normalizes to negative, so real clawbacks still read as negative — we just never show a
    routine payout as if it were a clawback."""
    return round(-safe_float(v), 2)


def _ma_rows_for_imei(client, org_id, imei):
    """raw_ma_commission rows for an IMEI (the MA-file reference the owner needs). A single IMEI can have
    MULTIPLE rows per period (base + adjustment) — all are returned. Each row carries the raw signed
    values AND sign-normalized 'paid' figures (payouts read positive). Empty on any error / unapplied
    mig 083. `line_status` is often NULL in real data — nonzero spiff/rebate is the payment evidence,
    never NULL-status."""
    imei_raw = str(imei or "").strip()
    imei_n = _norm_mdn(imei)
    keys = sorted({k for k in (imei_raw, imei_n) if k})
    if not keys:
        return []
    try:
        rows = (client.schema("commcalc").table("raw_ma_commission").select(
            "id,period,period_month,period_year,tx_date,carrier_name,activation_order,merchant_account_id,"
            "imei,sim,ban,activation_type,activation_type2,mrc_net_discount,rebate,line_status,user_name,"
            "spiff_m1,spiff_m2,spiff_m3,spiff_m4,spiff_m5,spiff_m6")
            .eq("org_id", org_id).in_("imei", keys).limit(200).execute().data) or []
    except Exception:
        return []
    out = []
    for r in rows:
        spiffs = {f"m{i}": safe_float(r.get(f"spiff_m{i}")) for i in range(1, 7)}         # raw signed
        spiffs_paid = {f"m{i}": _ma_norm(r.get(f"spiff_m{i}")) for i in range(1, 7)}       # normalized +
        out.append({
            "id": r.get("id"), "period": r.get("period"), "tx_date": str(r.get("tx_date") or "")[:10],
            "carrier_name": r.get("carrier_name"), "activation_order": r.get("activation_order"),
            "merchant_account_id": r.get("merchant_account_id"), "imei": r.get("imei"),
            "sim": r.get("sim"), "ban": r.get("ban"), "line_status": r.get("line_status"),
            "activation_type": r.get("activation_type"), "activation_type2": r.get("activation_type2"),
            "mrc_net_discount": safe_float(r.get("mrc_net_discount")),
            "rebate": safe_float(r.get("rebate")), "rebate_paid": _ma_norm(r.get("rebate")),
            "user_name": r.get("user_name"),
            "spiffs": spiffs, "spiffs_paid": spiffs_paid,
            "spiff_total": round(sum(spiffs.values()), 2),
            "spiff_total_paid": round(sum(spiffs_paid.values()), 2),
        })
    return out


def _ma_says_paid(ma_rows):
    """The MA file shows this device paid if ANY matched row carries a non-zero M1–M6 spiff OR rebate.
    Magnitude only — sign-agnostic. line_status is NOT used (it is NULL in real data; nonzero
    spiff/rebate is the actual payment evidence)."""
    for m in ma_rows:
        if (m.get("spiff_total") or 0) != 0 or (m.get("rebate") or 0) != 0:
            return True
    return False


# ── sale-line reads (device story + enrichment) ──────────────────────────────────────────────────
_SALE_COLS = ("trans_id,trans_date,period,store,salesperson,department,category,product_desc,"
              "contract_type,tender_type,ext_price,gp,mdn,serial_1,voided,trans_type")


def _sale_lines_by_imei(client, org_id, imei):
    """Every sale LINE for an IMEI (raw_sales, falling back to the daily feed). Read-only, org-scoped."""
    imei_raw = str(imei or "").strip()
    imei_n = _norm_mdn(imei)
    keys = sorted({k for k in (imei_raw, imei_n) if k})
    if not keys:
        return []

    def _q(table):
        try:
            return (client.schema("commcalc").table(table).select(_SALE_COLS)
                    .eq("org_id", org_id).in_("serial_1", keys).limit(500).execute().data) or []
        except Exception:
            return []
    rows = _q("raw_sales") or _q("daily_sales_feed")
    out = []
    for r in rows:
        out.append({
            "trans_id": r.get("trans_id"), "date": str(r.get("trans_date") or "")[:10],
            "period": r.get("period"), "store": r.get("store"), "salesperson": r.get("salesperson"),
            "product": r.get("product_desc"), "contract_type": r.get("contract_type"),
            "department": r.get("department"), "category": r.get("category"),
            "ext_price": round(safe_float(r.get("ext_price")), 2), "gp": round(safe_float(r.get("gp")), 2),
            "mdn": r.get("mdn"), "imei": r.get("serial_1"),
            # SHARED token set (owner 2026-07-25) — the label must agree with what the engine skipped.
            "voided": _is_voided(r.get("voided")),
            "returned": str(r.get("trans_type") or "").strip() == "Return",
        })
    return out


def _sale_line_index(client, org_id, periods, ce):
    """{(period, norm_serial): line, (period, norm_mdn): line} for enriching installment devices with the
    original sale line's product/contract/price/gp. One read per involved sale_period."""
    idx = {}
    for per in {p for p in periods if p}:
        try:
            rows = ce._read_sales(client, org_id, per)
        except Exception:
            rows = []
        for r in rows:
            ser, mdn = _norm_mdn(r.get("serial_1")), _norm_mdn(r.get("mdn"))
            rec = {"product_desc": r.get("product_desc"), "contract_type": r.get("contract_type"),
                   "ext_price": safe_float(r.get("ext_price")), "gp": safe_float(r.get("gp"))}
            if ser:
                idx.setdefault((per, ser), rec)
            if mdn:
                idx.setdefault((per, mdn), rec)
    return idx


# ── main: per-rep explanation ─────────────────────────────────────────────────────────────────────
def _as_declared(client, org_id, period, pc):
    """This rep's figures laid out in the DECLARATION'S order and words, or None. READ-ONLY.

    The declaration is `payout_structure.build_doc` over THIS rep's own plan — the same pure builder
    that renders the handout, asked for one plan (`plan_id=`), so the statement and the handout print
    one set of strings rather than two descriptions of one rule. The join and the reconciliation live
    in `earnings_as_declared`; nothing is described or priced here.

    Returns None when the rep has no plan (there is no declaration to lay anything out against),
    which keeps the key absent rather than empty for a rep this cannot answer for.
    """
    from app.modules.commcalc import commission_engine as ce
    from app.modules.commcalc import earnings_as_declared as _ead
    from app.modules.commcalc import payout_structure as _ps
    from app.modules.commcalc import plan_pay_gate as _pg

    plan_id = (pc or {}).get("plan_id")
    if not plan_id:
        return None
    plans, ready = ce._load_plans(client, org_id)
    if not ready or not plans:
        return None
    try:
        gate_cfg = _pg.load_gate_config(client, org_id)
    except Exception:
        gate_cfg = None          # the code defaults ARE the house rule (mig 260), so this is honest
    # ★ THE DECLARATION IS DATED TOO (payout_structure trap ⑤, index §COMMCALC-113). This statement is
    # about ONE PERIOD, so the declaration it lays the rep's figures against is the one in force for that
    # period — not the one in force today. Without this, a November statement would be laid out against a
    # plan that only started in December, or a retired plan would read as still paying. `period_as_of` is
    # the one home and returns None for a period naming no month, which restores the undated layout.
    doc = _ps.build_doc(plans, gate_cfg=gate_cfg, plan_id=plan_id,
                        as_of=ce.period_as_of(period)[0])
    declared = next((p for p in (doc.get("plans") or []) if str(p.get("id")) == str(plan_id)), None)
    if declared is None:
        return None
    return _ead.lay_out(
        declared, pc.get("rules"),
        tier_multiplier=pc.get("tier_multiplier"),
        setup_fee=safe_float(pc.get("setup_fee_comm")),
        engine_total=pc.get("total_payout"))


def explain_rep(client, org_id, period, rep, carrier_mode="plan", identity_map=None):
    """Full 'how was this commission calculated' for ONE rep + period. READ-ONLY.

    identity_map (optional) is the deterministic POS->roster name bridge the money path threads
    (name_map + rep_aliases). Passing it makes the plan resolution AND the no-plan diagnosis match what
    pay does; None keeps this drill-down bridge-blind (byte-identical to before)."""
    from app.modules.commcalc import commission_engine as ce, sale_installment_engine as sie
    from app.modules.commcalc.installment_engine import _read_mi

    out = {"period": period, "rep": rep, "carrier_mode": carrier_mode,
           "plan_component": None, "multimonth_component": None,
           "reconciliation": None, "zero_explanation": [], "note": None}
    # Data-quality thresholds are per-tenant config (mig 255) and degrade to code defaults.
    _dq_cfg = _pdq.load_cost_config(client, org_id)

    # 1. PLAN COMPONENT — one row from the single-source preview (detail mode carries the assignment
    #    narration + per-rule matched lines).
    plan_row = None
    try:
        pv = ce.preview(client, org_id, period, detail=True, only_rep=rep, identity_map=identity_map)
        rows = pv.get("by_rep") or []
        # prefer the exact canon match if only_rep's token-subset matched more than one rep
        plan_row = (next((r for r in rows if _canon_person(r.get("rep")) == _canon_person(rep)), None)
                    or (rows[0] if rows else None))
        if not pv.get("ready"):
            out["note"] = pv.get("note")
    except Exception as e:
        out["note"] = f"plan preview error: {e}"

    if plan_row:
        out["plan_component"] = {
            "plan_name": plan_row.get("plan_name"), "plan_id": plan_row.get("plan_id"),
            "assignment": plan_row.get("assignment"), "considered": plan_row.get("considered"),
            "rules": plan_row.get("rules"), "base_payout": plan_row.get("base_payout"),
            "tiered_payout": plan_row.get("tiered_payout"), "tier_multiplier": plan_row.get("tier_multiplier"),
            "base_tier_metric": plan_row.get("base_tier_metric"), "tiers": plan_row.get("tiers"),
            "qualifying_units": plan_row.get("qualifying_units"), "total_payout": plan_row.get("total_payout"),
            "store": plan_row.get("store"), "market": plan_row.get("market"), "has_sale_lines": True,
        }
        out["plan_component"] = _annotate_plan_component(out["plan_component"], _dq_cfg)
        # ★ THE REP'S EARNINGS LAID OUT AS THE PLAN DECLARES THEM (owner 2026-12-09, §COMMCALC-117) ★
        # Attached HERE, on the one drill-down every per-rep surface already reads, so the screen and
        # the PDF statement cannot disagree about the layout: one producer, two consumers. Isolated
        # and graceful — any failure leaves today's shape (no `as_declared` key) untouched, because a
        # presentation block must never be able to cost a rep their breakdown.
        try:
            out["plan_component"]["as_declared"] = _as_declared(
                client, org_id, period, out["plan_component"])
        except Exception as _ade:
            out["note"] = (out.get("note") or "") + f" (as_declared unavailable: {_ade})"
        # PLAN ATTACHED BUT $0 — per-rule 'why' diagnosis. When the plan pays $0 (or EVERY rule matched
        # zero lines), attach the engine's own coverage plan_warnings for this plan + a per-0-match-rule
        # field distribution over this rep's lines. Isolated + graceful: any failure leaves today's shape
        # (no `zero_diagnosis` key) and the `_zero_reasons` strings untouched. READ-ONLY.
        try:
            _pc = out["plan_component"]
            _rules = _pc.get("rules") or []
            _all_zero = bool(_rules) and all(not (r.get("matched_lines") or 0) for r in _rules)
            if safe_float(_pc.get("total_payout")) == 0 or _all_zero:
                _zd = _zero_diagnosis(client, org_id, period, rep, ce, _pc, identity_map)
                if _zd:
                    _pc["zero_diagnosis"] = _zd
        except Exception as _zde:
            out["note"] = (out.get("note") or "") + f" (zero_diagnosis unavailable: {_zde})"
    else:
        out["plan_component"] = _no_plan_narration(client, org_id, period, rep, ce,
                                                   identity_map=identity_map)
        # SELF-DIAGNOSIS: when no plan attached, attach the SAME per-rep `_unassigned_diagnosis` the
        # coverage endpoint builds (name_bridge / assignment_near_miss / store_bridge / conclusion),
        # threaded with identity_map so it matches the money path. Isolated + graceful: any failure
        # leaves today's shape (no `diagnosis` key) untouched.
        try:
            diag = _rep_no_plan_diagnosis(client, org_id, period, rep, ce, identity_map)
            if diag:
                out["plan_component"]["diagnosis"] = diag
        except Exception as _de:
            out["note"] = (out.get("note") or "") + f" (diagnosis unavailable: {_de})"

    # 2. MULTI-MONTH COMPONENT — authoritative ledger from the sale-installment engine, per device.
    try:
        sr = sie.compute_sale_installments(client, org_id, period, persist=False)
    except Exception as e:
        sr = {"ledger": [], "totals": {}, "schedules": 0, "note": f"installment error: {e}"}
    ledger = sr.get("ledger") or []
    rep_led = [r for r in ledger if _name_match(r.get("epay_salesperson"), rep)]
    # a HELD ledger row stores amount=0 (nothing paid); the engine's WITHHELD flag carries the would-be
    # amount, so surface it as `withheld_amount` (what is being held back), keyed by device.
    withheld_by_dev = {}
    for f in (sr.get("flags") or []):
        if f.get("source") == "commission_rebate_tracking":
            k = _norm_mdn(f.get("imei")) or _norm_mdn(f.get("mdn"))
            if k:
                withheld_by_dev[k] = safe_float(f.get("amount"))

    try:
        mi_idx = sie._mi_index(_read_mi(client, org_id, period))
    except Exception:
        mi_idx = {"mdn": {}, "serial": {}}
    sale_idx = _sale_line_index(client, org_id, {r.get("sale_period") for r in rep_led}, ce)

    devices = {}
    for r in rep_led:
        ser_n, mdn_n = _norm_mdn(r.get("serial_1")), _norm_mdn(r.get("mdn"))
        key = ser_n or mdn_n or str(r.get("trans_id") or "")
        d = devices.get(key)
        if not d:
            d = devices[key] = {"imei": r.get("serial_1"), "mdn": r.get("mdn"),
                                "trans_id": r.get("trans_id"), "sale_period": r.get("sale_period"),
                                "product": None, "contract_type": None, "installments": []}
            sl = (sale_idx.get((r.get("sale_period"), ser_n))
                  or sale_idx.get((r.get("sale_period"), mdn_n)))
            if sl:
                d["product"] = sl.get("product_desc"); d["contract_type"] = sl.get("contract_type")
                d["ext_price"] = round(safe_float(sl.get("ext_price")), 2)
                d["gp"] = round(safe_float(sl.get("gp")), 2)
            # ONE CONSISTENT LABEL (owner 2026-07-27): the engine resolves BOTH halves of the activation
            # (device line + rate-plan line), so the card no longer shows "whichever line the serial/MDN
            # index happened to hit first" — that is what made some rows show the phone and others the
            # rate plan. Falls back to the sale-line lookup when the engine did not supply one.
            d["device_product"] = r.get("device_product") or None
            d["plan_product"] = r.get("plan_product") or None
            d["device_category"] = r.get("device_category") or None
            d["label"] = (r.get("display_label")
                          or sie.installment_label(d.get("device_product") or d.get("product"),
                                                   d.get("plan_product"), None) or d.get("product"))
        mi_row = sie._match_mi({"mdn": r.get("mdn"), "serial_1": r.get("serial_1")}, mi_idx)
        code, text = _installment_reason(r, mi_row)
        paid = str(r.get("status") or "") == "paid"
        wa = 0.0 if paid else withheld_by_dev.get(ser_n, withheld_by_dev.get(mdn_n))  # None if unknown
        d["installments"].append({
            "label": (r.get("display_label")
                      or sie.installment_label(r.get("device_product"), r.get("plan_product"),
                                               r.get("mrc_at_pay"))),
            "device_product": r.get("device_product"), "plan_product": r.get("plan_product"),
            "device_category": r.get("device_category"),
            "month_index": r.get("month_index"), "pay_period": r.get("pay_period"),
            "sale_period": r.get("sale_period"), "amount": safe_float(r.get("amount")),
            "withheld_amount": wa,
            "status": r.get("status"), "paid": bool(r.get("paid_gate_met")),
            "gate_mode": r.get("gate_mode"), "hold_reason": code, "hold_detail": text,
            "mrc_at_pay": r.get("mrc_at_pay"), "mrc_source": r.get("mrc_source"),
            "payout_kind": r.get("payout_kind"), "mi_ref": _mi_ref(mi_row),
            "zero_note": _installment_zero_note(r),
            # mig 258 (owner 2026-08-01) — EXPECTED beside EARNED, purely additive. `expected_amount`
            # is what this month WOULD pay; `amount` above remains the only figure that is money and
            # the only one any total reads. `promoted` says a human moved it across, and who.
            "expected_amount": safe_float(r.get("expected_amount")),
            "expected_in_window": bool(r.get("expected_in_window")),
            "promoted": str(r.get("status") or "") == "paid_manual_promote",
            "promoted_by": r.get("promoted_by"), "promoted_at": r.get("promoted_at"),
            "promote_reason": r.get("promote_reason"),
            "promote_stale": bool(r.get("promote_stale")),
        })

    for d in devices.values():
        d["installments"].sort(key=lambda x: (x.get("month_index") or 0))
        d["ma_matches"] = _ma_rows_for_imei(client, org_id, d.get("imei"))
        d["ma_says_paid"] = _ma_says_paid(d["ma_matches"])
        d["held_but_ma_paid"] = d["ma_says_paid"] and any(i["status"] != "paid" for i in d["installments"])

    out["multimonth_component"] = {
        "devices": sorted(devices.values(),
                          key=lambda x: -sum((i.get("amount") or 0) for i in x["installments"])),
        "totals": {"paid": sum(1 for r in rep_led if r.get("status") == "paid"),
                   "withheld": sum(1 for r in rep_led if r.get("status") != "paid"),
                   "amount": round(sum(safe_float(r.get("amount")) for r in rep_led), 2)},
        "schedules": sr.get("schedules"), "note": sr.get("note"),
        # The engine ALREADY reports why a chain resolved to $0 (mrc_unresolved / mrc_ambiguous /
        # category_unknown ...). Those warnings never reached this page, so a $0 month looked
        # unexplained. Only this rep's warnings, capped — read-only passthrough.
        "warnings": [w for w in (sr.get("warnings") or [])
                     if not w.get("rep") or _name_match(w.get("rep"), rep)][:40],
        "category_guard": sr.get("category_guard"),
    }

    out["zero_explanation"] = _zero_reasons(period, rep, carrier_mode, out)
    out["reconciliation"] = _reconcile(client, org_id, period, rep, ce)
    attach_line_identity(client, org_id, out)
    return out


_TXN_CHUNK = 200


def _sale_customers(client, org_id, tids):
    """{trans_id: customer} for the sales behind a drill-down's plan lines — THE sale-customer rule
    (`inventory_sold_recon.sale_customer`: the sale line's customer, else its invoice header) over the two tables
    the inventory integrity report reads for the same fact (`raw_sales.customer`, `raw_sales_invoice.customer`).
    READ-ONLY, org-scoped, only `trans_id` + `customer` are selected (no other customer field is ever touched).
    Any failure degrades to {} — the line simply shows no name."""
    from app.modules.commcalc import inventory_sold_recon as _isr
    tids = sorted({str(t).strip() for t in (tids or []) if str(t or "").strip()})
    if not tids:
        return {}
    sale_rows, inv = [], {}
    for i in range(0, len(tids), _TXN_CHUNK):
        chunk = tids[i:i + _TXN_CHUNK]
        try:
            sale_rows += (client.schema("commcalc").table("raw_sales").select("trans_id,customer")
                          .eq("org_id", org_id).in_("trans_id", chunk).limit(20000).execute().data) or []
        except Exception:
            pass
        try:
            for r in (client.schema("commcalc").table("raw_sales_invoice").select("trans_id,customer")
                      .eq("org_id", org_id).in_("trans_id", chunk).limit(5000).execute().data) or []:
                t = str(r.get("trans_id") or "").strip()
                if t and str(r.get("customer") or "").strip():
                    inv.setdefault(t, str(r["customer"]).strip())
        except Exception:
            pass
    return _isr.invoice_customer_map(sale_rows, inv)


def attach_line_identity(client, org_id, explain):
    """Stamp every plan line with WHO and WHICH LINE (owner 2026-09-26: "on paid row show the action / upgrade
    with the details of the phone number and customer name"): `phone` (THE phone rule via
    `payout_audience.line_phone`) and `customer` (`_sale_customers`). One place, inside THE drill-down producer, so
    the explain endpoint, the statement and the statement batch all carry it. Additive; never raises. Index §6j."""
    from app.modules.commcalc import payout_audience as _pa
    try:
        pc = (explain or {}).get("plan_component") or {}
        tids = [ln.get("trans_id") for rb in pc.get("rules") or [] for ln in rb.get("lines") or []]
        _pa.stamp_line_identity(explain, _sale_customers(client, org_id, tids) if tids else {})
    except Exception as e:
        print(f"WARN line identity skipped: {e}")
    return explain


def _no_plan_narration(client, org_id, period, rep, ce, identity_map=None):
    """Rep produced no plan row → explain: no sale lines, or lines present but no assignment matched
    (with the nearest-miss list straight from _resolve_plan_for(explain=True)). identity_map (optional)
    is threaded into the resolver so a name-bridged rep's plan is resolved exactly as the money path."""
    plans, ready = ce._load_plans(client, org_id)
    store_market = ce._read_store_market(client, org_id)
    role_by_rep = ce._read_employee_roles(client, org_id)
    store, has_lines = "", False
    try:
        for r in ce._read_sales(client, org_id, period):
            if _name_match(r.get("salesperson"), rep):
                has_lines = True
                store = str(r.get("store") or "").strip()
                break
    except Exception:
        pass
    market = store_market.get(store.lower()) or store_market.get(store.split(" ")[0].lower(), "")
    rep_role = role_by_rep.get(_canon_person(rep))
    # THE SAME PERIOD THE PAYOUT ASKED ABOUT (one home `resolve_plan_for_period`, index
    # §COMMCALC-113 extended 2026-12-10). This narration explains to an admin why a rep was paid
    # nothing; answering it undated made it narrate a RETIRED plan as the rep's plan, so the
    # explanation contradicted the very run it was explaining.
    res = ce.resolve_plan_for_period(rep, store, market, plans, period, rep_role=rep_role,
                                    explain=True, identity_map=identity_map)
    return {"plan_name": (res.get("winner") or {}).get("plan_name"), "plan_id": None,
            "assignment": res.get("winner"), "considered": res.get("considered"), "rules": [],
            # explicit zeros/1.0 so the UI's "Subtotal … × tier … =" clause never renders blank
            "base_payout": 0.0, "tiered_payout": 0.0, "tier_multiplier": 1.0, "qualifying_units": 0,
            "base_tier_metric": "none", "tiers": [], "total_payout": 0.0,
            "store": store, "market": market, "rep_role": rep_role,
            "has_sale_lines": has_lines, "plans_configured": len(plans), "ready": ready}


# ── "plan attached but $0 — why" per-rule diagnosis (read/display only) ─────────────────────────────
# A plan can resolve to a rep and still pay $0 because its rules match ZERO of the rep's sale lines —
# e.g. an activation rule keyed on `contract_type` while the rep's Total lines carry a BLANK
# contract_type, or an accessory rule on category spellings the lines don't have. The engine ALREADY
# computes the explanation as coverage `plan_warnings` (commission_engine._coverage_block:
# ct_rules_vs_blank_ct / accessory_rule_classifies_nothing / plan_without_rules), but that only runs
# under coverage=True and never reached the drill-down for an ATTACHED rep. This surfaces it. It changes
# NO payout number and NEVER rewrites a rule — a blind re-key could pay the wrong lines. Diagnosis only.
_SYNTHETIC_MATCH_FIELDS = {"accessory", "activation_bucket", "any"}


def _field_distribution(lines, field):
    """Distribution of a rule's `match_field` across THIS rep's own sale lines (raw_sales dicts). PURE.

    `blank_pct` is the share of the rep's lines whose value for the field is blank (the root cause of a
    contract_type-keyed rule matching nothing); `top_values` are up to 5 most-common non-blank values so
    the operator sees what the lines DO carry. A synthetic/computed match_field (accessory /
    activation_bucket / any) is classified by the pay path, not a raw sale column, so a blank-vs-present
    breakdown does not apply — it is flagged `computed_field` instead. Counting only; computes no money."""
    f = str(field or "").strip().lower()
    total = len(lines)
    if not f or f in _SYNTHETIC_MATCH_FIELDS:
        return {"total": total, "computed_field": True,
                "note": (f"'{field or 'any'}' is a computed/synthetic field (the pay path classifies it "
                         f"per line), not a raw sale column, so a blank-vs-present breakdown does not "
                         f"apply here.")}
    blank, counts = 0, {}
    for ln in lines:
        v = str(ln.get(f, "") or "").strip()
        if not v:
            blank += 1
        else:
            counts[v] = counts.get(v, 0) + 1
    top = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:5]
    return {"total": total, "blank": blank,
            "blank_pct": round(100.0 * blank / total, 1) if total else 0.0,
            "top_values": [{"value": v, "count": c} for v, c in top]}


def _zero_diagnosis(client, org_id, period, rep, ce, plan_component, identity_map=None):
    """The operator-actionable 'plan attached but $0 — why' object for ONE rep whose attached plan's
    rules matched no sale line. READ-ONLY; returns None on any failure or when there is nothing to say.

    Two sources, both authoritative (never a second matching implementation):
      • warnings — the attached plan's entries from the engine's OWN coverage pass `plan_warnings`
        (ct_rules_vs_blank_ct / accessory_rule_classifies_nothing / plan_without_rules), run restricted
        to this rep and threaded with identity_map so it matches the money path.
      • rules   — for each 0-match rule (from the detail preview already fetched) its
        {label, match_field, match_op, match_value, matched_lines} plus a `field_distribution` computed
        HERE over this rep's own un-voided/non-return sale lines, so the number shown (e.g. contract_type
        blank on 77%) is this rep's reality, not a fleet aggregate."""
    plan_name = (plan_component or {}).get("plan_name")
    pn = str(plan_name or "").strip().lower()
    # 1. engine coverage warnings for THIS plan (carry the engine's own remediation text)
    warnings = []
    try:
        pv = ce.preview(client, org_id, period, coverage=True, only_rep=rep, identity_map=identity_map)
        cov = pv.get("coverage") or {}
        warnings = [w for w in (cov.get("plan_warnings") or [])
                    if str(w.get("plan") or "").strip().lower() == pn]
    except Exception:
        warnings = []
    # 2. this rep's own sale lines (same un-voided / non-return gate the pay path applies)
    rep_lines = []
    try:
        for r in ce._read_sales(client, org_id, period):
            if _is_voided(r.get("voided")) or str(r.get("trans_type") or "").strip() == "Return":
                continue
            if _name_match(r.get("salesperson"), rep):
                rep_lines.append(r)
    except Exception:
        rep_lines = []
    # 3. per 0-match rule: identity + this rep's field distribution
    rules_out = []
    for rb in (plan_component.get("rules") or []):
        if rb.get("matched_lines"):
            continue
        rules_out.append({
            "label": rb.get("label"), "match_field": rb.get("match_field"),
            "match_op": rb.get("match_op"), "match_value": rb.get("match_value"),
            "matched_lines": rb.get("matched_lines") or 0,
            "field_distribution": _field_distribution(rep_lines, rb.get("match_field")),
        })
    if not warnings and not rules_out:
        return None
    return {"warnings": warnings, "rules": rules_out, "rep_lines_total": len(rep_lines)}


def _rep_no_plan_diagnosis(client, org_id, period, rep, ce, identity_map=None):
    """The operator-actionable 'why no plan attached' object for ONE rep — the SAME
    `_unassigned_diagnosis` (name_bridge / assignment_near_miss / store_bridge / conclusion) the
    coverage endpoint surfaces, sourced by running the money engine's own coverage pass restricted to
    this rep and threaded with identity_map so it matches the money path. READ-ONLY; returns None when
    the rep is not in the unassigned list (e.g. a bridge now attaches a plan) or coverage isn't ready."""
    pv = ce.preview(client, org_id, period, coverage=True, only_rep=rep, identity_map=identity_map)
    cov = pv.get("coverage") or {}
    for r in (cov.get("unassigned_reps") or []):
        if _name_match(r.get("rep"), rep):
            return r.get("diagnosis")
    return None


def _zero_reasons(period, rep, carrier_mode, out):
    """Plain-language list of WHY the rep is at $0 (or partly). Never empty for a $0 rep."""
    reasons = []
    if carrier_mode == "boost":
        reasons.append("This org runs the BOOST engine (carrier mode = boost): rep pay is the Boost "
                       "KPI-tier calc, not Commission Plans or sale-triggered installments. The plan / "
                       "multi-month components below apply to non-Boost (Total/Luxelink) carriers only.")
    pc = out.get("plan_component") or {}
    mm = out.get("multimonth_component") or {}
    plan_total = safe_float(pc.get("total_payout"))
    mm_total = safe_float((mm.get("totals") or {}).get("amount"))

    if not pc.get("plan_name"):
        if pc.get("has_sale_lines") is False:
            reasons.append(f"No sale lines found for '{rep}' in {period}. Commission-Plan pay is computed "
                           f"from sale LINES, so with no sales there is no plan pay (check the rep's name "
                           f"spelling / that the month's sales file was uploaded).")
        elif not pc.get("plans_configured"):
            reasons.append("No commission plans are configured for this org — configure one on Commission Plans.")
        else:
            misses = [c for c in (pc.get("considered") or []) if not c.get("matched")]
            names = sorted({f"{c.get('plan_name')} [{c.get('scope')}={c.get('scope_value')}]"
                            for c in misses if c.get('scope') != 'default'})
            reasons.append("No Commission-Plan assignment matched this rep → $0 on the plan component. "
                           + (f"Nearest (non-matching) assignments: {', '.join(names[:8])}."
                              if names else "No employee/role/store/market assignments are configured."))
    elif plan_total == 0:
        unmatched = [r for r in (pc.get("rules") or []) if not r.get("matched_lines")]
        if unmatched:
            why = "; ".join(f"rule '{r.get('label')}' expects {r.get('match_field')} "
                            f"{r.get('match_op')} '{r.get('match_value')}'" for r in unmatched[:6])
            reasons.append(f"Plan '{pc.get('plan_name')}' attached but no rule matched any sale line: {why}.")

    tot = (mm.get("totals") or {})
    if tot.get("withheld") and mm_total == 0:
        reasons.append(f"{tot['withheld']} multi-month installment(s) were HELD this period and none paid "
                       f"— see each device's hold reason below (dealer-not-paid / line inactive / residual "
                       f"not received / no first-month payment).")
    return reasons


def _reconcile(client, org_id, period, rep, ce):
    """The rep's last-calc rep_commissions component columns, so the drill-down can be checked against
    what actually paid. Read-only; None if no row / column missing."""
    try:
        rc = (client.schema("commcalc").table("rep_commissions")
              .select("epay_salesperson,storeops_name,plan_comm,installment_comm_sale,"
                      "residual_installment_comm,total_payout")
              .eq("org_id", org_id).in_("period", ce._pvariants(period)).limit(5000).execute().data) or []
    except Exception:
        return None
    for r in rc:
        if _name_match(r.get("storeops_name"), rep) or _name_match(r.get("epay_salesperson"), rep):
            return {"plan_comm": safe_float(r.get("plan_comm")),
                    "installment_comm_sale": safe_float(r.get("installment_comm_sale")),
                    "residual_installment_comm": safe_float(r.get("residual_installment_comm")),
                    "total_payout": safe_float(r.get("total_payout")),
                    "source": "rep_commissions (last Run Calculation)"}
    return None


# ── main: per-device story (IMEI search) ────────────────────────────────────────────────────────
def device_story(client, org_id, imei, period=None):
    """Full commission story for one IMEI across reps/periods: sale line(s), plan pay, installments +
    gate reasons, MA-file matches, rebate. READ-ONLY."""
    from app.modules.commcalc import commission_engine as ce, sale_installment_engine as sie
    from app.modules.commcalc.installment_engine import _read_mi

    imei_n = _norm_mdn(imei)
    out = {"imei": imei, "period": period, "sale_lines": [], "plan_pay": [],
           "installments": [], "ma_matches": [], "ma_says_paid": False, "rebate_total": 0.0, "note": None}

    out["sale_lines"] = _sale_lines_by_imei(client, org_id, imei)

    # installments — the persisted ledger holds every past pay_period in one read; if a live `period`
    # is requested we merge that period's live compute (in case the calc hasn't been re-run for it).
    led = []
    try:
        led = (client.schema("commcalc").table("sale_installment_ledger").select("*")
               .eq("org_id", org_id).eq("serial_1", imei_n).order("pay_period").limit(500).execute().data) or []
    except Exception:
        led = []
    for r in led:
        r["_provenance"] = "stored"   # persisted ledger rows omit gate_kind → reduced-confidence reason
    live_withheld = {}   # {device key -> would-be $} for the live period's held rows (from its flags)
    if period:
        try:
            live = sie.compute_sale_installments(client, org_id, period, persist=False)
            have = {(str(x.get("pay_period")), int(x.get("month_index") or 0)) for x in led}
            for r in (live.get("ledger") or []):
                if _norm_mdn(r.get("serial_1")) == imei_n and \
                   (str(r.get("pay_period")), int(r.get("month_index") or 0)) not in have:
                    r["_provenance"] = "live"   # live compute carries gate_kind → precise reason
                    led.append(r)
            for f in (live.get("flags") or []):
                if f.get("source") == "commission_rebate_tracking":
                    k = _norm_mdn(f.get("imei")) or _norm_mdn(f.get("mdn"))
                    if k:
                        live_withheld[k] = safe_float(f.get("amount"))
        except Exception:
            pass

    mi_cache = {}

    def _mi_for(pp):
        if pp not in mi_cache:
            try:
                mi_cache[pp] = sie._mi_index(_read_mi(client, org_id, pp))
            except Exception:
                mi_cache[pp] = {"mdn": {}, "serial": {}}
        return mi_cache[pp]

    # ONE CONSISTENT LABEL for stored rows too (owner 2026-07-27). The persisted ledger carries no
    # display columns on purpose (money columns only), so derive device + rate plan from the sale lines
    # already read for this IMEI: the device line is the one carrying the serial, the rate-plan line is
    # the one that identifies as a plan and carries no device serial.
    _dev_p = next((s.get("product") for s in (out["sale_lines"] or []) if s.get("imei")), None)
    _plan_p = None
    try:
        _pm = sie._norm_plan_matcher(sie.DEFAULT_PLAN_LINE_MATCHER)
        _plan_p = next((s.get("product") for s in (out["sale_lines"] or [])
                        if not s.get("imei")
                        and sie._line_is_plan_line({"product_desc": s.get("product"),
                                                    "department": s.get("department"),
                                                    "category": s.get("category")}, _pm)), None)
    except Exception:
        _plan_p = None

    inst = []
    for r in led:
        mi_row = sie._match_mi({"mdn": r.get("mdn"), "serial_1": r.get("serial_1")}, _mi_for(r.get("pay_period")))
        code, text = _installment_reason(r, mi_row, stored=(r.get("_provenance") == "stored"))
        paid = str(r.get("status") or "") == "paid"
        wk = _norm_mdn(r.get("serial_1")) or _norm_mdn(r.get("mdn"))
        # withheld_amount: 0.0 when paid; the would-be $ when known (live period); None when unknown
        # (a stored row from a period we didn't live-recompute). Same None-means-unknown convention as
        # explain_rep, so the frontend renders "—" for unknown and "$0.00" only for a genuine zero.
        inst.append({"label": (r.get("display_label")
                               or sie.installment_label(r.get("device_product") or _dev_p,
                                                        r.get("plan_product") or _plan_p,
                                                        r.get("mrc_at_pay"))),
                     "device_product": r.get("device_product") or _dev_p,
                     "plan_product": r.get("plan_product") or _plan_p,
                     "device_category": r.get("device_category"),
                     "month_index": r.get("month_index"), "pay_period": r.get("pay_period"),
                     "sale_period": r.get("sale_period"), "amount": safe_float(r.get("amount")),
                     "withheld_amount": (0.0 if paid else live_withheld.get(wk)),
                     "status": r.get("status"), "paid": bool(r.get("paid_gate_met")),
                     "gate_mode": r.get("gate_mode"), "hold_reason": code, "hold_detail": text,
                     "mrc_at_pay": r.get("mrc_at_pay"), "mrc_source": r.get("mrc_source"),
                     "payout_kind": r.get("payout_kind"), "rep": r.get("epay_salesperson"),
                     "zero_note": _installment_zero_note(r),
                     "mi_ref": _mi_ref(mi_row)})
    inst.sort(key=lambda x: (str(x.get("pay_period")), x.get("month_index") or 0))
    out["installments"] = inst

    # MA cross-reference (multiple rows per period possible; amounts sign-normalized to 'paid')
    out["ma_matches"] = _ma_rows_for_imei(client, org_id, imei)
    out["ma_says_paid"] = _ma_says_paid(out["ma_matches"])
    out["rebate_total"] = round(sum(safe_float(m.get("rebate_paid")) for m in out["ma_matches"]), 2)
    out["ma_spiff_total"] = round(sum(safe_float(m.get("spiff_total_paid")) for m in out["ma_matches"]), 2)

    # plan pay attributable to this device — replay the single-source preview per (rep, sale period).
    plan_pay, seen = [], set()
    for s in out["sale_lines"]:
        rep, per = s.get("salesperson"), s.get("period")
        if not rep or not per or (str(rep), str(per)) in seen:
            continue
        seen.add((str(rep), str(per)))
        try:
            pv = ce.preview(client, org_id, per, detail=True, only_rep=rep)
        except Exception:
            continue
        for row in (pv.get("by_rep") or []):
            for rule in (row.get("rules") or []):
                for ln in (rule.get("lines") or []):
                    if _norm_mdn(ln.get("imei")) == imei_n:
                        plan_pay.append({"period": per, "rep": row.get("rep"), "plan_name": row.get("plan_name"),
                                         "rule": rule.get("label"), "payout_kind": rule.get("payout_kind"),
                                         "amount": ln.get("amount"), "product": ln.get("product"),
                                         "contract_type": ln.get("contract_type"), "gp": ln.get("gp"),
                                         "ext_price": ln.get("ext_price")})
    out["plan_pay"] = plan_pay
    if not out["sale_lines"] and not inst and not out["ma_matches"]:
        out["note"] = f"No sale line, installment, or MA-file row found for IMEI '{imei}' in this org."
    return out
