import re
from datetime import date
from dateutil.relativedelta import relativedelta
from app.core.database import get_supabase
# THE one home for "is this non-payment a claim, and what is it worth" (§COMMCALC-22). The
# carrier-statement recon dereferences the same module, so the two writers that fill
# `discrepancy_results` can never disagree about an unpriced claim again.
from app.modules.commcalc import carrier_claim_value as ccv
# THE one home for "what should the carrier pay us" (§COMMCALC-127) — expected commission, keyed per
# org x carrier x product x payment component x effective date. This engine RESOLVES through it and
# keeps no candidate filter of its own; `harness_carrier_expected_comp.py` §D fails the build if the
# dereference goes away or a second filter appears.
from app.modules.commcalc import carrier_expected_comp as cec

ORG_ID = "00000000-0000-0000-0000-000000000001"

# ── Activation type classification (from sales.contract_type) ──────────
ACTIVATION_TYPE_MAP = {
    "activation": "new_act",
    "activation add a line": "aal",
    "eligible port-in activation": "port_in",
    "eligible port-in add a line": "aal",
    "pml ineligible port in activation": "port_in",
    "upgrade": "upgrade",
    "byod": "byod",
    "byod add a line": "byod_aal",
    "byod port-in": "byod",
    "byod port-in add a line": "byod_aal",
    "byod swap": "excluded",
    "swap": "excluded",
}

# Comp types on a payment lag - shown but not counted in gap
LAGGED = {"MI", "ATUMI"}
# Comp types we track but never flag as underpaid
INFORMATIONAL = {"SIMCR"}
LAG_MONTHS = {"MI": 2, "ATUMI": 2}


def parse_payment_type(pt_raw):
    """Map a payment_type / compensation_type label to (comp_type, month)."""
    pt = (pt_raw or "").lower().strip()
    month = None
    m = re.search(r"month\s*(\d+)", pt)
    if m:
        month = int(m.group(1))
    if "new activation bounty" in pt:
        return ("NAB", month)
    if "simplified sim loading" in pt:
        return ("SSLB", month)
    if "boost ready bounty" in pt:
        return ("BRB", month)
    if "device upgrade bounty" in pt:
        return ("DUPGB", month)
    if "in-store device financing" in pt:
        return ("ISDFB", month)
    if "device financing bounty" in pt:
        return ("DFB", month)
    if "byod spiff" in pt:
        return ("BYOD_SPIFF", month)
    if "monthly incentive" in pt or "residual" in pt:
        return ("MI", month)
    if "auto top" in pt or "atu" in pt:
        return ("ATUMI", month)
    if "sim card reimbursement" in pt or "sim reimbursement" in pt:
        return ("SIMCR", month)
    if any(x in pt for x in ["promo upgrade", "promo pic", "promo new act",
                              "exclusive upgrade", "device reimbursement",
                              "device discount", "trade-in"]):
        return ("DEVICE_REIMB", month)
    return ("UNMAPPED:" + pt[:40], month)


def _period_label(period):
    y, m = int(period[:4]), int(period[5:7])
    return date(y, m, 1).strftime("%B %Y")


def _plan_category(plan_name):
    if not plan_name:
        return "phone"
    p = plan_name.lower()
    if any(x in p for x in ["tablet", "watch", "hotspot", "ipad"]):
        return "tablet"
    return "phone"


def _months_between(start, end):
    d = relativedelta(end, start)
    return d.years * 12 + d.months + 1


def _get_rate(comp_type, plan_cat, as_of, rates):
    """The declared rate for this payment component, or None. ONE LINE, BY DESIGN.

    This used to BE the rule — the only implementation of "which declared rate applies here" on the
    expected side, with no way to say which carrier owed it or which product it was for. The rule now
    lives in `carrier_expected_comp.resolve` and this is a dereference of it, so a second carrier or a
    per-product rate is a config row instead of a second filter in a second engine.

    None, never 0.00: a rate nobody declared cannot size a claim, and `add()` already carries an
    unsized claim as NULL rather than a zero gap (§COMMCALC-22).
    """
    return cec.rate_value(rates, component=comp_type, product=None,
                          plan_category=plan_cat, as_of=as_of, carrier_id=None)


def _parse_mrc_from_plan(product_desc):
    """Last-resort: pull a plausible MRC from a plan product_desc string."""
    if not product_desc:
        return 0.0
    # Find all $NN amounts; take the first reasonable plan-sized one
    amounts = [float(x) for x in re.findall(r"\$(\d{2,3})(?:\.\d+)?", product_desc)]
    plan_amts = [a for a in amounts if 15 <= a <= 120]
    return plan_amts[0] if plan_amts else 0.0


def run_discrepancy(period, org_id=ORG_ID):
    client = get_supabase()
    year, month = int(period[:4]), int(period[5:7])
    period_start = date(year, month, 1)
    today = date.today()
    plabel = _period_label(period)

    # ── Reference rates: the ONE home for what the carrier should pay us (§COMMCALC-127) ──
    # `fetch_rows` reads the keyed home where this org has declared anything in it and the legacy
    # `comp_rates` card otherwise, adapting the older shape itself. An org that has declared nothing
    # new is answered exactly as it was before — proved byte-for-byte in
    # `harness_carrier_expected_comp.py` §B over the live rows.
    rates, rate_store = cec.fetch_rows(client, org_id=org_id)

    # ── MI lines for this period: index by phone_number and device_serial ──
    mi_rows = (client.schema("commcalc").table("raw_mi")
               .select("device_serial,phone_number,customer_plan,base_mrc,"
                       "mi_activation_date,subscriber_status,rep_username")
               .eq("org_id", org_id).eq("period", plabel).execute().data) or []
    mi_by_mdn, mi_by_imei = {}, {}
    for m in mi_rows:
        mdn = (m.get("phone_number") or "").strip()
        imei = (m.get("device_serial") or "").strip()
        if mdn:
            mi_by_mdn[mdn] = m
        if imei:
            mi_by_imei[imei] = m

    # ── Commissionable sales (non-blank contract_type) ───────────────
    sales = (client.schema("commcalc").table("raw_sales")
             .select("serial_1,store,salesperson,contract_type,mdn,product_desc,"
                     "ext_price,trans_date,tender_type")
             .eq("org_id", org_id).eq("period", plabel)
             .neq("contract_type", "").execute().data) or []

    # ── Payments for this period: index by (mdn|imei, comp_type, month) ──
    pays = (client.schema("commcalc").table("raw_payment_detail")
            .select("imei,payment_type,amount,mdn,period_month,period_year")
            .eq("org_id", org_id).eq("period_month", month)
            .eq("period_year", year).execute().data) or []
    pay_mdn, pay_imei = {}, {}
    for p in pays:
        comp, pmonth = parse_payment_type(p.get("payment_type"))
        amt = float(p.get("amount") or 0)
        mdn = (p.get("mdn") or "").strip()
        imei = (p.get("imei") or "").strip()
        if mdn:
            pay_mdn[(mdn, comp, pmonth)] = pay_mdn.get((mdn, comp, pmonth), 0.0) + amt
        if imei:
            pay_imei[(imei, comp, pmonth)] = pay_imei.get((imei, comp, pmonth), 0.0) + amt

    def received_for(mdn, imei, comp, m):
        """MDN-first, then IMEI fallback. Try exact month, then month-agnostic."""
        for key_dict, key in (
            (pay_mdn, (mdn, comp, m)), (pay_imei, (imei, comp, m)),
        ):
            if key in key_dict:
                return key_dict[key]
        # month-agnostic fallback (sum any month for this id+comp)
        total = 0.0
        found = False
        for kd, ident in ((pay_mdn, mdn), (pay_imei, imei)):
            for (kid, kcomp, _km), v in kd.items():
                if kid == ident and kcomp == comp:
                    total += v
                    found = True
            if found:
                return total
        return 0.0

    # Clear previous results
    client.schema("commcalc").table("discrepancy_results")\
        .delete().eq("org_id", org_id).eq("period", period).execute()

    results = []
    total_gap = 0.0

    for s in sales:
        imei = (s.get("serial_1") or "").strip()
        mdn = (s.get("mdn") or "").strip()
        store = s.get("store") or "Unknown"
        act_raw = (s.get("contract_type") or "").lower().strip()
        act_type = ACTIVATION_TYPE_MAP.get(act_raw, "new_act")
        if act_type == "excluded":
            continue

        # Match to MI line for MRC + activation date + plan + active status
        mi = (mi_by_mdn.get(mdn) or mi_by_imei.get(imei))
        if mi:
            mrc = float(mi.get("base_mrc") or 0)
            plan = mi.get("customer_plan") or ""
            act_str = mi.get("mi_activation_date")
            rep = mi.get("rep_username") or s.get("salesperson") or ""
            in_mi = True
        else:
            mrc = _parse_mrc_from_plan(s.get("product_desc"))
            plan = s.get("product_desc") or ""
            act_str = s.get("trans_date")
            rep = s.get("salesperson") or ""
            in_mi = False

        # Activation date -> bounty month
        try:
            act_date = date.fromisoformat(str(act_str)[:10]) if act_str else period_start
        except Exception:
            act_date = period_start
        bmonth = _months_between(act_date, period_start)
        plan_cat = _plan_category(plan)

        def add(comp_type, expected, match_month, status_override=None):
            rec = received_for(mdn, imei, comp_type, match_month)
            # `expected` is None when this engine cannot SIZE the claim (no MI line and no parseable
            # MRC). A gap is a subtraction, so it does not exist where one side does not — writing
            # 0.00 there is the §COMMCALC-22 defect, and the one home does the arithmetic.
            gap = ccv.claim_gap(expected, rec)
            sized = expected is not None
            if status_override:
                status = status_override
            elif comp_type in INFORMATIONAL:
                status = "info"
            elif comp_type in LAGGED:
                status = "lagged"
            elif (match_month or bmonth) == 1 and (today - act_date).days <= 10 and comp_type != "SOLD_NOT_IN_MI":
                status = "pending" if (sized and gap > 0.50) else "ok"
            elif sized and gap > 0.50:
                status = "open"
            else:
                status = "ok"
            results.append({
                "org_id": org_id, "period": period, "imei": imei or "(byod)",
                "mdn": mdn, "store": store, "rep_username": rep,
                "activation_date": act_date.isoformat(), "activation_type": act_raw,
                "device_model": (s.get("product_desc") or "")[:200], "customer_plan": plan[:200],
                "commissionable_mrc": mrc, "bounty_month": match_month or bmonth,
                "comp_type": comp_type,
                # NULL, never 0.00, when the claim could not be sized — the whole point of the one
                # home. A sized claim is rounded exactly as before, so no existing figure moves.
                "expected_amount": round(expected, 2) if sized else None,
                "received_amount": round(rec, 2), "gap": gap, "status": status,
            })
            return gap if (status == "open" and gap is not None) else 0.0

        # Flag sold-but-not-in-MI (and skip MRC bounties we can't size)
        if not in_mi and mrc == 0:
            # Sold, absent from the MI feed, and no MRC to size a bounty from. It is a real finding
            # and stays `open`, but its value is UNMEASURED — it is not a $0.00 claim.
            add("SOLD_NOT_IN_MI", None, bmonth, status_override="open")
            continue

        # ── Same-month bounties ──
        if act_type in ("new_act", "port_in", "byod") and 1 <= bmonth <= 6:
            r = _get_rate("NAB", plan_cat, period_start, rates)
            if r and mrc > 0:
                total_gap += add("NAB", mrc * r, bmonth)
        if 1 <= bmonth <= 6:
            r = _get_rate("SSLB", plan_cat, period_start, rates)
            if r and mrc > 0:
                total_gap += add("SSLB", mrc * r, bmonth)
        if act_type in ("new_act", "port_in", "byod", "aal") and 1 <= bmonth <= 6:
            r = _get_rate("BRB", plan_cat, period_start, rates)
            if r and mrc > 0:
                total_gap += add("BRB", mrc * r, bmonth)
        if act_type == "upgrade" and 1 <= bmonth <= 6:
            r = _get_rate("DUPGB", plan_cat, period_start, rates)
            if r and mrc > 0:
                total_gap += add("DUPGB", mrc * r, bmonth)
        if act_type in ("new_act", "port_in") and 1 <= bmonth <= 6:
            tender = (s.get("tender_type") or "").lower()
            if "devfi" in tender or "financing" in tender:
                r = _get_rate("ISDFB", plan_cat, period_start, rates)
                if r and mrc > 0:
                    total_gap += add("ISDFB", mrc * r, bmonth)

        # ── Lagged: MI / ATUMI (2-month lag, not counted in gap) ──
        for comp_type in ("MI", "ATUMI"):
            lag = LAG_MONTHS.get(comp_type, 2)
            tgt = bmonth - lag
            if tgt < 1:
                continue
            r = _get_rate(comp_type, plan_cat, period_start, rates)
            if r and mrc > 0:
                add(comp_type, mrc * r, tgt)

        # ── SIMCR (info, month 1) ──
        if bmonth == 1:
            r = _get_rate("SIMCR", plan_cat, period_start, rates)
            if r:
                add("SIMCR", r, 1)

    # Dedupe by (imei, mdn, comp_type, bounty_month) - keep largest gap
    def _gap_rank(row):
        g = row.get("gap")
        return float("-inf") if g is None else float(g)

    seen = {}
    for r in results:
        if r["status"] == "ok":
            continue
        key = (r["imei"], r["mdn"], r["comp_type"], r["bounty_month"])
        # `gap` is NULL on a claim this engine could not size (§COMMCALC-22), and None has no
        # ordering against a float. An unpriced row sorts BELOW every priced one and ties with other
        # unpriced rows, so the "keep the largest gap" rule is unchanged for every row that has one.
        if key not in seen or _gap_rank(r) > _gap_rank(seen[key]):
            seen[key] = r
    rows_to_save = list(seen.values())
    flagged = len([r for r in rows_to_save if r["status"] == "open"])

    BATCH = 500
    for i in range(0, len(rows_to_save), BATCH):
        client.schema("commcalc").table("discrepancy_results")\
            .insert(rows_to_save[i:i + BATCH]).execute()

    return {
        "period": period,
        "commissionable_activations": len(sales),
        "discrepancy_rows_saved": len(rows_to_save),
        "flagged_underpaid": flagged,
        "total_gap_usd": round(total_gap, 2),
        # WHICH STORE PRICED THIS RUN, reported rather than assumed: a run answered by the legacy
        # card and a run answered by the keyed declarations are two different statements about the
        # same period, and a reader is entitled to know which they are looking at.
        "rate_store": rate_store,
        "rate_store_label": cec.STORE_LABELS.get(rate_store, rate_store),
        "declared_rates": len(rates),
    }
