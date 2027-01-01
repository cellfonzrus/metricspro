"""Account Module router — companies + store assignment (#multi-company), manual journal
entries, the compute/compute-on-demand engine, P&L, Balance Sheet, and the #10 reconciliation."""
from typing import Any, List
from fastapi import APIRouter, HTTPException, Header, Query
from fastapi.concurrency import run_in_threadpool
from datetime import datetime, timezone

from app.core.database import get_supabase
from app.core.config import settings
from app.modules.billing import ai_model as _ai_model
from app.core.run_secret import verify_notify_secret
from app.core.schemas import LaxModel
from app.modules.core import portal_secret as _psec   # THE credential-column registry (index §CORE-03)
from app.modules.account import coa, engine, autocompute, report_gates, statement_engine, analysis
from app.modules.account import _period   # the ONE spelling a month is stored under (index §19.47)
from app.modules.account import sales_line_map   # the unclaimed-sale-line map: fields, bases, blank label (§37.11)
# THE THREE BATCH-23 DECLARATIONS (§CORE-17.3w) — which rows a figure on these five reads was
# folded from, and which relation those rows came out of. Each is PURE and read-only over the
# payload it is handed, so a `drilldown` key can never move a figure.
from app.modules.account import device_billing_drilldown as _dev_drill
from app.modules.account import inventory_value_drilldown as _inv_drill
from app.modules.account import memo_recon_drilldown as _memo_drill
# Settings/imports audit (2026-07-26): importing this module REGISTERS the finance domain's checks with
# platform-core's admin-attention feed (GET /core/attention). It is read-only diagnostics and is fully
# guarded internally — if core.import_health is unavailable the import is inert, so finance never breaks
# because core moved. No shared file is touched by this wiring.
try:                                              # noqa: SIM105 - deliberate belt-and-braces guard
    from app.modules.account import finance_attention  # noqa: F401
except Exception:
    pass

router = APIRouter(prefix="/account", tags=["Account"])
ORG_ID = "00000000-0000-0000-0000-000000000001"

PL_TYPES = {"revenue", "cogs", "opex", "other"}
BS_TYPES = {"asset", "liability", "equity"}


def sb():
    return get_supabase()


def _read_period(period):
    """THE one question every finance READ asks about the period its caller typed, dereferenced from
    `core/period_gate` (index §CORE-66.7) — never re-derived here.

    Access probe run 361 (2026-12-26) measured what happens without it: `period_keys` keeps the
    caller's literal verbatim, by its own contract, so `GET /account/pl/abc` asked the store for a
    period that names no month and answered a $0 statement, and `GET /account/credit-memos/' or
    1=1--` answered a masked 500 because PostgREST's `in.(…)` grammar cannot carry that spelling.
    A read with nothing to look up refuses and says what to type instead.

    It is called AFTER the authorization gate in every handler, never before: an unauthenticated
    caller must not be told anything, not even a 400 (the §CORE-66 J10 rule)."""
    from app.modules.core.period_gate import refuse_unreadable_period
    return refuse_unreadable_period(period)


def require_finance_access(org_id: str, authorization: str = "", keys=()):
    """THE one gate every endpoint in this module asks, at the top of its body (index §CORE-80).

    OWNER DIRECTIVE 2026-12-13: *"The access to finance should be limited to the people who are
    allowed for the role access. Nobody else can see that. Also, this is only limited to the admin
    right now for all companies. If there is anybody else, get them out of it right away."*

    It replaces `require_org`, which checked that an org id was a non-empty string and AUTHORIZED
    NOBODY — 31 of this module's 35 endpoints (the P&L, the balance sheet, the cash flow, the
    journal, the chart of accounts, the overview) asked only that, so every non-rep login of the
    tenant read the books. Measured read-only on four tenants 2026-12-13: 24 active non-admin
    logins could.

    ONE GATE, NOT 33 CALLS. The same fact — "may this caller read this tenant's finance figures" —
    is asked in one place, so a new endpoint in this module cannot answer it differently, and
    `harness_finance_read_needs_a_grant.py` fails the build if a route stops dereferencing it.

    `keys` names the grant(s) that satisfy it; ANY one passes. It defaults to `finance_statements`
    (the module's own key, admin-only until ticked). The four reports that already carried a
    NARROWER key keep it — a role granted only `residual_per_sub` must not need the whole module's
    key as well, so they pass both and the narrow grant still opens exactly its own report.
    """
    if not org_id:
        raise HTTPException(400, "org_id required")
    ks = tuple(keys) or (report_gates.FINANCE_STATEMENTS,)
    report_gates.require_report_grant(
        authorization, ks,
        report=report_gates.REPORT_LABELS.get(ks[0], "This finance report"))


# BACK-COMPAT NAME, deliberately kept pointing at the gate rather than deleted: anything that still
# spells the old name gets the NEW behaviour (fail-closed), never the old shape check. It takes the
# authorization header, so a caller that cannot supply one is refused — which is the right answer.
require_org = require_finance_access


# ── companies ────────────────────────────────────────────────────────────────────────────────
@router.get("/companies")
def list_companies(authorization: str = Header(default=""), org_id: str = ORG_ID):
    require_finance_access(org_id, authorization)
    rows = coa.org_companies(sb(), org_id, cols="*")   # canonical entity enumeration (fail closed)
    return {"companies": rows}


class CompanyCreateIn(LaxModel):
    name: str = ""
    legal_name: str = ""
    ein: str = ""


class CompanyUpdateIn(LaxModel):
    name: str = ""
    legal_name: str = ""
    ein: str = ""


@router.post("/companies")
def create_company(body: CompanyCreateIn, authorization: str = Header(default=""), org_id: str = ORG_ID):
    require_finance_access(org_id, authorization)
    name = (body.name or "").strip()
    if not name:
        raise HTTPException(400, "name required")
    row = {"org_id": org_id, "name": name,
           "legal_name": (body.legal_name or name).strip(),
           "ein": (body.ein or "").strip() or None}
    res = sb().schema("commcalc").table("companies").insert(row).execute()
    return {"company": (res.data or [row])[0]}


@router.patch("/companies/{company_id}")
def update_company(company_id: str, body: CompanyUpdateIn, authorization: str = Header(default=""), org_id: str = ORG_ID):
    require_finance_access(org_id, authorization)
    sent = body.model_fields_set
    upd = {k: getattr(body, k) for k in ("name", "legal_name", "ein") if k in sent}
    if not upd:
        raise HTTPException(400, "nothing to update")
    sb().schema("commcalc").table("companies").update(upd) \
        .eq("org_id", org_id).eq("id", company_id).execute()
    return {"ok": True}


# ── stores (registry + current company assignment) ────────────────────────────────────────────
@router.get("/stores")
def list_stores(authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Assignable stores + each store's current company assignment. Sources, canonicalized through
    coa.store_resolver so one physical store never appears twice:
      1. store_mapping (canonical registry, with market),
      2. any already-assigned store_companies address,
      3. stores that appear in the tenant's SALES DATA (raw_sales ∪ daily_sales_feed) — so a tenant
         whose store_mapping was never populated (e.g. a fresh non-Boost tenant like luxelink) still
         sees stores to assign instead of an empty menu. (Was #3 missing → "Companies shows no stores".)"""
    require_finance_access(org_id, authorization)
    client = sb()
    resolve = coa.store_resolver(client, org_id)
    mapping = coa._fetch_all(client, "store_mapping", "store_address,market", {"org_id": org_id})
    assigns = {(_a := (r.get("store_address") or "").strip()): r.get("company_id")
               for r in coa._fetch_all(client, "store_companies", "store_address,company_id", {"org_id": org_id})}
    companies = coa.org_companies(client, org_id)   # canonical entity enumeration (fail closed)
    co_name = {c["id"]: c["name"] for c in companies}
    seen, out = set(), []

    def _push(sa, market, source):
        sa = (sa or "").strip()
        if not sa or sa in seen:
            return
        seen.add(sa)
        cid = assigns.get(sa)
        out.append({"store_address": sa, "market": market,
                    "company_id": cid, "company_name": co_name.get(cid), "source": source})

    for r in mapping:
        _push(r.get("store_address"), r.get("market"), "store_mapping")
    for sa in assigns:
        _push(sa, None, "assigned")
    # sales-derived stores (canonicalized) — collapses onto a mapped address when the resolver knows it,
    # so a mapped store is never duplicated; a genuinely-unmapped store is added under its raw name.
    for tbl in ("raw_sales", "daily_sales_feed"):
        try:
            for r in coa._fetch_all(client, tbl, "store", {"org_id": org_id}, cap=60000):
                _push(resolve(coa._norm_store(r.get("store"))), None, "sales")
        except Exception:
            pass
    out.sort(key=lambda x: x["store_address"])
    return {"stores": out, "companies": companies}


class AssignStoresIn(LaxModel):
    assignments: list = []


@router.post("/companies/assign")
def assign_stores(body: AssignStoresIn, authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Body: {assignments:[{store_address, company_id}]}. Upserts the store→company map."""
    require_finance_access(org_id, authorization)
    rows = body.assignments or []
    client = sb()
    saved = 0
    for r in rows:
        sa = (r.get("store_address") or "").strip()
        if not sa:
            continue
        rec = {"org_id": org_id, "store_address": sa, "company_id": r.get("company_id") or None,
               "updated_at": datetime.now(timezone.utc).isoformat()}
        client.schema("commcalc").table("store_companies").delete() \
            .eq("org_id", org_id).eq("store_address", sa).execute()
        client.schema("commcalc").table("store_companies").insert(rec).execute()
        saved += 1
    return {"saved": saved}


# ── manual journal entries ──────────────────────────────────────────────────────────────────
@router.get("/journal/{period}")
def get_journal(period: str, authorization: str = Header(default=""), org_id: str = ORG_ID):
    require_finance_access(org_id, authorization)
    period = _read_period(period)   # §CORE-66.7 — a read refuses a period it cannot look up
    # EVERY stored spelling (index §19.47) — the page must show the entries the statements use,
    # and the statements read both. A one-spelling read here made the journal page look empty for a
    # month whose entries were saved under the other form.
    rows = (sb().schema("commcalc").table("journal_entries").select("*")
            .eq("org_id", org_id).in_("period", list(_period.period_keys(period)))
            .order("statement").execute().data) or []
    return {"period": period, "entries": rows,
            "account_types": {"pl": sorted(PL_TYPES), "balance_sheet": sorted(BS_TYPES)}}


class PutJournalIn(LaxModel):
    rows: Any = None


@router.put("/journal/{period}")
def put_journal(period: str, body: PutJournalIn, authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Replace all journal entries for the period. Body: {rows:[{statement, account_type,
    account_line, amount, company_id?, store_address?, entry_date?, memo?}]}."""
    require_finance_access(org_id, authorization)
    from app.modules.core.period_gate import refuse_incomplete_period as _refuse_period
    period = _refuse_period(period)   # §CORE-66 — a month with no year is refused, not dated
    pm, py = coa.parse_period(period)
    rows = body.rows or []
    client = sb()
    ins, rejected = [], []
    for r in rows:
        statement = (r.get("statement") or "").strip()
        atype = (r.get("account_type") or "").strip()
        line = (r.get("account_line") or "").strip()
        try:
            amt = float(r.get("amount") or 0)
        except (TypeError, ValueError):
            amt = 0.0
        # An entered amount that silently vanishes is a defect (owner report 2026-09-02) — a row
        # this endpoint cannot accept is now REPORTED back with its reason, never dropped mutely.
        if statement not in ("pl", "balance_sheet") or not line:
            rejected.append({"account_line": line or "(blank)",
                             "reason": "missing account line" if not line
                             else f"unknown statement '{statement}'"})
            continue
        if statement == "pl" and atype not in PL_TYPES:
            rejected.append({"account_line": line, "reason": f"P&L type must be one of {sorted(PL_TYPES)}"})
            continue
        if statement == "balance_sheet" and atype not in BS_TYPES:
            rejected.append({"account_line": line,
                             "reason": f"Balance-sheet type must be one of {sorted(BS_TYPES)}"})
            continue
        ins.append({"org_id": org_id, "period": _period.canonical_period(period),
                    "period_month": pm, "period_year": py,
                    "company_id": r.get("company_id") or None,
                    "store_address": (r.get("store_address") or "").strip() or None,
                    "entry_date": (r.get("entry_date") or None),
                    "statement": statement, "account_type": atype, "account_line": line,
                    "amount": amt, "memo": (r.get("memo") or "").strip() or None})
    # REPLACE means replace: purge EVERY spelling of this month before inserting, and insert under
    # the canonical one. The purge used to be `.eq("period", period)`, so saving the journal as
    # '2026-09' left the 'September 2026' rows of the same month in place — and because
    # `coa.journal_rows` correctly reads BOTH spellings, every one of those hand-entered amounts was
    # then counted TWICE on the statements (owner report 2026-10-06; index §19.47).
    client.schema("commcalc").table("journal_entries").delete() \
        .eq("org_id", org_id).in_("period", list(_period.period_keys(period))).execute()
    for i in range(0, len(ins), 500):
        client.schema("commcalc").table("journal_entries").insert(ins[i:i + 500]).execute()
    # Advisory: which entries resolved to a company (saved company_id, or the typed designation in
    # the store/memo text — balance_sheet.journal_company_matcher). Display-only; the statements
    # apply the same matcher at assembly time, so this just lets the UI confirm the attribution.
    resolved = []
    try:
        from app.modules.account import balance_sheet as _bs
        companies = coa.org_companies(client, org_id)   # canonical entity enumeration
        co_name = {c["id"]: c["name"] for c in companies}
        matcher = _bs.journal_company_matcher(companies)
        for e in ins:
            cid = _bs.entry_company(e, matcher)
            resolved.append({"account_line": e["account_line"], "amount": e["amount"],
                            "company": co_name.get(cid)})
    except Exception:
        resolved = []
    return {"saved": len(ins), "period": period, "rejected": rejected, "resolved": resolved}


# ── editable inventory value (real-time b2bsoft Inventory Aging → Balance Sheet) ───────────────
@router.get("/inventory-values")
def list_inventory_values(authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Per-store inventory value for the Balance Sheet: the swept value (b2bsoft Inventory
    Aging), an optional manual override, and the effective value used on the BS
    (manual_value if set, else swept_value). Lists every canonical store so any can be edited.
    Also returns the b2bsoft sweep status (no secrets)."""
    require_finance_access(org_id, authorization)
    client = sb()
    resolve = coa.store_resolver(client, org_id)
    by_store = {}
    try:
        for r in coa._fetch_all(client, "inventory_value",
                                "store,swept_value,manual_value,as_of_date,source,note",
                                {"org_id": org_id}):
            st = resolve(coa._norm_store(r.get("store"))) or coa._norm_store(r.get("store"))
            if not st:
                continue
            by_store[st] = {"store": st, "swept_value": r.get("swept_value"),
                            "manual_value": r.get("manual_value"), "as_of_date": r.get("as_of_date"),
                            "source": r.get("source"), "note": r.get("note")}
    except Exception:
        pass
    # include every canonical store (so the grid lists them all, even with no value yet)
    for m in coa._fetch_all(client, "store_mapping", "store_address", {"org_id": org_id}):
        sa = coa._norm_store(m.get("store_address"))
        if sa and sa not in by_store:
            by_store[sa] = {"store": sa, "swept_value": None, "manual_value": None,
                            "as_of_date": None, "source": None, "note": None}
    out = []
    for v in by_store.values():
        mv, sv = v["manual_value"], v["swept_value"]
        v["effective"] = mv if mv is not None else sv
        v["effective_source"] = "manual" if mv is not None else ("b2bsoft" if sv is not None else None)
        out.append(v)
    out.sort(key=lambda x: x["store"])

    sweep = None
    try:
        cfg = (client.schema("commcalc").table("b2b_sweep_config")
               .select("enabled,frequency,hour,timezone,last_run_at,last_status,last_detail,"
                       "next_run_at,portal_user").eq("org_id", org_id).execute().data or [None])[0]
        if cfg:
            sweep = {k: cfg.get(k) for k in ("enabled", "frequency", "hour", "timezone",
                                             "last_run_at", "last_status", "last_detail", "next_run_at")}
            sweep["has_credentials"] = bool(cfg.get("portal_user"))
    except Exception:
        pass
    payload = {"rows": out, "sweep": sweep,
               "total_effective": round(sum(coa.safe_float(r["effective"]) for r in out), 2)}
    # WHICH ROWS IS THIS FIGURE? (§CORE-17.3w) The declaration is read-only over the payload above
    # and the panel's figure is `total_effective` DEREFERENCED, so the drill-down cannot be a second
    # opinion about the total — including where that total follows a precedence the Balance Sheet
    # does not (reported as defect 1 in the declaration's docstring).
    payload["drilldown"] = _inv_drill.value_drilldowns(payload)
    return payload


class PutInventoryValuesIn(LaxModel):
    rows: Any = None


@router.put("/inventory-values")
def put_inventory_values(body: PutInventoryValuesIn, authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Set/clear the manual inventory override per store. Body: {rows:[{store, manual_value,
    note?}]}. manual_value null/'' clears the override (the swept value then drives the BS).
    Never touches swept_value. Re-compute statements to apply to a stored Balance Sheet."""
    require_finance_access(org_id, authorization)
    client = sb()
    saved = 0
    for r in (body.rows or []):
        st = coa._norm_store(r.get("store"))
        if not st:
            continue
        mv = r.get("manual_value")
        if mv in (None, "", "null"):
            mv = None
        else:
            try:
                mv = round(float(mv), 2)
            except (TypeError, ValueError):
                continue
        rec = {"org_id": org_id, "store": st, "manual_value": mv,
               "note": (r.get("note") or "").strip() or None,
               "updated_at": datetime.now(timezone.utc).isoformat()}
        client.schema("commcalc").table("inventory_value").upsert(rec, on_conflict="org_id,store").execute()
        saved += 1
    return {"saved": saved}


# ── per-org accounting config (booking rates — mig 611) ────────────────────────────────────────
def _device_cost_basis_config(client, org_id):
    """The resolved DEVICE-COST basis for the finance-config screen (mig 1041): what the org has
    SET, what its carrier PRESET says, what therefore RESOLVES, and every consequence of it. Reads
    the ONE home (`device_cogs.load_basis`) — this endpoint has no opinion of its own and does not
    read `device_cogs_mode`. Read-only and best-effort."""
    from app.modules.account import device_cogs as _dc
    out = {"bases": list(_dc.DEVICE_COST_BASES)}
    try:
        resolved = _dc.load_basis(client, org_id)
        out.update({"resolved": resolved,
                    "resolved_basis": resolved["basis"],
                    "source": resolved["source"],
                    "suppresses_cash_cogs_line": resolved["suppress_cash_cogs"],
                    "forces_ledger_inventory": resolved["ledger_inventory"],
                    "double_book_risk": resolved["double_book_risk"]})
    except Exception as e:
        out["note"] = f"unavailable: {type(e).__name__}"
    # mig 1069 — WHICH STORE carries a handset's cost (§70). A second, independent declaration on
    # the same screen: the basis above says WHAT a handset costs, this says WHOSE cost it is. Both
    # read their one home; this endpoint has no opinion of its own.
    try:
        _store = _dc.load_device_cost_store_basis(client, org_id)
        out["store_bases"] = list(_dc.DEVICE_COST_STORE_BASES)
        out["store"] = _store
        out["moves_cost_to_activating_store"] = bool(_store["move"])
    except Exception as e:
        out["store_note"] = f"unavailable: {type(e).__name__}"
    return out


def _distributor_payable_config(client, org_id):
    """The resolved distributor-payable mapping for the tenant-setup / finance-config screen:
    what the org has SET, what its carrier PRESET says, what therefore RESOLVES, and the valid
    choices. Read-only and best-effort — a settings read never 500s on a config probe."""
    from app.modules.account import balance_sheet as _bs
    out = {"bases": list(_bs.DISTRIBUTOR_PAYABLE_BASES),
           "basis_default_line": dict(_bs.PAYABLE_BASIS_DEFAULT_LINE),
           "open_statuses_default": list(_bs.ASSET_LEDGER_OPEN_STATUSES_DEFAULT)}
    try:
        cfg = _bs.load_bs_config(client, org_id)
        preset = statement_engine.carrier_payable_preset(client, org_id)
        basis = _bs.resolve_payable_basis(cfg["distributor_payable_basis"], preset,
                                          bool(cfg["handset_payable_order_types"]))
        spec = statement_engine.bs_spec()
        out.update({
            "org_basis": cfg["distributor_payable_basis"],
            "carrier_preset_basis": preset or "",
            "resolved_basis": basis,
            "org_line": cfg["distributor_payable_line"] or "",
            "resolved_line": _bs.resolve_payable_line(basis, cfg["distributor_payable_line"],
                                                      [k for k, *_ in spec]),
            "asset_ledger_open_statuses": cfg["asset_ledger_open_statuses"],
            "line_options": [{"key": k, "label": lbl}
                             for k, lbl, sect, *_ in spec if sect == "liability"],
            "source": ("org override" if cfg["distributor_payable_basis"]
                       else ("carrier preset" if preset
                             else ("declared marketplace families"
                                   if cfg["handset_payable_order_types"] else "default (off)")))})
    except Exception as e:
        out["note"] = f"unavailable: {type(e).__name__}"
    return out


@router.get("/config")
def get_config(authorization: str = Header(default=""), org_id: str = ORG_ID):
    """This tenant's finance/accounting config (currently the accessory COGS %). Returns the resolved
    values with the historical Boost defaults filled in, so a tenant with no saved row reads the same
    0.20 the code used to hard-code. `is_default` tells the UI whether a row has been explicitly saved."""
    require_finance_access(org_id, authorization)
    cfg = coa._account_config(sb(), org_id)
    saved = False
    try:
        saved = bool((sb().schema("commcalc").table("account_config").select("org_id")
                      .eq("org_id", org_id).limit(1).execute().data))
    except Exception:
        saved = False
    # RULE THREE (pick-don't-type): the service-fee picker offers the product descriptions this tenant's
    # OWN sales actually carry — never a typed string, never a hard-coded vendor name. Capped and
    # frequency-ordered so the list stays usable; failure degrades to an empty option list (the saved
    # picks still render), never a 500 on a settings read.
    options = []
    try:
        from collections import Counter as _C
        seen = _C()
        for t in ("raw_sales", "daily_sales_feed"):
            try:
                for r in (sb().schema("commcalc").table(t).select("product_desc")
                          .eq("org_id", org_id).limit(100000).execute().data) or []:
                    p = str(r.get("product_desc") or "").strip()
                    if p:
                        seen[p] += 1
            except Exception:
                continue
        options = [p for p, _ in seen.most_common(400)]
    except Exception:
        options = []
    # RULE THREE for the PAYROLL-NAME picker too (mig 621, owner ruling K2): the options are the
    # tenant's OWN `store_expenses.expense_name` values, so a name can never be mistyped into a list
    # that then silently matches nothing. Frequency-ordered; a failure degrades to an empty option
    # list (saved picks still render) rather than a 500 on a settings read.
    payroll_options = []
    try:
        from collections import Counter as _C2
        seen2 = _C2()
        for r in (sb().schema("commcalc").table("store_expenses").select("expense_name")
                  .eq("org_id", org_id).limit(100000).execute().data) or []:
            n = str(r.get("expense_name") or "").strip()
            if n:
                seen2[n] += 1
        payroll_options = [n for n, _ in seen2.most_common(300)]
    except Exception:
        payroll_options = []
    return {"org_id": org_id,
            "config": {**cfg,
                       "service_fee_products": cfg["service_fee_products_list"],
                       "payroll_expense_names": cfg["payroll_expense_names_list"]},
            "is_default": not saved,
            "service_fee_product_options": options,
            "payroll_expense_name_options": payroll_options,
            "defaults": {"accessory_cogs_pct": coa.ACCESSORY_COGS_PCT, "service_fee_products": [],
                         "payroll_expense_names": [], "payroll_expense_routes": {},
                         "device_cogs_mode": "off"},
            # mig 954 — the distributor-payable tenant mapping, RESOLVED (so the setup screen shows
            # what a tenant that has set nothing will actually book, not a blank), with the
            # pick-don't-type option lists for both the basis and its target line.
            "distributor_payable": _distributor_payable_config(sb(), org_id),
            # mig 1041 — THE ONE device-cost basis, RESOLVED, with every consequence it carries.
            "device_cost": _device_cost_basis_config(sb(), org_id)}


class AccountPutConfigIn(LaxModel):
    accessory_cogs_pct: Any = None
    service_fee_products: Any = None
    payroll_expense_names: Any = None
    payroll_expense_routes: Any = None
    device_cogs_mode: Any = None
    # mig 1041 — THE ONE device-cost basis (owner report 2026-10-03). MONEY-TOUCHING.
    device_cost_basis: Any = None
    # mig 1069 — WHICH STORE carries a handset's cost (owner directive 2026-10-10). MONEY-TOUCHING.
    device_cost_store_basis: Any = None
    # mig 954 — the TENANT-SETUP mapping (owner directive 2026-09-04 §C: "these should be mapped
    # when setting up the new tenant for proper reporting")
    distributor_payable_basis: Any = None
    distributor_payable_line: Any = None
    asset_ledger_open_statuses: Any = None
    # mig 1122 — WHICH SOURCE IS THIS TENANT'S SALARY AUTHORITY (owner ruling 2026-11-16,
    # §ACCOUNT-06). MONEY-TOUCHING: it decides which figure the P&L's `wages` line carries.
    payroll_authority_source: Any = None


@router.put("/config")
def put_config(body: AccountPutConfigIn, authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Set this tenant's finance/accounting config. Body may carry either knob, independently:
      accessory_cogs_pct    0..1 — accessory COGS as a fraction of gross accessory sales.
      service_fee_products  [str] — sale-line products that are FEE INCOME to the store (mig 613),
                            booked to the `service_income` revenue line at full price with no COGS.
      payroll_expense_names [str] — expense names that ARE payroll (mig 621, ruling K2). Any such row
                            makes payroll authoritative and SUPPRESSES the shifts x rate estimate.
      payroll_expense_routes {name: 'wages'|'payroll_expenses'} — optional per-name line override.
                            Moves a dollar between two OPEX lines; never changes net income.
      device_cogs_mode      'off'|'auto'|'invoice'|'pos' (mig 621, ruling K3). 'off' = POS-only
                            (default, pre-621). 'auto' = invoice-first with a POS fallback.
                            'invoice' = never fall back to POS (POS cost on a subsidised handset is
                            NEGATIVE). See device_cogs.py.
    A key that is ABSENT is left untouched. MONEY-TOUCHING — both move reported revenue / Gross Profit;
    RECOMPUTE the period statements afterward for either to take effect on the stored P&L."""
    require_finance_access(org_id, authorization)
    cur = coa._account_config(sb(), org_id)
    row = {"org_id": org_id, "updated_at": datetime.now(timezone.utc).isoformat()}
    # PARTIAL SAVE: each knob is written only when the body actually carries it, so the service-fee
    # picker cannot silently rewrite the accessory COGS % (and vice-versa). An absent key keeps the
    # tenant's current value; this endpoint used to REQUIRE accessory_cogs_pct on every call.
    if "accessory_cogs_pct" in body.model_fields_set:
        try:
            pct = float(body.accessory_cogs_pct)
        except (TypeError, ValueError):
            raise HTTPException(400, "accessory_cogs_pct must be a number between 0 and 1")
        if not (0 <= pct <= 1):
            raise HTTPException(400, "accessory_cogs_pct must be between 0 and 1 (e.g. 0.20 = 20%)")
        row["accessory_cogs_pct"] = round(pct, 6)
    else:
        row["accessory_cogs_pct"] = round(float(cur["accessory_cogs_pct"]), 6)
    if "service_fee_products" in body.model_fields_set:
        raw = body.service_fee_products or []
        if not isinstance(raw, list):
            raise HTTPException(400, "service_fee_products must be a list of product descriptions")
        # de-duplicate case-insensitively but KEEP the observed spelling (it is what the picker shows)
        picked, seen = [], set()
        for p in raw:
            s = str(p or "").strip()
            if s and s.lower() not in seen:
                seen.add(s.lower())
                picked.append(s)
        row["service_fee_products"] = picked
    # ── OWNER RULING K2 (mig 621) — which expense names ARE payroll ─────────────────────────────
    # Listing a name makes payroll AUTHORITATIVE for the period and SUPPRESSES the StoreOps
    # shifts×rate estimate. That is the whole point: luxelink keys payroll by hand, so it was getting
    # a $145,358.27 estimate ON TOP of $108,430.59 of real salary rows.
    if "payroll_expense_names" in body.model_fields_set:
        raw = body.payroll_expense_names or []
        if not isinstance(raw, list):
            raise HTTPException(400, "payroll_expense_names must be a list of expense names")
        picked, seen = [], set()
        for n in raw:
            s = str(n or "").strip()
            if s and s.lower() not in seen:
                seen.add(s.lower())
                picked.append(s)
        row["payroll_expense_names"] = picked
    if "payroll_expense_routes" in body.model_fields_set:
        raw = body.payroll_expense_routes or {}
        if not isinstance(raw, dict):
            raise HTTPException(400, "payroll_expense_routes must be a {expense name: line} object")
        routes = {}
        for k, v in raw.items():
            name, lk = str(k or "").strip(), str(v or "").strip()
            if not name:
                continue
            if lk not in ("wages", "payroll_expenses"):
                raise HTTPException(
                    400, f"payroll_expense_routes['{name}'] must be 'wages' or 'payroll_expenses'")
            routes[name] = lk
        row["payroll_expense_routes"] = routes
    # ── OWNER RULING K3 (mig 621) — device COGS recognition mode ────────────────────────────────
    if "device_cogs_mode" in body.model_fields_set:
        mode = str(body.device_cogs_mode or "").strip()
        if mode not in ("off", "auto", "invoice", "pos"):
            raise HTTPException(400, "device_cogs_mode must be one of: off, auto, invoice, pos")
        row["device_cogs_mode"] = mode
    # mig 1041 — THE ONE DEVICE-COST BASIS. Declaring 'asset_ledger' moves the handset from the
    # point-of-sale figure to the distributor's per-unit charge at sale, takes the PayGo CASH line
    # out of COGS, and books the BS inventory line from the same ledger — one declaration, three
    # inseparable consequences (`device_cogs.resolve_device_cost_basis`). MONEY-TOUCHING: every
    # period computed afterwards RESTATES, so the caller must recompute and the owner must approve.
    # An EXPLICIT null clears it back to "not declared", which restores the pre-1041 behaviour.
    if "device_cost_basis" in body.model_fields_set:
        from app.modules.account import device_cogs as _dccfg
        if body.device_cost_basis in (None, ""):
            row["device_cost_basis"] = None
        else:
            b = str(body.device_cost_basis).strip().lower()
            if b not in _dccfg.DEVICE_COST_BASES:
                raise HTTPException(400, "device_cost_basis must be one of: "
                                         + ", ".join(_dccfg.DEVICE_COST_BASES))
            row["device_cost_basis"] = b
    # mig 1069 — WHICH STORE CARRIES THE COST (§70). Declaring 'activating' makes a handset's cost
    # follow the store the CARRIER PAID, for the devices §65's per-device reconciliation PROVED were
    # activated elsewhere; everything it could not measure stays on the distributor ledger's store
    # and is reported. MONEY-TOUCHING and PER-STORE: the company total does not move (every dollar
    # leaves one store and lands on another), but each store's gross profit RESTATES, so the caller
    # must recompute and the owner must approve. An EXPLICIT null clears it back to "not declared".
    if "device_cost_store_basis" in body.model_fields_set:
        from app.modules.account import device_cogs as _dcscfg
        if body.device_cost_store_basis in (None, ""):
            row["device_cost_store_basis"] = None
        else:
            b = str(body.device_cost_store_basis).strip().lower()
            if b not in _dcscfg.DEVICE_COST_STORE_BASES:
                raise HTTPException(400, "device_cost_store_basis must be one of: "
                                         + ", ".join(_dcscfg.DEVICE_COST_STORE_BASES))
            row["device_cost_store_basis"] = b
    # ── TENANT-SETUP MAPPING (owner directive 2026-09-04 §C, mig 954) ───────────────────────────
    # Which feed answers "what do we owe the distributor", and which Balance-Sheet line it books to
    # (a per-tenant COST-CENTRE choice, §B). MONEY-TOUCHING — the caller must recompute afterwards.
    # An absent key is untouched; an EXPLICIT null clears the column back to carrier-preset default.
    from app.modules.account import balance_sheet as _bscfg
    if "distributor_payable_basis" in body.model_fields_set:
        b = str(body.distributor_payable_basis or "").strip().lower()
        if body.distributor_payable_basis in (None, ""):
            row["distributor_payable_basis"] = None      # ⇒ resolve from the carrier preset
        elif b not in _bscfg.DISTRIBUTOR_PAYABLE_BASES:
            raise HTTPException(400, "distributor_payable_basis must be one of: "
                                     + ", ".join(_bscfg.DISTRIBUTOR_PAYABLE_BASES))
        else:
            row["distributor_payable_basis"] = b
    if "distributor_payable_line" in body.model_fields_set:
        lk = str(body.distributor_payable_line or "").strip()
        if lk:
            valid = {k for k, _lbl, sect, *_ in statement_engine.bs_spec() if sect == "liability"}
            if lk not in valid:
                raise HTTPException(400, "distributor_payable_line must be a balance-sheet "
                                         "LIABILITY line key: " + ", ".join(sorted(valid)))
        row["distributor_payable_line"] = lk or None
    if "asset_ledger_open_statuses" in body.model_fields_set:
        raw = body.asset_ledger_open_statuses or []
        if not isinstance(raw, list):
            raise HTTPException(400, "asset_ledger_open_statuses must be a list of ledger statuses")
        picked, seen = [], set()
        for n in raw:
            t = str(n or "").strip()
            if t and t.lower() not in seen:
                seen.add(t.lower())
                picked.append(t)
        row["asset_ledger_open_statuses"] = picked or None
    # ── WHICH SOURCE IS THIS TENANT'S SALARY AUTHORITY (mig 1122, owner ruling 2026-11-16) ──────
    # *"the typer paytol was only for reference take it out, only use that if the store is not
    # running payroll"*, with a per-tenant switch so a tenant still on the typed sheet can ask for
    # ruling K2 back. The VALUES and the resolution are `labour_coverage`'s, never respelled here
    # (§ACCOUNT-06); an EXPLICIT null clears the column back to the house default. MONEY-TOUCHING —
    # the caller must recompute afterwards.
    if "payroll_authority_source" in body.model_fields_set:
        from app.modules.commcalc import labour_coverage as _lcov
        if body.payroll_authority_source in (None, ""):
            row["payroll_authority_source"] = None       # ⇒ the house default (the Payroll Report)
        else:
            a = str(body.payroll_authority_source).strip().lower()
            if a not in _lcov.PAYROLL_AUTHORITIES:
                raise HTTPException(400, "payroll_authority_source must be one of: "
                                         + ", ".join(_lcov.PAYROLL_AUTHORITIES))
            row["payroll_authority_source"] = a
    try:
        sb().schema("commcalc").table("account_config").upsert(row, on_conflict="org_id").execute()
    except Exception as e:
        raise HTTPException(500, f"save failed — run migration 611/621 first: {e}")
    _new = coa._account_config(sb(), org_id)
    return {"ok": True, "org_id": org_id,
            "config": {**_new,
                       "service_fee_products": _new["service_fee_products_list"],
                       "payroll_expense_names": _new["payroll_expense_names_list"]}}


# ── compute (build + persist all snapshots) ───────────────────────────────────────────────────
@router.post("/compute/{period}")
async def compute(period: str, authorization: str = Header(default=""), org_id: str = ORG_ID):
    require_finance_access(org_id, authorization)
    try:
        # SEV-1 2026-07-30 — compute_and_store() is SYNCHRONOUS and blocking end to end (dozens of
        # Supabase round-trips plus, when ANTHROPIC_API_KEY is set, one Claude narrative call). Called
        # directly from this `async def` it ran ON the single uvicorn event loop, so a slow compute
        # stalled EVERY endpoint; with the SDK's 600s x 2-retry default that was a ~30-minute
        # platform-wide freeze from one request (same failure that hit /helpdesk/ai-assist).
        # run_in_threadpool moves the identical sync code to a worker thread: same calls, same order,
        # same exceptions, byte-identical numbers — the loop just stays free to serve other requests.
        # 2026-09-02 (owner balance-sheet defects): compute now runs through
        # statement_engine.compute_and_store — the same deterministic assembly PLUS the
        # balance-sheet truths (handset payables, inventory basis, fixed journal company scoping,
        # dual-spelling journal read) and a stored Cash Flow. engine.compute_and_store remains
        # untouched for compatibility; defaults are byte-identical (harness_statement_engine.py).
        return await run_in_threadpool(statement_engine.compute_and_store, sb(), org_id, period)
    except Exception as e:
        raise HTTPException(500, f"compute failed: {type(e).__name__}: {e}")


# ── scheduled auto-recompute (called by Supabase pg_cron via pg_net) ───────────────────────────
def _ensure_account_recompute_cron():
    """Self-register the GLOBAL statement-recompute pg_cron job (mig 940) so no one runs SQL by
    hand — called from the main.py startup hook on EVERY boot, exactly like the email-sweep cron
    (mig 922 / the 2026-08-25→09-01 dead-cron incident). Reads the backend's own API URL + notify
    secret from settings and calls the idempotent commcalc.ensure_account_recompute_cron RPC as
    service_role, re-embedding the CURRENT secret on every deploy (survives rotations, self-heals a
    lost job).

    NON-FATAL by design: a missing secret, the RPC not present (mig 940 not applied yet), or
    pg_cron/pg_net not installed just means auto-scheduling is skipped — boot still succeeds, and
    the staleness banner's Recompute button still works. Returns the RPC's status string (or None).
    Deterministic books: the cron only changes WHEN compute runs, never WHAT it computes."""
    try:
        url = (getattr(settings, "API_PUBLIC_URL", "") or "").strip()
        secret = (getattr(settings, "NOTIFY_RUN_SECRET", "") or "").strip()
        if not url or not secret:
            return "skipped: API_PUBLIC_URL or NOTIFY_RUN_SECRET not set"
        res = sb().schema("commcalc").rpc(
            "ensure_account_recompute_cron", {"p_url": url, "p_secret": secret}).execute()
        return res.data if isinstance(res.data, str) else (res.data or None)
    except Exception as e:
        print(f"WARN _ensure_account_recompute_cron skipped: {e}")
        return None


@router.post("/run-due")
async def run_due(x_notify_secret: str = Header(default=""), only_org: str = "", force: bool = False):
    """Recompute the current + prior period statements for every tenant with account data, but only
    where STALE (never computed, or a fresh upload landed since) — so a new tenant's books stop
    reading {"computed": false} and existing tenants' statements track their own uploads. Idempotent
    and cheap on a quiet tick. Secret-guarded (same x-notify-secret / NOTIFY_RUN_SECRET as
    /notify/run-due); each tenant runs under core.run_for_tenant (money_scope="none"). `only_org`
    targets a single tenant; `force=true` recomputes regardless of staleness. This changes WHEN
    compute runs, never WHAT it computes."""
    if not verify_notify_secret(x_notify_secret):
        raise HTTPException(403, "forbidden")
    # SEV-1 2026-07-30 — same reason as /compute, and worse here: this sweep walks EVERY tenant x 2
    # periods, so it is N x (all the blocking Supabase work + one Claude narrative). On the event loop
    # a single slow tick froze the whole backend. Off to a worker thread; the sweep itself is
    # unchanged (still sequential, still one tenant at a time, still WHEN not WHAT).
    return await run_in_threadpool(autocompute.recompute_due, sb(),
                                   only_org=(only_org or None), force=force)


# ── read snapshots ────────────────────────────────────────────────────────────────────────────
def _scope_display(scope_key, stored_label, org_id):
    """The scope's DISPLAY NAME for a statement read — `coa.scope_display_label` (THE one home,
    §13b.1) over this org's canonical entity inventory. Owner report 2026-10-03: every statement
    surface used to render `scope_label || scope_key`, so a missing or stale stored label showed the
    user `company:<uuid>`. The stored label is now only a fallback; the raw key is never rendered."""
    return coa.scope_display_label(scope_key, stored_label, coa.org_companies(sb(), org_id))


def _read(period, st_type, scope, org_id):
    """One stored statement — EVERY spelling of the month, NEWEST first (index §19.47). A
    one-spelling read returned None for a month computed under the other form, and `rows[0]` was
    row order once both existed.

    DEREFERENCED, not re-derived (index §58.9): the read itself is
    `statement_filter.scope_snapshot`, the one home this page shares with the executive dashboard
    and with every report that quotes the books' net income. A third copy of it was reading the
    wrong period spelling and showing nothing at all."""
    from app.modules.account import statement_filter as _sf
    return _sf.scope_snapshot(sb(), org_id, period, st_type, scope)


def _filtered_read(period, st_type, scope, stores, markets, org_id):
    """RULE FIVE (§3d) store/market filter for the AGGREGATED statements: re-attribute the P&L / BS
    to the selected store(s) by SUMMING the per-store snapshots (read-only; no money recompute). Only
    reached when a store OR market filter is active — with no filter the caller returns the stored
    snapshot byte-for-byte (behaviour unchanged). Company-wide lines read $0 here (documented note)."""
    from app.modules.account import statement_filter
    base = _read(period, st_type, "consolidated", org_id)   # for staleness + line skeleton
    stale = autocompute.staleness(sb(), org_id, period,
                                  computed_at=(base.get("computed_at") if base else None))
    if not base:
        return {"period": period, "scope": "filtered", "computed": False, "filtered": True,
                "scope_display": _scope_display("filtered", None, org_id), **stale}
    f = statement_filter.filtered_statement(sb(), org_id, period, st_type, scope, stores, markets)
    return {"period": period, "computed": True, "narrative": None, "model": None,
            # The completeness verdict is a fact about the FEEDS behind the month, not about the
            # stores a filter selected, so a filtered read quotes the same verdict the unfiltered
            # statement carries (§ACCOUNT-10) rather than claiming none.
            "crosscheck_ok": None, "completeness": analysis.pl_completeness(base.get("payload") or {}),
            **f, **stale,
            "scope_display": _scope_display(f.get("scope_key") or "filtered",
                                            f.get("scope_label"), org_id)}


def pl_single_month(period, scope="consolidated", stores="", markets="", org_id=ORG_ID):
    """THE single-month P&L read — what `/accounts/pl` shows for ONE month, one company / store scope,
    one store / market filter. Every caller that wants "the P&L for a month" (the page's own
    `GET /account/pl/{period}` and the month-range export `GET /account/pl-range`) goes through here,
    so a month in a range can never differ from that month viewed alone (index §4c; the lock
    `harness_pl_range_lock.py` fails the build if a multi-month path computes lines any other way).
    Org-scoped: every read below carries `org_id`. Behaviour is byte-identical to the pre-2026-09-26
    inline body of `get_pl`."""
    if (stores or "").strip() or (markets or "").strip():
        return _filtered_read(period, "pl", scope, stores, markets, org_id)
    row = _read(period, "pl", scope, org_id)
    # Staleness banner: computed_at + the newest relevant ingest so the page can prompt a recompute
    # when a fresh upload has landed since (or the books were never computed). Never changes numbers.
    stale = autocompute.staleness(sb(), org_id, period, computed_at=(row.get("computed_at") if row else None))
    if not row:
        return {"period": period, "scope": scope, "computed": False,
                "scope_display": _scope_display(scope, None, org_id), **stale}
    return {"period": period, "scope": scope, "computed": True,
            "scope_display": _scope_display(scope, row.get("scope_label"), org_id),
            "statement": row["payload"], "narrative": row.get("narrative"),
            # HOW COMPLETE THESE FIGURES ARE (owner report 2026-12-26, index §ACCOUNT-10). A
            # DIFFERENT question from `stale`: staleness asks whether something has landed since we
            # computed, this asks whether every feed behind the lines had reached the period at all.
            # December 2026 was computed minutes earlier and was still missing 17 days of device
            # cost. Derived through `analysis.pl_completeness` — the SAME home the hub and the Gross
            # Profit report read — so the three screens cannot differ on this either.
            "completeness": analysis.pl_completeness(row["payload"] or {}),
            "model": row.get("model"), "crosscheck_ok": row.get("crosscheck_ok"), **stale}


@router.get("/pl/{period}")
async def get_pl(period: str, scope: str = "consolidated", stores: str = "", markets: str = "",
                 authorization: str = Header(default=""), org_id: str = ORG_ID):
    require_finance_access(org_id, authorization)
    period = _read_period(period)   # §CORE-66.7 — a read refuses a period it cannot look up
    return pl_single_month(period, scope, stores, markets, org_id)


@router.get("/pl-range")
async def get_pl_range(period_from: str, period_to: str = "", scope: str = "consolidated",
                       stores: str = "", markets: str = "", authorization: str = Header(default=""), org_id: str = ORG_ID):
    """THE P&L OVER A MONTH RANGE (owner 2026-09-26: "also need the p&L report to be exported for multiple
    months … all these need to be platform wide"). READ-ONLY; any org, any company / store scope, any store /
    market filter — the same parameters `GET /account/pl/{period}` takes.

    The months come from THE one enumeration (`_period.month_range`, capped at `pl_range.MAX_MONTHS`); each
    month is `pl_single_month(month, …)` — the single-month P&L read itself, so every column equals that
    month on the P&L page to the cent (never a second derivation). `pl_range.assemble` lays the months side
    by side: the page's line order and drill rows, one column per month, and a Total that is only the sum of
    the months. A month never computed is a blank column named in `missing_months` (never $0.00). 400 on an
    unparseable, reversed or over-long range. Index §4c."""
    require_finance_access(org_id, authorization)
    period_from = _read_period(period_from)
    period_to = _read_period(period_to)   # §CORE-66.7 — a read refuses a period it cannot look up
    from app.modules.account import _period, pl_range
    try:
        months = _period.month_range(period_from, period_to or period_from, pl_range.MAX_MONTHS)
    except ValueError as e:
        raise HTTPException(400, str(e))

    def _run():
        per_month = {}
        for m in months:
            per_month[m] = pl_single_month(m, scope, stores, markets, org_id)
        return pl_range.assemble(months, per_month)

    # Same SEV-1 worker-thread rule as /compute: N months of Supabase reads stay off the event loop.
    out = await run_in_threadpool(_run)
    # the export layout travels WITH the grid, so the page's Excel / CSV / PDF and the scheduled report render
    # the one layout `pl_range.export_sheet` owns — no renderer lays the months out a second time.
    return {"period_from": months[0], "period_to": months[-1], "scope": scope, **out,
            "scope_display": _scope_display(scope, out.get("scope_label"), org_id),
            "sheets": [pl_range.export_sheet(out), pl_range.notes_sheet(out)]}


@router.get("/balance-sheet/{period}")
async def get_bs(period: str, scope: str = "consolidated", stores: str = "", markets: str = "",
                 authorization: str = Header(default=""), org_id: str = ORG_ID):
    """The Balance Sheet for one period and scope, with WHERE EVERY FIGURE ON IT CAME FROM
    (§CORE-17.3j): `drilldown` carries a panel per section subtotal, a panel per line, and one each
    for Liabilities + Equity and the imbalance — folded from the SAME `statement` payload this
    response serves, so a figure and its evidence cannot be two arithmetics.

    NO NARROWING IS NEEDED HERE. The store/market filter on this report is SERVER-side
    (`_filtered_read` sums the matched per-store snapshots), so the panels are folded over exactly
    the statement the screen is showing, filtered or not. See `account/statement_drilldown.py` for
    what a line can and cannot name — a stored statement does not record which feed each line was
    read out of, which is stated rather than guessed."""
    require_finance_access(org_id, authorization)
    period = _read_period(period)   # §CORE-66.7 — a read refuses a period it cannot look up
    if (stores or "").strip() or (markets or "").strip():
        return _with_statement_drilldown(
            _filtered_read(period, "balance_sheet", scope, stores, markets, org_id),
            "balance_sheet")
    row = _read(period, "balance_sheet", scope, org_id)
    stale = autocompute.staleness(sb(), org_id, period, computed_at=(row.get("computed_at") if row else None))
    if not row:
        return {"period": period, "scope": scope, "computed": False,
                "scope_display": _scope_display(scope, None, org_id), **stale}
    return _with_statement_drilldown(
        {"period": period, "scope": scope, "computed": True,
         "scope_display": _scope_display(scope, row.get("scope_label"), org_id),
         "statement": row["payload"], "narrative": row.get("narrative"),
         "model": row.get("model"), "crosscheck_ok": row.get("crosscheck_ok"), **stale},
        "balance_sheet")


def _with_statement_drilldown(resp, st_type):
    """WHERE EVERY FIGURE ON A STATEMENT SCREEN CAME FROM (§CORE-17.3j) — attached in ONE place for
    both statement reads and both of the Balance Sheet's two paths, so a drill-down cannot exist on
    the unfiltered read and go missing on the filtered one.

    Tied against the `statement` payload THIS RESPONSE SERVES, never a second read of it. A period
    that was never computed carries no statement and therefore no panels — a figure nobody produced
    has no rows behind it."""
    from app.modules.account import statement_drilldown as _sd
    st = (resp or {}).get("statement")
    if not st:
        return resp
    resp["drilldown"] = (_sd.balance_sheet_drilldowns(st) if st_type == "balance_sheet"
                         else _sd.cash_flow_drilldowns(st))
    return resp


@router.get("/cash-flow/{period}")
async def get_cf(period: str, scope: str = "consolidated", authorization: str = Header(default=""), org_id: str = ORG_ID):
    """The stored derived Cash Flow snapshot (statement_type 'cash_flow', written by
    statement_engine.compute_and_store alongside the P&L / Balance Sheet). Not computed yet ⇒
    {"computed": false} with the staleness block, same contract as the other statement reads.

    `drilldown` (§CORE-17.3j) opens each section subtotal to its own lines and the implied change in
    cash to the three subtotals. A cash-flow LINE is a leaf — one balance-sheet line's change between
    two stored statements — and the beginning / ending cash balances belong to the Balance Sheet, so
    neither offers a panel; `account/statement_drilldown.py` says why in words."""
    require_finance_access(org_id, authorization)
    period = _read_period(period)   # §CORE-66.7 — a read refuses a period it cannot look up
    row = _read(period, "cash_flow", scope, org_id)
    stale = autocompute.staleness(sb(), org_id, period, computed_at=(row.get("computed_at") if row else None))
    if not row:
        return {"period": period, "scope": scope, "computed": False,
                "scope_display": _scope_display(scope, None, org_id), **stale}
    return _with_statement_drilldown(
        {"period": period, "scope": scope, "computed": True,
         "scope_display": _scope_display(scope, row.get("scope_label"), org_id),
         "statement": row["payload"], "model": row.get("model"), **stale},
        "cash_flow")


@router.get("/statement/{period}")
async def on_demand_statement(period: str, scope: str = "consolidated",
                              kinds: str = "pl,balance_sheet,cash_flow", authorization: str = Header(default=""), org_id: str = ORG_ID):
    """THE on-demand financial-statement service (owner directive 2026-09-02): a FRESH P&L /
    Balance Sheet / Cash Flow for ANY org, period and scope, computed NOW from the live bookings —
    no snapshot required, nothing persisted. `kinds` narrows the payload (comma-separated).
    Platform-wide: other modules and the notify report registry call the same
    statement_engine.statement() this endpoint fronts. Org-scoped, fail-closed on unknown scopes."""
    require_finance_access(org_id, authorization)
    period = _read_period(period)   # §CORE-66.7 — a read refuses a period it cannot look up
    ks = tuple(k.strip() for k in (kinds or "").split(",")
               if k.strip() in ("pl", "balance_sheet", "cash_flow")) or ("pl", "balance_sheet", "cash_flow")
    try:
        # Same SEV-1 worker-thread rule as /compute: statement_engine does bulk Supabase reads.
        return await run_in_threadpool(statement_engine.statement, sb(), org_id, period, scope, ks)
    except Exception as e:
        raise HTTPException(500, f"on-demand statement failed: {type(e).__name__}: {e}")


@router.get("/inventory-recon")
async def inventory_recon(authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Balance-sheet inventory tie-out (owner defect #1, 2026-09-02): per store, the emailed
    Inventory Aging report totals (inventory_value.swept_value) vs the unsold-phone device ledger
    (inventory_aging_device at each store's current snapshot) vs manual overrides vs the effective
    BS value under the org's configured basis — with the unplaced/superseded device counts so a
    ghost row can never hide. Read-only; feeds the reconciliation tab."""
    require_finance_access(org_id, authorization)
    try:
        payload = await run_in_threadpool(statement_engine.inventory_reconciliation, sb(), org_id)
    except Exception as e:
        raise HTTPException(500, f"inventory recon failed: {type(e).__name__}: {e}")
    # WHICH ROWS IS THIS FIGURE? (§CORE-17.3w) Four panels over the SAME rows this payload already
    # carries, including the per-store delta — a difference drills because the producer folds it per
    # ROW (§CORE-17.3k).
    payload["drilldown"] = _inv_drill.recon_drilldowns(payload)
    return payload


def _liabilities_due_impl(authorization, org_id, today_iso=""):
    """The Current Monetary Liabilities aggregation (owner directive 2026-09-03) — COMPOSED
    ENTIRELY of existing derivations (duplicate-check gate; window/aggregation math is pure in
    account/liabilities_due.py, proof harness_liabilities_due.py):
      · distributor payables  — statement_engine._fetch_outstanding_tx + the mig-933
        balance_sheet.handset_payable_bookings config/predicate; Boost-side owed_vip/vip_ap off
        the STORED consolidated Balance-Sheet snapshot (one math path, computed_at surfaced);
      · payroll / payroll tax — storeops payroll_raw + the payroll_tax_estimate twin, for the pay
        period(s) whose PAYDAY (core.router.pay_period_for — the one shared resolver) falls this
        week, gated FAIL-CLOSED by the mig-434 can_see_pay (denied ⇒ allowed:false, no dollars);
      · rents / insurance     — the mig-946 storeops.store_lease columns via the documented
        helpers (rent_for_month / resolve_rent_due / rent_due_window), gated whole by
        can_see_lease (ACH columns never selected, defense-in-depth on top of the gate).
    Store rows are span-filtered through storeops scope_keyset and stamped with the canonical
    market (core.scope.market_by_code, §13a)."""
    from datetime import date as _date, timedelta as _timedelta
    from app.modules.account import liabilities_due as _ld
    from app.modules.account import balance_sheet as _bs
    from app.modules.account import _period as _pd
    from app.modules.storeops import pay_visibility as _pv
    from app.modules.storeops import store_lease as _sl
    from app.modules.storeops.router import scope_keyset, in_keyset

    client = sb()
    today = str(today_iso or "")[:10] or _date.today().isoformat()
    wk_start, wk_end = _ld.week_window(today)
    period = _date.fromisoformat(today).strftime("%B %Y")
    ks = scope_keyset(authorization, org_id)          # None = unrestricted (admin / rbac off)

    # canonical store→market stamp (§13a — never a single-vocabulary join)
    try:
        from app.core import scope as _cscope
        mkt_by_code = _cscope.market_by_code(client, org_id) or {}
    except Exception:
        mkt_by_code = {}

    def _mk(store):
        return mkt_by_code.get(str(store or "").strip().upper(), "")

    out = {"as_of": today, "week": {"start": wk_start, "end": wk_end}, "period": period}

    # ── 1. distributor payables (mig-933 machinery) ─────────────────────────────────────────────
    distributor = {"configured": False, "outstanding": None, "due_this_week": None,
                   "snapshot": None}
    try:
        cfg = _bs.load_bs_config(client, org_id)
        fams = cfg.get("handset_payable_order_types") or []
        # mig 954 — the tile and the Balance Sheet now read the SAME resolved basis and the SAME
        # pure derivations, differing only in the as-of date they are asked for (this tile: today).
        basis = _bs.resolve_payable_basis(cfg.get("distributor_payable_basis"),
                                          statement_engine.carrier_payable_preset(client, org_id),
                                          bool(fams))
        line_key = _bs.resolve_payable_line(basis, cfg.get("distributor_payable_line"),
                                            [k for k, *_ in statement_engine.bs_spec()])
        distributor["basis"] = basis
        distributor["bs_line"] = line_key
        distributor["configured"] = basis != "off"
        if basis == "marketplace_due" and fams:
            # one fetch covers both questions: rows still due after the day before the week start
            fetch_from = (_date.fromisoformat(wk_start) - _timedelta(days=1)).isoformat()
            tx = statement_engine._fetch_outstanding_tx(client, org_id, fetch_from)
            _bookings, out_meta = _bs.handset_payable_bookings(tx, fams, today)
            due_rows, due_meta = _ld.payables_due_in_window(tx, fams, wk_start, wk_end)
            # store attribution = the mig-314 account→store index (same as the P&L / BS)
            acct_store = {}
            try:
                from app.modules.account import ma_store_pnl as _msp
                if _msp.load_config(client, org_id).get("store_attribution"):
                    acct_store = _msp.load_store_index(client, org_id) or {}
            except Exception:
                acct_store = {}
            resolve = coa.store_resolver(client, org_id)
            out_rows = [{"account_id": a, "amount": amt, "order_type": d}
                        for (a, amt, d) in _bookings]
            o_by, o_co = _ld.attribute_stores(out_rows, acct_store, resolve)
            d_by, d_co = _ld.attribute_stores(due_rows, acct_store, resolve)
            if ks is not None:                        # span scope: keep only in-span stores
                o_by = {s: v for s, v in o_by.items() if in_keyset(ks, s)}
                d_by = {s: v for s, v in d_by.items() if in_keyset(ks, s)}
                due_rows = [r for r in due_rows
                            if in_keyset(ks, (acct_store or {}).get(r.get("account_id")))]
            distributor["outstanding"] = {
                "total": out_meta["total"], "rows": out_meta["rows"], "as_of": today,
                "by_store": [{"store": s, "market": _mk(s), "amount": v}
                             for s, v in sorted(o_by.items())],
                "company_wide": o_co}
            distributor["due_this_week"] = {
                "total": due_meta["total"], "rows": due_rows,
                "by_store": [{"store": s, "market": _mk(s), "amount": v}
                             for s, v in sorted(d_by.items())],
                "company_wide": d_co}
        elif basis == "asset_ledger":
            # The SAME open-balance derivation the Balance Sheet books (owner directive 2026-09-04:
            # "one derivation per carrier side"), asked for TODAY. Store grain via the ledger's own
            # store column through the canonical resolver — no second attribution path.
            led = statement_engine._fetch_asset_ledger_open(client, org_id)
            bookings, al_meta = _bs.asset_ledger_open_bookings(
                led, cfg.get("asset_ledger_open_statuses"), today)
            resolve = coa.store_resolver(client, org_id)
            o_by, o_co = {}, 0.0
            for st, amt, _d in bookings:
                key = (resolve(st) if st else None) or None
                if key:
                    o_by[key] = round(o_by.get(key, 0.0) + amt, 2)
                else:
                    o_co = round(o_co + amt, 2)
            # "due this week" on this side = rows whose OWN due date falls in the window
            d_rows = [{"store": (resolve(r.get("store")) if r.get("store") else None),
                       "amount": coa.safe_float(r.get("owed_to_vip")), "due_date": str(r.get("due_date") or "")[:10],
                       "status": r.get("status")}
                      for r in led
                      if str(r.get("status") or "").strip().lower() in
                      {str(t).strip().lower() for t in (cfg.get("asset_ledger_open_statuses") or [])}
                      and wk_start <= str(r.get("due_date") or "")[:10] <= wk_end]
            d_by = {}
            for r in d_rows:
                if r["store"]:
                    d_by[r["store"]] = round(d_by.get(r["store"], 0.0) + r["amount"], 2)
            if ks is not None:
                o_by = {s: v for s, v in o_by.items() if in_keyset(ks, s)}
                d_by = {s: v for s, v in d_by.items() if in_keyset(ks, s)}
                d_rows = [r for r in d_rows if in_keyset(ks, r.get("store"))]
            distributor["outstanding"] = {
                "total": al_meta["total"], "rows": al_meta["rows"], "as_of": today,
                "past_due": al_meta["past_due"], "not_yet_due": al_meta["not_yet_due"],
                "by_store": [{"store": s, "market": _mk(s), "amount": v}
                             for s, v in sorted(o_by.items())],
                "company_wide": o_co}
            distributor["due_this_week"] = {
                "total": round(sum(r["amount"] for r in d_rows), 2), "rows": d_rows,
                "by_store": [{"store": s, "market": _mk(s), "amount": v}
                             for s, v in sorted(d_by.items())],
                "company_wide": 0.0}
    except Exception as e:
        distributor["note"] = f"distributor payables unavailable: {type(e).__name__}: {e}"
    # Cross-check against the STORED consolidated BS snapshot. This is now a TIE-OUT, not a second
    # source: `tie_delta` is (tile derivation at today) − (the target line on the last computed
    # snapshot). Non-zero means the snapshot is stale for the basis, not that the two disagree on
    # the math — the periods to recompute are named by `snapshot.period`/`computed_at`.
    try:
        # Through the ONE HOME (§58.9) — "the newest stored statement of this scope for this month"
        # had five copies in this repository and one of them was reading the wrong spelling.
        from app.modules.account import statement_filter as _sf_tie
        snap = _sf_tie.scope_snapshot(client, org_id, period, "balance_sheet", "consolidated")
        if snap:
            lines = {}
            for sec in (snap.get("payload") or {}).get("sections", []):
                for ln in sec.get("lines", []):
                    lines[ln.get("key")] = ln.get("amount")
            distributor["snapshot"] = {
                "period": snap.get("period"), "computed_at": snap.get("computed_at"),
                "owed_vip": lines.get("owed_vip"), "vip_ap": lines.get("vip_ap"),
                "handset_payable": lines.get("handset_payable")}
            if distributor.get("bs_line") and distributor.get("outstanding"):
                booked = coa.safe_float(lines.get(distributor["bs_line"]))
                distributor["snapshot"]["bs_line"] = distributor["bs_line"]
                distributor["snapshot"]["bs_line_amount"] = booked
                distributor["snapshot"]["tie_delta"] = round(
                    coa.safe_float(distributor["outstanding"]["total"]) - booked, 2)
    except Exception:
        pass
    out["distributor"] = distributor

    # ── 2. payroll due / payroll tax due (mig-434 gate, FAIL CLOSED) ────────────────────────────
    if not _pv.can_see_pay(authorization, org_id, client):
        out["payroll"] = {"allowed": False,
                          "note": "Pay figures are restricted for your role (org pay-visibility policy)."}
    else:
        payroll = {"allowed": True, "due": [], "current": None}
        try:
            from app.modules.core.router import pay_period_for, _pp_settings
            from app.modules.storeops.payroll_approval import _pay_settings
            from app.modules.storeops.router import payroll_raw as _praw
            from app.modules.storeops.payroll_tax_estimate import compute_pay as _ctax
            pcfg = _pay_settings(org_id) or _pp_settings({})

            def _section(p):
                data = _praw(start=p["start"], end=p["end"],
                             authorization=authorization, org_id=org_id) or {}
                agg = _ld.aggregate_payroll(data.get("rows") or [], _ctax)
                agg["by_store"] = [{"store": s, "market": _mk(s), **cell}
                                   for s, cell in sorted(agg["by_store"].items())]
                return {**p, **agg}

            for p in _ld.paydays_in_window(pcfg, pay_period_for, wk_start, wk_end):
                payroll["due"].append(_section(p))
            cur = pay_period_for(pcfg, _date.fromisoformat(today))
            payroll["current"] = _section(cur)
        except Exception as e:
            payroll["note"] = f"payroll unavailable: {type(e).__name__}"
        out["payroll"] = payroll

    # ── 3. rents + insurance due this week (mig-946 gate, FAIL CLOSED; ACH never selected) ──────
    if not _sl.can_see_lease(authorization, org_id, client):
        out["rents"] = {"allowed": False,
                        "note": "Lease/rent figures are restricted for your role."}
        out["insurance"] = {"allowed": False}
    else:
        rents = {"allowed": True, "rows": [], "total": 0.0, "unknown": 0}
        insurance = {"allowed": True, "rows": [], "total": 0.0}
        try:
            lease_rows = (client.schema("storeops").table("store_lease")
                          .select("store_code,current_rent,rent_effective_from,escalation_pct,"
                                  "rent_schedule,rent_due,lease_end,insurance_company,"
                                  "insurance_premium,insurance_premium_due,"
                                  "insurance_premium_frequency")
                          .eq("org_id", org_id).limit(5000).execute().data) or []
            if ks is not None:
                lease_rows = [r for r in lease_rows if in_keyset(ks, r.get("store_code"))]
            _roles, tenant_due = _sl.tenant_lease_config(org_id, client)
            rrows = _ld.rent_due_rows(lease_rows, tenant_due, wk_start, wk_end)
            for r in rrows:
                r["market"] = _mk(r["store_code"])
            rents["rows"] = rrows
            rents["total"], rents["unknown"] = _ld.sum_known(rrows)
            irows = _ld.insurance_due_rows(lease_rows, wk_start, wk_end)
            for r in irows:
                r["market"] = _mk(r["store_code"])
            insurance["rows"] = irows
            insurance["total"], _unk = _ld.sum_known(irows)
        except Exception as e:
            rents["note"] = f"lease data unavailable: {type(e).__name__} (run migration 946?)"
        out["rents"] = rents
        out["insurance"] = insurance

    # grand total of the KNOWN due-this-week dollars (unknown rents surface as a count, never $0)
    known = 0.0
    try:
        if distributor.get("due_this_week"):
            known += float(distributor["due_this_week"]["total"] or 0)
        if out.get("payroll", {}).get("allowed"):
            known += sum(float(p.get("gross_total") or 0) + float((p.get("tax") or {}).get("total") or 0)
                         for p in out["payroll"].get("due") or [])
        if out.get("rents", {}).get("allowed"):
            known += float(out["rents"].get("total") or 0)
            known += float(out.get("insurance", {}).get("total") or 0)
    except Exception:
        pass
    out["due_this_week_total_known"] = round(known, 2)
    # ── WHERE EVERY TILE'S FIGURE CAME FROM (§CORE-17.3j) ───────────────────────────────────────
    # Built from the payload THIS FUNCTION HAS JUST ASSEMBLED — the same per-store rows, the same
    # per-person payroll cells `aggregate_payroll` folded its totals from, the same lease rows — so a
    # tile and the rows behind it can never be two arithmetics. A section the gate refused carries no
    # total and therefore gets no panel: fail closed here too. Declaration:
    # `account/liabilities_drilldown.py`.
    try:
        from app.modules.account import liabilities_drilldown as _ldd
        out["drilldown"] = _ldd.drilldowns(out)
    except Exception as e:
        out["drilldown_note"] = f"drill-down unavailable: {type(e).__name__}: {e}"
    # The per-person cells travel to the screen INSIDE the panels (which is where a reader opens
    # them); they are dropped from the section dicts so the same pay figures are not served twice.
    for _p in (((out.get("payroll") or {}).get("due") or [])
               + [(out.get("payroll") or {}).get("current")]):
        if isinstance(_p, dict):
            _p.pop("rows", None)
    return out


@router.get("/liabilities-due")
async def liabilities_due_endpoint(date: str = "", authorization: str = Header(default=""),
                                   org_id: str = ORG_ID):
    """Current Monetary Liabilities — per store, standard filters client-side (owner directive
    2026-09-03). See `_liabilities_due_impl` for the composition contract. `date` (YYYY-MM-DD)
    overrides "today" for testing/backdating a week view.

    `drilldown` (§CORE-17.3j) carries a panel per tile — the stores behind the distributor figures,
    the people behind payroll and its tax estimate, the leases behind rents and premiums — each row
    naming the table it was actually read out of, and each carrying its row key so the screen's own
    client-side store/market filter narrows the panel and the tile reads its number off it."""
    require_finance_access(org_id, authorization)
    try:
        return await run_in_threadpool(_liabilities_due_impl, authorization, org_id, date)
    except Exception as e:
        raise HTTPException(500, f"liabilities-due failed: {type(e).__name__}: {e}")


@router.get("/overview/{period}")
def overview(period: str, stores: str = "", markets: str = "", authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Headline numbers + the list of computed scopes for the dashboard + filter dropdowns.

    FAIL-CLOSED SCOPE INVENTORY (owner directive 2026-09-04 — "cash flow analysis in cellfonz r us
    has … nova wave, and luxelink in the drop down menu … fix this as a system not a band aid"):
    every `company:<id>` scope offered here is cross-checked against the org's OWN canonical company
    inventory (`coa.org_companies`). A stored snapshot whose company id is not one of this tenant's
    entities — a foreign entity mis-filed under the org, or a stale snapshot for a since-deleted
    company — is DROPPED from the dropdown (`coa.filter_org_scopes`), never rendered. This is the
    single scope-picker source for the Account dashboard, P&L, Balance Sheet and Cash Flow pages."""
    require_finance_access(org_id, authorization)
    period = _read_period(period)   # §CORE-66.7 — a read refuses a period it cannot look up
    # EVERY stored spelling of the month, newest snapshot per (scope, statement) (index §19.47).
    # This read matched ONLY the caller's spelling, so a month computed under the other form was
    # invisible here while the narrative banner — which reads both — quoted it; and once both forms
    # existed (live: 'May 2026' + '2026-05', 'June 2026' + '2026-06') which vintage the dashboard
    # showed came down to row order. The writer purges every spelling now, so this is belt and
    # braces for the rows written before it.
    _raw = (sb().schema("commcalc").table("account_statements")
            .select("period,statement_type,scope_key,scope_label,payload,crosscheck_ok,"
                    "computed_at,model")
            .eq("org_id", org_id).in_("period", list(_period.period_keys(period)))
            .execute().data) or []
    # FRESHEST WINS, through its ONE HOME (`analysis.dedupe_latest`, §19.50) rather than the private
    # copy of that rule this endpoint used to carry (index §58.9). A reader that widens its period
    # filter to both spellings and does not dedupe turns one month into two and sums them.
    _newest = analysis.dedupe_latest(_raw)
    rows = list(_newest.values()) if _newest else _raw
    companies = coa.org_companies(sb(), org_id)   # canonical entity enumeration (fail closed)
    own_ids = {str(c["id"]) for c in companies}
    rows = coa.filter_org_scopes(rows, own_ids)   # foreign/stale company scopes never render
    scopes = {}
    for r in rows:
        sk = r["scope_key"]
        s = scopes.setdefault(sk, {"scope_key": sk, "scope_label": r.get("scope_label")})
        p = r.get("payload") or {}
        if r["statement_type"] == "pl":
            # ONE HOME for the headline figures (owner request 2026-09-21 — the Expenses column).
            # This endpoint used to re-sum the revenue sections itself, a second copy of the rule
            # `analysis.pl_totals` already owned ("recomputed from the sections exactly like
            # /account/overview does" — its own docstring named the duplicate). It now DEREFERENCES
            # that home, so the hub's Revenue / Gross Profit / Net Income / EXPENSES are the very
            # numbers the P&L reports for the same scope+period, and a reclassification moves both
            # together. `expenses` = analysis.EXPENSE_SECTIONS subtotals (Operating Expenses +
            # Other) ⇒ gross_profit − expenses == net_income, always.
            t = analysis.pl_totals(p)
            s["revenue"] = t["revenue"]
            s["gross_profit"] = t["gross_profit"]
            s["net_income"] = t["net_income"]
            s["expenses"] = t["expenses"]
            # …AND HOW COMPLETE THOSE FIGURES ARE (owner report 2026-12-26, index §ACCOUNT-10).
            # The hub prints net income as a headline tile; the statement's own verdict on whether
            # every feed behind it had landed through the period was measured at compute time and
            # reached no screen, so an in-progress month was indistinguishable from a finished one.
            # Read through `analysis.pl_completeness` — the SAME home the P&L page and the Gross
            # Profit report read it through — off this very snapshot, never re-derived here.
            s["completeness"] = analysis.pl_completeness(p)
        elif r["statement_type"] == "balance_sheet":
            s["assets"] = p.get("assets_total")
            s["balanced"] = p.get("balanced")
        elif r["statement_type"] == "cash_flow":
            # additive since 2026-09-02 — must never clobber the BS columns above
            s["cash_flow_tied"] = p.get("tied")
        s["computed_at"] = r.get("computed_at")
        s["model"] = r.get("model")
    # THE DISPLAY NAME (owner report 2026-10-03, §13b.1): every scope row carries `scope_display`,
    # resolved by `coa.scope_display_label` against the canonical `companies` enumeration already
    # read above — so this dropdown shows the entity's CURRENT name even when the snapshot's stored
    # `scope_label` is null or predates a rename, and can never show `company:<uuid>`. Sorting uses
    # the same resolved name, so the list reads alphabetically by what the user actually sees.
    labelled = coa.label_scopes(list(scopes.values()), companies)
    out = {"period": period, "computed": bool(rows), "companies": companies,
           "scopes": sorted(labelled,
                            key=lambda x: (0 if x["scope_key"] == "consolidated"
                                           else 1 if x["scope_key"].startswith("company:") else 2,
                                           x.get("scope_display") or ""))}
    # ── THE STANDARD STORE + MARKET FILTER (RULE FIVE §3d, owner report 2026-12-12: *"account
    # module should have the store picker and market filters"*). Index §58.10.
    #
    # THROUGH THE SAME MECHANISM THE P&L USES — `statement_filter.filtered_statement`, which
    # re-attributes the statement by SUMMING the selected stores' own snapshots. This hub does not
    # get a second filter: a dashboard tile and the P&L page it links to must not be able to answer
    # the same filtered question differently.
    if (stores or "").strip() or (markets or "").strip():
        out.update(_overview_filtered(sb(), org_id, period, stores, markets, out["scopes"]))
    return out


def _overview_filtered(client, org_id, period, stores, markets, scopes):
    """The Account hub's headline + scope rows under a store/market filter.

    The CONSOLIDATED row is replaced by the filtered statement's own figures (never re-summed from
    the store rows on screen: money the books place at no store belongs to consolidated alone, so a
    page-side sum would be a different number). The store rows are narrowed to what the filter
    actually BOUND. COMPANY rows are DROPPED and the reason is stated — a company rollup of a store
    subset is a figure this read cannot state, and showing the unfiltered one beside filtered
    figures would be the worse answer.

    A filter that bound no store publishes NO figures and says so (§58.10): `net_income` is absent,
    not 0.00."""
    from app.modules.account import statement_filter as _sf
    f = _sf.filtered_statement(client, org_id, period, "pl", "consolidated", stores, markets)
    bound = sorted(f.get("filtered_stores") or [])
    bound_fold = {str(a).strip().lower() for a in bound}
    kept = [s for s in scopes
            if str(s.get("scope_key") or "")[len("store:"):].strip().lower() in bound_fold
            and str(s.get("scope_key") or "").startswith("store:")]
    note = f.get("filter_note") or ""
    if f.get("bound_nothing"):
        head = {"scope_key": "consolidated", "scope_label": f.get("scope_label"),
                "scope_display": f.get("scope_label"),
                "revenue": None, "gross_profit": None, "expenses": None, "net_income": None}
    else:
        st = f.get("statement") or {}
        t = analysis.pl_totals(st)
        note = (st.get("notes") or [""])[0]
        head = {"scope_key": "consolidated", "scope_label": f.get("scope_label"),
                "scope_display": f.get("scope_label"), "revenue": t["revenue"],
                "gross_profit": t["gross_profit"], "expenses": t["expenses"],
                "net_income": t["net_income"]}
    dropped = [s for s in scopes if str(s.get("scope_key") or "").startswith("company:")]
    if dropped:
        note = (note + " Per-company rows are not shown under a store or market filter: a company's "
                "rollup of part of its stores is not a figure the books state. Use the P&L's "
                "company scope for that.").strip()
    return {"filtered": True, "filtered_stores": bound,
            "filtered_markets": f.get("filtered_markets") or [],
            "matched_stores": f.get("matched_stores"),
            "bound_nothing": bool(f.get("bound_nothing")),
            "filter_note": note,
            "companies_hidden_by_filter": len(dropped),
            "scopes": [head] + kept}


# ── Narrative banner (owner 2026-08-29 modernization track) ──────────────────────────────────────
# A deterministic plain-English summary of the consolidated P&L vs the prior month, computed from the SAME
# `account_statements` the dashboard reads (no LLM, no API key — this is separate from the optional Claude
# statement-narrative engine and always works). Reuses the shared <NarrativeBanner> component on the
# frontend. Never raises → {available: false} hides the banner.
def _acc_pct_change(cur, prior):
    try:
        c, p = float(cur or 0), float(prior or 0)
    except (TypeError, ValueError):
        return None
    return None if p == 0 else round((c - p) / p * 100.0, 1)


def _acc_money(v):
    """'$1,234' / '-$1,234' — a signed dollar figure with no cents (statements headline in whole dollars)."""
    v = float(v or 0)
    return f"-${abs(v):,.0f}" if v < 0 else f"${v:,.0f}"


def _consolidated_pl(client, org_id, period):
    """The consolidated P&L headline numbers for `period` from account_statements, or None when that period
    has no computed consolidated P&L. Matches BOTH period spellings via `period_keys` (the finance-wide
    month-name/numeric duality)."""
    # ONE HOME for the read AND for the figures (index §58.9): `statement_filter.scope_pl_totals`
    # is `analysis.pl_totals` over the newest snapshot of this scope across every spelling of the
    # month. This function held its own copy of that read; so did the liabilities tile below, the
    # statement pages, and the executive dashboard — and the dashboard's copy was asking for the
    # wrong spelling and showing nothing at all. The narrative can never quote a revenue the
    # dashboard does not show, because neither of them owns the read or the formula any more.
    from app.modules.account import statement_filter as _sf
    t = _sf.scope_pl_totals(client, org_id, period, "consolidated")
    if not t:
        return None
    return {k: v for k, v in t.items() if k not in ("computed_at", "scope_key")}


def _account_narrative(client, org_id, period):
    try:
        from app.modules.account._period import canonical_period as _canonical_period, parse_period
        m, y = parse_period(period)
        if not (1 <= m <= 12 and y):
            return {"period": period, "available": False}
        pm, py = (12, y - 1) if m == 1 else (m - 1, y)
        # the prior month's label through the ONE home — this file carried its own month-name
        # table (`_ACC_MONTHS`), a second copy of the home's and the next place to diverge (§CORE-66)
        prior_label = _canonical_period(f"{py}-{pm:02d}")

        cur = _consolidated_pl(client, org_id, period)
        if not cur:
            return {"period": period, "available": False}
        prior = _consolidated_pl(client, org_id, prior_label)

        ni, rev, gp = cur["net_income"], cur["revenue"], cur["gross_profit"]
        margin = round(gp / rev * 100, 1) if rev else None
        cur_txt = (f"net income of {_acc_money(ni)}" if ni >= 0 else f"a net loss of ${abs(ni):,.0f}")

        if not prior:                                      # first computed month — no comparison
            head = f"Consolidated {cur_txt} in {period} on {_acc_money(rev)} revenue."
            bullets = [f"Gross profit {_acc_money(gp)}" + (f" ({margin:.0f}% margin)." if margin is not None else ".")]
            return {"period": period, "available": True, "comparative": False, "tone": "flat",
                    "headline": head, "bullets": bullets,
                    "facts": {"net_income": ni, "revenue": rev, "gross_profit": gp, "margin": margin}}

        pni, prev, pgp = prior["net_income"], prior["revenue"], prior["gross_profit"]
        delta = ni - pni
        tone = "up" if delta > 0 else "down" if delta < 0 else "flat"
        phrase = "ahead of" if delta > 0 else "behind" if delta < 0 else "level with"
        # A percentage is only meaningful when the prior base is positive and same-signed; otherwise state
        # the direction and both figures rather than a misleading percent off a negative base.
        ni_pct = _acc_pct_change(ni, pni) if (pni > 0 and ni >= 0) else None
        pct_txt = f"{abs(ni_pct):.0f}% " if ni_pct is not None else ""
        head = f"Consolidated {cur_txt} in {period} — {pct_txt}{phrase} last month ({_acc_money(pni)})."

        bullets = []
        rev_pct = _acc_pct_change(rev, prev)
        rev_dir = "up" if rev - prev > 0 else "down"
        bullets.append(f"Revenue {_acc_money(rev)}"
                       + (f" ({abs(rev_pct):.0f}% {rev_dir} vs last month)." if rev_pct is not None else "."))
        gp_pct = _acc_pct_change(gp, pgp)
        gp_dir = "up" if gp - pgp > 0 else "down"
        bullets.append(f"Gross profit {_acc_money(gp)}"
                       + (f" ({margin:.0f}% margin," if margin is not None else " (")
                       + (f" {abs(gp_pct):.0f}% {gp_dir} vs last month)." if gp_pct is not None else " no prior comparison)."))

        return {"period": period, "prior_period": prior_label, "available": True, "comparative": True,
                "tone": tone, "headline": head, "bullets": bullets,
                "facts": {"net_income": ni, "prior_net_income": pni, "revenue": rev, "prior_revenue": prev,
                          "gross_profit": gp, "margin": margin, "net_income_pct": ni_pct, "revenue_pct": rev_pct}}
    except Exception:
        return {"period": period, "available": False}


@router.get("/overview/{period}/narrative")
def overview_narrative(period: str, authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Plain-English summary of the consolidated P&L for `period` vs the prior month — net income headline,
    revenue and gross-profit / margin trend. Computed from the SAME `account_statements` the dashboard
    reads, so it can never disagree with the figures. DISPLAY-ONLY; hidden until statements are computed."""
    require_finance_access(org_id, authorization)
    period = _read_period(period)   # §CORE-66.7 — a read refuses a period it cannot look up
    return _account_narrative(sb(), org_id, period)


# ── #10 reconciliation (VIP credit-memo residual vs MI + ATU) ────────────────────────────────
@router.get("/recon/{period}")
async def get_recon(period: str, tolerance: float = 1.0, date_col: str = "mi_activation_date",
                    analyze: bool = False, authorization: str = Header(default=""), org_id: str = ORG_ID):
    require_finance_access(org_id, authorization)
    period = _read_period(period)   # §CORE-66.7 — a read refuses a period it cannot look up
    from app.modules.account import recon
    # SEV-1 2026-07-30 — reconcile() is blocking (bulk Supabase reads; with analyze=true also one
    # Claude missed-days call). On the event loop, `?analyze=true` could freeze the whole backend for
    # up to ~30 min. Worker thread: identical sync code, identical output.
    payload = await run_in_threadpool(recon.reconcile, sb(), org_id, period, tolerance, date_col,
                                      analyze=analyze)
    # WHICH ROWS IS THIS FIGURE? (§CORE-17.3w) An accusation names its evidence (§CORE-17.3f): this
    # report prints "underpaid" in dollars per store and writes those findings into the flag stream.
    # The earned side and the difference carry ONE MORE ROW for the money no rep name placed — the
    # payload's own `mi_unattributed`, dereferenced — so the panels tie against the figures the
    # screen prints instead of being short by exactly what nobody could attribute.
    payload["drilldown"] = _memo_drill.recon_drilldowns(payload)
    return payload


@router.post("/recon/{period}/sync-flags")
def sync_recon_flags(period: str, tolerance: float = 1.0, date_col: str = "mi_activation_date",
                           authorization: str = Header(default=""), org_id: str = ORG_ID):
    require_finance_access(org_id, authorization)
    from app.modules.account import recon
    return recon.sync_flags(sb(), org_id, period, tolerance, date_col)


@router.get("/credit-memos/{period}")
def get_credit_memos(period: str, authorization: str = Header(default=""), org_id: str = ORG_ID):
    require_finance_access(org_id, authorization)
    period = _read_period(period)   # §CORE-66.7 — a read refuses a period it cannot look up
    # EVERY stored spelling (index §19.47) — the recon that reads these matches both forms, so a
    # one-spelling read here showed fewer memos on the page than the reconciliation used.
    rows = (sb().schema("commcalc").table("vip_credit_memos").select("*")
            .eq("org_id", org_id).in_("period", list(_period.period_keys(period)))
            .order("created_on").execute().data) or []
    return {"period": period, "credit_memos": rows, "count": len(rows)}


@router.post("/credit-memos/sweep")
def sweep_credit_memos(authorization: str = Header(default=""), org_id: str = ORG_ID):
    """On-demand scrape of VIP credit memos (Weekly Incentive Credit) using the VIP sweep
    credentials already stored in commcalc.vip_sweep_config (backend-only). Auto-scheduling
    alongside the invoice sweep is a documented fast-follow."""
    require_finance_access(org_id, authorization)
    client = sb()
    # The credential is ENCRYPTED AT REST (index §CORE-03) — read it through the registry, never
    # straight off the row, or the sweep is handed a ciphertext as its password.
    cfg = _psec.open_row("vip_sweep_config",
                         (client.schema("commcalc").table("vip_sweep_config")
                          .select("portal_user,portal_pass")
                          .eq("org_id", org_id).execute().data or [None])[0])
    if not cfg or not cfg.get("portal_user") or not cfg.get("portal_pass"):
        raise HTTPException(400, "Distributor portal credentials not set — configure them on the Distributor sweep page first.")
    try:
        from app.modules.commcalc import vip_sweep
        from app.modules.commcalc.router import _vip_money, _vip_int, _vip_ts, _vip_period
        helpers = (_vip_money, _vip_int, _vip_ts, _vip_period)
        return vip_sweep.run_creditmemo_sweep(client, org_id, cfg["portal_user"], cfg["portal_pass"], helpers)
    except Exception as e:
        raise HTTPException(500, f"credit-memo sweep failed: {type(e).__name__}: {e}")


# ── residual per subscriber (MI+ATU) per store, month over month + commission overlay ─────────
@router.get("/residual-per-sub")
def residual_per_sub(months: int = 6, authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Residual (MI+ATU) per SUBSCRIBER per store, month over month, with each month's commission
    (rep_commissions.total_payout) alongside it — built to show the effect of lower commissions on the
    residual payout over time. Store/market filtering is client-side, so every store's monthly series
    is returned. Aggregated in Postgres via commcalc.residual_per_sub_by_store (falls back to a bounded
    Python aggregation until migration 101 is run).

    PERMISSION (owner directive 2026-07-29): DEFAULT-CLOSED. This one endpoint serves BOTH gated
    reports — the Residual per Subscriber page AND the residual/commission series on the Trends hub —
    so it accepts EITHER grant ('residual_per_sub' or 'account_trends'); a Trends grantee already sees
    this series on their own page. Super-admins and role 'admin' always pass; anyone else needs an
    explicit per-role grant — a reporting scope is NOT one (§CORE-80). Resolution failure degrades CLOSED (403), never open.
    Note: `residual_subs.compute` itself is NOT gated — commcalc's What-If simulator calls it directly
    and carries its own carrier_residual gate (cross-module note in the finance handoff)."""
    require_finance_access(org_id, authorization,
                           (report_gates.RESIDUAL_PER_SUB, report_gates.ACCOUNT_TRENDS,
                            report_gates.FINANCE_STATEMENTS))
    from app.modules.account import residual_subs
    return residual_subs.compute(sb(), org_id, months=max(1, min(int(months or 6), 36)))


# ── device purchases from the distributor (owner directive 2026-09-11) ────────────────────────
@router.get("/device-purchases")
async def device_purchases(from_period: str = "", to_period: str = "",
                           authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Cost of every DEVICE the distributor billed us in a period window, segregated by COMPANY and
    by STORE (`account/device_purchases.py` — pure math, proof `harness_device_purchases.py`).

    PURCHASES, NOT COGS (owner: "build it as purchases, keep it separate from cogs"). This is what
    the distributor BILLED in the window, on the invoice date, every billed unit. `device_cogs` is
    what the units we SOLD cost us — IMEI-deduped, recognised at sale. They are not meant to tie;
    the payload and the page both say so. Nothing is booked and nothing is written.

    Window: `from_period`/`to_period` as 'YYYY-MM', inclusive. Omitted ⇒ the current calendar year,
    so the page opens on something real; the feed carries 2024-2026 and the window is free.

    PERMISSION: mirrors its Finance-menu neighbours (`/account/inventory-recon`,
    `/account/liabilities-due`) — module `accounts`, nav scopes ['all','market'], no new grant key.
    Org-scoped on every read."""
    require_finance_access(org_id, authorization)
    from_period = _read_period(from_period)
    to_period = _read_period(to_period)   # §CORE-66.7 — a read refuses a period it cannot look up
    from app.modules.account import device_purchases as dp
    now = datetime.now(timezone.utc)
    a = dp.parse_month(from_period) or (now.year, 1)
    b = dp.parse_month(to_period) or (now.year, 12)
    if (a[0] * 12 + a[1]) > (b[0] * 12 + b[1]):
        a, b = b, a
    if abs(b[0] - a[0]) > 10:
        raise HTTPException(400, "window too wide (max 10 calendar years)")
    try:
        payload = await run_in_threadpool(dp.compute, sb(), org_id, (a, b))
    except Exception as e:
        raise HTTPException(500, f"device purchases failed: {type(e).__name__}: {e}")
    # WHICH ROWS IS THIS FIGURE? (§CORE-17.3w) Three row shapes, folded by the shared declaration
    # this report shares with Device Payable — one family, one module, because both fold the units
    # the distributor billed at the same store row.
    payload["drilldown"] = _dev_drill.purchase_drilldowns(payload)
    return payload


# ── device payable AS AT a date (owner directive 2026-09-11) ──────────────────────────────────
@router.get("/device-payable")
async def device_payable(as_at: str = "", authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Of the devices the distributor had BILLED us on or before `as_at`, which were still UNPAID on
    that day — by COMPANY and by STORE (`account/device_payable.py`, proof
    `harness_device_payable.py`).

    Owner, verbatim: *"I need the payable at the end of the year accounts. Payable on 12/31/2025
    company wise"* … *"we need to check which of the imei a billed in 2025 got paid in 2025 and
    which ones were paid in 2026"*.

    THIS IS A BACKDATED QUESTION, WHICH IS WHY IT IS A NEW REPORT. `/account/liabilities-due` and
    the balance-sheet distributor payable both answer the CURRENT open balance off the ledger's
    STATUS column, and a status is a snapshot: a unit paid in 2026 reads "paid" when you ask about
    2025. Only the per-unit PAYMENT DATE can stand on 31 December, and this is the one reader of it.

    COVERAGE IS NOT ASSUMED. The per-unit ledger is a pruned current snapshot; the coverage window
    is derived from the data, and an `as_at` outside it comes back `coverage.state='not_measured'`
    with the reason and the window — never a figure. Non-device items (chargebacks, fees, loans,
    SIMs) have no serial and are reported as a separate, differently-based section.

    `as_at`: 'YYYY-MM-DD'; omitted ⇒ today. Day granularity, deliberately — a payable is asked for
    on a DAY (a year-end, a closing date), not a month.

    PERMISSION: mirrors its Finance-menu neighbours (`/account/device-purchases`,
    `/account/inventory-recon`) — module `accounts`, nav scopes ['all','market'], no new grant key.
    Org-scoped on every read. Reads only; books nothing and writes nothing."""
    require_finance_access(org_id, authorization)
    from app.modules.account import device_payable as dpay
    d = dpay.as_date(as_at) or datetime.now(timezone.utc).strftime("%Y-%m-%d")
    try:
        payload = await run_in_threadpool(dpay.compute, sb(), org_id, d)
    except Exception as e:
        raise HTTPException(500, f"device payable failed: {type(e).__name__}: {e}")
    # WHICH ROWS IS THIS FIGURE? (§CORE-17.3w) An as-at date the per-unit ledger does not cover
    # serves no figure at all, and therefore drills to {} — through the one home's own refusal rule
    # rather than a branch, because an absence is not a zero (§CORE-17.3i).
    payload["drilldown"] = _dev_drill.payable_drilldowns(payload)
    return payload


# ── financial analysis (chart-ready series from the stored snapshots — roadmap Phase 3) ───────
@router.get("/analysis")
async def financial_analysis(months: int = 12, authorization: str = Header(default=""),
                             org_id: str = ORG_ID):
    """Chart-ready financial-analysis series for the Financial Analysis page: consolidated monthly
    P&L/BS trend + margins, OPEX composition (stacked-bar ready), per-company and per-store
    comparison series. ONE MATH PATH: everything is read from the stored `account_statements`
    snapshots (`analysis.assemble`, pure) — never recomputed — so a chart can never disagree with
    the P&L / Balance Sheet pages.

    PERMISSION: gated by the 'account_trends' data grant (DEFAULT-CLOSED — the same gate as the
    Trends hub, whose charts this page supersets; admins pass; a reporting scope does not, §CORE-80). Org-scoped; the read
    below carries org_id on every page and an unknown org simply has no rows (fail closed)."""
    require_finance_access(org_id, authorization,
                           (report_gates.ACCOUNT_TRENDS, report_gates.FINANCE_STATEMENTS))
    from app.modules.account import analysis

    def _rows():
        out = []
        for st in ("pl", "balance_sheet"):
            out.extend(coa._fetch_all(
                sb(), "account_statements",
                "period,statement_type,scope_key,scope_label,payload,computed_at",
                {"org_id": org_id, "statement_type": st}))
        return out

    try:
        rows = await run_in_threadpool(_rows)   # bulk Supabase read off the event loop (SEV-1 rule)
        companies = await run_in_threadpool(lambda: coa.org_companies(sb(), org_id))
        own_ids = {str(c["id"]) for c in companies}
        # the per-company comparison series label through THE one home (§13b.1) — a renamed entity
        # relabels its own series instead of charting `company:<uuid>`.
        return {"org_id": org_id, **analysis.assemble(rows, months=months,
                                                      own_company_ids=own_ids,
                                                      companies=companies)}
    except Exception as e:
        raise HTTPException(500, f"analysis failed: {type(e).__name__}: {e}")


@router.get("/projection")
async def financial_projection(months: int = 24, horizon: int = 0,
                               authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Config-driven forward projection of the consolidated P&L (roadmap Phase 4): the stored-
    snapshot monthly series (the SAME `analysis.assemble` history the charts use) extended forward
    by the pure, DETERMINISTIC `projection_engine.project` — linear or seasonal-naive trend, with
    per-org growth/inflation overrides from `account_config.projection_config` (mig 941; house
    defaults otherwise). Every projected row is flagged `projected: true` and every assumption is
    listed; nothing here writes a snapshot or feeds a booked number. `horizon` > 0 overrides the
    configured horizon_months for this call (1..24 — an exploration knob, not a config write).
    PERMISSION: the same DEFAULT-CLOSED 'account_trends' grant as /account/analysis."""
    require_finance_access(org_id, authorization,
                           (report_gates.ACCOUNT_TRENDS, report_gates.FINANCE_STATEMENTS))
    from app.modules.account import analysis, projection_engine

    def _run():
        rows = coa._fetch_all(
            sb(), "account_statements",
            "period,statement_type,scope_key,scope_label,payload,computed_at",
            {"org_id": org_id, "statement_type": "pl"})
        rows += coa._fetch_all(
            sb(), "account_statements",
            "period,statement_type,scope_key,scope_label,payload,computed_at",
            {"org_id": org_id, "statement_type": "balance_sheet"})
        monthly = analysis.assemble(rows, months=months).get("monthly") or []
        cfg = projection_engine.load_projection_config(sb(), org_id)
        if 1 <= int(horizon or 0) <= 24:
            cfg = {**cfg, "horizon_months": int(horizon)}
        return {"org_id": org_id, "actuals": monthly, **projection_engine.project(monthly, cfg)}

    try:
        return await run_in_threadpool(_run)
    except Exception as e:
        raise HTTPException(500, f"projection failed: {type(e).__name__}: {e}")


@router.get("/valuation")
async def company_valuation(authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Probable company valuation (roadmap Phase 5) — an assumption-driven ESTIMATE range from the
    org's OWN stored statements: revenue/SDE/EBITDA multiples on the trailing twelve months, an
    asset-based floor from the latest Balance Sheet, and a DCF fed by the deterministic Phase-4
    projection (3×3 rate × terminal-multiple sensitivity grid). Every multiple/rate/horizon is
    per-org config with house defaults (`account_config.valuation_config`, mig 941) and each
    method cites its source; the payload carries the full assumptions block + the not-an-appraisal
    disclaimer the UI must show.

    PERMISSION: its OWN DEFAULT-CLOSED 'company_valuation' data grant — the most sensitive finance
    read; deliberately not bundled under 'account_trends'. Org-scoped, worker-thread."""
    require_finance_access(org_id, authorization, (report_gates.COMPANY_VALUATION,))
    from app.modules.account import analysis, projection_engine, valuation

    def _run():
        rows = []
        for st in ("pl", "balance_sheet"):
            rows += coa._fetch_all(
                sb(), "account_statements",
                "period,statement_type,scope_key,scope_label,payload,computed_at",
                {"org_id": org_id, "statement_type": st})
        monthly = analysis.assemble(rows, months=36).get("monthly") or []
        cfg, cfg_src = valuation.load_valuation_config(sb(), org_id)
        pcfg = projection_engine.load_projection_config(sb(), org_id)
        proj = projection_engine.project(
            monthly, {**pcfg, "horizon_months": min(24, max(12, cfg["dcf_horizon_months"]))})
        # DCF horizon may exceed the engine's 24-month cap: extend by holding the final projected
        # month flat (stated in the projection meta) — deterministic, assumption on the record.
        fcfs, meta = None, None
        if proj.get("computed"):
            ni = [s["net_income"] for s in proj["series"]]
            want = cfg["dcf_horizon_months"]
            if len(ni) < want and ni:
                ni = ni + [ni[-1]] * (want - len(ni))
                meta_note = (f"projection horizon capped at {len(proj['series'])} months; months "
                             f"{len(proj['series']) + 1}–{want} hold the final projected month flat")
            else:
                ni, meta_note = ni[:want], None
            fcfs = ni
            meta = {"method": proj.get("method"), "history_months": proj.get("history_months"),
                    "assumptions": proj.get("assumptions"), **({"note": meta_note} if meta_note else {})}
        return {"org_id": org_id, **valuation.valuation(monthly, cfg, cfg_src, fcfs, meta)}

    try:
        return await run_in_threadpool(_run)
    except Exception as e:
        raise HTTPException(500, f"valuation failed: {type(e).__name__}: {e}")


# ── the sale line no classifier claims (mig 1022, index §37.4 — every tenant) ──────────────────
@router.get("/pl-sales-map")
def pl_sales_map(authorization: str = Header(default=""), org_id: str = ORG_ID, period: str = ""):
    """The org's rules routing an UNCLAIMED POS sale line to a revenue line, and — for a period — what the P&L's own
    sales scan (coa.build_inputs, the one derivation) passed over: unbooked lines by department × category, lines a
    rule booked, lines suppressed because the franchise royalty report books that line for the period."""
    require_finance_access(org_id, authorization)
    period = _read_period(period)   # §CORE-66.7 — a read refuses a period it cannot look up
    client = sb()
    try:
        rules = (client.schema("commcalc").table("pl_sales_line_map").select("*")
                 .eq("org_id", org_id).execute().data) or []
    except Exception:
        rules = []
    revenue = [{"key": k, "label": lbl} for k, lbl, sec, *_ in coa.PL_SPEC if sec == "revenue"]
    out = {"rules": rules, "revenue_lines": revenue,
           "match_fields": list(sales_line_map.MATCH_FIELDS),
           "amount_bases": list(sales_line_map.AMOUNT_BASES),
           "blank_value": sales_line_map.BLANK_VALUE}
    if period:
        side = coa.build_inputs(client, org_id, period).get("_unbooked_sales") or {}
        out["scan"] = {k: side.get(k) for k in ("unbooked", "unbooked_total", "unbooked_gp_total",
                                               "mapped", "suppressed")}
    return out


class SalesMapIn(LaxModel):
    match_field: str = "category"
    match_value: str = ""
    pl_line_key: str = ""
    # 'ext' (the gross the customer paid) or 'gp' (the store's MARGIN) — owner ruling 2026-10-20,
    # mig 1088, index §37.11. The vocabulary and its default live in `sales_line_map`, never here.
    amount_basis: str = sales_line_map.DEFAULT_BASIS


@router.put("/pl-sales-map")
def pl_sales_map_save(body: SalesMapIn, authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Upsert (or, with a blank pl_line_key, remove) one rule. Only a REVENUE line of the chart is accepted."""
    require_finance_access(org_id, authorization)
    f = (body.match_field or "").strip().lower()
    v = (body.match_value or "").strip()
    if f not in sales_line_map.MATCH_FIELDS or not v:
        raise HTTPException(400, "match_field is product / category / department and match_value is required")
    b = (body.amount_basis or "").strip().lower()
    if b and b not in sales_line_map.AMOUNT_BASES:
        raise HTTPException(400, "amount_basis is " + " / ".join(sales_line_map.AMOUNT_BASES))
    b = sales_line_map.resolve_basis(b)
    q = sb().schema("commcalc").table("pl_sales_line_map")
    try:
        if not (body.pl_line_key or "").strip():
            q.delete().eq("org_id", org_id).eq("match_field", f).eq("match_value", v).execute()
            return {"ok": True, "removed": True}
        if body.pl_line_key not in {k for k, _l, sec, *_ in coa.PL_SPEC if sec == "revenue"}:
            raise HTTPException(400, f"'{body.pl_line_key}' is not a revenue line of the chart")
        _row = {"org_id": org_id, "match_field": f, "match_value": v,
                "pl_line_key": body.pl_line_key, "is_active": True, "amount_basis": b}
        try:
            q.upsert(_row, on_conflict="org_id,match_field,match_value").execute()
        except Exception:
            # Pre-1088 schema: the rule still saves, on the house 'ext' basis, and a NON-default
            # basis is refused naming the migration rather than saved as something else.
            if b != sales_line_map.DEFAULT_BASIS:
                raise HTTPException(409, "migration 1090 is not applied yet — until it is, a rule "
                                         "can only book the full sale price, not the margin")
            _row.pop("amount_basis")
            q.upsert(_row, on_conflict="org_id,match_field,match_value").execute()
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(409, f"migration 1022 is not applied yet ({str(e)[:120]})")
    return {"ok": True}


# ── health ──────────────────────────────────────────────────────────────────────────────────
@router.get("/health")
def health():
    return {"ok": True, "engine_configured": bool(settings.ANTHROPIC_API_KEY),
            "model": _ai_model.resolve("account_narrative")}


# ════════════════════════════════════════════════════════════════════════════════════════════════
# THE SALARY DRILL-DOWN — a labour figure names the people in it (index §STOREOPS-21)
#
# OWNER REPORT 2026-12-16, verbatim: *"what is the break up of the salary for lincoln heights for
# november, it shows 6884, the salaries should have a brakdown if it is clicked on it to get the full
# details what is making up those salaries on all p&l , gross profit , finance dashboard , the drill
# down should take to the loest level, only admin can drill down, the others do not even have the
# option to click so they feel they are missing out - it shoulud not give them a message that they
# are not allowed - gate them out as defualt but add option in roles to change"*.
#
# ONE ENDPOINT FOR ALL THREE SURFACES. The P&L's `wages` line, the Gross Profit report's salary
# column and the finance dashboard's labour tile are three renderings of ONE figure — the one
# `GET /storeops/payroll-by-store` produces and `storeops/labour_cost` is the door onto (§STOREOPS-10)
# — so they drill through one read. Three drill endpoints would be three answers the first time one
# of them learned a rule, which is the duplicate defect the index rules forbid.
#
# AND IT RE-DERIVES NOTHING. `labour_cost.per_store_parts` asks the producer for the additions it
# already made (§STOREOPS-21's ledger). The rows a reader sees ARE the figure's own parts; `foots`
# is published beside them so a disagreement is stated rather than left for the reader to discover
# by adding the rows up.
# ════════════════════════════════════════════════════════════════════════════════════════════════
def _salary_breakdown_producer():
    """The live per-store payroll producer, resolved through its own door. Injectable for tests."""
    from app.modules.storeops import labour_cost as _lc
    return _lc._producer_fn()


def _salary_breakdown_roster(org_id, so=None):
    """(names, rates, home_stores, active) for this org's people — READ, never derived here.

    Org-scoped on every read (RULE ONE). A person the roster does not name keeps a `None` name in
    the rows: the dollars are in the figure either way, and naming somebody else would be worse."""
    client = so or get_supabase().schema("storeops")
    rows = (client.table("employees")
            .select("employee_id,name,pay_rate,home_store,is_active")
            .eq("org_id", org_id).limit(10000).execute().data) or []
    names, rates, homes, active = {}, {}, {}, {}
    for e in rows:
        eid = e.get("employee_id")
        if not eid:
            continue
        names[eid] = e.get("name")
        if e.get("pay_rate") is not None:
            rates[eid] = e.get("pay_rate")
        homes[eid] = e.get("home_store")
        active[eid] = e.get("is_active")
    return names, rates, homes, active


def _salary_breakdown_code_for_key(org_id, key, so=None):
    """Resolve whatever the SCREEN rendered the figure under to EVERY producer `store_code` that is
    the same physical store — a list, best spelling first.

    ★ THE THREE SURFACES HOLD THE STORE IN TWO KEY SPACES, AND A STORE HAS SEVERAL SPELLINGS ★. The
    P&L keys a labour figure by canonical ADDRESS, the Gross Profit report by the feed's own CODE
    (`labour_cost.cells_by_address` is where that split is already declared), and one physical store
    routinely carries two or three codes — measured live 2026-12-16: the P&L's `639 W Lincoln Hwy`
    resolves to `LUX-CHI-LINCOLN` while every shift of that store carries `Chicago heights`. A
    drill-down that compared letter-for-letter would answer the Gross Profit report and return
    NOTHING on the P&L, which a reader reads as "nobody was paid here" (§CORE-87's class).

    `account/coa.store_code_to_address` is the map the books themselves are keyed by and
    `coa._norm_store` its folding rule; both are DEREFERENCED, so this answer cannot fold differently
    from the figure it explains. A key the map does not know is its own answer — the money stays
    reachable under whatever it is actually spelled."""
    k = str(key or "").strip()
    if not k:
        return []
    try:
        code2addr = coa.store_code_to_address(so or get_supabase(), org_id) or {}
    except Exception:
        code2addr = {}
    fold = coa._norm_store
    if not code2addr:
        return [k]
    want = {fold(k)}
    # The key may be a code (the Gross Profit report's space) — then its address widens the set.
    for code, addr in code2addr.items():
        if fold(code) == fold(k) and addr:
            want.add(fold(addr))
    # …or an address (the P&L's space) — then every code mapping onto it is the same store.
    out = [c for c in code2addr if fold(c) in want or fold(code2addr.get(c) or "") in want]
    if fold(k) not in {fold(c) for c in out}:
        out.insert(0, k)      # never lose the reader's own spelling
    return out


def _salary_panel(rows, figure, month, store_code):
    """The per-person rows as the HOUSE drill panel (§CORE-17's one shape).

    Each row NAMES THE RELATIONS it was built from — the roster row the rate came from and the
    evidence that answered for the hours — through `report_drilldown.origin`, which is the one home
    for provenance. No table is guessed: a basis word the producer did not give yields a row with no
    evidence origin rather than a claim nothing checked."""
    from app.modules.core import report_drilldown as _rd
    _EVIDENCE = {"clock": "timelog", "inactive_clock": "timelog",
                 "schedule": "shifts", "inactive_shift": "shifts",
                 "correction": "manual_hours", "salary": "employees",
                 "lunch_deduction": "timelog"}
    out = []
    for r in rows:
        keys = {"org_store_code": store_code, "employee_id": r.get("employee_id"),
                "period": month}
        origins = [_rd.origin("employees", schema="storeops", keys={"employee_id": r.get("employee_id")},
                              column="pay_rate",
                              note=("no pay rate or salary on file — these hours were costed at "
                                    "nothing") if r.get("unpriced") else None)]
        for word in sorted((r.get("hours_by_basis") or {})):
            t = _EVIDENCE.get(word)
            if t:
                origins.append(_rd.origin(t, schema="storeops", keys=keys, column="hours",
                                          note=f"hours answered by: {word}"))
        out.append(_rd.drill_row(
            r.get("name") or "(not on the roster)", origins,
            amount=r.get("amount"), subject=r.get("employee_id"),
            measured=(not r.get("unpriced")),
            reason=("unpriced_hours" if r.get("unpriced") else None),
            row_key={"store_code": store_code, "employee_id": r.get("employee_id")},
            fields={"Hours": r.get("hours"), "Pay rate": r.get("pay_rate"),
                    "Basis": r.get("basis_of_amount"),
                    "Unpriced hours": r.get("unpriced_hours") or None,
                    "Home store": r.get("home_store")}))
    return _rd.panel(f"Salary · {store_code or 'all stores'} · {month}",
                     (figure or {}).get("amount"), out,
                     subject=store_code or None, subject_kind="store",
                     note=("Each row is one person's own contribution to this figure, recorded as "
                           "the figure was built."))


def salary_drilldown_offered(authorization: str = "") -> bool:
    """★ THE SERVER DECIDES WHETHER THE CLICK EXISTS ★ (owner directive 2026-12-16).

    A reader without the grant is served a plain figure with NO affordance — not a locked button,
    not a "you are not allowed" message. So the page must be TOLD, and this is the one answer it is
    told by; `rbac.ts`'s mirror decides the same thing in the browser for the first paint. Neither
    is trusted by the endpoint, which asks the gate again for itself (security item 3)."""
    return bool(report_gates.can_view_salary_drilldown(authorization))


@router.get("/labour-breakdown")
def labour_breakdown(period: str, store: str = "", stores: List[str] = Query(default=[]),
                     authorization: str = Header(default=""), org_id: str = ORG_ID):
    """WHAT MAKES UP THIS SALARY FIGURE: one row per person, with their hours, their rate, the
    relation that answered for those hours, and what they cost this store.

    `period` is 'YYYY-MM'. `store` is whatever the surface rendered the figure under — a store code
    or a canonical address, resolved to the producer's own code above; omitted, every store the
    period holds is returned (the company drill).

    DEFAULT-CLOSED, ADMIN-ONLY, ITS OWN KEY. `finance_statements` does not open it: reading a wages
    line and reading your colleagues' pay are two permissions."""
    # THE MODULE'S ONE GATE, asked with this report's OWN key (§CORE-80's `keys=` shape, the same
    # one the four narrow finance reports use): `salary_drilldown` ALONE satisfies it, so holding
    # `finance_statements` does not open a colleague's pay and holding this does not open the books.
    require_finance_access(org_id, authorization, keys=(report_gates.SALARY_DRILLDOWN,))
    period = _read_period(period)   # §CORE-66.7 — a read refuses a period it cannot look up
    # THE PLATFORM'S OWN PERIOD SPELLINGS, through the one parser (`account/_period`, §19.47): the
    # three surfaces hold a month as 'November 2026' (the period switcher) or '2026-11'. A drill-down
    # that accepted only one of them would refuse the very screen that rendered the figure. A month
    # with NO YEAR is REFUSED by name rather than guessed at (§CORE-66).
    pm, py = _period.parse_period(period)
    if not (1 <= pm <= 12) or not py:
        raise HTTPException(400, "period must name a month and a year, e.g. 'November 2026' "
                                 "or '2026-11'")
    month = f"{py:04d}-{pm:02d}"
    from app.modules.storeops import labour_parts as _lp
    from app.modules.storeops import labour_cost as _lc

    # ★ THE SUBJECT IS WHATEVER FIGURE WAS CLICKED, AND THAT MAY BE SEVERAL STORES ★
    # (§STOREOPS-21.7, owner report 2026-12-16: *"only the break up is required for the store it was
    # clicked for"*). A P&L narrowed to a market, or read under a `company:` scope, renders ONE
    # figure over SEVERAL stores, so a single `store=` cannot name it and the surfaces fell back to
    # naming nothing — which this endpoint reads as the company drill. `stores` is that set; `store`
    # stays for the per-store row that has only ever been one. BLANKS ARE DROPPED, NEVER WIDENED: a
    # page that sends an empty value is asking about nothing it can name, and answering it with the
    # estate is the reported defect arriving by another road.
    # A `Query(...)` DEFAULT IS AN OBJECT, NOT A LIST, for an in-process caller that passed nothing
    # (the trap that made the accessory-gap report read as empty for a month — §19.x). Normalised
    # here so the harnesses and the books' own callers answer exactly as the HTTP route does.
    _set = list(stores) if isinstance(stores, (list, tuple, set)) else []
    asked = [a for a in ([*_set, store] if _set else [store]) if str(a or "").strip()]
    codes = []
    for a in asked:
        for c in _salary_breakdown_code_for_key(org_id, a):
            if c not in codes:
                codes.append(c)
    code = codes[0] if codes else ""
    store = store or (", ".join(asked) if asked else "")
    out = _lc.per_store_parts(org_id, month=month, producer=_salary_breakdown_producer())
    parts, cells, foot = out["parts"], out["cells"], out["foot"]
    unpriced = out.get("unpriced") or {}
    names, rates, homes, active = _salary_breakdown_roster(org_id)
    kw = {"names": names, "rates": rates, "home_stores": homes, "active": active}

    if asked:
        rows = _lp.rows_for_stores(parts, codes, **kw)
        figure = {"hours": round(sum(float((cells.get(_lp._store_key(c)) or {}).get("hours") or 0)
                                     for c in codes), 2),
                  "amount": round(sum(float((cells.get(_lp._store_key(c)) or {}).get("amount") or 0)
                                      for c in codes), 2)}
    else:
        rows = [r for rs in _lp.all_rows(parts, **kw).values() for r in rs]
        rows.sort(key=lambda r: -(r.get("amount") or 0))
        figure = {"hours": round(sum(c["hours"] for c in cells.values()), 2),
                  "amount": round(sum(c["amount"] for c in cells.values()), 2)}
    return {
        "org_id": org_id, "period": month, "store": store, "store_code": code,
        # EVERY spelling this one physical store is known by, so a reader can see WHY a figure under
        # one name is explained by rows carrying another.
        "store_codes": codes,
        "figure": {"hours": round(float(figure.get("hours") or 0), 2),
                   "amount": round(float(figure.get("amount") or 0), 2)},
        "rows": rows,
        "people": len(rows),
        # NOT MEASURED IS NOT ZERO: a period that produced nothing says so, so a screen never prints
        # "$0.00 of salary" over a month the producer could not answer for.
        "measured": bool(rows),
        "foots": foot,
        # ★ SERVED IN THE HOUSE DRILL SHAPE, NOT A SHAPE OF ITS OWN ★ (the duplicate check, CLAUDE.md).
        # `core/report_drilldown.panel` is already the one shape every drill-down is served in and
        # `DrillDownPanel.tsx` the one renderer — a salary panel of its own would be a 74th shape
        # with its own tie-out and its own idea of provenance. The rows above stay on the payload
        # because they carry per-person facts a generic row has no field for (the rate, the basis
        # tally, whether the person is unpriced).
        "drilldown": _salary_panel(rows, figure, month, code),
        # ★ WHAT THIS FIGURE DOES NOT CONTAIN ★ (owner report 2026-12-16) — hours in it that were
        # costed at nothing because the roster holds no rate or salary for the person. Narrowed to
        # the store being drilled, so the panel says it about THIS figure and not about the estate.
        "unpriced": ({"hours": round(sum(float((unpriced.get("by_store") or {}).get(
                          _lp._store_key(c), 0.0) or 0.0) for c in codes), 2),
                      "people": [pp for pp in (unpriced.get("people") or [])
                                 if {_lp._store_key(c) for c in codes}
                                 & set(pp.get("stores") or [])],
                      "note": unpriced.get("note")}
                     if asked else unpriced),
        "producer": _lc.PRODUCER,
        "basis_note": ("Each row is this person's own contribution to the figure above, recorded as "
                       "the figure was built — the rows and the total are the same additions."),
    }
