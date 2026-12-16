"""Report registry — server twin of each page's ExportPayload.

Each entry's async `build(org_id, filters)` calls the EXISTING route-handler
functions in the asset / commcalc routers (they are plain async functions taking
kwargs and returning dicts/lists) and reshapes the result into a render payload
(see render.py). On-demand and scheduled sends share this code, so output matches
the browser export in frontend/src/lib/export.tsx.

TWO OPT-IN EXTRAS a builder may declare on its registry entry (default off, so the other
builders keep the plain `build(org_id, filters)` shape):

  "wants_auth": True  → build(org_id, filters, authorization=<the CALLER's Authorization header>)
        These route-handlers are `async def h(..., authorization: str = Header(default=""))`.
        Called in-process WITHOUT that kwarg, Python binds the FastAPI `Header` SENTINEL OBJECT
        (not a str) and the handler's `caller_scope(authorization, ...)` blew up with
        `AttributeError: 'Header' object has no attribute 'lower'` deep in core's `_uid_from_token`
        — a hard 500 on POST /notify/send for every report that scopes by caller (2026-07-17
        failure_log rows). Passing the real header also satisfies AGENT_CONTRACT §3c: an export
        respects the caller's permission gates. A scheduled run has no caller → "" → the handler's
        own "no token = org-wide" path, i.e. exactly what an admin-configured subscription means.

  "wants_tz": True    → build(org_id, filters, tz=<the subscription's timezone>)
        Relative date filters ("this week's billing Friday") must resolve against the TENANT's
        business day, not the server's UTC day, or a schedule that fires late in the evening
        local time lands on the next day's date.
"""
from datetime import date

from app.modules.asset import router as A
from app.modules.commcalc import router as C
from app.modules.account import router as AC
# The grant key itself, never a second spelling of it (§NOTIFY-03). `report_gates` imports only
# fastapi, so naming the key here pulls no router weight.
from app.modules.account.report_gates import FINANCE_STATEMENTS
# Pure filter resolution lives in a LEAF module (no cross-module imports) so the attention provider
# can validate a saved schedule without importing these routers. Re-exported here because this is
# the module every caller already talks to.
from .report_filters import (ReportConfigError, business_today as _business_today,      # noqa: F401
                             resolve_billing_friday as _resolve_billing_friday,
                             validate_filters as _validate_filters)
# Payroll & Workforce entries (W3) live in their own module — same entry shape, spliced into
# REPORTS below. That module keeps every app import LAZY (its builders call the storeops handlers
# in-process at build time), so importing it here adds no import-time weight and it stays provable
# offline (harness_workforce_report_registry.py).
from .workforce_reports import WORKFORCE_REPORTS
# Finance entries (owner directive 2026-09-02) — same lazy-import convention as the workforce set.
from .finance_reports import FINANCE_REPORTS
from .closing_reports import CLOSING_REPORTS


# ── helpers ───────────────────────────────────────────────────────────────────
def d10(v):
    return str(v)[:10] if v else ""


def _resolve_period(filters: dict) -> str:
    """Period reports expect a 'Month YYYY' label. Accept a literal, or the
    tokens 'current'/'last' so recurring subscriptions stay meaningful."""
    p = (filters or {}).get("period")
    if p and str(p).lower() not in ("current", "this", "now"):
        if str(p).lower() in ("last", "previous", "prev"):
            t = date.today()
            y, m = (t.year - 1, 12) if t.month == 1 else (t.year, t.month - 1)
            return date(y, m, 1).strftime("%B %Y")
        return str(p)
    return date.today().strftime("%B %Y")


def _dict_rows(d: dict, key_name: str) -> list:
    """Turn {k: {..}} (e.g. by_status) into [{key_name:k, ..}] rows."""
    return [{key_name: k, **(v or {})} for k, v in (d or {}).items()]


def _qs(filters: dict, keys) -> str:
    parts = []
    for k in keys:
        v = (filters or {}).get(k)
        if v not in (None, ""):
            parts.append(f"{k}={v}")
    return ("?" + "&".join(parts)) if parts else ""


# ── reusable column sets ──────────────────────────────────────────────────────
DATE = lambda hdr, key: {"header": hdr, "fn": (lambda r, k=key: d10(r.get(k)))}


# ── builders ──────────────────────────────────────────────────────────────────
async def _asset_ledger(org_id, f):
    s = await A.get_asset_summary(org_id=org_id)
    sheets = []
    if s.get("loaded"):
        sheets.append({"name": "By Status", "rows": _dict_rows(s.get("by_status"), "status"), "columns": [
            {"header": "Status", "key": "status"},
            {"header": "Devices", "key": "count", "align": "right"},
            {"header": "Open Balance", "key": "owed", "money": True},
            {"header": "Reimbursed", "key": "reimbursed", "money": True},
            {"header": "Fees", "key": "fees", "money": True},
        ]})
        sheets.append({"name": "By Category", "rows": _dict_rows(s.get("by_category"), "category"), "columns": [
            {"header": "Category", "key": "category"},
            {"header": "Devices", "key": "count", "align": "right"},
            {"header": "Open Balance", "key": "owed", "money": True},
            {"header": "Fees", "key": "fees", "money": True},
        ]})
    return {"title": "Asset Ledger", "subtitle": "Open balances & fees by status / category",
            "filename": "asset-ledger", "sheets": sheets}


async def _inventory_aging(org_id, f):
    data = await A.get_aging(org_id=org_id, store=f.get("store", "") or "", market=f.get("market", "") or "",
                             month=f.get("month"), year=f.get("year"))
    cols = [
        {"header": "Store", "key": "store"},
        {"header": "Market", "key": "market"},
        {"header": "Device", "key": "device_model"},
        {"header": "IMEI/ESN", "key": "esn_imei"},
        DATE("Acquired", "acquired_date"),
        {"header": "Days Aged", "key": "days_aged", "align": "right"},
        DATE("Due Date", "due_date"),
        {"header": "Owed", "key": "owed_to_vip", "money": True},
        {"header": "Selling Price", "key": "selling_price", "money": True},
    ]
    b = data.get("buckets") or {}
    sheets = [
        {"name": "45-60 Day Warning", "rows": (b.get("warn") or {}).get("rows") or [], "columns": cols},
        {"name": "Over 60 (Missed)", "rows": (b.get("missed") or {}).get("rows") or [], "columns": cols},
        {"name": "Under 45 Days", "rows": (b.get("under45") or {}).get("rows") or [], "columns": cols},
    ]
    return {"title": "Inventory Aging", "subtitle": f"As of {data.get('today', '')}",
            "filename": "inventory-aging", "sheets": sheets}


async def _rma(org_id, f):
    data = await A.get_rma(org_id=org_id, store=f.get("store", "") or "", market=f.get("market", "") or "",
                           month=f.get("month"), year=f.get("year"))
    cols = [
        {"header": "Store", "key": "store"},
        {"header": "Market", "key": "market"},
        {"header": "Device", "key": "device_model"},
        {"header": "IMEI/ESN", "key": "esn_imei"},
        DATE("Sold", "date_sold"),
        {"header": "Owed", "key": "owed_to_vip", "money": True},
        {"header": "Reimbursed", "key": "reimbursement", "money": True},
        {"header": "Selling Price", "key": "selling_price", "money": True},
        DATE("Reimb Date", "reimbursement_date"),
        {"header": "Shortfall", "key": "_shortfall", "money": True},
    ]
    b = data.get("buckets") or {}
    sheets = [
        {"name": "Not Reimbursed", "rows": (b.get("none") or {}).get("rows") or [], "columns": cols},
        {"name": "Reimbursed Short", "rows": (b.get("short") or {}).get("rows") or [], "columns": cols},
        {"name": "Reimbursed Full", "rows": (b.get("full") or {}).get("rows") or [], "columns": cols},
    ]
    return {"title": "RMA Reconciliation", "subtitle": f"Net loss ${data.get('net_loss', 0):,.2f}",
            "filename": "rma-reconciliation", "sheets": sheets}


async def _owed_weekly(org_id, f, tz=""):
    # A blank / relative `thursday` resolves to the CURRENT billing Friday (same default the
    # owed-weekly page opens on) instead of raising — a recurring subscription cannot carry a
    # correct fixed date. asset's Friday billing trigger is untouched: we only pick the date.
    thursday = _resolve_billing_friday(f, tz)
    data = await A.get_owed_weekly(thursday=thursday, org_id=org_id,
                                   store=f.get("store", "") or "", market=f.get("market", "") or "")
    sheets = [
        {"name": "By Store", "rows": data.get("by_store") or [], "columns": [
            {"header": "Store", "key": "store"},
            {"header": "Market", "key": "market"},
            {"header": "Sold #", "key": "sold_count", "align": "right"},
            {"header": "Sold Owed", "key": "sold_owed", "money": True},
            {"header": "Aged #", "key": "aging_count", "align": "right"},
            {"header": "Aged Owed", "key": "aging_owed", "money": True},
            {"header": "Total Owed", "key": "total_owed", "money": True},
        ]},
        {"name": "Devices", "rows": data.get("rows") or [], "columns": [
            {"header": "Store", "key": "store"},
            {"header": "Device", "key": "device_model"},
            {"header": "IMEI/ESN", "key": "esn_imei"},
            {"header": "Phone", "key": "phone_number"},
            {"header": "Contract", "key": "contract_type"},
            {"header": "Path", "key": "bill_path"},
            DATE("Sold", "date_sold"),
            DATE("Due", "due_date"),
            {"header": "Owed", "key": "owed_to_vip", "money": True},
        ]},
    ]
    return {"title": "Weekly Owed-to-Distributor", "subtitle": f"Billing Friday {thursday}",
            "filename": f"owed-weekly-{thursday}", "sheets": sheets,
            # RESOLVED filters → the "View live report" link opens the same week the file covers
            # (a blank/relative `thursday` would otherwise link to the page's own default).
            "live_filters": {**(f or {}), "thursday": thursday}}


def _charges_builder(group_slug, label):
    async def build(org_id, f):
        common = dict(org_id=org_id, store=f.get("store", "") or "", market=f.get("market", "") or "",
                      month=f.get("month"), year=f.get("year"), week_friday=f.get("week_friday", "") or "")
        rows_data = await A.get_charge_rows(group=group_slug, **common)
        summ = await A.get_charges_summary(**common)
        g = (summ.get("groups") or {}).get(group_slug) or {}
        sheets = [
            {"name": "Line Items", "rows": rows_data.get("rows") or [], "columns": [
                {"header": "Store", "key": "store"},
                {"header": "Market", "key": "market"},
                {"header": "Category", "key": "category"},
                {"header": "Device", "key": "device_model"},
                {"header": "IMEI/ESN", "key": "esn_imei"},
                {"header": "Phone", "key": "phone_number"},
                DATE("Date", "period_date"),
                {"header": "Owed", "key": "owed_to_vip", "money": True},
                {"header": "Selling Price", "key": "selling_price", "money": True},
            ]},
            {"name": "By Store", "rows": g.get("by_store") or [], "columns": [
                {"header": "Store", "key": "store"},
                {"header": "Market", "key": "market"},
                {"header": "Items", "key": "count", "align": "right"},
                {"header": "Owed", "key": "owed", "money": True},
            ]},
            {"name": "By Category", "rows": g.get("by_category") or [], "columns": [
                {"header": "Category", "key": "category"},
                {"header": "Items", "key": "count", "align": "right"},
                {"header": "Owed", "key": "owed", "money": True},
            ]},
        ]
        return {"title": label, "subtitle": f"Total owed ${g.get('owed', 0):,.2f}",
                "filename": group_slug, "sheets": sheets}
    return build


async def _charges_dashboard(org_id, f):
    summ = await A.get_charges_summary(
        org_id=org_id, store=f.get("store", "") or "", market=f.get("market", "") or "",
        month=f.get("month"), year=f.get("year"), week_friday=f.get("week_friday", "") or "")
    groups = (summ.get("groups") or {})
    rows = [{"group": g.get("label"), "count": g.get("count"), "owed": g.get("owed")}
            for g in groups.values()]
    tl = summ.get("total_loss") or {}
    rows.append({"group": "— TOTAL LOSS (appeals + RMA) —", "count": "", "owed": tl.get("total", 0)})
    return {"title": "Charges Dashboard", "subtitle": "Charge groups + total loss",
            "filename": "charges-dashboard", "sheets": [
                {"name": "Charge Groups", "rows": rows, "columns": [
                    {"header": "Charge Group", "key": "group"},
                    {"header": "Items", "key": "count", "align": "right"},
                    {"header": "Owed", "key": "owed", "money": True},
                ]}]}


async def _vip_invoices(org_id, f):
    period = f.get("period", "") or ""
    location = f.get("location", "") or ""
    status = f.get("status", "") or ""
    summary = await C.vip_summary(org_id=org_id, period=period, location=location, status=status)
    invoices = await C.vip_invoices_list(org_id=org_id, period=period, location=location, status=status)
    money_store = lambda hdr, key: {"header": hdr, "key": key, "money": True}
    sheets = [
        {"name": "Invoices", "rows": invoices or [], "columns": [
            {"header": "Invoice #", "key": "invoice_number"},
            DATE("Date", "created_on"),
            {"header": "Store", "key": "location"},
            {"header": "Status", "key": "status"},
            money_store("Subtotal", "sub_total"),
            money_store("Shipping", "shipping"),
            money_store("Discount", "discount"),
            money_store("Other Cost", "other_cost"),
            money_store("Other Deductions", "other_deductions"),
            money_store("Tax", "tax"),
            money_store("Grand Total", "grand_total"),
        ]},
        {"name": "Fees by Store", "rows": (summary.get("by_store") or []), "columns": [
            {"header": "Store", "key": "location"},
            {"header": "Invoices", "key": "invoices", "align": "right"},
            money_store("Shipping", "shipping"),
            money_store("Discount", "discount"),
            money_store("Other Cost", "other_cost"),
            money_store("Other Deductions", "other_deductions"),
            money_store("Tax", "tax"),
            money_store("Grand Total", "grand_total"),
        ]},
    ]
    return {"title": "Distributor Invoices", "subtitle": period or "All periods",
            "filename": "vip-invoices", "sheets": sheets}


async def _flags(org_id, f, authorization=""):
    period = _resolve_period(f)
    rows = C.get_flags(period=period, org_id=org_id, authorization=authorization)  # sync `def` handler (see commcalc/router.py::get_flags)
    return {"title": "Flags", "subtitle": period, "filename": f"flags-{period.replace(' ', '-')}",
            "sheets": [{"name": "Flags", "rows": rows or [], "columns": [
                # The registry's own words, stamped by `flag_registry.decorate` inside `get_flags`
                # (§COMMCALC-131) — this column printed the raw stored type until 2026-12-16, so an
                # emailed report disagreed with every screen about what a finding is called.
                {"header": "Flag Type", "key": "type_label"},
                {"header": "Severity", "key": "severity"},
                {"header": "Store", "key": "store_address"},
                {"header": "Rep", "key": "epay_salesperson"},
                {"header": "MDN", "key": "mdn"},
                {"header": "IMEI", "key": "imei"},
                {"header": "Amount", "key": "amount", "money": True},
                {"header": "Description", "key": "description"},
            ]}]}


async def _commissions(org_id, f, authorization=""):
    period = _resolve_period(f)
    # the Incentives report IS the employee payout report (index §6i): the employee allow-list, whoever sends it —
    # and since §6m the rows carry no carrier money for any audience anyway (`payout_audience.rep_incentive_row`)
    rows = await C.get_commissions(period=period, org_id=org_id, authorization=authorization, audience="employee")
    return {"title": "Incentives", "subtitle": period, "filename": f"commissions-{period.replace(' ', '-')}",
            "sheets": [{"name": "Rep Payouts", "rows": rows or [], "columns": [
                {"header": "Rep", "key": "epay_salesperson"},
                {"header": "Name", "key": "storeops_name"},
                {"header": "Store", "key": "store"},
                {"header": "Tier", "key": "tier", "align": "right"},
                {"header": "Premium", "key": "premium_acts", "align": "right"},
                {"header": "BYOD", "key": "byod_acts", "align": "right"},
                {"header": "Upgrade", "key": "upgrade_acts", "align": "right"},
                {"header": "Subtotal", "key": "subtotal", "money": True},
                {"header": "Total Payout", "key": "total_payout", "money": True},
                {"header": "Chargeback", "key": "chargeback_deduction", "money": True},
                {"header": "Final Payout", "key": "final_payout", "money": True},
            ]}]}


async def _gp(org_id, f, authorization=""):
    period = _resolve_period(f)
    data = await C.get_gp_report(period=period, view="store", market=f.get("market", "") or "", org_id=org_id,
                                 authorization=authorization)
    return {"title": "Gross Profit", "subtitle": period, "filename": f"gp-{period.replace(' ', '-')}",
            "sheets": [{"name": "By Store", "rows": data.get("store_rows") or [], "columns": [
                {"header": "Store", "key": "store"},
                {"header": "Market", "key": "market"},
                {"header": "Total Rev", "key": "total_rev", "money": True},
                {"header": "Comm", "key": "comm", "money": True},
                {"header": "Reimb", "key": "reimb", "money": True},
                {"header": "MDF", "key": "mdf", "money": True},
                {"header": "MI", "key": "mi", "money": True},
                {"header": "ATU", "key": "atu", "money": True},
                {"header": "Rep Pay", "key": "rep_pay", "money": True},
                {"header": "Expenses", "key": "exp_total", "money": True},
                {"header": "Net Profit", "key": "net_profit", "money": True},
                {"header": "Net excl MDF", "key": "net_excl_mdf", "money": True},
            ]}]}


async def _discrepancy(org_id, f, authorization=""):
    period = _resolve_period(f)
    # a carrier surface (index §6i/§6j/§6m): the CALLER's header decides — only a holder of the carrier permission
    # may send it; a rep or store manager cannot email it to themselves, and a scheduled run with no caller is
    # refused while logins are on (nothing is sent rather than carrier money going to whoever subscribed)
    data = await C.get_discrepancy_results(period=period, org_id=org_id, authorization=authorization)
    summary = data.get("summary") or []
    line_items = []
    for s in summary:
        line_items.extend(s.get("rows") or [])
    sheets = [
        {"name": "By Store", "rows": summary, "columns": [
            {"header": "Store", "key": "store"},
            {"header": "Flagged", "key": "flagged_count", "align": "right"},
            {"header": "Total Gap", "key": "total_gap", "money": True},
        ]},
        {"name": "Line Items", "rows": line_items, "columns": [
            {"header": "Store", "key": "store"},
            {"header": "Rep", "key": "rep_username"},
            {"header": "Comp Type", "key": "comp_type"},
            {"header": "Device", "key": "device_model"},
            {"header": "Plan", "key": "customer_plan"},
            {"header": "MDN", "key": "mdn"},
            {"header": "IMEI", "key": "imei"},
            {"header": "Expected", "key": "expected_amount", "money": True},
            {"header": "Received", "key": "received_amount", "money": True},
            {"header": "Gap", "key": "gap", "money": True},
            {"header": "Status", "key": "status"},
        ]},
    ]
    return {"title": "Pay Discrepancy", "subtitle": f"{period} — total gap ${data.get('total_gap_usd', 0):,.2f}",
            "filename": f"discrepancy-{period.replace(' ', '-')}", "sheets": sheets}


async def _phantom(org_id, f, authorization=""):
    period = _resolve_period(f)
    data = await C.get_phantom_payments(period=period, org_id=org_id, authorization=authorization)
    by_store = data.get("by_store") or []
    payments = []
    for s in by_store:
        payments.extend(s.get("rows") or [])
    sheets = [
        {"name": "By Store", "rows": by_store, "columns": [
            {"header": "Store", "key": "business_address"},
            {"header": "Count", "key": "count", "align": "right"},
            {"header": "Total", "key": "total", "money": True},
        ]},
        {"name": "Payments", "rows": payments, "columns": [
            {"header": "Store", "key": "business_address"},
            {"header": "Payment Type", "key": "payment_type"},
            {"header": "IMEI", "key": "imei"},
            {"header": "MDN", "key": "mdn"},
            DATE("Date", "payment_date"),
            {"header": "Amount", "key": "amount", "money": True},
        ]},
    ]
    return {"title": "Phantom Payments", "subtitle": f"{period} — ${data.get('phantom_total', 0):,.2f} unmatched",
            "filename": f"phantom-{period.replace(' ', '-')}", "sheets": sheets}


async def _sales_recon(org_id, f):
    from app.modules.commcalc import sales_recon as SR
    period = _resolve_period(f)
    data = SR.run_sales_recon(period)
    s = data["summary"]
    # SIBLING of the Flags page, same precondition, same one home (owner 2026-10-06). This emailed
    # report read `summary` raw, so a month whose archive is not due or never arrived was delivered as
    # "11,233 leak(s)" — the number the verdict exists to explain. It now shows only the buckets the
    # verdict allows, and says in the subtitle why the rest are absent.
    _v = data.get("verdict") or {}
    try:                                     # the tenant's POS name in copy — never a vendor spelled here
        from app.core.database import get_supabase as _gs
        from app.modules.commcalc import report_labels as _rl
        _pos = _rl.pos_term(_gs(), org_id)
    except Exception:
        _pos = "POS"

    _allowed = set(_v.get("reportable_buckets") or ("missing_in_monthly", "amount_mismatch"))
    leaks = [r for r in data["rows"]
             if r["bucket"] in ("missing_in_monthly", "amount_mismatch") and r["bucket"] in _allowed]
    sheets = [
        {"name": "Leaks & Mismatches", "rows": leaks, "columns": [
            {"header": "Bucket", "key": "bucket"},
            {"header": "Trans ID", "key": "trans_id"},
            {"header": "Store", "key": "store"},
            {"header": "Rep", "key": "salesperson"},
            DATE("Date", "trans_date"),
            {"header": "Monthly", "key": "monthly_total", "money": True},
            {"header": "Daily", "key": "daily_total", "money": True},
            {"header": "Delta", "key": "delta", "money": True},
        ]},
        {"name": "By Store", "rows": data["by_store"], "columns": [
            {"header": "Store", "key": "store"},
            {"header": "Missing in Monthly", "key": "missing_in_monthly", "align": "right"},
            {"header": "Amount Mismatch", "key": "amount_mismatch", "align": "right"},
            {"header": "Missing in Daily", "key": "missing_in_daily", "align": "right"},
            {"header": "Net Delta", "key": "delta_total", "money": True},
        ]},
    ]
    _shown_leaks = sum(1 for r in leaks if r["bucket"] == "missing_in_monthly")
    _shown_mism = sum(1 for r in leaks if r["bucket"] == "amount_mismatch")
    _leak_total = round(sum((r.get("delta") or 0)
                            for r in leaks if r["bucket"] == "missing_in_monthly"), 2)
    if _v and not _v.get("reportable"):
        # The condition IS the report for this month — stating it is what makes the zero honest.
        _sub = f"{period} — {SR.verdict_reason(_v, _pos)}"
        if _shown_mism:
            _sub += f" {_shown_mism} amount mismatch(es) are still reported."
    else:
        _sub = (f"{period} — {_shown_leaks} leak(s) (${_leak_total:,.2f}) · "
                f"{_shown_mism} mismatch(es)")
    return {"title": "Sales Feed Recon", "subtitle": _sub,
            "filename": f"sales-recon-{period.replace(' ', '-')}", "sheets": sheets}


async def _storeops_schedule(org_id, f):
    """Week schedule from storeops.shifts → emailable/WhatsApp-able report. The server twin of the
    schedule page's export, so 'publish & notify' delivers the same grid the page shows."""
    from datetime import timedelta
    from app.core.database import get_supabase
    ws = (f or {}).get("week_start")
    try:
        start = date.fromisoformat(str(ws)[:10]) if ws else date.today()
    except Exception:
        start = date.today()
    # THE WEEK IS THE TENANT'S OWN (§STOREOPS-15). This snapped to Monday until 2026-11-26, so a
    # tenant whose week starts on Thursday (Luxelink, dow=3) was emailed a Mon–Sun grid while its
    # schedule page ran Thu–Wed — a house Monday answering for a tenant's own declaration, which is
    # the one place a default is banned (owner 2026-10-30). Both reads are the existing one homes.
    #
    # AND A SEND FOR ONE STORE IS THAT STORE'S WEEK (§STOREOPS-17, owner 2026-11-26). The week start
    # is the MARKET's where one is declared, so a store-scoped send of a Luxelink NY rota is now a
    # Mon–Sun grid while a Chicago one stays Thu–Wed. A whole-tenant send has no store to resolve,
    # so it keeps the tenant's week — and the scheduling flow's last step matches a send against the
    # week start recorded in its own filters, so the two cannot disagree about what was sent.
    from app.modules.storeops.payroll_approval import _week_start_dow
    from app.modules.storeops.schedule_hours import week_start_of
    sc = (f or {}).get("store_code")
    start = week_start_of(start, _week_start_dow(org_id, store_code=sc or None))
    end = start + timedelta(days=6)
    q = (get_supabase().schema("storeops").table("shifts").select("*")
         .eq("org_id", org_id)
         .eq("is_deleted", False)
         .gte("shift_date", start.isoformat()).lte("shift_date", end.isoformat()))
    if sc:
        q = q.eq("store_code", sc)
    shifts = q.order("shift_date").execute().data or []

    def _wd(s):
        try:
            return date.fromisoformat(str(s)[:10]).strftime("%a")
        except Exception:
            return ""

    rows, by_emp = [], {}
    for s in shifts:
        st, en = str(s.get("start_time") or "")[:5], str(s.get("end_time") or "")[:5]
        rows.append({"day": _wd(s.get("shift_date")), "date": str(s.get("shift_date") or "")[:10],
                     "store": s.get("store_code") or "", "employee": s.get("employee_name") or "",
                     "shift": f"{st}–{en}".strip("–"), "hours": s.get("scheduled_hours") or 0,
                     "role": s.get("role") or ""})
        k = s.get("employee_name") or "—"
        e = by_emp.setdefault(k, {"employee": k, "shifts": 0, "hours": 0.0})
        e["shifts"] += 1
        try:
            e["hours"] += float(s.get("scheduled_hours") or 0)
        except Exception:
            pass
    by_emp_list = sorted(by_emp.values(), key=lambda e: e["employee"])
    for e in by_emp_list:
        e["hours"] = round(e["hours"], 2)
    total_hours = round(sum(e["hours"] for e in by_emp_list), 2)
    return {"title": "Store Schedule",
            "subtitle": f"Week of {start.isoformat()} – {end.isoformat()} · {len(shifts)} shifts · {total_hours} hrs",
            "filename": f"schedule-{start.isoformat()}",
            "sheets": [
                {"name": "Shifts", "rows": rows, "columns": [
                    {"header": "Day", "key": "day"}, {"header": "Date", "key": "date"},
                    {"header": "Store", "key": "store"}, {"header": "Employee", "key": "employee"},
                    {"header": "Shift", "key": "shift"},
                    {"header": "Hours", "key": "hours", "align": "right"},
                    {"header": "Role", "key": "role"}]},
                {"name": "By Employee", "rows": by_emp_list, "columns": [
                    {"header": "Employee", "key": "employee"},
                    {"header": "Shifts", "key": "shifts", "align": "right"},
                    {"header": "Hours", "key": "hours", "align": "right"}]},
            ]}


async def _top_sellers(org_id, f):
    period = _resolve_period(f)
    data = await C.get_top_sellers(period=period, limit=int(f.get("limit") or 25), org_id=org_id)
    return {"title": "Top Sellers", "subtitle": period, "filename": f"top-sellers-{period.replace(' ', '-')}",
            "sheets": [{"name": "Top Sellers", "rows": data.get("top_sellers") or [], "columns": [
                {"header": "Model", "key": "model"},
                {"header": "Units", "key": "units", "align": "right"},
                {"header": "Sample Desc", "key": "sample_desc"},
            ]}]}


async def _action_plan(org_id, f, authorization=""):
    period = _resolve_period(f)
    data = await C.get_action_plan(period=period, org_id=org_id,
                                   store_code=f.get("store_code", "") or "",
                                   rep=f.get("rep", "") or "",
                                   authorization=authorization)
    rows, metric_rows = [], []
    for s in (data.get("stores") or []):
        label = s.get("address") or s.get("store_code")
        for it in (s.get("items") or []):
            rows.append({"scope": "Store", "store": label, "rep": "",
                         "severity": it["severity"], "focus": it["title"], "detail": it["detail"]})
        for m in (s.get("metrics") or []):
            metric_rows.append({"store": label, "metric": m["label"], "target": m["target"],
                                "achieved": m["achieved"], "need": m["need"], "pace": m["pace"]})
        for rp in (s.get("reps") or []):
            for it in (rp.get("items") or []):
                rows.append({"scope": "Rep", "store": label, "rep": rp.get("rep"),
                             "severity": it["severity"], "focus": it["title"], "detail": it["detail"]})
    summ = data.get("summary") or {}
    return {"title": "Daily Action Plan",
            "subtitle": f"{period} · as of {data.get('today', '')} · "
                        f"{summ.get('critical', 0)} critical / {summ.get('warning', 0)} warning · "
                        f"${summ.get('commission_at_risk', 0):,.0f} commission at risk",
            "filename": f"action-plan-{period.replace(' ', '-')}",
            "sheets": [
                {"name": "Action Items", "rows": rows, "columns": [
                    {"header": "Scope", "key": "scope"},
                    {"header": "Store", "key": "store"},
                    {"header": "Rep", "key": "rep"},
                    {"header": "Severity", "key": "severity"},
                    {"header": "Focus", "key": "focus"},
                    {"header": "Detail", "key": "detail"},
                ]},
                {"name": "Store Metrics", "rows": metric_rows, "columns": [
                    {"header": "Store", "key": "store"},
                    {"header": "Metric", "key": "metric"},
                    {"header": "Target", "key": "target", "align": "right"},
                    {"header": "Achieved", "key": "achieved", "align": "right"},
                    {"header": "Need", "key": "need", "align": "right"},
                    {"header": "Pace/day", "key": "pace", "align": "right"},
                ]},
            ]}


# ── account module: P&L + Balance Sheet (reads persisted snapshots) ────────────
_PL_SEC = {"revenue": "Revenue", "cogs": "Cost of Goods Sold",
           "opex": "Operating Expenses", "other": "Other"}
_BS_SEC = {"asset": "Assets", "liability": "Liabilities", "equity": "Equity"}


def _acct_slug(s: str) -> str:
    out = "".join(c if c.isalnum() else "-" for c in str(s or "")).strip("-")
    return out or "scope"


def _acct_scope_display(data, scope, st):
    """THE scope display name for a scheduled account statement — `scope_display` as the read
    stamped it (`coa.scope_display_label`, §13b.1), falling back to the one home itself. Never the
    stored label alone and never the raw `scope_key`: `company:<uuid>` is not a company name."""
    from app.modules.account import coa
    return (data or {}).get("scope_display") or coa.scope_display_label(scope, (st or {}).get("scope_label"))


def _stmt_rows(st: dict, sec_labels: dict, subtotal_prefix: str) -> list:
    rows = []
    for s in (st.get("sections") or []):
        title = sec_labels.get(s.get("type"), s.get("type"))
        for ln in (s.get("lines") or []):
            rows.append({"section": title, "line": ln.get("label"), "amount": ln.get("amount")})
        rows.append({"section": title, "line": f"{subtotal_prefix} {title}", "amount": s.get("subtotal")})
    return rows


_ACCT_COLS = [
    {"header": "Section", "key": "section"},
    {"header": "Line", "key": "line"},
    {"header": "Amount", "key": "amount", "money": True},
]


async def _finance_read(handler, what, **kw):
    """Call a finance handler and turn its 403 into a reason a person can act on (§CORE-80).

    An ON-DEMAND send carries the caller's own header, so an admin — or any role an admin has ticked
    `finance_statements` on — sends these as before. A SCHEDULED run carries a BLANK header, which
    every other builder reads as "take the org-wide path"; this gate cannot, because it degrades
    CLOSED and a blank header names no role to ask. So a scheduled finance report FAILS LOUDLY, with
    the sentence below, rather than emailing the books out of a context nobody authorized.

    THAT IS THE SAFE DIRECTION AND IT IS A REAL LIMIT, stated rather than hidden: a schedule would
    have to record WHO authorized it before a finance report can be sent without a person present.
    Measured 2026-12-13: `public.commcalc_email_schedules` is EMPTY on every tenant, so no schedule
    is affected today. Raised with the owner.
    """
    from fastapi import HTTPException
    try:
        return await handler(**kw)
    except HTTPException as exc:
        if exc.status_code != 403:
            raise
        raise ValueError(
            f"{what} was not sent: reading finance figures needs the 'finance_statements' "
            f"permission on your role (admin-only by default), and a scheduled send carries no "
            f"role at all. Send it yourself from the report page, or ask an admin to grant the "
            f"permission.") from exc


async def _account_pl(org_id, f, authorization=""):
    # §CORE-80 2026-12-13 — `GET /account/pl` now asks the caller's finance permission, so this
    # builder must CARRY the caller's header (`wants_auth`), exactly as the commcalc builders above
    # already do. Without it the emailed / scheduled P&L would be built by a caller with no header
    # at all and refused 403 — ★ NO LOCKOUT ★, and a report that silently stops arriving is the
    # worst shape of it. Caught by `harness_notify_failure_leads` E2, which is why that check exists.
    period = _resolve_period(f)
    scope = f.get("scope", "") or "consolidated"
    data = await _finance_read(AC.get_pl, "P&L", period=period, scope=scope, org_id=org_id,
                               authorization=authorization)
    if not data.get("computed"):
        raise ValueError(f"P&L not computed for {period} / {scope} — open /accounts and click "
                         "'Compute statements' first.")
    st = data.get("statement") or {}
    rows = _stmt_rows(st, _PL_SEC, "Subtotal —")
    rows.append({"section": "Totals", "line": "Gross Profit", "amount": st.get("gross_profit")})
    rows.append({"section": "Totals", "line": "Net Operating Income", "amount": st.get("net_operating_income")})
    rows.append({"section": "Totals", "line": "Net Income", "amount": st.get("net_income")})
    # THE display name through the one home (§13b.1): `GET /account/pl/{period}` stamps
    # `scope_display` off the canonical entity inventory, so a scheduled P&L is never titled
    # `company:<uuid>` because the snapshot's stored label was missing or stale (owner 2026-10-03).
    return {"title": f"Profit & Loss — {_acct_scope_display(data, scope, st)}",
            "subtitle": f"{period} · cash basis",
            "filename": f"pl-{_acct_slug(scope)}-{period.replace(' ', '-')}",
            "sheets": [{"name": "P&L", "rows": rows, "columns": _ACCT_COLS}]}


async def _account_balance_sheet(org_id, f, authorization=""):
    # §CORE-80 — carries the caller's header for the same reason as the P&L builder above.
    period = _resolve_period(f)
    scope = f.get("scope", "") or "consolidated"
    data = await _finance_read(AC.get_bs, "Balance Sheet", period=period, scope=scope,
                               org_id=org_id, authorization=authorization)
    if not data.get("computed"):
        raise ValueError(f"Balance Sheet not computed for {period} / {scope} — open /accounts and "
                         "click 'Compute statements' first.")
    st = data.get("statement") or {}
    rows = _stmt_rows(st, _BS_SEC, "Total")
    rows.append({"section": "Totals", "line": "Liabilities + Equity",
                 "amount": round((st.get("liabilities_total") or 0) + (st.get("equity_total") or 0), 2)})
    sub = f"{period} · point-in-time"
    if not st.get("balanced"):
        sub += f" · OUT OF BALANCE by ${abs(st.get('imbalance') or 0):,.2f}"
    return {"title": f"Balance Sheet — {_acct_scope_display(data, scope, st)}", "subtitle": sub,
            "filename": f"balance-sheet-{_acct_slug(scope)}-{period.replace(' ', '-')}",
            "sheets": [{"name": "Balance Sheet", "rows": rows, "columns": _ACCT_COLS}]}


async def _processor_ledger(org_id, f):
    """Processor Daily Debits & Credits (owner 2026-09-04) — the org's carrier-processor money
    movements day × transaction type (per-feed shapes in processor_ledger.FEED_SHAPES; the
    processor's NAME resolves from the mig-953 report_term vocabulary, so each tenant's scheduled
    copy carries its OWN processor's name). Defaults to business-today when unscheduled dates are
    absent. `store`/`type`/`market` accept comma-separated lists (endpoint semantics)."""
    from app.core.database import get_supabase
    from app.modules.commcalc import processor_ledger as PL
    date_from = str(f.get("date_from") or "").strip() or _business_today().isoformat()
    date_to = str(f.get("date_to") or "").strip() or date_from
    out = PL.assemble(get_supabase(), org_id, date_from, date_to)
    cells = PL.filter_cells(
        out["cells"],
        stores=[s for s in str(f.get("store") or "").split(",") if s.strip()],
        types=[t for t in str(f.get("type") or "").split(",") if t.strip()],
        markets=[m for m in str(f.get("market") or "").split(",") if m.strip()])
    roll = PL.day_type_rollup(cells)
    # The processor's name comes from the org's resolved vocabulary — never a literal here.
    label = (out.get("processor") or {}).get("label") or "payment processor"
    total = roll["total"]
    cols = [
        {"header": "Date", "key": "date"},
        {"header": "Transaction type", "key": "tx_type"},
        {"header": "Debits", "key": "debits", "money": True},
        {"header": "Credits", "key": "credits", "money": True},
        {"header": "Net", "key": "net", "money": True},
        {"header": "Rows", "key": "rows", "align": "right"},
    ]
    return {"title": f"{label} Daily Debits & Credits",
            "subtitle": f"{date_from} → {date_to} · debits ${total['debits']:,.2f} · "
                        f"credits ${total['credits']:,.2f} · net ${total['net']:,.2f}",
            "filename": "processor-ledger",
            "sheets": [{"name": "Daily ledger", "rows": roll["rows"], "columns": cols},
                       {"name": "By day", "rows": roll["days"], "columns": [
                           {"header": "Date", "key": "date"},
                           {"header": "Debits", "key": "debits", "money": True},
                           {"header": "Credits", "key": "credits", "money": True},
                           {"header": "Net", "key": "net", "money": True},
                           {"header": "Rows", "key": "rows", "align": "right"}]}]}


# ── registry ──────────────────────────────────────────────────────────────────
async def _portout_fraud(org_id, f, authorization=""):
    """THE DAILY FRAUD REPORT (owner directive 2026-09-28, index §19.32).

    ⚠ THE HEADLINE CARRIES THE BLIND SPOT. The subtitle prints what the report COULD NOT DECIDE beside
    what it flagged, and the first sheet is the coverage statement, not the findings. A red-marked
    message showing "15 urgent" while silently unable to date part of the population is the defect this
    house keeps being caught by; here the recipient sees both numbers or neither.

    The rows carry the subscriber's own number because the recipient — a market manager or above — is
    entitled to it through the endpoint they are being sent an export of. It is never written to the
    repo, a fixture or the index.
    """
    rows = C.get_portout_fraud(date_from=(f or {}).get("date_from") or "",
                               date_to=(f or {}).get("date_to") or "",
                               store=(f or {}).get("store") or "",
                               org_id=org_id, authorization=authorization)
    s_ = rows.get("summary") or {}
    n, un = s_.get("flagged") or 0, s_.get("undecidable") or 0
    cov = s_.get("coverage_pct")
    # The "big red mark and open urgently" the owner asked for, and the confession beside it.
    mark = ("\U0001F534 OPEN URGENTLY — %d port-in%s ported out within %s days"
            % (n, "" if n == 1 else "s", (rows.get("rules") or {}).get("window_days"))) if n else \
           "No port-in ported out inside the window"
    subtitle = ("%s · %d of %d port-in activations could NOT be decided (coverage %s%%)"
                % (mark, un, s_.get("port_in_activations") or 0,
                   "—" if cov is None else cov))
    reasons = [{"reason": k, "lines": v, "what_it_means": (rows.get("undecidable_reasons") or {}).get(k, "")}
               for k, v in sorted((s_.get("undecidable_by_reason") or {}).items(), key=lambda kv: -kv[1])]
    return {"title": "Daily Port-Out Fraud Report", "subtitle": subtitle,
            "filename": "portout-fraud-%s" % date.today().isoformat(),
            "urgent": bool(s_.get("urgent")),
            "sheets": [
                {"name": "What this report could not see", "rows": reasons, "columns": [
                    {"header": "Could not decide", "key": "reason"},
                    {"header": "Lines", "key": "lines", "align": "right"},
                    {"header": "What it means", "key": "what_it_means"}]},
                {"name": "Flagged", "rows": rows.get("flagged") or [], "columns": [
                    {"header": "Store", "key": "store"},
                    {"header": "Rep", "key": "salesperson"},
                    {"header": "Sold", "key": "sold_on"},
                    {"header": "Ported out", "key": "ported_on"},
                    {"header": "Days", "key": "days", "align": "right"},
                    {"header": "Dated by", "key": "basis"},
                    {"header": "Accessories", "key": "accessory_total", "money": True},
                    {"header": "Leans", "key": "attribution"},
                    {"header": "Mobile number", "key": "mdn"},
                    {"header": "Invoice", "key": "trans_id"}]},
            ]}


async def _shipment_recon(org_id, f, authorization=""):
    """THE SHIPMENT RECONCILIATION (owner 2026-12-07) — what the carrier billed against what the till
    rang, at DAY × DECLARED SERVICE, plus the invoices a payment is made from.

    THE SUBTITLE CARRIES WHAT THIS CANNOT SEE, before anything it found: whether either side's feed
    landed at all, and how many lines neither side could identify. A recipient reading "11 sold, 0
    billed" without being told the invoice has not arrived would read a carrier that undercharged.
    The first sheet is that confession, in the §19.32 posture, not the findings.
    """
    out = C.get_shipment_recon(date_from=(f or {}).get("date_from") or "",
                               date_to=(f or {}).get("date_to") or "",
                               store=(f or {}).get("store") or "",
                               market=(f or {}).get("market") or "",
                               days=int((f or {}).get("days") or 0),
                               org_id=org_id, authorization=authorization)
    s_ = out.get("summary") or {}
    gaps = s_.get("rows_with_gap") or 0
    subtitle = ("%d day%s · %d service%s · billed %d (%s) vs rung %d · %d row%s disagree · "
                "%d line%s neither side could identify"
                % (s_.get("days") or 0, "" if s_.get("days") == 1 else "s",
                   s_.get("services") or 0, "" if s_.get("services") == 1 else "s",
                   s_.get("billed_count") or 0, ("$" + format(s_.get("billed_amount") or 0, ",.2f")),
                   s_.get("sold_count") or 0,
                   gaps, "" if gaps == 1 else "s",
                   s_.get("unmatched_lines") or 0, "" if s_.get("unmatched_lines") == 1 else "s"))
    notes = [{"note": n} for n in (out.get("notes") or [])]
    return {"title": "Shipment Reconciliation — carrier invoice vs the till",
            "subtitle": subtitle,
            "filename": "shipment-recon-%s" % date.today().isoformat(),
            "sheets": [
                {"name": "What this report could not see", "rows": notes,
                 "columns": [{"header": "Read this first", "key": "note"}]},
                {"name": "Day by service", "rows": out.get("rows") or [], "columns": [
                    {"header": "Day", "key": "day"},
                    {"header": "Service", "key": "metric_label"},
                    {"header": "Billed", "key": "billed_count", "align": "right"},
                    {"header": "Billed $", "key": "billed_amount", "money": True},
                    {"header": "Rung", "key": "sold_count", "align": "right"},
                    {"header": "Rung $", "key": "sold_amount", "money": True},
                    {"header": "Gap", "key": "gap", "align": "right"},
                    {"header": "Verdict", "key": "verdict"}]},
                {"name": "Invoices to pay", "rows": out.get("invoices") or [], "columns": [
                    {"header": "Invoice", "key": "invoice_number"},
                    {"header": "Dated", "key": "invoice_date"},
                    {"header": "Due", "key": "due_date"},
                    {"header": "Charges this period", "key": "charges_this_period", "money": True},
                    {"header": "Earlier still owed", "key": "amount_outstanding", "money": True},
                    {"header": "Total outstanding", "key": "total_outstanding", "money": True},
                    {"header": "Lines read", "key": "lines_read", "align": "right"},
                    {"header": "Lines total", "key": "lines_amount", "money": True},
                    {"header": "Ties to the invoice", "key": "crosscheck_ok"},
                    {"header": "Gap", "key": "crosscheck_gap", "money": True}]},
                {"name": "Shipments by rep", "rows": out.get("by_rep") or [], "columns": [
                    {"header": "Rep", "key": "salesperson"},
                    {"header": "Shipments rung", "key": "shipments", "align": "right"}]},
                {"name": "Not identified", "rows": out.get("unmatched") or [], "columns": [
                    {"header": "Side", "key": "side"},
                    {"header": "Day", "key": "day"},
                    {"header": "Its own wording", "key": "label"},
                    {"header": "Count", "key": "count", "align": "right"},
                    {"header": "Amount", "key": "amount", "money": True},
                    {"header": "Why", "key": "basis"}]},
                {"name": "This carrier does not bill", "rows": out.get("not_billed_by_carrier") or [],
                 "columns": [
                    {"header": "Service", "key": "metric_label"},
                    {"header": "Rung", "key": "sold_count", "align": "right"},
                    {"header": "Rung $", "key": "sold_amount", "money": True}]},
            ]}


async def _trade_in_returns(org_id, f, authorization=""):
    """TRADE-IN RETURNS (owner 2026-12-07) — the handsets a store still owes back, soonest deadline
    first, with the DEADLINE'S BASIS on every row.

    THE BASIS IS A COLUMN, not a footnote. "The portal said 9 December" and "the portal said nothing,
    so our Friday cut-off says the 11th" are two different facts, and a mailed file is read without
    anybody to ask. A recipient shipping to a house-derived date believing it was the portal's is the
    defect this column exists to prevent.

    THE SUBTITLE CARRIES WHAT THIS CANNOT SEE, before anything it found — the §19.32 posture: a
    feed that has not landed, the devices with no derivable deadline, and the ones whose store
    spelling is unmapped. "0 outstanding" read without them is a clean bill of health nobody earned.
    """
    out = C.get_trade_in_returns(date_from=(f or {}).get("date_from") or "",
                                 date_to=(f or {}).get("date_to") or "",
                                 days=int((f or {}).get("days") or 0),
                                 store=(f or {}).get("store") or "",
                                 market=(f or {}).get("market") or "",
                                 state=(f or {}).get("state") or "",
                                 org_id=org_id, authorization=authorization)
    rows = out.get("rows") or []
    overdue = out.get("overdue") or 0
    subtitle = ("%d device%s still to send back · %d overdue · %d received back · %d with no "
                "derivable deadline · %d with an unmapped store"
                % (len(rows), "" if len(rows) == 1 else "s", overdue, out.get("received") or 0,
                   out.get("undated") or 0, out.get("unplaced") or 0))
    if not out.get("available"):
        subtitle = "NOT A MEASUREMENT — " + (out.get("unavailable_reason") or "") + " · " + subtitle
    notes = [{"note": n} for n in (out.get("notes") or []) if n]
    return {"title": "Trade-In Returns — devices to send back",
            "subtitle": subtitle,
            "filename": "trade-in-returns-%s" % date.today().isoformat(),
            "sheets": [
                {"name": "What this report could not see", "rows": notes,
                 "columns": [{"header": "Read this first", "key": "note"}]},
                {"name": "To send back", "rows": rows, "columns": [
                    {"header": "Due", "key": "due_effective"},
                    {"header": "Deadline from", "key": "due_basis"},
                    {"header": "State", "key": "due_state"},
                    {"header": "Days left", "key": "days_left", "align": "right"},
                    {"header": "Store", "key": "store_code"},
                    {"header": "Device", "key": "device_label"},
                    {"header": "IMEI", "key": "imei"},
                    {"header": "Reference", "key": "reference"},
                    {"header": "Taken in by", "key": "employee_name"},
                    {"header": "Traded", "key": "trade_date"},
                    {"header": "Status", "key": "status"},
                    {"header": "Tracking", "key": "tracking"},
                    {"header": "Value", "key": "value", "money": True}]},
            ]}


# ═══ THE DAILY COMMISSION-DISCREPANCY APPEALS REPORT (owner ask 2026-12-15) ════════════════════════
#
# OWNER ASK, verbatim: *"All of these must end up in the appeals report generated everyday of what has
# been pending under these flags"*.
#
# ★ IT READS THE HUB'S OWN HANDLER AND NOTHING ELSE. "What is pending under these flags" spans TWO
# tables (the recon rows and the detector findings) and the answer now has ONE home beside the appeal
# state machine that defines it — `discrepancy_appeals.pending_items`, folded by the hub endpoint.
# This builder therefore calls `C.list_discrepancy_appeals` exactly as `_flags` calls `C.get_flags`:
# no second query, no second notion of "pending", and the mailed file cannot disagree with the screen.
#
# ★ WHAT THIS REPORT COULD NOT SEE COMES FIRST, BEFORE ANYTHING IT FOUND. Three of the four live
# companies raise no residual finding at all and one has no reconciliation rows either, so "0 pending"
# is true for entirely different reasons on each. A daily mail that says only "0" is read as a clean
# bill of health nobody earned (owner directive 2026-10-30), so the first sheet is the evidence
# sentences the endpoint publishes and the subtitle says which half answered.

#: How far back a DAILY run looks when the subscription names no months. A look-back window is a
#: POLICY, so a house default belongs here — unlike a tenant's own vocabulary, which may never have
#: one. Three months is the hub page's own default, so the mail and the screen open on one range.
_APPEALS_LOOKBACK_MONTHS = 2


def _ym_back(n: int) -> str:
    t = date.today()
    tot = t.year * 12 + (t.month - 1) - n
    return f"{tot // 12:04d}-{tot % 12 + 1:02d}"


async def _commission_discrepancy_appeals(org_id, f, authorization=""):
    """DAILY — every commission-discrepancy finding still pending an appeal, biggest claim first."""
    f = f or {}
    pf = str(f.get("period_from") or "").strip() or _ym_back(_APPEALS_LOOKBACK_MONTHS)
    pt = str(f.get("period_to") or "").strip() or _ym_back(0)
    # ★ THE GATE, AND THE ONE CASE IT CANNOT ANSWER. A person sending this on demand is held to the
    # hub's own carrier permission — the SAME gate the screen applies, asked and never copied. A
    # SCHEDULED run carries no credential at all, and a default-closed carrier gate refuses a blank
    # one (correctly); so a schedule is bounded by this entry's `role_scopes` declaration instead,
    # which is what an admin-configured subscription means. That blank-credential posture is the
    # platform's standing question, not this report's, and the PR reports it as such.
    if str(authorization or "").strip():
        # `authorization=` BY KEYWORD, and that is not style: `harness_payout_audience_lock` §(h)
        # requires every in-process call into a commission handler to carry the caller explicitly,
        # because a positional one is how a builder comes to pass the Header SENTINEL and the audience
        # decision reads it as "no caller" — i.e. the MANAGER view (found 2026-09-26 on Pay
        # Discrepancy + Phantom Payments). The guard caught this call's first draft.
        C._require_carrier_view(authorization=authorization, org_id=org_id,
                                key="commission_discrepancy")
    out = C.commission_discrepancy_appeals_data(
        period_from=pf, period_to=pt,
        store=str(f.get("store") or "").strip(),
        appeal_state=str(f.get("appeal_status") or "").strip(),
        org_id=org_id)
    items = out.get("pending") or []
    psum = out.get("pending_summary") or {}
    ev = out.get("evidence") or {}
    halves = ev.get("halves") or {}
    by_kind = psum.get("by_kind") or {}
    subtitle = (
        "%s–%s · %d pending an appeal (%d from the reconciliation rows, %d from the detector "
        "findings) · %d of them carry no measured amount · %d concluded already · %d not in the "
        "active queue"
        % (pf, pt, psum.get("pending_count") or 0,
           (by_kind.get("discrepancy") or {}).get("count") or 0,
           (by_kind.get("flag") or {}).get("count") or 0,
           psum.get("unpriced_count") or 0,
           sum((psum.get("concluded") or {}).values()),
           psum.get("inactive_count") or 0))
    if not ev.get("answered"):
        subtitle = "NOT A FULL MEASUREMENT — read the first sheet · " + subtitle
    notes = [{"note": n} for n in (ev.get("notes") or []) if n]
    if not notes:
        notes = [{"note": "Both halves of this report could be answered for this company: the "
                          "reconciliation rows and the detector findings were both readable, and "
                          "the residual feed can attribute a trailing payment to a phone line."}]
    # THE READ'S OWN CEILING, SAID OUT LOUD. The hub's reconciliation query has taken at most 5,000
    # rows since it shipped, and the house company holds 18,133 of them — so a wide range silently
    # served a PREFIX. That ceiling is pre-existing and is REPORTED, not widened here (changing it
    # changes what the hub screen shows too); what this report will not do is print a truncated
    # count as if it were the whole.
    if len(out.get("rows") or []) >= 5000:
        notes.append({"note": "The reconciliation half hit its 5,000-row read ceiling, so the "
                              "pending count from that half is a LOWER BOUND. Narrow the month "
                              "range to see all of it."})
    notes.append({"note": "Residual feed family for this company: %s (can answer: %s). Detector "
                          "findings in range: %d. Reconciliation rows in range: %d."
                          % ((halves.get("residual") or {}).get("shape") or "unknown",
                             "yes" if (halves.get("residual") or {}).get("answers") else "NO",
                             (halves.get("detector") or {}).get("findings") or 0,
                             (halves.get("recon") or {}).get("rows") or 0)})
    return {
        "title": "Commission Discrepancy — appeals pending",
        "subtitle": subtitle,
        "filename": "commission-discrepancy-appeals-%s" % date.today().isoformat(),
        "sheets": [
            {"name": "What this could not see", "rows": notes,
             "columns": [{"header": "Read this first", "key": "note"}]},
            {"name": "Pending an appeal", "rows": items, "columns": [
                # THE REGISTRY'S OWN WORDS. `finding` carries `flag_registry.label_of` for a detector
                # row (stamped by `decorate`, dereferenced by `discrepancy_appeals.flag_item`) — this
                # column never prints a raw stored `flag_type`.
                {"header": "Finding", "key": "finding"},
                {"header": "From", "key": "item_kind"},
                {"header": "Appeal state", "key": "appeal_state_label"},
                {"header": "Period", "key": "period"},
                {"header": "Store", "key": "store"},
                {"header": "Rep", "key": "rep"},
                {"header": "MDN", "key": "mdn"},
                {"header": "IMEI", "key": "imei"},
                {"header": "Amount", "key": "amount", "money": True},
                {"header": "Detail", "key": "detail"},
            ]},
        ]}


REPORTS = {
    "trade_in_returns": {
        # Owner 2026-12-07: the employee dashboard and the manager report must show "the required
        # phones they need to send back as per teh due date or teh fololwig friday if tehre is no due
        # date". The standard filters are the report rule's (stores, markets, dates / look-back);
        # `days` is the look-back, which is a POLICY and so may have a house default. `state` filters
        # on the DERIVED deadline state, whose vocabulary is trade_in_return_feed.DUE_STATES — the
        # report serves that list, so no recipient-facing copy of it exists here.
        "label": "Trade-In Returns — devices to send back",
        "filters": ["date_from", "date_to", "days", "store", "market", "state"],
        "live_path": lambda f: "/commcalc/trade-in-returns" + _qs(
            f, ["date_from", "date_to", "days", "store", "market", "state"]),
        "build": _trade_in_returns, "wants_auth": True,
        # WHO MAY RECEIVE THIS, resolved and not typed. The security pass measured that a SCHEDULED
        # send passes `authorization=""`, and `caller_scope("")` finds no uid and answers None =
        # UNRESTRICTED — the house posture for scheduled runs, and a blank credential read as "no
        # restriction" rather than "no authority". That is the platform's to fix and is reported as
        # such; what this entry can do is bound the BLAST RADIUS, so the company-wide pack reaches
        # only the tiers the owner said may see the company: "the regional manager will get the
        # report for the entore company like the admins". Same vocabulary and the same resolver as
        # the fraud report below, which is why this is a declaration and not a recipient list.
        "role_scopes": ["region", "regional", "all"]},
    "portout_fraud": {
        # Owner 2026-09-28: "a daily fraud report being sent to all market managers and above via
        # whats app and email - with a big red mark and open urgently". `role_scopes` is what makes
        # "market managers and above" a RESOLUTION rather than a typed recipient list — see
        # router._role_scope_recipients, which reads the SAME `roles.permissions.scope` vocabulary
        # core/scope.roster_reach already calls "market manager and above".
        "label": "Daily Port-Out Fraud Report",
        "filters": ["date_from", "date_to", "store", "market"],
        "live_path": lambda f: "/commcalc/portout-fraud" + _qs(f, ["date_from", "date_to", "store"]),
        "build": _portout_fraud, "wants_auth": True,
        "urgent": True,
        "role_scopes": ["market", "region", "regional", "all"]},
    "shipment_recon": {
        # Owner 2026-12-07: the weekly carrier invoice must be reviewable "and also tied in to teh
        # employee commission bnased on the shipments for next day . 2day etc and also for payment
        # purposes". The standard filters are the report rule's (stores, markets, dates / look-back);
        # `days` is the look-back, which is a POLICY and so may have a house default.
        "label": "Shipment Reconciliation — carrier invoice vs the till",
        "filters": ["date_from", "date_to", "days", "store", "market"],
        "live_path": lambda f: "/commcalc/shipment-recon" + _qs(
            f, ["date_from", "date_to", "days", "store", "market"]),
        "build": _shipment_recon, "wants_auth": True},
    "processor_ledger": {
        "label": "Processor Daily Debits & Credits",
        "filters": ["date_from", "date_to", "store", "type", "market"],
        "live_path": lambda f: "/commcalc/processor-ledger" + _qs(f, ["date_from", "date_to"]),
        "build": _processor_ledger},
    "asset_ledger": {
        "label": "Asset Ledger", "filters": [],
        "live_path": lambda f: "/commcalc/asset", "build": _asset_ledger},
    "inventory_aging": {
        "label": "Inventory Aging", "filters": ["store", "market", "month", "year"],
        "live_path": lambda f: "/commcalc/asset/aging" + _qs(f, ["store", "market", "month", "year"]),
        "build": _inventory_aging},
    "rma": {
        "label": "RMA Reconciliation", "filters": ["store", "market", "month", "year"],
        "live_path": lambda f: "/commcalc/asset/charges/rma" + _qs(f, ["store", "market", "month", "year"]),
        "build": _rma},
    "owed_weekly": {
        "label": "Weekly Owed-to-Distributor", "filters": ["thursday", "store", "market"],
        "live_path": lambda f: "/commcalc/asset/owed-weekly" + _qs(f, ["thursday", "store", "market"]),
        "build": _owed_weekly, "wants_tz": True},
    "charges_appeals": {
        "label": "Charges — Appeals & Denied", "filters": ["store", "market", "month", "year", "week_friday"],
        "live_path": lambda f: "/commcalc/asset/charges/appeals" + _qs(f, ["store", "market", "month", "year"]),
        "build": _charges_builder("appeals", "Charges — Appeals & Denied Payments")},
    "charges_vip_fees": {
        "label": "Charges — Distributor Fees", "filters": ["store", "market", "month", "year", "week_friday"],
        "live_path": lambda f: "/commcalc/asset/charges/vip_fees" + _qs(f, ["store", "market", "month", "year"]),
        "build": _charges_builder("vip_fees", "Charges — Distributor Fees")},
    "charges_stock_balance": {
        "label": "Charges — Stock Balancing", "filters": ["store", "market", "month", "year", "week_friday"],
        "live_path": lambda f: "/commcalc/asset/charges/stock_balance" + _qs(f, ["store", "market", "month", "year"]),
        "build": _charges_builder("stock_balance", "Charges — Stock Balancing / Returns")},
    "charges_recon": {
        "label": "Charges — Reconciliation Oddities", "filters": ["store", "market", "month", "year", "week_friday"],
        "live_path": lambda f: "/commcalc/asset/charges/recon_oddity" + _qs(f, ["store", "market", "month", "year"]),
        "build": _charges_builder("recon_oddity", "Charges — Reconciliation Oddities")},
    "charges_dashboard": {
        "label": "Charges Dashboard", "filters": ["store", "market", "month", "year", "week_friday"],
        "live_path": lambda f: "/commcalc/asset/dashboard" + _qs(f, ["store", "market", "month", "year"]),
        "build": _charges_dashboard},
    "vip_invoices": {
        "label": "Distributor Invoices", "filters": ["period", "location", "status"],
        "live_path": lambda f: "/commcalc/vip" + _qs(f, ["period", "location", "status"]),
        "build": _vip_invoices},
    "flags": {
        "label": "Flags", "filters": ["period"],
        "live_path": lambda f: "/commcalc/flags", "build": _flags, "wants_auth": True},
    "commission_discrepancy_appeals": {
        # Owner 2026-12-15: *"All of these must end up in the appeals report generated everyday of
        # what has been pending under these flags"*. DAILY, and `urgent` for the same reason the
        # port-out fraud report is: an unworked carrier claim ages out of appealability.
        #
        # `wants_auth` is REQUIRED, not decorative — the handler takes `authorization` as a FastAPI
        # `Header`, and calling it in-process without one binds the SENTINEL and 500s inside the
        # permission gate (see this module's header note).
        #
        # `role_scopes` is what makes "who may receive this" a RESOLUTION against the
        # `roles.permissions.scope` vocabulary rather than a typed recipient list — the same
        # declaration and the same resolver the daily fraud report uses. A commission discrepancy is
        # a carrier-money finding across a market, so the reach matches that report's.
        #
        # ★ A SUBSCRIPTION ROW IS DATA. Registering a report sends nothing: "daily" is a
        # `notify.subscriptions` row (`frequency='daily'` + `hour` + `timezone`) created through
        # `POST /notify/subscriptions`. None is created here, and the PR names the row to create.
        "label": "Commission Discrepancy — appeals pending (daily)",
        "filters": ["period_from", "period_to", "store", "appeal_status"],
        "live_path": lambda f: "/commcalc/commission-discrepancy",
        "build": _commission_discrepancy_appeals, "wants_auth": True,
        "urgent": True,
        "role_scopes": ["market", "region", "regional", "all"]},
    "commissions": {
        "label": "Incentives", "filters": ["period"],
        "live_path": lambda f: "/commcalc/reports", "build": _commissions, "wants_auth": True},
    "gp": {
        "label": "Gross Profit", "filters": ["period", "market"],
        "live_path": lambda f: "/commcalc/gp", "build": _gp, "wants_auth": True},
    "discrepancy": {
        "label": "Pay Discrepancy", "filters": ["period"],
        "live_path": lambda f: "/commcalc/discrepancy", "build": _discrepancy, "wants_auth": True},
    "phantom": {
        "label": "Phantom Payments", "filters": ["period"],
        "live_path": lambda f: "/commcalc/discrepancy", "build": _phantom, "wants_auth": True},
    "sales_recon": {
        "label": "Sales Feed Recon", "filters": ["period"],
        "live_path": lambda f: "/commcalc/sales-recon" + _qs(f, ["period"]),
        "build": _sales_recon},
    "storeops_schedule": {
        "label": "Store Schedule (Week)", "filters": ["week_start", "store_code"],
        "live_path": lambda f: "/storeops/schedule",
        "build": _storeops_schedule},
    "top_sellers": {
        "label": "Top Sellers", "filters": ["period", "limit"],
        "live_path": lambda f: "/commcalc/kpi", "build": _top_sellers},
    "action_plan": {
        "label": "Daily Action Plan", "filters": ["period", "store_code", "rep"],
        "live_path": lambda f: "/commcalc/targets/action-plan" + _qs(f, ["store_code", "rep"]),
        "build": _action_plan, "wants_auth": True},
    "account_pl": {
        "label": "Profit & Loss (Account Module)", "filters": ["period", "scope"],
        "live_path": lambda f: "/accounts/pl" + _qs(f, ["scope"]),
        "build": _account_pl, "wants_auth": True,
        "grants": (FINANCE_STATEMENTS,)},
    "account_balance_sheet": {
        "label": "Balance Sheet (Account Module)", "filters": ["period", "scope"],
        "live_path": lambda f: "/accounts/balance-sheet" + _qs(f, ["scope"]),
        "build": _account_balance_sheet, "wants_auth": True,
        "grants": (FINANCE_STATEMENTS,)},
    # Payroll & Workforce (W3): payroll / hours approval / payroll tax / payroll expenses /
    # attendance / lateness — see workforce_reports.py for the builders, the shared pay-period
    # default, and the mig-434 pay-visibility posture of each entry.
    **WORKFORCE_REPORTS,
    # Finance (owner directive 2026-09-02): `financial_statement` — a FRESH P&L + Balance Sheet +
    # Cash Flow computed at send time by account.statement_engine (never "not computed yet");
    # see finance_reports.py. The snapshot-reading account_pl / account_balance_sheet stay.
    **FINANCE_REPORTS,
    # Daily closing (owner directive 2026-09-02): `closing_envelope_report` — the Envelope report
    # (counts / over-short / comments / chargebacks) via the live endpoint in-process; see
    # closing_reports.py.
    **CLOSING_REPORTS,
}


def list_reports():
    return [{"key": k, "label": v["label"], "filters": v["filters"]} for k, v in REPORTS.items()]


def report_labels() -> dict:
    """{report_key: human label} — the ONE spelling of each report's name, read by
    `notify/send_identity.py` so a send record and the history that displays it name a report the
    same way the registry does (never a machine key, never a second spelling)."""
    return {k: v.get("label") or k for k, v in REPORTS.items()}


def validate_filters(report_key: str, filters: dict) -> None:
    """Raise ReportConfigError if this report's SAVED FILTERS can't produce a report — see
    report_filters.validate_filters. This wrapper supplies the live report-key list."""
    _validate_filters(report_key, filters, known_keys=REPORTS)


def require_declared_grants(report_key: str, spec: dict, authorization) -> None:
    """Ask THE one home whether this caller may read the figures this report CARRIES (§NOTIFY-03).

    WHY THIS IS AT THE CHOKEPOINT AND NOT IN THE BUILDERS. §CORE-80 (2026-12-13) put one gate,
    `account/report_gates`, on every Account-module HANDLER, on the owner's directive that finance
    is admin-only. A notify builder is a SECOND DOOR to the same figures — it calls the account code
    IN-PROCESS — and whether the gate was asked at all depended on a per-entry opt-in (`wants_auth`)
    whose DEFAULT is "no caller". Found by the access probe (run 349, module `notify`): of the four
    finance entries in the registry, `account_pl_range` asked the gate and could never satisfy it
    (★ a LOCKOUT for the very admin whose report it is ★) while `financial_statement` reached
    `statement_engine.statement` directly and asked it NOWHERE.

    So the grant a report's DATA needs is DECLARED ON THE ENTRY (`grants`) and asked HERE — the one
    place every send passes through, on-demand, designated, scheduled and in-process alike. A
    builder cannot forget what the chokepoint asks, and a finance report cannot be registered
    without declaring its grant (`harness_notify_failure_leads` §E fails the build if it is).

    NOT A COPY OF THE GATE: `report_gates.can_view_report` is asked, never re-implemented, so the
    "scope is never a grant" ruling and the degrade-closed posture are inherited, not restated.

    Raises ValueError — the shape every send path already turns into the Send box's own words — so a
    refusal arrives as a reason a person can act on rather than a bare 403 or, worse, silence."""
    grants = tuple(spec.get("grants") or ())
    if not grants:
        return
    from app.modules.account import report_gates
    if report_gates.can_view_report(authorization, grants):
        return
    label = spec.get("label") or report_key
    names = " or ".join("'%s'" % g for g in grants)
    raise ValueError(f"{label} was not sent: reading these figures needs the {names} data "
                     "permission on your role (admin-only by default). Ask an admin to grant it "
                     "on your role.")


async def build_payload(report_key: str, org_id: str, filters: dict, *,
                        authorization: str = "", tz: str = "") -> dict:
    """Build one report payload. `authorization` is the CALLER's header (on-demand sends) and `tz`
    the subscription's timezone (scheduled sends); each reaches only the builders that opted in —
    see the module docstring."""
    spec = REPORTS.get(report_key)
    if not spec:
        raise KeyError(f"unknown report '{report_key}'")
    # ★ BEFORE A SINGLE FIGURE IS READ ★ — a caller who may not see the answer must not cause the
    # read either (§NOTIFY-03).
    require_declared_grants(report_key, spec, authorization)
    extra = {}
    if spec.get("wants_auth"):
        extra["authorization"] = authorization if isinstance(authorization, str) else ""
    if spec.get("wants_tz"):
        extra["tz"] = tz if isinstance(tz, str) else ""
    payload = await spec["build"](org_id, filters or {}, **extra)
    # A builder that RESOLVED relative filters hands back `live_filters` so the live-report link
    # points at exactly what was sent; everyone else links off the filters as given.
    payload["live_path"] = spec["live_path"](payload.pop("live_filters", None) or filters or {})
    # A report goes to tenant recipients by email / WhatsApp, never through the API's response boundary,
    # so the ONE setup-notice home is applied here too (index §19.36): a builder's "(run migration 431)"
    # subtitle reaches the recipient as the neutral sentence, and the detail goes to the server log.
    from app.core import setup_notice as _sn
    payload, _originals = _sn.neutralize(payload)
    if _originals:
        _sn.log_neutralized("report " + report_key, _originals)
    return payload
