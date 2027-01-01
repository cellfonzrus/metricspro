"""Daily Closing API Router — /api/v1/closing/*  (DM store-visit Phase 3).

Upload the closing sheet (one row per rep per day), DM evening verification (per-store totals +
missing-rep check vs the schedule), and reconciliation against B2B actual daily sales. Tables live
in commcalc.* (migration 029).
"""
from typing import Any
from fastapi import APIRouter, HTTPException, UploadFile, File, Form, BackgroundTasks, Header
from app.core import acting_actor as _acting   # §CORE-79 one home
from app.core import filing_span as _filing
from app.core.database import get_supabase
from app.core import upload_format as _upload_format
from app.core.config import settings
from app.modules.billing import ai_model as _ai_model
from app.core.run_secret import verify_notify_secret
from app.core.schemas import LaxModel
from datetime import datetime, timezone, timedelta
from zoneinfo import ZoneInfo
from dateutil import parser as dateparser
import pandas as pd
import io
import base64
import os
import requests
from . import gsheet
from . import ops_chargebacks
from . import expense_config
from . import envelope as _envelope
from . import deposit_recon
from . import verified_overlay as _verified_overlay
from . import verification_audit as _verification_audit
from . import external_credit_recon as _external_credit_recon
from . import envelope_report as envelope_report_mod
from . import entry_quality
from . import pickup_actual as _pickup_actual
from . import count_revision as _count_revision
from . import cash_variance as _cash_variance
from . import cash_recon_drilldown as _cash_recon_drilldown
from . import day_recon_drilldown as _day_recon_drilldown
from . import pickup_drilldown as _pickup_drilldown
from . import recon_drilldown as _recon_drilldown
from . import ops_chargeback_drilldown as _ops_chargeback_drilldown
from . import three_way_drilldown as _three_way_drilldown
from . import envelope_drilldown as _envelope_drilldown
from . import rollup_drilldown as _rollup_drilldown
from . import external_credit_drilldown as _external_credit_drilldown
from . import chain_drilldown as _chain_drilldown
from . import attempts_drilldown as _attempts_drilldown
from app.modules.commcalc import data_lineage_registry as _lineage
from app.modules.commcalc import goal_measure as _goal_measure
from . import closer_resolution
from . import billpay_netting
from . import submit_refusal as _refusal
from . import dedup_key as _dedup
from . import unfinished_day as _unfinished
from . import closing_source as _closing_src
from app.modules.core import store_open_for_entry as _store_open
from . import closing_grain as _grain_src
from app.modules.account.store_identity import fold_accents as _sid_fold  # noqa: E402
from app.modules.account import store_identity as _store_identity  # noqa: E402
# WHO IS THIS PERSON — one fact, one home (§CORE-08). Pure, stdlib-only, no cycle.
from app.modules.core import person_identity as _person_identity  # noqa: E402
from . import metric_catalog as _metrics
from . import declared_feed_recon as _declared_feed_recon
from . import declared_feed_drilldown as _declared_feed_drilldown
from . import closing_refile as _refile

router = APIRouter(prefix="/closing", tags=["Daily Closing"])

ORG_ID = "00000000-0000-0000-0000-000000000001"


def require_org(org_id: str):
    """Guard: reject a blank org_id (module-local, matches commcalc/account routers).
    The part-qq tender / attempt endpoints call this; it was never defined here, so they
    raised NameError -> bare 500. (No behaviour change for the valid-org default.)"""
    if not org_id:
        raise HTTPException(400, "org_id required")


def _period_label(date_str):
    """'2026-06-15' → 'June 2026'. raw_sales / the daily_sales_actuals RPC store the month-NAME
    period spelling, so passing 'YYYY-MM' silently matched nothing — both closing reconciliations
    (count + money) returned empty for every store. Convert to the spelling the data is stored under."""
    try:
        return dateparser.parse(str(date_str)).strftime("%B %Y")
    except Exception:
        return str(date_str)[:7]


def sb():
    return get_supabase()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


# ── Parsing helpers ──────────────────────────────────────────────────────────────────────
def _money(v) -> float:
    """'$ 1,234.00' / '$ -' / '' → float."""
    s = str(v or "").strip().replace("$", "").replace(",", "").replace(" ", "")
    if s in ("", "-", "—"):
        return 0.0
    try:
        return float(s)
    except Exception:
        return 0.0


def _int(v) -> int:
    s = str(v or "").strip().replace(",", "")
    if s in ("", "-"):
        return 0
    try:
        return int(float(s))
    except Exception:
        return 0


def _date(v) -> str | None:
    s = str(v or "").strip()
    if not s:
        return None
    try:
        return dateparser.parse(s).date().isoformat()
    except Exception:
        return None


def _ts(v) -> str | None:
    s = str(v or "").strip()
    if not s:
        return None
    try:
        return dateparser.parse(s).isoformat()
    except Exception:
        return None


def _norm(c) -> str:
    # THE ONE ACCENT FOLD (`account/store_identity.fold_accents`, 2026-10-10) — dereferenced,
    # never re-spelled: `str.isalnum()` is TRUE for an accented letter, so this fold kept the
    # accent and an accented spelling was a different key from its own plain twin. ASCII input
    # is byte-identical, so no existing match moves; the fold only gains the ones it should
    # always have had.
    return "".join(ch for ch in _sid_fold(c).lower() if ch.isalnum())


# ── DM-Verify / dashboard filter helpers (retail-ops-14, RULE FIVE parity + de-hard-coded market
#    bucketing). SAP-configurable: no hard-coded market/store list anywhere — these just normalize
#    whatever query-string filter the caller sent against whatever market/store/rep strings the org's
#    OWN data actually has. ──────────────────────────────────────────────────────────────────────
def _market_bucket(m) -> str:
    """A store's resolved market, or the explicit '(no market)' bucket for a blank/unresolved one —
    NEVER an empty string. Filtering must compare against this bucketed value, never the raw string,
    so an unresolved/blank-market store can only be excluded by an EXPLICIT '(no market)' deselection,
    never silently dropped by an exact '' != 'Some Market' mismatch (the root cause of DM Verify
    looking empty for a market-scoped caller — see docs/handoffs/retail-ops.md)."""
    m = (m or "").strip()
    return m if m else "(no market)"


def _csv_set(s) -> set[str]:
    return {x.strip() for x in str(s or "").split(",") if x.strip()}


def _resolve_market_filter(market, markets):
    """Combine the legacy singular `market=` param with the new multi-select `markets=` (comma list) —
    both additive/backward-compatible. Returns None (no filter, nothing dropped) or a CASEFOLDED set to
    compare against `_market_bucket(...).casefold()`.

    OWNER BUG REPORT 2026-09-02 ("cash pick up ... for the district managers is not showing the daily
    envelopes"): a scope-'market' login's `app_users.market` is a COMMA-JOINED multi-market grant
    ("Chicago, NY" = the Chicago market AND the NY market — `core.scope.login_grant_breakdown` has
    comma-split it since ruling #6), and several pages auto-apply that raw grant as the singular
    `market=` param. Treating it as ONE market name matched nothing (no store's market is the joined
    string), so a multi-market DM saw ZERO rows while scope-'all' admins saw everything. The singular
    param now ALSO admits its comma-split components — the same decomposition the span/grant side and
    the `markets=` CSV param already apply — while KEEPING the whole string in the set, so a market
    whose canonical name genuinely contains a comma still matches exactly as before. Pure widening:
    never drops a row the old exact match kept."""
    s = _csv_set(markets)
    if not s and market:
        s = {market.strip()} | _csv_set(market)
    return {m.casefold() for m in s} if s else None


def _resolve_store_filter(stores):
    """None (no filter) or an UPPERCASED set of store_codes. Never applied to an unresolved row (no
    store_code at all) — that row has no store identity to filter by, and hiding a 'no closing
    submitted' alert behind an unrelated store pick would recreate the exact silent-drop bug."""
    s = _csv_set(stores)
    return {x.upper() for x in s} if s else None


def _resolve_employee_filter(employees):
    """None (no filter) or a CASEFOLDED set of employee names, the third of the three standard
    filters beside `_resolve_market_filter` and `_resolve_store_filter`.

    OWNER 2026-09-26: *"i cannt pick one stroe or one market whicle doing cash recon"*. He was right,
    and the cause was not a missing picker. Every closing recon endpoint accepted a DIFFERENT SUBSET
    of the standard filters under DIFFERENT SPELLINGS — `/deposit-recon` had no market param at all,
    `/epay-recon` took a singular `store`, `/recon` took a singular `market` and no stores — so on
    most cash screens the value a picker would send had nowhere to go. Market and store already had
    one resolver each; the employee set was built INLINE in `cash_recon_management` and nowhere else,
    which is why it existed on exactly one screen. Three filters, three homes, every endpoint
    dereferencing them — `harness_closing_filter_contract.py` fails the build on an endpoint that
    invents its own spelling or accepts a filter it never applies.

    Casefolded because a name is typed by a human on both sides of the comparison; matched against
    the names a closing row records, so a row with NO employee recorded is never silently dropped by
    an employee pick it cannot answer (the same rule `_resolve_store_filter` states for store_code).
    """
    s = _csv_set(employees)
    return {x.casefold() for x in s} if s else None


def _overlay_canonical_market(client, org_id, rows):
    """Fill each storeops.stores row's BLANK market from THE canonical union map
    (core.scope.market_by_code: storeops.stores ∪ commcalc.store_mapping ∪ store_aliases).

    2026-09-03 (owner "1115 Liberty Ave … fix once for all" directive): every closing surface used
    to read `storeops.stores.market` ONLY (two pickup pages carried their own inline
    stores+store_mapping fallback union — a sibling derivation of the same index), so a store whose
    market is spelled only in commcalc.store_mapping bucketed as '(no market)' and dropped out of a
    DM's market filter. A market already on the storeops row is NEVER overwritten (byte-identical
    for fully-rostered orgs). Returns the same list; never raises — on index failure the rows pass
    through untouched (the pre-existing behavior)."""
    try:
        from app.core import scope as _cscope
        mkt = _cscope.market_by_code(client, org_id)
        for s in (rows or []):
            if not (s.get("market") or "").strip():
                code = str(s.get("store_code") or "").strip().upper()
                if code and mkt.get(code):
                    s["market"] = mkt[code]
    except Exception as e:                                          # pragma: no cover - I/O guard
        print(f"WARN closing _overlay_canonical_market failed: {e}")
    return rows


def _resolve_rep_filter(reps):
    """None (no filter) or a CASEFOLDED set of employee names."""
    s = _csv_set(reps)
    return {x.casefold() for x in s} if s else None


def _date_range_list(d_from: str, d_to: str) -> list[str]:
    """Every CALENDAR date in [d_from, d_to] inclusive, ascending — not just dates that already have a
    daily_closing row, because part of the point of the summary view is to surface a store that worked
    but submitted NOTHING that day."""
    try:
        a = dateparser.parse(str(d_from)).date()
        b = dateparser.parse(str(d_to)).date()
    except Exception:
        return [str(d_from)]
    if a > b:
        a, b = b, a
    out, d = [], a
    while d <= b:
        out.append(d.isoformat())
        d += timedelta(days=1)
    return out


# Sheet header → our field. Keyed by normalized header; several aliases per field.
_FIELD_ALIASES = {
    "submitted_at": ["timestamp"],
    "close_date": ["date"],
    "sfid": ["sfid", "salesforceid"],
    "store_name": ["storename", "store"],
    "employee_name": ["employeename", "employee", "salesrep", "rep"],
    "store_cash": ["storecash", "storecash$"],
    "store_cc": ["storecc", "storecc$"],
    "epay_cash": ["epaycash", "epaycash$"],
    "epay_cc": ["epaycc", "epaycc$"],
    "acc_sale": ["accsale", "accsale$", "accessorysale", "accessorysales"],
    "other_account": ["zellcashappotheraccount", "zellecashappother", "otheraccount", "zellecashapp"],
    "upgrade_count": ["upgrade", "upgrade#", "upgrades"],
    "new_line_count": ["newline", "newline#", "newlines"],
    "postpaid_count": ["postpaid", "postpaid#"],
    "envelope_picture": ["envelopepicture", "envelope", "envelopephoto"],
    "remarks": ["remarks", "remark", "notes"],
}


def _build_colmap(df) -> dict:
    norm_to_actual = {_norm(c): c for c in df.columns}
    out = {}
    for field, aliases in _FIELD_ALIASES.items():
        for a in aliases:
            if _norm(a) in norm_to_actual:
                out[field] = norm_to_actual[_norm(a)]
                break
    return out


def _store_resolver(client, org_id):
    sm = (client.schema("commcalc").table("store_mapping")
          .select("salesforce_id,store_code,store_address").eq("org_id", org_id).execute().data) or []
    by_sfid = {}
    for r in sm:
        sid = (r.get("salesforce_id") or "").strip()
        if sid:
            by_sfid[sid] = r
    return by_sfid


# ── Upload the closing sheet ──────────────────────────────────────────────────────────────
@router.post("/upload")
async def upload_closing(file: UploadFile = File(...), org_id: str = ORG_ID):
    contents = await file.read()
    try:
        if (file.filename or "").lower().endswith(".csv"):
            df = pd.read_csv(io.BytesIO(contents), dtype=str)
        else:
            # the ONE tolerant workbook reader every upload rides (commcalc.router._xlsx_read, 2026-09-20)
            from app.modules.commcalc.router import _xlsx_read, _note_xlsx_repair
            df, _act = _xlsx_read(contents, file.filename, dtype=str)
            _note_xlsx_repair(file.filename, _act)
    except Exception as e:
        raise HTTPException(400, f"Could not read the file: {e}")
    return _ingest_dataframe(sb(), org_id, df)


def _ingest_dataframe(client, org_id: str, df) -> dict:
    """Parse a closing DataFrame (from the sheet upload OR the Google auto-sweep) into
    daily_closing rows, then idempotently replace the sheet-sourced rows for the covered dates
    (manual in-app rows are preserved)."""
    df = df.fillna("")
    cm = _build_colmap(df)
    if "close_date" not in cm or "sfid" not in cm:
        raise HTTPException(400, "This doesn't look like the closing sheet — need at least a Date "
                                 f"and SFID column. Found: {list(df.columns)}")
    by_sfid = _store_resolver(client, org_id)

    def g(row, field):
        col = cm.get(field)
        return row[col] if col else ""

    rows, dates = [], set()
    for _, r in df.iterrows():
        d = _date(g(r, "close_date"))
        if not d:
            continue
        sfid = str(g(r, "sfid")).strip()
        sm_row = by_sfid.get(sfid, {})
        rows.append({
            "org_id": org_id, "period": d[:7], "close_date": d,
            "submitted_at": _ts(g(r, "submitted_at")),
            "sfid": sfid, "store_name": str(g(r, "store_name")).strip(),
            "store_code": sm_row.get("store_code"), "store_address": sm_row.get("store_address"),
            "employee_name": str(g(r, "employee_name")).strip(),
            "store_cash": _money(g(r, "store_cash")), "store_cc": _money(g(r, "store_cc")),
            "epay_cash": _money(g(r, "epay_cash")), "epay_cc": _money(g(r, "epay_cc")),
            "acc_sale": _money(g(r, "acc_sale")), "other_account": _money(g(r, "other_account")),
            "upgrade_count": _int(g(r, "upgrade_count")), "new_line_count": _int(g(r, "new_line_count")),
            "postpaid_count": _int(g(r, "postpaid_count")),
            "envelope_picture": str(g(r, "envelope_picture")).strip(),
            "remarks": str(g(r, "remarks")).strip(), "source": "sheet_upload",
        })
        dates.add(d)

    if not rows:
        raise HTTPException(400, "No rows with a valid Date found.")

    # Idempotent: wipe sheet-sourced rows for the covered dates, keep manual rows, then insert.
    (client.schema("commcalc").table("daily_closing").delete()
     .eq("org_id", org_id).eq("source", "sheet_upload").in_("close_date", sorted(dates)).execute())

    # ── HOW MANY CLOSINGS ONE STORE-DAY TAKES (owner bug report 2026-10-13) — the SIBLING PATH.
    #    This is the second writer of `commcalc.daily_closing`, and it set no dedup key at all, so a
    #    file could do by upload exactly what the submit form did by hand: put a second declaration
    #    of one store-day's cash beside the first, with no index and no guard in the way. It asks the
    #    SAME registry the submit endpoint asks (`closing/closing_grain`, one config read for the
    #    whole file) and SKIPS + REPORTS a row the day is already closed for — never silently, and
    #    never by merging two people's money, which would be a figure nobody declared.
    grain_of = _closing_grain_map(client, org_id, {r["store_code"] for r in rows if r["store_code"]})
    try:
        held = (client.schema("commcalc").table("daily_closing")
                .select("close_date,store_code,employee_name")
                .eq("org_id", org_id).in_("close_date", sorted(dates)).execute().data) or []
    except Exception:
        held = []
    taken = {(str(h.get("close_date")), str(h.get("store_code") or "").strip()): h.get("employee_name")
             for h in held if str(h.get("store_code") or "").strip()}
    keep, skipped = [], []
    for r in rows:
        code = str(r["store_code"] or "").strip()
        key = (r["close_date"], code)
        if code and _grain_src.blocks_other_reps(grain_of.get(code)) and key in taken:
            skipped.append({"close_date": r["close_date"], "store_code": code,
                            "employee_name": r["employee_name"],
                            "already_closed_by": taken[key] or None})
            continue
        keep.append(r)
        if code:
            taken.setdefault(key, r["employee_name"])
    for i in range(0, len(keep), 500):
        client.schema("commcalc").table("daily_closing").insert(keep[i:i + 500]).execute()

    unresolved = sum(1 for r in keep if not r["store_code"])
    return {"rows_saved": len(keep), "dates": sorted(dates), "unresolved_stores": unresolved,
            "skipped_already_closed": skipped}


# ── Available dates (for the picker) ──────────────────────────────────────────────────────
@router.get("/dates")
def closing_dates(period: str = None, org_id: str = ORG_ID):
    q = sb().schema("commcalc").table("daily_closing").select("close_date").eq("org_id", org_id)
    if period:
        q = q.eq("period", period)
    rows = q.execute().data or []
    counts = {}
    for r in rows:
        d = r.get("close_date")
        if d:
            counts[d] = counts.get(d, 0) + 1
    return [{"date": d, "rows": counts[d]} for d in sorted(counts, reverse=True)]


# ── Raw rows (in-app entry / browsing) ────────────────────────────────────────────────────
@router.get("/days")
def closing_rows(date: str = None, store_code: str = None, date_from: str = None,
                 date_to: str = None, org_id: str = ORG_ID):
    """LIVE: ClosingSubmitForm.tsx's rep-closing-form calls this on every mount
    (`/closing/days?date=${f.close_date}`) to show that store/date's already-submitted rows. `date`/
    `date_from`/`date_to` used to reach `.eq/.gte/.lte("close_date", ...)` completely unvalidated — a
    garbage string raises inside the Supabase client (an uncaught 500), not a clean 4xx. Same
    dateparser-parse-or-400 guard `closing_summary`/`closing_submissions`/`closing_rollup` already
    apply (2026-07-30 nit sweep, N2/NIT-3) — normalizes each provided value to YYYY-MM-DD; an
    omitted param is untouched (this endpoint has no required date at all, unlike those three)."""
    try:
        if date:      date = dateparser.parse(str(date)).date().isoformat()
        if date_from: date_from = dateparser.parse(str(date_from)).date().isoformat()
        if date_to:   date_to = dateparser.parse(str(date_to)).date().isoformat()
    except Exception:
        raise HTTPException(400, "date/date_from/date_to must be valid dates (YYYY-MM-DD)")
    q = sb().schema("commcalc").table("daily_closing").select("*").eq("org_id", org_id)
    if date:      q = q.eq("close_date", date)
    if store_code: q = q.eq("store_code", store_code)
    if date_from: q = q.gte("close_date", date_from)
    if date_to:   q = q.lte("close_date", date_to)
    return q.order("close_date", desc=True).limit(2000).execute().data or []


# ── Dashboard detail (retail-ops-13, OWNER DIRECTIVE 2026-07-27): EVERY submitted column, one row per
#    rep-submission, with the standard filter bar (date range / store / market / rep) + export. READ
#    ONLY — reuses the exact existing gate/recon helpers (_b2b_day / _rep_b2b / _money_issues) rather
#    than re-implementing them, so this view can never diverge from the real close-gate math and never
#    writes anything. Secrecy boundary is preserved: the coarse gate_status (ok/flagged/blocked/
#    recon_pending) is always included, but the DOLLAR reasons/B2B figures (gate_reasons/b2b_cash/
#    b2b_card) are populated only for a caller who passes the existing _can_mgmt_review gate — the same
#    boundary /closing/management and /closing/attempts already enforce, so a rep or DM viewing the main
#    dashboard still never sees the true system figure, exactly like the 3-try submit flow already keeps
#    secret today.
_SUBMISSIONS_MAX_ROWS = 8000
_SUBMISSIONS_MAX_STATUS_DATES = 45   # bound _b2b_day replays on a very wide date range (mirrors the
                                     # existing closing_stale_stores provider's "bounded to at most 14" pattern


def _row_display_tenders(r: dict) -> dict:
    """Best-effort per-tender breakdown for ONE submitted row, for the BUILT-IN SEVEN tenders only.

    Both column eras are `envelope_report.standard_tender_amounts` — the one home this function's own
    body used to be (moved there 2026-12-02 so the classification in `tender_config.declared_legs`
    can read it without importing this router). A pre-mig103 sheet_upload row is re-derived from the
    legacy store_cash/store_cc/epay_cash/epay_cc/other_account split, the EXACT fallback create_row
    applies at write time, so this is a read-time re-derivation and never new math.

    NOT the answer to "how much cash/card did this row declare": a tenant that declared a second cash
    register carries it outside these seven columns. That answer is `_row_declared_legs` below."""
    return envelope_report_mod.standard_tender_amounts(r)


def _org_tender_axis(client, org_id) -> dict:
    """The org's DECLARED tender axis — the required argument every money reader now carries, so that
    "which of this row's money is cash" is answered from `commcalc.closing_tender_def.recon_class`
    and never from a list of columns a caller chose itself (owner report 2026-12-02; §29.15).

    One org-scoped read, cached per request by the callers that loop (org_ctx / the endpoint). A
    tenant that declared nothing gets the house axis from `tender_config.declared_axis` — the same
    fallback `tender_axis` has always applied — so its behaviour is byte-identical."""
    from . import tender_config
    try:
        defs, _maps = tender_config.load_tender_config(client, org_id)
    except Exception:
        defs = []
    return tender_config.declared_axis(defs, CANON_TENDERS, CANON_TENDER_LABEL)


def _merge_leg_parts(leg_rows, leg):
    """Fold the per-row register breakdowns of a store-day into one list, summed per tender key and
    kept in the axis order each row already carried. `leg=None` folds the `unclassified` parts — the
    money sitting on a key the org has NOT declared, which a surface must be able to SAY rather than
    quietly add to a leg or drop (owner directive 2026-10-30)."""
    agg, order = {}, []
    for lg in (leg_rows or []):
        parts = (lg.get("unclassified") or []) if leg is None else ((lg.get("parts") or {}).get(leg) or [])
        for p in parts:
            k = p.get("key")
            if k not in agg:
                agg[k] = {"key": k, "label": p.get("label") or k, "amount": 0.0}
                order.append(k)
            agg[k]["amount"] = round(agg[k]["amount"] + _f(p.get("amount")), 2)
    return [agg[k] for k in order if agg[k]["amount"]]


def _row_declared_legs(r: dict, tender_axis: dict) -> dict:
    """What ONE row declared as cash / card / other, with the per-register breakdown — through
    `envelope_report.declared_legs` → `tender_config.declared_legs`, the one home. `tender_axis` is
    required; see `tender_config.declared_legs`."""
    return envelope_report_mod.declared_legs(r, tender_axis)


def _row_epay_display(r: dict) -> dict:
    """OWNER BUG REPORT 2026-07-29 ('DM verify shows ePay cash $0.00 but the daily closing shows
    epay was $70 in cash'): the informational ePay bill-payment breakdown for ONE submitted row — how
    much of the row's declared cash/credit was ePay. Deliberately SEPARATE from
    _row_display_tenders/totals['epay_cash']/totals['epay_cc'] (untouched, still always 0 for a
    mig103+ row) because money_recon's `closing_cash = totals['epay_cash'] + totals['store_cash']`
    relies on that always-0 invariant to avoid double-counting epay (already folded into store_cash/
    t_cash) — this helper/its dedicated `epay_on_cash`/`epay_on_cc` totals keys are read-only DISPLAY
    additions, never fed into that (or any other) recon formula.
    A mig103+ row (has_t, i.e. any t_* column populated) carries the real breakdown in
    epay_on_cash/epay_on_credit/epay_on_acima (create_row always zeroes the legacy epay_cash/epay_cc
    columns for these rows — a SUBSET of t_cash/t_credit, not additional money). A pre-mig103
    sheet_upload row has no epay_on_* columns at all; its legacy epay_cash/epay_cc columns hold a
    REAL, separate value instead (already added into store_cash/store_cc's own total there — see
    _row_display_tenders' fallback branch), so surfacing them unchanged is correct for that era too."""
    # The era test is `envelope_report.is_modern_row` — the ONE home for it (owner bug 2026-10-02);
    # this tuple used to be spelled here and a narrower version of it in two other places.
    has_t = envelope_report_mod.is_modern_row(r)
    # The CASH leg of this split is `envelope_report.declared_billpay_cash` — the one home for "how
    # much of the drawer was bill payments" in either era (owner bug 2026-10-02). The credit leg has
    # no basis math and so no shared home; its era branch reads the same `has_t` test.
    if has_t:
        return {"cash": envelope_report_mod.declared_billpay_cash(r),
                "cc": round(_f(r.get("epay_on_credit")) + _f(r.get("epay_on_acima")), 2)}
    return {"cash": envelope_report_mod.declared_billpay_cash(r), "cc": _f(r.get("epay_cc"))}


@router.get("/submissions")
def closing_submissions(date_from: str = None, date_to: str = None,
                        authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Every daily_closing row (one per rep-submission) in [date_from, date_to] (inclusive; defaults to
    the current month), with ALL submitted columns + resolved market + DM-verify status + a re-derived
    close-gate status badge. Powers the Daily Closing dashboard's detail table."""
    client = sb()
    _pos = _pos_term(client, org_id)   # the tenant's POS name in copy (report_labels.pos_term)
    today = _biz_today_iso()
    if not date_from and not date_to:
        date_from, date_to = today[:8] + "01", today
    else:
        date_to = date_to or today
        date_from = date_from or (date_to[:8] + "01")
    # N2 (2026-07-30 nit sweep): mirror closing_rollup's own defensive parse (Gate-1 NIT-3,
    # 2026-07-28) — an un-validated garbage date_from/date_to reaching gte()/lte() against a real
    # `date` column raises inside the Supabase client (an uncaught 500), not a clean 400. Validate +
    # normalize here so a bad value fails loudly as a real 4xx instead.
    try:
        date_from = dateparser.parse(str(date_from)).date().isoformat()
        date_to = dateparser.parse(str(date_to)).date().isoformat()
    except Exception:
        raise HTTPException(400, "date_from/date_to must be valid dates (YYYY-MM-DD)")
    if date_from > date_to:
        date_from, date_to = date_to, date_from

    rows = (client.schema("commcalc").table("daily_closing").select("*").eq("org_id", org_id)
            .gte("close_date", date_from).lte("close_date", date_to)
            .order("close_date", desc=True).limit(_SUBMISSIONS_MAX_ROWS).execute().data) or []
    truncated = len(rows) >= _SUBMISSIONS_MAX_ROWS

    # retail-ops-26 (cross-endpoint audit, OWNER BUG REPORT 2026-08-03 PACKAGE C): the Daily Closing
    # dashboard's detail table (<SubmissionsTable>, powered by this endpoint) had ZERO manager-span
    # keyset enforcement while /closing/rollup's TILES sitting directly above it on the SAME PAGE were
    # just fixed (retail-ops-24) -- a scoped viewer would see correctly-scoped tiles above an org-wide
    # detail table, the identical "tiles != table" bug class in a different pair of surfaces. Gated
    # HERE, right after the raw fetch (truncated is computed from the RAW org-wide fetch on purpose --
    # it reflects whether the query's own cap was hit, independent of scope) and BEFORE any downstream
    # computation (market resolution, DM-verification join, gate-status re-derivation) touches `rows`,
    # so every one of those stays consistent with the visible row set -- same "gate at admission" rule
    # as closing_rollup/tender-recon-3way. An identity-less row (no store_code/store_address at all) is
    # excluded for a scoped viewer, kept for an unscoped one -- same precedent.
    from app.modules.storeops.router import scope_keyset, in_keyset
    ks = scope_keyset(authorization, org_id)
    if ks is not None:
        rows = [r for r in rows if in_keyset(ks, r.get("store_code"), r.get("store_address"))]

    # Market resolution (store_code -> market), same union source as GET /closing/stores.
    try:
        store_rows = _overlay_canonical_market(client, org_id,
                      (client.schema("storeops").table("stores").select("store_code,market")
                       .eq("org_id", org_id).execute().data) or [])
    except Exception:
        store_rows = []
    market_by_code = {s.get("store_code"): (s.get("market") or "").strip()
                      for s in store_rows if s.get("store_code")}

    dates = sorted({r.get("close_date") for r in rows if r.get("close_date")})

    # DM verification, per (store_code, close_date).
    vers = {}
    if dates:
        try:
            vrows = (client.schema("commcalc").table("daily_closing_verification").select("*")
                     .eq("org_id", org_id).in_("close_date", dates).execute().data) or []
        except Exception:
            vrows = []
        for v in vrows:
            vers[(v.get("store_code"), v.get("close_date"))] = v

    # Custom tender/count-field labels (best-effort, ONE extra read each — not per row).
    from . import count_config, tender_config
    try:
        clabels = {d.get("field_key"): (d.get("label") or d.get("field_key"))
                   for d in count_config.load_count_config(client, org_id)}
    except Exception:
        clabels = {}
    try:
        _tdefs, _tmaps = tender_config.load_tender_config(client, org_id)
        tlabels = {d.get("tender_key"): (d.get("label") or d.get("tender_key")) for d in _tdefs}
    except Exception:
        _tdefs, tlabels = [], {}
    # The DECLARED axis, once per request — what makes "which money is cash" the tenant's answer
    # rather than this endpoint's own column list (owner report 2026-12-02, §29.15).
    _axis = tender_config.declared_axis(_tdefs, CANON_TENDERS, CANON_TENDER_LABEL)

    can_review = _can_mgmt_review(_caller_perms(client, authorization))

    # Gate-status re-derivation: replay each distinct close_date's B2B day ONCE (cached), capped so a
    # huge date range can't fire dozens of heavy sales-day queries per row.
    # Prioritize the MOST RECENT distinct dates when capped (an admin widening the range still gets
    # today's/this-week's rows computed first; older ones degrade to 'not_computed' rather than guessing).
    status_dates = sorted(dates, reverse=True)[:_SUBMISSIONS_MAX_STATUS_DATES]
    status_capped = len(dates) > _SUBMISSIONS_MAX_STATUS_DATES
    day_cache = {}
    for d in status_dates:
        try:
            day_cache[d] = _b2b_day(client, org_id, d)
        except Exception:
            day_cache[d] = None

    out = []
    for r in rows:
        code = r.get("store_code")
        d = r.get("close_date")
        mkt = market_by_code.get(code) or ""
        tenders = _row_display_tenders(r)
        # Declared cash / card are the TENANT'S legs, not these seven columns: a tenant with a second
        # declared cash register had that money off the gate entirely before 2026-12-02 (§29.15).
        _legs = _row_declared_legs(r, _axis)
        declared_cash = _legs["cash"]
        declared_credit = _legs["card"]

        gate_status, reasons, b2b_cash, b2b_card = "not_computed", [], None, None
        # retail-ops-25 (PACKAGE B, OWNER DIRECTIVE 2026-08-03 "one tile for cash short and one for
        # cash over"): structured $ amounts for the two new dashboard tiles — captured from the SAME
        # `_money_issues` call already made here (never a second/different computation). `cash_short`
        # is the "cash" issue's BLOCK amount (declared < B2B, i.e. short); `cash_over` is the "cash"
        # issue's FLAG amount (declared > B2B). Never netted against each other — a row can only ever
        # produce one or the other (or neither), so summing both across rows on the frontend is safe.
        cash_short_amount, cash_over_amount = 0.0, 0.0
        day = day_cache.get(d)
        if day is not None:
            if not day.get("has_data"):
                gate_status = "recon_pending"
            else:
                repb = _rep_b2b(day, code, r.get("employee_name") or "") if code else None
                if repb is None or not repb.get("tenders_available", True):
                    gate_status = "recon_pending"
                else:
                    issues = _money_issues(declared_cash, declared_credit, repb["cash"], repb["card"], pos=_pos)
                    blocks = [i["reason"] for i in issues if i["severity"] == "block"]
                    flags = [i["reason"] for i in issues if i["severity"] == "flag"]
                    gate_status = "blocked" if blocks else ("flagged" if flags else "ok")
                    reasons = blocks + flags
                    b2b_cash, b2b_card = repb["cash"], repb["card"]
                    for i in issues:
                        if i["metric"] != "cash":
                            continue
                        if i["severity"] == "block":       # cash short (declared < B2B)
                            cash_short_amount = round(-i["variance"], 2)
                        elif i["severity"] == "flag":       # cash over (declared > B2B)
                            cash_over_amount = round(i["variance"], 2)

        custom_t = r.get("tenders") if isinstance(r.get("tenders"), dict) else {}
        custom_tenders_display = ", ".join(f"{tlabels.get(k, k)}: {_usd(_f(v))}" for k, v in custom_t.items() if _f(v))
        row_counts = r.get("counts") if isinstance(r.get("counts"), dict) else {}
        custom_counts_display = ", ".join(f"{clabels.get(k, k)}: {v}" for k, v in row_counts.items()
                                          if k not in count_config.STD_FIELD_KEYS)

        ver = vers.get((code, d)) or {}
        out.append({
            "id": r.get("id"), "close_date": d, "submitted_at": r.get("submitted_at"),
            "store_code": code, "store_address": r.get("store_address") or r.get("store_name") or code or "—",
            "market": mkt or "(no market)",
            "employee_name": r.get("employee_name"), "source": r.get("source"),
            "t_cash": tenders["cash"], "t_credit": tenders["credit"], "t_ext_cc": tenders["ext_cc"],
            "t_gift": tenders["gift"], "t_store_acct": tenders["store_acct"], "t_zelle": tenders["zelle"],
            "t_acima": tenders["acima"], "custom_tenders": custom_tenders_display,
            # The declared legs (§29.15) ride BESIDE the seven columns, with the per-register
            # breakdown, so accounting and DM verification see POS A and POS B separately AND added
            # up (owner 2026-12-02) — and so `total_collected` stops dropping every declared tender
            # the tenant added beyond the built-in seven.
            "declared_cash": _legs["cash"], "declared_card": _legs["card"],
            "declared_cash_parts": _legs["parts"]["cash"], "declared_card_parts": _legs["parts"]["card"],
            "declared_cash_label": tender_config.legs_label(_legs["parts"]["cash"]),
            "declared_card_label": tender_config.legs_label(_legs["parts"]["card"]),
            "undeclared_tenders": _legs["unclassified"],
            "total_collected": round(_legs["cash"] + _legs["card"] + _legs["other"], 2),
            "acc_sale": _f(r.get("acc_sale")),
            "epay_on_cash": _f(r.get("epay_on_cash")), "epay_on_credit": _f(r.get("epay_on_credit")),
            "epay_on_acima": _f(r.get("epay_on_acima")),
            "upgrade_count": _int(r.get("upgrade_count")), "new_line_count": _int(r.get("new_line_count")),
            "postpaid_count": _int(r.get("postpaid_count")), "custom_counts": custom_counts_display,
            "expense_amount": _f(r.get("expense_amount")), "expense_description": r.get("expense_description"),
            "expense_approved": bool(r.get("expense_approved")),
            "gate_status": gate_status,
            "gate_reasons": (reasons if can_review else []),
            "b2b_cash": (b2b_cash if can_review else None), "b2b_card": (b2b_card if can_review else None),
            "cash_short_amount": (cash_short_amount if can_review else 0.0),
            "cash_over_amount": (cash_over_amount if can_review else 0.0),
            "attempts": _int(r.get("attempts")) or 1, "auto_accepted": bool(r.get("auto_accepted")),
            "mgmt_flag": bool(r.get("mgmt_flag")),
            "released_at": r.get("released_at"), "released_by": r.get("released_by"),
            "correction_count": _int(r.get("correction_count")),
            "dm_verified": bool(ver.get("verified")), "dm_verified_by": ver.get("verified_by"),
            "dm_verified_at": ver.get("verified_at"),
            # DM-MODIFIED figures side by side with the store-entered originals above (owner
            # 2026-09-02: "the user should be able to see the original data entered by the store
            # … and the modified data by the DM" in the date-range export). Store-day grain — the
            # same verification row repeats on each of that store-day's rep rows, honestly.
            **_verification_audit.submission_dm_fields(ver),
            # Reference only — the raw storage path, never a signed URL (no per-row network round trip
            # to Storage on a list endpoint that can return thousands of rows). `envelope_view_url` is
            # the CLICKABLE form for exports: an org-scoped API link that signs the private-bucket
            # photo on demand and redirects (GET /closing/envelope-view).
            "envelope_picture": r.get("envelope_picture"),
            "envelope_view_url": (f"/api/v1/closing/envelope-view?row_id={r.get('id')}&org_id={org_id}"
                                  if r.get("envelope_picture") else None),
            "remarks": r.get("remarks"),
        })

    # ── THE DASHBOARD'S TWO CASH TILES NAME THEIR EVIDENCE (§CORE-17) ───────────────────────────
    # The same `_money_issues` cash verdict the recon counts, folded as money — declared beside its
    # sibling in `closing/recon_drilldown.py`, not in a second file. The feed each row was compared
    # against is DEREFERENCED from the day read (`_b2b_day`'s `sales_tables`, §CORE-17.3c) rather
    # than named here.
    #
    # GATED ON THE SAME BOUNDARY THE FIGURES ARE. `can_review` already zeroes `cash_short_amount`,
    # `cash_over_amount`, `b2b_cash` and the gate reasons for a caller without company-wide money
    # review. Serving the panels anyway would hand that caller the evidence behind figures the
    # endpoint deliberately withholds, so there are no panels at all for them — the screen then
    # offers no link, which is the one-home offer rule doing its job (`useDrillTile().dl`).
    _sub_drill = None
    if can_review:
        _sub_sales_tables = tuple(sorted({t for d in day_cache.values()
                                          for t in ((d or {}).get("sales_tables") or ())}))
        _sub_drill = _recon_drilldown.submission_drilldowns(
            out, _recon_drilldown.submission_totals(out), sales_tables=_sub_sales_tables)
    return {"rows": out, "date_from": date_from, "date_to": date_to, "truncated": truncated,
            "status_capped": status_capped, "status_dates_computed": len(status_dates),
            "status_dates_total": len(dates), "can_review": can_review,
            "drilldown": _sub_drill}


# ── Stores (for the rep submission form's store picker) ────────────────────────────────────
def _norm_addr(v):
    """Address as a comparison key: case/whitespace-insensitive. Deliberately NOT a street-suffix
    normalizer ('Ave' vs 'Avenue' stay different) — this only has to collapse rows that carry the
    SAME address string, which is exactly how a duplicate store_code twin presents."""
    return " ".join(str(v or "").split()).strip().lower()


@router.get("/stores")
def closing_stores(org_id: str = ORG_ID):
    """Store options for the in-app closing form — SFID + canonical store + market.

    ⚠️ ONE OPTION PER PHYSICAL STORE. A tenant's store vocabulary splits routinely (an onboarding
    import invents structured codes like 'LUX-NY-PENN' for stores already keyed '957'), and this
    endpoint used to key purely on store_code — so the SAME shop appeared TWICE in the Daily Closing
    picker, once under each spelling. That is not cosmetic: luxelink 2026-08-05..08-10 filed 29
    closings / $9,413.16 of declared cash against the twin nobody else reads, and its cash-on-hand,
    pickups and envelope payouts silently split across two identities.

    Collapse rule, in priority order:
      1. an EXPLICIT commcalc.store_aliases row (alias -> store_code) — an admin has confirmed the two
         spellings are one store; the alias never gets its own option.
      2. same normalized store_address inside store_mapping — the twin case above.
    The survivor of a collapsed group is the code storeops.stores (the store MASTER) knows, so the
    option always carries the identity the rest of the platform writes. The absorbed spellings ride
    along in `aliases` rather than vanishing, so this is diagnosable from the response alone.

    SAFETY: if two codes at one address are BOTH in the store master, they are two real stores the
    admin created deliberately (a suite split) and BOTH are emitted — collapsing only ever happens
    toward a single canonical code, never between two of them."""
    client = sb()
    sm = (client.schema("commcalc").table("store_mapping")
          .select("salesforce_id,store_code,store_address").eq("org_id", org_id).execute().data) or []
    # `is_active` rides along so every surface can SAY what a store's state is (owner directive
    # 2026-12-16, index §CORE-94). No option is REMOVED here: fifteen report screens read this list
    # to filter PAST periods, and dropping a closed store would take its money off those reports —
    # the §ACCOUNT-04 mistake from the other direction. The ENTRY form drops them (its own rule,
    # from the same fact), and the write endpoints refuse them whatever the browser sends.
    stores = _overlay_canonical_market(client, org_id,
             (client.schema("storeops").table("stores").select("store_code,address,market,is_active").eq("org_id", org_id).execute().data) or [])
    mkt = {s.get("store_code"): s.get("market") for s in stores if s.get("store_code")}
    addr = {s.get("store_code"): s.get("address") for s in stores if s.get("store_code")}
    canonical = {c for c in ((s.get("store_code") or "").strip() for s in stores) if c}

    # (1) explicit alias map — read defensively: a tenant with no Store-Matching rows, or the table
    # absent entirely, must degrade to the address rule, never 500 the closing form.
    alias_to_code = {}
    try:
        for a in (client.schema("commcalc").table("store_aliases").select("alias,store_code")
                  .eq("org_id", org_id).limit(5000).execute().data) or []:
            al, tgt = str(a.get("alias") or "").strip(), str(a.get("store_code") or "").strip()
            if al and tgt and al.lower() != tgt.lower():
                alias_to_code[al.lower()] = tgt
    except Exception as e:
        print(f"WARN closing_stores store_aliases read failed (falling back to address rule): {e}")

    by_code = {}
    for r in sm:
        code = (r.get("store_code") or "").strip()
        if not code:
            continue
        by_code[code] = {"sfid": (r.get("salesforce_id") or "").strip(), "store_code": code,
                         "store_address": r.get("store_address") or addr.get(code) or code,
                         "market": mkt.get(code) or ""}
    # A store created under StoreOps Admin (storeops.stores) but not yet in the commcalc store_mapping
    # must STILL appear in Daily Closing — union it in so new stores propagate here immediately.
    for s in stores:
        code = (s.get("store_code") or "").strip()
        if code and code not in by_code:
            by_code[code] = {"sfid": "", "store_code": code,
                             "store_address": s.get("address") or code, "market": s.get("market") or ""}

    # ── collapse ──
    groups = {}          # group key -> [code, ...]
    for code in by_code:
        # An alias must group under the key its TARGET computes, not under a key of its own — otherwise
        # 'PENN-OLD' -> '957' lands in ("code","957") while '957' lands in ("addr","957 pennsylvania
        # avenue") and the two never meet. Resolve to the root FIRST, then key off the root's address.
        # One hop only (store_aliases is UNIQUE on the alias, so chains are not a supported shape).
        tgt = alias_to_code.get(code.lower())
        root = tgt if (tgt and tgt in by_code) else code
        root_addr = by_code[root]["store_address"]
        key = ("addr", _norm_addr(root_addr)) if root_addr else ("code", root)
        groups.setdefault(key, []).append(code)

    out = []
    for key, codes in groups.items():
        masters = [c for c in codes if c in canonical]
        if len(codes) == 1 or len(masters) > 1:
            out.extend(by_code[c] for c in codes)     # nothing to collapse, or two real stores
            continue
        # deterministic survivor: the store master's code, else the SFID-bearing one, else sorted-first
        winner = masters[0] if masters else next(
            (c for c in sorted(codes) if by_code[c]["sfid"]), sorted(codes)[0])
        row = dict(by_code[winner])
        row["aliases"] = sorted(c for c in codes if c != winner)
        out.append(row)

    # ── WHO PRODUCES THIS STORE'S CLOSING (owner 2026-10-02, mig 1035). The picker carries each
    #    option's source off the ONE registry, so the form can tell a rep up front that a store takes
    #    its closing from the sales feed instead of letting them fill the whole form and hit a 409.
    #    Resolved from a SINGLE config read for the whole list. ──
    _srcmap = _closing_source_map(client, org_id, [str(r.get("store_code") or "") for r in out])
    for r in out:
        r["closing_source"] = _srcmap.get(str(r.get("store_code") or ""), _closing_src.HOUSE_DEFAULT)

    # ── IS THIS STORE STILL OPEN (owner directive 2026-12-16, index §CORE-94). Stamped, not
    #    filtered: see the note on the roster read above. Off the ONE home, from a SINGLE roster read
    #    for the whole list, and an option the roster does not hold reads OPEN — unknown is not
    #    closed, that module's own posture. ──
    _openmap = _store_open.open_index(client, org_id)
    for r in out:
        r["is_active"] = _store_open.refusal_for(r.get("store_code"), _openmap) is None

    out.sort(key=lambda s: str(s.get("store_address") or ""))
    return out


# ── Monthly rollup (dashboard summaries: per-store + per-rep over a period) — retail-ops-14
#    (OWNER DIRECTIVE 2026-07-28): gained date_from/date_to (backward-compatible with period=YYYY-MM,
#    which still wins if both are sent), stores=/reps= (comma lists, additive to market=/markets=), and
#    bucket-aware market matching so an unresolved/blank-market store can never be silently dropped by a
#    market filter (mirrors the /closing/summary fix — same root cause, same "(no market)" bucket). ──
@router.get("/rollup")
def closing_rollup(period: str = None, date_from: str = None, date_to: str = None,
                   market: str = None, markets: str = None, stores: str = None, reps: str = None,
                   authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Aggregate daily_closing for a YYYY-MM period OR an explicit [date_from, date_to] range into
    per-store and per-rep money + counts + days-submitted, plus DM verification coverage. Powers the
    Daily Closing dashboard (tiles + By-store/By-rep tabs)."""
    if not period and not date_from and not date_to:
        raise HTTPException(400, "period (YYYY-MM) or date_from/date_to required")
    client = sb()
    q = client.schema("commcalc").table("daily_closing").select("*").eq("org_id", org_id)
    if period:
        q = q.eq("period", period)
    else:
        d_from = date_from or date_to
        d_to = date_to or date_from
        # Defensive parse (Gate-1 NIT-3, 2026-07-28) — mirrors _date_range_list's use of dateparser
        # before ANY value reaches PostgREST: an un-validated garbage string in gte()/lte() against a
        # date column raises inside the Supabase client (an uncaught 500), not a clean 400. Validate +
        # normalize to YYYY-MM-DD here so a bad date_from/date_to fails loudly with a real 4xx instead.
        try:
            d_from = dateparser.parse(str(d_from)).date().isoformat()
            d_to = dateparser.parse(str(d_to)).date().isoformat()
        except Exception:
            raise HTTPException(400, "date_from/date_to must be valid dates (YYYY-MM-DD)")
        if d_from > d_to:
            d_from, d_to = d_to, d_from
        q = q.gte("close_date", d_from).lte("close_date", d_to)
        date_from, date_to = d_from, d_to
    rows = (q.limit(50000).execute().data) or []
    # N3 (2026-07-30 nit sweep): this roster fetch used to be UNGUARDED — a transient storeops.stores
    # failure would 500 the whole dashboard rollup rather than just degrade the market filter. Now
    # matches the ops-chargebacks endpoint's own established degrade (Gate-1 NIT-4b): on failure,
    # resolve nothing (market/address fall back to their existing "unresolved" defaults) instead of
    # crashing, and `market_filter_skipped` (below) tells the caller a REQUESTED market filter didn't
    # actually run — rather than leaving that silent, the way NIT-4b originally left it elsewhere.
    try:
        store_rows = _overlay_canonical_market(client, org_id,
                     (client.schema("storeops").table("stores").select("store_code,address,market").eq("org_id", org_id).execute().data) or [])
        _roster_ok = True
    except Exception:
        store_rows = []
        _roster_ok = False
    store_meta = {s.get("store_code"): s for s in store_rows if s.get("store_code")}

    market_set = _resolve_market_filter(market, markets)
    # True only when a market filter was actually requested AND the roster it depends on failed to
    # load — never true for an unfiltered call, never true when the roster loaded fine. Neutralize
    # market_set itself (never silently mis-filter every row into "(no market)" on a missing roster).
    market_filter_skipped = bool(market_set is not None and not _roster_ok)
    if market_filter_skipped:
        market_set = None
    store_set = _resolve_store_filter(stores)
    rep_set = _resolve_rep_filter(reps)
    # retail-ops-24 (OWNER BUG REPORT 2026-08-03): the manager-span keyset used to be applied only to
    # `by_store`/`by_rep` AFTER `grand` (the tiles) was already accumulated over every kept row — a
    # span-restricted viewer (e.g. a DM) saw ORG-WIDE money in the top tiles while the table beneath
    # showed only their stores (observed: ePay-cash tile $174,227 vs table footer $135,106, delta =
    # out-of-span stores — a real privacy/span leak, not just a cosmetic mismatch). Fixed by resolving
    # the keyset here, BEFORE the accumulation loop, and gating row admission on it in the loop itself
    # (same place market_set/store_set/rep_set already gate) — so `grand`/`by_store`/`by_rep`/
    # `verified_keys`/`submitted_keys` are all computed over the exact same visible row set. An
    # unscoped caller (`ks is None`) is byte-identical to before (in_keyset() is a no-op unrestricted).
    from app.modules.storeops.router import scope_keyset, in_keyset
    ks = scope_keyset(authorization, org_id)

    # Verification coverage — filter by period prefix (period mode) or the explicit range (range mode).
    # "period + '-31'" would make an invalid date (e.g. 2026-06-31) that Postgres rejects on the date
    # cast, so the range compare stays in Python too; the verification table is small either way.
    vers = (client.schema("commcalc").table("daily_closing_verification")
            .select("store_code,close_date,verified").eq("org_id", org_id).execute().data) or []
    # Key on NORMALIZED (store_code.strip(), close_date[:10]) — same as the missed-verify detector
    # (ops_chargebacks) — so a stray time-component on close_date or whitespace on store_code can't empty
    # the verified∩submitted intersection (which would show a card "Verified" yet the tile 0/N).
    def _vkey(store, cd):
        return ((str(store or "").strip()), str(cd or "")[:10])
    if period:
        verified_keys = {_vkey(v.get("store_code"), v.get("close_date")) for v in vers
                         if v.get("verified") and str(v.get("close_date") or "")[:10].startswith(period)}
    else:
        verified_keys = {_vkey(v.get("store_code"), v.get("close_date")) for v in vers
                         if v.get("verified") and date_from <= str(v.get("close_date") or "")[:10] <= date_to}

    MONEY = ("store_cash", "store_cc", "epay_cash", "epay_cc", "acc_sale", "other_account")
    COUNT = ("upgrade_count", "new_line_count", "postpaid_count")

    def blank():
        d = {k: 0.0 for k in MONEY}
        d.update({k: 0 for k in COUNT})
        # retail-ops-22 (OWNER DIRECTIVE 2026-08-03 "Daily Closing dashboard should also show the epay
        # bill payments"): the dashboard's cashTotal/cardTotal already read `epay_cash`/`epay_cc` (the
        # legacy columns, MONEY tuple above) but never rendered them as their own figure — and for a
        # mig103+ row those legacy columns are ALWAYS ZEROED (create_row folds epay into store_cash/
        # t_cash instead; see `_row_epay_display`'s docstring), so naively surfacing epay_cash/epay_cc
        # alone would show $0 for a modern tenant. `epay_on_cash`/`epay_on_cc` are the SAME era-aware
        # display figure `/closing/summary` (DM verify) already proves correct — additive-only, never
        # read by any recon/gate formula, never changes what store_cash/store_cc/totals compute.
        d.update({"epay_on_cash": 0.0, "epay_on_cc": 0.0})
        d.update({"rows": 0, "_days": set()})
        return d

    by_store, by_rep, grand = {}, {}, blank()
    _sd, _sd_code = {}, {}   # per-(store key, day) rep-sum + its store_code, for the TKT-1030 overlay
    # THE SAME STORE-DAYS, WITH THEIR COUNTS AND THEIR NAMES — the drill-down population for every
    # tile on the dashboard (§CORE-17). Kept as a SEPARATE dict rather than widened into `_sd` on
    # purpose: `_sd`'s every field is walked by the overlay loop below, and a figure the overlay does
    # not know about has no business being handed to it.
    _sd_counts, _sd_meta = {}, {}
    kept_rows = []
    for r in rows:
        raw_code = r.get("store_code")
        key = raw_code or f"name:{r.get('store_name') or '—'}"
        meta = store_meta.get(raw_code, {}) if raw_code else {}
        mk_bucket = _market_bucket(meta.get("market"))
        if market_set is not None and mk_bucket.casefold() not in market_set:
            continue
        # A store filter never touches a row with NO store_code identity at all (no picker could ever
        # offer it). OWNER BUG REPORT 2026-07-29 ("choosing 509 Nostrand also showed b1/b2701/b418"):
        # this used to gate on `meta` (whether the code was found in the CURRENT storeops.stores
        # roster fetch) instead of on `raw_code` itself — a REAL, non-blank store_code that simply
        # isn't (yet, or no longer) in that roster snapshot bypassed the filter entirely and showed up
        # regardless of what was picked, the exact "canonical-mode bypass" — a store WITH a real code
        # must always be filtered against store_set; only a row with no code at all has no identity a
        # picker could ever offer.
        if store_set is not None and raw_code and raw_code.upper() not in store_set:
            continue
        if rep_set is not None and (r.get("employee_name") or "").strip().casefold() not in rep_set:
            continue
        # retail-ops-24: same keyset a scoped viewer's `by_store`/`by_rep` rows must already satisfy —
        # gating HERE (before `grand` sees the row) is what makes tiles == table footer for every
        # viewer. Matches on store_code OR store_address, same as the bs/br filter below used to.
        # A row with no store identity at all (`raw_code` blank, no resolvable address) can never
        # match a real key in the keyset, so `in_keyset` returns False and a SCOPED viewer never sees
        # it — deliberate: a span keyset is a privacy boundary, and an identity-less row is not
        # provably inside a DM's span, so it must not silently inflate a scoped viewer's totals.
        # (An unscoped viewer is unaffected — `ks is None` short-circuits `in_keyset` to True.)
        row_address = meta.get("address") or r.get("store_address")
        if not in_keyset(ks, raw_code, row_address):
            continue
        kept_rows.append(r)
        s_ = by_store.setdefault(key, {**blank(), "store_code": raw_code,
                                       "store_address": meta.get("address") or r.get("store_address"),
                                       "store_name": r.get("store_name"), "market": mk_bucket})
        rep_key = f"{(r.get('employee_name') or '—').strip()}||{key}"
        r_ = by_rep.setdefault(rep_key, {**blank(), "employee_name": (r.get("employee_name") or "—").strip(),
                                         "store_code": raw_code,
                                         "store_address": meta.get("address") or r.get("store_address"), "market": mk_bucket})
        epd = _row_epay_display(r)   # {"cash":..., "cc":...} — era-aware, see blank()'s comment above
        for agg in (s_, r_, grand):
            for k in MONEY:
                agg[k] = round(agg[k] + _f(r.get(k)), 2)
            for k in COUNT:
                agg[k] += int(r.get(k) or 0)
            agg["epay_on_cash"] = round(agg["epay_on_cash"] + epd["cash"], 2)
            agg["epay_on_cc"] = round(agg["epay_on_cc"] + epd["cc"], 2)
            agg["rows"] += 1
            if r.get("close_date"):
                agg["_days"].add(str(r.get("close_date")))
        # Per-(store key, day) rep-sum, kept alongside so a DM verified correction can be applied to
        # by_store + grand as a delta after the loop (TKT-1030), without disturbing by_rep (stays raw).
        _sdk = (key, str(r.get("close_date") or ""))
        _sd_code[key] = raw_code
        _sda = _sd.setdefault(_sdk, {k: 0.0 for k in MONEY} | {"epay_on_cash": 0.0, "epay_on_cc": 0.0})
        for k in MONEY:
            _sda[k] = round(_sda[k] + _f(r.get(k)), 2)
        _sda["epay_on_cash"] = round(_sda["epay_on_cash"] + epd["cash"], 2)
        _sda["epay_on_cc"] = round(_sda["epay_on_cc"] + epd["cc"], 2)
        # The count figures and the row count at the SAME grain, for the drill-down. A DM correction
        # covers money only, so these are never overlaid — which is itself worth a reader seeing.
        _sdc = _sd_counts.setdefault(_sdk, {k: 0 for k in COUNT} | {"rows": 0})
        for k in COUNT:
            _sdc[k] += int(r.get(k) or 0)
        _sdc["rows"] += 1
        _sd_meta.setdefault(_sdk, {"store_code": raw_code, "store_address": row_address,
                                   "store_name": r.get("store_name"), "market": mk_bucket})

    # DM verified-correction overlay (TKT-1030, owner 2026-08-20): by_store + grand (store-day / company
    # aggregates) reflect the DM's verified corrections; by_rep stays RAW (a store-day correction can't be
    # attributed to one rep). Applied as a per-store-day delta so only corrected store-days move, and it
    # is a strict no-op when there is no verified correction. Best-effort.
    # THE CORRECTED STORE-DAY FIGURE, KEPT RATHER THAN DISCARDED. `grand` is the raw rep-sum plus
    # these deltas, so the only population that adds up to a dashboard tile is the store-days AFTER
    # the overlay — which is exactly what the drill-down must show, and what this loop computed and
    # then threw away. `_sd_dm` records which store-days a DM actually corrected, so each drill row
    # can name `daily_closing_verification` only where it genuinely answered.
    _sd_final, _sd_dm = {k: dict(v) for k, v in _sd.items()}, set()
    try:
        _ov = _verified_overlay.build_overlay_map(client, org_id, {d for (_k, d) in _sd.keys()})
        if _ov:
            for (_k, _dd), _raw in _sd.items():
                _dm = _ov.get((_verified_overlay._norm(_sd_code.get(_k)), str(_dd)[:10]))
                if not _dm:
                    continue
                _corr = _verified_overlay.apply_overlay(dict(_raw), _dm)
                for _fld, _rv in _raw.items():
                    _delta = round(_corr.get(_fld, _rv) - _rv, 2)
                    if not _delta:
                        continue
                    _sd_final[(_k, _dd)][_fld] = round(_rv + _delta, 2)
                    _sd_dm.add((_k, _dd))
                    if _k in by_store:
                        by_store[_k][_fld] = round(by_store[_k].get(_fld, 0.0) + _delta, 2)
                    grand[_fld] = round(grand.get(_fld, 0.0) + _delta, 2)
    except Exception:
        pass

    def finalize(d):
        d = {k: v for k, v in d.items() if k != "_days"} | {"days": len(d["_days"])}
        return d

    submitted_keys = {_vkey(r.get("store_code"), r.get("close_date")) for r in kept_rows if r.get("store_code")}
    # ── WHERE EVERY TILE'S FIGURE CAME FROM (§CORE-17) ───────────────────────────────────────────
    # The store-days the tiles are actually summed over, AFTER the DM overlay — see
    # `closing/rollup_drilldown.py` for why the store-day, and not the rep submission, is the only
    # population that adds up to these figures. `verified` is read from the SAME `verified_keys` set
    # the coverage figure is counted from, through the SAME `_vkey`, so the tile and its rows cannot
    # disagree about which store-days a DM signed off.
    _store_days = []
    for (_k, _dd), _money in sorted(_sd_final.items()):
        _m = _sd_meta.get((_k, _dd)) or {}
        _vk = _vkey(_m.get("store_code"), _dd)
        _store_days.append({**_money, **(_sd_counts.get((_k, _dd)) or {}), **_m,
                            "close_date": str(_dd)[:10],
                            "dm_corrected": (_k, _dd) in _sd_dm,
                            "verified": _vk in verified_keys and _vk in submitted_keys})
    _tile_figures = _rollup_drilldown.totals(
        _store_days,
        submitted_keys=len(submitted_keys),
        verified_keys=len(verified_keys & submitted_keys))
    bs = sorted((finalize(v) for v in by_store.values()),
                key=lambda s: str(s.get("store_address") or s.get("store_name") or ""))
    br = sorted((finalize(v) for v in by_rep.values()), key=lambda s: -s.get("rows", 0))
    # retail-ops-24: keyset scoping now happens up in the accumulation loop (row admission), so `bs`/
    # `br` are already restricted to the caller's span — no second filter needed here, and `grand`/
    # `verified_keys`/`submitted_keys` (computed from the SAME kept_rows) are consistent with them.
    # ── STORE-DAYS SOMEBODY STARTED AND DID NOT FINISH (owner 2026-10-04, index §29.12) ───────────
    #    Reported BESIDE the money, never inside it. The owner's instruction was that a day must not
    #    be blank; his answer on the money was "not until corrected", and this shape makes that
    #    structural rather than a rule somebody has to remember: an unfinished day writes no
    #    `daily_closing` row, so it cannot reach `by_store`, `by_rep` or `totals` — every figure above
    #    is byte-identical to before this package. `unfinished` is a separate list for the tile and
    #    the badge. The state is decided only by closing/unfinished_day.describe.
    unfinished_days = []
    try:
        _aq = (client.schema("commcalc").table("closing_attempt").select("*").eq("org_id", org_id))
        if period:
            _aq = _aq.eq("period", period)
        else:
            _aq = _aq.gte("close_date", date_from).lte("close_date", date_to)
        _atts = (_aq.limit(50000).execute().data) or []
    except Exception:
        _atts = []
    # THE KEY IS THE RESOLVED STORE, NOT THE RAW CODE (index §29.12). The submit trail and the
    # closing row can spell the same store differently — measured live, seven B-1800 store-days — so
    # a raw-string join reports a finished day as awaiting a correction. One home for that key:
    # `unfinished_day.store_key`, over the platform's one store resolver.
    _skey = _store_key_resolver(client, org_id)
    def _sd_key(r):
        return (_unfinished.store_key(_skey, r.get("store_code")), str(r.get("close_date") or ""))
    _closed_att_sd = {_sd_key(r) for r in rows}
    _att_by_sd = {}
    for _a in _atts:
        _att_by_sd.setdefault(_sd_key(_a), []).append(_a)
    for (_sc, _cd), _rows_sd in sorted(_att_by_sd.items()):
        if not _sc or (_sc, _cd) in _closed_att_sd:
            continue
        # Display the code the submitter actually used; the key above is only for matching.
        _sc = str(_rows_sd[0].get("store_code") or "").strip() or _sc
        _st = _unfinished.describe(None, _rows_sd)
        # The address rides the attempt row itself, so an unfinished day names its store without a
        # roster lookup that would fail for exactly the stores missing from the roster.
        _addr = next((r.get("store_address") for r in _rows_sd if r.get("store_address")), None)
        unfinished_days.append({"store_code": _sc, "close_date": _cd,
                                "store_address": _addr, "store_name": _addr or _sc, **_st})
    return {
        "period": period, "date_from": date_from, "date_to": date_to,
        "by_store": bs, "by_rep": br, "totals": finalize(grand),
        "verified_keys": len(verified_keys & submitted_keys), "submitted_keys": len(submitted_keys),
        # EVERY TILE NAMES ITS EVIDENCE (§CORE-17). The panels are folded over the store-days the
        # tiles are summed over, and each row names the reps' closing sheet plus — only where a
        # district manager's correction actually answered — the verification it came from.
        "drilldown": _rollup_drilldown.drilldowns(
            _store_days, _tile_figures,
            processor_label=_carrier_term(client, org_id, "processor") or "Bill-pay"),
        "market_filter_skipped": market_filter_skipped,
        "unfinished": unfinished_days,
        "unfinished_counts": _unfinished.summarize(unfinished_days),
    }


# ── DM evening verification view: per-store totals + missing reps + B2B recon ─────────────
# retail-ops-14 (OWNER DIRECTIVE 2026-07-28): the actual per-date computation is now
# `_closing_summary_for_date` so `/closing/summary` can call it once per date for an optional
# date_from/date_to range (the single-`date=` call path is UNCHANGED math, just parameterized —
# every dollar figure below is byte-identical to before this package). Gained bucket-aware
# market/store/rep filtering (never silently drops an unresolved/blank-market store — see
# `_market_bucket`) and additive per-tender detail (ACIMA + the 3 tenders previously invisible here,
# custom tenders/counts, and a re-derived close-gate status per rep — REUSES `_b2b_day`/`_rep_b2b`/
# `_money_issues` verbatim, the exact same functions the real close gate and `/closing/submissions`
# already use, never re-implemented) so the DM Verify page can show everything the dashboard's detail
# tab shows for the same store/day. The money-secrecy boundary is unchanged: dollar reasons/B2B
# figures only populate for a `_can_mgmt_review` caller (company-wide/super-admin/explicit grant);
# a DM/store-scope viewer sees the same coarse status with an empty reasons list, same as
# /closing/submissions and /closing/management already do.
_SUMMARY_MAX_RANGE_DATES = 45   # OWNER 2026-10-01: "we need atleast 30 days of data" — 14 silently
                                # narrowed every month-long DM-Verify range to its last fortnight.
                                # Raised to 45, the SAME value and rationale as _RECON_MAX_DATES below,
                                # which is the evidence this is safe: that sibling endpoint already
                                # replays the SAME heavy per-day `_b2b_day` for up to 45 dates, so a
                                # calendar month of it is a shape this codebase already runs.
                                # NOT a bare number change: the two ORG-LEVEL lookups still inside the
                                # per-date loop (pos_term — 2 uncached reads, called TWICE per date —
                                # and the x_report_ever existence probe) are hoisted into
                                # _closing_summary_org_ctx in the same change, removing ~5 reads per
                                # date. A 45-date range now costs FEWER per-date round trips than a
                                # 14-date range did before it, so this cannot reopen the 2026-07-29
                                # "DM verify locks out for over 3-4 minutes" report (whose fix hoisted
                                # five other org-level queries and missed these two).
_GATE_RANK = {"blocked": 4, "flagged": 3, "recon_pending": 2, "not_computed": 1, "ok": 0}

_CHAIN_WORKED_MAX_DATES = 31   # OWNER 2026-10-02 ("who worked in the store that day in case they
                                # didn't close"): the who-worked signal is PER DATE by construction —
                                # its B2B leg reads one trans_date — so a 62-day chain would replay it
                                # 62 times. Capped at a calendar month, MOST RECENT FIRST, the same
                                # capped-replay posture closing_submissions/_RECON_MAX_DATES already
                                # use. A date past the cap is REPORTED as unresolved, never rendered
                                # as "nobody worked" — see the endpoint's own comment.

_RECON_MAX_DATES = 45   # closing-hardening (2026-07-30): bounds the number of distinct close_dates
                         # whose _b2b_day gets replayed per /closing/recon call. Mirrors the
                         # retail-ops perf-fold day-cache pattern (closing_submissions'
                         # _SUBMISSIONS_MAX_STATUS_DATES — replay each distinct date's _b2b_day ONCE,
                         # capped, prioritizing the MOST RECENT dates when capped, over-cap dates
                         # marked "not_computed" rather than silently dropped) — same value/rationale,
                         # since recon's ONLY current call shape (period=<input type="month">) is a
                         # whole calendar month (<=31 dates): _SUMMARY_MAX_RANGE_DATES's 14 would trip
                         # on nearly every real request (that endpoint's typical call is a single day),
                         # which would fail this endpoint's own "byte-identical for a normal request"
                         # bar; 45 comfortably covers any real month untouched and only engages for a
                         # genuinely oversized/adversarial period span.


def _closing_summary_org_ctx(client, org_id) -> dict:
    """The ORG-LEVEL (date-independent) lookups _closing_summary_for_date needs: count/tender config,
    the store roster, the tenant's closing_mode, and assigned closers. Perf fix (OWNER BUG REPORT
    2026-07-29 — DM verify 'locks out for over 3-4 minutes'; senior-review RC-4): a range-mode
    /closing/summary call (up to _SUMMARY_MAX_RANGE_DATES=14 dates) used to re-run ALL FIVE of these
    org-scoped queries once per date, even though none of them depend on the date at all — 14 dates
    meant 14x the redundant round trips for the exact same rows. Computed ONCE per request in
    closing_summary and threaded through every per-date call instead. Zero behavior change: every
    value here is the SAME query, at the SAME point in _closing_summary_for_date's control flow,
    just computed once and reused rather than refetched — no recon/gate math touched."""
    from . import count_config, tender_config
    _cdefs = count_config.load_count_config(client, org_id)
    _ckeys, _clabels, _crclass = count_config.count_axis(_cdefs)
    try:
        _tdefs, _tmaps = tender_config.load_tender_config(client, org_id)
        tlabels = {d.get("tender_key"): (d.get("label") or d.get("tender_key")) for d in _tdefs}
    except Exception:
        _tdefs, tlabels = [], {}
    # The DECLARED tender axis, hoisted here with every other date-independent org lookup: it is the
    # required argument for "which of this row's money is cash" (owner report 2026-12-02, §29.15).
    tender_axis_ctx = tender_config.declared_axis(_tdefs, CANON_TENDERS, CANON_TENDER_LABEL)
    # N3 (2026-07-30 nit sweep): guard this roster fetch — previously unguarded, so a transient
    # storeops.stores failure would 500 the WHOLE /closing/summary request. `roster_ok` lets the
    # caller (closing_summary) neutralize an active market filter rather than silently mis-bucket
    # every row into "(no market)", and surface a `market_filter_skipped` flag on the response.
    try:
        stores = _overlay_canonical_market(client, org_id,
                 (client.schema("storeops").table("stores")
                  .select("store_code,address,market").eq("org_id", org_id).execute().data) or [])
        _roster_ok = True
    except Exception:
        stores = []
        _roster_ok = False
    store_meta = {s.get("store_code"): s for s in stores if s.get("store_code")}
    # ANY SUBSET OF COLUMNS (index §4b.1, 2026-09-22): the tenant row is read whole; closing_mode and
    # the mig-1012 closing_tender_basis are taken when present (pre-1012 → the house-default basis,
    # as before). The former block-then-fallback read could drop closing_mode with the basis column.
    tcfg = (client.schema("storeops").table("tenants").select("*")
            .eq("org_id", org_id).limit(1).execute().data or [{}])
    closing_mode = (tcfg[0].get("closing_mode") if tcfg else None) or "per_rep"
    # the TENDER BASIS (2026-09-21) — resolved ONCE per request from the same row, threaded to every date
    tender_basis_ctx = tender_basis_from_row(tcfg[0] if tcfg else None)
    try:
        closer_rows = (client.schema("storeops").table("store_closer")
                       .select("store_code,employee_id,employee_name").eq("org_id", org_id)
                       .execute().data) or []
    except Exception:
        closer_rows = []
    # The WHOLE row, not just the name. Deciding whether an assignment still means anything needs the
    # employee_id too (a rename is not a deletion), and the name alone is what let a deleted employee
    # keep appearing as a store's closer (owner report 2026-09-07 — §23j).
    closer_row_by_store = {c.get("store_code"): c for c in closer_rows if c.get("store_code")}
    closer_by_store = {k: (c.get("employee_name") or "").strip() for k, c in closer_row_by_store.items()}
    # The roster, ONCE per request (date-independent, same reason as every other lookup here): an
    # assignment pointing at somebody who is no longer an employee must be visible, not obeyed.
    try:
        emp_rows = (client.schema("storeops").table("employees")
                    .select("employee_id,name").eq("org_id", org_id).execute().data) or []
    except Exception:
        emp_rows = []
    roster_names = [(e.get("name") or "").strip() for e in emp_rows if (e.get("name") or "").strip()]
    roster_ids = [str(e.get("employee_id") or "").strip() for e in emp_rows
                  if str(e.get("employee_id") or "").strip()]
    # OWNER 2026-10-01 ("we need atleast 30 days of data"). The 2026-07-29 hoist moved FIVE org-level
    # queries out of the per-date loop but MISSED these two, which are just as date-independent:
    #   · pos_term  — report_labels.pos_term, and `load_report_labels` behind it does TWO uncached
    #     org-scoped reads. `_closing_summary_for_date` calls it TWICE per date, so a 14-date range
    #     paid 56 redundant reads and a 31-date range would have paid 124.
    #   · x_report_ever — a `pos_tender_summary LIMIT 1` existence probe. "Has this tenant EVER had an
    #     X-report" cannot depend on which day is being summarized.
    # Hoisting them is what makes a full month affordable, instead of raising the cap and walking back
    # into the 3-4 minute lockout the 2026-07-29 report was about.
    try:
        _pos_ctx = _pos_term(client, org_id)
    except Exception:
        _pos_ctx = None
    try:
        _xre = bool((client.schema("commcalc").table("pos_tender_summary").select("close_date")
                     .eq("org_id", org_id).limit(1).execute().data) or [])
    except Exception:
        _xre = False
    return {"ckeys": _ckeys, "clabels": _clabels, "crclass": _crclass, "tlabels": tlabels,
            "tender_axis_declared": tender_axis_ctx,
            "store_meta": store_meta, "closing_mode": closing_mode, "closer_by_store": closer_by_store,
            "tender_basis": tender_basis_ctx,
            "closer_row_by_store": closer_row_by_store,
            "roster_names": roster_names, "roster_ids": roster_ids,
            "pos_term": _pos_ctx, "x_report_any": _xre,
            "roster_ok": _roster_ok}


def _closing_summary_for_date(client, org_id, date, market_set, store_set, rep_set, tolerance, can_review,
                              org_ctx: dict = None):
    """One day's DM-Verify per-store summary. Returns a list of store dicts, each tagged
    close_date=date. market_set/store_set/rep_set (see _resolve_*_filter) are None (unrestricted) or
    a normalized set narrowing which store CARDS come back — filtering never touches the money math,
    it only decides which already-computed cards are included. `org_ctx` (optional, see
    _closing_summary_org_ctx) lets a multi-date range caller compute the date-independent lookups
    ONCE instead of once per date; omitted (any other/future caller) computes it inline exactly as
    before — byte-identical either way."""
    rows = (client.schema("commcalc").table("daily_closing").select("*")
            .eq("org_id", org_id).eq("close_date", date).execute().data) or []
    # WHAT SOMEBODY STARTED AND DID NOT FINISH (owner 2026-10-04, index §29.12). A store-day with no
    # closing row is NOT the same fact as a store-day nobody submitted: the close gate may have sent
    # the rep back to recount and they may not have returned, in which case real declared money and a
    # real variance are sitting in the submit trail. One read per date, grouped by store; the state
    # itself is decided only by closing/unfinished_day.describe.
    try:
        _att_today = (client.schema("commcalc").table("closing_attempt").select("*")
                      .eq("org_id", org_id).eq("close_date", date).execute().data) or []
    except Exception:
        _att_today = []
    # Grouped on the RESOLVED store, not the raw code: the submit trail and the closing row can
    # spell one store two ways (index §29.12), and a raw-string join then shows a finished day as
    # awaiting a correction. `unfinished_day.store_key` is the one home for that key.
    _skey = _store_key_resolver(client, org_id)
    _att_by_store, _att_raw_code = {}, {}
    for _a in _att_today:
        _k = _unfinished.store_key(_skey, _a.get("store_code"))
        _att_by_store.setdefault(_k, []).append(_a)
        _att_raw_code.setdefault(_k, str(_a.get("store_code") or "").strip())

    if org_ctx is None:
        org_ctx = _closing_summary_org_ctx(client, org_id)
    # The tenant's POS name in copy (report_labels.pos_term) — ORG-LEVEL, so it rides org_ctx and is
    # fetched once per REQUEST rather than twice per DATE (owner 2026-10-01; see org_ctx). A ctx built
    # before this key existed, or a failed label read, falls back to the direct call — byte-identical.
    _pos = org_ctx.get("pos_term") or _pos_term(client, org_id)
    from . import count_config   # still used directly below (row_value/STD_FIELD_KEYS), not just via org_ctx
    from . import tender_config
    _ckeys, _clabels, _crclass = org_ctx["ckeys"], org_ctx["clabels"], org_ctx["crclass"]
    tlabels = org_ctx["tlabels"]
    _axis = org_ctx["tender_axis_declared"]
    store_meta = org_ctx["store_meta"]
    closing_mode = org_ctx["closing_mode"]
    closer_by_store = org_ctx["closer_by_store"]
    closer_row_by_store = org_ctx.get("closer_row_by_store") or {}
    roster_names = org_ctx.get("roster_names") or []
    roster_ids = org_ctx.get("roster_ids") or []

    def _closer_for(code, worked, submitted):
        """THE closer for one store-day, through the one shared rule (closer_resolution)."""
        row = closer_row_by_store.get(code) or {}
        return closer_resolution.resolve_closer(
            closing_mode=closing_mode,
            assigned_name=row.get("employee_name") or "", assigned_id=row.get("employee_id") or "",
            worked=worked, submitted=submitted,
            roster_names=roster_names, roster_ids=roster_ids)

    # Scheduled reps that day (to flag who didn't submit) — genuinely date-scoped, stays per-call.
    shifts = (client.schema("storeops").table("shifts").select("store_code,employee_name")
              .eq("org_id", org_id).eq("is_deleted", False).eq("shift_date", date).execute().data) or []
    sched_by_store = {}
    for s in shifts:
        sc = s.get("store_code")
        nm = (s.get("employee_name") or "").strip()
        if sc and nm:
            sched_by_store.setdefault(sc, set()).add(nm)

    # Who ACTUALLY worked each store (clock-in ∪ B2B sales-by-rep) — genuinely date-scoped.
    who = _who_worked_by_store(client, org_id, date)

    # B2B actual daily sales per store — from the UNIFIED source (feed-first for the open month) with
    # the shared contract-type classifier + configurable accessory, so July populates and it agrees with
    # the Sales Report / Action Plan (no rigid daily_sales_actuals RPC).
    b2b = {}
    try:
        b2b = _b2b_counts_by_store(client, org_id, date)
    except Exception as e:
        print("closing B2B recon count failed:", e)

    # B2B MONEY actuals for that day (accessory gross, cash vs card by tender) → store money-recon.
    try:
        b2b_money, _ = _b2b_money_by_store(client, org_id, date)
    except Exception as e:
        print("closing B2B money recon failed:", e)
        b2b_money = {}
    # Authoritative cash/card split comes from the POS X-REPORT (pos_tender_summary), NOT the sales
    # feed (which omits Tender Type). When the X-report is imported for the day, it overrides the
    # feed tenders in the money recon below.
    # …through THE one resolver, which dereferences the org's tender basis (2026-09-21): the X-report,
    # the invoice tenders, or the X-report else the invoice — per store the leg read is on `basis_by_store`.
    try:
        _split = _tender_split_by_store(client, org_id, date, basis=(org_ctx.get("tender_basis") or {}).get("basis"))
        xreport_tenders = _split["totals"]
        _leg_by_store = _split["basis_by_store"]
    except Exception as e:
        print("closing X-report tender load failed:", e)
        xreport_tenders, _leg_by_store = {}, {}
    # Distinguish "no X-report EVER for this tenant" (config/delivery — mailbox rule or the b2bsoft
    # schedule never set up) from "just today's file hasn't landed yet" (2026-07-15 luxelink diagnosis)
    # -> a sharper, more actionable honest-empty message on the money_recon note below.
    x_report_ever = any(v == "x_report" for v in _leg_by_store.values())
    if not x_report_ever:
        # ORG-LEVEL ("has this tenant EVER had an X-report"), so it rides org_ctx — ONE presence probe
        # per request, not one per date (owner 2026-10-01). No local fallback on purpose: org_ctx is
        # ALWAYS built by _closing_summary_org_ctx — either passed by closing_summary or built inline
        # above when omitted — so the key is always present, and a second reader here would be a
        # SECOND reader of pos_tender_summary. harness_tender_vocab_lock names exactly one non-split
        # reader of that table per function, and that name is now the org context (it moved with the
        # probe, it was not added beside it).
        x_report_ever = bool(org_ctx.get("x_report_any"))

    # Verifications for that day.
    vers = (client.schema("commcalc").table("daily_closing_verification").select("*")
            .eq("org_id", org_id).eq("close_date", date).execute().data) or []
    ver_by_store = {v.get("store_code"): v for v in vers}
    # Portal ePay (Boost Daily Transaction Detail ingest, migration 903): per-store-day PAYMENT + FEE for
    # the recon's ePay leg. Best-effort — empty until the DTD is ingested and its terminals are mapped.
    try:
        from app.modules.commcalc import epay_ingest as _epay_ing
        _epay_portal = {(_verified_overlay._norm(sc), d): v
                        # `or {}`: an unreadable feed answers None (§COMMCALC-82) and this overlay is
                        # declared best-effort — it must degrade to "no portal figure", explicitly,
                        # rather than by way of an AttributeError nobody meant to rely on.
                        for (sc, d), v in (_epay_ing.per_store_day(client, org_id, date, date)
                                           or {}).items()}
    except Exception:
        _epay_portal = {}

    # EEP (mig 506): categorized expense lines for the day, grouped by the daily_closing row they're
    # tied to — attached onto each rep row below so DM Verify can render/approve them per line. Degrades
    # to {} (no expense column shown) when the table isn't migrated yet.
    try:
        exp_rows_today = (client.schema("commcalc").table("closing_expense").select("*")
                          .eq("org_id", org_id).eq("close_date", date).execute().data) or []
    except Exception:
        exp_rows_today = []
    exp_lines_by_row = {}
    for er in exp_rows_today:
        rid = er.get("closing_row_id")
        if rid:
            exp_lines_by_row.setdefault(rid, []).append(er)

    # Close-gate replay (READ ONLY, reuses the exact existing helpers — never redefined): lets each rep
    # row carry the SAME block/flag/ok/recon_pending status the real 3-try close gate and
    # /closing/submissions already compute, instead of DM Verify's own separate (and less precise, no
    # block-vs-flag distinction) money_recon tolerance check below. A failure here degrades to
    # "not_computed" per rep, never breaks the rest of the page.
    try:
        day_data = _b2b_day(client, org_id, date)
    except Exception as e:
        print("closing summary gate-status _b2b_day failed:", e)
        day_data = None

    def _tender_and_gate(code, rp):
        dt = _row_display_tenders(rp)
        # The CLOSE GATE compares the tenant's declared legs, not the built-in seven columns: before
        # 2026-12-02 a tenant with a second declared cash register was gated on one register's cash
        # against the whole store's X-report, so every day it took money on POS B read as SHORT.
        _lg = _row_declared_legs(rp, _axis)
        d_cash, d_credit = _lg["cash"], _lg["card"]
        gate_status, gate_reasons, g_cash, g_card = "not_computed", [], None, None
        if day_data is not None:
            if not day_data.get("has_data"):
                gate_status = "recon_pending"
            else:
                repb = _rep_b2b(day_data, code, (rp.get("employee_name") or ""))
                if repb is None or not repb.get("tenders_available", True):
                    gate_status = "recon_pending"
                else:
                    issues = _money_issues(d_cash, d_credit, repb["cash"], repb["card"], tolerance, pos=_pos)
                    blocks = [i["reason"] for i in issues if i["severity"] == "block"]
                    flags = [i["reason"] for i in issues if i["severity"] == "flag"]
                    gate_status = "blocked" if blocks else ("flagged" if flags else "ok")
                    gate_reasons = blocks + flags
                    g_cash, g_card = repb["cash"], repb["card"]
        return dt, {"status": gate_status, "reasons": (gate_reasons if can_review else []),
                    "b2b_cash": (g_cash if can_review else None), "b2b_card": (g_card if can_review else None)}, _lg

    def _rep_custom_displays(rp):
        ct = rp.get("tenders") if isinstance(rp.get("tenders"), dict) else {}
        ct_display = ", ".join(f"{tlabels.get(k, k)}: {_usd(_f(v))}" for k, v in ct.items() if _f(v))
        rc = rp.get("counts") if isinstance(rp.get("counts"), dict) else {}
        rc_display = ", ".join(f"{_clabels.get(k, k)}: {v}" for k, v in rc.items() if k not in count_config.STD_FIELD_KEYS)
        return ct_display, rc_display

    # Group rows by store (code if resolved, else name).
    groups = {}
    for r in rows:
        key = r.get("store_code") or f"name:{r.get('store_name') or '—'}"
        groups.setdefault(key, []).append(r)

    out = []
    for key, reps in groups.items():
        code = None if key.startswith("name:") else key
        meta = store_meta.get(code, {}) if code else {}
        mkt = meta.get("market") or ""
        mkt_bucket = _market_bucket(mkt)
        # Bucket-aware: an unresolved/blank-market store is NEVER silently dropped by a market filter —
        # it can only be excluded if the caller explicitly deselects the "(no market)" bucket.
        if market_set is not None and mkt_bucket.casefold() not in market_set:
            continue
        # A store filter never touches a row with NO store_code identity at all (no picker could ever
        # offer it). OWNER BUG REPORT 2026-07-29 ("choosing 509 Nostrand also showed b1/b2701/b418"):
        # gate on `code` itself (a real, non-blank store_code), NOT on whether the roster lookup
        # (`meta`) succeeded — a real code that's simply missing from the CURRENT storeops.stores
        # fetch used to bypass the filter entirely (shown no matter what was picked); only a row with
        # NO code at all (the "name:" fallback key) has no identity a picker could ever offer.
        if store_set is not None and code and code.upper() not in store_set:
            continue
        totals = {
            # retail-ops closing-summary-keyerror (2026-07-30, fix-pipeline d71b6d34): these 6 are
            # commcalc.daily_closing's ORIGINAL day-1 physical columns (mig 029, NUMERIC DEFAULT 0) and
            # every write path (create_row, _ingest_dataframe) always sets all 6, so a raw r["..."]
            # cannot KeyError against any row this module itself ever wrote. Switched to .get() anyway
            # to (a) match the established convention EVERY other field in this same function/its
            # sibling closing_rollup already uses (.get()-only; these were the sole raw-bracket outlier
            # — grepped, confirmed), and (b) be robust to a column genuinely absent for a reason outside
            # this module's control (a differently-provisioned tenant DB, a schema-cache-reload race
            # immediately after a daily_closing-touching migration). .get() -> None -> _f(None) -> 0.0,
            # the SAME value the column's own SQL DEFAULT 0 already produces — byte-identical on every
            # row this endpoint can actually see today, never a fabricated non-zero recon input.
            "store_cash": round(sum(_f(r.get("store_cash")) for r in reps), 2),
            "store_cc": round(sum(_f(r.get("store_cc")) for r in reps), 2),
            "epay_cash": round(sum(_f(r.get("epay_cash")) for r in reps), 2),
            "epay_cc": round(sum(_f(r.get("epay_cc")) for r in reps), 2),
            # The REAL ePay-cash/ePay-CC breakdown (see _row_epay_display) — additive display fields
            # only, NEVER read by money_recon below (which still uses epay_cash/epay_cc above,
            # untouched, to avoid double-counting epay already folded into store_cash/t_cash).
            # _row_epay_display ALWAYS returns a fixed {"cash":..., "cc":...} dict regardless of `r`'s
            # shape (its own .get()-only body) — that bracket access was never the risk here, left as-is.
            "epay_on_cash": round(sum(_row_epay_display(r)["cash"] for r in reps), 2),
            "epay_on_cc": round(sum(_row_epay_display(r)["cc"] for r in reps), 2),
            "acc_sale": round(sum(_f(r.get("acc_sale")) for r in reps), 2),
            "other_account": round(sum(_f(r.get("other_account")) for r in reps), 2),
            "upgrade_count": sum(int(r.get("upgrade_count") or 0) for r in reps),
            "new_line_count": sum(int(r.get("new_line_count") or 0) for r in reps),
            "postpaid_count": sum(int(r.get("postpaid_count") or 0) for r in reps),
            "rep_count": len(reps),
            # Config-driven count fields (mig 501) — the DM verify view + submit form render off this
            # list instead of the 3 hardcoded keys above (which stay populated for backward-compat).
            "counts": [{"field_key": k, "label": _clabels.get(k, k),
                        "value": sum(count_config.row_value(r, k) for r in reps)} for k in _ckeys],
        }
        # Per-tender breakdown (mig 111/103) — ADDITIVE, byte-identical legacy fields above untouched.
        # Includes ACIMA, which was previously invisible on this page entirely (it's excluded from
        # store_cash/store_cc/other_account on write — see create_row — because it's financing, not
        # cash/card collected; it still needs to be VISIBLE to a DM verifying the night's totals).
        _rep_computed = [_tender_and_gate(code, rp) for rp in reps]
        _tender_rows = [dt for dt, _g, _l in _rep_computed]
        _leg_rows = [lg for _dt, _g, lg in _rep_computed]
        totals["t_cash"] = round(sum(t["cash"] for t in _tender_rows), 2)
        totals["t_credit"] = round(sum(t["credit"] for t in _tender_rows), 2)
        totals["t_ext_cc"] = round(sum(t["ext_cc"] for t in _tender_rows), 2)
        totals["t_gift"] = round(sum(t["gift"] for t in _tender_rows), 2)
        totals["t_store_acct"] = round(sum(t["store_acct"] for t in _tender_rows), 2)
        totals["t_zelle"] = round(sum(t["zelle"] for t in _tender_rows), 2)
        totals["t_acima"] = round(sum(t["acima"] for t in _tender_rows), 2)
        # The DECLARED legs for the store-day (§29.15): the tenant's cash and card tenders, all of
        # them, with the per-register breakdown so POS A and POS B are both visible AND added up
        # (owner 2026-12-02). The seven `t_*` keys above stay the literal columns, untouched.
        totals["declared_cash"] = round(sum(l["cash"] for l in _leg_rows), 2)
        totals["declared_card"] = round(sum(l["card"] for l in _leg_rows), 2)
        totals["declared_other"] = round(sum(l["other"] for l in _leg_rows), 2)
        # The part of each leg that is NOT in the built-in columns — kept as its own key because the
        # DM's verified correction states the whole leg, so the overlay must be able to zero it (see
        # `verified_overlay.apply_overlay`) rather than have it added on top a second time.
        totals["t_cash_custom"] = round(totals["declared_cash"] - sum(t["cash"] for t in _tender_rows), 2)
        totals["t_card_custom"] = round(totals["declared_card"]
                                        - sum(t["credit"] + t["ext_cc"] for t in _tender_rows), 2)
        totals["declared_cash_parts"] = _merge_leg_parts(_leg_rows, "cash")
        totals["declared_card_parts"] = _merge_leg_parts(_leg_rows, "card")
        totals["declared_cash_label"] = tender_config.legs_label(totals["declared_cash_parts"])
        totals["declared_card_label"] = tender_config.legs_label(totals["declared_card_parts"])
        totals["undeclared_tenders"] = _merge_leg_parts(_leg_rows, None)
        totals["total_collected"] = round(totals["declared_cash"] + totals["declared_card"]
                                          + totals["declared_other"], 2)
        _custom_sum = {}
        for r in reps:
            ct = r.get("tenders") if isinstance(r.get("tenders"), dict) else {}
            for k, v in ct.items():
                _custom_sum[k] = _custom_sum.get(k, 0.0) + _f(v)
        totals["custom_tenders"] = [{"key": k, "label": tlabels.get(k, k), "value": round(v, 2)}
                                    for k, v in _custom_sum.items() if v]
        rep_gate_statuses = [g["status"] for _dt, g, _l in _rep_computed]
        store_gate_status = max(rep_gate_statuses, key=lambda s: _GATE_RANK.get(s, 0)) if rep_gate_statuses else None

        submitted_names = {(r.get("employee_name") or "").strip().lower() for r in reps}
        submitted_set = {sn for sn in submitted_names if sn}
        scheduled = sched_by_store.get(code, set()) if code else set()

        # Who actually worked = clocked-in ∪ sold-in-B2B ∪ submitted-a-closing (submitting implies work).
        ww = who.get(code, {}) if code else {}
        clocked = set(ww.get("clocked_in", set()))
        sold = set(ww.get("sold", set()))
        submitted_display = {(r.get("employee_name") or "").strip() for r in reps if (r.get("employee_name") or "").strip()}
        worked = {n for n in (clocked | sold | submitted_display) if n}

        def _submitted(nm):
            return any(_name_match(nm, sn) for sn in submitted_set)

        # THE closer for this store-day — the assignment only when the tenant mandates one AND that
        # person is still an employee who actually worked; otherwise reality decides (§23j).
        closer_res = _closer_for(code, worked, submitted_display) if code else \
            closer_resolution.resolve_closer(closing_mode=closing_mode, worked=worked,
                                             submitted=submitted_display)
        closer = closer_res["name"]

        # missing_reps = who OWES a closing but hasn't submitted. In per_rep mode that's every worker;
        # in one_closing mode only the closer owes it (they tally the whole store's cash) — and a
        # stale assignment must not make a departed employee "owe" a closing for ever.
        if closing_mode == "one_closing":
            owes = {closer} if closer else worked
        else:
            owes = worked
        missing = sorted({nm for nm in owes if nm and not _submitted(nm)})

        # Scheduled but didn't work (roster no-show, e.g. someone marked on the schedule who never
        # showed) — surfaced separately so it's visible WITHOUT dunning them for a missing closing.
        scheduled_no_show = sorted({nm for nm in scheduled
                                    if not any(_name_match(nm, w) for w in worked) and not _submitted(nm)})
        # Worked but not on the roster.
        worked_unscheduled = sorted({nm for nm in worked
                                     if not any(_name_match(nm, s) for s in scheduled)})
        # Cross-login: rang B2B sales but never clocked in here → likely worked under another login.
        # Attach the login(s) each such name transacted under (from the B2B report) for the recon.
        logins = ww.get("logins", {})
        cross_login = []
        for nm in sold:
            if not any(_name_match(nm, c) for c in clocked):
                cross_login.append({"salesperson": nm, "logins": sorted(logins.get(nm, set()))})
        cross_login.sort(key=lambda x: x["salesperson"])

        # A rep filter narrows which STORE CARDS show (any selected rep submitted, worked, or is
        # missing here) — it never changes which rep ROWS contribute to the store totals above.
        if rep_set is not None:
            involved_cf = {n.casefold() for n in submitted_display} | {n.casefold() for n in worked} | {n.casefold() for n in missing}
            if not (involved_cf & rep_set):
                continue

        bb = b2b.get(code, {}) if code else {}
        # Sum by recon_class (config-driven, mig 501) instead of the 2 hardcoded field names — with an
        # empty config _ckeys/_crclass fall back to the hardcoded 3, so this is unchanged by default.
        closing_acts = sum(sum(count_config.row_value(r, k) for r in reps) for k in _ckeys if _crclass.get(k) == "activation")
        closing_upg = sum(sum(count_config.row_value(r, k) for r in reps) for k in _ckeys if _crclass.get(k) == "upgrade")
        recon = None
        if bb:
            act_var = closing_acts - int(bb.get("activations", 0))
            upg_var = closing_upg - int(bb.get("upgrades", 0))
            recon = {
                "b2b_activations": int(bb.get("activations", 0)),
                "b2b_upgrades": int(bb.get("upgrades", 0)),
                "b2b_acc_gp": round(float(bb.get("acc_gp", 0)), 2),
                "closing_activations": closing_acts, "closing_upgrades": closing_upg,
                "act_var": act_var, "upg_var": upg_var,
                "discrepancy": (act_var != 0 or upg_var != 0),
            }

        # DM verified-correction overlay (TKT-1030, owner 2026-08-20): once a store-day is VERIFIED, the
        # DM's corrected figures are authoritative for the store-day. Overlay them onto BOTH column
        # families in `totals` HERE — before money_recon and before this store dict is returned — so the
        # DM Verify view, the money reconciliation, and every downstream consumer of this summary see the
        # corrected numbers, not the rep's raw sum. Per-rep rows below stay raw (a store-day correction
        # can't be attributed to one rep) and the store carries a `dm_corrected` badge instead.
        _ver = ver_by_store.get(code) if code else None
        _dm_corrected = bool(_ver and _ver.get("verified") and _verified_overlay.has_correction(_ver))
        # Owner 2026-09-02: the overlay used to REPLACE the store-entered totals in place, so the
        # DM Verify export carried only ONE set of numbers. Snapshot the ORIGINAL store-entered
        # aggregate first — the payload now carries both, side by side (`totals` = authoritative /
        # DM-corrected when verified; `totals_original` = the reps' raw sum, only present when a
        # correction actually applied, so an uncorrected store adds no payload weight).
        totals_original = None
        if _dm_corrected:
            totals_original = dict(totals)
            _verified_overlay.apply_overlay(totals, _ver)

        # THE CASH SPLIT, with each figure NAMED FOR WHAT IT IS (owner 2026-10-02, index §47.9).
        # Owner: *"Store cash in DM Verify is the total cash in the store, need one more field which
        # shows the store cash — which is total store cash - epay cash as declared by the users"*.
        # `store_cash` (the day-1 column) holds the WHOLE drawer for a mig103+ row — create_row folds
        # the bill-payment cash into it — while the rest of the platform already defines store cash as
        # the NET figure (`closing/deposit-categories`, `closing/cash-config`, the submit-flow
        # explainer). DM Verify was the one surface calling the drawer "Store cash". Both figures are
        # now served under names that say which is which, and neither is derived here: the split is
        # `deposit_recon.cash_components`, the same one the envelope receipt dereferences (§47.8).
        # The drawer is `epay_cash + store_cash` — the SAME expression money_recon's `closing_cash`
        # uses below (which now reads this key instead of repeating it), era-robust in both column
        # eras and the invariant `verified_overlay` preserves, so this is correct AFTER the overlay too.
        def _name_the_cash(tt):
            if not tt:
                return
            # The drawer is the tenant's WHOLE declared cash leg: the legacy columns PLUS every tender
            # it declared as cash beyond the built-in seven (§29.15). `t_cash_custom` is zero for a
            # tenant that declared no such tender, and `verified_overlay` zeroes it on a day the DM
            # corrected — so a corrected day is the DM's figure, never the DM's figure plus POS B.
            split = deposit_recon.cash_components(
                round(_f(tt.get("epay_cash")) + _f(tt.get("store_cash")) + _f(tt.get("t_cash_custom")), 2),
                _f(tt.get("epay_on_cash")))
            tt["total_store_cash"] = split["total_cash"]      # the whole drawer, bill payments inside
            tt["store_cash_net"] = split["store_cash"]        # register cash, bill payments excluded
            tt["cash_split"] = split                          # keyed by basis, for a per-basis column
        _name_the_cash(totals)
        _name_the_cash(totals_original)

        # MONEY recon: store-declared closing $ vs B2B actuals (accessory gross, cash, credit).
        # Shortage = declared LESS than B2B (money unaccounted). epay-vs-portal is wired but
        # pending the ePay Daily Transactions Report sweep.
        bm = b2b_money.get(code) if code else None
        money_recon = None
        if bm is not None:
            closing_cash = totals["total_store_cash"]   # cash collected — the whole drawer (§47.9),
                                                         # which IS round(epay_cash + store_cash, 2)
            # Credit declared — the tenant's whole card leg, same dereference and same reason as the
            # cash one above (§29.15): "Credit POS B" was $3,055.28 of live money off this figure.
            closing_credit = round(totals["store_cc"] + totals["epay_cc"]
                                   + _f(totals.get("t_card_custom")), 2)
            # Declared ePay = the reps' ePay-on-cash + ePay-on-credit split (the DM overlay corrects these
            # when verified). The legacy epay_cash/epay_cc are hard-zeroed for modern rows, so the old
            # `epay_cash + epay_cc` reported $0 declared ePay for every mig103+ tenant — using epay_on_*
            # is the figure the DM Verify view already shows and the portal reconciles against.
            closing_epay = round(totals["epay_on_cash"] + totals["epay_on_cc"], 2)  # total ePay declared

            def _cmp(closing_v, b2b_v, available=True):
                if not available:
                    # Source can't supply this split → recon-pending, NOT a flag (don't compare vs $0).
                    return {"closing": round(closing_v, 2), "b2b": None, "var": None,
                            "shortage": False, "overage": False, "flag": False, "pending": True}
                var = round(closing_v - b2b_v, 2)
                return {"closing": round(closing_v, 2), "b2b": round(b2b_v, 2), "var": var,
                        "shortage": var < -tolerance, "overage": var > tolerance,
                        "flag": abs(var) > tolerance}

            # Cash/card come from the X-REPORT when available (authoritative), else the sales feed
            # (which usually lacks a tender split → pending, not flagged).
            xt = xreport_tenders.get(code) if code else None
            if xt:
                tender_cash, tender_card, tender_src, tenders_ok = xt["cash"], xt["card"], _leg_by_store.get(code, "x_report"), True
            else:
                tender_cash, tender_card, tender_src = bm["cash"], bm["card"], "sales_feed"
                tenders_ok = bm.get("tenders_available", True)
            dept_ok = bm.get("dept_available", True)
            money_recon = {
                "tolerance": tolerance,
                "accessory": _cmp(totals["acc_sale"], bm["acc_gross"], dept_ok),  # gross vs gross
                "tax_collected": round(bm.get("tax", 0.0), 2),  # sales tax on the day (ext_price is pre-tax; tenders include this)
                "cash": _cmp(closing_cash, tender_cash, tenders_ok),
                "credit": _cmp(closing_credit, tender_card, tenders_ok),
                "epay": (lambda _p: (
                    {"declared": closing_epay, "portal": round(_p["payment"], 2),
                     "portal_fee": round(_p["fee"], 2),
                     "var": round(closing_epay - _p["payment"], 2),
                     "shortage": (closing_epay - _p["payment"]) < -tolerance,
                     "overage": (closing_epay - _p["payment"]) > tolerance,
                     "flag": abs(closing_epay - _p["payment"]) > tolerance, "portal_pending": False}
                    if _p is not None else
                    {"declared": closing_epay, "portal": None, "portal_fee": None, "var": None,
                     "flag": False, "portal_pending": True,
                     "note": "No ePay portal data ingested for this store-day yet"}
                ))(_epay_portal.get((_verified_overlay._norm(code), date)) if code else None),
                "b2b_total": bm["total"], "b2b_tenders": bm["tenders"],
                "tender_source": tender_src, "tenders_available": tenders_ok, "dept_available": dept_ok,
            }
            if not tenders_ok:
                if (org_ctx.get("tender_basis") or {}).get("basis") == "pos":
                    # §POS-27 — this company reads its OWN till, so there is no file to chase and the
                    # X-report sentences below would send a reader looking for a mailbox rule that has
                    # nothing to do with it. The honest answer is that the register rang nothing here.
                    money_recon["note"] = ("This company reconciles against its own register, and no sale "
                                           "was rung at this store on this day — so there is nothing to "
                                           "compare the declared cash & credit against. Shown as pending, "
                                           "not flagged.")
                elif x_report_ever:
                    money_recon["note"] = ("No POS X-report tender data for THIS DAY (and the sales feed has "
                                           "no Tender Type), so cash & credit can't be reconciled yet — this "
                                           "tenant has had X-reports before, so check today's file specifically. "
                                           "Shown as pending, not flagged.")
                else:
                    money_recon["note"] = ("This tenant has NEVER had a POS X-report imported (and the sales "
                                           "feed has no Tender Type), so cash & credit can't be reconciled — "
                                           "check (1) the mailbox has an *X-Report* -> x_report rule and "
                                           f"(2) {_pos} is actually scheduled to email an X-Report for this "
                                           "tenant. Shown as pending, not flagged.")
            money_recon["any_flag"] = any(money_recon[k].get("flag") for k in ("accessory", "cash", "credit"))

        out_reps = []
        for rp, (dt, g, lg) in zip(reps, _rep_computed):
            ct_display, rc_display = _rep_custom_displays(rp)
            # The same split, per rep row (owner 2026-10-02, §47.9) — `lg["cash"]` is that rep's whole
            # drawer, EVERY tender the tenant declared as cash (§29.15, owner 2026-12-02 — it used to
            # be `dt["cash"]`, the built-in column alone, so a second declared register was off the
            # total) and `_epay_display` is their era-aware bill-payment cash, so the rep table can
            # name the drawer and show the net beside it.
            _rp_epay = _row_epay_display(rp)
            out_reps.append({**rp, "envelope_url": _signed_envelope(rp.get("envelope_picture")),
                             "_tenders": dt, "_gate": g, "_epay_display": _rp_epay,
                             "_declared_legs": lg,
                             "_cash_label": tender_config.legs_label(lg["parts"]["cash"]),
                             "_card_label": tender_config.legs_label(lg["parts"]["card"]),
                             "_cash_split": deposit_recon.cash_components(lg["cash"], _rp_epay["cash"]),
                             "_custom_tenders_display": ct_display, "_custom_counts_display": rc_display,
                             "_expense_lines": exp_lines_by_row.get(rp.get("id"), [])})

        # "2 people worked but only 1 closed" — green when the cash ties to the X-report, the DM's
        # problem when it does not (owner 2026-09-07). money_ok is deliberately THREE-STATE: with no
        # X-report there is nothing to tie the cash against, and calling that green would be the same
        # silent-zero mistake the money recon itself refuses to make.
        _mr_cash = (money_recon or {}).get("cash") or {}
        _mr_credit = (money_recon or {}).get("credit") or {}
        if not money_recon or _mr_cash.get("pending") or _mr_credit.get("pending"):
            _money_ok = None
        else:
            _money_ok = not (_mr_cash.get("flag") or _mr_credit.get("flag"))
        _vars = [f"{lab} off by ${abs(_f(leg.get('var'))):,.2f}"
                 for lab, leg in (("cash", _mr_cash), ("credit", _mr_credit))
                 if leg.get("flag") and leg.get("var") is not None]
        partial = closer_resolution.partial_closing(
            worked=worked, submitted=submitted_display, closing_mode=closing_mode,
            money_ok=_money_ok, money_variances=_vars)

        out.append({
            "store_code": code, "store_name": (reps[0].get("store_name") or code or "—"),
            "store_address": meta.get("address") or reps[0].get("store_address"),
            "market": mkt_bucket, "close_date": date, "reps": out_reps,
            "totals": totals, "gate_status": store_gate_status,
            "scheduled_count": len(scheduled), "missing_reps": missing,
            "worked_reps": sorted(worked), "worked_count": len(worked),
            "scheduled_no_show": scheduled_no_show, "worked_unscheduled": worked_unscheduled,
            "cross_login": cross_login, "closing_mode": closing_mode,
            "closer": closer, "closer_source": closer_res["source"],
            "closer_assigned": closer_res["assigned_name"] or None,
            "closer_assigned_off_roster": closer_res["assigned_off_roster"],
            "closer_assigned_did_not_work": closer_res["assigned_did_not_work"],
            "closer_note": closer_res["note"],
            "partial_closing": partial,
            "verification": ver_by_store.get(code), "recon": recon, "money_recon": money_recon,
            "dm_corrected": _dm_corrected,   # store-day totals reflect the DM's verified correction (TKT-1030)
            "totals_original": totals_original,  # store-entered aggregate BEFORE the DM overlay (owner 2026-09-02)
        })

    # Stores where reps WORKED (clocked in / sold) but NOBODY submitted a closing never appear in
    # `groups` (which is built from submitted rows) — surface them so a store that failed to close is
    # visible instead of silently absent. Everyone who worked (or the closer, in one_closing mode) owes it.
    closed_codes = {s["store_code"] for s in out if s.get("store_code")}
    for code, ww in who.items():
        if not code or code in closed_codes:
            continue
        meta = store_meta.get(code, {})
        mkt = meta.get("market") or ""
        mkt_bucket = _market_bucket(mkt)
        if market_set is not None and mkt_bucket.casefold() not in market_set:
            continue
        # Same fix as the two sites above — `code` is already guaranteed non-blank here (line above:
        # `if not code ... continue`), so this simplifies to a plain filter; kept explicit/consistent
        # rather than relying on `meta` (roster-lookup success), which is what let other stores'
        # "no closing submitted" cards leak through an active store filter.
        if store_set is not None and code and code.upper() not in store_set:
            continue
        clocked = set(ww.get("clocked_in", set()))
        sold = set(ww.get("sold", set()))
        worked = {n for n in (clocked | sold) if n}
        if not worked:
            continue
        scheduled = sched_by_store.get(code, set())
        closer_res = _closer_for(code, worked, ())
        closer = closer_res["name"]
        owes = ({closer} if closer else worked) if closing_mode == "one_closing" else worked
        missing_here = sorted({n for n in owes if n})
        if rep_set is not None:
            involved_cf = {n.casefold() for n in worked} | {n.casefold() for n in missing_here}
            if not (involved_cf & rep_set):
                continue
        logins = ww.get("logins", {})
        cross_login = sorted(
            [{"salesperson": nm, "logins": sorted(logins.get(nm, set()))}
             for nm in sold if not any(_name_match(nm, c) for c in clocked)],
            key=lambda x: x["salesperson"])
        out.append({
            "store_code": code, "store_name": meta.get("address") or code, "store_address": meta.get("address"),
            "market": mkt_bucket, "close_date": date, "reps": [], "totals": None, "gate_status": None,
            "scheduled_count": len(scheduled), "missing_reps": missing_here,
            "worked_reps": sorted(worked), "worked_count": len(worked),
            "scheduled_no_show": sorted({nm for nm in scheduled if not any(_name_match(nm, w) for w in worked)}),
            "worked_unscheduled": sorted({nm for nm in worked if not any(_name_match(nm, s) for s in scheduled)}),
            "cross_login": cross_login, "closing_mode": closing_mode, "closer": closer,
            "closer_source": closer_res["source"],
            "closer_assigned": closer_res["assigned_name"] or None,
            "closer_assigned_off_roster": closer_res["assigned_off_roster"],
            "closer_assigned_did_not_work": closer_res["assigned_did_not_work"],
            "closer_note": closer_res["note"],
            # NOBODY closed here — that is already its own alarm (`no_closing_submitted`), so the
            # partial-closing flag stays off rather than double-reporting the same store.
            "partial_closing": closer_resolution.partial_closing(
                worked=worked, submitted=(), closing_mode=closing_mode, money_ok=None),
            "no_closing_submitted": True,
            # WHY there is no closing (index §29.12) — "nobody submitted" and "submitted, sent back
            # to recount, never returned" are opposite facts and this card showed both as blank.
            "unfinished": _unfinished.describe(
                None, _att_by_store.get(_unfinished.store_key(_skey, code)) or []),
            "verification": ver_by_store.get(code), "recon": None, "money_recon": None,
        })

    # ── A STORE-DAY WITH TRIES AND NOBODY ON THE ROSTER (index §29.12). The loop above is keyed on
    #    `who` and skips a store where no rep clocked in or sold (`if not worked: continue`), so a
    #    store whose only evidence of the day is a blocked submit produced NO card at all — the
    #    store simply vanished from the screen. That is the Burnside shape exactly: a district
    #    manager covering the floor submitted twice, was sent back to recount, and neither the
    #    closing nor the store appeared. A try is evidence the day happened; emit the card.
    # Both sides compared on the resolved key, so a store already on the screen under its canonical
    # code is never emitted a second time under the spelling the picker happened to send.
    _emitted = {_unfinished.store_key(_skey, c.get("store_code")) for c in out}
    _closed_keys = {_unfinished.store_key(_skey, c) for c in closed_codes}
    for _key, _atts in sorted(_att_by_store.items()):
        if not _key or _key in _closed_keys or _key in _emitted:
            continue
        code = _att_raw_code.get(_key) or _key
        meta = store_meta.get(code, {})
        mkt_bucket = _market_bucket(meta.get("market") or "")
        if market_set is not None and mkt_bucket.casefold() not in market_set:
            continue
        if store_set is not None and code.upper() not in store_set:
            continue
        _state = _unfinished.describe(None, _atts)
        _who_tried = _state.get("employee_name") or ""
        if rep_set is not None and _who_tried.casefold() not in rep_set:
            continue
        out.append({
            "store_code": code, "store_name": meta.get("address") or code,
            "store_address": meta.get("address"), "market": mkt_bucket, "close_date": date,
            "reps": [], "totals": None, "gate_status": None,
            "scheduled_count": len(sched_by_store.get(code, set())), "missing_reps": [],
            "worked_reps": [], "worked_count": 0, "scheduled_no_show": [], "worked_unscheduled": [],
            "cross_login": [], "closing_mode": closing_mode, "closer": _who_tried or None,
            "closer_source": "attempted", "closer_assigned": None,
            "closer_assigned_off_roster": False, "closer_assigned_did_not_work": False,
            "closer_note": None, "partial_closing": False,
            "no_closing_submitted": True, "unfinished": _state,
            "verification": ver_by_store.get(code), "recon": None, "money_recon": None,
        })

    return out


@router.get("/summary")
def closing_summary(date: str = None, date_from: str = None, date_to: str = None,
                    market: str = None, markets: str = None, stores: str = None, reps: str = None,
                    tolerance: float = 1.0, authorization: str = Header(default=""), org_id: str = ORG_ID):
    """DM evening verification view. `date=YYYY-MM-DD` (the historical single-day call, UNCHANGED
    shape/math) OR `date_from`/`date_to` for an optional multi-day range (retail-ops-14, OWNER
    DIRECTIVE 2026-07-28 — the DM's evening workflow stays single-day by default; range mode is an
    additive capability for catching up on several nights at once, bounded to
    _SUMMARY_MAX_RANGE_DATES). `markets=`/`stores=`/`reps=` are comma-separated multi-selects
    (additive to the legacy singular `market=`); market matching is bucket-aware — see
    `_market_bucket` — so an unresolved/blank-market store is never silently dropped. No date at all
    (e.g. a "Clear filters" reset on the frontend's standard filter bar) degrades to TODAY rather than
    a 400 — matches the doctrine every other RULE-FIVE page follows (a cleared filter falls back to a
    sane default, never an error)."""
    if not date and not date_from and not date_to:
        date = _biz_today_iso()
    client = sb()
    is_range = bool(date_from or date_to)
    if is_range:
        d_from = date_from or date_to
        d_to = date_to or date_from
        # N2 (2026-07-30 nit sweep): same defensive parse as closing_rollup's Gate-1 NIT-3 — this
        # endpoint's range mode used to rely on _date_range_list's own silent fallback (a garbage
        # string parses to `[str(d_from)]`, i.e. the SAME garbage string as a one-item "date list"),
        # which then reached _closing_summary_for_date's `.eq("close_date", date)` unvalidated — an
        # uncaught 500 from the Supabase client, not a clean 400. Validate up front instead.
        try:
            d_from = dateparser.parse(str(d_from)).date().isoformat()
            d_to = dateparser.parse(str(d_to)).date().isoformat()
        except Exception:
            raise HTTPException(400, "date_from/date_to must be valid dates (YYYY-MM-DD)")
        all_dates = _date_range_list(d_from, d_to)
        range_capped = len(all_dates) > _SUMMARY_MAX_RANGE_DATES
        dates = all_dates[-_SUMMARY_MAX_RANGE_DATES:] if range_capped else all_dates
    else:
        # Same validation for the single-day path (`date=`) — the historical call shape, must reach
        # `.eq("close_date", date)` as a real date, not a raw unchecked string (`date` defaults to
        # today above when omitted entirely, which is already valid and re-parses unchanged).
        try:
            date = dateparser.parse(str(date)).date().isoformat()
        except Exception:
            raise HTTPException(400, "date must be a valid date (YYYY-MM-DD)")
        dates = [date]
        all_dates = dates
        range_capped = False

    market_set = _resolve_market_filter(market, markets)
    store_set = _resolve_store_filter(stores)
    rep_set = _resolve_rep_filter(reps)
    can_review = _can_mgmt_review(_caller_perms(client, authorization))

    # Perf (see _closing_summary_org_ctx) — compute the date-independent lookups ONCE for the whole
    # request instead of once per date in the loop below.
    org_ctx = _closing_summary_org_ctx(client, org_id)
    # N3 (2026-07-30 nit sweep): a REQUESTED market filter that couldn't actually be applied (the
    # roster fetch inside _closing_summary_org_ctx failed) used to silently mis-bucket every store
    # into "(no market)" and drop it under any real market pick (the exact NIT-4b class already fixed
    # on the ops-chargebacks endpoint, unfixed here until now). Neutralize the filter in that case
    # (never mis-drop) and surface it explicitly so the frontend can tell the DM their pick didn't run.
    market_filter_skipped = bool(market_set is not None and not org_ctx.get("roster_ok", True))
    if market_filter_skipped:
        market_set = None
    out = []
    for d in dates:
        out.extend(_closing_summary_for_date(client, org_id, d, market_set, store_set, rep_set, tolerance,
                                             can_review, org_ctx=org_ctx))

    # Stable two-pass sort: store_address ascending WITHIN each date, dates descending overall — for a
    # single-day call (all rows share one close_date) this is byte-identical to the historical
    # store_address-only sort.
    out.sort(key=lambda s: str(s.get("store_address") or s.get("store_name") or ""))
    out.sort(key=lambda s: str(s.get("close_date") or ""), reverse=True)
    from app.modules.storeops.router import scope_keyset, in_keyset
    ks = scope_keyset(authorization, org_id)
    if ks is not None:
        out = [s for s in out if in_keyset(ks, s.get("store_code"), s.get("store_address"))]
    return {"date": date, "dates": dates, "range": is_range, "stores": out,
            "tender_basis": tender_basis_info(client, org_id, org_ctx.get("tender_basis")),
           "dates_requested": len(all_dates), "dates_computed": len(dates), "range_capped": range_capped,
           "can_review": can_review, "market_filter_skipped": market_filter_skipped}


# ── DM verification upsert ────────────────────────────────────────────────────────────────
class VerifyStoreIn(LaxModel):
    store_code: Any = None
    close_date: Any = None
    store_name: Any = None
    verified: Any = True
    verified_by: Any = None
    dm_store_cash: Any = None
    dm_store_cc: Any = None
    dm_epay_cash: Any = None
    dm_epay_cc: Any = None
    dm_acc_sale: Any = None
    dm_other: Any = None
    # mig 961 — the EXTERNAL-CREDIT-MACHINE portion OF dm_store_cc. Optional; NULL keeps the exact
    # pre-961 overlay behavior. Setting it SPLITS the corrected card total without moving it.
    dm_ext_cc: Any = None
    note: Any = None


@router.post("/verify")
def verify_store(payload: VerifyStoreIn, org_id: str = ORG_ID):
    code = payload.store_code
    date = payload.close_date
    if not code or not date:
        raise HTTPException(400, "store_code and close_date required")
    client = sb()
    body = {
        "org_id": org_id, "close_date": date, "store_code": code,
        "store_name": payload.store_name,
        "verified": bool(payload.verified),
        # §CORE-79: the SERVER's answer first; the claim is passed only to be ignored — this row is the DM cash verification
        "verified_by": _acting.audited_actor(claimed=payload.verified_by),
        "verified_at": _now() if payload.verified else None,
        "dm_store_cash": payload.dm_store_cash, "dm_store_cc": payload.dm_store_cc,
        "dm_epay_cash": payload.dm_epay_cash, "dm_epay_cc": payload.dm_epay_cc,
        "dm_acc_sale": payload.dm_acc_sale, "dm_other": payload.dm_other,
        "note": payload.note, "updated_at": _now(),
    }
    # mig 961: only send dm_ext_cc when the DM actually stated a split — a pre-961 database has no
    # such column, and an always-present key would 400 every verify on an un-migrated org.
    if payload.dm_ext_cc not in (None, ""):
        body["dm_ext_cc"] = payload.dm_ext_cc
    # AUDIT TRAIL (owner 2026-09-02, mig 935): the verification row is an UPSERT — before this,
    # a DM's second save OVERWROTE the previous dm_* corrections with no record. Read the prior
    # row and append one revision row per save that changed anything (verification_audit.py is
    # pure and proven by harness_dm_verification_audit.py). Best-effort: a pre-935 DB, or any
    # read/insert failure, never blocks the verify itself.
    audit_written = False
    try:
        prior_rows = (client.schema("commcalc").table("daily_closing_verification").select("*")
                      .eq("org_id", org_id).eq("close_date", date).eq("store_code", code)
                      .limit(1).execute().data) or []
        arow = _verification_audit.build_audit_row(org_id, body, prior_rows[0] if prior_rows else None)
        if arow:
            # §CORE-81: `build_audit_row` is PURE and knows only what the request carried, so the
            # identity is stamped HERE, where the request is — never inside the pure logic.
            arow["verified_by"] = _acting.audited_actor_label(
                server_label="DM", claimed=arow.get("verified_by"))
            try:
                client.schema("commcalc").table("daily_closing_verification_audit").insert(arow).execute()
            except Exception:
                # Pre-961 audit table (no dm_ext_cc / prior_dm_ext_cc columns): keep the mig-935
                # trail alive by re-inserting without the two new keys, rather than losing the
                # whole revision row.
                arow.pop("dm_ext_cc", None)
                arow.pop("prior_dm_ext_cc", None)
                client.schema("commcalc").table("daily_closing_verification_audit").insert(arow).execute()
            audit_written = True
    except Exception as e:
        print(f"WARN dm-verification audit write failed (run migration 935?): {e}")
    try:
        (client.schema("commcalc").table("daily_closing_verification")
         .upsert(body, on_conflict="org_id,close_date,store_code").execute())
        ext_saved = "dm_ext_cc" in body
    except Exception as e:
        # Pre-961 schema (no dm_ext_cc column): save everything else rather than losing the whole
        # verification, and tell the caller the split was not stored.
        if "dm_ext_cc" not in body:
            raise
        print(f"WARN dm_ext_cc not stored (run migration 961?): {e}")
        body.pop("dm_ext_cc", None)
        (client.schema("commcalc").table("daily_closing_verification")
         .upsert(body, on_conflict="org_id,close_date,store_code").execute())
        ext_saved = False
    return {"ok": True, "store_code": code, "close_date": date, "audit_written": audit_written,
            "ext_split_saved": ext_saved}


class ApproveExpenseIn(LaxModel):
    row_id: Any = None
    approved: Any = True
    approved_by: Any = None


@router.post("/expense/approve")
def approve_expense(payload: ApproveExpenseIn, org_id: str = ORG_ID):
    """DM approval of a rep's daily-closing expense — a single toggle. Body: {row_id, approved(bool),
    approved_by?}. Sets expense_approved(+by/at) on that daily_closing row; unchecking clears them."""
    row_id = (payload.row_id or "").strip()
    if not row_id:
        raise HTTPException(400, "row_id required")
    approved = bool(payload.approved)
    upd = {
        "expense_approved": approved,
        "expense_approved_by": (_acting.audited_actor_label(server_label="DM",
                                                           claimed=payload.approved_by)
                               if approved else None),
        "expense_approved_at": _now() if approved else None,
        "updated_at": _now(),
    }
    (sb().schema("commcalc").table("daily_closing").update(upd)
     .eq("org_id", org_id).eq("id", row_id).execute())
    return {"ok": True, "row_id": row_id, "expense_approved": approved,
            "expense_approved_by": upd["expense_approved_by"], "expense_approved_at": upd["expense_approved_at"]}


# ── Manual in-app row entry (the eventual switch off the Google sheet) ─────────────────────
# ── Envelope photo: real capture/upload + OCR mismatch (Theme 3) ──────────────────────────────
ENVELOPE_BUCKET = "closing-envelopes"


def _ensure_envelope_bucket():
    c = get_supabase()
    try:
        c.storage.get_bucket(ENVELOPE_BUCKET)
    except Exception:
        try:
            c.storage.create_bucket(ENVELOPE_BUCKET)
        except Exception:
            pass
    return c


def _upload_envelope(org_id, data_url, raise_on_error=False):
    """Upload a base64 data-url image to the private closing-envelopes bucket → storage path, or None.
    `raise_on_error=True` (opt-in, used by the photo endpoint) re-raises the underlying STORAGE error so
    the caller can tell the rep the real reason instead of a misleading 'no image' — the two deposit-slip
    callers keep the default swallow-and-return-None contract they already rely on."""
    if not data_url or "," not in str(data_url):
        return None
    try:
        header, b64 = data_url.split(",", 1)
        raw = base64.b64decode(b64)
        ext = "png" if "png" in header else "jpg"
        path = f"{org_id}/{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S%f')}.{ext}"
        _ensure_envelope_bucket().storage.from_(ENVELOPE_BUCKET).upload(
            path, raw, {"content-type": f"image/{'png' if ext == 'png' else 'jpeg'}", "upsert": "true"})
        return path
    except Exception as e:
        print(f"WARN envelope upload failed: {e}")
        if raise_on_error:
            raise
        return None


def _signed_envelope(path):
    """Sign a storage path; pass through legacy http links / plain text unchanged."""
    p = str(path or "")
    if not p or p.startswith("http") or "/" not in p:
        return path
    try:
        res = get_supabase().storage.from_(ENVELOPE_BUCKET).create_signed_url(p, 3600)
        return (res.get("signedURL") or res.get("signed_url")) if isinstance(res, dict) else res
    except Exception:
        return path


class UploadEnvelopePhotoIn(LaxModel):
    image: Any = None


@router.post("/envelope-photo")
def upload_envelope_photo(body: UploadEnvelopePhotoIn, org_id: str = ORG_ID):
    """Store a captured envelope photo (base64) → return its path + a signed URL. The path goes into
    daily_closing.envelope_picture on submit.

    Owner-reported 2026-08-18: a rep couldn't upload the envelope (so couldn't close, so couldn't clock
    out) and the error just said "no image provided" even though a photo WAS taken. Root: a storage
    write failure was swallowed and reported as a missing image. Now we validate the payload up front and
    surface the ACTUAL storage error, so the real cause is visible instead of hidden."""
    img = str(body.image or "")
    if "," not in img:
        raise HTTPException(400, "No photo received — retake the envelope photo and try again.")
    try:
        base64.b64decode(img.split(",", 1)[1])
    except Exception:
        raise HTTPException(400, "That photo couldn't be read — retake the envelope photo and try again.")
    try:
        path = _upload_envelope(org_id, img, raise_on_error=True)
    except Exception as e:
        raise HTTPException(502, "The envelope photo couldn't be saved to storage — please try again. "
                                 f"If it keeps failing, tell your manager (storage error: {str(e)[:160]}).")
    if not path:
        raise HTTPException(400, "No photo received — retake the envelope photo and try again.")
    return {"path": path, "url": _signed_envelope(path)}


@router.get("/envelope-url")
def closing_envelope_url(store_code: str = "", close_date: str = "", employee_name: str = "",
                         authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Sign ONE store-day's envelope photo ON DEMAND, for the DM evening verify view and the cash-pickup
    check. Those list endpoints (/closing/summary, /closing/pickups) return the RAW storage path only —
    they deliberately avoid a per-row Storage round trip on a list that can be large — but the
    closing-envelopes bucket is PRIVATE, so a raw path isn't viewable on its own. This signs it lazily
    (one call when the DM actually clicks 📷), via an ORG-SCOPED DB lookup so a caller can only ever get
    their own org's envelope (never an arbitrary caller-supplied storage path).

    Owner-reported 2026-08-18: DMs couldn't see the envelope during DM verify + cash-pickup check —
    the pages rendered the raw private-bucket path as a link, which never loads."""
    require_org(org_id)
    if not store_code or not close_date:
        raise HTTPException(400, "store_code and close_date are required")
    q = (sb().schema("commcalc").table("daily_closing").select("envelope_picture,employee_name,submitted_at")
         .eq("org_id", org_id).eq("store_code", store_code).eq("close_date", str(close_date)[:10]))
    if employee_name:
        q = q.eq("employee_name", employee_name)
    rows = q.order("submitted_at", desc=True).limit(30).execute().data or []
    pic = next((r.get("envelope_picture") for r in rows if r.get("envelope_picture")), None)
    if not pic and employee_name:
        # fall back to the store-day (any rep's envelope) if the exact rep row has none
        rows2 = (sb().schema("commcalc").table("daily_closing").select("envelope_picture,submitted_at")
                 .eq("org_id", org_id).eq("store_code", store_code).eq("close_date", str(close_date)[:10])
                 .order("submitted_at", desc=True).limit(30).execute().data) or []
        pic = next((r.get("envelope_picture") for r in rows2 if r.get("envelope_picture")), None)
    if not pic:
        raise HTTPException(404, "No envelope photo on file for this store on this day.")
    return {"url": _signed_envelope(pic)}


@router.get("/envelope-view")
def closing_envelope_view(row_id: str = "", org_id: str = ORG_ID):
    """Sign ONE daily_closing row's envelope photo on demand and 302-REDIRECT to it — the clickable
    link the date-range EXPORTS carry (owner 2026-09-02: "the picture of the envelope" must be in
    the export). List endpoints keep returning the raw private-bucket path (no per-row Storage
    round trips); this signs lazily when someone actually clicks the exported link. Org-scoped DB
    lookup — a caller can only reach their own org's photo, never an arbitrary storage path."""
    from fastapi.responses import RedirectResponse
    require_org(org_id)
    if not row_id:
        raise HTTPException(400, "row_id required")
    rows = (sb().schema("commcalc").table("daily_closing").select("envelope_picture")
            .eq("org_id", org_id).eq("id", row_id).limit(1).execute().data) or []
    pic = rows[0].get("envelope_picture") if rows else None
    if not pic:
        raise HTTPException(404, "No envelope photo on file for this closing row.")
    url = _signed_envelope(pic)
    if not url or url == pic and not str(url).startswith("http"):
        raise HTTPException(502, "Envelope photo could not be signed — try again.")
    return RedirectResponse(url, status_code=302)


async def _notify_envelope_mismatch(client, org_id, summary):
    """Best-effort email + WhatsApp of an envelope OCR mismatch to the designated closing recipient."""
    try:
        rows = (client.schema("commcalc").table("cash_pickup_config").select("*").eq("org_id", org_id).execute().data) or []
    except Exception:
        rows = []
    cfg = rows[0] if rows else {}
    email = (cfg.get("recipient_email") or "").strip()
    wa = (cfg.get("recipient_whatsapp") or "").strip()
    if email and cfg.get("notify_email", True):
        try:
            from app.modules.notify.channels import email_resend
            if email_resend.is_configured():
                await email_resend.send_email(email, "⚠️ Envelope mismatch",
                                              "<p>" + summary.replace("\n", "<br>") + "</p>",
                                              org_id=org_id,
                                              purpose="closing_envelope_mismatch")
        except Exception:
            pass
    if wa and cfg.get("notify_whatsapp", True):
        try:
            from app.modules.notify.channels import whatsapp_meta
            if whatsapp_meta.is_configured():
                await whatsapp_meta.send_document(wa, b"", "text/plain", "mismatch.txt", summary)
        except Exception:
            pass


@router.post("/row")
async def create_row(payload: dict, org_id: str = ORG_ID, authorization: str = Header(default="")):
    client = sb()
    d = _date(payload.get("close_date"))
    if not d:
        _refuse(client, org_id, None, {"employee_name": payload.get("employee_name"),
                                       "store_code": payload.get("store_code")},
                "bad_close_date", detail=f"close_date sent: {str(payload.get('close_date'))[:60]!r}")
    sfid = (payload.get("sfid") or "").strip()
    sm = _store_resolver(client, org_id).get(sfid, {}) if sfid else {}
    body = {
        "org_id": org_id, "period": d[:7], "close_date": d, "submitted_at": _now(),
        "sfid": sfid or None, "store_name": payload.get("store_name"),
        "store_code": payload.get("store_code") or sm.get("store_code"),
        "store_address": sm.get("store_address"),
        "employee_name": payload.get("employee_name"),
        "acc_sale": _money(payload.get("acc_sale")),
        "envelope_picture": (payload.get("envelope_picture") or "").strip() or None,
        "remarks": payload.get("remarks"), "source": "manual",
    }
    # WHO the closing is submitted under (index §29.7): the signed-in person, unless their role may pick
    # anyone (DM and above, or an explicit Roles grant) — closing/closer_pick.verdict is the one rule.
    # Every live request carries a token (the tenant middleware 401s without one); a direct in-process
    # call with no header string is the only way to arrive without one.
    # Checked HERE, after `body` exists, so the refusal is recorded against the store and name it was
    # attempted for rather than against nothing (index §29.11).
    if isinstance(authorization, str) and authorization.strip():
        _gate_code = _closer_gate(client, org_id, authorization, payload.get("employee_name"))
        if _gate_code:
            _refuse(client, org_id, d, body, _gate_code,
                    detail=f"submitted under {str(payload.get('employee_name') or '')[:60]!r}")
    # IDENTITY IS REQUIRED, not optional (index §29.11). A closing with no store or no employee name
    # cannot be deduped (`dedup_key.for_row` has nothing to key on), so the old code let it through
    # with dedup_key NULL — outside the database index that exists to stop duplicates, and invisible
    # in every store-scoped report. It is a refusal, with a reason the submitter can act on.
    if not _dedup.dedupable(body.get("store_code"), body.get("employee_name")):
        _refuse(client, org_id, d, body, "identity_missing",
                detail=f"store_code={body.get('store_code')!r} employee_name={body.get('employee_name')!r}")
    # ── WHO PRODUCES THIS STORE'S CLOSING (owner 2026-10-02, mig 1035) — dereference the registry,
    #    never assume a rep. A store the tenant put on the sales feed takes no submission: accepting
    #    one would put a second, hand-typed row beside the derived one and double the store's declared
    #    cash in every recon downstream (the mig-502 duplicate class, from the other direction).
    #    Refused with the reason and where to change it — never a bare 403. The SENTENCE is owned by
    #    `closing_source.refusal_message`; this site only names the store (index §29.11 + §19.39).
    #    Checked AFTER identity, because resolving a store's source needs a store code.
    if not _closing_src.expects_rep_submission(_closing_source(client, org_id, body.get("store_code"))):
        _refuse(client, org_id, d, body, "closing_source_not_rep",
                detail=f"store {str(body.get('store_code') or '')[:40]!r} takes its closing from the feed",
                message=_closing_src.refusal_message(body.get("store_code")))
    # ── IS THIS STORE STILL OPEN FOR ENTRY (owner directive 2026-12-16, index §CORE-94) ──────────
    #    A closed store keeps its commission and its past months in full; what stops is NEW entry.
    #    One home, dereferenced — `core/store_open_for_entry`, which is §CORE-45's predicate plus the
    #    sentence that follows from it. UNKNOWN and UNREADABLE both PERMIT (that module's two stated
    #    postures), so this can never shut a door it cannot ask about. Checked after identity and
    #    after the source, because asking it needs a store code.
    _closed_why = _store_open.refusal_for(body.get("store_code"),
                                          _store_open.open_index(client, org_id))
    if _closed_why:
        _refuse(client, org_id, d, body, "store_closed",
                detail=f"store {str(body.get('store_code') or '')[:40]!r} is closed on the roster",
                message=_closed_why)
    # Robustness (owner-reported 2026-08-19 — Ali "Cellfonz ru ma" + Rashika "Cellfonz r us": the
    # envelope photo wasn't accepted and the app bounced to the main page). The envelope image can now
    # ride the submit as a RAW data-url and be uploaded server-side here — not only as a pre-uploaded
    # path from the separate /envelope-photo step. That separate step is fragile on mobile: opening the
    # camera can reload the PWA before the pre-upload finishes, stranding the rep. Accepting the image
    # inline removes that ordering dependency (the client keeps the photo locally and sends it on submit).
    _env = body.get("envelope_picture")
    if _env and str(_env).startswith("data:"):
        try:
            body["envelope_picture"] = _upload_envelope(org_id, _env, raise_on_error=True)
        except Exception as e:
            _refuse(client, org_id, d, body, "envelope_upload_failed", detail=str(e)[:300])

    # ── Duplicate-submission guard (mig 502): ONE ACTIVE row per (org, store_code, employee_name,
    #    close_date). A rep double-submitting used to create a SECOND daily_closing row that
    #    closing_summary/recon summed straight into the store's totals, silently DOUBLING declared
    #    cash/credit — this is the fix. A second submit for the same combo is refused with a clear
    #    message unless a manager has RELEASED the existing row (POST /closing/row/{id}/release,
    #    Management Review page) — a release unlocks it for exactly ONE corrected resubmit, which
    #    UPDATES that same row (never inserts a second) and re-locks it, fully audited
    #    (released_by/released_at/release_note + corrected_at/correction_count on the row).
    #    The KEY ITSELF lives in closing/dedup_key — one home, dereferenced here and spelled once in
    #    SQL by the migration that builds the index (it had drifted: Python folded a STRIPPED name,
    #    SQL folded the raw one, so a name stored with a stray space produced two different keys for
    #    one person and the index could not see the duplicate).
    #    ── HOW MANY CLOSINGS ONE STORE-DAY TAKES (owner bug report 2026-10-13, mig 1080) ──────────
    #    Dereference `closing/closing_grain`; never assume the rep belongs in the question. At the
    #    house default — ONE closing per store-day — a SECOND PERSON closing a day somebody already
    #    closed is refused and told who holds it, which is the defect reported: Nostrand / 2026-10-10
    #    took three accepted closings ($230 + $140 + $0) against a POS day of $140, because the key,
    #    the index and this guard all carried the employee and so saw no duplicate at all. Nothing is
    #    re-derived here: the same registry composes `dedup_key` below, so the pre-insert guard and
    #    the database index cannot disagree about what a duplicate is.
    _dupe_store, _dupe_emp = body.get("store_code"), (body.get("employee_name") or "").strip()
    _grain_here = _closing_grain(client, org_id, _dupe_store)
    _store_day_grain = _grain_src.blocks_other_reps(_grain_here)
    _update_id = None
    try:
        _dupe_q = (client.schema("commcalc").table("daily_closing")
                   .select("id,released_at,correction_count,employee_name")
                   .eq("org_id", org_id).eq("close_date", d).eq("store_code", _dupe_store))
        if not _store_day_grain:
            _dupe_q = _dupe_q.ilike("employee_name", _dupe_emp)
        _day_rows = (_dupe_q.order("submitted_at").execute().data) or []
    except Exception:
        _day_rows = []
    _mine = [r for r in _day_rows
             if (r.get("employee_name") or "").strip().lower() == _dupe_emp.lower()]
    _mine_ids = {id(r) for r in _mine}
    _theirs = [r for r in _day_rows if id(r) not in _mine_ids]
    # Somebody else already closed this store-day and no manager has released it. REFUSED, with the
    # holder named — a rep turned away without being told by whom resubmits instead of asking.
    if _store_day_grain and _theirs and not any(r.get("released_at") for r in _theirs):
        _holder = _theirs[0].get("employee_name")
        _refuse(client, org_id, d, body, "store_day_already_closed",
                detail=_grain_src.refusal_detail(_dupe_store, d, _holder),
                message_suffix=_grain_src.refusal_suffix(_holder))
    # The correction target. Own row first; otherwise, at store-day grain, a row a manager RELEASED
    # — the release says "this store-day was closed by the wrong person, let the right one redo it",
    # so the resubmit UPDATES that same row (never a second insert) and carries the new name onto it.
    _existing = _mine or ([r for r in _theirs if r.get("released_at")] if _store_day_grain else [])
    if len(_existing) > 1 and not any(r.get("released_at") for r in _existing):
        _refuse(client, org_id, d, body, "duplicate_multiple",
                detail=f"{len(_existing)} existing rows for {_dupe_emp} at {_dupe_store} on {d}")
    if _existing:
        _row0 = _existing[0]
        if not _row0.get("released_at"):
            _refuse(client, org_id, d, body, "duplicate_already_submitted",
                    detail=f"existing row {_row0.get('id')} for {_dupe_emp} at {_dupe_store} on {d}")
        _update_id = _row0.get("id")
        body["correction_count"] = int(_row0.get("correction_count") or 0) + 1
        body["corrected_at"] = _now()
        body["released_at"] = None
        body["released_by"] = None
        body.pop("submitted_at", None)   # keep the ORIGINAL submitted_at on a corrected resubmit
    body["dedup_key"] = _dedup.for_row(org_id, _dupe_store, _dupe_emp, d, grain=_grain_here)
    # ── Activation-count fields (mig 501). Configured tenants send `counts: {field_key: value}` for
    #    every field on their axis; standard field_keys still write the physical column (backward-compat
    #    with the rollup dashboard + sheet-upload ingestion), custom ones go to daily_closing.counts
    #    jsonb. No config sent (or no tenant config at all) -> the legacy upgrade_count/new_line_count/
    #    postpaid_count keys, byte-identical to today. ──
    from . import count_config
    _payload_counts = payload.get("counts")
    if isinstance(_payload_counts, dict) and _payload_counts:
        _cdefs = count_config.load_count_config(client, org_id)
        _ckeys, _clabels, _crclass = count_config.count_axis(_cdefs)
        _custom_counts = {}
        for _k in _ckeys:
            _v = _int(_payload_counts.get(_k))
            if _k in count_config.STD_FIELD_KEYS:
                body[_k] = _v
            else:
                _custom_counts[_k] = _v
        for _k in count_config.STD_FIELD_KEYS:
            body.setdefault(_k, 0)
        if _custom_counts:
            body["counts"] = _custom_counts
    else:
        body["upgrade_count"] = _int(payload.get("upgrade_count"))
        body["new_line_count"] = _int(payload.get("new_line_count"))
        body["postpaid_count"] = _int(payload.get("postpaid_count"))
    # Rep expense (reimbursement) — the rep enters an amount + a REQUIRED description; a positive
    # amount with no description is rejected. Starts unapproved; the DM approves it on the verify screen.
    exp_amt = _money(payload.get("expense_amount"))
    exp_desc = (payload.get("expense_description") or "").strip()
    if exp_amt > 0 and not exp_desc:
        _refuse(client, org_id, d, body, "expense_description_required",
                detail=f"expense_amount={exp_amt}")
    body["expense_amount"] = exp_amt
    body["expense_description"] = exp_desc or None
    body["expense_approved"] = False
    # ── Categorized expense LINES (mig 506, EEP) — the new form's replacement for the single field
    #    above for NEW entries. Validated up front (before the gate/attempt logging below) so a bad
    #    line (missing category/description/required-employee) fails loudly with a clear 400 instead
    #    of silently dropping money after a "closing submitted" success message. The legacy
    #    expense_amount/expense_description fields above are UNTOUCHED — both can be sent on the same
    #    submit; nothing here changes their behaviour. Rows are inserted AFTER the row itself is
    #    written (needs the new row's id for closing_row_id) — see `_pending_expense_lines` below.
    try:
        _pending_expense_lines = [_validate_expense_line(client, org_id, ln)
                                  for ln in (payload.get("expense_lines") or []) if isinstance(ln, dict)]
    except HTTPException as e:
        # _validate_expense_line is shared with the expense endpoints and raises its own 400s there.
        # On a SUBMIT the refusal must be recorded like every other one (index §29.11); its own
        # message is the specific circumstance, so it rides as the audited detail.
        _refuse(client, org_id, d, body, "expense_line_invalid", detail=str(e.detail)[:300])
    # ── Six tender types (mirror the POS X-report). Accept the new t_* fields; fall back to the legacy
    #    store/epay/other fields for any caller (old kiosk) that hasn't sent them yet. ──
    def _pt(k):
        return _money(payload.get(k))
    if any(payload.get(k) not in (None, "") for k in ("t_cash", "t_credit", "t_ext_cc", "t_gift", "t_store_acct", "t_zelle", "t_acima")):
        tenders = {"cash": _pt("t_cash"), "credit": _pt("t_credit"), "ext_cc": _pt("t_ext_cc"),
                   "gift": _pt("t_gift"), "store_acct": _pt("t_store_acct"), "zelle": _pt("t_zelle"),
                   "acima": _pt("t_acima")}
    else:
        tenders = {"cash": _money(payload.get("store_cash")) + _money(payload.get("epay_cash")),
                   "credit": _money(payload.get("store_cc")) + _money(payload.get("epay_cc")),
                   "ext_cc": 0.0, "gift": 0.0, "store_acct": 0.0,
                   "zelle": _money(payload.get("other_account")), "acima": 0.0}
    body.update({"t_cash": tenders["cash"], "t_credit": tenders["credit"], "t_ext_cc": tenders["ext_cc"],
                 "t_gift": tenders["gift"], "t_store_acct": tenders["store_acct"], "t_zelle": tenders["zelle"],
                 "t_acima": tenders["acima"]})
    # Custom tenders (mig 111) — amounts for tender_keys beyond the standard 7 go to daily_closing.tenders
    # JSONB. Only sent by a tenant that configured custom tenders (so the column exists post-mig-111).
    _custom = payload.get("custom_tenders")
    if isinstance(_custom, dict) and _custom:
        body["tenders"] = {k: _money(v) for k, v in _custom.items() if k and k not in _TCOL}
    # Keep the legacy columns populated so existing dashboards / recon keep reconciling unchanged.
    body["store_cash"] = tenders["cash"]
    body["epay_cash"] = 0.0
    body["store_cc"] = round(tenders["credit"] + tenders["ext_cc"], 2)
    body["epay_cc"] = 0.0
    body["other_account"] = round(tenders["zelle"] + tenders["store_acct"] + tenders["gift"], 2)
    # ePay (bill-payment) breakdown — how much of the cash / credit / ACIMA collected was ePay bill
    # payments. INFORMATIONAL: a subset of those tenders, NOT added to the total and NOT part of the
    # legacy cash/credit recon (epay_cash/epay_cc stay 0). Feeds the ePay bank-deposit reconciliation.
    body["epay_on_cash"] = _money(payload.get("epay_on_cash") or payload.get("epay_cash"))
    body["epay_on_credit"] = _money(payload.get("epay_on_credit") or payload.get("epay_credit"))
    body["epay_on_acima"] = _money(payload.get("epay_on_acima") or payload.get("epay_acima"))

    # ── Envelope-photo-required gate (mig 510, tenant-configurable, OFF by default) ──────────────────
    #    BUG FIX (owner-reported 2026-08-07): the root cause of the missing-photo bug is a client-side
    #    upload-reliability issue (fixed in ClosingSubmitForm.tsx — busy-state + downscale + sticky
    #    error). This is a SEPARATE, opt-in hard gate: a tenant may require that any closing declaring
    #    cash > 0 carry an envelope photo. Reads the same merged org-default/store-override config as
    #    the Envelope Config page (/closing/envelope-config). An un-configured tenant (table/column
    #    missing, or the tenant never opted in) gets require_photo_if_cash=False and this is a total
    #    no-op — byte-identical to today's unconditional accept. ──
    if _envelope_config(client, org_id, body.get("store_code")).get("require_photo_if_cash") \
            and tenders["cash"] > 0 and not body.get("envelope_picture"):
        _refuse(client, org_id, d, body, "envelope_photo_required",
                detail=f"declared cash {tenders['cash']} with no photo", tenders=tenders)

    # ── Close gate + 3-TRY flow: cash SHORT or credit OVER vs B2B is a "blocker". The rep is told only
    #    the DIRECTION (never the amount) and may recount up to 3 times; the 3rd try is auto-accepted and
    #    flagged for management review. Every try is logged to closing_attempt. Cash-over / credit-under
    #    stay non-blocking flags. No B2B / rep-not-matched → recon-pending, never blocks. ──
    from . import tender_config
    # THE CLOSE GATE COMPARES THE TENANT'S DECLARED LEGS (§29.15, owner report 2026-12-02). It used
    # to compare the built-in `cash` / `credit` + `ext_cc` columns against the WHOLE store's
    # X-report, so a tenant that declared a second register (NY LOGISTICS: "Cash POS B") was gated
    # on one register's cash against both registers' takings — short by construction on every day
    # POS B took money, and the rep was sent back to recount money that was never missing. The
    # legs come from `tender_config.declared_legs`, the same home the DM Verify drawer reads, so the
    # figure the rep is judged on and the figure the DM sees cannot disagree.
    _submit_legs = tender_config.declared_legs(tenders, body.get("tenders"),
                                               _org_tender_axis(client, org_id))
    declared_cash = _submit_legs["cash"]
    declared_credit = _submit_legs["card"]
    tol = float(payload.get("tolerance") or 1.0)
    gate = _gate_row(client, org_id, body.get("store_code"), d, body.get("employee_name") or "",
                     declared_cash, declared_credit, tol)
    b2b = gate.get("b2b")
    issues = _money_issues(declared_cash, declared_credit, b2b["cash"], b2b["card"], tol, pos=_pos_term(client, org_id)) if b2b else []
    dirs = _variance_dirs(issues)
    is_blocking = any(i["severity"] == "block" for i in issues)

    # Count REAL tries only: `_real_attempt_count` dereferences submit_refusal.is_real_try, so a
    # refused submit (a failed photo upload, a duplicate) never advances the rep toward the
    # auto-accepting third try they would not have earned by recounting (index §29.11).
    attempt_no = _real_attempt_count(client, org_id, d, body.get("store_code"),
                                     body.get("employee_name")) + 1
    accept = (not is_blocking) or attempt_no >= 3
    auto_accepted = bool(is_blocking and attempt_no >= 3)

    _log_attempt(client, org_id, d, body, tenders, declared_cash, declared_credit, b2b, dirs,
                 attempt_no, blocked=(is_blocking and not accept), accepted=accept, auto_accepted=auto_accepted)

    if not accept:
        # Rep sees NOTHING specific — not the amount, the over/short direction, or the attempt count.
        return {"accepted": False, "retry": {"message": _REP_MISMATCH_RETRY}}

    body["attempts"] = attempt_no
    body["auto_accepted"] = auto_accepted
    body["mgmt_flag"] = auto_accepted

    def _write(b):
        # A release→corrected-resubmit UPDATEs the SAME row (mig 502) — never a second INSERT.
        if _update_id:
            return (client.schema("commcalc").table("daily_closing").update(b)
                    .eq("org_id", org_id).eq("id", _update_id).execute())
        return client.schema("commcalc").table("daily_closing").insert(b).execute()
    try:
        r = _write(body)
    except Exception as e:
        if "daily_closing_one_active_per_rep_day" in str(e) or "duplicate key" in str(e).lower():
            # A race: two near-simultaneous submits both passed the pre-check above. The unique
            # index (mig 502, widened by mig 1037) is the safety net — same refusal either way, and
            # recorded like every other one so the race is visible instead of inferred.
            _refuse(client, org_id, d, body, "duplicate_race", detail=str(e)[:300], tenders=tenders)
        # Tolerate not-yet-run additive migrations (t_acima=mig104, epay_on_*=mig106,
        # expense_*=mig109, dedup_key/corrected_at/correction_count/released_*=mig502): drop the new
        # keys + retry. (mig 502 not run -> the `_existing` read above raised and degraded to empty,
        # and `dedup_key` — now always composed, by closing/dedup_key — is dropped here.)
        for _k in ("t_acima", "epay_on_cash", "epay_on_credit", "epay_on_acima",
                   "expense_amount", "expense_description", "expense_approved", "counts",
                   "dedup_key", "corrected_at", "correction_count", "released_at", "released_by"):
            body.pop(_k, None)
        r = _write(body)
    saved = r.data[0] if r.data else body

    inserted_expense_lines = []
    if _pending_expense_lines:
        inserted_expense_lines = [
            {"org_id": org_id, "store_code": body.get("store_code"), "close_date": d,
             "closing_row_id": saved.get("id"), "status": "pending",
             "created_by": _acting.audited_actor_label(claimed=body.get("employee_name")), **c}
            for c in _pending_expense_lines]
        try:
            ins = (client.schema("commcalc").table("closing_expense")
                   .insert(inserted_expense_lines).execute())
            inserted_expense_lines = ins.data or inserted_expense_lines
        except Exception as e:
            print(f"WARN closing_expense insert failed on row submit (run migration 506?): {e}")
            inserted_expense_lines = []

    # 3-way envelope recon: OCR'd cash (the rep's OWN photo) vs entered cash — this is the rep's own
    # data, so it's fine to show. It does NOT reveal the B2B system figure.
    ocr_mismatch = None
    if payload.get("ocr_cash") not in (None, ""):
        ocr_cash = _money(payload.get("ocr_cash"))
        diff = round(ocr_cash - declared_cash, 2)
        if abs(diff) > tol:
            ocr_mismatch = {"ocr_cash": ocr_cash, "declared_cash": declared_cash, "diff": diff}
            summary = (f"Envelope OCR mismatch — {body.get('store_name') or body.get('store_code') or '—'}, "
                       f"{body.get('employee_name') or '—'} on {d}: photo reads {_usd(ocr_cash)} but "
                       f"{_usd(declared_cash)} was entered (off by {_usd(diff)}). "
                       f"{_pos_term(client, org_id)} cash: {_usd((b2b or {}).get('cash'))}.")
            try:
                await _notify_envelope_mismatch(client, org_id, summary)
            except Exception:
                pass

    # Rep-facing recon: reveals NOTHING — a mismatch (auto-accepted or a non-blocking over/under) just
    # says the report doesn't match and is going to management review. NO amount, direction, or count.
    rep_flags = []
    mismatch = auto_accepted or dirs.get("cash") not in (None, "ok") or dirs.get("credit") not in (None, "ok")
    if mismatch:
        rep_flags.append(_REP_MISMATCH_REVIEW)
    recon = {"status": ("auto_accepted" if auto_accepted else gate["status"]),
             "flags": rep_flags, "auto_accepted": auto_accepted, "attempts": attempt_no}
    if ocr_mismatch:
        recon["envelope_mismatch"] = ocr_mismatch
        recon["flags"] = rep_flags + [f"Envelope photo reads {_usd(ocr_mismatch['ocr_cash'])} vs {_usd(declared_cash)} entered"]
    return {**saved, "accepted": True, "recon": recon, "envelope_url": _signed_envelope(saved.get("envelope_picture")),
            "expense_lines": inserted_expense_lines}


@router.get("/resume")
def closing_resume(store_code: str = None, employee_name: str = None, close_date: str = None,
                   authorization: str = Header(default=""), org_id: str = ORG_ID):
    """WHAT THE REP ALREADY TYPED for a store-day that has no closing yet (index §29.12).

    The submit form calls this on open so a rep sent back to recount comes back to a filled-in form
    instead of a blank one. Abid stopped at try two of three on 2026-10-01; retyping the accessory
    sale, the counts, the remarks and the photo for a third attempt is a reason to stop, and the
    owner's instruction was that the entry must not be lost.

    WHAT THIS DELIBERATELY DOES NOT RETURN. The close gate tells a rep the DIRECTION of a mismatch
    and never the amount — not the POS figure, not the variance, not the attempt count (see
    `_REP_MISMATCH_RETRY` and `_log_attempt`'s docstring: "the rep never sees the amounts"). This
    endpoint is rep-facing, so it answers with the rep's OWN numbers only. `unfinished_day.variance`
    is never called here, and `harness_closing_unfinished_day.py` §H fails the build if the POS or
    variance keys ever appear in this response.
    """
    d = _date(close_date) or _biz_today_iso()
    if not (store_code and (employee_name or "").strip()):
        return {"state": _unfinished.NOT_STARTED, "resume": {}, "tries": 0}
    client = sb()
    # WHOSE closing this is (index §CORE-72). The name arrives in the QUERY STRING, so without this
    # the answer was "whoever you typed": the access probe read a colleague's state, and a colleague
    # mid-correction would have handed back their typed accessory sale, counts, remarks and envelope
    # photo. ONE answer, the submit's own (`_closer_gate` below asks the same `_closer_verdict`), so
    # a district manager picking an employee on this screen still resumes that employee's entry.
    _require_own_person(client, org_id, authorization, employee_name)
    # Matched on the RESOLVED store, not the raw code the form sent (index §29.12). The two tables
    # can spell one store differently, and filtering each on the SENT spelling makes the pair
    # disagree: the tries match and the closing does not, so a day that is CLOSED would be offered
    # back to the rep to resume. Narrowed in the query by org/date/name — a single rep-day — and the
    # store matched in Python through the one key.
    _skey = _store_key_resolver(client, org_id)
    _want = _unfinished.store_key(_skey, store_code)
    _name = (employee_name or "").strip()

    def _mine(rows):
        return [r for r in (rows or [])
                if _unfinished.store_key(_skey, r.get("store_code")) == _want]
    try:
        closing = _mine((client.schema("commcalc").table("daily_closing").select("id,store_code")
                         .eq("org_id", org_id).eq("close_date", d)
                         .ilike("employee_name", _name).execute().data) or [])
    except Exception:
        closing = []
    try:
        atts = _mine((client.schema("commcalc").table("closing_attempt").select("*")
                      .eq("org_id", org_id).eq("close_date", d)
                      .ilike("employee_name", _name).execute().data) or [])
    except Exception:
        atts = []
    state = _unfinished.state_for(closing[0] if closing else None, atts)
    if state != _unfinished.AWAITING_CORRECTION:
        # Nothing to resume: either the day is closed, nobody tried, or every try was turned away
        # before the gate (a turned-away submit never reached the money, so there is nothing of the
        # rep's to hand back).
        return {"state": state, "resume": {}, "tries": 0}
    last = _unfinished.latest_try(atts)
    return {"state": state, "resume": _unfinished.resume_entry(last),
            "tries": len([a for a in atts if _unfinished.is_real_try(a)]),
            "last_try_at": last.get("created_at")}


@router.get("/pos-billpay")
def closing_pos_billpay(store_code: str = "", close_date: str = "",
                        authorization: str = Header(default=""), org_id: str = ORG_ID):
    """WHAT THE POS SAYS this store-day's BILL-PAY CASH was — so the rep stops retyping a reading.

    OWNER REPORT 2026-12-09 (store 559, 2026-11-09: $422 declared against $342.37 on the POS screen).
    A closing asks the rep for two different KINDS of fact and the form treats them the same:

      · `t_cash` is a COUNT. Only a human can make it, by counting the envelope.
      · `epay_on_cash` is a READING of how much of that cash was rung as a bill payment. Only the
        POS can make it. A rep typing it is copying a screen, or guessing.

    This endpoint hands back the reading, and NOTHING ELSE. It is DEREFERENCED from the one home —
    `_sales_billpay_for_days` over the tenant's OWN declared bill-pay classification, folded by
    `commcalc.metric_recon.pos_billpay_cash` (which adds the customer service-fee cash leg) — so the
    form, the derived closing and `/closing/epay-recon` cannot end up quoting three different figures.

    WHAT THIS DELIBERATELY DOES NOT RETURN, and why the distinction is not a loophole in the close
    gate. The gate tells a rep only the DIRECTION of a cash mismatch and never the amount, so a rep
    cannot back-fit a count to the POS (`_REP_MISMATCH_RETRY`, `/closing/resume`'s docstring). That
    protects a COUNT. There is nothing to back-fit here: a reading has no second opinion, which is
    the whole reason retyping it is the defect. So this answers the bill-pay legs and never a tender
    figure, a day total, an expected cash amount or a variance — `harness_closing_pos_billpay.py` §L
    fails the build if a tender or variance key ever appears in this response.

    ABSENCE IS NOT ZERO: `billpay_cash` is None when the declared home has nothing for this
    store-day (the feed has not landed yet, which at closing time is ordinary), and the form then
    asks the rep rather than pre-filling a $0.00 they would accept without looking.
    """
    require_org(org_id)
    d = _date(close_date) or _biz_today_iso()
    code = (store_code or "").strip()
    if not code:
        return {"store_code": None, "close_date": d, "basis": "none", "billpay_cash": None,
                "source": "none"}
    client = sb()
    # A rep may only ask about a store inside their own span, exactly as every other store-scoped
    # read in this module does (`scope_keyset` / `in_keyset`).
    from app.modules.storeops.router import scope_keyset, in_keyset
    ks = scope_keyset(authorization, org_id)
    if ks is not None and not in_keyset(ks, code, None):
        raise HTTPException(403, "that store is not in your span")
    try:
        slots, source, ckey = _sales_billpay_for_days(client, org_id, [d])
        from app.modules.commcalc import metric_recon as _mr_bp
        cash = _mr_bp.pos_billpay_cash(slots.get((ckey(code), d)))
    except Exception:
        cash, source = None, "none"
    return {"store_code": code, "close_date": d,
            "billpay_cash": cash,
            "basis": ("feed" if cash is not None else "none"),
            "source": source}


@router.patch("/row/{row_id}")
def update_row(row_id: str, updates: dict, org_id: str = ORG_ID):
    allowed = ("store_cash", "store_cc", "epay_cash", "epay_cc", "acc_sale", "other_account",
               "upgrade_count", "new_line_count", "postpaid_count", "remarks", "employee_name",
               "store_name", "envelope_picture")
    body = {}
    for k in allowed:
        if k in updates:
            if k.endswith("_count"):
                body[k] = _int(updates[k])
            elif k in ("store_cash", "store_cc", "epay_cash", "epay_cc", "acc_sale", "other_account"):
                body[k] = _money(updates[k])
            else:
                body[k] = updates[k]
    body["updated_at"] = _now()
    r = (sb().schema("commcalc").table("daily_closing").update(body)
         .eq("id", row_id).eq("org_id", org_id).execute())
    return r.data[0] if r.data else body


@router.delete("/row/{row_id}")
def delete_row(row_id: str, org_id: str = ORG_ID):
    sb().schema("commcalc").table("daily_closing").delete().eq("id", row_id).eq("org_id", org_id).execute()
    return {"deleted": row_id}


class ReleaseClosingRowIn(LaxModel):
    released: Any = True
    released_by: Any = None
    note: Any = None


@router.post("/row/{row_id}/release")
def release_closing_row(row_id: str, payload: ReleaseClosingRowIn = None, authorization: str = Header(default=""), org_id: str = ORG_ID):
    """MANAGEMENT OVERRIDE (mig 502): unlock a submitted daily_closing row for exactly ONE corrected
    resubmit. Gated to the same management-review permission as /closing/attempts (DMs excluded) — a
    DM cannot self-release a duplicate. Body: {released: bool (default true), released_by?, note?}.
    Toggling released=false re-locks a row without requiring a resubmit (undo a mistaken release).
    Never deletes/merges rows — the next POST /closing/row for that store+employee+day UPDATES this
    exact row (see create_row); releasing never creates a second row."""
    require_org(org_id)
    client = sb()
    if not _can_mgmt_review(_caller_perms(client, authorization)):
        raise HTTPException(403, "Releasing a closing is permission-restricted (not available to DMs).")
    payload = payload or ReleaseClosingRowIn()
    released = bool(payload.released)
    by = _acting.audited_actor_label(server_label="management", claimed=payload.released_by)
    upd = ({"released_at": _now(), "released_by": by, "release_note": (payload.note or "").strip() or None}
           if released else {"released_at": None, "released_by": None, "release_note": None})
    try:
        r = (client.schema("commcalc").table("daily_closing").update(upd)
             .eq("org_id", org_id).eq("id", row_id).execute())
    except Exception:
        raise HTTPException(400, "run migration 502 first (commcalc.daily_closing release columns)")
    if not r.data:
        raise HTTPException(404, "row not found")
    return {"ok": True, "row_id": row_id, "released": released, **upd}


# ── Re-file a closing against the right store (owner 2026-10-13, index §29.14) ──────────────────
class RefileClosingRowIn(LaxModel):
    store_code: Any = None
    sfid: Any = None
    note: Any = None
    refiled_by: Any = None
    dry_run: Any = False


def _refile_satellite(client, org_id: str, table: str, spec: dict, *, store_code, close_date,
                      employee_name, closing_row_id, columns: str = "id"):
    """Read ONE registered satellite's rows for a store-day, the way its own key says to. Returns
    `(rows, unreadable)` — a failed read is reported as unreadable rather than as "no rows", because
    `closing_refile.plan` refuses a move it cannot prove safe (a table whose migration is not applied
    yet reads as unreadable, and that is the correct answer, not an empty set)."""
    schema, tname = table.split(".", 1)
    try:
        q = client.schema(schema).table(tname).select(columns).eq("org_id", org_id)
        match = spec.get("match")
        if match == _refile.MATCH_ROW_ID:
            q = q.eq("closing_row_id", closing_row_id)
        else:
            q = q.eq("close_date", close_date).eq("store_code", store_code)
            if match == _refile.MATCH_STORE_DAY_REP and (employee_name or "").strip():
                q = q.ilike("employee_name", (employee_name or "").strip())
        return (q.limit(5000).execute().data or []), False
    except Exception:
        return [], True


@router.post("/row/{row_id}/refile")
def refile_closing_row(row_id: str, payload: RefileClosingRowIn = None,
                       authorization: str = Header(default=""), org_id: str = ORG_ID):
    """MOVE A CLOSING TO THE STORE IT BELONGS TO — with everything keyed to it (index §29.14).

    OWNER, 2026-10-13: *"also the manager should be able to go in and move the wrong closing tor trh
    cioreect store"*. Before this, a rep who picked the wrong store could only be repaired by
    hand-written SQL, and that SQL moved `daily_closing` alone while thirteen other tables kept the
    old store — a half-moved store-day, which is worse than an unmoved one.

    WHAT MOVES, WHAT STAYS AND WHAT BLOCKS IS NOT DECIDED HERE. `closing/closing_refile` is the one
    home for it, and `harness_closing_refile.py` re-derives the table list from the migrations and
    fails the build if a (close_date, store_code) table is not classified. This endpoint reads the
    rows, asks for the plan, and applies it — or applies NOTHING and returns every reason why.

    REFUSES (409, nothing changed) when: the destination store-day is already closed (dereferencing
    `closing/closing_grain` — the same question `create_row` asks, so a manager cannot create the very
    duplicate PR #458 stops); money has already been settled against the store-day (a bank deposit, a
    deposit adjustment, a management review decision); a one-per-store-day satellite already exists at
    the destination for this person; or any registered table could not be read.

    `dry_run: true` returns the identical plan WITHOUT writing, which is what the screen shows the
    manager before they confirm. Gated to the same management-review permission as
    POST /row/{id}/release (DMs excluded)."""
    require_org(org_id)
    client = sb()
    if not _can_mgmt_review(_caller_perms(client, authorization)):
        raise HTTPException(403, "Re-filing a closing is permission-restricted (not available to DMs).")
    payload = payload or RefileClosingRowIn()
    dry = bool(payload.dry_run)

    got = (client.schema("commcalc").table("daily_closing")
           .select("id,store_code,store_address,store_name,sfid,employee_name,close_date,period,"
                   "released_at,t_cash,t_credit,envelope_picture")
           .eq("org_id", org_id).eq("id", row_id).limit(1).execute().data) or []
    if not got:
        raise HTTPException(404, "That closing could not be found.")
    subject = got[0]
    day = str(subject.get("close_date") or "")

    # ── The destination, resolved through the SAME roster `create_row` resolves a submit through, so
    #    a re-filed row carries the same store identity a correctly filed one would (store_code,
    #    canonical address and salesforce id) rather than a bare code typed on a screen.
    want_code = str(payload.store_code or "").strip()
    want_sfid = str(payload.sfid or "").strip()
    destination = {"store_code": want_code, "sfid": want_sfid}
    try:
        sm = (client.schema("commcalc").table("store_mapping")
              .select("salesforce_id,store_code,store_address").eq("org_id", org_id)
              .limit(20000).execute().data) or []
    except Exception:
        sm = []
    hit = {}
    if want_sfid:
        hit = next((r for r in sm if str(r.get("salesforce_id") or "").strip() == want_sfid), {})
    if not hit and want_code:
        hit = next((r for r in sm if str(r.get("store_code") or "").strip().lower() == want_code.lower()), {})
    if hit:
        destination = {"store_code": (hit.get("store_code") or want_code).strip(),
                       "store_address": hit.get("store_address"),
                       "store_name": hit.get("store_address"),
                       "sfid": (hit.get("salesforce_id") or want_sfid).strip() or None}

    dest_code = destination.get("store_code") or ""
    grain = _closing_grain(client, org_id, dest_code) if dest_code else _grain_src.HOUSE_DEFAULT
    dest_closings = []
    if dest_code:
        try:
            dest_closings = (client.schema("commcalc").table("daily_closing")
                             .select("id,employee_name,released_at,submitted_at")
                             .eq("org_id", org_id).eq("close_date", day).eq("store_code", dest_code)
                             .limit(500).execute().data) or []
        except Exception:
            dest_closings = []

    # ── Every registered satellite, counted at the SOURCE and (where the table takes one row per
    #    store-day per person) at the DESTINATION, so a clash is refused before anything is written.
    sats, rows_by_table = {}, {}
    for table, spec in _refile.TABLES.items():
        if spec["disposition"] == _refile.SUBJECT or not spec.get("match"):
            continue
        rows, bad = _refile_satellite(client, org_id, table, spec, store_code=subject.get("store_code"),
                                      close_date=day, employee_name=subject.get("employee_name"),
                                      closing_row_id=row_id)
        rows_by_table[table] = rows
        entry = {"count": len(rows), "unreadable": bad}
        if spec.get("destination_unique") and dest_code:
            drows, dbad = _refile_satellite(client, org_id, table, spec, store_code=dest_code,
                                            close_date=day, employee_name=subject.get("employee_name"),
                                            closing_row_id=None)
            entry["destination_conflicts"] = len(drows)
            entry["unreadable"] = bool(bad or dbad)
        sats[table] = entry

    plan = _refile.plan(subject=subject, destination=destination, grain=grain,
                        destination_closings=dest_closings, satellites=sats)
    plan["row_id"] = row_id
    plan["employee_name"] = subject.get("employee_name")
    plan["dry_run"] = dry
    if not plan["ok"]:
        raise HTTPException(409, {"error": "refile_refused", "refusals": plan["refusals"],
                                  "plan": plan})
    if dry:
        return plan

    by = str(payload.refiled_by or "").strip() or "management"
    note = str(payload.note or "").strip() or None
    # The satellites FIRST. If one of them fails the closing has not moved yet, so the store-day is
    # still whole and the manager can retry — the other order would leave a moved closing with its
    # cash pickup behind it.
    moved = []
    for mv in plan["moves"]:
        table, spec = mv["table"], _refile.TABLES[mv["table"]]
        schema, tname = table.split(".", 1)
        patch = {c: _refile.store_patch(destination).get(c) for c in spec["store_columns"]}
        ids = [r.get("id") for r in rows_by_table.get(table, []) if r.get("id")]
        if not ids:
            continue
        try:
            (client.schema(schema).table(tname).update(patch)
             .eq("org_id", org_id).in_("id", ids).execute())
            moved.append({"table": table, "rows": len(ids)})
        except Exception as e:
            raise HTTPException(500, f"{table} could not be moved ({str(e)[:200]}). The closing "
                                     f"itself has NOT been moved; nothing is half-done.")

    patch = dict(plan["closing_patch"])
    # The dedup key is RECOMPOSED at the destination's grain by its one home — never spelled here —
    # so the mig-502 unique index protects the new store-day exactly as it protects a fresh submit.
    nk = _dedup.for_row(org_id, patch.get("store_code"), subject.get("employee_name"), day, grain=grain)
    patch["dedup_key"] = nk or None
    patch.update({"refiled_from_store_code": subject.get("store_code"), "refiled_at": _now(),
                  "refiled_by": by, "refile_note": note})
    try:
        r = (client.schema("commcalc").table("daily_closing").update(patch)
             .eq("org_id", org_id).eq("id", row_id).execute())
    except Exception as e:
        # The audit columns are migration 1081. Without them the move still happens, and the response
        # says the trail is missing rather than silently dropping it.
        for k in ("refiled_from_store_code", "refiled_at", "refiled_by", "refile_note"):
            patch.pop(k, None)
        # The hint goes under `note` — a MESSAGE key — so the setup-notice boundary replaces it with
        # the one customer sentence for a tenant and shows the detail only to the platform team
        # (§19.36). A technical hint under a data key is never read by the boundary and would reach
        # a manager raw; harness_carrier_vocab_guard.py fails the build on exactly that.
        plan["audit_columns_missing"] = True
        plan["note"] = "run migration 1081 to record who re-filed this closing"
        try:
            r = (client.schema("commcalc").table("daily_closing").update(patch)
                 .eq("org_id", org_id).eq("id", row_id).execute())
        except Exception:
            raise HTTPException(500, f"The closing could not be moved ({str(e)[:200]}).")
    if not r.data:
        raise HTTPException(404, "row not found")
    plan["moved"] = moved
    plan["row"] = r.data[0]
    return plan


@router.get("/duplicates")
def closing_duplicates(period: str = None, date: str = None, store: str = None,
                       authorization: str = Header(default=""), org_id: str = ORG_ID):
    """READ-ONLY report of suspected duplicate daily_closing submissions — 2+ rows sharing the same
    (org, store, employee, close_date), the exact fingerprint of the double-submit bug mig 502 fixes.
    NEVER auto-deletes or auto-merges; the owner/management reviews each group and uses
    POST /row/{id}/release + a corrected resubmit (or DELETE /row/{id} for a true throwaway dupe) to
    resolve. Gated the same as /closing/attempts (management only, DMs excluded)."""
    require_org(org_id)
    client = sb()
    if not _can_mgmt_review(_caller_perms(client, authorization)):
        raise HTTPException(403, "The duplicates report is permission-restricted (not available to DMs).")
    q = (client.schema("commcalc").table("daily_closing")
         .select("id,store_code,store_address,store_name,employee_name,close_date,submitted_at,"
                 "t_cash,t_credit,store_cash,store_cc,released_at,released_by,source"))
    q = q.eq("org_id", org_id)
    if period:
        q = q.eq("period", period)
    if date:
        q = q.eq("close_date", _date(date) or date)
    if store:
        q = q.eq("store_code", store)
    rows = q.limit(50000).execute().data or []
    # retail-ops-26 (cross-endpoint audit, PACKAGE C): gated the same as every other report endpoint in
    # this package, even though this one is already permission-restricted to management (never a plain
    # DM) -- an explicit per-role `pages["/closing/management"]` grant (see `_can_mgmt_review`) can still
    # let a market/store-scope role through without their scope being "all", so the keyset boundary
    # still matters here.
    from app.modules.storeops.router import scope_keyset, in_keyset
    ks = scope_keyset(authorization, org_id)
    if ks is not None:
        rows = [r for r in rows if in_keyset(ks, r.get("store_code"), r.get("store_address"))]
    groups = {}
    for r in rows:
        k = (r.get("store_code") or "", (r.get("employee_name") or "").strip().lower(), str(r.get("close_date") or ""))
        groups.setdefault(k, []).append(r)
    out = []
    for (code, emp_key, d), rs in groups.items():
        if len(rs) < 2:
            continue
        rs.sort(key=lambda x: str(x.get("submitted_at") or ""))
        out.append({
            "store_code": code or None, "store_address": rs[0].get("store_address") or rs[0].get("store_name"),
            "employee_name": rs[0].get("employee_name"), "close_date": d, "row_count": len(rs),
            "any_released": any(r.get("released_at") for r in rs),
            "rows": [{"id": r.get("id"), "submitted_at": r.get("submitted_at"),
                      "cash": _f(r.get("t_cash")) or _f(r.get("store_cash")),
                      "credit": _f(r.get("t_credit")) or _f(r.get("store_cc")),
                      "source": r.get("source"), "released_at": r.get("released_at"),
                      "released_by": r.get("released_by")} for r in rs],
        })
    out.sort(key=lambda g: (g["close_date"] or "", g["store_address"] or ""), reverse=True)
    return {"period": period, "date": date, "groups": out, "total_groups": len(out),
            "total_duplicate_rows": sum(g["row_count"] for g in out)}


# ── Management review (permission-gated, DMs excluded): the 3-try close-attempt log ──────────────
@router.get("/attempts")
def closing_attempts(period: str = None, date: str = None, store: str = None,
                     stores: str = "", markets: str = None, employees: str = "",
                     only_review: bool = False,
                     authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Every value a rep entered before a close was accepted, grouped by (date, store, rep), WITH the
    true B2B variance the rep never saw. Restricted to management (super-admin / company-wide scope /
    explicit /closing/management grant) — a DM cannot see it. only_review=true → just the groups that
    took >1 try or were auto-accepted (the ones worth reviewing).

    THE STANDARD FILTERS (owner 2026-09-26: *"i cannt pick one stroe or one market whicle doing cash
    recon"*). This endpoint took a SINGULAR `store=` and no market at all, so the daily-closing
    dashboard could narrow to exactly one store and could not ask a market question — and the screen
    had no picker to ask with. It now takes all three, resolved through the SAME three resolvers every
    other closing surface uses (`_resolve_market_filter` / `_resolve_store_filter` /
    `_resolve_employee_filter`), so there is no fourth spelling of "which stores".

    Purely ADDITIVE: the singular `store=` still works (an existing link or bookmark is unaffected),
    blank means NO filter rather than an empty set that drops everything, and a row whose store has no
    resolvable market is only hidden by an explicit market pick — never silently, which is the
    silent-drop trap `_resolve_store_filter` already documents."""
    require_org(org_id)
    client = sb()
    if not _can_mgmt_review(_caller_perms(client, authorization)):
        raise HTTPException(403, "Management review is permission-restricted (not available to DMs).")
    q = client.schema("commcalc").table("closing_attempt").select("*").eq("org_id", org_id)
    if period:
        q = q.eq("period", period)
    if date:
        q = q.eq("close_date", _date(date) or date)
    if store:
        q = q.eq("store_code", store)
    rows = q.limit(50000).execute().data or []
    # The three standard filters, applied AFTER the fetch because market lives on the store roster
    # rather than on the attempt row. Market is resolved through the canonical union overlay, so a
    # store whose market is spelled only in commcalc.store_mapping still answers a market pick
    # (the 2026-09-03 "1115 Liberty Ave … fix once for all" rule).
    store_set = _resolve_store_filter(stores)
    market_set = _resolve_market_filter(None, markets)   # CSV goes through the multi-select param
    emp_set = _resolve_employee_filter(employees)
    rep_options = []
    if store_set or market_set or emp_set:
        mkt_by_code = {}
        if market_set:
            try:
                roster = (client.schema("storeops").table("stores")
                          .select("store_code,address,market").eq("org_id", org_id)
                          .limit(5000).execute().data) or []
                roster = _overlay_canonical_market(client, org_id, roster)
                mkt_by_code = {str(x.get("store_code") or "").upper():
                               (x.get("market") or "").strip() for x in roster}
            except Exception:
                # The roster is unavailable: a market pick we CANNOT honour must not silently drop
                # every row. Leave the market filter unapplied and say so in the payload.
                market_set = None
        def _keep(r):
            code = str(r.get("store_code") or "").strip()
            if store_set and code.upper() not in store_set:
                return False
            if market_set:
                mk = mkt_by_code.get(code.upper(), "")
                if mk and mk.casefold() not in market_set:
                    return False
                if not mk and "(no market)" not in market_set:
                    return False
            return True
        rows = [r for r in rows if _keep(r)]
    # The employee PICKER's options come from the rows the store/market filters left — so the list
    # narrows with market and store, but NOT with the employee pick itself. Computing it after that
    # pick would shrink the dropdown to the one person already chosen, leaving no way to change it.
    rep_options = sorted({(r.get("employee_name") or "").strip() for r in rows} - {""})
    if emp_set:   # noqa: E129
        rows = [r for r in rows
                if (r.get("employee_name") or "").strip().casefold() in emp_set]
    # retail-ops-26 (cross-endpoint audit, PACKAGE C): same gate as /closing/duplicates just above -- an
    # explicit per-role `pages["/closing/management"]` grant can let a market/store-scope role reach this
    # endpoint without company-wide scope, so the keyset boundary still applies.
    from app.modules.storeops.router import scope_keyset, in_keyset
    ks = scope_keyset(authorization, org_id)
    if ks is not None:
        rows = [r for r in rows if in_keyset(ks, r.get("store_code"), r.get("store_address"))]
    groups = {}
    for r in rows:
        k = (r.get("close_date"), r.get("store_code"), r.get("employee_name"))
        groups.setdefault(k, []).append(r)

    # Match each group to its daily_closing row (mig 502 release/dedup state), so Management Review can
    # RELEASE a row for correction right from this list — without a separate lookup. Best-effort: if
    # mig 502 hasn't run, released_at/correction_count just come back null and the release button on the
    # frontend degrades to "not available yet".
    dc_by_key = {}
    try:
        dcq = client.schema("commcalc").table("daily_closing").select(
            "id,close_date,store_code,employee_name,released_at,released_by,correction_count").eq("org_id", org_id)
        if period:
            dcq = dcq.eq("period", period)
        if date:
            dcq = dcq.eq("close_date", _date(date) or date)
        if store:
            dcq = dcq.eq("store_code", store)
        for dcr in (dcq.limit(50000).execute().data or []):
            dk = (dcr.get("close_date"), dcr.get("store_code"), dcr.get("employee_name"))
            dc_by_key[dk] = dcr   # last one wins if duplicates exist — the report/duplicates endpoint is
                                  # the tool for reviewing a duplicate group in full
    except Exception:
        pass

    out = []
    for (dt, sc, emp), tries in groups.items():
        tries.sort(key=lambda x: (x.get("attempt_no") or 0, str(x.get("created_at") or "")))
        # `submit_refusal.is_real_try` is the ONE rule for what counts as a try (index §29.11): a
        # refused submit stored no closing, so counting it as a recount would read as a rep who
        # recounted three times when their photo failed three times. Refusals are reported in their
        # own right instead — and a store-day whose ONLY events are refusals is exactly what
        # management needs to see, so it always qualifies for review.
        real = [t for t in tries if _refusal.is_real_try(t)]
        refusals = [t for t in tries if not _refusal.is_real_try(t)]
        last = (real or tries)[-1]
        auto = any(t.get("auto_accepted") for t in real)
        if only_review and not (len(real) > 1 or auto or refusals):
            continue
        dc = dc_by_key.get((dt, sc, emp)) or {}
        out.append({
            "close_date": dt, "store_code": sc, "store_address": last.get("store_address"),
            "employee_name": emp, "attempts": len(real), "auto_accepted": auto,
            # Refused submits for this (date, store, rep): how many, and the reason of the latest.
            "refusals": len(refusals),
            "last_refusal_code": (refusals[-1].get("refusal_code") if refusals else None),
            "last_refusal_detail": (refusals[-1].get("refusal_detail") if refusals else None),
            "last_refused_at": (refusals[-1].get("created_at") if refusals else None),
            "final_dir": {"cash": last.get("cash_dir"), "credit": last.get("credit_dir")},
            "b2b": {"cash": last.get("b2b_cash"), "credit": last.get("b2b_credit")},
            "row_id": dc.get("id"), "released_at": dc.get("released_at"),
            "released_by": dc.get("released_by"), "correction_count": dc.get("correction_count") or 0,
            "tries": [{"attempt_no": t.get("attempt_no"), "entered_cash": t.get("entered_cash"),
                       "entered_credit": t.get("entered_credit"), "cash_dir": t.get("cash_dir"),
                       "credit_dir": t.get("credit_dir"), "blocked": t.get("blocked"),
                       "accepted": t.get("accepted"), "auto_accepted": t.get("auto_accepted"),
                       "t_cash": t.get("t_cash"), "t_credit": t.get("t_credit"), "t_ext_cc": t.get("t_ext_cc"),
                       "t_gift": t.get("t_gift"), "t_store_acct": t.get("t_store_acct"), "t_zelle": t.get("t_zelle"),
                       "t_acima": t.get("t_acima"),
                       # A REFUSED submit (index §29.11) — the closing was never stored and this says
                       # why. Pre-migration-1037 rows carry no refusal columns and read as real tries,
                       # which is exactly what they were.
                       "refused": bool(t.get("refused")), "refusal_code": t.get("refusal_code"),
                       "refusal_detail": t.get("refusal_detail"),
                       "created_at": t.get("created_at")} for t in tries],
        })
    out.sort(key=lambda x: (x["close_date"] or "", x["store_address"] or ""), reverse=True)
    return {"groups": out, "total": len(out), "rep_options": rep_options,
            # ── WHERE EACH ATTEMPT COUNT CAME FROM (§CORE-17) ─────────────────────────────────────
            # One panel per group, keyed EXACTLY as the screen keys its rows. A try names the attempt
            # row it is; only the try the gate ACCEPTED names the closing row that stands, and a
            # turned-away submit is shown and never counted — it stored no closing, so counting it
            # would read as a recount. See `closing/attempts_drilldown.py`.
            "drilldown_by_group": _attempts_drilldown.group_drilldowns(out),
            # Echo what was actually applied, and say plainly when a market pick could NOT be (roster
            # unavailable) rather than returning a silently unfiltered list that looks filtered.
            "filters": {"stores": sorted(store_set) if store_set else None,
                        "markets": sorted(market_set) if market_set else None,
                        "employees": sorted(emp_set) if emp_set else None},
            "market_filter_skipped": bool(markets) and not market_set}


# ── 3-way tender recon: DAILY CLOSING vs POS X-REPORT vs SALES TRANSACTIONS, per store, per tender ──
def _sales_tenders_by_store(client, org_id: str, date: str, tresolve=None, keys=None,
                             unmapped_out: dict = None) -> dict:
    """The day's sales-transaction $ bucketed per tender, per store_code (from the same unified B2B
    source the money recon uses). Sums ext_price per tender — merchandise by tender, so it tracks the
    X-report's tender split (which also includes tax, hence small deltas are expected). `tresolve`/`keys`
    let the caller pass a tenant-configured tender resolver + axis; default = the hardcoded
    _canon_tender + CANON_TENDERS, so behaviour is unchanged when a tenant hasn't opted in.

    `unmapped_out`, if given, is a dict this function POPULATES (per store_code: {"amount", "labels"})
    with sales rows whose tender resolved to nothing bucketable — either no resolver match at all, OR a
    truthy tender_key an explicit tenant map rule returned that isn't actually on this tenant's active
    axis (2026-07-28 Gate-1 N1/N2: a map rule's `tender_key` is never validated against `closing_tender_
    def` at save time, so a deactivated/typo'd def leaves a rule pointing at a dead key — previously that
    silently dropped the dollars with NO signal, the exact bug class this whole package exists to fix).
    Mirrors the X-report leg's `xrep_unmapped` treatment. OPTIONAL/backward-compatible: omitting it (any
    other/future caller) is BYTE-IDENTICAL to before this fix — an unmapped row is just not tallied into
    `out`, same as today."""
    addr = _addr_resolver(client, org_id)
    tresolve = tresolve or _canon_tender
    keys = keys or CANON_TENDERS
    rows = _b2b_sales_rows(client, org_id, date, "store,tender_type,ext_price,voided,trans_type")
    out = {}
    for r in rows:
        if str(r.get("voided") or "").strip().lower() in ("true", "yes", "1", "voided", "void"):
            continue
        if str(r.get("trans_type") or "").strip() == "Return":
            continue
        code = addr(r.get("store")) or (r.get("store") or "?")
        amt = _f(r.get("ext_price"))
        canon = tresolve(r.get("tender_type"))
        if canon and canon in keys:
            agg = out.setdefault(code, {t: 0.0 for t in keys})
            agg[canon] += amt
        elif unmapped_out is not None:
            u = unmapped_out.setdefault(code, {"amount": 0.0, "labels": set()})
            u["amount"] += amt
            lbl = str(r.get("tender_type") or "").strip()
            if lbl:
                u["labels"].add(lbl)
    return out


@router.get("/tender-recon-3way")
def tender_recon_3way(date: str = "", date_from: str = "", date_to: str = "", store: str = None,
                       authorization: str = Header(default=""), org_id: str = ORG_ID):
    """The SAME tenders captured three independent ways, per store — (1) DAILY CLOSING (what the rep
    entered), (2) POS X-REPORT (pos_tender_summary), (3) SALES TRANSACTIONS (raw_sales / feed), plus a
    4th BANK DEPOSIT leg. All bucketed to cash / credit / external CC / gift card / store account /
    zelle. The X-report is generated from the sales transactions, so those two should agree; the
    closing is the human cross-check.

    `date=YYYY-MM-DD` — the historical single-day call, response shape UNCHANGED (retail-ops-22, OWNER
    DIRECTIVE 2026-08-03 backward-compat requirement: existing callers must see the exact same shape).
    OR `date_from`/`date_to` for an ADDITIVE date-RANGE mode (owner: "3-Way Tender Recon should also
    have our standard filters with date range") — returns one day-block per calendar date (bounded to
    _TENDER_3WAY_MAX_RANGE_DATES, most-recent-first when capped — mirrors /closing/summary's range
    mode), NOT a single days-summed total: netting variances across days/stores can hide offsetting
    errors (a +$50 day and a -$50 day summing to a clean-looking $0), so the caller gets the individual
    per-store-per-day rows and does its own (client-side, filter-aware) aggregation on top."""
    require_org(org_id)
    client = sb()
    # Tenant tender config (mig 111) + store roster + deposit config — date-INDEPENDENT, loaded ONCE
    # per request (perf pattern from _closing_summary_org_ctx / retail-ops-16) whether this call is a
    # single day or a multi-day range, instead of re-querying them once per date in the range loop.
    from .tender_config import load_tender_config, tender_axis, make_resolver
    _defs, _maps = load_tender_config(client, org_id)
    keys, tlabel, _rclass, _intotal = tender_axis(_defs, CANON_TENDERS, CANON_TENDER_LABEL)
    resolve_x = make_resolver(_maps, "x_report", _canon_tender, keys)
    resolve_s = make_resolver(_maps, "sales", _canon_tender, keys)
    resolve_addr = _addr_resolver(client, org_id)
    sm = (client.schema("commcalc").table("store_mapping").select("store_code,store_address")
          .eq("org_id", org_id).execute().data) or []
    # THE CODE MAP, DEREFERENCED (2026-11-11). This was a `{code: address}` comprehension keyed on
    # the code exactly as a feed typed it — a second copy of a question
    # `account.store_identity.build_code_index` answers, and the shape of the defect that made a P&L
    # salary line read $1,928.85 (harness_store_code_case.py). `build_code_index` is a dict for every
    # reader below; its `get` / `in` fold case, accents and spacing, so a store that spells its code
    # `CICERO` where the org declared `Cicero` is the SAME store here as it is everywhere else.
    # A drifted code is therefore a DECLARED code now, which means a scoped viewer SPAN-CHECKS it
    # instead of dropping it: nobody gains a store outside their span, and a real store stops
    # vanishing from a DM's recon over a capital letter.
    name_by_code = _store_identity.build_code_index(sm)
    resolved_codes = name_by_code          # membership asks the folded map, not a frozen key set
    dep_cfg = _deposit_config(client, org_id)
    tenders_axis = [{"key": t, "label": tlabel.get(t, t)} for t in keys]

    # retail-ops-26 (OWNER BUG REPORT 2026-08-03, PACKAGE C: "3 way recon for dm shows all stores it
    # should only show the stores selected and assigned to the dm"): this endpoint had ZERO manager-span
    # keyset enforcement -- a DM saw the 3-way per-store blocks (closing/x_report/sales/bank-deposit) for
    # EVERY store in the org, and the frontend's client-side "selection totals" tile (derived from these
    # same rows) inherited the leak. Same fix class/precedent as closing_rollup (retail-ops-24, e94ed07):
    # resolve the keyset ONCE here, gate row admission in `_tender_recon_3way_day` (below) BEFORE
    # `stores_out`/the unmapped totals are built, so the per-store blocks AND anything the frontend
    # totals from them are computed over the identical, already-scoped row set -- never filtered
    # client-side. Byte-identical for an unscoped caller (`ks is None`).
    from app.modules.storeops.router import scope_keyset
    ks = scope_keyset(authorization, org_id)

    if date:
        d = _date(date)
        if not d:
            raise HTTPException(400, "valid date required (YYYY-MM-DD)")
        day = _tender_recon_3way_day(client, org_id, d, store, keys, tlabel, resolve_x, resolve_s,
                                      resolve_addr, name_by_code, resolved_codes, dep_cfg, ks=ks)
        # Exact original single-date response shape — same keys, same order.
        return {"date": day["date"], "tenders": tenders_axis, "stores": day["stores"],
                "sources_present": day["sources_present"], "x_report_ever": day["x_report_ever"],
                "x_report_unmapped_total": day["x_report_unmapped_total"],
                "sales_unmapped_total": day["sales_unmapped_total"], "note": day["note"]}

    if date_from or date_to:
        d_from = _date(date_from or date_to)
        d_to = _date(date_to or date_from)
        if not d_from or not d_to:
            raise HTTPException(400, "valid date_from/date_to required (YYYY-MM-DD)")
        all_dates = _date_range_list(d_from, d_to)
        range_capped = len(all_dates) > _TENDER_3WAY_MAX_RANGE_DATES
        dates = all_dates[-_TENDER_3WAY_MAX_RANGE_DATES:] if range_capped else all_dates
        days_out = [_tender_recon_3way_day(client, org_id, dd, store, keys, tlabel, resolve_x, resolve_s,
                                            resolve_addr, name_by_code, resolved_codes, dep_cfg, ks=ks)
                    for dd in dates]
        # §CORE-17.3d. The screen's "Selection totals" strip was eleven figures folded in TypeScript
        # over client-filtered rows with no way to the store-days behind them — the third instance of
        # that class. The fold is HERE now, once, over the flattened store-days; the screen narrows
        # these panels to its own selection and reads each tile off its narrowed panel.
        _flat = _three_way_drilldown.flat_rows(days_out)
        _totals = _three_way_drilldown.totals(_flat)
        return {"date_from": d_from, "date_to": d_to, "tenders": tenders_axis, "days": days_out,
                "dates_total": len(all_dates), "range_capped": range_capped,
                "store_days": _flat, "totals": _totals,
                "drilldown": _three_way_drilldown.drilldowns(
                    _flat, _totals, sales_tables=_lineage.SALES_DISPLAY_SOURCES)}

    raise HTTPException(400, "date or date_from/date_to required (YYYY-MM-DD)")


_TENDER_3WAY_MAX_RANGE_DATES = 14   # mirrors _SUMMARY_MAX_RANGE_DATES's bound + rationale — this
                                    # endpoint does similarly heavy per-day work (3 report legs + the
                                    # bank-deposit 4th leg), replayed once per date in range mode.


def _tender_recon_3way_day(client, org_id, d, store, keys, tlabel, resolve_x, resolve_s, resolve_addr,
                            name_by_code, resolved_codes, dep_cfg, ks=None):
    """One day's worth of the 3-way (+bank-deposit 4th leg) tender recon, per store — the exact
    original single-day body of tender_recon_3way, factored out (retail-ops-22) so a date-RANGE call
    can replay it once per date without re-loading the date-INDEPENDENT lookups (tender axis, store
    roster, deposit config — those are now the caller's job, passed in). Every line of actual recon
    logic below is byte-identical to the pre-retail-ops-22 route body; only the two now-hoisted lookups
    (`sm`/`name_by_code`/`resolved_codes` and `resolve = _addr_resolver(...)`) were removed from here
    since the caller already computed them once. Returns the per-day shape (minus the top-level
    `tenders` axis list, which the caller attaches once — it's date-independent)."""
    # (1) closing — rep t_* (+ custom tenders JSONB) per store_code. Resilient to columns not existing
    # yet (mig 104/111 not run): fall back so the recon never 500s on a not-yet-run migration.
    closing = {}
    def _closing_rows(cols):
        # No DB-level store_code filter here (2026-07-28 Gate-1 N3): `.eq("store_code", store)` never
        # matches a NULL store_code row, so it silently dropped an unresolved closing row the instant a
        # store filter was active — the same value-space bug already fixed for the x_report/sales legs.
        # Always fetch the full day; the store filter is applied POST-HOC below via the shared `_keep`
        # rule, uniformly with the other 3 legs (latent — the current frontend never sends `store=`).
        return (client.schema("commcalc").table("daily_closing").select(cols)
                .eq("org_id", org_id).eq("close_date", d).limit(50000).execute().data) or []
    try:
        _crows = _closing_rows("store_code,store_address,t_cash,t_credit,t_ext_cc,t_gift,t_store_acct,t_zelle,t_acima,tenders")
    except Exception:
        try:
            _crows = _closing_rows("store_code,store_address,t_cash,t_credit,t_ext_cc,t_gift,t_store_acct,t_zelle,t_acima")
        except Exception:
            _crows = _closing_rows("store_code,store_address,t_cash,t_credit,t_ext_cc,t_gift,t_store_acct,t_zelle")
    addr_by_code = {}
    for r in _crows:
        code = r.get("store_code") or "?"
        if r.get("store_address"):
            addr_by_code[code] = r.get("store_address")
        agg = closing.setdefault(code, {t: 0.0 for t in keys})
        for t in keys:
            agg[t] += _closing_amt(r, t)
    # DM verified-correction overlay (TKT-1030, owner 2026-08-20): overlay the DM's verified corrections
    # onto the CLOSING leg, so the 3-way reconciles the DM-corrected declared tenders against the
    # X-report / sales actuals (never overridden — those are the source of truth). Best-effort.
    try:
        _ov = _verified_overlay.build_overlay_map(client, org_id, [d])
        if _ov:
            for _code, _cagg in closing.items():
                _dm = _ov.get((_verified_overlay._norm(_code), str(d)[:10]))
                if _dm:
                    _verified_overlay.overlay_tender_legs(_cagg, _dm)
    except Exception:
        pass
    # (2) X-report — pos_tender_summary raw tender_type → tenant tender (fallback _canon_tender). A raw
    # label that resolves to NO tender (no tenant-map rule matched AND the hardcoded fallback either
    # doesn't recognize it or isn't on this tenant's axis) is NEVER dropped — its dollars land in
    # `xrep_unmapped` (surfaced in the response + UI below) instead of silently vanishing. This closes
    # the "3-way tender is not pulling in data from x-report" bug class: pos_tender_summary can hold rows
    # whose raw tender_type isn't in _canon_tender's substring vocabulary (e.g. a bare 'CC'/'Chip'/'Check'
    # label, or a custom-tender-axis tenant with no explicit map rule yet) — those dollars used to just
    # disappear from this leg while the dashboard's `_xreport_tenders_by_store` (which reads the
    # pre-classified tender_class column, never a resolver) kept showing them, exactly the asymmetry that
    # made this page look broken while pos_tender_summary actually had rows.
    xrep, xrep_unmapped = {}, {}
    xrows = (client.schema("commcalc").table("pos_tender_summary")
             .select("store,tender_type,amount").eq("org_id", org_id).eq("close_date", d).execute().data) or []
    for r in xrows:
        code = resolve_addr(r.get("store")) or (r.get("store") or "?")
        amt = _f(r.get("amount"))
        canon = resolve_x(r.get("tender_type"))
        # 2026-07-28 Gate-1 N1: `canon` can be truthy-but-not-on-axis — an explicit tenant map rule
        # (closing_tender_map) returns its `tender_key` verbatim with NO validation against the active
        # `closing_tender_def` axis at save time, so a deactivated/typo'd def leaves a live rule pointing
        # at a dead key. That used to take the `if canon:` branch, fail the `canon in agg` check, and
        # drop the dollars with NO signal at all (neither bucketed NOR in xrep_unmapped) — the same
        # silent-disappearance bug this whole package exists to fix, just reached via a different code
        # path. Checking `canon in keys` (the tenant's actual axis) up front closes both paths at once.
        if canon and canon in keys:
            agg = xrep.setdefault(code, {t: 0.0 for t in keys})
            agg[canon] += amt
        else:
            u = xrep_unmapped.setdefault(code, {"amount": 0.0, "labels": set()})
            u["amount"] += amt
            lbl = str(r.get("tender_type") or "").strip()
            if lbl:
                u["labels"].add(lbl)
    # (3) sales transactions (same tenant axis + resolver). `sales_unmapped` mirrors `xrep_unmapped`
    # (2026-07-28 Gate-1 N2) — the sales leg had the identical silent-drop pattern (both the no-match
    # case and the truthy-but-off-axis case from N1), now surfaced the same way instead of just quietly
    # producing an unexplained sales-vs-x_report delta.
    sales_unmapped = {}
    sales = _sales_tenders_by_store(client, org_id, d, resolve_s, keys, unmapped_out=sales_unmapped)
    if store:
        # An unresolved store (its pos_tender_summary/raw_sales/daily_closing `store` string never
        # matched store_mapping, so the dict key here is the raw address/"?" placeholder, not a real
        # store_code) is NEVER dropped by this filter — a real store_code selection can only ever equal
        # another REAL store_code, so a raw/unmatched key can't be "the wrong store" the way a resolved
        # code can. Mirrors the analogous "unresolved row bypasses a filter" rule already applied to
        # /closing/summary + /closing/rollup (retail-ops-14 B1/NIT-4a). Applied uniformly to all four
        # legs (2026-07-28 Gate-1 N3 folded the closing leg in — it used to filter at the DB level with
        # `.eq("store_code", store)`, which silently drops a NULL-store_code row for ANY filter value).
        def _keep(k):
            return k == store or k not in resolved_codes
        closing = {k: v for k, v in closing.items() if _keep(k)}
        xrep = {k: v for k, v in xrep.items() if _keep(k)}
        xrep_unmapped = {k: v for k, v in xrep_unmapped.items() if _keep(k)}
        sales = {k: v for k, v in sales.items() if _keep(k)}
        sales_unmapped = {k: v for k, v in sales_unmapped.items() if _keep(k)}

    # retail-ops-26: manager-span keyset gate, applied to the SAME 5 per-store dicts the `store=` filter
    # above narrows -- so a scoped viewer's blocks/unmapped-totals never include an out-of-span store no
    # matter which of the 3 legs it appeared in. Mirrors closing_rollup's rule (retail-ops-24): a key
    # that never resolved to a REAL store_code (still the raw address/"?" placeholder here, i.e. NOT in
    # `resolved_codes`) can't be proven inside a DM's span, so it's EXCLUDED for a scoped viewer --
    # unaffected for an unscoped one (`ks is None` -> keep everything, byte-identical to before).
    if ks is not None:
        from app.modules.storeops.router import in_keyset
        def _in_span(k):
            return k in resolved_codes and in_keyset(ks, k, name_by_code.get(k))
        closing = {k: v for k, v in closing.items() if _in_span(k)}
        xrep = {k: v for k, v in xrep.items() if _in_span(k)}
        xrep_unmapped = {k: v for k, v in xrep_unmapped.items() if _in_span(k)}
        sales = {k: v for k, v in sales.items() if _in_span(k)}
        sales_unmapped = {k: v for k, v in sales_unmapped.items() if _in_span(k)}
    codes = sorted(set(closing) | set(xrep) | set(sales) | set(xrep_unmapped) | set(sales_unmapped))
    stores_out = []
    for code in codes:
        c, x, s = closing.get(code, {}), xrep.get(code, {}), sales.get(code, {})
        per = []
        for t in keys:
            cv, xv, sv = round(c.get(t, 0), 2), round(x.get(t, 0), 2), round(s.get(t, 0), 2)
            per.append({"tender": t, "label": tlabel.get(t, t), "closing": cv, "x_report": xv, "sales": sv,
                        "match": abs(cv - xv) <= 1 and abs(xv - sv) <= 1 and abs(cv - sv) <= 1})
        um, sm_u = xrep_unmapped.get(code), sales_unmapped.get(code)
        stores_out.append({
            "store_code": code, "store_address": name_by_code.get(code) or addr_by_code.get(code) or code,
            "tenders": per,
            # Additive-only, never touches the byte-identical `tenders`/`totals` comparison above — the
            # X-report/sales dollars this store had that no rule/fallback could bucket into a known
            # tender, so recon math for a fully-mapped tenant/day is untouched, but a partial/no-map gap
            # is now VISIBLE instead of silently reading as "no data at all".
            "x_report_unmapped": ({"amount": round(um["amount"], 2), "raw_labels": sorted(um["labels"])}
                                   if um else None),
            "sales_unmapped": ({"amount": round(sm_u["amount"], 2), "raw_labels": sorted(sm_u["labels"])}
                                if sm_u else None),
            "totals": {"closing": round(sum(c.values()), 2), "x_report": round(sum(x.values()), 2),
                       "sales": round(sum(s.values()), 2)}})
    # x_report_ever: has this tenant EVER had ANY X-report imported (vs just missing for THIS day)?
    # Sharpens the honest-empty message below — a tenant that's never had one needs its mailbox rule /
    # b2bsoft schedule checked (config/delivery); a tenant that normally has one just needs today's file.
    # Truth for TODAY is the raw `xrows` fetch (pos_tender_summary actually has rows), never the
    # post-resolver `xrep` — a day where every raw label happened to be unmapped must still count as
    # "X-report data exists", or this signal would falsely claim "never imported" for a real delivery.
    x_report_ever = bool(xrows)
    if not x_report_ever:
        try:
            x_report_ever = bool((client.schema("commcalc").table("pos_tender_summary").select("close_date")
                                  .eq("org_id", org_id).limit(1).execute().data) or [])
        except Exception:
            x_report_ever = False

    # ── 4TH LEG (mig 502, retail-ops-7 item 4): BANK DEPOSIT, additive-only. The 3 legs above
    #    (closing/x_report/sales — `tenders`, `totals`) are computed EXACTLY as before this change;
    #    this block only APPENDS a new `bank_deposit` key per store, nothing upstream is re-touched. ──
    bank_by_store = {}
    def _bank_rows_3way(cols):
        bq = client.schema("commcalc").table("bank_deposit").select(cols).eq("org_id", org_id).eq("close_date", d)
        return (bq.eq("store_code", store) if store else bq).limit(5000).execute().data or []
    try:
        _brows3 = _bank_rows_3way("store_code,amount,ocr_amount,ocr_match,receipt_path")
    except Exception:
        try:
            _brows3 = _bank_rows_3way("store_code,amount,receipt_path")   # OCR columns (mig 502) not run yet
        except Exception:
            _brows3 = []   # bank_deposit table (mig 107) not run yet -> no 4th leg, 3-way unaffected
    for r in _brows3:
        code = r.get("store_code") or "?"
        b = bank_by_store.setdefault(code, {"amount": 0.0, "n": 0, "any_mismatch": False, "any_receipt": False})
        b["amount"] += _f(r.get("amount"))
        b["n"] += 1
        if r.get("ocr_match") == "mismatch":
            b["any_mismatch"] = True
        if r.get("receipt_path"):
            b["any_receipt"] = True
    for s in stores_out:
        code = s.get("store_code")
        declared_basis = None
        if code and code != "?":
            declared_basis, _n = _bank_deposit_declared(client, org_id, code, d, dep_cfg["match_target"])
        bk = bank_by_store.get(code)
        deposited = round(bk["amount"], 2) if bk else None
        var = round((declared_basis or 0) - deposited, 2) if (bk and declared_basis is not None) else None
        s["bank_deposit"] = {
            "match_target": dep_cfg["match_target"], "declared": declared_basis, "deposited": deposited,
            "var": var, "flag": bool(var is not None and abs(var) > 1),
            "has_deposit": bool(bk), "deposit_count": bk["n"] if bk else 0,
            "any_mismatch_flag": bool(bk and bk.get("any_mismatch")),
        }

    # ── 5TH LEG (owner report 2026-12-07): WHAT WAS ACTUALLY COLLECTED, additive-only. ───────────
    #    The owner's words: "when Rajiv updates that he picked up 190 instead of 210 the system
    #    still captures 210 and the 3 way recon reflects 210 whereas the 3 way recon and all
    #    related reports should show the actual cash picked by the dm or the management."
    #
    #    The three legs above are NOT changed, and deliberately: for B-559 on 2026-11-24 the rep
    #    declared 210.00 and the X-report agreed at 210.00, so the drawer really did hold 210.00
    #    and rewriting that leg to 190.00 would turn a correct declaration into a false error.
    #    What the recon was missing is the DIFFERENT fact — how much of it actually left with the
    #    DM — which it now carries per store, from `pickup_actual.collected_total`, the one home
    #    that asks every door the figure can be recorded at and names which one answered.
    _collected_by_store = {}
    try:
        _mgmt_c = envelope_report_mod.mgmt_counted_by_envelope(client, org_id, date_from=d, date_to=d)
        _cp_rows = (client.schema("commcalc").table("cash_pickup")
                    .select("store_code,close_date,employee_name,amount,amount_basis,"
                            "actual_picked_amount,deposit_amount,picked_up")
                    .eq("org_id", org_id).eq("close_date", d).limit(20000).execute().data) or []
        for _r in _cp_rows:
            if not _r.get("picked_up"):
                continue          # not collected yet: an envelope still in the store is not a leg
            _collected_by_store.setdefault(_r.get("store_code") or "?", []).append(_r)
    except Exception as _e:
        print(f"WARN 3-way collected leg read failed: {str(_e)[:160]}")
        _mgmt_c = {}
    for s_out in stores_out:
        _code = s_out.get("store_code")
        _rs = _collected_by_store.get(_code) or []
        _ct = _pickup_actual.collected_total(
            _rs, mgmt_by_key=_mgmt_c,
            key_fn=lambda _r: envelope_report_mod.mgmt_count_key(
                _r.get("store_code"), _r.get("close_date"), _r.get("employee_name")))
        s_out["collected"] = {
            "amount": _ct["collected_total"], "measured": _ct["measured_total"],
            "declared": _ct["declared_total"], "envelopes": len(_rs),
            "measured_envelopes": _ct["measured_rows"],
            "unmeasured_envelopes": _ct["unmeasured_rows"],
            "measured_vs_declared": _ct["measured_vs_declared"],
            "incomparable_envelopes": _ct["incomparable_rows"], "by_source": _ct["by_source"],
        }

    x_report_unmapped_total = round(sum(u["amount"] for u in xrep_unmapped.values()), 2)
    sales_unmapped_total = round(sum(u["amount"] for u in sales_unmapped.values()), 2)
    note = ("X-report tender amounts include tax; sales-transaction figures are merchandise "
            "(ext price), so small deltas between those two are expected. Bank Deposit is compared "
            f"against the tenant's configured basis ({dep_cfg['match_target'].replace('_', ' ')}).")
    if not x_report_ever:
        note += (" This tenant has NEVER had a POS X-report imported — check (1) the mailbox has an "
                 f"*X-Report* -> x_report rule and (2) {_pos_term(client, org_id)} is actually scheduled to email an "
                 "X-Report for this tenant.")
    if x_report_unmapped_total:
        note += (f" ⚠ ${x_report_unmapped_total:,.2f} of X-report tenders used a raw label this "
                 "tenant's mapping doesn't recognize (see the ⚠ marker per store below) — map it on "
                 "/closing/tender-config or it will keep showing outside the tender breakdown.")
    if sales_unmapped_total:
        note += (f" ⚠ ${sales_unmapped_total:,.2f} of sales-transaction tenders used a raw label this "
                 "tenant's mapping doesn't recognize.")
    return {"date": d, "stores": stores_out,
            "sources_present": {"closing": bool(closing), "x_report": bool(xrows), "sales": bool(sales),
                                "bank_deposit": bool(bank_by_store),
                                "collected": bool(_collected_by_store)},
            "x_report_ever": x_report_ever,
            "x_report_unmapped_total": x_report_unmapped_total,
            "sales_unmapped_total": sales_unmapped_total,
            "note": note}

@router.get("/tender-drilldown")
def tender_drilldown(date: str, store: str = None, tender: str = None,
                     authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Every sales-transaction line for a day (optionally one store / one canonical tender) — so a manager
    can see exactly which transactions fell under External CC / Gift Card / Store Account / Zelle / etc."""
    require_org(org_id)
    client = sb()
    d = _date(date)
    if not d:
        raise HTTPException(400, "valid date required (YYYY-MM-DD)")
    resolve = _addr_resolver(client, org_id)
    # retail-ops-26 (cross-endpoint audit, PACKAGE C): this per-transaction drill (reached from
    # /closing/tender-recon-3way's per-store cells) had ZERO manager-span keyset enforcement -- a scoped
    # viewer who only ever sees in-span stores on the 3-way recon page itself could still hit this
    # endpoint directly with any store code and see that store's transaction-level detail.
    from app.modules.storeops.router import scope_keyset, in_keyset
    ks = scope_keyset(authorization, org_id)
    rows = _b2b_sales_rows(client, org_id, d,
                           "store,trans_id,salesperson,tender_type,product_desc,ext_price,mdn,voided,trans_type")
    out = []
    for r in rows:
        if str(r.get("voided") or "").strip().lower() in ("true", "yes", "1", "voided", "void"):
            continue
        canon = _canon_tender(r.get("tender_type"))
        _resolved_code = resolve(r.get("store"))
        code = _resolved_code or (r.get("store") or "?")
        if store and code != store:
            continue
        # An UNRESOLVED row (`_resolved_code` is None, the raw store string never matched
        # store_mapping) can't be proven inside a DM's span either way, so it's excluded for a scoped
        # viewer -- unaffected for an unscoped one, same rule as tender-recon-3way's own gate.
        if ks is not None and not (_resolved_code and in_keyset(ks, _resolved_code)):
            continue
        if tender and canon != tender:
            continue
        out.append({"store_code": code, "trans_id": r.get("trans_id"), "salesperson": r.get("salesperson"),
                    "tender_type": r.get("tender_type"), "canon": canon,
                    "canon_label": CANON_TENDER_LABEL.get(canon, "(unmapped)"),
                    "product_desc": r.get("product_desc"), "amount": round(_f(r.get("ext_price")), 2),
                    "mdn": r.get("mdn"), "is_return": str(r.get("trans_type") or "").strip() == "Return"})
    out.sort(key=lambda x: (x["store_code"] or "", str(x["trans_id"] or "")))
    return {"date": d, "rows": out, "count": len(out), "total": round(sum(x["amount"] for x in out), 2)}


# ── Configurable tenders (mig 111): standard-or-custom tender fields + smart raw-label→tender map ─────
@router.get("/tender-config")
def get_tender_config(org_id: str = ORG_ID):
    """The tenant's tender field definitions + raw-label→tender maps + the built-in standard template +
    recon mode. Empty defs → the app uses the built-in 7 (CANON_TENDERS); the wizard shows those as the
    starting point."""
    require_org(org_id)
    client = sb()
    from .tender_config import load_tender_config, STANDARD_DEFS
    defs, maps = load_tender_config(client, org_id)
    # The editor's view (index §29.9): every saved def INCLUDING switched-off ones. `configured` tells the
    # closing form "this company has its own list" — so an all-off list never falls back to the built-in 7.
    all_defs, _ = load_tender_config(client, org_id, include_inactive=True)
    mode, custom = "3way", False
    try:
        t = (client.schema("storeops").table("tenants").select("closing_recon_mode,closing_tenders_custom")
             .eq("org_id", org_id).limit(1).execute().data or [])
        if t:
            mode = t[0].get("closing_recon_mode") or "3way"
            custom = bool(t[0].get("closing_tenders_custom"))
    except Exception:
        pass
    standard = [{"tender_key": k, "label": lbl, "recon_class": rc, "is_standard": True, "include_in_total": intot}
                for (k, lbl, rc, intot) in STANDARD_DEFS]
    return {"defs": defs, "all_defs": all_defs, "configured": bool(all_defs), "maps": maps,
            "standard": standard, "recon_mode": mode, "custom": custom}


class PutTenderConfigIn(LaxModel):
    defs: Any = None
    maps: Any = None
    recon_mode: Any = None
    custom: Any = None


@router.put("/tender-config")
def put_tender_config(payload: PutTenderConfigIn, org_id: str = ORG_ID, authorization: str = Header(default="")):
    """Save the tenant's tender defs + maps + recon mode. Body {defs:[...], maps:[...], recon_mode, custom}.
    Full replace (delete-then-insert) — the wizard always sends the complete set. Gated to the 'closing'
    settings area (2026-07-26 settings audit: /closing/tender-config is already nav-restricted to
    company-wide scope, but the backend had no matching check — a market-scoped caller who knew the
    endpoint could still write it)."""
    require_org(org_id)
    client = sb()
    if not _can_edit_closing_setting(_caller_perms(client, authorization)):
        raise HTTPException(403, "Editing tender configuration is permission-restricted.")
    defs = payload.defs or []
    maps = payload.maps or []
    rows = []
    for i, dd in enumerate(defs):
        key = (dd.get("tender_key") or "").strip()
        if not key:
            continue
        rows.append({"org_id": org_id, "tender_key": key, "label": dd.get("label") or key,
                     "sort_order": dd.get("sort_order", i), "is_standard": bool(dd.get("is_standard")),
                     "is_active": dd.get("is_active", True) is not False,
                     "recon_class": dd.get("recon_class") or "other",
                     "include_in_total": dd.get("include_in_total", True) is not False})
    mrows = []
    for m in maps:
        key = (m.get("tender_key") or "").strip()
        labels = [str(x).strip() for x in (m.get("source_labels") or []) if str(x).strip()]
        if not key or not labels:
            continue
        mrows.append({"org_id": org_id, "tender_key": key, "report": m.get("report") or "both",
                      "source_labels": labels, "match_mode": m.get("match_mode") or "substring",
                      "priority": m.get("priority", 100)})

    # Durable off-axis validation (2026-07-30 nit sweep): retail-ops-15 found that a `closing_tender_
    # map` row whose `tender_key` isn't on the tenant's real active axis makes those dollars vanish
    # from 3-way recon with no signal (or, post-15, land in x_report_unmapped) — but that's a READ-time
    # mitigation; nothing here at SAVE time ever stopped an off-axis map row from being written in the
    # first place. Reject BEFORE any write instead: the active axis is this SAME save's own active
    # (is_active) custom defs when any are being saved, else the standard 7 (CANON_TENDERS) — the
    # EXACT "empty defs -> hardcoded fallback" rule tender_axis()/load_tender_config() apply at read
    # time (load_tender_config's own query already filters `is_active=True`), so this check reflects
    # the REAL axis resolve_x will use for this data, not a guess. Additive/reject-only: a payload that
    # was already internally consistent inserts byte-identically; only a genuinely off-axis map row
    # (dead/deactivated/typo'd tender_key) now fails loudly at save time instead of silently at read
    # time. Nothing is deleted/written until this check passes (a rejected save leaves the tenant's
    # PREVIOUS config completely untouched).
    # A closing with no money box at all cannot be submitted — refuse an all-off list rather than let the
    # form fall back to the built-in 7 the company switched off (index §29.9).
    if rows and not any(r["is_active"] for r in rows):
        raise HTTPException(400, "At least one tender must stay active — a closing needs somewhere to enter "
                                 "the money. Nothing was saved.")
    active_keys = {r["tender_key"] for r in rows if r["is_active"]} or set(CANON_TENDERS)
    off_axis = sorted({m["tender_key"] for m in mrows if m["tender_key"] not in active_keys})
    if off_axis:
        raise HTTPException(
            400,
            "Tender map references tender_key(s) not on the active axis: " + ", ".join(off_axis) +
            ". Activate/add that tender field first, or fix the map row's tender_key. Nothing was saved.")

    client.schema("commcalc").table("closing_tender_def").delete().eq("org_id", org_id).execute()
    if rows:
        client.schema("commcalc").table("closing_tender_def").insert(rows).execute()
    client.schema("commcalc").table("closing_tender_map").delete().eq("org_id", org_id).execute()
    if mrows:
        client.schema("commcalc").table("closing_tender_map").insert(mrows).execute()
    try:
        upd = {}
        if "recon_mode" in payload.model_fields_set:
            upd["closing_recon_mode"] = payload.recon_mode or "3way"
        if "custom" in payload.model_fields_set:
            upd["closing_tenders_custom"] = bool(payload.custom)
        if upd:
            client.schema("storeops").table("tenants").update(upd).eq("org_id", org_id).execute()
    except Exception:
        pass
    return {"ok": True, "defs": len(rows), "maps": len(mrows)}


@router.post("/tender-config/seed-standard")
def seed_standard_tenders(org_id: str = ORG_ID, authorization: str = Header(default="")):
    """Seed the 7 built-in tenders as editable defs — the starting point for a 'standard' tenant."""
    require_org(org_id)
    client = sb()
    if not _can_edit_closing_setting(_caller_perms(client, authorization)):
        raise HTTPException(403, "Editing tender configuration is permission-restricted.")
    from .tender_config import STANDARD_DEFS
    client.schema("commcalc").table("closing_tender_def").delete().eq("org_id", org_id).execute()
    rows = [{"org_id": org_id, "tender_key": k, "label": lbl, "sort_order": i,
             "is_standard": True, "is_active": True, "recon_class": rc, "include_in_total": intot}
            for i, (k, lbl, rc, intot) in enumerate(STANDARD_DEFS)]
    client.schema("commcalc").table("closing_tender_def").insert(rows).execute()
    return {"ok": True, "seeded": len(rows)}


@router.post("/tender-config/detect")
async def detect_tenders(file: UploadFile = File(None), leg: str = Form("auto"), org_id: str = ORG_ID):
    """Smart mapping helper: gather the distinct raw Tender Type values in the tenant's data and SUGGEST
    the best tender per value with a confidence. Sources: an uploaded sample, ELSE the already-ingested
    Sales report (raw_sales + daily_sales_feed) + X-report (pos_tender_summary). The wizard pre-fills
    each dropdown with the suggestion. On the Total side both reports are b2bsoft.

    2026-07-15 fix: an uploaded sample used to ALWAYS land in the sales leg — a tenant with no
    ingested X-report data (e.g. Luxelink) had no way to upload an X-Report sample to map that leg at
    all. `leg` ('sales'|'x_report'|'auto', default 'auto') lets the Step-2 wizard force a leg via its
    explicit upload buttons; 'auto' classifies the file by its own column shape (see
    tender_config.classify_sample_file) and the response's `detected_leg`/`detect_detail` tell the UI
    which leg it landed in and why. `org_id` stays a query param (never a Form field) per the
    multi-tenant rule. Backward compatible: an omitted `leg` behaves as 'auto', and a plain
    tender-column file with no X-report signature still lands in `sales` exactly as before."""
    require_org(org_id)
    client = sb()
    from .tender_config import (load_tender_config, tender_axis, suggest_for_labels,
                                 classify_sample_file, db_sales_tender_labels)
    defs, _maps = load_tender_config(client, org_id)
    keys, labels, _rc, _it = tender_axis(defs, CANON_TENDERS, CANON_TENDER_LABEL)
    sales_labels, x_labels = set(), set()
    detected_leg, detect_detail = None, None
    if file is not None:
        try:
            content = await file.read()
            detected_leg, found, detect_detail = classify_sample_file(content, file.filename or "", leg)
        except ValueError as e:
            raise HTTPException(400, str(e))
        except Exception as e:
            raise HTTPException(400, f"could not read sample file: {e}")
        if detected_leg == "x_report":
            x_labels |= found
        else:
            sales_labels |= found
    else:
        sales_labels |= db_sales_tender_labels(client, org_id)
        try:
            xrows = (client.schema("commcalc").table("pos_tender_summary").select("tender_type")
                     .eq("org_id", org_id).limit(20000).execute().data) or []
            x_labels |= {str(r.get("tender_type")).strip() for r in xrows if str(r.get("tender_type") or "").strip()}
        except Exception:
            pass
    return {"tenders": [{"key": k, "label": labels.get(k, k)} for k in keys],
            "sales": suggest_for_labels(sorted(sales_labels), keys, labels, _canon_tender),
            "x_report": suggest_for_labels(sorted(x_labels), keys, labels, _canon_tender),
            "detected_leg": detected_leg, "detect_detail": detect_detail}


# ── Configurable activation-count fields (mig 501): standard-or-custom count fields on the closing ──
# sheet, mirroring the tender-config endpoints above. Empty defs -> the app uses the built-in 3
# (upgrade_count/new_line_count/postpaid_count); the wizard shows those as the starting point.
@router.get("/count-config")
def get_count_config(org_id: str = ORG_ID):
    """The tenant's activation-count field definitions + the built-in standard template. Empty defs
    means the rep form / DM verify view / recon all use the hardcoded 3 fields."""
    require_org(org_id)
    client = sb()
    from . import count_config
    defs = count_config.load_count_config(client, org_id)
    all_defs = count_config.load_count_config(client, org_id, include_inactive=True)   # the editor's view (§29.9)
    standard = [{"field_key": k, "label": lbl, "recon_class": rc, "sort_order": so, "is_standard": True}
                for (k, lbl, rc, so) in count_config.STANDARD_DEFS]
    return {"defs": defs, "all_defs": all_defs, "configured": bool(all_defs), "standard": standard}


class PutCountConfigIn(LaxModel):
    defs: Any = None


@router.put("/count-config")
def put_count_config(payload: PutCountConfigIn, org_id: str = ORG_ID, authorization: str = Header(default="")):
    """Save the tenant's count-field defs. Body {defs:[...]}. Full replace (delete-then-insert) — the
    wizard always sends the complete set. Saving an EMPTY list reverts the tenant to the hardcoded 3.
    Gated to the 'closing' settings area (2026-07-26 settings audit — same rationale as tender-config)."""
    require_org(org_id)
    client = sb()
    if not _can_edit_closing_setting(_caller_perms(client, authorization)):
        raise HTTPException(403, "Editing count-field configuration is permission-restricted.")
    defs = payload.defs or []
    # The save is a full replace, so a client that does not KNOW about the mig-1072 fields would
    # silently reset them. Carry the stored values forward for any def whose payload omits them all —
    # an explicit value still wins, so the editor can always change one.
    try:
        from . import count_config as _cc
        _prior = {str(d.get("field_key") or ""): d
                  for d in _cc.load_count_config(client, org_id, include_inactive=True)}
    except Exception:
        _prior = {}
    for _dd in defs:
        if not isinstance(_dd, dict):
            continue
        _was = _prior.get(str(_dd.get("field_key") or ""))
        if not _was:
            continue
        _CARRY = ("value_kind", "declared_by", "unit_price", "in_revenue",
                  # mig 1102: an older client that does not know about the feed counterpart must not
                  # silently un-wire a check an owner believes is running.
                  "feed_counterpart", "feed_units_tolerance", "feed_amount_tolerance",
                  # mig 1144: nor may it un-wire a goal's MEASURE, which would silently hand the
                  # figure back to a rep's typed box and make a tracked target stop being tracked.
                  "goal_measure")
        if all(_dd.get(_f) is None for _f in _CARRY):
            for _f in _CARRY:
                _dd[_f] = _was.get(_f)
    try:
        client.schema("commcalc").table("closing_count_field_def").delete().eq("org_id", org_id).execute()
    except Exception as e:
        raise HTTPException(400, f"Could not save — run migration 501_closing_count_field_registry.sql first. [{e}]")
    rows = []
    for i, dd in enumerate(defs):
        key = (dd.get("field_key") or "").strip()
        if not key:
            continue
        # mig 1072: a category also declares what it is MEASURED in, WHO declares it, and what a
        # unit is worth. Absent keys fall back to the mig-501 defaults, so an older client that
        # sends none saves exactly what it saves today.
        _vk = str(dd.get("value_kind") or "count").strip().lower()
        _db = str(dd.get("declared_by") or "store").strip().lower()
        _up = dd.get("unit_price")
        rows.append({"org_id": org_id, "field_key": key, "label": dd.get("label") or key,
                     "sort_order": dd.get("sort_order", i), "is_standard": bool(dd.get("is_standard")),
                     "is_active": dd.get("is_active", True) is not False,
                     "recon_class": dd.get("recon_class") or "other",
                     "value_kind": _vk if _vk in _metrics.VALUE_KINDS else "count",
                     "declared_by": _db if _db in _metrics.DECLARED_BY else "store",
                     "unit_price": (_money(_up) if str(_up if _up is not None else "").strip() != ""
                                    else None),
                     "in_revenue": (None if dd.get("in_revenue") is None
                                    else bool(dd.get("in_revenue"))),
                     # mig 1102 — the feed counterpart, VALIDATED through the one parser so an
                     # unparseable value is refused at save rather than read as "not reconciled".
                     "feed_counterpart": _declared_feed_recon.counterpart_key(
                         _declared_feed_recon.parse_counterpart(dd.get("feed_counterpart"))) or None,
                     "feed_units_tolerance": (None if str(dd.get("feed_units_tolerance") or "").strip() == ""
                                              else _int(dd.get("feed_units_tolerance"))),
                     "feed_amount_tolerance": (None if str(dd.get("feed_amount_tolerance") or "").strip() == ""
                                               else _money(dd.get("feed_amount_tolerance"))),
                     # mig 1144 — WHAT MEASURES THIS GOAL, validated through the ONE parser so an
                     # unparseable or unserved value is refused at save and can never be stored as a
                     # goal measured by nothing. None is the ordinary case: a rep declares it.
                     "goal_measure": _goal_measure.measure_key(
                         _goal_measure.parse_measure(dd.get("goal_measure"))) or None})
    if rows:
        tbl = client.schema("commcalc").table("closing_count_field_def")
        try:
            tbl.insert(rows).execute()
        except Exception:
            # mig 1144 NOT APPLIED → the `goal_measure` column is absent, and PostgREST REFUSES an
            # insert naming a column the table does not have (PGRST204). Without this retry, merging
            # the code before the migration lands would break the Count Fields save for EVERY tenant
            # — the rows are already deleted by this point, so it would also lose their config.
            #
            # The house pattern, not a new one: `commcalc/router._write_installment_schedule` retries
            # without `m1_gate` / `updated_by` / `qualifying_categories` for exactly this reason, and
            # every reader here already degrades the same way (`load_count_config` returns [] when the
            # table is unmigrated). A measure simply cannot be SET until the column exists, which is
            # the honest behaviour — and once it does, nothing retries.
            retried = [{k: v for k, v in r.items() if k != "goal_measure"} for r in rows]
            if retried == rows:
                raise
            tbl.insert(retried).execute()
    return {"ok": True, "defs": len(rows)}


@router.post("/count-config/seed-standard")
def seed_standard_counts(org_id: str = ORG_ID, authorization: str = Header(default="")):
    """Seed the 3 built-in count fields as editable defs — the starting point for a customized tenant."""
    require_org(org_id)
    client = sb()
    if not _can_edit_closing_setting(_caller_perms(client, authorization)):
        raise HTTPException(403, "Editing count-field configuration is permission-restricted.")
    from . import count_config
    client.schema("commcalc").table("closing_count_field_def").delete().eq("org_id", org_id).execute()
    rows = [{"org_id": org_id, "field_key": k, "label": lbl, "sort_order": so,
             "is_standard": True, "is_active": True, "recon_class": rc}
            for (k, lbl, rc, so) in count_config.STANDARD_DEFS]
    client.schema("commcalc").table("closing_count_field_def").insert(rows).execute()
    return {"ok": True, "seeded": len(rows)}


# ── THE DECLARED-METRIC CATALOG (mig 1072) ────────────────────────────────────────────────────────
# "What does this business declare at the end of a day, and what is a unit worth." ONE answer, asked
# by the closing form, the incentive-rule editor and the targets editor. A surface that builds its own
# category list has reproduced the vocabulary — `harness_metric_catalog_lock.py` fails the build.

def _metric_catalog(client, org_id, *, include_inactive=False, with_tenders=True, item_defs=None):
    """The tenant's catalog. THE single construction site — every endpoint below routes through it.

    `item_defs` are the tenant's uploaded ITEM vocabulary (owner 2026-11-27), read by the caller that
    needs them through `pos_report_feed.declared_items`. It is passed IN rather than loaded here for
    the reason the 2026-10-30 directive gives: an item list is a tenant's own words, so a surface
    that has not asked the org must not be able to answer with items. Every existing caller passes
    nothing and is byte-for-byte unmoved."""
    from . import count_config
    cdefs = count_config.load_count_config(client, org_id, include_inactive=include_inactive)
    tdefs = []
    if with_tenders:
        try:
            from . import tender_config
            tdefs, _maps = tender_config.load_tender_config(client, org_id)
        except Exception:
            tdefs = []
    return _metrics.build(cdefs, tender_defs=tdefs, item_defs=item_defs)


def _metric_lines(client, org_id, store_code, close_date, date_to=None, limit=None):
    """`closing_metric_line` rows for one store-day — or for a DATE RANGE when `date_to` is given.

    THE ONE READ of this table, and `harness_metric_catalog_lock.py` §B1 pins the count of query
    sites so it stays that way. The range form exists because the ranged fold below needs every
    store's lines for a month in ONE query (a per-store loop over thirty stores would be the N+1
    read that tempts a caller to query the table itself); it is a parameter here rather than a
    second reader for exactly that reason.

    [] before mig 1072 is applied, so every caller degrades to the mig-501 behaviour instead of
    failing."""
    try:
        q = (client.schema("commcalc").table("closing_metric_line").select("*")
             .eq("org_id", org_id))
        if date_to is None:
            q = q.eq("close_date", str(close_date))
        else:
            q = q.gte("close_date", str(close_date)).lte("close_date", str(date_to))
        if store_code:
            q = q.eq("store_code", str(store_code))
        if limit:
            q = q.limit(int(limit))
        return q.execute().data or []
    except Exception:
        return []


def _declared_bags_by_store_day(client, org_id, date_from, date_to, store_code="", catalog=None):
    """THE RANGED READ AND GROUPING, once — {(store, date): {declared_map, per_employee, lines}}.

    EXTRACTED 2026-11-18 (§COMMCALC-81) rather than copied. `_declared_by_store_day` below folds
    this to one figure per metric, which is what a target or a goal wants; the incentive engine wants
    the WHOLE store-day bag — the per-metric units and dollars, and the same split per employee — so
    it could not read the folded form. The alternative was a second grouping of `daily_closing` and
    `closing_metric_line` over a range, which is the duplicate-derivation defect the index rules
    forbid: two readers of one question, certain to disagree the first time the grouping changed.

    So the read and the grouping live HERE and have exactly two callers: the fold below, and the
    shortfall assembly in the commcalc router. `harness_metric_catalog_lock.py` still sees one read
    of `closing_metric_line`, because this dereferences `_metric_lines`' own range form.

    Degrades to {} on any failure, so a surface that asks before mig 1072/1074 are applied behaves as
    it did before rather than failing."""
    try:
        cat = catalog if catalog is not None else _metric_catalog(client, org_id)
        if not cat:
            return {}
        rows_q = (client.schema("commcalc").table("daily_closing").select("*")
                  .eq("org_id", org_id)
                  .gte("close_date", str(date_from)).lte("close_date", str(date_to)))
        if store_code:
            rows_q = rows_q.eq("store_code", str(store_code))
        rows = rows_q.limit(20000).execute().data or []
        # DEREFERENCED, not re-queried: `_metric_lines` is the one read of closing_metric_line, and
        # its range form is what makes this a single query for every store on the period.
        lines = _metric_lines(client, org_id, store_code, date_from,
                              date_to=date_to, limit=50000)
    except Exception:
        return {}

    def _skey(r):
        return str((r or {}).get("store_code") or "").strip()

    def _dkey(r):
        return str((r or {}).get("close_date") or "")[:10]

    lines_by: dict = {}
    for ln in lines:
        lines_by.setdefault((_skey(ln), _dkey(ln)), []).append(ln)
    rows_by: dict = {}
    for r in rows:
        rows_by[(_skey(r), _dkey(r))] = r

    out: dict = {}
    # A store-day with metric LINES but no closing row still counts: the lines are a real declaration.
    for key in set(rows_by) | set(lines_by):
        store, day = key
        if not day:
            continue
        day_lines = lines_by.get(key) or []
        out[(store, day)] = {
            "declared_map": _metrics.declared(cat, rows_by.get(key), day_lines) or {},
            "per_employee": _metrics.by_employee(cat, day_lines) or {},
            "lines": day_lines}
    return out


def _declared_by_store_day(client, org_id, date_from, date_to, store_code="", catalog=None,
                           in_money=False):
    """WHAT WAS DECLARED, PER STORE PER DAY, OVER A RANGE — folded across both physical stores.

    THE one home for the ranged question, as `declared()` is for a single store-day. It exists so a
    caller outside this module (the targets engine's achieved figures, index §COMMCALC-02) can ask
    it without reaching past `metric_catalog` to `daily_closing.counts` and `closing_metric_line`
    itself — which is exactly what `harness_metric_catalog_lock.py` fails the build on.

    Returns {store_code: {date_string: {metric_key: value}}}. `store_code` narrows the read to one
    store; omitting it answers for EVERY store on the range in the same two queries, which is why a
    period screen looping thirty stores does not make thirty round trips — the N+1 read is the
    reason a caller would otherwise be tempted to query the tables itself.

    The value is the metric's own unit — units for a count metric, dollars for a money one —
    because `metric_catalog.figure_of` is dereferenced for it rather than decided here.

    `in_money=True` answers in DOLLARS for every metric instead, through `metric_catalog.money_of`.
    It is a parameter rather than a second reader for the same reason `_metric_lines`' `date_to` is:
    a caller that needed money and found only this would query the tables itself. It exists because
    an annual GOAL is a money figure (§COMMCALC-79), and summing `figure_of` into one would add a
    count of drop-offs to dollars of printing and show the total as money.

    Degrades to {} on any failure, so a surface that asks before mig 1072/1074 are applied behaves
    as it did before rather than failing."""
    # THE READ AND THE GROUPING ARE NOT HERE. They are `_declared_bags_by_store_day` above, which
    # the incentive-shortfall assembly reads too — so this fold and that one cannot disagree about
    # which store-days exist or what was declared on them.
    bags = _declared_bags_by_store_day(client, org_id, date_from, date_to,
                                       store_code=store_code, catalog=catalog)
    out: dict = {}
    for (store, day), bag in bags.items():
        # WHICH NUMBER ANSWERS "how much of this happened" IS NOT DECIDED HERE. It is one fact with
        # one home — `metric_catalog.figure_of` — and this fold dereferences it, as the targets
        # engine dereferences `figure_unit` for the same metric's unit. Deciding it inline here
        # would let a target be SET in units and MEASURED in dollars.
        _fig = _metrics.money_of if in_money else _metrics.figure_of
        out.setdefault(store, {})[day] = {k: _fig(c) for k, c in (bag.get("declared_map") or {}).items()}
    return out


def _declared_by_day(client, org_id, store_code, date_from, date_to, catalog=None,
                     in_money=False):
    """One store's declarations per day: {date_string: {metric_key: value}}.

    A DEREFERENCE of _declared_by_store_day, not a second reader — the store-keyed form above is
    the one that touches the tables, and this is the shape a single-store caller wants. Store codes
    are compared after stripping only: case is NOT folded here, because the house compares store
    codes that way everywhere else (see coa._norm_store) and quietly folding it in one reader is how
    one surface would start finding a store the rest of the system does not."""
    by_store = _declared_by_store_day(client, org_id, date_from, date_to,
                                      store_code=store_code, catalog=catalog,
                                      in_money=in_money)
    return by_store.get(str(store_code or "").strip()) or {}


@router.get("/metric-catalog")
def get_metric_catalog(include_inactive: bool = False, org_id: str = ORG_ID):
    """Every category this tenant declares, with how it is measured, who declares it and what a unit
    is worth. The incentive-rule editor and the targets editor read THIS — not a list of their own."""
    require_org(org_id)
    client = sb()
    cat = _metric_catalog(client, org_id, include_inactive=include_inactive)
    # mig 1102 — WHAT A CATEGORY MAY BE CHECKED AGAINST, offered rather than typed (RULE THREE). The
    # financing choices are the tenant's OWN vendor rows with the label they typed, so mapping a
    # category to a financing program is a pick and never a spelling, and this report can never
    # disagree with the Financing report about what a financed sale is.
    try:
        from app.modules.commcalc import financing_registry as _finreg
        # TWO FACTS, READ AS TWO (index §CLOSING-05, found by the access probe 2026-12-31). This read
        # `= load_vendors(...) or []`, so the TUPLE became the vendor list and `counterpart_options`
        # iterated it — a 500 on this endpoint for every caller on every tenant. The `except` below
        # could not see it: a mis-shape surfaces at the first USE, a line further on and outside the
        # guard. Locked by harness_declared_feed_recon.py §H.
        _vendors, _vendors_ready = _finreg.load_vendors(client, org_id)
        _vendors = _vendors or []
    except Exception as e:
        print("metric-catalog: financing vendors unavailable for counterpart options:", e)
        _vendors = []
    return {
        "metrics": cat,
        "revenue_keys": _metrics.revenue_keys(cat),
        "employee_keys": _metrics.employee_keys(cat),
        "value_kinds": list(_metrics.VALUE_KINDS),
        "declared_by": list(_metrics.DECLARED_BY),
        "counterpart_options": _declared_feed_recon.counterpart_options(financing_vendors=_vendors),
        # mig 1144 — WHAT MAY MEASURE A GOAL, offered rather than typed (RULE THREE). The list is the
        # ONE device classifier's own categories with its own labels, so the editor and the targets
        # engine cannot name one class two ways. Not per-tenant: these are the PLATFORM's closed
        # category words, which is the permitted kind of house default — each tenant's own
        # `installment_category_rule` rows decide which of ITS sales land in each one.
        "goal_measure_options": _goal_measure.measure_options(),
        "configured": bool([m for m in cat if m.get("source") == "count_field"]),
    }


@router.get("/declared/{close_date}")
def get_declared_day(close_date: str, store_code: str = "", org_id: str = ORG_ID):
    """What a store-day declared, folded across both physical stores, plus the per-employee split and
    the day's gross revenue. The ONE read behind the incentive calculation and the day's report."""
    require_org(org_id)
    client = sb()
    cat = _metric_catalog(client, org_id)
    row = None
    try:
        q = (client.schema("commcalc").table("daily_closing").select("*")
             .eq("org_id", org_id).eq("close_date", str(close_date)))
        if store_code:
            q = q.eq("store_code", str(store_code))
        rows = q.execute().data or []
        row = rows[0] if rows else None
    except Exception:
        row = None
    lines = _metric_lines(client, org_id, store_code, close_date)
    declared = _metrics.declared(cat, row, lines)
    per_emp = _metrics.by_employee(cat, lines)
    return {
        "close_date": str(close_date), "store_code": store_code,
        "declared": declared,
        "by_employee": per_emp,
        "store_revenue": _metrics.gross_revenue(cat, declared),
        "employee_revenue": _metrics.employee_revenue(cat, per_emp),
        "metrics": cat,
    }


class PutMetricLinesIn(LaxModel):
    store_code: Any = None
    close_date: Any = None
    lines: Any = None
    closing_row_id: Any = None


@router.put("/metric-lines")
def put_metric_lines(payload: PutMetricLinesIn, org_id: str = ORG_ID,
                     authorization: str = Header(default="")):
    """Save a store-day's richer declarations — the amount-valued and per-employee categories.

    A full replace for that store-day, mirroring how a corrected closing resubmit replaces the day's
    counts. A line whose metric is not on the catalog is REFUSED rather than stored: a declaration
    pointing at a category the business does not have is a mistake, and keeping it would let a rule
    pay on a number nobody can explain."""
    require_org(org_id)
    client = sb()
    code = str(payload.store_code or "").strip()
    day = str(payload.close_date or "").strip()
    if not code or not day:
        raise HTTPException(400, "store_code and close_date are required")
    from app.modules.commcalc.router import _caller_uid as _uid
    cat = _metric_catalog(client, org_id)
    known = {m["key"]: m for m in cat if m.get("source") == "count_field"}
    rows, rejected = [], []
    for ln in (payload.lines or []):
        if not isinstance(ln, dict):
            continue
        key = str(ln.get("metric_key") or "").strip()
        m = known.get(key)
        if not m:
            rejected.append(key)
            continue
        who = str(ln.get("employee_name") or "").strip() or None
        if _metrics.is_employee_declared(cat, key) and not who:
            rejected.append(key)
            continue
        rows.append({"org_id": org_id, "store_code": code, "close_date": day,
                     "metric_key": key, "employee_name": who,
                     "units": _int(ln.get("units")), "amount": _money(ln.get("amount")),
                     "closing_row_id": payload.closing_row_id,
                     "submitted_by": _uid(authorization)})
    if rejected:
        raise HTTPException(400, "These categories are not declared by this business: "
                                 + ", ".join(sorted(set(rejected))))
    try:
        (client.schema("commcalc").table("closing_metric_line").delete()
         .eq("org_id", org_id).eq("store_code", code).eq("close_date", day).execute())
        if rows:
            client.schema("commcalc").table("closing_metric_line").insert(rows).execute()
    except Exception as e:
        raise HTTPException(400, f"Could not save — run migration "
                                 f"1072_declared_metric_catalog.sql first. [{e}]")
    return {"ok": True, "lines": len(rows)}


# ── DECLARED vs CAPTURED (mig 1102, index §CLOSING-02) ───────────────────────────────────────────
# "The rep says they did four Edge deals; did our system capture four?" ONE reconciler, serving every
# declared category that NAMES a feed counterpart. Nothing here spells a carrier, a vendor or a
# program: the counterpart dereferences the tenant's own registry, and the comparison rule lives in
# `closing/declared_feed_recon.py` (pure).

#: The sale columns the captured side needs. A superset of `financing_registry.MATCH_FIELDS` (any of
#: which a tenant may have mapped its vendor on) plus the unit-collapse and attribution columns.
#: Selecting a column absent from `daily_sales_feed` throws and would silently return zero rows, so
#: this list is deliberately confined to columns present in BOTH sides of the pair.
_COUNTERPART_SALES_COLS = ("store,salesperson,department,category,product_desc,contract_type,"
                           "trans_id,tender_type,ext_price,voided,trans_type,serial_1,mdn,trans_date")


def _counterpart_captured(client, org_id, date_from, date_to, counterparts, *, store_code=""):
    """WHAT OUR SYSTEM CAPTURED for each counterpart, per day x store x rep.

    THE ONE HOME for the captured side, as `metric_catalog.declared` is for the declared side.
    Returns `(captured_rows, feed_days, status)`:
      captured_rows — flat `{date, store_code, rep, counterpart, units, amount}`
      sales_tables  — the pair side(s) the reads actually drew rows from, for the drill-down
      feed_days     — the days a sales read ACTUALLY returned rows for. A day outside it has no
                      counterpart at all, which the reconciler reports as `pending` rather than as a
                      $0.00 variance that would read as "we checked and it agreed".
      status        — `{counterpart: {status, note}}`, so a vendor whose detection we have not
                      configured is reported as OUR gap and never as the rep's missing sale.

    `financing:*` DEREFERENCES `financing_report.vendor_units` — the same derivation, with the same
    device collapse, that the Financing report and the payout use. Deriving financed units here would
    be the duplicate defect: the path that accuses a rep would drift from the path that pays one.

    `recon_class:*` dereferences `_b2b_day`'s activation/upgrade counts, which are known PER STORE
    only. A tenant that declares such a category per EMPLOYEE therefore gets `pending` with that
    reason rather than a per-rep figure nothing measured — stated, never fabricated.

    The day loop reuses `_b2b_sales_rows_sourced` (THE pair-selection home, which also reports which
    side answered) rather than adding a second ranged sales reader.
    """
    from datetime import date as _date, timedelta as _td
    want = {}
    for c in (counterparts or []):
        w = _declared_feed_recon.parse_counterpart(c)
        if w:
            want[_declared_feed_recon.counterpart_key(w)] = w
    if not want:
        return [], set(), {}, ()
    kinds = {w["kind"] for w in want.values()}

    vendors, status, gate, ucfg, acc_fn = [], {}, None, {}, None
    if "financing" in kinds:
        from app.modules.commcalc import financing_registry as _finreg
        try:
            vendors = _finreg.resolve_vendors(client, org_id) or []
        except Exception as e:
            print("declared-vs-captured: financing vendors unavailable:", e)
            vendors = []
        by_vk = {str(v.get("vendor_key") or ""): v for v in vendors}
        for ck, w in want.items():
            if w["kind"] != "financing":
                continue
            v = by_vk.get(w["ref"])
            if v is None:
                status[ck] = {"status": "no_vendor",
                              "note": ("this category points at a financing vendor that is not set "
                                       "up for this business")}
            elif not v.get("enabled"):
                status[ck] = {"status": "disabled", "note": "the financing vendor is switched off"}
            elif not (v.get("matchers") or []):
                status[ck] = {"status": "not_configured",
                              "note": (v.get("detection_note")
                                       or "the vendor has no detection mapped, so no sale can match it")}
        # The payout's own unit collapse and accessory predicate, resolved once for the whole range.
        try:
            from app.modules.commcalc.router import _fin_gate as _fg
            gate, ucfg = _fg()
            acc_fn = gate.accessory_predicate(client, org_id) if gate is not None else None
        except Exception as e:
            print("declared-vs-captured: unit gate unavailable, falling back:", e)
            gate, ucfg, acc_fn = None, {}, None

    try:
        d0 = _date.fromisoformat(str(date_from)[:10])
        d1 = _date.fromisoformat(str(date_to)[:10])
    except ValueError:
        raise HTTPException(400, "date_from and date_to must be YYYY-MM-DD")
    if d1 < d0:
        raise HTTPException(400, "date_to is before date_from")
    if (d1 - d0).days > 92:
        raise HTTPException(400, "Pick a range of 92 days or fewer.")

    code_want = str(store_code or "").strip()
    store_idx = _counterpart_store_index(client, org_id) if "financing" in kinds else {}
    # WHICH SIDE OF THE SALES PAIR ANSWERED, accumulated over the range (§CORE-17.3c). Read off the
    # selection that knows, never guessed, so the drill-down names the feed the figure came out of.
    out, feed_days, tables_seen = [], set(), set()
    day = d0
    while day <= d1:
        iso = day.isoformat()
        day += _td(days=1)
        rows, tables = _b2b_sales_rows_sourced(client, org_id, iso, _COUNTERPART_SALES_COLS)
        if not rows:
            continue                     # the feed was not loaded for this day — NOT a zero
        feed_days.add(iso)
        tables_seen.update(t for t in (tables or ()) if t)
        if "financing" in kinds and vendors:
            units, _notes, _considered = _finrep_vendor_units(
                rows, vendors, gate=gate, unit_cfg=ucfg, is_accessory=acc_fn)
            fold = {}
            for u in units:
                ck = "financing:" + str(u.get("vendor_key") or "")
                if ck not in want:
                    continue
                code = _counterpart_store_code(store_idx, u.get("store"))
                if code_want and code != code_want:
                    continue
                k = (iso, code, u.get("rep") or "", ck)
                f = fold.setdefault(k, {"units": 0, "amount": 0.0})
                f["units"] += 1
                f["amount"] = round(f["amount"] + float(u.get("amount") or 0.0), 2)
            for (dt, code, rep, ck), f in fold.items():
                out.append({"date": dt, "store_code": code, "rep": rep, "counterpart": ck,
                            "units": f["units"], "amount": f["amount"]})
        if "recon_class" in kinds:
            bb = (_b2b_day(client, org_id, iso) or {}).get("counts") or {}
            for code, c in bb.items():
                if code_want and code != code_want:
                    continue
                for ck, w in want.items():
                    if w["kind"] != "recon_class":
                        continue
                    n = int(c.get("activations" if w["ref"] == "activation" else "upgrades") or 0)
                    # Store grain: rep "" is the store's own figure, which is exactly how a
                    # store-declared category addresses itself on the declared side.
                    out.append({"date": iso, "store_code": code, "rep": "", "counterpart": ck,
                                "units": n, "amount": 0.0})
    return out, feed_days, status, tuple(sorted(tables_seen))


def _finrep_vendor_units(rows, vendors, **kw):
    """Indirection kept to ONE line so the lock harness can pin that this module never derives
    financed units itself — it dereferences `financing_report.vendor_units`, the derivation the
    Financing report and the payout share."""
    from app.modules.commcalc import financing_report as _finrep
    return _finrep.vendor_units(rows, vendors, **kw)


_STORE_INDEX_MEMO: dict = {}


def _counterpart_store_index(client, org_id):
    """The store index the FINANCING path already resolves its stores through
    (`financing_tiers.load_store_index`), memoised for the life of the process.

    Dereferenced rather than rebuilt so a financed unit lands on the SAME store_code in this report
    as it does in the Financing report — if they resolved differently, a rep's declaration would be
    compared against a store they did not sell at.
    """
    key = str(org_id)
    idx = _STORE_INDEX_MEMO.get(key)
    if idx is None:
        from app.modules.commcalc import financing_tiers as _fintier
        try:
            idx = _fintier.load_store_index(client, org_id) or {}
        except Exception as e:
            print("declared-vs-captured: store index unavailable:", e)
            idx = {}
        _STORE_INDEX_MEMO[key] = idx
    return idx


def _counterpart_store_code(store_index, raw_store):
    from app.modules.commcalc import financing_tiers as _fintier
    return _fintier.resolve_store_code(raw_store, store_index)


@router.get("/declared-vs-captured")
def declared_vs_captured(date_from: str, date_to: str = "", store_code: str = "",
                         rep: str = "", org_id: str = ORG_ID):
    """DID OUR SYSTEM CAPTURE THE SALES THE REP DECLARED? Per day x store x rep x category.

    Owner ask 2026-10-29: a rep is paid per Edge / per financing transaction, so what they declare at
    closing and what the sales feed captured have to agree — and when they do not, a manager needs to
    see which rep, which day and which of the two numbers is missing.

    Read-only. It computes nothing that is paid and it blocks no close: the worst verdict is
    `flagged`, the same posture mig 501's count recon has always had.

    A category only appears if it NAMES a feed counterpart (Count Fields → "Check against"). The ones
    that do not are returned in `not_reconciled` by name, so a category that is missing from the
    report is explained rather than silently absent."""
    require_org(org_id)
    client = sb()
    d_to = str(date_to or date_from)
    cat = _metric_catalog(client, org_id, with_tenders=False)
    cps = _declared_feed_recon.counterpart_keys(cat)
    if not cps:
        return {"date_from": str(date_from), "date_to": d_to, "store_code": store_code,
                "rows": [], "by_rep": [], "totals": _declared_feed_recon.totals([]),
                "metrics": [], "not_reconciled": [m["key"] for m in cat],
                "configured": False,
                "note": ("No declared category names a counterpart in the sales feed yet. Set one on "
                         "Count Fields (\"Check against\") — for financing, pick the vendor the "
                         "Financing report already uses, so this check and the payout can never "
                         "disagree.")}

    # The DECLARED side, through its own one home. `_declared_by_store_day` answers the store grain;
    # the per-EMPLOYEE grain this report needs comes from `metric_catalog.by_employee`, so both
    # grains are read rather than one being inferred from the other.
    declared_rows = []
    try:
        rows_q = (client.schema("commcalc").table("daily_closing").select("*")
                  .eq("org_id", org_id)
                  .gte("close_date", str(date_from)).lte("close_date", d_to))
        if store_code:
            rows_q = rows_q.eq("store_code", str(store_code))
        closings = rows_q.limit(20000).execute().data or []
    except Exception as e:
        print("declared-vs-captured: daily_closing read failed:", e)
        closings = []
    lines = _metric_lines(client, org_id, store_code, date_from, date_to=d_to, limit=50000)

    def _sk(r):
        return str((r or {}).get("store_code") or "").strip()

    def _dk(r):
        return str((r or {}).get("close_date") or "")[:10]

    # A STORE-DAY MAY HAVE SEVERAL CLOSING ROWS. In per-rep closing mode there is one
    # `daily_closing` row PER REP, and a store-level count is the SUM of them — so the rows are kept
    # as a LIST and folded, never keyed one-per-store-day. Keeping one of them would have reported a
    # store where three reps each declared two upgrades as having declared two, and accused it of
    # under-declaring four sales it had declared. (Caught 2026-10-29; `_declared_by_store_day` above
    # still keys one row per store-day for its own callers and is reported, not changed here.)
    keyed: dict = {}
    for r in closings:
        keyed.setdefault((_sk(r), _dk(r)), {"rows": [], "lines": []})["rows"].append(r)
    for ln in lines:
        keyed.setdefault((_sk(ln), _dk(ln)), {"rows": [], "lines": []})["lines"].append(ln)
    for (code, dt), pair in keyed.items():
        if not dt:
            continue
        per_emp = _metrics.by_employee(cat, pair["lines"])
        for who, metrics in per_emp.items():
            for mk, v in metrics.items():
                declared_rows.append({"date": dt, "store_code": code, "rep": who,
                                      "metric_key": mk, "units": v.get("units"),
                                      "amount": v.get("amount")})
        # The store's OWN declarations (rep ""), so a store-declared category reconciles at the
        # grain it was declared at instead of being attributed to whoever submitted the closing.
        # Each closing row is folded through the ONE reader and the results SUMMED; the metric lines
        # ride the first fold only, so a per-store-day line is never counted once per rep row.
        folds = [_metrics.declared(cat, r, pair["lines"] if i == 0 else None) or {}
                 for i, r in enumerate(pair["rows"])] or \
                [_metrics.declared(cat, None, pair["lines"]) or {}]
        for mk in _metrics.keys(cat):
            if _metrics.is_employee_declared(cat, mk):
                continue
            seen = [f.get(mk) or {} for f in folds]
            if not any(e.get("declared") for e in seen):
                continue
            declared_rows.append({
                "date": dt, "store_code": code, "rep": "", "metric_key": mk,
                "units": sum(_int(e.get("units")) for e in seen),
                "amount": round(sum(_money(e.get("amount")) for e in seen), 2)})

    captured, feed_days, status, sales_tables = _counterpart_captured(
        client, org_id, date_from, d_to, cps, store_code=store_code)

    # A per-EMPLOYEE category whose counterpart only answers per STORE cannot be checked, and says so
    # rather than reporting the store's figure against one person's declaration.
    for m in _declared_feed_recon.reconciled_metrics(cat):
        cp = _declared_feed_recon.counterpart_of(m)
        if cp["kind"] == "recon_class" and _metrics.is_employee_declared(cat, m["key"]):
            ck = _declared_feed_recon.counterpart_key(cp)
            status.setdefault(ck, {"status": "store_grain_only",
                                   "note": ("the sales feed answers this count per store, not per "
                                            "person, so a per-employee declaration cannot be "
                                            "checked against it")})

    # Tolerances are the TENANT's, taken off the strictest category in play rather than a constant.
    ut = [m.get("feed_units_tolerance") for m in _declared_feed_recon.reconciled_metrics(cat)
          if m.get("feed_units_tolerance") is not None]
    at = [m.get("feed_amount_tolerance") for m in _declared_feed_recon.reconciled_metrics(cat)
          if m.get("feed_amount_tolerance") is not None]
    out = _declared_feed_recon.reconcile(
        cat, declared=declared_rows, captured=captured, feed_days=feed_days,
        counterpart_status=status,
        units_tolerance=(min(ut) if ut else 0),
        amount_tolerance=(min(at) if at else 0.0))
    if rep:
        want = _declared_feed_recon.person_key(rep)
        out["rows"] = [r for r in out["rows"] if r["rep_key"] == want]
        out["by_rep"] = [r for r in out["by_rep"] if r["rep_key"] == want]
        out["totals"] = _declared_feed_recon.totals(out["rows"])
    # THE SERVED PANELS (§CORE-17). TWO, because the two figures are Σ over the same row out of
    # DIFFERENT feeds — which is this report's whole subject. The verdict COUNTS get none: the table
    # below them is that list, one row per finding (§CORE-17.3h's sibling).
    out["drilldown"] = _declared_feed_drilldown.panels(
        out["rows"], out["totals"], sales_tables=sales_tables)
    out.update({"date_from": str(date_from), "date_to": d_to, "store_code": store_code,
                "rep": rep, "configured": True,
                "feed_days": sorted(feed_days), "sales_tables": list(sales_tables),
                "counterpart_status": status,
                "severity_note": ("Informational. Nothing here blocks a close or changes what anyone "
                                  "is paid; a gap is a question for a manager, in either direction.")})
    return out


# ── Reconciliation sheet: every day's closing-vs-B2B errors over a period ────────────────────
# ── ePay bill-payment reconciliation: declared (closing) vs sales (by tender) vs bank-deposited ──────
_EPAY_CATS = {"bill payments", "other carr. payments", "other carr payments", "bill payment"}
_EPAY_KWS = ("epay", "rtr", "refill", "recharge", "wallet funding", "access charge",
             "top up", "topup", "airtime", "bill pay")


def _is_epay(dept, cat, product):
    if (cat or "").strip().lower() in _EPAY_CATS:
        return True
    p = (product or "").strip().lower()
    return bool(p) and any(k in p for k in _EPAY_KWS)


def _epay_sales_by_store(client, org_id, date, store=None):
    """({store_code: {cash, credit, acima}}, sales tables read) — bill-payment (ePay) sales $ per store,
    SPLIT BY TENDER. Best-effort: identifies bill-payment lines by category or product keyword, then
    buckets ext_price by tender. The second element is the sales-pair side(s) that actually answered
    (§CORE-17.3c), dereferenced from `_b2b_sales_rows_sourced` so this never re-derives it."""
    resolve = _addr_resolver(client, org_id)
    tables = ()
    try:
        rows, tables = _b2b_sales_rows_sourced(
            client, org_id, date,
            "store,department,category,product_desc,tender_type,ext_price,voided,trans_type")
    except Exception:
        rows = []
    out = {}
    for r in rows:
        if str(r.get("voided") or "").strip().lower() in ("true", "yes", "1", "voided", "void"):
            continue
        if str(r.get("trans_type") or "").strip() == "Return":
            continue
        if not _is_epay(r.get("department"), r.get("category"), r.get("product_desc")):
            continue
        canon = _canon_tender(r.get("tender_type"))
        bucket = "cash" if canon == "cash" else ("credit" if canon in ("credit", "ext_cc") else ("acima" if canon == "acima" else None))
        if not bucket:
            continue
        code = resolve(r.get("store")) or (r.get("store") or "?")
        if store and code != store:
            continue
        out.setdefault(code, {"cash": 0.0, "credit": 0.0, "acima": 0.0})[bucket] += _f(r.get("ext_price"))
    return out, tables


# ── Bank-deposit slip OCR + configurable match target (mig 502, retail-ops-7 item 3) ─────────────
_DEPOSIT_MATCH_TARGETS = ("bill_payment_cash", "store_cash", "total_cash")
# The tenant row still overrides (RULE TWO); its HOUSE DEFAULT is now DEREFERENCED rather than
# copied -- a literal here was the fifth private answer to "which model" (index CORE-122).
_DEFAULT_OCR_MODEL = None   # resolved per call; tenant-overridable (never hard-wired
                                                    # into a payout/money-COMPUTATION path — display/verify only)


def _deposit_config(client, org_id: str) -> dict:
    """Per-tenant bank-deposit OCR settings (mig 502) + the Cash Deposit Recon default adjustment
    toggles (mig 509 — OWNER 2026-08-05: all default False/excluded). Missing table/row -> the
    documented defaults, so an un-configured tenant still gets OCR verification + the excluded-by-
    default recon behaviour."""
    try:
        rows = (client.schema("commcalc").table("closing_deposit_config").select("*")
                .eq("org_id", org_id).limit(1).execute().data) or []
    except Exception:
        rows = []
    c = rows[0] if rows else {}
    target = (c.get("match_target") or "total_cash").strip()
    if target not in _DEPOSIT_MATCH_TARGETS:
        target = "total_cash"
    return {"match_target": target, "ocr_model": ((c.get("ocr_model") or "").strip()
                          or _ai_model.resolve("closing_deposit_slip_ocr")),
            "include_expenses_default": bool(c.get("include_expenses_default")),
            "include_bill_payments_default": bool(c.get("include_bill_payments_default")),
            "include_other_adj_default": bool(c.get("include_other_adj_default"))}


def _bank_deposit_declared(client, org_id: str, store_code: str, close_date: str, target: str):
    """The declared-cash basis a bank deposit is checked against, per the tenant's configured
    match_target — computed from the SAME daily_closing tender figures every other closing recon
    surface already uses (never re-derives/adjusts a dollar amount, only picks WHICH already-computed
    figure to compare):
      bill_payment_cash = sum(epay_on_cash)          — ePay/bill-payment cash only (a subset)
      store_cash        = sum(t_cash) - sum(epay_on_cash) — register cash, excluding the epay portion
      total_cash        = sum(t_cash)                — everything declared as cash (the full envelope; DEFAULT)
    EEP (mig 506/507): for `total_cash`/`store_cash` (the two targets that represent the PHYSICAL
    envelope), the result is additionally NETTED against that (store, date)'s approved closing_expense
    lines + envelope_withdrawal amounts — cash actually taken out of the envelope before it ever
    reaches the bank must reduce what's left to deposit. `bill_payment_cash` is a separate ePay
    reconciliation leg (not the physical cash envelope) and is left unnetted. Empty/pre-migration
    history nets to 0 -> byte-identical to today. Returns (amount, rep_row_count)."""
    # retail-ops Cash Deposit Recon package (mig 509): the raw (t_cash, epay_on_cash) sum below is now
    # read via deposit_recon.closing_cash_raw_by_store_day — the SAME single-source-of-truth reader the
    # new /closing/deposit-recon report uses — instead of a second inline query+loop. Byte-identical
    # (target is always pre-validated to one of the 3 real values by _deposit_config before it reaches
    # here, so cash_for_basis's "manual -> 0" branch is unreachable from this call site).
    raw = deposit_recon.closing_cash_raw_by_store_day(client, org_id, close_date, close_date,
                                                        store_codes=[store_code])
    agg = raw.get((store_code, str(close_date)), {"t_cash": 0.0, "epay_cash": 0.0, "rows": 0})
    total = deposit_recon.cash_for_basis(agg["t_cash"], agg["epay_cash"], target)
    if target in ("total_cash", "store_cash"):
        exp_by_row, exp_by_sd = _envelope.approved_expense_totals(client, org_id, date_from=close_date,
                                                                  date_to=close_date, store_codes=[store_code])
        wd_by_row, wd_by_sd = _envelope.withdrawal_totals(client, org_id, date_from=close_date,
                                                          date_to=close_date, store_codes=[store_code])
        total = _envelope.net_store_day(total, store_code, close_date, exp_by_sd, wd_by_sd)
    return round(total, 2), agg["rows"]


# Event-loop safety limits for the ONE outbound AI call this module makes on a live request path
# (mirrors helpdesk's ai-assist 2026-07-30 SEV-1 fix: `Anthropic(` used synchronously inside an
# `async def` FastAPI endpoint blocks the WHOLE uvicorn event loop for the entire HTTP call — the SDK
# defaults to a 600s timeout with 2 automatic retries, so one stalled OCR call would have frozen every
# endpoint, not just this one. Env-tunable so the operator can widen/narrow with no deploy; a garbage
# env value falls back to the coded default rather than breaking module import.
try:
    CLOSING_OCR_TIMEOUT_S = max(1.0, float(os.getenv("CLOSING_OCR_TIMEOUT_S") or 30))
except Exception:
    CLOSING_OCR_TIMEOUT_S = 30.0
try:
    CLOSING_OCR_MAX_RETRIES = max(0, int(os.getenv("CLOSING_OCR_MAX_RETRIES") or 1))
except Exception:
    CLOSING_OCR_MAX_RETRIES = 1


async def _ocr_bank_deposit_slip(raw: bytes, ext: str, model: str):
    """Read {amount, date, bank_name} off a bank DEPOSIT SLIP with Claude vision (reuses the account
    module's Anthropic client pattern — see account/engine.py). Returns (amount_or_None, detail_dict,
    status) where status is one of: 'ocr_unavailable' (no key / lib missing — degrade to manual entry),
    'unreadable' (ran but couldn't extract an amount), or None (amount extracted; caller classifies
    matched/mismatch/pending once it knows the declared basis).

    ASYNC + AWAITED on purpose (2026-07-31, sync-in-async freeze-class hardening): the ONLY caller,
    `bank_deposit`, is `async def`, so the OLD synchronous vision-model call ran directly ON the event
    loop and would have frozen every other in-flight request for the duration of the call (worst case
    ~600s x 2 retries). Do NOT reintroduce the SYNC client here.
    """
    if not settings.ANTHROPIC_API_KEY or not raw:
        return None, {"skipped": "ANTHROPIC_API_KEY not set — enter the deposit amount manually"}, "ocr_unavailable"
    try:
        from anthropic import AsyncAnthropic
    except Exception as e:
        return None, {"skipped": f"anthropic library not installed: {e}"}, "ocr_unavailable"
    try:
        import json as _json
        # WHAT THESE BYTES ARE — sniffed by the one home, never guessed from the extension
        # (index §CORE-20.10). A deposit slip photographed on a phone can arrive as HEIC, and a
        # media type that does not match the bytes is refused by the provider before it reads
        # anything, with nothing in the trail to say so. Asked BEFORE the client is built, so an
        # unreadable file costs nothing at all.
        media = _upload_format.vision_media_type(raw)
        if not media or _upload_format.vision_too_large(len(raw)):
            detected = _upload_format.sniff(raw) or (str(ext).lower().strip(".") or None)
            return None, {"skipped": "unreadable_photo_format",
                          "refused_because": (_upload_format.vision_refusal_sentence(detected)
                                              if not media else "This photo is too large to read."),
                          "detected_format": detected}, "ocr_unavailable"
        cli = AsyncAnthropic(api_key=settings.ANTHROPIC_API_KEY,
                             timeout=CLOSING_OCR_TIMEOUT_S, max_retries=CLOSING_OCR_MAX_RETRIES)
        b64 = base64.b64encode(raw).decode("ascii")
        msg = await cli.messages.create(
            model=model, max_tokens=300,
            messages=[{"role": "user", "content": [
                {"type": "image", "source": {"type": "base64", "media_type": media, "data": b64}},
                {"type": "text", "text": "This is a bank DEPOSIT SLIP. Return ONLY compact JSON: "
                 '{"amount": <number|null>, "date": "<YYYY-MM-DD|null>", "bank_name": "<string|null>"}. '
                 "amount is the TOTAL amount deposited (no $ or commas). If any field is unreadable, use null."}]}])
        from app.modules.billing import ai_meter as _ai_meter
        _ai_meter.record("closing_deposit_slip_ocr", model, msg)  # usage metering only (mig 972/973) — no auth implication
        text = "".join(getattr(b, "text", "") for b in msg.content) if msg.content else ""
        text = text.strip()
        if text.startswith("```"):
            text = text.strip("`").split("\n", 1)[-1]
        data = _json.loads(text[text.find("{"): text.rfind("}") + 1])
        amt = data.get("amount")
        return (float(amt) if amt is not None else None), data, (None if amt is not None else "unreadable")
    except Exception as e:
        # anthropic.APITimeoutError / APIConnectionError subclass Exception, so a timeout/connection
        # failure already lands here with no extra import — same graceful "unreadable" degrade as any
        # other OCR failure, never a raised exception back to the caller.
        return None, {"error": str(e)[:200]}, "unreadable"


@router.get("/deposit-config")
def get_deposit_config(org_id: str = ORG_ID):
    cfg = _deposit_config(sb(), org_id)
    cfg["anthropic_configured"] = bool(settings.ANTHROPIC_API_KEY)
    cfg["match_targets"] = list(_DEPOSIT_MATCH_TARGETS)
    return cfg


class PutDepositConfigIn(LaxModel):
    match_target: Any = None
    ocr_model: Any = None
    include_expenses_default: Any = None
    include_bill_payments_default: Any = None
    include_other_adj_default: Any = None


@router.put("/deposit-config")
def put_deposit_config(body: PutDepositConfigIn, org_id: str = ORG_ID, authorization: str = Header(default="")):
    """2026-07-26 settings audit: this was the ONE gap already flagged by a prior Gate-1 review
    ('deposit-config PUT ungated = SETTING_AREAS doctrine gap') — closed the same way as the other
    closing settings writes."""
    if not _can_edit_closing_setting(_caller_perms(sb(), authorization)):
        raise HTTPException(403, "Editing deposit-recon configuration is permission-restricted.")
    target = (body.match_target or "total_cash").strip()
    if target not in _DEPOSIT_MATCH_TARGETS:
        raise HTTPException(400, f"match_target must be one of {_DEPOSIT_MATCH_TARGETS}")
    row = {"org_id": org_id, "match_target": target, "updated_at": _now()}
    model = (body.ocr_model or "").strip()
    if model:
        row["ocr_model"] = model
    # mig 509 — Cash Deposit Recon default adjustment toggles (org-level "excluded by default";
    # the report itself can override per-run without touching this config). Only written when the
    # caller explicitly sends the key, so a plain OCR-settings save from the old UI never resets them.
    for k in ("include_expenses_default", "include_bill_payments_default", "include_other_adj_default"):
        if k in body.model_fields_set:
            row[k] = bool(getattr(body, k))
    try:
        sb().schema("commcalc").table("closing_deposit_config").upsert(row, on_conflict="org_id").execute()
    except Exception:
        raise HTTPException(400, "run migration 502 first (commcalc.closing_deposit_config)")
    return get_deposit_config(org_id)


class BankDepositIn(LaxModel):
    close_date: Any = None
    store_code: Any = None
    category_id: Any = None
    store_name: Any = None
    store_address: Any = None
    employee_name: Any = None
    amount: Any = None
    receipt_path: Any = None
    receipt: Any = None
    handed_to: Any = None
    note: Any = None
    short_reason: Any = None
    parent_deposit_id: Any = None
    will_deposit_more: Any = None
    slip: Any = None
    manual_confirmed: Any = None
    include_expenses: Any = None
    include_bill_payments: Any = None
    include_other_adj: Any = None


@router.post("/bank-deposit")
async def bank_deposit(body: BankDepositIn, org_id: str = ORG_ID, authorization: str = Header(default="")):
    """Record a bank deposit (ePay cash / store cash reps collected and deposited). One row per
    deposit; reconciled vs the tenant's CONFIGURED declared-cash basis (bill_payment_cash | store_cash |
    total_cash — see /closing/deposit-config). Accepts EITHER an already-uploaded `receipt_path` OR an
    inline `slip` (data URL) to upload now — if a slip is provided and no `amount`, Claude vision OCRs
    it (mig 502). OCR NEVER blocks the deposit from saving and NEVER silently swallows a mismatch — a
    mismatch is stored honestly on the row (`ocr_match`) and alerted (scope 'deposit_mismatch'), for
    management review, never auto-corrected. Missing key/lib -> 'ocr_unavailable', with `manual_confirmed`
    as the degrade path (a human checks the box after eyeballing the slip themselves).

    Cash Deposit Recon (mig 509, OWNER 2026-08-05) — ADDITIVE, fully backward compatible: a caller that
    omits every new field behaves byte-identically to before (category_id stays NULL = "uncategorized",
    no expected/short computation attempted). New, optional inputs:
      category_id       — one of GET /closing/deposit-categories' rows (pick-don't-type on the frontend).
      parent_deposit_id — set when this is a SUPPLEMENTAL deposit against an earlier short one for the
                          same (store, day, category). This endpoint is ALREADY a bare `.insert()` with
                          no upsert — a supplemental deposit is a NEW row by construction; nothing here
                          ever updates/overwrites a prior deposit's amount.
      short_reason / will_deposit_more — captured by the frontend's short-deposit modal; persisted with
                          THIS deposit row (the original or the supplemental, whichever the caller is
                          submitting for).
      include_expenses / include_bill_payments / include_other_adj — override the org's configured
                          recon defaults (`closing_deposit_config`) for THIS one deposit's short/over
                          determination only; omitted -> the org defaults apply (all False out of the
                          box, i.e. "excluded by default" exactly as the owner specified).
    Response gains `recon`: {category_id, category_name, basis, expected_deposit, cash_collected,
    total_deposited_today (this category, this store/day, ACROSS every deposit incl. this one),
    variance, status, is_short, remaining_short} — the frontend's short-deposit-modal trigger. Degrades
    to `recon: None` when store/date/category can't be resolved (e.g. no category picked) or mig 509
    hasn't run — never blocks the deposit from saving either way."""
    require_org(org_id)
    client = sb()
    d = _date(body.close_date) or body.close_date
    store = (body.store_code or "").strip() or None
    cat_id = (body.category_id or "").strip() or None
    cat = deposit_recon.category_by_id(client, org_id, cat_id) if cat_id else None
    row = {"org_id": org_id, "close_date": d, "period": (str(d)[:7] if d else None),
           "store_code": store,
           "store_address": body.store_name or body.store_address,
           "employee_name": (body.employee_name or "").strip() or None,
           "amount": _money(body.amount),
           "receipt_path": body.receipt_path or body.receipt or None,
           "handed_to": (body.handed_to or "").strip() or None,
           "note": (body.note or "").strip() or None,
           "category_id": cat.get("id") if cat else None,
           "category_name": cat.get("name") if cat else None,
           "short_reason": (body.short_reason or "").strip() or None,
           "is_supplemental": bool(body.parent_deposit_id),
           "parent_deposit_id": (body.parent_deposit_id or "").strip() or None,
           "will_deposit_more": bool(body.will_deposit_more) if "will_deposit_more" in body.model_fields_set else None,
           "recorded_by": _caller_email(client, authorization)}

    cfg = _deposit_config(client, org_id)
    ocr_amount, ocr_detail, ocr_status = None, None, "pending"
    slip = body.slip
    if slip and "," in str(slip):
        try:
            header, b64 = str(slip).split(",", 1)
            raw = base64.b64decode(b64)
            ext = "png" if "png" in header else "jpg"
            path = _upload_envelope(org_id, slip)   # reuse the private closing-envelopes bucket
            if path:
                row["receipt_path"] = path
            ocr_amount, ocr_detail, ocr_status = await _ocr_bank_deposit_slip(raw, ext, cfg["ocr_model"])
        except Exception as e:
            ocr_detail, ocr_status = {"error": str(e)[:200]}, "unreadable"
    elif body.manual_confirmed:
        ocr_status = "manual_confirmed"

    declared_amount, _rep_n = (None, 0)
    if store and d:
        declared_amount, _rep_n = _bank_deposit_declared(client, org_id, store, d, cfg["match_target"])

    if ocr_amount is not None:
        if row["amount"] <= 0:
            row["amount"] = round(ocr_amount, 2)   # OCR fills the amount when the caller didn't type one
        ocr_status = ("matched" if abs(ocr_amount - declared_amount) <= 1.0 else "mismatch") \
            if declared_amount is not None else "pending"   # nothing to compare against yet -> honest pending, not a verdict

    # ── Cash Deposit Recon (mig 509): compute this category's expected/short state, best-effort. Only
    # attempted when a category was actually picked — an "uncategorized" deposit (category_id omitted,
    # the pre-509 default) gets no recon block, exactly the old behaviour.
    recon_block = None
    include_expenses = bool(body.include_expenses if "include_expenses" in body.model_fields_set else cfg["include_expenses_default"])
    include_bill_payments = bool(body.include_bill_payments if "include_bill_payments" in body.model_fields_set else cfg["include_bill_payments_default"])
    include_other_adj = bool(body.include_other_adj if "include_other_adj" in body.model_fields_set else cfg["include_other_adj_default"])
    if cat and store and d:
        try:
            raw = deposit_recon.closing_cash_raw_by_store_day(client, org_id, d, d, store_codes=[store])
            agg = raw.get((store, str(d)), {"t_cash": 0.0, "epay_cash": 0.0, "rows": 0})
            _e_row, exp_by_sd = _envelope.approved_expense_totals(client, org_id, date_from=d, date_to=d,
                                                                   store_codes=[store])
            expenses_amt = exp_by_sd.get((store, str(d)), 0.0)
            _adj_rows, adj_by_key = deposit_recon.load_other_adjustments(client, org_id, d, d, store_codes=[store])
            other_amt = adj_by_key.get((store, str(d), cat.get("id")), 0.0) + adj_by_key.get((store, str(d), None), 0.0)
            existing = (client.schema("commcalc").table("bank_deposit").select("amount")
                        .eq("org_id", org_id).eq("store_code", store).eq("close_date", d)
                        .eq("category_id", cat.get("id")).execute().data) or []
            grp = deposit_recon.build_deposit_group(existing + [{"amount": row["amount"], "created_at": "~new~"}])
            expected, adj_applied, gross = deposit_recon.expected_deposit(
                agg["t_cash"], agg["epay_cash"], cat.get("basis"), expenses_amt, agg["epay_cash"], other_amt,
                include_expenses, include_bill_payments, include_other_adj)
            variance = round(grp["total_deposited"] - expected, 2)
            status = deposit_recon.status_for(variance)
            row["expected_amount_recon"] = expected
            row["include_expenses"] = include_expenses
            row["include_bill_payments"] = include_bill_payments
            row["include_other_adj"] = include_other_adj
            recon_block = {"category_id": cat.get("id"), "category_name": cat.get("name"),
                           "basis": cat.get("basis"), "expected_deposit": expected, "cash_collected": gross,
                           "total_deposited_today": grp["total_deposited"], "variance": variance,
                           "status": status, "is_short": status == "short",
                           "remaining_short": deposit_recon.remaining_short(expected, grp["total_deposited"])}
        except Exception:
            recon_block = None

    row.update({
        "ocr_amount": ocr_amount,
        "ocr_date": (ocr_detail or {}).get("date") if isinstance(ocr_detail, dict) else None,
        "ocr_bank_name": (ocr_detail or {}).get("bank_name") if isinstance(ocr_detail, dict) else None,
        "ocr_match": ocr_status, "ocr_detail": ocr_detail, "match_target": cfg["match_target"],
        "declared_amount": declared_amount, "manual_confirmed": bool(body.manual_confirmed),
    })
    try:
        r = client.schema("commcalc").table("bank_deposit").insert(row).execute()
    except Exception:
        # mig 502/509 not yet run -> the newer columns don't exist on bank_deposit. Degrade to the
        # pre-502 row shape (receipt_path / amount / handed_to / note still save).
        for k in ("ocr_amount", "ocr_date", "ocr_bank_name", "ocr_match", "ocr_detail",
                  "match_target", "declared_amount", "manual_confirmed",
                  "category_id", "category_name", "short_reason", "is_supplemental",
                  "parent_deposit_id", "will_deposit_more", "recorded_by",
                  "expected_amount_recon", "include_expenses", "include_bill_payments", "include_other_adj"):
            row.pop(k, None)
        r = client.schema("commcalc").table("bank_deposit").insert(row).execute()
    saved = (r.data or [row])[0]

    if ocr_status == "mismatch":
        summary = (f"Bank deposit MISMATCH — {row.get('store_address') or store or '—'} on {d}: the slip "
                   f"reads {_usd(ocr_amount)} but {cfg['match_target'].replace('_', ' ')} was "
                   f"{_usd(declared_amount)} (off by {_usd(round((ocr_amount or 0) - (declared_amount or 0), 2))}). "
                   f"Needs management review — never auto-corrected.")
        try:
            await _send_alert(client, org_id, "deposit_mismatch", "⚠️ Bank deposit mismatch", summary,
                              ref_key=f"bankdep|{store}|{d}|{saved.get('id')}", store_code=store)
        except Exception:
            pass
    if recon_block and recon_block["is_short"]:
        try:
            await _send_alert(client, org_id, "deposit_short",
                              "⚠️ Cash deposit short",
                              (f"{row.get('store_address') or store or '—'} on {d} — {recon_block['category_name']}: "
                               f"deposited {_usd(recon_block['total_deposited_today'])} of an expected "
                               f"{_usd(recon_block['expected_deposit'])} (short by {_usd(recon_block['remaining_short'])})."),
                              ref_key=f"bankdep-short|{store}|{d}|{cat.get('id') if cat else ''}", store_code=store)
        except Exception:
            pass
    return {"ok": True, "row": saved, "ocr": ocr_detail, "ocr_match": ocr_status,
            "declared_amount": declared_amount, "match_target": cfg["match_target"], "recon": recon_block}


# ── Deposit categories + adjustment types/ledger (mig 509) — admin CRUD, mirrors expense-categories ──
@router.get("/deposit-categories")
def get_deposit_categories(org_id: str = ORG_ID):
    """The org's deposit/reconciliation categories (lazy-seeded 2 presets on first call). Consumed by
    the bank-deposit recording form's category picker, the deposit-recon report, and the admin page.

    EACH CATEGORY NOW CARRIES ITS SECTION (owner 2026-10-10) — which half of the Bank Deposit
    module it is recorded under, DERIVED from the basis it already declares
    (`deposit_recon.section_for_basis`, the one home), never stored twice and never matched on the
    category's NAME. The `sections` catalog beside it is the screen's whole vocabulary: the
    bill-payment section is named with the tenant's own processor term, so no carrier word is
    spelled in page copy (RULE TWO)."""
    require_org(org_id)
    client = sb()
    rows = deposit_recon.load_categories(client, org_id, active_only=False)
    for r in rows:
        r["section"] = deposit_recon.section_for_basis(r.get("basis"))
    return {"categories": rows, "basis_values": list(deposit_recon.BASIS_VALUES),
            "sections": deposit_recon.section_catalog(
                _carrier_term(client, org_id, envelope_report_mod.ENVELOPE_BASIS_TERM_KEY))}


class PutDepositCategoriesIn(LaxModel):
    categories: Any = None


@router.put("/deposit-categories")
def put_deposit_categories(payload: PutDepositCategoriesIn, org_id: str = ORG_ID, authorization: str = Header(default="")):
    """Full-replace-by-upsert save (mirrors /closing/expense-categories). Never deletes — deactivate
    instead, since already-posted bank_deposit/closing_deposit_adjustment rows reference a category id."""
    client = sb()
    if not _can_edit_closing_setting(_caller_perms(client, authorization)):
        raise HTTPException(403, "Editing deposit categories is permission-restricted.")
    cats = payload.categories or []
    ups, news = [], []
    for i, c in enumerate(cats):
        name = (c.get("name") or "").strip()
        if not name:
            continue
        row = {"org_id": org_id, "name": name, "basis": deposit_recon._normalize_basis(c.get("basis")),
               "is_preset": bool(c.get("is_preset")), "is_active": c.get("is_active", True) is not False,
               "sort_order": c.get("sort_order", i), "updated_at": _now()}
        if c.get("id"):
            row["id"] = c["id"]
            ups.append(row)
        else:
            news.append(row)
    try:
        if ups:
            client.schema("commcalc").table(deposit_recon.CAT_TABLE).upsert(ups, on_conflict="id").execute()
        if news:
            client.schema("commcalc").table(deposit_recon.CAT_TABLE).insert(news).execute()
    except Exception as e:
        raise HTTPException(500, f"could not save deposit categories (run migration 509?): {e}")
    return {"ok": True, "saved": len(ups) + len(news)}


@router.get("/deposit-adjustment-types")
def get_deposit_adjustment_types(org_id: str = ORG_ID):
    require_org(org_id)
    return {"types": deposit_recon.load_adjustment_types(sb(), org_id, active_only=False)}


class PutDepositAdjustmentTypesIn(LaxModel):
    types: Any = None


@router.put("/deposit-adjustment-types")
def put_deposit_adjustment_types(payload: PutDepositAdjustmentTypesIn, org_id: str = ORG_ID, authorization: str = Header(default="")):
    client = sb()
    if not _can_edit_closing_setting(_caller_perms(client, authorization)):
        raise HTTPException(403, "Editing deposit adjustment types is permission-restricted.")
    types = payload.types or []
    ups, news = [], []
    for i, t in enumerate(types):
        name = (t.get("name") or "").strip()
        if not name:
            continue
        row = {"org_id": org_id, "name": name, "is_active": t.get("is_active", True) is not False,
               "sort_order": t.get("sort_order", i), "updated_at": _now()}
        if t.get("id"):
            row["id"] = t["id"]
            ups.append(row)
        else:
            news.append(row)
    try:
        if ups:
            client.schema("commcalc").table(deposit_recon.ADJ_TYPE_TABLE).upsert(ups, on_conflict="id").execute()
        if news:
            client.schema("commcalc").table(deposit_recon.ADJ_TYPE_TABLE).insert(news).execute()
    except Exception as e:
        raise HTTPException(500, f"could not save adjustment types (run migration 509?): {e}")
    return {"ok": True, "saved": len(ups) + len(news)}


@router.get("/deposit-adjustments")
def list_deposit_adjustments(date_from: str = "", date_to: str = "", stores: str = "",
                             org_id: str = ORG_ID):
    """The manual 'other adjustment' ledger — the tenant-configured 3rd adjustment bucket (cash
    expenses / bill-payment cash are read live off closing_expense / epay_on_cash instead; this table
    is only the open-ended extra bucket)."""
    require_org(org_id)
    client = sb()
    d_from = _date(date_from) or date_from
    d_to = _date(date_to) or date_to
    if not d_from or not d_to:
        raise HTTPException(400, "date_from/date_to required (YYYY-MM-DD)")
    store_codes = [s.strip().upper() for s in stores.split(",") if s.strip()] or None
    rows, _by_key = deposit_recon.load_other_adjustments(client, org_id, str(d_from), str(d_to), store_codes)
    return {"rows": rows, "total": round(sum(_f(r.get("amount")) for r in rows), 2)}


class CreateDepositAdjustmentIn(LaxModel):
    close_date: Any = None
    amount: Any = None
    adjustment_type_id: Any = None
    adjustment_type_name: Any = None
    store_code: Any = None
    category_id: Any = None
    description: Any = None


@router.post("/deposit-adjustment")
def create_deposit_adjustment(payload: CreateDepositAdjustmentIn, org_id: str = ORG_ID, authorization: str = Header(default="")):
    """Record one manual 'other' adjustment line (store/day, amount, tenant-configured type,
    optionally tied to a specific deposit category). Org-stamped; never touches bank_deposit rows —
    picked up by GET /closing/deposit-recon's own read the next time that report runs."""
    require_org(org_id)
    client = sb()
    close_date = _date(payload.close_date)
    if not close_date:
        raise HTTPException(400, "valid close_date required")
    amt = _money(payload.amount)
    if amt <= 0:
        raise HTTPException(400, "Adjustment amount must be greater than zero.")
    atype = deposit_recon.adjustment_type_by_id(client, org_id, payload.adjustment_type_id)
    row = {"org_id": org_id, "store_code": (payload.store_code or "").strip() or None,
           "close_date": close_date, "adjustment_type_id": atype.get("id") if atype else None,
           "adjustment_type_name": atype.get("name") if atype else (payload.adjustment_type_name or "").strip() or None,
           "category_id": (payload.category_id or "").strip() or None,
           "amount": amt, "description": (payload.description or "").strip() or None,
           "created_by": _caller_email(client, authorization)}
    try:
        r = client.schema("commcalc").table(deposit_recon.ADJ_TABLE).insert(row).execute()
    except Exception as e:
        raise HTTPException(500, f"could not save adjustment (run migration 509?): {e}")
    return {"ok": True, "row": (r.data[0] if r.data else row)}


class UpdateBankDepositMetaIn(LaxModel):
    short_reason: Any = None
    will_deposit_more: Any = None
    # Money/identity fields are NOT editable here — declared so a caller that sends them is detected
    # (via model_fields_set) and rejected loudly, exactly as before.
    amount: Any = None
    category_id: Any = None
    close_date: Any = None
    store_code: Any = None
    expected_amount_recon: Any = None


@router.put("/bank-deposit/{deposit_id}")
def update_bank_deposit_meta(deposit_id: str, payload: UpdateBankDepositMetaIn, org_id: str = ORG_ID,
                             authorization: str = Header(default="")):
    """NARROW, metadata-only edit — short_reason / will_deposit_more ONLY. The short-deposit modal
    posts the reason a moment AFTER the deposit itself was recorded (the user hasn't typed it yet at
    POST time); this lets that text land on the SAME row, append-only on every money field (amount,
    category_id, expected_amount_recon are never accepted here — a 400 if the caller tries). Org-scoped
    on both the read-check and the write."""
    require_org(org_id)
    client = sb()
    for forbidden in ("amount", "category_id", "close_date", "store_code", "expected_amount_recon"):
        if forbidden in payload.model_fields_set:
            raise HTTPException(400, f"'{forbidden}' cannot be changed on an existing deposit — record a new (supplemental) deposit instead.")
    patch = {}
    if "short_reason" in payload.model_fields_set:
        patch["short_reason"] = (payload.short_reason or "").strip() or None
    if "will_deposit_more" in payload.model_fields_set:
        patch["will_deposit_more"] = bool(payload.will_deposit_more)
    if not patch:
        return {"ok": True, "updated": 0}
    try:
        r = (client.schema("commcalc").table("bank_deposit").update(patch)
             .eq("id", deposit_id).eq("org_id", org_id).execute())
    except Exception as e:
        raise HTTPException(500, f"could not update deposit (run migration 509?): {e}")
    return {"ok": True, "row": (r.data[0] if r.data else None)}


@router.get("/deposit-recon")
def deposit_recon_report(date: str = "", date_from: str = "", date_to: str = "", stores: str = "",
                         category_id: str = "", include_expenses: str = "", include_bill_payments: str = "",
                         include_other_adj: str = "", tolerance: float = 1.0,
                         authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Cash Deposit Reconciliation report (OWNER DIRECTIVE 2026-08-05) — for every (store, day) that has
    at least one recorded bank deposit in range, cross-checks cash COLLECTED (Daily Closing declared
    cash + the POS X-Report, where available) against cash DEPOSITED, per tenant-defined category, net
    of tenant-configurable adjustments (expenses / bill-payment cash / other — each EXCLUDED by default,
    per query param or the org's `closing_deposit_config` defaults). RULE FIVE standard filters (date
    range + store/market via `stores=`) + RULE FOUR exports (ReportShell on the frontend renders this
    payload directly). Manager-span keyset scoped, same precedent as every other closing report
    (retail-ops-26) — a DM only ever sees their own stores' deposits."""
    require_org(org_id)
    client = sb()
    d_from = _date(date_from or date)
    d_to = _date(date_to or date)
    if not d_from or not d_to:
        raise HTTPException(400, "date or date_from/date_to required (YYYY-MM-DD)")
    if str(d_from) > str(d_to):
        d_from, d_to = d_to, d_from
    store_codes = [s.strip().upper() for s in stores.split(",") if s.strip()] or None

    cfg = _deposit_config(client, org_id)

    def _tri(v, default):
        v = (v or "").strip().lower()
        if v in ("1", "true", "yes"):
            return True
        if v in ("0", "false", "no"):
            return False
        return default
    inc_exp = _tri(include_expenses, cfg["include_expenses_default"])
    inc_bill = _tri(include_bill_payments, cfg["include_bill_payments_default"])
    inc_other = _tri(include_other_adj, cfg["include_other_adj_default"])

    cats_all = deposit_recon.load_categories(client, org_id, active_only=True)
    if category_id:
        cats_all = [c for c in cats_all if str(c.get("id")) == category_id]
    active_cat_ids = {c.get("id") for c in cats_all}

    raw_by_sd = deposit_recon.closing_cash_raw_by_store_day(client, org_id, str(d_from), str(d_to), store_codes=store_codes)
    _exp_row, exp_by_sd = _envelope.approved_expense_totals(client, org_id, date_from=str(d_from),
                                                            date_to=str(d_to), store_codes=store_codes)
    _adj_rows, adj_by_key = deposit_recon.load_other_adjustments(client, org_id, str(d_from), str(d_to), store_codes)
    deposits = deposit_recon.bank_deposits_by_store_day(client, org_id, str(d_from), str(d_to), store_codes)

    # OWNER 2026-09-02 ("cash deposit capture should be shown as a separate line item under cash
    # deposit recon"): the deposit-disposition CAPTURES recorded through the pickup flow
    # (POST /pickup/deposit + billpay sibling — slip photo + OCR amount), per (store, day). Shown
    # as their OWN line item on each day block, NEVER summed into expected/deposited (those stay
    # commcalc.bank_deposit's — one number, one source; the capture is the slip-evidence side).
    # Days whose captures have no bank_deposit row don't create recon rows here (the report's
    # population stays "days with a recorded bank deposit", unchanged since 2026-08-05) — the
    # deposit-accountability board on the same page covers every captured day.
    from . import deposit_accountability as _da
    pickup_caps = _da.pickup_deposit_line(
        _accountability_pickup_rows(client, org_id, str(d_from), str(d_to)))

    from app.modules.storeops.router import scope_keyset, in_keyset
    ks = scope_keyset(authorization, org_id)
    sm = (client.schema("commcalc").table("store_mapping").select("store_code,store_address")
          .eq("org_id", org_id).execute().data) or []
    # Same dereference as the 3-way recon above — one home for "which store is this code".
    name_by_code = _store_identity.build_code_index(sm)

    by_store_day = {}
    for x in deposits:
        store = x.get("store_code") or ""
        if ks is not None and not in_keyset(ks, store, name_by_code.get(store)):
            continue
        key = (store, str(x.get("close_date") or ""))
        by_store_day.setdefault(key, []).append(x)

    xrep_cache = {}

    def _xrep_for(dstr):
        if dstr not in xrep_cache:
            xrep_cache[dstr] = _xreport_tenders_by_store(client, org_id, dstr)
        return xrep_cache[dstr]

    out_days = []
    for (store, dstr), drows in by_store_day.items():
        agg = raw_by_sd.get((store, dstr), {"t_cash": 0.0, "epay_cash": 0.0, "rows": 0})
        xrep_store = _xrep_for(dstr).get(store)
        expenses_amt = exp_by_sd.get((store, dstr), 0.0)
        bill_amt = agg["epay_cash"]

        by_cat = {}
        for x in drows:
            by_cat.setdefault(x.get("category_id"), []).append(x)

        cat_blocks = []
        for cat in cats_all:
            cid = cat.get("id")
            crows = by_cat.get(cid, [])
            other_amt = round(adj_by_key.get((store, dstr, cid), 0.0) + adj_by_key.get((store, dstr, None), 0.0), 2)
            cat_blocks.append(deposit_recon.assemble_category_block(
                cat, agg["t_cash"], agg["epay_cash"], expenses_amt, bill_amt, other_amt,
                inc_exp, inc_bill, inc_other, crows, tolerance))

        uncategorized_rows = [x for cid, rows_ in by_cat.items() if cid not in active_cat_ids for x in rows_]
        uncategorized = None
        if uncategorized_rows:
            grp = deposit_recon.build_deposit_group(uncategorized_rows)
            uncategorized = {"category_id": None, "category_name": "Uncategorized", "basis": None,
                             # no declared basis ⇒ no section can be derived; shown in its own
                             # group, counted in neither cash nor bill-pay (never guessed).
                             "section": deposit_recon.SECTION_OTHER,
                             "total_deposited": grp["total_deposited"], "deposits": grp["deposits"]}

        day_total_deposited = round(sum(b["total_deposited"] for b in cat_blocks) +
                                     (uncategorized["total_deposited"] if uncategorized else 0.0), 2)
        day_total_expected = round(sum(b["expected_deposit"] for b in cat_blocks), 2)
        day_variance = round(day_total_deposited - day_total_expected, 2)
        cap = pickup_caps.get((store, dstr))
        if cap:
            cap = dict(cap)
            cap["deposits"] = [
                {**d, "deposit_slip_url": (_signed_envelope(d.get("deposit_slip_path"))
                                           if d.get("deposit_slip_path") else None),
                 "deposit_slip_path": None}
                for d in cap.get("deposits") or []]
        out_days.append({
            "store_code": store, "store_address": name_by_code.get(store) or store, "close_date": dstr,
            "closing_cash_total": agg["t_cash"],
            "xreport_cash": (xrep_store or {}).get("cash") if xrep_store else None,
            "xreport_available": bool(xrep_store),
            # the pickup-flow deposit CAPTURE for this store-day — its own separate line item
            # (owner 2026-09-02); None when no capture was recorded through the pickup flow.
            "pickup_deposit": cap,
            "categories": cat_blocks, "uncategorized": uncategorized,
            "day_total": {"deposited": day_total_deposited, "expected": day_total_expected,
                         "variance": day_variance, "status": deposit_recon.status_for(day_variance, tolerance)},
        })
    out_days.sort(key=lambda r: (r["close_date"], r["store_address"] or ""), reverse=True)
    for _c in cats_all:
        _c["section"] = deposit_recon.section_for_basis(_c.get("basis"))
    return {"date_from": str(d_from), "date_to": str(d_to), "days": out_days, "categories": cats_all,
            # The Bank Deposit module's section vocabulary, served so the screen spells no basis
            # word and no processor name of its own (the stage_catalog precedent, §48).
            "sections": deposit_recon.section_catalog(
                _carrier_term(client, org_id, envelope_report_mod.ENVELOPE_BASIS_TERM_KEY)),
            "tender_basis": tender_basis_info(client, org_id),
            "toggles": {"include_expenses": inc_exp, "include_bill_payments": inc_bill, "include_other_adj": inc_other},
            "tolerance": tolerance}


@router.get("/epay-recon")
def epay_recon(date: str, store: str = None, tolerance: float = 1.0,
               authorization: str = Header(default=""), org_id: str = ORG_ID):
    """ePay bill-payment reconciliation for a day, per store: DECLARED ePay (closing epay_on_* fields) vs
    ACTUAL bill-payments from sales (by tender) vs BANK-DEPOSITED (bank_deposit receipts). The headline
    variance is declared ePay CASH vs what was deposited in the bank."""
    require_org(org_id)
    client = sb()
    d = _date(date)
    if not d:
        raise HTTPException(400, "valid date required (YYYY-MM-DD)")
    # retail-ops-26 (cross-endpoint audit, PACKAGE C): this endpoint had ZERO manager-span keyset
    # enforcement -- gated below on `codes` (covers BOTH the org-wide listing case AND a scoped viewer
    # passing an explicit out-of-span `store=` directly).
    from app.modules.storeops.router import scope_keyset, in_keyset
    ks = scope_keyset(authorization, org_id)

    def _dc(cols):
        q = client.schema("commcalc").table("daily_closing").select(cols).eq("org_id", org_id).eq("close_date", d)
        if store:
            q = q.eq("store_code", store)
        return q.limit(50000).execute().data or []
    try:
        drows = _dc("store_code,store_address,employee_name,epay_on_cash,epay_on_credit,epay_on_acima")
    except Exception:
        drows = []   # mig 106 not run yet
    declared = {}
    for r in drows:
        code = r.get("store_code") or "?"
        s = declared.setdefault(code, {"store_address": r.get("store_address"), "cash": 0.0, "credit": 0.0, "acima": 0.0, "reps": []})
        c, cr, a = _f(r.get("epay_on_cash")), _f(r.get("epay_on_credit")), _f(r.get("epay_on_acima"))
        s["cash"] += c; s["credit"] += cr; s["acima"] += a
        s["reps"].append({"employee_name": r.get("employee_name"), "cash": round(c, 2), "credit": round(cr, 2), "acima": round(a, 2)})

    bank = {}
    _BANK_COLS_BASE = "store_code,amount,receipt_path,employee_name,handed_to,note"
    _BANK_COLS_OCR = _BANK_COLS_BASE + ",ocr_amount,ocr_match,ocr_date,ocr_bank_name,match_target,declared_amount"

    def _bq(cols):
        q = client.schema("commcalc").table("bank_deposit").select(cols).eq("org_id", org_id).eq("close_date", d)
        return q.eq("store_code", store) if store else q
    try:
        _brows = _bq(_BANK_COLS_OCR).limit(50000).execute().data or []
    except Exception:
        try:
            _brows = _bq(_BANK_COLS_BASE).limit(50000).execute().data or []   # mig 502 OCR columns not run yet
        except Exception:
            _brows = []   # mig 107 not run yet
    for r in _brows:
        code = r.get("store_code") or "?"
        b = bank.setdefault(code, {"amount": 0.0, "deposits": []})
        b["amount"] += _f(r.get("amount"))
        b["deposits"].append({"amount": round(_f(r.get("amount")), 2), "receipt_path": r.get("receipt_path"),
                              "employee_name": r.get("employee_name"), "handed_to": r.get("handed_to"), "note": r.get("note"),
                              "ocr_amount": r.get("ocr_amount"), "ocr_match": r.get("ocr_match"),
                              "ocr_date": r.get("ocr_date"), "ocr_bank_name": r.get("ocr_bank_name"),
                              "match_target": r.get("match_target"), "declared_amount": r.get("declared_amount")})

    sales, _sales_tables = _epay_sales_by_store(client, org_id, d, store)
    codes = [store] if store else sorted(set(declared) | set(bank) | set(sales))
    if ks is not None:
        codes = [c for c in codes if in_keyset(ks, c, (declared.get(c) or {}).get("store_address"))]
    out = []
    for code in codes:
        dec = declared.get(code, {"store_address": None, "cash": 0.0, "credit": 0.0, "acima": 0.0, "reps": []})
        bk = bank.get(code, {"amount": 0.0, "deposits": []})
        sl = sales.get(code, {"cash": 0.0, "credit": 0.0, "acima": 0.0})
        declared_cash, deposited = round(dec["cash"], 2), round(bk["amount"], 2)
        var = round(declared_cash - deposited, 2)
        out.append({
            "store_code": code, "store_address": dec["store_address"] or code, "close_date": d,
            "declared": {"cash": declared_cash, "credit": round(dec["credit"], 2), "acima": round(dec["acima"], 2)},
            "sales": {"cash": round(sl["cash"], 2), "credit": round(sl["credit"], 2), "acima": round(sl["acima"], 2)},
            "bank_deposited": deposited, "cash_variance": var, "flag": abs(var) > tolerance,
            "direction": ("short" if var > tolerance else "over" if var < -tolerance else "ok"),
            "reps": dec["reps"], "deposits": bk["deposits"],
        })
    out.sort(key=lambda x: -abs(x["cash_variance"]))
    _totals = {"declared_cash": round(sum(r["declared"]["cash"] for r in out), 2),
               "bank_deposited": round(sum(r["bank_deposited"] for r in out), 2),
               "sales_cash": round(sum(r["sales"]["cash"] for r in out), 2),
               "flagged": sum(1 for r in out if r["flag"]), "stores": len(out)}
    return {"date": d, "tolerance": tolerance, "rows": out, "totals": _totals,
            # §CORE-17: every tile names the store-days behind it. The sales leg's origin is the pair
            # side the read actually answered from, dereferenced — never guessed here.
            "drilldown": _day_recon_drilldown.epay_drilldowns(out, _totals, sales_tables=_sales_tables)}


@router.get("/accessory-recon")
def accessory_recon(date: str, store: str = None, tolerance: float = 1.0,
                    authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Accessory DECLARED (daily-closing acc_sale, per rep) vs ACTUAL accessory sales (B2B ext_price on
    accessory lines, per store) for a day — so management catches reps entering wrong accessory numbers.
    Accessory is NOT a tender, so this is its own tally (the tender total excludes it)."""
    require_org(org_id)
    client = sb()
    d = _date(date)
    if not d:
        raise HTTPException(400, "valid date required (YYYY-MM-DD)")
    # retail-ops-26 (cross-endpoint audit, PACKAGE C): same missing-keyset class, same fix.
    from app.modules.storeops.router import scope_keyset, in_keyset
    ks = scope_keyset(authorization, org_id)
    cq = (client.schema("commcalc").table("daily_closing")
          .select("store_code,store_address,employee_name,acc_sale")
          .eq("org_id", org_id).eq("close_date", d))
    if store:
        cq = cq.eq("store_code", store)
    declared = {}
    for r in (cq.limit(50000).execute().data or []):
        code = r.get("store_code") or "?"
        s = declared.setdefault(code, {"store_address": r.get("store_address"), "declared": 0.0, "reps": []})
        v = _f(r.get("acc_sale"))
        s["declared"] += v
        s["reps"].append({"employee_name": r.get("employee_name"), "acc_sale": round(v, 2)})
    # DM verified-correction overlay (TKT-1030, owner 2026-08-20): a verified DM accessory correction is
    # the authoritative store-day declared accessory (the per-rep breakdown stays raw). Best-effort.
    try:
        _ov = _verified_overlay.build_overlay_map(client, org_id, [d])
        if _ov:
            for _code, _s in declared.items():
                _dm = _ov.get((_verified_overlay._norm(_code), str(d)[:10]))
                if _dm and _dm.get("dm_acc_sale") is not None:
                    _s["declared"] = _verified_overlay._f(_dm["dm_acc_sale"])
    except Exception:
        pass
    b2b, _sales_tables = _b2b_money_by_store(client, org_id, d)
    codes = [store] if store else sorted(set(declared) | set(b2b))
    if ks is not None:
        codes = [c for c in codes if in_keyset(ks, c, (declared.get(c) or {}).get("store_address"))]
    out = []
    for code in codes:
        dec = declared.get(code, {"store_address": None, "declared": 0.0, "reps": []})
        actual = round(_f((b2b.get(code) or {}).get("acc_gross")), 2)
        declared_v = round(dec["declared"], 2)
        var = round(declared_v - actual, 2)
        out.append({
            "store_code": code, "store_address": dec["store_address"] or code, "close_date": d,
            "declared": declared_v, "actual": actual, "variance": var,
            "flag": abs(var) > tolerance,
            "direction": ("over" if var > tolerance else "under" if var < -tolerance else "ok"),
            "reps": sorted(dec["reps"], key=lambda x: -_f(x.get("acc_sale"))),
        })
    out.sort(key=lambda x: -abs(x["variance"]))
    _totals = {"declared": round(sum(r["declared"] for r in out), 2),
               "actual": round(sum(r["actual"] for r in out), 2),
               # The net variance is folded HERE, not on the screen. It was being recomputed in the
               # page as `declared - actual`, which is a second copy of a server fold and therefore
               # undrillable by construction (§CORE-17.3c).
               "variance": round(sum(r["variance"] for r in out), 2),
               "flagged": sum(1 for r in out if r["flag"]), "stores": len(out)}
    return {"date": d, "tolerance": tolerance, "rows": out, "totals": _totals,
            "drilldown": _day_recon_drilldown.accessory_drilldowns(
                out, _totals, sales_tables=_sales_tables)}


@router.get("/recon")
def closing_recon(period: str, market: str = None, tolerance: float = 1.0, authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Per-rep (money) + per-store (counts) reconciliation of declared closing vs B2B actuals for
    a YYYY-MM period. Returns one error row per discrepancy with severity block | flag, plus
    recon-pending rows where B2B isn't loaded / the rep didn't match B2B sales."""
    if not period:
        raise HTTPException(400, "period required (YYYY-MM)")
    client = sb()
    _pos = _pos_term(client, org_id)   # the tenant's POS name in copy (report_labels.pos_term)
    closing = (client.schema("commcalc").table("daily_closing").select("*")
               .eq("org_id", org_id).eq("period", period).limit(50000).execute().data) or []
    # The org's DECLARED tender axis, once per request — the required argument for "which of
    # this row's money is cash" (§29.15, owner report 2026-12-02).
    _recon_axis = _org_tender_axis(client, org_id)
    stores = _overlay_canonical_market(client, org_id,
             (client.schema("storeops").table("stores").select("store_code,address,market").eq("org_id", org_id).execute().data) or [])
    store_meta = {s.get("store_code"): s for s in stores if s.get("store_code")}
    _recon_market_set = _resolve_market_filter(market, None)
    # Configurable activation-count fields (mig 501) — same fallback-to-hardcoded-3 as closing_summary.
    from . import count_config
    _cdefs = count_config.load_count_config(client, org_id)
    _ckeys, _clabels, _crclass = count_config.count_axis(_cdefs)

    by_date = {}
    for r in closing:
        by_date.setdefault(r.get("close_date"), []).append(r)

    # Fan-out cap (closing-hardening 2026-07-30): this loop used to call the heavy _b2b_day() once
    # per distinct close_date in the period, UNCAPPED — ~31 calls for a full calendar month, this
    # endpoint's only real shape. Bounded + cached (day_cache) the same way closing_submissions
    # already bounds its own per-date _b2b_day replay — see _RECON_MAX_DATES. Dates beyond the cap
    # are never queried and their rows fall through to the SAME "no B2B data" pending path every date
    # already takes when _b2b_day genuinely has nothing loaded yet (day=None behaves exactly like
    # has_data=False below) — just tagged with a distinct "not_computed" status (this module's
    # existing vocabulary for "gate/recon couldn't be recomputed this request", already used by
    # closing_submissions/_closing_summary_for_date) instead of "recon_pending", so a capped-out date
    # is never confused with a genuinely-not-yet-loaded one. All_dates/date iteration order (most
    # recent first) is unchanged; for an in-cap period (<=_RECON_MAX_DATES distinct dates — every
    # real month) day_cache computes the exact same _b2b_day call, for the exact same dates, the code
    # simply reads it back from a dict instead of inline — the JSON response is byte-identical.
    all_dates = sorted((d for d in by_date if d), reverse=True)
    recon_dates = all_dates[:_RECON_MAX_DATES]
    recon_capped = len(all_dates) > _RECON_MAX_DATES
    day_cache = {d: _b2b_day(client, org_id, d) for d in recon_dates}

    errors = []
    blocks = flags = pending = 0
    for date in all_dates:
        day = day_cache.get(date)   # None ⇒ beyond the cap, never queried this request
        store_groups = {}
        for r in by_date[date]:
            store_groups.setdefault(r.get("store_code") or f"name:{r.get('store_name') or '—'}", []).append(r)
        for key, reps in store_groups.items():
            code = None if str(key).startswith("name:") else key
            meta = store_meta.get(code, {}) if code else {}
            # Shared market resolution (owner bug report 2026-09-02, same class as /pickups): the
            # recon page auto-applies a scope-'market' caller's raw grant, which for a multi-market
            # DM is the comma-joined string — the old exact (and case-sensitive) match dropped every
            # store. Set-match via _resolve_market_filter; blank-market stores keep their existing
            # behavior (dropped under an active filter — this is a read-only recon, not a cash list).
            if _recon_market_set and (meta.get("market") or "").casefold() not in _recon_market_set:
                continue
            addr = meta.get("address") or (reps[0].get("store_address") if reps else None) or (reps[0].get("store_name") if reps else None)
            for r in reps:
                emp = (r.get("employee_name") or "").strip()
                # ONE home for the declared drawer, both eras (owner bug 2026-10-02) — this site
                # used to spell the pre-mig-103 sum itself and read a mig-103+ row's drawer as 0.
                _lg = _row_declared_legs(r, _recon_axis)
                dcash = _lg["cash"]
                dcred = _lg["card"]
                repb = _rep_b2b(day, code, emp) if (code and day and day["has_data"]) else None
                if repb is None:
                    pending += 1
                    errors.append({"date": date, "store_code": code, "store_address": addr, "rep": emp or "—",
                                   "metric": "recon", "severity": "pending",
                                   "status": "recon_pending" if day is not None else "not_computed",
                                   "reason": f"{_pos} sales not loaded / rep not matched yet" if day is not None else
                                             f"Not recomputed this request — beyond the most recent {_RECON_MAX_DATES} "
                                             "closing dates for this period (recon_capped).",
                                   "declared": round(dcash + dcred, 2),
                                   "b2b": None, "variance": None})
                    continue
                for it in _money_issues(dcash, dcred, repb["cash"], repb["card"], tolerance, pos=_pos):
                    blocks += it["severity"] == "block"
                    flags += it["severity"] == "flag"
                    errors.append({"date": date, "store_code": code, "store_address": addr, "rep": emp or "—",
                                   "status": it["severity"], **it})
            # store-level count recon
            if code and day and day["has_data"] and code in day["counts"]:
                cnt = day["counts"][code]
                cl_act = sum(sum(count_config.row_value(x, k) for x in reps) for k in _ckeys if _crclass.get(k) == "activation")
                cl_upg = sum(sum(count_config.row_value(x, k) for x in reps) for k in _ckeys if _crclass.get(k) == "upgrade")
                for metric, dv, bv in (("activations", cl_act, cnt["activations"]), ("upgrades", cl_upg, cnt["upgrades"])):
                    if dv != bv:
                        flags += 1
                        errors.append({"date": date, "store_code": code, "store_address": addr, "rep": None,
                                       "metric": metric, "declared": dv, "b2b": bv, "variance": dv - bv,
                                       "severity": "flag", "status": "flag", "reason": f"{metric.title()} count mismatch (closing {dv} vs {_pos} {bv})"})

    errors.sort(key=lambda e: (str(e.get("date")), 0 if e["severity"] == "block" else 1 if e["severity"] == "flag" else 2), reverse=True)
    from app.modules.storeops.router import scope_keyset, in_keyset
    ks = scope_keyset(authorization, org_id)
    if ks is not None:
        errors = [e for e in errors if in_keyset(ks, e.get("store_code"), e.get("store_address"))]
        blocks = sum(1 for e in errors if e["severity"] == "block")
        flags = sum(1 for e in errors if e["severity"] == "flag")
        pending = sum(1 for e in errors if e["severity"] == "pending")
    _summary = {"blocks": blocks, "flags": flags, "pending": pending, "total": len(errors)}
    # §CORE-17: every count opens to the accusations behind it, each naming the closing row its
    # declared figure was filed on and the sales-pair side its counterpart was actually read from
    # (§CORE-17.3c). A pending row names no feed at all rather than claiming one that answered
    # nothing. The sales side is taken from the days this request computed; a day beyond the cap was
    # never queried, so it contributes no claim about which feed answered.
    _recon_sales_tables = tuple(sorted({t for d in day_cache.values()
                                        for t in ((d or {}).get("sales_tables") or ())}))
    return {"period": period, "errors": errors,
            "summary": _summary,
            "drilldown": _recon_drilldown.drilldowns(errors, _summary,
                                                     sales_tables=_recon_sales_tables),
            "recon_capped": recon_capped, "dates_computed": len(recon_dates), "dates_total": len(all_dates)}


# ── DM cash-envelope pickup + notify the assigned recipient ─────────────────────────────────
def _email_configured() -> bool:
    try:
        from app.modules.notify.channels import email_resend
        return email_resend.is_configured()
    except Exception:
        return False


def _wa_configured() -> bool:
    try:
        from app.modules.notify.channels import whatsapp_meta
        return whatsapp_meta.is_configured()
    except Exception:
        return False


async def _notify_pickup(client, org_id, dm_name, date, items, total,
                         cfg_table="cash_pickup_config", kind_label="Cash pickup",
                         fallback_cfg_table=None) -> list:
    """Best-effort email + WhatsApp to the assigned recipient after a pickup. Never raises.
    Parameterized for the Bill Payment Pickup sibling flow (mig 942 — same machinery, different
    config table + label; defaults keep the cash flow byte-identical). `fallback_cfg_table` lets
    the billpay flow fall back to the cash-pickup recipient when its own config is unset, so the
    mirrored flow notifies someone from day one."""
    try:
        rows = (client.schema("commcalc").table(cfg_table).select("*").eq("org_id", org_id).execute().data) or []
    except Exception:
        rows = []
    cfg = rows[0] if rows else {}
    if fallback_cfg_table and not ((cfg.get("recipient_email") or "").strip()
                                   or (cfg.get("recipient_whatsapp") or "").strip()):
        try:
            rows = (client.schema("commcalc").table(fallback_cfg_table).select("*")
                    .eq("org_id", org_id).execute().data) or []
            cfg = rows[0] if rows else cfg
        except Exception:
            pass
    # ── THE SHARE REPORTS THE COUNT, NOT THE FIGURE THE COUNT REPLACED (owner 2026-12-05) ───────
    # *"corrected the amount but the share did not correct the amount"*. This summary listed the
    # envelope SNAPSHOT per row and totalled it, so an envelope the DM had just opened and counted
    # was announced to management at the superseded figure. Both figures are reported now, from the
    # ONE home (`pickup_actual.reported_figures` / `reported_total`) that also words the screen, so
    # the message and the stored rows can never disagree. Nothing is re-derived here.
    _tot = _pickup_actual.reported_total(items)
    def _line(it):
        f = _pickup_actual.reported_figures(it)
        who = f"{it.get('store_name') or it.get('store_code') or '—'} — {it.get('employee_name') or '—'}"
        money = (f"{_usd(f['counted'])} counted (envelope {_usd(f['declared'])})"
                 if f["counted_wins"] else _usd(f["declared"]))
        return f"• {who}: {money}" + (f"  ({it['note']})" if it.get("note") else "")
    lines = "\n".join(_line(it) for it in items)
    _counted_note = (f" {_tot['counted_rows']} opened and counted, {_usd(_tot['counted_total'])} "
                     f"counted." if _tot["counted_rows"] else "")
    summary = (f"{kind_label} confirmed by {dm_name or 'DM'} on {date}: "
               f"{len(items)} envelope(s), {_usd(total)} declared.{_counted_note}\n{lines}")
    results = []
    email = (cfg.get("recipient_email") or "").strip()
    if cfg.get("notify_email", True) and email:
        try:
            from app.modules.notify.channels import email_resend
            if email_resend.is_configured():
                html = "<p>" + summary.replace("\n", "<br>") + "</p>"
                mid = await email_resend.send_email(email, f"{kind_label} — {date} ({_usd(total)})", html,
                                                    org_id=org_id, purpose="closing_pickup_summary",
                                                    label=kind_label)
                results.append({"channel": "email", "to": email, "ok": True, "id": mid or "sent"})
            else:
                results.append({"channel": "email", "ok": False, "detail": "Resend not configured on the server"})
        except Exception as e:
            results.append({"channel": "email", "ok": False, "detail": str(e)[:200]})
    wa = (cfg.get("recipient_whatsapp") or "").strip()
    if cfg.get("notify_whatsapp", True) and wa:
        try:
            from app.modules.notify.channels import whatsapp_meta
            if whatsapp_meta.is_configured():
                mid = await whatsapp_meta.send_document(wa, b"", "text/plain", "pickup.txt", summary)
                results.append({"channel": "whatsapp", "to": wa, "ok": True, "id": mid or "sent"})
            else:
                results.append({"channel": "whatsapp", "ok": False, "detail": "WhatsApp not configured on the server"})
        except Exception as e:
            results.append({"channel": "whatsapp", "ok": False, "detail": str(e)[:200]})
    if not email and not wa:
        results.append({"channel": "none", "ok": False,
                        "detail": f"No pickup recipient set — configure one on the "
                                  f"{'Bill Payment Pickup' if cfg_table == 'billpay_pickup_config' else 'Cash Pickup'} page."})
    return results


# ════════════════════════════════════════════════════════════════════════════════════════════════
# CASH-MANAGEMENT ALERT FOUNDATION (migration 089) — auto-DM + named extras, email/WhatsApp, deduped
# ════════════════════════════════════════════════════════════════════════════════════════════════
def _alert_recipients(client, org_id, scope, store_code=None):
    """Resolve recipients for an alert scope: the configured NAMED EXTRAS (storeops.alert_recipient
    for this scope or 'all') + the store's auto-resolved District Manager when include_dm is set.
    Returns a list of {name, email, whatsapp, via_email, via_whatsapp}."""
    out = []
    try:
        rows = (client.schema("storeops").table("alert_recipient").select("*")
                .eq("org_id", org_id).in_("scope", [scope, "all"]).execute().data) or []
    except Exception:
        rows = []
    want_dm = False
    for r in rows:
        want_dm = want_dm or bool(r.get("include_dm"))
        if (r.get("email") or r.get("whatsapp")):
            out.append({"name": r.get("name"), "email": (r.get("email") or "").strip(),
                        "whatsapp": (r.get("whatsapp") or "").strip(),
                        "via_email": r.get("via_email", True), "via_whatsapp": bool(r.get("via_whatsapp"))})
    if (want_dm or not rows) and store_code:
        try:
            from app.modules.storeops.router import _dm_for_store
            deid, demail, dname = _dm_for_store(org_id, store_code)
            if demail or deid:
                out.append({"name": dname or "District Manager", "email": (demail or "").strip(),
                            "whatsapp": "", "via_email": True, "via_whatsapp": False, "is_dm": True})
        except Exception:
            pass
    if not out:
        out = _org_admin_recipients(client, org_id)
    return out


def _org_admin_recipients(client, org_id):
    """LAST-RESORT recipients: this tenant's own ACTIVE admins.

    WHY (owner directive 2026-09-20, audited across all tenants). A scope with no configured
    `alert_recipient` row made `_send_alert` return "no recipients configured" and do nothing — no email,
    no WhatsApp, and no `alert_log` row, so there was not even evidence that the platform had tried. The
    connector scope was configured on ONE tenant and on no other: a feed dying on either of the others
    would have been detected correctly, reported to nobody, and left no trace. Whether a tenant hears
    about its own broken feed depended on somebody having remembered to add a row.

    An alert nobody can receive is not an alert. Falling back to the tenant's admins makes "somebody is
    told" a property of the platform rather than of a config row that may or may not exist. A tenant that
    wants different people still adds `alert_recipient` rows — those win, and this never runs.

    RULE TWO: the role name is data, not a tenant. Org-scoped, active users, real email only. Never
    raises; an unreadable roster just yields no fallback, exactly as before."""
    try:
        rows = (client.schema("storeops").table("app_users")
                .select("full_name,email,role,super_admin,is_active")
                .eq("org_id", org_id).limit(500).execute().data) or []
    except Exception:
        return []
    out = []
    for r in rows:
        if r.get("is_active") is False:
            continue
        if not (str(r.get("role") or "").strip().lower() == "admin" or r.get("super_admin")):
            continue
        em = (r.get("email") or "").strip()
        if not em:
            continue
        out.append({"name": r.get("full_name") or "Administrator", "email": em, "whatsapp": "",
                    "via_email": True, "via_whatsapp": False, "is_org_admin_fallback": True})
    return out


async def _send_alert(client, org_id, scope, subject, text, ref_key, store_code=None, force=False,
                      inbox_key=None, severity=None, deep_link=None, affected=None):
    """Send an alert to the scope's recipients on email + WhatsApp, DEDUPED per recipient and per
    CHANNEL through the one send record (`storeops/alert_log.py`, migration 1051). Best-effort;
    never raises; returns a summary dict.

    Before 1051 this held its own select/insert pair and wrote ONE row per (scope, ref_key) naming
    everybody as soon as any single message went out. Two things were wrong with that and both are
    fixed by dereferencing the shared home: a recipient whose address failed was recorded as told,
    and a channel that failed was never retried even though the tenant had asked for it.

    AN ALERT THAT REACHED NOBODY IS NOT "ALREADY ALERTED" (2026-09-20) — kept, and now exact: only
    a channel that actually carried the message to a given address suppresses a re-send to that
    address on that channel.

    THE ROUTE IS DECLARED, AND THIS IS THE ONE PLACE THAT ASKS (owner 2026-11-24, index §CORE-49).
    A company+scope declared `inbox` in `storeops.alert_route` FILES the finding in that company's
    notification inbox — one row per finding, UPDATED when the same finding recurs — and carries no
    email and no WhatsApp. `both` does both. An undeclared scope behaves exactly as it did before.
    Because every data-feed sender in the platform already comes through this door, declaring the
    route fixes all of them at once instead of one sender at a time.

    `inbox_key` is the finding's STABLE identity (no date in it). Without one there is nothing to
    overwrite, so the message goes out as before and the answer says `inbox_key_missing` — a
    finding is never dropped silently to make an inbox look tidy.
    """
    from app.modules.notify import digest_delivery as _delivery
    from app.modules.storeops import alert_log as _alert_log
    from app.modules.notify.channels import email_resend, whatsapp_meta
    from app.modules.core import notification_inbox as _inbox
    so = client.schema("storeops")
    route = _inbox.route_for(_inbox.routes(client, org_id=org_id), scope, org_id)
    filed = None
    if route in ("inbox", "both") and (inbox_key or "").strip():
        filed = _inbox.file_item(client, org_id, scope, inbox_key, subject, text,
                                 severity=severity or _inbox.DEFAULT_SEVERITY,
                                 deep_link=deep_link, affected=affected)
        # An inbox item IS a delivery, recorded in the ONE send record (mig 1051) as channel
        # `inbox` — no second audit table. Only a NEW or CHANGED finding is a delivery: recording
        # an unchanged daily sighting would rebuild the noise this change removes, one row at a time.
        if filed.get("state") in ("created", "changed"):
            _alert_log.record_sent(so, org_id, scope, ref_key, _inbox.CHANNEL, _inbox.CHANNEL,
                                   detail={"subject": subject, "inbox_key": filed.get("inbox_key"),
                                           "state": filed.get("state"),
                                           "occurrences": filed.get("occurrences")})
    if _inbox.suppresses_message(route, inbox_key, filed):
        return {"sent": 0, "route": route, "inbox": filed, "ref_key": ref_key}
    message_out = {"route": route, "inbox": filed}
    if route in ("inbox", "both") and not (inbox_key or "").strip():
        # SAY SO. The scope was declared for the inbox and this caller cannot be filed, so the
        # tenant keeps the message rather than losing the finding, and the answer carries the reason.
        print(f"WARN alert scope {scope!r} is routed to the inbox but carries no stable inbox_key; "
              f"sending the message instead ({ref_key})")
        message_out["inbox_key_missing"] = True
    elif route == "inbox":
        # Declared for the inbox, keyed, and the write did not land (mig 1129 un-run, or a transient
        # failure). The alert still goes out: an un-applied migration must never cost a finding.
        message_out["inbox_unavailable"] = (filed or {}).get("detail") or "not filed"
    recips = _alert_recipients(client, org_id, scope, store_code)
    if not recips:
        # RECORD THE SILENCE. "This tenant has nobody to tell" was invisible before — no row, no
        # banner, no count. The row carries no channel and no recipients, which the dedup rule
        # deliberately does NOT treat as delivered: the moment a recipient exists (or an admin is
        # added), the next occurrence alerts for real.
        _alert_log.record_silence(
            so, org_id, scope, ref_key,
            detail={"subject": subject, "count": 0, "suppressed": "no_recipients",
                    "note": ("nobody is configured to receive this scope, and the tenant has no "
                             "active admin with an email address to fall back to")})
        return {"sent": 0, "suppressed": "no_recipients", **message_out,
                "detail": "no recipients configured for scope " + scope}
    html = "<p>" + text.replace("\n", "<br>") + "</p>"
    built = {"subject": subject, "html": html, "text": text}
    carried = set() if force else _alert_log.sent_pairs(so, org_id, scope, ref_keys=[ref_key])
    channels_ok = {"email": email_resend.is_configured(),
                   "whatsapp": whatsapp_meta.is_configured()}
    sent, tos, skipped = 0, [], 0
    for r in recips:
        addrs = {}
        em = (r.get("email") or "").strip()
        wa = (r.get("whatsapp") or "").strip()
        if r.get("via_email", True) and em:
            addrs["email"] = em
        if r.get("via_whatsapp") and wa:
            addrs["whatsapp"] = wa
        if not addrs:
            continue
        row = await _delivery.deliver_recipient(
            so, org_id, scope, addresses=addrs, items=[{"ref_key": ref_key}], carried=carried,
            channels_ok=channels_ok, build=lambda _n, _i, _b=built: _b,
            to_name=r.get("name"), wa_filename="alert.txt",
            detail={"subject": subject})
        if row["already_sent"]:
            skipped += 1
            continue
        for ch in (row.get("delivered") or []):
            sent += 1
            tos.append(addrs[ch])
    if not sent and skipped:
        return {"skipped": "already alerted", "ref_key": ref_key, **message_out}
    return {"sent": sent, "recipients": tos, "ref_key": ref_key, **message_out}


# ── Cash-management config: closing gate + assigned closers + alert recipients ──────────────────
@router.get("/cash-config")
def get_cash_config(org_id: str = ORG_ID):
    """Closing-gate + cash-aging settings (from storeops.tenants) + assigned closers + alert recipients."""
    c = sb()
    t = (c.schema("storeops").table("tenants").select("closing_deadline,closing_gate_enabled,cash_alert_after_days,closing_mode")
         .eq("org_id", org_id).limit(1).execute().data or [{}])
    tenant = t[0] if t else {}
    try:
        closers = (c.schema("storeops").table("store_closer").select("*").eq("org_id", org_id).execute().data) or []
    except Exception:
        closers = []
    # STALE ASSIGNMENTS ARE NAMED, NOT SILENTLY IGNORED. The picker below renders by employee_id, so an
    # assignment pointing at a deleted employee simply showed "— no closer —" while the row was still
    # in the table and DM Verify still printed the departed person's name (owner 2026-09-07 — §23j).
    try:
        _emps = (c.schema("storeops").table("employees").select("employee_id,name")
                 .eq("org_id", org_id).execute().data) or []
        _ids = {str(e.get("employee_id") or "").strip() for e in _emps if str(e.get("employee_id") or "").strip()}
        _names = [(e.get("name") or "").strip() for e in _emps if (e.get("name") or "").strip()]
        for row in closers:
            eid = str(row.get("employee_id") or "").strip()
            enm = (row.get("employee_name") or "").strip()
            on_roster = (eid in _ids) if eid else False
            if not on_roster and enm:
                on_roster = any(closer_resolution.name_match(enm, n) for n in _names)
            row["off_roster"] = bool(_emps and not on_roster)
    except Exception:
        pass
    try:
        recips = (c.schema("storeops").table("alert_recipient").select("*").eq("org_id", org_id).execute().data) or []
    except Exception:
        recips = []
    # closing_stale_alert_days (mig 505) — read SEPARATELY from the tenant select above so a database
    # that hasn't run mig 505 yet never breaks the rest of this (already-working) endpoint; missing
    # column/table → the same default (3) the attention provider falls back to.
    try:
        _sd = (c.schema("storeops").table("tenants").select("closing_stale_alert_days")
               .eq("org_id", org_id).limit(1).execute().data) or []
        stale_days = _sd[0].get("closing_stale_alert_days") if _sd else None
    except Exception:
        stale_days = None
    return {"closing_deadline": tenant.get("closing_deadline"),
            "closing_gate_enabled": bool(tenant.get("closing_gate_enabled")),
            "cash_alert_after_days": tenant.get("cash_alert_after_days"),
            "closing_mode": (tenant.get("closing_mode") or "per_rep"),
            "closing_stale_alert_days": stale_days if stale_days is not None else 3,
            "closers": closers, "recipients": recips}


class PutCashConfigIn(LaxModel):
    closing_deadline: Any = None
    closing_gate_enabled: Any = None
    cash_alert_after_days: Any = None
    closing_mode: Any = None
    closing_stale_alert_days: Any = None


@router.put("/cash-config")
def put_cash_config(body: PutCashConfigIn, org_id: str = ORG_ID, authorization: str = Header(default="")):
    """Update the closing-gate + cash-aging settings (defined at onboarding). Gated to the 'closing'
    settings area (2026-07-26 settings audit — this page is already nav-restricted to company-wide
    scope; the backend had no matching check)."""
    client = sb()
    if not _can_edit_closing_setting(_caller_perms(client, authorization)):
        raise HTTPException(403, "Editing cash-management settings is permission-restricted.")
    upd = {}
    for k in ("closing_deadline", "closing_gate_enabled", "cash_alert_after_days", "closing_mode"):
        if k in body.model_fields_set:
            v = getattr(body, k)
            if k == "closing_gate_enabled":
                v = bool(v)
            elif k == "cash_alert_after_days":
                try:
                    v = int(v)
                except (TypeError, ValueError):
                    v = None
            elif k == "closing_mode":
                v = "one_closing" if str(v) == "one_closing" else "per_rep"
            upd[k] = v
    if upd:
        client.schema("storeops").table("tenants").update(upd).eq("org_id", org_id).execute()
    if "closing_stale_alert_days" in body.model_fields_set:
        try:
            _n = max(0, int(body.closing_stale_alert_days))
        except (TypeError, ValueError):
            _n = 3
        try:
            client.schema("storeops").table("tenants").update(
                {"closing_stale_alert_days": _n}).eq("org_id", org_id).execute()
        except Exception:
            pass   # migration 505 not run yet on this database — degrades silently, nothing else breaks
    return get_cash_config(org_id)


class SetStoreCloserIn(LaxModel):
    store_code: Any = None
    employee_id: Any = None
    employee_name: Any = None


@router.put("/cash-config/closer")
def set_store_closer(body: SetStoreCloserIn, org_id: str = ORG_ID, authorization: str = Header(default="")):
    """Assign (or clear) the closer for a store. Body: {store_code, employee_id?, employee_name?}.
    Gated to the 'closing' settings area (2026-07-26 settings audit — same rationale as cash-config)."""
    if not _can_edit_closing_setting(_caller_perms(sb(), authorization)):
        raise HTTPException(403, "Assigning store closers is permission-restricted.")
    store = (body.store_code or "").strip()
    if not store:
        raise HTTPException(400, "store_code required")
    if not (body.employee_id or body.employee_name):
        sb().schema("storeops").table("store_closer").delete().eq("org_id", org_id).eq("store_code", store).execute()
        return {"ok": True, "cleared": True}
    row = {"org_id": org_id, "store_code": store, "employee_id": body.employee_id,
           "employee_name": body.employee_name, "updated_at": _now()}
    sb().schema("storeops").table("store_closer").upsert(row, on_conflict="org_id,store_code").execute()
    return {"ok": True, "store_code": store}


class UpsertAlertRecipientIn(LaxModel):
    id: Any = None
    scope: Any = None
    name: Any = None
    email: Any = None
    whatsapp: Any = None
    via_email: Any = True
    via_whatsapp: Any = None
    include_dm: Any = True


@router.put("/cash-config/recipient")
def upsert_alert_recipient(body: UpsertAlertRecipientIn, org_id: str = ORG_ID, authorization: str = Header(default="")):
    """Add/update an alert recipient. Body: {id?, scope, name?, email?, whatsapp?, via_email?, via_whatsapp?, include_dm?}.
    Gated to the 'closing' settings area (2026-07-26 settings audit — same rationale as cash-config)."""
    if not _can_edit_closing_setting(_caller_perms(sb(), authorization)):
        raise HTTPException(403, "Editing alert recipients is permission-restricted.")
    scope = (body.scope or "all").strip()
    row = {"org_id": org_id, "scope": scope, "name": body.name,
           "email": (body.email or "").strip() or None, "whatsapp": (body.whatsapp or "").strip() or None,
           "via_email": body.via_email, "via_whatsapp": bool(body.via_whatsapp),
           "include_dm": body.include_dm}
    c = sb()
    if body.id:
        c.schema("storeops").table("alert_recipient").update(row).eq("id", body.id).eq("org_id", org_id).execute()
        return {"ok": True, "id": body.id}
    r = c.schema("storeops").table("alert_recipient").insert(row).execute()
    return {"ok": True, "id": (r.data or [{}])[0].get("id")}


@router.delete("/cash-config/recipient/{rid}")
def delete_alert_recipient(rid: str, org_id: str = ORG_ID, authorization: str = Header(default="")):
    client = sb()
    if not _can_edit_closing_setting(_caller_perms(client, authorization)):
        raise HTTPException(403, "Editing alert recipients is permission-restricted.")
    client.schema("storeops").table("alert_recipient").delete().eq("id", rid).eq("org_id", org_id).execute()
    return {"ok": True}


# ── Ops-accountability chargebacks (OWNER DIRECTIVE 2026-07-22, mig 504) ───────────────────────
# Two reasons: missed_closing (charged to the effective closer, decided at payroll — mod-people
# owns that decide UI, writing straight to commcalc.ops_chargeback per the shared contract) and
# missed_dm_verify (charged to the store's DM's commission, decided right here on the DM Verify
# page). Everything below degrades to an honest empty/no-op state if migration 504 hasn't run.
@router.get("/ops-chargebacks/policy")
def get_ops_chargeback_policy(org_id: str = ORG_ID):
    """Per-reason chargeback amount + enabled toggle. Always returns one row per known reason
    (registry defaults when unsaved), so the admin UI renders a full form even at zero DB rows."""
    require_org(org_id)
    return {"policy": ops_chargebacks.get_policy(sb(), org_id)}


class PutOpsChargebackPolicyIn(LaxModel):
    policy: Any = None


@router.put("/ops-chargebacks/policy")
def put_ops_chargeback_policy(payload: PutOpsChargebackPolicyIn, authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Save {policy:[{reason, amount, enabled}, ...]}. Gated the same way as this module's other
    money-config surfaces (an explicit settings.closing role grant/deny wins; else the management-
    review gate — company-wide/super-admin, DMs excluded)."""
    require_org(org_id)
    client = sb()
    if not _can_edit_closing_setting(_caller_perms(client, authorization)):
        raise HTTPException(403, "Editing ops-chargeback amounts is permission-restricted.")
    rows = ops_chargebacks.put_policy(client, org_id, payload.policy or [])
    return {"policy": rows}


@router.get("/ops-chargebacks/dm-verify")
def get_missed_dm_verifies(lookback_days: int = 14, date_from: str = None, date_to: str = None,
                           market: str = None, markets: str = None, stores: str = None, reps: str = None,
                           authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Runs the missed-DM-verification sweep, then returns every missed_dm_verify chargeback
    (pending/posted/waived) scoped to the caller's store span, plus cumulative totals. Powers the
    'Missed verifications & chargebacks' panel at the top of the DM Verify page. `date_from`/`date_to`/
    `markets`/`stores`/`reps` (retail-ops-14, OWNER DIRECTIVE 2026-07-28) let the panel honor the SAME
    active filter bar as the rest of the page — bucket-aware market matching, same as /closing/summary,
    so an unresolved/blank-market store's missed-verify row is never silently dropped."""
    require_org(org_id)
    client = sb()
    rows = ops_chargebacks.detect_missed_dm_verifies(org_id, lookback_days=lookback_days)
    # PARENT rows only — a settlement-created overflow child (mod-commission's cascade-deduction
    # engine, parent_id set) is bookkeeping for how an already-decided chargeback was allocated
    # across commission cycles, not a second missed-verification incident; counting both would
    # double the totals on this per-incident panel.
    rows = [r for r in rows if not r.get("parent_id")]
    if date_from:
        rows = [r for r in rows if str(r.get("incident_date") or "") >= date_from]
    if date_to:
        rows = [r for r in rows if str(r.get("incident_date") or "") <= date_to]
    store_set = _resolve_store_filter(stores)
    rep_set = _resolve_rep_filter(reps)
    market_set = _resolve_market_filter(market, markets)
    if store_set is not None:
        # Gate-1 NIT-4a (2026-07-28): never drop a row with no store_code at all — same "an unresolved
        # row has no identity a picker could offer" rule /closing/summary and /closing/rollup apply.
        rows = [r for r in rows if not r.get("store_code") or (r.get("store_code") or "").upper() in store_set]
    if rep_set is not None:
        rows = [r for r in rows if (r.get("employee_name") or "").strip().casefold() in rep_set]
    market_filter_skipped = False
    if market_set is not None:
        try:
            _store_rows = _overlay_canonical_market(client, org_id,
                          (client.schema("storeops").table("stores").select("store_code,market")
                           .eq("org_id", org_id).execute().data) or [])
            _mkt_by_code = {s.get("store_code"): _market_bucket(s.get("market")) for s in _store_rows if s.get("store_code")}
            rows = [r for r in rows if _mkt_by_code.get(r.get("store_code"), "(no market)").casefold() in market_set]
        except Exception:
            # Gate-1 NIT-4b (2026-07-28): a failed storeops.stores fetch used to leave _mkt_by_code={},
            # which buckets EVERY row into "(no market)" via the .get(...) default — a market filter for
            # any REAL market then silently emptied the whole panel even though the true markets were
            # simply unresolvable. Prefer NOT applying the market filter in this degraded path over a
            # silent, misleading drop. N3 (2026-07-30 nit sweep): also SURFACE this degrade instead of
            # leaving it silent — market_filter_skipped tells the caller their market pick didn't apply.
            market_filter_skipped = True
    from app.modules.storeops.router import scope_keyset, in_keyset
    ks = scope_keyset(authorization, org_id)
    if ks is not None:
        rows = [r for r in rows if in_keyset(ks, r.get("store_code"))]
    _cb_totals = ops_chargebacks.totals(rows)
    return {"rows": rows, "totals": _cb_totals,
            # §CORE-17: money coming out of a named person's pay opens to the store-days it is
            # charging for. Every filter here is a query parameter, so this fold covers exactly the
            # incidents on screen and no narrowing is applied.
            "drilldown": _ops_chargeback_drilldown.drilldowns(rows, _cb_totals),
            "can_decide": _can_mgmt_review(_caller_perms(client, authorization)),
            "market_filter_skipped": market_filter_skipped}


class DecideMissedDmVerifyIn(LaxModel):
    id: Any = None
    decision: Any = None
    notes: Any = None


@router.post("/ops-chargebacks/decide")
def decide_missed_dm_verify(payload: DecideMissedDmVerifyIn, authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Post (deduct from the DM's commission) or waive one pending missed_dm_verify chargeback.
    Body: {id, decision: 'posted'|'waived', notes?}. Management-review gated — same as this
    module's other override actions (release, duplicates); DMs cannot decide their own chargeback."""
    require_org(org_id)
    client = sb()
    perms = _caller_perms(client, authorization)
    if not _can_mgmt_review(perms):
        raise HTTPException(403, "Deciding a chargeback is permission-restricted (not available to DMs).")
    cb_id = (payload.id or "").strip()
    decision = (payload.decision or "").strip()
    if not cb_id:
        raise HTTPException(400, "id required")
    try:
        row = ops_chargebacks.decide_chargeback(
            client, org_id, cb_id, decision, decided_by=_caller_email(client, authorization),
            notes=payload.notes, reason_filter="missed_dm_verify")
    except LookupError:
        raise HTTPException(404, "chargeback not found")
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"ok": True, "chargeback": row}


# ── Envelope report (owner directive 2026-09-02, mig 936) ───────────────────────────────────────
# "a new report when all the envelopes can be filtered by using the standard filters... user can
# put their comments after counting the actual cash marking it short or over and if it is short
# then checkmark for assigning it to the sales rep as a chargeback". Pure logic in
# closing/envelope_report.py (proof harness_envelope_report.py); chargebacks ride the EXISTING
# mig-504 ops_chargeback machinery (reason 'envelope_short'), never a parallel one.
@router.get("/envelope-report")
def envelope_report(date_from: str = None, date_to: str = None,
                    market: str = None, markets: str = None, stores: str = None, reps: str = None,
                    status: str = "", basis: str = "",
                    authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Every envelope (= daily_closing row) in [date_from, date_to] (defaults to the current
    month), with the management count / over-short / comment / chargeback state joined on. RULE
    FIVE standard filters (date range + markets/stores/reps, bucket-aware market matching) +
    `status` (short|over|match|uncounted|discrepancy|commented|chargeback). Manager-span keyset
    enforced at admission, same as /closing/submissions."""
    require_org(org_id)
    client = sb()
    # The org's DECLARED tender axis, once per request — the required argument for "which of
    # this row's money is cash" (§29.15, owner report 2026-12-02).
    _env_axis = _org_tender_axis(client, org_id)
    today = _biz_today_iso()
    if not date_from and not date_to:
        date_from, date_to = today[:8] + "01", today
    else:
        date_to = date_to or today
        date_from = date_from or (date_to[:8] + "01")
    try:
        date_from = dateparser.parse(str(date_from)).date().isoformat()
        date_to = dateparser.parse(str(date_to)).date().isoformat()
    except Exception:
        raise HTTPException(400, "date_from/date_to must be valid dates (YYYY-MM-DD)")
    if date_from > date_to:
        date_from, date_to = date_to, date_from

    # The column list is the pure module's own (envelope_report.CLOSING_SELECT) — never spelled here.
    # Owner bug 2026-10-02: this list hand-omitted `epay_on_cash`, the whole input to the basis split,
    # so the receipt read "no bill payments" and "store cash = the whole drawer" on every single line.
    rows = (client.schema("commcalc").table("daily_closing")
            .select(envelope_report_mod.CLOSING_SELECT)
            .eq("org_id", org_id).gte("close_date", date_from).lte("close_date", date_to)
            .order("close_date", desc=True).limit(_SUBMISSIONS_MAX_ROWS).execute().data) or []

    from app.modules.storeops.router import scope_keyset, in_keyset
    ks = scope_keyset(authorization, org_id)
    if ks is not None:
        rows = [r for r in rows if in_keyset(ks, r.get("store_code"), r.get("store_address"))]

    store_set = _resolve_store_filter(stores)
    rep_set = _resolve_rep_filter(reps)
    market_set = _resolve_market_filter(market, markets)
    if store_set is not None:
        rows = [r for r in rows if not r.get("store_code") or (r.get("store_code") or "").upper() in store_set]
    if rep_set is not None:
        rows = [r for r in rows if (r.get("employee_name") or "").strip().casefold() in rep_set]

    market_by_code, market_filter_skipped = {}, False
    try:
        _srows = _overlay_canonical_market(client, org_id,
                 (client.schema("storeops").table("stores").select("store_code,market")
                  .eq("org_id", org_id).execute().data) or [])
        market_by_code = {s.get("store_code"): _market_bucket(s.get("market"))
                          for s in _srows if s.get("store_code")}
    except Exception:
        if market_set is not None:
            market_filter_skipped = True   # NIT-4b posture: never mis-drop on a degraded roster read
            market_set = None
    if market_set is not None:
        rows = [r for r in rows
                if market_by_code.get(r.get("store_code"), "(no market)").casefold() in market_set]

    # Joins: counts (mig 936, degrade-to-empty pre-migration), linked chargebacks, DM verification.
    counts_by_row = {}
    try:
        crows = (client.schema("commcalc").table("envelope_count").select("*")
                 .eq("org_id", org_id).gte("close_date", date_from).lte("close_date", date_to)
                 .limit(_SUBMISSIONS_MAX_ROWS).execute().data) or []
        counts_by_row = {c.get("closing_row_id"): c for c in crows if c.get("closing_row_id")}
    except Exception as e:
        print(f"WARN envelope_count read failed (run migration 936?): {e}")
    cb_by_id = {}
    cb_ids = sorted({c.get("chargeback_id") for c in counts_by_row.values() if c.get("chargeback_id")})
    if cb_ids:
        try:
            cbs = (client.schema("commcalc").table("ops_chargeback").select("id,status,amount,decided_by,decided_at")
                   .eq("org_id", org_id).in_("id", cb_ids).execute().data) or []
            cb_by_id = {c.get("id"): c for c in cbs}
        except Exception:
            cb_by_id = {}
    dates = sorted({str(r.get("close_date") or "")[:10] for r in rows if r.get("close_date")})
    vers = {}
    if dates:
        try:
            vrows = (client.schema("commcalc").table("daily_closing_verification")
                     .select("store_code,close_date,verified").eq("org_id", org_id)
                     .in_("close_date", dates).execute().data) or []
            vers = {(v.get("store_code"), str(v.get("close_date"))[:10]): v for v in vrows}
        except Exception:
            vers = {}

    # WHICH CASH this receipt is counting (owner 2026-10-01). Normalized ONCE here through the pure
    # module, so every row and the totals share one answer, and an unrecognised value degrades to the
    # historical default rather than to deposit_recon's 'manual' (which would render the whole report
    # as zeros — see normalize_envelope_basis).
    _basis = envelope_report_mod.normalize_envelope_basis(basis)
    out = []
    for r in rows:
        c = counts_by_row.get(r.get("id"))
        cb = cb_by_id.get((c or {}).get("chargeback_id"))
        v = vers.get((r.get("store_code"), str(r.get("close_date") or "")[:10]))
        line = envelope_report_mod.report_row(r, c, cb, v, market_by_code.get(r.get("store_code")),
                                             _env_axis, basis=_basis)
        line["envelope_view_url"] = (f"/api/v1/closing/envelope-view?row_id={r.get('id')}&org_id={org_id}"
                                     if r.get("envelope_picture") else None)
        out.append(line)
    out = envelope_report_mod.status_filter(out, status)
    # WHO COUNTED, as a NAME (owner 2026-10-01: "with dates and by who"). `counted_by` stores the actor
    # UUID (§19.34 — never a sentinel), and until now every surface rendered that raw through
    # actorLabel, i.e. showed a UUID. core.actors is the ONE join that turns it into a person; it is
    # best-effort, so a failed read leaves `counted_by_name` absent and the screen falls back to what it
    # showed before. Resolved in ONE batched read for the whole page, not per row.
    try:
        from app.core import actors as _actors
        _names = _actors.actor_names([l.get("counted_by") for l in out], org_id, client=client)
        for l in out:
            if l.get("counted_by"):
                l["counted_by_name"] = _actors.name_for(l.get("counted_by"), _names)
    except Exception as _ae:
        print(f"WARN envelope receipt counted-by names unavailable: {_ae}")
    # `by_employee` is the SAME rows rolled up per person (owner 2026-09-26, "report by user") — the
    # accountability view over a date range, where `rows` answers one store-day at a time. Computed
    # AFTER status_filter so the rollup describes exactly what the screen is showing, and derived by
    # calling `totals` per group, so it can never disagree with the tiles.
    _totals = envelope_report_mod.totals(out)
    _groups = envelope_report_mod.by_employee(out)
    # WHICH CASH, in this tenant's own wording — resolved ONCE here and handed to the drill-down as a
    # function, so the declaration spells no basis key and no basis label (the vocabulary's one home
    # is `envelope_report.basis_options` / `basis_label`, §19.38).
    _processor = _carrier_term(client, org_id, envelope_report_mod.ENVELOPE_BASIS_TERM_KEY)
    def _basis_short(key):
        return envelope_report_mod.basis_label(key, _processor, short=True) if key else None
    return {"rows": out, "totals": _totals,
            "by_employee": _groups,
            # EVERY FIGURE ON THIS REPORT NAMES ITS EVIDENCE (§CORE-17). Three people record three
            # numbers for one envelope in three different tables; a tile said so to nobody until now.
            # `drilldown` is the five tiles' nine figures; `drilldown_by_employee` is one panel per
            # By-employee line, keyed by the employee name that line is keyed on.
            "drilldown": _envelope_drilldown.drilldowns(out, _totals, basis_label=_basis_short),
            "drilldown_by_employee": _envelope_drilldown.by_employee_drilldowns(
                out, _groups, basis_label=_basis_short),
            "date_from": date_from, "date_to": date_to,
            # The selector's own vocabulary, served from the pure module so the screen never hardcodes
            # a basis word or a label (owner 2026-10-01).
            "basis": _basis,
            # The bill-payment basis names the tenant's OWN processor ('ePay' on the Boost side,
            # 'VidaPay' on the Total side, the neutral noun when neither is declared) — resolved from
            # the report_labels `processor` term, never spelled in code or in page copy.
            # The processor term is read ONCE above (`_processor`) and dereferenced here, rather than
            # read a second time — the selector's labels and the drill-down's wording are one fact.
            "basis_options": envelope_report_mod.basis_options(_processor),
            "market_filter_skipped": market_filter_skipped,
            "can_decide": _can_mgmt_review(_caller_perms(client, authorization))}


# ── Cash variance after management recon (owner ask 2026-10-10, mig 1070) ───────────────────────
# "assess the shortage and overage based on what the management received compared with the b2b data
# and the cash envelope, the data will never match so we ignore upto $5 of variance, the system
# should then be smart to find the trends of a particular store / employee and highlight the same".
#
# WHAT THIS DOES NOT DO, because the index says somebody else already does it:
#   · it computes no variance math — `cash_variance.compare` scores through `deposit_recon.status_for`;
#   · it re-reads no B2B feed — the POS cash for a (store, day, rep) is ALREADY STORED on
#     `commcalc.closing_attempt.b2b_cash` (mig 103) at exactly this grain, which is the figure the
#     close gate judged the rep against. Replaying `_b2b_day` per date would be a second derivation
#     of a number the platform already recorded, and 45x slower;
#   · it writes nothing and assigns no chargeback — `envelope_report` owns turning a counted shortage
#     into money off a rep's pay, from a screen where a human ticks the box.
#
# THE DESIGN POINT (see closing/cash_variance.py for the measured numbers): each leg is carried WITH
# its basis, and a pair whose bases differ is reported as not measurable instead of subtracted. On
# live data the naive subtraction read 141 of 275 counted store-days as SHORT, every one of them by
# the bill-payment cash to the cent, which would have accused nine named employees of ~$20,000.
@router.get("/cash-variance")
def cash_variance_report(date_from: str = None, date_to: str = None,
                         market: str = None, markets: str = None, stores: str = None,
                         reps: str = None, verdict: str = "",
                         authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Shortage/overage after management recon: what management RECEIVED against the cash envelope
    the rep declared and against the POS cash the till rang, per store-day-rep.

    RULE FIVE standard filters (date range + markets/stores/reps, bucket-aware market matching,
    manager-span keyset at admission) + `verdict`
    (short|over|ok|not_measured|discrepancy). The $5 band and the trend threshold are per-org config
    (mig 1070) resolved through the pure module — never spelled here."""
    require_org(org_id)
    client = sb()
    today = _biz_today_iso()
    if not date_from and not date_to:
        date_from, date_to = today[:8] + "01", today
    else:
        date_to = date_to or today
        date_from = date_from or (date_to[:8] + "01")
    try:
        date_from = dateparser.parse(str(date_from)).date().isoformat()
        date_to = dateparser.parse(str(date_to)).date().isoformat()
    except Exception:
        raise HTTPException(400, "date_from/date_to must be valid dates (YYYY-MM-DD)")
    if date_from > date_to:
        date_from, date_to = date_to, date_from

    rows = (client.schema("commcalc").table("daily_closing")
            .select(envelope_report_mod.CLOSING_SELECT)
            .eq("org_id", org_id).gte("close_date", date_from).lte("close_date", date_to)
            .order("close_date", desc=True).limit(_SUBMISSIONS_MAX_ROWS).execute().data) or []

    from app.modules.storeops.router import scope_keyset, in_keyset
    ks = scope_keyset(authorization, org_id)
    if ks is not None:
        rows = [r for r in rows if in_keyset(ks, r.get("store_code"), r.get("store_address"))]

    store_set = _resolve_store_filter(stores)
    rep_set = _resolve_rep_filter(reps)
    market_set = _resolve_market_filter(market, markets)
    if store_set is not None:
        rows = [r for r in rows if not r.get("store_code") or (r.get("store_code") or "").upper() in store_set]
    if rep_set is not None:
        rows = [r for r in rows if (r.get("employee_name") or "").strip().casefold() in rep_set]

    market_by_code, market_filter_skipped = {}, False
    try:
        _srows = _overlay_canonical_market(client, org_id,
                 (client.schema("storeops").table("stores").select("store_code,market")
                  .eq("org_id", org_id).execute().data) or [])
        market_by_code = {s.get("store_code"): _market_bucket(s.get("market"))
                          for s in _srows if s.get("store_code")}
    except Exception:
        if market_set is not None:
            market_filter_skipped = True   # NIT-4b posture: never mis-drop on a degraded roster read
            market_set = None
    if market_set is not None:
        rows = [r for r in rows
                if market_by_code.get(r.get("store_code"), "(no market)").casefold() in market_set]

    # The per-org band and trend threshold (mig 1070). SELECT * and resolve whatever comes back, so an
    # un-migrated database reads the house $5 / 3 days instead of erroring — the mig-201 precedent
    # every writer in this module follows.
    cfg_row = {}
    try:
        _cfgs = (client.schema("commcalc").table("cash_pickup_config").select("*")
                 .eq("org_id", org_id).limit(1).execute().data) or []
        cfg_row = _cfgs[0] if _cfgs else {}
    except Exception as e:
        print(f"WARN cash_pickup_config unavailable, house cash-variance band used: {e}")
    dollar_band = _cash_variance.band(cfg_row)
    trend_days = _cash_variance.min_days(cfg_row)

    def _key(r):
        return ((r.get("store_code") or "").strip().upper(),
                str(r.get("close_date") or "")[:10],
                (r.get("employee_name") or "").strip().casefold())

    # ── The three legs, each read from the ONE table that records it. ──────────────────────────
    # 1. What management RECEIVED. Two writers can record a count and the report honours both:
    #    `envelope_count` (mig 936, the Management Envelope Receipt, which also records WHICH cash it
    #    counted, mig 1036) and `cash_pickup.actual_picked_amount` (mig 949, the count at pickup,
    #    which records its basis as mig-1039 `amount_basis`). The envelope count wins where both
    #    exist: it is management's own later count, and the pickup figure is the DM's.
    #    Live 2026-10-10: envelope_count holds 1 row and cash_pickup 619, so the pickup side carries
    #    this report today — which is exactly why its basis has to be honoured rather than assumed.
    pickups, billpays, counts, attempts = {}, {}, {}, {}
    try:
        for p in (client.schema("commcalc").table("cash_pickup")
                  .select("store_code,close_date,employee_name,amount,actual_picked_amount,"
                          "amount_basis,envelope_opened,actual_counted_by,picked_up_by")
                  .eq("org_id", org_id).gte("close_date", date_from).lte("close_date", date_to)
                  .limit(_SUBMISSIONS_MAX_ROWS).execute().data) or []:
            pickups[_key(p)] = p
    except Exception as e:
        print(f"WARN cash_pickup read failed for cash-variance: {e}")
    try:
        for p in (client.schema("commcalc").table("billpay_pickup")
                  .select("store_code,close_date,employee_name,amount,actual_picked_amount")
                  .eq("org_id", org_id).gte("close_date", date_from).lte("close_date", date_to)
                  .limit(_SUBMISSIONS_MAX_ROWS).execute().data) or []:
            billpays[_key(p)] = p
    except Exception as e:
        print(f"WARN billpay_pickup read failed for cash-variance: {e}")
    try:
        for c in (client.schema("commcalc").table("envelope_count").select("*")
                  .eq("org_id", org_id).gte("close_date", date_from).lte("close_date", date_to)
                  .limit(_SUBMISSIONS_MAX_ROWS).execute().data) or []:
            if c.get("closing_row_id"):
                counts[c["closing_row_id"]] = c
    except Exception as e:
        print(f"WARN envelope_count read failed (run migration 936?): {e}")
    # 3. The POS cash the till rang, as the close gate recorded it. The LAST attempt for a store-day-
    #    rep is the one that stands: earlier attempts are the rep's corrected tries, and scoring
    #    against a superseded figure would report a variance the rep already fixed.
    try:
        for a in (client.schema("commcalc").table("closing_attempt")
                  .select("store_code,close_date,employee_name,attempt_no,b2b_cash")
                  .eq("org_id", org_id).gte("close_date", date_from).lte("close_date", date_to)
                  .limit(_SUBMISSIONS_MAX_ROWS * 2).execute().data) or []:
            k = _key(a)
            prev = attempts.get(k)
            if prev is None or _f(a.get("attempt_no")) >= _f(prev.get("attempt_no")):
                attempts[k] = a
    except Exception as e:
        print(f"WARN closing_attempt read failed for cash-variance: {e}")

    out = []
    for r in rows:
        k = _key(r)
        p, bp = pickups.get(k) or {}, billpays.get(k) or {}
        cnt = counts.get(r.get("id")) or {}
        att = attempts.get(k) or {}
        out.append(_cash_variance.day_row(
            {
                "closing_row_id": r.get("id"),
                "close_date": str(r.get("close_date") or "")[:10],
                "store_code": r.get("store_code"),
                "store_address": r.get("store_address") or r.get("store_name") or r.get("store_code"),
                "market": market_by_code.get(r.get("store_code")) or "(no market)",
                "employee_name": r.get("employee_name"),
                "envelope_opened": bool(p.get("envelope_opened")),
                "picked_up_by": p.get("picked_up_by"),
                "counted_by": cnt.get("counted_by") or p.get("actual_counted_by"),
                "billpay_counted": bp.get("actual_picked_amount") is not None,
            },
            received=_cash_variance.received_leg(cnt, p, bp),
            declared=_cash_variance.declared_leg(r),
            pos=_cash_variance.pos_leg(att),
            dollar_band=dollar_band))
    out = _cash_variance.verdict_filter(out, verdict)

    stores_roll = _cash_variance.by_store(out)
    emps_roll = _cash_variance.by_employee(out)

    # ── THE DRILL-DOWN (owner ask 2026-10-24) ──────────────────────────────────────────────────
    # "cash variance at employee should have the drill down from wheter the data is cming from".
    # Built through the ONE home `core/report_drilldown.py` (§CORE-16) over the rows THIS REPORT
    # ALREADY PRODUCED — no second read, no second derivation. The provenance was already on every
    # `leg()` (its `source` table and its `detail` sentence); what was missing was the shape of a
    # drill-down, and that shape is now shared, so the next report inherits it.
    _pairs = _cash_variance.pair_catalog(_pos_term(client, org_id))
    _head = _pairs[0]
    _basis_labels = {b["key"]: b["label"] for b in _cash_variance.basis_catalog(
        _carrier_term(client, org_id, envelope_report_mod.ENVELOPE_BASIS_TERM_KEY))}
    drills = {
        lk: _cash_variance.drilldowns(out, roll, lk, _head["key"], _head["label"], _basis_labels)
        for lk, roll in (("employee_name", emps_roll), ("store_code", stores_roll))
    }

    return {
        "rows": out,
        "totals": _cash_variance.totals(out),
        "by_store": stores_roll,
        "by_employee": emps_roll,
        # "be smart to find the trends of a particular store / employee and highlight the same" —
        # derived off the rollups above, so a highlight can never disagree with its own table.
        "trends": (_cash_variance.trends(stores_roll, "store_code", trend_days)
                   + _cash_variance.trends(emps_roll, "employee_name", trend_days)),
        # Why the report cannot answer more than it does, counted. REPORTED, never hidden behind a
        # shorter table: live, the bill-payment envelope is counted on 1 store-day of 50, so the
        # end-to-end check is unmeasurable almost everywhere and no report code can change that.
        "blockers": _cash_variance.measurement_blockers(out, _pos_term(client, org_id)),
        # The screen spells no pair key, no basis word and no verdict label — all three vocabularies
        # are served from the pure module, so a new pair gets its column and cannot get a stale header.
        # The pair labels carry the TENANT'S OWN POS word (RULE TWO — no vendor is spelled on a
        # screen or in a payload; harness_carrier_vocab_guard's POS axis fails the build on one).
        "pairs": _pairs,
        "bases": [{"key": k, "label": v} for k, v in _basis_labels.items()],
        # One panel per rollup row, keyed by the subject the rollup is keyed on. Each panel carries
        # its own `sources` list — the tables its rows came out of, counted — which is the owner's
        # question answered in one read, and a `tie_out` that STATES a disagreement between the
        # figure and its own evidence rather than rounding one away.
        "drilldown": drills,
        "drilldown_pair": _head["key"],
        "band": dollar_band,
        "trend_min_days": trend_days,
        "band_is_house_default": not bool((cfg_row or {}).get("cash_variance_band")),
        "date_from": date_from, "date_to": date_to,
        "market_filter_skipped": market_filter_skipped,
    }


class EnvelopeCountIn(LaxModel):
    closing_row_id: Any = None
    counted_amount: Any = None
    comment: Any = None
    counted_by: Any = None
    assign_chargeback: Any = False
    tolerance: Any = 0.0
    basis: Any = None        # which cash was counted — envelope_report.ENVELOPE_BASES; None ⇒ default


@router.post("/envelope-count")
def save_envelope_count(payload: EnvelopeCountIn, org_id: str = ORG_ID,
                        authorization: str = Header(default="")):
    """Record the management count for ONE envelope: counted cash → variance + short/over/match,
    comment, and (short + assign_chargeback=true) a PENDING chargeback against the sales rep on
    the EXISTING ops_chargeback machinery (reason 'envelope_short', applied_to 'commission',
    amount = the actual shortage). Unticking assign_chargeback deletes the linked chargeback ONLY
    while it is still pending — a posted/waived decision is money history and stays."""
    require_org(org_id)
    client = sb()
    # THE one home for "who is acting" (§19.34) currently lives in the commcalc router. Imported here
    # rather than re-implemented: harness_actor_uid_lock explicitly fails a second copy, and calling
    # `_uid_from_token` directly IS the re-implementation it names. Function-level, the same shape as
    # this module's other cross-router uses (storeops.scope_keyset), so no import cycle at module load.
    # (The home arguably belongs in app/core/ — noted in the index, not moved here.)
    from app.modules.commcalc.router import _caller_uid
    row_id = (str(payload.closing_row_id or "")).strip()
    if not row_id:
        raise HTTPException(400, "closing_row_id required")
    if payload.counted_amount in (None, ""):
        raise HTTPException(400, "counted_amount required")
    rows = (client.schema("commcalc").table("daily_closing")
            .select(envelope_report_mod.CLOSING_SELECT)
            .eq("org_id", org_id).eq("id", row_id).limit(1).execute().data) or []
    if not rows:
        raise HTTPException(404, "closing row not found")
    crow = rows[0]
    # WHICH CASH THIS COUNT IS OF (owner bug 2026-10-02). The receipt screen lets management pick the
    # basis; this handler scored every count against the whole drawer regardless, so a count taken on
    # the bill-payment or store-cash basis read as a huge shortage — and a shortage is a CHARGEBACK
    # against the rep. The count is now scored on the basis the counter was actually looking at, through
    # the same pure function the report renders. Omitted/unknown ⇒ the historical default (total_cash),
    # so every existing caller and every stored count keeps its meaning byte-for-byte.
    # AND THE ROW NOW RECORDS WHICH (owner 2026-10-02, mig 1036). #348 fixed the scoring but left
    # the stored row silent about its basis, so two rows reading "short $230" could be shortages in
    # two different cashes. The amounts and the basis come from ONE call — `count_row_fields` — so a
    # stored amount cannot be written without the question it answered. This handler no longer
    # composes `expected_cash` + `count_fields` itself; that pairing is the pure module's own.
    cf = envelope_report_mod.count_row_fields(crow, payload.counted_amount,
                                              _org_tender_axis(client, org_id),
                                              payload.tolerance, payload.basis)

    # existing count row (for re-counts + existing chargeback link)
    existing = []
    try:
        existing = (client.schema("commcalc").table("envelope_count").select("*")
                    .eq("org_id", org_id).eq("closing_row_id", row_id).limit(1).execute().data) or []
    except Exception as e:
        raise HTTPException(400, f"run migration 936 first (commcalc.envelope_count): {str(e)[:160]}")
    prior = existing[0] if existing else {}
    chargeback_id = prior.get("chargeback_id")
    cb_row = None
    if chargeback_id:
        try:
            _cbs = (client.schema("commcalc").table("ops_chargeback").select("*")
                    .eq("org_id", org_id).eq("id", chargeback_id).limit(1).execute().data) or []
            cb_row = _cbs[0] if _cbs else None
        except Exception:
            cb_row = None

    want_cb = bool(payload.assign_chargeback) and cf["status"] == "short"
    if want_cb and not cb_row:
        shortage = envelope_report_mod.shortage_amount(cf["variance"])
        emps = ops_chargebacks._employee_roster(client, org_id)
        eff_id, eff_name = ops_chargebacks._resolve_roster(emps, None, crow.get("employee_name"))
        parent = envelope_report_mod.chargeback_parent_row(org_id, crow, eff_id, eff_name, shortage)
        if parent:
            # mig-504 parent idempotency key: one envelope_short per (employee, store, day)
            if ops_chargebacks._cb_exists(client, org_id, parent["employee_id"], parent["store_code"],
                                          envelope_report_mod.ENVELOPE_SHORT_REASON, parent["incident_date"]):
                try:
                    _ex = (client.schema("commcalc").table("ops_chargeback").select("*")
                           .eq("org_id", org_id).eq("employee_id", parent["employee_id"])
                           .eq("store_code", parent["store_code"])
                           .eq("reason", envelope_report_mod.ENVELOPE_SHORT_REASON)
                           .eq("incident_date", parent["incident_date"]).is_("parent_id", "null")
                           .limit(1).execute().data) or []
                    cb_row = _ex[0] if _ex else None
                except Exception:
                    cb_row = None
            else:
                try:
                    ins = client.schema("commcalc").table("ops_chargeback").insert(parent).execute()
                    cb_row = (ins.data or [parent])[0]
                except Exception as e:
                    print(f"WARN envelope_short chargeback insert failed: {e}")
            chargeback_id = (cb_row or {}).get("id")
    elif not want_cb and cb_row and (cb_row.get("status") or "pending") == "pending":
        # un-assign: pending only — a decided (posted/waived) chargeback is money history.
        try:
            (client.schema("commcalc").table("ops_chargeback").delete()
             .eq("org_id", org_id).eq("id", chargeback_id).eq("status", "pending").execute())
            chargeback_id, cb_row = None, None
        except Exception as e:
            print(f"WARN envelope_short chargeback delete failed: {e}")

    body = {
        "org_id": org_id, "closing_row_id": row_id,
        "store_code": crow.get("store_code"), "close_date": crow.get("close_date"),
        "employee_name": crow.get("employee_name"),
        **cf,
        "comment": (str(payload.comment).strip() if payload.comment is not None else prior.get("comment")),
        # WHO COUNTED (owner 2026-10-01: "with dates and by who"; §19.34). This used to land the
        # literal string "management" on every save — the row recorded THAT management counted and
        # never WHO, while the pickup side named the person. The actor is now the signed-in uid from
        # THE one home, `_caller_uid` (a canonical UUID, or None when no signed-in user resolves —
        # RBAC off, automation, an agent). Never a sentinel: §19.34's whole point is that the
        # database's own "unknown" is NULL, and a reader words it as "system".
        # A prior count's actor is preserved when this save cannot resolve one, so re-counting from
        # an automation does not erase the person who counted first.
        "counted_by": (_caller_uid(authorization) or prior.get("counted_by") or None),
        "counted_at": _now(), "chargeback_id": chargeback_id, "updated_at": _now(),
    }
    # DEGRADE, LOUDLY, WHILE MIG 1036 IS UNAPPLIED. The basis column is additive, so a database
    # that has not had 1036 run rejects the whole upsert on an unknown column — which would break a
    # working screen over a column nobody has yet. The count is saved without the basis and the
    # server SAYS so (`basis_stored: false` in the reply, and a WARN naming the migration), because
    # the one thing never acceptable is saving it silently and letting the receipt imply the basis
    # was recorded. `counted_basis` already words a missing basis as un-recorded, so the row reads
    # correctly either way.
    _ec = client.schema("commcalc").table("envelope_count")
    basis_stored = True
    try:
        saved = _ec.upsert(body, on_conflict="org_id,closing_row_id").execute()
    except Exception as e:
        if envelope_report_mod.COUNT_BASIS_COLUMN not in str(e):
            raise
        print(f"WARN envelope_count.basis not stored (run migration 1036): {str(e)[:160]}")
        basis_stored = False
        body = {k: v for k, v in body.items() if k != envelope_report_mod.COUNT_BASIS_COLUMN}
        saved = _ec.upsert(body, on_conflict="org_id,closing_row_id").execute()
    out = (saved.data or [body])[0]
    # THE CORRECTION TRAIL (owner 2026-10-10, mig 1071). This handler UPSERTS, so a re-count has
    # always replaced the previous figure with nothing kept — and this is the figure that can become
    # a chargeback against the rep. `prior` is the row as it was read, `body` is exactly what was
    # written; a re-save of the same number writes no revision, and a first count writes none either.
    rev = _write_count_revisions(
        client, org_id, _count_revision.SUBJECT_ENVELOPE_COUNT,
        prior.get("id") or out.get("id"),
        {"store_code": crow.get("store_code"),
         "close_date": str(crow.get("close_date") or "")[:10],
         "employee_name": crow.get("employee_name")},
        prior, body, changed_by=body.get("counted_by"))
    return {"ok": True, "count": out, "chargeback": cb_row, "basis_stored": basis_stored,
            "corrections": rev["corrections"], "history_recorded": rev["recorded"],
            "history_detail": rev["detail"]}


class DecideEnvelopeChargebackIn(LaxModel):
    id: Any = None
    decision: Any = None
    notes: Any = None


@router.post("/envelope-chargeback/decide")
def decide_envelope_chargeback(payload: DecideEnvelopeChargebackIn,
                               authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Post (deduct from the rep's commission) or waive one pending envelope_short chargeback —
    the SAME decide machinery as missed_dm_verify, reason-filtered so this endpoint can't decide
    another reason's row. Management-review gated."""
    require_org(org_id)
    client = sb()
    if not _can_mgmt_review(_caller_perms(client, authorization)):
        raise HTTPException(403, "Deciding a chargeback is permission-restricted (not available to DMs).")
    cb_id = (str(payload.id or "")).strip()
    if not cb_id:
        raise HTTPException(400, "id required")
    try:
        row = ops_chargebacks.decide_chargeback(
            client, org_id, cb_id, (payload.decision or "").strip(),
            decided_by=_caller_email(client, authorization), notes=payload.notes,
            reason_filter=envelope_report_mod.ENVELOPE_SHORT_REASON)
    except LookupError:
        raise HTTPException(404, "chargeback not found")
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"ok": True, "chargeback": row}


# ── Closing entry-quality coaching (owner directive 2026-09-02, mig 937) ────────────────────────
# ── CARD-SETTLEMENT TALLY: declared closing figures vs the processors' scraped totals ────────────
# Owner directive 2026-09-04: "need to scrape the reports on a daily basis and tally with our
# platform as entered by the employees". Pure math + config resolution in
# closing/external_credit_recon.py (proof harness_external_credit_recon.py); the short/over/match
# verdict IS envelope_report.count_fields (mig 936), reused — never a second classifier.
#
# NOTHING IS HARDCODED HERE (owner 2026-09-04):
#   • WHICH declared column feeds which processor role — closing_tender_def.processor_key (mig 960)
#     over the house default map in external_credit_recon.DEFAULT_TENDER_PROCESSOR.
#   • WHERE the scraped settlement rows live — commcalc.report_pull_map (mig 207: report_key →
#     target_table + column_map, org row overriding the house row), written by the portal-scrape
#     side. No table name, no column name and no processor BRAND appears in this code.
#   • WHICH merchant id is which store — storeops.store_merchant_id (mig 902), the same resolution
#     the ePay/VidaPay feeds use.
#   • THE TOLERANCE — metric_source_of_truth (mig 923) metric 'card_settlement', house default 0.
#   • STORE → MARKET, and the market OPTION LIST — core.scope.market_by_code +
#     core.scope.org_market_options (§13a/§13c), the cached canonical union. No store-vocabulary
#     market column is read here, so this adds no resolution site for
#     harness_market_resolution_guard and the dropdown can never miss a one-vocabulary market.
def _settlement_feed_spec(client, org_id):
    """The mig-207 `report_pull_map` row for the daily settlement feed: (target_table, column_map).
    Org row wins over the house row (seeded by mig 955 → `commcalc.merchant_settlement_day`).
    None ⇒ the feed is not registered yet and every cell reports the honest gap
    `no_processor_data` — never a fake zero."""
    try:
        rows = (client.schema("commcalc").table("report_pull_map")
                .select("org_id,report_key,target_table,column_map,processor,enabled")
                .in_("org_id", sorted({org_id, ORG_ID}))
                .eq("report_key", _external_credit_recon.SETTLEMENT_REPORT_KEY)
                .execute().data) or []
    except Exception as e:
        print(f"WARN report_pull_map read failed for the settlement feed: {e}")
        return None
    rows = [r for r in rows if r.get("enabled") is not False and r.get("target_table")]
    if not rows:
        return None
    row = next((r for r in rows if str(r.get("org_id")) == str(org_id)), rows[0])
    return {"table": str(row.get("target_table") or "").split(".")[-1],
            "column_map": row.get("column_map") if isinstance(row.get("column_map"), dict) else {},
            "processor": str(row.get("processor") or "").strip()}


def _settlement_rows_for_days(client, org_id, date_from, date_to):
    """(normalized settlement rows, {role: days covered}, spec) for the whole window, BOTH roles.

    THE ADAPTER SEAM (owner 2026-09-04 split of work): the portal-scrape side owns the table
    (mig 955 `merchant_settlement_day`) and REGISTERS it in the mig-207 registry; this reads it by
    NAME FROM CONFIG, maps its columns through the SAME registry row onto external_credit_recon's
    documented canonical shape, and degrades to 'no feed' on anything unexpected. Adding a processor,
    or renaming one of its columns, is a config row on either side — never a code change on this one.

    Each row states its OWN role (the registry's column_map names the column), so one feed serves
    both legs of the tally and a tenant that runs a portal in the other role edits config only."""
    spec = _settlement_feed_spec(client, org_id)
    if not spec:
        return [], {}, None
    cm = spec["column_map"]
    day_cols = ([cm["day"]] if isinstance(cm.get("day"), str) else
                list(_external_credit_recon.DEFAULT_SETTLEMENT_FIELDS["day"]))
    raw = []
    for col in day_cols:
        try:
            raw = (client.schema("commcalc").table(spec["table"]).select("*")
                   .eq("org_id", org_id).gte(col, date_from).lte(col, date_to)
                   .limit(_SUBMISSIONS_MAX_ROWS).execute().data) or []
            break
        except Exception:
            continue
    rows = _external_credit_recon.normalize_settlement_rows(raw, cm)
    days = {}
    for r in rows:
        if r.get("day") and r.get("role") in _external_credit_recon.ROLES:
            days.setdefault(r["role"], set()).add(r["day"])
    return rows, days, spec


def _settlement_tolerance(client, org_id):
    """Per-org tolerance for the tally — the EXISTING mig-923 metric_source_of_truth row
    (metric 'card_settlement'). No row / no table ⇒ 0.00 = exact match, the house default."""
    try:
        rows = (client.schema("commcalc").table("metric_source_of_truth")
                .select("tolerance,enabled").eq("org_id", org_id)
                .eq("metric", "card_settlement").limit(1).execute().data) or []
    except Exception:
        return 0.0
    if not rows or rows[0].get("enabled") is False:
        return 0.0
    try:
        return abs(round(float(rows[0].get("tolerance") or 0), 2))
    except (TypeError, ValueError):
        return 0.0


@router.get("/external-credit-recon")
def external_credit_recon(date_from: str = None, date_to: str = None,
                          market: str = None, markets: str = None, stores: str = None,
                          role: str = "", status: str = "",
                          authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Per (store, day, processor role): DECLARED at closing vs SETTLED by the processor, with the
    variance and a short/over/match verdict from the mig-936 truth table.

    RULE FIVE standard filters (date range + markets/stores, bucket-aware markets) + `role`
    (external_cc|pos_merchant) + `status` (short|over|match|variance|gap|no_processor_data|
    no_declared_data|dm_merged). Manager-span keyset enforced at admission, exactly as
    /closing/envelope-report and /closing/submissions do.

    GATE: `billpay_pickup.can_see_cash_recon` — market manager and above, the mig-434 pay-visibility
    posture, fail-closed; the SAME gate (and the same per-org `storeops.tenants
    .cash_recon_visible_roles` allow-list) as the management cash recon, reused rather than a second
    gate invented. A tenant widens it by config, never by code."""
    require_org(org_id)
    client = sb()
    from . import billpay_pickup as _bp_gate
    if not _bp_gate.can_see_cash_recon(authorization, org_id, client):
        raise HTTPException(403, "Card-settlement recon is restricted to market managers and above")
    today = _biz_today_iso()
    if not date_from and not date_to:
        date_from, date_to = today[:8] + "01", today
    else:
        date_to = date_to or today
        date_from = date_from or (date_to[:8] + "01")
    try:
        date_from = dateparser.parse(str(date_from)).date().isoformat()
        date_to = dateparser.parse(str(date_to)).date().isoformat()
    except Exception:
        raise HTTPException(400, "date_from/date_to must be valid dates (YYYY-MM-DD)")
    if date_from > date_to:
        date_from, date_to = date_to, date_from

    roles = tuple(r for r in _external_credit_recon.ROLES
                  if not str(role or "").strip() or r == str(role).strip())
    if not roles:
        raise HTTPException(400, f"role must be one of {', '.join(_external_credit_recon.ROLES)}")

    # ── config: which declared column feeds which role (mig 960 over the house default map) ──────
    tender_defs = []
    try:
        tender_defs = (client.schema("commcalc").table("closing_tender_def")
                       .select("tender_key,processor_key,is_active")
                       .eq("org_id", org_id).execute().data) or []
    except Exception:
        tender_defs = []                                  # pre-111/pre-960 ⇒ house default map
    cols_by_role = _external_credit_recon.role_columns(tender_defs)

    # ── DECLARED leg: the employees' closing rows, DM split applied (mig 961) ────────────────────
    crows = (client.schema("commcalc").table("daily_closing")
             .select("store_code,store_address,store_name,close_date,t_credit,t_ext_cc,tenders")
             .eq("org_id", org_id).gte("close_date", date_from).lte("close_date", date_to)
             .limit(_SUBMISSIONS_MAX_ROWS).execute().data) or []

    from app.modules.storeops.router import scope_keyset, in_keyset
    ks = scope_keyset(authorization, org_id)
    if ks is not None:
        crows = [r for r in crows if in_keyset(ks, r.get("store_code"), r.get("store_address"))]

    declared = _external_credit_recon.declared_cells(crows, cols_by_role)
    try:
        ov = _verified_overlay.build_overlay_map(client, org_id,
                                                 sorted({d for (_c, d) in declared}))
        _external_credit_recon.apply_dm_split(declared, ov)
    except Exception as e:
        print(f"WARN dm overlay unavailable for card-settlement recon: {e}")

    # ── SETTLED leg: the scraped processor totals, per role, via the mig-207 registry ────────────
    srows, feed_days, spec = _settlement_rows_for_days(client, org_id, date_from, date_to)
    feeds = {r: {"registered": spec is not None, "days_covered": len(feed_days.get(r) or set())}
             for r in roles}
    # A scraped row whose merchant id was not mapped at ingest resolves here through the SAME
    # mig-902 map (a store mapped since the pull is picked up without a re-scrape); whatever still
    # will not resolve is SURFACED as unmapped, never counted as $0 for a store.
    by_merchant = {}
    if spec is not None:
        try:
            from app.modules.storeops import merchant_ids as _merchant_ids
            for _proc in {spec.get("processor") or "", *_external_credit_recon.ROLES}:
                if _proc:
                    by_merchant.update(_merchant_ids.resolve_map(org_id, _proc) or {})
        except Exception:
            by_merchant = {}
    settled, unmapped = _external_credit_recon.settlement_cells(srows, by_merchant)
    settled = {k: {r: v for r, v in slot.items() if r in roles}
               for k, slot in settled.items()}
    settled = {k: v for k, v in settled.items() if v}
    if ks is not None:
        settled = {k: v for k, v in settled.items()
                   if k in declared or in_keyset(ks, k[0], k[0])}

    # ── MARKET from THE canonical union index; ADDRESS from the roster (display only) ────────────
    # §13a doctrine (owner 2026-09-03 "1115 Liberty Ave … assigned LI … does not show up under any
    # filter … fix once for all"; 2026-09-04 "fixed as a design not a band aid"): market resolves
    # through `core.scope.market_by_code` — the cached union of storeops.stores ∪
    # commcalc.store_mapping ∪ commcalc.store_aliases, with the code-group fold — and NEVER by
    # reading a market column off ONE vocabulary table.
    #
    # It matters MORE here than on a roster-joined report, for two reasons this report is the first
    # to have: (a) a SETTLEMENT-ONLY store-day — the processor settled money for a store that filed
    # no closing row — has no roster row to join a market from at all; (b) a store whose market is
    # spelled only in `store_mapping` (the mirror of B-1115/LI, whose market is only on
    # `storeops.stores`) would bucket '(no market)' and vanish the instant a market filter is
    # picked, silently hiding real settled money. The roster read below therefore takes ADDRESS
    # ONLY — it is not a market-vocabulary read (harness_market_resolution_guard).
    market_set = _resolve_market_filter(market, markets)
    store_set = _resolve_store_filter(stores)
    market_filter_skipped = False
    try:
        from app.core import scope as _cscope
        mkt_by_code = _cscope.market_by_code(client, org_id)
    except Exception as e:
        print(f"WARN canonical market index unavailable for card-settlement recon: {e}")
        mkt_by_code = {}
        if market_set is not None:
            market_filter_skipped = True     # NIT-4b posture: never mis-drop on a degraded index read
            market_set = None
    addr_by_code = {}
    try:
        for srow in ((client.schema("storeops").table("stores").select("store_code,address")
                      .eq("org_id", org_id).execute().data) or []):
            _c = str(srow.get("store_code") or "").strip().upper()
            if _c:
                addr_by_code[_c] = srow.get("address") or _c
    except Exception as e:
        print(f"WARN store roster unavailable for card-settlement recon labels: {e}")
    for r in crows:            # a closing row labels a store the roster does not carry
        _c = str(r.get("store_code") or "").strip().upper()
        if _c:
            addr_by_code.setdefault(_c, r.get("store_address") or r.get("store_name") or _c)
    meta_by_store = {code: {"store_address": addr_by_code.get(code) or code,
                            "market": _market_bucket(mkt_by_code.get(code))}
                     for code in ({c for (c, _d) in declared} | {c for (c, _d) in settled})}

    rows = _external_credit_recon.assemble_rows(
        declared, settled, tolerance=_settlement_tolerance(client, org_id), roles=roles,
        meta_by_store=meta_by_store, feed_days=feed_days or None)
    if store_set is not None:
        rows = [r for r in rows if (r.get("store_code") or "") in store_set]
    if market_set is not None:
        rows = [r for r in rows
                if str(r.get("market") or "(no market)").casefold() in market_set]
    rows = _external_credit_recon.status_filter(rows, status)

    # The tenant's own name for the external field — the mig-945/953/960 preset machinery, resolved
    # server-side so the screen, the export and the emailed copy can never disagree (RULE TWO).
    labels = {}
    try:
        from app.modules.commcalc import report_labels as _report_labels
        _pl = _report_labels.load_report_labels(client, org_id)
        _cols = ((_pl.get("columns") or {}).get(_pl.get("default_carrier") or "")
                 or (_pl.get("columns") or {}).get("_") or {})
        labels[_external_credit_recon.EXTERNAL_CC] = _cols.get("closing_t_ext_cc") or \
            _report_labels.DEFAULT_COLUMN_LABELS.get("closing_t_ext_cc")
    except Exception as e:
        print(f"WARN report labels unavailable for card-settlement recon: {e}")
    # §13c ENUMERATION doctrine (harness_market_enumeration_guard pins this function CANONICAL):
    # the market dropdown is the org's canonical vocabulary ∪ the stamps THIS report's own rows
    # carry — never "whatever markets happened to load" — so a market recorded on one vocabulary
    # only (B-1115/LI, or its store_mapping-only mirror) can never go missing from this filter, and
    # a market on a settlement-only store is still selectable. The "(no market)" sentinel is
    # appended by the PAGE after composing, per the doctrine.
    _present = {m for m in (r.get("market") for r in rows) if m and m != "(no market)"}
    try:
        from app.core import scope as _cscope_opts
        market_options = _cscope_opts.org_market_options(client, org_id, _present)
    except Exception as e:                       # pragma: no cover - I/O guard
        print(f"WARN card-settlement recon org_market_options failed: {e}")
        market_options = sorted(_present)
    _totals = _external_credit_recon.totals(rows)
    return {"rows": rows, "totals": _totals,
            # §CORE-17. The settled leg's table is the mig-207 registry row, not a constant: `spec`
            # is None when no processor feed is registered, and the settled tile's rows then carry no
            # origin — the honest answer, matching the `feeds.registered` banner on the screen.
            "drilldown": _external_credit_drilldown.drilldowns(
                rows, _totals, settlement_table=((spec or {}).get("table") or None)),
            "date_from": date_from, "date_to": date_to,
            "roles": list(roles), "role_titles": {**_external_credit_recon.ROLE_TITLES, **labels},
            "feeds": feeds, "unmapped": unmapped[:200], "unmapped_count": len(unmapped),
            "market_options": market_options,
            "market_filter_skipped": market_filter_skipped}


# "Need a training walkthru for an employee if their data is not entered correctly for a second
# day in a row… guiding them how to correct it." Pure detection in closing/entry_quality.py
# (proof harness_closing_entry_quality.py); thresholds/signals/message/tour are per-org config
# with house defaults (RULE TWO).
def _entry_quality_cfg(client, org_id):
    row = None
    try:
        rows = (client.schema("commcalc").table("closing_entry_quality_config").select("*")
                .eq("org_id", org_id).limit(1).execute().data) or []
        row = rows[0] if rows else None
    except Exception:
        row = None                                   # pre-937 ⇒ house defaults
    return entry_quality.resolve_config(row)


def _entry_quality_scan(client, org_id, date_from, date_to, cfg):
    """(days_by_emp, rows_scanned) — the shared detection read: the window's daily_closing rows +
    their store-days' verification rows, through the pure signal classifier."""
    rows = (client.schema("commcalc").table("daily_closing")
            .select("close_date,store_code,employee_name,auto_accepted,mgmt_flag")
            .eq("org_id", org_id).gte("close_date", date_from).lte("close_date", date_to)
            .limit(_SUBMISSIONS_MAX_ROWS).execute().data) or []
    dates = sorted({str(r.get("close_date") or "")[:10] for r in rows if r.get("close_date")})
    vers = {}
    if dates:
        try:
            vrows = (client.schema("commcalc").table("daily_closing_verification").select("*")
                     .eq("org_id", org_id).in_("close_date", dates).execute().data) or []
            vers = {(v.get("store_code"), str(v.get("close_date"))[:10]): v for v in vrows}
        except Exception:
            vers = {}
    return entry_quality.incorrect_days(rows, vers, cfg["signals"]), len(rows)


@router.get("/entry-quality")
def entry_quality_report(date_from: str = None, date_to: str = None,
                         authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Management view: per-employee incorrect-entry days + consecutive streaks over a date range
    (defaults to the last 14 days). Read-only; span keyset applies through the underlying rows'
    stores implicitly (reasons carry NO dollar amounts — nothing here leaks B2B money)."""
    require_org(org_id)
    client = sb()
    today = _biz_today_iso()
    if not date_to:
        date_to = today
    if not date_from:
        date_from = (dateparser.parse(date_to) - timedelta(days=13)).date().isoformat()
    try:
        date_from = dateparser.parse(str(date_from)).date().isoformat()
        date_to = dateparser.parse(str(date_to)).date().isoformat()
    except Exception:
        raise HTTPException(400, "date_from/date_to must be valid dates (YYYY-MM-DD)")
    cfg = _entry_quality_cfg(client, org_id)
    days_by_emp, scanned = _entry_quality_scan(client, org_id, date_from, date_to, cfg)
    flagged = entry_quality.needs_walkthrough(days_by_emp, cfg["threshold_days"])
    return {"date_from": date_from, "date_to": date_to, "rows_scanned": scanned,
            "config": {k: cfg[k] for k in ("enabled", "threshold_days", "signals", "notify_channel", "tour_slug")},
            "by_employee": {e: d for e, d in days_by_emp.items()},
            "needs_walkthrough": flagged}


@router.get("/entry-quality/me")
def entry_quality_me(employee_name: str = "", authorization: str = Header(default=""),
                     org_id: str = ORG_ID):
    """The rep-facing banner feed for the closing submit page: does THIS employee currently need
    the walkthrough (threshold consecutive incorrect days, streak ending within the last 3 days),
    with the org's guidance message + tour slug. NO dollar amounts — only that entries needed
    correction (money secrecy: the rep never sees the B2B figures)."""
    require_org(org_id)
    if not (employee_name or "").strip():
        raise HTTPException(400, "employee_name required")
    client = sb()
    # WHOSE banner this is (index §CORE-72). `/me` was the ONE of the platform's 31 "me / my / mine"
    # routes that did not even take `authorization`, so it could not ask: the access probe typed 11
    # colleagues' names from the chat directory and this route answered about every one of them. The
    # same one answer as the submit, so a manager on this screen still sees the picked employee's
    # banner — which is what the screen is for on a manager's login.
    _require_own_person(client, org_id, authorization, employee_name)
    cfg = _entry_quality_cfg(client, org_id)
    if not cfg["enabled"]:
        return {"needs_walkthrough": False, "enabled": False}
    today = _biz_today_iso()
    date_from = (dateparser.parse(today) - timedelta(days=13)).date().isoformat()
    days_by_emp, _n = _entry_quality_scan(client, org_id, date_from, today, cfg)
    mine = {e: d for e, d in days_by_emp.items()
            if _name_match(e, employee_name)}
    merged = {}
    for d in mine.values():
        for day, reasons in d.items():
            merged[day] = sorted(set(merged.get(day, []) + reasons))
    flagged = entry_quality.needs_walkthrough({employee_name: merged} if merged else {},
                                             cfg["threshold_days"], recent_within=3, as_of=today)
    if not flagged:
        return {"needs_walkthrough": False, "enabled": True}
    f = flagged[0]
    return {"needs_walkthrough": True, "enabled": True,
            "streak": f["streak"], "streak_start": f["streak_start"], "streak_end": f["streak_end"],
            "days": sorted(f["days"].keys()),
            "message": entry_quality.guidance_message(cfg["message_template"], employee_name, f["days"]),
            "tour_slug": cfg["tour_slug"]}


async def _run_entry_quality_coaching(org_id=None):
    """For each org (or one): detect employees who just crossed the threshold (streak ending
    yesterday/today), record ONE coaching row per (employee, streak_end) — the idempotency key —
    and notify per the org's configured channel. In-app-only orgs still get the log row (the
    management report + banner read live; the log proves when the nudge first fired)."""
    client = sb()
    try:
        org_rows = (client.schema("commcalc").table("daily_closing").select("org_id")
                    .gte("close_date", (datetime.now(timezone.utc) - timedelta(days=3)).date().isoformat())
                    .limit(50000).execute().data) or []
        orgs = sorted({r.get("org_id") for r in org_rows if r.get("org_id")})
    except Exception:
        orgs = []
    if org_id:
        orgs = [o for o in orgs if o == org_id] or [org_id]
    results = []
    for oid in orgs:
        try:
            cfg = _entry_quality_cfg(client, oid)
            if not cfg["enabled"]:
                continue
            today = _biz_today_iso()
            date_from = (dateparser.parse(today) - timedelta(days=13)).date().isoformat()
            days_by_emp, _n = _entry_quality_scan(client, oid, date_from, today, cfg)
            flagged = entry_quality.needs_walkthrough(days_by_emp, cfg["threshold_days"],
                                                     recent_within=1, as_of=today)
            for f in flagged:
                body = {
                    "org_id": oid, "employee_name": f["employee_name"],
                    "streak_end": f["streak_end"], "streak_days": f["streak"],
                    "reasons": f["days"],
                    "message": entry_quality.guidance_message(cfg["message_template"],
                                                              f["employee_name"], f["days"]),
                    "notified_via": "inapp_only",
                }
                try:
                    ins = (client.schema("commcalc").table("closing_entry_coaching")
                           .insert(body).execute())
                    if not (ins.data or []):
                        continue
                except Exception:
                    continue           # duplicate (already coached for this streak) or pre-937
                sent_via = []
                if cfg["notify_channel"] in ("email", "both") or cfg["notify_channel"] in ("whatsapp", "both"):
                    try:
                        emp = next((e for e in ops_chargebacks._employee_roster(client, oid)
                                    if _name_match(e.get("name"), f["employee_name"])), None)
                    except Exception:
                        emp = None
                    email = (emp or {}).get("email") if emp else None
                    if email and cfg["notify_channel"] in ("email", "both"):
                        try:
                            from app.modules.notify.channels import email_resend
                            if email_resend.is_configured():
                                await email_resend.send_email(
                                    email, "Daily closing — quick training walkthrough",
                                    "<p>" + body["message"].replace("\n", "<br>") + "</p>",
                                    org_id=oid, purpose="closing_training_nudge")
                                sent_via.append("email")
                        except Exception:
                            pass
                if sent_via:
                    try:
                        (client.schema("commcalc").table("closing_entry_coaching")
                         .update({"notified_via": "+".join(sent_via)})
                         .eq("org_id", oid).eq("employee_name", f["employee_name"])
                         .eq("streak_end", f["streak_end"]).execute())
                    except Exception:
                        pass
                results.append({"org_id": oid, "employee": f["employee_name"],
                                "streak": f["streak"], "via": "+".join(sent_via) or "inapp_only"})
        except Exception as e:
            print(f"entry-quality coaching sweep failed for org {oid} (non-fatal): {e}")
    return results


@router.post("/entry-quality/run-due")
async def entry_quality_run_due(x_notify_secret: str = Header(default="")):
    """pg_cron entrypoint (NOTIFY_RUN_SECRET) — nightly coaching sweep across all tenants with
    recent closings. Idempotent per (employee, streak_end)."""
    if not verify_notify_secret(x_notify_secret):
        raise HTTPException(403, "forbidden")
    return {"coached": await _run_entry_quality_coaching()}


@router.post("/entry-quality/run")
async def entry_quality_run_now(org_id: str = ORG_ID):
    """Manual trigger for one tenant (testing)."""
    require_org(org_id)
    return {"coached": await _run_entry_quality_coaching(org_id)}


# ── Alert crons (pg_cron → run-due, NOTIFY_RUN_SECRET-guarded) ──────────────────────────────────
def _biz_today_iso():
    from datetime import datetime as _dt, timezone as _tz
    try:
        from zoneinfo import ZoneInfo
        return _dt.now(_tz.utc).astimezone(ZoneInfo(settings.BUSINESS_TZ or "America/New_York")).date().isoformat()
    except Exception:
        return _dt.now(_tz.utc).date().isoformat()


async def _run_closing_missing_alerts(org_id=None):
    """For each tenant with the gate on + a deadline that has passed today, alert (DM + extras) about
    every store that has NO daily closing submitted for today. Deduped per store+date."""
    from datetime import datetime as _dt, timezone as _tz
    c = sb()
    tens = (c.schema("storeops").table("tenants")
            .select("org_id,closing_deadline,closing_gate_enabled").eq("closing_gate_enabled", True).execute().data) or []
    if org_id:
        tens = [t for t in tens if t.get("org_id") == org_id]
    today = _biz_today_iso()
    results = []
    for t in tens:
        oid = t.get("org_id")
        dl = (t.get("closing_deadline") or "").strip()
        if not dl:
            continue
        # only after the deadline (business-local)
        try:
            now_biz = _biz_now_hhmm()
            if now_biz < dl:
                continue
        except Exception:
            pass
        stores = (c.schema("storeops").table("stores").select("store_code,address").eq("org_id", oid).execute().data) or []
        # THE ROSTER, THE CLOSINGS AND THE TRIES ARE THREE VOCABULARIES (index §29.12 / §13). The
        # roster carries canonical codes, the other two carry whatever the submit sent, and a
        # raw-string compare then nags a store that DID close or DID try. Matched on the one key.
        _skey = _store_key_resolver(c, oid)
        closed = {_unfinished.store_key(_skey, r.get("store_code")) for r in
                  ((c.schema("commcalc").table("daily_closing").select("store_code")
                    .eq("org_id", oid).eq("close_date", today).execute().data) or [])}
        # WHO PRODUCES THIS STORE'S CLOSING (owner 2026-10-02, mig 1035) — dereference the registry.
        # A store on the sales feed has NOBODY to nag: "the closing was not submitted by the deadline"
        # would be a false accusation against a store the tenant deliberately took off submissions.
        # Its own failure mode (the feed never landed) is reported by the derivation sweep's
        # `skipped[].reason` and by the stale-store attention provider, not by this alert.
        _srcmap = _closing_source_map(c, oid, [str(s.get("store_code") or "") for s in stores])
        # STARTED AND NOT FINISHED IS NOT "NOT SUBMITTED" (owner 2026-10-04, index §29.12). A rep the
        # close gate sent back to recount HAS submitted; telling them nobody did is a false
        # accusation and buries the thing that actually needs doing, which is the correction. The day
        # is still open either way, so the alert still fires — it just says the true thing. The state
        # is decided only by closing/unfinished_day.describe; no amount or variance reaches the copy,
        # because this alert goes to the store as well as the DM.
        try:
            _att_rows = (c.schema("commcalc").table("closing_attempt").select("*")
                         .eq("org_id", oid).eq("close_date", today).execute().data) or []
        except Exception:
            _att_rows = []
        _att_by_sc = {}
        for _a in _att_rows:
            _att_by_sc.setdefault(_unfinished.store_key(_skey, _a.get("store_code")), []).append(_a)
        for s in stores:
            sc = s.get("store_code")
            _sk = _unfinished.store_key(_skey, sc)
            if not sc or _sk in closed:
                continue
            if not _closing_src.expects_rep_submission(_srcmap.get(str(sc), _closing_src.HOUSE_DEFAULT)):
                continue
            _where = s.get("address") or sc
            _st = _unfinished.describe(None, _att_by_sc.get(_sk) or [])
            if _st["state"] == _unfinished.AWAITING_CORRECTION:
                _subject = f"Daily closing STARTED but not finished — {sc} ({today})"
                _text = (f"The daily closing for {_where} was entered on {today} but the figures did "
                         f"not match, so it was sent back to be corrected and has not been "
                         f"resubmitted. Nothing is recorded for the day until it is. Open the "
                         f"closing again — the numbers already entered are still there.")
            elif _st["state"] == _unfinished.TURNED_AWAY:
                _subject = f"Daily closing could not be submitted — {sc} ({today})"
                _text = (f"Somebody tried to submit the daily closing for {_where} on {today} and it "
                         f"was turned away, so nothing is recorded for the day. The reason is on the "
                         f"Management Review screen.")
            else:
                _subject = f"Daily closing NOT submitted — {sc} ({today})"
                _text = (f"The daily closing for {_where} was not submitted by the "
                         f"{dl} deadline on {today}. The closing must be submitted before the store closes.")
            res = await _send_alert(
                c, oid, "closing_missing", subject=_subject, text=_text,
                ref_key=f"{sc}|{today}", store_code=sc)
            results.append({"org_id": oid, "store": sc, "state": _st["state"], **res})
    return {"checked": len(tens), "alerts": [r for r in results if r.get("sent")]}


async def _run_cash_unpicked_alerts(org_id=None):
    """Alert when store cash hasn't been picked up within cash_alert_after_days — one alert per store+date."""
    from datetime import datetime as _dt, timezone as _tz, timedelta as _td
    c = sb()
    tens = (c.schema("storeops").table("tenants").select("org_id,cash_alert_after_days").execute().data) or []
    if org_id:
        tens = [t for t in tens if t.get("org_id") == org_id]
    today = _dt.fromisoformat(_biz_today_iso())
    results = []
    for t in tens:
        oid = t.get("org_id")
        days = t.get("cash_alert_after_days")
        if days in (None, "", 0):
            continue
        try:
            days = int(days)
        except (TypeError, ValueError):
            continue
        cutoff = (today - _td(days=days)).isoformat()
        # closings older than the cutoff whose cash hasn't been marked picked up
        # Counts store-days, never dollars (see the loop below) — so it asks for no cash column at
        # all rather than a hand-spelled pair that reads like an era rule it does not have.
        closings = (c.schema("commcalc").table("daily_closing").select("store_code,close_date")
                    .eq("org_id", oid).lte("close_date", cutoff).gte("close_date", (today - _td(days=days + 14)).isoformat())
                    .execute().data) or []
        picks = {(p.get("store_code") or "", str(p.get("close_date"))) for p in
                 ((c.schema("commcalc").table("cash_pickup").select("store_code,close_date,picked_up")
                   .eq("org_id", oid).eq("picked_up", True).execute().data) or [])}
        by_store = {}
        for cl in closings:
            sc, cd = cl.get("store_code") or "", str(cl.get("close_date"))
            if not sc or (sc, cd) in picks:
                continue
            by_store.setdefault(sc, {"n": 0, "oldest": cd})
            by_store[sc]["n"] += 1
            by_store[sc]["oldest"] = min(by_store[sc]["oldest"], cd)
        for sc, info in by_store.items():
            res = await _send_alert(
                c, oid, "cash_unpicked",
                subject=f"Cash not picked up — {sc} ({info['n']} day(s), oldest {info['oldest']})",
                text=(f"Store {sc} has cash that hasn't been picked up for {days}+ days "
                      f"(oldest uncollected: {info['oldest']}). Please arrange collection."),
                ref_key=f"{sc}|{info['oldest']}", store_code=sc)
            results.append({"org_id": oid, "store": sc, **res})
    return {"checked": len(tens), "alerts": [r for r in results if r.get("sent")]}


def _biz_now_hhmm():
    from datetime import datetime as _dt, timezone as _tz
    try:
        from zoneinfo import ZoneInfo
        return _dt.now(_tz.utc).astimezone(ZoneInfo(settings.BUSINESS_TZ or "America/New_York")).strftime("%H:%M")
    except Exception:
        return _dt.now(_tz.utc).strftime("%H:%M")


@router.post("/alerts/run-due")
async def cash_alerts_run_due(x_notify_secret: str = Header(default="")):
    """pg_cron entrypoint (NOTIFY_RUN_SECRET) — run both the missing-closing and cash-unpicked alert
    sweeps across all tenants. Schedule hourly. Deduped, so re-running is safe."""
    if not verify_notify_secret(x_notify_secret):
        raise HTTPException(403, "forbidden")
    missing = await _run_closing_missing_alerts()
    unpicked = await _run_cash_unpicked_alerts()
    return {"closing_missing": missing, "cash_unpicked": unpicked}


@router.post("/alerts/run")
async def cash_alerts_run_now(org_id: str = ORG_ID):
    """Manual trigger for one tenant (testing)."""
    missing = await _run_closing_missing_alerts(org_id)
    unpicked = await _run_cash_unpicked_alerts(org_id)
    return {"closing_missing": missing, "cash_unpicked": unpicked}


@router.get("/pickups")
def closing_pickups(date: str = "", start: str = "", end: str = "", market: str = None,
                    store: str = "", employee: str = "", dm: str = "",
                    stores: str = "", employees: str = "",
                    authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Cash envelopes + their pickup/deposit status, FILTERABLE by date (or start..end range), store(s),
    sales rep/employee(s), and the DM who collected. An envelope = a rep's closing row with cash to
    collect (store_cash + epay_cash > 0) or an envelope photo. `stores`/`employees` (mig-502-era,
    retail-ops-7 item 2) are comma-separated MULTI-select lists, additive to the original singular
    `store`/`employee` (kept for backward compat — a lone `store`/`employee` still narrows exactly as
    before). `stores` is exact-match (store_code) like the original `store`; `employees` is EXACT match
    (the picker on the frontend supplies real roster names) while the legacy `employee` stays a
    substring match, unchanged."""
    if not (date or (start and end)):
        raise HTTPException(400, "date, or start+end, required (YYYY-MM-DD)")
    client = sb()
    # The org's DECLARED tender axis, once per request — the required argument for "which of
    # this row's money is cash" (§29.15, owner report 2026-12-02).
    _pu_axis = _org_tender_axis(client, org_id)
    # retail-ops-26 (cross-endpoint audit, PACKAGE C, explicitly named in the owner's list): the cash
    # envelope pickup list had ZERO manager-span keyset enforcement -- gated below on the same per-row
    # loop that already filters market/store/employee/dm (the envelope list) AND on `not_closed` (the
    # straggler list further down), same "gate at admission" rule as the rest of this package.
    from app.modules.storeops.router import scope_keyset, in_keyset
    ks = scope_keyset(authorization, org_id)
    q = client.schema("commcalc").table("daily_closing").select("*").eq("org_id", org_id)
    q = q.eq("close_date", date) if date else q.gte("close_date", start).lte("close_date", end)
    rows = q.execute().data or []
    # NOTE: local named store_rows (NOT `stores`) — `stores` is the multi-select query param below;
    # this endpoint's 500 (2026-07-16 hotfix) was exactly this roster fetch shadowing that param, so
    # `stores.split(",")` a few lines down blew up with AttributeError on every call. Keep them distinct.
    store_rows = _overlay_canonical_market(client, org_id,
                 (client.schema("storeops").table("stores").select("store_code,address,market,is_active").eq("org_id", org_id).execute().data) or [])
    smeta = {s.get("store_code"): s for s in store_rows if s.get("store_code")}
    # 2026-09-03: the inline stores+store_mapping market fallback (a sibling derivation of the
    # canonical union) is replaced by _overlay_canonical_market above — SAME effect (blank storeops
    # market inherits store_mapping's), one shared index. sm_market kept as an empty map so the
    # downstream `or sm_market.get(code, "")` fallbacks are inert but unchanged.
    sm_market = {}
    pq = client.schema("commcalc").table("cash_pickup").select("*").eq("org_id", org_id)
    pq = pq.eq("close_date", date) if date else pq.gte("close_date", start).lte("close_date", end)
    try:
        picks = pq.execute().data or []
    except Exception:
        picks = []
    pick_by = {((p.get("store_code") or ""), (p.get("employee_name") or ""), str(p.get("close_date"))): p for p in picks}
    store_f, emp_f, dm_f = store.strip().upper(), employee.strip().lower(), dm.strip().lower()
    store_set = {s.strip().upper() for s in stores.split(",") if s.strip()}
    if store_f:
        store_set.add(store_f)
    emp_set = {e.strip().lower() for e in employees.split(",") if e.strip()}
    # Market filter (OWNER BUG REPORT 2026-07-29 — Abid/Ismail: "choose a date, there are no dates
    # available to show cash pickup" for any day other than today; confirmed root cause: this endpoint
    # did a raw exact-string market match, silently dropping EVERY envelope whose store hadn't
    # resolved a market — and this page auto-applies the caller's own market for a market-scoped DM
    # (see pickup/page.tsx's `useEffect`), with no manual market picker to override it, so a DM in that
    # situation could never even SEE the affected envelope, let alone pick it up).
    #
    # DELIBERATELY STRICTER than /closing/summary's bucket-aware "(no market) is excluded unless
    # explicitly selected" rule: this is a CASH-COLLECTION action list, not a read-only report — an
    # envelope with real, uncollected cash must never become invisible because of a store-market
    # metadata gap. So here, an unresolved/blank market ALWAYS bypasses the filter unconditionally
    # (never excluded, not even by an implicit "(no market) not selected"); the filter can only ever
    # exclude an envelope whose store resolved to a REAL, DIFFERENT market than the one active.
    #
    # OWNER BUG REPORT 2026-09-02 (DMs saw ZERO envelopes, admin saw all): the market value is now
    # resolved through the SHARED `_resolve_market_filter` — the same helper /closing/rollup,
    # /closing/summary and the DM-Verify submissions endpoints use — so a scope-'market' DM whose
    # auto-applied grant is the comma-joined multi-market string ("Chicago, NY") matches BOTH markets
    # instead of an exact string no store's market ever equals. Evidence: live LuxeLink 2026-09-02,
    # 12/12 envelopes dropped by the old exact match for DM E189 (grant "Chicago, NY"), 0 dropped by
    # her keyset; the fixed set-match shows all 12. See harness_pickup_market_span.py.
    market_set = _resolve_market_filter(market, None)

    # EEP (mig 506/507): net each envelope's own approved closing_expense lines + envelope_withdrawal
    # amounts out of its cash — "ready_cash" on this page is what's ACTUALLY left in the envelope to
    # collect, not the gross declared figure. Computed once for the whole date/range window (byte-
    # identical to today when neither table is migrated/populated yet — both dicts come back empty).
    _pu_dates = sorted({str(r.get("close_date")) for r in rows if r.get("close_date")})
    _exp_by_row, _exp_by_sd = _envelope.approved_expense_totals(
        client, org_id, date_from=(_pu_dates[0] if _pu_dates else None),
        date_to=(_pu_dates[-1] if _pu_dates else None))
    _wd_by_row, _wd_by_sd = _envelope.withdrawal_totals(
        client, org_id, date_from=(_pu_dates[0] if _pu_dates else None),
        date_to=(_pu_dates[-1] if _pu_dates else None))

    # The basis a pickup written NOW would carry (mig 1039), so each stored row can say whether its
    # own amount still answers the question this screen is asking. Read once for the whole list.
    _amount_basis_now = pickup_amount_basis(client, org_id)
    # Management's own count of the same envelopes, at the pickup's grain — the ONE index
    # (`envelope_report.mgmt_counted_by_envelope`), so "what did management count" is not keyed a
    # second way here (owner report 2026-12-07: "the actual cash picked by the dm or the
    # management"). Empty where nobody has counted, which is the normal case today.
    _mgmt_counted = envelope_report_mod.mgmt_counted_by_envelope(
        client, org_id, date_from=(_pu_dates[0] if _pu_dates else None),
        date_to=(_pu_dates[-1] if _pu_dates else None))

    out, emp_options = [], set()
    for r in rows:
        # THE DRAWER, from the one home that knows both eras (owner bug 2026-10-02). This line used
        # to spell the pre-mig-103 sum, which happens to equal a mig-103+ row's `t_cash` only because
        # `create_row` zeroes the legacy columns — an invariant this screen was silently relying on.
        cash = envelope_report_mod.declared_total_cash(r, _pu_axis)
        cash = _envelope.net_row(cash, r.get("id"), _exp_by_row, _wd_by_row)
        # "Is there an envelope here to collect" is ONE rule, and it now lives in
        # `envelope.is_collectable` — dereferenced here and by the accountability chain's cash
        # columns, so the DM's action list and the report cannot disagree about which store-days had
        # cash waiting. Byte-identical to the inline test it replaces.
        if not _envelope.is_collectable(r, cash):
            continue
        code = r.get("store_code") or ""
        meta = smeta.get(code, {})
        # retail-ops-26: an unresolved envelope (`code` blank) is excluded for a scoped viewer (can't be
        # proven inside a DM's span), unaffected for an unscoped one -- same rule as the rest of this
        # package.
        if ks is not None and not in_keyset(ks, code, meta.get("address")):
            continue
        mk = (meta.get("market") or "").strip() or sm_market.get(code, "")
        if market_set and mk and mk.casefold() not in market_set:
            continue
        # A store filter never excludes a row whose store didn't resolve to a real storeops.stores
        # record (no store_code at all) — it has no store identity a picker could ever offer, same
        # "never silently drop an unresolved row" rule /closing/summary already applies.
        if store_set and code and code.upper() not in store_set:
            continue
        # The rep names that ACTUALLY filed an envelope in this window and scope. Collected BEFORE the
        # employee filter below, so narrowing to one rep never shrinks the list of reps you can pick.
        #
        # OWNER BUG REPORT 2026-09-07: "it does not hold sort by rep". `employees=` is an EXACT match
        # (the picker was assumed to supply real roster names), but the picker offered ONLY
        # storeops.employees — and 252 of the org's 1,729 closing rows since May carry a name that is
        # in no roster ('Waleed', 'Syed 117', 'Abdul K', 'arif', 'Naima', 'Asad Umar', 'Yasir',
        # 'David', 'Venkata Penumatcha'). Those reps were unpickable: absent from the dropdown, and
        # unmatched by the roster spelling of the same person. Returning the names the DATA carries
        # makes every rep visible in the list pickable, which is what the filter always claimed to do.
        # The MATCHING rule is unchanged — still exact, so no filter silently widens.
        _rname_raw = (r.get("employee_name") or "").strip()
        if _rname_raw:
            emp_options.add(_rname_raw)
        _rname = _rname_raw.lower()
        if emp_f and emp_f not in _rname:
            continue
        if emp_set and _rname not in emp_set:
            continue
        p = pick_by.get((code, (r.get("employee_name") or ""), str(r.get("close_date"))))
        if dm_f and dm_f not in ((p or {}).get("picked_up_by") or "").lower():
            continue
        out.append({
            "close_date": str(r.get("close_date")),
            "store_code": r.get("store_code"),
            "store_name": meta.get("address") or r.get("store_address") or r.get("store_name"),
            "market": mk, "employee_name": r.get("employee_name"), "cash": round(cash, 2),
            "envelope_picture": r.get("envelope_picture"),
            # Sign the private-bucket paths at request time (raw path 404s as a relative href).
            "envelope_url": _signed_envelope(r.get("envelope_picture")),
            "picked_up": bool(p and p.get("picked_up")),
            "picked_up_by": p.get("picked_up_by") if p else None,
            "picked_up_at": p.get("picked_up_at") if p else None, "note": p.get("note") if p else None,
            # deposit tracking (mig 089)
            "disposition": p.get("disposition") if p else None,
            "deposit_amount": p.get("deposit_amount") if p else None,
            "deposit_matched": p.get("deposit_matched") if p else None,
            "deposit_flagged": bool(p.get("deposit_flagged")) if p else False,
            "deposit_url": _signed_envelope(p.get("deposit_slip_path")) if p and p.get("deposit_slip_path") else None,
            "pickup_id": p.get("id") if p else None,
            # mig 1039 — WHICH cash the stored `amount` is, worded by the one reader
            # (`pickup_amount_basis` writes it, `pickup_basis_label` reads it). A row from before the
            # column existed says so rather than being read as a claim nobody made.
            "amount_basis": (pickup_basis_label(p.get("amount_basis"), _amount_basis_now)
                             if p else None),
            # mig 949 (owner 2026-09-04): the ACTUAL cash the DM took from the envelope, beside
            # the declared figure, + variance/short-over-match (envelope-report truth table via
            # pickup_actual.row_variance). All None when no actual was recorded — honest absence.
            "actual_picked_amount": (_pickup_actual._f(p.get("actual_picked_amount"))
                                     if p and _pickup_actual.has_actual(p) else None),
            "pickup_variance": (_pickup_actual.row_variance(p) or {}).get("variance") if p else None,
            "pickup_variance_status": (_pickup_actual.row_variance(p) or {}).get("status") if p else None,
            # WHY a variance was refused, where it was (owner question 2026-10-10). None when the
            # comparison stands, so an older reader is byte-identical.
            "pickup_variance_reason": (_pickup_actual.row_variance(p) or {}).get("reason") if p else None,
            # mig 990 (owner 2026-09-08) — did the DM OPEN this envelope? False on a pre-990
            # schema and on every row recorded before the checkbox existed: "collected sealed",
            # which is exactly how those pickups behaved.
            "envelope_opened": _pickup_actual.envelope_opened(p) if p else False,
            # WHAT WAS ACTUALLY COLLECTED, from the one home that asks EVERY door the figure can
            # enter by (owner report 2026-12-07: "the 3 way recon and all related reports should
            # show the actual cash picked by the dm or the management"). The count at pickup, then
            # management's own count, then the deposit/hand-over record, then the declaration —
            # and `collected_source` / `collected_measured` NAME which of those answered, so no
            # surface can print a declaration as though somebody had counted it. B-559 on
            # 2026-11-24 read 210.00 here while Rajiv's 190.00 sat in the deposit field.
            **{("collected_" + k if k != "label" else "collected_label"): v
               for k, v in _pickup_actual.collected_figures(
                   p or {}, _mgmt_counted.get(envelope_report_mod.mgmt_count_key(
                       code, r.get("close_date"), r.get("employee_name")))).items()
               if k in ("amount", "source", "measured", "label")},
        })
    # OWNER 2026-09-02 ("the cash pick up ... only show what the stores have entered but not what
    # is in the system, from the pos report, those numbers should be right next to these numbers"):
    # attach the POS X-report cash for each envelope's store-day RIGHT NEXT to the declared figure.
    # POS resolution = the SHARED `_pos_tenders_for_days` (the cash-recon-management path — never a
    # second derivation). The comparison is at STORE-DAY grain (POS knows days, not envelopes):
    # declared = Σ per closing row `t_cash or store_cash` — the EXACT cash_declared formula
    # cash-recon-management uses — vs POS cash, tolerance $1 (deposit_recon.status_for precedent).
    # No X-report row for the store-day ⇒ `no_pos_data` (honest gap, never a fake zero/mismatch).
    from . import deposit_accountability as _da
    _pos_days = sorted({e["close_date"] for e in out if e.get("close_date")})
    _pos_tenders = _pos_tenders_for_days(client, org_id, _pos_days)
    _decl_sd = {}
    for r in rows:
        _k = ((r.get("store_code") or ""), str(r.get("close_date") or "")[:10])
        _decl_sd[_k] = round(_decl_sd.get(_k, 0.0) + (_f(r.get("t_cash")) or _f(r.get("store_cash"))), 2)
    _pos_cells = _da.pos_next_to(
        {k: v for k, v in _decl_sd.items()},
        {k: v.get("cash", 0.0) for k, v in _pos_tenders.items()},
        feed_present=bool(_pos_tenders), tolerance=1.0, zero_missing=False)
    for e in out:
        _c = _pos_cells.get(((e.get("store_code") or ""), str(e.get("close_date") or "")[:10])) or {}
        e["pos_cash"] = _c.get("pos")
        e["pos_delta"] = _c.get("delta")
        e["pos_status"] = _c.get("status") or "no_pos_data"
        e["pos_declared_day"] = _c.get("declared")   # the store-day declared total the delta uses

    # ── BILL-PAY CASH IS COLLECTED ON THE OTHER SCREEN ────────────────────────────────────────────
    # OWNER DIRECTIVE 2026-09-08: "on the cash pick up it shows the full amount but it should only
    # show the store cash amount to be picked up, as the epay amount is being declared and picked up
    # on a different menu — this is duplicating the total cash", and, asked which figure: "not as
    # declared by the employee but as CALCULATED BY THE POS".
    #
    # The closing form's cash field is "Total cash in store including Bill Payments" (owner
    # 2026-09-02), so `t_cash` is the whole drawer and the bill-pay share sits inside it. This page
    # collected the drawer; the bill-pay page separately offers that share. Same dollars, two screens.
    #
    # The AMOUNT comes from the POS, never the declaration: live August, 147 of 539 closings (27.3%)
    # declared MORE bill-pay cash than total cash — 30-odd with $0.00 of cash and $687-$891 of
    # bill-pay — so the declaration cannot be the amount. It only decides the SPLIT between the reps
    # who worked (see billpay_netting, which is pure and proven).
    #
    # SOURCES, in order, both already-shared resolutions — never a second derivation:
    #   1. `_sales_billpay_for_days` — bill payments in the POS sales transactions, `cash` leg
    #      (mig 944 tender split). This is "as calculated by the POS".
    #   2. `_pos_billpay_for_days` — the processor's own figure, when the sales leg has nothing.
    # Neither has the store-day -> basis 'none': NOTHING is netted and the envelope says so, because
    # subtracting a fabricated zero and calling it reconciled is the defect class this file exists to
    # avoid. RULE TWO: off unless the tenant switches it on.
    _net_on = billpay_netting_enabled(client, org_id)
    _net_src = billpay_net_source(client, org_id)
    # The POS bill-pay figure is fetched whether or not NETTING is on, because the equipment/
    # accessory column below needs it either way (owner 2026-09-08: the split should come from the
    # POS, not the employee's declaration, even though the envelope keeps showing the whole drawer).
    _bp_days = sorted({str(e.get("close_date") or "")[:10] for e in out if e.get("close_date")})
    _bp_cash, _bp_src, _bp_fee = {}, "none", {}
    if _bp_days:
        try:
            _sales_bp, _s_src, _s_key = _sales_billpay_for_days(client, org_id, _bp_days)
            if _sales_bp:
                # THE ONE HOME for "POS bill-payment cash in the drawer" (owner ask 2026-10-03):
                # the bill lines' cash leg PLUS the customer service-fee cash, which the rep took
                # and declares. Reading the raw `cash` key here is what made 526 of 535 September
                # store-days disagree with the declaration -- see metric_recon.pos_billpay_cash.
                from app.modules.commcalc import metric_recon as _mr_basis
                from app.modules.commcalc.router import _billpay_fee_policy as _bp_pol_fn
                # GATED ON THE ORG'S DECLARED FEE POLICY (owner ask 2026-10-03). This path
                # SUBTRACTS the figure from the drawer, so an understated basis leaves a store
                # looking short of cash it never had -- the same blanket error the declaration
                # digest refuses, in the sibling caller that answers the same question. The gate
                # bites only when the org has positively declared that it charges a fee and no fee
                # line reached the feed; an unanswered policy keeps today's behaviour exactly,
                # because a money-adjacent subtraction must not change on a guess.
                _bp_pol = _bp_pol_fn(client, org_id)
                _bp_cash = {k: _mr_basis.pos_billpay_cash_trusted(v, _bp_pol)
                            for k, v in _sales_bp.items()}
                _bp_fee = {k: _mr_basis.pos_billpay_fee_cash(v) for k, v in _sales_bp.items()}
                _bp_src, _bp_key = f"sales:{_s_src}", _s_key
            else:
                _proc_bp, _p_src, _p_key = _pos_billpay_for_days(client, org_id, _bp_days)
                if _proc_bp:
                    _bp_cash, _bp_src, _bp_key = dict(_proc_bp), f"processor:{_p_src}", _p_key
                else:
                    _bp_key = _s_key
        except Exception as _e:
            print(f"WARN closing_pickups bill-pay netting source failed: {_e}")
            _bp_key = (lambda x: x)
    else:
        _bp_key = (lambda x: x)

    _by_sd, _decl_bp = {}, {}
    for r in rows:
        _k = ((r.get("store_code") or ""), str(r.get("close_date") or "")[:10],
              (r.get("employee_name") or ""))
        # The rep's declared bill-pay cash, from the one home — both eras (owner bug 2026-10-02).
        _decl_bp[_k] = envelope_report_mod.declared_billpay_cash(r)
    for e in out:
        _sd = ((e.get("store_code") or ""), str(e.get("close_date") or "")[:10])
        _by_sd.setdefault(_sd, []).append(e)
    for _sd, _envs in _by_sd.items():
        _pos_bp = None
        # Fetched whether the source is 'pos' or 'declared': on the declared source it is what lets
        # the result say the POS does not back a declaration, instead of merely trusting it.
        if _bp_cash:
            try:
                _pos_bp = _bp_cash.get((_bp_key(_sd[0]), _sd[1]))
            except Exception:
                _pos_bp = None
        # The SPLIT is always computed (the column needs it); whether it is APPLIED to the envelope
        # is the tenant switch. One call, one rule — the column and the netting can never disagree.
        _res = billpay_netting.net_store_day(
            [{"key": id(e), "t_cash": e.get("cash"),
              "epay_on_cash": _decl_bp.get((_sd[0], _sd[1], e.get("employee_name") or ""), 0.0)}
             for e in _envs],
            pos_billpay_cash=_pos_bp, enabled=True, source=_net_src)
        for e in _envs:
            _row = _res["rows"].get(id(e)) or {}
            e["cash_gross"] = _row.get("gross", e.get("cash"))
            e["billpay_netted"] = _row.get("billpay_netted", 0.0) if _net_on else 0.0
            e["billpay_basis"] = _res["basis"] if _net_on else "off"
            e["billpay_net_source"] = _net_src
            e["billpay_source"] = _bp_src if (_net_on and _res["basis"] == "pos") else None
            e["billpay_declared"] = _row.get("declared_billpay", 0.0)
            e["billpay_declared_exceeds_cash"] = bool(_row.get("declared_exceeds_cash"))
            # On the declared source, whether the POS backs the declaration (mig 1038). None when
            # there is no POS figure for the store-day — "nobody checked", never "it agrees".
            e["billpay_pos_disagrees"] = (bool(_res.get("pos_disagrees"))
                                          if _res.get("pos_gap") is not None else None)
            e["billpay_pos_gap"] = _res.get("pos_gap")
            # WHICH SIDE the gap is measured against, worded ONCE in `billpay_netting`
            # (owner report 2026-12-08: *"it shows collecting declared 25.94 vs declared"*). The
            # screen renders this phrase; it does not word the comparison itself, which is how a
            # chip written for the POS basis came to say "vs declared" on the declared basis.
            e["billpay_pos_gap_phrase"] = billpay_netting.pos_gap_phrase(_res) if _net_on else None
            # What the service fee contributed to the POS basis, so a reader can see the correction
            # instead of a number that silently changed (owner ask 2026-10-03). None when the feed
            # has no store-day at all -- never a zero that reads as "there was no fee".
            e["billpay_pos_fee_cash"] = _bp_fee.get((_bp_key(_sd[0]), _sd[1])) if _bp_fee else None
            e["billpay_note"] = billpay_netting.envelope_note(_res, id(e)) if _net_on else None
            if _net_on:
                e["cash"] = _row.get("net", e.get("cash"))
            # ── THE TWO FIGURES THE OWNER ASKED FOR ───────────────────────────────────────────
            # OWNER REFINEMENT 2026-09-08: "add another column for cash sales equip/acc which is
            # total cash minus epay cash."
            # OWNER BUG REPORT 2026-10-02: "cash pick up should only show the cash from sales and a
            # column for total cash" — the same two figures, and the newer message says which of
            # them is the one being collected. So they are named for what they ARE, once:
            #   cash_gross  the TOTAL cash — the whole declared drawer, bill payments included
            #   cash_sales  the SALES cash — that drawer less the bill-pay cash collected on the
            #               bill-pay screen (the 2026-09-08 "equip/acc" figure, under the owner's
            #               newer word for it; ONE key, because one fact with two names is the
            #               divergence the house rules forbid)
            # WHICH of the two is the amount in `cash` stays the tenant's switch (mig 989), and
            # `cash_sales_basis` always says which figure the sales cash was derived from, so a
            # number nobody checked never looks like one that was.
            _gross = _f(e.get("cash_gross") if e.get("cash_gross") is not None else e.get("cash"))
            if _res["basis"] == "pos":
                _bp_used, _bp_basis = _f(_row.get("billpay_netted")), "pos"
            else:
                _bp_used = _f(_row.get("declared_billpay"))
                _bp_basis = "declared" if _bp_used else "none"
            e["cash_sales"] = round(max(0.0, _gross - _bp_used), 2)
            e["cash_sales_basis"] = _bp_basis
            e["cash_billpay_used"] = round(_bp_used, 2)

    out.sort(key=lambda e: (e["picked_up"], str(e.get("close_date") or ""), str(e.get("store_name") or "")))

    # Stores that did NOT submit a daily closing (single-date only — ambiguous over a range). Same
    # "closed = has any daily_closing row" definition the missing-closing alert uses. Respects the
    # market scope so a market-scoped DM only sees their own market's stragglers.
    #
    # OWNER REQUEST 2026-08-06 ("it should also show the sales rep who worked that day"): a bare
    # store name told the DM something was missing, not WHO to chase. Attaches the SAME "who actually
    # worked" signal DM-Verify already computes (`_who_worked_by_store`, clocked-in ∪ B2B-sold) via
    # the shared `_who_worked_display_by_store` presentation layer — not a second/divergent
    # classifier. Falls back to who was SCHEDULED (explicitly labeled, never presented as fact) only
    # when there's zero actual signal, and says "no worked-signal recorded" rather than implying the
    # store was empty when the sales feed/kiosk just hasn't reported in yet.
    not_closed = []
    if date:
        closed = {(r.get("store_code") or "") for r in rows if r.get("store_code")}
        _worked_display = _who_worked_display_by_store(client, org_id, date)
        # WHICH STORES WERE EXPECTED TO FILE is ONE rule, and it now lives in
        # deposit_accountability.expected_store_codes — dereferenced here and by the five-stage
        # accountability chain (§48), so "this store did not file" cannot mean two different things
        # on two screens. The predicate/sets below are exactly the ones this loop applied inline
        # before; `_expected_codes` is byte-identical to the old filter chain (proved by
        # harness_accountability_chain.py §A against a replica of the original inline logic).
        from . import deposit_accountability as _da_exp
        _expected_codes = set(_da_exp.expected_store_codes(
            store_rows,
            keyset_ok=(None if ks is None else (lambda c, a: in_keyset(ks, c, a))),
            store_set=store_set, market_set=market_set,
            market_of=(lambda c: sm_market.get(c, ""))))
        for s in store_rows:
            code = s.get("store_code") or ""
            if not code or code in closed or code not in _expected_codes:
                continue
            # STORE FILTER — owner bug report 2026-09-07: "the data gets lost when the store is
            # picked and the filter does not work as a proper filter", and earlier "result screen
            # change to all stores". BOTH are this line's absence. `store_set` narrowed the ENVELOPE
            # list above but was never applied here, so picking one store emptied the envelopes and
            # left this straggler list showing EVERY store in the org — the screen looked like it had
            # reset to "all stores" precisely when it had been filtered hardest.
            #
            # It bites hardest on a store that has filed nothing: 13 of the 33 stores this picker
            # offers have no daily_closing rows at all (B-1, B-1598, B-1710, B-2701, B-3605, B-5619,
            # B-60TH, B-6149, B-6507, B-723, B-2778 and two non-store roster entries), so picking one
            # produced an empty envelope list beside a full straggler list. Filtered, this list now
            # ANSWERS the question instead: that store did not submit a closing.
            mk = (s.get("market") or "").strip() or sm_market.get(code, "")
            wd = _worked_display.get(code, {"worked": [], "scheduled": [], "source": "none",
                                             "summary": "no worked-signal recorded"})
            # `worked` is people who ACTUALLY worked; the roster guess rides its own field so this
            # screen cannot show somebody the schedule merely expected as somebody who was here.
            not_closed.append({"store_code": code, "store_name": s.get("address") or code, "market": mk,
                               "worked": wd["worked"], "scheduled_only": wd.get("scheduled") or [],
                               "worked_source": wd["source"], "worked_summary": wd["summary"]})
        not_closed.sort(key=lambda s: str(s.get("store_name") or ""))

    # OWNER DIRECTIVE 2026-08-04 ("cash on hand needs to be completed along with cash pickup"):
    # the pickup action screen previously only ever showed the CURRENTLY-VIEWED date/range's own
    # envelopes -- a DM working the default single-Day view had zero visibility into a store's TRUE
    # accumulated cash on hand (declared-to-date minus everything already taken, including carryover
    # sitting there from days outside today's filter). Reuses `_cash_position_core` -- the SAME
    # function GET /cash-position and GET /store-cash-on-hand call -- so this number is byte-identical
    # to those reports for the same store/as-of-date BY CONSTRUCTION, never a second computation.
    _as_of = date if date else end
    _cop_store_list = sorted(store_set) if store_set else []
    _cop_emp_list = sorted(emp_set) if emp_set else []
    (_cop_codes, _cop_decl, _cop_pick, _cop_last_pu, _cop_last_dep, _cop_smeta,
     _cop_pu_only, _cop_eep_only) = _cash_position_core(
        client, org_id, _as_of, _cop_store_list, _cop_emp_list, ks)
    by_store = []
    for _code in _cop_codes:
        _declared_total = round(sum(_cop_decl.get(_code, {}).values()), 2)
        _taken_total = round(sum(_cop_pick.get(_code, {}).values()), 2)
        by_store.append({
            "store_code": _code,
            "store_name": (_cop_smeta.get(_code, {}) or {}).get("address") or _code,
            "market": (_cop_smeta.get(_code, {}) or {}).get("market"),
            "cash_on_hand": round(_declared_total - _taken_total, 2),
            "last_pickup_at": _cop_last_pu.get(_code), "last_deposited_at": _cop_last_dep.get(_code),
        })
    by_store.sort(key=lambda r: -r["cash_on_hand"])

    _totals = {
        "ready": sum(1 for e in out if not e["picked_up"]),
        "collected": sum(1 for e in out if e["picked_up"]),
        "flagged": sum(1 for e in out if e["deposit_flagged"]),
        # Cash-dollar totals (the count fields above are envelope counts).
        "total_cash": round(sum(e["cash"] for e in out), 2),
        "collected_cash": round(sum(e["cash"] for e in out if e["picked_up"]), 2),
        "ready_cash": round(sum(e["cash"] for e in out if not e["picked_up"]), 2),
        # WHAT WAS ACTUALLY TAKEN, totalled (owner 2026-09-08: "does the cash pick up show the
        # actual pick up and total that at the bottom"). `collected_cash` above is the DECLARED
        # envelope amount — the figure a short pickup does NOT change — so on its own it can
        # never show a shortfall. These three are the counted side.
        #
        # ONLY the collected envelopes that actually CARRY a count are summed, and the ones that
        # do not are counted separately rather than folded in at their declared value: adding a
        # declared amount into an "actual" total would quietly manufacture agreement, and
        # treating an unrecorded envelope as 0.00 would manufacture a 100% shortfall. Both are
        # the silent-zero defect this page keeps paying for. `collected_actual_variance` is only
        # meaningful over the envelopes it covers, which is why the count travels with it.
        # "is there a count on this envelope" is `pickup_actual.has_actual`, dereferenced — these
        # four used to re-derive it with their own `is not None`, which is how the question came to
        # have a second answer in the first place (owner report 2026-12-07).
        "collected_actual": round(sum(_f(e["actual_picked_amount"]) for e in out
                                      if e["picked_up"] and _pickup_actual.has_actual(e)), 2),
        "collected_actual_envelopes": sum(1 for e in out
                                          if e["picked_up"] and _pickup_actual.has_actual(e)),
        "collected_actual_missing": sum(1 for e in out
                                        if e["picked_up"] and not _pickup_actual.has_actual(e)),
        "collected_actual_variance": round(sum(_f(e["actual_picked_amount"]) - _f(e["cash"])
                                               for e in out
                                               if e["picked_up"] and _pickup_actual.has_actual(e)), 2),
        # THE COLLECTED SIDE, every door (owner report 2026-12-07). The four figures above are the
        # count-at-pickup ones and answer "was the bag short"; these answer "how much cash did we
        # actually collect", which is the question the recon and the related reports were getting
        # the declaration for. `collected_measured_*` cover only the envelopes somebody actually
        # measured, because a difference taken over declarations compares a figure with itself.
        **{("collected_" + k if not k.startswith("collected") else k): v
           for k, v in _pickup_actual.collected_total(
               [e for e in out if e["picked_up"]], mgmt_by_key=_mgmt_counted,
               key_fn=lambda e: envelope_report_mod.mgmt_count_key(
                   e.get("store_code"), e.get("close_date"), e.get("employee_name"))).items()},
        # The equipment/accessory split (§23m), totalled the same way the column shows it.
        "total_cash_sales": round(sum(_f(e.get("cash_sales")) for e in out), 2),
        # The GROSS column's own total. It was the one footer figure the screen folded itself, which
        # made it the only one with no rows behind it (§CORE-17) — folded here with the rest, reading
        # the same "gross, or the collected figure when there is no separate gross" rule the column does.
        "total_cash_gross": round(sum(_f(e["cash_gross"] if e.get("cash_gross") is not None
                                         else e.get("cash")) for e in out), 2),
    }
    return {"date": date, "start": start, "end": end, "envelopes": out, **_totals,
            # §CORE-17. Every footer figure opens to the envelopes behind it. No narrowing is applied
            # or needed: every filter on this screen is a query parameter, so the footers already fold
            # over the same server-filtered list these panels do (§CORE-17.3d names why this screen is
            # NOT the client-folded class it was listed as).
            "drilldown": _pickup_drilldown.drilldowns(out, _totals),
            "totals": _totals,
            "not_closed": not_closed,
            # Per-store cash-on-hand, AS OF `_as_of` (the Day-mode date, or Range-mode's end date) --
            # closes the loop between the Store Cash on Hand report and the actual pickup action.
            "as_of": _as_of, "by_store": by_store,
            # Every rep with an envelope in this window/scope — what the rep filter can actually
            # match (see the note in the row loop). The frontend unions this with the employee
            # roster so a rep who filed a closing is always pickable.
            "employee_options": sorted(emp_options, key=lambda n: n.lower())}


# ── Cash-position report (retail-ops-7 item 5): per-store cash on hand, as of a chosen day or over a
#    range, as a running ledger (declared cash accumulated MINUS cash actually picked up). Never
#    re-derives a dollar figure — reads the SAME t_cash/store_cash (daily_closing) and amount
#    (cash_pickup, picked_up=true) values every other closing surface already uses. ──
# ── Cash-on-hand core (SHARED by GET /cash-position range/day modes AND GET /store-cash-on-hand) ────
# retail-ops (OWNER DIRECTIVE 2026-08-04, "Store Cash on Hand" report): factored out of the original
# single-function `cash_position` so the new report can NEVER drift from this endpoint's own math — both
# read the exact same per-(store,day) declared/picked maps, never a second/parallel computation.
def _cash_position_core(client, org_id, as_of, store_list, emp_list, ks):
    """Returns (codes, decl_by_store_day, pick_by_store_day, last_pickup_at, last_deposited_at, smeta) —
    ALL history up to and including `as_of`, already net of EEP envelope withdrawals/approved expenses
    (folded into pick_by_store_day, matching `declared - picked - taken == declared - (picked+taken)`).
    `pick_by_store_day` is named for its ORIGINAL meaning (cash_pickup) but is really "cash that left the
    envelope by any means" once EEP is applied — every caller of this function already relies on that."""
    from app.modules.storeops.router import in_keyset   # GATE-1-class fix: this helper needs its OWN
                                                          # import — a caller's local import doesn't reach
                                                          # into a function it merely calls.
    smeta_rows = _overlay_canonical_market(client, org_id,
                 (client.schema("storeops").table("stores").select("store_code,address,market")
                  .eq("org_id", org_id).execute().data) or [])
    smeta = {s.get("store_code"): s for s in smeta_rows if s.get("store_code")}

    dq = (client.schema("commcalc").table("daily_closing")
          .select("store_code,employee_name,close_date,t_cash,store_cash")
          .eq("org_id", org_id).lte("close_date", as_of))
    if store_list:
        dq = dq.in_("store_code", store_list)
    drows = dq.limit(200000).execute().data or []
    if emp_list:
        drows = [r for r in drows if (r.get("employee_name") or "").strip().lower() in emp_list]

    # OWNER 2026-09-04 (mig 949): which figure RELIEVES the movement — the declared snapshot
    # (`amount`, the default, byte-identical to always) or the DM's recorded ACTUAL where present
    # (`actual_picked_amount`, only under the org's pickup_actual_relieves_cash knob — flipping it
    # moves the mig-938 BS store-cash line, owner-gated seed). The extra column is selected ONLY
    # when the knob is on (knob true ⇒ mig 949 applied ⇒ the column exists; knob off/pre-949 keeps
    # the exact pre-949 select, so the try/except below can never turn a missing column into
    # "zero pickups" — that would silently inflate cash on hand).
    _actual_wins = _pickup_actual.actual_relieves_cash(client, org_id)
    _pu_cols = "store_code,employee_name,close_date,amount,picked_up,picked_up_at,deposited_at"
    if _actual_wins:
        _pu_cols += ",actual_picked_amount"
    pq = (client.schema("commcalc").table("cash_pickup")
          .select(_pu_cols)
          .eq("org_id", org_id).lte("close_date", as_of))
    if store_list:
        pq = pq.in_("store_code", store_list)
    try:
        prows = pq.limit(200000).execute().data or []
    except Exception:
        prows = []
    if emp_list:
        prows = [r for r in prows if (r.get("employee_name") or "").strip().lower() in emp_list]

    bq = (client.schema("commcalc").table("bank_deposit").select("store_code,close_date,created_at")
          .eq("org_id", org_id).lte("close_date", as_of))
    if store_list:
        bq = bq.in_("store_code", store_list)
    try:
        brows = bq.limit(200000).execute().data or []
    except Exception:
        brows = []

    def _cash_amt(r):
        v = _f(r.get("t_cash"))
        return v if v else _f(r.get("store_cash"))

    decl_by_store_day, pick_by_store_day = {}, {}
    # retail-ops (OWNER DIRECTIVE 2026-08-05, "Store cash on hand should have the date range"): a
    # RANGE view needs to show the MOVEMENT that produced the balance -- opening + collected - taken,
    # where "taken" splits into "pickups/deposits" (physical cash_pickup rows) vs "envelope expenses"
    # (EEP approved-expense/withdrawal lines). `pick_by_store_day` stays the COMBINED total (every
    # existing caller of this function relies on that combined figure unchanged); these two extra
    # dicts are a strict breakdown of it (pickup_by_store_day + eep_by_store_day == pick_by_store_day
    # at every (store,day) key, by construction) for callers that want the split.
    pickup_by_store_day, eep_by_store_day = {}, {}
    last_pickup_at, last_deposited_at = {}, {}
    for r in drows:
        code = r.get("store_code") or "?"
        dday = str(r.get("close_date") or "")
        decl_by_store_day.setdefault(code, {}).setdefault(dday, 0.0)
        decl_by_store_day[code][dday] += _cash_amt(r)
    for r in prows:
        code = r.get("store_code") or "?"
        dday = str(r.get("close_date") or "")
        if r.get("picked_up"):
            # mig 949: outflow_amount is the IDENTITY (declared `amount`) when _actual_wins is
            # False — the house default, byte-identical; actual-where-present only under the knob.
            amt = _pickup_actual.outflow_amount(r, _actual_wins)
            pick_by_store_day.setdefault(code, {}).setdefault(dday, 0.0)
            pick_by_store_day[code][dday] += amt
            pickup_by_store_day.setdefault(code, {}).setdefault(dday, 0.0)
            pickup_by_store_day[code][dday] += amt
            pu = r.get("picked_up_at")
            if pu and str(pu) > str(last_pickup_at.get(code) or ""):
                last_pickup_at[code] = pu
        dep = r.get("deposited_at")
        if dep and str(dep) > str(last_deposited_at.get(code) or ""):
            last_deposited_at[code] = dep
    for r in brows:
        code = r.get("store_code") or "?"
        c = r.get("created_at")
        if c and str(c) > str(last_deposited_at.get(code) or ""):
            last_deposited_at[code] = c

    # DM verified-correction overlay (TKT-1030, owner 2026-08-20): a VERIFIED store-day's DECLARED cash
    # becomes the DM's corrected total, so cash-position, store-cash-on-hand, and the pickups by_store
    # panel (all callers of this core) run off the corrected figure. Physical pickups/deposits and EEP
    # withdrawals below are real events and are never overridden. Best-effort; a failure leaves raw cash.
    try:
        _ov = _verified_overlay.build_overlay_map(
            client, org_id, {d for days in decl_by_store_day.values() for d in days})
        if _ov:
            for _code, _days in decl_by_store_day.items():
                for _dday in list(_days.keys()):
                    _dm = _ov.get((_verified_overlay._norm(_code), str(_dday)[:10]))
                    if _dm and _dm.get("dm_store_cash") is not None:
                        _days[_dday] = _verified_overlay._f(_dm["dm_store_cash"])
    except Exception:
        pass

    # EEP (mig 506/507): cash actually taken out of the envelope (approved closing_expense lines +
    # envelope_withdrawal) reduces "cash on hand" exactly like a pickup does — folded straight into
    # `pick_by_store_day` (mathematically `declared - picked - taken` == `declared - (picked+taken)`)
    # so every downstream running-balance computation nets for free without duplicating the subtraction
    # logic. Empty pre-migration/no-data -> adds nothing (byte-identical to today).
    _exp_by_row, _exp_by_sd = _envelope.approved_expense_totals(
        client, org_id, date_to=as_of, store_codes=(store_list or None))
    _wd_by_row, _wd_by_sd = _envelope.withdrawal_totals(
        client, org_id, date_to=as_of, store_codes=(store_list or None))
    _taken_by_sd = {}
    for k, amt in _exp_by_sd.items():
        _taken_by_sd[k] = _taken_by_sd.get(k, 0.0) + amt
    for k, amt in _wd_by_sd.items():
        _taken_by_sd[k] = _taken_by_sd.get(k, 0.0) + amt
    for (sc, dday), amt in _taken_by_sd.items():
        code = sc or "?"
        pick_by_store_day.setdefault(code, {}).setdefault(dday, 0.0)
        pick_by_store_day[code][dday] += amt
        eep_by_store_day.setdefault(code, {}).setdefault(dday, 0.0)
        eep_by_store_day[code][dday] += amt

    # Bill Payment Pickups (mig 942) — NO-DOUBLE-COUNT RULE. The declared cash above already
    # INCLUDES the ePay-on-cash dollars (epay_on_cash is a subset breakdown of t_cash — owner
    # 2026-09-02: "Total cash in store including Bill Payments"; deposit_recon.cash_for_basis:
    # store_cash = t_cash − epay_on_cash BY DEFINITION) and the general cash_pickup envelope
    # sweeps the FULL declared figure. So by DEFAULT (billpay_relieves_cash false) a billpay
    # pickup is a bill-pay-side tracking record and must NOT relieve this movement a second
    # time — this block is then a no-op, byte-identical to pre-942. Only a split-envelope org
    # (knob true) folds billpay pickups in — into BOTH pick_by_store_day and pickup_by_store_day
    # so the `pickup + eep == pick` breakdown invariant holds, keyed on the envelope's
    # close_date so the mig-938 verified-day outflow symmetry + zero floor ride along unchanged.
    try:
        from . import billpay_pickup as _bp
        if _bp.billpay_relieves_cash(client, org_id):
            _bpu_cols = "store_code,employee_name,close_date,amount,picked_up"
            if _actual_wins:   # mig 949 — same knob, same guarded-select rule as cash_pickup above
                _bpu_cols += ",actual_picked_amount"
            bq = (client.schema("commcalc").table("billpay_pickup")
                  .select(_bpu_cols)
                  .eq("org_id", org_id).lte("close_date", as_of))
            if store_list:
                bq = bq.in_("store_code", store_list)
            bprows = bq.limit(200000).execute().data or []
            if emp_list:
                bprows = [r for r in bprows
                          if (r.get("employee_name") or "").strip().lower() in emp_list]
            _bp_picked, _bp_lp, _bp_ld = _bp.pickup_totals_by_store_day(
                bprows, actual_wins=_actual_wins)
            _bp.fold_billpay_outflows(pick_by_store_day, pickup_by_store_day, _bp_picked, True)
    except Exception:
        pass

    codes = sorted({c for c in (set(decl_by_store_day) | set(pick_by_store_day) | set(store_list)) if c and c != "?"})
    if ks is not None:
        codes = [c for c in codes if in_keyset(ks, c, smeta.get(c, {}).get("address"))]
    return (codes, decl_by_store_day, pick_by_store_day, last_pickup_at, last_deposited_at, smeta,
            pickup_by_store_day, eep_by_store_day)


@router.get("/cash-position")
def cash_position(date: str = "", start: str = "", end: str = "",
                  stores: str = "", employees: str = "",
                  authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Per store: cash on hand AS OF a chosen day (all declared cash to date minus all cash actually
    picked up to date — a store not swept in a few days shows its TRUE uncollected balance, not just
    today's own figure), last pickup at, last deposited at (cash_pickup.deposited_at ∪
    bank_deposit.created_at). `date` alone -> one row per store, the running balance as of that day.
    `start`+`end` -> one row per (store, day-in-range) that had activity, with a CUMULATIVE column
    carried from an opening balance computed from all history before `start` (so day 1 of the range
    never falsely resets to zero). `stores`/`employees` are comma-separated multi-select filters
    (store_code exact / employee_name exact — same convention as GET /closing/pickups)."""
    require_org(org_id)
    if not date and not (start and end):
        raise HTTPException(400, "date, or start+end, required (YYYY-MM-DD)")
    client = sb()
    # retail-ops-26 (cross-endpoint audit, PACKAGE C, explicitly named in the owner's list): the cash
    # position report had ZERO manager-span keyset enforcement -- gated below on `codes` (covers BOTH
    # the org-wide listing case AND a scoped viewer passing an explicit out-of-span `stores=` directly).
    from app.modules.storeops.router import scope_keyset, in_keyset
    ks = scope_keyset(authorization, org_id)
    store_list = [s.strip().upper() for s in stores.split(",") if s.strip()]
    emp_list = [e.strip().lower() for e in employees.split(",") if e.strip()]
    as_of = _date(date) if date else _date(end)
    range_start = _date(start) if start else None
    if not as_of:
        raise HTTPException(400, "valid date required (YYYY-MM-DD)")

    (codes, decl_by_store_day, pick_by_store_day, last_pickup_at, last_deposited_at, smeta,
     _pu_only, _eep_only) = _cash_position_core(
        client, org_id, as_of, store_list, emp_list, ks)

    def _label(code):
        m = smeta.get(code, {})
        return m.get("address") or code

    if not range_start:
        out = []
        for code in codes:
            declared_total = round(sum(decl_by_store_day.get(code, {}).values()), 2)
            picked_total = round(sum(pick_by_store_day.get(code, {}).values()), 2)
            out.append({
                "store_code": code, "store_name": _label(code), "market": smeta.get(code, {}).get("market"),
                "as_of": as_of, "declared_cumulative": declared_total, "picked_up_cumulative": picked_total,
                "cash_on_hand": round(declared_total - picked_total, 2),
                "cumulative_cash_on_hand": round(declared_total - picked_total, 2),
                "last_pickup_at": last_pickup_at.get(code), "last_deposited_at": last_deposited_at.get(code),
            })
        out.sort(key=lambda r: -r["cash_on_hand"])
        return {"mode": "single_day", "date": as_of, "rows": out}

    day_before_start = (dateparser.parse(range_start) - timedelta(days=1)).date().isoformat()
    out = []
    for code in codes:
        opening = round(
            sum(v for dd, v in decl_by_store_day.get(code, {}).items() if dd <= day_before_start) -
            sum(v for dd, v in pick_by_store_day.get(code, {}).items() if dd <= day_before_start), 2)
        store_days = sorted({dd for dd in decl_by_store_day.get(code, {}) if range_start <= dd <= as_of} |
                            {dd for dd in pick_by_store_day.get(code, {}) if range_start <= dd <= as_of})
        if not store_days:
            continue
        running = opening
        for dd in store_days:
            day_declared = round(decl_by_store_day.get(code, {}).get(dd, 0.0), 2)
            day_picked = round(pick_by_store_day.get(code, {}).get(dd, 0.0), 2)
            running = round(running + day_declared - day_picked, 2)
            out.append({
                "store_code": code, "store_name": _label(code), "market": smeta.get(code, {}).get("market"),
                "close_date": dd, "day_declared": day_declared, "day_picked_up": day_picked,
                "day_net": round(day_declared - day_picked, 2), "opening_balance": opening,
                "cumulative_cash_on_hand": running,
                "last_pickup_at": last_pickup_at.get(code), "last_deposited_at": last_deposited_at.get(code),
            })
    out.sort(key=lambda r: (r["store_name"], r["close_date"]))
    return {"mode": "range", "start": range_start, "end": as_of,
            "opening_note": "cumulative carries an opening balance computed from all history before the range start",
            "rows": out}


@router.get("/store-cash-on-hand")
def store_cash_on_hand(date: str = "", start: str = "", end: str = "", stores: str = "", employees: str = "",
                       authorization: str = Header(default=""), org_id: str = ORG_ID):
    """"Store Cash on Hand" report (OWNER DIRECTIVE 2026-08-04: "how much cash is in each store at the
    end of the day added with the other days from the past if not picked by the dm or given out"; OWNER
    DIRECTIVE 2026-08-05: "Store cash on hand should have the date range.").

    SEMANTICS (stated on the page too — cash on hand is an AS-OF balance, not a sum over a range):
      • `date` alone (or no params at all — defaults to business-today) -> AS-OF mode, unchanged from
        2026-08-04: TODAY's declared cash minus what left the envelope TODAY, PLUS the carry-over
        balance from every earlier un-swept day. Answers "what is sitting in this store right now /
        as of date X" — this stays the primary, default question the page answers.
      • `start`+`end` -> RANGE mode: the MOVEMENT that produced the balance over that window, per
        store — opening_balance (the as-of balance the instant before `start`) + cash_collected
        (declared cash over the range) - pickups_deposits - envelope_expenses = closing_balance.
        closing_balance for a range ENDING on date X is BYTE-IDENTICAL to the as-of `total_cash_on_hand`
        for `date=X` — both are `declared(all history to X) - taken(all history to X)`, just arrived at
        via a running opening balance instead of one lump sum. Proven in
        harness_store_cash_on_hand_range.py.
    Both modes reuse `_cash_position_core` (the SAME function GET /cash-position calls) — never a
    second computation, so nothing here can drift from that report or from GET /closing/pickups'
    `by_store` panel."""
    require_org(org_id)
    client = sb()
    from app.modules.storeops.router import scope_keyset, in_keyset
    ks = scope_keyset(authorization, org_id)
    store_list = [s.strip().upper() for s in stores.split(",") if s.strip()]
    emp_list = [e.strip().lower() for e in employees.split(",") if e.strip()]

    def _label(smeta, code):
        return smeta.get(code, {}).get("address") or code

    if start and end:
        range_start, range_end = _date(start), _date(end)
        if not range_start or not range_end:
            raise HTTPException(400, "valid start/end required (YYYY-MM-DD)")
        (codes, decl_by_store_day, pick_by_store_day, last_pickup_at, last_deposited_at, smeta,
         pickup_by_store_day, eep_by_store_day) = _cash_position_core(
            client, org_id, range_end, store_list, emp_list, ks)
        day_before_start = (dateparser.parse(range_start) - timedelta(days=1)).date().isoformat()

        out = []
        for code in codes:
            opening_balance = round(
                sum(v for dd, v in decl_by_store_day.get(code, {}).items() if dd <= day_before_start) -
                sum(v for dd, v in pick_by_store_day.get(code, {}).items() if dd <= day_before_start), 2)
            cash_collected = round(sum(
                v for dd, v in decl_by_store_day.get(code, {}).items() if range_start <= dd <= range_end), 2)
            pickups_deposits = round(sum(
                v for dd, v in pickup_by_store_day.get(code, {}).items() if range_start <= dd <= range_end), 2)
            envelope_expenses = round(sum(
                v for dd, v in eep_by_store_day.get(code, {}).items() if range_start <= dd <= range_end), 2)
            closing_balance = round(opening_balance + cash_collected - pickups_deposits - envelope_expenses, 2)
            out.append({
                "store_code": code, "store_name": _label(smeta, code), "market": smeta.get(code, {}).get("market"),
                "start": range_start, "end": range_end,
                "opening_balance": opening_balance, "cash_collected": cash_collected,
                "pickups_deposits": pickups_deposits, "envelope_expenses": envelope_expenses,
                "closing_balance": closing_balance,
                "last_pickup_at": last_pickup_at.get(code), "last_deposited_at": last_deposited_at.get(code),
            })
        out.sort(key=lambda r: -r["closing_balance"])
        return {"mode": "range", "start": range_start, "end": range_end, "rows": out,
                "opening_note": "opening_balance is the as-of cash-on-hand balance the instant before "
                                 "the range start; closing_balance for a range ending on date X equals "
                                 "the as-of total_cash_on_hand for date=X",
                "totals": {"opening_balance": round(sum(r["opening_balance"] for r in out), 2),
                           "cash_collected": round(sum(r["cash_collected"] for r in out), 2),
                           "pickups_deposits": round(sum(r["pickups_deposits"] for r in out), 2),
                           "envelope_expenses": round(sum(r["envelope_expenses"] for r in out), 2),
                           "closing_balance": round(sum(r["closing_balance"] for r in out), 2),
                           "stores": len(out)}}

    as_of = _date(date) or _biz_today_iso()

    (codes, decl_by_store_day, pick_by_store_day, last_pickup_at, last_deposited_at, smeta,
     pickup_by_store_day, eep_by_store_day) = _cash_position_core(
        client, org_id, as_of, store_list, emp_list, ks)

    out = []
    for code in codes:
        today_declared = round(decl_by_store_day.get(code, {}).get(as_of, 0.0), 2)
        today_taken = round(pick_by_store_day.get(code, {}).get(as_of, 0.0), 2)
        # Carry-over = the running balance as of the day BEFORE `as_of` — every prior day's declared
        # cash minus everything taken against it, still sitting in the store (never swept/paid out).
        carryover_prior = round(
            sum(v for dd, v in decl_by_store_day.get(code, {}).items() if dd < as_of) -
            sum(v for dd, v in pick_by_store_day.get(code, {}).items() if dd < as_of), 2)
        total = round(carryover_prior + today_declared - today_taken, 2)
        out.append({
            "store_code": code, "store_name": _label(smeta, code), "market": smeta.get(code, {}).get("market"),
            "date": as_of, "today_declared": today_declared, "today_taken": today_taken,
            "carryover_from_prior_days": carryover_prior, "total_cash_on_hand": total,
            "last_pickup_at": last_pickup_at.get(code), "last_deposited_at": last_deposited_at.get(code),
        })
    out.sort(key=lambda r: -r["total_cash_on_hand"])
    return {"mode": "single_day", "date": as_of, "rows": out,
            "totals": {"today_declared": round(sum(r["today_declared"] for r in out), 2),
                       "today_taken": round(sum(r["today_taken"] for r in out), 2),
                       "carryover_from_prior_days": round(sum(r["carryover_from_prior_days"] for r in out), 2),
                       "total_cash_on_hand": round(sum(r["total_cash_on_hand"] for r in out), 2),
                       "stores": len(out)}}


def _ocr_deposit_amount(raw: bytes, ext: str):
    """Read the deposited amount off a bank deposit-slip image with Claude vision. Returns
    (amount_float_or_None, raw_json). Graceful no-op ({} , None) when ANTHROPIC_API_KEY is unset."""
    if not settings.ANTHROPIC_API_KEY or not raw:
        return None, {"skipped": "ANTHROPIC_API_KEY not set — enter the deposit amount manually"}
    try:
        import json as _json
        from anthropic import Anthropic
        from app.modules.closing.ai_limits import CLOSING_OCR_TIMEOUT_S, CLOSING_OCR_MAX_RETRIES
        # SYNCHRONOUS client is correct here — record_deposit is a sync `def`, so uvicorn runs it on
        # the threadpool and the event loop is never touched. But it MUST stay capped: uncapped, the
        # SDK default is 600s x 2 retries (~30 min), and each stuck call pins one of ~40 worker
        # threads. Every store closes inside the same hour, so these uploads arrive together — enough
        # of them stuck and the backend has no free worker for ANY request. See closing/ai_limits.py.
        # WHAT THESE BYTES ARE — sniffed by the one home, never guessed from the extension
        # (index §CORE-20.10). A deposit slip photographed on a phone can arrive as HEIC, and a
        # media type that does not match the bytes is refused by the provider before it reads
        # anything, with nothing in the trail to say so. Asked BEFORE the client is built, so an
        # unreadable file costs nothing at all.
        media = _upload_format.vision_media_type(raw)
        if not media or _upload_format.vision_too_large(len(raw)):
            detected = _upload_format.sniff(raw) or (str(ext).lower().strip(".") or None)
            return None, {"skipped": "unreadable_photo_format",
                          "refused_because": (_upload_format.vision_refusal_sentence(detected)
                                              if not media else "This photo is too large to read."),
                          "detected_format": detected}
        cli = Anthropic(api_key=settings.ANTHROPIC_API_KEY,
                        timeout=CLOSING_OCR_TIMEOUT_S, max_retries=CLOSING_OCR_MAX_RETRIES)
        b64 = base64.b64encode(raw).decode("ascii")
        msg = cli.messages.create(
            model=_ai_model.resolve("closing_deposit_amount_ocr"), max_tokens=300,
            messages=[{"role": "user", "content": [
                {"type": "image", "source": {"type": "base64", "media_type": media, "data": b64}},
                {"type": "text", "text": "This is a bank deposit slip. Return ONLY compact JSON: "
                 '{"total_deposit": <number>, "cash": <number|null>, "date": "<YYYY-MM-DD|null>"}. '
                 "total_deposit is the total amount deposited (no $ or commas). If unreadable, use null."}]}])
        from app.modules.billing import ai_meter as _ai_meter
        _ai_meter.record("closing_deposit_amount_ocr", _ai_model.resolve("closing_deposit_amount_ocr"), msg)  # usage metering only (mig 972/973) — no auth implication
        text = "".join(getattr(b, "text", "") for b in msg.content) if msg.content else ""
        text = text.strip()
        if text.startswith("```"):
            text = text.strip("`").split("\n", 1)[-1]
        data = _json.loads(text[text.find("{"): text.rfind("}") + 1])
        amt = data.get("total_deposit")
        return (float(amt) if amt is not None else None), data
    except Exception as e:
        return None, {"error": str(e)[:200]}


class RecordDepositIn(LaxModel):
    store_code: Any = None
    close_date: Any = None
    date: Any = None
    employee_name: Any = None
    disposition: Any = None
    note: Any = None
    handed_to: Any = None
    declared_amount: Any = None
    deposit_slip: Any = None
    deposit_amount: Any = None


# ── ONE parameterized pickup machinery, two kinds (mig 942 — "the same process same wiring") ────
# The cash endpoints below delegate to these impls with their original table/config/label, so the
# cash flow stays byte-identical (harness_cash_pickup.py / harness_cash_on_hand_pickup.py drive
# the real endpoints and prove it); the Bill Payment Pickup endpoints point the SAME machinery at
# the sibling commcalc.billpay_pickup table (see 942_billpay_pickup.sql for why a sibling table,
# not a kind column: the UNIQUE upsert key is load-bearing and a missed kind filter would leak
# billpay rows into the general cash movement — the sibling table is fail-closed by construction).
def _declared_closing_row(client, org_id, cdate, store, emp):
    """The ONE row read behind both declared_fn helpers below, with the ONE column list the pure
    module declares (`envelope_report.CLOSING_SELECT`). Spelled once so neither helper can ask for a
    column the other needs — the §47.8 defect class: an unselected column reads as $0.00 and is
    indistinguishable from a store that took no cash."""
    dc = (client.schema("commcalc").table("daily_closing")
          .select(envelope_report_mod.CLOSING_SELECT)
          .eq("org_id", org_id).eq("close_date", cdate).eq("store_code", store)
          .eq("employee_name", emp).limit(1).execute().data) or []
    return dc[0] if dc else None


def _cash_declared_for_envelope(client, org_id, cdate, store, emp):
    """The general envelope's system-declared cash: the WHOLE declared drawer, bill payments included
    (the mig-034 snapshot definition), via `envelope_report.declared_total_cash` — the one home that
    knows both the mig-103+ and the pre-mig-103 spelling of that drawer."""
    row = _declared_closing_row(client, org_id, cdate, store, emp)
    return (envelope_report_mod.declared_total_cash(row, _org_tender_axis(client, org_id))
            if row else None)


def _billpay_declared_for_envelope(client, org_id, cdate, store, emp):
    """The billpay envelope's system-declared amount: the rep's declared bill-pay-on-cash split, via
    `envelope_report.declared_billpay_cash`.

    OWNER BUG 2026-10-02 (the same class as the report that prompted it): this read `epay_on_cash`
    RAW, a column that does not exist on a pre-mig-103 row — so all 89 of those rows declared $0.00 of
    bill-pay cash while 78 of them carry a real `epay_cash` leg (one of them $744). The era rule now
    comes from the one home instead of being absent here."""
    row = _declared_closing_row(client, org_id, cdate, store, emp)
    return envelope_report_mod.declared_billpay_cash(row) if row else None


def _record_deposit_impl(payload: RecordDepositIn, org_id: str, table: str, declared_fn):
    """Shared deposit-disposition recorder — see record_deposit's docstring for the flow."""
    if isinstance(payload, dict):    # direct/harness callers pass plain dicts — coerce, same keys
        payload = RecordDepositIn(**payload)
    client = sb()
    store = (payload.store_code or "").strip()
    cdate = _date(payload.close_date or payload.date)
    emp = (payload.employee_name or "").strip()
    disp = (payload.disposition or "").strip().lower()
    if not (store and cdate) or disp not in ("deposited", "handed_to_mgmt"):
        raise HTTPException(400, "store_code, close_date and disposition (deposited|handed_to_mgmt) required")
    upd = {"org_id": org_id, "close_date": cdate, "store_code": store, "employee_name": emp,
           "disposition": disp, "deposit_note": payload.note, "deposited_at": _now()}
    ocr = None
    # THE AMOUNT IS RECORDED FOR EITHER DISPOSITION (owner directive 2026-10-10) ─────────────────
    # Owner: *"it should also give the field to enter the cash pick[ed] by the manag[e]ment or
    # handed over to the manag[e]ment"*. THE CLASS, not the instance: this writer used to record an
    # amount for a DEPOSIT and nothing at all for a HAND-OVER, so an envelope handed to management
    # carried only the rep's declared snapshot — management confirmed receipt with a checkbox and
    # never stated a figure, and a hand-over that was short by $200 was indistinguishable from one
    # that tied. The amount, the declared comparison and the mismatch flag are ONE mechanism and
    # both dispositions now run it; the slip + OCR stay particular to a deposit, because only a
    # deposit has a slip. `deposit_amount` on a handed row means "what management actually
    # received", which is exactly what the column already means on a deposited one: the counted
    # money, against `declared_amount`, the system's figure.
    if disp == "handed_to_mgmt":
        upd["handed_to"] = payload.handed_to
    # ── WHAT THIS DISPOSITION IS SCORED AGAINST (owner report 2026-12-05) ────────────────────────
    # THE ENVELOPE'S OWN EXPECTED FIGURE, from the ONE home (`pickup_actual.disposition_expected`),
    # read off the pickup row this disposition is about. It used to be a store-day DRAWER total
    # re-derived from `daily_closing` — a second answer to a question the read path already answers,
    # and the bigger one, so seven of eight live hand-overs on 2026-12-05 were flagged as mismatched
    # by the bill-payment cash that is collected on the other screen. The count the DM recorded on
    # the envelope rides along, so a correction reaches this step instead of stopping at it.
    #
    # Neither the client's claim nor the drawer may override it: `declared_amount` from the wire is
    # accepted ONLY where this envelope has no pickup row at all (a disposition recorded before any
    # collection), and the kind-specific `declared_fn` is the last resort for that same case —
    # otherwise a screen could put the old figure back and the two paths would diverge again.
    env_row = None
    try:
        env_row = ((client.schema("commcalc").table(table).select("*").eq("org_id", org_id)
                    .eq("close_date", cdate).eq("store_code", store)
                    .eq("employee_name", emp).limit(1).execute().data) or [None])[0]
    except Exception as _e:                 # an unreadable envelope must not lose the disposition
        print(f"WARN disposition expected-figure read failed ({table}): {str(_e)[:160]}")
    expected = _pickup_actual.disposition_expected(env_row, table)
    declared = expected["amount"]
    if declared is None:
        declared = payload.declared_amount
        if declared is None:
            declared = declared_fn(client, org_id, cdate, store, emp)
    amount = payload.deposit_amount
    slip = payload.deposit_slip if disp == "deposited" else None
    if slip and "," in str(slip):
        path = _upload_envelope(org_id, slip)   # reuse the private closing-envelopes bucket
        upd["deposit_slip_path"] = path
        if amount in (None, ""):
            try:
                header, b64 = str(slip).split(",", 1)
                amount, ocr = _ocr_deposit_amount(base64.b64decode(b64), "png" if "png" in header else "jpg")
            except Exception:
                amount = None
    upd["deposit_amount"] = (float(amount) if amount not in (None, "") else None)
    upd["declared_amount"] = (round(_f(declared), 2) if declared is not None else None)
    upd["deposit_ocr"] = ocr
    # THE VERDICT COMES FROM THE SAME HOME, AND IT REFUSES RATHER THAN ACCUSES. A figure on a basis
    # that cannot be compared with a count of the whole envelope lands `matched = None` /
    # `flagged = False` with the reason stated, never a red flag and never a tie — the identical
    # posture `pickup_actual.gate_on_basis` already takes on the DM's count at pickup time.
    # Where the envelope itself has no expected figure the FALLBACK is scored exactly as it was
    # before this change (a disposition recorded with no collection behind it keeps its old
    # verdict); where the envelope HAS one, the envelope's basis decides.
    _scored = expected if expected["amount"] is not None else {
        "amount": upd["declared_amount"], "comparable": upd["declared_amount"] is not None,
        "reason": expected["reason"]}
    _verdict = _pickup_actual.disposition_match(_scored, upd["deposit_amount"])
    upd["deposit_matched"] = _verdict["matched"]
    upd["deposit_flagged"] = bool(_verdict["flagged"])
    client.schema("commcalc").table(table).upsert(
        upd, on_conflict="org_id,close_date,store_code,employee_name").execute()
    return {"ok": True, "disposition": disp, "deposit_amount": upd.get("deposit_amount"),
            "declared_amount": upd.get("declared_amount"), "matched": upd.get("deposit_matched"),
            "flagged": upd.get("deposit_flagged"), "ocr": ocr,
            # WHICH figure this was scored against, whether it could be scored at all, and the count
            # already on the envelope — so the screen states the basis instead of the human guessing
            # why a hand-over is or is not flagged.
            "expected_source": expected["source"], "amount_basis": expected["amount_basis"],
            "comparable": _verdict["comparable"], "basis_reason": _verdict["reason"],
            "counted_at_pickup": expected["counted"], "variance": _verdict["variance"]}


@router.post("/pickup/deposit")
def record_deposit(payload: RecordDepositIn, org_id: str = ORG_ID):
    """Record what happened to picked-up cash: DEPOSITED (upload the slip → OCR the amount → match
    against the system's declared cash → flag any mismatch for review) or HANDED to management.
    Body: {store_code, close_date, employee_name, disposition:'deposited'|'handed_to_mgmt',
    deposit_slip?(data_url), deposit_amount?(manual override), declared_amount?, handed_to?, note?}."""
    return _record_deposit_impl(payload, org_id, "cash_pickup", _cash_declared_for_envelope)


@router.post("/billpay-pickup/deposit")
def billpay_record_deposit(payload: RecordDepositIn, org_id: str = ORG_ID):
    """Bill Payment Pickup sibling of POST /pickup/deposit (mig 942 — same machinery): the
    disposition of picked-up BILL-PAY cash, matched against the declared ePay-on-cash figure."""
    return _record_deposit_impl(payload, org_id, "billpay_pickup", _billpay_declared_for_envelope)


# ── OPEN A SEALED ENVELOPE LATER (owner directive 2026-10-10) ──────────────────────────────────
# Owner, verbatim: *"if the cash is not opened in cash pickup or epay pick up it should [have] the
# option to open on this module and it should also give the field to enter the cash pick[ed] by the
# manag[e]ment or handed over to the manag[e]ment"*.
#
# An envelope collected SEALED reaches the deposit-accountability board with no count at all —
# 150 of them in the live September range — and until now the only place that could record the
# opening was the pickup screen, at confirm time, by the DM. Management opening the envelope
# afterwards had nowhere to put what they found.
#
# NOT A SECOND WRITE PATH. This updates the SAME pickup row the confirm writer owns, through the
# SAME one home for the stored columns (`pickup_actual.count_patch`) and the SAME confirm gate
# (`gate_items` — opened means a count is required, here as there). What it deliberately does NOT
# do is reuse `POST /pickup`: that endpoint UPSERTS `picked_up_by` / `picked_up_at` to the caller
# and re-notifies, so routing a late count through it would overwrite who collected the cash and
# when, and would send a second pickup notification for a pickup that already happened.
#
# IT IS NOT `envelope_count` EITHER (the duplicate check, restated for this directive). mig 936 is
# MANAGEMENT'S OWN later count in the Management Envelope Receipt report: a different key
# (daily_closing.id), scored against the whole declared drawer, and wired to the envelope_short
# chargeback machinery that moves a rep's pay. This is the pickup-step count — the same action the
# pickup modules perform, performed late — so it lands where that count already lives,
# `actual_picked_amount`, and the board's existing short/over chips read it with no new derivation.
class OpenCountIn(LaxModel):
    store_code: Any = None
    close_date: Any = None
    date: Any = None
    employee_name: Any = None
    envelope_opened: Any = True
    actual_amount: Any = None
    counted_by: Any = None
    # WHY the figure is being changed (owner 2026-10-10). Optional and never required: a correction
    # refused for want of a reason is a correction that does not happen, and the un-reasoned edit is
    # still on the record either way (mig 1071).
    note: Any = None


# ── THE ONE WRITER of the cash-count correction trail (owner 2026-10-10, mig 1071) ──────────────
# "also need to edit the cash entered by the management during cash recon".
#
# A cash figure a human typed is a statement by that human, and replacing it without keeping the old
# one destroys evidence — the same defect migration 935 exists for, on a figure that can take money
# off a rep's pay through `envelope_report.chargeback_parent_row`. So EVERY writer of a management
# cash count routes its before/after through here, and `closing/count_revision.revision_rows` is the
# only place that decides what a correction IS.
#
# `harness_cash_count_revision.py` §D FAILS THE BUILD if a writer of a count column stops calling
# this, or if anything else in the codebase inserts into the table.
#
# ADAPTIVE (the mig-201 precedent): an un-migrated database has no table, so the correction still
# records the COUNT and this reports that the trail is unavailable. A trail that refused the edit
# would be a worse outcome than a missing trail.
def _write_count_revisions(client, org_id, subject, row_id, identity, prior, patch,
                           changed_by=None, note=None):
    """Append one revision row per FIELD this write actually changes. Returns a small report for the
    API response: how many corrections were recorded, and whether the trail could be written."""
    try:
        revs = _count_revision.revision_rows(
            org_id, subject, row_id, identity, prior, patch,
            changed_by=changed_by, changed_at=_now(), note=note)
    except Exception as _e:                      # a builder failure must never lose the count
        print(f"WARN cash-count revision build failed ({subject}): {str(_e)[:200]}")
        return {"corrections": 0, "recorded": False, "detail": "could not be built"}
    if not revs:
        return {"corrections": 0, "recorded": True, "detail": None}
    try:
        client.schema("commcalc").table(_count_revision.REVISION_TABLE).insert(revs).execute()
    except Exception as _e:
        print(f"WARN cash-count revision not stored (run migration 1071?): {str(_e)[:200]}")
        return {"corrections": len(revs), "recorded": False,
                "detail": "the correction was saved; its history could not be recorded yet"}
    return {"corrections": len(revs), "recorded": True, "detail": None}


def _open_count_impl(payload: OpenCountIn, org_id: str, table: str):
    """Shared late open-and-count writer — see open_count_pickup's docstring for the flow."""
    if isinstance(payload, dict):    # direct/harness callers pass plain dicts — coerce, same keys
        payload = OpenCountIn(**payload)
    client = sb()
    store = (payload.store_code or "").strip()
    cdate = _date(payload.close_date or payload.date)
    emp = (payload.employee_name or "").strip()
    if not (store and cdate):
        raise HTTPException(400, "store_code and close_date required")
    rows = (client.schema("commcalc").table(table).select("*").eq("org_id", org_id)
            .eq("close_date", cdate).eq("store_code", store)
            .eq("employee_name", emp).limit(1).execute().data) or []
    if not rows:
        raise HTTPException(404, "No pickup recorded for this envelope — confirm the pickup first.")
    row = rows[0]
    if not row.get("picked_up"):
        raise HTTPException(409, "This envelope has not been picked up yet — open it at pickup, "
                                 "or confirm the pickup first.")
    item = {"store_code": store, "close_date": cdate, "employee_name": emp,
            "store_name": row.get("store_name")}
    if payload.model_fields_set and "envelope_opened" in payload.model_fields_set:
        item["envelope_opened"] = payload.envelope_opened
    else:
        item["envelope_opened"] = True       # the action IS "open this envelope"
    if "actual_amount" in (payload.model_fields_set or set()):
        item["actual_amount"] = payload.actual_amount
    if (payload.counted_by or "").strip():
        item["counted_by"] = _acting.audited_actor_label(claimed=payload.counted_by)
    # THE SAME GATE AS THE CONFIRM SCREEN: an envelope asserted opened must carry its count,
    # checked before anything is written.
    offenders = _pickup_actual.gate_items([item])
    if offenders:
        raise HTTPException(400, _pickup_actual.gate_message(offenders))
    # The declared snapshot THIS envelope's variance is scored against is the pickup row's own
    # `amount` — the same figure `pickup_actual.row_variance` uses on the board and on the pickup
    # list, so a count entered here and the chip that renders it can never disagree.
    declared = _f(row.get("amount"))
    # WHICH CASH that snapshot counted, from the ONE home (owner question 2026-10-10). Only the cash
    # envelope is ever netted, so the bill-pay sibling resolves comparable without a column of its
    # own; a netted-by-POS snapshot resolves NOT comparable and the reply says so rather than
    # announcing a shortage the board then refuses to show.
    _basis_for_gate = billpay_netting.pickup_amount_basis_for(table, row.get("amount_basis"))
    patch = _pickup_actual.count_patch(item, declared=declared, counted_at=_now(),
                                       basis=_basis_for_gate)
    if not patch["row"]:
        raise HTTPException(400, "Nothing to record — send the count, or the opened flag.")
    upd = dict(patch["row"])
    try:
        client.schema("commcalc").table(table).update(upd).eq("id", row["id"]).eq("org_id", org_id).execute()
    except Exception as _e:
        # pre-990 / pre-1067 schema: drop only the statement columns the error names, so the
        # COUNT itself still lands (the mig-201 precedent the confirm writer already follows).
        _drop = [k for k in ("envelope_opened", "actual_counted_by", "actual_counted_at")
                 if k in upd and k in str(_e)]
        if not _drop:
            raise
        for _k in _drop:
            upd.pop(_k, None)
        if not upd:
            raise HTTPException(400, "run migration 990/1067 first — nothing recordable on this schema")
        client.schema("commcalc").table(table).update(upd).eq("id", row["id"]).eq("org_id", org_id).execute()
    vf = patch["variance"]
    # THE CORRECTION TRAIL (owner 2026-10-10, mig 1071). This endpoint is how a figure management
    # already entered gets changed, so it is the one that most needs the before-value kept. `row` is
    # the row as it was READ, `upd` is exactly what was written, so a field this write never touched
    # can never be logged as changed — and a re-save of the same figure writes nothing at all.
    rev = _write_count_revisions(
        client, org_id, table, row.get("id"),
        {"store_code": store, "close_date": cdate, "employee_name": emp},
        row, upd, changed_by=(payload.counted_by or "").strip() or None,
        note=(payload.note or "").strip() or None)
    return {"ok": True, "store_code": store, "close_date": cdate, "employee_name": emp,
            "opened": patch["opened"], "declared_amount": round(declared, 2),
            "actual_picked_amount": (vf["actual"] if vf else None),
            "variance": (vf["variance"] if vf else None),
            "status": (vf["status"] if vf else None),
            # WHICH CASH the expected figure counted, and whether a count may be scored against it
            # at all (owner question 2026-10-10). The reply is what the screen prints after a save,
            # so a refused comparison must say so here too — otherwise the save announces a verdict
            # the board then declines to show.
            "comparable": (vf.get("comparable") if vf else None),
            "basis_reason": (vf.get("reason") if vf else None),
            "amount_basis": (vf.get("amount_basis") if vf else None),
            "counted_by": upd.get("actual_counted_by"),
            # What was CHANGED by this save, and whether the trail took it. The screen shows the
            # second one: "saved, but its history could not be recorded" is a real state and hiding
            # it would be the silent-degradation defect.
            "corrections": rev["corrections"], "history_recorded": rev["recorded"],
            "history_detail": rev["detail"]}


@router.post("/pickup/open-count")
def open_count_pickup(payload: OpenCountIn, org_id: str = ORG_ID):
    """Open a cash envelope that was collected SEALED, and record what was counted in it (owner
    2026-10-10). Body: {store_code, close_date, employee_name, envelope_opened?(default true),
    actual_amount, counted_by}. Refuses (404) an envelope with no pickup row and (409) one not yet
    picked up — this records a count on an existing collection, it never creates one. `opened` with
    no count is refused by the same gate the pickup screen uses. The response carries the
    short/over verdict against the declared snapshot, from the one truth table
    (`envelope_report.count_fields` via `pickup_actual`)."""
    return _open_count_impl(payload, org_id, "cash_pickup")


@router.post("/billpay-pickup/open-count")
def billpay_open_count_pickup(payload: OpenCountIn, org_id: str = ORG_ID):
    """Bill Payment Pickup sibling of POST /pickup/open-count (mig 942 — same machinery, sibling
    table): open and count a bill-payment envelope that was collected sealed."""
    return _open_count_impl(payload, org_id, "billpay_pickup")


class ConfirmPickupIn(LaxModel):
    date: Any = None
    close_date: Any = None
    items: Any = None
    picked_up_by: Any = None


async def _confirm_pickup_impl(payload: ConfirmPickupIn, org_id: str, table: str,
                               cfg_table: str, kind_label: str, fallback_cfg_table=None,
                               amount_basis_fn=None):
    """Shared pickup-confirmation writer + notify — see confirm_pickup's docstring for the flow."""
    if isinstance(payload, dict):    # direct/harness callers pass plain dicts — coerce, same keys
        payload = ConfirmPickupIn(**payload)
    client = sb()
    # ── WHICH CASH THIS AMOUNT IS (owner bug 2026-10-02, mig 1039) ───────────────────────────────
    # `amount` is a SNAPSHOT of what the screen offered, and until now the row recorded no statement
    # of which cash that was — so the day a tenant switches the bill-pay netting on or off, every
    # historical pickup silently changes meaning and no stored row can be read back honestly. Exactly
    # the class mig 1036 just closed for a stored envelope count. Resolved ONCE here, server-side,
    # from the config actually in force rather than from anything the client claims.
    _basis = amount_basis_fn(client, org_id) if amount_basis_fn else None
    top_date = _date(payload.date or payload.close_date)
    items = payload.items or []
    if not items:
        raise HTTPException(400, "Select at least one envelope.")
    dm = _acting.audited_actor_label(server_label="DM", claimed=payload.picked_up_by)
    # THE OPENED-ENVELOPE GATE (owner 2026-09-08, mig 990): "it should have a check box asking if the
    # cash envelope was opened" — reported together with "if the declared cash pick by the dm is less
    # then the sheet does not update the actual cash picked up, it only shows the envelope amount".
    # An envelope the DM says they OPENED must carry the count they made; otherwise the pickup is
    # recorded with a NULL actual and the declared snapshot is all that survives — the exact hole the
    # owner is reporting. Checked for the WHOLE batch before a single row is written, so a blocked
    # confirm never lands half of the envelopes. Sealed envelopes are untouched (no count needed),
    # so a client that never sends the flag behaves exactly as before. Pure rule:
    # pickup_actual.gate_items / gate_message.
    _offenders = _pickup_actual.gate_items(items)
    if _offenders:
        raise HTTPException(400, _pickup_actual.gate_message(_offenders))
    total = 0.0
    actual_total, variance_short, variance_over = None, 0, 0
    opened_count = 0
    # THE PRIOR ROWS, read ONCE for the whole batch (owner 2026-10-10, mig 1071). A confirm UPSERTS,
    # so re-confirming a day REPLACES an earlier count with nothing kept — the same defect the late
    # open has, on the screen the count is usually entered on first. One batched read by the dates in
    # the batch; without it there is no before-value to record, and a trail that only covers one of
    # two writers is the half-fixed defect CLAUDE.md calls the same defect wearing a hat.
    _prior_by_key, _prior_ok = {}, True
    try:
        _dates = sorted({_date(it.get("close_date")) or top_date for it in items} - {None})
        if _dates:
            for _pr in ((client.schema("commcalc").table(table).select("*").eq("org_id", org_id)
                         .in_("close_date", _dates).limit(_SUBMISSIONS_MAX_ROWS)
                         .execute().data) or []):
                _prior_by_key[((_pr.get("store_code") or ""), str(_pr.get("close_date") or "")[:10],
                               (_pr.get("employee_name") or ""))] = _pr
    except Exception as _e:
        _prior_ok = False
        print(f"WARN pickup prior-row read failed, corrections not recorded: {str(_e)[:200]}")
    corrections, history_recorded = 0, True
    for it in items:
        item_date = _date(it.get("close_date")) or top_date
        if not item_date:
            raise HTTPException(400, "valid date required (on the request or each item)")
        amt = _f(it.get("amount") or it.get("cash"))
        total += amt
        row = {"org_id": org_id, "close_date": item_date, "store_code": it.get("store_code") or "",
               "store_name": it.get("store_name"), "employee_name": (it.get("employee_name") or ""),
               "amount": amt, "picked_up": True, "picked_up_by": dm, "picked_up_at": _now(),
               "note": (it.get("note") or "").strip() or None}
        if _basis:
            row["amount_basis"] = _basis
        # OWNER 2026-09-04 ("one more column is needed actual cash picked from envelope"):
        # `actual_amount` per item = the ACTUAL cash the DM physically took, stored in mig-949
        # actual_picked_amount beside the declared snapshot (`amount`). The key is written ONLY
        # when the client sends it (blank/None clears to NULL — "not recorded", never a fake 0),
        # so an old frontend / pre-949 database stays byte-identical. Variance semantics =
        # pickup_actual.variance_fields (reusing the envelope report's count_fields truth table).
        # mig 990 — the DM's own statement that they opened this envelope, stored beside the count
        # it required. Written ONLY when the client sends the key, so an older frontend is
        # byte-identical; the upsert below retries WITHOUT it on a pre-990 schema.
        # ONE HOME (owner 2026-10-10): the stored shape of an open-and-count statement is
        # `pickup_actual.count_patch`, dereferenced here and by `_open_count_impl` (the
        # deposit-accountability board's late open). Spelling the columns inline here is what
        # would let the two surfaces drift — harness_deposit_accountability.py §J fails the build
        # on a second copy.
        _cp = _pickup_actual.count_patch(
            it, declared=amt, counted_at=_now(),
            # The basis being written on THIS confirm, through the one home — so the bill-pay
            # sibling (which has no such column) is not refused for lacking one.
            basis=billpay_netting.pickup_amount_basis_for(table, _basis))
        row.update(_cp["row"])
        _vf = _cp["variance"]
        if _vf:
            actual_total = round((actual_total or 0.0) + _vf["actual"], 2)
            variance_short += 1 if _vf["status"] == "short" else 0
            variance_over += 1 if _vf["status"] == "over" else 0
        opened_count += 1 if _cp["row"].get("envelope_opened") else 0
        try:
            client.schema("commcalc").table(table).upsert(
                row, on_conflict="org_id,close_date,store_code,employee_name").execute()
        except Exception as _e:
            # A schema older than one of the OPTIONAL statement columns: retry without the ones the
            # error names, so the pickup — and the mig-949 count that matters most — still records.
            # The mig-201 product_mrc precedent. Each of these is a statement ABOUT the amount, never
            # a substitute for it, so dropping one loses no money figure. Re-raised if the write
            # fails for any other reason.
            #   envelope_opened  pre-990 schema
            #   amount_basis     pre-1039 schema (the basis then reads as NULL, which
            #                    `pickup_amount_basis` words as "not recorded" — never as a guess)
            #   actual_counted_by / actual_counted_at   pre-1067 schema (the count still lands;
            #                    only the counter's name and time are lost, never the money figure)
            _drop = [k for k in ("envelope_opened", "amount_basis",
                                 "actual_counted_by", "actual_counted_at")
                     if k in row and k in str(_e)]
            if not _drop:
                raise
            for _k in _drop:
                row.pop(_k, None)
                if _k == "amount_basis":
                    print("WARN cash_pickup.amount_basis not stored (run migration 1039): "
                          f"{str(_e)[:160]}")
            client.schema("commcalc").table(table).upsert(
                row, on_conflict="org_id,close_date,store_code,employee_name").execute()
        # Record what this confirm CHANGED about an existing envelope. `_prior` absent ⇒ a first
        # entry, and `revision_rows` writes nothing for one: there was nothing to overwrite.
        _pk = ((it.get("store_code") or ""), item_date, (it.get("employee_name") or ""))
        _prior = _prior_by_key.get(_pk)
        if _prior and _prior_ok:
            _rev = _write_count_revisions(
                client, org_id, table, _prior.get("id"),
                {"store_code": _pk[0], "close_date": item_date, "employee_name": _pk[2]},
                _prior, row, changed_by=dm, note=(it.get("note") or "").strip() or None)
            corrections += _rev["corrections"]
            history_recorded = history_recorded and _rev["recorded"]
    item_dates = sorted({_date(it.get("close_date")) or top_date for it in items} - {None})
    notify_label = top_date or (item_dates[0] if len(item_dates) == 1 else
                                f"{item_dates[0]}..{item_dates[-1]}" if item_dates else "—")
    notify = await _notify_pickup(client, org_id, dm, notify_label, items, round(total, 2),
                                  cfg_table=cfg_table, kind_label=kind_label,
                                  fallback_cfg_table=fallback_cfg_table)
    return {"ok": True, "count": len(items), "total": round(total, 2), "notify": notify,
            # mig 949 — actual-picked summary (None when no item carried an actual figure)
            "actual_total": actual_total,
            "variance_short": variance_short, "variance_over": variance_over,
            # mig 990 — how many of the confirmed envelopes the DM opened and counted
            "opened_count": opened_count,
            # mig 1071 — how many figures this confirm CHANGED on envelopes already recorded, and
            # whether the trail took them. 0 on a first confirm, which is the normal case.
            "corrections": corrections, "history_recorded": history_recorded}


@router.post("/pickup")
async def confirm_pickup(payload: ConfirmPickupIn, org_id: str = ORG_ID):
    """Confirm the DM picked up the selected cash envelopes, then notify the assigned recipient.
    `date` is the single-day-page's date (kept for backward compat — every item defaults to it when it
    doesn't carry its own `close_date`). Since the pickup page now supports a DATE RANGE (retail-ops-7
    item 2), a batch can span multiple days — each item's OWN `close_date` (if sent) wins, so a
    multi-day selection is never mis-stamped with one shared date."""
    return await _confirm_pickup_impl(payload, org_id, "cash_pickup",
                                      "cash_pickup_config", "Cash pickup",
                                      amount_basis_fn=pickup_amount_basis)


@router.post("/billpay-pickup")
async def billpay_confirm_pickup(payload: ConfirmPickupIn, org_id: str = ORG_ID):
    """Bill Payment Pickup sibling of POST /pickup (mig 942 — same machinery, sibling table).
    Notify falls back to the CASH pickup recipient when no billpay recipient is configured, so
    the mirrored flow notifies someone from day one."""
    return await _confirm_pickup_impl(payload, org_id, "billpay_pickup",
                                      "billpay_pickup_config", "Bill payment pickup",
                                      fallback_cfg_table="cash_pickup_config")


class UndoPickupIn(LaxModel):
    pickup_id: Any = None
    store_code: Any = None
    close_date: Any = None
    date: Any = None
    employee_name: Any = None


def _undo_pickup_impl(payload: UndoPickupIn, org_id: str, table: str):
    """Shared edit-safe pickup undo — see undo_pickup's docstring for the semantics."""
    if isinstance(payload, dict):    # direct/harness callers pass plain dicts — coerce, same keys
        payload = UndoPickupIn(**payload)
    client = sb()
    pid = (payload.pickup_id or "").strip()
    if pid:
        rows = (client.schema("commcalc").table(table).select("*")
                .eq("org_id", org_id).eq("id", pid).limit(1).execute().data) or []
    else:
        store = (payload.store_code or "").strip()
        cdate = _date(payload.close_date or payload.date)
        emp = (payload.employee_name or "").strip()
        if not (store and cdate):
            raise HTTPException(400, "store_code + close_date (or pickup_id) required")
        rows = (client.schema("commcalc").table(table).select("*")
                .eq("org_id", org_id).eq("close_date", cdate).eq("store_code", store)
                .eq("employee_name", emp).limit(1).execute().data) or []
    if not rows or not rows[0].get("picked_up"):
        return {"ok": True, "already": True}   # idempotent no-op — nothing to undo
    row = rows[0]
    if (row.get("disposition") or "").strip():
        raise HTTPException(409, "This envelope was already deposited/handed to management — "
                             "undo a pickup only before it's been deposited or handed off.")
    (client.schema("commcalc").table(table).update({
        "picked_up": False, "picked_up_by": None, "picked_up_at": None,
    }).eq("id", row["id"]).eq("org_id", org_id).execute())
    return {"ok": True, "store_code": row.get("store_code"), "close_date": str(row.get("close_date")),
            "employee_name": row.get("employee_name"), "amount": row.get("amount")}


@router.post("/pickup/undo")
def undo_pickup(payload: UndoPickupIn, org_id: str = ORG_ID):
    """Undo a mistaken cash-pickup confirmation (OWNER DIRECTIVE 2026-08-04 completion of the pickup
    flow -- edit-safe recording). Body: {store_code, close_date, employee_name} OR {pickup_id}.
    Idempotent: undoing an envelope that isn't currently picked_up (or doesn't exist) is a no-op, not
    an error -- so a double-tap / a retry never raises. Refuses (409) once a disposition is already
    recorded (deposited/handed to management) -- that's a completed cash event, not a mis-tap, and
    must be corrected deliberately rather than silently reversed."""
    return _undo_pickup_impl(payload, org_id, "cash_pickup")


@router.post("/billpay-pickup/undo")
def billpay_undo_pickup(payload: UndoPickupIn, org_id: str = ORG_ID):
    """Bill Payment Pickup sibling of POST /pickup/undo (mig 942 — same semantics: idempotent
    no-op when nothing to undo, 409 once a disposition is recorded)."""
    return _undo_pickup_impl(payload, org_id, "billpay_pickup")


def _get_pickup_config_impl(org_id: str, cfg_table: str):
    try:
        rows = (sb().schema("commcalc").table(cfg_table).select("*").eq("org_id", org_id).execute().data) or []
    except Exception:
        rows = []
    c = rows[0] if rows else {}
    return {"recipient_name": c.get("recipient_name") or "", "recipient_email": c.get("recipient_email") or "",
            "recipient_whatsapp": c.get("recipient_whatsapp") or "",
            "notify_email": c.get("notify_email", True) if c else True,
            "notify_whatsapp": c.get("notify_whatsapp", True) if c else True,
            "email_configured": _email_configured(), "whatsapp_configured": _wa_configured()}


@router.get("/pickup-config")
def get_pickup_config(org_id: str = ORG_ID):
    return _get_pickup_config_impl(org_id, "cash_pickup_config")


@router.get("/billpay-pickup-config")
def get_billpay_pickup_config(org_id: str = ORG_ID):
    """Bill Payment Pickup notification recipient (mig 942). When unset, the notify flow falls
    back to the cash-pickup recipient (see _notify_pickup)."""
    return _get_pickup_config_impl(org_id, "billpay_pickup_config")


class PutPickupConfigIn(LaxModel):
    recipient_name: Any = None
    recipient_email: Any = None
    recipient_whatsapp: Any = None
    notify_email: Any = None
    notify_whatsapp: Any = None


def _put_pickup_config_impl(body: PutPickupConfigIn, org_id: str, cfg_table: str):
    row = {"org_id": org_id, "updated_at": _now()}
    for k in ("recipient_name", "recipient_email", "recipient_whatsapp", "notify_email", "notify_whatsapp"):
        if k in body.model_fields_set:
            row[k] = getattr(body, k)
    sb().schema("commcalc").table(cfg_table).upsert(row, on_conflict="org_id").execute()
    return _get_pickup_config_impl(org_id, cfg_table)


@router.put("/pickup-config")
def put_pickup_config(body: PutPickupConfigIn, org_id: str = ORG_ID):
    return _put_pickup_config_impl(body, org_id, "cash_pickup_config")


@router.put("/billpay-pickup-config")
def put_billpay_pickup_config(body: PutPickupConfigIn, org_id: str = ORG_ID):
    return _put_pickup_config_impl(body, org_id, "billpay_pickup_config")


# ── Bill Payment Pickup list + position (mig 942 — the /pickups + _cash_position_core mirrors,
#    on the BILL-PAY side of the declared-cash split: envelope amount = epay_on_cash, movement =
#    declared ePay-on-cash − billpay pickups. The general-cash mirror carries the full declared
#    figure (which INCLUDES these dollars); this side tracks only the bill-pay share, so nothing
#    is ever counted twice (see billpay_pickup.fold_billpay_outflows for the knob). ──
def _billpay_position_core(client, org_id, as_of, store_list, emp_list, ks):
    """The bill-pay sibling of `_cash_position_core`: (codes, decl_by_store_day,
    picked_by_store_day, last_pickup_at, last_deposited_at, smeta) over ALL history ≤ as_of.
    Declared = the reps' epay_on_cash split (a VERIFIED store-day's dm_epay_cash replaces the
    rep-summed figure — the same TKT-1030 replace rule billpay_pl.billpay_cells applies);
    picked = billpay_pickup rows (picked_up=true)."""
    from app.modules.storeops.router import in_keyset
    from . import billpay_pickup as _bp
    smeta_rows = _overlay_canonical_market(client, org_id,
                 (client.schema("storeops").table("stores").select("store_code,address,market")
                  .eq("org_id", org_id).execute().data) or [])
    smeta = {s.get("store_code"): s for s in smeta_rows if s.get("store_code")}

    dq = (client.schema("commcalc").table("daily_closing")
          # The declared bill-pay figure's era rule needs the row's tender/legacy columns, not
          # `epay_on_cash` alone — hand-spelling this list is what made the pre-mig-103 rows read
          # $0.00 here (owner bug 2026-10-02).
          .select("store_code,employee_name,close_date,t_cash,epay_cash,epay_on_cash")
          .eq("org_id", org_id).lte("close_date", as_of))
    if store_list:
        dq = dq.in_("store_code", store_list)
    drows = dq.limit(200000).execute().data or []
    if emp_list:
        drows = [r for r in drows if (r.get("employee_name") or "").strip().lower() in emp_list]
    # The reps' declared split WITH the DM's verified correction applied (TKT-1030) — one home,
    # `billpay_pickup.declared_billpay_in_force`, which the morning declaration-exception sweep
    # dereferences too rather than keeping a second copy of the sequence.
    decl = _bp.declared_billpay_in_force(client, org_id, drows)

    pq = (client.schema("commcalc").table("billpay_pickup")
          .select("store_code,employee_name,close_date,amount,picked_up,picked_up_at,deposited_at")
          .eq("org_id", org_id).lte("close_date", as_of))
    if store_list:
        pq = pq.in_("store_code", store_list)
    try:
        prows = pq.limit(200000).execute().data or []
    except Exception:
        prows = []
    if emp_list:
        prows = [r for r in prows if (r.get("employee_name") or "").strip().lower() in emp_list]
    picked, last_pu, last_dep = _bp.pickup_totals_by_store_day(prows)

    codes = sorted({c for c in (set(decl) | set(picked) | set(store_list)) if c and c != "?"})
    if ks is not None:
        codes = [c for c in codes if in_keyset(ks, c, smeta.get(c, {}).get("address"))]
    return codes, decl, picked, last_pu, last_dep, smeta


@router.get("/billpay-pickups")
def billpay_pickups(date: str = "", start: str = "", end: str = "", market: str = None,
                    store: str = "", employee: str = "", dm: str = "",
                    stores: str = "", employees: str = "",
                    authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Bill Payment Pickup list — the GET /closing/pickups mirror on the bill-pay side (owner
    directive 2026-09-02: "one more pick up for the bill payment pickup and deposit menu ... the
    same process same wiring"). An envelope here = a rep's closing row with declared BILL-PAY cash
    (epay_on_cash > 0, or an existing billpay pickup row); its amount is the ePay-on-cash split —
    the bill-pay share of the same physical cash the Cash Pickup page's envelope carries in full.
    Same filters, same keyset gating, same market fallback, same multi-select semantics as
    /pickups. `by_store` = each store's bill-pay position (declared-to-date − picked-to-date =
    pending remittance) via `_billpay_position_core`."""
    if not (date or (start and end)):
        raise HTTPException(400, "date, or start+end, required (YYYY-MM-DD)")
    client = sb()
    from app.modules.storeops.router import scope_keyset, in_keyset
    ks = scope_keyset(authorization, org_id)
    q = client.schema("commcalc").table("daily_closing").select("*").eq("org_id", org_id)
    q = q.eq("close_date", date) if date else q.gte("close_date", start).lte("close_date", end)
    rows = q.execute().data or []
    store_rows = _overlay_canonical_market(client, org_id,
                 (client.schema("storeops").table("stores").select("store_code,address,market,is_active")
                  .eq("org_id", org_id).execute().data) or [])
    smeta = {s.get("store_code"): s for s in store_rows if s.get("store_code")}
    # 2026-09-03: inline union replaced by _overlay_canonical_market (see cash pickup twin).
    sm_market = {}
    pq = client.schema("commcalc").table("billpay_pickup").select("*").eq("org_id", org_id)
    pq = pq.eq("close_date", date) if date else pq.gte("close_date", start).lte("close_date", end)
    try:
        picks = pq.execute().data or []
    except Exception:
        picks = []
    pick_by = {((p.get("store_code") or ""), (p.get("employee_name") or ""), str(p.get("close_date"))): p for p in picks}
    store_f, emp_f, dm_f = store.strip().upper(), employee.strip().lower(), dm.strip().lower()
    store_set = {s.strip().upper() for s in stores.split(",") if s.strip()}
    if store_f:
        store_set.add(store_f)
    emp_set = {e.strip().lower() for e in employees.split(",") if e.strip()}
    # Same shared market resolution as /pickups (owner bug report 2026-09-02: a multi-market DM's
    # comma-joined grant matched nothing as one exact string — zero envelopes; see the /pickups note).
    market_set = _resolve_market_filter(market, None)

    out, emp_options = [], set()
    for r in rows:
        # The declared bill-pay CASH from the one home, so a pre-mig-103 envelope stops reading $0.00
        # (owner bug 2026-10-02 — 78 live rows carry a real legacy `epay_cash` leg this page missed).
        cash = envelope_report_mod.declared_billpay_cash(r)
        # OWNER 2026-09-02 #2: "in the billpayment pick, add another column for bill payment on
        # credit card" — the rep's declared ePay-on-credit split, shown beside the cash envelope.
        # A credit-only closing (bill payments taken on card, none in cash) now shows as a
        # DISPLAY row too (there is no physical cash to pick up — the UI renders no checkbox and
        # `ready` counts only cash envelopes), so the day's declared bill-pay total is complete
        # for the POS cross-check below.
        # Same era rule on the credit leg: `epay_on_credit` is the mig-103+ column, the legacy
        # `epay_cc` is the pre-mig-103 one. There is no basis math on credit, so it has no shared
        # home to read — the era test is the row's own `t_cash`, exactly as in `declared_billpay_cash`.
        credit = (_f(r.get("epay_on_credit")) if envelope_report_mod.is_modern_row(r)
                  else _f(r.get("epay_cc")))
        code = r.get("store_code") or ""
        p = pick_by.get((code, (r.get("employee_name") or ""), str(r.get("close_date"))))
        if cash <= 0 and credit <= 0 and not p:
            continue
        meta = smeta.get(code, {})
        if ks is not None and not in_keyset(ks, code, meta.get("address")):
            continue
        mk = (meta.get("market") or "").strip() or sm_market.get(code, "")
        # Same DELIBERATELY-lenient market rule as /pickups: an unresolved/blank market always
        # bypasses the filter — a real bill-pay envelope must never vanish over a metadata gap.
        if market_set and mk and mk.casefold() not in market_set:
            continue
        if store_set and code and code.upper() not in store_set:
            continue
        # The rep names that ACTUALLY filed an envelope in this window and scope. Collected BEFORE the
        # employee filter below, so narrowing to one rep never shrinks the list of reps you can pick.
        #
        # OWNER BUG REPORT 2026-09-07: "it does not hold sort by rep". `employees=` is an EXACT match
        # (the picker was assumed to supply real roster names), but the picker offered ONLY
        # storeops.employees — and 252 of the org's 1,729 closing rows since May carry a name that is
        # in no roster ('Waleed', 'Syed 117', 'Abdul K', 'arif', 'Naima', 'Asad Umar', 'Yasir',
        # 'David', 'Venkata Penumatcha'). Those reps were unpickable: absent from the dropdown, and
        # unmatched by the roster spelling of the same person. Returning the names the DATA carries
        # makes every rep visible in the list pickable, which is what the filter always claimed to do.
        # The MATCHING rule is unchanged — still exact, so no filter silently widens.
        _rname_raw = (r.get("employee_name") or "").strip()
        if _rname_raw:
            emp_options.add(_rname_raw)
        _rname = _rname_raw.lower()
        if emp_f and emp_f not in _rname:
            continue
        if emp_set and _rname not in emp_set:
            continue
        if dm_f and dm_f not in ((p or {}).get("picked_up_by") or "").lower():
            continue
        out.append({
            "close_date": str(r.get("close_date")),
            "store_code": r.get("store_code"),
            "store_name": meta.get("address") or r.get("store_address") or r.get("store_name"),
            "market": mk, "employee_name": r.get("employee_name"), "cash": round(cash, 2),
            "credit": round(credit, 2),
            "envelope_picture": r.get("envelope_picture"),
            "envelope_url": _signed_envelope(r.get("envelope_picture")),
            "picked_up": bool(p and p.get("picked_up")),
            "picked_up_by": p.get("picked_up_by") if p else None,
            "picked_up_at": p.get("picked_up_at") if p else None, "note": p.get("note") if p else None,
            "disposition": p.get("disposition") if p else None,
            "deposit_amount": p.get("deposit_amount") if p else None,
            "deposit_matched": p.get("deposit_matched") if p else None,
            "deposit_flagged": bool(p.get("deposit_flagged")) if p else False,
            "deposit_url": _signed_envelope(p.get("deposit_slip_path")) if p and p.get("deposit_slip_path") else None,
            "pickup_id": p.get("id") if p else None,
            # mig 949 (owner 2026-09-04): the ACTUAL cash the DM took from the envelope, beside
            # the declared figure, + variance/short-over-match (envelope-report truth table via
            # pickup_actual.row_variance). All None when no actual was recorded — honest absence.
            "actual_picked_amount": (_pickup_actual._f(p.get("actual_picked_amount"))
                                     if p and _pickup_actual.has_actual(p) else None),
            "pickup_variance": (_pickup_actual.row_variance(p) or {}).get("variance") if p else None,
            "pickup_variance_status": (_pickup_actual.row_variance(p) or {}).get("status") if p else None,
            # WHY a variance was refused, where it was (owner question 2026-10-10). None when the
            # comparison stands, so an older reader is byte-identical.
            "pickup_variance_reason": (_pickup_actual.row_variance(p) or {}).get("reason") if p else None,
            # mig 990 (owner 2026-09-08) — did the DM OPEN this envelope? False on a pre-990
            # schema and on every row recorded before the checkbox existed: "collected sealed",
            # which is exactly how those pickups behaved.
            "envelope_opened": _pickup_actual.envelope_opened(p) if p else False,
            # THE COLLECTED SIDE, the bill-pay sibling of the cash list's own block above — the
            # same one home, so a figure recorded at the deposit door is read here too (owner
            # report 2026-12-07; 55 live `billpay_pickup` rows carry one with no pickup count).
            **{("collected_" + k if k != "label" else "collected_label"): v
               for k, v in _pickup_actual.collected_figures(p or {}).items()
               if k in ("amount", "source", "measured", "label")},
        })
    # OWNER 2026-09-02 ("bill pick up only show what the stores have entered but not what is in
    # the system, from the pos report"): attach the POS-report bill payments for each envelope's
    # store-day RIGHT NEXT to the declared ePay-on-cash. POS resolution = the SHARED
    # `_pos_billpay_for_days` (the mig-939 coverage-recon / cash-recon-management path — never a
    # second derivation). Store-day grain; declared = Σ (epay_on_cash + epay_on_credit) — the
    # FULL declared bill-pay split (owner 2026-09-02 #2: the processor feed reports every tender
    # together, "the pos does not store the bill payment on credit card separately", so comparing
    # it against the cash share alone would flag a false mismatch on every card bill payment —
    # the same total cash-recon-management compares). Feed present but silent for a store-day ⇒
    # honest ZERO (the cash-recon-management rule); feed absent for the range ⇒ `no_pos_data`,
    # no mismatch ever flagged.
    from . import deposit_accountability as _da
    _pos_days = sorted({e["close_date"] for e in out if e.get("close_date")})
    _pos_billpay, _pos_src, _ckey = _pos_billpay_for_days(client, org_id, _pos_days)
    _decl_sd = {}
    for e in out:
        _k = ((e.get("store_code") or ""), str(e.get("close_date") or "")[:10])
        _decl_sd[_k] = round(_decl_sd.get(_k, 0.0) + _f(e.get("cash")) + _f(e.get("credit")), 2)
    # the processor feed keys on the CANONICAL store key — pre-translate each declared key
    # through the same _ckey the mig-939 recon uses (identical to cash-recon-management's
    # `pos_billpay.get((_ckey(code) or code, dday))` lookup).
    _pos_by_declared_key = {}
    for (code, dday) in _decl_sd:
        _hit = _pos_billpay.get((_ckey(code) or code, dday))
        if _hit is not None:
            _pos_by_declared_key[(code, dday)] = _hit
    _pos_cells = _da.pos_next_to(
        _decl_sd, _pos_by_declared_key,
        feed_present=bool(_pos_billpay), tolerance=1.0, zero_missing=True)
    for e in out:
        _c = _pos_cells.get(((e.get("store_code") or ""), str(e.get("close_date") or "")[:10])) or {}
        e["pos_billpay"] = _c.get("pos")
        e["pos_delta"] = _c.get("delta")
        e["pos_status"] = _c.get("status") or "no_pos_data"
        e["pos_declared_day"] = _c.get("declared")
    out.sort(key=lambda e: (e["picked_up"], str(e.get("close_date") or ""), str(e.get("store_name") or "")))

    _as_of = date if date else end
    _cop_store_list = sorted(store_set) if store_set else []
    _cop_emp_list = sorted(emp_set) if emp_set else []
    (codes, decl, picked, last_pu, last_dep, _bp_smeta) = _billpay_position_core(
        client, org_id, _as_of, _cop_store_list, _cop_emp_list, ks)
    from . import billpay_pickup as _bp
    cells, pos_meta = _bp.billpay_position(decl, picked, _as_of)
    by_store = []
    for _code in codes:
        c = cells.get(_code) or {"declared": 0.0, "picked": 0.0, "pending": 0.0}
        by_store.append({
            "store_code": _code,
            "store_name": (_bp_smeta.get(_code, {}) or {}).get("address") or _code,
            "market": (_bp_smeta.get(_code, {}) or {}).get("market"),
            "billpay_declared": c["declared"], "billpay_picked": c["picked"],
            "billpay_pending": c.get("pending", round(c["declared"] - c["picked"], 2)),
            "last_pickup_at": last_pu.get(_code), "last_deposited_at": last_dep.get(_code),
        })
    by_store.sort(key=lambda r: -r["billpay_pending"])

    _totals = {
        # `ready` counts CASH envelopes awaiting pickup — a credit-only display row (owner
        # 2026-09-02 #2) has no physical cash to collect and never counts as "ready".
        "ready": sum(1 for e in out if not e["picked_up"] and e["cash"] > 0),
        "collected": sum(1 for e in out if e["picked_up"]),
        "flagged": sum(1 for e in out if e["deposit_flagged"]),
        "total_cash": round(sum(e["cash"] for e in out), 2),
        "total_credit": round(sum(e["credit"] for e in out), 2),
        "collected_cash": round(sum(e["cash"] for e in out if e["picked_up"]), 2),
        "ready_cash": round(sum(e["cash"] for e in out if not e["picked_up"]), 2),
        # WHAT WAS ACTUALLY COLLECTED, every door — `pickup_actual.collected_total`, the same one
        # home the cash list totals through. `collected_cash` above is the DECLARED side and stays
        # exactly as it was.
        **{("collected_" + k if not k.startswith("collected") else k): v
           for k, v in _pickup_actual.collected_total(
               [e for e in out if e["picked_up"]]).items()},
    }
    return {"date": date, "start": start, "end": end, "envelopes": out, **_totals,
            # §CORE-17. Every figure opens to the envelopes behind it, through the SAME declaration
            # the cash pickup uses — the two screens are one mechanism (§CORE-17.3e). No narrowing
            # is applied or needed: every filter here is a query parameter, as on /pickups.
            "drilldown": _pickup_drilldown.billpay_drilldowns(out, _totals),
            "totals": _totals,
            "as_of": _as_of, "by_store": by_store, "position": pos_meta,
            # Same rep-picker contract as GET /closing/pickups (owner report 2026-09-07): every rep
            # with an envelope in this window/scope, collected before the employee filter.
            "employee_options": sorted(emp_options, key=lambda n: n.lower()),
            "pos_source": _pos_src, "tender_basis": tender_basis_info(client, org_id)}


# ── POS-side resolutions, SHARED (owner directive 2026-09-02 "those numbers should be right
#    next to these numbers"): cash-recon-management, GET /pickups and GET /billpay-pickups all
#    read the POS figures through these two helpers — one path, never a second derivation. ──────
def _pos_tenders_for_days(client, org_id, days):
    """POS X-report cash/card per (store_code, day) over the given days — the SAME
    `_xreport_tenders_by_store` read every closing recon uses (authoritative tender split).
    A day with no imported X-report simply contributes no keys (an honest gap — the caller
    renders `no_pos_data`, never a fake zero)."""
    out = {}
    for dday in days:
        try:
            for code, agg in (_xreport_tenders_by_store(client, org_id, dday) or {}).items():
                out[(code, dday)] = {"cash": agg.get("cash", 0.0), "card": agg.get("card", 0.0)}
        except Exception:
            pass
    return out


def pickup_amount_basis(client, org_id) -> str:
    """WHICH cash a Cash Pickup `amount` written RIGHT NOW is — one of `billpay_netting.PICKUP_BASES`
    (mig 1039, owner bug 2026-10-02).

    'off'       netting is not on, so the amount is the whole declared drawer
    'declared'  the drawer less the rep's own declared bill-pay cash
    'pos'       the drawer less the POS-calculated bill-pay cash
    Read from the config in force, not from the client: the screen computed the amount from this same
    config moments earlier, and a basis a caller could assert is a basis a caller could get wrong.
    The per-store-day 'none' case (netting on, no POS figure, nothing netted) is NOT asserted here —
    that envelope's amount equals the drawer, and the row says 'pos' meaning "the POS source was in
    force", which is what a reader needs to interpret it.
    """
    if not billpay_netting_enabled(client, org_id):
        return "off"
    return billpay_net_source(client, org_id)


_PICKUP_BASIS_WORDS = {
    "off": "total cash (bill payments included)",
    "none": "total cash — no POS bill-pay figure for that store-day, so nothing was netted",
    "declared": "sales cash (the rep's declared bill-pay cash netted out)",
    "pos": "sales cash (the POS-calculated bill-pay cash netted out)",
}


def pickup_basis_label(basis, in_force=None):
    """PURE: how a stored pickup basis reads on a screen — and how a MISSING one reads.

    A row written before mig 1039 recorded nothing, so it is worded as un-recorded, never backfilled
    into a claim somebody made (the house rule: absence is never a guess; see mig 1036's
    `counted_basis`).

    `in_force` is the basis a pickup written NOW would use (`pickup_amount_basis`). When it differs
    from the row's own, the row is STALE: its stored `amount` — and therefore the variance measured
    against it — answers a question the screen is no longer asking. That is REPORTED, never
    recomputed: re-scoring a stored amount against today's basis would rewrite what the DM was
    actually asked to collect, which is the money-rewriting this file exists to refuse. The same
    rule mig 1036 applies to a stored envelope count.
    """
    # ONE HOME for both halves (owner question 2026-10-10): WAS a basis recorded, and WHAT does a
    # missing one resolve to. Both moved into `billpay_netting` so the basis GATE
    # (`count_comparable`, which decides whether a count may be scored) reads the same resolution
    # this label words. A private copy here is how the screen and the gate came to disagree.
    recorded = billpay_netting.basis_recorded(basis)
    b = billpay_netting.resolved_basis(basis)
    out = {"basis": b, "recorded": recorded,
           "label": (_PICKUP_BASIS_WORDS[b] if recorded else
                     "total cash (not recorded — collected before the basis was stored)")}
    f = str(in_force or "").strip().lower()
    if f in billpay_netting.PICKUP_BASES and f != b:
        out["in_force"] = f
        out["stale"] = True
        out["stale_note"] = (
            f"This was collected on {_PICKUP_BASIS_WORDS[b].split(' (')[0]}"
            + ("" if recorded else ", as far as can be told — the basis was not recorded")
            + f"; the pickup screen now works on {_PICKUP_BASIS_WORDS[f].split(' (')[0]}. "
              "Any variance beside it was measured against what the DM was asked for at the time.")
    else:
        out["in_force"] = f or b
        out["stale"] = False
    return out


def billpay_net_source(client, org_id) -> str:
    """WHICH figure this tenant nets the bill-pay cash by — `billpay_netting.NET_SOURCES`, house
    default 'pos' (mig 1038, owner bug 2026-10-02).

    RULE TWO: a per-org config row, never a code branch. ADAPTIVE: a database without mig 1038, or a
    config read that fails, gives 'pos' — exactly the behaviour mig 989 shipped — because an
    unreadable config must never change which cash a DM is told to collect.
    """
    try:
        rows = (client.schema("commcalc").table("cash_pickup_config")
                .select("pickup_billpay_net_source").eq("org_id", org_id).limit(1)
                .execute().data) or []
        return billpay_netting.normalize_net_source(rows[0].get("pickup_billpay_net_source")
                                                    if rows else None)
    except Exception:
        return billpay_netting.NET_SOURCE_DEFAULT


def billpay_netting_enabled(client, org_id) -> bool:
    """Does this tenant collect bill-pay cash on its OWN screen, so the pickup envelope must net it
    out? (owner directive 2026-09-08). RULE TWO: per-org config, house default OFF — ADAPTIVE, so a
    database without mig 989 behaves exactly as before. NEVER raises: a config read that fails must
    not change what a DM is told to collect."""
    try:
        rows = (client.schema("commcalc").table("cash_pickup_config")
                .select("pickup_nets_pos_billpay_cash").eq("org_id", org_id).limit(1)
                .execute().data) or []
        return bool(rows and rows[0].get("pickup_nets_pos_billpay_cash"))
    except Exception:
        return False


def _pos_billpay_for_days(client, org_id, days):
    """POS/processor-reported bill payments per (canonical store, day) over the given days —
    the SAME metric_source_of_truth resolution the mig-939 coverage recon rides
    (`commcalc.router._billpay_processor_by_store_day` + `_metric_source`, lazily imported —
    never a second path). Returns (pos_billpay {(canon_code, day): amount}, source_label,
    canonical_key_fn). Feed unresolvable → ({}, 'none', identity)."""
    pos_billpay, source = {}, "none"
    ckey = (lambda s: s)
    if not days:
        return pos_billpay, source, ckey
    lo, hi = min(days), max(days)
    try:
        from app.modules.commcalc.router import (_canonical_store_key_fn, _metric_source,
                                                 _billpay_processor_name,
                                                 _billpay_processor_by_store_day)
        ckey = _canonical_store_key_fn(client, org_id)
        msrc = _metric_source(client, org_id, "bill_payments")
        processor = _billpay_processor_name(client, org_id, msrc)
        for ym in sorted({dday[:7] for dday in days}):
            for (cst, dday), v in (_billpay_processor_by_store_day(
                    client, org_id, ym, processor, ckey) or {}).items():
                if lo <= dday <= hi:
                    pos_billpay[(cst, dday)] = round(pos_billpay.get((cst, dday), 0.0)
                                                     + _f(v.get("amount")), 2)
        if pos_billpay:
            source = f"processor:{processor}"
    except Exception:
        ckey = (lambda s: s)
    return pos_billpay, source, ckey


def _sales_billpay_for_days(client, org_id, days):
    """Bill payments in the email-ingested SALES TRANSACTIONS per (canonical store, day) over the
    given days — Leg B of the 3-way bill-pay recon (owner directive 2026-09-02 #2), resolved
    through the SAME shared classification the Exec-MTD 'Bill Payment' metric and /metric-recon
    ride (`commcalc.router._billpay_sales_by_store_day` → `_sales_cell_agg`, lazily imported —
    never a second path), with the mig-944 tender split ('card' = the bill payments received on
    credit/debit card). Returns (map {(canon_code, day): {'amount','count','card','cash','mixed',
    'other','tendered'}}, source_label, canonical_key_fn). Feed unresolvable → ({}, 'none',
    identity)."""
    sales, source = {}, "none"
    ckey = (lambda s: s)
    if not days:
        return sales, source, ckey
    lo, hi = min(days), max(days)
    try:
        from app.modules.commcalc.router import (_canonical_store_key_fn,
                                                 _billpay_sales_by_store_day)
        from datetime import date as _d
        ckey = _canonical_store_key_fn(client, org_id)
        n_rows = 0
        for ym in sorted({dday[:7] for dday in days}):
            y, m = int(ym[:4]), int(ym[5:7])
            period = f"{_d(y, m, 1):%B %Y}"
            month_map, n = _billpay_sales_by_store_day(client, org_id, period, ckey)
            n_rows += n
            for (cst, dday), v in (month_map or {}).items():
                if lo <= dday <= hi:
                    sales[(cst, dday)] = v
        if n_rows:
            source = "sales_tx"
    except Exception:
        ckey = (lambda s: s)
    return sales, source, ckey


# ── Management one-screen cash reconciliation (owner directive 2026-09-02, follow-up) ───────────
@router.get("/cash-recon-management")
def cash_recon_management(date: str = "", start: str = "", end: str = "", tolerance: float = 1.0,
                          market: str = None, markets: str = None, stores: str = "",
                          employees: str = "",
                          authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Owner, verbatim: "for the management it should show what has been received as per the
    system in both cash pick up, epay pick up and the cash declared and the epay declared fields
    and the credit fields of what has been recorded by the POS reports, this will make it easy
    for the management to reconcile cash on one screen - again the employee is gated out of it,
    dm is gated out of it only market manager and above see it."

    Per (store, day): DECLARED cash / credit / ePay-on-cash / ePay-on-credit (DM-verified
    corrections winning, TKT-1030), the recorded CASH pickup + BILLPAY pickup dollars, the POS
    X-report cash/card tenders, and the POS/processor-reported bill payments (the SAME
    metric_source_of_truth resolution the mig-939 coverage recon rides — never a second path),
    with a declared-vs-POS bill-pay mismatch flag ("if they are not matching then it should
    show"). GATED market-manager-and-above via billpay_pickup.can_see_cash_recon (the mig-434
    pay-visibility posture, fail-closed; per-org role list = storeops.tenants.
    cash_recon_visible_roles, mig 942); a market manager's rows are additionally span-scoped
    through the same keyset every closing surface uses."""
    from . import billpay_pickup as _bp
    client = sb()
    require_org(org_id)
    if not _bp.can_see_cash_recon(authorization or "", org_id, client):
        raise HTTPException(403, "This screen is restricted to market managers and above "
                                 "(owner directive 2026-09-02). Employees and district managers "
                                 "are gated out; an admin can widen the cash-recon visible roles in the "
                                 "company settings if your role should have access.")
    if date:
        start = end = date
    if not (start and end):
        raise HTTPException(400, "date, or start+end, required (YYYY-MM-DD)")
    start, end = _date(start), _date(end)
    if not (start and end):
        raise HTTPException(400, "valid dates required (YYYY-MM-DD)")
    if start > end:
        start, end = end, start
    from datetime import date as _d, timedelta as _td
    d0 = _d.fromisoformat(start)
    d1 = _d.fromisoformat(end)
    if (d1 - d0).days > 62:
        raise HTTPException(400, "range too large — 62 days max")
    days = [(d0 + _td(days=i)).isoformat() for i in range((d1 - d0).days + 1)]

    from app.modules.storeops.router import scope_keyset, in_keyset
    ks = scope_keyset(authorization, org_id)
    smeta_rows = _overlay_canonical_market(client, org_id,
                 (client.schema("storeops").table("stores").select("store_code,address,market")
                  .eq("org_id", org_id).execute().data) or [])
    smeta = {s.get("store_code"): s for s in smeta_rows if s.get("store_code")}

    # DECLARED side (daily_closing, DM overlay winning at store-day grain).
    rows = (client.schema("commcalc").table("daily_closing")
            .select("id,employee_name,store_code,close_date,t_cash,store_cash,t_credit,t_ext_cc,"
                    "store_cc,epay_cash,epay_cc,epay_on_cash,epay_on_credit")
            .eq("org_id", org_id).gte("close_date", start).lte("close_date", end)
            .limit(100000).execute().data) or []
    decl = {}
    for r in rows:
        code = (r.get("store_code") or "").strip() or "?"
        dday = str(r.get("close_date") or "")[:10]
        if not dday:
            continue
        slot = decl.setdefault((code, dday), {"cash": 0.0, "credit": 0.0,
                                              "epay_cash": 0.0, "epay_credit": 0.0,
                                              "_ids": [], "_reps": set()})
        if r.get("id") is not None:
            slot["_ids"].append(r.get("id"))
        _rn = (r.get("employee_name") or "").strip()
        if _rn:
            slot["_reps"].add(_rn)
        cash = _f(r.get("t_cash")) or _f(r.get("store_cash"))
        credit = (_f(r.get("t_credit")) or _f(r.get("store_cc"))) + _f(r.get("t_ext_cc")) + _f(r.get("epay_cc"))
        slot["cash"] = round(slot["cash"] + cash, 2)
        slot["credit"] = round(slot["credit"] + credit, 2)
        slot["epay_cash"] = round(slot["epay_cash"] + _f(r.get("epay_on_cash")), 2)
        slot["epay_credit"] = round(slot["epay_credit"] + _f(r.get("epay_on_credit")), 2)
    try:
        _ov = _verified_overlay.build_overlay_map(client, org_id, {d for (_c, d) in decl})
        for (code, dday), slot in decl.items():
            dmv = _ov.get((_verified_overlay._norm(code), dday))
            if not dmv:
                continue
            if dmv.get("dm_store_cash") is not None:
                slot["cash"] = _verified_overlay._f(dmv["dm_store_cash"])
            if dmv.get("dm_store_cc") is not None:
                slot["credit"] = _verified_overlay._f(dmv["dm_store_cc"])
            if dmv.get("dm_epay_cash") is not None:
                slot["epay_cash"] = _verified_overlay._f(dmv["dm_epay_cash"])
            if dmv.get("dm_epay_cc") is not None:
                slot["epay_credit"] = _verified_overlay._f(dmv["dm_epay_cc"])
    except Exception:
        pass

    # PICKUP side (both kinds, picked_up=true, keyed on the envelope's close_date).
    def _picked_sums(table):
        try:
            prs = (client.schema("commcalc").table(table)
                   .select("store_code,close_date,amount,picked_up").eq("org_id", org_id)
                   .gte("close_date", start).lte("close_date", end).limit(100000).execute().data) or []
        except Exception:
            prs = []
        outm = {}
        for p in prs:
            if not p.get("picked_up"):
                continue
            k = ((p.get("store_code") or "").strip() or "?", str(p.get("close_date") or "")[:10])
            outm[k] = round(outm.get(k, 0.0) + _f(p.get("amount")), 2)
        return outm
    cash_picked = _picked_sums("cash_pickup")
    billpay_picked = _picked_sums("billpay_pickup")

    # WHAT THE DM ACTUALLY TOOK, and WHAT MANAGEMENT ACTUALLY COUNTED — both already exist; this
    # screen simply had neither on it (owner 2026-09-08: "there should be a box to add the actual
    # cash received by the management — if we have it somewhere else then tell me and this should
    # still feed from there"). It does, so it feeds from there and no second entry point is built:
    #   · the DM's own count at pickup  = `cash_pickup.actual_picked_amount` (mig 949)
    #   · MANAGEMENT's later count      = `commcalc.envelope_count.counted_amount` (mig 936,
    #     counted_by/counted_at, and the envelope_short chargeback keys off it)
    # Both are NULL when nobody recorded one — never coerced to 0.0, which would read as 100% short.
    # THE EXPECTED FIGURE IS THE ENVELOPE'S, AND IT CARRIES A BASIS (owner report 2026-10-12, §75).
    # This screen used to sum `actual_picked_amount` here and subtract the whole declared drawer in
    # the row builder below. Under bill-payment netting the bag holds the drawer LESS the bill-pay
    # cash, so that subtraction returned minus the rep's bill-pay cash — 278 of 470 counted
    # store-days, $90,280.01, on the one surface that names a DM. So the rows are kept and handed to
    # `pickup_actual.day_variance`, the same one home the pickup list and the accountability board
    # dereference; no variance is computed in this function.
    def _pickup_rows(table):
        try:
            prs = (client.schema("commcalc").table(table)
                   .select("store_code,close_date,amount,actual_picked_amount,"
                           "amount_basis,picked_up")
                   .eq("org_id", org_id).gte("close_date", start).lte("close_date", end)
                   .limit(100000).execute().data) or []
        except Exception as _e:
            print(f"WARN cash_recon_management {table} read failed: {_e}")
            return {}
        outm = {}
        for p in prs:
            if not p.get("picked_up"):
                continue
            k = ((p.get("store_code") or "").strip() or "?", str(p.get("close_date") or "")[:10])
            # `amount_basis` exists on cash_pickup ONLY (mig 1039); the sibling's rows are netted by
            # construction and `pickup_amount_basis_for` is the one home for that fact.
            p = dict(p)
            p["amount_basis"] = billpay_netting.pickup_amount_basis_for(table, p.get("amount_basis"))
            outm.setdefault(k, []).append(p)
        return outm
    cash_rows = _pickup_rows("cash_pickup")
    billpay_rows = _pickup_rows("billpay_pickup")

    def _actual_total(rowmap):
        """The counted total per store-day — the figure the screen displays beside the expected one.
        `day_variance` owns the VERDICT; this is only its `counted` leg, kept for the rows with a
        count and absent (never 0.0) for the rest."""
        outm = {}
        for k, rs in rowmap.items():
            dv = _pickup_actual.day_variance(rs)
            if dv is not None:
                outm[k] = dv["counted"]
        return outm
    cash_actual = _actual_total(cash_rows)
    billpay_actual = _actual_total(billpay_rows)
    cash_day_variance = {k: _pickup_actual.day_variance(rs) for k, rs in cash_rows.items()}
    cash_day_variance = {k: v for k, v in cash_day_variance.items() if v is not None}

    # Management's count joins through daily_closing.id (envelope_count keys on closing_row_id).
    _row_to_sd = {}
    for (code, dday), slot in decl.items():
        for _rid in slot["_ids"]:
            _row_to_sd[str(_rid)] = (code, dday)
    # MANAGEMENT'S COUNT IS SCORED AGAINST WHAT IT WAS SCORED AGAINST (§75). `envelope_count`
    # STORES `expected_amount`, `variance` and `status` at count time (mig 936), on the basis the
    # counter chose (mig 1036 — which cash the envelope holds). So this screen READS that record
    # rather than recomputing the variance against the whole drawer, which under netting, or under
    # any basis but total_cash, is a different question than the one the counter answered.
    mgmt_counted, mgmt_recorded = {}, {}
    try:
        _ec = (client.schema("commcalc").table("envelope_count")
               .select("closing_row_id,counted_amount,expected_amount,variance,status")
               .eq("org_id", org_id).limit(100000).execute().data) or []
        for c in _ec:
            if c.get("counted_amount") is None:
                continue
            k = _row_to_sd.get(str(c.get("closing_row_id")))
            if not k:
                continue
            mgmt_counted[k] = round(mgmt_counted.get(k, 0.0) + _f(c.get("counted_amount")), 2)
            m = mgmt_recorded.setdefault(k, {"expected": 0.0, "variance": 0.0, "rows": 0,
                                             "unscored_rows": 0})
            m["rows"] += 1
            m["expected"] = round(m["expected"] + _f(c.get("expected_amount")), 2)
            # A count written before the variance was stored carries None. It is NOT zeroed: that
            # would publish "it tied out" about a count nobody scored.
            if c.get("variance") is None:
                m["unscored_rows"] += 1
            else:
                m["variance"] = round(m["variance"] + _f(c.get("variance")), 2)
    except Exception as _e:
        print(f"WARN cash_recon_management envelope_count read failed: {_e}")

    # POS side 1 — X-report tenders (authoritative cash/card split), per day.
    # POS side 2 — bill payments per the processor feed (the mig-939 coverage resolution).
    # Leg B    — bill payments in the email-ingested sales transactions, tender-split (mig 944).
    # All via the SHARED helpers (also used by /pickups and /billpay-pickups) — one path each.
    pos_tenders = _pos_tenders_for_days(client, org_id, days)
    pos_billpay, billpay_source, _ckey = _pos_billpay_for_days(client, org_id, days)
    sales_billpay, sales_source, _skey = _sales_billpay_for_days(client, org_id, days)
    sales_present = (sales_source == "sales_tx")

    # THE 3-WAY RECON (owner directive 2026-09-02 #2): Leg A declared (DM-corrected) vs Leg B
    # sales-transactions vs Leg C processor/portal report, per (store, day) — ONE pure math
    # implementation (metric_recon.reconcile_billpay_three_way_days), joined back onto the rows.
    from app.modules.commcalc import metric_recon as _mr
    # RULE FIVE FILTERS (owner 2026-09-08: "it does not have our standard filters for employee,
    # store or market"). They select WHOLE STORE-DAYS — a recon row is a store-day, so narrowing
    # inside one would compare a partial declared figure against a full POS figure and invent a
    # variance. The rep filter therefore keeps the store-days that rep filed a closing on, with
    # every rep's money on them intact; the screen says so rather than leaving it to be assumed.
    # Resolution is the SHARED `_resolve_market_filter` every other closing surface uses.
    market_set = _resolve_market_filter(market, markets)
    store_set = _resolve_store_filter(stores)
    emp_set = _resolve_employee_filter(employees)

    _twA, _twB, _twC = {}, {}, {}
    _kept, _rep_options = [], set()
    for (code, dday), slot in sorted(decl.items()):
        if code == "?":
            continue
        meta = smeta.get(code, {})
        if ks is not None and not in_keyset(ks, code, meta.get("address")):
            continue
        _rep_options |= slot["_reps"]          # collected BEFORE the rep filter, so it never shrinks
        if store_set and code.upper() not in store_set:
            continue
        _mk = (meta.get("market") or "").strip()
        if market_set and _mk and _mk.casefold() not in market_set:
            continue
        if emp_set and not any(n.casefold() in emp_set for n in slot["_reps"]):
            continue
        _kept.append((code, dday, slot, meta))
        _twA[(code, dday)] = round(slot["epay_cash"] + slot["epay_credit"], 2)
        _sb_hit = sales_billpay.get((_skey(code) or code, dday)) if sales_billpay else None
        if _sb_hit is not None:
            _twB[(code, dday)] = _sb_hit
        _pc_hit = pos_billpay.get((_ckey(code) or code, dday)) if pos_billpay else None
        if _pc_hit is not None:
            _twC[(code, dday)] = _pc_hit
    # THE FEE POLICY IS DELIBERATELY NOT APPLIED TO LEG B HERE, and this is the excusal rather than
    # an oversight (owner ask 2026-10-03; the "find the siblings" rule). Leg B is the same POS
    # bill-pay question the declaration digest and the netting basis ask, and the same understated
    # basis would read as a spurious 'mismatch'. But this function's honest-gap semantics are
    # PER-RANGE booleans (`sales_present`): a store-day dropped from the map while the feed is
    # present becomes an honest 0.0, which is further from the truth than the understated figure.
    # Expressing "present but not trustworthy" needs a third per-store-day state inside a money
    # reconciliation, which the house surfaces for approval rather than slipping in beside this
    # change. Until then nothing here moves: the gate bites only on a declared 'yes', and no tenant
    # has declared one.
    _tw_rows, _tw_sum = _mr.reconcile_billpay_three_way_days(
        _twA, _twB, _twC, tolerance_amt=_f(tolerance),
        sales_present=sales_present, processor_present=bool(pos_billpay))
    _tw_by_key = {(r["store"], r["day"]): r for r in _tw_rows}

    out = []
    for (code, dday, slot, meta) in _kept:
        epay_declared = round(slot["epay_cash"] + slot["epay_credit"], 2)
        pos_bp = pos_billpay.get((_ckey(code) or code, dday)) if pos_billpay else None
        if pos_bp is None and pos_billpay:
            pos_bp = 0.0     # feed present but silent for this store-day — an honest zero
        if isinstance(pos_bp, dict):
            pos_bp = round(_f(pos_bp.get("amount")), 2)
        delta = (round(epay_declared - pos_bp, 2) if pos_bp is not None else None)
        pt = pos_tenders.get((code, dday))
        tw = _tw_by_key.get((code, dday)) or {}
        _ca = cash_actual.get((code, dday))
        _mc = mgmt_counted.get((code, dday))
        _dv = cash_day_variance.get((code, dday))
        _mr_rec = mgmt_recorded.get((code, dday))
        out.append({
            "store_code": code, "store_name": meta.get("address") or code,
            "market": meta.get("market"), "day": dday,
            "reps": sorted(slot["_reps"]),
            # The DM's own count at pickup and MANAGEMENT's later count, each None when nobody
            # recorded one. NEITHER VARIANCE IS COMPUTED HERE (§75): each envelope is scored against
            # ITS OWN expected figure by the home that owns that judgement — `pickup_actual`'s basis
            # gate for the DM's count, `envelope_count`'s stored record for management's. Scoring
            # either against `slot["cash"]`, the whole declared drawer, is the defect this replaced:
            # the bag does not hold the drawer once bill-pay cash is netted out of it.
            "cash_picked_actual": _ca,
            "cash_picked_expected": (_dv["expected"] if _dv else None),
            "cash_picked_variance": (_dv["variance"] if _dv else None),
            "cash_picked_status": (_dv["status"] if _dv else None),
            "cash_picked_reason": (_dv["reason"] if _dv else None),
            "cash_picked_comparable": (_dv["comparable"] if _dv else None),
            "mgmt_counted": _mc,
            "mgmt_expected": (_mr_rec["expected"] if _mr_rec else None),
            # None where no stored score exists for any of the day's counts — an honest absence, not
            # a zero, and not a fresh subtraction against a base the counter never used.
            "mgmt_variance": ((_mr_rec["variance"] if not _mr_rec["unscored_rows"] else None)
                              if _mr_rec else None),
            "billpay_picked_actual": billpay_actual.get((code, dday)),
            "cash_declared": slot["cash"], "credit_declared": slot["credit"],
            "epay_cash_declared": slot["epay_cash"], "epay_credit_declared": slot["epay_credit"],
            "cash_pickup": cash_picked.get((code, dday), 0.0),
            "billpay_pickup": billpay_picked.get((code, dday), 0.0),
            "pos_cash": (pt or {}).get("cash"), "pos_card": (pt or {}).get("card"),
            "pos_billpay": pos_bp,
            "billpay_delta": delta,
            "billpay_status": ("no_pos_data" if pos_bp is None
                              else ("ok" if abs(delta) <= abs(_f(tolerance)) else "mismatch")),
            # Leg B (sales transactions) + the 3-way verdict. None = feed absent for the range
            # (honest gap — never a fake zero, never a fake mismatch).
            "sales_billpay": tw.get("sales"),
            "sales_billpay_card": tw.get("sales_card"),
            "sales_billpay_cash": tw.get("sales_cash"),
            "sales_billpay_mixed": tw.get("sales_mixed"),
            "three_way_status": tw.get("status") or "declared_only",
            "delta_declared_sales": tw.get("delta_declared_sales"),
            "delta_sales_processor": tw.get("delta_sales_processor"),
        })
    out.sort(key=lambda r: (r["day"], str(r["store_name"] or "")))
    mismatches = sum(1 for r in out if r["billpay_status"] == "mismatch")
    _notes = []
    if not pos_billpay:
        _notes.append("No processor bill-payment feed resolved for this range — the POS bill-pay "
                      "column is empty and no mismatch is flagged (wire the feed via Metric Source "
                      "of Truth to activate the cross-check).")
    if not sales_present:
        _notes.append("No sales-transaction rows resolved for this range — the sales-side "
                      "bill-payment columns are empty and the 3-way recon runs on the legs that "
                      "are present (upload or route the sales transactions feed to activate it).")
    # SHORT / OVER, management side (owner 2026-09-08: "the cash short report should be generated
    # for Management cash short / over report"). Counted from the rows already on screen so the
    # report and the screen can never disagree; a store-day nobody counted is neither short nor
    # over, it is UNCOUNTED, and is reported as such rather than folded into either bucket.
    _mgmt_short = [r for r in out if r["mgmt_variance"] is not None
                   and r["mgmt_variance"] < -abs(_f(tolerance))]
    _mgmt_over = [r for r in out if r["mgmt_variance"] is not None
                  and r["mgmt_variance"] > abs(_f(tolerance))]
    _dm_short = [r for r in out if r["cash_picked_variance"] is not None
                 and r["cash_picked_variance"] < -abs(_f(tolerance))]
    _dm_over = [r for r in out if r["cash_picked_variance"] is not None
                and r["cash_picked_variance"] > abs(_f(tolerance))]
    # A REFUSED DAY IS REPORTED, NOT ABSENT (§75). Both buckets above already skip a None variance,
    # so a basis-refused store-day would otherwise vanish from this summary and read as "nothing to
    # see" — the same silence #439's `pickup_not_comparable_rows` exists to break. It is counted, and
    # NEVER added to either amount: there is no defensible dollar to add.
    _dm_nc = [r for r in out if r["cash_picked_comparable"] is False]
    _mgmt_unscored = [r for r in out if r["mgmt_counted"] is not None
                      and r["mgmt_variance"] is None]
    _totals = {"cash_declared": round(sum(r["cash_declared"] for r in out), 2),
                       "credit_declared": round(sum(r["credit_declared"] for r in out), 2),
                       "epay_declared": round(sum(r["epay_cash_declared"] + r["epay_credit_declared"] for r in out), 2),
                       "cash_pickup": round(sum(r["cash_pickup"] for r in out), 2),
                       "billpay_pickup": round(sum(r["billpay_pickup"] for r in out), 2),
                       "pos_billpay": round(sum(r["pos_billpay"] or 0.0 for r in out), 2),
                       "sales_billpay": (round(sum(r["sales_billpay"] or 0.0 for r in out), 2)
                                         if sales_present else None),
                       "sales_billpay_card": (round(sum(r["sales_billpay_card"] or 0.0 for r in out), 2)
                                              if sales_present else None),
                       # Management's own count (envelope_count, mig 936) and the DM's count at
                       # pickup (actual_picked_amount, mig 949), each summed over the store-days
                       # where one was actually recorded.
                       "mgmt_counted": round(sum(r["mgmt_counted"] or 0.0 for r in out), 2),
                       "mgmt_counted_days": sum(1 for r in out if r["mgmt_counted"] is not None),
                       "mgmt_uncounted_days": sum(1 for r in out if r["mgmt_counted"] is None),
                       "mgmt_short_days": len(_mgmt_short),
                       "mgmt_over_days": len(_mgmt_over),
                       "mgmt_short_amount": round(sum(r["mgmt_variance"] for r in _mgmt_short), 2),
                       "mgmt_over_amount": round(sum(r["mgmt_variance"] for r in _mgmt_over), 2),
                       "cash_picked_actual": round(sum(r["cash_picked_actual"] or 0.0 for r in out), 2),
                       "dm_short_days": len(_dm_short),
                       "dm_over_days": len(_dm_over),
                       "dm_short_amount": round(sum(r["cash_picked_variance"] for r in _dm_short), 2),
                       "dm_over_amount": round(sum(r["cash_picked_variance"] for r in _dm_over), 2),
                       "dm_not_comparable_days": len(_dm_nc),
                       "mgmt_unscored_days": len(_mgmt_unscored),
                       "mismatched_store_days": mismatches,
                       "three_way_mismatched": sum(1 for r in out
                                                   if r["three_way_status"] == "mismatch")}
    # EVERY TILE NAMES THE STORE-DAYS BEHIND IT (§CORE-17, owner ask 2026-10-24). The declaration is
    # `closing/cash_recon_drilldown.catalogue`; the fold, the tie-out and the provenance roll-up are
    # `core/report_drilldown.tiles`. NOTHING IS RECOMPUTED: the panels are built from `out` and
    # `_totals` — the very rows and totals this response serves — so a tile and its drill-down cannot
    # disagree, and if the declaration is wrong the tie-out says so on screen rather than silently.
    # The two feed legs' tables are DEREFERENCED from the lineage registry, never named here.
    _drills = _cash_recon_drilldown.drilldowns(
        out, _totals, _f(tolerance),
        processor_table=_lineage.billpay_processor_feed(billpay_source),
        sales_table=(_lineage.LIVE_SALES_FEED if sales_present else None))
    return {"start": start, "end": end, "rows": out, "billpay_source": billpay_source,
            "tender_basis": tender_basis_info(client, org_id),
            "sales_source": sales_source,
            "tolerance": _f(tolerance),
            "rep_options": sorted(_rep_options),
            "filters": {"market": market or markets or None,
                        "stores": sorted(store_set) if store_set else None,
                        "employees": sorted(emp_set) if emp_set else None},
            "totals": _totals,
            "drilldown": _drills,
            "three_way": _tw_sum,
            "note": (" ".join(_notes) or None)}


# ── Deposit accountability board (owner directive 2026-09-02, mig 943) ──────────────────────────
def _accountability_pickup_rows(client, org_id, start, end):
    """Both pickup tables' rows for the range, kind-tagged ('cash' | 'billpay'), read
    defensively (pre-943 schema: mgmt_confirmed columns simply absent → every handed row reads
    unconfirmed — the board degrades to 'never green until migrated', fail-closed)."""
    rows = []
    for table, kind in (("cash_pickup", "cash"), ("billpay_pickup", "billpay")):
        try:
            prs = (client.schema("commcalc").table(table).select("*").eq("org_id", org_id)
                   .gte("close_date", start).lte("close_date", end)
                   .limit(100000).execute().data) or []
        except Exception:
            prs = []
        for p in prs:
            p["kind"] = kind
            rows.append(p)
    return rows


def _envelope_parts_key(store_code, close_date, employee_name):
    """ONE key for "which envelope is this" across the pickup list and the accountability board.
    Case-folded, because store codes are compared without case-folding elsewhere in this schema and
    a second spelling has already made a phantom store here once."""
    return (str(store_code or "").strip().casefold(),
            str(close_date or "")[:10],
            str(employee_name or "").strip().casefold())


@router.get("/deposit-accountability")
def deposit_accountability_board(date: str = "", start: str = "", end: str = "",
                                 stores: str = "", markets: str = "", market: str = "",
                                 employees: str = "",
                                 authorization: str = Header(default=""), org_id: str = ORG_ID):
    """The deposit-accountability board (owner directive 2026-09-02): per (store, day), every
    picked-up envelope's disposition state — deposited (slip on file / MISSING SLIP), handed to
    management (confirmed / awaiting confirmation), or no disposition yet — and the day's GREEN
    flag: green ⇔ every picked-up envelope is accounted for (deposited-with-slip, or
    handed-AND-management-confirmed). The approval-workflow mirror (§14 precedent — pending →
    approved with actor + timestamp): the handed checkbox is the mig-089 'handed_to_mgmt'
    disposition; the confirm checkbox is mig-943 mgmt_confirmed(+by/at).

    VIEWING is keyset-scoped like every closing report (a DM sees their own span — they record
    the pickups); the CONFIRM ACTION (POST /deposit-mgmt-confirm) is management-gated. The
    payload carries `can_confirm` so the UI renders the confirm checkbox read-only for
    non-management. Pure state math: closing/deposit_accountability.day_accountability
    (proof harness_deposit_accountability.py).

    THE STANDARD FILTERS (owner 2026-10-10: *"Need filter standard in deposit accountability
    section"*). The board shipped with a date range and nothing else, so on a screen whose own
    header carries market and store pickers the accountability section below ignored both — the
    one surface in this module that could not answer "this market" or "this store". It now takes
    `markets` / `stores` / `employees` through the SAME three resolvers every other closing
    endpoint dereferences (`harness_closing_filter_contract.py` fails the build on an endpoint
    that accepts a standard filter and does not apply it, or that rebuilds one inline). `market=`
    is kept as the singular alias `/accountability-chain` already takes, so no existing link
    breaks.

    EMPLOYEES FILTER THE PICKUP ROWS, NOT THE OUTPUT, and that is deliberate: a day row's totals
    are a fold over its envelopes, so narrowing to one rep AFTER the fold would show that rep's
    name beside somebody else's money. Filtering the raw rows first means every total, the GREEN
    rule, the by-DM shortage report and the summary all describe exactly the envelopes on screen,
    by construction. Market and store are day-grain facts and are applied to the rows, beside the
    keyset, exactly as `/accountability-chain` applies them."""
    from . import billpay_pickup as _bp
    from . import deposit_accountability as _da
    require_org(org_id)
    client = sb()
    if date:
        start = end = date
    if not (start and end):
        raise HTTPException(400, "date, or start+end, required (YYYY-MM-DD)")
    start, end = _date(start), _date(end)
    if not (start and end):
        raise HTTPException(400, "valid dates required (YYYY-MM-DD)")
    if start > end:
        start, end = end, start
    from datetime import date as _d
    if (_d.fromisoformat(end) - _d.fromisoformat(start)).days > 62:
        raise HTTPException(400, "range too large — 62 days max")

    from app.modules.storeops.router import scope_keyset, in_keyset
    ks = scope_keyset(authorization, org_id)
    smeta_rows = _overlay_canonical_market(client, org_id,
                 (client.schema("storeops").table("stores").select("store_code,address,market")
                  .eq("org_id", org_id).execute().data) or [])
    smeta = {s.get("store_code"): s for s in smeta_rows if s.get("store_code")}

    # The THREE STANDARD FILTERS, each through its ONE resolver (never rebuilt inline).
    store_set = _resolve_store_filter(stores)
    market_set = _resolve_market_filter(market, markets)
    employee_set = _resolve_employee_filter(employees)

    prows = _accountability_pickup_rows(client, org_id, start, end)
    if employee_set:
        prows = [p for p in prows
                 if (str((p or {}).get("employee_name") or "").strip().casefold()) in employee_set]
    # ── WHERE AN EXPECTED FIGURE COMES FROM (owner report 2026-12-09) ──────────────────────────
    # Owner, on B-559 / 2026-11-09: *"the system should show where the discrepancy is coming from
    # not just 79.63 short , the details of cash should be listed below where it is store cash or
    # epay cash"*.
    #
    # The parts of an envelope's expected figure — the whole drawer, the bill-pay cash netted out
    # and on which basis, the store cash left to collect — are derived in exactly ONE place: the
    # pickup list, which resolves the closing's declared total (`envelope_report`), nets the
    # approved expenses and withdrawals (`envelope`), fetches the POS bill-pay figure and applies
    # `billpay_netting.net_store_day`. Re-deriving that chain here would be the sibling derivation
    # the index rules forbid, and the two screens would then be free to disagree about one
    # envelope — which is the very complaint. So this board CALLS that derivation and carries its
    # parts onto the pickup rows; `deposit_accountability.expected_breakdown` only folds them.
    #
    # FAILS SOFT: if that call cannot answer, every envelope's parts are absent and the board
    # renders exactly as it did before — a traceability panel must never take the board down.
    _parts_by_env = {}
    try:
        _pu_payload = closing_pickups(
            start=start, end=end, market=(markets or market or None),
            stores=stores, employees=employees, authorization=authorization, org_id=org_id)
        for _e in (_pu_payload or {}).get("envelopes", []) or []:
            _parts_by_env[_envelope_parts_key(_e.get("store_code"), _e.get("close_date"),
                                              _e.get("employee_name"))] = {
                # Named for what each figure IS, not for the key it arrives under.
                "total_cash": _e.get("cash_gross"),
                "billpay_cash": _e.get("cash_billpay_used"),
                "billpay_basis": _e.get("cash_sales_basis"),
                "store_cash": _e.get("cash_sales"),
                "envelope_expected": _e.get("cash"),
                "note": _e.get("billpay_note"),
                "pos_gap": _e.get("billpay_pos_gap"),
                "pos_gap_phrase": _e.get("billpay_pos_gap_phrase"),
                "pos_cash": _e.get("pos_cash"),
                "pos_status": _e.get("pos_status"),
            }
    except Exception as _e_parts:
        print(f"WARN deposit-accountability expected parts unavailable: {_e_parts}")
    for _p in prows:
        _k = _envelope_parts_key((_p or {}).get("store_code"), (_p or {}).get("close_date"),
                                 (_p or {}).get("employee_name"))
        if _k in _parts_by_env:
            _p["expected_parts"] = _parts_by_env[_k]
    rows, summary = _da.day_accountability(prows)
    out = []
    for r in rows:
        meta = smeta.get(r["store_code"], {})
        if ks is not None and not in_keyset(ks, r["store_code"], meta.get("address")):
            continue
        if store_set and (r["store_code"] or "").upper() not in store_set:
            continue
        if market_set:
            _mk = (meta.get("market") or "").strip()
            if _mk and _mk.casefold() not in market_set:
                continue
        r["store_name"] = meta.get("address") or r["store_code"]
        r["market"] = meta.get("market")
        for env in r["envelopes"]:
            env["deposit_slip_url"] = (_signed_envelope(env.get("deposit_slip_path"))
                                       if env.get("deposit_slip_path") else None)
            env.pop("deposit_slip_path", None)
        out.append(r)
    # summary over the VISIBLE rows only (keyset consistency — never leak span-external counts)
    summary = {
        "store_days": len(out),
        "green_days": sum(1 for r in out if r["green"]),
        "missing_slip_days": sum(1 for r in out if r["missing_slip_rows"]),
        "awaiting_confirm_days": sum(1 for r in out if r["unconfirmed_rows"]),
        "undisposed_days": sum(1 for r in out if r["undisposed_rows"]),
        "picked_total": round(sum(r["picked_total"] for r in out), 2),
        "deposited_total": round(sum(r["deposited_total"] for r in out), 2),
        "handed_total": round(sum(r["handed_total"] for r in out), 2),
        # THE RECORDED SIDE of those two doors (owner report 2026-12-08), folded with the module's
        # own helper rather than re-summed here — one definition, visible rows only, and None over
        # a range where nobody recorded a figure.
        "deposited_collected_total": _da.sum_collected_total(out, "deposited_collected"),
        "handed_collected_total": _da.sum_collected_total(out, "handed_collected"),
        # mig 949 — short-pickup visibility (actual < declared at pickup time), visible rows only
        "short_pickup_days": sum(1 for r in out if r.get("pickup_short_rows")),
    }
    # CASH SHORT BY DM (owner 2026-09-08: "if the cash is short then it should generate a cash short
    # report by DM"). Folded from `out` — the rows already filtered by this caller's keyset — so the
    # by-DM totals and the board can never disagree, and no store outside the viewer's span can leak
    # in through a shortage line. Short/over is NOT re-derived: it arrives on each envelope from
    # pickup_actual.row_variance (the envelope_report count_fields truth table). Uncounted envelopes
    # are reported as uncounted, never as short.
    dm_rows, dm_summary = _da.dm_shortage_rows(out)
    # HAS THIS FIGURE BEEN CORRECTED (owner 2026-10-10, mig 1071)? Attached to the envelope the
    # correction is about, so the board can show "was $250, changed by X" beside the number rather
    # than presenting the latest edit as if it were the only thing ever entered. ONE read for the
    # whole board, keyed on the pickup row id the envelopes already carry (no second walk of the
    # pickup tables). Degrades to no history on an un-migrated database — the counts still render.
    _revs_by_row, _history_available = {}, True
    try:
        _rev_rows = (client.schema("commcalc").table(_count_revision.REVISION_TABLE).select("*")
                     .eq("org_id", org_id).gte("close_date", start).lte("close_date", end)
                     .limit(_SUBMISSIONS_MAX_ROWS).execute().data) or []
        _revs_by_row = _count_revision.history_by_subject(_rev_rows)
    except Exception as _e:
        _history_available = False
        print(f"INFO cash_count_revision unavailable (run migration 1071?): {str(_e)[:160]}")
    # The basis a pickup written NOW would use — read ONCE for the board, so `pickup_basis_label`
    # can also say when a stored row answers a question the screen no longer asks.
    _basis_now = pickup_amount_basis(client, org_id)
    _visible_revs = []
    for r in out:
        for env in r["envelopes"]:
            _h = _revs_by_row.get(str(env.get("pickup_row_id") or "")) or []
            env["corrections"] = len(_h)
            # The sentences, built by the pure module so the screen words nothing itself.
            env["correction_history"] = [_count_revision.describe(x, money=_usd) for x in _h]
            _visible_revs.extend(_h)
            # WHICH CASH the expected figure counted, in the words the pickup screen already uses
            # (owner question 2026-10-10: "declared on envelope is 552 but written on envelope
            # 671"). The $552.50 was never DECLARED by anybody — it is the drawer less the POS
            # bill-payment cash — so the board states the basis beside the figure instead of
            # calling it a declaration. ONE home for the words (`pickup_basis_label`), dereferenced
            # here; the screen spells no basis of its own.
            _bl = pickup_basis_label(env.get("pickup_amount_basis"), _basis_now)
            env["amount_basis_label"] = _bl["label"]
            env["amount_basis_recorded"] = _bl["recorded"]
    return {"start": start, "end": end, "rows": out, "summary": summary,
            "by_dm": dm_rows, "dm_summary": dm_summary,
            # Corrections across the VISIBLE rows only (keyset consistency, like `summary` above).
            # `amount_moved` is the sum of ABSOLUTE deltas: +$200 then -$200 is two figures changed,
            # not nothing happening.
            "corrections": _count_revision.correction_count(_visible_revs),
            "history_available": _history_available,
            # What was actually applied, so the section can state its own filters rather than the
            # page's — a filter the viewer cannot see is a filter they will mis-read.
            "filters": {"stores": sorted(store_set) if store_set else [],
                        "markets": sorted(market_set) if market_set else [],
                        "employees": sorted(employee_set) if employee_set else []},
            "can_confirm": _bp.can_see_cash_recon(authorization or "", org_id, client)}


@router.get("/accountability-chain")
def accountability_chain(date: str = "", start: str = "", end: str = "", stores: str = "",
                         market: str = "", markets: str = "", employees: str = "",
                         stuck: str = "", pickup: str = "", closing: str = "",
                         authorization: str = Header(default=""), org_id: str = ORG_ID):
    """THE FIVE-STAGE ACCOUNTABILITY CHAIN over a date range (owner 2026-10-02): per (store, day),
    whether each of Daily Closing / DM verified / Cash pickup / Cash handover / Management review is
    done, WITH its date and WHO did it — plus `stuck_at`, the first stage that is not done.

    NO NEW DERIVATION. Every stage fact is read from the home that already records it, and the two
    middle stages come from `deposit_accountability.day_accountability`'s own day rows (the same
    function the green-day board runs) rather than a second walk of the pickup tables. The SPINE is
    `expected_store_codes × date_span` — the same "which stores were expected to file" rule the
    cash-pickup screen's `not_closed` straggler list uses — because a store that filed nothing has no
    row to key on and can only be reported against a list of stores that should have filed.

    WHO DID NOT CLOSE, AND WHOSE CASH IS STILL IN THE DRAWER (owner ask 2026-10-14): *"report which
    store did not submit closing and which store got store cash picked and another report which cash
    did not get [picked up] - these can be in one report with 2 filters added picked and not picked
    up - with all standard filters"*. Both are this report's existing grain, and neither is a new
    derivation:

      · `closing=submitted|not_submitted` reads the closing stage's state, which dereferences
        `unfinished_day.describe` — so "nobody submitted" stops covering for "a rep submitted and
        the close gate sent them back", which is a correction to chase, not a nag.
      · `pickup=picked|not_picked` reads `deposit_accountability.cash_pickup_state` over the
        store-day's DECLARED envelopes (`envelope_report.declared_total_cash`, netted by
        `envelope.net_row`, admitted by `envelope.is_collectable` — the same three one-homes the
        cash-pickup screen rides) joined to the pickup rows on (store, day, rep). A partly-collected
        store-day answers `not_picked`, because cash is still in that drawer.

    ALL THREE STANDARD FILTERS now, each through its ONE resolver. A rep filter narrows to the
    store-days that person actually worked and DROPS the empty-store spine, deliberately: "this store
    filed nothing" is a fact about a store, not about a person, and leaving the spine in would accuse
    a rep of not closing stores they were never in.

    Keyset-scoped like every closing report (a DM sees their own span). Pure math:
    `closing/deposit_accountability.stage_chain`; proof `backend/harness_accountability_chain.py`."""
    from . import deposit_accountability as _da
    from app.modules.storeops import org_chain
    from app.modules.storeops import router as _storeops_router
    require_org(org_id)
    client = sb()
    # The org's DECLARED tender axis, once per request — the required argument for "which of
    # this row's money is cash" (§29.15, owner report 2026-12-02).
    _chain_axis = _org_tender_axis(client, org_id)
    if date:
        start = end = date
    if not (start and end):
        raise HTTPException(400, "date, or start+end, required (YYYY-MM-DD)")
    start, end = _date(start), _date(end)
    if not (start and end):
        raise HTTPException(400, "valid dates required (YYYY-MM-DD)")
    if start > end:
        start, end = end, start
    days = _da.date_span(start, end)
    # The same 62-day bound the deposit-accountability board carries — this reads the SAME pickup
    # rows plus three cheap range reads, so there is no reason for a second, different cap.
    if len(days) > 62:
        raise HTTPException(400, "range too large — 62 days max")

    from app.modules.storeops.router import scope_keyset, in_keyset
    ks = scope_keyset(authorization, org_id)
    store_rows = _overlay_canonical_market(client, org_id,
                 (client.schema("storeops").table("stores")
                  .select("store_code,address,market,is_active")
                  .eq("org_id", org_id).execute().data) or [])
    smeta = {s.get("store_code"): s for s in store_rows if s.get("store_code")}
    # The THREE STANDARD FILTERS go through their ONE resolver each (the mig-? filter contract,
    # harness_closing_filter_contract: an endpoint that ACCEPTS a standard filter must APPLY it, and
    # must not rebuild the set inline — a hand-rolled set is how the spellings diverged in the first
    # place). Both return None for "no filter", which every `if store_set and ...` below reads as off.
    store_set = _resolve_store_filter(stores)
    market_set = _resolve_market_filter(market, markets)
    employee_set = _resolve_employee_filter(employees)
    expected = _da.expected_store_codes(
        store_rows, keyset_ok=(None if ks is None else (lambda c, a: in_keyset(ks, c, a))),
        store_set=store_set, market_set=market_set)
    # THE SPINE is every expected store × every day — which is what makes a store that filed nothing
    # visible at all. A REP filter drops it (see the docstring): with one applied the report answers
    # "which of this person's store-days are outstanding", and an empty store is not one of them.
    expected_keys = [] if employee_set else [(c, d) for d in days for c in expected]

    def _range(schema, table, cols):
        try:
            return (client.schema(schema).table(table).select(cols).eq("org_id", org_id)
                    .gte("close_date", start).lte("close_date", end)
                    .limit(100000).execute().data) or []
        except Exception as e:                       # a pre-migration column / absent table
            print(f"WARN accountability chain {table} unavailable: {e}")
            return []

    # THE MONEY COLUMNS need the drawer, so this read carries `envelope_report.CLOSING_SELECT` — the
    # one declaration of "which daily_closing columns the cash math needs" — rather than a hand-
    # written money column list, plus the two timestamps the closing stage already reported on.
    closings = _range("commcalc", "daily_closing",
                      envelope_report_mod.CLOSING_SELECT + ",submitted_at,created_at")
    vers = _range("commcalc", "daily_closing_verification", "store_code,close_date,verified,verified_by,verified_at,note")
    counts = _range("commcalc", "envelope_count", "store_code,close_date,counted_by,counted_at,status")
    # The submit trail, so a store-day the close gate sent back is not reported as "nobody submitted"
    # (index §29.12). A pre-mig-103 database without the table degrades to the old behaviour.
    # `refused` is the column `submit_refusal.is_real_try` reads — selecting the code without it
    # would make every turned-away submit read as a real try, which is the opposite of the fix.
    attempts = _range("commcalc", "closing_attempt",
                      "store_code,close_date,employee_name,attempt_no,created_at,refused,refusal_code")
    day_rows, _sum = _da.day_accountability(_accountability_pickup_rows(client, org_id, start, end))

    # A REP FILTER narrows the rows the stages are built from, so every cell on screen describes that
    # person's own work rather than their name sitting beside somebody else's money — the same
    # posture the deposit-accountability board applies to its envelopes.
    if employee_set:
        def _is_emp(r):
            return str((r or {}).get("employee_name") or "").strip().casefold() in employee_set
        closings = [r for r in closings if _is_emp(r)]
        attempts = [r for r in attempts if _is_emp(r)]

    # THE DECLARED ENVELOPES of each store-day — what the pickup verdict is measured against. Built
    # from the three one-homes the cash-pickup screen rides, never a fourth rule: the drawer
    # (`declared_total_cash`), what is left in it after approved expenses and withdrawals
    # (`net_row`), and whether that is an envelope at all (`is_collectable`).
    _exp_by_row, _ = _envelope.approved_expense_totals(client, org_id, date_from=start, date_to=end)
    _wd_by_row, _ = _envelope.withdrawal_totals(client, org_id, date_from=start, date_to=end)
    declared_envelopes = {}
    for r in closings:
        _cash = _envelope.net_row(envelope_report_mod.declared_total_cash(r, _chain_axis), r.get("id"),
                                  _exp_by_row, _wd_by_row)
        if not _envelope.is_collectable(r, _cash):
            continue
        _k = ((r.get("store_code") or "").strip() or "?", str(r.get("close_date") or "")[:10])
        declared_envelopes.setdefault(_k, []).append(
            {"employee_name": r.get("employee_name"), "cash": _cash})

    rows, summary = _da.stage_chain(expected_keys, closings, vers, day_rows, counts,
                                    attempt_rows=attempts,
                                    declared_envelopes=declared_envelopes)
    # KEYSET + FILTERS applied to the FINAL rows too: a store-day can enter the chain by carrying an
    # artefact even when it is not in `expected` (an inactive store that filed anyway), and such a row
    # must still obey the viewer's span and the screen's filters before it is shown.
    def _visible(r):
        code = r.get("store_code") or ""
        meta = smeta.get(code, {})
        if ks is not None and not in_keyset(ks, code, meta.get("address")):
            return False
        if store_set and code.upper() not in store_set:
            return False
        if market_set:
            mk = (meta.get("market") or "").strip()
            if mk and mk.casefold() not in market_set:
                return False
        return True
    rows = [r for r in rows if _visible(r)]
    _stuck = {x.strip().lower() for x in stuck.split(",") if x.strip()}
    if _stuck:
        rows = [r for r in rows if str(r.get("stuck_at") or "").lower() in _stuck]
    # THE OWNER'S TWO FILTERS. What each choice admits is declared in the pure module
    # (`PICKUP_FILTERS`), so this endpoint and the screen cannot disagree about what "not picked up"
    # means; an unknown choice is no filter at all, never an empty result.
    _pick_states = _da.pickup_filter_states(pickup)
    if _pick_states:
        rows = [r for r in rows if r.get("pickup_state") in _pick_states]
    _closing = str(closing or "").strip().lower()
    if _closing == "submitted":
        rows = [r for r in rows if r.get("closing_submitted")]
    elif _closing == "not_submitted":
        rows = [r for r in rows if not r.get("closing_submitted")]
    for r in rows:
        meta = smeta.get(r["store_code"], {})
        r["store_name"] = meta.get("address") or r["store_code"]
        r["market"] = meta.get("market")

    # WHO IS ACCOUNTABLE WHEN NOBODY CLOSED (owner 2026-10-02): *"it is showing who closed the store
    # and uploaded the report but it should also show who worked in the store that day in case they
    # didn't close, also it should show who is the DM assigned to that location"*. Both facts already
    # have ONE home each and neither is re-derived here:
    #
    #   · who WORKED  -> `_who_worked_display_by_store` (over `_who_worked_by_store`: clocked-in ∪
    #     B2B-sold, with the scheduled-roster fallback LABELLED as such, never presented as fact) —
    #     the same answer DM Verify and the cash-pickup screen show.
    #   · the DM      -> `storeops.org_chain.dm_by_store` (index §48.7) — the org-tree walk, which
    #     until now was written twice in storeops and per-store only; it is one function and answers
    #     in bulk, so this report costs ONE set of reads for the whole span instead of four per store.
    #
    # The who-worked signal is PER DATE by construction (its B2B leg reads one trans_date), so it is
    # resolved for at most _CHAIN_WORKED_MAX_DATES dates, MOST RECENT FIRST — the same capped-replay
    # posture `/closing/submissions` and `/closing/recon` already use. A date past the cap reports
    # `worked.resolved: false`, NEVER an empty list: "nobody worked" and "we did not look" are
    # different facts, and a report that renders the second as the first is how a store with no
    # closing looks blameless.
    try:
        _dm_chain = org_chain.dm_by_store(
            **_storeops_router.org_chain_inputs(org_id))
    except Exception as _de:
        print(f"WARN accountability chain DM map unavailable: {_de}")
        _dm_chain = {}
    _worked_dates = sorted({r["day"] for r in rows}, reverse=True)[:_CHAIN_WORKED_MAX_DATES]
    _worked_by_date = {}
    for _d in _worked_dates:
        try:
            _worked_by_date[_d] = _who_worked_display_by_store(client, org_id, _d)
        except Exception as _we:
            print(f"WARN accountability chain who-worked for {_d} unavailable: {_we}")
    for r in rows:
        _ch = _dm_chain.get(r["store_code"]) or {}
        # A store whose org tree is not wired reports NO DM rather than a guessed one, and says which
        # of the two it is, so "nobody is assigned" is never rendered as "we could not tell".
        r["dm"] = {"names": org_chain.dm_names(_ch),
                   "resolved": bool(_ch.get("district")),
                   "district": (_ch.get("district") or {}).get("name")}
        if r["day"] in _worked_by_date:
            _w = (_worked_by_date[r["day"]] or {}).get(r["store_code"]) or {}
            # `people` is ACTUAL workers only (punch and/or sale). A store where nobody clocked in
            # reports its roster guess as `scheduled_only`, never as `people` — "who worked" and
            # "who was expected" are two facts and this report shows them in two columns.
            r["worked"] = {"resolved": True, "people": _w.get("worked") or [],
                           "scheduled_only": _w.get("scheduled") or [],
                           "source": _w.get("source") or "none", "summary": _w.get("summary") or ""}
        else:
            r["worked"] = {"resolved": False, "people": [], "scheduled_only": [],
                           "source": None, "summary": ""}
    # WHO, AS A PERSON. Most of these columns hold a NAME already (verified_by 'Rana',
    # picked_up_by, handed_to); `envelope_count.counted_by` holds an actor UUID since §47 and the
    # legacy sentinel before it. core.actors is the ONE uid->person join (§47.2) and
    # `resolve_actor_names` leaves a non-UUID string exactly as it is, so a name is never mangled
    # and a UUID is never shown raw.
    try:
        from app.core import actors as _actors
        _uids = [b for r in rows for st in r["stages"] for b in (st.get("by") or [])]
        _uids += [b for r in rows for st in r["stages"] for b in (st.get("confirmed_by") or [])]
        _disp = _actors.resolve_actor_names(_uids, org_id, client=client)
        for r in rows:
            for st in r["stages"]:
                st["by"] = [_disp.get(b, b) for b in (st.get("by") or [])]
                if st.get("confirmed_by"):
                    st["confirmed_by"] = [_disp.get(b, b) for b in st["confirmed_by"]]
    except Exception as _ae:
        print(f"WARN accountability chain actor names unavailable: {_ae}")
    # Recomputed over the VISIBLE rows (keyset consistency — never a count the viewer cannot see).
    summary = _da.chain_summary(rows)
    # ── WHERE EVERY TILE'S FIGURE CAME FROM (§CORE-17) ───────────────────────────────────────────
    # The panels are tied against the SUMMARY BUILT ABOVE, flattened rather than re-folded, so a
    # tile and the rows behind it cannot be two different arithmetics. NO narrowing is needed on this
    # report: every filter it offers is a query parameter, so these rows ARE the rows on screen.
    #
    # The rows this report exists for name NO table: a store-day nobody filed anything for was read
    # out of nothing, and it is on the report because the roster expected the store to file. That is
    # served as a stated, countable untraceable origin rather than a guessed provenance — see
    # `closing/chain_drilldown.py`.
    _chain_drill = _chain_drilldown.drilldowns(rows, summary)
    return {"start": start, "end": end, "days": len(days), "rows": rows, "summary": summary,
            "drilldown": _chain_drill,
            # Which dates the who-worked signal was actually resolved for (see the cap above) — the
            # screen says so rather than letting an unresolved day read as an empty store.
            "worked_resolved_dates": sorted(_worked_by_date),
            "worked_dates_capped": len({r["day"] for r in rows}) > len(_worked_by_date),
            # The stage vocabulary, served from the pure module so the screen spells no stage key
            # and no stage label (the §47 basis-selector posture).
            "stages": _da.stage_catalog(),
            # The two filter vocabularies, served from the pure module so the screen spells neither
            # a state key nor a state label of its own (the §47 basis-selector posture).
            "pickup_states": [{"key": k, "label": _da.PICKUP_LABELS[k]} for k in _da.PICKUP_STATES],
            "pickup_filters": [{"key": k, "states": list(v)} for k, v in _da.PICKUP_FILTERS.items()],
            # What was actually applied, so the screen can state its own filters rather than assume.
            "filters": {"stores": sorted(store_set) if store_set else [],
                        "markets": sorted(market_set) if market_set else [],
                        "employees": sorted(employee_set) if employee_set else [],
                        "pickup": pickup or None, "closing": closing or None,
                        "spine": not bool(employee_set)},
            "stores_expected": len(expected)}


class MgmtConfirmIn(LaxModel):
    store_code: Any = None
    close_date: Any = None
    date: Any = None
    employee_name: Any = None
    kind: Any = None          # 'cash' | 'billpay' | None = both
    confirmed: Any = True
    confirmed_by: Any = None


@router.post("/deposit-mgmt-confirm")
def deposit_mgmt_confirm(payload: MgmtConfirmIn, org_id: str = ORG_ID,
                         authorization: str = Header(default="")):
    """Management confirms IN THE SYSTEM that handed-over cash was received (owner directive
    2026-09-02 — the approval-style second checkbox; mig 943). Body: {store_code, close_date,
    employee_name?, kind?('cash'|'billpay'), confirmed?(default true), confirmed_by?}. Without
    employee_name/kind it confirms EVERY handed-to-management envelope of that store-day (the
    per-date checkbox semantics); confirmed:false revokes a confirmation (the approvals 'reset'
    mirror — recorded the same way, actor + timestamp cleared). Only rows whose disposition is
    'handed_to_mgmt' are ever touched: a deposited envelope is accounted by its slip, not by a
    confirmation. GATE: closing/billpay_pickup.can_see_cash_recon — market manager and above,
    the same fail-closed mig-434 posture as the cash-recon screen (DMs record pickups and
    dispositions exactly as today; confirming receipt is a management act)."""
    from . import billpay_pickup as _bp
    require_org(org_id)
    client = sb()
    if not _bp.can_see_cash_recon(authorization or "", org_id, client):
        raise HTTPException(403, "Confirming receipt of handed-over cash is restricted to market "
                                 "managers and above (owner directive 2026-09-02); an admin can "
                                 "widen the cash-recon visible roles in the company settings if "
                                 "your role should have access.")
    store = (payload.store_code or "").strip()
    cdate = _date(payload.close_date or payload.date)
    if not (store and cdate):
        raise HTTPException(400, "store_code and close_date required")
    kind = (payload.kind or "").strip().lower()
    if kind and kind not in ("cash", "billpay"):
        raise HTTPException(400, "kind must be 'cash' or 'billpay' (or omitted for both)")
    confirmed = bool(payload.confirmed) if payload.confirmed is not None else True
    upd = ({"mgmt_confirmed": True,
            "mgmt_confirmed_by": _acting.audited_actor_label(server_label="management",
                                                             claimed=payload.confirmed_by),
            "mgmt_confirmed_at": _now()}
           if confirmed else
           {"mgmt_confirmed": False, "mgmt_confirmed_by": None, "mgmt_confirmed_at": None})
    tables = {"cash": ["cash_pickup"], "billpay": ["billpay_pickup"]}.get(
        kind, ["cash_pickup", "billpay_pickup"])
    updated = 0
    for table in tables:
        try:
            q = (client.schema("commcalc").table(table).update(upd)
                 .eq("org_id", org_id).eq("close_date", cdate).eq("store_code", store)
                 .eq("disposition", "handed_to_mgmt"))
            if (payload.employee_name or "").strip():
                q = q.eq("employee_name", payload.employee_name.strip())
            res = q.execute()
            updated += len(res.data or [])
        except Exception as e:
            # pre-943 schema is the one expected failure — say so instead of a bare 500
            raise HTTPException(500, f"could not record confirmation on {table} "
                                     f"(is migration 943 applied?): {str(e)[:200]}")
    return {"ok": True, "confirmed": confirmed, "updated": updated,
            "note": (None if updated else
                     "No handed-to-management envelopes found for that store/day — nothing to "
                     "confirm (a deposited envelope is accounted by its slip, not a confirmation).")}


# ── Google service-account auto-import of the closing responses sheet ───────────────────────
_CLOSING_CFG_DEFAULTS = {"frequency": "daily", "day_of_week": 1, "day_of_month": 1, "hour": 22,
                         "timezone": "America/New_York", "enabled": False, "tab": ""}


def _closing_cfg(client, org_id: str) -> dict:
    rows = (client.schema("commcalc").table("closing_sweep_config").select("*")
            .eq("org_id", org_id).execute().data) or []
    return rows[0] if rows else {}


def _closing_public_cfg(cfg: dict) -> dict:
    cfg = cfg or {}
    return {
        "sheet_id": cfg.get("sheet_id") or "", "tab": cfg.get("tab") or "",
        "enabled": bool(cfg.get("enabled")), "frequency": cfg.get("frequency") or "daily",
        "day_of_week": cfg.get("day_of_week"), "day_of_month": cfg.get("day_of_month"),
        "hour": cfg.get("hour"), "timezone": cfg.get("timezone") or "America/New_York",
        "next_run_at": cfg.get("next_run_at"), "last_run_at": cfg.get("last_run_at"),
        "last_status": cfg.get("last_status"), "last_detail": cfg.get("last_detail"),
        # the SA key lives in a server env var, never the DB — surface only whether it's set + its email
        "service_account_email": gsheet.sa_email(),
        "service_account_configured": gsheet.sa_info() is not None,
    }


def _next_run(frequency, dow, dom, hour, tzname) -> str:
    tz = ZoneInfo(tzname or "America/New_York")
    now = datetime.now(tz)
    hour = int(hour if hour is not None else 22)
    cand = now.replace(hour=hour, minute=0, second=0, microsecond=0)
    freq = (frequency or "daily").lower()
    if freq == "weekly":
        dow = int(dow if dow is not None else 1)
        cand += timedelta(days=(dow - cand.weekday()) % 7)
        if cand <= now:
            cand += timedelta(days=7)
    elif freq == "monthly":
        import calendar
        dom = int(dom if dom is not None else 1)
        def at(yy, mm):
            d = min(dom, calendar.monthrange(yy, mm)[1])
            return now.replace(year=yy, month=mm, day=d, hour=hour, minute=0, second=0, microsecond=0)
        cand = at(now.year, now.month)
        if cand <= now:
            ny, nm = (now.year + 1, 1) if now.month == 12 else (now.year, now.month + 1)
            cand = at(ny, nm)
    else:  # daily
        if cand <= now:
            cand += timedelta(days=1)
    return cand.astimezone(timezone.utc).isoformat()


def _closing_sweep_status(client, org_id, status, detail, mark_run=False):
    body = {"org_id": org_id, "last_status": status, "last_detail": (detail or "")[:500], "updated_at": _now()}
    if mark_run:
        body["last_run_at"] = _now()
    try:
        client.schema("commcalc").table("closing_sweep_config").upsert(body, on_conflict="org_id").execute()
    except Exception:
        pass


def _do_closing_sweep(org_id: str):
    client = sb()
    # DECLARE THE RUN BEFORE DOING IT (owner report 2026-10-06, index §6q). Until now this sweep only
    # ever wrote a TERMINAL status, so "a run is in flight" was a fact no reader could obtain: the
    # Imports page cleared its own busy flag the moment the POST returned and then read a status row
    # describing the PREVIOUS run. `last_run_at` is deliberately NOT stamped here — it means "when a
    # run last finished", and moving it on start would make a running sweep look complete.
    _closing_sweep_status(client, org_id, "running", "Sweep started.")
    try:
        cfg = _closing_cfg(client, org_id)
        sheet_id = (cfg.get("sheet_id") or "").strip()
        if not sheet_id:
            _closing_sweep_status(client, org_id, "error", "No Google sheet id configured.", mark_run=True)
            return
        values, tab = gsheet.fetch_values(sheet_id, cfg.get("tab"))
        if not values or len(values) < 2:
            _closing_sweep_status(client, org_id, "error",
                                  "Sheet empty or unreadable — is it shared with the service account?", mark_run=True)
            return
        header = [str(h) for h in values[0]]
        body = [list(r) + [""] * (len(header) - len(r)) for r in values[1:]]
        df = pd.DataFrame(body, columns=header).astype(str)
        res = _ingest_dataframe(client, org_id, df)
        detail = f"OK — {res['rows_saved']} rows across {len(res['dates'])} day(s) from tab '{tab}'"
        if res["unresolved_stores"]:
            detail += f"; {res['unresolved_stores']} rows had an unrecognized SFID"
        _closing_sweep_status(client, org_id, "ok", detail, mark_run=True)
    except HTTPException as he:
        _closing_sweep_status(client, org_id, "error", str(he.detail), mark_run=True)
    except Exception as e:
        _closing_sweep_status(client, org_id, "error", f"Sweep failed: {e}", mark_run=True)


@router.get("/sweep/config")
def closing_sweep_get_config(org_id: str = ORG_ID):
    return _closing_public_cfg(_closing_cfg(sb(), org_id))


class ClosingSweepPutConfigIn(LaxModel):
    sheet_id: Any = None
    tab: Any = None
    enabled: Any = None
    frequency: Any = None
    day_of_week: Any = None
    day_of_month: Any = None
    hour: Any = None
    timezone: Any = None


@router.put("/sweep/config")
def closing_sweep_put_config(body: ClosingSweepPutConfigIn, org_id: str = ORG_ID, authorization: str = Header(default="")):
    """Gated to the 'closing' settings area (2026-07-26 settings audit — /closing/imports is already
    nav-restricted to company-wide scope; the backend had no matching check)."""
    client = sb()
    if not _can_edit_closing_setting(_caller_perms(client, authorization)):
        raise HTTPException(403, "Editing the auto-import schedule is permission-restricted.")
    cur = _closing_cfg(client, org_id) or {}
    row = {"org_id": org_id}
    for k in ("sheet_id", "tab", "enabled", "frequency", "day_of_week", "day_of_month", "hour", "timezone"):
        if k in body.model_fields_set and getattr(body, k) is not None:
            row[k] = getattr(body, k)
    merged = {**_CLOSING_CFG_DEFAULTS, **cur, **row}
    row["next_run_at"] = _next_run(merged.get("frequency"), merged.get("day_of_week"),
                                   merged.get("day_of_month"), merged.get("hour"), merged.get("timezone"))
    row["updated_at"] = _now()
    client.schema("commcalc").table("closing_sweep_config").upsert(row, on_conflict="org_id").execute()
    return _closing_public_cfg(_closing_cfg(client, org_id))


@router.post("/sweep/run-now")
def closing_sweep_run_now(background_tasks: BackgroundTasks, org_id: str = ORG_ID):
    cfg = _closing_cfg(sb(), org_id)
    if not (cfg.get("sheet_id") or "").strip():
        raise HTTPException(400, "Set the Google sheet id first.")
    if gsheet.sa_info() is None:
        raise HTTPException(400, "The Google service-account key is not installed on the server yet — contact support.")
    background_tasks.add_task(_do_closing_sweep, org_id)
    return {"status": "started"}


@router.post("/sweep/run-due")
def closing_sweep_run_due(background_tasks: BackgroundTasks, x_notify_secret: str = Header(default="")):
    """pg_cron entrypoint — run every enabled config whose next_run_at has passed."""
    if not verify_notify_secret(x_notify_secret):
        raise HTTPException(403, "forbidden")
    client = sb()
    now_iso = _now()
    due = (client.schema("commcalc").table("closing_sweep_config").select("*")
           .eq("enabled", True).lte("next_run_at", now_iso).execute().data) or []
    for cfg in due:
        oid = cfg.get("org_id") or ORG_ID
        nxt = _next_run(cfg.get("frequency"), cfg.get("day_of_week"), cfg.get("day_of_month"),
                        cfg.get("hour"), cfg.get("timezone"))
        client.schema("commcalc").table("closing_sweep_config").update({"next_run_at": nxt}).eq("org_id", oid).execute()
        background_tasks.add_task(_do_closing_sweep, oid)
    return {"triggered": len(due)}


# ── Closing readiness (self-diagnostic — 2026-07-16 luxelink audit) ───────────────────────
def _rc_count(client, schema, table, org_id):
    """Row count for (schema.table, org_id). None = table/migration unreachable (unknown, NOT zero —
    a readiness check must never cry wolf over an unrun migration in some environment)."""
    try:
        r = (client.schema(schema).table(table).select("org_id", count="exact")
             .eq("org_id", org_id).limit(1).execute())
        return r.count or 0
    except Exception:
        return None


@router.get("/readiness")
def closing_readiness(org_id: str = ORG_ID):
    """Self-diagnostic: 'is Daily Closing actually wired for this tenant', surfaced explicitly instead
    of the module quietly degrading to empty/pending everywhere (the pattern behind the 2026-07-16
    "not wired properly on the luxelink side" report — every one of those gaps was a real config/data
    hole this module already degrades around SAFELY, but silently). Universal: the exact same checks run
    for every tenant, house included — Boost simply passes all of them today, so this endpoint changes
    NOTHING about how closing/recon behave, it only makes the existing degrade states visible. Read-only,
    no gate/money-math touched."""
    require_org(org_id)
    client = sb()
    _pos = _pos_term(client, org_id)   # the tenant's POS name in copy (report_labels.pos_term)
    issues = []

    module_on = True
    try:
        from app.modules.core.entitlements import module_enabled
        module_on = module_enabled(org_id, "closing", client)
    except Exception:
        pass
    if not module_on:
        issues.append({"code": "module_disabled", "severity": "critical",
                       "message": "Daily Closing is not enabled for this tenant's billing plan — enable "
                                  "it under Admin \u2192 Billing / Modules."})

    # NOTE: every "is this a real gap" check below fires ONLY on a CONFIRMED count of 0 (never on
    # None = the table/migration was unreachable) \u2014 an unrun migration in some environment must
    # never be misreported as "no stores" / "no sales" for a tenant that's actually fine.
    sm_n = _rc_count(client, "commcalc", "store_mapping", org_id)
    so_n = _rc_count(client, "storeops", "stores", org_id)
    if sm_n == 0 and so_n == 0:
        issues.append({"code": "no_stores", "severity": "critical",
                       "message": "No stores found in StoreOps or Store Mapping \u2014 create "
                                  "stores under StoreOps \u2192 Admin \u2192 Stores first; nothing else "
                                  "in Daily Closing can resolve a store until this exists."})
    elif sm_n == 0 and (so_n or 0) > 0:
        issues.append({"code": "no_store_mapping", "severity": "warning",
                       "message": f"{so_n} store(s) in StoreOps but none yet mirrored into "
                                  "Store Mapping (what the sales/X-report recon resolves stores "
                                  "against) \u2014 this self-heals the next time each store is saved in "
                                  "StoreOps Admin; re-save a store if this persists."})

    raw_n = _rc_count(client, "commcalc", "raw_sales", org_id)
    feed_n = _rc_count(client, "commcalc", "daily_sales_feed", org_id)
    if raw_n == 0 and feed_n == 0:
        issues.append({"code": "no_sales_source", "severity": "critical",
                       "message": f"No {_pos} sales data has ever landed (monthly sales upload or daily sales feed) \u2014 "
                                  "money/count recon and the \u2018who worked\u2019 check will stay "
                                  "recon-pending for every day. Check the daily email-import mapping (a "
                                  "*Sales* \u2192 sales rule on this tenant's mailbox under Email Imports) "
                                  "or upload a Sales Transaction Details file."})

    xr_n = _rc_count(client, "commcalc", "pos_tender_summary", org_id)
    if xr_n == 0:
        issues.append({"code": "no_xreport_ever", "severity": "warning",
                       "message": "No POS X-report has ever been imported \u2014 cash & credit recon will "
                                  "stay \u2018pending\u2019 (never falsely flagged/blocked, but never "
                                  "verified either). Check (1) the mailbox has an *X-Report* \u2192 "
                                  f"x_report rule under Email Imports and (2) {_pos} is actually scheduled "
                                  "to email an X-Report for this tenant (a separate subscription from the "
                                  "mailbox rule)."})

    dc_n = _rc_count(client, "commcalc", "daily_closing", org_id)
    if dc_n == 0:
        issues.append({"code": "no_closings_yet", "severity": "info",
                       "message": "No daily closings yet \u2014 reps haven't submitted one on "
                                  "Daily Closing, and/or the Google-sheet auto-import (Closing \u2192 "
                                  "Auto-Import) isn't configured for this tenant yet."})

    from . import tender_config, count_config
    try:
        _tdefs, _tmaps = tender_config.load_tender_config(client, org_id)
    except Exception:
        _tdefs = []
    try:
        _cdefs = count_config.load_count_config(client, org_id)
    except Exception:
        _cdefs = []
    # INFO only (2026-07-16 platform-core cross-module sweep flagged mig 089/111 as "house-org-only
    # seeded" -> re-verified: BOTH are pure additive DDL with NO seed rows, house or otherwise; the
    # documented doctrine is an empty config falls back to the hardcoded standard set BYTE-IDENTICAL
    # (proven, retail-ops-8's 13/13 harness) and /closing/tender-config + /closing/count-config already
    # render that standard set as the pre-filled editable starting point even with zero DB rows -> not
    # a functional gap. Still surfaced here (info, not critical) purely for DISCOVERABILITY, since a
    # tenant that never visits either wizard is silently on the generic keyword-matching fallback,
    # which may not fit every POS vendor's raw labels as well as an explicit mapping would.
    if not _tdefs:
        issues.append({"code": "tender_config_default", "severity": "info",
                       "message": "Using the built-in 7 tenders + generic keyword matching (no tenant-"
                                  "specific tender mapping saved yet) — fine to leave as-is, or "
                                  "visit Closing → Tender Setup to map this tenant's own POS "
                                  "labels for a tighter match."})
    if not _cdefs:
        issues.append({"code": "count_config_default", "severity": "info",
                       "message": "Using the built-in 3 activation-count fields (Upgrades/New Lines/"
                                  "Postpaid) — fine to leave as-is, or visit Closing → Count "
                                  "Fields to define this tenant's own activation taxonomy."})

    return {
        "org_id": org_id, "module_enabled": module_on,
        "counts": {"store_mapping": sm_n, "storeops_stores": so_n, "raw_sales": raw_n,
                  "daily_sales_feed": feed_n, "pos_tender_summary": xr_n, "daily_closing": dc_n},
        "tender_config": "custom" if _tdefs else "standard (built-in 7 tenders)",
        "count_config": "custom" if _cdefs else "standard (built-in 3 fields)",
        "issues": issues,
        "ok": not any(i["severity"] == "critical" for i in issues),
    }


@router.get("/health")
def health():
    return {"status": "ok", "module": "closing"}


# ── small utils ───────────────────────────────────────────────────────────────────────────
def _f(v) -> float:
    try:
        return float(v or 0)
    except Exception:
        return 0.0


def _name_match(a: str, b: str) -> bool:
    """COULD these two names be one person, generously — one fact with one home:
    `core.person_identity.loosely_same_person` (§CORE-08). A SCREENING rule, never a grouping key
    (it is not transitive); grouping is `person_identity.folded_token_key`."""
    return _person_identity.loosely_same_person(a, b)


# ── B2B money actuals for the closing money-recon (accessory gross, cash vs card) ────────────
import re as _re

_CASH_HINTS = ("cash",)
_CARD_HINTS = ("credit", "card", "debit", "visa", "master", "amex", "discover")


def _tender_class(t: str) -> str:
    """Bucket a B2B Tender Type string into cash / card / other (best-effort; the raw breakdown
    is also returned so the mapping can be validated against a real day)."""
    s = (t or "").strip().lower()
    if not s:
        return "other"
    if any(h in s for h in _CASH_HINTS):
        return "cash"
    if any(h in s for h in _CARD_HINTS):
        return "card"
    return "other"


# ── THE TENDER VOCABULARY — ONE home (owner 2026-09-21: "sales by invoice report also has the tender
#    types on the report, need to capture that as well"). Every canonical tender CLASS the platform
#    knows, in ONE ordered list: the seven the closing sheet declares (the 3-way recon's axis —
#    `closing_axis`), plus the finer classes an INVOICE-level tender split names and the closing
#    sheet does not (a debit PIN column, a coupon column, a vendor rebate applied as payment). A finer
#    class FOLDS to the axis class the closing sheet would have declared it as (`folds_to`), so the
#    closing legs read byte-identically: `_canon_tender` is `tender_class` folded to the axis.
#    `recon_class` = the cash / card / other gate the class belongs to. CANON_TENDERS /
#    CANON_TENDER_LABEL are DERIVED below — never a second list. Readers: this router's three legs,
#    tender_config (the mig-111 tenant axis over the same keys), commcalc/router._xr_canon_known, the
#    onboarding intake's tender-column step (commcalc/invoice_tenders — through this module only).
#    Locked by backend/harness_tender_vocab_lock.py.
TENDER_VOCAB = [
    # key            label                      recon_class  closing_axis  folds_to
    ("cash",         "Cash",                    "cash",      True,         None),
    ("credit",       "Credit",                  "card",      True,         None),
    ("ext_cc",       "External Credit Card",    "card",      True,         None),
    ("gift",         "Gift Card",               "other",     True,         None),
    ("store_acct",   "Store Account",           "other",     True,         None),
    ("zelle",        "Zelle / CashApp",         "other",     True,         None),
    ("acima",        "ACIMA (lease)",           "other",     True,         None),
    # the invoice-level classes (2026-09-21) — additive; each says which axis class it folds to
    ("debit",        "Debit card (PIN)",        "card",      False,        "credit"),
    ("coupon",       "Coupon",                  "other",     False,        None),
    ("vendor_rebate", "Vendor rebate applied",  "other",     False,        None),
]
TENDER_CLASSES = [k for (k, _l, _c, _ax, _f) in TENDER_VOCAB]
TENDER_CLASS_LABEL = {k: l for (k, l, _c, _ax, _f) in TENDER_VOCAB}
TENDER_RECON_CLASS = {k: c for (k, _l, c, _ax, _f) in TENDER_VOCAB}
TENDER_FOLDS_TO = {k: f for (k, _l, _c, _ax, f) in TENDER_VOCAB}
# Canonical 7 tender types (the axis of the 3-way recon: closing vs X-report vs sales-transactions) — DERIVED
CANON_TENDERS = [k for (k, _l, _c, ax, _f) in TENDER_VOCAB if ax]
CANON_TENDER_LABEL = {k: l for (k, l, _c, ax, _f) in TENDER_VOCAB if ax}
# a tender column the register did not integrate (the amount was KEYED by hand): same class, flagged
KEYED_MANUALLY_WORDS = ("non-integrated", "non integrated", "nonintegrated", "manual", "keyed")


def tender_class(raw: str):
    """Map any source's raw tender string (an X-report label, a sales-line tender type, an INVOICE
    report's tender COLUMN header) to one canonical tender class of TENDER_VOCAB (or None = unmapped).
    ORDER MATTERS: 'gift card' contains 'card', 'cash app' contains 'cash', 'external credit card'
    contains 'credit', 'debit card' contains 'card' — so the specific classes are tested before the
    generic cash / debit / credit ones. The coupon and vendor-rebate words are tested LAST: a label
    that any earlier rule places keeps its place (what `_canon_tender` always answered)."""
    t = (raw or "").strip().lower()
    if not t:
        return None
    if "acima" in t:
        return "acima"
    if "gift" in t:
        return "gift"
    if "zelle" in t or "cashapp" in t or "cash app" in t or "venmo" in t:
        return "zelle"
    if ("store" in t and ("acct" in t or "account" in t)) or t in ("account", "on account", "store credit"):
        return "store_acct"
    if "ext" in t or "external" in t:
        return "ext_cc"
    if "cash" in t:
        return "cash"
    if "debit" in t:
        return "debit"
    if any(h in t for h in ("credit", "card", "visa", "master", "amex", "american express", "discover")):
        return "credit"
    if "coupon" in t:
        return "coupon"
    if any(h in t for h in ("ven reb", "vendor reb", "vend reb", "vendor rebate", "mfr rebate", "manufacturer rebate")):
        return "vendor_rebate"
    return None


def fold_to_axis(cls):
    """A canonical class → the closing-axis class it is declared as (itself when on the axis; its
    `folds_to`; None when the closing sheet has no place for it — coupon, vendor rebate)."""
    if cls is None:
        return None
    if cls in CANON_TENDER_LABEL:
        return cls
    return TENDER_FOLDS_TO.get(cls)


def is_customer_payment(cls) -> bool:
    """THE one answer to "is this tender class money the CUSTOMER paid?" (owner 2026-09-24: "i cant get
    the uploaded data to convert in to receipts"). A class the closing sheet has a place for (`fold_to_axis`)
    is the customer's payment; a vendor rebate or coupon applied as a tender is money the vendor or a
    promotion covered — the invoice total does not include it, Cash Collected does not count it, a receipt
    does not print it as a payment. An unclassed tender is not claimed as the customer's. Readers — every
    one DEREFERENCES this, none re-derives it: the intake's 2.5b tie (invoice_tenders.invoice_verify,
    injected), the receipts built from the reports (pos.sales_from_reports, injected), and Cash Collected
    under the invoice basis (`_invoice_tenders_by_store`). Locked by harness_tender_vocab_lock.py (f)."""
    return fold_to_axis(str(cls or "").strip().lower() or None) is not None


def is_vendor_paid_label(raw) -> bool:
    """A raw tender LABEL (an X-report line) that the vocabulary positively places as a class the customer
    did not pay (`is_customer_payment` false — a vendor rebate / coupon applied as a tender). A label the
    vocabulary does not place is NOT claimed: it keeps the cash / card / other stamp it landed with."""
    c = tender_class(raw)
    return c is not None and not is_customer_payment(c)


def _canon_tender(raw: str):
    """Map any source's raw tender string to one of the closing-axis tenders (or None = unmapped) —
    `tender_class` folded to the axis. Byte-identical to the retired seven-way ladder for every
    label it placed (pinned by harness_sales_by_invoice.py §A over a spelling battery): 'debit …'
    folds to credit as before; a coupon / vendor-rebate label the old ladder answered None for still
    answers None here."""
    return fold_to_axis(tender_class(raw))


def keyed_manually(raw: str) -> bool:
    """Was this tender column keyed by hand at the register (a 'non-integrated' card column)? Same
    class as its integrated twin, flagged — house words above; the intake records the flag per column."""
    t = (raw or "").strip().lower()
    return bool(t) and any(w in t for w in KEYED_MANUALLY_WORDS)


# ── THE TENDER BASIS — what Cash Collected / the cash-card recon / the deposit recon read as the tender
#    split per store-day (owner 2026-09-21: "nothing on cash collected either"). Per-org CONFIG on
#    storeops.tenants.closing_tender_basis (mig 1012; the mig-111 home of the closing recon's per-org
#    settings), house default 'x_report' = byte-identical for every existing tenant; 'invoice' = derived
#    from the invoice tender rows the intake lands (raw_sales_invoice_tender); 'x_report_else_invoice' =
#    the X-report when one exists for the store-day, else the invoice-derived totals. ONE resolver
#    (_tender_split_by_store → _xreport_tenders_by_store keeps its name and shape for every consumer);
#    the intake's tender step SETS it; every closing page SAYS which basis it read. POS / carrier neutral.
# ★ §POS-27: THE FOURTH BASIS. The first three are every one of them A FILE SOMEBODY UPLOADS, and the
#   house default is `x_report` — so a tenant running THIS platform as its primary till read an
#   X-report nobody would ever upload and its closing answered `no_pos_data` for ever. `pos` names the
#   register itself. Owner 2026-12-19: *"for any other tenant who is unning as the promary pos the
#   closing report should be reconsiled with the pos sales"*. The DEFAULT does not move: a tenant that
#   has declared nothing reads exactly what it read yesterday.
TENDER_BASES = ("x_report", "invoice", "x_report_else_invoice", "pos")
TENDER_BASIS_DEFAULT = "x_report"
TENDER_BASIS_LABEL = {"x_report": "the register's daily X-report",
                      "invoice": "the tender columns of the sales-by-invoice export",
                      "x_report_else_invoice": "the X-report when one exists for the store-day, else the invoice tenders",
                      "pos": "this platform's own register (no upload — the till is the source)"}
# the report-kind registry key whose upload feeds each basis (ScreenLink → Onboarding — Commission Intake)
# `pos` has NO upload kind by design: there is no file to send, which is the whole point of it. Readers
# use `.get()` so an upload-less basis names no screen rather than inventing one.
TENDER_BASIS_UPLOAD_KIND = {"x_report": "x_report", "invoice": "sales_by_invoice", "x_report_else_invoice": "x_report"}


def tender_basis_from_row(tenant_row):
    """PURE: {basis, source} from a storeops.tenants row (or None) — the org's closing_tender_basis when it
    is a known basis, else the house default."""
    v = str(((tenant_row or {}).get("closing_tender_basis")) or "").strip().lower()
    if v in TENDER_BASES:
        return {"basis": v, "source": "your setting"}
    return {"basis": TENDER_BASIS_DEFAULT, "source": "house default"}


def tender_basis(client, org_id, tenant_row=None):
    """{basis, source} — the org's closing_tender_basis, else the house default. `tenant_row` = the
    storeops.tenants row a caller already read (the closing summary reads it ONCE per request — the
    hoisted org context; harness_dmverify_parity M3 pins one read). NEVER raises: a config read that
    fails (pre-1012, no tenant row) resolves to the default, never to a guessed basis."""
    if tenant_row is not None:
        return tender_basis_from_row(tenant_row)
    try:
        t = (client.schema("storeops").table("tenants").select("closing_tender_basis")
             .eq("org_id", org_id).limit(1).execute().data or [])
        return tender_basis_from_row(t[0] if t else None)
    except Exception:
        pass
    return {"basis": TENDER_BASIS_DEFAULT, "source": "house default"}


def tender_basis_info(client, org_id, tb=None):
    """The line every closing page states: which basis it reads, in words, and where that upload lives.
    `tb` = an already-resolved {basis, source} (no second read)."""
    tb = tb or tender_basis(client, org_id)
    kind = TENDER_BASIS_UPLOAD_KIND.get(tb["basis"])
    return {**tb, "label": TENDER_BASIS_LABEL[tb["basis"]], "upload_kind": kind,
            # A basis with no upload names no screen to send a file to — `pos` reads the till.
            "screen": "onboarding_intake" if kind else "pos_register",
            "bases": [{"key": k, "label": TENDER_BASIS_LABEL[k]} for k in TENDER_BASES]}


def put_tender_basis(client, org_id, value):
    """THE ONE WRITER: set the org's basis (storeops.tenants.closing_tender_basis) and READ IT BACK through
    tender_basis(); a write that does not stick is an error the caller must surface, never a silent no-op."""
    v = str(value or "").strip().lower()
    if v not in TENDER_BASES:
        return {"error": f"tender_basis must be one of {', '.join(TENDER_BASES)}"}
    try:
        res = client.schema("storeops").table("tenants").update({"closing_tender_basis": v}).eq("org_id", org_id).execute()
        if not (res.data or []):
            return {"error": "this company's settings record is missing — the basis could not be saved (set the company up first)"}
    except Exception as e:
        # 23514 on `pos` means mig 1176 has not been applied: the column's CHECK still lists only the
        # three upload bases. Say that, rather than the generic sentence — the remedy is one migration
        # and the caller cannot guess it from a constraint name.
        if v == "pos" and "23514" in str(e):
            return {"error": "this company cannot be set to read its own register yet — migration 1176 "
                             "widens the allowed bases and has not been applied."}
        return {"error": f"the basis could not be saved (storeops.tenants.closing_tender_basis — mig 1012): {str(e)[:160]}"}
    back = tender_basis(client, org_id)
    if back["basis"] != v:
        return {"error": f"the basis did not read back as saved ({back['basis']} ≠ {v})"}
    return {"written": True, "basis": v, "read_back": True}


# Standard tender_key → physical daily_closing column. A standard tender reads its t_* column; a custom
# tender (mig 111 config) reads the `tenders` JSONB instead — so the two never double-count.
# ONE map: it lives in the pure `external_credit_recon` module (which needs it DB-free for the
# settlement tally) and is re-pointed here rather than copied (owner 2026-09-04, no duplicate paths).
_TCOL = _external_credit_recon.TENDER_COLUMN


def _closing_amt(row: dict, key: str) -> float:
    """Amount for one tender on a closing row — standard tender → its t_* column, custom → tenders JSONB."""
    col = _TCOL.get(key)
    if col:
        return _f(row.get(col))
    j = row.get("tenders")
    return _f(j.get(key)) if isinstance(j, dict) else 0.0


def _variance_dirs(issues: list) -> dict:
    """From _money_issues, the DIRECTION of each variance (no amount): cash short/over, credit over/under."""
    d = {"cash": "ok", "credit": "ok"}
    for i in issues:
        if i.get("metric") == "cash":
            d["cash"] = "short" if _f(i.get("variance")) < 0 else "over"
        elif i.get("metric") == "credit":
            d["credit"] = "over" if _f(i.get("variance")) > 0 else "under"
    return d


# Rep-facing wording — deliberately reveals NOTHING (not the amount, the over/short direction, or the
# attempt count). The rep is only told the report doesn't match; the detail lives in management review.
_REP_MISMATCH_RETRY = ("Your report does not match the system. Please recount and re-enter — if it still "
                       "doesn't match it will be reviewed by management.")
_REP_MISMATCH_REVIEW = "Your report does not match the system — sent for management review."


def _real_attempt_count(client, org_id, d, store_code, emp_name) -> int:
    """How many NON-refused tries this (date, store, rep) already has. `submit_refusal.is_real_try`
    is the ONE rule for what counts as a try, dereferenced here and by the 3-try close gate, so a
    REFUSED submit (a failed photo upload, a duplicate) can never be miscounted as a recount — which
    would let a rep reach the auto-accepting third try without ever having recounted."""
    if not (store_code and emp_name):
        return 0
    try:
        rows = (client.schema("commcalc").table("closing_attempt").select("*")
                .eq("org_id", org_id).eq("close_date", d).eq("store_code", store_code)
                .eq("employee_name", emp_name).execute().data) or []
    except Exception:
        return 0
    return sum(1 for r in rows if _refusal.is_real_try(r))


def _refuse(client, org_id, d, body, code, detail="", tenders=None, message="",
            message_suffix="") -> None:
    """THE single refusal site for a daily-closing submit (index §29.11). Records WHY the closing was
    refused in the SAME commcalc.closing_attempt audit trail the accepted and blocked tries already
    use — so GET /closing/attempts and the Management Review screen gain refusals with no second
    query path — then raises the HTTP error declared in closing/submit_refusal.REFUSALS.

    NEVER raise HTTPException directly from a submit validation: before this existed, all seven
    refusal paths stored nothing at all, so a rep who said "I submitted it" and a manager who saw
    nothing had no evidence either way (owner bug report 2026-10-02, 117 E Burnside Ave).
    harness_closing_submit_refusal.py FAILS THE BUILD if a new path bypasses this function."""
    r = _refusal.Refusal(code, detail=detail, message=message, message_suffix=message_suffix)
    b = body or {}
    try:
        # A date we could not parse has no close_date to file the refusal under, and close_date is
        # NOT NULL. File it on the business day the refusal HAPPENED (the honest reading of the row)
        # and keep the unparseable value in refusal_detail.
        filed = d or _biz_today_iso()
        row = _refusal.audit_row(
            org_id, filed, b, code, detail,
            real_attempts=_real_attempt_count(client, org_id, filed, b.get("store_code"),
                                              b.get("employee_name")),
            tenders=tenders)
        try:
            client.schema("commcalc").table("closing_attempt").insert(row).execute()
        except Exception:
            # Migration 1037 not run yet — the refusal columns do not exist. Record the refusal
            # WITHOUT them rather than losing it: an auditable try-row with no reason is still
            # strictly more than the nothing that was stored before.
            for k in _refusal.REFUSED_COLUMNS:
                row.pop(k, None)
            client.schema("commcalc").table("closing_attempt").insert(row).execute()
    except Exception as e:
        print(f"closing refusal log failed ({code}): {e}")
    raise HTTPException(r.status, r.message)


def _store_key_resolver(client, org_id):
    """`account.coa.store_resolver`'s resolve(), for keying a store-day across tables that spell the
    store differently (index §29.12 / §13). Dereferenced, never re-implemented: that chain is the
    platform's ONE answer to "which physical store is this string". Returns None if it cannot be
    built, and `unfinished_day.store_key` then falls back to the raw code — degrade, never crash a
    report over a store-name lookup."""
    try:
        from app.modules.account.coa import store_resolver
        return store_resolver(client, org_id)
    except Exception as e:
        print("WARN closing store-day key resolver unavailable (falling back to raw codes):", e)
        return None


def _log_attempt(client, org_id, d, body, tenders, declared_cash, declared_credit, b2b, dirs,
                 attempt_no, blocked, accepted, auto_accepted):
    """Record ONE submission try. Management review reads these (with amounts + the true B2B variance);
    the rep never sees the amounts. Best-effort — a logging failure must not break the close."""
    try:
        client.schema("commcalc").table("closing_attempt").insert({
            "org_id": org_id, "close_date": d, "period": d[:7],
            "store_code": body.get("store_code"), "store_address": body.get("store_address"),
            "sfid": body.get("sfid"), "employee_name": body.get("employee_name"),
            "attempt_no": attempt_no,
            "entered_cash": round(_f(declared_cash), 2), "entered_credit": round(_f(declared_credit), 2),
            "t_cash": tenders["cash"], "t_credit": tenders["credit"], "t_ext_cc": tenders["ext_cc"],
            "t_gift": tenders["gift"], "t_store_acct": tenders["store_acct"], "t_zelle": tenders["zelle"],
            "t_acima": tenders["acima"],
            "b2b_cash": (b2b or {}).get("cash"), "b2b_credit": (b2b or {}).get("card"),
            "cash_dir": dirs.get("cash"), "credit_dir": dirs.get("credit"),
            "blocked": bool(blocked), "accepted": bool(accepted), "auto_accepted": bool(auto_accepted),
            # EVERYTHING THE REP TYPED, not only the money (owner 2026-10-04, mig 1052, index §29.12).
            # A blocked try used to keep the tenders and drop the rest, so a rep coming back for try
            # three retyped the accessory sale, the counts, the remarks and the photo — which is a
            # reason to give up at two, and Abid did. The columns are declared ONCE, by
            # unfinished_day.ENTRY_COLUMNS, and `resume_entry` reads them back.
            **{k: body.get(k) for k in _unfinished.ENTRY_COLUMNS if body.get(k) not in (None, "")},
            # Configured (non-standard) tenders, in the same jsonb shape the submit endpoint accepts,
            # so a tenant that defined its own tenders resumes them too. The column has existed since
            # mig 103 and nothing wrote it; writing it costs no migration.
            **({"tenders": body["tenders"]} if isinstance(body.get("tenders"), dict) and body.get("tenders") else {}),
        }).execute()
    except Exception as e:
        # Mig 1052 not run: the entry columns do not exist yet. Keep the try — the money and the
        # variance are what the gate acted on — rather than losing the record of the attempt over
        # the fields that are only there to spare the rep retyping. Degrade, never drop.
        try:
            client.schema("commcalc").table("closing_attempt").insert({
                "org_id": org_id, "close_date": d, "period": d[:7],
                "store_code": body.get("store_code"), "store_address": body.get("store_address"),
                "sfid": body.get("sfid"), "employee_name": body.get("employee_name"),
                "attempt_no": attempt_no,
                "entered_cash": round(_f(declared_cash), 2), "entered_credit": round(_f(declared_credit), 2),
                "t_cash": tenders["cash"], "t_credit": tenders["credit"], "t_ext_cc": tenders["ext_cc"],
                "t_gift": tenders["gift"], "t_store_acct": tenders["store_acct"], "t_zelle": tenders["zelle"],
                "t_acima": tenders["acima"],
                "b2b_cash": (b2b or {}).get("cash"), "b2b_credit": (b2b or {}).get("card"),
                "cash_dir": dirs.get("cash"), "credit_dir": dirs.get("credit"),
                "blocked": bool(blocked), "accepted": bool(accepted), "auto_accepted": bool(auto_accepted),
            }).execute()
        except Exception as e2:
            print("closing attempt log failed:", e, "| degrade also failed:", e2)


def _caller_perms(client, authorization: str) -> dict:
    """Resolve the logged-in user's role permissions (same source as /core/me) for a backend gate.
    `__resolved` (2026-07-26 settings audit) marks "we found a real, logged-in caller" — see
    `_can_mgmt_review` for why this matters. Every early-return (no/invalid token, no matching
    app_users row, any exception) returns `{}` — no `__resolved` key, i.e. falsy — never a dict that
    could accidentally satisfy a later `.get(...)` check."""
    try:
        from app.modules.core.router import _uid_from_token
        uid = _uid_from_token(authorization)
        if not uid:
            return {}
        from app.core.tenant_middleware import caller_app_user
        u = caller_app_user(uid, "org_id,role,super_admin")
        if not u:
            return {}
        perms = {}
        if u.get("role"):
            rr = (client.schema("storeops").table("roles").select("permissions")
                  .eq("org_id", u.get("org_id") or ORG_ID).eq("name", u["role"]).limit(1).execute().data) or []
            if rr:
                perms = dict(rr[0].get("permissions") or {})
        perms["__super_admin"] = bool(u.get("super_admin"))
        perms["__resolved"] = True
        return perms
    except Exception:
        return {}


def _closer_verdict(client, org_id: str, authorization: str, person_name) -> tuple:
    """★ THE ONE ANSWER to "may THIS caller act on the closing of the person named `person_name`" ★
    → `(ok, message, names)`, where `names` is the caller's own folded names (empty = nobody on file).

    Index §CORE-72, found by the access probe's run 342 (2026-12-07). The rule itself lives in
    `closing/closer_pick.verdict` (pure, index §29.7, owner 2026-09-26) and is NOT restated here;
    this resolves the two facts the rule needs — the caller's permissions and the caller's own names
    — and is the ONE place that does, so the submit and the two person-keyed READS on the same screen
    cannot answer the question differently. Both reads used to answer it from the query string alone.

    ★ A CALLER NOBODY COULD IDENTIFY IS REFUSED, BEFORE the pure rule is asked. ★ `_caller_perms`
    returns `{}` for a missing or unresolvable token, and `closer_pick.may_pick_any({})` is **True**
    (`is_market_or_wider` defaults to company-wide for a role with no scope recorded, which is right
    for a role row and wrong for "we found nobody"). `_can_mgmt_review` fixed exactly this trap on
    2026-07-26 and wrote the reason in its docstring; this sibling gate still carried it. In
    production the tenant middleware 401s an unresolvable token before any of these routes, so the
    gate was being saved by another layer rather than answering — §CORE-71's class. The refusal is
    made HERE, in the router, so `closer_pick.may_pick_any`'s contract and its `rbac.ts` mirror are
    untouched and no screen loses a picker.
    """
    from app.modules.closing import closer_pick
    perms = _caller_perms(client, authorization)
    if not perms.get("__resolved"):
        return False, closer_pick.NO_CALLER_MESSAGE, set()
    names = set()
    try:
        from app.modules.core.router import _uid_from_token
        from app.core.tenant_middleware import caller_app_user
        uid = _uid_from_token(authorization)
        u = caller_app_user(uid, "org_id,full_name,employee_id") if uid else None
        emp_name = ""
        if u and u.get("employee_id"):
            rows = (client.schema("storeops").table("employees").select("name")
                    .eq("org_id", u.get("org_id") or org_id).eq("employee_id", u["employee_id"])
                    .limit(1).execute().data) or []
            emp_name = rows[0].get("name") if rows else ""
        names = closer_pick.own_names((u or {}).get("full_name"), emp_name)
    except Exception as e:                                              # pragma: no cover - I/O guard
        print(f"WARN closing _closer_verdict name lookup failed: {e}")
    ok, why = closer_pick.verdict(perms, person_name, names)
    return ok, why, names


def _closer_gate(client, org_id: str, authorization: str, submitted_name):
    """Which refusal code (if any) applies to a closing submitted under `submitted_name` by this
    caller (closing/closer_pick, index §29.7). Own names = the login's full name + its employee
    record's name. Returns None when the submit is permitted, else a closing/submit_refusal code —
    it does NOT raise, so the refusal goes through the one audited raise site (`_refuse`).

    A DEREFERENCE of `_closer_verdict`, not a second resolver: the read side asks the same function,
    so "whose person is this" has one answer on this screen (§CORE-72)."""
    ok, _why, names = _closer_verdict(client, org_id, authorization, submitted_name)
    if ok:
        return None
    # Two distinct refusals, both declared in closing/submit_refusal: a caller with NO name on file
    # cannot submit under any name, which is an admin fix, not a "use your own name" instruction.
    return "closer_no_name" if not names else "closer_not_permitted"


def _require_own_person(client, org_id: str, authorization: str, person_name):
    """RAISE 403 unless this caller may read the closing of the person named `person_name`
    (§CORE-72). The read-side face of `_closer_verdict` — same one answer as the submit's
    `_closer_gate`, different consequence: a read is refused on the spot rather than recorded in the
    submit-refusal trail, which exists for attempted submits and would be falsified by page loads.

    The message is the RULE's own sentence, so a rep is told what to do rather than shown a bare
    403, and it never names the person asked about."""
    ok, why, _names = _closer_verdict(client, org_id, authorization, person_name)
    if not ok:
        raise HTTPException(403, why or "You can only see your own closing.")


def _can_mgmt_review(perms: dict) -> bool:
    """Management-review gate: super-admin, an explicit page grant, or company-wide ('all') scope.
    DMs (market/store scope) are excluded unless an admin grants /closing/management to their role.

    FIX (2026-07-26 settings audit): the final fallback `(perms.get("scope") or "all") == "all"` used
    to run even when `perms == {}` — which is exactly what every caller gets for a MISSING or INVALID
    Authorization header (no exception, just an honest "couldn't resolve anyone") — so an entirely
    unauthenticated request was being treated as company-wide/all-scope and PASSED this gate. That
    silently made every endpoint gated by this function (or by `_can_edit_closing_setting`, which
    falls back to this) effectively ungated for a caller with no valid token at all. Now requires
    `__resolved` (a REAL caller was found) before that fallback applies; a super-admin or an explicit
    per-page override still short-circuit first, exactly as before, since those can only be set on a
    resolved caller's perms dict anyway."""
    if perms.get("__super_admin"):
        return True
    ov = (perms.get("pages") or {}).get("/closing/management")
    if isinstance(ov, bool):
        return ov
    if not perms.get("__resolved"):
        return False
    return (perms.get("scope") or "all") == "all"


def _caller_email(client, authorization: str) -> str | None:
    """The logged-in caller's email (storeops.app_users), for audit fields like decided_by. None
    when the token doesn't resolve (never raises — audit fields are best-effort)."""
    try:
        from app.modules.core.router import _uid_from_token
        uid = _uid_from_token(authorization)
        if not uid:
            return None
        rows = (client.schema("storeops").table("app_users").select("email")
                .eq("auth_id", uid).order("email").limit(1).execute().data) or []
        return rows[0].get("email") if rows else None
    except Exception:
        return None


def _can_edit_closing_setting(perms: dict) -> bool:
    """Per-setting rights for closing money-config (ops-chargeback amounts): an explicit
    settings.closing grant/deny on the caller's role wins (same key core's SETTING_AREAS registry
    uses for 'Daily Closing / Tender Fields' — read locally off the already-fetched `perms` dict so
    this doesn't need core's x-active-org multi-tenant membership resolution), else fall back to
    the existing management-review gate."""
    if perms.get("__super_admin"):
        return True
    s = perms.get("settings") or {}
    if "closing" in s:
        return bool(s["closing"])
    return _can_mgmt_review(perms)


def _num_key(s: str) -> str:
    """Leading store-number, digits only ('116-36 Springfield Blvd' → '11636'). The project's
    standard cross-source store join (calculator.py / coa.store_resolver)."""
    m = _re.match(r"\s*([0-9][0-9-]*)", str(s or ""))
    return _re.sub(r"\D", "", m.group(1)) if m else ""


def _b2b_sales_rows(client, org_id: str, date: str, cols: str) -> list:
    """The day's B2B sales rows for recon — the SAME source the Sales Report / Daily Targets use, so every
    B2B consumer agrees. For a day in the CURRENT (open) month it reads the daily email feed first (the
    freshest + complete source — the monthly raw_sales lags / promotes late even with 'auto' on); for a
    closed month it reads the authoritative raw_sales first; each falls back to the other. This is why the
    closing / X-tender recon was showing "b2b sales not loaded" for July — raw_sales was empty/partial and
    it didn't fall to the feed which HAD the data.

    UNION at (day, STORE) grain, not just day grain (2026-07-15 luxelink fix): if the primary source has
    rows for this exact day but is missing a particular STORE the other source DOES have (e.g. a manually-
    uploaded raw_sales month covers stores the automated daily feed's connector doesn't push for that
    day), the other source's rows for that missing store are pulled in too — a "primary has ANY row today"
    check used to make the entire OTHER source invisible for the day, even for stores primary never had
    anything for. A read failing outright on ONE table (schema hiccup, connectivity) now degrades to the
    other table instead of raising — previously an uncaught primary-query exception (only the fallback
    branch was wrapped) silently blanked the recon for EVERY store that day, not just the affected one.
    Byte-identical to before whenever the primary source already has every relevant store's data for the
    day (the common/house case: fill=[] and this returns exactly `prows`, unchanged)."""
    return _b2b_sales_rows_sourced(client, org_id, date, cols)[0]


def _b2b_sales_rows_sourced(client, org_id: str, date: str, cols: str):
    """(rows, tables) — THE read above, and the sales-pair table(s) it ACTUALLY drew rows from.

    WHICH SIDE OF THE PAIR ANSWERED is a fact this read knows and every caller used to throw away, and
    §CORE-17 needs it: a drill-down on a sales-derived figure must name the feed behind it. Naming both
    tables would be a provenance claim nothing checked; naming a constant would be wrong half the year,
    because the pick depends on whether the day is in an open month AND on which stores each side
    carries. So the SELECTION — the one place that knows — reports it, and `_b2b_sales_rows` is a thin
    read-rows-only wrapper over this. One fact, one home, dereferenced; never a second copy of the
    primary/fallback/union logic in a drill-down declaration.

    An empty `tables` means the read returned no rows, which is the honest origin for a figure of
    $0.00 from nothing — not a feed name that supplied none of it."""
    def _q(table):
        try:
            return (client.schema("commcalc").table(table).select(cols)
                    .eq("org_id", org_id).in_("period", [_period_label(date), date[:7]])
                    .eq("trans_date", date).limit(100000).execute().data) or []
        except Exception as e:
            print(f"WARN _b2b_sales_rows read of {table} for {date} failed: {e}")
            return []
    open_month = str(date)[:7] == _biz_today_iso()[:7]
    primary, other = ("daily_sales_feed", "raw_sales") if open_month else ("raw_sales", "daily_sales_feed")
    prows = _q(primary)
    if not prows:
        orows = _q(other)
        return orows, ((other,) if orows else ())
    if "store" not in [c.strip() for c in cols.split(",")]:
        # can't key a safe per-store union without the store column — primary-only (unchanged)
        return prows, (primary,)
    orows = _q(other)
    if not orows:
        return prows, (primary,)
    pstores = {(r.get("store") or "").strip().lower() for r in prows}
    fill = [r for r in orows if (r.get("store") or "").strip().lower() not in pstores]
    return prows + fill, ((primary, other) if fill else (primary,))


def _acc_cfg(client, org_id):
    """The org's configurable accessory departments/categories/product-keywords (mig 092/093, shared with
    the commcalc Sales Report). Empty → default department 'Ondigo'. Read directly (no cross-module import)."""
    depts, cats, kws = [], [], []
    try:
        rows = (client.schema("commcalc").table("flag_rules")
                .select("accessory_departments,accessory_categories,accessory_product_keywords")
                .eq("org_id", org_id).eq("id", 1).limit(1).execute().data) or []
        if rows:
            depts = [d for d in (rows[0].get("accessory_departments") or []) if d]
            cats = [c for c in (rows[0].get("accessory_categories") or []) if c]
            kws = [k for k in (rows[0].get("accessory_product_keywords") or []) if k]
    except Exception:
        pass
    if not depts and not cats and not kws:
        depts = ["Ondigo"]
    return {"d": {x.strip().lower() for x in depts}, "c": {x.strip().lower() for x in cats},
            "p": {x.strip().lower() for x in kws}}


def _line_rules(client, org_id):
    """The org's activation-type rules the ONE way (commcalc.router._accessory_config['line_rules'] →
    line_class.resolve_rules over accessory_config.activation_details_rules); house defaults when the
    read is unavailable. Lazily imported (the closing recon rides commcalc's classifier, never a copy)."""
    try:
        from app.modules.commcalc.router import _accessory_config
        return (_accessory_config(client, org_id) or {}).get("line_rules")
    except Exception:
        return None


def _is_acc(dept, cat, acc, product=""):
    d = (dept or "").strip().lower()
    c = (cat or "").strip().lower()
    if d in acc["d"]:
        return True
    if c and c in acc["c"]:
        return True
    if acc["p"]:
        p = (product or "").strip().lower()
        if p and any(k in p for k in acc["p"]):
            return True
    return False


def _b2b_counts_by_store(client, org_id: str, date: str) -> dict:
    """Per store_code: activations / upgrades (distinct trans_id, the SHARED contract-type classifier)
    + accessory GP — from the SAME unified B2B source as the money recon (_b2b_sales_rows, feed-first
    for the open month). Replaces the rigid daily_sales_actuals RPC so the recon counts populate for
    July too, and stay consistent with the Sales Report / Action Plan."""
    from app.modules.commcalc import line_class as _lcls
    resolve = _addr_resolver(client, org_id)
    acc = _acc_cfg(client, org_id)
    _lr = _line_rules(client, org_id)
    rows = _b2b_sales_rows(client, org_id, date,
                           "store,department,category,product_desc,contract_type,trans_id,gp,voided,trans_type,"
                           "serial_1,mdn")
    out, seen = {}, {}

    def _skip(r):
        return (str(r.get("voided") or "").strip().lower() in ("true", "yes", "1", "voided", "void")
                or str(r.get("trans_type") or "").strip() == "Return")
    # THE COUNT UNIT (2026-09-25): line_class.activation_units — one definition of an activation / upgrade
    # (the org's `event.count_unit`; house 'transaction' = the distinct trans ids this always counted)
    _units = _lcls.activation_units(rows, _lr, skip=_skip)
    for _ri, r in enumerate(rows):
        if _skip(r):
            continue
        code = resolve(r.get("store"))
        if not code:
            continue
        o = out.setdefault(code, {"activations": 0, "upgrades": 0, "acc_gp": 0.0})
        s = seen.setdefault(code, {"act": set(), "upg": set()})
        _u = _units[_ri]
        cls, _uid = (_u[0], _u[1]) if _u else (None, None)
        if cls in ("premium", "byod"):
            s["act"].add(_uid)
        elif cls == "upgrade":
            s["upg"].add(_uid)
        if _is_acc(r.get("department"), r.get("category"), acc, r.get("product_desc")):
            o["acc_gp"] += _f(r.get("gp"))
    for code, o in out.items():
        o["activations"] = len(seen[code]["act"])
        o["upgrades"] = len(seen[code]["upg"])
    return out


def _better_code(candidate, current, master_codes) -> bool:
    """Deterministic winner when two store_codes claim one address or one street number: the code
    the store MASTER (`storeops.stores`) knows wins, else the alphabetically-first. Used so a feed
    row never lands on a different code just because the rows came back in a different order."""
    cm, mm = candidate in master_codes, current in master_codes
    if cm != mm:
        return cm
    return candidate < current


def _addr_resolver(client, org_id):
    """A store-name/address → store_code resolver, shared by the B2B and X-report tender aggregations.

    OWNER BUG REPORT 2026-09-07: "POS data for B-1800 and 1115 store is not capturing". The feed was
    fine — `commcalc.pos_tender_summary` held 19 days for each store. THIS function was throwing the
    rows away. It indexed `commcalc.store_mapping` and nothing else, so:

      · '1115 Liberty Ave' — correctly on the storeops store MASTER as B-1115, absent from
        store_mapping — resolved to None and was dropped outright by the caller.
      · Ten Chicago/NY stores have ONE address under TWO codes (the code the business uses, and an
        onboarding-invented 'LUX-*' twin). This map was last-writer-wins, so POS landed on the twin,
        which nothing else reads. 12 store codes with live closings had ZERO POS coverage.

    The lookup order below is the one `/closing/stores` already documents for collapsing twins — the
    survivor is the code the store MASTER knows, because that is the identity the rest of the platform
    writes (a closing row's store_code is always a master code):

      1. an EXPLICIT `commcalc.store_aliases` row — an admin has confirmed this spelling IS this store
         (the Store-Matching screen writes these; mig 988 seeds the X-report's names). Outranks every
         heuristic, exactly as it does in `commcalc.router._store_code_resolver`.
      2. the string IS a known store_code (see below).
      3. the storeops MASTER address.
      4. the store_mapping address (the house canon, and where the LUX-* twins live).
      5. an unambiguous leading street-number.

    Steps 3-5 are unchanged in kind; only their ORDER and the master source are new, and a store whose
    two sources agree resolves identically either way.

    STEP 2 ADDED 2026-10-02, and WHY it was missing for so long. This resolver only ever matched a
    bare store CODE by accident: a `store_mapping` row whose `store_address` held the code itself
    (the §13d placeholder DEFECT) indexed that code as an address, so `'B-2778'` resolved — until
    the §13d repair gave that row a real address and the string resolved to None. The feed string
    was never the problem; the resolver's reliance on a broken row was. A store_code is the
    identity the rest of the platform WRITES (`coa.store_resolver` has had "the raw string IS a
    store_code" in its own chain all along), so it is matched here explicitly rather than left to
    depend on a data defect that is now, correctly, gone. Additive: it can only resolve a string
    that resolved to None before, since every earlier step still runs first."""
    alias_to_code, so_addr_to_code, addr_to_code = {}, {}, {}
    num_to_code, num_counts = {}, {}

    master_codes = set()

    def _idx(rows, code_col, addr_col, target):
        for r in rows or []:
            code = (r.get(code_col) or "").strip()
            addr = (r.get(addr_col) or "").strip()
            if not (code and addr):
                continue
            # TWO CODES AT ONE ADDRESS is now an ordinary shape, not a defect: §13d merges a closed
            # store onto its successor's address, so both codes carry it. Row order must not decide
            # which one a feed row lands on, so the winner is the code the store MASTER knows (the
            # identity the rest of the platform writes — the same survivor rule `/closing/stores`
            # uses to collapse twins), then the alphabetically-first, deterministically.
            cur = target.get(addr.lower())
            if cur is None or _better_code(code, cur, master_codes):
                target[addr.lower()] = code
            nk = _num_key(addr)
            if nk:
                num_counts[nk] = num_counts.get(nk, 0) + 1
                cur_n = num_to_code.get(nk)
                if cur_n is None or _better_code(code, cur_n, master_codes):
                    num_to_code[nk] = code

    def _read(schema, table, cols):
        try:
            return (client.schema(schema).table(table).select(cols)
                    .eq("org_id", org_id).execute().data) or []
        except Exception:
            return []   # a missing/unreadable source costs precision, never an exception in a recon

    alias_rows = _read("commcalc", "store_aliases", "store_code,alias")
    master_rows = _read("storeops", "stores", "store_code,address")
    mapping_rows = _read("commcalc", "store_mapping", "store_code,store_address")
    master_codes |= {(r.get("store_code") or "").strip() for r in master_rows
                     if (r.get("store_code") or "").strip()}
    _idx(alias_rows, "store_code", "alias", alias_to_code)
    _idx(master_rows, "store_code", "address", so_addr_to_code)
    _idx(mapping_rows, "store_code", "store_address", addr_to_code)
    # Step 2: every store_code either vocabulary knows, lowercased -> the code as written. The store
    # MASTER wins a case/spacing collision, for the same reason it wins the twin collapse above.
    code_to_code = {}
    for rowset, col in ((mapping_rows, "store_code"), (alias_rows, "store_code"),
                        (master_rows, "store_code")):
        for r in rowset or []:
            c = (r.get(col) or "").strip()
            if c:
                code_to_code[c.lower()] = c

    def resolve(store_str):
        s = (store_str or "").strip()
        if not s:
            return None
        low = s.lower()
        for m in (alias_to_code, code_to_code, so_addr_to_code, addr_to_code):
            c = m.get(low)
            if c:
                return c
        nk = _num_key(s)
        if nk and num_counts.get(nk, 0) == 1:
            return num_to_code.get(nk)
        return None
    return resolve


def _xreport_tenders_by_store(client, org_id: str, date: str, basis: str = None) -> dict:
    """Cash/card/other per store_code for `date` — THE tender split every closing recon reads. Since
    2026-09-21 it dereferences the org's TENDER BASIS (tender_basis): the POS X-REPORT
    (commcalc.pos_tender_summary — the house default, byte-identical to before), the INVOICE tenders
    (raw_sales_invoice_tender, landed by the intake), or the X-report else the invoice per store-day.
    Same name, same shape ({code: {cash, card, other, total}}) for every consumer; `basis` forces a leg
    (the intake's Stage-4 tie-out compares the two). {} when the basis has nothing for that day."""
    return _tender_split_by_store(client, org_id, date, basis)["totals"]


def _tender_split_by_store(client, org_id: str, date: str, basis: str = None) -> dict:
    """THE ONE RESOLVER: {totals: {code: agg}, basis: the org's (or forced) basis, basis_by_store: {code:
    'x_report' | 'invoice'}} — so a page can say per store which leg it read. Locked: every closing
    consumer reads through this (harness_tender_vocab_lock.py §e); no sibling reader."""
    b = (basis or "").strip().lower() or tender_basis(client, org_id)["basis"]
    if b not in TENDER_BASES:
        b = TENDER_BASIS_DEFAULT
    # §POS-27 — the `pos` basis reads the till and no file at all, so neither upload leg is fetched.
    if b == "pos":
        pos = _pos_register_tenders_by_store(client, org_id, date)
        return {"totals": pos, "basis": b, "basis_by_store": {c: "pos" for c in pos}}
    xr = _xreport_rows_by_store(client, org_id, date) if b in ("x_report", "x_report_else_invoice") else {}
    inv = _invoice_tenders_by_store(client, org_id, date) if b in ("invoice", "x_report_else_invoice") else {}
    totals, by = {}, {}
    if b == "x_report":
        totals, by = xr, {c: "x_report" for c in xr}
    elif b == "invoice":
        totals, by = inv, {c: "invoice" for c in inv}
    else:
        totals, by = dict(xr), {c: "x_report" for c in xr}
        for code, agg in inv.items():
            if code not in totals:
                totals[code], by[code] = agg, "invoice"
    return {"totals": totals, "basis": b, "basis_by_store": by}


def _pos_register_tenders_by_store(client, org_id: str, date: str) -> dict:
    """THE REGISTER LEG (§POS-27): cash / card / other per store_code from THIS platform's own till —
    `pos.sales` × `pos.sale_payments` for `date`, voided sales dropped.

    A DELEGATE of `pos/register_day.tenders_by_store`, not a second derivation: those are POS tables,
    read through the POS config home and the POS tender vocabulary, and the fold to the cash / card /
    other gate is `pos/register_report.register_legs`, which dereferences this module's own
    `TENDER_RECON_CLASS`. So all three legs agree about which gate a tender belongs to by construction
    rather than by review.

    Returns {} when the till rang nothing that day — the same shape, and the same honest gap, the
    X-report leg answers with when no file has been imported. The imports are function-scoped for the
    reason `pos.tender_vocabulary._house_tender_class` already documents: this module is large, and
    `pos` reaches BACK into it for the house tender ladder.
    """
    from app.modules.pos import register_day as _rday
    from app.modules.pos.router import _register_offered

    def offered_for(store_code):
        # The org's OWN vocabulary, per store, asked once per store that rang something.
        return _register_offered(client, org_id, store_code or "")

    try:
        return _rday.tenders_by_store(client, org_id, date, offered_for)
    except Exception as exc:
        print(f"WARN [closing] pos register tenders {date}: {exc}", flush=True)
        return {}


def _invoice_tenders_by_store(client, org_id: str, date: str) -> dict:
    """Cash/card/other per store_code from the INVOICE TENDER rows for `date` (commcalc.raw_sales_invoice_tender,
    role='tender' — one row per invoice × declared tender column, landed by the intake's sales-by-invoice
    kind). The store STRING resolves through _addr_resolver (the same chain the X-report's does), the
    class folds to the cash / card / other gate through TENDER_RECON_CLASS (one home). Returns {} when no
    invoice tender row exists for that day; an unresolved store is named, never guessed. `by_class` rides
    each agg (additive) so the intake's tie-out can show the split per class. Only the CUSTOMER's payments
    are collected cash (`is_customer_payment`, the one predicate): a vendor rebate / coupon tender row is
    kept out of cash / card / other / total and reported beside them as `not_customer` (the key is present
    only when such a row exists — every other day's shape is unchanged)."""
    try:
        rows = (client.schema("commcalc").table("raw_sales_invoice_tender")
                .select("store,tender_class,amount,role").eq("org_id", org_id)
                .eq("trans_date", date).eq("role", "tender").limit(50000).execute().data) or []
    except Exception:
        rows = []
    if not rows:
        return {}
    resolve = _addr_resolver(client, org_id)
    out, _unresolved = {}, set()
    for r in rows:
        code = resolve(r.get("store"))
        if not code:
            _unresolved.add((r.get("store") or "").strip())
            continue
        cls = (r.get("tender_class") or "").lower()
        gate = TENDER_RECON_CLASS.get(cls) or "other"
        agg = out.setdefault(code, {"cash": 0.0, "card": 0.0, "other": 0.0, "total": 0.0, "by_class": {}})
        amt = _f(r.get("amount"))
        if not is_customer_payment(cls):
            agg["not_customer"] = round(agg.get("not_customer", 0.0) + amt, 2)
            continue
        agg[gate] += amt
        agg["total"] += amt
        agg["by_class"][cls] = round(agg["by_class"].get(cls, 0.0) + amt, 2)
    for a in out.values():
        for k in ("cash", "card", "other", "total"):
            a[k] = round(a[k], 2)
    if _unresolved:
        print("WARN [closing] invoice tenders %s: %d store name(s) map to no store, their tenders are "
              "NOT counted: %s -- map them on the Store-Matching screen"
              % (date, len(_unresolved), sorted(_unresolved)[:10]), flush=True)
    return out


def _xreport_rows_by_store(client, org_id: str, date: str) -> dict:
    """The X-REPORT leg: cash/card/other per store_code from commcalc.pos_tender_summary for `date`
    (the daily sales feed omits Tender Type). Returns {} when no X-report has been imported for that day
    (then the recon falls back to the feed / shows pending). Read ONLY through _tender_split_by_store.
    A line whose LABEL the vocabulary places as money the customer did not pay (`is_vendor_paid_label` —
    a vendor rebate / coupon printed on the X-report) is kept out of cash / card / other / total and reported
    beside them as `not_customer` (present only when such a line exists), exactly as the invoice leg does."""
    try:
        rows = (client.schema("commcalc").table("pos_tender_summary")
                .select("store,tender_type,tender_class,amount").eq("org_id", org_id)
                .eq("close_date", date).execute().data) or []
    except Exception:
        rows = []
    if not rows:
        return {}
    resolve = _addr_resolver(client, org_id)
    out, _unresolved = {}, set()
    for r in rows:
        code = resolve(r.get("store"))
        if not code:
            # NEVER SILENTLY. A dropped store string is a whole store's POS cash vanishing from every
            # closing recon, and the four months this went unnoticed (owner report 2026-09-07) are what
            # a bare `continue` costs. The row still cannot be counted — attributing it to a guessed
            # store would be worse — but the gap is now named, and `/commcalc/store-resolution` lists
            # the X-report's strings so it can be mapped in one click.
            _unresolved.add((r.get("store") or "").strip())
            continue
        cls = (r.get("tender_class") or "other").lower()
        if cls not in ("cash", "card", "other"):
            cls = "other"
        agg = out.setdefault(code, {"cash": 0.0, "card": 0.0, "other": 0.0, "total": 0.0})
        amt = _f(r.get("amount"))
        if is_vendor_paid_label(r.get("tender_type")):
            agg["not_customer"] = agg.get("not_customer", 0.0) + amt
            continue
        agg[cls] += amt
        agg["total"] += amt
    for a in out.values():
        for k in list(a):
            a[k] = round(a[k], 2)
    if _unresolved:
        print("WARN [closing] X-report %s: %d store name(s) map to no store, their POS tenders are "
              "NOT counted: %s -- map them on the Store-Matching screen"
              % (date, len(_unresolved), sorted(_unresolved)[:10]), flush=True)
    return out


def _b2b_money_by_store(client, org_id: str, date: str):
    """({store_code: aggregate}, sales tables read) — that day's B2B sales per store_code: accessory
    GROSS (ext_price, dept Ondigo), cash vs card totals (by tender_type), plus the raw tender breakdown
    for transparency. Source is raw_sales, falling back to the daily feed (see _b2b_sales_rows); the
    second element is the side(s) that actually answered (§CORE-17.3c). store is matched to store_code
    by exact address then by an unambiguous leading street-number."""
    addr_to_code, num_to_code, num_counts = {}, {}, {}
    sm = (client.schema("commcalc").table("store_mapping")
          .select("store_code,store_address").eq("org_id", org_id).execute().data) or []
    for r in sm:
        code = (r.get("store_code") or "").strip()
        addr = (r.get("store_address") or "").strip()
        if not (code and addr):
            continue
        addr_to_code[addr.lower()] = code
        nk = _num_key(addr)
        if nk:
            num_counts[nk] = num_counts.get(nk, 0) + 1
            num_to_code.setdefault(nk, code)

    def resolve(store_str):
        s = (store_str or "").strip()
        if not s:
            return None
        c = addr_to_code.get(s.lower())
        if c:
            return c
        nk = _num_key(s)
        if nk and num_counts.get(nk, 0) == 1:    # ambiguous numbers stay unmatched, never mis-merge
            return num_to_code.get(nk)
        return None

    acc = _acc_cfg(client, org_id)
    rows, _sales_tables = _b2b_sales_rows_sourced(
        client, org_id, date, "store,department,category,product_desc,tender_type,ext_price,tax,voided")

    out = {}
    for r in rows:
        if str(r.get("voided") or "").strip().lower() in ("true", "yes", "1", "voided", "void"):
            continue
        code = resolve(r.get("store"))
        if not code:
            continue
        ext = _f(r.get("ext_price"))
        agg = out.setdefault(code, {"acc_gross": 0.0, "cash": 0.0, "card": 0.0,
                                    "other": 0.0, "total": 0.0, "tax": 0.0, "tenders": {}, "_dept_seen": False})
        agg["total"] += ext
        agg["tax"] += _f(r.get("tax"))
        agg[_tender_class(r.get("tender_type"))] += ext
        dept = (r.get("department") or "").strip()
        if dept:
            agg["_dept_seen"] = True
        if _is_acc(dept, r.get("category"), acc, r.get("product_desc")):
            agg["acc_gross"] += ext
        tname = (r.get("tender_type") or "—").strip() or "—"
        agg["tenders"][tname] = round(agg["tenders"].get(tname, 0.0) + ext, 2)

    for a in out.values():
        # tenders_available: the source actually split cash vs card. The Legacy daily feed omits the
        # Tender Type column, so everything lands in 'other' (cash=card=0) — then declared money must
        # NOT be compared against a fabricated $0 (that flags every rep). total<=0 = nothing to recon.
        a["tenders_available"] = bool(a["total"] <= 0 or (a["cash"] + a["card"]) > 0)
        a["dept_available"] = bool(a.pop("_dept_seen", False))  # Department present → accessory recon valid
        for k in ("acc_gross", "cash", "card", "other", "total", "tax"):
            a[k] = round(a[k], 2)
    return out, _sales_tables


# ── Reconciliation: rep-declared closing vs B2B actuals (cash/credit), + the close gate ──────
def _usd(n) -> str:
    return f"${_f(n):,.2f}"


def _b2b_day(client, org_id: str, date: str) -> dict:
    """One day's B2B raw_sales actuals: money per store_code and per (store_code, salesperson),
    plus per-store activation/upgrade counts. has_data=False ⇒ B2B not loaded for that day yet
    (the close gate then treats the rep as recon-pending rather than blocking)."""
    addr_to_code, num_to_code, num_counts = {}, {}, {}
    sm = (client.schema("commcalc").table("store_mapping")
          .select("store_code,store_address").eq("org_id", org_id).execute().data) or []
    for r in sm:
        code = (r.get("store_code") or "").strip()
        addr = (r.get("store_address") or "").strip()
        if not (code and addr):
            continue
        addr_to_code[addr.lower()] = code
        nk = _num_key(addr)
        if nk:
            num_counts[nk] = num_counts.get(nk, 0) + 1
            num_to_code.setdefault(nk, code)

    def resolve(store_str):
        s = (store_str or "").strip()
        if not s:
            return None
        c = addr_to_code.get(s.lower())
        if c:
            return c
        nk = _num_key(s)
        if nk and num_counts.get(nk, 0) == 1:
            return num_to_code.get(nk)
        return None

    from app.modules.commcalc import line_class as _lcls
    acc = _acc_cfg(client, org_id)
    _lr = _line_rules(client, org_id)
    # WHICH SIDE OF THE SALES PAIR ANSWERED is a fact this read knows and every caller used to throw
    # away (§CORE-17.3c). Dereferenced here so a recon row can name the feed its "actual" came from,
    # rather than naming both tables as a provenance claim nothing checked.
    rows, _sales_tables = _b2b_sales_rows_sourced(
        client, org_id, date,
        "store,salesperson,department,category,product_desc,contract_type,trans_id,tender_type,ext_price,voided,trans_type,"
        "serial_1,mdn")
    by_store, by_rep, counts, seen = {}, {}, {}, {}
    # THE COUNT UNIT (2026-09-25) — the same line_class definition as every activation count; the
    # Return skip is the one this loop applies to the counts (voided rows never reach them)
    _units = _lcls.activation_units(
        rows, _lr, skip=lambda r: (str(r.get("voided") or "").strip().lower() in ("true", "yes", "1", "voided", "void")
                                   or str(r.get("trans_type") or "").strip() == "Return"))
    for _ri, r in enumerate(rows):
        if str(r.get("voided") or "").strip().lower() in ("true", "yes", "1", "voided", "void"):
            continue
        code = resolve(r.get("store"))
        if not code:
            continue
        ext = _f(r.get("ext_price"))
        cls = _tender_class(r.get("tender_type"))
        is_acc = _is_acc(r.get("department"), r.get("category"), acc, r.get("product_desc"))
        st = by_store.setdefault(code, {"cash": 0.0, "card": 0.0, "other": 0.0, "acc_gross": 0.0, "total": 0.0})
        st[cls] += ext
        st["total"] += ext
        if is_acc:
            st["acc_gross"] += ext
        sp = (r.get("salesperson") or "").strip()
        rp = by_rep.setdefault((code, sp.lower()),
                               {"cash": 0.0, "card": 0.0, "other": 0.0, "acc_gross": 0.0, "total": 0.0, "salesperson": sp})
        rp[cls] += ext
        rp["total"] += ext
        if is_acc:
            rp["acc_gross"] += ext
        # Activation/upgrade counts from the SAME source + shared classifier (no rigid RPC).
        if str(r.get("trans_type") or "").strip() != "Return":
            _u = _units[_ri]
            ct_cls, _uid = (_u[0], _u[1]) if _u else (None, None)
            s = seen.setdefault(code, {"act": set(), "upg": set()})
            if ct_cls in ("premium", "byod"):
                s["act"].add(_uid)
            elif ct_cls == "upgrade":
                s["upg"].add(_uid)

    # Flag stores/reps whose feed rows carry NO tender split (all in 'other') so the gate treats
    # them as recon-pending instead of blocking on a fabricated $0 cash/card.
    for d in (by_store, by_rep):
        for v in d.values():
            v["tenders_available"] = bool(v["total"] <= 0 or (v["cash"] + v["card"]) > 0)

    for code, s in seen.items():
        counts[code] = {"activations": len(s["act"]), "upgrades": len(s["upg"])}
    return {"has_data": len(rows) > 0, "by_store": by_store, "by_rep": by_rep, "counts": counts,
            # The pair side(s) these figures were actually drawn from — read, never guessed.
            "sales_tables": _sales_tables}


def _rep_b2b(day: dict, store_code: str, emp_name: str):
    """Best B2B money match for a rep at a store (loose name match; sums if several aliases)."""
    matches = [v for (c, _rl), v in day["by_rep"].items()
               if c == store_code and _name_match(emp_name, v.get("salesperson", ""))]
    if not matches:
        return None
    agg = {"cash": 0.0, "card": 0.0, "acc_gross": 0.0, "total": 0.0}
    for m in matches:
        for k in agg:
            agg[k] += m.get(k, 0.0)
    return agg


def _roster_spellings(client, org_id: str) -> dict:
    """{person_key: the roster's spelling} from `storeops.employees` — the name an administrator
    typed, which is the name the owner recognises on a report. Keyed through THE ONE person key
    (§CORE-08) so it answers for a feed that spells the same person differently. Last writer wins
    inside one key, which is harmless: both rows are the same human by definition of the key."""
    out = {}
    try:
        emps = (client.schema("storeops").table("employees").select("name")
                .eq("org_id", org_id).execute().data) or []
        for e in emps:
            nm = (e.get("name") or "").strip()
            if nm:
                out[_person_identity.folded_token_key(nm)] = nm
    except Exception as e:
        print("roster spellings load failed:", e)
    return out


def _who_worked_by_store(client, org_id: str, date: str) -> dict:
    """Who ACTUALLY worked each store on `date`, so the closing checks reality instead of the roster
    (a scheduled rep who never showed shouldn't be dunned for a closing; a rep who sold but wasn't
    scheduled should be). Two independent signals, unioned per store:
      • clocked_in — storeops.timelog punches for the day. The punch's own store_code: PROVEN on live
                     data 2026-10-14 to be where the punch happened and not a home-store stamp — 75
                     of 89 house employees have punches at more than one store since July.
      • sold        — distinct salespeople on that store's B2B sales rows (raw_sales / daily feed),
                      plus the set of user_logins each name transacted under, so a rep who rang
                      sales under a DIFFERENT login than they clocked in on is surfaced for recon.

    THE UNION IS OVER PEOPLE, NOT OVER NAME STRINGS (owner report 2026-10-14: *"why does it show 2
    reps who worked at the store"*). B-1750 on 2026-10-10 had ONE man in it: the punch spells him
    'Simarjyot Singh', the sales feed spells him 'Singh, Simarjyot', and a union of strings reported
    two reps. Both signals now collapse through THE ONE person key (§CORE-08) and are displayed in
    the roster's spelling, so one human is one entry however many ways the feeds spell them.

    THE STORE SIDE IS THE SAME FIX. The punch's store_code went in raw while the sales row's store
    resolved, so a punch stamped 'b-418' bucketed apart from 'B-418' (the live case-fold phantom) and
    its rep vanished from the real store's day. Both signals now key on
    `account.store_identity.store_key` through the shared resolver.

    Returns {store_code: {"clocked_in": set, "sold": set, "logins": {name: set(user_login)},
                          "people": {person_key: {"name","variants","clocked","sold","logins"}}}}.
    `clocked_in` / `sold` hold ONE display name per person — the shape every caller already reads."""
    roster = _roster_spellings(client, org_id)
    try:
        resolve = _addr_resolver(client, org_id)
    except Exception as e:
        print("who-worked store resolver unavailable:", e)
        resolve = None

    # key -> {"variants": set, "clocked": bool, "sold": bool, "logins": set}
    acc = {}

    def _person(code, raw_name):
        key = _person_identity.folded_token_key(raw_name)
        p = acc.setdefault(code, {}).setdefault(
            key, {"variants": set(), "clocked": False, "sold": False, "logins": set()})
        p["variants"].add(str(raw_name).strip())
        return p

    # 1) Clock-ins — the punch's own store, independent of whether B2B is loaded.
    try:
        tl = (client.schema("storeops").table("timelog")
              .select("employee_name,store_code").eq("org_id", org_id)
              .eq("work_date", date).execute().data) or []
        for t in tl:
            code = _store_identity.store_key(resolve, t.get("store_code"))
            nm = (t.get("employee_name") or "").strip()
            if code and nm:
                _person(code, nm)["clocked"] = True
    except Exception as e:
        print("who-worked timelog load failed:", e)

    # 2) B2B sales-by-rep — resolve the raw store string → store_code the same way the money recon does.
    try:
        rows = _b2b_sales_rows(client, org_id, date, "store,salesperson,user_login,voided")
        for r in rows:
            if str(r.get("voided") or "").strip().lower() in ("true", "yes", "1", "voided", "void"):
                continue
            code = _store_identity.store_key(resolve, r.get("store"))
            sp = (r.get("salesperson") or "").strip()
            if not (code and sp):
                continue
            p = _person(code, sp)
            p["sold"] = True
            login = (r.get("user_login") or "").strip()
            if login:
                p["logins"].add(login)
    except Exception as e:
        print("who-worked B2B load failed:", e)

    out = {}
    for code, people in acc.items():
        bucket = {"clocked_in": set(), "sold": set(), "logins": {}, "people": {}}
        for key, p in people.items():
            name = _person_identity.best_spelling(p["variants"], roster,
                                                  _person_identity.folded_token_key)
            if p["clocked"]:
                bucket["clocked_in"].add(name)
            if p["sold"]:
                bucket["sold"].add(name)
            if p["logins"]:
                bucket["logins"][name] = set(p["logins"])
            bucket["people"][key] = {"name": name, "variants": sorted(p["variants"]),
                                     "clocked": p["clocked"], "sold": p["sold"],
                                     "logins": sorted(p["logins"])}
        out[code] = bucket
    return out


def _join_names_and(names: list) -> str:
    """['Jane Doe'] -> 'Jane Doe'; ['Jane Doe','John Smith'] -> 'Jane Doe and John Smith';
    ['A','B','C'] -> 'A, B and C'. Plain-English join for the cash-pickup "who worked" line."""
    names = [n for n in names if n]
    if not names:
        return ""
    if len(names) == 1:
        return names[0]
    if len(names) == 2:
        return f"{names[0]} and {names[1]}"
    return ", ".join(names[:-1]) + f" and {names[-1]}"


def _who_worked_display_by_store(client, org_id: str, date: str) -> dict:
    """Display-ready "who worked" for every store on `date`, built ON TOP of `_who_worked_by_store`
    (the SAME clocked-in ∪ B2B-sold definition DM-Verify already uses — no second/divergent
    classifier here, only presentation). Adds two things `_who_worked_by_store` intentionally doesn't
    carry: the scheduled-roster names for a store with NO actual signal, and email disambiguation for
    a name shared by 2+ roster employees (RULE THREE).

    `worked` HOLDS ONLY PEOPLE WHO ACTUALLY WORKED (owner report 2026-10-14: *"it should only show
    the actual person who worked for all reporting not the one with the home store"*). The roster
    guess used to be returned in that same list, tagged, and every caller rendered the tag or lost
    it — so a report headed "Who worked" showed somebody the schedule merely expected. The two facts
    are now two fields: a caller that reads `worked` CANNOT render a guess as a fact, and one that
    wants the guess asks for `scheduled` and says so.

    Returns {store_code: {"worked": [{"name","email","tag"}],   # actual only: clocked and/or sold
                          "scheduled": [{"name","email","tag"}],# roster, ONLY when nothing actual
                          "source": "actual"|"scheduled"|"none",
                          "summary": <plain-English line>}}.
    `tag` is "clocked", "sold" or "clocked+sold" on `worked`, and "scheduled" on `scheduled`.
    """
    who = _who_worked_by_store(client, org_id, date)

    # Scheduled roster for the day — same query shape _closing_summary_for_date uses (storeops.shifts,
    # is_deleted=False, this exact date). Collapsed through THE ONE person key and keyed on THE ONE
    # store key, for the same reason the actual signals are (§CORE-08): the schedule is typed by a
    # human and spells people its own way too.
    sched_by_store = {}
    try:
        _resolve = _addr_resolver(client, org_id)
    except Exception:
        _resolve = None
    try:
        shifts = (client.schema("storeops").table("shifts").select("store_code,employee_name")
                  .eq("org_id", org_id).eq("is_deleted", False).eq("shift_date", date).execute().data) or []
        for s in shifts:
            sc = _store_identity.store_key(_resolve, s.get("store_code"))
            nm = (s.get("employee_name") or "").strip()
            if sc and nm:
                sched_by_store.setdefault(sc, set()).add(nm)
    except Exception as e:
        print("who-worked-display shifts load failed:", e)

    # Roster name -> email(s), for RULE THREE disambiguation. A name matching 2+ roster employees is
    # genuinely ambiguous from a name-only signal (clocked_in/sold are both name-keyed) — surfaced
    # honestly (both emails shown) rather than guessing which one it was. Keyed through THE ONE person
    # key so a feed spelling finds the roster row an exact-string lookup would miss.
    name_to_emails = {}
    roster_spelling = {}
    try:
        emps = (client.schema("storeops").table("employees").select("name,email")
                .eq("org_id", org_id).execute().data) or []
        for e in emps:
            nm = (e.get("name") or "").strip()
            em = (e.get("email") or "").strip()
            if nm:
                k = _person_identity.folded_token_key(nm)
                roster_spelling[k] = nm
                name_to_emails.setdefault(k, [])
                if em and em not in name_to_emails[k]:
                    name_to_emails[k].append(em)
    except Exception as e:
        print("who-worked-display roster load failed:", e)

    def _rep(name, tag):
        emails = name_to_emails.get(_person_identity.folded_token_key(name), [])
        return {"name": name, "email": (emails[0] if len(emails) == 1 else None),
                "emails": emails if len(emails) > 1 else None, "tag": tag}

    codes = set(who.keys()) | set(sched_by_store.keys())
    out = {}
    for code in codes:
        ww = who.get(code, {})
        clocked = set(ww.get("clocked_in", set()))
        sold = set(ww.get("sold", set()))
        worked_names = sorted(clocked | sold)
        # The schedule, collapsed to one entry per person in the roster's spelling.
        sched_names = sorted({p["name"] for p in _person_identity.collapse(
            sched_by_store.get(code, set()), roster_spelling,
            _person_identity.folded_token_key).values()})
        if worked_names:
            reps = [_rep(n, "clocked+sold" if (n in clocked and n in sold) else
                          ("clocked" if n in clocked else "sold")) for n in worked_names]
            source = "actual"
            summary = f"{_join_names_and(worked_names)} worked today"
            sched_out = []
        elif sched_names:
            reps = []
            source = "scheduled"
            verb = "was" if len(sched_names) == 1 else "were"
            summary = (f"nobody clocked in or rang a sale here; "
                       f"{_join_names_and(sched_names)} {verb} scheduled")
            sched_out = [_rep(n, "scheduled") for n in sched_names]
        else:
            reps = []
            source = "none"
            summary = "no worked-signal recorded"
            sched_out = []
        out[code] = {"worked": reps, "scheduled": sched_out, "source": source, "summary": summary}
    return out


def _pos_term(client, org_id):
    """The tenant's POS name for copy (report_labels.pos_term — the one home; never a vendor spelled here)."""
    from app.modules.commcalc import report_labels as _report_labels
    return _report_labels.pos_term(client, org_id)


def _carrier_term(client, org_id, key):
    """The tenant's own word for a vocabulary key in COPY (report_labels.carrier_term — the one home).

    Sibling of `_pos_term` for the keys that are not the POS ('processor', 'distributor', 'financing').
    Degrades to the registry's NEUTRAL noun, never to another carrier's brand, so no closing payload
    ever has to spell one (harness_carrier_vocab_guard).
    """
    from app.modules.commcalc import report_labels as _report_labels
    return _report_labels.carrier_term(client, org_id, key)[0]


def _money_issues(declared_cash, declared_credit, b2b_cash, b2b_card, tol=1.0, pos="POS") -> list:
    """Apply the close rules: CASH short → block / over → flag; CREDIT over → block / under → flag.
    `pos` is the tenant's POS name for the reason copy (the neutral noun when the caller has none)."""
    out = []
    cv = round(_f(declared_cash) - _f(b2b_cash), 2)
    if cv < -tol:
        out.append({"metric": "cash", "declared": round(_f(declared_cash), 2), "b2b": round(_f(b2b_cash), 2),
                    "variance": cv, "severity": "block", "reason": f"Cash short {_usd(-cv)} vs {pos} sales"})
    elif cv > tol:
        out.append({"metric": "cash", "declared": round(_f(declared_cash), 2), "b2b": round(_f(b2b_cash), 2),
                    "variance": cv, "severity": "flag", "reason": f"Cash over {_usd(cv)} vs {pos} — investigate"})
    rv = round(_f(declared_credit) - _f(b2b_card), 2)
    if rv > tol:
        out.append({"metric": "credit", "declared": round(_f(declared_credit), 2), "b2b": round(_f(b2b_card), 2),
                    "variance": rv, "severity": "block", "reason": f"Credit {_usd(rv)} OVER {pos} card sales"})
    elif rv < -tol:
        out.append({"metric": "credit", "declared": round(_f(declared_credit), 2), "b2b": round(_f(b2b_card), 2),
                    "variance": rv, "severity": "flag", "reason": f"Credit under {_usd(-rv)} vs {pos}"})
    return out


def _gate_row(client, org_id, store_code, date, emp_name, declared_cash, declared_credit, tol=1.0) -> dict:
    """Recon a single rep's close vs the POS feed. Returns {status, block_reasons[], flags[], b2b}. status:
    ok | flagged | blocked | recon_pending (POS sales not loaded / rep not matched → never blocks)."""
    if not store_code:
        return {"status": "recon_pending", "block_reasons": [], "flags": [], "b2b": None}
    day = _b2b_day(client, org_id, date)
    if not day["has_data"]:
        return {"status": "recon_pending", "block_reasons": [], "flags": [], "b2b": None}
    repb = _rep_b2b(day, store_code, emp_name)
    if repb is None:
        return {"status": "recon_pending", "block_reasons": [], "flags": [], "b2b": None}
    if not repb.get("tenders_available", True):
        # The daily feed has no cash/card split for this rep → don't block on a fabricated $0.
        return {"status": "recon_pending", "block_reasons": [], "flags": [], "b2b": None,
                "note": "POS tender split not in the daily feed"}
    issues = _money_issues(declared_cash, declared_credit, repb["cash"], repb["card"], tol, pos=_pos_term(client, org_id))
    blocks = [i["reason"] for i in issues if i["severity"] == "block"]
    flags = [i["reason"] for i in issues if i["severity"] == "flag"]
    return {"status": "blocked" if blocks else ("flagged" if flags else "ok"),
            "block_reasons": blocks, "flags": flags, "b2b": {"cash": repb["cash"], "card": repb["card"]}}


# ══════════════════════════════════════════════════════════════════════════════════════════════════
# ── Envelope Expense Management + Envelope Payouts (EEP) — migrations 506/507 ───────────────────────
# OWNER DIRECTIVE 2026-08-04. Spec: /workspaces/commcalc/docs/specs/envelope-expense-payout.md.
# Money doctrine: nothing here mutates commcalc.rep_commissions or any payout plan/number — this
# section RECORDS CASH MOVEMENTS against numbers computed elsewhere (mod-commission's daily accrual,
# mod-people's clock-in salary-owed) and posts P&L lines ONLY for 'expense'-kind category totals (never
# for payroll/commission-kind lines, which are cash advances). Every table read/write below is
# try/except-guarded so migrations 506/507 not being run yet degrades to an honest empty/no-op state,
# never a 500 on an unrelated page.
# ══════════════════════════════════════════════════════════════════════════════════════════════════

from app.core.internal_call import internal_api_base, self_call_headers, self_call_note

# Dereferenced, never re-spelled: `app.core.internal_call` is the ONE home for the self-call
# base URL and for the headers such a call must carry (index §CORE-16).
CLOSING_INTERNAL_API_BASE = internal_api_base()


# ── Sibling cross-module HTTP calls (mod-commission / mod-people), same pattern as storeops'
#    PTO_INTERNAL_API_BASE -> mod-commission system-line push. Every call is best-effort: a 404 means
#    the sibling package isn't deployed YET (both are being built in parallel per the spec), a timeout/
#    connection error means it's down — EITHER degrades to (None, <note>) / {"posted/pushed": False,...},
#    never a raised exception, so this module's own endpoints stay usable while a sibling package is
#    still in flight. ──
# ⚠️ EVERY sibling call below MUST carry the caller's own bearer token.
# `app/core/tenant_middleware` rejects an unauthenticated request with 401 BEFORE it reaches the route
# handler, so a header-less self-call never runs — it just comes back "401 Unauthorized" and, because
# each helper here is degrade-safe, that surfaced as a quiet note and a **$0 amount** rather than an
# error. Net effect in production: commission_due and salary_due read $0 for every store and the DM
# could not pay anyone from the envelope. Forwarding the CALLER'S token (never a service token) is also
# what keeps the sibling's own span scoping honest — a DM still sees only their stores' figures.
# Same class as the in-process Header()-sentinel 401: adding a gate to a shared route silently breaks
# every internal caller, and it leaves no failure_log row.
def _sib_note(r, what, sibling):
    """404 -> that package isn't deployed; 401/403 -> we called it without (or with a too-narrow)
    token; 409 -> it could not tell which COMPANY the call was for (the 2026-10-24 envelope defect:
    the self-call dropped `x-active-org`, which is now stamped by `self_call_headers`). Naming the
    status is the difference between a 10-minute fix and another blind hunt. ONE HOME:
    `app.core.internal_call.self_call_note` — this wrapper only unpacks the response."""
    return self_call_note(r.status_code, what, sibling)


def _get_commission_accrued(org_id, as_of, employee_key=None, store_code=None, authorization=""):
    url = f"{CLOSING_INTERNAL_API_BASE}/api/v1/commcalc/payout/accrued"
    params = {"org_id": org_id, "as_of": as_of}
    if employee_key:
        params["employee_key"] = employee_key
    if store_code:
        params["store_code"] = store_code
    try:
        r = requests.get(url, params=params, headers=self_call_headers(authorization, org_id), timeout=10)
        note = _sib_note(r, "commission accrual", "mod-commission")
        if note:
            return None, note
        r.raise_for_status()
        return r.json(), None
    except Exception as e:
        return None, f"commission accrual fetch failed ({type(e).__name__}: {e})"


def _get_salary_owed(org_id, start, end, store_code=None, employee_id=None, authorization=""):
    url = f"{CLOSING_INTERNAL_API_BASE}/api/v1/storeops/salary-owed"
    params = {"org_id": org_id, "start": start, "end": end}
    if store_code:
        params["store_code"] = store_code
    if employee_id:
        params["employee_id"] = employee_id
    try:
        r = requests.get(url, params=params, headers=self_call_headers(authorization, org_id), timeout=10)
        note = _sib_note(r, "salary-owed", "mod-people")
        if note:
            return None, note
        r.raise_for_status()
        return r.json(), None
    except Exception as e:
        return None, f"salary-owed fetch failed ({type(e).__name__}: {e})"


def _post_commission_payout(org_id, employee_key, amount, paid_date, store_code, withdrawal_ref,
                            recorded_by, authorization=""):
    url = f"{CLOSING_INTERNAL_API_BASE}/api/v1/commcalc/payout/record"
    body = {"employee_key": employee_key, "amount": amount, "paid_date": paid_date,
            "store_code": store_code, "withdrawal_ref": withdrawal_ref, "recorded_by": recorded_by}
    try:
        r = requests.post(url, params={"org_id": org_id}, json=body,
                          headers=self_call_headers(authorization, org_id), timeout=10)
        if r.status_code in (401, 403):
            # ⚠️ THE DANGEROUS ONE: the cash withdrawal IS persisted by the caller, so an unrecorded
            # payout means the rep's ledger still shows the money owed and they can be paid TWICE.
            return {"posted": False, "status": r.status_code,
                    "note": f"commission payout/record refused the internal call ({r.status_code}) — "
                            "cash was taken but the commission ledger did NOT record it; reconcile before re-paying"}
        if r.status_code == 404:
            return {"posted": False, "status": 404,
                    "note": "commission payout/record endpoint not deployed yet — withdrawal is still persisted"}
        r.raise_for_status()
        data = r.json() if r.content else {}
        return {"posted": True, "status": r.status_code, "data": data}
    except Exception as e:
        return {"posted": False, "status": None,
                "note": f"commission payout push failed ({type(e).__name__}: {e}) — withdrawal is still persisted"}


def _post_salary_advance(org_id, employee_id, amount, paid_date, store_code, withdrawal_ref,
                         recorded_by, authorization=""):
    url = f"{CLOSING_INTERNAL_API_BASE}/api/v1/storeops/salary-advance/record"
    body = {"employee_id": employee_id, "amount": amount, "paid_date": paid_date,
            "store_code": store_code, "withdrawal_ref": withdrawal_ref, "recorded_by": recorded_by}
    try:
        r = requests.post(url, params={"org_id": org_id}, json=body,
                          headers=self_call_headers(authorization, org_id), timeout=10)
        if r.status_code in (401, 403):
            # Same double-pay exposure as the commission twin above — cash out, ledger unaware.
            return {"posted": False, "status": r.status_code,
                    "note": f"salary-advance/record refused the internal call ({r.status_code}) — "
                            "cash was taken but the salary ledger did NOT record it; reconcile before re-paying"}
        if r.status_code == 404:
            return {"posted": False, "status": 404,
                    "note": "salary-advance/record endpoint not deployed yet — withdrawal is still persisted"}
        r.raise_for_status()
        data = r.json() if r.content else {}
        return {"posted": True, "status": r.status_code, "data": data}
    except Exception as e:
        return {"posted": False, "status": None,
                "note": f"salary advance push failed ({type(e).__name__}: {e}) — withdrawal is still persisted"}


# ── Expense categories (mig 506) — lazy-seeded 5 presets, admin-editable ────────────────────────────
@router.get("/expense-categories")
def get_expense_categories(org_id: str = ORG_ID):
    """The org's Daily-Closing expense categories (lazy-seeded 5 presets on first call). Consumed by
    the rep submit form's category picker, the DM verify approve panel, and the admin config page."""
    require_org(org_id)
    rows = expense_config.load_categories(sb(), org_id, active_only=False)
    return {"categories": rows, "kinds": list(expense_config.KINDS)}


class PutExpenseCategoriesIn(LaxModel):
    categories: Any = None


@router.put("/expense-categories")
def put_expense_categories(payload: PutExpenseCategoriesIn, org_id: str = ORG_ID, authorization: str = Header(default="")):
    """Full-replace-by-upsert save (the admin page always sends the complete edited list — mirrors
    tender-config/count-config). A row with an `id` updates in place; one without gets a new id. Never
    deletes — deactivating (is_active=false) is how a tenant retires a category without breaking the
    FK on every already-posted commcalc.closing_expense row that references it."""
    client = sb()
    if not _can_edit_closing_setting(_caller_perms(client, authorization)):
        raise HTTPException(403, "Editing expense categories is permission-restricted.")
    cats = payload.categories or []
    ups, news = [], []
    for i, c in enumerate(cats):
        name = (c.get("name") or "").strip()
        if not name:
            continue
        row = {"org_id": org_id, "name": name, "kind": expense_config._normalize_kind(c.get("kind")),
               "is_preset": bool(c.get("is_preset")), "is_active": c.get("is_active", True) is not False,
               "sort_order": c.get("sort_order", i), "updated_at": _now()}
        if c.get("id"):
            row["id"] = c["id"]
            ups.append(row)
        else:
            news.append(row)
    try:
        if ups:
            sb().schema("commcalc").table(expense_config.TABLE).upsert(ups, on_conflict="id").execute()
        if news:
            sb().schema("commcalc").table(expense_config.TABLE).insert(news).execute()
    except Exception as e:
        raise HTTPException(500, f"could not save expense categories (run migration 506?): {e}")
    return {"ok": True, "saved": len(ups) + len(news)}


# ── closing_expense line items (mig 506) ─────────────────────────────────────────────────────────
@router.get("/expenses")
def list_expenses(date_from: str = "", date_to: str = "", store: str = "", stores: str = "",
                  status: str = "", category_id: str = "", employee_id: str = "",
                  authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Categorized expense lines, filterable — powers the DM verify panel, the DM execution page's
    'approved unpaid' list, and the Expenses report (RULE FIVE filters). Manager-span gated."""
    require_org(org_id)
    client = sb()
    q = client.schema("commcalc").table("closing_expense").select("*").eq("org_id", org_id)
    if date_from:
        q = q.gte("close_date", date_from)
    if date_to:
        q = q.lte("close_date", date_to)
    if status:
        q = q.eq("status", status)
    if category_id:
        q = q.eq("category_id", category_id)
    if employee_id:
        q = q.eq("employee_id", employee_id)
    store_set = {s.strip().upper() for s in stores.split(",") if s.strip()}
    if store.strip():
        store_set.add(store.strip().upper())
    if len(store_set) == 1:
        q = q.eq("store_code", next(iter(store_set)))
    try:
        rows = q.order("close_date", desc=True).limit(10000).execute().data or []
    except Exception as e:
        return {"rows": [], "error": f"closing_expense not available (run migration 506?): {e}"}
    if len(store_set) > 1:
        rows = [r for r in rows if (r.get("store_code") or "").upper() in store_set]
    from app.modules.storeops.router import scope_keyset, in_keyset
    ks = scope_keyset(authorization, org_id)
    if ks is not None:
        rows = [r for r in rows if in_keyset(ks, r.get("store_code"))]
    total = round(sum(_f(r.get("amount")) for r in rows), 2)
    return {"rows": rows, "count": len(rows), "total": total}


def _validate_expense_line(client, org_id, line: dict) -> dict:
    """One expense-line payload -> a clean insertable dict, or raises HTTPException(400,...). Snapshots
    category kind/name so a later rename/kind-change never retroactively changes an already-posted
    line's behaviour/display."""
    cat_id = (line.get("category_id") or "").strip()
    cat = expense_config.category_by_id(client, org_id, cat_id) if cat_id else None
    if not cat:
        raise HTTPException(400, f"Unknown expense category ({cat_id or 'none supplied'}). Pick one from the list.")
    amt = _money(line.get("amount"))
    if amt <= 0:
        raise HTTPException(400, "Expense amount must be greater than zero.")
    desc = (line.get("description") or "").strip()
    if not desc:
        raise HTTPException(400, "A description is required for every expense line.")
    kind = expense_config._normalize_kind(cat.get("kind"))
    emp_id = (line.get("employee_id") or "").strip() or None
    emp_name = (line.get("employee_name") or "").strip() or None
    if kind in ("payroll", "commission") and not emp_id:
        raise HTTPException(400, f"'{cat.get('name')}' requires picking an employee.")
    return {"category_id": cat.get("id"), "category_kind": kind, "category_name": cat.get("name"),
            "amount": amt, "description": desc, "employee_id": emp_id, "employee_name": emp_name}


class CreateExpenseLineIn(LaxModel):
    close_date: Any = None
    store_code: Any = None
    closing_row_id: Any = None
    created_by: Any = None
    category_id: Any = None
    amount: Any = None
    description: Any = None
    employee_id: Any = None
    employee_name: Any = None


@router.post("/expense")
def create_expense_line(payload: CreateExpenseLineIn, org_id: str = ORG_ID, authorization: str = Header(default="")):
    """Standalone expense-line entry (a manager logging a store-level expense not tied to any one
    rep's own closing submission — closing_row_id stays NULL). The rep-submit-flow path (categorized
    lines attached to a fresh daily_closing row) is handled inline inside POST /closing/row instead —
    see `_insert_expense_lines` below, which this endpoint also uses."""
    # Lazily imported, the way every other span-asking function in this file does it (the storeops
    # router is a heavy import and a module-level one would be circular).
    from app.modules.storeops.router import scope_keyset
    require_org(org_id)
    close_date = _date(payload.close_date)
    if not close_date:
        raise HTTPException(400, "valid close_date required")
    client = sb()
    # A CLOSED STORE TAKES NO NEW EXPENSE (owner directive 2026-12-16, index §CORE-94). The same one
    # home the closing form asks, so the two cannot disagree about what a closure means — and asked
    # on the SERVER, because hiding the option in the picker leaves this POST reachable without it
    # (house security checklist, item 3). 409 with the home's own sentence, never a bare 403.
    _closed_why = _store_open.refusal_for(payload.store_code,
                                          _store_open.open_index(client, org_id))
    if _closed_why:
        raise HTTPException(409, _closed_why)
    # ★ §CORE-104 ★ A store expense line lands in that store's P&L, and until 2026-12-19 the store
    # came from the request body with nothing asking whether it was the caller's. Asked HERE, ahead
    # of the category and amount validation, so a caller naming a store they may not see is refused
    # before any other answer. `own_store` is deliberately EMPTY: this table has always stored NULL
    # when no store was named, and filling one in would change booked money rather than merely
    # refuse an attack.
    _filing_store = _filing.require_filing_store(
        scope_keyset(authorization, org_id), payload.store_code,
        own_store="", unnamed=_filing.UNNAMED_ALLOW) or None
    # _validate_expense_line is a shared dict-based helper (also called with nested rows from
    # create_row); hand it the line fields as a plain dict so its `.get()` reads still work.
    clean = _validate_expense_line(client, org_id, {
        "category_id": payload.category_id, "amount": payload.amount, "description": payload.description,
        "employee_id": payload.employee_id, "employee_name": payload.employee_name})
    row = {"org_id": org_id,
           "store_code": _filing_store,
           "close_date": close_date, "closing_row_id": (payload.closing_row_id or "").strip() or None,
           "status": "pending",
           "created_by": _acting.audited_actor_label(claimed=payload.created_by),
           **clean}
    try:
        r = client.schema("commcalc").table("closing_expense").insert(row).execute()
    except Exception as e:
        raise HTTPException(500, f"could not save expense line (run migration 506?): {e}")
    saved = (r.data[0] if r.data else row)
    _intimate_expense_line(org_id, saved)
    return {"ok": True, "row": saved}


def _insert_expense_lines(client, org_id, store_code, close_date, closing_row_id, lines, created_by=None):
    """Validate + insert a batch of expense lines (used by POST /closing/row's `expense_lines`).
    All-or-nothing: validates every line BEFORE inserting any, so a bad line in the middle of the
    batch never leaves a partial write. Returns the inserted rows (or [] if `lines` is empty/absent).
    Never raises on a missing/un-migrated table — degrades to [] with the row's own submit unaffected
    (the legacy expense_amount/expense_description fields on daily_closing keep working either way)."""
    if not lines:
        return []
    cleaned = [_validate_expense_line(client, org_id, ln) for ln in lines]
    rows = [{"org_id": org_id, "store_code": store_code, "close_date": close_date,
             "closing_row_id": closing_row_id, "status": "pending", "created_by": created_by, **c}
            for c in cleaned]
    try:
        r = client.schema("commcalc").table("closing_expense").insert(rows).execute()
        saved = r.data or rows
        for sr in saved:
            _intimate_expense_line(org_id, sr)
        return saved
    except Exception as e:
        print(f"WARN closing_expense insert failed (run migration 506?): {e}")
        return []


def _push_expense_category_pl(client, org_id, period, category_id, category_name, authorization=""):
    """Recompute + push the WHOLE per-store aggregate of APPROVED 'expense'-kind lines for
    (org, period, category) to mod-commission's Store Expenses system-line receiver. Idempotent full
    recompute (never an incremental delta) — the receiver already replaces-by-source_key, so re-running
    this after any approve/reject/edit in the period can never drift or double-count. NEVER called for
    payroll/commission-kind categories (money doctrine — those are cash advances, not P&L)."""
    try:
        rows = (client.schema("commcalc").table("closing_expense").select("store_code,amount,close_date")
                .eq("org_id", org_id).eq("status", "approved").eq("category_id", category_id)
                .execute().data) or []
    except Exception as e:
        return {"pushed": False, "note": f"Closing expenses could not be read: {e}"}
    by_store = {}
    for r in rows:
        cd = str(r.get("close_date") or "")
        if cd[:7] != period:
            continue
        sc = (r.get("store_code") or "").strip()
        if not sc:
            continue
        by_store[sc] = round(by_store.get(sc, 0.0) + _f(r.get("amount")), 2)
    cells = [{"store": sc, "amount": amt} for sc, amt in by_store.items()]
    url = f"{CLOSING_INTERNAL_API_BASE}/api/v1/commcalc/expenses/{period}/system-line"
    body = {"source_key": f"closing_expense:{category_id}", "label": category_name, "cells": cells}
    try:
        resp = requests.post(url, params={"org_id": org_id}, json=body,
                             headers=self_call_headers(authorization, org_id), timeout=10)
        if resp.status_code == 404:
            return {"pushed": False, "status": 404, "note": "system-line endpoint not deployed yet"}
        if resp.status_code in (401, 403):
            # An approved store expense that never reaches the receiver is simply ABSENT from the P&L —
            # the period looks cheaper than it was, with nothing on screen to say a push was refused.
            return {"pushed": False, "status": resp.status_code,
                    "note": f"system-line receiver refused the internal call ({resp.status_code}) — "
                            "this category is NOT on the P&L for the period"}
        resp.raise_for_status()
        return {"pushed": True, "status": resp.status_code, "stores": len(cells)}
    except Exception as e:
        return {"pushed": False, "status": None, "note": f"push failed ({type(e).__name__}: {e})"}


def _apply_expense_line_decision(client, org_id, row, status, decided_by):
    """Apply an approve/reject to ONE categorized closing_expense line and, on an 'expense'-kind
    APPROVAL, push that category's updated P&L total for the line's period. This is the ONE shared
    money/P&L effect — the /closing/expense/{id}/decide endpoint AND the unified approvals engine
    adapter (approvals/adapters/closing_expense.py) both call it, so an inbox decision and a
    closing-management-board decision are byte-identical (amounts, account routing, and P&L math are
    never re-implemented). Caller guards the line is still pending. Returns the P&L-push result dict
    (or None when no push applies)."""
    expense_id = row.get("id")
    upd = {"status": status, "approved_by": decided_by, "approved_at": _now(), "updated_at": _now()}
    (client.schema("commcalc").table("closing_expense").update(upd)
     .eq("org_id", org_id).eq("id", expense_id).execute())
    pl = None
    if status == "approved" and row.get("category_kind") == "expense" and row.get("category_id"):
        period = str(row.get("close_date") or "")[:7]
        try:
            pl = _push_expense_category_pl(client, org_id, period, row["category_id"], row.get("category_name"))
        except Exception as e:
            pl = {"pushed": False, "note": str(e)}
    return pl


def _intimate_expense_line(org_id, row):
    """Raise (idempotently) an intimation approval_request for a freshly-created PENDING expense line so
    it surfaces in the unified Approvals inbox alongside the legacy closing-management board. Best-effort;
    never raises (an approvals miss must not fail a closing submit)."""
    try:
        if (row.get("status") or "pending") != "pending" or not row.get("id"):
            return
        from app.modules.approvals import engine as _approvals
        amt = _f(row.get("amount"))
        store = (row.get("store_code") or "").strip() or None
        who = row.get("employee_name") or row.get("created_by")
        title = f"Store expense ${amt:.2f}"
        if row.get("category_name"):
            title += f" — {row['category_name']}"
        if store:
            title += f" at {store}"
        _approvals.create_request(
            org_id, type="closing_expense", source_table="closing_expense", source_id=row.get("id"),
            title=title, summary=(row.get("description") or None),
            payload={"amount": amt, "category_id": row.get("category_id"),
                     "category_name": row.get("category_name"),
                     "close_date": str(row.get("close_date") or "")},
            requested_by=row.get("created_by"), requested_by_name=who,
            store_code=store, priority="normal")
    except Exception:
        pass


class DecideExpenseLineIn(LaxModel):
    status: Any = None
    decided_by: Any = None


@router.post("/expense/{expense_id}/decide")
def decide_expense_line(expense_id: str, payload: DecideExpenseLineIn, org_id: str = ORG_ID,
                        authorization: str = Header(default="")):
    """DM/manager decides ONE categorized expense line — approve or reject. Body: {status: 'approved'
    |'rejected', decided_by?}. Extends the existing single-checkbox approve affordance (POST
    /closing/expense/approve, unchanged, still governs the legacy mig-109 expense_amount field) to the
    new categorized-line model. On an 'expense'-kind approval, best-effort pushes that category's
    updated P&L total for the line's period immediately (never blocks the response on the push).

    Also syncs the linked unified approval_request (engine type 'closing_expense') so the central
    Approvals inbox reflects a decision made on this legacy board."""
    client = sb()
    if not _can_mgmt_review(_caller_perms(client, authorization)):
        raise HTTPException(403, "Approving expenses is management-restricted.")
    status = (payload.status or "").strip().lower()
    if status not in ("approved", "rejected"):
        raise HTTPException(400, "status must be 'approved' or 'rejected'")
    try:
        rows = (client.schema("commcalc").table("closing_expense").select("*")
                .eq("org_id", org_id).eq("id", expense_id).limit(1).execute().data) or []
    except Exception as e:
        raise HTTPException(500, f"could not read expense line (run migration 506?): {e}")
    if not rows:
        raise HTTPException(404, "expense line not found")
    row = rows[0]
    decided_by = (payload.decided_by or _caller_email(client, authorization) or "manager")
    pl = _apply_expense_line_decision(client, org_id, row, status, decided_by)
    try:
        from app.modules.approvals import engine as _approvals
        _approvals.sync_source_decision(org_id, type="closing_expense", source_table="closing_expense",
                                        source_id=expense_id,
                                        decision=("approve" if status == "approved" else "deny"),
                                        actor=decided_by)
    except Exception:
        pass
    return {"ok": True, "id": expense_id, "status": status, "pl_push": pl}


@router.post("/expense-pl-sweep/run")
def expense_pl_sweep_run(org_id: str = ORG_ID):
    """Manual/testing trigger — recompute + push EVERY 'expense'-kind category's P&L total for the
    current + prior 2 periods (covers the month-boundary late-approval gap, same class of issue as the
    daily sales feed's derive-only-current-period bug)."""
    return _run_expense_pl_sweep(org_id)


@router.post("/expense-pl-sweep/run-due")
def expense_pl_sweep_run_due(x_notify_secret: str = Header(default="")):
    """pg_cron entrypoint (NOTIFY_RUN_SECRET) — nightly, across every tenant. Idempotent (full
    recompute per category+period), safe to re-run."""
    if not verify_notify_secret(x_notify_secret):
        raise HTTPException(403, "forbidden")
    client = sb()
    try:
        orgs = sorted({t.get("org_id") for t in
                      (client.schema("storeops").table("tenants").select("org_id").execute().data or [])
                      if t.get("org_id")})
    except Exception:
        orgs = []
    results = {oid: _run_expense_pl_sweep(oid) for oid in orgs}
    return {"orgs": len(orgs), "results": results}


def _sweep_periods(n=3):
    today = datetime.now(timezone.utc).date()
    out, y, m = [], today.year, today.month
    for _ in range(n):
        out.append(f"{y:04d}-{m:02d}")
        m -= 1
        if m == 0:
            m, y = 12, y - 1
    return out


def _run_expense_pl_sweep(org_id: str):
    client = sb()
    try:
        cats = (client.schema("commcalc").table(expense_config.TABLE).select("id,name,kind")
                .eq("org_id", org_id).eq("kind", "expense").execute().data) or []
    except Exception as e:
        return {"pushed": [], "error": str(e)}
    out = []
    for period in _sweep_periods():
        for c in cats:
            r = _push_expense_category_pl(client, org_id, period, c["id"], c.get("name") or "")
            out.append({"period": period, "category": c.get("name"), **r})
    return {"pushed": out}


# ── Envelope payout config (mig 507) — what may be taken from the envelope + on what cadence ────────
_ENVELOPE_CFG_DEFAULT = {
    "take_commission": True, "take_salary": True, "take_expenses": True,
    "commission_cadence": "weekly", "commission_anchor": None, "commission_anchor_date": None,
    "salary_cadence": "weekly", "salary_anchor": None, "salary_anchor_date": None,
    # Q15 (OWNER DIRECTIVE 2026-08-04): fewest-envelopes stays the objective; this only picks the
    # TIE-BREAK order (see envelope.select_envelopes) — 'oldest_first' | 'newest_first'.
    "order_preference": "oldest_first",
    # BUG FIX (owner-reported 2026-08-07, mig 510): OFF by default — a tenant opts IN to hard-require
    # an envelope photo on any closing that declares cash > 0. Enforced in POST /closing/row (create_row).
    "require_photo_if_cash": False,
}


def _envelope_config(client, org_id, store_code=None) -> dict:
    """Merged config: the org default row (store_code IS NULL), overridden field-by-field by a
    per-store row when one exists. Missing table/rows -> the coded default (matches the spec's stated
    defaults: everything ON, weekly cadence) — degrades gracefully pre-migration 507."""
    cfg = dict(_ENVELOPE_CFG_DEFAULT)
    try:
        rows = (client.schema("commcalc").table("envelope_payout_config").select("*")
                .eq("org_id", org_id).execute().data) or []
    except Exception:
        return cfg
    org_row = next((r for r in rows if not r.get("store_code")), None)
    if org_row:
        cfg.update({k: org_row.get(k, cfg[k]) for k in cfg})
    if store_code:
        store_row = next((r for r in rows if (r.get("store_code") or "").upper() == store_code.upper()), None)
        if store_row:
            cfg.update({k: store_row.get(k, cfg[k]) for k in cfg if store_row.get(k) is not None})
    return cfg


@router.get("/envelope-config")
def get_envelope_config(store_code: str = "", org_id: str = ORG_ID):
    require_org(org_id)
    client = sb()
    merged = _envelope_config(client, org_id, store_code or None)
    try:
        rows = (client.schema("commcalc").table("envelope_payout_config").select("*")
                .eq("org_id", org_id).execute().data) or []
    except Exception:
        rows = []
    return {"effective": merged, "org_default": next((r for r in rows if not r.get("store_code")), None),
            "store_overrides": [r for r in rows if r.get("store_code")]}


class PutEnvelopeConfigIn(LaxModel):
    store_code: Any = None
    take_commission: Any = True
    take_salary: Any = True
    take_expenses: Any = True
    commission_cadence: Any = None
    commission_anchor: Any = None
    commission_anchor_date: Any = None
    salary_cadence: Any = None
    salary_anchor: Any = None
    salary_anchor_date: Any = None
    order_preference: Any = None
    require_photo_if_cash: Any = None
    updated_by: Any = None


@router.put("/envelope-config")
def put_envelope_config(payload: PutEnvelopeConfigIn, org_id: str = ORG_ID, authorization: str = Header(default="")):
    """Body: {store_code: null|"S123", take_commission, take_salary, take_expenses,
    commission_cadence, commission_anchor, commission_anchor_date, salary_cadence, salary_anchor,
    salary_anchor_date, order_preference('oldest_first'|'newest_first', Q15),
    require_photo_if_cash (bool, mig 510, default False — hard-require an envelope photo on any
    closing declaring cash > 0, enforced in POST /closing/row)}. store_code null/absent saves the
    ORG DEFAULT row; a real code upserts that store's override."""
    client = sb()
    if not _can_edit_closing_setting(_caller_perms(client, authorization)):
        raise HTTPException(403, "Editing envelope payout configuration is permission-restricted.")
    store_code = (payload.store_code or "").strip() or None
    row = {"org_id": org_id, "store_code": store_code,
           "take_commission": payload.take_commission is not False,
           "take_salary": payload.take_salary is not False,
           "take_expenses": payload.take_expenses is not False,
           "commission_cadence": (payload.commission_cadence or "weekly").strip().lower(),
           "commission_anchor": payload.commission_anchor,
           "commission_anchor_date": payload.commission_anchor_date or None,
           "salary_cadence": (payload.salary_cadence or "weekly").strip().lower(),
           "salary_anchor": payload.salary_anchor,
           "salary_anchor_date": payload.salary_anchor_date or None,
           "order_preference": (payload.order_preference or "oldest_first").strip().lower(),
           # BUG FIX 2026-08-07 (mig 510) — explicit opt-IN only; default false, never inferred true.
           "require_photo_if_cash": payload.require_photo_if_cash is True,
           # §CORE-79: the SERVER's answer first; the claim is passed only to be ignored
           "updated_by": _acting.audited_actor(
               claimed=payload.updated_by, authorization=authorization)
           or _caller_email(client, authorization) or None,
           "updated_at": _now()}
    if row["commission_cadence"] not in ("daily", "weekly", "biweekly", "monthly"):
        raise HTTPException(400, "commission_cadence must be daily|weekly|biweekly|monthly")
    if row["salary_cadence"] not in ("daily", "weekly", "biweekly", "monthly"):
        raise HTTPException(400, "salary_cadence must be daily|weekly|biweekly|monthly")
    if row["order_preference"] not in ("oldest_first", "newest_first"):
        raise HTTPException(400, "order_preference must be oldest_first|newest_first")
    try:
        # Upsert-by-value since the unique index is on (org_id, COALESCE(store_code,'')) — PostgREST
        # can't target a COALESCE expression on_conflict, so emulate: delete-then-insert this one key.
        d = client.schema("commcalc").table("envelope_payout_config").delete().eq("org_id", org_id)
        d = d.is_("store_code", "null") if store_code is None else d.eq("store_code", store_code)
        d.execute()
        try:
            client.schema("commcalc").table("envelope_payout_config").insert(row).execute()
        except Exception:
            # mig 510 (require_photo_if_cash column) not yet run -> drop it first and retry (keeps
            # order_preference/mig 508 intact if that one already ran) — additive/degrade-gracefully.
            try:
                row2 = dict(row); row2.pop("require_photo_if_cash", None)
                client.schema("commcalc").table("envelope_payout_config").insert(row2).execute()
                row = row2
            except Exception:
                # mig 508 (order_preference) ALSO not yet run -> drop both optional columns and retry;
                # never fail the whole config save over a not-yet-migrated column (Q15 doctrine).
                row.pop("order_preference", None)
                row.pop("require_photo_if_cash", None)
                client.schema("commcalc").table("envelope_payout_config").insert(row).execute()
    except Exception as e:
        raise HTTPException(500, f"could not save envelope config (run migration 507/508/510?): {e}")
    return {"ok": True, "store_code": store_code}


# ── GET /closing/payout-due — merges commission accrued + salary owed + approved-unpaid expenses ────
@router.get("/payout-due")
def payout_due(store_code: str = "", as_of: str = "", org_id: str = ORG_ID,
              authorization: str = Header(default="")):
    """What cash the envelope owes out TODAY, per the org/store's cadence config. Merges 3 sources
    (each independently degrade-safe — a sibling 404 shows as an empty section + note, never a 500):
      commission_due  — mod-commission's daily-accrual unpaid balance, gated by cadence_due
      salary_due      — mod-people's clock-in salary-owed balance, gated by cadence_due
      expenses_due    — this module's own APPROVED + unpaid closing_expense lines (always 'due' —
                        an approved expense is payable the moment it's approved, no cadence gate)
    """
    require_org(org_id)
    client = sb()
    from app.modules.storeops.router import scope_keyset, in_keyset
    ks = scope_keyset(authorization, org_id)
    if store_code and ks is not None and not in_keyset(ks, store_code):
        raise HTTPException(403, "That store is outside your scope.")
    d = _date(as_of) or _biz_today_iso()
    cfg = _envelope_config(client, org_id, store_code or None)
    notes = []

    commission_due, commission_employees = 0.0, []
    if cfg["take_commission"]:
        data, err = _get_commission_accrued(org_id, d, store_code=store_code or None,
                                            authorization=authorization)
        if err:
            notes.append(f"commission: {err}")
        elif data:
            for e in (data.get("employees") or []):
                # mod-commission cross-module contract update (agent/commission/accrual-owner-answers,
                # 2026-08-04): prefer `due_now` (already floored at 0, cycle-aware per Q19's cycle-reset
                # semantics, and net of any auto-netted prior over-advance per Q14's over_advance_mode)
                # when the sibling package sends it; fall back to `unpaid_balance` for an older deploy
                # or a degrade response that only has the legacy field. due_now <= unpaid_balance always
                # (never a bigger number), so this can only ever REDUCE what the envelope thinks is due,
                # never inflate it — no over-payment risk either way.
                bal = _f(e.get("due_now")) if e.get("due_now") is not None else _f(e.get("unpaid_balance"))
                due, amt = _envelope.cadence_due(cfg["commission_cadence"], cfg["commission_anchor"],
                                                 cfg["commission_anchor_date"], d, bal)
                if due and amt > 0:
                    commission_due = round(commission_due + amt, 2)
                    commission_employees.append({"employee_key": e.get("employee_key"), "name": e.get("name"),
                                                 "amount": amt, "store_codes": e.get("store_codes"),
                                                 "components": e.get("components")})

    salary_due, salary_employees = 0.0, []
    if cfg["take_salary"]:
        # 60-day lookback window so `balance` reflects the FULL unpaid-to-date snapshot, not just today
        # (matches how commission's own `unpaid_balance` is already a running total, not a single day).
        win_start = (dateparser.parse(d) - timedelta(days=60)).date().isoformat()
        data, err = _get_salary_owed(org_id, win_start, d, store_code=store_code or None,
                                     authorization=authorization)
        if err:
            notes.append(f"salary: {err}")
        elif data:
            _salary_emps = data if isinstance(data, list) else (data.get("employees") or [])
            for e in _salary_emps:
                bal = _f((e or {}).get("balance"))
                due, amt = _envelope.cadence_due(cfg["salary_cadence"], cfg["salary_anchor"],
                                                 cfg["salary_anchor_date"], d, bal)
                if due and amt > 0:
                    salary_due = round(salary_due + amt, 2)
                    salary_employees.append({"employee_id": (e or {}).get("employee_id"),
                                             "name": (e or {}).get("name"), "amount": amt})

    exp_rows, exp_due = [], 0.0
    if cfg["take_expenses"]:
        try:
            q = (client.schema("commcalc").table("closing_expense").select("*")
                 .eq("org_id", org_id).eq("status", "approved").eq("paid", False))
            if store_code:
                q = q.eq("store_code", store_code)
            rows = q.limit(5000).execute().data or []
            if ks is not None:
                rows = [r for r in rows if in_keyset(ks, r.get("store_code"))]
            exp_rows = rows
            exp_due = round(sum(_f(r.get("amount")) for r in rows), 2)
        except Exception as e:
            notes.append(f"expenses: the expense lines could not be read: {e}")

    total = round(commission_due + salary_due + exp_due, 2)
    return {"as_of": d, "store_code": store_code or None, "config": cfg,
            "commission_due": commission_due, "commission_employees": commission_employees,
            "salary_due": salary_due, "salary_employees": salary_employees,
            "expenses_due": exp_due, "expense_lines": exp_rows,
            "total_cash_required": total, "notes": notes}


# ── GET /closing/envelope-plan — fewest-envelopes SMART selection ───────────────────────────────────
@router.get("/envelope-plan")
def envelope_plan(store_code: str = "", as_of: str = "", required_amount: float = None,
                  org_id: str = ORG_ID, authorization: str = Header(default="")):
    """Given a cash requirement (explicit `required_amount`, else computed from GET /closing/payout-due
    for the same store/date), pick the FEWEST open envelopes that cover it (see envelope.select_envelopes
    for the algorithm + scratchpad/prove_envelope.py for the proof). An "open envelope" = a daily_closing
    row with declared cash and net envelope_available > 0 (not yet fully withdrawn/picked up)."""
    require_org(org_id)
    client = sb()
    from app.modules.storeops.router import scope_keyset, in_keyset
    ks = scope_keyset(authorization, org_id)
    if store_code and ks is not None and not in_keyset(ks, store_code):
        raise HTTPException(403, "That store is outside your scope.")
    d = _date(as_of) or _biz_today_iso()
    if required_amount is None:
        pd_data = payout_due(store_code=store_code, as_of=d, org_id=org_id, authorization=authorization)
        required_amount = pd_data["total_cash_required"]

    try:
        q = (client.schema("commcalc").table("daily_closing")
             .select("id,store_code,store_name,store_address,employee_name,close_date,t_cash,store_cash,epay_on_cash")
             .eq("org_id", org_id).lte("close_date", d))
        if store_code:
            q = q.eq("store_code", store_code)
        rows = q.limit(5000).execute().data or []
    except Exception as e:
        raise HTTPException(500, f"could not read daily_closing: {e}")
    if ks is not None:
        rows = [r for r in rows if in_keyset(ks, r.get("store_code"), r.get("store_address"))]
    store_codes = sorted({r.get("store_code") for r in rows if r.get("store_code")})
    exp_by_row, exp_by_sd = _envelope.approved_expense_totals(client, org_id, store_codes=store_codes)
    wd_by_row, wd_by_sd = _envelope.withdrawal_totals(client, org_id, store_codes=store_codes)

    envelopes = []
    for r in rows:
        gross = _f(r.get("t_cash")) or _f(r.get("store_cash"))
        avail = _envelope.net_row(gross, r.get("id"), exp_by_row, wd_by_row)
        if avail <= 0:
            continue
        envelopes.append({"closing_row_id": r.get("id"), "store_code": r.get("store_code"),
                          "store_name": r.get("store_address") or r.get("store_name"),
                          "employee_name": r.get("employee_name"), "close_date": str(r.get("close_date")),
                          "gross_cash": round(gross, 2), "available": avail})
    cfg = _envelope_config(client, org_id, store_code or None)
    plan = _envelope.select_envelopes(envelopes, required_amount, order_preference=cfg.get("order_preference", "oldest_first"))
    return {"as_of": d, "store_code": store_code or None, "required_amount": plan["required"],
            "open_envelopes": len(envelopes), "picks": plan["picks"], "total_taken": plan["total_taken"],
            "shortfall": plan["shortfall"], "order_preference": cfg.get("order_preference", "oldest_first")}


# ── POST /closing/envelope-withdrawal — DM execution: record cash taken from ONE envelope ───────────
class RecordEnvelopeWithdrawalIn(LaxModel):
    store_code: Any = None
    close_date: Any = None
    closing_row_id: Any = None
    amount: Any = None
    purpose: Any = None
    expense_id: Any = None
    employee_id: Any = None
    employee_name: Any = None
    remaining_after: Any = None
    notes: Any = None
    taken_by: Any = None


@router.post("/envelope-withdrawal")
def record_envelope_withdrawal(payload: RecordEnvelopeWithdrawalIn, org_id: str = ORG_ID, authorization: str = Header(default="")):
    """Body: {store_code, close_date, closing_row_id, amount, purpose('commission_payout'|
    'salary_payout'|'expense'|'other'), expense_id?, employee_id?, employee_name?, remaining_after?,
    notes?, taken_by?}. Writes the envelope_withdrawal row (org-stamped), then best-effort:
      purpose='expense' + expense_id  -> marks that closing_expense row paid=true
      purpose='commission_payout'     -> calls mod-commission POST /commcalc/payout/record
      purpose='salary_payout'         -> calls mod-people POST /storeops/salary-advance/record
    A sibling-call failure/404 is reported in the response but NEVER rolls back the withdrawal write —
    the cash physically left the envelope; that fact must be durable even if the downstream ledger push
    needs a retry."""
    require_org(org_id)
    client = sb()
    if not _can_mgmt_review(_caller_perms(client, authorization)):
        raise HTTPException(403, "Recording an envelope withdrawal is management-restricted.")
    close_date = _date(payload.close_date)
    if not close_date:
        raise HTTPException(400, "valid close_date required (the ENVELOPE's own close_date)")
    amount = _money(payload.amount)
    if amount <= 0:
        raise HTTPException(400, "amount must be greater than zero")
    purpose = (payload.purpose or "other").strip().lower()
    if purpose not in ("commission_payout", "salary_payout", "expense", "other"):
        raise HTTPException(400, "purpose must be one of commission_payout|salary_payout|expense|other")
    taken_by = _acting.audited_actor_label(server_label="DM", claimed=payload.taken_by,
                                           authorization=authorization)
    row = {"org_id": org_id, "store_code": (payload.store_code or "").strip() or None,
           "close_date": close_date, "closing_row_id": (payload.closing_row_id or "").strip() or None,
           "amount": amount, "purpose": purpose, "expense_id": (payload.expense_id or "").strip() or None,
           "employee_id": (payload.employee_id or "").strip() or None,
           "employee_name": (payload.employee_name or "").strip() or None,
           "remaining_after": payload.remaining_after, "taken_by": taken_by,
           "taken_at": _now(), "notes": (payload.notes or "").strip() or None}
    try:
        r = client.schema("commcalc").table("envelope_withdrawal").insert(row).execute()
    except Exception as e:
        raise HTTPException(500, f"could not save envelope withdrawal (run migration 507?): {e}")
    saved = r.data[0] if r.data else row
    wid = saved.get("id")
    today_iso = _biz_today_iso()
    sibling = None

    if purpose == "expense" and row["expense_id"]:
        try:
            (client.schema("commcalc").table("closing_expense")
             .update({"paid": True, "paid_at": _now(), "withdrawal_id": wid, "updated_at": _now()})
             .eq("org_id", org_id).eq("id", row["expense_id"]).execute())
        except Exception as e:
            print(f"WARN could not mark closing_expense paid: {e}")
    elif purpose == "commission_payout" and row["employee_id"]:
        sibling = _post_commission_payout(org_id, row["employee_id"], amount, today_iso,
                                          row["store_code"], wid, taken_by, authorization=authorization)
    elif purpose == "salary_payout" and row["employee_id"]:
        sibling = _post_salary_advance(org_id, row["employee_id"], amount, today_iso,
                                       row["store_code"], wid, taken_by, authorization=authorization)

    if sibling and sibling.get("posted") and isinstance(sibling.get("data"), dict) and sibling["data"].get("id"):
        try:
            (client.schema("commcalc").table("envelope_withdrawal")
             .update({"payout_ref": str(sibling["data"]["id"])}).eq("org_id", org_id).eq("id", wid).execute())
        except Exception:
            pass

    return {"ok": True, "withdrawal": saved, "sibling_call": sibling}


# ══════════════════════════════════════════════════════════════════════════════════════════════════
# WHERE A STORE'S DAILY CLOSING COMES FROM (owner directive 2026-10-02, mig 1035, index §19.39)
#
# Owner: *"the admin should be able to check a box to input daily closing by sales reps for all stores
# or pull b2b data from directly into daily closing in case the tenant does not want to have people
# submit daily closing, so it is derived via the permission selected at the time of setting up the
# store - it could be changed later at any time by the tenant admin, all other features like cash pick
# up etc will stay as they are a following action / reports after the data gets populated."*
#
# ONE REGISTRY (`closing/closing_source.py`), ONE READ (`_closing_source_rows`), ONE RESOLVER
# (`_closing_source` / `_closing_source_map`). Every caller that used to ASSUME a rep types the closing
# now dereferences it — the submit endpoint, the missing-closing deadline alert, the
# `closing_stale_stores` attention provider and the closing form's store picker. The lock
# (`backend/harness_closing_source_lock.py`) fails the build if any of them stops.
#
# "All other features stay as they are" is not a promise, it is the construction: a derived closing is
# a REAL `commcalc.daily_closing` row (marked `source='b2b_derived'`), so cash pickup, the envelope
# report, deposit accountability, the five-stage chain, DM verify and the P&L bookings read it exactly
# as they read a rep's — none of them learns a new vocabulary or gains a second code path.
# ══════════════════════════════════════════════════════════════════════════════════════════════════
def _closing_source_rows(client, org_id: str) -> list:
    """THE ONE READ of `commcalc.closing_source_config`. A missing table (pre-mig-1035) or a failed
    read returns `[]`, which `closing_source.resolve` folds to the house default — rep entry
    everywhere, byte-identical to the behaviour before this feature existed. It never raises, because
    a config read must not be able to take the closing form down."""
    try:
        return (client.schema("commcalc").table("closing_source_config")
                .select("id,store_code,source,updated_at,updated_by")
                .eq("org_id", org_id).limit(5000).execute().data) or []
    except Exception as e:
        print(f"WARN closing_source_config read failed (defaulting to rep entry): {e}")
        return []


def _closing_source(client, org_id: str, store_code=None) -> str:
    """THE RESOLVER — one store's closing source. Per-store override → org default → house default."""
    return _closing_src.resolve(_closing_source_rows(client, org_id), store_code)


def _closing_grain_rows(client, org_id: str) -> list:
    """THE ONE READ of `commcalc.closing_grain_config` (mig 1080). A missing table (pre-mig-1080) or
    a failed read returns `[]`, which `closing_grain.resolve` folds to the house default — ONE
    closing per store-day — so the protection the owner asked for is live without waiting on the
    schema change. It never raises, because a config read must not take the closing form down."""
    try:
        return (client.schema("commcalc").table("closing_grain_config")
                .select("id,store_code,grain,updated_at,updated_by")
                .eq("org_id", org_id).limit(5000).execute().data) or []
    except Exception as e:
        print(f"WARN closing_grain_config read failed (defaulting to one per store-day): {e}")
        return []


def _closing_grain(client, org_id: str, store_code=None) -> str:
    """THE RESOLVER — how many closings one store-day takes at this store. Per-store override → org
    default → house default."""
    return _grain_src.resolve(_closing_grain_rows(client, org_id), store_code)


def _closing_grain_map(client, org_id: str, store_codes) -> dict:
    """The batch resolver — `{store_code: grain}` from ONE config read, for a sheet upload or sweep."""
    return _grain_src.grain_map(_closing_grain_rows(client, org_id), store_codes)


@router.get("/grain-config")
def get_closing_grain_config(store_code: str = "", org_id: str = ORG_ID):
    """How many daily closings one store-day takes: the org default, every per-store override, and
    (when `store_code` is given) the effective answer for that one store."""
    require_org(org_id)
    rows = _closing_grain_rows(sb(), org_id)
    return {
        "grains": list(_grain_src.GRAINS),
        "labels": dict(_grain_src.LABELS),
        "help": dict(_grain_src.HELP),
        "house_default": _grain_src.HOUSE_DEFAULT,
        "org_default": _grain_src.resolve(rows, None),
        "overrides": [{"store_code": r.get("store_code"), "grain": _grain_src.normalize(r.get("grain")),
                       "updated_at": r.get("updated_at"), "updated_by": r.get("updated_by")}
                      for r in rows if str(r.get("store_code") or "").strip()],
        "store_code": store_code or None,
        "effective": _grain_src.resolve(rows, store_code) if store_code else None,
    }


class PutClosingGrainIn(LaxModel):
    store_code: Any = None     # blank / omitted → the ORG DEFAULT row
    store_codes: Any = None    # SEVERAL stores in one call (the Store Setup multi-select dropdown)
    grain: Any = None          # 'store_day' | 'rep_day'
    clear: Any = False         # with a store code: drop the override so the store follows the org default


def _closing_grain_clear_one(client, org_id: str, rows: list, code: str) -> None:
    """Drop ONE store's override so the store follows the org default again. The only delete of
    `closing_grain_config` in the codebase, and the same shape as `_closing_source_clear_one` — the
    Store Setup column offers "company default" for this setting exactly as it does for the closing
    source, and without this an override could be set and never taken off.

    The row is identified by `closing_source.override_row_id`, which matches the store code the way
    `resolve` matches it (case-insensitively), and the delete is by `id`: a delete filtered on the
    code itself is case-SENSITIVE while the unique index is on `upper(store_code)`, so clearing an
    override saved under another casing removed nothing and left the store on its old setting.
    Nothing to clear is not an error — the store already follows the org default."""
    _row_id = _closing_src.override_row_id(rows, code)
    if not _row_id:
        return
    try:
        (client.schema("commcalc").table("closing_grain_config").delete()
         .eq("org_id", org_id).eq("id", _row_id).execute())
    except Exception as e:
        print(f"WARN closing grain override clear failed (org {org_id}, store {code}): {e}")
        raise HTTPException(400, "Could not clear this store's setting for how many closings a "
                                 "store-day takes. The setting is not available on this tenant yet "
                                 "— contact support.")


def _closing_grain_write_one(client, org_id: str, rows: list, code, raw: str, email) -> None:
    """Set ONE store's override (or the org default when `code` is None). THE ONE WRITER of
    `closing_grain_config` — a multi-store save fans out through this, exactly as the closing-source
    setting does, so "several stores at once" cannot grow a second, differently-behaved write path."""
    row = {"org_id": org_id, "store_code": code, "grain": raw, "updated_at": _now(),
           "updated_by": email}
    found = [r for r in rows
             if (str(r.get("store_code") or "").strip().upper() or None) == (code.upper() if code else None)]
    try:
        if found:
            (client.schema("commcalc").table("closing_grain_config").update(row)
             .eq("org_id", org_id).eq("id", found[0]["id"]).execute())
        else:
            client.schema("commcalc").table("closing_grain_config").insert(row).execute()
    except Exception as e:
        print(f"WARN closing grain save failed (org {org_id}, store {code}): {e}")
        raise HTTPException(400, "Could not save how many closings a store-day takes. The setting is "
                                 "not available on this tenant yet — contact support.")


@router.put("/grain-config")
def put_closing_grain_config(payload: PutClosingGrainIn, org_id: str = ORG_ID,
                             authorization: str = Header(default="")):
    """Set the org default, ONE store's override, or SEVERAL stores' overrides in one call.

    Gated to the same 'closing' settings area as the closing-source and tender config: whether a
    store-day may hold two declarations of the same cash is not a market-scoped caller's decision.
    """
    require_org(org_id)
    client = sb()
    if not _can_edit_closing_setting(_caller_perms(client, authorization)):
        raise HTTPException(403, "Changing how many closings a store-day takes is permission-restricted.")
    codes = _closing_src.normalize_store_codes(
        payload.store_codes if payload.store_codes is not None else payload.store_code)
    rows = _closing_grain_rows(client, org_id)
    # CLEAR an override so the store follows the org default again (the "company default" option on
    # the Store Setup column). The ORG DEFAULT itself cannot be cleared — there is nothing above it
    # but the code's house default, and a tenant that wants that sets the row to it explicitly.
    if _closing_src.declared_true(payload.clear):
        if not codes:
            raise HTTPException(400, "The company default cannot be cleared — set it to one of the "
                                     "two choices instead.")
        for code in codes:
            _closing_grain_clear_one(client, org_id, rows, code)
        left = [r for r in rows
                if str(r.get("store_code") or "").strip().upper() not in {c.upper() for c in codes}]
        return {"ok": True, "store_code": codes[0], "store_codes": codes, "cleared": True,
                "count": len(codes), "grain": _grain_src.resolve(left, codes[0]),
                "grains": {c: _grain_src.resolve(left, c) for c in codes},
                "scope": "store"}
    raw = str(payload.grain or "").strip().lower()
    if raw not in _grain_src.GRAINS:
        raise HTTPException(400, f"grain must be one of {', '.join(_grain_src.GRAINS)}")
    email = _caller_email(client, authorization)
    for code in (codes or [None]):
        _closing_grain_write_one(client, org_id, rows, code, raw, email)
    return {"ok": True, "store_code": codes[0] if codes else None, "store_codes": codes,
            "count": len(codes) or 1, "grain": raw,
            "label": _grain_src.LABELS.get(raw, raw),
            "scope": "store" if codes else "org_default"}


def _closing_source_map(client, org_id: str, store_codes) -> dict:
    """The batch resolver — `{store_code: source}` from ONE config read, for a sweep or a store list."""
    return _closing_src.source_map(_closing_source_rows(client, org_id), store_codes)


@router.get("/source-config")
def get_closing_source_config(store_code: str = "", org_id: str = ORG_ID):
    """The tenant's daily-closing source: the org default, every per-store override, and (when
    `store_code` is given) the effective answer for that one store. Readable by anyone who can open the
    closing form — the form itself uses it to tell a rep there is nothing to submit."""
    require_org(org_id)
    rows = _closing_source_rows(sb(), org_id)
    return {
        "sources": list(_closing_src.SOURCES),
        "labels": dict(_closing_src.LABELS),
        "house_default": _closing_src.HOUSE_DEFAULT,
        "org_default": _closing_src.resolve(rows, None),
        "store_overrides": [{"store_code": r.get("store_code"),
                             "source": _closing_src.normalize(r.get("source")),
                             "updated_at": r.get("updated_at"), "updated_by": r.get("updated_by")}
                            for r in rows if str(r.get("store_code") or "").strip()],
        "effective": _closing_src.resolve(rows, store_code or None) if store_code else None,
        "store_code": store_code or None,
    }


class PutClosingSourceIn(LaxModel):
    store_code: Any = None     # blank / omitted → the ORG DEFAULT row
    store_codes: Any = None    # SEVERAL stores in one call (the Store Setup multi-select dropdown)
    source: Any = None         # 'rep_entry' | 'b2b_derived'
    clear: Any = False         # with a store code: drop the override so the store follows the org default


def _closing_source_clear_one(client, org_id: str, rows: list, code: str) -> None:
    """Drop ONE store's override. The only delete of `closing_source_config` in the codebase.

    Identified and deleted exactly as `_closing_grain_clear_one` does, through the same one
    `closing_source.override_row_id` — the case-sensitive filter this used to carry could not clear
    an override saved under another casing (2026-11-29 security pass; the grain endpoint had
    inherited the shape, and fixing one and not the other is the same defect wearing a hat)."""
    _row_id = _closing_src.override_row_id(rows, code)
    if not _row_id:
        return
    try:
        (client.schema("commcalc").table("closing_source_config").delete()
         .eq("org_id", org_id).eq("id", _row_id).execute())
    except Exception as e:
        print(f"WARN closing source override clear failed (org {org_id}, store {code}): {e}")
        raise HTTPException(400, "Could not clear this store's daily-closing setting. The setting "
                                 "is not available on this tenant yet — contact support.")


def _closing_source_write_one(client, org_id: str, rows: list, code, raw: str, email) -> None:
    """Set ONE store's override (or the org default when `code` is None). THE ONE WRITER of
    `closing_source_config` — a multi-store save fans out through this, so "several stores at once"
    cannot grow a second, differently-behaved write path."""
    row = {"org_id": org_id, "store_code": code, "source": raw, "updated_at": _now(), "updated_by": email}
    found = [r for r in rows
             if (str(r.get("store_code") or "").strip().upper() or None) == (code.upper() if code else None)]
    try:
        if found:
            (client.schema("commcalc").table("closing_source_config").update(row)
             .eq("org_id", org_id).eq("id", found[0]["id"]).execute())
        else:
            client.schema("commcalc").table("closing_source_config").insert(row).execute()
    except Exception as e:
        print(f"WARN closing source save failed (org {org_id}, store {code}): {e}")
        raise HTTPException(400, "Could not save the daily-closing setting. The setting is not "
                                 "available on this tenant yet — contact support.")


@router.put("/source-config")
def put_closing_source_config(payload: PutClosingSourceIn, org_id: str = ORG_ID,
                              authorization: str = Header(default="")):
    """Set the org default, ONE store's override, or SEVERAL stores' overrides in one call.

    Owner 2026-10-03: *"in store setup to assign the store it should be a drop down list to select
    multiple stores"* — the screen picks many stores, so this ONE endpoint takes many codes
    (`store_codes`) and fans them out through `_closing_source_write_one`. It is not a second bulk
    endpoint: one store is the one-element case, and `store_code` still works unchanged.

    Gated to the same 'closing' settings area as the tender / count-field config (a market-scoped
    caller must not be able to switch off a store's closing submissions). The owner's *"could be
    changed later at any time by the tenant admin"* is this endpoint — nothing here is write-once.
    """
    require_org(org_id)
    client = sb()
    if not _can_edit_closing_setting(_caller_perms(client, authorization)):
        raise HTTPException(403, "Changing a store's daily-closing source is permission-restricted.")
    # One code or many, de-duplicated by the registry — no store is written twice because a dropdown
    # offered it twice, and an all-blank selection is the ORG DEFAULT, exactly as before.
    codes = _closing_src.normalize_store_codes(
        payload.store_codes if payload.store_codes is not None else payload.store_code)
    rows = _closing_source_rows(client, org_id)
    if _closing_src.declared_true(payload.clear):
        if not codes:
            raise HTTPException(400, "The org default cannot be cleared — set it to a source instead.")
        for code in codes:
            _closing_source_clear_one(client, org_id, rows, code)
        left = [r for r in rows
                if str(r.get("store_code") or "").strip().upper()
                not in {c.upper() for c in codes}]
        return {"ok": True, "store_code": codes[0], "store_codes": codes, "cleared": True,
                "count": len(codes),
                "source": _closing_src.resolve(left, codes[0]),
                "sources": {c: _closing_src.resolve(left, c) for c in codes}}
    raw = str(payload.source or "").strip().lower()
    if raw not in _closing_src.SOURCES:
        raise HTTPException(400, f"source must be one of {', '.join(_closing_src.SOURCES)}")
    email = _caller_email(client, authorization)
    for code in (codes or [None]):
        _closing_source_write_one(client, org_id, rows, code, raw, email)
    return {"ok": True, "store_code": codes[0] if codes else None, "store_codes": codes,
            "count": len(codes) or 1, "source": raw,
            "scope": "store" if codes else "org_default"}


# ── The derivation sweep ─────────────────────────────────────────────────────────────────────────
def _derive_closing_day(client, org_id: str, date: str, dry_run: bool = False) -> dict:
    """Write (or refresh) the derived `daily_closing` rows for ONE day's b2b-derived stores.

    The money and the counts come from `_b2b_day` — the SAME aggregate the close gate and the money
    recon already use, read ONCE for the day. The row body is built by the pure
    `closing_source.derive_row`, so what a derived closing contains is proved without a database
    (`backend/harness_closing_source.py`).

    IDEMPOTENT, and honest about what it did NOT do:
      · a store whose feed carried nothing, or carried sales with no cash/card split, is SKIPPED and
        REPORTED (`skipped[].reason`) — never written as a $0 close, which would manufacture a clean
        day out of a missing feed;
      · a re-run whose feed is unchanged reports `unchanged` and writes nothing;
      · a row a REP submitted (or a sheet upload created) for a store later switched to derived is
        left alone and reported as `kept_manual` — the sweep never overwrites a human's declaration,
        because that declaration is the physical count of an envelope that exists.
    """
    from . import deposit_accountability as _da_src
    day = _b2b_day(client, org_id, date)
    by_store = day.get("by_store") or {}
    counts = day.get("counts") or {}
    # ── THE BILL-PAY (ePay) CASH LEG (owner report 2026-12-09) ───────────────────────────────────
    #    `epay_on_cash` is a POS READING, not a count, and until today every derived row wrote it as
    #    a literal 0.00 — so a derived store's ePay recon compared a declared zero against real bank
    #    deposits. DEREFERENCED, never re-derived: `_sales_billpay_for_days` is the shared reader
    #    over the tenant's OWN declared bill-pay classification, and `metric_recon.pos_billpay_cash`
    #    is the one home that folds its cash leg together with the customer service-fee cash. A
    #    store-day the home has nothing for stays None — absence is not zero, and `derive_row`
    #    writes it as SQL NULL so the recon can tell the two apart.
    _bp_slots, _bp_source, _bp_ckey = _sales_billpay_for_days(client, org_id, [date])
    from app.modules.commcalc import metric_recon as _mr_bp

    def _billpay_cash_for(code):
        try:
            return _mr_bp.pos_billpay_cash(_bp_slots.get((_bp_ckey(code), date)))
        except Exception:
            return None
    stores = (client.schema("storeops").table("stores").select("store_code,address,is_active")
              .eq("org_id", org_id).execute().data) or []
    codes = _da_src.expected_store_codes(stores)
    plan = _closing_src.plan_day(_closing_source_rows(client, org_id), codes, by_store, counts)
    addr = {(s.get("store_code") or "").strip(): s.get("address") for s in stores}
    sfid_of = {}
    for r in ((client.schema("commcalc").table("store_mapping")
               .select("salesforce_id,store_code").eq("org_id", org_id).execute().data) or []):
        c = (r.get("store_code") or "").strip()
        if c and not sfid_of.get(c):
            sfid_of[c] = (r.get("salesforce_id") or "").strip()
    existing = {}
    if plan["derive"]:
        for r in ((client.schema("commcalc").table("daily_closing").select("*")
                   .eq("org_id", org_id).eq("close_date", date)
                   .in_("store_code", plan["derive"]).execute().data) or []):
            existing.setdefault((r.get("store_code") or "").strip(), []).append(r)
    now = _now()
    wrote, updated, unchanged, kept_manual = [], [], [], []
    for code in plan["derive"]:
        body = _closing_src.derive_row(org_id, code, date, by_store.get(code), counts.get(code),
                                       {"store_address": addr.get(code),
                                        "sfid": sfid_of.get(code) or None}, now_iso=now,
                                       billpay_cash=_billpay_cash_for(code))
        rows_here = existing.get(code) or []
        mine = [r for r in rows_here
                if r.get("derived_at") or r.get("source") == _closing_src.DERIVED_ROW_SOURCE]
        theirs = [r for r in rows_here if id(r) not in {id(m) for m in mine}]
        if theirs:
            kept_manual.append({"store_code": code, "rows": len(theirs),
                                "sources": sorted({str(r.get("source") or "manual") for r in theirs})})
            continue
        if mine:
            diff = _closing_src.changed_fields(mine[0], body)
            if not diff:
                unchanged.append(code)
                continue
            if not dry_run:
                _derive_write(client, org_id, body, row_id=mine[0].get("id"))
            updated.append({"store_code": code, "changed": diff})
            continue
        if not dry_run:
            _derive_write(client, org_id, body)
        wrote.append(code)
    return {"date": date, "org_id": org_id, "dry_run": bool(dry_run),
            "b2b_has_data": bool(day.get("has_data")),
            # WHICH side answered the bill-pay leg, so a run that wrote NULLs says why rather than
            # looking like a day with no bill payments anywhere.
            "billpay_source": _bp_source,
            "derived_stores": len(plan["derive"]), "rep_entry_stores": len(plan["rep_submits"]),
            "wrote": wrote, "updated": updated, "unchanged": unchanged,
            "kept_manual": kept_manual, "skipped": plan["skipped"]}


def _derive_write(client, org_id, body, row_id=None):
    """Insert / update ONE derived row, tolerating a not-yet-run migration the way every other writer
    in this module does: if `derived_other` / `derived_at` are absent (mig 1035 unapplied), drop those
    two keys and retry, so a derived closing still lands with its money intact."""
    def _go(b):
        if row_id:
            return (client.schema("commcalc").table("daily_closing").update(b)
                    .eq("org_id", org_id).eq("id", row_id).execute())
        return client.schema("commcalc").table("daily_closing").insert(b).execute()
    try:
        return _go(body)
    except Exception as e:
        if "derived_other" in str(e) or "derived_at" in str(e):
            return _go({k: v for k, v in body.items() if k not in ("derived_other", "derived_at")})
        raise


def _yesterday_iso() -> str:
    return (datetime.fromisoformat(_biz_today_iso()) - timedelta(days=1)).date().isoformat()


@router.post("/derive-day")
def derive_closing_day(date: str = "", dry_run: bool = False, org_id: str = ORG_ID,
                       authorization: str = Header(default="")):
    """Derive one day's closings for this tenant's b2b-derived stores (manual / backfill).
    `dry_run=true` reports exactly what WOULD be written without writing anything."""
    require_org(org_id)
    client = sb()
    if not _can_edit_closing_setting(_caller_perms(client, authorization)):
        raise HTTPException(403, "Deriving daily closings is permission-restricted.")
    return _derive_closing_day(client, org_id, (date or "").strip() or _yesterday_iso(), dry_run=dry_run)


MAX_DERIVE_BACKFILL_DAYS = 400


def _derive_date_span(start: str, end: str) -> list:
    """The inclusive list of ISO days from `start` to `end`, oldest first — the ONE place a backfill
    span is turned into days, so the endpoint below has no date arithmetic of its own.

    Refuses rather than guesses: an unparseable bound, an end before its start, or a span longer than
    `MAX_DERIVE_BACKFILL_DAYS` raises. An unbounded backfill is not a kindness — it is a sweep nobody
    can predict the cost of, and a reversed range silently returning zero days would read as "there
    was nothing to do" when the caller simply typed the bounds the wrong way round.
    """
    try:
        d0 = datetime.fromisoformat(str(start).strip()[:10]).date()
        d1 = datetime.fromisoformat(str(end).strip()[:10]).date()
    except Exception:
        raise HTTPException(400, "Give both dates as YYYY-MM-DD.")
    if d1 < d0:
        raise HTTPException(400, "The end date is before the start date.")
    span = (d1 - d0).days + 1
    if span > MAX_DERIVE_BACKFILL_DAYS:
        raise HTTPException(400, f"That is {span} days. Backfill at most {MAX_DERIVE_BACKFILL_DAYS} "
                                 f"days at a time.")
    return [(d0 + timedelta(days=i)).isoformat() for i in range(span)]


@router.post("/derive-range")
def derive_closing_range(start: str = "", end: str = "", dry_run: bool = False, org_id: str = ORG_ID,
                         authorization: str = Header(default="")):
    """Backfill derived closings across a span of days — the retroactive form of `/derive-day`.

    It runs the SAME `_derive_closing_day` sweep once per day, oldest first; there is no second
    derivation of the money and no second set of rules about what a derived closing contains. So
    every honesty property of the one-day sweep holds for a backfill unchanged: a day whose feed
    carried nothing for a store is skipped and reported, a rep's own row is never overwritten, and a
    re-run over the same span writes nothing because each day's row already matches its feed.

    The response is per-day COUNTS plus a totals block, not the full row bodies — a 120-day backfill
    with 11 stores is 1,320 decisions, and a caller needs to see the shape of what happened and which
    days did nothing, not every field of every row. `dry_run=true` reports the whole span without
    writing anything, which is the sane first run of any backfill.
    """
    require_org(org_id)
    client = sb()
    if not _can_edit_closing_setting(_caller_perms(client, authorization)):
        raise HTTPException(403, "Deriving daily closings is permission-restricted.")
    days = _derive_date_span(start or _yesterday_iso(), end or _yesterday_iso())
    per_day, totals = [], {"wrote": 0, "updated": 0, "unchanged": 0, "kept_manual": 0, "skipped": 0}
    days_with_feed, failed = 0, []
    for d in days:
        try:
            r = _derive_closing_day(client, org_id, d, dry_run=dry_run)
        except Exception as e:
            # One bad day never costs the rest of the span — it is named instead.
            print(f"closing derivation backfill failed for org {org_id} on {d} (non-fatal): {e}")
            failed.append({"date": d, "error": str(e)[:300]})
            continue
        if r.get("b2b_has_data"):
            days_with_feed += 1
        counts = {"wrote": len(r.get("wrote") or []), "updated": len(r.get("updated") or []),
                  "unchanged": len(r.get("unchanged") or []),
                  "kept_manual": len(r.get("kept_manual") or []),
                  "skipped": len(r.get("skipped") or [])}
        for k in totals:
            totals[k] += counts[k]
        per_day.append({"date": d, "b2b_has_data": bool(r.get("b2b_has_data")),
                        "reasons": sorted({s.get("reason") for s in (r.get("skipped") or [])
                                           if s.get("reason")}), **counts})
    return {"org_id": org_id, "start": days[0], "end": days[-1], "days": len(days),
            "dry_run": bool(dry_run), "days_with_feed": days_with_feed,
            "totals": totals, "failed": failed, "per_day": per_day}


@router.post("/derive-due")
def derive_closing_due(date: str = "", x_notify_secret: str = Header(default="")):
    """pg_cron entrypoint (NOTIFY_RUN_SECRET) — derive YESTERDAY's closings for every tenant that has
    at least one store on the feed-derived source. Idempotent: a second run over an unchanged feed
    writes nothing. A tenant with no derived store is never even read."""
    if not verify_notify_secret(x_notify_secret):
        raise HTTPException(403, "forbidden")
    client = sb()
    d = (date or "").strip() or _yesterday_iso()
    try:
        orgs = sorted({r.get("org_id") for r in
                       ((client.schema("commcalc").table("closing_source_config")
                         .select("org_id,source").eq("source", _closing_src.SOURCE_B2B_DERIVED)
                         .limit(5000).execute().data) or []) if r.get("org_id")})
    except Exception as e:
        # §19.38 — the reason goes to the server log, never into a message a person could read.
        print(f"WARN closing derivation sweep could not read the closing-source setting: {e}")
        return {"date": d, "orgs": 0, "results": [],
                "note": "The daily-closing source setting could not be read, so nothing was derived."}
    results = []
    for oid in orgs:
        try:
            results.append(_derive_closing_day(client, oid, d))
        except Exception as e:
            print(f"closing derivation failed for org {oid} on {d} (non-fatal): {e}")
            results.append({"org_id": oid, "date": d, "error": str(e)[:300]})
    return {"date": d, "orgs": len(orgs), "results": results}


# ── Universal admin-attention contributions (2026-07-26 settings audit) ─────────────────────────────
# Registers this module's checks with the CENTRAL attention system (core/import_health.py) — see
# closing/attention_providers.py for what's registered and why. Import-time side effect only (each
# provider function itself lazily imports back into this module at CALL time, never at import time,
# so there is no closing<->attention_providers circular import); guarded so a deploy that hasn't run
# migration 717 (core.import_feed) yet — or is simply missing the file for some other reason — never
# ══════════════════════════════════════════════════════════════════════════════════════════════════
# BILL-PAY DECLARATION EXCEPTIONS — the morning digest to DM and above (owner ask 2026-10-03)
#
# Owner, verbatim: "the system should create that report and send it to the dm and all above via
# whats app and email the next morning at 1030 am - nothing hardcoded".
#
# NOTHING NEW WAS BUILT THAT ALREADY EXISTED (the duplicate-check gate). The sweep shape, the
# recipient rule, the dedup table and the due-time convention are all the house's:
#   • recipients, one-digest-per-manager, the unreachable-recipient skip and the ref_key spelling →
#     `commcalc/manager_digest` (the ONE fan-out ePay and zero-sales already ride);
#   • the hourly pg_cron tick + a tenant-local HH:MM send time defaulting to 10:30 → the mig-433
#     convention, with the due decision itself now in `manager_digest.due_now` so three sweeps stop
#     spelling the comparison three times;
#   • dedup rows → the existing `storeops.alert_log` through its one home,
#     `storeops/alert_log.py`, driven by `notify/digest_delivery.py`. No new alert table, no
#     second dedup rule, and since migration 1051 the record names the CHANNEL that carried it;
#   • the declared figure → `billpay_pickup.declared_billpay_in_force` (reps' split with the DM's
#     verified correction applied), so a manager is never chased about a store-day they fixed;
#   • the POS figure → `metric_recon.pos_billpay_cash`, the one home that includes the customer
#     service fee (§47.12 — without it this digest would have alerted on 526 of 535 store-days);
#   • the classification, thresholds and wording → `closing/billpay_declaration_alerts` (pure).
#
# WHATSAPP IS SENT THE WAY THE HOUSE LEARNED TO SEND IT. A 10:30 digest is business-initiated and
# therefore almost always OUTSIDE Meta's 24-hour service window, where a free-form text returns HTTP
# 200 with a real message id and is then silently dropped (the 2026-08-05 incident, documented in
# `notify/whatsapp_window`). So the WhatsApp leg goes through `whatsapp_meta.send_document_detailed`,
# the one home that walks the template ladder and REPORTS which rung carried the message — never
# `send_text`, which would look like it worked and deliver nothing.
async def _run_billpay_declaration_alerts(org_id_filter=None, respect_enabled=True,
                                          respect_time=True, dry_run=False):
    """The daily bill-pay declaration-exception sweep. Iterates tenants, skips unless the tenant has
    switched it on, compares the declared figure in force against the POS basis for the configured
    lookback, plans ONE digest per manager (DM ∪ above-DM) and sends it on each channel that can
    actually reach them, deduped per (recipient, store, day, class). NEVER raises."""
    from app.modules.storeops.router import _managers_above_dm, _biz_tz_for
    from app.modules.notify import digest_delivery as _delivery
    from app.modules.commcalc import manager_digest as _md
    from app.modules.commcalc import metric_recon as _mr
    from app.modules.notify.channels import email_resend, whatsapp_meta
    from . import billpay_declaration_alerts as _bda
    from . import billpay_pickup as _bp
    from . import envelope_report as _er
    client = sb()
    so = client.schema("storeops")
    try:
        tenants = so.table("tenants").select("*").execute().data or []
    except Exception:
        tenants = []
    if org_id_filter:
        tenants = [t for t in tenants if str(t.get("org_id")) == str(org_id_filter)]
    email_ok = email_resend.is_configured()
    wa_ok = whatsapp_meta.is_configured()
    results = []
    for t in tenants:
        oid = t.get("org_id")
        if not oid:
            continue
        cfg = _bda.resolve_config(t)
        if respect_enabled and not cfg["enabled"]:
            continue
        now_local = datetime.now(timezone.utc).astimezone(_biz_tz_for(oid))
        today = now_local.date()
        if respect_time and not _md.due_now(now_local.strftime("%H:%M"), cfg["send_time"]):
            continue   # the tenant's configured minute has not arrived in ITS day yet
        start = (today - timedelta(days=cfg["lookback_days"])).isoformat()
        end = (today - timedelta(days=1)).isoformat()
        if end < start:
            start = end
        try:
            store_days, meta = _billpay_declaration_store_days(client, oid, start, end)
        except Exception as e:
            results.append({"org_id": oid, "error": str(e)[:200]})
            continue
        found = _bda.alert_items(store_days, tolerance=cfg["tolerance"])
        items, counts = found["items"], found["counts"]
        refused, advisories = found["refused"], found["advisories"]
        label = end if start == end else f"{start} to {end}"
        # A REFUSAL IS NOT A SILENCE. Nothing alertable can still mean something went wrong that is
        # nobody's declaration: the org says it charges a bill-payment fee and no fee line came
        # through, so the comparison figure was too low to use. That is a live-data defect and it is
        # REPORTED -- it rides every result payload below (the board and the dry-run preview render
        # it) and is logged here, rather than being folded into a manager's chase list where a feed
        # problem would read as a store's problem. It deliberately does NOT raise a digest of its
        # own: a second notification path for the same morning is the duplicate the house rules
        # forbid, and the existing import-health surface (§20) owns feed defects.
        if refused.get(_bda.CLASS_FEE_MISSING):
            print(f"WARN billpay declaration sweep org={oid} window={label}: "
                  f"{refused[_bda.CLASS_FEE_MISSING]} store-day(s) unassessable -- the org is set to "
                  f"charge a bill-payment fee and no fee line reached the sales feed")
        if not items:
            results.append({"org_id": oid, "sent": 0, "skipped": 0, "flagged": 0,
                            "counts": counts, "refused": refused, "advisories": advisories,
                            "fee_policy": meta.get("fee_policy"),
                            "window": label, "pos_source": meta.get("source")})
            continue
        stores = {i["store_code"] for i in items if i.get("store_code")}
        hierarchy = {s: _managers_above_dm(oid, s) for s in stores}
        def _build_bda(name, its, _c=counts, _m=cfg["max_rows"], _l=label, _a=advisories):
            return _bda.build_digest(name, its, counts=_c, max_rows=_m, label=_l,
                                     advisories=_a)

        plan = _md.plan_digests(
            items, hierarchy, today.isoformat(), scope=_bda.ALERT_SCOPE,
            build=_build_bda, key_parts=_bda.key_parts, channels=cfg["channels"])
        # ONE home for "carry it and record what each channel did" — notify/digest_delivery.py.
        # A channel that is not configured is NOT a channel that was tried, and a channel that
        # failed is still owed the finding: each leg records only its own outcome, so a WhatsApp
        # number with no account behind it can never mark a finding escalated and hide it.
        # STRUCTURED preview rows, never pre-joined display text: the view owns presentation.
        sent, skipped, planned = await _delivery.deliver_digests(
            so, oid, _bda.ALERT_SCOPE, plan["digests"], build=_build_bda,
            wa_filename="billpay-declarations.txt",
            channels_ok={"email": email_ok, "whatsapp": wa_ok}, dry_run=dry_run,
            preview_item=lambda i: {"store_code": i["store_code"], "close_date": i["close_date"],
                                    "gap_class": i["gap_class"], "gap": i["gap"],
                                    "declared": i["declared"], "pos_basis": i["pos_basis"]})
        results.append({"org_id": oid, "sent": sent, "skipped": skipped, "flagged": len(items),
                        "counts": counts, "refused": refused, "advisories": advisories,
                        "fee_policy": meta.get("fee_policy"),
                        "window": label, "pos_source": meta.get("source"),
                        "send_time": cfg["send_time"], "tolerance": cfg["tolerance"],
                        "channels": list(cfg["channels"]),
                        "email_configured": email_ok, "whatsapp_configured": wa_ok,
                        "planned": planned if dry_run else None})
    return {"ran": len(results), "dry_run": dry_run, "results": results}


def _billpay_declaration_store_days(client, org_id, start, end):
    """The per-(store, day) pair the digest compares: the declared bill-pay cash IN FORCE against the
    POS basis. Returns (store_days, meta).

    Both sides come from their own one home — `billpay_pickup.declared_billpay_in_force` and
    `metric_recon.pos_billpay_cash` over the shared `_sales_billpay_for_days` — so this function
    JOINS two answers and derives neither. A store-day the sales feed never covered carries
    `pos_basis=None`, which the classifier refuses to alert on and counts instead."""
    from app.modules.commcalc import metric_recon as _mr
    from app.modules.commcalc.router import _billpay_fee_policy
    from . import billpay_pickup as _bp
    from . import envelope_report as _er
    # THE ORG'S DECLARED FEE POLICY, read once for the whole window from its own one home. It never
    # changes the arithmetic below -- it decides whether a store-day whose feed rang no fee line may
    # be compared against a declaration at all, and when it may not, which of two different
    # problems it is. Read here rather than per row so a config read cannot scale with store-days.
    policy = _billpay_fee_policy(client, org_id)
    rows = (client.schema("commcalc").table("daily_closing")
            .select(_er.CLOSING_SELECT).eq("org_id", org_id)
            .gte("close_date", start).lte("close_date", end)
            .limit(100000).execute().data) or []
    decl = _bp.declared_billpay_in_force(client, org_id, rows)
    days = sorted({str(r.get("close_date") or "")[:10] for r in rows if r.get("close_date")})
    pos, src, ckey = {}, "none", (lambda x: x)
    if days:
        try:
            pos, src, ckey = _sales_billpay_for_days(client, org_id, days)
        except Exception as e:
            print(f"WARN billpay declaration sweep could not read the sales bill-pay figure: {e}")
            pos, src, ckey = {}, "none", (lambda x: x)
    names = {}
    for r in rows:
        code = (str(r.get("store_code") or "").strip())
        if code and r.get("store_name"):
            names.setdefault(code, r.get("store_name"))
    out = []
    for code, by_day in (decl or {}).items():
        if code == "?":
            continue      # a closing with no store cannot be assigned to a manager
        for dday, amount in by_day.items():
            slot = None
            if pos:
                try:
                    slot = pos.get((ckey(code), dday))
                except Exception:
                    slot = None
            out.append({"store_code": code, "store_name": names.get(code, code),
                        "close_date": dday, "declared": amount,
                        "pos_basis": _mr.pos_billpay_cash(slot),
                        "fee_cash": _mr.pos_billpay_fee_cash(slot),
                        "fee_state": _mr.billpay_fee_state(slot, policy),
                        "bill_txns": (slot or {}).get("count") if isinstance(slot, dict) else None})
    return out, {"source": src, "store_days": len(out), "fee_policy": policy}


@router.post("/billpay-declaration-alerts/run-due")
async def billpay_declaration_alerts_run_due(x_notify_secret: str = Header(default="")):
    """Secret-gated HOURLY pg_cron entrypoint. Each tick asks every switched-on tenant whether its
    own configured send time has arrived in its own local day; the first tick at or after it sends,
    and `alert_log` dedup stops every later tick that day. Mirrors `/commcalc/zero-sales/alerts/
    run-due` and `/commcalc/epay/alerts/run-due` exactly — same dedup table, same recipient rule."""
    if not verify_notify_secret(x_notify_secret):
        raise HTTPException(403, "forbidden")
    return await _run_billpay_declaration_alerts(respect_enabled=True, dry_run=False)


@router.post("/billpay-declaration-alerts/run-now")
async def billpay_declaration_alerts_run_now(send: bool = False,
                                             authorization: str = Header(default=""),
                                             org_id: str = ORG_ID):
    """Manager/admin manual trigger for THIS tenant, bypassing the enable gate AND the time gate.
    DEFAULTS TO A DRY RUN — it returns exactly who WOULD be messaged, on which channels, and about
    which store-days, sending nothing. Dedup is always honoured, so a real send cannot duplicate the
    morning run."""
    from app.modules.storeops.router import _require_manager
    mgr = _require_manager(authorization, org_id)
    org_id = mgr.get("org_id") or org_id
    return await _run_billpay_declaration_alerts(org_id_filter=org_id, respect_enabled=False,
                                                 respect_time=False, dry_run=not send)


# breaks this module's own endpoints.
try:
    from . import attention_providers  # noqa: F401
except Exception as _e:
    print("closing.attention_providers registration skipped:", _e)
