"""StoreOps API Router — /api/v1/storeops/*"""
import base64
import os
import requests
import time
from typing import Any, Optional
from datetime import datetime, timezone, timedelta, date as _date
from fastapi import APIRouter, Body, HTTPException, Header, BackgroundTasks, Response
from fastapi.concurrency import run_in_threadpool   # SEV-1 2026-07-30: slow sync work (the AI document reader) MUST hop off the event loop
from app.core import acting_actor as _acting   # §CORE-79 one home
from app.core import filing_span as _filing
from app.core import location_disclosure as _ldisc   # §CORE-108 one home
from app.core import person_in_org as _person   # §CORE-106 one home
from app.core.database import get_supabase
# The SHARED outbound-AI guard (migs 972/983): the ONE decision function + its ONE I/O seam.
# Imported, never re-implemented — a private copy of "who may spend the key" is the defect
# the CLAUDE.md build gate exists to stop.
from app.modules.core import ai_gate as _ai_gate
from app.modules.core import control_box as _cbx
from app.core.config import settings
from app.core.run_secret import verify_notify_secret
from app.core.schemas import LaxModel
from app.modules.core.auth_header import auth_str
from app.core import scope as _cscope
from . import org_chain
from app.core import identity as _identity
from app.modules.storeops import google_reviews as _gr
from app.modules.account import store_postal_address as _spa   # THE store postal address (index §STOREOPS-21)
from app.modules.storeops import alert_log as _alert_log   # the ONE send record (mig 1051)
# THE one presence decision — "was this punch made at the store it is for?" (mig 1112). It
# dereferences core/geo.evaluate_checkin, the platform's only geofence rule; a radius compared or a
# distance computed in THIS file would be the duplicate defect the CLAUDE.md build gate exists to
# stop, and harness_store_geofence_lock.py fails the build on one.
from app.modules.core import store_geofence as _sgeo
from app.modules.core import geo_retention as _ret
from app.modules.storeops.pto_accrual import (
    DEFAULT_CONFIG as PTO_DEFAULT_CONFIG,
    resolve_effective_config as pto_resolve_effective_config,
    month_bounds as pto_month_bounds,
    hours_worked_from_shifts as pto_hours_worked_from_shifts,
    taken_hours_from_time_off as pto_taken_hours_from_time_off,
    compute_pto,
    ledger_rows as pto_ledger_rows,
    expense_cells_from_stores as pto_expense_cells_from_stores,
)
from app.modules.storeops.payroll_expenses import (
    DEFAULT_TAX_CONFIG as PAYEX_DEFAULT_TAX_CONFIG,
    CALC_METHODS as PAYEX_CALC_METHODS,
    ITEM_SCOPES as PAYEX_ITEM_SCOPES,
    resolve_tax_config as payex_resolve_tax_config,
    wages_by_store_from_hours as payex_wages_by_store,
    headcount_by_store_from_hours as payex_headcount_by_store,
    compute_payroll_tax,
    compute_expense_items,
    rollup_cells as payex_rollup_cells,
    tax_ledger_rows as payex_tax_ledger_rows,
    expense_ledger_rows as payex_expense_ledger_rows,
)
# THE RELATIONS AND COLUMNS a recorded payroll run is written into, dereferenced rather than spelled
# (§STOREOPS-16.2). The two YTD wage-base reads below used to name those columns themselves; the
# payroll-run board's own copy of the same fact was WRONG on arrival, which is why the fact has one
# home beside its writer now.
from app.modules.storeops import payroll_expenses as payex
# The 'payroll_gross' line's per-store figure moved to salary_expense.py + get_payroll_by_store on
# 2026-09-08 (owner directive). payroll_expenses.gross_payroll_cells / gross_payroll_ledger_rows are
# no longer imported here: they shaped a `shifts.actual_hours`-only wage base that ignored timelog
# punches and salaried pay-basis — the second derivation this change removed. They stay in
# payroll_expenses.py as the wage base for the TAX/burden buckets, which is their real job.
from app.modules.storeops import salary_expense as _salexp
# THE ONE HOME for "which hours is this employee paid for on this day, and on what basis" (§14y),
# and the clock-report variance / Monday ask / Tuesday gate it feeds (§14z).
from app.modules.storeops import payroll_hours_basis as _hours_basis
#: THE ONE READ of a period's punches and hand-typed corrections (index §14y). The pay path
#: dereferences it rather than growing a second `manual_hours` query of its own — §STOREOPS-07.
from app.modules.storeops import payroll_evidence as _payroll_evidence
# THE ONE punch/correction read on the pay path, and the interlock that gates paying from it (§14y).
from app.modules.storeops import payroll_evidence as _payevid
from app.modules.storeops import clock_variance as _clockvar
# 2026-12-30 — the ONE home for "may this person open a punch here today, and if not why" (§STOREOPS-23)
from app.modules.storeops import clock_in_policy
from app.modules.storeops.payroll_identity import (
    business_id_alias_map as _business_id_alias_map,
    own_id_forms as _own_id_forms,
    reconcile_employee_identity as _reconcile_employee_identity,
)
from app.modules.storeops import payroll_salary
#: §STOREOPS-21 — the per-(store, person) ledger this report's figures are accumulated into, so a
#: drill-down shows the SAME additions rather than a second derivation of them.
from app.modules.storeops import labour_parts as _labour_parts
from app.modules.storeops import pay_visibility as _payvis
from app.modules.core import roster_visibility as _rv
from app.modules.storeops import payroll_log_identity as _log_identity
from app.modules.storeops.lunch_deduction import (
    get_lunch_config as _lunch_get_config,
    get_tenant_lunch_config as _lunch_get_tenant_config,
    compute_lunch_deduction_from_rows as _lunch_compute_from_rows,
    period_lunch_deduction as _lunch_period_deduction,
)
from app.modules.storeops import face_recognition as _face
from app.modules.storeops import face_retention as _fret
from app.modules.storeops import salary_owed as _owed
from app.modules.storeops import target_attribution as _dmta
from app.modules.storeops import attendance_exceptions as _attn
# §CORE-17.3x — the rows behind the figures these screens print. DECLARATIONS ONLY: they name which
# field, which relation and which rows a figure was folded from, and the shared home in
# `core/report_drilldown` builds every panel, so no endpoint here holds a panel shape of its own.
from app.modules.storeops import payroll_hours_drilldown as _phd
from app.modules.storeops import payroll_employer_cost as _empcost
from app.modules.storeops import scheduled_hours_drilldown as _shd
from app.modules.core import portal_secret as _psec   # THE credential-column registry (index §CORE-03)
# THE write-side store-code home (index §COMMCALC-70): every store code this module STORES is
# stamped to the org's own declared spelling before it is written. Never a second resolver.
from app.modules.commcalc import flag_store_resolver as _store_capture

try:
    from zoneinfo import ZoneInfo
    _BIZ_TZ = ZoneInfo(settings.BUSINESS_TZ or "America/New_York")
except Exception:                       # zoneinfo/tzdata unavailable → fall back to UTC (no crash)
    _BIZ_TZ = timezone.utc


def _stamp_store_code(org_id, row, field="store_code"):
    """Stamp `row[field]` to the org's OWN DECLARED store code BEFORE the row is written.

    Owner, 2026-11-12: *"this is a mapping issue the system shoudl eb smart enough to cpature this
    fromt eh get go"*. The kiosk was writing 2,058 punches under a spelling the org does not
    declare (`CICERO` for `Cicero`), and the schedule 97 more; every reader then had to fold a case
    to find them, and the one reader that did not lost a whole month's salary line (§ACCOUNT-01).

    STATES NO RESOLUTION RULE: the answer comes from `commcalc/flag_store_resolver`, the one home
    for "which declared store_code is this string?" (§285). A spelling the org does not declare is
    KEPT exactly as typed — a rep's punch is never refused over a config gap, and nothing here
    invents a store. Best-effort: a vocabulary read failure leaves the row exactly as it arrived.
    Proof + lock: `backend/harness_store_code_capture.py`. Index §COMMCALC-70."""
    try:
        _store_capture.stamp_capture(_store_capture.store_index(sb(), org_id), row, field)
    except Exception as e:                                  # pragma: no cover - defensive
        print(f"WARN store-code capture skipped ({field}): {e}")
    return row


def _captured_store_code(org_id, raw):
    """The declared spelling of ONE store string on a write path (see `_stamp_store_code`)."""
    row = {"store_code": raw}
    _stamp_store_code(org_id, row)
    return row.get("store_code")

router = APIRouter(prefix="/storeops", tags=["StoreOps"])
ORG_ID = "00000000-0000-0000-0000-000000000001"

def sb():
    # StoreOps tables live in the storeops.* schema (see migration 003).
    return get_supabase().schema("storeops")


def _read_period(period):
    """THE one question a payroll READ asks about the period its caller typed, dereferenced from
    `core/period_gate` (index §CORE-66.7) — the SAME home the finance reads ask, so payroll and
    finance cannot disagree about what a month is.

    §CORE-105 reported this on 2026-12-20 and left it for its own PR: `/pto-accrual/{period}`,
    `/payroll-expenses/{period}` and `/salary-advance/additional-payroll/{period}` answered a masked
    500 to a period that names no month, re-measured on production 2026-12-26 (access probe run
    361) for `abc` and for `' or 1=1--` alike. A read with nothing to look up refuses and says what
    to type. Called AFTER each handler's own gate, never before."""
    from app.modules.core.period_gate import refuse_unreadable_period
    return refuse_unreadable_period(period)


def _biz_tz_for(org_id: str):
    """The tenant's OWN business timezone when set (storeops.tenants.timezone, mig 085 — added for
    Luxelink's pay-period setup but never wired to the clock until now), else the house-wide
    settings.BUSINESS_TZ default. Every 'business-local work date' (clock-in/out bucketing, the
    closing-gate's 'today', the force-clockout sweep) should use THIS, not the bare global _BIZ_TZ,
    so a tenant outside America/New_York doesn't get punches bucketed onto the wrong calendar day.
    Safe/additive: no tenant has this column set yet (it's not exposed in any settings UI), so this
    is a no-op today and Boost's behavior is unchanged — it only takes effect once a value is set.
    Any lookup/parse failure falls back to the global default (never breaks the clock over a
    config/migration gap)."""
    try:
        t = (sb().table("tenants").select("timezone").eq("org_id", org_id).limit(1).execute().data) or []
        tz = ((t[0].get("timezone") if t else "") or "").strip()
        if tz:
            return ZoneInfo(tz)
    except Exception:
        pass
    return _BIZ_TZ


# ── PER-STORE timezone (migration 851) ─────────────────────────────────────────────────────────────
# A tenant can operate stores in more than one zone (Chicago = Central, NY/NJ = Eastern). Every
# business-local calculation for a punch — the scheduled-end the auto-clock-out sweep closes against,
# the work-date a clock-in is bucketed onto — must use the STORE's own zone, not one zone for the whole
# tenant, or a Chicago "7 PM" shift gets read as 7 PM Eastern (= 6 PM Central) and swept an hour early.
#
# RESOLUTION: stores.timezone (this store) → _biz_tz_for(org) (tenant default) → _BIZ_TZ (house default).
# DEGRADES: a missing store row, an unset column, or an un-run migration 851 falls back to the tenant
# timezone — byte-identical to today's behavior — so the clock never breaks over a config/migration gap.
_STORE_TZ_CACHE = {}   # (org_id, store_code) -> ZoneInfo; store zones effectively never change at runtime


def _biz_tz_for_store(org_id, store_code):
    """The timezone for ONE store: its own storeops.stores.timezone when set, else the tenant default
    (_biz_tz_for), else the house default. Cached per (org, store). Never raises."""
    sc = (str(store_code).strip() if store_code else "")
    if not sc:
        return _biz_tz_for(org_id)
    key = (str(org_id), sc)
    hit = _STORE_TZ_CACHE.get(key)
    if hit is not None:
        return hit
    tz = None
    try:
        rows = (sb().table("stores").select("timezone")
                .eq("org_id", org_id).eq("store_code", sc).limit(1).execute().data) or []
        val = ((rows[0].get("timezone") if rows else "") or "").strip()
        if val:
            tz = ZoneInfo(val)
    except Exception:
        tz = None                       # column/migration absent, or bad zone string → tenant default
    if tz is None:
        tz = _biz_tz_for(org_id)
    _STORE_TZ_CACHE[key] = tz
    return tz


# ── Disabled-store leak fix (2026-08-06 owner report, verbatim: "t-902 / 531 etc all t-stores have
# been disabled but they still show in time clock, targets etc reports - check and remove") ────────
# ROOT CAUSE: storeops.stores.is_active was correctly set to false for the 6 disabled T-stores (T-531,
# T-7812, T-902, T-957, T21880, T3560 — confirmed live via the read-only prod probe), but GET /stores
# (which feeds pickers/dropdowns across the app) and GET /timeclock/stores (the kiosk clock-in picker,
# whose own docstring falsely claimed "active store list") never filtered the flag at all.
def _store_is_active(s: dict) -> bool:
    """DEREFERENCES THE ONE HOME — `core.roster_visibility.is_active` (index §CORE-45). Kept as a
    name because 30-odd call sites in this module read it.

    The rule it used to spell out here, now stated once in the home: `storeops.stores.is_active` is
    NULLABLE with `DEFAULT true`, so NULL/missing MUST read as ACTIVE and only an EXPLICIT false is
    inactive. The employee side of this same module used to answer the opposite (`.eq("is_active",
    True)` drops NULL), which is exactly why the rule cannot live in a per-reader copy.

    Still a PYTHON-side post-fetch check rather than a PostgREST query filter, for the reason the
    original note gave: postgrest-py's `.is_()` special-cases only Python `None`, so a raw `False`
    f-strings into the query as `not.is.False` (capital F), which PostgREST does not recognise. The
    home states the correct raw filter (`roster_visibility.POSTGREST_ACTIVE_FILTER`) for the reads
    that genuinely must narrow server-side. See docs/handoffs/people.md."""
    return _rv.is_active(s)


def _active_stores_only(stores_rows):
    return _rv.visible(stores_rows)


@router.get("/stores")
def get_stores(include_inactive: bool = False, authorization: str = Header(default=""), org_id: str = "00000000-0000-0000-0000-000000000001"):
    """Every store in the caller's org (+ RBAC span). Active-only BY DEFAULT — the SAME convention
    GET /employees already establishes (`include_inactive: bool = False` opt-in), not a second one.
    Admin/config surfaces that must still SEE (and re-enable) a disabled store — e.g. StoreOps Admin —
    pass `include_inactive=true` explicitly."""
    r = sb().table("stores").select("*").eq("org_id", org_id).order("address").execute()
    rows = r.data or []
    if not include_inactive:
        rows = _active_stores_only(rows)
    ks = scope_keyset(authorization, org_id)   # None = unrestricted (admin / enforcement off)
    if ks is not None:
        rows = [s for s in rows if in_keyset(ks, s.get("store_code"), s.get("address"))]
    return rows

@router.get("/timeclock/stores")
def timeclock_stores(org_id: str = ORG_ID):
    """FULL active store list for the kiosk clock-in picker — deliberately UNSCOPED (no RBAC span
    filter, unlike GET /stores) so a visiting/floater rep can pick the store they're physically at
    and reach the manager-override path, instead of being silently forced into their home store.
    ALWAYS active-only (no include_inactive escape hatch here — offering a closed store as a clock-in
    location is never correct) — this docstring claimed "active" long before the filter actually did
    it; now it does. Response SHAPE is unchanged (store_code/address/market only, is_active fetched
    only to filter, never returned) — a pure bugfix, not a contract change for existing callers."""
    rows = (sb().table("stores").select("store_code,address,market,is_active")
            .eq("org_id", org_id).order("address").execute().data or [])
    rows = _active_stores_only(rows)
    return [{"store_code": s.get("store_code"), "address": s.get("address"), "market": s.get("market")}
            for s in rows if s.get("store_code")]

@router.get("/employees")
def get_employees(include_inactive: bool = False, all_company: bool = False, authorization: str = Header(default=""), org_id: str = "00000000-0000-0000-0000-000000000001"):
    """Employees in the caller's span. all_company=true is a SCHEDULING REACH question ("whom may
    this login put on a shift"), never a reporting question — see app.core.scope's module docstring.
    Role permission `scheduling_reach` defaults to 'org', which is byte-identical to today's live,
    UNCONDITIONAL org-wide exemption; only a role explicitly configured scheduling_reach='span'
    narrows the roster back to the caller's reporting span even when all_company=true is asked for."""
    # ACTIVE-ONLY THROUGH THE ONE HOME (owner directive 2026-11-14, §CORE-45). This read used to
    # narrow with `.eq("is_active", True)`, which DROPS NULL — and the column is `BOOLEAN DEFAULT
    # true` and nullable, so an employee whose flag was never set is LIVE and was disappearing from
    # every roster, picker and schedule this endpoint feeds, while the STORE read three functions up
    # read the same shape of NULL as active. One question, two answers; now one.
    rows = sb().table("employees").select("*").eq("org_id", org_id).order("name").execute().data or []
    rows = _rv.visible(rows, include_inactive=include_inactive)
    # PAY VISIBILITY (mig 434, owner directive 2026-09-10 — "the dm should not be able to see the
    # salaries of any employees"). This roster is a `select("*")`, so it shipped every employee's
    # pay_rate/pay_amount to whoever could open the Employees / Schedule / Setup pages. Same gate,
    # same strip-not-zero as /storeops/payroll: PAY_FIELDS covers pay_rate + pay_amount; `pay_basis`
    # is deliberately KEPT (hourly-vs-salary is not a dollar figure and the pages branch on it).
    if not _payvis.can_see_pay(authorization or "", org_id, client=get_supabase()):
        _payvis.strip_pay(rows)
    if all_company:
        # ROSTER REACH, not reporting span (see app.core.scope.roster_keyset for the 2026-09-12
        # outage this replaced). The old code fell through to `scope_keyset` — the REPORTING span,
        # resolved from `app_users` alone — which (a) handed a scope-'store' rep their whole MARKET
        # because `caller_scope` unions market grants, and (b) resolved EMPTY, i.e. a zero-name
        # dropdown and a store that could not close, for the four reps whose store is recorded on
        # their employee record instead of their login.
        au = _caller_app_user(authorization, org_id)
        perms = _role_permissions(org_id, (au.get("role") or "").strip()) if au else {}
        ks, _why = _roster_keyset_for(authorization, org_id, au, perms)
        return _cscope.roster_visible(rows, ks,
                                      my_employee_id=(au or {}).get("employee_id") or "")
    ks = scope_keyset(authorization, org_id)
    if ks is not None:
        rows = [e for e in rows if in_keyset(ks, e.get("home_store"))]
    return rows

@router.get("/staffing-heatmap")
def staffing_heatmap(store_code: str, period: str, capacity: float = 12.0,
                     authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Store-local weekday × hour heat map: transaction DEMAND → 'staff required' (demand ÷ capacity),
    laid over SCHEDULED heads (shifts) and ACTUAL heads present (timelog). `capacity` = transactions one
    employee handles per labor-hour (tunable). Scheduled/actual are available today; transaction demand
    accrues from mig-854 `trans_ts` going forward (historical rows are date-only)."""
    from app.modules.storeops.staffing_heatmap import build_grid, hhmm_to_hours
    # This read had NO scope gate at all — any signed-in caller could heat-map any store in the
    # tenant (§14w sibling sweep). It is a store-level AGGREGATE with no names in it, so the gate is
    # the store keyset every other storeops read uses, not the per-person one.
    if not in_keyset(scope_keyset(authorization, org_id), store_code):
        raise HTTPException(403, "That store is outside your access.")
    tz = _biz_tz_for_store(org_id, store_code)
    p = str(period).strip()
    try:
        if "-" in p and p[:4].isdigit():
            yy, mm = int(p[:4]), int(p[5:7])
        else:
            _dt = datetime.strptime(p, "%B %Y"); yy, mm = _dt.year, _dt.month
    except Exception:
        raise HTTPException(400, "period must be 'YYYY-MM' or 'Month YYYY'")
    d0 = _date(yy, mm, 1)
    d1 = (_date(yy + 1, 1, 1) if mm == 12 else _date(yy, mm + 1, 1)) - timedelta(days=1)
    occurrences = {}
    _d = d0
    while _d <= d1:
        occurrences[_d.weekday()] = occurrences.get(_d.weekday(), 0) + 1
        _d += timedelta(days=1)

    def _local(s):
        if not s:
            return None
        try:
            dt = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(tz)
        except Exception:
            return None

    demand, scheduled, actual = {}, {}, {}

    # SCHEDULED — shifts carry a local date + HH:MM start/end.
    try:
        shifts = (sb().table("shifts").select("shift_date,start_time,end_time")
                  .eq("org_id", org_id).eq("store_code", store_code).eq("is_deleted", False)
                  .gte("shift_date", d0.isoformat()).lte("shift_date", d1.isoformat())
                  .limit(100000).execute().data) or []
    except Exception:
        shifts = []
    for s in shifts:
        try:
            wd = _date.fromisoformat(str(s.get("shift_date"))[:10]).weekday()
        except Exception:
            continue
        for hr in hhmm_to_hours(s.get("start_time"), s.get("end_time")):
            scheduled[(wd, hr)] = scheduled.get((wd, hr), 0) + 1

    # ACTUAL — timelog punches (UTC → store-local), one head per covered hour.
    try:
        punches = (sb().table("timelog").select("clock_in,clock_out")
                   .eq("org_id", org_id).eq("store_code", store_code)
                   .gte("work_date", d0.isoformat()).lte("work_date", d1.isoformat())
                   .limit(100000).execute().data) or []
    except Exception:
        punches = []
    for pu in punches:
        ci = _local(pu.get("clock_in")); co = _local(pu.get("clock_out"))
        if not ci:
            continue
        cur = ci.replace(minute=0, second=0, microsecond=0)
        end = co if (co and co > ci) else ci + timedelta(minutes=1)   # open/short punch → its start hour
        while cur < end:
            actual[(cur.weekday(), cur.hour)] = actual.get((cur.weekday(), cur.hour), 0) + 1
            cur += timedelta(hours=1)

    # DEMAND — transactions with a real clock time (mig 854), matched to this store, voids excluded.
    try:
        from app.modules.commcalc.router import _store_code_resolver, _pvariants
        client = get_supabase()
        resolve_code = _store_code_resolver(client, org_id)

        def _tx(table):
            return (client.schema("commcalc").table(table).select("trans_ts,store,voided")
                    .eq("org_id", org_id).in_("period", _pvariants(period))
                    .not_.is_("trans_ts", "null").limit(200000).execute().data) or []
        for r in (_tx("raw_sales") + _tx("daily_sales_feed")):
            if str(r.get("voided") or "").strip().lower() in ("1", "true", "yes", "voided", "void"):
                continue
            if resolve_code(r.get("store") or "") != store_code:
                continue
            lt = _local(r.get("trans_ts"))
            if not lt:
                continue
            demand[(lt.weekday(), lt.hour)] = demand.get((lt.weekday(), lt.hour), 0) + 1
    except Exception:
        pass

    grid = build_grid(demand, scheduled, actual, occurrences, capacity)
    return {"store_code": store_code, "period": period, "capacity": capacity,
            "timezone": str(getattr(tz, "key", tz)), "occurrences": {str(k): v for k, v in occurrences.items()},
            "grid": grid, "has_demand": any(c["txn_total"] for c in grid)}


@router.get("/shifts")
def get_shifts(store_code: str = None, week_start: str = None, week_end: str = None,
               mine: bool = False,
               authorization: str = Header(default=""), org_id: str = ORG_ID):
    """The published schedule, as this caller may read it. `mine=1` narrows further to the caller
    THEMSELVES — the question "My schedule" (`/my/schedule`, §CORE-33.2) asks, answered here from the
    token rather than re-derived in the browser from one id form (owner 2026-11-27)."""
    q = sb().table("shifts").select("*").eq("org_id", org_id).eq("is_deleted", False)
    if store_code: q = q.eq("store_code", store_code)
    if week_start: q = q.gte("shift_date", week_start)
    if week_end:   q = q.lte("shift_date", week_end)
    rows = q.order("shift_date").execute().data or []
    # WHOSE shifts (owner directive 2026-10-05, §14w). The old gate answered "which stores" and a
    # rep's market pin made that the whole company; this answers "which people". A rep sees their own
    # week wherever they worked it, a manager theirs plus the people who work under them.
    rows = gate_person_rows(rows, authorization, org_id, people_fields=("employee_id",),
                            store_fields=("store_code",),
                            since=week_start or None, until=week_end or None)
    # NARROWING ONLY, and applied AFTER the gate on purpose: `mine` can never widen what the gate
    # already decided this caller may read. A manager asking for `mine` gets their own shifts out of
    # their team's grid; a caller the token cannot name gets none (`own_emp_ids` is deny-all).
    if mine:
        rows = keep_visible_people(rows, own_emp_ids(authorization, org_id), "employee_id")
    return rows


@router.get("/schedule/hours-trend")
def schedule_hours_trend(
    anchor: str = None,
    weeks: int = 8,
    months: int = 6,
    week_start_dow: int = 0,
    markets: str = None,
    store_code: str = None,
    employees: str = None,
    authorization: str = Header(default=""),
    org_id: str = ORG_ID,
):
    """Scheduled-hours WEEK-over-week & MONTH-over-month trend for the selected scope, with the
    per-store / per-employee breakdown + period-over-period deltas that power the report's drill-down
    (WHY hours moved, WHO drove it) and the "who's increasing" analysis summary.

    SCOPE / FILTER contract — mirrors GET /shifts:
      • ALWAYS org-filtered + is_deleted excluded + RBAC store keyset (a DM never sees hours outside
        their own span — same scope_keyset/in_keyset gate every other storeops read uses).
      • `markets` (comma list) and `store_code` narrow further, matching the schedule page's own
        market multi-select + store dropdown. `employees` (comma list of names) narrows to a set of
        reps. Empty = the caller's whole span (subject to the RBAC keyset).
    Hours math (overnight wrap, zero-length guard, deleted excluded) lives in the pure
    schedule_hours module so it is harness-proven offline."""
    from app.modules.storeops import schedule_hours as _sh
    from datetime import date as _dd

    anchor = (anchor or _dd.today().isoformat())[:10]
    try:
        weeks = max(2, min(int(weeks), 26))
        months = max(2, min(int(months), 18))
        week_start_dow = int(week_start_dow) if 0 <= int(week_start_dow) <= 6 else 0
    except Exception:
        weeks, months, week_start_dow = 8, 6, 0

    # Full window: from the first week-start we will report on, through the anchor.
    a = _sh._d(anchor)
    lo = (_sh.week_start_of(a, week_start_dow) - timedelta(days=7 * (weeks - 1))).isoformat()
    # Months can reach further back than weeks — take the earliest of the two lower bounds.
    ym, mm = a.year, a.month
    for _ in range(months - 1):
        mm -= 1
        if mm == 0:
            mm, ym = 12, ym - 1
    month_lo = _date(ym, mm, 1).isoformat()
    lo = min(lo, month_lo)

    q = (sb().table("shifts").select("store_code,employee_id,employee_name,shift_date,start_time,end_time,scheduled_hours,is_deleted")
         .eq("org_id", org_id).eq("is_deleted", False)
         .gte("shift_date", lo).lte("shift_date", anchor))
    if store_code:
        q = q.eq("store_code", store_code)
    rows = q.limit(200000).execute().data or []

    # THE gate — identical to GET /shifts (§14w), so the trend can never count hours for a person
    # whose schedule the caller may not read.
    _vis = schedule_emp_ids(authorization, org_id, since=lo, until=anchor)
    ks = scope_keyset(authorization, org_id)
    rows = gate_person_rows(rows, authorization, org_id, people_fields=("employee_id",),
                            store_fields=("store_code",), since=lo, until=anchor)

    # Optional market filter — resolve each selected market to its store keys and keep only shifts in
    # those stores (intersected with the RBAC keyset above, so this can only ever NARROW).
    mkts = [m.strip() for m in (markets or "").split(",") if m.strip()]
    if mkts:
        allowed = set()
        for m in mkts:
            allowed |= _cscope.market_store_keys(get_supabase(), org_id, m)
        rows = [s for s in rows if str(s.get("store_code") or "").strip().upper() in allowed]

    # Optional employee-name filter.
    emps = {e.strip() for e in (employees or "").split(",") if e.strip()}
    if emps:
        rows = [s for s in rows if (s.get("employee_name") or "").strip() in emps]

    out = _sh.hours_trend(rows, anchor=anchor, weeks=weeks, months=months, week_start_dow=week_start_dow)
    out["scope"] = {"markets": mkts, "store_code": store_code or None,
                    "employees": sorted(emps) if emps else None,
                    "rbac_restricted": ks is not None,
                    "people_restricted": _vis is not None}
    return out

# ── Scheduling-over-approved-time-off policy (owner directive 2026-07-26, ALL tenants) ─────────
# Managers reported they could NOT reschedule an employee with approved/requested time off — the
# old create_shift hard-blocked with a 409 and no override. Default policy is now WARN (schedule
# succeeds, response carries `timeoff_warning`); a tenant may opt back into the original hard
# BLOCK via PUT /timeoff-conflict-mode. Config lives on storeops.tenants.timeoff_conflict_mode
# (migration 409) — a missing column/row/migration always degrades to 'warn', never a 500 and
# never a silent revert to blocking a tenant never asked for.
def _timeoff_conflict_mode(org_id):
    try:
        t = (sb().table("tenants").select("timeoff_conflict_mode").eq("org_id", org_id)
             .limit(1).execute().data) or []
        mode = (t[0].get("timeoff_conflict_mode") if t else None) or "warn"
    except Exception:
        mode = "warn"
    mode = str(mode).strip().lower()
    return mode if mode in ("warn", "block") else "warn"


@router.get("/timeoff-conflict-mode")
def get_timeoff_conflict_mode(org_id: str = ORG_ID):
    """Current org policy for scheduling over approved time off — 'warn' (default) or 'block'.
    Any signed-in caller may read (the schedule page uses this to decide whether to show its own
    confirm() before POSTing, vs. relying on the backend's 409 for a 'block' tenant)."""
    return {"mode": _timeoff_conflict_mode(org_id)}


class TimeoffConflictModeIn(LaxModel):
    mode: str = ""


@router.put("/timeoff-conflict-mode")
def set_timeoff_conflict_mode(body: TimeoffConflictModeIn, authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Manager/admin only. mode must be 'warn' or 'block'."""
    mgr = _require_manager(authorization, org_id)
    org_id = mgr.get("org_id") or org_id
    mode = str(body.mode or "").strip().lower()
    if mode not in ("warn", "block"):
        raise HTTPException(400, "mode must be 'warn' or 'block'")
    try:
        sb().table("tenants").update({"timeoff_conflict_mode": mode}).eq("org_id", org_id).execute()
    except Exception:
        raise HTTPException(400, "Couldn't save the setting — is migration 409 applied?")
    return {"ok": True, "mode": mode}


def _canonical_shift_employee_id(org_id, raw_id, employees=None):
    """Resolve a raw employee_id value to the canonical BUSINESS employees.employee_id BEFORE any
    new/updated storeops row that carries an employee_id foreign-key-by-string is written — the
    2026-07-27 owner-approved money fix (see payroll_identity.py's module docstring + migration 415
    for the full root-cause writeup). Table-agnostic (despite the name, kept for history/grep
    continuity): called from every shift-writing path (POST /shifts, the bulk shift-template
    save/apply, the employee-merge reassignment) AND, since the Gate-1 REDO N1 fix, `POST /time-off`
    too (storeops/timeoff/page.tsx's admin picker had the identical numeric-id bug, poisoning
    time_off_requests instead of shifts) — so no writer, this one, a future one, or a stale saved
    template, can create a NEW numeric-id row regardless of which code path produced it.

    Reuses `business_id_alias_map`'s own ambiguity guard: a raw numeric value that collides with a
    DIFFERENT employee's own real business employee_id is left UNCHANGED rather than guessed at —
    the same rule the payroll aggregation (`payroll_identity.reconcile_employee_identity`) and the
    shift-extension gate (`_emp_id_variants`) already apply. A blank/None id, or one that doesn't
    resolve to any employee's numeric primary key (already a business id, or simply invalid), passes
    through unchanged — nothing to reconcile, and never a 500 on a bad/foreign id."""
    raw = str(raw_id).strip() if raw_id not in (None, "") else ""
    if not raw:
        return raw_id
    if employees is None:
        try:
            employees = (sb().table("employees").select("id,employee_id")
                         .eq("org_id", org_id).execute().data) or []
        except Exception:
            return raw_id
    alias = _business_id_alias_map(employees)
    return alias.get(raw, raw_id)


@router.post("/shifts")
def create_shift(shift: dict, org_id: str = ORG_ID,
                 authorization: str = Header(default="")):
    # 2026-07-27 money fix (owner-approved): canonicalize the incoming employee_id to the BUSINESS id
    # before anything below reads it (the time-off check, the hours-budget guard, and the insert
    # itself) — closes this endpoint as a source of NEW numeric-id shifts, whichever caller hits it.
    require_person_write(auth_str(authorization), org_id,
                         (shift or {}).get("employee_id"),
                         "Creating a shift", manager_only=True)
    eid_raw = shift.get("employee_id")
    if eid_raw not in (None, ""):
        shift = {**shift, "employee_id":
                 _canonical_shift_employee_id(shift.get("org_id") or org_id, eid_raw)}
    # Check for an APPROVED time-off conflict. Default policy is WARN, not block (see above) — a
    # manager can still schedule over approved time off; the response carries `timeoff_warning` so
    # the caller can surface it non-blockingly. A tenant opted into 'block' keeps the original
    # hard-409 behavior.
    eid = shift.get("employee_id")
    sdate = shift.get("shift_date")
    timeoff_warning = None
    if eid and sdate:
        # Gate-1 REDO N1 fix (2026-07-27, MUST): the admin Time Off page still writes
        # time_off_requests keyed by the employee's NUMERIC id (storeops/timeoff/page.tsx — a
        # separate, not-yet-backfilled table; migration 415 now also backfills it, but an admin can
        # create a new numeric-keyed row again at any time until that page's own write is fixed).
        # Canonicalizing `eid` above (correct for the SHIFT's own identity) would otherwise silently
        # STOP matching those numeric-keyed rows — before this fix, the shift side's OWN numeric-id
        # bug accidentally kept this lookup "working" by symmetry; fixing the shift side alone would
        # have broken it. Check BOTH id forms via the same ambiguity-guarded variant lookup the
        # shift-extension gate already uses, so a block-mode tenant never silently loses enforcement.
        lookup_ids, _ = _emp_id_variants(shift.get("org_id") or org_id, eid)
        conflict = (sb().table("time_off_requests").select("id").eq("org_id", org_id)
                    .in_("employee_id", list(lookup_ids)).eq("status", "approved")
                    .lte("start_date", sdate).gte("end_date", sdate)
                    .limit(1).execute().data)
        if conflict:
            who = shift.get("employee_name") or "This employee"
            if _timeoff_conflict_mode(org_id) == "block":
                raise HTTPException(409, f"{who} has approved time off on {sdate} — cannot schedule.")
            timeoff_warning = f"{who} has approved time off on {sdate}."
    # Hours-budget guard (mig 087): block scheduling past the store's weekly budget unless a DM
    # approved an override for that store+week. Only enforced when a budget is set for the store;
    # any lookup failure degrades to "allow" so scheduling never breaks on a config/migration gap.
    _enforce_hours_budget(shift.get("org_id") or org_id, shift, exclude_id=None)
    # Stamp org_id so the row survives the org-scoped read filter on GET /shifts.
    # (shifts.org_id has NO column default → an unstamped insert lands NULL and vanishes.)
    shift = {**shift, "org_id": shift.get("org_id") or org_id}
    # The store code is canonicalised at CAPTURE, so the schedule stores the org's own spelling.
    _stamp_store_code(shift["org_id"], shift)
    r = sb().table("shifts").insert(shift).execute()
    out = r.data[0] if r.data else shift
    if timeoff_warning:
        out = {**out, "timeoff_warning": timeoff_warning}
    # AUTO CLOCK-IN (migration 915): if this new schedule covers a HELD unscheduled clock-in for the
    # same (employee, store, day), activate it now — open the timelog punch back-dated to the original
    # tap time and resolve the manager notification. Idempotent + one-open-safe; never blocks the save.
    try:
        activated = _activate_pending_clockins_for_shift(out.get("org_id") or org_id, out)
        if activated:
            out = {**out, "activated_clockins": activated}
    except Exception:
        pass
    return out

@router.patch("/shifts/{shift_id}")
def update_shift(shift_id: int, updates: dict, authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Update a shift. org_id-scoped so a foreign (guessable BIGSERIAL) shift_id is a no-op instead
    of a cross-tenant write — this previously took NO org filter at all.

    2026-07-27 (Deliverable 4, Payroll Change Log): a "before" fetch + field diff is logged for every
    hour-relevant field a DM correction touches (scheduled_hours/actual_hours/times/store/date/status).
    Logging is best-effort (`_log_payroll_change`/`_who_for_log` never raise) — a logging failure or a
    pre-migration-414 table NEVER blocks the shift update itself."""
    updates = {k: v for k, v in updates.items() if k not in ("org_id", "id")}
    # dict(...) snapshot: a fake/mocked client's select() can return the SAME row object the update
    # below mutates in place (a real PostgREST response never aliases like this, but the diff logic
    # must be correct regardless of the client implementation underneath it) — take an independent
    # copy of "before" so the change-log diff is never accidentally comparing a row to itself.
    before = dict((sb().table("shifts").select("*").eq("id", shift_id).eq("org_id", org_id)
                   .limit(1).execute().data or [{}])[0])
    r = sb().table("shifts").update(updates).eq("id", shift_id).eq("org_id", org_id).execute()
    if not r.data:
        raise HTTPException(404, "shift not found")
    after = r.data[0]
    try:
        _log_shift_edit(org_id, before, after, _who_for_log(authorization, org_id))
    except Exception:
        pass
    return after

@router.delete("/shifts/{shift_id}")
def delete_shift(shift_id: int, authorization: str = Header(default=""), org_id: str = ORG_ID):
    """org_id-scoped so a foreign shift_id is a no-op instead of a cross-tenant delete.

    Gate-1 N3 (2026-07-27): deleting a shift IS a manual hours fix (the sharpest gap the reviewer
    found — a DM removing a scheduled shift entirely is at least as consequential as editing its
    hours) — logs the deletion's full before-state (best-effort, never blocks the delete itself).

    2026-07-30 failure-log fix (fix_request 9b342c54, real-world repro: shift_id 4535): soft-deletes
    via an app-level UPDATE instead of a real DELETE. storeops.shifts carries a BEFORE DELETE
    trigger (storeops.soft_delete_shift(), migration 003) whose body runs
    `UPDATE storeops.shifts SET is_deleted = true, deleted_at = NOW() WHERE id = OLD.id` against the
    SAME row the outer DELETE is currently processing — a documented Postgres anti-pattern that
    raises "tuple to be updated was already modified by an operation triggered by the current
    command" on EVERY invocation (not intermittent), which postgrest-py surfaces as an unhandled
    APIError -> unhandled 500. Every reader of storeops.shifts in this file already filters
    `.eq("is_deleted", False)`, so flipping that flag here (exactly what the trigger was trying,
    and failing, to do) produces the identical observable result the feature always intended,
    without ever exercising the broken trigger. `.update()` is a plain UPDATE — it does not fire a
    DELETE trigger at all. The whole write is wrapped in try/except so any OTHER DB error becomes a
    clean 400 instead of an unhandled 500 (org-scoping unchanged: still `.eq(id).eq(org_id)`, a
    foreign/nonexistent shift_id still zero-matches and no-ops with a 200, same as before)."""
    before = dict((sb().table("shifts").select("*").eq("id", shift_id).eq("org_id", org_id)
                   .limit(1).execute().data or [{}])[0])
    who = _who_for_log(authorization, org_id)
    try:
        sb().table("shifts").update({
            "is_deleted": True,
            "deleted_at": datetime.now(timezone.utc).isoformat(),
            "deleted_by": (who or {}).get("email"),
        }).eq("id", shift_id).eq("org_id", org_id).execute()
    except Exception:
        raise HTTPException(400, "Couldn't delete this shift — please retry, or contact support if it keeps happening.")
    if before:
        try:
            _log_payroll_change(org_id, field="shift_deleted", entry_point="shift_edit",
                                 employee_id=before.get("employee_id"), employee_name=before.get("employee_name"),
                                 store_code=before.get("store_code"), work_date=before.get("shift_date"),
                                 before=f"{before.get('scheduled_hours')}h scheduled ({before.get('start_time')}-{before.get('end_time')})",
                                 after=None, source_table="shifts", source_id=shift_id,
                                 who=who)
        except Exception:
            pass
    return {"deleted": shift_id}

@router.get("/time-off")
def get_time_off(employee_id: str = None, authorization: str = Header(default=""), org_id: str = ORG_ID):
    q = sb().table("time_off_requests").select("*").eq("org_id", org_id)
    if employee_id: q = q.eq("employee_id", employee_id)
    rows = q.order("start_date", desc=True).execute().data or []
    since, until = _emp_ids_window_from_rows(rows, "start_date", "end_date")
    # Time off is the schedule's other half (§14w) — a rep may not read who else is off. No store
    # column on this table, so the unrestricted fallback stays `scope_emp_ids` (what it was).
    return gate_person_rows(rows, authorization, org_id, people_fields=("employee_id",),
                            since=since, until=until)

@router.post("/time-off")
def create_time_off(request: dict, authorization: str = Header(default=""), org_id: str = ORG_ID):
    if not (request.get("employee_id") and request.get("start_date") and request.get("end_date")):
        raise HTTPException(400, "employee_id, start_date and end_date are required")
    # Gate-1 REDO N1 fix (2026-07-27, defense in depth): canonicalize to the BUSINESS employee_id
    # server-side too, so no caller (the fixed timeoff page, a future one, or a bad client) can
    # create a NEW numeric-id time_off_requests row — same posture as _canonical_shift_employee_id
    # on the shift-writing paths. Reuses the identical helper/ambiguity guard (the function itself is
    # table-agnostic — it just resolves a raw id to the canonical business id for an org's roster).
    request = {**request, "employee_id":
               _canonical_shift_employee_id(request.get("org_id") or org_id, request.get("employee_id"))}
    # WHOSE NAME (reported 2026-11-01, owner's rule 2026-11-04 — "the manager can file for time off
    # for the employee"). The read side was already gated (`gate_person_rows`); this route asked
    # nothing, so a request could be filed under anyone's name. A MANAGER filing for their own
    # employee is exactly what the owner wants and is allowed by the same one answer that allows an
    # employee to file for themselves — `schedule_emp_ids` contains both.
    require_person_write(authorization, request.get("org_id") or org_id,
                         request.get("employee_id"), "Filing time off")
    status = str(request.get("status") or "pending").lower()
    if status not in ("pending", "approved", "denied"):
        status = "pending"
    oid = request.get("org_id") or org_id
    # Dedupe: a re-submitted request for the SAME employee + exact date range must not leave a stale
    # active copy behind. A surviving duplicate 'approved' row is what caused "voided but still can't
    # be scheduled" (the void denied only one copy). Retire prior active copies before inserting.
    if status in ("approved", "pending"):
        try:
            (sb().table("time_off_requests").update({"status": "denied"})
             .eq("org_id", oid).eq("employee_id", str(request.get("employee_id")))
             .eq("start_date", request.get("start_date")).eq("end_date", request.get("end_date"))
             .in_("status", ["approved", "pending"]).execute())
        except Exception:
            pass
    # Stamp org_id (no column default) so the request survives the org-scoped GET /time-off filter.
    row = {**request, "status": status, "org_id": oid}
    # Manager approve-at-submission: stamp approved_at if approved and not already set.
    if status == "approved" and not row.get("approved_at"):
        row["approved_at"] = datetime.now(timezone.utc).isoformat()
    r = sb().table("time_off_requests").insert(row).execute()
    if not r.data:
        # Previously this silently returned the un-inserted request, so a failed save
        # still showed in the UI but never persisted ("time off not being saved").
        raise HTTPException(500, "Failed to save the time-off request.")
    return r.data[0]

@router.patch("/time-off/{request_id}")
def update_time_off(request_id: int, updates: dict, authorization: str = Header(default=""),
                    org_id: str = ORG_ID):
    """org_id-scoped so a foreign request_id is a no-op. The org_id query param was already present
    but wasn't actually applied to this UPDATE — a cross-tenant write hole.

    Approving, denying, voiding or editing a request is the MANAGER's answer to it, so this
    dereferences `require_person_write(manager_only=True)` against the employee the stored request
    names — the same one home `delete_manual_hours` asks. Found by the security pass on §CORE-33,
    2026-11-04: this route took no `authorization` at all, so any signed-in person in the org could
    approve their own leave (and `rep_surface` was offering the path). Raising a request is still a
    plain POST to the collection, which every employee may do."""
    client = sb()
    before = (client.table("time_off_requests").select("employee_id")
              .eq("id", request_id).eq("org_id", org_id).limit(1).execute().data or [None])[0]
    if before:
        require_person_write(authorization, org_id, before.get("employee_id"),
                             "Answering a time-off request", manager_only=True)
    updates = {k: v for k, v in updates.items() if k not in ("org_id", "id")}
    r = client.table("time_off_requests").update(updates).eq("id", request_id).eq("org_id", org_id).execute()
    row = (r.data or [None])[0]
    new_status = str(updates.get("status") or (row or {}).get("status") or "").lower()
    # Voiding/revoking must clear the WHOLE block: a duplicate 'approved' copy for the same
    # employee+dates would otherwise keep blocking scheduling (the reported bug). Cascade the revoke
    # to every sibling approved/pending copy of the same request.
    if row and new_status in ("denied", "cancelled", "voided", "rejected"):
        try:
            (client.table("time_off_requests").update({"status": "denied"})
             .eq("org_id", row.get("org_id") or org_id)
             .eq("employee_id", str(row.get("employee_id")))
             .eq("start_date", row.get("start_date")).eq("end_date", row.get("end_date"))
             .in_("status", ["approved", "pending"]).execute())
        except Exception:
            pass
    return row or updates


@router.post("/time-off/reconcile-duplicates")
def reconcile_timeoff_duplicates(authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Idempotent cleanup for the "voided but still can't be scheduled" backlog: when a time-off was
    voided (a 'denied' row exists) but a duplicate 'approved'/'pending' copy for the SAME employee +
    dates survived and keeps blocking scheduling, deny the surviving copy too. Acts ONLY where a denied
    sibling proves the void intent — never denies a standalone approval (e.g. genuine approved PTO).

    An org-wide cleanup, so it is a manager action — gated on `_require_manager` since the security
    pass on §CORE-33 (2026-11-04) found it ungated and inside a prefix the employee surface grants."""
    mgr = _require_manager(authorization, org_id)
    org_id = mgr.get("org_id") or org_id
    client = sb()
    rows = (client.table("time_off_requests")
            .select("id,employee_id,start_date,end_date,status")
            .eq("org_id", org_id).limit(20000).execute().data) or []
    from collections import defaultdict
    groups = defaultdict(list)
    for r in rows:
        groups[(str(r.get("employee_id")), str(r.get("start_date")), str(r.get("end_date")))].append(r)
    fixed = []
    for g in groups.values():
        statuses = {str(x.get("status") or "").lower() for x in g}
        if "denied" in statuses:
            for x in g:
                if str(x.get("status") or "").lower() in ("approved", "pending"):
                    client.table("time_off_requests").update({"status": "denied"}).eq("id", x["id"]).execute()
                    fixed.append(x["id"])
    return {"ok": True, "reconciled": len(fixed), "ids": fixed}

# ── P0 payroll performance (mig 407, 2026-07-22) — RETIRED FROM THE PAY PATH 2026-11-11 ─────────
# /payroll + /payroll-by-store used to try `storeops.payroll_month_rows()` (migrations 407/913/914),
# a Postgres-side per-(employee, store) aggregation, and fall back to the Python loops only when the
# RPC was missing. It was a genuine transfer win and it answered a question it could not see the
# facts for: the SQL decided `correction > closed punch > schedule` with no access to
# `storeops.manual_hours` or to `storeops.payroll_hours_basis_config`. So on every call that named
# a month or a range — every call this report makes — the tenant's declaration and all 616
# hand-typed corrections were out of the figure (owner report 2026-11-11, §STOREOPS-07).
#
# THE RPC IS NOT CALLED FROM THE PAY PATH ANY MORE. The question needs per-(person, day) evidence
# and a config row, and an aggregate can carry neither, so there is ONE derivation: the Python path,
# dereferencing `payroll_hours_basis` the way the other four pay surfaces already do.
# `harness_hours_correction_reaches_figure.py` §E1 fails the build if a second one returns.
#
# THE COST, STATED: a kiosk-heavy tenant's call reads its own shift rows plus up to 20,000 timelog
# rows again. For a PAY PERIOD (a week or a fortnight — what this report is actually asked for) that
# is hundreds of rows, not thousands; the RPC was written when the report was month-wide and
# basis-free. A correct figure that takes longer beats a fast figure that ignores a correction.
# ── Arbitrary pay-period ranges (2026-07-25, owner: "need time range to create payroll for the
# employees universally") ───────────────────────────────────────────────────────────────────────
# /payroll + /payroll-by-store originally only understood `month` ('YYYY-MM'). Real payroll runs on
# biweekly/semimonthly/custom periods that don't line up with calendar months, so an explicit
# start/end range is taken with no month assumption and NO new migration. `month` stays supported
# byte-identically; start/end are additive and take precedence when both are given, so a caller can
# never end up with an ambiguous half-range.
# ── Salary pay-basis (owner directive 2026-07-27, migrations 416/417) ───────────────────────────────
# See payroll_salary.py's module docstring for the full design. These two helpers are the ONLY I/O
# this feature needs beyond widening an existing `employees` SELECT: reading the tenant's own
# pay-period config row (mirrors `_work_week_bounds`'s existing direct-table-read pattern, just below)
# and widening a base employees SELECT to also carry pay_basis/pay_amount/hire_date/termination_date,
# degrading to the caller's original field list on a pre-migration database so every salary code path
# is a silent no-op until both 416 and 417 have run (see payroll_salary.py PAY_FIELDS).
def _tenant_pp_settings(org_id, so=None):
    try:
        rows = ((so or sb()).table("tenants").select(
            "work_week_start_dow,pay_period_type,payday_dow,payday_weeks_after,biweekly_anchor,timezone"
        ).eq("org_id", org_id).limit(1).execute().data) or []
    except Exception:
        rows = []
    return payroll_salary.tenant_pay_period_settings(rows[0] if rows else {})


def _employees_with_pay_fields(org_id, base_fields, eq: dict = None, so=None):
    """`eq` applies additional `.eq(k, v)` filters SERVER-SIDE (Gate-1 N3 — house perf doctrine:
    filter in the query, not fetch-all-then-filter in Python) — e.g. `{"employee_id": employee_id}`
    for a single-employee lookup, same as any other org-scoped query in this file."""
    def _q(fields):
        q = (so or sb()).table("employees").select(fields).eq("org_id", org_id)
        for k, v in (eq or {}).items():
            q = q.eq(k, v)
        return q
    # `pay_from_schedule` (mig 1073) is the per-EMPLOYEE half of the hours basis — owner ruling
    # 2026-11-16: paying from the schedule is a per-REP option, not a store or market one. The pay
    # path could not honour it while this read did not project it, so it is asked for FIRST and the
    # ladder falls back column by column (§4b.1 ANY-SUBSET): a pre-1073 database keeps exactly the
    # rows, and exactly the money, it has today.
    # ABSENCE IS NEVER ZERO (§CORE-17.3i). The ladder falls back on a MISSING COLUMN; it must not
    # swallow a failed READ. An empty roster here is a $0.00 payroll for the whole org, which reads
    # like a counted figure — so the last rung's exception is raised, exactly as it always was.
    # `pay_allocation` (mig 1168, §STOREOPS-22) is the per-EMPLOYEE declaration of whether their pay
    # belongs to a store at all — OWNER DIRECTIVE 2026-12-17, "company overhead, no store". It takes
    # the SAME any-subset rung as `pay_from_schedule` above it rather than joining PAY_FIELDS,
    # because PostgREST rejects the whole select if any named column is missing: adding it to that
    # combined list would take pay_basis/pay_amount down with it on a database where 1168 has not
    # run, and the entire salary feature would silently become a no-op (the mistake migration 416's
    # own header made, recorded in payroll_salary.PAY_FIELDS).
    _last = None
    for fields in (f"{base_fields},{payroll_salary.PAY_FIELDS},{_hours_basis.CHANGE_FIELD},"
                   f"{payroll_salary.ALLOCATION_FIELD}",
                   f"{base_fields},{payroll_salary.PAY_FIELDS},{_hours_basis.CHANGE_FIELD}",
                   f"{base_fields},{payroll_salary.PAY_FIELDS}",
                   base_fields):
        try:
            return _q(fields).execute().data or []
        except Exception as e:
            _last = e
    raise _last


def _warn_salary_override_failed(response, org_id, endpoint, exc):
    """Gate-1 N5 fix (2026-07-27): the salary-override call sites (GET /payroll, /payroll-by-store,
    hr's /compensation) wrap the whole override in a try/except so a bug there can NEVER break the
    base hourly report — but a bare `except Exception: pass` makes a real failure silently revert a
    salaried employee's row to $0-hourly with no signal anywhere, which is the exact failure mode the
    house doctrine calls out as unacceptable. This (a) always prints a WARN (visible in Railway logs,
    matching `_log_payroll_change`'s own WARN-on-failure convention) and (b) sets a response header
    (`X-Salary-Override-Warning`) — never a response BODY field, since GET /payroll returns a bare
    JSON array and changing that shape would break every existing consumer; a header is the one
    channel that's genuinely additive regardless of whether the endpoint returns a list or a dict."""
    print(f"WARN salary pay-basis override failed for org {org_id} on {endpoint}: {exc}")
    if response is not None:
        try:
            response.headers["X-Salary-Override-Warning"] = f"salary override failed on {endpoint}: {str(exc)[:180]}"
        except Exception:
            pass


def _resolve_range(month, start, end):
    """(lo, hi) exclusive-upper-bound date strings for payroll aggregation. Precedence: explicit
    start/end (INCLUSIVE on both ends, per RULE ONE-style caller ergonomics — a "Jan 1 to Jan 31" range
    should include the 31st) > legacy `month` ('YYYY-MM', exclusive-next-month-1st, unchanged) > open
    range (None, None — the original no-filter behavior). Raises HTTPException(400) on a malformed date
    or start > end so a bad picker/URL never silently returns the wrong period's money."""
    if start or end:
        if not (start and end):
            raise HTTPException(400, "start and end must both be provided together")
        try:
            d_start = _date.fromisoformat(str(start)[:10])
            d_end = _date.fromisoformat(str(end)[:10])
        except ValueError:
            raise HTTPException(400, "start/end must be ISO dates (YYYY-MM-DD)")
        if d_start > d_end:
            raise HTTPException(400, "start must be on or before end")
        return d_start.isoformat(), (d_end + timedelta(days=1)).isoformat()
    if month:
        parts = str(month).split("-")
        y, m = int(parts[0]), int(parts[1])
        return f"{month}-01", (f"{y + 1}-01-01" if m == 12 else f"{y}-{m + 1:02d}-01")
    return None, None


# ── Inactive-employee phantom-schedule fix (2026-07-25, owner: "the employees assigned to [inactive
# stores] are inactive but they still appear in the payroll and the storeops report") ──────────────
# Money-adjacent rule (owner-confirmed): an employee row must appear iff they have REAL activity in
# the range (a closed timelog punch, or a shift with GENUINELY recorded actual_hours) — a
# terminated-mid-period employee with real worked hours must still appear AND be paid their real rate
# (never blanket-filtered by is_active). What must drop is a schedule-only PHANTOM shift for an
# INACTIVE employee (actual_hours==0, so the normal actual==0->scheduled fallback would otherwise
# fabricate paid hours for a shift that was never actually worked, left over from before they were
# deactivated). Applied IDENTICALLY to both /payroll and /payroll-by-store, and to BOTH the mig-407
# RPC fast path and the legacy Python path, via ONE shared code path below (not reimplemented per
# path) — an inactive employee's contribution is ALWAYS computed here, never through the RPC groups
# (which can't be phantom-filtered after their SQL-side aggregation) or the legacy per-row loops
# (which are told to skip inactive employees entirely and let this path handle them).
def _inactive_ids_from(employees_rows):
    """employee_id set of employees explicitly marked inactive. `is_active` is a NULLABLE column —
    Gate-1 LOW-B2 (2026-07-26): NULL/missing must be treated as ACTIVE (matching every frontend
    picker's `s.is_active !== false` convention, and the column's own `DEFAULT true`), never folded
    into the inactive/phantom-filtering path on an absent flag. Only an EXPLICIT `is_active=false`
    counts."""
    return {e.get("employee_id") for e in employees_rows
            if e.get("employee_id") and e.get("is_active") is False}


def _shift_contributes_hours(s) -> bool:
    """True iff a shift row carries ANY hours — scheduled_hours>0 OR actual_hours>0.

    $0-clocked-day fix (2026-08-24, payroll investigation): only such a shift may SHADOW a same-day
    closed punch out of payroll (the no-double-count rule). A pure ZERO-HOUR shell — the row
    `clock_in_override` inserts to put an unscheduled store "on record" (status='scheduled', NO
    scheduled_hours/actual_hours) — contributes nothing to pay, so letting it suppress the rep's real
    6.5h punch paid them $0 for a full worked day. This is the SAME distinction the inactive-employee
    path already draws with `real_shifts` (actual_hours>0), widened here to `scheduled_hours>0 OR
    actual_hours>0` so a genuine SCHEDULED shift (sched>0, act not yet reconciled) still suppresses
    its punch exactly as before — the schedule-vs-punch policy on real scheduled days is UNCHANGED;
    only the never-paying zero shell stops hiding a punch. Never double-counts: a shell adds 0 hours,
    so counting its punch is the only contribution that day."""
    return float(s.get("scheduled_hours") or 0) > 0 or float(s.get("actual_hours") or 0) > 0


# ════════════════════════════════════════════════════════════════════════════════════════════════
# PUNCH-DRIVEN PAY (owner directive 2026-08-24 — approved change to the pay model)
# ════════════════════════════════════════════════════════════════════════════════════════════════
# When a rep has a CLOSED punch (timelog.hours NOT NULL) on a (employee_id, work_date), the PUNCH
# hours are AUTHORITATIVE for pay on that day — overriding scheduled_hours. A 6.6h punch pays 6.6h,
# not the scheduled 6.3h. With NO closed punch that day, pay stays schedule-driven (scheduled_hours),
# exactly as before. Open / forgot-to-clock-out punches (hours IS NULL) are NOT a punch here.
#
# PRECEDENCE (owner constraint, money-critical):  manual correction  >  closed punch  >  scheduled.
# A MANUAL correction is a human-set `shifts.actual_hours` (> 0). The ONLY writer of
# shifts.actual_hours anywhere in the codebase is PATCH /storeops/shifts (update_shift, the DM edit
# path), which logs the change to storeops.payroll_change_log — nothing auto-reconciles a punch into
# shifts.actual_hours (clock_out and the force-clockout sweep write ONLY storeops.timelog). So
# `actual_hours > 0` is, by construction, a manual correction, and it must WIN over the raw punch (a
# DM who fixed a forgotten punch must not be overwritten by a partial/again-forgotten punch). This is
# a READ-TIME preference (design A): no mutation of shifts, no backfill — historical months fix
# themselves. Applied IDENTICALLY across get_payroll (legacy), get_payroll_by_store (legacy), the
# payroll_month_rows RPC (migration 914), and the actual-hours drill-down, so all four reconcile.
#
# Keys are the RAW employee_id (shifts may carry a numeric id, kiosk punches the business id) — the
# SAME raw-id grain the mig-407 anti-join and the legacy shift_days set already used, so the existing
# identity-merge / double-count behavior is preserved unchanged; only the hours DECISION changes.
def _hours_basis_cfg(org_id, so=None):
    """This org's declared hours basis (index §14y). ONE read, cached in the one home."""
    return _hours_basis.load_config(so or sb(), org_id)


def _punch_driven_day_maps(shifts, timelog, hours_cfg=None):
    """(manual_shift_days, closed_punch_days), each: raw employee_id -> set of 'YYYY-MM-DD'.

    manual_shift_days: days the employee has a shift with actual_hours>0 (a human correction — see
    module note above; actual_hours>0 == manual). closed_punch_days: days with >=1 punch this org
    counts as EVIDENCE.

    WHICH PUNCHES COUNT IS NOT DECIDED HERE any more (2026-10-10, index §14y). It is
    `payroll_hours_basis.punch_usability` — the ONE home — so the open-punch and auto-clocked-out
    policy is stated once instead of being re-derived by every reader of this table. Under the
    shipped house default the answer is byte-identical to the pre-change `clock_out and hours is not
    None` test; under a clocked-only org an auto-closed punch stops being a measurement.
    """
    cfg = hours_cfg if isinstance(hours_cfg, dict) else _hours_basis.resolve_config(None)
    manual_days: dict = {}
    punch_days: dict = {}
    for s in shifts or []:
        if float(s.get("actual_hours") or 0) > 0:
            eid = s.get("employee_id")
            if eid is not None:
                manual_days.setdefault(eid, set()).add(str(s.get("shift_date") or "")[:10])
    for t in timelog or []:
        ok, _why = _hours_basis.punch_usability(t, cfg)
        if ok:
            eid = t.get("employee_id")
            if eid:
                punch_days.setdefault(eid, set()).add(str(t.get("work_date") or "")[:10])
    return manual_days, punch_days


def _shift_actual_contribution(s, manual_days, punch_days, hours_cfg=None, employee_row=None):
    """Effective ACTUAL hours a shift row contributes to PAY, per THE one home (index §14y).

    THE ARITHMETIC IS NO LONGER HERE. It is `payroll_hours_basis.resolve_shift_row`, which answers
    the same question for every payroll and labour surface in the platform — this function only
    assembles the day's evidence from the two day-maps and hands it over. Under the shipped house
    default the three outcomes are byte-identical to the pre-2026-10-10 code:

      * actual_hours            if actual_hours > 0        — a manual DM correction ALWAYS wins
                                                             (basis `clocked_corrected`).
      * 0                       elif an evidential punch exists that day AND no manual correction
                                that day — the punch drives pay and is counted at its own store
                                (basis `measured_zero` from this row's point of view).
      * scheduled_hours         else — no punch that day (basis `schedule_opt_in`: the hours are
                                the SCHEDULE'S, and under a clocked-only org they are 0 and the
                                basis says `not_measured_unpaid` instead of paying them silently).
    """
    cfg = hours_cfg if isinstance(hours_cfg, dict) else _hours_basis.resolve_config(None)
    eid = s.get("employee_id")
    d = str(s.get("shift_date") or "")[:10]
    cell = {"scheduled": float(s.get("scheduled_hours") or 0),
            "shift_actual": max(0.0, float(s.get("actual_hours") or 0)),
            "shift_actual_rows": 1 if float(s.get("actual_hours") or 0) > 0 else 0}
    if d in punch_days.get(eid, ()) and d not in manual_days.get(eid, ()):
        # The punch is this day's measurement. Its HOURS are counted from the punch row itself (at
        # the store the person actually stood in), so the evidence handed over carries presence
        # only — which is exactly `_punch_counts_for_pay`'s other half of the same no-double-count
        # rule, now stated in one place rather than two.
        cell["_raw_punches"] = [{"clock_out": d, "hours": 0.0}]
    # `d` is this row's own business date — it decides which side of this org's
    # `clocked_basis_effective_from` floor the day falls on (owner ruling 2026-10-12, mig 1076).
    hrs, _basis, _detail = _hours_basis.resolve_shift_row(s, cfg, employee_row, cell, d)
    return hrs


def _shift_actual_contribution_with_basis(s, manual_days, punch_days, hours_cfg=None, employee_row=None):
    """`(hours, basis)` — the SAME answer as `_shift_actual_contribution`, with the basis kept.

    Owner, 2026-10-10: *"mention on the report why you are doing so"*. The hours and the reason they
    are those hours are ONE fact, and a surface that shows the figure without it asks the reader to
    guess. This exists so the caller that wants to SAY why dereferences the same resolution rather
    than running a second one beside it — `_shift_actual_contribution` is this function's first
    element, so the two cannot drift.
    """
    cfg = hours_cfg if isinstance(hours_cfg, dict) else _hours_basis.resolve_config(None)
    eid = s.get("employee_id")
    d = str(s.get("shift_date") or "")[:10]
    cell = {"scheduled": float(s.get("scheduled_hours") or 0),
            "shift_actual": max(0.0, float(s.get("actual_hours") or 0)),
            "shift_actual_rows": 1 if float(s.get("actual_hours") or 0) > 0 else 0}
    if d in punch_days.get(eid, ()) and d not in manual_days.get(eid, ()):
        cell["_raw_punches"] = [{"clock_out": d, "hours": 0.0}]
    hrs, basis, _detail = _hours_basis.resolve_shift_row(s, cfg, employee_row, cell, d)
    return hrs, basis


def _punch_counts_for_pay(t, manual_days, hours_cfg=None):
    """True iff this punch contributes its hours to pay — `payroll_hours_basis.punch_counts_for_pay`
    (index §14y), the ONE home for the precedence `correction > punch`.

    It counts iff this org treats the punch as evidence AND no manual correction (a shift with
    actual_hours>0) exists that day for the SAME raw employee_id. Under the shipped house default
    that is byte-identical to the pre-2026-10-10 test; a clocked-only org additionally stops
    counting an open or auto-closed punch, and `payroll_hours_basis` reports it rather than paying
    it."""
    cfg = hours_cfg if isinstance(hours_cfg, dict) else _hours_basis.resolve_config(None)
    eid = t.get("employee_id")
    d = str(t.get("work_date") or "")[:10]
    cell = {"day": d, "shift_actual": 1.0 if d in manual_days.get(eid, ()) else 0.0}
    return _hours_basis.punch_counts_for_pay(t, cell, cfg, d)


def _inactive_activity_rows(org_id, lo, hi, inactive_ids, so=None):
    """(real_shifts, timelog_rows) for INACTIVE employees only. real_shifts = storeops.shifts rows
    (is_deleted=false, in [lo,hi) when given) with actual_hours GENUINELY > 0 — a schedule-only row
    (actual_hours 0/blank) is dropped right here, at the source, for every caller. timelog_rows =
    CLOSED punches only (never phantom by definition, always real activity) MINUS any punch whose
    (employee_id, work_date) is already covered by a SURVIVING real shift (Gate-1 MAJOR-B1,
    2026-07-26: without this, a real shift AND its own same-day punch both counted — the active
    path's "already represented by a shift that day -> never double-count" invariant had been
    dropped for inactive employees, e.g. 6h shift + 6h punch on the same day summed to a fabricated
    12h/$240 instead of 6h/$120). A PHANTOM shift (actual_hours==0, already excluded from
    real_shifts above) must NOT block its day — that's the point of this whole feature: the
    phantom-dropped + punch-counted cell is the CORRECT behavior and must keep working exactly as
    before this fix."""
    if not inactive_ids:
        return [], []
    try:
        q = (so or sb()).table("shifts").select("*").eq("org_id", org_id).eq("is_deleted", False)
        if lo and hi:
            q = q.gte("shift_date", lo).lt("shift_date", hi)
        shifts = q.in_("employee_id", list(inactive_ids)).execute().data or []
    except Exception:
        shifts = []
    real_shifts = [s for s in shifts if float(s.get("actual_hours") or 0) > 0]
    # (employee_id, work_date) pairs already covered by a REAL (surviving) shift — mirrors the
    # active-path `shift_days` invariant, but scoped to real_shifts only so a phantom shift's day
    # stays open for its punch to count (see harness checks for both cases explicitly).
    real_shift_days = {(s.get("employee_id"), str(s.get("shift_date") or "")[:10]) for s in real_shifts}
    try:
        q2 = ((so or sb()).table("timelog").select("employee_id,employee_name,hours,clock_out,work_date,store_code")
              .eq("org_id", org_id))
        if lo and hi:
            q2 = q2.gte("work_date", lo).lt("work_date", hi)
        tl = q2.in_("employee_id", list(inactive_ids)).limit(20000).execute().data or []
    except Exception:
        tl = []
    timelog_rows = [t for t in tl if t.get("clock_out") and t.get("hours") is not None
                     and (t.get("employee_id"), str(t.get("work_date") or "")[:10]) not in real_shift_days]
    return real_shifts, timelog_rows


def _merge_inactive_into_payroll(summary, store_hours, emp_map, real_shifts, timelog_rows):
    """Fold an INACTIVE employee's real-activity-only rows into /payroll's summary + store_hours —
    real_shifts already guarantee actual_hours>0, so the act==0->scheduled fallback never applies."""
    for s in real_shifts:
        eid = s.get("employee_id")
        emp = emp_map.get(eid, {})
        if eid not in summary:
            summary[eid] = {"employee_id": eid, "name": s.get("employee_name") or emp.get("name", ""),
                             "store": "", "pay_rate": float(emp.get("pay_rate") or 0),
                             "scheduled_hours": 0, "actual_hours": 0, "shifts": 0}
        sched = float(s.get("scheduled_hours") or 0)
        act = float(s.get("actual_hours") or 0)
        summary[eid]["scheduled_hours"] += sched
        summary[eid]["actual_hours"] += act
        summary[eid]["shifts"] += 1
        st = (s.get("store_code") or "").strip()
        if st:
            sh = store_hours.setdefault(eid, {})
            sh[st] = sh.get(st, 0.0) + sched + act
    for t in timelog_rows:
        eid = t.get("employee_id")
        if not eid:
            continue
        emp = emp_map.get(eid, {})
        if eid not in summary:
            summary[eid] = {"employee_id": eid, "name": t.get("employee_name") or emp.get("name", ""),
                             "store": "", "pay_rate": float(emp.get("pay_rate") or 0),
                             "scheduled_hours": 0, "actual_hours": 0, "shifts": 0}
        hrs = float(t.get("hours") or 0)
        summary[eid]["actual_hours"] += hrs
        st = (t.get("store_code") or "").strip()
        if st:
            sh = store_hours.setdefault(eid, {})
            sh[st] = sh.get(st, 0.0) + hrs


def _merge_inactive_into_by_store(by_store, rate_map, real_shifts, timelog_rows, parts=None,
                                  priced=None):
    """Fold an INACTIVE employee's real-activity-only rows into /payroll-by-store's by_store map.

    `parts` is §STOREOPS-21's per-(store, person) ledger: a terminated employee's real hours are part
    of the figure, so they must be part of what the drill-down shows it is made of."""
    for s in real_shifts:
        store = (s.get("store_code") or "").strip()
        if not store:
            continue
        eid = s.get("employee_id")
        sched = float(s.get("scheduled_hours") or 0)
        act = float(s.get("actual_hours") or 0)
        hrs = act if act > 0 else sched   # act is always >0 here (real_shifts is pre-filtered)
        rate = rate_map.get(eid, 0.0)
        d = by_store.setdefault(store, {"store_code": store, "hours": 0.0, "amount": 0.0})
        d["hours"] += hrs
        d["amount"] += hrs * rate
        if parts is not None:
            _labour_parts.add(parts, store, eid, hours=hrs, amount=hrs * rate,
                              basis="inactive_shift",
                              priced=(priced or {}).get(eid, True))
    for t in timelog_rows:
        eid = t.get("employee_id")
        store = (t.get("store_code") or "").strip()
        if not eid or not store:
            continue
        hrs = float(t.get("hours") or 0)
        rate = rate_map.get(eid, 0.0)
        d = by_store.setdefault(store, {"store_code": store, "hours": 0.0, "amount": 0.0})
        d["hours"] += hrs
        d["amount"] += hrs * rate
        if parts is not None:
            _labour_parts.add(parts, store, eid, hours=hrs, amount=hrs * rate,
                              basis="inactive_clock",
                              priced=(priced or {}).get(eid, True))


# ════════════════════════════════════════════════════════════════════════════════════════════════
# PAYROLL CHANGE LOG (owner directive 2026-07-27, Deliverable 4): "track and highlight any changes
# done by the DM to fix the hours manually" — an append-only audit trail (migration 414,
# storeops.payroll_change_log) covering every write path that alters punches/hours: shift edits
# (PATCH /shifts/{id}), manager clock-in overrides (POST /timeclock/override), manual hours
# adjustments (POST/DELETE /manual-hours), and the force-clockout sweep (both the manager "run now"
# button and the pg_cron auto-sweep). Best-effort throughout: a missing table (pre-migration-414)
# never blocks the underlying write — the log call always happens AFTER the real write succeeds and
# is wrapped in try/except.
# ════════════════════════════════════════════════════════════════════════════════════════════════
def _who_for_log(authorization, org_id=ORG_ID):
    """Best-effort {email, role, employee_id} for audit attribution — NEVER raises (a shift edit or
    manual-hours entry must still succeed even if identity resolution fails), unlike
    `_require_manager` which is a hard gate. Returns {} when the caller can't be resolved."""
    try:
        from app.modules.core.router import _uid_from_token
        uid = _uid_from_token(authorization)
        if not uid:
            return {}
        from app.core.tenant_middleware import caller_app_user
        return caller_app_user(uid, "org_id,email,role,employee_id") or {}
    except Exception:
        return {}


def _log_payroll_change(org_id, *, field, entry_point, employee_id=None, employee_name=None,
                         store_code=None, work_date=None, before=None, after=None,
                         source_table=None, source_id=None, who=None, reason=None, employee_row=None):
    """Append ONE row to storeops.payroll_change_log — the table's ONLY writer (locked,
    `harness_payroll_log_identity_lock.py`). `who` = a dict from `_who_for_log` (or
    `_require_manager`'s return, which carries the same email/role keys) — pass {} or None for a
    system-triggered change (e.g. the pg_cron force-clockout sweep). Never raises: a missing
    migration/table degrades to "no log row written", never a 500 on the real payroll write.

    WHO THE ROW IS ABOUT comes from the STORED employee, never from the caller's loose values (§19.45):
    `payroll_log_identity.resolve_log_identity` reads `employee_row` (pass it whenever you hold the
    stored row — required when `source_table='employees'`) or finds the person org-scoped from
    `employee_id` / the employees `source_id`, mints a missing business id through the one mint, and
    only falls back to `employee_id` / `employee_name` / `store_code` as hints when no one is found."""
    try:
        ident = _log_identity.resolve_log_identity(
            sb(), org_id, employee_row=employee_row, employee_id=employee_id,
            employee_name=employee_name, store_code=store_code, source_table=source_table,
            source_id=source_id, mint=_ensure_employee_id)
        row = {
            "org_id": org_id, "employee_id": ident["employee_id"], "employee_name": ident["employee_name"],
            "store_code": ident["store_code"], "work_date": (str(work_date)[:10] if work_date else None),
            "field": field, "before_value": (None if before is None else str(before)),
            "after_value": (None if after is None else str(after)),
            "entry_point": entry_point, "source_table": source_table, "source_id": (str(source_id) if source_id else None),
            "changed_by_email": (who or {}).get("email") or "system",
            "changed_by_role": (who or {}).get("role") or ("system" if not who else None),
            "reason": reason,
        }
        sb().table("payroll_change_log").insert(row).execute()
    except Exception as e:
        print(f"WARN payroll_change_log insert failed (is migration 414 applied?): {e}")


_SHIFT_LOGGED_FIELDS = ("scheduled_hours", "actual_hours", "start_time", "end_time",
                        "store_code", "shift_date", "status", "employee_id")


def _log_shift_edit(org_id, before, after, who):
    """Diff a shift PATCH's hour-relevant fields and log ONE row per changed field. `before`/`after`
    are the full shift rows (pre- and post-update)."""
    if not before or not after:
        return
    for f in _SHIFT_LOGGED_FIELDS:
        bv, av = before.get(f), after.get(f)
        if str(bv or "") == str(av or ""):
            continue
        _log_payroll_change(
            org_id, field=f, entry_point="shift_edit",
            employee_id=after.get("employee_id") or before.get("employee_id"),
            employee_name=after.get("employee_name") or before.get("employee_name"),
            store_code=after.get("store_code") or before.get("store_code"),
            work_date=after.get("shift_date") or before.get("shift_date"),
            before=bv, after=av, source_table="shifts", source_id=after.get("id") or before.get("id"),
            who=who)


@router.get("/payroll-change-log")
def payroll_change_log(start: str = "", end: str = "", employee_id: str = "", store_code: str = "",
                        entry_point: str = "", authorization: str = Header(default=""), org_id: str = ORG_ID):
    """The Payroll Change Log page's data source — every manual hours/punch correction in range,
    newest first. RULE FIVE core filters (period/store/rep) all supported; degrades to an empty list
    pre-migration-414 (never a 500)."""
    try:
        q = sb().table("payroll_change_log").select("*").eq("org_id", org_id)
        if start:
            q = q.gte("work_date", start)
        if end:
            q = q.lte("work_date", end)
        if employee_id:
            q = q.eq("employee_id", employee_id)
        if store_code:
            q = q.eq("store_code", store_code)
        if entry_point:
            q = q.eq("entry_point", entry_point)
        rows = q.order("created_at", desc=True).limit(5000).execute().data or []
    except Exception:
        return {"items": [], "available": False}
    ks = scope_keyset(authorization, org_id)
    if ks is not None:
        rows = [r for r in rows if in_keyset(ks, r.get("store_code"))]
    # PAY VISIBILITY (mig 434, owner directive 2026-09-10). `update_employee` logs every
    # _PAY_LOGGED_FIELDS edit here with its BEFORE/AFTER value — so for field='pay_rate' /
    # 'pay_amount' this list is a per-employee salary feed. The gate REDACTS the two value keys on
    # exactly those rows (strip-not-zero: the keys are deleted) and leaves the row itself, so a
    # caller who may not see pay still sees THAT a pay field was changed, by whom and when — the
    # audit trail survives, the dollars do not. Hours/punch corrections are untouched.
    _pay_value_rows = [r for r in rows
                       if isinstance(r, dict) and str(r.get("field") or "") in _PAY_MONEY_LOG_FIELDS]
    if _pay_value_rows and not _payvis.can_see_pay(authorization or "", org_id, client=get_supabase()):
        _payvis.strip_pay(_pay_value_rows, fields=("before_value", "after_value"))
    return {"items": rows, "available": True}


def get_payroll(month: str = None, start: str = None, end: str = None,
                 authorization: str = Header(default=""), org_id: str = ORG_ID, response: Response = None):
    """Returns scheduled vs actual hours per employee for payroll.

    NOTE (mig 434): this is the shared, UNGATED computation — the HTTP route is `get_payroll_route`
    below, which applies the pay-visibility gate. In-process callers (payroll_approval, over-hours,
    the harnesses) call THIS function and stay byte-identical; each surface applies its own gate.

    Accepts EITHER the legacy `month` ('YYYY-MM', unchanged, still byte-identical) OR an explicit
    `start`/`end` ISO date range (both inclusive) for an arbitrary pay period — biweekly, semimonthly,
    custom — for ANY tenant (org_id stays the query-param scope, RULE ONE). start/end win if both given."""
    lo, hi = _resolve_range(month, start, end)
    # ALL employees (active OR not), not active-only: a terminated employee with REAL worked hours
    # must still be paid their real rate (2026-07-25 fix) — matches /payroll-by-store's existing
    # all-employees rate_map. Row EXISTENCE for an inactive employee is still gated on real activity
    # below (_inactive_activity_rows), so this alone does not resurrect a schedule-only phantom.
    employees = _employees_with_pay_fields(org_id, "id,name,employee_id,pay_rate,home_store,is_active")

    emp_map = {e["employee_id"]: e for e in employees}
    inactive_ids = _inactive_ids_from(employees)
    summary = {}
    # employee_id -> {store_code: hours-weight}. RULE FIVE (§3d) store filter: a floater's row must
    # attribute to the store they actually WORKED THE MOST this month, not just whichever shift the
    # DB happened to return first (the old behavior) or their static home_store.
    store_hours: dict = {}

    # ── THE mig-914 RPC FAST PATH IS RETIRED FROM THE PAY PATH (2026-11-11, §STOREOPS-07) ───────
    # `storeops.payroll_month_rows` decided the precedence `correction > closed punch > schedule`
    # IN SQL. It could not read `storeops.manual_hours` and it could not read
    # `storeops.payroll_hours_basis_config`, so whenever it answered — which was on every call that
    # named a month or a range, i.e. every call this report makes — the tenant's own declaration and
    # every hand-typed correction were silently out of the figure. That is the owner's report of
    # 2026-11-11 ("i just fixed the hours in ny logistics ... it still shows the old hours"), and it
    # is the duplicate-derivation defect the index rules forbid: two paths answered "what are this
    # person's paid hours" and only one of them could see the facts.
    #
    # IT IS NOT REPLACED BY A CLEVERER RPC. The question needs per-(person, day) evidence and a
    # config row; an aggregate cannot carry either. So the ONE derivation is the Python path below,
    # which dereferences `payroll_hours_basis` — the one home — exactly as the other four pay
    # surfaces already do. `harness_hours_correction_reaches_figure.py` §E1 fails the build if a
    # second one reappears here.
    #
    # ALSO WORTH KNOWING: `harness_payroll_rpc_equivalence.py`, the lock that would have caught this
    # drift, was pinned on `harness_unrun_pending.txt` (never run in CI) and had rotted to 26
    # passed / 8 failed on `main` — the fast path had stopped emitting the basis keys entirely. A
    # lock nobody runs is not a lock.
    # THE ONE PATH: full row fetch + Python aggregation, dereferencing the one home per row.
    # Inactive employees are excluded from this loop and recomputed via the shared, phantom-aware
    # _inactive_activity_rows path below.
    q = sb().table("shifts").select("*").eq("org_id", org_id).eq("is_deleted", False)
    if lo and hi:
        q = q.gte("shift_date", lo).lt("shift_date", hi)
    shifts = q.execute().data or []
    # Fetch the period's CLOSED punches up-front so the shift loop below already knows which days
    # are punch-driven (PUNCH-DRIVEN PAY, 2026-08-24). Open range (month=None) has no timelog
    # basis -> empty, so the shift loop degrades to the pre-existing act>0?act:sched behavior.
    tl = []
    if lo and hi:
        tl = (sb().table("timelog").select("employee_id,employee_name,hours,clock_out,work_date,store_code")
              .eq("org_id", org_id).gte("work_date", lo).lt("work_date", hi).limit(20000).execute().data) or []
    _hb_cfg = _hours_basis_cfg(org_id)
    manual_days, punch_days = _punch_driven_day_maps(shifts, tl, _hb_cfg)
    for s in shifts:
        eid = s.get("employee_id")
        if eid in inactive_ids:
            continue   # handled by _inactive_activity_rows below (phantom-schedule-only excluded there)
        emp = emp_map.get(eid, {})
        if eid not in summary:
            summary[eid] = {
                "employee_id": eid,
                "name": s.get("employee_name") or emp.get("name", ""),
                "store": "",  # filled below from store_hours (dominant store), home_store fallback
                "pay_rate": float(emp.get("pay_rate") or 0),
                "scheduled_hours": 0,
                "actual_hours": 0,
                "shifts": 0,
            }
        sched = float(s.get("scheduled_hours") or 0)
        # PUNCH-DRIVEN PAY: actual_hours>0 (manual) wins; else the punch drives (shift -> 0) on a
        # day with a closed punch and no manual correction; else the scheduled fallback. The punch
        # itself is added by the timelog loop below, so a punch-driven day counts its hours ONCE.
        # The EMPLOYEE ROW is carried to the one home so this report honours the per-rep
        # `pay_from_schedule` tick (mig 1073) — owner ruling 2026-11-16. It was resolved with `None`
        # here, i.e. the org default for everyone, while the finance copy of the same computation
        # read the tick: the two surfaces could not agree about a rep whose tick differs from it.
        act, _act_basis = _shift_actual_contribution_with_basis(s, manual_days, punch_days, _hb_cfg, emp)
        summary[eid]["scheduled_hours"] += sched
        summary[eid]["actual_hours"]    += act
        summary[eid]["shifts"] += 1
        # WHY THESE HOURS (owner 2026-10-10). Additive and purely explanatory: the figures above
        # are untouched. A day the punch measured contributes `measured_zero` here and its hours
        # arrive from the punch loop below as `clocked` — so the tally shows BOTH, which is the
        # honest account of a period that mixes punched and scheduled days.
        _bt = summary[eid].setdefault("hours_by_basis", {})
        _bt[_act_basis] = round(_bt.get(_act_basis, 0.0) + act, 4)
        st = (s.get("store_code") or "").strip()
        if st:
            sh = store_hours.setdefault(eid, {})
            sh[st] = sh.get(st, 0.0) + sched + act

    # UNIVERSAL FALLBACK (2026-07-18, payroll data-flow audit — luxelink showed employees+shifts+rates
    # but an empty Payroll Report for periods where reps clock in via the kiosk without a formal
    # schedule entered): a real clock-in/out is "existing platform data" this report was silently
    # dropping whenever no shifts row existed for that employee/day. Under PUNCH-DRIVEN PAY a punch
    # counts UNLESS a manual correction (shift.actual_hours>0) covers its day — a merely-scheduled
    # shift no longer suppresses it (the schedule contributed 0 above, so the punch is what's paid,
    # never both). scheduled_hours stays 0 for a punch with no schedule of its own.
    if lo and hi:
        for t in tl:
            if not (t.get("clock_out") and t.get("hours") is not None):
                continue   # only CLOSED punches count (matches /payroll-raw's own rule)
            eid = t.get("employee_id")
            if eid in inactive_ids:
                continue   # handled by _inactive_activity_rows below (always real activity, no fallback needed)
            wd = str(t.get("work_date") or "")[:10]
            if not eid or not wd or not _punch_counts_for_pay(t, manual_days, _hb_cfg):
                continue   # manual correction that day wins -> punch excluded (never double-count)
            emp = emp_map.get(eid, {})
            if eid not in summary:
                summary[eid] = {
                    "employee_id": eid,
                    "name": t.get("employee_name") or emp.get("name", ""),
                    "store": "",
                    "pay_rate": float(emp.get("pay_rate") or 0),
                    "scheduled_hours": 0,
                    "actual_hours": 0,
                    "shifts": 0,
                }
            hrs = float(t.get("hours") or 0)
            summary[eid]["actual_hours"] += hrs
            # The punch's own basis, from the one home — never the word 'clocked' spelled here.
            _pb = _hours_basis.CLOCKED
            _bt = summary[eid].setdefault("hours_by_basis", {})
            _bt[_pb] = round(_bt.get(_pb, 0.0) + hrs, 4)
            st = (t.get("store_code") or "").strip()
            if st:
                sh = store_hours.setdefault(eid, {})
                sh[st] = sh.get(st, 0.0) + hrs


    # ══════════════════════════════════════════════════════════════════════════════════════════════
    # THE CORRECTION A HUMAN TYPED (owner report 2026-11-11, §STOREOPS-07)
    # ══════════════════════════════════════════════════════════════════════════════════════════════
    # *"i just fixed the hours in ny logistics , went in to check it still shows the old hours,
    # check and fix for good platform wide"*.
    #
    # 616 corrections sat in `storeops.manual_hours` (51 house, 565 LuxeLink; ±4,441h gross) and
    # NOTHING on any pay path read them — this endpoint said so in its own comment and the drill-down
    # reported it as a live defect. Meanwhile `shifts.actual_hours`, the one correction the figure DID
    # honour, is written by nothing in the product: the whole frontend displays it in seven places and
    # writes it in none. So no correction a manager could reach moved any figure, on any tenant.
    #
    # THE RULE IS THE ONE HOME'S, NOT THIS FUNCTION'S. `payroll_hours_basis.corrections_by_day` says
    # how much a day MOVES — a correction is a DELTA on what was measured, floored so a day can never
    # pay negative hours, skipped entirely for an org that declared `count_manual_hours = false` or
    # for a day before its `corrections_effective_from`. This leg only APPLIES the answer, the same
    # way the lunch deduction below applies its own. Nothing about the rule is spelled here.
    #
    # WHY A SEPARATE LEG AND NOT A FOURTH TERM IN THE LOOPS ABOVE. A `manual_hours` row carries NO
    # store (mig 045) — those hours have no shift to attribute to — and this endpoint is the one pay
    # surface that sums a day out of BOTH a shift loop and a punch loop. So the day's delta is
    # resolved once and attributed to the store that day's own evidence names, falling back to the
    # employee's home store. A term inside either loop would miss every day the OTHER loop owns,
    # which for NY LOGISTICS is every day it has (it holds punches and not one shift row).
    #
    # NEVER BREAKS PAYROLL. A missing `manual_hours` table (mig 045 not run) reports a blocker and
    # applies nothing — the uncorrected figure, never an error and never a zero.
    _corr_applied = {}
    try:
        _ev_rows, _ev_blockers = _payroll_evidence.read_pay_evidence(sb(), org_id, lo, hi)
        _corr_rows = [m for m in (_ev_rows.get("manual") or [])
                      if m.get("employee_id") not in inactive_ids]
        if _corr_rows:
            _corr_ev = _hours_basis.build_evidence(
                shifts=shifts, punches=tl,
                manual_rows=_corr_rows)
            _deltas = _hours_basis.corrections_by_day(_corr_ev, _hb_cfg,
                                                      employee_rows=employees)
            # WHICH STORE a correction's hours belong to: the store that day's own evidence names
            # (the punch's, else the shift's), else the person's home store. Derived from the rows
            # already in hand — never a store spelled here, never a store guessed.
            _day_store = {}
            for _s in (shifts or ()):
                _k = (_s.get("employee_id"), str(_s.get("shift_date") or "")[:10])
                _st = (_s.get("store_code") or "").strip()
                if _st:
                    _day_store.setdefault(_k, _st)
            for _t in (tl or ()):
                _k = (_t.get("employee_id"), str(_t.get("work_date") or "")[:10])
                _st = (_t.get("store_code") or "").strip()
                if _st:
                    _day_store[_k] = _st          # a punch names where the person actually stood
            for (_eid, _d), _delta in _deltas.items():
                if not _delta:
                    continue
                _emp = emp_map.get(_eid, {})
                if _eid not in summary:
                    # A correction for a day with NO shift and NO punch is the "didnt clock in" case,
                    # and it is the whole reason a person can be missing from `summary` here. Their
                    # row is created rather than dropped: a corrected day is a worked day.
                    summary[_eid] = {"employee_id": _eid, "name": _emp.get("name", ""), "store": "",
                                     "pay_rate": float(_emp.get("pay_rate") or 0),
                                     "scheduled_hours": 0, "actual_hours": 0, "shifts": 0}
                _row = summary[_eid]
                # The clamp the one home applies per DAY, applied again to the employee's PERIOD
                # total — this endpoint's own figure can be lower than the one home's base (the lunch
                # deduction, a store split), and a correction may not take a period negative either.
                _delta = max(_delta, -float(_row["actual_hours"] or 0))
                if not _delta:
                    continue
                _row["actual_hours"] = round(float(_row["actual_hours"] or 0) + _delta, 2)
                _bt = _row.setdefault("hours_by_basis", {})
                _bt[_hours_basis.CLOCKED_CORRECTED] = round(
                    _bt.get(_hours_basis.CLOCKED_CORRECTED, 0.0) + _delta, 4)
                _row["hours_corrected"] = round(float(_row.get("hours_corrected") or 0) + _delta, 2)
                _corr_applied[(_eid, _d)] = _delta
                _st = _day_store.get((_eid, _d)) or (_emp.get("home_store") or "").strip()
                if _st:
                    _sh = store_hours.setdefault(_eid, {})
                    _sh[_st] = round(_sh.get(_st, 0.0) + _delta, 4)
        if _ev_blockers:
            # "We could not look" and "nobody typed a correction" must never print the same.
            for _r in summary.values():
                _r["corrections_unreadable"] = sorted({str(b.get("table") or "?")
                                                       for b in _ev_blockers})
    except Exception:
        pass        # a correction read may never break payroll itself

    # Inactive employees: ALWAYS computed via this ONE shared, phantom-aware path (never via the per-row loops
    # above, which explicitly skip them) — money-adjacent
    # rule: real activity (a genuinely-clocked/worked hour) still appears and is paid at their real
    # rate; a leftover schedule-only shift for someone since deactivated does not.
    real_shifts, tl_rows = _inactive_activity_rows(org_id, lo, hi, inactive_ids)
    _merge_inactive_into_payroll(summary, store_hours, emp_map, real_shifts, tl_rows)

    # LUNCH-BREAK AUTO-DEDUCTION (owner directive 2026-07-27, Deliverable 3) — subtracts from ACTUAL
    # hours only (scheduled_hours/scheduled_pay untouched), keyed off storeops.timelog.employee_id
    # (ALWAYS the business id, per payroll_identity.py's root-cause writeup) so it always lands on the
    # correct `summary` bucket here, BEFORE the numeric-id/business-id merge below sums it forward.
    # `actual_pay` below is computed FROM the netted actual_hours, so hourly pay = (hours - deduction) x
    # rate automatically. EQUIVALENCE (byte-identical to base until migration 418 runs): `summary` rows
    # gain a `lunch_deduction_hours` key ONLY inside the `available` branch below — never added at all
    # (not even as a 0.0) when the feature is unavailable, so an existing exact-JSON-shape assertion
    # elsewhere in the test suite (and any caller diffing the raw response) sees a byte-identical
    # payload pre-migration. Never lets a failure here break payroll itself.
    try:
        _lunch = _lunch_period_deduction(org_id, lo, hi, sb())
        if _lunch.get("available"):
            for r in summary.values():
                r.setdefault("lunch_deduction_hours", 0.0)
                # HONESTY (no-silent-caps doctrine): a pathological org+range with more than
                # lunch_deduction.LUNCH_TIMELOG_FETCH_LIMIT closed punches would otherwise silently
                # under-deduct (fail-safe direction: pays MORE, never less) — flag it explicitly
                # instead, same additive-only-when-relevant convention as lunch_deduction_hours itself.
                if _lunch.get("limit_hit"):
                    r["lunch_deduction_data_capped"] = True
            for _eid, _ded in _lunch["by_employee"].items():
                if _eid in summary:
                    _applied = min(_ded, summary[_eid]["actual_hours"])   # negative-hours guard
                    summary[_eid]["actual_hours"] = round(summary[_eid]["actual_hours"] - _applied, 2)
                    summary[_eid]["lunch_deduction_hours"] = round(summary[_eid]["lunch_deduction_hours"] + _applied, 2)
    except Exception:
        pass

    rows = list(summary.values())
    for r in rows:
        eid = r["employee_id"]
        sh = store_hours.get(eid)
        r["store"] = (max(sh.items(), key=lambda kv: kv[1])[0] if sh
                      else (emp_map.get(eid, {}).get("home_store") or ""))
        r["scheduled_pay"] = round(r["scheduled_hours"] * r["pay_rate"], 2)
        r["actual_pay"]    = round(r["actual_hours"] * r["pay_rate"], 2)
    # ONE ROW PER REP (owner directive 2026-07-27) — collapse the numeric-id-vs-business-id duplicate
    # rows a Schedule-created shift + a kiosk punch otherwise produce for the SAME employee. Pure
    # regrouping of already-computed numbers, never a hours×rate recompute — see
    # payroll_identity.py's module docstring for the full root-cause + presentation-only proof.
    rows = _reconcile_employee_identity(rows, employees)
    # SALARY PAY-BASIS OVERRIDE (owner directive 2026-07-27, Deliverable 3) — see payroll_salary.py's
    # module docstring. Runs AFTER the RPC-fast-path/legacy-path convergence above, so it is the ONE
    # shared point that applies regardless of which hours-aggregation branch ran. try/except: a bad
    # tenant-settings row or unexpected data must never break the base hourly report — but Gate-1 N5:
    # never SILENTLY (see _warn_salary_override_failed).
    #
    # Gate-1 F1 fix (MAJOR, 2026-07-27): apply_to_payroll_rows only overrides an EXISTING row — a
    # salaried employee with ZERO activity this period (no shift, no punch) never gets a row from the
    # activity-driven aggregation above, so they were silently MISSING from this report while still
    # correctly appearing in GET /payroll-by-store and GET /compensation (which iterate the full
    # roster, not activity). synthesize_zero_activity_rows appends a 0-hours row for exactly that case
    # — see its own docstring in payroll_salary.py.
    if lo and hi:
        try:
            pp_settings = _tenant_pp_settings(org_id)
            lo_d, hi_d = _date.fromisoformat(lo), _date.fromisoformat(hi) - timedelta(days=1)
            rows = payroll_salary.apply_to_payroll_rows(rows, employees, pp_settings, lo_d, hi_d)
            rows = payroll_salary.synthesize_zero_activity_rows(rows, employees, pp_settings, lo_d, hi_d)
        except Exception as e:
            _warn_salary_override_failed(response, org_id, "GET /payroll", e)
    # APPROVED HOURS WIN (owner directive 2026-08-11: "apply the fixes and the payroll approved as
    # Gina runs payroll which will eventually touch the p&l").
    #
    # `storeops.payroll_approval.hours_approved` was written by the Hours Approval board and read by
    # NOTHING — grep the backend and the only consumer was payroll_approval.py itself. So a DM could
    # correct someone's hours, the correction was stored and logged, and this report — the one payroll
    # is actually run from, and the one that feeds the P&L — went on showing the recomputed figure.
    # MEASURED on luxelink 2026-07-23..08-05: 25 approved rows totalling 1,789.11 h against 1,711.02 h
    # computed, so 78.09 h of human decisions were being discarded at the moment they mattered most.
    #
    # Applied LAST, deliberately: after lunch, after identity reconciliation, after the salary
    # override — an approved figure is a human's final word on the hours, so nothing may silently
    # recompute on top of it. `actual_pay` is re-derived from the approved hours for the same reason.
    if lo and hi:
        try:
            rows = _apply_approved_hours(org_id, lo, hi, rows)
        except Exception as e:
            # Never break payroll over this, but never fail silently either (Gate-1 N5).
            _warn_salary_override_failed(response, org_id, "GET /payroll (approved hours)", e)
    ks = scope_keyset(authorization, org_id)
    if ks is not None:
        rows = [r for r in rows if in_keyset(ks, r.get("store"))]
    # WHY THESE HOURS, on every row (owner 2026-10-10: *"mention on the report why you are doing
    # so"*). LAST, so it describes the figure the row actually carries after lunch, the salary
    # override, identity reconciliation and an approved human figure. `hours_basis` names the basis
    # the MOST hours came from and `hours_basis_reason` is that basis's own sentence from the one
    # home — never a sentence composed here, so screen and API cannot disagree. The tally stays
    # alongside, because a period that mixes punched and scheduled days has no single answer and
    # collapsing it to one word would be the lie this key exists to prevent.
    #
    # THE FOLD ITSELF IS NO LONGER HERE (2026-11-27). It is `payroll_hours_basis.fold_bases`,
    # because the employee dashboard's "Hours Worked" card needs the same answer and a second copy
    # would be a future divergence about the word "mixed". This loop now only applies it.
    for r in rows:
        if not {k: v for k, v in (r.get("hours_by_basis") or {}).items() if v}:
            continue
        r.update(_hours_basis.fold_bases(r.get("hours_by_basis")))
    return sorted(rows, key=lambda x: x["name"])


def _employer_tax_inputs(org_id: str, lo, hi):
    """The two facts the employer-tax rule needs besides the wages: the org's tax CONFIG and the
    wages each employee has already had taxed toward each annual cap EARLIER in the same calendar
    year. Both are read exactly the way `_payex_gather` reads them — the same table, the same
    year-to-date rule — so the payroll report's tax and the HR Payroll Expenses page's tax cannot
    disagree about a cap.

    `lo` is the pay period's first day, so "earlier in the year" means the ledger's monthly periods
    BEFORE the month `lo` falls in. A period inside a month the ledger has not booked therefore
    starts with the caps untouched, which is the same (documented) behaviour the HR page has on a
    first run and the honest one: the ledger is written when a payroll run is pressed, and a report
    may not invent wages nobody has booked.

    NEVER BREAKS THE REPORT. A missing table or a failed read degrades to the code-default config and
    empty year-to-date, never an error — the same tolerance the HR page's own reads have."""
    tax_org_row = None
    try:
        rows = sb().table("payroll_tax_config").select("*").eq("org_id", org_id).limit(1).execute().data or []
        tax_org_row = rows[0] if rows else None
    except Exception:
        tax_org_row = None
    tax_cfg = payex_resolve_tax_config(tax_org_row)

    ytd: dict = {}
    try:
        month = str(lo)[:7]
        year = month.split("-")[0]
        hist = (sb().table(payex.TAX_LEDGER)
                .select(payex.tax_ledger_select("employee", "ss_taxable", "futa_taxable",
                                                "suta_taxable"))
                .eq("org_id", org_id).gte("period", f"{year}-01").lt("period", month).execute().data) or []
        for h in hist:
            eid = h.get("employee_id")
            if not eid:
                continue
            d = ytd.setdefault(eid, {"ss": 0.0, "futa": 0.0, "suta": 0.0})
            d["ss"] += float(h.get("ss_taxable_wages") or 0)
            d["futa"] += float(h.get("futa_taxable_wages") or 0)
            d["suta"] += float(h.get("suta_taxable_wages") or 0)
    except Exception:
        ytd = {}
    return tax_cfg, ytd


@router.get("/payroll")
def get_payroll_route(month: str = None, start: str = None, end: str = None,
                       authorization: str = Header(default=""), org_id: str = ORG_ID,
                       response: Response = None):
    """HTTP surface for GET /storeops/payroll: get_payroll() + the PAY-VISIBILITY GATE (mig 434,
    pay_visibility.py — owner rule: pay-per-hour / gross pay / salary hidden below market manager,
    per-org configurable via storeops.tenants.pay_visibility). Money keys are STRIPPED server-side,
    on the payload, before serialization — the export can't carry what the screen hides (RULE FOUR).
    Hours always render, so a gated caller still runs hours corrections.

    The gate sits HERE on the route and NOT inside get_payroll() deliberately: in-process consumers
    (payroll_approval._hours_for_period — which applies its own STRICTER approvals deny-list —
    payroll_over_hours, and the payroll harnesses) read the shared ungated rows and stay
    byte-identical. This endpoint returns a BARE ARRAY (long-standing shape harnesses/UI iterate),
    so the UI's column-drop flag rides the X-Can-See-Pay-Rates response header rather than a body
    key — the same additive-header convention Gate-1 N5 used for X-Salary-Override-Warning."""
    rows = get_payroll(month=month, start=start, end=end,
                       authorization=(authorization or ""), org_id=org_id, response=response)
    allowed = _payvis.can_see_pay(authorization or "", org_id, client=get_supabase())
    if not allowed:
        rows, _ = _payvis.strip_pay(rows)
    # WHAT THIS PERIOD COSTS THE COMPANY (owner 2026-11-12, §STOREOPS-08) — additive keys on each
    # row: the employer-side tax on that person's pay, and pay + tax. The RULE is the HR Payroll
    # Expenses page's own (`payroll_expenses.compute_payroll_tax_from_wages`), resolved through
    # `payroll_employer_cost`; nothing about it is spelled here or recomputed.
    #
    # AFTER THE GATE, DELIBERATELY. A gated caller's rows have had their pay keys deleted by the line
    # above, and a row with no pay key is given no cost key — so the burden cannot hand back by
    # subtraction what `pay_visibility` just withheld. The keys are in `PAY_FIELDS` as well, so any
    # other surface stripping these rows strips them too.
    #
    # NEVER BREAKS PAYROLL. The hours, the pay and the totals are untouched by this block; if the
    # config or ledger read fails the rows are served exactly as before, without the two new keys.
    try:
        _lo, _hi = _resolve_range(month, start, end)
        _tax_cfg, _ytd = _employer_tax_inputs(org_id, _lo, _hi)
        _cost = _empcost.employer_cost_rows(rows, _tax_cfg, _ytd)
        rows = _cost["rows"]
        if response is not None:
            try:
                response.headers["X-Payroll-Tax-Enabled"] = "true" if _cost["tax_enabled"] else "false"
            except Exception:
                pass
    except Exception as e:
        print(f"WARN storeops/payroll employer cost unavailable: {e}")
    if response is not None:
        try:
            response.headers["X-Can-See-Pay-Rates"] = "true" if allowed else "false"
        except Exception:
            pass
    return rows


@router.get("/payroll/drilldown")
def get_payroll_drilldown(month: str = None, start: str = None, end: str = None,
                          authorization: str = Header(default=""), org_id: str = ORG_ID,
                          response: Response = None):
    """THE ROWS BEHIND THE PAYROLL REPORT'S FOUR FIGURES (§CORE-17.3x) — one panel per figure, each
    naming the people it was folded from and the relation each person's hours came out of.

    A SIBLING ENDPOINT RATHER THAN A `drilldown` KEY, for the same reason batch 22 needed one: `GET
    /storeops/payroll` returns a BARE ARRAY that the exports, the approval board, the harnesses and
    the mobile client all iterate, and giving it an object shape would break every one of them.

    IT CANNOT DISCLOSE WHAT THE REPORT WOULD NOT. It calls the SAME shared producer the report calls,
    in process, with the caller's own authorization and the same range precedence — so the panels hold
    exactly the rows that caller was served, after the org scope and after the store keyset.

    PAY VISIBILITY IS THE REPORT'S OWN GATE, ASKED AGAIN HERE (mig 434). A caller who may not see pay
    has the money keys stripped from their rows exactly as on the report, AND is served no money panel
    at all — not a panel of $0.00s, which is what a stripped row would otherwise fold into. The hours
    panels are served either way, because a gated caller still runs hours corrections.
    """
    rows = get_payroll(month=month, start=start, end=end,
                       authorization=(authorization or ""), org_id=org_id, response=response)
    allowed = _payvis.can_see_pay(authorization or "", org_id, client=get_supabase())
    if not allowed:
        rows, _ = _payvis.strip_pay(rows)
    return {"drilldown": _phd.payroll_drilldowns(rows, can_see_pay=allowed)}


def _apply_approved_hours(org_id, lo, hi, rows):
    """Overlay `payroll_approval` decisions onto payroll rows for the period [lo, hi).

    EXACT-PERIOD RULE. An approval belongs to the period it was made for, so it is applied only when
    the requested range IS that period. Without this a month view (or any wider window) would absorb a
    fortnight's approvals and report them as the month's hours — a silently wrong number on the report
    payroll is run from. A non-matching range therefore returns the rows untouched.

    The effective figure is the SAME one the approval board shows — approved if a human set one, else
    computed + adjustment — so the board and the payroll report cannot state different hours for the
    same person. Rows gain `hours_from_approval`, `hours_computed`, `dm_status` and `hr_status` so the
    change is visible and auditable, never a silent restatement.
    """
    from datetime import date as _d
    start, end = _d.fromisoformat(lo), _d.fromisoformat(hi) - timedelta(days=1)
    try:
        appr = (sb().table("payroll_approval").select("*").eq("org_id", org_id)
                .eq("period_start", start.isoformat()).eq("period_end", end.isoformat())
                .execute().data) or []
    except Exception:
        return rows                      # migration 431 not applied — nothing to overlay
    if not appr:
        return rows
    by_emp = {a.get("employee_id"): a for a in appr if a.get("employee_id")}
    for r in rows:
        a = by_emp.get(r.get("employee_id"))
        if not a:
            continue
        computed = float(r.get("actual_hours") or 0)
        adj = _safe_float(a.get("adjustment_hours")) or 0.0
        approved = a.get("hours_approved")
        effective = (_safe_float(approved) if approved not in (None, "")
                     else round(computed + adj, 2))
        r["hours_computed"] = computed
        r["dm_status"] = a.get("dm_status") or "pending"
        r["hr_status"] = a.get("hr_status") or "pending"
        r["adjustment_hours"] = adj
        r["hours_from_approval"] = abs(effective - computed) > 0.001
        r["actual_hours"] = round(effective, 2)
        # Pay follows the approved hours — the whole point is that what Gina pays matches what was
        # approved. Salaried rows are left alone: their pay is not hours-derived (payroll_salary.py).
        if (r.get("pay_basis") or "hourly") != "salary":
            r["actual_pay"] = round(r["actual_hours"] * float(r.get("pay_rate") or 0), 2)
    return rows


def get_payroll_by_store(month: str = None, start: str = None, end: str = None,
                          authorization: str = Header(default=""), org_id: str = ORG_ID, response: Response = None,
                          so=None, with_parts: bool = False):
    """Per-STORE payroll for a month OR an arbitrary start/end range (same precedence as /payroll —
    see _resolve_range), for the Store Expenses 'Employee Salaries' auto-fill.

    NOTE (mig 434): the HTTP route is `get_payroll_by_store_route` below, which applies the
    pay-visibility gate; this shared function stays ungated for in-process/harness callers — the
    same route-vs-function split as get_payroll.

    For each shift in range, hours = actual_hours where clocked else scheduled_hours (SAME basis
    as /payroll, so the numbers reconcile), pay = hours * the employee's pay_rate, attributed to the
    shift's own store_code (a floater's hours land at the store they worked). Returns one row per store:
    {store_code, hours, amount}."""
    lo, hi = _resolve_range(month, start, end)
    # THE ONE STOREOPS HANDLE for this computation. A caller that already holds one (the finance
    # books, through `storeops/labour_cost` — index §STOREOPS-10) hands it over, so the figure the
    # P&L books is produced by THIS function against THAT database rather than by a second
    # derivation of its own. Omitted, it is the module's own, exactly as before.
    so = so or sb()
    # All employees (active OR not) — a terminated rep who worked this month still earns; rate=0 if unknown.
    # `name` is projected here for §STOREOPS-21's "what is missing" note: an unpriced person must be
    # NAMEABLE, or the gap cannot be closed by whoever reads it.
    employees = _employees_with_pay_fields(org_id, "employee_id,name,pay_rate,is_active,home_store",
                                           so=so)
    rate_map = {e.get("employee_id"): float(e.get("pay_rate") or 0) for e in employees}
    #: THE PER-EMPLOYEE HALF OF THE HOURS BASIS (mig 1073, owner ruling 2026-11-16 "pay from the
    #: schedule is a per-rep option"). This report resolved every row with `employee_row=None`, so
    #: only the ORG default could ever apply and a rep's own tick changed nothing here — while the
    #: finance copy of this computation did read it. Two answers to one question; the row is passed
    #: now, so there is one.
    emp_by_id = {e.get("employee_id"): e for e in employees if e.get("employee_id")}
    #: WHOSE HOURS CAN BE PRICED AT ALL (§STOREOPS-21). Dereferences `payroll_salary.has_usable_pay`
    #: — the one test — so the figure, its drill-down and its "what is missing" note cannot disagree
    #: about who was costed at nothing. A rate of 0 and a rate of None are the same fact here, and
    #: `rate_map` cannot tell them from a real zero.
    _priced = {eid: payroll_salary.has_usable_pay(e) for eid, e in emp_by_id.items()}
    #: A failed PUNCH read, carried to the result rather than swallowed (see the read below).
    _punch_read_failed = None
    inactive_ids = _inactive_ids_from(employees)
    # Salary pay-basis (Deliverable 4) — per-(employee, store) hours/$ bookkeeping, gathered ONLY for
    # employees who are actually salaried (empty set -> zero extra cost for an all-hourly tenant). See
    # payroll_salary.apply_to_by_store for how these are consumed.
    salaried_ids = {e.get("employee_id") for e in employees
                    if e.get("employee_id") and "pay_basis" in e
                    and payroll_salary.resolve_pay_basis(e)[0] != "hourly"}
    emp_store_hours: dict = {}
    emp_store_dollars: dict = {}

    by_store = {}
    #: ★ THE FIGURE AND ITS PARTS ARE ACCUMULATED IN ONE PASS ★ (§STOREOPS-21, owner 2026-12-16).
    #: Every statement below that moves a store's hours or dollars records the same contribution
    #: against the person it belongs to, so "what makes up this salary" is answered by the additions
    #: themselves and can never drift from the total the way a second derivation would. Gathered
    #: unconditionally (it is a dict of floats over rows already in memory) and SERVED only to a
    #: caller that asked — the HTTP route never does, so this endpoint's payload is unchanged.
    parts: dict = {}
    # ── THE mig-914 RPC FAST PATH IS RETIRED FROM THE PAY PATH (2026-11-11, §STOREOPS-07) ───────
    # `storeops.payroll_month_rows` decided the precedence `correction > closed punch > schedule`
    # IN SQL. It could not read `storeops.manual_hours` and it could not read
    # `storeops.payroll_hours_basis_config`, so whenever it answered — which was on every call that
    # named a month or a range, i.e. every call this report makes — the tenant's own declaration and
    # every hand-typed correction were silently out of the figure. That is the owner's report of
    # 2026-11-11 ("i just fixed the hours in ny logistics ... it still shows the old hours"), and it
    # is the duplicate-derivation defect the index rules forbid: two paths answered "what are this
    # person's paid hours" and only one of them could see the facts.
    #
    # IT IS NOT REPLACED BY A CLEVERER RPC. The question needs per-(person, day) evidence and a
    # config row; an aggregate cannot carry either. So the ONE derivation is the Python path below,
    # which dereferences `payroll_hours_basis` — the one home — exactly as the other four pay
    # surfaces already do. `harness_hours_correction_reaches_figure.py` §E1 fails the build if a
    # second one reappears here.
    #
    # ALSO WORTH KNOWING: `harness_payroll_rpc_equivalence.py`, the lock that would have caught this
    # drift, was pinned on `harness_unrun_pending.txt` (never run in CI) and had rotted to 26
    # passed / 8 failed on `main` — the fast path had stopped emitting the basis keys entirely. A
    # lock nobody runs is not a lock.
    # THE ONE PATH: full row fetch + Python aggregation, dereferencing the one home per row.
    q = so.table("shifts").select("*").eq("org_id", org_id).eq("is_deleted", False)
    if lo and hi:
        q = q.gte("shift_date", lo).lt("shift_date", hi)
    # A STABLE ORDER, because the money is accumulated in floats (2026-11-16). `amount += hrs *
    # rate` over rows the database returns in no guaranteed order sums to a value that differs in
    # the last bits, and the cents rounding at the end can then land on either side: measured live,
    # LuxeLink October 2026 answered $6,083.83 and $6,083.84 at `Cicero` on alternate runs of the
    # SAME question. The books now read this figure, and a figure that is not reproducible cannot be
    # reconciled against — so the rows are ordered here rather than left to the query planner.
    shifts = sorted(q.execute().data or [],
                    key=lambda r: (str(r.get("employee_id") or ""), str(r.get("shift_date") or ""),
                                   str(r.get("store_code") or ""), str(r.get("id") or "")))
    # PUNCH-DRIVEN PAY (2026-08-24): fetch the period's punches up-front so the shift loop already
    # knows which (emp, day) is punch-driven, EXACTLY as /payroll does above — the two reconcile.
    tl = []
    if lo and hi:
        # A PUNCH READ THAT FAILS MUST NOT DELETE THE WAGE LINE (2026-11-16, §STOREOPS-10). This
        # function is now the ONE producer the books read, and a tenant whose `storeops.timelog` is
        # absent or unreadable would otherwise raise through `coa._wage_measurement` and take the
        # whole month's payroll with it — the exact failure `payroll_evidence` already refuses to
        # make (its blocker doctrine: "we could not look" and "nobody clocked" must not print the
        # same). The schedule still pays; the failure is REPORTED on the result, never swallowed.
        try:
            tl = sorted((so.table("timelog").select("employee_id,hours,clock_out,work_date,store_code")
                         .eq("org_id", org_id).gte("work_date", lo).lt("work_date", hi)
                         .limit(20000).execute().data) or [],
                        key=lambda r: (str(r.get("employee_id") or ""), str(r.get("work_date") or ""),
                                       str(r.get("store_code") or ""), str(r.get("clock_out") or "")))
        except Exception as _e:
            tl, _punch_read_failed = [], str(_e)
            print(f"WARN payroll punch read failed for org {org_id}: {_e}")
    _hb_cfg = _hours_basis_cfg(org_id, so=so)
    manual_days, punch_days = _punch_driven_day_maps(shifts, tl, _hb_cfg)
    for s in shifts:
        eid = s.get("employee_id")
        if eid in inactive_ids:
            continue   # handled by _inactive_activity_rows below (phantom-schedule-only excluded there)
        store = (s.get("store_code") or "").strip()
        if not store:
            continue
        sched = float(s.get("scheduled_hours") or 0)
        # actual_hours>0 (manual) wins; else 0 on a punch-driven day (punch replaces the schedule,
        # attributed to the punch's own store below); else scheduled fallback.
        hrs = _shift_actual_contribution(s, manual_days, punch_days, _hb_cfg, emp_by_id.get(eid))
        rate = rate_map.get(eid, 0.0)
        d = by_store.setdefault(store, {"store_code": store, "hours": 0.0, "amount": 0.0})
        d["hours"] += hrs
        d["amount"] += hrs * rate
        _labour_parts.add(parts, store, eid, hours=hrs, amount=hrs * rate,
                          priced=_priced.get(eid, True),
                          basis=("correction"
                                 if str(s.get("shift_date") or "")[:10]
                                 in (manual_days.get(eid) or ()) else "schedule"))
        if eid in salaried_ids:
            payroll_salary.accumulate(emp_store_hours, eid, store, hrs)
            payroll_salary.accumulate(emp_store_dollars, eid, store, hrs * rate)

    # UNIVERSAL FALLBACK (2026-07-18, same audit as /payroll) — a clock punch is real existing
    # platform data this store auto-fill was dropping. Under PUNCH-DRIVEN PAY it counts (at the
    # punch's own store) UNLESS a manual correction covers its day; the schedule contributed 0 for
    # a punch-driven day above, so the punch's hours land ONCE, never on top of the schedule.
    if lo and hi:
        for t in tl:
            if not (t.get("clock_out") and t.get("hours") is not None):
                continue
            eid = t.get("employee_id")
            if eid in inactive_ids:
                continue   # handled by _inactive_activity_rows below (always real activity, no fallback needed)
            wd = str(t.get("work_date") or "")[:10]
            store = (t.get("store_code") or "").strip()
            if not eid or not wd or not store or not _punch_counts_for_pay(t, manual_days, _hb_cfg):
                continue
            hrs = float(t.get("hours") or 0)
            rate = rate_map.get(eid, 0.0)
            d = by_store.setdefault(store, {"store_code": store, "hours": 0.0, "amount": 0.0})
            d["hours"] += hrs
            d["amount"] += hrs * rate
            _labour_parts.add(parts, store, eid, hours=hrs, amount=hrs * rate, basis="clock",
                              priced=_priced.get(eid, True))
            if eid in salaried_ids:
                payroll_salary.accumulate(emp_store_hours, eid, store, hrs)
                payroll_salary.accumulate(emp_store_dollars, eid, store, hrs * rate)


    # ── THE CORRECTION A HUMAN TYPED, at the store it belongs to (§STOREOPS-07) ──────────────────
    # The SAME leg /payroll runs, over the SAME delta from the SAME one home — so the two endpoints
    # still reconcile to the cent, which is what `harness_hours_correction_wiring.py` §D4 asserts.
    # Reimplementing the rule here instead of dereferencing `corrections_by_day` is exactly the
    # sibling derivation that put this report a fortnight out of step with the figure it explains.
    try:
        _ev_rows, _ev_blockers = _payroll_evidence.read_pay_evidence(sb(), org_id, lo, hi)
        _corr_rows = [m for m in (_ev_rows.get("manual") or [])
                      if m.get("employee_id") not in inactive_ids]
        if _corr_rows:
            _corr_ev = _hours_basis.build_evidence(shifts=shifts, punches=tl,
                                                   manual_rows=_corr_rows)
            _deltas = _hours_basis.corrections_by_day(_corr_ev, _hb_cfg, employee_rows=employees)
            # The store that day's own evidence names — the punch's (where the person actually
            # stood) over the shift's — else the person's home store. A correction row carries no
            # store of its own (mig 045).
            _day_store = {}
            for _s in (shifts or ()):
                _st = (_s.get("store_code") or "").strip()
                if _st:
                    _day_store.setdefault((_s.get("employee_id"),
                                           str(_s.get("shift_date") or "")[:10]), _st)
            for _t in (tl or ()):
                _st = (_t.get("store_code") or "").strip()
                if _st:
                    _day_store[(_t.get("employee_id"), str(_t.get("work_date") or "")[:10])] = _st
            _home = {e.get("employee_id"): (e.get("home_store") or "").strip() for e in employees}
            for (_eid, _d), _delta in _deltas.items():
                if not _delta:
                    continue
                _store = _day_store.get((_eid, _d)) or _home.get(_eid) or ""
                if not _store:
                    continue        # no store means no store row to put it in, and never a guess
                _rate = rate_map.get(_eid, 0.0)
                _d_row = by_store.setdefault(_store, {"store_code": _store, "hours": 0.0,
                                                      "amount": 0.0})
                # A store's hours may not go negative either — the same clamp, one level up.
                _delta = max(_delta, -float(_d_row["hours"] or 0))
                if not _delta:
                    continue
                _d_row["hours"] += _delta
                _d_row["amount"] += _delta * _rate
                _labour_parts.add(parts, _store, _eid, hours=_delta, amount=_delta * _rate,
                                  basis="correction", priced=_priced.get(_eid, True))
                if _eid in salaried_ids:
                    payroll_salary.accumulate(emp_store_hours, _eid, _store, _delta)
                    payroll_salary.accumulate(emp_store_dollars, _eid, _store, _delta * _rate)
    except Exception:
        pass        # a correction read may never break payroll itself

    # Inactive employees: ALWAYS computed via this ONE shared, phantom-aware path (2026-07-25) — same
    # function /payroll uses, so both endpoints agree byte-for-byte on which of an inactive employee's
    # hours are "real" vs a leftover schedule-only phantom.
    real_shifts, tl_rows = _inactive_activity_rows(org_id, lo, hi, inactive_ids, so=so)
    _merge_inactive_into_by_store(by_store, rate_map, real_shifts, tl_rows, parts=parts,
                                  priced=_priced)

    # Gate-1 D1 fix (2026-07-28, MODERATE money): _merge_inactive_into_by_store above writes an
    # INACTIVE employee's real-activity hourly $ straight into by_store, but never into
    # emp_store_hours/emp_store_dollars (those two dicts are only fed by the active-path loops
    # earlier, which explicitly SKIP inactive employee ids). For an inactive employee who is ALSO
    # salaried, that left apply_to_by_store below with NOTHING to subtract for them — so it ADDED
    # their full derived salary ON TOP of the hourly figure just written above, overstating the store
    # total by hours × their (possibly stale) pay_rate (repro: $52k salaried, is_active=false, one 8h
    # punch at a leftover $20/hr rate -> by-store showed $1,160 against /payroll's correct $1,000, a
    # +$160 = 8h×$20 overstatement). Mirrors the SAME hrs computation _merge_inactive_into_by_store
    # itself uses (real_shifts is pre-filtered to actual_hours>0; tl_rows is always real, never
    # phantom) so the two stay in exact agreement — this is bookkeeping only, not a second source of
    # truth for the hours themselves.
    for s in real_shifts:
        eid = s.get("employee_id")
        if eid not in salaried_ids:
            continue
        store = (s.get("store_code") or "").strip()
        if not store:
            continue
        sched = float(s.get("scheduled_hours") or 0)
        act = float(s.get("actual_hours") or 0)
        hrs = act if act > 0 else sched   # act is always >0 here (real_shifts is pre-filtered)
        rate = rate_map.get(eid, 0.0)
        payroll_salary.accumulate(emp_store_hours, eid, store, hrs)
        payroll_salary.accumulate(emp_store_dollars, eid, store, hrs * rate)
    for t in tl_rows:
        eid = t.get("employee_id")
        if eid not in salaried_ids:
            continue
        store = (t.get("store_code") or "").strip()
        if not store:
            continue
        hrs = float(t.get("hours") or 0)
        rate = rate_map.get(eid, 0.0)
        payroll_salary.accumulate(emp_store_hours, eid, store, hrs)
        payroll_salary.accumulate(emp_store_dollars, eid, store, hrs * rate)

    # SALARY PAY-BASIS OVERRIDE (owner directive 2026-07-27, Deliverable 4) — see
    # payroll_salary.apply_to_by_store's own docstring for the subtract-hourly/add-derived mechanics.
    # With the D1 fix immediately above, an inactive-AND-salaried employee's real-activity hourly $ is
    # now tracked in emp_store_hours/emp_store_dollars exactly like the active path, so this call nets
    # them correctly (subtract the real hourly $, add the derived salary allocated proportional to
    # those same hours) instead of adding the derived salary on top of an untouched hourly figure.
    # ── A MANAGER'S PAY FOLLOWS THE STORES THEY COVER (owner 2026-11-16, §STOREOPS-11) ──────────
    # *"brendas salary is attached to diversey nbut her salary should be divided among the store she
    # is handling"*. Measured live before this: her whole month booked to one store, because she
    # logged no hours and the rule underneath was "zero hours ⇒ 100% to `home_store`".
    #
    # WHICH STORES is NOT decided here. `overhead_allocation.coverage_for` is the one home for it
    # (§STOREOPS-09.4's ladder), asked with `seed_from_placement=False` so that only an explicit
    # `storeops.org_managers` assignment counts: a placement is not a statement of responsibility,
    # and reading it as one spreads ordinary store staff's pay over stores they never worked at.
    # HOW a covered salary is spread is `overhead_allocation.allocate`, bound to this tenant's own
    # declared basis, so the even split has exactly one implementation.
    #
    # THE INTERLOCK. `overhead_allocation` spreads its OWN population (salaried, attached to no
    # store) over the same covered set once a tenant switches `overhead_config` to `derive`. A
    # person both paths would spread is one salary booked twice, so the populations are made
    # disjoint HERE, against the mode actually live for this org, by dereferencing
    # `classify_employee` — never by a rule restated in a second module.
    _covered_by_emp: dict = {}
    _spread_covered = None
    if lo and hi and salaried_ids:
        try:
            from app.modules.storeops import overhead_allocation as _oh
            from app.modules.account.coa import monthly_salary_equivalent as _meq
            _client = get_supabase()
            _oh_rows = (_client.schema("commcalc").table("account_config")
                        .select("overhead_config").eq("org_id", org_id).limit(1)
                        .execute().data) or []
            _oh_cfg = _oh.resolve_config(
                _oh_rows[0].get("overhead_config") if _oh_rows else None)
            _ctx = _oh.org_coverage_context(_client, org_id, _oh_cfg, so=so)
            # The tenant's DECLARED basis, honoured whatever it is — including
            # `market_then_store`, which needs the canonical store→market answer the context
            # already carries. Passing it keeps a tenant that declared a basis from silently
            # getting the house one.
            _mkt_by_code = _ctx.get("market_by_code") or {}
            _spread_covered = (lambda amount, codes: _oh.allocate(
                amount, codes, _oh_cfg, market_of=(lambda c: _mkt_by_code.get(c, "")))[0])
            if _ctx.get("ok"):
                for _e in employees:
                    _eid = _e.get("employee_id")
                    if not _eid or _eid not in salaried_ids:
                        continue
                    if _oh_cfg.get("mode") == "derive" and _oh.classify_employee(_e, _oh_cfg, _meq)[0]:
                        continue
                    _codes, _how = _oh.coverage_for(_ctx, _e, _oh_cfg, client=_client,
                                                     org_id=org_id, seed_from_placement=False)
                    if _codes:
                        _covered_by_emp[_eid] = _codes
        except Exception as e:
            _covered_by_emp, _spread_covered = {}, None
            _warn_salary_override_failed(response, org_id,
                                         "GET /payroll-by-store (manager coverage)", e)
    if lo and hi and salaried_ids:
        try:
            by_store = payroll_salary.apply_to_by_store(
                by_store, employees, emp_store_hours, emp_store_dollars, _tenant_pp_settings(org_id, so=so),
                _date.fromisoformat(lo), _date.fromisoformat(hi) - timedelta(days=1),
                covered_by_emp=_covered_by_emp, spread=_spread_covered, parts=parts)
        except Exception as e:
            _warn_salary_override_failed(response, org_id, "GET /payroll-by-store", e)

    # LUNCH-BREAK AUTO-DEDUCTION (2026-07-27, Deliverable 3) — the SAME guarded per-(employee, day)
    # result /payroll uses, attributed to the store of that day's marked punch, so the Store Expenses
    # "Employee Salaries" auto-fill stays in step with /payroll's own netted total instead of silently
    # overstating labor cost by the deducted amount. Clamped against the STORE's total hours (a valid,
    # if loose, upper bound — one employee's own deduction can never exceed their own contribution to
    # that store's total, which is <= the store total). Byte-identical no-op until migration 418 runs.
    #
    # Gate-1 merge hand-fix (2026-07-27): a SALARIED employee's `by_store[store]["amount"]` no longer
    # means "hours × pay_rate" once the salary override above has run — it's their derived-salary
    # allocation. Subtracting an HOURS-based lunch deduction dollar figure (`_applied * _rate`) from
    # that would either double-subtract (the salary override already fully replaced their hourly
    # contribution) or corrupt a salary figure with an hourly concept. Salaried employees are
    # completely skipped here — their pay is never hours-derived, so lunch deduction never touches it
    # in the by-store view (their DISPLAYED hours reduction still happens correctly on GET /payroll,
    # which computes lunch BEFORE the salary override does a full overwrite of actual_pay — see that
    # endpoint's own lunch-deduction comment).
    try:
        _lunch = _lunch_period_deduction(org_id, lo, hi, so)
        if _lunch.get("available"):
            for (_eid, _store), _ded in _lunch["by_employee_store"].items():
                if _eid in salaried_ids:
                    continue
                if not _store or _store not in by_store:
                    continue
                _rate = rate_map.get(_eid, 0.0)
                _applied = min(_ded, by_store[_store]["hours"])   # negative-hours guard
                by_store[_store]["hours"] -= _applied
                by_store[_store]["amount"] -= _applied * _rate
                # The deduction carries the person's OWN priceability, or an unpriced person's
                # lunch would come off their hours and not off their unpriced hours — leaving a row
                # claiming more unpriced hours than it has hours.
                _labour_parts.add(parts, _store, _eid, hours=-_applied,
                                  amount=-_applied * _rate, basis="lunch_deduction",
                                  priced=_priced.get(_eid, True))
            # HONESTY (no-silent-caps doctrine) — see get_payroll's identical comment.
            if _lunch.get("limit_hit"):
                for r in by_store.values():
                    r["lunch_deduction_data_capped"] = True
    except Exception:
        pass

    rows = list(by_store.values())
    for r in rows:
        r["hours"] = round(r["hours"], 2)
        r["amount"] = round(r["amount"], 2)
    ks = scope_keyset(authorization, org_id)
    if ks is not None:
        _kept = {r.get("store_code") for r in rows if in_keyset(ks, r.get("store_code"))}
        # THE LEDGER NARROWS WITH THE ROWS. A caller served fewer stores must not be able to read
        # the parts of a store whose row was withheld — the parts are the figure, in more detail.
        for _r in rows:
            if _r.get("store_code") not in _kept:
                _labour_parts.drop_store(parts, _r.get("store_code"))
        rows = [r for r in rows if r.get("store_code") in _kept]
    out = {"month": month, "stores": sorted(rows, key=lambda x: x["store_code"])}
    if with_parts:
        # SERVED ONLY TO A CALLER THAT ASKED FOR IT, and the HTTP route never asks — so this
        # endpoint's own payload is byte-identical and the per-person money travels only to the
        # in-process reader (the finance drill-down) that has already passed its own gate.
        out["employee_parts"] = parts
        out["parts_foot"] = _labour_parts.foots(parts, {r["store_code"]: r for r in rows})
        out["unpriced"] = _labour_parts.unpriced_summary(
            parts, names={e.get("employee_id"): e.get("name") for e in employees})
    if _covered_by_emp:
        # SAY THAT A SALARY WAS SPLIT, and over how many stores (§STOREOPS-11). A store manager
        # reading an unexplained share of somebody else's pay on their own P&L is how a correct
        # figure gets reported as a defect; additive, and only when it actually happened. Names no
        # employee and no amount — this payload is pay-gated per store, so the attribution facts
        # travel without re-exposing a person's salary through a second door.
        out["manager_coverage"] = {"people": len(_covered_by_emp),
                                   "stores": sorted({c for cs in _covered_by_emp.values()
                                                     for c in cs}),
                                   "basis": "an even share per covered store"}
    if _punch_read_failed:
        # Additive, and only when it happened — the same convention `lunch_deduction_data_capped`
        # already uses. A reader that shows this figure can say the punches could not be read.
        out["punch_read_failed"] = _punch_read_failed
    return out


@router.get("/payroll-by-store")
def get_payroll_by_store_route(month: str = None, start: str = None, end: str = None,
                                authorization: str = Header(default=""), org_id: str = ORG_ID,
                                response: Response = None):
    """HTTP surface for GET /storeops/payroll-by-store: the shared computation + the mig-434 pay
    gate (see get_payroll_route's docstring for the route-vs-function split). A store row's money
    key is the generic `amount` (hours x rate / salary allocation), so it is stripped via an
    endpoint-local fields tuple rather than globalizing "amount" into PAY_FIELDS. `hours` always
    stays — the Store Expenses page can still reconcile labor HOURS without the dollars."""
    out = get_payroll_by_store(month=month, start=start, end=end,
                               authorization=(authorization or ""), org_id=org_id, response=response)
    allowed = _payvis.can_see_pay(authorization or "", org_id, client=get_supabase())
    if not allowed:
        _payvis.strip_pay(out.get("stores"), fields=_payvis.PAY_FIELDS + ("amount",))
    out["can_see_pay_rates"] = allowed
    return out


# ════════════════════════════════════════════════════════════════════════════════════════════════
# ACTUAL-HOURS DRILL-DOWN (owner directive 2026-07-27, Deliverable 2): "need a drill down for the
# payroll hours showing as actual" — clicking a rep's Actual Hrs on the report opens this.
# ════════════════════════════════════════════════════════════════════════════════════════════════
#: THIS ROUTE'S OWN wording for "the roster holds nobody of that id" (§CORE-106). It is not a house
#: sentence and must not become one: `clock_in_check` says the same fact about a NAME match, and the
#: settings read REFUSES rather than explaining, because each surface's honest answer differs.
UNIDENTIFIED_PERSON = ("No employee record matched this id in this organisation, so these hours are "
                       "only the rows carrying that exact id. Check the spelling before drawing any "
                       "conclusion.")


def payroll_actual_hours_detail(employee_id: str, start: str, end: str,
                                 authorization: str = Header(default=""), org_id: str = ORG_ID):
    """(HTTP route: `payroll_actual_hours_detail_route` below — mig-434 pay gate; this shared
    function stays ungated for harness callers, same split as get_payroll.)
    Day-by-day composition behind a rep's Actual Hrs figure: each day's shift + punch pairs (in/
    out, store, source), which were manually edited/overridden (cross-referenced against
    storeops.payroll_change_log, migration 414), and day subtotals that reconcile EXACTLY to
    `/payroll`'s own total for this employee/range — including faithfully reproducing (never
    silently "fixing") the SAME per-source no-double-count rule `/payroll` itself applies, so this
    is a genuine explanation of the displayed number, not a different, prettier one. See
    payroll_identity.py's module docstring + docs/handoffs/people.md Deliverable 3 for the root
    cause: a Schedule-created shift stores the employee's NUMERIC id while a kiosk punch stores their
    BUSINESS id, so `/payroll`'s own no-double-count dedup (which compares those raw ids) silently
    never fires for most employees — a day with both a shift AND a punch counts BOTH, additively.
    This endpoint surfaces that explicitly per day (`double_counted: true` + a plain-language note)
    instead of hiding it, which is exactly what lets a manager tell "real long shift" apart from
    "counted twice" at a glance.

    `employee_id` is the CANONICAL business id (what a merged /payroll row carries) — resolved to
    every id VARIANT a shift might carry via the SAME `_emp_id_variants()` helper the shift-
    extension/force-clockout gate already uses (org_id from the query param, RULE ONE)."""
    if not (employee_id and start and end):
        raise HTTPException(400, "employee_id, start and end are required")
    ids, variant_name = _emp_id_variants(org_id, employee_id)
    # Gate-1 N3 fix (2026-07-27): filter server-side (eq=) instead of fetching the whole org roster
    # and filtering in Python — this endpoint is called once per row-click, but there's no reason to
    # pay the fetch-all cost when the query can do it (house perf doctrine).
    emp_rows = _employees_with_pay_fields(org_id, "employee_id,name,pay_rate,is_active",
                                           eq={"employee_id": employee_id})
    emp = emp_rows[0] if emp_rows else {}
    # §CORE-106: WHO this drill-down is about is asked of the one home, never assumed from what the
    # caller typed. The old `or employee_id` tail printed the typed id back as the person's NAME, so
    # `?employee_id=NOPE-123` answered 200 with `"name":"NOPE-123"` and a row of zeros beside it —
    # measured on production 2026-12-21 (access probe run 356). This panel keeps ANSWERING, because
    # it exists to explain `GET /storeops/payroll`'s figure and a payroll row can be carried under a
    # spelling the roster does not hold (★ NO LOCKOUT ★) — but it says `resolved: false` and states
    # the limit instead of naming somebody.
    _who = _person.identify(emp_rows, employee_id)
    person_resolved = _who["resolved"]
    name = _who["name"] or variant_name
    pay_rate = float(emp.get("pay_rate") or 0)
    is_inactive = emp.get("is_active") is False

    shifts = (sb().table("shifts").select("*").eq("org_id", org_id).eq("is_deleted", False)
              .gte("shift_date", start).lte("shift_date", end)
              .in_("employee_id", list(ids)).execute().data) or []
    timelog = (sb().table("timelog").select("*").eq("org_id", org_id)
               .gte("work_date", start).lte("work_date", end)
               .in_("employee_id", list(ids)).execute().data) or []
    # THE CORRECTIONS COME THROUGH THE ONE READ (§STOREOPS-07), then are narrowed to this person's
    # id variants in PYTHON. This panel exists to EXPLAIN `GET /storeops/payroll`'s figure, so it
    # must see corrections exactly when that endpoint sees them — including when it does not. A
    # second query of its own succeeded here while the one read failed in a fixture, and the panel
    # went on to count a correction the report had not: the drill-down said 10.5 h and the row it
    # was explaining said 8.0. Two reads of one fact disagree the first time either one of them
    # fails, which is the whole reason the one read exists.
    _dd_rows, _dd_blockers = _payroll_evidence.read_pay_evidence(
        sb(), org_id, start, _payroll_evidence.day_after(end), employee_ids=list(ids))
    manual = _dd_rows.get("manual") or []
    try:
        edits = (sb().table("payroll_change_log").select("source_table,source_id,work_date").eq("org_id", org_id)
                 .gte("work_date", start).lte("work_date", end)
                 .in_("employee_id", list(ids)).limit(2000).execute().data) or []
    except Exception:
        edits = []
    edited_source_ids = {(e.get("source_table"), str(e.get("source_id"))) for e in edits if e.get("source_id")}

    # LUNCH-BREAK AUTO-DEDUCTION (owner directive 2026-07-27, Deliverable 3) — the SAME
    # compute_lunch_deduction_from_rows() /payroll uses, fed the SAME `timelog` rows this endpoint
    # already fetched (no second query) so the two reconcile EXACTLY. Merges across id variants (in
    # practice always just one — timelog.employee_id is always the business id) keyed by work_date.
    lunch_by_day: dict = {}
    lunch_available = False
    try:
        _tenant_cfg, _overrides, lunch_available = _lunch_get_config(org_id, sb())
        if lunch_available:
            _lunch_result = _lunch_compute_from_rows(timelog, _tenant_cfg, _overrides)
            for _d in _lunch_result["days"]:
                if _d.get("employee_id") not in ids:
                    continue
                _wd = _d["work_date"]
                _acc = lunch_by_day.setdefault(_wd, {"deduct_hours": 0.0, "applied": False,
                                                      "skip_reason": None, "minutes_configured": _d.get("minutes_configured", 0)})
                if _d.get("applied"):
                    _acc["deduct_hours"] = round(_acc["deduct_hours"] + _d["deduct_hours"], 2)
                    _acc["applied"] = True
                elif not _acc["applied"] and _acc["skip_reason"] is None:
                    _acc["skip_reason"] = _d.get("skip_reason")
    except Exception:
        lunch_by_day = {}
        lunch_available = False

    days: dict = {}

    def day(d, store=None):
        row = days.setdefault(d, {"work_date": d, "store_code": None, "shift": None, "punches": [],
                                  "manual": [], "actual_hours": 0.0, "scheduled_hours": 0.0,
                                  "edited": False, "double_counted": False, "note": None})
        if store and not row["store_code"]:
            row["store_code"] = store
        return row

    # PUNCH-DRIVEN PAY (2026-08-24) reconciliation: reproduce /payroll's exact per-day decision so
    # this drill-down explains the paid number rather than a prettier one. Precedence is
    # manual > punch > scheduled, keyed on the SAME raw-id grain /payroll uses. Two same-bucket sets:
    #   manual_days_bucket — days with a shift in THIS employee's business-id bucket carrying a manual
    #     correction (actual_hours>0). A manual correction WINS: it counts, and it suppresses the day's
    #     punch (never double-counted).
    #   punch_days_bucket — days with a closed punch (timelog always carries the business id, so every
    #     closed punch is in the business-id bucket). On such a day, absent a manual correction, the
    #     punch DRIVES pay and a same-bucket scheduled shift contributes 0 (its hours are replaced).
    manual_days_bucket = set()
    punch_days_bucket = set()
    for t in timelog:
        if t.get("clock_out") and t.get("hours") is not None:
            _dd = str(t.get("work_date") or "")[:10]
            if _dd:
                punch_days_bucket.add(_dd)
    for s in shifts:
        if float(s.get("actual_hours") or 0) > 0 and str(s.get("employee_id")) == str(employee_id):
            _dd = str(s.get("shift_date") or "")[:10]
            if _dd:
                manual_days_bucket.add(_dd)
    for s in shifts:
        d = str(s.get("shift_date") or "")[:10]
        if not d:
            continue
        row = day(d, s.get("store_code"))
        sched = float(s.get("scheduled_hours") or 0)
        act = float(s.get("actual_hours") or 0)
        matches_business_id = str(s.get("employee_id")) == str(employee_id)
        if is_inactive:
            eff = act if act > 0 else 0.0       # phantom (act==0) shift never counts for an inactive rep
        elif act > 0:
            eff = act                           # manual correction ALWAYS wins (manual > punch > sched)
        elif matches_business_id and d in punch_days_bucket and d not in manual_days_bucket:
            eff = 0.0                           # PUNCH-DRIVEN: the same-bucket closed punch replaces the
                                                # schedule (the punch is added below) -> no double count.
                                                # Also subsumes the PR #74 zero-hour override shell.
        else:
            eff = sched                         # no punch that day -> scheduled fallback (unchanged)
        counted = eff > 0                        # a shift whose hours are in the total (manual/scheduled);
                                                 # a punch-driven or zero-shell shift contributes 0 -> False
        row["scheduled_hours"] += sched if (not is_inactive or act > 0) else 0.0
        row["actual_hours"] += eff
        row["shift"] = {"id": s.get("id"), "start_time": s.get("start_time"), "end_time": s.get("end_time"),
                        "scheduled_hours": sched, "actual_hours": act, "effective_hours": eff,
                        "status": s.get("status"), "store_code": s.get("store_code"), "counted": counted,
                        "edited": ("shifts", str(s.get("id"))) in edited_source_ids}
        if row["shift"]["edited"]:
            row["edited"] = True

    for t in timelog:
        d = str(t.get("work_date") or "")[:10]
        if not d:
            continue
        row = day(d, t.get("store_code"))
        closed = bool(t.get("clock_out") and t.get("hours") is not None)
        hrs = float(t.get("hours") or 0) if closed else 0.0
        counted = closed and d not in manual_days_bucket   # punch counts unless a manual correction wins
        edited = ("timelog", str(t.get("id"))) in edited_source_ids
        row["punches"].append({"id": t.get("id"), "clock_in": t.get("clock_in"), "clock_out": t.get("clock_out"),
                               "hours": t.get("hours"), "store_code": t.get("store_code"),
                               "device": t.get("device"), "face_match_pct": t.get("face_match_pct"),
                               "counted": counted, "edited": edited})
        if edited:
            row["edited"] = True
        if counted:
            row["actual_hours"] += hrs
        if counted and row.get("shift") is not None and row["shift"].get("counted"):
            # a shift's OWN hours counted this day AND a punch also counted -> the shift landed in a
            # DIFFERENT raw-id bucket than the punch (the identity-mismatch double-count) -> flag it. A
            # same-bucket punch-driven day never trips this: that shift's effective_hours is 0 (counted
            # False), so only the punch counts.
            row["double_counted"] = True
            row["note"] = (f"{row['shift']['effective_hours']:.1f}h from the schedule AND "
                            f"{hrs:.1f}h from a separate clock punch both counted this day — see "
                            f"Deliverable 3 (payroll investigation) in docs/handoffs/people.md.")

    # A CORRECTION NOW COUNTS, AND THIS PANEL SAYS WHICH ONES DO (2026-11-11, §STOREOPS-07).
    #
    # The note that stood here said `GET /payroll` never reads `storeops.manual_hours` on any path,
    # so a correction was shown `counted: false` and left out of the reconciling total. That was
    # honest reporting of a real defect for four months, and the defect is the one the owner
    # reported: 616 corrections, none of them reaching any figure. `/payroll` now folds them through
    # `payroll_hours_basis.corrections_by_day`, so this panel must agree with it or it is explaining
    # a figure that no longer exists.
    #
    # `counted` IS ASKED OF THE ONE HOME, NEVER DECIDED HERE. A correction can still be legitimately
    # uncounted — the org declared `count_manual_hours = false`, or the day falls before its
    # `corrections_effective_from` — and in that case the row carries the one home's OWN sentence
    # for why, instead of a bare false. A reader is never shown an uncounted correction with no
    # reason beside it.
    _corr_cfg = _hours_basis_cfg(org_id)
    total_manual_not_in_payroll = 0.0
    for m in manual:
        d = str(m.get("work_date") or "")[:10]
        if not d:
            continue
        row = day(d)
        hrs = float(m.get("hours") or 0)
        edited = ("manual_hours", str(m.get("id"))) in edited_source_ids
        _counts, _why = _hours_basis.corrections_apply(d, _corr_cfg)
        row["manual"].append({"id": m.get("id"), "hours": hrs, "reason": m.get("reason"),
                              "edited": edited, "counted": bool(_counts),
                              "not_counted_reason": None if _counts else _why})
        if _counts:
            row["actual_hours"] += hrs
        else:
            total_manual_not_in_payroll += hrs
        row["edited"] = True   # a manual_hours row is a manual adjustment by definition — worth flagging

    out_days = [days[d] for d in sorted(days)]
    total_lunch_deduction = 0.0
    for r in out_days:
        r["actual_hours"] = round(r["actual_hours"], 2)
        r["scheduled_hours"] = round(r["scheduled_hours"], 2)
        # Lunch deduction is applied HERE — after the shift/punch/(informational)manual composition
        # above, so `actual_hours` below reconciles EXACTLY to /payroll's own row (which nets the SAME
        # per-day amount off the SAME basis — see get_payroll's own lunch-deduction block). HONESTY:
        # never a silent subtraction — `lunch_deduction_hours`/`applied`/`skip_reason` are their own
        # explicit fields, the frontend renders them as a visible "− 0:30 lunch (auto)" line.
        # EQUIVALENCE: these three keys are only added to a day row when the feature is genuinely
        # available (migration 418 ran) — never fabricated as a bare 0.0/False/None triplet, so the
        # response stays byte-identical to a pre-lunch-deduction caller until then.
        if lunch_available:
            ld = lunch_by_day.get(r["work_date"])
            applied_hours = min(ld["deduct_hours"], r["actual_hours"]) if (ld and ld["applied"]) else 0.0  # negative-hours guard
            r["actual_hours"] = round(max(0.0, r["actual_hours"] - applied_hours), 2)
            r["lunch_deduction_hours"] = round(applied_hours, 2)
            r["lunch_deduction_applied"] = applied_hours > 0
            r["lunch_deduction_skip_reason"] = None if applied_hours > 0 else (ld.get("skip_reason") if ld else None)
            total_lunch_deduction += applied_hours
    total_actual = round(sum(r["actual_hours"] for r in out_days), 2)
    total_scheduled = round(sum(r["scheduled_hours"] for r in out_days), 2)
    total_lunch_deduction = round(total_lunch_deduction, 2)

    ks = scope_keyset(authorization, org_id)
    if ks is not None and out_days:
        if not any(in_keyset(ks, d.get("store_code")) for d in out_days):
            raise HTTPException(403, "not in your scope")

    # Salary pay-basis note (Deliverable 3 UX requirement: "salaried — pay not hours-derived" note in
    # the drill-down). Read-only/display-only here — this endpoint never computes a pay figure other
    # than the informational salary_derived_pay shown alongside the hours breakdown; the AUTHORITATIVE
    # figure is always GET /payroll's own row (payroll_salary.apply_to_payroll_rows).
    salary_meta = {}
    if "pay_basis" in emp:
        basis, amount = payroll_salary.resolve_pay_basis(emp)
        if basis != "hourly":
            derived = None
            if amount and amount > 0:
                try:
                    derived = payroll_salary.derive_salary_pay(
                        basis, amount, _tenant_pp_settings(org_id),
                        _date.fromisoformat(start[:10]), _date.fromisoformat(end[:10]),
                        payroll_salary.parse_date(emp.get("hire_date")),
                        payroll_salary.parse_date(emp.get("termination_date")))
                except Exception:
                    derived = None
            salary_meta = {
                "pay_basis": basis, "pay_amount": amount,
                "salary_period_pay": (derived or {}).get("period_pay"),
                "salary_derived_pay": (derived or {}).get("amount"),
                "salary_prorated": (derived or {}).get("prorated", False),
                "salary_note": ("Salaried — pay is not derived from these hours; shown for reference only."
                                 if derived else
                                 f"pay_basis is '{basis}' but no pay_amount is configured — pay is not derived."),
            }

    out = {"employee_id": employee_id, "name": name, "pay_rate": pay_rate, "start": start, "end": end,
           "days": out_days, "total_actual_hours": total_actual, "total_scheduled_hours": total_scheduled,
           "total_manual_hours_not_in_payroll": round(total_manual_not_in_payroll, 2),
           "resolved": person_resolved, "limits": [] if person_resolved else [UNIDENTIFIED_PERSON]}
    if lunch_available:
        out["total_lunch_deduction_hours"] = total_lunch_deduction
    out.update(salary_meta)
    return out


@router.get("/payroll/actual-hours-detail")
def payroll_actual_hours_detail_route(employee_id: str, start: str, end: str,
                                       authorization: str = Header(default=""), org_id: str = ORG_ID):
    """HTTP surface for GET /storeops/payroll/actual-hours-detail: the shared computation + the
    mig-434 pay gate (see get_payroll_route's docstring for the route-vs-function split). The
    drill-down is a single dict, and its money keys (`pay_rate`, `pay_amount`,
    `salary_period_pay`, `salary_derived_pay`) are all in PAY_FIELDS; the per-day rows carry hours
    only, so a gated caller keeps the full hours explanation with no dollars attached.

    WHOSE HOURS — FOUND BY THE SECURITY PASS §STOREOPS-07 REQUIRED (2026-11-11). This route applied
    the pay gate and asked NOTHING about whose person this is, so any signed-in person in the org
    could read any employee's day-by-day hours, their punches, their stores and every correction
    filed against them, by passing an `employee_id`. Its own siblings all ask: `list_manual_hours`
    scopes with `scope_emp_ids`, and five person-keyed reads ask `gate_person_rows`. This one was
    missed, and it is the owner's §CORE-33 ruling to the letter — *"on ny logistics Manan was able
    to go past [the clock-in screen] and also see the adjustment hours, this should not be
    allowed"*. The same fact, one surface over.
    ONE ANSWER, DEREFERENCED: `gate_person_rows` (§14w), asked of a one-row list keyed on the
    employee being requested. No second rule, no copy of the span logic, and the SHARED function
    stays ungated for in-process and harness callers — the same route-vs-function split the pay
    gate above already uses."""
    if not gate_person_rows([{"employee_id": employee_id}], authorization or "", org_id,
                            people_fields=("employee_id",), since=start, until=end):
        raise HTTPException(403, "These are not your people's hours.")
    out = payroll_actual_hours_detail(employee_id=employee_id, start=start, end=end,
                                      authorization=(authorization or ""), org_id=org_id)
    allowed = _payvis.can_see_pay(authorization or "", org_id, client=get_supabase())
    if not allowed:
        _payvis.strip_pay(out)
    out["can_see_pay_rates"] = allowed
    return out


# ════════════════════════════════════════════════════════════════════════════════════════════════
# WEEKLY HOURS OVER-LIMIT HIGHLIGHTING (owner directive 2026-07-27, Deliverable 3): "need to track...
# a lot of employees ... are showing over 80 hours but their limit has been set for 78 per store per
# week" — the limit ALREADY EXISTS as storeops.hours_budget.weekly_hours (migration 087, the SAME
# config `/hours-budgets` + the Schedule page's create-shift guard already read — RULE TWO: reuse,
# don't invent a parallel setting), but until now it was read ONLY at schedule-CREATE time
# (`_enforce_hours_budget`, above) to block a new SCHEDULED shift from exceeding it — nothing in the
# payroll/report code path ever compared it to ACTUAL clocked hours. This endpoint is read-only,
# DISPLAY-ONLY: it flags a (store, work-week) whose ACTUAL hours exceed the budget; it never blocks
# scheduling or changes any pay figure.
# ════════════════════════════════════════════════════════════════════════════════════════════════
@router.get("/payroll/over-hours")
def payroll_over_hours(start: str, end: str, authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Per (store, work-week) actual hours vs. the store's configured weekly hours budget, for every
    week that overlaps [start, end]. Also flags any INDIVIDUAL employee whose own actual hours that
    week already exceed the store's whole-team budget (the sharpest anomaly signal — one person
    alone consuming the entire store's weekly allowance). Read-only; org-scoped; degrades to `budget:
    null` (never flagged) for a store with no budget configured."""
    if not (start and end):
        raise HTTPException(400, "start and end are required")
    budgets = {b["store_code"]: float(b.get("weekly_hours") or 0)
               for b in (sb().table("hours_budget").select("store_code,weekly_hours").eq("org_id", org_id).execute().data or [])
               if b.get("weekly_hours") is not None}
    weeks = []
    cur = start
    guard = 0
    while cur <= end and guard < 60:
        # BOARD-WIDE, so this is the TENANT's week (§STOREOPS-17). A board spanning markets whose
        # weeks start on different days cannot be one window; the per-store answer is on the
        # scheduling workflow board, and widening this listing is its own change.
        ws, we = _work_week_bounds(org_id, cur)
        if not weeks or weeks[-1][0] != ws:
            weeks.append((ws, we))
        cur = (_date.fromisoformat(we) + timedelta(days=1)).isoformat()
        guard += 1
    ks = scope_keyset(authorization, org_id)
    out = []
    for ws, we in weeks:
        rows = get_payroll(start=ws, end=we, authorization=authorization, org_id=org_id)
        by_store: dict = {}
        for r in rows:
            st = r.get("store") or ""
            if not st:
                continue
            d = by_store.setdefault(st, {"store_code": st, "actual_hours": 0.0, "employees": []})
            ah = round(float(r.get("actual_hours") or 0), 2)
            d["actual_hours"] += ah
            d["employees"].append({"employee_id": r.get("employee_id"), "name": r.get("name"), "actual_hours": ah})
        for st, d in by_store.items():
            budget = budgets.get(st)
            if ks is not None and not in_keyset(ks, st):
                continue
            d["actual_hours"] = round(d["actual_hours"], 2)
            d["weekly_hours_limit"] = budget
            d["over"] = budget is not None and d["actual_hours"] > budget + 1e-6
            for e in d["employees"]:
                e["over_alone"] = budget is not None and e["actual_hours"] > budget + 1e-6
            d["employees"].sort(key=lambda e: -e["actual_hours"])
            out.append({"week_start": ws, "week_end": we, **d})
    return {"weeks": out}


# ════════════════════════════════════════════════════════════════════════════════════════════════
# PAYROLL-TIME CHARGEBACKS (2026-07-22, owner-directed, MONEY-ADJACENT — shows/decides deductions on
# the Payroll Report). `commcalc.ops_chargeback` + `commcalc.ops_chargeback_policy` are OWNED and
# CREATED by mod-retail-ops in its own migration band; this router only READS rows and UPDATES their
# status/decision fields — it never inserts a chargeback (detection/creation is
# closing/ops_chargebacks.py's detect_missed_closings, called from the time-clock punch handlers
# above). Every lookup degrades to an empty list / a clear 400 if that table isn't there yet, so a
# pending migration on ANOTHER agent's branch never breaks this page.
# ════════════════════════════════════════════════════════════════════════════════════════════════
def _chargeback_policy_labels(org_id):
    """org-scoped {reason: label} override map from commcalc.ops_chargeback_policy.label (retail-ops
    schema v2, 2026-07-22 owner follow-up) — ONE lookup per request, never per-row. A blank/absent
    label for a reason falls through to the code default. Degrades to {} if the table/column isn't
    there yet (pre-migration on retail-ops' branch)."""
    try:
        rows = (get_supabase().schema("commcalc").table("ops_chargeback_policy").select("reason,label")
                .eq("org_id", org_id).execute().data) or []
    except Exception:
        return {}
    return {r.get("reason"): (r.get("label") or "").strip() for r in rows if (r.get("label") or "").strip()}


@router.get("/payroll-chargebacks")
def payroll_chargebacks(month: str = "", authorization: str = Header(default=""), org_id: str = ORG_ID):
    """This pay period's commcalc.ops_chargeback rows with applied_to='payroll' (missed-closing
    chargebacks against an employee's pay, PLUS any commission-settlement OVERFLOW child rows the
    settlement engine upserts with parent_id set — those arrive already status='posted') —
    read-only, org + store-RBAC scoped like /payroll. `select("*")` so parent_id/covered_amount
    pass through automatically once retail-ops' v2 columns exist; absent otherwise (degrade-safe)."""
    lo = hi = None
    if month:
        parts = str(month).split("-")
        y, m = int(parts[0]), int(parts[1])
        lo, hi = f"{month}-01", (f"{y + 1}-01-01" if m == 12 else f"{y}-{m + 1:02d}-01")
    try:
        q = (get_supabase().schema("commcalc").table("ops_chargeback").select("*")
             .eq("org_id", org_id).eq("applied_to", "payroll"))
        if lo and hi:
            q = q.gte("incident_date", lo).lt("incident_date", hi)
        rows = q.order("incident_date", desc=True).limit(2000).execute().data or []
    except Exception:
        return {"items": []}
    ks = scope_keyset(authorization, org_id)
    if ks is not None:
        rows = [r for r in rows if in_keyset(ks, r.get("store_code"))]
    policy_labels = _chargeback_policy_labels(org_id)
    for r in rows:
        r["reason_label"] = _chargeback_reason_label(r.get("reason"), policy_labels)
    return {"items": rows}


class ChargebackDecisionIn(LaxModel):
    decision: str = ""
    period: str = ""


@router.post("/payroll-chargebacks/{cb_id}/decision")
def decide_payroll_chargeback(cb_id: str, body: ChargebackDecisionIn, authorization: str = Header(default=""), org_id: str = ORG_ID):
    """MANAGEMENT-GATED (same _require_manager tier as the shift-extension/DM-approval endpoints
    above): POST a chargeback (status='posted' — becomes a visible deduction on that employee's
    payroll row) or WAIVE it (status='waived' — never deducts). Body: {decision: 'post'|'waive',
    period?}. Only ever UPDATEs an existing, org+applied_to-scoped row — never inserts one.

    2026-07-22 owner follow-up rule (CASCADE settlement overflow): a commission-settlement engine
    (mod-commission) may UPSERT overflow CHILD rows here (parent_id set, applied_to='payroll',
    status already 'posted', decided_by='settlement') — the remainder a person's commission couldn't
    fully absorb. Owner default: POST is only ever valid on a row still 'pending' (a settlement
    child never is — it arrives already posted, so this also structurally blocks re-posting one);
    WAIVE is allowed on ANY row regardless of status/parent_id — management can still cancel/reverse
    a posted row, including a settlement-created overflow child, at any time."""
    mgr = _require_manager(authorization, org_id)
    org_id = mgr.get("org_id") or org_id
    decision = (body.decision or "").strip().lower()
    if decision not in ("post", "waive"):
        raise HTTPException(400, "decision must be 'post' or 'waive'")
    try:
        rows = (get_supabase().schema("commcalc").table("ops_chargeback").select("*")
                .eq("id", cb_id).eq("org_id", org_id).eq("applied_to", "payroll")
                .limit(1).execute().data) or []
    except Exception:
        raise HTTPException(400, "Chargebacks aren't available yet — pending a migration on another module.")
    if not rows:
        raise HTTPException(404, "unknown chargeback")
    row = rows[0]
    if decision == "post":
        if str(row.get("status") or "").lower() != "pending":
            raise HTTPException(409, f"Already {row.get('status')} — cannot post again.")
        if row.get("parent_id"):
            raise HTTPException(409, "This is a commission-settlement overflow row — it arrives "
                                      "already posted and can only be waived, never posted.")
    # decision == "waive": no restriction (any status, any parent_id) — see owner-rule docstring above.
    upd = {"status": "posted" if decision == "post" else "waived",
           "decided_by": mgr.get("email"), "decided_at": datetime.now(timezone.utc).isoformat()}
    if decision == "post":
        upd["posted_ref"] = (body.period or "").strip() or None
    (get_supabase().schema("commcalc").table("ops_chargeback").update(upd)
     .eq("id", cb_id).eq("org_id", org_id).execute())
    return {"ok": True, "status": upd["status"], "decided_by": mgr.get("email")}


ORG_ID = "00000000-0000-0000-0000-000000000001"

EMP_FIELDS = ("name", "home_store", "role", "pay_rate", "is_active", "email",
              "phone", "notes", "epay_login", "epay_salesperson", "employee_id",
              "pay_basis", "pay_amount", "termination_date",
              # WHETHER THIS PERSON IS ASSESSED ON REP KPIs (owner ruling 2026-12-05, migration
              # 1146, index §COMMCALC-100). A fact about the person, so it lives on the person's
              # record; the KPI surfaces DEREFERENCE it and no money path reads it.
              "kpi_assessed")
STORE_FIELDS = ("store_code", "address", "market", "monthly_target", "net_profit_target", "is_active", "phone", "notes", "timezone")


def _clean_store_timezone(row):
    """Validate/normalize a store 'timezone' field in-place (migration 851): empty → None (inherit the
    tenant default); a non-IANA string is rejected so a typo can't silently fall back. No-op when the
    key isn't being set."""
    if "timezone" not in row:
        return
    v = (str(row["timezone"]).strip() if row["timezone"] is not None else "")
    if not v:
        row["timezone"] = None
        return
    try:
        ZoneInfo(v)
    except Exception:
        raise HTTPException(400, f"'{v}' is not a valid time zone (use an IANA name like America/Chicago)")
    row["timezone"] = v

# Pay-adjacent fields on `employees` (2026-07-27 Deliverable 6): PATCH /employees/{id} previously took
# NO role gate at all for pay_rate — only org_id scoping. Per the owner dispatch's explicit rule ("if
# ungated, gate BOTH + note"): editing any of these now requires `_require_manager`. A non-pay field
# edit in the SAME PATCH body (name/email/home_store/...) is unaffected, so this can't break an
# existing non-pay-editing caller.
_PAY_GATED_FIELDS = {"pay_rate", "pay_basis", "pay_amount", "termination_date"}
# The SAME set, also logged to storeops.payroll_change_log on change (Gate-1 F2, 2026-07-27 — every
# gated field IS a pay field, so every gated field is logged; a tuple, not a set, for a deterministic
# select-column-list/diff-loop order).
_PAY_LOGGED_FIELDS = ("pay_rate", "pay_basis", "pay_amount", "termination_date")
# Of the logged fields, the ones whose before/after VALUE is a dollar figure — i.e. the subset the
# mig-434 pay gate redacts out of GET /payroll-change-log. 'pay_basis' ('hourly'|'salary') and
# 'termination_date' are not money and stay readable (see payroll_change_log above).
_PAY_MONEY_LOG_FIELDS = ("pay_rate", "pay_amount")

# The ONE refusal sentence of the pay-write gate (user-facing: it reaches the page as the error text).
PAY_WRITE_REFUSED = ("Your role can't set pay, so nothing was saved. Pay can only be set by someone "
                     "allowed to see it — an admin can turn on 'Employee pay rates & gross pay' for "
                     "your role in Roles & Access.")


def gate_pay_write(rows, authorization, org_id):
    """THE ONE PAY-WRITE GATE — every path that writes a `_PAY_GATED_FIELDS` column of
    storeops.employees calls this BEFORE its write (index §19.44, owner decision 2026-10-03: "only
    people allowed to see pay may set pay when adding employees").

    Before this, the policy lived inline in `update_employee` alone, and the CREATE paths
    (`POST /storeops/employees`, `POST /storeops/employees/bulk`, `POST /hr/employees`) wrote
    `pay_rate` with no check at all, while `bulk_payscale` checked only `_require_manager` — so a
    manager below the org's pay line could set a rate by adding a person, or mass-set rates by upload.
    One question ("may this caller write pay?") had four answers. Now it has this one.

    `rows` is ONE write payload (a dict) or a LIST of them (a bulk write); what comes back has the
    same shape. The policy is exactly `update_employee`'s (owner directive 2026-09-10), now shared:
      · no pay-gated key in any payload  -> unchanged, no auth resolved at all;
      · otherwise `_require_manager` first (401 / 403 for a non-manager, as before);
      · a caller the org lets SEE pay (`pay_visibility.can_see_pay`, the per-org config) -> unchanged;
      · a caller who may not -> the pay keys are DROPPED from every payload and NAMED back in the
        returned list (the endpoint replies with it as `pay_fields_ignored`, so the page can say so);
      · ...and when dropping them leaves NOTHING to write in any payload (a pay-only edit, a payscale
        upload) -> 403 `PAY_WRITE_REFUSED`, rather than a 200 that did nothing.
    Returns (rows, pay_fields_ignored). Never mutates the caller's dicts."""
    single = isinstance(rows, dict)
    payloads = [rows] if single else [r for r in (rows or []) if isinstance(r, dict)]
    touched = set()
    for p in payloads:
        touched |= _PAY_GATED_FIELDS & set(p)
    if not touched:
        return rows, []
    _require_manager(authorization, org_id)
    if _payvis.can_see_pay(authorization or "", org_id, client=get_supabase()):
        return rows, []
    cleaned = [{k: v for k, v in p.items() if k not in _PAY_GATED_FIELDS} for p in payloads]
    if not any(cleaned):
        raise HTTPException(403, PAY_WRITE_REFUSED)
    return (cleaned[0] if single else cleaned), sorted(touched)


class BulkCreateEmployeesIn(LaxModel):
    employees: Any = None
    rows: Any = None


@router.post("/employees/bulk")
def bulk_create_employees(body: BulkCreateEmployeesIn, authorization: str = Header(default=""),
                          org_id: str = ORG_ID):
    """Bulk-create employees from a filled template (new-tenant setup). Body: {employees:[{...}]}.
    Skips blank-name rows and any employee_id that already exists (so re-upload is idempotent).
    Pay columns in the sheet pass `gate_pay_write` (§19.44): from a caller who may not see pay they
    are dropped from every row and named back as `pay_fields_ignored`; the people are still added."""
    rows_in = body.employees or body.rows or []
    if not isinstance(rows_in, list):
        raise HTTPException(400, "employees must be a list")
    rows_in = [{k: e[k] for k in EMP_FIELDS if k in e} for e in rows_in if isinstance(e, dict)]
    rows_in, pay_fields_ignored = gate_pay_write(rows_in, authorization, org_id)
    existing = {str(e.get("employee_id")) for e in
                (sb().table("employees").select("employee_id").eq("org_id", org_id).execute().data or [])
                if e.get("employee_id")}
    to_insert, skipped = [], 0
    for e in rows_in:
        row = {k: e[k] for k in EMP_FIELDS if k in e}
        if not str(row.get("name") or "").strip():
            skipped += 1; continue
        eid = str(row.get("employee_id") or "").strip()
        if eid and eid in existing:
            skipped += 1; continue
        if not eid:
            row.pop("employee_id", None)
        row["org_id"] = org_id
        if row.get("is_active") is None:
            row["is_active"] = True
        to_insert.append(row)
        if eid:
            existing.add(eid)
    inserted = 0
    for i in range(0, len(to_insert), 500):
        chunk = to_insert[i:i + 500]
        r = sb().table("employees").insert(chunk).execute()
        for rec in (r.data or []):
            _ensure_employee_id(rec)   # so bulk-added people are assignable in the org
        inserted += len(r.data or chunk)
    out = {"inserted": inserted, "skipped": skipped}
    if pay_fields_ignored:
        out["pay_fields_ignored"] = pay_fields_ignored
    return out


def _ensure_employee_id(rec: dict) -> dict:
    """Every employee needs a stable employee_id to be placed in the org tree or assigned a role /
    manager. Auto-generate one (E<pk>) when it's missing, so no employee is unassignable.
    THE ONE MINT: every insert into storeops.employees passes its returned row here (locked by
    `harness_payroll_log_identity_lock.py`, §19.45) — a person without a business id is the person
    whose first payroll change-log row used to say employee_id NULL."""
    if rec and rec.get("id") and not str(rec.get("employee_id") or "").strip():
        gen = f"E{rec['id']}"
        try:
            q = sb().table("employees").update({"employee_id": gen}).eq("id", rec["id"])
            if rec.get("org_id"):
                q = q.eq("org_id", rec["org_id"])
            q.execute()
            rec["employee_id"] = gen
        except Exception:
            pass
    return rec


@router.post("/employees")
def create_employee(emp: dict, authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Create an employee (StoreOps Admin). Pay fields pass `gate_pay_write` (§19.44): from a caller
    who may not see pay they are not written and the reply names them in `pay_fields_ignored`."""
    row = {k: emp[k] for k in EMP_FIELDS if k in emp}
    if not (row.get("name") or "").strip():
        raise HTTPException(400, "name required")
    row, pay_fields_ignored = gate_pay_write(row, authorization, org_id)
    row["org_id"] = org_id
    if row.get("is_active") is None:
        row["is_active"] = True
    # employee_id is TEXT UNIQUE: a blank '' collides on the 2nd person with no ID.
    # Drop it so the column is NULL (multiple NULLs are allowed), then auto-assign one below.
    if not (row.get("employee_id") or "").strip():
        row.pop("employee_id", None)
    r = sb().table("employees").insert(row).execute()
    out = _ensure_employee_id(r.data[0]) if r.data else row
    # PostgREST echoes the whole row: a caller who may not see pay must not get it back either.
    if not _payvis.can_see_pay(authorization or "", org_id, client=get_supabase()):
        out = dict(out)
        _payvis.strip_pay(out)
    if pay_fields_ignored:
        out = dict(out)
        out["pay_fields_ignored"] = pay_fields_ignored
    return out


@router.patch("/employees/{emp_id}")
def update_employee(emp_id: str, updates: dict, authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Update an employee (name/role/home_store/pay_rate/active/contact/pay_basis/pay_amount).
    StoreOps Admin + HR (hr_update_employee delegates here).
    emp_id is str (not int) so a UUID or numeric id both work — a typed int rejected UUID ids
    with a 422, which read as 'cannot edit' in the UI.

    org_id-scoped so a foreign (guessable BIGSERIAL) emp_id is a no-op instead of a cross-tenant
    write — this previously took NO org filter at all, and it's the pay_rate write path.

    MANAGER-GATED for pay fields (see _PAY_GATED_FIELDS) — a genuine security hardening added
    2026-07-27, not just posture-matching (docs/handoffs/people.md). Every field in
    `_PAY_LOGGED_FIELDS` (pay_rate/pay_basis/pay_amount/termination_date — ALL of the gated fields,
    since all four are pay-relevant) is best-effort logged to storeops.payroll_change_log
    (entry_point='pay_basis_change', migration 414) so it shows the same ✎ manual-edit trail as an
    hours correction. Gate-1 F2 fix (2026-07-27): termination_date and pay_rate were gated but NOT
    logged before this — both are now in the logged set, same one-liner as pay_basis/pay_amount."""
    row = {k: updates[k] for k in EMP_FIELDS if k in updates}
    if not row:
        raise HTTPException(400, "no valid fields to update")
    # YOU MAY NOT WRITE A FIGURE YOU MAY NOT SEE (owner directive 2026-09-10, the write half of the
    # same gate). The read side now strips pay from the roster feeds, and several editors POST the
    # whole row back — so a caller who was shown NO pay_rate would send `pay_rate: null` on an
    # ordinary name/phone save and DESTROY that person's rate. Pay fields from a caller who cannot
    # see pay are therefore DROPPED, never written, and the response NAMES what it ignored (silently
    # discarding someone's typed work is the failure this house has already been burned by). Not a
    # 403: refusing the whole call would break editing a name. Config-reversible like everything else
    # here — a role listed in pay_visible_roles, or holding `employee_pay_rates`, writes pay as before.
    # The policy itself lives in `gate_pay_write` (§19.44) — the SAME gate every employee pay writer
    # calls; this endpoint was its first home and its behavior is unchanged.
    row, pay_fields_ignored = gate_pay_write(row, authorization, org_id)
    # THE KPI-ASSESSMENT COLUMN MAY NOT EXIST YET (migration 1146, §COMMCALC-100). PostgREST 400s the
    # WHOLE update when it is named on a table that lacks it, and this editor posts the row back — so
    # pre-migration an ordinary name or phone save would fail outright. Probed ONLY when the field is
    # actually being set (so no ordinary edit pays for it), DROPPED rather than guessed, and NAMED in
    # the response: the write half of `core.column_tolerant`, the same rule the pay gate above
    # follows. A caller whose only field was dropped is told, not silently told "saved".
    kpi_assessed_ignored = False
    if "kpi_assessed" in row:
        from app.core import column_tolerant as _ct
        if "kpi_assessed" not in _ct.writable_columns(
                lambda: sb().table("employees"), lambda q: q.eq("org_id", org_id), ("kpi_assessed",)):
            row.pop("kpi_assessed", None)
            kpi_assessed_ignored = True
            if not row:
                raise HTTPException(400, "kpi_assessed is not available on this database yet "
                                         "(migration 1146 has not been applied)")
    # Clearing the Emp ID must store NULL, not '' (TEXT UNIQUE → '' collides across people).
    if "employee_id" in row and not (row.get("employee_id") or "").strip():
        row["employee_id"] = None
    if "pay_basis" in row:
        b = str(row["pay_basis"] or "hourly").strip().lower()
        row["pay_basis"] = b if b in payroll_salary.PAY_BASES else "hourly"
    if "pay_amount" in row:
        try:
            row["pay_amount"] = float(row["pay_amount"]) if row["pay_amount"] not in (None, "") else None
        except (TypeError, ValueError):
            row["pay_amount"] = None
    before = None
    if set(_PAY_LOGGED_FIELDS) & set(row):
        try:
            before_rows = (sb().table("employees").select(
                "id,employee_id,name," + ",".join(_PAY_LOGGED_FIELDS))
                .eq("id", emp_id).eq("org_id", org_id).limit(1).execute().data) or []
        except Exception:
            # Gate-1 NIT-A fix (2026-07-28, MUST): the widened select above names ALL of
            # _PAY_LOGGED_FIELDS unconditionally, including pay_basis/pay_amount/termination_date
            # (migrations 416/417) — PostgREST fails the WHOLE select if any named column doesn't
            # exist yet. Pre-migration, that meant an ORDINARY pay_rate edit (a field that predates
            # this feature entirely) 500'd in the deploy-before-SQL window. Degrade to a select of
            # just the fields that already existed (pay_rate always did) — same widened-select-with-
            # fallback convention _employees_with_pay_fields already uses for every READ path; this
            # is the matching guard for the EDIT path.
            try:
                before_rows = (sb().table("employees").select("id,employee_id,name,pay_rate")
                               .eq("id", emp_id).eq("org_id", org_id).limit(1).execute().data) or []
            except Exception:
                before_rows = []
        before = before_rows[0] if before_rows else None
    r = sb().table("employees").update(row).eq("id", emp_id).eq("org_id", org_id).execute()
    if not r.data:
        raise HTTPException(404, "employee not found")
    after = r.data[0]
    # Mint the business id BEFORE anything records this person (§19.45). It used to run after the
    # change-log loop below, so a person with no employee_id yet (added through Roles & Access) got
    # their first pay edit logged with employee_id NULL — and E<pk> minted a moment later.
    out = _ensure_employee_id(after)
    if before is not None:
        who = _who_for_log(authorization, org_id)
        for f in _PAY_LOGGED_FIELDS:
            if f in row and str(before.get(f) or "") != str(after.get(f) or ""):
                _log_payroll_change(org_id, field=f, entry_point="pay_basis_change", employee_row=after,
                                     before=before.get(f), after=after.get(f),
                                     source_table="employees", source_id=after.get("id"), who=who)
    # PAY VISIBILITY (mig 434, owner directive 2026-09-10): PostgREST echoes the FULL row back, so
    # an ordinary edit (a phone number, a home store) handed the caller that person's pay_rate /
    # pay_amount even when they may not see pay. Strip the ECHO — the write itself is unchanged and
    # still gated by _require_manager on _PAY_GATED_FIELDS.
    # A COPY is stripped, never `after` itself: `after` is the row object the data layer handed us,
    # and deleting keys out of it would reach anything else holding that same object (an in-process
    # caller, a cache, a test double's store). What the caller may see is a property of the RESPONSE,
    # not of the record.
    if not _payvis.can_see_pay(authorization or "", org_id, client=get_supabase()):
        out = dict(out)
        _payvis.strip_pay(out)
    if pay_fields_ignored:
        out = dict(out)
        out["pay_fields_ignored"] = pay_fields_ignored
    if kpi_assessed_ignored:
        out = dict(out)
        # A LIST OF THE FIELD NAMES, the same shape as `pay_fields_ignored` above — that is what
        # `rowSave.notSavedFields` reads, and a bare `true` would be a second shape for the one
        # question "which fields did you accept and not write" (`harness_row_save_lock` §8f).
        out["kpi_assessed_ignored"] = ["kpi_assessed"]
    return out


@router.delete("/employees/{emp_id}")
def delete_employee(emp_id: str, org_id: str = ORG_ID, authorization: str = Header(default="")):
    """Delete an employee (StoreOps Admin). 404 if missing; 409 if blocked by linked rows
    (shifts / app_users) — the UI can then deactivate (is_active=false) instead.
    Also cascades to the login (app_users row + Supabase Auth account) so the person doesn't
    resurface as a ghost manual user in Roles & Access — i.e. a StoreOps delete is now reflected
    in Roles & Assignments too."""
    existing = sb().table("employees").select("id,name,email,employee_id").eq("org_id", org_id).eq("id", emp_id).execute().data
    if not existing:
        raise HTTPException(404, "employee not found")
    e = existing[0]
    try:
        sb().table("employees").delete().eq("id", emp_id).eq("org_id", org_id).execute()
    except Exception as ex:
        raise HTTPException(409, f"cannot delete (linked records exist — try deactivating): {ex}")
    # CASCADE THE CLOSER ASSIGNMENT. storeops.store_closer is a per-store pointer at a person; when
    # that person is deleted the pointer used to survive, and DM Verify went on naming them as the
    # store's closer for ever (owner report 2026-09-07: the house org still had B-1115 -> E008
    # "Asad Umar" months after E008 left the roster). Deleting the login but not this was the same
    # omission the luxelink-parity audit found for app_users. Best-effort: a failure here must not
    # turn a completed delete into a 500 — and the summary now also refuses to obey an assignment
    # whose employee is off-roster, so an older stale row still cannot mislead.
    cleared_closers = []
    try:
        for field, val in (("employee_id", str(e.get("employee_id") or "").strip()),):
            if not val:
                continue
            gone = (sb().table("store_closer").select("store_code")
                    .eq("org_id", org_id).eq(field, val).execute().data) or []
            if gone:
                sb().table("store_closer").delete().eq("org_id", org_id).eq(field, val).execute()
                cleared_closers = [g.get("store_code") for g in gone]
    except Exception as ex:
        print(f"WARN delete_employee: could not clear store_closer for {e.get('employee_id')}: {ex}")

    login = {}
    try:
        # BUG FIX (luxelink-parity audit 2026-07-16): this used to purge under the imported HOUSE
        # `ORG_ID` constant instead of the caller's own `org_id` — so deleting a non-house-tenant
        # employee (e.g. luxelink) purged nothing (found:0, login left dangling as a ghost user)
        # and, worse, scoped the lookup to the WRONG tenant. Use the local org_id (the tenant this
        # employee actually belongs to) — purge_app_user is already org_id-scoped internally.
        from app.modules.core.router import purge_app_user
        # §CORE-12: the token goes with it so the one home can refuse a caller deleting their own
        # last administrator login — the roster is the other door onto the same row.
        login = purge_app_user(org_id, email=e.get("email"), employee_id=e.get("employee_id"),
                               hard=True, authorization=authorization)
    except Exception:
        pass
    return {"ok": True, "deleted": emp_id, "name": e.get("name"), "login": login,
            "cleared_closer_stores": cleared_closers}


class MergeEmployeesIn(LaxModel):
    dup_id: Any = None
    target_id: Any = None


@router.post("/employees/merge")
def merge_employees(body: MergeEmployeesIn, org_id: str = ORG_ID,
                    authorization: str = Header(default="")):
    """Merge a DUPLICATE employee into a TARGET: reassign the duplicate's shifts + time-off to the
    target (by employee_id and by name), then delete the duplicate (deactivate if delete is blocked)."""
    dup_id = str(body.dup_id or "").strip()
    target_id = str(body.target_id or "").strip()
    if not dup_id or not target_id or dup_id == target_id:
        raise HTTPException(400, "dup_id and target_id (different) are required")
    dup = sb().table("employees").select("*").eq("org_id", org_id).eq("id", dup_id).execute().data
    tgt = sb().table("employees").select("*").eq("org_id", org_id).eq("id", target_id).execute().data
    if not dup or not tgt:
        raise HTTPException(404, "employee not found")
    dup, tgt = dup[0], tgt[0]
    moved = {"shifts": 0, "time_off": 0}
    # 2026-07-27 money fix: reassign to the target's BUSINESS employee_id (same identity every other
    # payroll source uses), not their numeric primary key — the old `str(tgt["id"])` here created a
    # brand-new numeric-id shift on every merge, the identical bug this whole package fixes elsewhere.
    # Falls back to the numeric id only if the target somehow has no business id yet (pre-existing,
    # safe no-op — matches the pre-fix behavior for that edge case only).
    reassign = {"employee_id": tgt.get("employee_id") or str(tgt["id"]), "employee_name": tgt.get("name")}
    for field, val in (("employee_id", str(dup["id"])), ("employee_name", dup.get("name"))):
        if not val:
            continue
        try:
            # org_id-scoped: matching by employee_NAME is not globally unique, so an unscoped
            # match could reassign another tenant's shift onto this tenant's target employee.
            r = sb().table("shifts").update(reassign).eq(field, val).eq("org_id", org_id).execute()
            moved["shifts"] += len(r.data or [])
        except Exception:
            pass
    try:
        r = (sb().table("time_off_requests").update({"employee_id": str(tgt["id"])})
             .eq("employee_id", str(dup["id"])).eq("org_id", org_id).execute())
        moved["time_off"] += len(r.data or [])
    except Exception:
        pass
    # A merged-away duplicate must not take the store's closer assignment with them: hand it to the
    # target, same as their shifts. Without this the merge left a pointer at an id that no longer
    # exists, which is the stale-closer state DM Verify used to display verbatim (owner 2026-09-07).
    moved["store_closer"] = 0
    try:
        for val in {str(dup["id"]), str(dup.get("employee_id") or "").strip()}:
            if not val:
                continue
            r = (sb().table("store_closer")
                 .update({"employee_id": tgt.get("employee_id") or str(tgt["id"]),
                          "employee_name": tgt.get("name")})
                 .eq("org_id", org_id).eq("employee_id", val).execute())
            moved["store_closer"] += len(r.data or [])
    except Exception as ex:
        print(f"WARN merge_employees: could not move store_closer: {ex}")
    deleted = True
    try:
        sb().table("employees").delete().eq("id", dup_id).eq("org_id", org_id).execute()
    except Exception:
        sb().table("employees").update({"is_active": False}).eq("id", dup_id).eq("org_id", org_id).execute()
        deleted = False
    # Cascade the duplicate's login too (delete it if the row was deleted, else deactivate) so the
    # merged-away person doesn't linger in Roles & Access.
    login = {}
    try:
        # Same fix as delete_employee: use the caller's own org_id, not the house ORG_ID constant.
        from app.modules.core.router import purge_app_user
        login = purge_app_user(org_id, email=dup.get("email"), employee_id=dup.get("employee_id"),
                               hard=deleted, authorization=authorization)
    except Exception:
        pass
    return {"ok": True, "merged_into": tgt.get("name"), "moved": moved, "deleted_duplicate": deleted, "login": login}


class BulkPayscaleIn(LaxModel):
    rows: Any = None
    employees: Any = None


@router.post("/employees/bulk-payscale")
def bulk_payscale(body: BulkPayscaleIn, authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Bulk set pay rates from a list. Body: {rows:[{employee_id|name, pay_rate}]}.
    Matches by employee_id, else exact name (case-insensitive). Reports unmatched/bad rows.
    MANAGER-GATED (2026-07-27) — same posture as the single-row PATCH's pay-field gate
    (_PAY_GATED_FIELDS, Deliverable 6). Gate-1 D2 fix (2026-07-28, MODERATE audit): a bulk upload
    previously rewrote every rate with ZERO change-log trail (unlike the single-row PATCH, which logs
    via _log_payroll_change) — a DM could silently mass-edit pay with no ✎ audit marker anywhere.
    Each successfully-updated row now logs the SAME way, entry_point='bulk_payscale', best-effort
    (a log-write failure never blocks the actual rate update, matching every other hook's posture).
    PAY-WRITE GATE (§19.44): the manager check alone let a manager BELOW the org's pay line mass-set
    rates they may not see. Every payload this endpoint writes is `{pay_rate}` and nothing else, so it
    passes `gate_pay_write` as exactly that — a caller who may not see pay is refused (403) outright."""
    _require_manager(authorization, org_id)
    rows = body.rows or body.employees or []
    if not isinstance(rows, list) or not rows:
        raise HTTPException(400, "rows[] required")
    gate_pay_write([{"pay_rate": (rw or {}).get("pay_rate") if isinstance(rw, dict) else None}
                    for rw in rows], authorization, org_id)
    emps = sb().table("employees").select("id,org_id,employee_id,name,pay_rate,home_store").eq("org_id", org_id).execute().data or []
    by_eid = {str(e.get("employee_id")): e for e in emps if e.get("employee_id")}
    by_name = {(e.get("name") or "").strip().lower(): e for e in emps}
    who = _who_for_log(authorization, org_id)
    updated, errors = 0, []
    for i, rw in enumerate(rows):
        try:
            rate = float(rw.get("pay_rate"))
        except (TypeError, ValueError):
            errors.append({"row": i + 1, "error": "invalid pay_rate"})
            continue
        eid = str(rw.get("employee_id") or "").strip()
        match = (by_eid.get(eid) if eid else None) or by_name.get((rw.get("name") or "").strip().lower())
        if not match:
            errors.append({"row": i + 1, "error": "employee not found", "ref": eid or rw.get("name")})
            continue
        before_rate = match.get("pay_rate")
        sb().table("employees").update({"pay_rate": rate}).eq("id", match["id"]).eq("org_id", org_id).execute()
        updated += 1
        if str(before_rate or "") != str(rate):
            _log_payroll_change(org_id, field="pay_rate", entry_point="bulk_payscale", employee_row=match,
                                 before=before_rate, after=rate,
                                 source_table="employees", source_id=match.get("id"), who=who)
    return {"updated": updated, "errors": errors, "total": len(rows)}


def _collect_markets(org_id: str):
    """Distinct markets for the org's pick-don't-type dropdown (RULE THREE), sourced from BOTH
    storeops.stores.market AND commcalc.store_mapping.market — the two vocabularies this page's
    data flows to/from (stores propagate into store_mapping via _sync_store_mapping /
    _sync_store_mapping_update) — so they can't silently diverge. Delegates to
    app.core.scope.canonical_markets, which folds the IDENTICAL union + most-common/alphabetical-tie
    canonicalisation rule through ONE cached (30s TTL, org-keyed) index — the same index
    `_market_store_codes` now resolves grants against, so the picker and the resolver can never
    disagree again (this was the root cause of "3 markets selected but sees nothing")."""
    return _cscope.canonical_markets(get_supabase(), org_id)


def _canonicalize_market(value, canonical_markets):
    """btrim + case-insensitive match to an existing market -> saves the canonical casing.
    A genuinely new (non-matching) value is kept as-typed (btrimmed) — that's the "create new"
    path. Empty stays empty (Unassigned is explicit and allowed).

    HTML/angle-bracket junk (e.g. a pasted "<li>") is stripped FIRST (scope.sanitize_market_label) so
    the free-text create path can never persist markup as a market — the defect that put "<li>" into
    the vocabulary (migration 740). An all-markup value collapses to "" = unassigned."""
    s = _cscope.sanitize_market_label(value)
    if not s:
        return ""
    for m in canonical_markets:
        if m.lower() == s.lower():
            return m
    return s


@router.get("/markets")
def list_markets(org_id: str = ORG_ID):
    """Distinct market options for the StoreOps Admin Stores editor dropdown (RULE THREE:
    pick-don't-type). Org-scoped; see _collect_markets for sourcing/dedupe rules."""
    return {"markets": _collect_markets(org_id)}


def _norm_addr(x) -> str:
    """Same normalization bar `_norm_store` already uses for store_code matching in this file
    (`.strip().upper()`) — deliberately simple, not a fuzzy/punctuation-stripping matcher (that risk
    trade-off belongs to a dedicated store-matching feature, not a dedupe guard); see
    _sync_store_mapping's docstring for why this specific bar was chosen here."""
    return str(x or "").strip().upper()


def _sync_store_mapping(org_id, stores):
    """Mirror StoreOps-created stores into commcalc.store_mapping so a new store PROPAGATES everywhere
    that reads the mapping (Daily Closing, Assets, Targets, recons, …). Insert-if-absent.
    Best-effort — a mapping failure must never break store creation.

    2026-08-06 dedupe-widening fix (mod-commission escalation, live Luxelink defect: 19 of 20 stores
    DUPLICATED in commcalc.store_mapping — two bulk syncs 47 minutes apart on 2026-08-05 under two
    DIFFERENT store_code naming schemes for the SAME physical stores, e.g. a `LUX-<CITY>-<NAME>` set
    and the plain storeops roster codes). ROOT CAUSE: the old "already have it?" check was
    `.in_("store_code", ...)` — every commcalc.store_mapping CONSUMER actually keys on
    `store_address` (the real identity), so a second sync under a different code for the SAME address
    was invisible to that check and inserted a second row — actively splitting attribution (one code
    scheme answers commission-by-store, a different one is what store_expenses was keyed under).

    FIX: "already have it?" is now the UNION of a store_code match OR a normalized store_address
    match — a second sync under ANY new code for an address that already has a mapping row is
    correctly recognized as a duplicate and skipped, regardless of which naming scheme either sync
    used. Deliberately NOT a DB-level `.upsert(on_conflict=...)` — commcalc.store_mapping's own
    identity columns are NULLABLE (the exact trap that already bit prod once, 2026-08-04: an
    ON CONFLICT target against a nullable unique column silently seeds duplicates; PostgREST upsert
    also cannot target an expression/COALESCE index). This keeps the original SELECT-existing-then-
    INSERT-only-new shape (an app-level 'WHERE NOT EXISTS'), just widened to check the address too —
    no new migration, no constraint change, no upsert.

    Does NOT touch the 19 already-duplicated Luxelink rows — that cleanup is mod-commission's own
    SELECT-first/quarantine/DELETE Block B, owner-approved separately. This is the code fix so a
    THIRD sync (under yet another naming scheme) cannot create a 20th."""
    try:
        c = get_supabase()
        want = {}
        for s in stores:
            code = str(s.get("store_code") or "").strip()
            if code:
                want[code] = {"org_id": org_id, "store_code": code,
                              "store_address": s.get("address") or s.get("store_address") or code,
                              "market": s.get("market")}
        if not want:
            return
        # Fetch existing mapping rows for the org ONCE (both identity columns — code AND address —
        # not a per-store_code-only lookup) and dedupe against BOTH, union-style.
        existing_rows = (c.schema("commcalc").table("store_mapping").select("store_code,store_address")
                         .eq("org_id", org_id).execute().data or [])
        have_codes = {str(m.get("store_code") or "").strip() for m in existing_rows}
        have_addrs = {_norm_addr(m.get("store_address")) for m in existing_rows if m.get("store_address")}
        new = []
        for code, v in want.items():
            if code in have_codes:
                continue                                   # exact code already mapped (unchanged rule)
            addr_key = _norm_addr(v.get("store_address"))
            if addr_key and addr_key in have_addrs:
                continue                                   # THE FIX — same address, different code
            new.append(v)
            have_codes.add(code)                            # guard within THIS batch too (two new rows
            if addr_key:                                    # for the same address in one call never
                have_addrs.add(addr_key)                    # both slip through)
        for i in range(0, len(new), 500):
            c.schema("commcalc").table("store_mapping").insert(new[i:i + 500]).execute()
    except Exception as e:
        print(f"WARN store_mapping sync failed: {e}")


class BulkCreateStoresIn(LaxModel):
    stores: Any = None
    rows: Any = None


@router.post("/stores/bulk")
def bulk_create_stores(body: BulkCreateStoresIn, org_id: str = ORG_ID,
                       authorization: str = Header(default="")):
    """Bulk-create stores from a filled template (new-tenant setup). Body: {stores:[{...}]}.
    Skips blank store_code rows and store_codes that already exist (idempotent re-upload)."""
    require_not_individual_contributor(auth_str(authorization), org_id, "Bulk-creating stores")
    rows_in = body.stores or body.rows or []
    if not isinstance(rows_in, list):
        raise HTTPException(400, "stores must be a list")
    existing = {str(s.get("store_code")).strip().upper() for s in
                (sb().table("stores").select("store_code").eq("org_id", org_id).execute().data or [])
                if s.get("store_code")}
    canonical_markets = _collect_markets(org_id)   # RULE THREE: normalize once for the whole batch
    to_insert, skipped = [], 0
    for s in rows_in:
        row = {k: s[k] for k in STORE_FIELDS if k in s}
        code = str(row.get("store_code") or "").strip()
        if not code or code.upper() in existing:
            skipped += 1; continue
        if "market" in row:
            row["market"] = _canonicalize_market(row["market"], canonical_markets)
        row["org_id"] = org_id
        if row.get("is_active") is None:
            row["is_active"] = True
        to_insert.append(row)
        existing.add(code.upper())
    inserted = 0
    for i in range(0, len(to_insert), 500):
        r = sb().table("stores").insert(to_insert[i:i + 500]).execute()
        inserted += len(r.data or to_insert[i:i + 500])
    _sync_store_mapping(org_id, to_insert)   # propagate new stores to commcalc.store_mapping
    for _s in to_insert:                      # register each store's entity + code/address aliases (SSOT)
        _register_store_entity(org_id, _s.get("store_code"), _s.get("address"))
    if to_insert:
        _cscope.invalidate_market_index(org_id)   # new store/market visible in the picker instantly
    return {"inserted": inserted, "skipped": skipped}


@router.post("/stores")
def create_store(store: dict, org_id: str = ORG_ID,
                 authorization: str = Header(default="")):
    """Create a store (StoreOps Admin)."""
    require_not_individual_contributor(auth_str(authorization), org_id, "Creating a store")
    row = {k: store[k] for k in STORE_FIELDS if k in store}
    if not (row.get("store_code") or "").strip():
        raise HTTPException(400, "store_code required")
    if "market" in row:
        row["market"] = _canonicalize_market(row["market"], _collect_markets(org_id))
    _clean_store_timezone(row)
    row["org_id"] = org_id
    if row.get("is_active") is None:
        row["is_active"] = True
    r = sb().table("stores").insert(row).execute()
    _STORE_TZ_CACHE.clear()   # a new store's zone must be visible to the clock immediately
    _sync_store_mapping(org_id, [row])   # propagate the new store to commcalc.store_mapping
    _register_store_entity(org_id, row.get("store_code"), row.get("address"),   # SSOT: entity + aliases
                           (r.data[0].get("entity_id") if r.data else None))
    _cscope.invalidate_market_index(org_id)   # new store/market visible in the picker instantly
    return r.data[0] if r.data else row


def _sync_store_mapping_update(org_id, store_code, patch):
    """Propagate an EXISTING store's is_active/address/market change into commcalc.store_mapping —
    now an APP-SIDE UPSERT (insert-if-absent), not update-only.

    2026-07-25 fix: `commcalc.store_mapping` has its OWN `is_active` column, and migration 003
    defines a `storeops.sync_to_commcalc()` trigger FUNCTION meant to keep it in sync — but that
    function is never actually ATTACHED to storeops.stores anywhere in the migration history (no
    `CREATE TRIGGER ... ON storeops.stores` exists for it), and the app-side `_sync_store_mapping`
    only INSERTS a mapping row for a brand-new store, never updates an existing one. So toggling a
    store inactive in StoreOps Admin correctly saved `storeops.stores.is_active` but never reached
    `commcalc.store_mapping.is_active` at all.

    2026-08-24 SSOT guard fix (blueprint Part 3d.1 — the 1115-Liberty orphan class): the previous
    version of this function was UPDATE-ONLY (`.update(...).eq(store_code)`). A store that has NO
    store_mapping row yet (e.g. `1115 Liberty` / B-1115: a storeops.stores row exists but no mapping
    row) matched nothing, so its market NEVER reached store_mapping → never reached asset_ledger.market
    → it dropped from every market-filtered reader. FIX: SELECT the (org_id, store_code) mapping row;
    if it exists, UPDATE exactly as before (byte-identical to the old path for the common case); if it
    does NOT, INSERT a full mapping row via `_sync_store_mapping` (the SAME fields, the SAME
    address-dedupe guard), then apply the toggled is_active. This only ever ADDS a missing mapping row
    or updates one already targeted — it never deletes, never rewrites money. Best-effort: a sync
    failure must never break the store update itself (same posture as _sync_store_mapping)."""
    upd = {}
    if "is_active" in patch:
        upd["is_active"] = bool(patch["is_active"])
    if "address" in patch:
        upd["store_address"] = patch["address"]
    if "market" in patch:
        upd["market"] = patch["market"]
    if not upd or not store_code:
        return
    try:
        c = get_supabase()
        existing = (c.schema("commcalc").table("store_mapping").select("store_code")
                    .eq("org_id", org_id).eq("store_code", store_code).execute().data) or []
        if existing:
            (c.schema("commcalc").table("store_mapping").update(upd)
             .eq("org_id", org_id).eq("store_code", store_code).execute())
            return
        # No mapping row yet — INSERT a full one instead of a no-op UPDATE (the orphan-class fix).
        # Build it from the patch, filling address/market from the live storeops.stores row when the
        # patch did not carry them, then delegate to _sync_store_mapping so the INSERT uses the exact
        # same fields + address-dedupe guard.
        store_row = {"store_code": store_code,
                     "address": patch.get("address"),
                     "market": patch.get("market")}
        if store_row["address"] is None or store_row["market"] is None:
            live = (c.schema("storeops").table("stores").select("address,market")
                    .eq("org_id", org_id).eq("store_code", store_code).execute().data) or []
            if live:
                if store_row["address"] is None:
                    store_row["address"] = live[0].get("address")
                if store_row["market"] is None:
                    store_row["market"] = live[0].get("market")
        _sync_store_mapping(org_id, [store_row])
        # _sync_store_mapping inserts with store_mapping's own is_active default (true); apply the
        # explicitly-toggled value so deactivating a mapping-less store still lands inactive.
        if "is_active" in upd:
            (c.schema("commcalc").table("store_mapping").update({"is_active": upd["is_active"]})
             .eq("org_id", org_id).eq("store_code", store_code).execute())
    except Exception as e:
        print(f"WARN store_mapping upsert-sync failed: {e}")


def _register_store_entity(org_id, store_code, address, entity_id=None):
    """Resolve-or-register a store's stable `entity_id` and write its `code`/`address` aliases into
    storeops.store_alias (SSOT guard fix, blueprint Part 3d.2). Called on every store write so a store
    can no longer exist without an entity + alias set.

    Backend-only and PURELY ADDITIVE in Phase 1: nothing READS store_alias / entity_id on a money path
    yet (app.core.identity is wired into no reader), so this changes no payout or market-filtered
    dollar. Idempotent — an alias already present (compared on lower(trim(value)), the unique index)
    is never re-inserted. Best-effort: a failure here NEVER breaks the store write and NEVER touches
    money. Validation (blueprint 3d.3 / flag_store_resolver pri-2): an alias is written only against a
    REAL store entity — the entity_id is confirmed to belong to a live storeops.stores row first."""
    code = str(store_code or "").strip()
    if not code:
        return
    try:
        c = get_supabase()
        if not entity_id:
            rows = (c.schema("storeops").table("stores").select("entity_id")
                    .eq("org_id", org_id).eq("store_code", code).execute().data) or []
            entity_id = rows[0].get("entity_id") if rows else None
        if not entity_id:                 # no real entity (registry migration not yet run) → no-op
            return
        want = [("code", code)]
        addr = str(address or "").strip()
        if addr:
            want.append(("address", addr))
        existing = (c.schema("storeops").table("store_alias").select("alias_kind,alias_value")
                    .eq("org_id", org_id).execute().data) or []
        have = {(str(r.get("alias_kind") or "").lower(),
                 str(r.get("alias_value") or "").strip().lower()) for r in existing}
        new = []
        for kind, val in want:
            key = (kind, val.strip().lower())
            if key in have:
                continue
            new.append({"org_id": org_id, "alias_kind": kind, "alias_value": val,
                        "entity_id": entity_id, "source": "store_write", "confidence": "seeded"})
            have.add(key)
        if new:
            c.schema("storeops").table("store_alias").insert(new).execute()
        _identity.invalidate(org_id)
    except Exception as e:
        print(f"WARN store entity register failed: {e}")


@router.patch("/stores/{store_id}")
def update_store(store_id: int, updates: dict, org_id: str = ORG_ID,
                 authorization: str = Header(default="")):
    """Update a store (StoreOps Admin). org_id-scoped so a foreign (guessable BIGSERIAL) store_id
    is a no-op instead of a cross-tenant write — this previously took NO org filter at all."""
    require_not_individual_contributor(auth_str(authorization), org_id, "Editing a store")
    row = {k: updates[k] for k in STORE_FIELDS if k in updates}
    if not row:
        raise HTTPException(400, "no valid fields to update")
    if "market" in row:
        row["market"] = _canonicalize_market(row["market"], _collect_markets(org_id))
    _clean_store_timezone(row)
    r = sb().table("stores").update(row).eq("id", store_id).eq("org_id", org_id).execute()
    if not r.data:
        raise HTTPException(404, "store not found")
    if "timezone" in row:
        _STORE_TZ_CACHE.clear()   # zone change must take effect without a restart
    _sync_store_mapping_update(org_id, r.data[0].get("store_code"), row)
    _register_store_entity(org_id, r.data[0].get("store_code"), r.data[0].get("address"),  # SSOT
                           r.data[0].get("entity_id"))
    _cscope.invalidate_market_index(org_id)   # new store/market visible in the picker instantly
    return r.data[0]


# ── Store lease / landlord / insurance capture (mig 946, owner directive 2026-09-03) ─────────────
# Store-setup companion data: landlord + site contact, rent rails (payment links / ACH), current
# rent + escalation (% OR explicit schedule), rent-due window (house default = first week of the
# month via storeops.tenants.rent_due_default, per-store override), insurance + premium due, and
# append-only lease/COI document versions in the PRIVATE `store-docs` bucket (envelope-photo
# precedent: raw path in the row, on-demand signed URL, org-scoped lookup).
#
# SENSITIVE: ACH/banking details + lease documents are money-adjacent, so EVERY route here is
# gated whole by store_lease.can_see_lease (mig-434 posture: market manager and above by default,
# per-org allow-list storeops.tenants.lease_visible_roles, `store_lease_docs` grant, FAIL-CLOSED).
# GET /storeops/stores stays untouched — separate tables, so no employee-level endpoint can echo
# ACH or document paths. Pure logic + gate + storage helpers: app/modules/storeops/store_lease.py;
# proof backend/harness_store_lease.py.
from app.modules.storeops import store_lease as _lease

LEASE_FIELDS = (
    "landlord_name", "landlord_email", "landlord_phone",
    "site_contact_name", "site_contact_phone",
    "rent_payment_links", "ach_bank_name", "ach_routing_number", "ach_account_number", "ach_notes",
    "current_rent", "rent_effective_from", "escalation_pct", "rent_schedule", "rent_due",
    "lease_start", "lease_end",
    "insurance_company", "insurance_policy_number", "insurance_premium", "insurance_premium_due",
    "insurance_premium_frequency", "insurance_notes", "notes", "updated_by",
    # mig 966 (owner 2026-09-05): the lease's own notice requirement + the narrative fields the AI
    # reader fills as a draft. Typeable by hand here too — the reader is an aid, never the only way.
    "lease_notice_days", "notice_address", "lease_exit_clause", "lease_termination_liabilities",
    "coi_expires",
)
_LEASE_DATE_FIELDS = ("rent_effective_from", "lease_start", "lease_end", "insurance_premium_due",
                      "coi_expires")
_LEASE_NUM_FIELDS = ("current_rent", "escalation_pct", "insurance_premium")


def _require_lease_access(authorization, org_id):
    if not _lease.can_see_lease(authorization, org_id, client=get_supabase()):
        raise HTTPException(403, "Lease, landlord and insurance details are restricted to "
                                 "management roles (store_lease_docs permission).")


def _lease_store_exists(org_id, store_code):
    rows = (sb().table("stores").select("id").eq("org_id", org_id)
            .eq("store_code", store_code).limit(1).execute().data) or []
    if not rows:
        raise HTTPException(404, "store not found")


def _lease_doc_rows(org_id, store_code):
    """Version lists per kind, newest first. storage_path deliberately NOT echoed — downloads go
    through the gated, org-scoped signed-URL endpoint by document id."""
    try:
        rows = (sb().table("store_document")
                .select("id,doc_kind,file_name,content_type,size_bytes,uploaded_by,uploaded_at")
                .eq("org_id", org_id).eq("store_code", store_code)
                .order("uploaded_at", desc=True).execute().data) or []
    except Exception:
        rows = []          # pre-946 schema degrades to "no documents", never a 500
    out = {k: [] for k in _lease.DOC_KINDS}
    for r in rows:
        out.setdefault(str(r.get("doc_kind") or ""), []).append(r)
    return {k: out.get(k, []) for k in _lease.DOC_KINDS}


@router.get("/store-lease")
def get_store_lease(store_code: str = "", authorization: str = Header(default=""), org_id: str = ORG_ID):
    """One store's lease/landlord/rent/insurance record + document versions + the resolved rent-due
    rule and current-month rent. Gated whole (fail-closed 403) — see the section header."""
    _require_lease_access(authorization, org_id)
    store_code = (store_code or "").strip()
    if not store_code:
        raise HTTPException(400, "store_code required")
    _lease_store_exists(org_id, store_code)
    try:
        rows = (sb().table("store_lease").select("*")
                .eq("org_id", org_id).eq("store_code", store_code).limit(1).execute().data) or []
    except Exception:
        rows = []          # pre-946 schema degrades to an empty record
    lease = rows[0] if rows else {}
    _roles, tenant_due = _lease.tenant_lease_config(org_id, get_supabase())
    resolved_due = _lease.resolve_rent_due(lease.get("rent_due"), tenant_due)
    today = datetime.now(timezone.utc).date()
    lo, hi = _lease.rent_due_window(today.year, today.month, resolved_due)
    # mig 964-966 additions, all degrading to empty on a pre-964 schema:
    #  • `policies` — the master insurance policies COVERING this store (one policy can cover many,
    #    so it is never copied onto the store's own row).
    #  • `contacts` — the store's expiry-notification contacts (they cover BOTH this store's lease
    #    and its certificate of insurance).
    #  • `notice_days_resolved` — max(this lease's own requirement, the org floor).
    _types, notice_cfg = _tenant_doc_config(org_id)
    try:
        pol = list_insurance_policies(store_code=store_code, authorization=authorization, org_id=org_id)
        policies = pol.get("policies") or []
        coverage_types = pol.get("coverage_types") or []
    except Exception:
        policies, coverage_types = [], []
    return {
        "store_code": store_code,
        "lease": lease,
        "documents": _lease_doc_rows(org_id, store_code),
        "rent_due_default": tenant_due or dict(_lease.HOUSE_RENT_DUE),
        "rent_due_resolved": resolved_due,
        "rent_due_window": {"month": today.strftime("%Y-%m"), "start": lo, "end": hi},
        "current_month_rent": _lease.rent_for_month(
            today.year, today.month, lease.get("current_rent"), lease.get("rent_effective_from"),
            lease.get("escalation_pct"), lease.get("rent_schedule")),
        "policies": policies,
        "coverage_types": coverage_types,
        "contacts": _contacts_by_ref(org_id, "lease", [store_code]).get(store_code, []),
        "notice_days_resolved": _di.resolve_notice_days(
            lease.get("lease_notice_days"), notice_cfg, _di.SUBJECT_LEASE),
    }


@router.put("/store-lease")
def put_store_lease(body: dict, store_code: str = "", authorization: str = Header(default=""),
                    org_id: str = ORG_ID):
    """Upsert one store's lease/landlord/rent/insurance record (org_id, store_code unique). Fields
    outside LEASE_FIELDS are ignored; dates/numbers/rent_due/rent_schedule are validated up front
    (a garbage date raises inside the Supabase client as an uncaught 500, not a clean 400 — the
    documented platform gotcha)."""
    _require_lease_access(authorization, org_id)
    store_code = (store_code or "").strip()
    if not store_code:
        raise HTTPException(400, "store_code required")
    _lease_store_exists(org_id, store_code)
    row = {k: body[k] for k in LEASE_FIELDS if k in body}
    for k in _LEASE_DATE_FIELDS:
        if k in row and row[k] not in (None, ""):
            if _lease._parse_date(row[k]) is None:
                raise HTTPException(400, f"{k} must be a YYYY-MM-DD date")
            row[k] = str(row[k])[:10]
        elif k in row:
            row[k] = None
    for k in _LEASE_NUM_FIELDS:
        if k in row and row[k] not in (None, ""):
            try:
                row[k] = float(row[k])
            except (TypeError, ValueError):
                raise HTTPException(400, f"{k} must be a number")
        elif k in row:
            row[k] = None
    if "rent_due" in row:
        if row["rent_due"] in (None, "", {}):
            row["rent_due"] = None                       # per-store override cleared -> org default
        else:
            row["rent_due"] = _lease.normalize_rent_due(row["rent_due"])
            if row["rent_due"] is None:
                raise HTTPException(400, 'rent_due must be {"kind":"week"|"day","value":N} '
                                         "(week 1-5 or day 1-31)")
    if "lease_notice_days" in row:
        n = _di.coerce_int(row["lease_notice_days"])
        row["lease_notice_days"] = None if not n or n < 1 else min(n, _di.MAX_NOTICE_DAYS)
    if "rent_schedule" in row:
        row["rent_schedule"] = _lease.normalize_rent_schedule(row["rent_schedule"]) or None
    if "rent_payment_links" in row:
        links = row["rent_payment_links"]
        if isinstance(links, str):
            links = [x.strip() for x in links.replace("\r", "\n").split("\n")]
        row["rent_payment_links"] = [str(x).strip() for x in (links or []) if str(x or "").strip()] or None
    freq = row.get("insurance_premium_frequency")
    if "insurance_premium_frequency" in row:
        freq = str(freq or "annual").strip().lower()
        if freq not in _lease.PREMIUM_FREQUENCIES:
            raise HTTPException(400, f"insurance_premium_frequency must be one of {_lease.PREMIUM_FREQUENCIES}")
        row["insurance_premium_frequency"] = freq
    if not row:
        raise HTTPException(400, "no valid fields to save")
    row["org_id"] = org_id
    row["store_code"] = store_code
    row["updated_at"] = datetime.now(timezone.utc).isoformat()
    r = sb().table("store_lease").upsert(row, on_conflict="org_id,store_code").execute()
    return (r.data[0] if r.data else row)


@router.put("/store-lease/tenant-defaults")
def put_lease_tenant_defaults(body: dict, authorization: str = Header(default=""), org_id: str = ORG_ID):
    """The ONE per-org config write for this subsystem (RULE TWO — config, never code). Extended for
    migs 964/966 rather than forked into a second settings endpoint; send any subset:

      rent_due_default        {"kind":"week"|"day","value":N}   (owner 2026-09-03: 'by default the
                              rents are due in the 1st week of the month ... not hard coded')
      insurance_coverage_types [{key,label}, ...]  — the coverage vocabulary. The owner's BOP and
                              workers comp are two rows of THIS list; nothing in code branches on
                              any key, so a tenant with Garagekeepers cover just adds it.
      doc_expiry_notice_days  {"lease":N,"insurance":N} — the FLOOR for expiry notices (house 60).
                              A document demanding longer notice always wins over the floor.
    Same fail-closed gate as every other lease route."""
    upd = {}
    _require_lease_access(authorization, org_id)
    body = body or {}
    if "rent_due_default" in body:
        due = _lease.normalize_rent_due(body.get("rent_due_default"))
        if due is None:
            raise HTTPException(400, 'rent_due_default must be {"kind":"week"|"day","value":N}')
        upd["rent_due_default"] = due
    if "insurance_coverage_types" in body:
        types = [dict(t) for t in _di.normalize_coverage_types(body.get("insurance_coverage_types"))]
        if not types:
            raise HTTPException(400, "insurance_coverage_types must be a non-empty list of {key,label}")
        upd["insurance_coverage_types"] = types
    if "doc_expiry_notice_days" in body:
        raw = body.get("doc_expiry_notice_days")
        if not isinstance(raw, dict):
            raise HTTPException(400, 'doc_expiry_notice_days must be {"lease":N,"insurance":N}')
        upd["doc_expiry_notice_days"] = {
            "lease": _di.org_notice_floor(raw, _di.SUBJECT_LEASE),
            "insurance": _di.org_notice_floor(raw, _di.SUBJECT_POLICY)}
    if not upd:
        raise HTTPException(400, "nothing to update — send rent_due_default, "
                                 "insurance_coverage_types and/or doc_expiry_notice_days")
    try:
        sb().table("tenants").update(upd).eq("org_id", org_id).execute()
    except Exception:
        raise HTTPException(400, "Couldn't save — are migrations 946 and 964 applied?")
    return dict({"ok": True}, **upd)


class StoreLeaseDocIn(LaxModel):
    store_code: Any = None
    doc_kind: Any = None
    file_name: Any = None
    data: Any = None            # base64 data-url (application/pdf or png/jpg/webp)
    uploaded_by: Any = None


@router.post("/store-lease/doc")
def upload_store_lease_doc(body: StoreLeaseDocIn, authorization: str = Header(default=""),
                           org_id: str = ORG_ID):
    """Upload the current lease or insurance COI — APPENDS a new storeops.store_document version
    (prior versions are kept and stay downloadable). Storage faults surface as the ACTUAL error
    (502), never as a misleading 'no file provided' (the 2026-08-18 envelope-photo lesson)."""
    _require_lease_access(authorization, org_id)
    store_code = str(body.store_code or "").strip()
    doc_kind = str(body.doc_kind or "").strip().lower()
    if not store_code:
        raise HTTPException(400, "store_code required")
    if doc_kind not in _lease.DOC_KINDS:
        raise HTTPException(400, f"doc_kind must be one of {_lease.DOC_KINDS}")
    _lease_store_exists(org_id, store_code)
    try:
        path, size, ctype = _lease.upload_store_doc(org_id, store_code, doc_kind,
                                                    body.file_name, body.data,
                                                    client=get_supabase())
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception as e:
        raise HTTPException(502, "The document couldn't be saved to storage — please try again. "
                                 f"If it keeps failing, contact support (storage error: {str(e)[:160]}).")
    row = {"org_id": org_id, "store_code": store_code, "doc_kind": doc_kind,
           "storage_path": path, "file_name": str(body.file_name or "")[:200] or None,
           "content_type": ctype, "size_bytes": size,
           # §CORE-79: the SERVER's answer first; the claim is passed only to be ignored
           "uploaded_by": _acting.audited_actor(claimed=body.uploaded_by)}
    r = sb().table("store_document").insert(row).execute()
    saved = (r.data[0] if r.data else row)
    saved.pop("storage_path", None)         # path never echoed — downloads go by id via doc-url
    return {"ok": True, "document": saved}


@router.get("/store-lease/doc-url")
def store_lease_doc_url(doc_id: str = "", authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Sign ONE stored lease/COI document on demand -> {url, file_name}. Org-scoped DB lookup by
    document id (a caller can never sign an arbitrary storage path) + the management gate. The
    frontend calls this with auth headers, then opens the returned 1-hour signed URL."""
    _require_lease_access(authorization, org_id)
    if not doc_id:
        raise HTTPException(400, "doc_id required")
    rows = (sb().table("store_document").select("storage_path,file_name,content_type")
            .eq("org_id", org_id).eq("id", doc_id).limit(1).execute().data) or []
    if not rows:
        raise HTTPException(404, "document not found")
    url = _lease.signed_doc_url(rows[0].get("storage_path"), client=get_supabase())
    if not url:
        raise HTTPException(502, "The document could not be signed — try again.")
    return {"url": url, "file_name": rows[0].get("file_name"),
            "content_type": rows[0].get("content_type")}


@router.get("/store-lease/doc-view")
def store_lease_doc_view(doc_id: str = "", authorization: str = Header(default=""), org_id: str = ORG_ID):
    """302 twin of doc-url (the closing /envelope-view export-link pattern) — same gate + the same
    org-scoped id lookup. Under enforced login a bare <a> can't carry the auth header, so pages use
    doc-url; this exists for exports/open-app parity."""
    from fastapi.responses import RedirectResponse
    _require_lease_access(authorization, org_id)
    if not doc_id:
        raise HTTPException(400, "doc_id required")
    rows = (sb().table("store_document").select("storage_path")
            .eq("org_id", org_id).eq("id", doc_id).limit(1).execute().data) or []
    if not rows:
        raise HTTPException(404, "document not found")
    url = _lease.signed_doc_url(rows[0].get("storage_path"), client=get_supabase())
    if not url:
        raise HTTPException(502, "The document could not be signed — try again.")
    return RedirectResponse(url, status_code=302)



# ── Insurance POLICIES (one policy, many stores) + AI document reading + expiry notices ───────────
# (migs 964-967, owner directive 2026-09-05): "there should be a link to upload the insurance policy
# and assign that policy to multiple stores as one insurance policy can cover multiple stores, the
# uploaded policy should then be interpreted by the system using ai and the fields filled ... Please
# to upload the certificate of insurance of respective stores. Similarly for the lease ... All with
# the help of ai tools ... a notification when a coi is expir[ing] or th[e] lease is getting over at
# least 60 days in advance or as per lease requirement."
#
# WHAT IS EXTENDED RATHER THAN REBUILT (CLAUDE.md build gate):
#   • storeops.store_document — the SAME append-only table + private `store-docs` bucket + signed
#     URL-by-id download path (mig 946). A master policy document is one more row on it, with
#     policy_id set and store_code NULL. No second documents table, no second download path.
#   • store_lease.can_see_lease — the SAME fail-closed management gate on every route below.
#   • store_lease.rent_for_month / normalize_rent_schedule / normalize_rent_due — an ACCEPTED rent
#     schedule is written in exactly the shape those helpers already read (§14 read contract).
#   • storeops.alert_log (mig 433) — the SAME dedupe the lateness alerts use.
#   • storeops.tenants — the SAME per-org config table (coverage vocabulary, notice floor).
#
# MONEY SAFETY: account/liabilities_due.py books rent and insurance premiums from store_lease. An AI
# extraction NEVER writes there. It lands in storeops.document_extraction as a draft with per-field
# provenance, and doc_intel.apply_plan is the only door to a live column — refusing ACH targets
# outright and money-guarded fields unless a human ticks the money confirmation. Proof:
# backend/harness_doc_intel.py.
from app.modules.storeops import doc_intel as _di
from app.modules.core import tenant_identity   # noqa: E402 — one home for the tenant's name (§POS-02)

POLICY_FIELDS = ("policy_number", "insurer", "coverage_type", "coverage_start", "coverage_end",
                 "premium", "premium_frequency", "premium_due", "inclusions_summary", "extra_items",
                 "notice_days", "notes", "is_active", "updated_by")
_POLICY_DATE_FIELDS = ("coverage_start", "coverage_end", "premium_due")
_CONTACT_FIELDS = ("name", "email", "phone", "role", "notify_expiry", "notice_days", "notes", "updated_by")
_CONTACT_SUBJECTS = ("lease", "insurance_policy")


_DOC_EXPIRY_CRON_ARMED = [False]


def _maybe_register_doc_expiry_cron():
    """Arm the daily expiry sweep (mig 967) the first time anyone touches this subsystem.

    The four existing self-scheduling crons (migs 922/940/950/956) register from a main.py boot hook.
    main.py is a SHARED file being edited concurrently by another agent in this same worktree, so
    this build does NOT touch it; instead the first policy/expiry request of the process arms the
    job, once, and it then runs on pg_cron's schedule forever. The one-line boot hook remains the
    better home and is called out in the handoff — but the sweep is not left waiting on it. Never
    raises, never blocks a request more than the one RPC, and is a no-op after the first call."""
    if _DOC_EXPIRY_CRON_ARMED[0]:
        return
    _DOC_EXPIRY_CRON_ARMED[0] = True        # set FIRST: a failing RPC must not retry on every request
    try:
        _ensure_doc_expiry_alert_cron()
    except Exception:
        pass


def _tenant_doc_config(org_id, client=None):
    """(coverage_types, notice_floor_cfg) from storeops.tenants — ADAPTIVE like tenant_lease_config:
    a pre-964 database, a missing tenant row, or any read failure resolve to the house coverage
    vocabulary + the house 60-day floor. A config fault can never remove the owner's floor."""
    try:
        rows = ((client or sb()).table("tenants")
                .select("insurance_coverage_types,doc_expiry_notice_days")
                .eq("org_id", org_id).limit(1).execute().data) or []
    except Exception:
        rows = []
    r = rows[0] if rows else {}
    return (_di.normalize_coverage_types(r.get("insurance_coverage_types")),
            r.get("doc_expiry_notice_days") if isinstance(r.get("doc_expiry_notice_days"), dict) else None)


def _policy_doc_rows(org_id, policy_ids):
    """Document versions per policy, newest first. storage_path never echoed (mig 946 rule) —
    downloads go through the existing gated /store-lease/doc-url by document id."""
    out = {}
    if not policy_ids:
        return out
    try:
        rows = (sb().table("store_document")
                .select("id,policy_id,doc_kind,file_name,content_type,size_bytes,uploaded_by,uploaded_at")
                .eq("org_id", org_id).in_("policy_id", list(policy_ids))
                .order("uploaded_at", desc=True).execute().data) or []
    except Exception:
        rows = []          # pre-964 schema degrades to "no documents", never a 500
    for r in rows:
        out.setdefault(str(r.get("policy_id")), []).append(r)
    return out


def _policy_store_map(org_id, policy_ids=None):
    """{policy_id: [store_code, ...]} — the multi-store assignment."""
    out = {}
    try:
        q = sb().table("insurance_policy_store").select("policy_id,store_code").eq("org_id", org_id)
        if policy_ids:
            q = q.in_("policy_id", list(policy_ids))
        rows = q.execute().data or []
    except Exception:
        rows = []
    for r in rows:
        out.setdefault(str(r.get("policy_id")), []).append(str(r.get("store_code")))
    for k in out:
        out[k].sort()
    return out


def _validate_policy_body(body, coverage_types):
    """Whitelist + validate a policy payload. A garbage date raises INSIDE the Supabase client as an
    uncaught 500 rather than a clean 400 (the documented platform gotcha), so every date/number is
    checked here first — same posture as put_store_lease."""
    row = {k: body[k] for k in POLICY_FIELDS if k in body}
    for k in _POLICY_DATE_FIELDS:
        if k in row and row[k] not in (None, ""):
            if _lease._parse_date(row[k]) is None:
                raise HTTPException(400, f"{k} must be a YYYY-MM-DD date")
            row[k] = str(row[k])[:10]
        elif k in row:
            row[k] = None
    if "premium" in row:
        if row["premium"] in (None, ""):
            row["premium"] = None
        else:
            try:
                row["premium"] = float(row["premium"])
            except (TypeError, ValueError):
                raise HTTPException(400, "premium must be a number")
    if "notice_days" in row:
        n = _di.coerce_int(row["notice_days"])
        row["notice_days"] = None if not n or n < 1 else min(n, _di.MAX_NOTICE_DAYS)
    if "coverage_type" in row and row["coverage_type"] not in (None, ""):
        # RULE TWO: validated against the ORG'S OWN vocabulary, never a code enum. An unknown value
        # is a 400 that names the configured list rather than a silent re-bucket.
        key = _di.normalize_coverage_type(row["coverage_type"], coverage_types)
        if not key:
            raise HTTPException(400, "coverage_type must be one of this company's configured types: "
                                     + ", ".join(t["key"] for t in coverage_types))
        row["coverage_type"] = key
    if "extra_items" in row and not isinstance(row["extra_items"], list):
        row["extra_items"] = None
    if "is_active" in row:
        row["is_active"] = bool(row["is_active"])
    return row


@router.get("/insurance-policies")
def list_insurance_policies(store_code: str = "", authorization: str = Header(default=""),
                            org_id: str = ORG_ID):
    """Every insurance policy for the org — each with the STORES it covers, its document versions,
    its resolved expiry-notice window and its notification contacts. `store_code` filters to the
    policies covering one store. Gated whole (fail-closed 403), org-scoped on every read."""
    _require_lease_access(authorization, org_id)
    _maybe_register_doc_expiry_cron()
    coverage_types, notice_cfg = _tenant_doc_config(org_id)
    try:
        rows = (sb().table("insurance_policy").select("*").eq("org_id", org_id)
                .order("coverage_end", desc=True).limit(1000).execute().data) or []
    except Exception:
        rows = []          # pre-964 schema degrades to an empty list, never a 500
    ids = [str(r.get("id")) for r in rows if r.get("id")]
    stores_by_policy = _policy_store_map(org_id, ids)
    docs_by_policy = _policy_doc_rows(org_id, ids)
    contacts_by_ref = _contacts_by_ref(org_id, "insurance_policy", ids)
    out = []
    for r in rows:
        pid = str(r.get("id"))
        codes = stores_by_policy.get(pid, [])
        if store_code and store_code not in codes:
            continue
        out.append(dict(r, store_codes=codes, documents=docs_by_policy.get(pid, []),
                        contacts=contacts_by_ref.get(pid, []),
                        notice_days_resolved=_di.resolve_notice_days(
                            r.get("notice_days"), notice_cfg, _di.SUBJECT_POLICY)))
    return {"policies": out, "coverage_types": list(coverage_types),
            "notice_days_default": {
                "lease": _di.org_notice_floor(notice_cfg, _di.SUBJECT_LEASE),
                "insurance": _di.org_notice_floor(notice_cfg, _di.SUBJECT_POLICY)}}


@router.post("/insurance-policies")
def create_insurance_policy(body: dict, authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Create one policy. Store assignment is a separate call (PUT /insurance-policies/stores) so a
    policy can be created straight from an upload and assigned once its stores are known."""
    _require_lease_access(authorization, org_id)
    coverage_types, _ = _tenant_doc_config(org_id)
    row = _validate_policy_body(body or {}, coverage_types)
    row["org_id"] = org_id
    r = sb().table("insurance_policy").insert(row).execute()
    return (r.data[0] if r.data else row)


@router.put("/insurance-policies")
def update_insurance_policy(body: dict, policy_id: str = "", authorization: str = Header(default=""),
                            org_id: str = ORG_ID):
    """Update one policy (org-scoped by id — a caller can never reach another tenant's row)."""
    _require_lease_access(authorization, org_id)
    if not policy_id:
        raise HTTPException(400, "policy_id required")
    coverage_types, _ = _tenant_doc_config(org_id)
    row = _validate_policy_body(body or {}, coverage_types)
    if not row:
        raise HTTPException(400, "no valid fields to save")
    row["updated_at"] = datetime.now(timezone.utc).isoformat()
    r = (sb().table("insurance_policy").update(row)
         .eq("org_id", org_id).eq("id", policy_id).execute())
    if not r.data:
        raise HTTPException(404, "policy not found")
    return r.data[0]


@router.delete("/insurance-policies")
def delete_insurance_policy(policy_id: str = "", authorization: str = Header(default=""),
                            org_id: str = ORG_ID):
    """Remove a policy and its store assignments (ON DELETE CASCADE). The uploaded DOCUMENT rows
    survive with policy_id NULLed (ON DELETE SET NULL) so an audit trail is never destroyed by a
    tidy-up; the files stay in the private bucket."""
    _require_lease_access(authorization, org_id)
    if not policy_id:
        raise HTTPException(400, "policy_id required")
    r = sb().table("insurance_policy").delete().eq("org_id", org_id).eq("id", policy_id).execute()
    if not r.data:
        raise HTTPException(404, "policy not found")
    return {"ok": True, "deleted": policy_id}


@router.put("/insurance-policies/stores")
def set_insurance_policy_stores(body: dict, policy_id: str = "", authorization: str = Header(default=""),
                                org_id: str = ORG_ID):
    """THE OWNER'S ASK: "assign that policy to multiple stores as one insurance policy can cover
    multiple stores." Replaces the whole assignment set for one policy with `store_codes`. Every
    code is checked against storeops.stores for THIS org first, so a policy can never be attached to
    another tenant's store or a typo."""
    _require_lease_access(authorization, org_id)
    if not policy_id:
        raise HTTPException(400, "policy_id required")
    rows = (sb().table("insurance_policy").select("id").eq("org_id", org_id)
            .eq("id", policy_id).limit(1).execute().data) or []
    if not rows:
        raise HTTPException(404, "policy not found")
    raw = (body or {}).get("store_codes")
    codes, seen = [], set()
    for c in (raw if isinstance(raw, (list, tuple)) else []):
        s = str(c or "").strip()
        if s and s not in seen:
            seen.add(s)
            codes.append(s)
    for s in codes:
        _lease_store_exists(org_id, s)
    sb().table("insurance_policy_store").delete().eq("org_id", org_id).eq("policy_id", policy_id).execute()
    if codes:
        who = str((body or {}).get("updated_by") or "")[:120] or None
        sb().table("insurance_policy_store").insert(
            [{"org_id": org_id, "policy_id": policy_id, "store_code": s, "created_by": who}
             for s in codes]).execute()
    return {"ok": True, "policy_id": policy_id, "store_codes": codes}


class PolicyDocIn(LaxModel):
    policy_id: Any = None
    file_name: Any = None
    data: Any = None            # base64 data-url (application/pdf or png/jpg/webp)
    uploaded_by: Any = None


@router.post("/insurance-policies/doc")
def upload_insurance_policy_doc(body: PolicyDocIn, authorization: str = Header(default=""),
                                org_id: str = ORG_ID):
    """Upload the MASTER policy document — the owner's "link to upload the insurance policy".
    APPENDS a storeops.store_document version (policy_id set, store_code NULL) using the SAME
    private bucket, the same size/type caps and the same signed-URL-by-id download path as the
    per-store lease/COI uploads. Storage faults surface as the ACTUAL error (502), never as a
    misleading 'no file provided' (the 2026-08-18 envelope-photo lesson)."""
    _require_lease_access(authorization, org_id)
    policy_id = str(body.policy_id or "").strip()
    if not policy_id:
        raise HTTPException(400, "policy_id required")
    rows = (sb().table("insurance_policy").select("id").eq("org_id", org_id)
            .eq("id", policy_id).limit(1).execute().data) or []
    if not rows:
        raise HTTPException(404, "policy not found")
    try:
        path, size, ctype = _lease.upload_store_doc(org_id, f"policy/{policy_id}",
                                                    _lease.POLICY_DOC_KIND, body.file_name,
                                                    body.data, client=get_supabase())
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception as e:
        raise HTTPException(502, "The document couldn't be saved to storage — please try again. "
                                 f"If it keeps failing, contact support (storage error: {str(e)[:160]}).")
    row = {"org_id": org_id, "policy_id": policy_id, "doc_kind": _lease.POLICY_DOC_KIND,
           "storage_path": path, "file_name": str(body.file_name or "")[:200] or None,
           "content_type": ctype, "size_bytes": size,
           # §CORE-79: the SERVER's answer first; the claim is passed only to be ignored
           "uploaded_by": _acting.audited_actor(claimed=body.uploaded_by)}
    r = sb().table("store_document").insert(row).execute()
    saved = (r.data[0] if r.data else row)
    saved.pop("storage_path", None)         # path never echoed — downloads go by id via doc-url
    return {"ok": True, "document": saved}


# ══════════════════════════════════════════════════════════════════════════════════════════════════
# AI document reading — DRAFT ONLY (mig 965). See doc_intel.py for the money rule this enforces.
# ══════════════════════════════════════════════════════════════════════════════════════════════════
def _document_row(org_id, document_id):
    rows = (sb().table("store_document")
            .select("id,doc_kind,store_code,policy_id,storage_path,file_name,content_type")
            .eq("org_id", org_id).eq("id", document_id).limit(1).execute().data) or []
    if not rows:
        raise HTTPException(404, "document not found")
    return rows[0]


def _persist_extraction(org_id, doc, created_by, result):
    """Persist ONE draft row. Org-scoped. The ONLY writer of storeops.document_extraction, shared by
    the real extraction below and by the guard's soft refusals (no key / AI switched off), so the two
    cannot drift into different-looking answers for the same user-visible situation."""
    row = {"org_id": org_id, "document_id": doc.get("id"),
           "subject_kind": str(doc.get("doc_kind") or ""),
           "subject_ref": str(doc.get("store_code") or doc.get("policy_id") or ""),
           "status": result.get("status") or "failed",
           "model": result.get("model"), "fields": result.get("fields") or [],
           "clauses": result.get("clauses") or [], "extra_items": result.get("extra_items") or [],
           "contacts": result.get("contacts") or [], "error": result.get("error"),
           "created_by": str(created_by or "")[:120] or None}
    try:
        r = sb().table("document_extraction").insert(row).execute()
        return (r.data[0] if r.data else row)
    except Exception:
        return row      # pre-965 schema: still hand the draft back rather than 500


def _extract_and_store(org_id, doc, created_by):
    """Download -> read -> persist ONE draft. SYNCHRONOUS and slow (it calls the model): only ever
    invoked through run_in_threadpool — see doc_intel_ai's header, SEV-1 2026-07-30.

    Returns (saved_row, meta) where meta carries the tokens/model/error the AI guard's audit row
    needs (mig 972/983). Tokens ONLY — mig 718's `core.token_rates` is the single $/MTok source."""
    subject_kind = str(doc.get("doc_kind") or "")
    coverage_types, _ = _tenant_doc_config(org_id)
    raw = _lease.download_store_doc(doc.get("storage_path"), client=get_supabase())
    if not raw:
        result = {"status": "failed", "model": "none", "fields": [], "clauses": [],
                  "extra_items": [], "contacts": [], "usage": {},
                  "error": "The stored file couldn't be opened — re-upload it and try again."}
    else:
        from app.modules.storeops import doc_intel_ai as _dia
        result = _dia.extract_document(raw, doc.get("content_type"), subject_kind, coverage_types)
    meta = {"usage": result.get("usage") or {}, "model": result.get("model"),
            "error": result.get("error") if result.get("status") == "failed" else None}
    return _persist_extraction(org_id, doc, created_by, result), meta


# The shared AI guard's purpose for this call site (registry row in `control_box.AI_PURPOSES`,
# ceiling seeded by mig 983). Its authorizing predicate is the LEASE gate, not super-admin.
AI_LEASE_PURPOSE = "lease_extraction"
# Refusals the user should see as a clean empty draft rather than an error — the pre-guard behaviour
# for "no AI key configured", extended to "this tenant switched AI off". Everything else (not
# authorized, rate limited, budget exhausted) is a 403 with the reason.
_SOFT_AI_DENIALS = ("no_key", "disabled")


@router.post("/document-extract")
async def post_document_extract(body: dict, authorization: str = Header(default=""),
                                org_id: str = ORG_ID):
    """Read an uploaded lease / policy / COI with AI and save the result as a REVIEWABLE DRAFT.

    THE AI GUARD (migs 972 + 983) — one door, not a private one. This call was management-gated but
    otherwise unbounded: no rate limit, no budget, no per-call audit. It now runs through the SAME
    `core/control_box.ai_guard_decision` the super-admin control box uses, on purpose
    `lease_extraction`, whose authorizing predicate is `store_lease.can_see_lease` — the same gate
    enforced below, restated inside the ONE decision function so it is provable. Adopting the guard
    NARROWS nothing here and WIDENS nothing there: the predicate differs, and every other protection
    (bounded subject, rate limit, daily call + token budget, an audit row for every attempt
    including refusals, org-scoped) applies exactly as it does to the control box.

    The subject handed to the guard is this org's OWN document id, re-validated against the row
    resolved by the org-scoped lookup above it — never free text, never another tenant's document.

    EVENT-LOOP SAFETY (SEV-1 2026-07-30): the whole synchronous body — the storage download and the
    Anthropic call — hops to a worker thread via run_in_threadpool. This must never become a direct
    call from this `async def`: the sync HTTP request would run ON the uvicorn event loop and stall
    every other endpoint, including /health, for as long as it takes.

    Nothing here changes a booked number: the draft is quarantined in storeops.document_extraction
    until a human accepts it through /document-extraction/accept."""
    _require_lease_access(authorization, org_id)          # fail-closed 403, unchanged
    document_id = str((body or {}).get("document_id") or "").strip()
    if not document_id:
        raise HTTPException(400, "document_id required")
    doc = _document_row(org_id, document_id)              # org-scoped: another tenant's id 404s here
    requested_by = (body or {}).get("requested_by")

    client = get_supabase()          # the `core` schema is selected inside ai_gate
    caller = dict(_ai_gate.resolve_caller(client, authorization, org_id) or {})
    # `_require_lease_access` did not raise, so this caller holds the lease capability. The guard's
    # predicate reads the FLAG — the gate itself is still the one definition, computed above.
    caller["can_see_lease"] = True
    # Lower-cased so the guard's identifier grammar accepts a UUID whatever case the driver
    # hands back; it is compared against ITSELF (the row we just resolved), never re-queried.
    subject = str(doc.get("id") or "").strip().lower()
    # OFF THE LOOP (see ai_gate.decide_async): two PostgREST reads inside a coroutine stall the
    # single event loop for every other request on the process.
    decision, _cfg = await _ai_gate.decide_async(client, org_id=org_id, purpose=AI_LEASE_PURPOSE, caller=caller,
                                     subject=subject, known_keys=[subject])
    if not _cbx.decision_allows(decision):
        _ai_gate.audit(client, _cbx.ai_audit_row(org_id, caller, subject, decision,
                                                 purpose=AI_LEASE_PURPOSE), label="doc-intel")
        if decision.get("code") in _SOFT_AI_DENIALS:
            # PRESERVED: "no key configured" has always been a clean empty draft, never an error.
            saved = await run_in_threadpool(
                _persist_extraction, org_id, doc, requested_by,
                _dia_mod().not_extracted_draft(
                    "%s The document is saved — enter the fields by hand."
                    % (decision.get("reason") or "Automatic reading is unavailable.")))
            return {"ok": True, "extraction": saved}
        raise HTTPException(403, decision.get("reason") or "Refused.")

    saved, meta = await run_in_threadpool(_extract_and_store, org_id, doc, requested_by)
    # Every attempt is audited, allowed or not — tokens only; `ai_audit_row` redacts the error text.
    _ai_gate.audit(client, _cbx.ai_audit_row(org_id, caller, decision["subject_key"], decision,
                                             usage=meta.get("usage"), model=meta.get("model"),
                                             error=meta.get("error"), purpose=AI_LEASE_PURPOSE),
                   label="doc-intel")
    return {"ok": True, "extraction": saved}


def _dia_mod():
    """Lazy import of the extraction module (keeps this router's import graph unchanged)."""
    from app.modules.storeops import doc_intel_ai as _dia
    return _dia


@router.get("/document-extraction")
def get_document_extraction(document_id: str = "", subject_kind: str = "", subject_ref: str = "",
                            authorization: str = Header(default=""), org_id: str = ORG_ID):
    """The CURRENT (newest) draft for one document, or for one subject. Every value carries its own
    confidence and the verbatim source snippet + page, so a reviewer can verify without reopening
    the file."""
    _require_lease_access(authorization, org_id)
    try:
        q = sb().table("document_extraction").select("*").eq("org_id", org_id)
        if document_id:
            q = q.eq("document_id", document_id)
        elif subject_kind and subject_ref:
            q = q.eq("subject_kind", subject_kind).eq("subject_ref", subject_ref)
        else:
            raise HTTPException(400, "document_id, or subject_kind + subject_ref, required")
        rows = q.order("created_at", desc=True).limit(1).execute().data or []
    except HTTPException:
        raise
    except Exception:
        rows = []          # pre-965 schema degrades to "nothing read yet"
    return {"extraction": (rows[0] if rows else None)}


@router.post("/document-extraction/accept")
def accept_document_extraction(body: dict, authorization: str = Header(default=""), org_id: str = ORG_ID):
    """THE ONLY DOOR from an AI draft to a live record.

    Body: {extraction_id, accept:[field keys], confirm_money:bool, accept_clauses:bool,
           accept_contacts:[contact indexes], reviewed_by}

    doc_intel.apply_plan decides what may land: it refuses unknown keys, keys absent from this
    extraction, fields with no column, ACH/identity columns (ALWAYS — no flag overrides that), and
    every money-guarded field unless `confirm_money` is true. Refusals come back so the UI can say
    exactly why. account/liabilities_due.py therefore only ever books dollars a human accepted."""
    _require_lease_access(authorization, org_id)
    ex_id = str((body or {}).get("extraction_id") or "").strip()
    if not ex_id:
        raise HTTPException(400, "extraction_id required")
    rows = (sb().table("document_extraction").select("*")
            .eq("org_id", org_id).eq("id", ex_id).limit(1).execute().data) or []
    if not rows:
        raise HTTPException(404, "extraction not found")
    ex = rows[0]
    kind = str(ex.get("subject_kind") or "")
    ref = str(ex.get("subject_ref") or "")
    who = str((body or {}).get("reviewed_by") or "")[:120] or None
    confirm_money = bool((body or {}).get("confirm_money"))
    plan = _di.apply_plan(kind, ex.get("fields") or [], (body or {}).get("accept") or [], confirm_money)

    patch_lease = dict(plan["patch"].get("store_lease") or {})
    patch_policy = dict(plan["patch"].get("insurance_policy") or {})
    # Belt and braces: re-run the two JSONB shapes through the SHIPPED mig-946 normalizers, so what
    # lands is byte-identical to what store_lease.rent_for_month / resolve_rent_due already read.
    if "rent_schedule" in patch_lease:
        patch_lease["rent_schedule"] = _lease.normalize_rent_schedule(patch_lease["rent_schedule"]) or None
    if "rent_due" in patch_lease:
        patch_lease["rent_due"] = _lease.normalize_rent_due(patch_lease["rent_due"])

    if bool((body or {}).get("accept_clauses")) and kind == _di.SUBJECT_LEASE and (ex.get("clauses") or []):
        patch_lease["lease_critical_clauses"] = ex.get("clauses")

    if patch_lease:
        if not ref:
            raise HTTPException(400, "this extraction has no store to save against")
        _lease_store_exists(org_id, ref)
        patch_lease.update({"org_id": org_id, "store_code": ref, "updated_by": who,
                            "updated_at": datetime.now(timezone.utc).isoformat()})
        sb().table("store_lease").upsert(patch_lease, on_conflict="org_id,store_code").execute()
    if patch_policy:
        patch_policy["updated_at"] = datetime.now(timezone.utc).isoformat()
        patch_policy["updated_by"] = who
        sb().table("insurance_policy").update(patch_policy).eq("org_id", org_id).eq("id", ref).execute()

    # Contacts the reader found — saved only for the ones a human ticked, and only ever as NEW
    # notification contacts (they never overwrite the landlord/site contact on the lease row).
    want_contacts = [int(i) for i in ((body or {}).get("accept_contacts") or [])
                     if str(i).lstrip("-").isdigit()]
    saved_contacts = 0
    if want_contacts:
        c_kind = "insurance_policy" if kind == _di.SUBJECT_POLICY else "lease"
        src = ex.get("contacts") or []
        new = [{"org_id": org_id, "subject_kind": c_kind, "subject_ref": ref,
                "name": src[i].get("name"), "email": src[i].get("email"),
                "phone": src[i].get("phone"), "role": src[i].get("role"), "updated_by": who}
               for i in want_contacts if 0 <= i < len(src)]
        if new:
            try:
                sb().table("document_contact").insert(new).execute()
                saved_contacts = len(new)
            except Exception:
                saved_contacts = 0

    stamp = datetime.now(timezone.utc).isoformat()
    applied = [dict(a, accepted_by=who, accepted_at=stamp, money_confirmed=confirm_money)
               for a in plan["applied"]]
    status = ("accepted" if plan["applied"] and not plan["refused"]
              else "partially_accepted" if plan["applied"] else ex.get("status") or "draft")
    try:
        sb().table("document_extraction").update(
            {"applied": (ex.get("applied") or []) + applied, "status": status,
             "reviewed_by": who, "reviewed_at": stamp}).eq("org_id", org_id).eq("id", ex_id).execute()
    except Exception:
        pass
    return {"ok": True, "applied": applied, "refused": plan["refused"],
            "contacts_saved": saved_contacts, "status": status}


# ══════════════════════════════════════════════════════════════════════════════════════════════════
# Notification contacts (mig 966) — MULTIPLE per lease/store or per policy
# ══════════════════════════════════════════════════════════════════════════════════════════════════
def _contacts_by_ref(org_id, subject_kind, refs):
    out = {}
    if not refs:
        return out
    try:
        rows = (sb().table("document_contact").select("*").eq("org_id", org_id)
                .eq("subject_kind", subject_kind).in_("subject_ref", [str(r) for r in refs])
                .limit(2000).execute().data) or []
    except Exception:
        rows = []          # pre-966 schema degrades to "no contacts"
    for r in rows:
        out.setdefault(str(r.get("subject_ref")), []).append(r)
    return out


@router.get("/document-contacts")
def get_document_contacts(subject_kind: str = "", subject_ref: str = "",
                          authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Expiry-notification contacts for one lease (subject_kind 'lease', subject_ref = store_code —
    these people are notified about that store's LEASE and its CERTIFICATE) or one policy
    (subject_kind 'insurance_policy', subject_ref = policy id)."""
    _require_lease_access(authorization, org_id)
    if subject_kind not in _CONTACT_SUBJECTS or not subject_ref:
        raise HTTPException(400, f"subject_kind must be one of {_CONTACT_SUBJECTS}, with subject_ref")
    return {"contacts": _contacts_by_ref(org_id, subject_kind, [subject_ref]).get(subject_ref, [])}


@router.put("/document-contacts")
def put_document_contacts(body: dict, authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Replace the contact list for one subject: {subject_kind, subject_ref, contacts:[{...}]}.
    A contact with no email is stored but can never be mailed (doc_intel.expiry_alerts skips it) —
    the attention feed flags a subject whose only contacts are unmailable."""
    _require_lease_access(authorization, org_id)
    kind = str((body or {}).get("subject_kind") or "").strip()
    ref = str((body or {}).get("subject_ref") or "").strip()
    if kind not in _CONTACT_SUBJECTS or not ref:
        raise HTTPException(400, f"subject_kind must be one of {_CONTACT_SUBJECTS}, with subject_ref")
    rows = []
    for c in ((body or {}).get("contacts") or []):
        if not isinstance(c, dict):
            continue
        row = {k: c[k] for k in _CONTACT_FIELDS if k in c}
        if not any(str(row.get(k) or "").strip() for k in ("name", "email", "phone")):
            continue
        if "notice_days" in row:
            n = _di.coerce_int(row["notice_days"])
            row["notice_days"] = None if not n or n < 1 else min(n, _di.MAX_NOTICE_DAYS)
        if "notify_expiry" in row:
            row["notify_expiry"] = bool(row["notify_expiry"])
        row.update({"org_id": org_id, "subject_kind": kind, "subject_ref": ref})
        rows.append(row)
    sb().table("document_contact").delete().eq("org_id", org_id) \
        .eq("subject_kind", kind).eq("subject_ref", ref).execute()
    if rows:
        sb().table("document_contact").insert(rows).execute()
    return {"ok": True, "contacts": _contacts_by_ref(org_id, kind, [ref]).get(ref, [])}


# ══════════════════════════════════════════════════════════════════════════════════════════════════
# Expiry notices (migs 966/967) — "at least 60 days in advance or as per lease requirement"
# ══════════════════════════════════════════════════════════════════════════════════════════════════
def _expiry_subjects(org_id, client=None):
    """Every thing that can expire, with its own notice requirement and its contacts.

    THREE kinds, all org-scoped:
      lease          — store_lease.lease_end,   own requirement store_lease.lease_notice_days
      insurance_coi  — store_lease.coi_expires, the store's certificate
      insurance_policy — insurance_policy.coverage_end, own requirement insurance_policy.notice_days
    A store's contacts (subject_kind 'lease', subject_ref = store_code) cover BOTH that store's lease
    and its certificate — a COI has no separate address book, and asking a tenant to enter the same
    people twice would guarantee one of the two lists rots. ACH columns are never selected."""
    c = client or sb()
    try:
        leases = (c.table("store_lease")
                  .select("store_code,lease_end,lease_notice_days,coi_expires")
                  .eq("org_id", org_id).limit(5000).execute().data) or []
    except Exception:
        leases = []
    try:
        policies = (c.table("insurance_policy")
                    .select("id,policy_number,insurer,coverage_type,coverage_end,notice_days,is_active")
                    .eq("org_id", org_id).limit(2000).execute().data) or []
    except Exception:
        policies = []
    store_contacts = _contacts_by_ref(org_id, "lease", [r.get("store_code") for r in leases])
    policy_contacts = _contacts_by_ref(org_id, "insurance_policy", [r.get("id") for r in policies])
    subjects = []
    for r in leases:
        code = str(r.get("store_code") or "")
        cts = store_contacts.get(code, [])
        if r.get("lease_end"):
            subjects.append({"kind": _di.SUBJECT_LEASE, "ref": code, "label": f"Store {code} lease",
                             "expires_on": r.get("lease_end"),
                             "own_notice_days": r.get("lease_notice_days"), "contacts": cts})
        if r.get("coi_expires"):
            subjects.append({"kind": _di.SUBJECT_COI, "ref": code, "label": f"Store {code} certificate of insurance",
                             "expires_on": r.get("coi_expires"), "own_notice_days": None, "contacts": cts})
    for p in policies:
        if p.get("is_active") is False or not p.get("coverage_end"):
            continue
        pid = str(p.get("id"))
        name = str(p.get("policy_number") or p.get("insurer") or "policy")
        subjects.append({"kind": _di.SUBJECT_POLICY, "ref": pid,
                         "label": f"Insurance policy {name}", "expires_on": p.get("coverage_end"),
                         "own_notice_days": p.get("notice_days"),
                         "contacts": policy_contacts.get(pid, [])})
    return subjects


EXPIRY_SCOPES = ("doc_expiry_lease", "doc_expiry_insurance")


def _expiry_already_sent(client, org_id, keys, recipients_by_key=None):
    """Which dedupe keys have already been CARRIED BY EMAIL to the people who would be told.

    This used to be a second implementation of "already sent", counting any row for the key however
    it was written. It now dereferences the one home (`storeops/alert_log.py`), so a milestone whose
    email failed for one contact is still owed to that contact — the same per-channel, per-recipient
    rule every other alert follows since migration 1051.
    """
    if not keys:
        return set()
    carried = _alert_log.sent_pairs(client, org_id, EXPIRY_SCOPES, ref_keys=list(keys))
    out = set()
    for k in keys:
        want = {str(a or "").strip().lower()
                for a in ((recipients_by_key or {}).get(k) or []) if str(a or "").strip()}
        got = {a for (rk, ch, a) in carried if rk == str(k) and ch == "email"}
        # No recipient list to compare against (a caller only asking "has this gone at all") keeps
        # the old question; with one, the milestone is done only when EVERY contact had it.
        if (want and want <= got) or (not want and got):
            out.add(str(k))
    return out


def _due_expiry_alerts(org_id, client=None, today=None):
    """The alerts due for one org right now (pure math in doc_intel; this only fetches)."""
    c = client or sb()
    subjects = _expiry_subjects(org_id, c)
    if not subjects:
        return []
    _types, notice_cfg = _tenant_doc_config(org_id, c)
    day = today or datetime.now(timezone.utc).date().isoformat()
    candidates = _di.expiry_alerts(day, subjects, notice_cfg)
    sent = _expiry_already_sent(
        c, org_id, [a["dedupe_key"] for a in candidates],
        {a["dedupe_key"]: [r.get("email") for r in (a.get("recipients") or [])] for a in candidates})
    return [a for a in candidates if a["dedupe_key"] not in sent]


@router.get("/doc-expiry")
def get_doc_expiry(authorization: str = Header(default=""), org_id: str = ORG_ID):
    """What is expiring, and what would be notified today. Read-only — sends nothing. Every row
    shows the resolved notice window so it is obvious WHY a document is (or is not) in the list."""
    _require_lease_access(authorization, org_id)
    _maybe_register_doc_expiry_cron()
    client = sb()
    subjects = _expiry_subjects(org_id, client)
    _types, notice_cfg = _tenant_doc_config(org_id, client)
    today = datetime.now(timezone.utc).date()
    upcoming = []
    for s in subjects:
        exp = _di.coerce_date(s.get("expires_on"))
        if not exp:
            continue
        days = (_date.fromisoformat(exp) - today).days
        resolved = _di.resolve_notice_days(s.get("own_notice_days"), notice_cfg, s["kind"])
        mailable = [c for c in (s.get("contacts") or [])
                    if c.get("email") and c.get("notify_expiry") is not False]
        upcoming.append({"kind": s["kind"], "ref": s["ref"], "label": s["label"],
                         "expires_on": exp, "days_out": days, "notice_days": resolved,
                         "in_window": days <= resolved, "contacts": len(mailable)})
    upcoming.sort(key=lambda r: r["days_out"])
    return {"today": today.isoformat(), "upcoming": upcoming,
            "due_now": _due_expiry_alerts(org_id, client, today.isoformat())}


async def _run_doc_expiry(org_id_filter=None, dry_run=False):
    """The expiry sweep: walk every tenant, send each due milestone once, log it. NEVER raises."""
    from app.modules.notify.channels import email_resend
    from app.modules.notify import digest_delivery as _delivery
    client = sb()
    try:
        tenants = (client.table("tenants").select("org_id").execute().data) or []
    except Exception:
        tenants = []
    if org_id_filter:
        tenants = [t for t in tenants if str(t.get("org_id")) == str(org_id_filter)]
    email_ok = email_resend.is_configured()
    results = []
    for t in tenants:
        oid = t.get("org_id")
        if not oid:
            continue
        try:
            due = _due_expiry_alerts(oid, client)
        except Exception:
            due = []
        sent = 0
        planned = []
        for a in due:
            subject, html = _di.alert_email(a)
            planned.append({"label": a["label"], "expires_on": a["expires_on"],
                            "days_out": a["days_out"], "milestone": a["milestone"],
                            "to": [r["email"] for r in a["recipients"]], "subject": subject})
            if dry_run or not email_ok:
                continue
            # Delivered and recorded PER CONTACT through the one home. The pre-1051 code sent in
            # its own loop and wrote one row naming everybody as soon as ONE address worked, so a
            # contact whose address bounced was counted as told and never retried.
            carried = _alert_log.sent_pairs(client, oid, EXPIRY_SCOPES,
                                            ref_keys=[a["dedupe_key"]])
            ok = False
            for r in a["recipients"]:
                row = await _delivery.deliver_recipient(
                    client, oid, a["alert_scope"], addresses={"email": r["email"]},
                    items=[{"ref_key": a["dedupe_key"]}], carried=carried,
                    channels_ok={"email": email_ok, "whatsapp": False},
                    build=lambda _n, _i, _s=subject, _h=html: {"subject": _s, "html": _h},
                    to_name=r.get("name"), wa_filename="doc-expiry.txt",
                    detail={"kind": a["subject_kind"], "expires_on": a["expires_on"],
                            "milestone": a["milestone"]})
                if row.get("delivered"):
                    ok = True
            if ok:
                sent += 1
        results.append({"org_id": oid, "due": len(due), "sent": sent,
                        "email_configured": email_ok, "planned": planned if dry_run else None})
    return {"ran": len(results), "dry_run": dry_run, "results": results}


def _ensure_doc_expiry_alert_cron():
    """Self-register the GLOBAL doc-expiry pg_cron job (mig 967) so no one runs SQL by hand — the
    mig 922/940/950 pattern, called from the main.py boot hook. Reads the backend's own API URL +
    notify secret from settings and calls the idempotent RPC as service_role, re-embedding the
    CURRENT secret on every deploy (survives rotations, self-heals a lost job).

    NON-FATAL by design: a missing secret, the RPC not present (mig 967 not applied yet), or pg_cron
    not installed just means auto-scheduling is skipped — boot still succeeds and the manual
    "Send due notices now" button still works."""
    try:
        url = (getattr(settings, "API_PUBLIC_URL", "") or "").strip()
        secret = (getattr(settings, "NOTIFY_RUN_SECRET", "") or "").strip()
        if not url or not secret:
            return "skipped: API_PUBLIC_URL or NOTIFY_RUN_SECRET not set"
        # .schema("storeops"): mig 967 defines storeops.ensure_doc_expiry_alert_cron; the shared
        # client defaults to `public`, where it does not exist (see the note in commcalc
        # _ensure_data_sources_cron). Lease/COI expiry alerts never scheduled because of this.
        res = sb().schema("storeops").rpc(
            "ensure_doc_expiry_alert_cron", {"p_url": url, "p_secret": secret}).execute()
        return res.data if isinstance(res.data, str) else (res.data or None)
    except Exception as e:
        print(f"WARN _ensure_doc_expiry_alert_cron skipped: {e}")
        return None


@router.post("/doc-expiry/run-due")
async def doc_expiry_run_due(x_notify_secret: str = Header(default="")):
    """pg_cron entrypoint (daily, mig 967). Secret-gated — NEVER an unauthenticated trigger. Reuses
    NOTIFY_RUN_SECRET so no new env var is needed."""
    if not verify_notify_secret(x_notify_secret):
        raise HTTPException(403, "forbidden")
    return await _run_doc_expiry(dry_run=False)


@router.post("/doc-expiry/run-now")
async def doc_expiry_run_now(send: bool = False, authorization: str = Header(default=""),
                             org_id: str = ORG_ID):
    """Manual trigger for THIS tenant. Defaults to a DRY RUN (returns exactly who WOULD be emailed
    and about what, sending nothing) — pass ?send=true to actually send. Dedupe is always honored,
    so a real send can't duplicate the scheduled run. Also (re)registers the pg_cron job, so a
    tenant that opens this page is never left with an unscheduled sweep."""
    _require_lease_access(authorization, org_id)
    _ensure_doc_expiry_alert_cron()
    return await _run_doc_expiry(org_id_filter=org_id, dry_run=(not send))


# ── Shift swaps (storeops.shift_swap_requests) ────────────────────────────────
def _emp_name_map(org_id: str = ORG_ID):
    return {str(e["employee_id"]): e.get("name")
            for e in (sb().table("employees").select("employee_id,name").eq("org_id", org_id).execute().data or [])
            if e.get("employee_id")}


# ── Recurring shift templates: save a week as a per-employee template, apply to any week ─────
@router.get("/shift-templates")
def get_shift_templates(authorization: str = Header(default=""), org_id: str = ORG_ID):
    rows = sb().table("shift_templates").select("*").eq("org_id", org_id).order("weekday").execute().data or []
    # The RECURRING schedule is the same fact as the week (§14w) — a template nobody may read the
    # shifts of must not be readable either. No date window: a template has no date of its own, so
    # the span resolves on today's window (schedule_emp_ids' default).
    return gate_person_rows(rows, authorization, org_id, people_fields=("employee_id",),
                            store_fields=("store_code",))


class WeekStartIn(LaxModel):
    week_start: str = ""


@router.post("/shift-templates/save-week")
def save_week_as_template(body: WeekStartIn, org_id: str = ORG_ID,
                          authorization: str = Header(default="")):
    """Save a week's shifts as the recurring template (replaces existing templates for those employees)."""
    require_not_individual_contributor(auth_str(authorization), org_id, "Saving a week as the shift template")
    week_start = (body.week_start or "").strip()
    if not week_start:
        raise HTTPException(400, "week_start required")
    we = (datetime.fromisoformat(week_start).date() + timedelta(days=6)).isoformat()
    shifts = (sb().table("shifts").select("*").eq("org_id", org_id).eq("is_deleted", False)
              .gte("shift_date", week_start).lte("shift_date", we).execute().data) or []
    if not shifts:
        raise HTTPException(400, "No shifts in that week to save as a template.")
    # 2026-07-27 money fix: canonicalize each shift's employee_id to the business id BEFORE it's
    # captured into the template, so a leftover numeric-id shift (pre-fix, or pre-migration-415
    # backfill) never propagates the bug forward every time the template is later applied. Builds a
    # NEW list of shallow copies rather than mutating the fetched rows in place — this function only
    # ever READS storeops.shifts here (never writes it back), so the source rows must stay untouched;
    # a live PostgREST response is a fresh dict per call anyway, but copying keeps that explicit
    # rather than relying on it (same discipline as update_shift's own "before" snapshot copy).
    _save_tmpl_employees = sb().table("employees").select("id,employee_id").eq("org_id", org_id).execute().data or []
    canon_shifts = []
    for s in shifts:
        s = dict(s)
        raw = s.get("employee_id")
        if raw not in (None, ""):
            s["employee_id"] = _canonical_shift_employee_id(org_id, raw, employees=_save_tmpl_employees)
        canon_shifts.append(s)
    shifts = canon_shifts
    emp_ids = list({str(s.get("employee_id")) for s in shifts if s.get("employee_id")})
    for eid in emp_ids:
        # org_id-scoped: employee_id here isn't guaranteed globally unique (numeric-vs-business-id
        # ambiguity noted below), so an unscoped delete could wipe another tenant's template.
        sb().table("shift_templates").delete().eq("employee_id", eid).eq("org_id", org_id).execute()
    by_key = {}
    for s in shifts:
        try:
            wd = datetime.fromisoformat(str(s.get("shift_date"))).date().weekday()  # Mon=0
        except Exception:
            continue
        eid = str(s.get("employee_id")) if s.get("employee_id") else None
        _stamp_store_code(org_id, s)    # canonical at capture — the template keys on this code
        by_key[(eid, wd, s.get("store_code"))] = {
            "org_id": org_id,
            "employee_id": eid, "employee_name": s.get("employee_name"), "store_code": s.get("store_code"),
            "weekday": wd, "start_time": s.get("start_time"), "end_time": s.get("end_time"),
            "scheduled_hours": s.get("scheduled_hours") or 0}
    rows = list(by_key.values())
    for i in range(0, len(rows), 500):
        sb().table("shift_templates").upsert(rows[i:i + 500], on_conflict="org_id,employee_id,weekday,store_code").execute()
    return {"saved": len(rows), "employees": len(emp_ids)}


@router.post("/shift-templates/apply")
def apply_templates(body: WeekStartIn, org_id: str = ORG_ID,
                    authorization: str = Header(default="")):
    """Create shifts for a week from the saved templates (dedup-safe; skips time-off-blocked days)."""
    require_not_individual_contributor(auth_str(authorization), org_id, "Applying the shift templates")
    week_start = (body.week_start or "").strip()
    if not week_start:
        raise HTTPException(400, "week_start required")
    ws = datetime.fromisoformat(week_start).date()
    we = (ws + timedelta(days=6)).isoformat()
    templates = sb().table("shift_templates").select("*").eq("org_id", org_id).execute().data or []
    if not templates:
        raise HTTPException(400, "No templates saved yet — save a week first.")
    existing = (sb().table("shifts").select("employee_name,shift_date,start_time,store_code")
                .eq("org_id", org_id).eq("is_deleted", False).gte("shift_date", week_start).lte("shift_date", we).execute().data) or []
    seen = {(e.get("employee_name"), str(e.get("shift_date")), e.get("start_time"), e.get("store_code")) for e in existing}
    added = skipped_off = 0
    # 2026-07-27 money fix: canonicalize once for the whole batch (not re-fetched per template row).
    _apply_tmpl_employees = sb().table("employees").select("id,employee_id").eq("org_id", org_id).execute().data or []
    for t in templates:
        target = (ws + timedelta(days=int(t.get("weekday") or 0))).isoformat()
        if (t.get("employee_name"), target, t.get("start_time"), t.get("store_code")) in seen:
            continue
        eid = t.get("employee_id")
        if eid not in (None, ""):
            # Guards against a STALE template saved before this fix (or before migration 415's
            # backfill) still carrying a numeric id — applying it must never create a new
            # numeric-id shift either.
            eid = _canonical_shift_employee_id(org_id, eid, employees=_apply_tmpl_employees)
        if eid:
            # Gate-1 REDO N1 fix — same reasoning as create_shift above: check BOTH id forms so a
            # numeric-keyed admin Time Off row (still possible until that page's own write is fixed)
            # is never silently missed just because `eid` here is now correctly canonicalized.
            lookup_ids, _ = _emp_id_variants(org_id, eid)
            conflict = (sb().table("time_off_requests").select("id").eq("org_id", org_id)
                        .in_("employee_id", list(lookup_ids))
                        .eq("status", "approved").lte("start_date", target).gte("end_date", target).limit(1).execute().data)
            if conflict:
                skipped_off += 1
                continue
        try:
            _stamp_store_code(org_id, t)   # a template saved before the capture rule is fixed here
            sb().table("shifts").insert({
                "org_id": org_id,
                "employee_id": eid, "employee_name": t.get("employee_name"), "store_code": t.get("store_code"),
                "shift_date": target, "start_time": t.get("start_time"), "end_time": t.get("end_time"),
                "scheduled_hours": t.get("scheduled_hours") or 0, "status": "scheduled"}).execute()
            added += 1
        except Exception:
            pass
    return {"added": added, "skipped_timeoff": skipped_off, "templates": len(templates)}


@router.get("/shift-swaps")
def get_shift_swaps(status: str = None, authorization: str = Header(default=""), org_id: str = ORG_ID):
    """List swap requests, enriched with employee names + shift details for display."""
    q = sb().table("shift_swap_requests").select("*").eq("org_id", org_id)
    if status:
        q = q.eq("status", status)
    reqs = q.order("created_at", desc=True).execute().data or []
    since, until = _emp_ids_window_from_rows(reqs, "created_at")
    # A swap names two people's shifts (§14w): the caller must be allowed to read one of them.
    reqs = gate_person_rows(reqs, authorization, org_id,
                            people_fields=("requester_id", "target_id"), since=since, until=until)
    names = _emp_name_map(org_id)
    ids = [r["shift_id"] for r in reqs if r.get("shift_id")] + \
          [r["target_shift_id"] for r in reqs if r.get("target_shift_id")]
    shifts = {}
    if ids:
        sh = sb().table("shifts").select(
            "id,employee_name,store_code,shift_date,start_time,end_time").eq("org_id", org_id).in_("id", ids).execute().data or []
        shifts = {s["id"]: s for s in sh}
    for r in reqs:
        r["requester_name"] = names.get(str(r.get("requester_id")), r.get("requester_id"))
        r["target_name"] = names.get(str(r.get("target_id"))) if r.get("target_id") else None
        r["shift"] = shifts.get(r.get("shift_id"))
        r["target_shift"] = shifts.get(r.get("target_shift_id"))
    return reqs


@router.post("/shift-swaps")
def create_shift_swap(req: dict, authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Create a swap request. Body: requester_id, target_id?, shift_id?, target_shift_id?, notes?"""
    if not req.get("requester_id"):
        raise HTTPException(400, "requester_id required")
    # Whose swap (reported 2026-11-01) — the same one answer as time off. A manager may raise a swap
    # for someone on their own team; nobody may raise one in a stranger's name.
    require_person_write(authorization, org_id, req.get("requester_id"), "Raising a shift swap")
    row = {k: req.get(k) for k in ("requester_id", "target_id", "shift_id", "target_shift_id", "notes")}
    row["status"] = "pending"
    row["org_id"] = org_id
    r = sb().table("shift_swap_requests").insert(row).execute()
    return r.data[0] if r.data else row


def _apply_swap(swap, org_id: str = ORG_ID, who=None):
    """On approval, reassign the shift(s). If both shifts present it's a true swap;
    otherwise the single shift is handed to the target employee.

    Gate-1 N3 (2026-07-27): a swap approval REWRITES shifts.employee_id — exactly the kind of manual
    hours/assignment fix the Payroll Change Log exists for. Logs each reassigned shift's before/after
    employee (best-effort, never blocks the swap itself). `who` = the approver's identity dict (or
    None if unresolved) for attribution."""
    names = _emp_name_map(org_id)
    tgt, reqr = swap.get("target_id"), swap.get("requester_id")
    if swap.get("shift_id") and tgt:
        before = dict((sb().table("shifts").select("*").eq("id", swap["shift_id"])
                       .eq("org_id", org_id).limit(1).execute().data or [{}])[0])
        sb().table("shifts").update({"employee_id": tgt, "employee_name": names.get(str(tgt))}) \
            .eq("id", swap["shift_id"]).eq("org_id", org_id).execute()
        try:
            _log_payroll_change(org_id, field="employee_id", entry_point="shift_swap",
                                 employee_id=tgt, employee_name=names.get(str(tgt)),
                                 store_code=before.get("store_code"), work_date=before.get("shift_date"),
                                 before=before.get("employee_name") or before.get("employee_id"),
                                 after=names.get(str(tgt)) or tgt, source_table="shifts",
                                 source_id=swap["shift_id"], who=who, reason="shift swap approved")
        except Exception:
            pass
    if swap.get("target_shift_id") and reqr:
        before2 = dict((sb().table("shifts").select("*").eq("id", swap["target_shift_id"])
                        .eq("org_id", org_id).limit(1).execute().data or [{}])[0])
        sb().table("shifts").update({"employee_id": reqr, "employee_name": names.get(str(reqr))}) \
            .eq("id", swap["target_shift_id"]).eq("org_id", org_id).execute()
        try:
            _log_payroll_change(org_id, field="employee_id", entry_point="shift_swap",
                                 employee_id=reqr, employee_name=names.get(str(reqr)),
                                 store_code=before2.get("store_code"), work_date=before2.get("shift_date"),
                                 before=before2.get("employee_name") or before2.get("employee_id"),
                                 after=names.get(str(reqr)) or reqr, source_table="shifts",
                                 source_id=swap["target_shift_id"], who=who, reason="shift swap approved")
        except Exception:
            pass


@router.patch("/shift-swaps/{swap_id}")
def update_shift_swap(swap_id: int, updates: dict, authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Approve/deny/cancel a swap. Approving reassigns the shift(s).

    Answering a swap is the MANAGER's act — it moves another person's shift — so it dereferences
    `require_person_write(manager_only=True)` against the requester the stored row names. Before the
    security pass on §CORE-33 (2026-11-04) `authorization` was read only to stamp the log, so the
    approval itself was unchecked while `rep_surface` offered the path."""
    status = updates.get("status")
    if status not in ("approved", "denied", "pending", "cancelled"):
        raise HTTPException(400, "invalid status")
    cur = sb().table("shift_swap_requests").select("*").eq("org_id", org_id).eq("id", swap_id).limit(1).execute().data or []
    if not cur:
        raise HTTPException(404, "swap not found")
    require_person_write(authorization, org_id, cur[0].get("requester_id"),
                         "Answering a shift swap", manager_only=True)
    if status == "approved":
        _apply_swap(cur[0], org_id, who=_who_for_log(authorization, org_id))
    r = sb().table("shift_swap_requests").update({"status": status}).eq("id", swap_id).eq("org_id", org_id).execute()
    return r.data[0] if r.data else {"id": swap_id, "status": status}


# ═══════════════════════════════════════════════════════════════════════════════
# TIME CLOCK — clock-in/out, face recognition, manual hours, payroll settings (Part B / mig 045)
# ═══════════════════════════════════════════════════════════════════════════════
TIMECLOCK_BUCKET = "timeclock-selfies"


def _ensure_selfie_bucket():
    client = get_supabase()
    try:
        client.storage.get_bucket(TIMECLOCK_BUCKET)
    except Exception:
        try:
            client.storage.create_bucket(TIMECLOCK_BUCKET)   # private by default
        except Exception:
            pass
    return client


def _upload_selfie(org_id, employee_id, data_url):
    """Decode a 'data:image/jpeg;base64,...' selfie and store it; return the storage path (or None)."""
    if not data_url or "," not in str(data_url):
        return None
    try:
        header, b64 = data_url.split(",", 1)
        raw = base64.b64decode(b64)
        ext = "png" if "png" in header else "jpg"
        ts = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S%f")
        path = f"{org_id}/{employee_id}/{ts}.{ext}"
        _ensure_selfie_bucket().storage.from_(TIMECLOCK_BUCKET).upload(
            path, raw, {"content-type": f"image/{'png' if ext == 'png' else 'jpeg'}", "upsert": "true"})
        return path
    except Exception as e:
        print(f"WARN selfie upload failed: {e}")
        return None


def _signed_selfie(path):
    if not path:
        return None
    try:
        res = get_supabase().storage.from_(TIMECLOCK_BUCKET).create_signed_url(path, 3600)
        if isinstance(res, dict):
            return res.get("signedURL") or res.get("signedUrl") or res.get("signed_url")
        return res
    except Exception:
        return None


def _emp_name(org_id, employee_id):
    r = sb().table("employees").select("name,home_store").eq("org_id", org_id).eq("employee_id", employee_id).limit(1).execute().data or []
    return (r[0].get("name") if r else None), (r[0].get("home_store") if r else None)


def _fmt_time(iso, org_id=None):
    # Display in the BUSINESS timezone (not the server's) so the kiosk time matches the reports and
    # doesn't drift with wherever Railway happens to run. org_id (optional) resolves the TENANT's
    # own timezone if one is set (mig 085); omitted callers keep the house-wide default.
    try:
        tz = _biz_tz_for(org_id) if org_id else _BIZ_TZ
        return datetime.fromisoformat(str(iso).replace("Z", "+00:00")).astimezone(tz).strftime("%I:%M %p").lstrip("0")
    except Exception:
        return iso


def _norm_store(x):
    return str(x or "").strip().upper()


def _scheduled_clock_stores(org_id, employee_id, work_date_local):
    """WHICH STORES IS THIS PERSON SCHEDULED AT ON `work_date_local` — the one home (§STOREOPS-23).

    Returns a set of normalized (UPPER) store codes, or **None when the schedule could not be read**
    — a distinction `_allowed_clock_stores` never needed (it folds the schedule into a wider set and
    an unknown schedule only ever made that set smaller) and `clock_in_policy` cannot do without: a
    tenant on `scheduled_only` holds a tap that no shift covers, so a failed read must mean *we could
    not ask*, never *you are not scheduled*. An EMPTY set is a real answer: nothing is scheduled.

    ID RECONCILIATION: the schedule stores shifts.employee_id as the employees NUMERIC row id
    (employees.id, e.g. '42' — see the schedule page's `emp.id.toString()`), while clock-in
    identifies the caller by their BUSINESS id (app_users.employee_id = employees.employee_id,
    e.g. 'E039'). Those never match, so a rep scheduled at a non-home store could not clock in
    there (only their home store). We therefore match a shift by EITHER id — plus the employee
    name as a last-resort fallback — so a scheduled store is honored regardless of which id the
    shift was written with."""
    # Build the set of identifiers a shift for THIS employee might carry (business id + numeric id).
    ids = {str(employee_id)}
    emp_name = None
    try:
        er = (sb().table("employees").select("id,name").eq("org_id", org_id)
              .eq("employee_id", employee_id).limit(1).execute().data) or []
        if er:
            if er[0].get("id") is not None:
                ids.add(str(er[0]["id"]))
            emp_name = er[0].get("name")
    except Exception:
        pass
    try:
        # Match the scheduled shift by the employee's id(s) WITHOUT an org filter. shifts.employee_id is
        # the globally-unique employees.id (the schedule grid writes emp.id) or the business id, so a
        # legacy/house/NULL-org shift row would otherwise be silently dropped once multi-tenant enforcement
        # binds the rep's REAL tenant — blocking clock-in at a scheduled store (the bug). Matching the
        # rep's own id(s) + today's date IS the isolation. (Name fallback stays org-scoped — name is weak.)
        matched = ((sb().table("shifts").select("store_code")
                    .eq("shift_date", work_date_local).eq("is_deleted", False)
                    .in_("employee_id", list(ids)).execute().data) or [])
        if emp_name:  # last-resort fallback: a shift written with a mismatched/blank id but our name
            matched += ((sb().table("shifts").select("store_code")
                         .eq("org_id", org_id).eq("shift_date", work_date_local)
                         .eq("is_deleted", False).eq("employee_name", emp_name).execute().data) or [])
    except Exception:
        return None
    return {_norm_store(s["store_code"]) for s in matched if s.get("store_code")}


def _allowed_clock_stores(org_id, employee_id, home_store, work_date_local):
    """The stores this employee's kiosk may OFFER today: their home store + any store they're
    SCHEDULED at today + any store they float to (app_users.store_codes[]). Returns a set of
    normalized (UPPER) store codes.

    THIS IS A PICKER SET, NOT AN AUTHORIZATION. Whether a tap here opens a punch is
    `clock_in_policy.decide`'s answer (§STOREOPS-23) — reading this set as the answer is what made
    "you have a home store" mean "you need no schedule", so an unscheduled tap at one's own store
    asked nobody for four months. The SCHEDULE half is `_scheduled_clock_stores`, dereferenced here
    rather than queried again, so the gate and this picker cannot disagree about what is scheduled."""
    codes = set()
    if home_store:
        codes.add(_norm_store(home_store))
    codes |= (_scheduled_clock_stores(org_id, employee_id, work_date_local) or set())
    try:
        au = (sb().table("app_users").select("store_codes").eq("org_id", org_id)
              .eq("employee_id", employee_id).limit(1).execute().data) or []
        for c in ((au[0].get("store_codes") if au else None) or []):
            if c:
                codes.add(_norm_store(c))
    except Exception:
        pass
    return codes


def _require_member(authorization, org_id=ORG_ID):
    """Resolve the signed-in caller and confirm they are a MEMBER of the tenant this request acts on.
    Returns their app_users row ({org_id, email, role, employee_id}); 401 if not signed in, 403 if the
    login has no membership here, 409 if the login belongs to several tenants and named none.

    WHY THIS EXISTS (2026-08-21). The Unified Approvals router (mig 867) and the Chat router (mig 868)
    both mount a router-wide `Depends(_require_member)` whose body does
    `from app.modules.storeops.router import _require_member` — and this name had never been defined
    here. A router dependency runs on EVERY request before the endpoint body, and the import lives
    INSIDE the function, so nothing failed at boot: each request instead raised ImportError, which is
    not an HTTPException, so it fell through to main.HardeningMiddleware and came back as the masked
    "A system error occurred. Reference: <id>" 500. Every Approvals and Chat call answered that way,
    for every caller including the owner. Defining the shared gate HERE (rather than a private copy in
    each module) is what both call sites already assumed, and keeps the two from drifting.

    Membership is read through `caller_app_user_http`, the platform's canonical resolver, so this gate
    inherits its posture exactly: the row is looked up for the tenant the middleware VALIDATED (never
    whichever membership happened to come back first), a platform SUPER-ADMIN passes on any org they
    are administering, and an ambiguous multi-tenant login is asked to choose instead of being guessed
    at. `_require_manager` below is this same shape plus a role test — deliberately identical, since a
    manager is a member first.

    FAILS CLOSED: no token or no membership row is a refusal, never a pass-through."""
    from app.modules.core.router import _uid_from_token  # local import avoids a circular import
    uid = _uid_from_token(authorization)
    if not uid:
        raise HTTPException(401, "Sign in to continue.")
    from app.core.tenant_middleware import caller_app_user_http
    u = caller_app_user_http(uid, "org_id,email,role,employee_id")
    if not u:
        raise HTTPException(403, "That login isn't recognized for the company you are working in.")
    return u


def _require_manager(authorization, org_id=ORG_ID):
    """Resolve the signed-in caller and confirm they're a manager (not a plain rep) so they can
    authorize a clock-in override. Resolves the manager's OWN tenant from their token (auth_id is
    globally unique), so a manager in ANY tenant — not just the house org — can approve; the returned
    row carries org_id, which the caller uses for the employee lookup + punch. 401/403 otherwise."""
    from app.modules.core.router import _uid_from_token
    uid = _uid_from_token(authorization)
    if not uid:
        raise HTTPException(401, "A manager must sign in to approve this override.")
    from app.core.tenant_middleware import caller_app_user_http
    u = caller_app_user_http(uid, "org_id,email,role,employee_id")
    if not u:
        raise HTTPException(403, "That login isn't recognized for the company you are working in.")
    org_id = (u.get("org_id") or "").strip() or org_id
    role = (u.get("role") or "").lower()
    MGR_ROLES = {"admin", "market_manager", "store_manager", "district_manager",
                 "regional_manager", "director", "executive"}
    if role in MGR_ROLES:
        return u
    try:  # otherwise allow any role whose scope isn't 'self' (a configured custom manager role)
        rr = (sb().table("roles").select("permissions").eq("org_id", org_id)
              .eq("name", u.get("role")).limit(1).execute().data) or []
        scope = ((rr[0].get("permissions") if rr else {}) or {}).get("scope")
        if scope and scope != "self":
            return u
    except Exception:
        pass
    raise HTTPException(403, "That login isn't a manager — ask a manager to approve.")


def _caller_employee_id(authorization: str, org_id: str = ORG_ID) -> str:
    """Resolve the signed-in caller's employee_id from their Supabase JWT (the kiosk/portal sends
    `Authorization: Bearer <token>`). Self-service time-clock punches are LOCKED to this id so an
    employee can only ever clock THEMSELVES — picking a name from a list no longer grants a punch
    (closes the buddy-punching hole). 401 if not signed in; 403 if the login isn't linked to an
    employee record."""
    from app.modules.core.router import _uid_from_token  # local import avoids a circular import
    uid = _uid_from_token(authorization)
    if not uid:
        raise HTTPException(401, "Sign in to use the time clock.")
    rows = (sb().table("app_users").select("employee_id").eq("org_id", org_id).eq("auth_id", uid).limit(1).execute().data) or []
    eid = ((rows[0].get("employee_id") if rows else "") or "").strip()
    if not eid:
        raise HTTPException(403, "Your login isn't linked to an employee record. "
                                 "Ask an admin to set your Employee ID in Roles & Access.")
    return eid


_FACE_OFF_MSG = ("Face recognition is turned off for your account — use the photo-only clock-in "
                 "button. (An admin can turn it back on under Time Clock \u2192 \u2699 Face Recognition.)")


def _face_gate(org_id, employee_id):
    """{enabled, reason} for ONE employee — the single place the kiosk config, the enroll endpoint and
    the descriptor read all get the same answer (owner directive 2026-08-09, migration 420). See
    face_recognition.py for the precedence rules and why the tenant flag is a MASTER switch rather
    than migration 418's per-field override."""
    client = sb()
    tenant_cfg, available = _face.get_tenant_face_config(org_id, client)
    row = _face.get_employee_face_row(org_id, employee_id, client) if employee_id else {}
    return _face.resolve_employee_face(tenant_cfg, row, available)


def _face_flags(gate):
    """The two keys every face endpoint echoes back, so the kiosk always knows WHY it's off."""
    return {"face_recognition_enabled": gate["enabled"], "face_recognition_reason": gate["reason"]}


def _caller_identity(authorization: str):
    """Resolve the caller's OWN (org_id, employee_id) from their Supabase JWT ALONE — no org filter.
    auth_id is globally unique, so it maps to exactly ONE app_users row, in whatever tenant that user
    belongs to. That tenant is authoritative for self-service time-clock, so a punch always lands in
    the employee's OWN tenant regardless of any org_id query param (the kiosk sends none). This is
    what lets one person hold a separate login per tenant with fully isolated clock-in/out.

    Fixes the cross-tenant clock-in breakage: the old path pinned the lookup to the house org
    (org_id default = ...0001), so an employee moved to another tenant (their app_users.org_id
    re-pointed) matched nothing here and got a 403 'login isn't linked to an employee record'.
    401 if not signed in; 403 if the login isn't linked to an employee record."""
    from app.modules.core.router import _uid_from_token  # local import avoids a circular import
    uid = _uid_from_token(authorization)
    if not uid:
        raise HTTPException(401, "Sign in to use the time clock.")
    from app.core.tenant_middleware import caller_app_user_http
    row = caller_app_user_http(uid, "org_id,employee_id") or {}
    org = (row.get("org_id") or "").strip() or ORG_ID
    eid = ((row.get("employee_id") or "")).strip()
    if not eid:
        raise HTTPException(403, "Your login isn't linked to an employee record. "
                                 "Ask an admin to set your Employee ID in Roles & Access.")
    return org, eid


def _clock_in_policy_for_org(org_id):
    """WHICH QUESTION THIS TENANT WANTS ASKED in front of a punch (§STOREOPS-23) — a declared row,
    `storeops.tenants.clock_in_schedule_policy` (migration 1181), resolved through the ONE home.

    DEPLOY-ORDER SAFETY, and it is the point rather than a courtesy (the posture
    `_pending_clockin_present` takes for 915): both hosts auto-deploy from `main` while a migration
    waits for the owner to apply it, so between the merge and the SQL this code is live against a
    database WITHOUT that column. A failed read resolves to the house default, which is the gate
    this endpoint already applied — byte-identical, never a refusal nobody declared."""
    try:
        rows = (sb().table("tenants").select("clock_in_schedule_policy")
                .eq("org_id", org_id).limit(1).execute().data) or []
    except Exception:
        return clock_in_policy.HOUSE_DEFAULT_POLICY
    return clock_in_policy.policy_for_rows(rows)


_TC432_PRESENT = None   # cached tri-state: None=unprobed, True/False after the first probe
_PENDING_CLOCKIN_PRESENT = None   # cached tri-state for migration 915 (storeops.pending_clockin)


def _pending_clockin_present():
    """True once migration 915 has been applied — i.e. storeops.pending_clockin exists. Cached after
    the first successful probe (a migration is never un-run, so True is permanent); a False answer is
    NOT cached so the process self-heals the moment 915 lands without a restart.

    DEPLOY-ORDER SAFETY (same posture _timeclock_432_present takes for 432): this code can go live
    BEFORE the migration runs. When 915 is absent, the block-and-hold path is skipped entirely and an
    unscheduled clock-in falls back to the pre-existing needs_override response — byte-identical to
    today — instead of throwing 'relation does not exist'."""
    global _PENDING_CLOCKIN_PRESENT
    if _PENDING_CLOCKIN_PRESENT:
        return True
    try:
        sb().table("pending_clockin").select("id").limit(1).execute()
        _PENDING_CLOCKIN_PRESENT = True
    except Exception:
        _PENDING_CLOCKIN_PRESENT = False
    return _PENDING_CLOCKIN_PRESENT


def _timeclock_432_present():
    """True once migration 432 has been applied — i.e. storeops.timeclock_permission exists (and, since
    they ship together in the SAME migration, the timelog.{auto_clocked_out,permission_status,
    permission_id} columns). Cached after the first successful probe (a migration is never un-run, so a
    True answer is permanent); a False answer is NOT cached so the process self-heals the moment 432
    lands without needing a restart.

    DEPLOY-ORDER SAFETY (AGENT_CONTRACT §5, the same posture attendance_exceptions/lunch_deduction take
    for migrations 421/418): the #20 code can go live BEFORE this migration runs. Every new write in the
    auto-clockout / DM-permission feature is gated on this probe, so an older DB without 432 keeps
    clocking in and out with the exact pre-#20 behavior — a plain punch, no permission gating — instead
    of throwing 'column/relation does not exist' and breaking clock-out."""
    global _TC432_PRESENT
    if _TC432_PRESENT:
        return True
    try:
        sb().table("timeclock_permission").select("id").limit(1).execute()
        _TC432_PRESENT = True
    except Exception:
        _TC432_PRESENT = False
    return _TC432_PRESENT


_PUNCH_GEO_PRESENT = None    # cached tri-state for migration 1112 (the punch geofence columns)
_STORE_PIN_CACHE = {}        # (org, UPPER store code) -> the store's pin row, for the punch path


def _punch_geo_present():
    """True once migration 1112 has been applied — i.e. storeops.timelog carries the clock-out fix
    and the two verdict columns. Cached after the first successful probe (a migration is never
    un-run, so True is permanent); a False answer is NOT cached, so the process self-heals the moment
    1112 lands without a restart.

    DEPLOY-ORDER SAFETY, and it is the point rather than a courtesy. Both hosts auto-deploy from
    `main` while a migration waits for the owner to apply it, so between the merge and the SQL this
    code is live against a database without these columns. Every geofence write is gated on this
    probe: an un-migrated database keeps clocking in and out EXACTLY as it does today — the punch
    lands, no verdict is stored, nobody is flagged — instead of a PostgREST 'column does not exist'
    taking the time clock down. Same posture `_timeclock_432_present` takes for 432."""
    global _PUNCH_GEO_PRESENT
    if _PUNCH_GEO_PRESENT:
        return True
    try:
        # The column name comes from the ONE home, so the probe can never ask for a column the
        # writer no longer writes.
        sb().table("timelog").select(
            _sgeo.PUNCH_COLUMNS[_sgeo.KIND_CLOCK_OUT]["decision"]).limit(1).execute()
        _PUNCH_GEO_PRESENT = True
    except Exception:
        _PUNCH_GEO_PRESENT = False
    return _PUNCH_GEO_PRESENT


_GEO_STAMP_PRESENT = {}


def _geo_stamp_present(relation):
    """Is the retention stamp column on this relation yet (migration 1113)? Cached tri-state.

    Same posture as `_punch_geo_present`: ANY failure reads as "not applied", so a punch on a
    pre-1113 tenant is written exactly as it is today rather than refused."""
    entry = _ret.RELATIONS_BY_NAME[relation]
    if relation in _GEO_STAMP_PRESENT:
        return _GEO_STAMP_PRESENT[relation]
    try:
        sb().table(entry["table"]).select(entry["stamp"]).limit(1).execute()
        _GEO_STAMP_PRESENT[relation] = True
    except Exception:
        _GEO_STAMP_PRESENT[relation] = False
    return _GEO_STAMP_PRESENT[relation]


def _geo_stamp_columns(relation, policy_row):
    """The retention commitment to write alongside a fix -> `{stamp: date}` or `{}`.

    Stamped at write time so the promise lives on the row rather than in a job somebody has to find.
    `{}` before migration 1113: the row then carries no commitment and the sweep REPORTS it as
    `no_retention_stamp` rather than purging it on a guess (index §CORE-31)."""
    if not _geo_stamp_present(relation):
        return {}
    entry = _ret.RELATIONS_BY_NAME[relation]
    return _ret.stamp_columns(entry, days=_punch_retention_days(policy_row))


def _punch_policy_row(org_id):
    """THE one read of this tenant's punch-geofence policy row -> `(row_or_None, available)`.

    One read, two derivations: `_punch_geo_config` resolves the fence from it and
    `_punch_retention_days` reads the retention window from it. Two selects of one row would be two
    chances for the fence and the window to be read from different states of the same row."""
    cols = ",".join(_sgeo.CONFIG_COLUMNS) + "," + _ret.RELATIONS_BY_NAME[
        "storeops.timelog"]["policy_column"]
    try:
        rows = (sb().table("tenants").select(cols)
                .eq("org_id", org_id).limit(1).execute().data) or []
    except Exception:
        return None, False
    return (rows[0] if rows else None), True


def _punch_geo_config(org_id, policy_row=None, available=None):
    """This tenant's geofence POLICY -> (config, available). Read from its own storeops.tenants row
    and resolved by the ONE resolver, so one tenant's policy can never be resolved two ways. Any
    gap (migration not applied, no tenant row, a junk value) falls back to the house defaults with
    `available=False` — the check is read-only reporting, so it degrades rather than refusing.

    A caller that has ALREADY read the policy row passes it in, so one punch reads it once."""
    if available is None:
        policy_row, available = _punch_policy_row(org_id)
    return _sgeo.resolve_config(policy_row, available=available)


def _punch_retention_days(policy_row):
    """This tenant's declared GPS retention window, in days, resolved by the ONE resolver.

    The window is a POLICY (a number of days), which is exactly what a house default is right for —
    never a tenant's own vocabulary, which may never have one (owner directive 2026-10-30)."""
    entry = _ret.RELATIONS_BY_NAME["storeops.timelog"]
    return _ret.retention_days((policy_row or {}).get(entry["policy_column"]))


def _store_pin_row(org_id, store_code):
    """The store row carrying this store's map pin, or `{}` when there is none to be had.

    Matched on the NORMALIZED code (`_norm_store`), not an exact `.eq`: store codes are compared
    without case-folding elsewhere in this platform and a single `'b-1115'` once created a phantom
    store holding a day's money (project memory 2026-10-10). A fence resolved off a case-drifted
    code would silently become "no pin", so this one does the fold.

    Cached per (org, store) like `_biz_tz_for_store`'s zone cache. A pin CHANGES who gets flagged,
    so the cache holds only rows that were actually found, and a miss is re-read next time — an
    owner who pins a store does not have to wait for a restart."""
    sc = _norm_store(store_code)
    if not sc:
        return {}
    key = (str(org_id), sc)
    hit = _STORE_PIN_CACHE.get(key)
    if hit is not None:
        return hit
    try:
        rows = (sb().table("stores").select("store_code,geo_lat,geo_lng,geofence_radius_m")
                .eq("org_id", org_id).limit(500).execute().data) or []
    except Exception:
        return {}        # migration 1112 not applied — no pin anywhere, so nothing can be judged
    for row in rows:
        if _norm_store(row.get("store_code")) == sc:
            if _sgeo.store_pin(row) is not None:
                _STORE_PIN_CACHE[key] = row
            return row
    return {}


def _punch_geo_columns(org_id, kind, store_code, lat, lng, accuracy):
    """The columns to write for one punch end: the fix, plus the verdict when one can be reached.

    Returns `{}` when migration 1112 has not been applied — see `_punch_geo_present`. Never raises
    and never refuses a punch: the owner asked for a flag to management, not a lock on the door."""
    if not _punch_geo_present():
        return {}
    try:
        policy_row, available = _punch_policy_row(org_id)
        cfg, _ = _punch_geo_config(org_id, policy_row, available)
        verdict = _sgeo.evaluate_presence(kind, fix_lat=lat, fix_lng=lng, fix_accuracy_m=accuracy,
                                          store_row=_store_pin_row(org_id, store_code), config=cfg)
        cols = _sgeo.stored_columns(kind, verdict, fix_lat=lat, fix_lng=lng,
                                    fix_accuracy_m=accuracy)
        # The retention commitment goes on the row WITH the fix, never in a later pass: a
        # coordinate stored without its purge date is a coordinate nothing will ever delete.
        cols.update(_geo_stamp_columns("storeops.timelog", policy_row))
        return cols
    except Exception:
        return {}


def _pending_permissions_for(org_id, employee_id):
    """This employee's own PENDING time-clock permissions (migration 432), for the kiosk's
    '⏳ Pending your DM's permission' banner. Empty when 432 hasn't run yet (never break
    /timeclock/status, which the kiosk polls, on a pre-migration tenant)."""
    if not _timeclock_432_present():
        return []
    try:
        return (sb().table("timeclock_permission").select("*").eq("org_id", org_id)
                .eq("employee_id", employee_id).eq("status", "pending")
                .order("requested_at", desc=True).limit(20).execute().data) or []
    except Exception:
        return []


def _pending_schedule_requests_for(org_id, employee_id):
    """This employee's own PENDING block-and-hold clock-in requests (migration 915), so the kiosk can
    keep showing the 'waiting for your manager to schedule you' state — and, crucially, RESUME it after
    a hard refresh (the durable punch queue drops the tap on the 200 pending response, so /status is the
    only thing that remembers it). Empty when 915 hasn't run yet (never break /timeclock/status)."""
    if not _pending_clockin_present():
        return []
    try:
        return (sb().table("pending_clockin").select("*").eq("org_id", org_id)
                .eq("employee_id", employee_id).eq("status", "pending")
                .order("requested_at", desc=True).limit(20).execute().data) or []
    except Exception:
        return []


# The professional message the kiosk shows a rep whose unscheduled tap is HELD (owner decision 3 —
# no "override" wording, because there is no override; their tap is captured and will auto-activate).
_PENDING_SCHEDULE_MESSAGE = (
    "You're not scheduled at this location right now. Your manager has been notified to add you to the "
    "schedule — once they approve, you'll be clocked in automatically from the time you tapped in.")


def _schedule_deeplink(org_id, *, employee_name, store_code, work_date, start_hhmm, pending_id):
    """The manager's deep-link into the schedule editor, PRE-FILLED (employee, store, date, START = the
    store-local tap time) so they only enter the END time and save. Save creates the schedule AND
    activates the held clock-in. Best-effort; returns '' if the app base URL isn't configured."""
    try:
        from urllib.parse import urlencode
        from app.core.config import settings
        base = (settings.APP_PUBLIC_URL or "").rstrip("/")
        if not base:
            return ""
        qs = urlencode({"prefill": "1", "emp": employee_name or "", "store": store_code or "",
                        "date": str(work_date or "")[:10], "start": start_hhmm or "",
                        "pending": str(pending_id or "")})
        return f"{base}/storeops/schedule?{qs}"
    except Exception:
        return ""


def _notify_pending_clockin_managers(org_id, pending: dict, start_hhmm, deeplink):
    """FIRE-AND-FORGET manager notification for a held unscheduled clock-in: (a) an intimation into the
    unified approvals inbox (mig 867) carrying the deep-link payload, and (b) an email to the store's
    approvers (the SAME DM + managers-above + admin-fallback resolver every timeclock approval uses).
    Runs in a daemon thread so it never delays the tap, and NEVER raises. Returns the approval_request
    id synchronously (best-effort) so the pending row can link it for later resolution."""
    who = pending.get("employee_name") or pending.get("employee_id") or "An employee"
    store_code = pending.get("store_code")
    work_date = str(pending.get("work_date") or "")[:10]
    # (a) unified approvals inbox — created SYNCHRONOUSLY (idempotent on source id) so we can link its id
    # back onto the pending row; notify=False here because we send the email ourselves just below.
    req_id = None
    try:
        from app.modules.approvals import engine as _approvals
        dm_eid, dm_email, _dm_name = _dm_for_store(org_id, store_code)
        saved = _approvals.create_request(
            org_id, type="pending_clockin_schedule",
            source_table="pending_clockin", source_id=pending.get("id"),
            title=f"{who} tapped in at {store_code or 'a store'} but isn't scheduled — add them to the schedule",
            summary=f"Clock-in held since {start_hhmm or ''} (store time){(' on ' + work_date) if work_date else ''}. "
                    f"Saving the schedule clocks them in automatically from that time.",
            payload={"employee_name": pending.get("employee_name"), "employee_id": pending.get("employee_id"),
                     "store_code": store_code, "work_date": work_date, "start": start_hhmm,
                     "pending_id": pending.get("id"), "deeplink": deeplink},
            requested_by=pending.get("employee_id"), requested_by_name=pending.get("employee_name"),
            store_code=store_code, assignee_employee_id=dm_eid, assignee_email=dm_email,
            assignee_kind="dm", notify=False)
        req_id = (saved or {}).get("id")
    except Exception:
        dm_email = None

    import threading

    def _run():
        try:
            recips = set(_permission_approver_emails(org_id, pending, dm_email))
            if not recips:
                return
            biz = _tenant_display_name(org_id)
            subject = f"Add {who} to the schedule at {store_code or 'their store'} — they're clocked out waiting"
            lines = [f"{who} tapped in at {store_code or 'a store'}"
                     + (f" on {work_date}" if work_date else "") + f" at {start_hhmm or 'their tap time'} (store time), "
                     "but they aren't scheduled there.", "",
                     "They are NOT accruing any time — their clock-in is HELD until you add them to the "
                     "schedule. When you save the shift, they are clocked in AUTOMATICALLY from the time "
                     "they tapped in; they do not tap again.", ""]
            if deeplink:
                lines += [f"Add them to the schedule (pre-filled — you only enter the end time): {deeplink}", ""]
            else:
                lines += [f"Add them to the schedule in {biz}: Store Ops → Schedule.", ""]
            _send_plain_email(emails=sorted(recips), subject=subject, body="\n".join(lines),
                              org_id=org_id)
        except Exception:
            pass

    try:
        threading.Thread(target=_run, daemon=True, name="pending-clockin-notify").start()
    except Exception:
        pass
    return req_id


def _create_pending_clockin(org_id, *, employee_id, employee_name, store_code, requested_at,
                            work_date, client_request_id=None, reason=None):
    """Capture an unscheduled tap as a HELD pending clock-in (migration 915) — NO timelog punch, NO
    zero-hour shell. Idempotent: a retap with the same client_request_id, or any retap while a pending
    row for this (employee, store, day) is still open, returns the EXISTING row (no stacking). Notifies
    the store's manager(s) with the pre-filled deep-link. NEVER raises — returns None only if migration
    915 is absent (the caller then degrades to the pre-existing needs_override response)."""
    if not _pending_clockin_present():
        return None
    norm_store = _norm_store(store_code)
    wd = str(work_date or "")[:10] or None
    # store-local tap time as HH:MM, for the manager's prefilled schedule START (mig 851 zone).
    try:
        start_hhmm = requested_at.astimezone(_biz_tz_for_store(org_id, store_code)).strftime("%H:%M")
    except Exception:
        start_hhmm = ""
    cri = _clean_cri(client_request_id)
    # IDEMPOTENCY — check first (mirrors clock_in): same client_request_id, else any open pending for
    # this (emp, store, day). Either way, return the existing row unchanged (no 2nd insert, no 2nd notify).
    try:
        if cri:
            prior = (sb().table("pending_clockin").select("*").eq("org_id", org_id)
                     .eq("employee_id", employee_id).eq("client_request_id", cri)
                     .order("requested_at", desc=True).limit(1).execute().data) or []
            if prior:
                return {**prior[0], "start_hhmm": start_hhmm, "idempotent_replay": True}
        openp = (sb().table("pending_clockin").select("*").eq("org_id", org_id)
                 .eq("employee_id", employee_id).eq("store_code", norm_store)
                 .eq("work_date", wd).eq("status", "pending")
                 .order("requested_at", desc=True).limit(1).execute().data) or []
        if openp:
            return {**openp[0], "start_hhmm": start_hhmm, "idempotent_replay": True}
    except Exception:
        pass
    row = {"org_id": org_id, "employee_id": employee_id, "employee_name": employee_name,
           "store_code": norm_store, "requested_at": requested_at.isoformat(), "work_date": wd,
           "status": "pending", "client_request_id": cri, "reason": reason,
           "requested_by": employee_id}
    try:
        r = sb().table("pending_clockin").insert(row).execute()
        saved = (r.data or [row])[0]
    except Exception as e:
        # A unique-index rejection (the one-open-pending or client_request_id guard) means a concurrent
        # retap already won — re-select and return that existing row as the (replayed) pending request.
        if _is_unique_violation(e):
            try:
                if cri:
                    dup = (sb().table("pending_clockin").select("*").eq("org_id", org_id)
                           .eq("employee_id", employee_id).eq("client_request_id", cri)
                           .order("requested_at", desc=True).limit(1).execute().data) or []
                    if dup:
                        return {**dup[0], "start_hhmm": start_hhmm, "idempotent_replay": True}
                dup2 = (sb().table("pending_clockin").select("*").eq("org_id", org_id)
                        .eq("employee_id", employee_id).eq("store_code", norm_store)
                        .eq("work_date", wd).eq("status", "pending")
                        .order("requested_at", desc=True).limit(1).execute().data) or []
                if dup2:
                    return {**dup2[0], "start_hhmm": start_hhmm, "idempotent_replay": True}
            except Exception:
                pass
        return None
    # Notify the manager(s) with the pre-filled deep-link, and link the approvals row back on.
    deeplink = _schedule_deeplink(org_id, employee_name=employee_name, store_code=norm_store,
                                  work_date=wd, start_hhmm=start_hhmm, pending_id=saved.get("id"))
    try:
        req_id = _notify_pending_clockin_managers(org_id, saved, start_hhmm, deeplink)
        if req_id and saved.get("id"):
            sb().table("pending_clockin").update({"approval_request_id": str(req_id)}).eq("id", saved["id"]).execute()
            saved["approval_request_id"] = str(req_id)
    except Exception:
        pass
    return {**saved, "start_hhmm": start_hhmm, "deeplink": deeplink}


def _activate_pending_clockins_for_shift(org_id, shift):
    """AUTO CLOCK-IN (owner decision 2): a manager just saved `shift`; if it covers any HELD pending
    clock-in for the same (employee, store, work_date), activate each — create the OPEN timelog punch
    back-dated to the ORIGINAL tap time (requested_at), mark the pending row 'activated', and resolve
    its approval. IDEMPOTENT and one-open-safe: a pending already activated is skipped, and if the
    employee somehow already has an OPEN punch, we do NOT open a second (the mig-912 one-open index
    would reject it anyway) — we just link/mark. NEVER raises — an activation miss must not fail the
    schedule save the manager just made."""
    if not _pending_clockin_present():
        return []
    try:
        emp_id = shift.get("employee_id")
        store = shift.get("store_code")
        wd = str(shift.get("shift_date") or "")[:10]
        if not (emp_id and store and wd):
            return []
        # Match by the employee's id variants (the schedule may carry the numeric id, the pending row the
        # business id — the same reconciliation the clock-in gate does).
        ids, _name = _emp_id_variants(org_id, emp_id)
        pend = (sb().table("pending_clockin").select("*").eq("org_id", org_id)
                .eq("work_date", wd).eq("status", "pending")
                .in_("employee_id", list(ids)).execute().data) or []
        pend = [p for p in pend if _norm_store(p.get("store_code")) == _norm_store(store)]
        activated = []
        for p in pend:
            emp_business_id = p.get("employee_id")   # activate the punch under the pending row's own id
            # one-open safety: never open a 2nd punch if this employee already has one open.
            already_open = (sb().table("timelog").select("id").eq("org_id", org_id)
                            .eq("employee_id", emp_business_id).is_("clock_out", "null")
                            .limit(1).execute().data) or []
            if already_open:
                sb().table("pending_clockin").update(
                    {"status": "activated", "timelog_id": already_open[0].get("id"),
                     "shift_id": shift.get("id"), "activated_at": datetime.now(timezone.utc).isoformat(),
                     "decided_by": "schedule_save"}).eq("id", p["id"]).eq("status", "pending").execute()
                _resolve_pending_clockin_approval(org_id, p)
                continue
            punch = {"org_id": org_id, "employee_id": emp_business_id,
                     "employee_name": p.get("employee_name") or shift.get("employee_name"),
                     "store_code": p.get("store_code"), "clock_in": p.get("requested_at"),
                     "work_date": wd, "device": "auto-activated (manager scheduled)",
                     "notes": "auto clock-in on manager schedule approval (held unscheduled tap)"}
            if p.get("client_request_id"):
                punch["client_request_id"] = p["client_request_id"]
            _stamp_store_code(org_id, punch)
            try:
                ins = sb().table("timelog").insert(punch).execute()
                tl = (ins.data or [punch])[0]
            except Exception as e:
                # a concurrent activation / retap already opened the punch — link it instead of a 2nd row.
                if _is_unique_violation(e):
                    ex = (sb().table("timelog").select("*").eq("org_id", org_id)
                          .eq("employee_id", emp_business_id).is_("clock_out", "null")
                          .order("clock_in", desc=True).limit(1).execute().data) or []
                    tl = ex[0] if ex else None
                else:
                    continue
            if not tl:
                continue
            r = sb().table("pending_clockin").update(
                {"status": "activated", "timelog_id": tl.get("id"), "shift_id": shift.get("id"),
                 "activated_at": datetime.now(timezone.utc).isoformat(), "decided_by": "schedule_save"}
            ).eq("id", p["id"]).eq("status", "pending").execute()
            # Only resolve/announce when THIS call won the pending→activated transition (r.data non-empty),
            # so two concurrent saves don't double-announce.
            if r.data:
                _resolve_pending_clockin_approval(org_id, p)
                activated.append({"pending_id": p["id"], "timelog_id": tl.get("id"),
                                  "employee_name": p.get("employee_name"),
                                  "clock_in": _fmt_time(tl.get("clock_in"), org_id)})
        return activated
    except Exception:
        return []


def _resolve_pending_clockin_approval(org_id, pending):
    """Mark the manager-notification approvals row (mig 867) resolved once its pending clock-in is
    activated, so it drops off the approval board. Best-effort; never raises."""
    try:
        rid = pending.get("approval_request_id")
        if not rid:
            return
        from app.modules.approvals import engine as _approvals
        _approvals.decide(org_id, rid, decision="approve", actor="schedule_save",
                          actor_name="Schedule save (auto clock-in)",
                          note="Employee added to the schedule; held clock-in activated automatically.")
    except Exception:
        pass


# ── WHERE IS THIS PERSON RIGHT NOW — ONE HOME (owner 2026-11-27, index §CORE-33.7) ───────────────
# *"every sales rep should be show which phones ar sititng in thier store inventory hwere they are
# currenly clocked in"*. Two surfaces now ask it — the kiosk's own status read and the rep's phone
# shelf — and a second copy of this query is how they would come to disagree about which store
# someone is standing in. The query lives here; both callers dereference it.
def open_punch(org_id, employee_id):
    """The employee's OPEN punch (a clock_in with no clock_out), newest first, or None."""
    rows = (sb().table("timelog").select("*").eq("org_id", org_id).eq("employee_id", employee_id)
            .is_("clock_out", "null").order("clock_in", desc=True).limit(1).execute().data) or []
    return rows[0] if rows else None


def clocked_in_store(authorization, org_id=None):
    """The store_code of the store the SIGNED-IN employee is clocked into right now, or "" when they
    are not on the clock (and when there is no identity on the request at all, which is a sweep or an
    in-process caller — never an error here, because the caller's job is to fall back to the span).
    The token's own tenant decides; an org_id that disagrees with it is ignored rather than trusted."""
    try:
        oid, employee_id = _caller_identity(authorization)
    except Exception:
        return ""
    if org_id and str(org_id).strip() and str(org_id) != str(oid):
        return ""
    try:
        row = open_punch(oid, employee_id) or {}
    except Exception:
        return ""
    return str(row.get("store_code") or "").strip()


@router.get("/timeclock/status")
def timeclock_status(authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Is the SIGNED-IN employee currently clocked in? Identity AND tenant come from the auth token.
    Also carries the employee's own pending DM-permission requests (migration 432) so the kiosk can
    show a '⏳ Pending your DM's permission' banner whether or not they're currently on the clock."""
    org_id, employee_id = _caller_identity(authorization)
    pending = _pending_permissions_for(org_id, employee_id)
    pending_schedule = _pending_schedule_requests_for(org_id, employee_id)
    rows = [r for r in [open_punch(org_id, employee_id)] if r]
    if rows:
        e = rows[0]; e["selfie_url"] = _signed_selfie(e.get("selfie_path"))
        return {"clockedIn": True, "entry": e, "pending_permissions": pending,
                "pending_schedule_requests": pending_schedule}
    return {"clockedIn": False, "entry": None, "pending_permissions": pending,
            "pending_schedule_requests": pending_schedule}


# A rep may clock in no earlier than this many minutes before their scheduled shift start (owner
# 2026-08-16). Managers can still approve an earlier start via /timeclock/override.
EARLY_CLOCKIN_MAX_MIN = 15


def _scheduled_start_utc(org_id, employee_id, name, store, work_date):
    """Earliest scheduled shift START (as aware UTC, in the store's zone) for this employee at this store
    today — or None when they have no shift there today (then the early-clock-in rule doesn't apply)."""
    try:
        rows = (sb().table("shifts").select("start_time,employee_id,employee_name")
                .eq("org_id", org_id).eq("store_code", store).eq("shift_date", work_date)
                .eq("is_deleted", False).limit(50).execute().data) or []
    except Exception:
        return None
    nm = str(name or "").strip().upper()
    starts = []
    for s in rows:
        match = (employee_id and str(s.get("employee_id") or "") == str(employee_id)) \
            or (nm and str(s.get("employee_name") or "").strip().upper() == nm)
        if match and (s.get("start_time") or "").strip():
            dt = _biz_dt_utc(work_date, s.get("start_time"), org_id, store)
            if dt:
                starts.append(dt)
    return min(starts) if starts else None


class ClockInIn(LaxModel):
    store_code: str = ""
    priority_ack: Any = None
    priority_ack_count: Any = None
    selfie: Any = None
    device: Any = None
    gps_lat: Any = None
    gps_lng: Any = None
    gps_accuracy_m: Any = None
    face_match_pct: Any = None
    reason: Any = None
    client_request_id: Any = None   # client-generated UUID, STABLE across retries of the SAME punch


def _is_unique_violation(exc: Exception) -> bool:
    """A Postgres unique-index rejection (23505), however PostgREST spells it this version. Checked
    structurally (`code`) first, then by message — a miss here would turn a safe dedupe into a 500."""
    code = getattr(exc, "code", None) or (exc.args[0].get("code") if exc.args and isinstance(exc.args[0], dict) else None)
    if str(code) == "23505":
        return True
    msg = str(getattr(exc, "message", "") or exc).lower()
    return "23505" in msg or "duplicate key" in msg


def _clean_cri(v):
    """Normalize an optional client_request_id: a trimmed non-empty string, else None (no dedupe)."""
    s = ("" if v is None else str(v)).strip()
    return s or None


def _clockin_ok(saved, org_id, replay=False):
    """The clock-in SUCCESS response built from a timelog row — identical shape whether the row was
    just inserted or is being replayed/collapsed, so a retry sees the same outcome. Adds
    `idempotent_replay` only on a replay/collapse (a fresh insert never carries it)."""
    resp = {"success": True, "data": {"time": _fmt_time(saved.get("clock_in"), org_id),
                                      "entry_id": saved.get("id"),
                                      "store_code": saved.get("store_code")}}
    if str(saved.get("permission_status") or "") == "pending":
        resp["needs_dm_permission"] = True
        resp["permission_status"] = "pending"
        resp["message"] = ("You're clocked in, but this second session is pending your DM's permission "
                           "and won't count toward your hours until they approve it.")
    if replay:
        resp["idempotent_replay"] = True
    return resp


@router.post("/timeclock/clock-in")
def clock_in(body: ClockInIn, authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Record a clock-in (one row). Identity is the SIGNED-IN employee (from the auth token) — a
    body employee_id is ignored, so you can only punch yourself. Selfie (base64) + GPS + face-match%
    are still stored for audit (defense in depth)."""
    org_id, employee_id = _caller_identity(authorization)
    cri = _clean_cri(body.client_request_id)
    # IDEMPOTENCY (mig 912): a retry of the SAME punch (same client_request_id) returns the existing
    # row — never a second punch. Check this BEFORE any gate/insert.
    if cri:
        try:
            prior = (sb().table("timelog").select("*").eq("org_id", org_id).eq("employee_id", employee_id)
                     .eq("client_request_id", cri).order("clock_in", desc=True).limit(1).execute().data) or []
        except Exception:
            prior = []
        if prior:
            return _clockin_ok(prior[0], org_id, replay=True)
    # guard: don't open a second concurrent entry. With NO client_request_id this is today's behavior
    # (409). WITH a client_request_id we skip the pre-check and rely on the one-open unique index +
    # 23505 handling below, so a concurrent double clock-in collapses to a single row (both callers get
    # success for the same open punch) instead of a confusing error or a duplicate open row.
    if not cri:
        open_rows = (sb().table("timelog").select("id").eq("org_id", org_id).eq("employee_id", employee_id)
                     .is_("clock_out", "null").limit(1).execute().data) or []
        if open_rows:
            raise HTTPException(409, "Already clocked in — clock out first.")
    name, home_store = _emp_name(org_id, employee_id)
    now = datetime.now(timezone.utc)
    # Which store is this punch for? The kiosk sends the selected store; fall back to home store.
    req_store = (body.store_code or "").strip() or home_store
    # CAPTURE (§COMMCALC-70): the kiosk's spelling becomes the org's declared spelling here, so the
    # punch, its geofence verdict and its work_date are all keyed on the same store as the schedule.
    req_store = _captured_store_code(org_id, req_store) or req_store
    # Business-local date, bucketed in THIS STORE's zone (migration 851) so a late-evening Central-time
    # punch lands on the correct calendar day, not the Eastern one. Falls back to the tenant zone when
    # the store has no own zone set.
    work_date = now.astimezone(_biz_tz_for_store(org_id, req_store)).date().isoformat()
    # Gate: the question this TENANT declared (§STOREOPS-23) — either "is this a store the kiosk may
    # offer" (home ∪ scheduled ∪ floater: the house default, and every tenant's posture until they
    # declare otherwise) or "is there a shift here today", which holds an unscheduled tap at the
    # rep's OWN store too. Asking the picker set was what let an off-schedule tap at one's own store
    # ask nobody for approval, in every tenant, from the day migration 915 shipped (owner 2026-12-30).
    #
    # A held tap is BLOCKED-AND-HELD (owner 2026-08-24): the rep CANNOT accrue time and NO punch is
    # opened. Their tap is captured as a PENDING request (migration 915) that notifies the store's
    # manager to add them to the schedule; saving that schedule auto-activates the held punch
    # back-dated to this tap time. There is NO unpaid-override path (the manager /timeclock/override
    # endpoint still exists for a manager acting directly, but the kiosk no longer routes there).
    if req_store:
        allowed = _allowed_clock_stores(org_id, employee_id, home_store, work_date)
        verdict = clock_in_policy.decide(
            policy=_clock_in_policy_for_org(org_id), store_code=_norm_store(req_store),
            allowed_stores=allowed,
            scheduled_stores=_scheduled_clock_stores(org_id, employee_id, work_date))
        if not verdict.may_punch:
            pending = _create_pending_clockin(
                org_id, employee_id=employee_id, employee_name=name, store_code=req_store,
                requested_at=now, work_date=work_date, client_request_id=cri,
                reason=(body.reason or "Unscheduled tap-in — awaiting manager schedule"))
            if pending is not None:
                # Held: zero time accrued, no punch, no zero-hour shell. The kiosk shows the pending
                # message and polls /timeclock/status until the manager's schedule activates the punch.
                return {"success": False, "status": "pending_schedule_approval", "store_code": req_store,
                        "home_store": home_store, "pending_request": pending,
                        "requested_at": _fmt_time(now.isoformat(), org_id),
                        # WHY it was held, and under WHICH declared question — so a surface can say
                        # so and a support call does not start with guesswork (§STOREOPS-23).
                        "hold_reason": verdict.hold_reason, "clock_in_policy": verdict.policy,
                        "message": _PENDING_SCHEDULE_MESSAGE}
            # Migration 915 not applied yet (deploy-order safety) — degrade to the pre-existing
            # needs_override response so an old DB never breaks clock-in.
            return {"success": False, "needs_override": True, "store_code": req_store,
                    "allowed_stores": sorted(allowed), "home_store": home_store,
                    "message": f"You're not scheduled at {req_store} today. A manager can approve it."}
    # Too-early gate (owner 2026-08-16): no clock-in more than EARLY_CLOCKIN_MAX_MIN before the scheduled
    # shift start. Only applies when the rep has a shift here today; a manager can still approve via override.
    if req_store:
        sched_start = _scheduled_start_utc(org_id, employee_id, name, req_store, work_date)
        if sched_start and now < sched_start - timedelta(minutes=EARLY_CLOCKIN_MAX_MIN):
            return {"success": False, "too_early": True, "needs_override": True, "store_code": req_store,
                    "scheduled_start": _fmt_time(sched_start.isoformat(), org_id),
                    "message": f"Too early — you can clock in up to {EARLY_CLOCKIN_MAX_MIN} min before your "
                               f"{_fmt_time(sched_start.isoformat(), org_id)} shift. A manager can approve an earlier start."}
    # Priority-sell acknowledgment gate (module 095): if the tenant enabled it and this store has
    # devices in the final % of their pay window, the rep must acknowledge before clocking in. Any
    # lookup gap → no block (never trap a rep on a config/migration miss — mirrors the closing gate).
    if not body.priority_ack:
        try:
            t = (sb().table("tenants").select("priority_ack_enabled").eq("org_id", org_id).limit(1).execute().data) or []
            if t and t[0].get("priority_ack_enabled"):
                from app.modules.payables.engine import priority_for_store
                prio = priority_for_store(get_supabase(), org_id, req_store)
                if prio:
                    return {"success": False, "needs_priority_ack": True, "store_code": req_store,
                            "priority": prio,
                            "message": "Acknowledge the phones to prioritize selling today, then clock in."}
        except Exception:
            pass
    # Re-clock-in after an auto-clock-out earlier TODAY = a genuine SECOND session (migration 432):
    # allow it, but hold it 'pending your DM's permission' so it does not count toward pay until the DM
    # approves. Signalled by any PRIOR punch today flagged auto_clocked_out (the sweep / a late-clockout
    # cap / a stale-close). A normal lunch-break second session (prior close was a manual clock-out,
    # auto_clocked_out=false) is NOT gated — it never needs permission. Any lookup gap → treat as a
    # normal punch (never trap the rep on a config/migration miss — mirrors the closing gate posture).
    is_reclock_pending = False
    if _timeclock_432_present():   # deploy-order safety: no permission gating until migration 432 is applied
        try:
            prior_auto = (sb().table("timelog").select("id").eq("org_id", org_id).eq("employee_id", employee_id)
                          .eq("work_date", work_date).eq("auto_clocked_out", True).limit(1).execute().data) or []
            is_reclock_pending = bool(prior_auto)
        except Exception:
            is_reclock_pending = False
    selfie_path = _upload_selfie(org_id, employee_id, body.selfie)
    row = {"org_id": org_id, "employee_id": employee_id, "employee_name": name,
           "store_code": req_store,
           "clock_in": now.isoformat(), "work_date": work_date,
           "device": body.device, "selfie_path": selfie_path,
           "gps_lat": body.gps_lat, "gps_lng": body.gps_lng,
           "gps_accuracy_m": body.gps_accuracy_m, "face_match_pct": body.face_match_pct}
    # Judge the fix against THIS store's pin and store the verdict beside the punch (mig 1112). The
    # three coordinate columns are rewritten with the PARSED values, so a junk latitude is stored as
    # NULL rather than as a number that would place the store off the coast of Africa. Empty — and
    # therefore byte-identical to the punch this endpoint wrote yesterday — until 1112 is applied.
    row.update(_punch_geo_columns(org_id, _sgeo.KIND_CLOCK_IN, req_store,
                                  body.gps_lat, body.gps_lng, body.gps_accuracy_m))
    if cri:
        row["client_request_id"] = cri
    if is_reclock_pending:
        row["permission_status"] = "pending"
    try:
        r = sb().table("timelog").insert(row).execute()
    except Exception as e:
        # A unique-index rejection (mig 912) means another request already won the race. Re-select and
        # return the existing row as SUCCESS so a concurrent double clock-in collapses to one row.
        if _is_unique_violation(e):
            if cri:   # idempotency-key collision: the same punch id already inserted
                dup = (sb().table("timelog").select("*").eq("org_id", org_id).eq("employee_id", employee_id)
                       .eq("client_request_id", cri).order("clock_in", desc=True).limit(1).execute().data) or []
                if dup:
                    return _clockin_ok(dup[0], org_id, replay=True)
            openr = (sb().table("timelog").select("*").eq("org_id", org_id).eq("employee_id", employee_id)
                     .is_("clock_out", "null").order("clock_in", desc=True).limit(1).execute().data) or []
            if openr:   # one-open-index collision: return the already-open punch
                return _clockin_ok(openr[0], org_id, replay=True)
        raise
    saved = r.data[0] if r.data else row
    if body.priority_ack:   # record the "I will prioritize these phones" acknowledgment (module 095)
        try:
            get_supabase().schema("commcalc").table("priority_ack_log").insert({
                "org_id": org_id, "employee_id": employee_id, "store_code": req_store,
                "ack_date": work_date, "imei_count": int(body.priority_ack_count or 0)}).execute()
        except Exception:
            pass
    resp = {"success": True, "data": {"time": _fmt_time(saved.get("clock_in"), org_id), "entry_id": saved.get("id"),
                                      "store_code": req_store}}
    if is_reclock_pending:
        perm = _create_timeclock_permission(org_id, kind="reclock_in", punch=saved,
                                             reason=(body.reason or "Re-clock-in after auto clock-out"))
        resp["needs_dm_permission"] = True
        resp["permission_status"] = "pending"
        resp["pending_permission"] = perm
        resp["message"] = ("You're clocked in, but this second session is pending your DM's permission "
                           "and won't count toward your hours until they approve it.")
    notice = _missed_closing_notice(org_id, employee_id)
    if notice:
        resp["missed_closing_notice"] = notice
    return resp


@router.get("/timeclock/allowed-stores")
def timeclock_allowed_stores(authorization: str = Header(default=""), org_id: str = ORG_ID):
    """The stores the signed-in employee can clock in at today (home + scheduled + floater), so the
    kiosk can show a picker instead of forcing the home store.

    `stores` is unchanged and still everything the picker may OFFER — narrowing it under the
    `scheduled_only` policy would leave a rep with no store to tap at all, which is the lockout
    §STOREOPS-23 exists to avoid: the tap must reach the server so the manager gets the request.
    `needs_approval` names the offered stores a tap at which would be HELD, from the SAME answer the
    gate uses, so the kiosk cannot warn about a store the route would open (or stay silent about one
    it would hold)."""
    org_id, employee_id = _caller_identity(authorization)
    name, home_store = _emp_name(org_id, employee_id)
    work_date = datetime.now(timezone.utc).astimezone(_biz_tz_for_store(org_id, home_store)).date().isoformat()
    allowed_set = _allowed_clock_stores(org_id, employee_id, home_store, work_date)
    allowed = sorted(allowed_set)
    stores = allowed or ([_norm_store(home_store)] if home_store else [])
    policy = _clock_in_policy_for_org(org_id)
    return {"home_store": home_store, "work_date": work_date, "stores": stores,
            "clock_in_policy": policy,
            "needs_approval": clock_in_policy.held_stores(
                policy=policy, store_codes=stores, allowed_stores=allowed_set,
                scheduled_stores=_scheduled_clock_stores(org_id, employee_id, work_date))}


class ClockInOverrideIn(LaxModel):
    employee_id: str = ""
    store_code: str = ""
    selfie: Any = None
    device: Any = None
    gps_lat: Any = None
    gps_lng: Any = None
    gps_accuracy_m: Any = None
    face_match_pct: Any = None


@router.post("/timeclock/override")
def clock_in_override(body: ClockInOverrideIn, authorization: str = Header(default=""), org_id: str = ORG_ID):
    """MANAGER override: a manager (their own token in Authorization) authorizes clocking an employee
    in at a store they're not scheduled for, and ADDS the shift to today's schedule so it's on record
    (exactly what the user asked: 'manager override + update their schedule'). Body: {employee_id,
    store_code, selfie?, gps_lat?, gps_lng?, gps_accuracy_m?, face_match_pct?, device?}."""
    mgr = _require_manager(authorization, org_id)
    org_id = (mgr.get("org_id") or org_id)   # the manager's own tenant is authoritative
    employee_id = (body.employee_id or "").strip()
    store_code = (body.store_code or "").strip()
    store_code = _captured_store_code(org_id, store_code) or store_code   # §COMMCALC-70 capture
    if not employee_id or not store_code:
        raise HTTPException(400, "employee_id and store_code are required")
    open_rows = (sb().table("timelog").select("id").eq("org_id", org_id).eq("employee_id", employee_id)
                 .is_("clock_out", "null").limit(1).execute().data) or []
    if open_rows:
        raise HTTPException(409, "That employee is already clocked in — clock out first.")
    name, _home = _emp_name(org_id, employee_id)
    now = datetime.now(timezone.utc)
    work_date = now.astimezone(_biz_tz_for_store(org_id, store_code)).date().isoformat()  # store zone (mig 851)
    # update the schedule so the store is on record for today (idempotent-ish: skip if already there)
    try:
        exists = (sb().table("shifts").select("id").eq("org_id", org_id).eq("employee_id", employee_id)
                  .eq("shift_date", work_date).eq("store_code", store_code).eq("is_deleted", False)
                  .limit(1).execute().data) or []
        if not exists:
            sb().table("shifts").insert({"org_id": org_id, "employee_id": employee_id, "employee_name": name,
                "store_code": store_code, "shift_date": work_date, "status": "scheduled", "is_deleted": False,
                "notes": f"added via clock-in override by {mgr.get('email')}"}).execute()
            # Deliverable 4 (Payroll Change Log): this override ADDS an unscheduled shift on the
            # employee's behalf — a manual change to their payroll, log it (best-effort).
            try:
                _log_payroll_change(org_id, field="shift_added", entry_point="timeclock_override",
                                     employee_id=employee_id, employee_name=name, store_code=store_code,
                                     work_date=work_date, before=None, after=store_code,
                                     source_table="shifts", who=mgr)
            except Exception:
                pass
    except Exception:
        pass
    selfie_path = _upload_selfie(org_id, employee_id, body.selfie)
    row = {"org_id": org_id, "employee_id": employee_id, "employee_name": name, "store_code": store_code,
           "clock_in": now.isoformat(), "work_date": work_date, "device": body.device or "kiosk-override",
           "selfie_path": selfie_path, "gps_lat": body.gps_lat, "gps_lng": body.gps_lng,
           "gps_accuracy_m": body.gps_accuracy_m, "face_match_pct": body.face_match_pct,
           "notes": f"manager override: {mgr.get('email')}"}
    r = sb().table("timelog").insert(row).execute()
    saved = r.data[0] if r.data else row
    try:
        _log_payroll_change(org_id, field="clock_in", entry_point="timeclock_override",
                             employee_id=employee_id, employee_name=name, store_code=store_code,
                             work_date=work_date, before=None, after=_fmt_time(saved.get("clock_in"), org_id),
                             source_table="timelog", source_id=saved.get("id"), who=mgr)
    except Exception:
        pass
    return {"success": True, "override_by": mgr.get("email"),
            "data": {"time": _fmt_time(saved.get("clock_in"), org_id), "entry_id": saved.get("id"), "store_code": store_code}}


def _missed_closing_notice(org_id, employee_id):
    """Best-effort, NON-blocking: surface this employee's OPEN pending missed-closing chargeback
    items as a punch-time notice (never a block). Built in parallel by mod-retail-ops
    (closing/ops_chargebacks.py, commcalc.ops_chargeback) — degrade to no notice at all if that
    module/table isn't there yet (parallel parked branches must stay independently deployable)."""
    try:
        from app.modules.closing.ops_chargebacks import detect_missed_closings
        items = detect_missed_closings(org_id, employee_id=employee_id) or []
        if not items:
            return None
        dates = sorted({str(i.get("incident_date"))[:10] for i in items if i.get("incident_date")})
        stores = sorted({str(i.get("store_code")) for i in items if i.get("store_code")})
        when = ", ".join(dates) if dates else "a recent shift"
        where = f" at {', '.join(stores)}" if stores else ""
        plural = "s" if len(items) != 1 else ""
        return {"message": f"⚠ You have {len(items)} missed store closing{plural}{where} "
                            f"({when}) still to complete.",
                "items": items}
    except Exception:
        return None


def _closing_gate_block(org_id, employee_id, store_code, work_date=None):
    """Return a block message if this employee is the EFFECTIVE CLOSER for `store_code`, the tenant's
    closing gate is ON, and the store's daily closing for today is NOT yet submitted — else None.
    Cross-module: closings live in commcalc.daily_closing. Any lookup gap → no block (never trap a
    rep on a config/migration miss). NEVER gates a stale punch (work_date before today): the gate
    exists to hold the closer until TODAY's closing is in — applying it to an older open punch
    deadlocks the employee (can't clock out = gated; can't clock in = 409 already-open).

    EFFECTIVE CLOSER (2026-07-22, shared definition with mod-retail-ops' missed-closing detection):
    workers = employees with a timelog punch at this store today.
      (a) if the STATIC store_closer is among today's workers → only they are gated (unchanged from
          the original mig-089 behavior: everyone else clocks out normally).
      (b) else (the static closer is unconfigured OR simply didn't work here today) → the gate falls
          to the LAST worker still clocked in at this store (no other employee has an open punch
          here). Anyone else still clocked in passes — the gate will catch the true last-to-leave
          when THEY try to clock out.

    2026-07-25 UNIVERSAL FIX (multi-session days): (a)/(b) above only ever fire from this employee's
    TRUE final clock-out of the day, never a mid-day break. Scheduled shift today -> gate only once its
    end has passed (precise). No schedule at all (pure-kiosk, e.g. luxelink) -> gate only from this
    employee's SECOND clock-out of the day at this store onward (their first gets the benefit of the
    doubt as a likely break) — see the sched_end / had_prior_close_here checks below."""
    try:
        store = (store_code or "").strip()
        if not store:
            return None
        today = datetime.now(timezone.utc).astimezone(_biz_tz_for_store(org_id, store)).date().isoformat()
        if work_date and str(work_date)[:10] != today:
            return None  # stale punch from a previous business day — always closable
        t = (sb().table("tenants").select("closing_gate_enabled").eq("org_id", org_id).limit(1).execute().data) or []
        if not (t and t[0].get("closing_gate_enabled")):
            return None
        # match the submitted closing by NORMALIZED store code — a spelling variant between the
        # punch's store_code and the closing's must not leave the closer blocked after submitting
        done = (get_supabase().schema("commcalc").table("daily_closing").select("store_code")
                .eq("org_id", org_id).eq("close_date", today).execute().data) or []
        if any(_norm_store(r.get("store_code")) == _norm_store(store) for r in done):
            return None

        # 2026-07-25 UNIVERSAL FIX (luxelink: "clocks in the morning, leaves for lunch, comes back and
        # clock-in errors" — root cause traced to THIS gate, not clock-in itself): multiple CLOSED
        # punch sessions per business day are legal (owner rule) — a lunch-break clock-out is NOT the
        # closer's final departure, so it must never be gated; only their TRUE end-of-day clock-out
        # should be held for the closing. Two signals, in priority order:
        #  1. A scheduled shift today (reusing the SAME helper the force-clockout sweep uses, honoring
        #     an approved shift_extension too — no duplicated logic): still before its end -> DEFINITELY
        #     mid-shift, never gate, however many sessions/breaks they take. At/after its end -> fall
        #     through to the existing closer logic below exactly as before (precise, no regression).
        #  2. No schedule at all for this employee (pure-kiosk tenant/employee, the luxelink case) ->
        #     no precise "shift over" signal exists, so use the best available proxy: THIS EMPLOYEE'S
        #     OWN clock-out history at this store today. Their FIRST clock-out of the day gets the
        #     benefit of the doubt (most likely a break) and is never gated; from their SECOND clock-out
        #     of the day onward, gate exactly as before — still holds a genuinely-departing closer
        #     accountable, just no longer deadlocks them on an ordinary lunch break.
        sched_end = _scheduled_end_for_punch(
            org_id, {"employee_id": employee_id, "work_date": work_date or today, "store_code": store})
        if sched_end is not None:
            if datetime.now(timezone.utc) < sched_end:
                return None   # scheduled and still mid-shift
        else:
            try:
                todays_own = (sb().table("timelog").select("store_code,clock_out")
                              .eq("org_id", org_id).eq("employee_id", employee_id)
                              .eq("work_date", work_date or today).execute().data) or []
            except Exception:
                todays_own = []
            had_prior_close_here = any(p.get("clock_out") is not None
                                        and _norm_store(p.get("store_code")) == _norm_store(store)
                                        for p in todays_own)
            if not had_prior_close_here:
                return None   # first clock-out of the day here, no schedule signal -> benefit of the doubt

        # Today's punches at THIS store (any employee, open or closed) — decides both whether the
        # static closer worked today and, if not, who's the last one still clocked in.
        todays_all = (sb().table("timelog").select("employee_id,clock_out,store_code")
                      .eq("org_id", org_id).eq("work_date", today).execute().data) or []
        store_punches = [p for p in todays_all if _norm_store(p.get("store_code")) == _norm_store(store)]

        closer_rows = (sb().table("store_closer").select("employee_id")
                       .eq("org_id", org_id).eq("store_code", store).limit(1).execute().data) or []
        closer_id = str((closer_rows[0].get("employee_id") if closer_rows else "") or "").strip()

        ids, _ = _emp_id_variants(org_id, employee_id)  # the CALLER's own id variants

        closer_worked_today = False
        if closer_id:
            closer_ids, _ = _emp_id_variants(org_id, closer_id)
            closer_worked_today = any(str(p.get("employee_id")) in closer_ids for p in store_punches)

        if closer_id and closer_id in ids:
            # (a) caller IS the static closer — gated iff they actually have a punch here today
            # (they always do at this point: this very entry is one), matching the original rule.
            if closer_worked_today:
                return (f"The daily closing for {store} must be submitted before you clock out. "
                        f"Complete the store closing, then clock out.")
            return None
        if closer_worked_today:
            # the static closer worked here today and isn't this caller — THEY are gated, not this
            # employee. Not our concern here; pass.
            return None

        # (b) effective-closer fallback: no static closer worked here today (unconfigured or
        # absent) — gate only the LAST person still clocked in at this store.
        others_open = [p for p in store_punches
                       if p.get("clock_out") is None and str(p.get("employee_id")) not in ids]
        if others_open:
            return None  # someone else is still clocked in — they may end up the true last-to-leave
        return (f"The daily closing for {store} must be submitted before you clock out. "
                f"As the last one clocked in today, please complete the store closing, then clock out.")
    except Exception:
        return None


class ClockOutIn(LaxModel):
    entry_id: Any = None
    override: Any = None
    reason: Any = None
    client_request_id: Any = None   # client-generated UUID, STABLE across retries of the SAME punch
    # THE GAP THIS CLOSES (owner 2026-11-01). The clock-IN has captured a fix since migration 045;
    # the clock-OUT captured nothing, which is why "clocking out at their homes" was the one punch
    # this platform could not see. Optional, always: a denied permission, an indoor phone or an
    # offline replay must never cost a rep the end of their shift (see §A4 of the unit tests).
    gps_lat: Any = None
    gps_lng: Any = None
    gps_accuracy_m: Any = None


def _clockout_ok(row, org_id, replay=False):
    """The clock-out SUCCESS response built from a finalized (closed) timelog row — identical shape and
    values to the live close, so a retry after a successful close sees the same outcome. Adds
    `idempotent_replay` only on a replay (the live close never carries it)."""
    resp = {"success": True, "data": {"time": _fmt_time(row.get("clock_out"), org_id),
                                      "hours": row.get("hours"),
                                      "clock_in": _fmt_time(row.get("clock_in"), org_id)}}
    if str(row.get("permission_status") or "") == "pending":
        resp["permission_status"] = "pending"
        resp["message"] = ("Clocked out — this second session is pending your DM's permission and won't "
                           "count toward your hours until they approve it.")
    if replay:
        resp["idempotent_replay"] = True
    return resp


@router.post("/timeclock/clock-out")
def clock_out(body: ClockOutIn, background_tasks: BackgroundTasks = None, authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Close the SIGNED-IN employee's open entry (updates the SAME row) and compute hours. Always
    scoped to the caller's own employee_id so one employee can't close another's punch."""
    org_id, employee_id = _caller_identity(authorization)
    cri = _clean_cri(body.client_request_id)
    # IDEMPOTENCY (mig 912): a retry of the SAME clock-out (same client_request_id) that already closed
    # a row returns that closed row as SUCCESS — never a 404, never a re-close. Check BEFORE the gate.
    if cri:
        try:
            prior = (sb().table("timelog").select("*").eq("org_id", org_id).eq("employee_id", employee_id)
                     .eq("client_request_id", cri).order("clock_in", desc=True).limit(1).execute().data) or []
        except Exception:
            prior = []
        if prior and prior[0].get("clock_out") is not None:
            return _clockout_ok(prior[0], org_id, replay=True)
    entry_id = body.entry_id
    q = (sb().table("timelog").select("*").eq("org_id", org_id).is_("clock_out", "null")
         .eq("employee_id", employee_id))
    if entry_id:
        q = q.eq("id", entry_id)
    rows = q.order("clock_in", desc=True).limit(1).execute().data or []
    if not rows:
        raise HTTPException(404, "No open clock-in found.")
    entry = rows[0]
    # Closing gate (mig 089): the store's ASSIGNED CLOSER can't clock out until the store's daily
    # closing is submitted. Only the assigned closer is gated (per the product decision); other reps
    # clock out normally. Returns needs_closing (no punch change) rather than closing the entry.
    block = _closing_gate_block(org_id, employee_id, entry.get("store_code"), entry.get("work_date"))
    if block and not body.override:
        return {"success": False, "needs_closing": True, "message": block}
    now = datetime.now(timezone.utc)
    out_at = now
    note_add = None
    # "Today" for the stale-punch check, resolved in the entry's own store zone (migration 851).
    today = now.astimezone(_biz_tz_for_store(org_id, entry.get("store_code"))).date().isoformat()
    wdate = str(entry.get("work_date") or "")[:10]
    grace = timedelta(minutes=FORCE_CLOCKOUT_GRACE_MIN)
    sched_end = _scheduled_end_for_punch(org_id, entry)
    has432 = _timeclock_432_present()   # deploy-order safety: pre-432 DBs keep the plain-punch path
    auto_stamped = False
    log_entry_point = "clock_out_stale_auto"
    late_cap = False            # worked past scheduled_end + grace on a same-day punch
    hold_hours_pending = False  # a pending second session — hours held NULL until the DM approves
    if has432 and str(entry.get("permission_status") or "") == "pending":
        # A SECOND session still awaiting the DM (migration 432): record the clock-out but DO NOT stamp
        # hours — it must not count toward pay until the DM approves (approval computes + stamps then).
        hold_hours_pending = True
        note_add = "second session — pending DM permission (hours held until approved)"
    elif wdate and wdate != today:
        # Stale punch (opened on a previous business day, e.g. the sweep had no scheduled shift to close
        # it against): stamp at scheduled_end + grace when one exists — the same owner semantics as
        # _do_force_clockout — instead of inflating hours to now-minus-clock-in across days.
        if sched_end and sched_end < now:
            out_at = sched_end + grace
            note_add = "auto clock-out at scheduled end + grace (stale punch closed from kiosk)"
            auto_stamped = True
        else:
            note_add = f"stale punch (opened {wdate}) closed from kiosk — review hours"
    elif has432 and sched_end and now > sched_end + grace:
        # Worked PAST scheduled_end + grace (owner directive 2026-08-14): cap the COUNTED clock-out at
        # end+grace (auto-clocked-out there) and raise a rep-initiated late_clockout permission for the
        # EXTRA time — the base scheduled-through-grace time counts now, the extra only once approved.
        out_at = sched_end + grace
        note_add = "auto clock-out at scheduled end + grace; extra time pending DM permission"
        auto_stamped = True
        late_cap = True
        log_entry_point = "clock_out_grace_cap"
    try:
        ci = datetime.fromisoformat(str(entry["clock_in"]).replace("Z", "+00:00"))
    except Exception:
        ci = None
    if hold_hours_pending:
        hours = None   # excluded from every payroll reader (all require hours IS NOT NULL)
    else:
        try:
            hours = round((out_at - ci).total_seconds() / 3600.0, 2) if ci is not None else None
            if hours is not None and hours < 0:
                hours = 0.0
        except Exception:
            hours = None
    upd = {"clock_out": out_at.isoformat(), "hours": hours}
    # Where the shift ENDED, judged against the punch's OWN store (`entry`), never the rep's home
    # store — a floater ends their shift where they worked it. Written to the clock-out's own
    # columns so the clock-in's fix survives: "arrived at the store, left from home" is exactly the
    # pattern being looked for, and it is unreadable if one fix overwrites the other.
    upd.update(_punch_geo_columns(org_id, _sgeo.KIND_CLOCK_OUT, entry.get("store_code"),
                                  body.gps_lat, body.gps_lng, body.gps_accuracy_m))
    if cri:   # stamp the clock-out's idempotency id so a retry after this close replays (mig 912)
        upd["client_request_id"] = cri
    if auto_stamped and has432:   # only write the new column when migration 432 has added it
        upd["auto_clocked_out"] = True
    if note_add:
        upd["notes"] = ((entry.get("notes") or "") + " | " + note_add).strip(" |")
    sb().table("timelog").update(upd).eq("id", entry["id"]).execute()
    # Raise the late-clockout permission AFTER the punch is capped, so it references the finalized
    # anchor (scheduled_end + grace). The base hours are already counted; only the extra is pending.
    extra_permission = None
    if late_cap:
        entry_after = {**entry, "clock_out": out_at.isoformat()}
        extra_permission = _create_timeclock_permission(
            org_id, kind="late_clockout", punch=entry_after,
            anchor_at=out_at, requested_clock_out=now,
            reason=(body.reason or "Worked past scheduled shift end"))
    # Gate-1 N3 (2026-07-27): an auto-stamped branch moves hours away from a raw clock-in/out diff
    # exactly like _do_force_clockout (which IS logged) — log it here too, system-attributed (the
    # employee's own self-service clock-out triggered it, but the HOURS value is a system computation).
    if auto_stamped:
        try:
            _log_payroll_change(org_id, field="clock_out", entry_point=log_entry_point,
                                 employee_id=employee_id, employee_name=entry.get("employee_name"),
                                 store_code=entry.get("store_code"), work_date=wdate,
                                 before=None, after=f"{out_at.isoformat()} ({hours}h, auto at scheduled end + grace)",
                                 source_table="timelog", source_id=entry.get("id"))
        except Exception:
            pass
    resp = {"success": True, "data": {"time": _fmt_time(out_at.isoformat(), org_id), "hours": hours,
                                      "clock_in": _fmt_time(entry.get("clock_in"), org_id)}}
    if hold_hours_pending:
        resp["permission_status"] = "pending"
        resp["message"] = ("Clocked out — this second session is pending your DM's permission and won't "
                           "count toward your hours until they approve it.")
    if extra_permission is not None:
        resp["extra_pending"] = True
        resp["pending_permission"] = extra_permission
        resp["message"] = ("Clocked out. You were auto-clocked-out at your scheduled end + grace; the "
                           "extra time you worked is pending your DM's permission before it counts.")
    # Fast ack: the missed-closing detection is a cross-module read that must NOT hold the punch
    # response. Run it AFTER the response is sent (FastAPI BackgroundTasks). It no longer contributes a
    # `missed_closing_notice` field to the clock-out response — the kiosk surfaces missed closings via
    # its /timeclock/status poll instead.
    if background_tasks is not None:
        background_tasks.add_task(_missed_closing_notice, org_id, employee_id)
    return resp


@router.get("/timeclock/list")
def timeclock_list(start: str = "", end: str = "", employee_id: str = "", authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Timelog entries for a date range (+ optional employee). Newest first.

    RULE ONE: date bounds are INCLUSIVE both ends (`.gte`/`.lte` on `work_date`, which is stored per
    BUSINESS_TZ at punch time — see docs/handoffs/people.md's timeclock filter-bug fix) — a caller
    passing start=07-09&end=07-22 gets exactly those 14 calendar days, never a punch outside the range.

    Owner directive 2026-07-27 (Deliverable 3, lunch-break auto-deduction): each punch that belongs to
    a day where the double-deduction-guarded auto lunch deduction applies (lunch_deduction.py) carries
    `lunch_deduction_hours` — attached to exactly ONE punch per qualifying day (the day's last, by
    clock_in) so summing it across the visible rows never double-counts. This NEVER mutates the punch's
    own `hours` field (HONESTY: an explicit line, never a silent subtraction). EQUIVALENCE: the field
    is added to every row ONLY when migration 418 has actually run (see lunch_deduction.py's DEGRADE
    docstring) — never fabricated as a bare 0.0 on a tenant that's never heard of this feature, so the
    response is byte-identical (same KEYS, not just the same values) to before this feature existed."""
    q = sb().table("timelog").select("*").eq("org_id", org_id)
    if employee_id:
        q = q.eq("employee_id", employee_id)
    if start:
        q = q.gte("work_date", start)
    if end:
        q = q.lte("work_date", end)
    rows = q.order("clock_in", desc=True).limit(5000).execute().data or []
    # WHOSE punches (§14w). Attendance is the schedule's mirror image and reads the same one answer,
    # so a rep cannot read the company's clock-ins either. When it restricts, the PERSON set is the
    # gate and the span block below is skipped — both id forms are already resolved in it.
    _vis = schedule_emp_ids(authorization, org_id, since=start or None, until=end or None)
    eids = None if _vis is not None else scope_emp_ids(
        authorization, org_id, since=start or None, until=end or None)   # None = unrestricted
    if _vis is not None:
        rows = keep_visible_people(rows, _vis, "employee_id")
    if eids is not None:
        # DETECTION FIX (2026-08-14, mod-people): canonicalize BOTH the span's employee_ids and each
        # punch's employee_id to the BUSINESS id before comparing — the SAME numeric-vs-business
        # reconciliation GET /timeclock/attendance-exceptions (this file, ~30 lines below) and
        # payroll_identity.business_id_alias_map already apply, so the two admin reads finally resolve
        # identity the SAME robust way the token-scoped /timeclock/status read does.
        #
        # WHY: scope_emp_ids -> core.scope.reporting_employee_ids builds the span from THREE sources —
        # the roster (business id "E45"), timelog (business id), and SHIFTS. A Schedule-page shift
        # stores employee_id as the NUMERIC employees.id ("45"), so a rep whose ONLY evidence of span
        # membership is such a shift lands in `eids` as "45" while her real punch row carries "E45".
        # Raw `str(employee_id) in eids` then DROPS a genuine, in-scope, registered punch — the exact
        # "her kiosk says clocked-in since 9:56 but the admin Time Clock list shows no punch" divergence.
        # Canonicalizing NEVER widens the span across tenants or stores (still org- + keyset-scoped);
        # it only stops an id-FORM mismatch from hiding a punch the span already meant to include.
        try:
            _emps = sb().table("employees").select("id,employee_id").eq("org_id", org_id).execute().data or []
        except Exception:
            _emps = []
        _alias = _business_id_alias_map(_emps)
        _canon_eids = {_alias.get(str(x), str(x)) for x in eids}
        rows = [e for e in rows
                if _alias.get(str(e.get("employee_id")), str(e.get("employee_id"))) in _canon_eids]
    for e in rows:
        e["selfie_url"] = _signed_selfie(e.get("selfie_path"))
    if start and end:
        try:
            hi = (_date.fromisoformat(str(end)[:10]) + timedelta(days=1)).isoformat()
            ded = _lunch_period_deduction(org_id, str(start)[:10], hi, sb())
            if ded.get("available"):
                for e in rows:
                    e["lunch_deduction_hours"] = 0.0
                    # HONESTY (no-silent-caps doctrine) — see get_payroll's identical comment.
                    if ded.get("limit_hit"):
                        e["lunch_deduction_data_capped"] = True
                marked = {(d["employee_id"], d["work_date"]): d for d in ded["days"] if d.get("applied")}
                for e in rows:
                    d = marked.get((e.get("employee_id"), str(e.get("work_date") or "")[:10]))
                    if d and d.get("marked_punch_id") == e.get("id"):
                        e["lunch_deduction_hours"] = d["deduct_hours"]
        except Exception:
            pass   # never let the lunch-deduction overlay break the punches list itself
    # ★ WHOSE PUNCHES is not WHO MAY SEE WHERE THEY WERE ★ (§CORE-108, measured on production
    # 2026-12-22 by the access probe). The span above answers the first question and fails OPEN on
    # an unreadable identity by §22's deliberate design; a coordinate is sensitive personal data
    # (§23.5) and is disclosed only to a caller positively identified as a manager of this org —
    # plus always back to the person it was recorded about. The columns and the redaction both come
    # from the one home, which reads them from the SAME registry that purges them (§CORE-31).
    return _ldisc.visible_rows_for_caller("timelog", rows, authorization=authorization,
                                          org_id=org_id, employee_field="employee_id")


# ════════════════════════════════════════════════════════════════════════════════════════════════
# ATTENDANCE EXCEPTIONS (owner directive 2026-08-06, verbatim): "time clock should show who were
# scheduled and didn't clock in and also if somebody else clocked in instead of the scheduled".
# All the classification logic (no_show/covered_by_other/unscheduled/late/left_early + the
# approved-time-off EXCUSED label) is PURE and lives in attendance_exceptions.py — see that module's
# docstring for the full correctness writeup (timezone, multi-session, don't-flag-the-future, store
# matching). This handler is I/O only: fetch shifts/timelog/time_off_requests for the range,
# canonicalize employee_id to the BUSINESS id across all three (the exact same numeric-vs-business
# mismatch payroll_identity.py documents for /payroll — a Schedule-page shift's numeric employee_id
# would otherwise never match a punch's business employee_id, producing a false no-show for EVERY
# scheduled employee), resolve the tenant's config (RULE TWO, migration 421, graceful pre-migration
# default), call the pure engine, then apply the SAME RBAC store-span narrowing every sibling
# timeclock endpoint already applies.
# ════════════════════════════════════════════════════════════════════════════════════════════════
def _attendance_rows_for_range(org_id, start, end, client=None):
    """Fetch shifts/punches/approved-time-off for [start, end], canonicalize employee ids, and run the
    pure attendance engine. Returns (rows, cfg, available, limit_hit) with NO RBAC narrowing — HTTP
    callers apply scope_keyset themselves; the system lateness-alert job wants the whole org. Shared by
    GET /timeclock/attendance-exceptions and the accountability alert job so the two never diverge."""
    client = client or sb()
    FETCH_LIMIT = 20000
    shifts = (client.table("shifts").select(
        "id,employee_id,employee_name,store_code,shift_date,start_time,end_time,is_deleted")
        .eq("org_id", org_id).eq("is_deleted", False)
        .gte("shift_date", start).lte("shift_date", end).limit(FETCH_LIMIT).execute().data) or []
    # The two stored geofence verdicts come along only once migration 1112 has been applied. Asking
    # PostgREST for a column that does not exist is a 400 on the WHOLE select, which would take the
    # exceptions board down between this code deploying and the owner running the SQL — so the
    # column list is built from the probe, not from hope. The names come from the one column table.
    _punch_cols = "id,employee_id,employee_name,store_code,work_date,clock_in,clock_out"
    if _punch_geo_present():
        _punch_cols += "," + ",".join(
            _sgeo.PUNCH_COLUMNS[k]["decision"] + "," + _sgeo.PUNCH_COLUMNS[k]["distance"]
            for k in (_sgeo.KIND_CLOCK_IN, _sgeo.KIND_CLOCK_OUT))
    punches = (client.table("timelog").select(_punch_cols)
        .eq("org_id", org_id).gte("work_date", start).lte("work_date", end).limit(FETCH_LIMIT).execute().data) or []
    # HONESTY (no-silent-caps doctrine, same convention as lunch_deduction.period_lunch_deduction):
    # hitting the cap is a strong signal (not proof — PostgREST gives no total count without a
    # separate query) that the range/tenant is too big for this window to be a complete picture.
    limit_hit = len(shifts) >= FETCH_LIMIT or len(punches) >= FETCH_LIMIT
    try:
        timeoff = (client.table("time_off_requests").select(
            "employee_id,start_date,end_date,status,type,notes")
            .eq("org_id", org_id).eq("status", "approved")
            .lte("start_date", end).gte("end_date", start).limit(5000).execute().data) or []
    except Exception:
        timeoff = []

    # Canonicalize employee_id -> the BUSINESS id across all three sources before joining. A lookup
    # failure just means no aliasing (rows pass through with raw ids) rather than a 500.
    try:
        employees = (client.table("employees").select("id,employee_id").eq("org_id", org_id).execute().data) or []
    except Exception:
        employees = []
    alias = _business_id_alias_map(employees)

    def _canon(rows):
        out = []
        for r in rows:
            raw = r.get("employee_id")
            if raw in (None, ""):
                out.append(r)
                continue
            canon = alias.get(str(raw), raw)
            out.append({**r, "employee_id": canon} if canon != raw else r)
        return out

    shifts, punches, timeoff = _canon(shifts), _canon(punches), _canon(timeoff)
    cfg, available = _attn.get_tenant_attendance_config(org_id, client)
    tz = _biz_tz_for(org_id)
    now = datetime.now(timezone.utc)
    # Resolve EACH store's own timezone (migration 851) so a multi-timezone tenant's shifts are
    # evaluated + displayed in the STORE's local time (a Chicago store's 09:45 is Central), not the
    # tenant default. `tz` remains the per-store fallback. Fixes the Accountability review showing
    # cross-timezone stores' clock-ins in the wrong zone (owner-reported 2026-08-20).
    _stores = {s.get("store_code") for s in shifts if s.get("store_code")}
    _stores |= {p.get("store_code") for p in punches if p.get("store_code")}
    store_tz = {}
    for _sc in _stores:
        try:
            store_tz[_sc] = _biz_tz_for_store(org_id, _sc)
        except Exception:
            pass
    rows = _attn.compute_attendance_exceptions(shifts, punches, timeoff, cfg, now, tz, store_tz=store_tz)
    # `punches` comes back so the geofence COVERAGE tally is counted off the same rows the engine
    # judged, rather than a second fetch that could disagree with it.
    return rows, cfg, available, limit_hit, punches


@router.get("/timeclock/attendance-exceptions")
def attendance_exceptions(start: str = "", end: str = "", authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Attendance Exceptions for [start, end] (inclusive both ends, matching /timeclock/list's own
    convention — `shift_date`/`work_date` are already business-local, per BUSINESS_TZ at write time).

    RULE FIVE: only the date range triggers this fetch — store/market/rep/exception-type filtering is
    client-side over this already org+span-scoped response, the SAME established pattern the Time
    Clock page itself already uses (see that page's own 2026-07-27 race-fix writeup)."""
    if not (start and end):
        raise HTTPException(400, "start and end are required")
    client = sb()
    rows, cfg, available, limit_hit, punches = _attendance_rows_for_range(org_id, start, end, client)

    # RBAC store-span narrowing — same posture/keyset as GET /shifts, GET /stores, GET /timeclock/list.
    ks = scope_keyset(authorization, org_id)
    if ks is not None:
        rows = [r for r in rows if in_keyset(ks, r.get("store_code"))]

    counts: dict = {}
    for r in rows:
        counts[r["exception_type"]] = counts.get(r["exception_type"], 0) + 1
    # HONESTY beside the flags (mig 1112). "3 punches off-site" next to 900 that could not be judged
    # at all is a true number telling a false story, so the board is handed WHY: the per-end tally of
    # stored decisions, the tenant's policy, and how many of its stores carry a map pin. A manager
    # reading a small number can see whether it is small because people are where they should be or
    # because nothing was pinned.
    geo_cfg, geo_available = _punch_geo_config(org_id)
    return {"available": available, "config": cfg, "rows": rows, "counts": counts,
            "limit_hit": limit_hit,
            "geo": {"available": geo_available and _punch_geo_present(),
                    "config": geo_cfg,
                    "exception_types": _attn.OFF_SITE_EXCEPTION_TYPES,
                    "pinned_stores": _pinned_store_summary(org_id),
                    "coverage": _sgeo.punch_geo_coverage(punches)}}


@router.get("/accountability")
def accountability(start: str, end: str, authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Accountability lens (B) — per-employee attendance PATTERNS over [start, end], flagged against policy
    thresholds, with POSITIVE coaching recommendations. Reuses the attendance-exceptions engine and its
    policy config (the persistent 'handbook'). Surfaces patterns for a manager to have a supportive
    conversation about — it never proposes discipline or termination; the manager decides."""
    from app.modules.storeops import accountability as _acc
    if not (start and end):
        raise HTTPException(400, "start and end are required")
    exc = attendance_exceptions(start=start, end=end, authorization=authorization, org_id=org_id)
    rows = exc.get("rows") or []
    # total scheduled shifts per employee in the window (denominator for the rates), RBAC-narrowed the
    # same way the exception rows already are.
    ks = scope_keyset(authorization, org_id)
    shifts = (sb().table("shifts").select("employee_name,store_code").eq("org_id", org_id)
              .eq("is_deleted", False).gte("shift_date", start).lte("shift_date", end)
              .limit(50000).execute().data) or []
    counts = {}
    for s in shifts:
        if ks is not None and not in_keyset(ks, s.get("store_code")):
            continue
        k = str(s.get("employee_name") or "").strip().upper()
        if k:
            counts[k] = counts.get(k, 0) + 1
    res = _acc.aggregate(rows, counts)
    return {"start": start, "end": end, "config": exc.get("config"), "limit_hit": exc.get("limit_hit"), **res}


# ── tenant-level thresholds for the report above (RULE TWO admin UI) ──────────────────────────────
@router.get("/timeclock/attendance-config")
def get_attendance_config(authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Current org thresholds for Attendance Exceptions, always a full usable config (defaults when
    migration 421 hasn't run yet — see attendance_exceptions.get_tenant_attendance_config)."""
    cfg, available = _attn.get_tenant_attendance_config(org_id, sb())
    return {"config": cfg, "available": available}


@router.put("/timeclock/attendance-config")
def set_attendance_config(body: dict, authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Manager/admin only. Persists the 5 attendance-exception thresholds (RULE TWO). Values are
    clamped the same way `attendance_exceptions.resolve_config` clamps them (never negative, mode
    restricted to label/suppress) before being written, so a bad payload can't corrupt the config row."""
    mgr = _require_manager(authorization, org_id)
    org_id = mgr.get("org_id") or org_id
    cfg = _attn.resolve_config(body)
    try:
        sb().table("tenants").update({
            "attendance_late_grace_min": cfg["late_grace_min"],
            "attendance_early_leave_grace_min": cfg["early_leave_grace_min"],
            "attendance_noshow_grace_min": cfg["noshow_grace_min"],
            "attendance_coverage_overlap_min": cfg["coverage_overlap_min"],
            "attendance_timeoff_mode": cfg["timeoff_mode"],
        }).eq("org_id", org_id).execute()
    except Exception:
        raise HTTPException(400, "Couldn't save the setting — is migration 421 applied?")
    return {"ok": True, "config": cfg}


# ── THE GEOFENCE: the tenant's policy, and each store's map pin (mig 1112) ───────────────────────
#
# RULE TWO. The radius, the accuracy limit and the switch are POLICY and live as per-org config rows
# with house defaults. The PIN is the tenant's own declaration of where its store is and has no
# default at all: an unpinned store answers "could not verify", never another tenant's coordinates.
def _pinned_store_summary(org_id):
    """How many of this tenant's ACTIVE stores carry a map pin → `{pinned, total}`.

    The honest denominator for the board. Until a store is pinned no punch at it can be judged, so a
    board reporting zero off-site punches is reporting coverage, not compliance, and has to say so."""
    try:
        rows = (sb().table("stores").select("store_code,is_active,geo_lat,geo_lng")
                .eq("org_id", org_id).limit(1000).execute().data) or []
    except Exception:
        return {"pinned": 0, "total": 0, "available": False}
    active = [r for r in rows if r.get("is_active") is not False]
    return {"pinned": sum(1 for r in active if _sgeo.store_pin(r) is not None),
            "total": len(active), "available": True}


@router.get("/timeclock/geo-config")
def get_punch_geo_config(authorization: str = Header(default=""), org_id: str = ORG_ID):
    """This tenant's punch-geofence policy, always a full usable config (house defaults when
    migration 1112 has not run — the same posture GET /timeclock/attendance-config takes for 421).

    `available` is false until the migration lands, which is what the settings panel reads to explain
    that saving is not possible yet rather than offering a control that 400s."""
    cfg, available = _punch_geo_config(org_id)
    return {"config": cfg, "available": bool(available and _punch_geo_present()),
            "stores": _pinned_store_summary(org_id),
            "exception_types": _attn.OFF_SITE_EXCEPTION_TYPES}


@router.put("/timeclock/geo-config")
def set_punch_geo_config(body: dict, authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Manager/admin only (a tenant-wide setting, the same gate PUT /timeclock/attendance-config has).

    Values are resolved by `store_geofence.resolve_config` — the SAME resolver the punch path reads
    through — so a junk payload cannot write a fence the judging code would then obey."""
    mgr = _require_manager(authorization, org_id)
    org_id = mgr.get("org_id") or org_id
    cfg, _ = _sgeo.resolve_config(body)
    if not _punch_geo_present():
        raise HTTPException(400, "Couldn't save the setting — is migration 1112 applied?")
    try:
        sb().table("tenants").update(dict(cfg)).eq("org_id", org_id).execute()
    except Exception:
        raise HTTPException(400, "Couldn't save the setting — is migration 1112 applied?")
    return {"ok": True, "config": cfg}


@router.get("/stores/geo-pins")
def list_store_geo_pins(authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Every store this caller may see, with its pin and the fence that would apply to it.

    RBAC-narrowed on the SAME keyset every other store-span read here uses, so a DM sees the stores
    they are responsible for and not the tenant's whole estate."""
    try:
        # DELIBERATELY NO `market`. Nothing on this surface groups or filters by market, and
        # `stores.market` is one of the TWO market vocabularies that are known to diverge (index
        # §13): a read of it that no caller needs is a third resolution site waiting to happen.
        # A caller that ever does need market here resolves it through `app.core.scope`, not here.
        rows = (sb().table("stores").select(
            "store_code,address,is_active,geo_lat,geo_lng,geofence_radius_m,"
            "geo_pin_source,geo_pinned_at,geo_pinned_by")
            .eq("org_id", org_id).limit(1000).execute().data) or []
    except Exception:
        return {"stores": [], "available": False,
                "message": "Store pins need migration 1112 applied before they can be set."}
    ks = scope_keyset(authorization, org_id)
    cfg, _ = _punch_geo_config(org_id)
    out = []
    for row in rows:
        if ks is not None and not in_keyset(ks, row.get("store_code")):
            continue
        pin = _sgeo.store_pin(row)
        out.append({**row, "pinned": pin is not None,
                    "effective_radius_m": (pin or {}).get("radius_m")
                                          or cfg["punch_geofence_radius_m"]})
    out.sort(key=lambda r: str(r.get("store_code") or ""))
    return {"stores": out, "available": True, "config": cfg}


class StoreGeoPinIn(LaxModel):
    geo_lat: Any = None
    geo_lng: Any = None
    geofence_radius_m: Any = None     # None/'' clears it -> the store inherits the tenant's radius
    clear: Any = None                 # true removes the pin entirely


@router.put("/stores/{store_code}/geo-pin")
def set_store_geo_pin(store_code: str, body: StoreGeoPinIn,
                      authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Declare where a store IS. Manager/admin only, and audited (`geo_pinned_by` / `geo_pinned_at`):
    moving a pin changes who gets flagged, so it is never an anonymous edit.

    A pin is BOTH coordinates or NEITHER — half a pin is the shape that silently places a store on
    the prime meridian, and it is refused here as well as by the database's own CHECK. The
    coordinates are parsed by `core.geo`, so a junk latitude is a 400 and never a stored 0.0."""
    mgr = _require_manager(authorization, org_id)
    org_id = mgr.get("org_id") or org_id
    if not _punch_geo_present():
        raise HTTPException(400, "Store pins need migration 1112 applied first.")
    code = _norm_store(store_code)
    rows = (sb().table("stores").select("id,store_code").eq("org_id", org_id)
            .limit(1000).execute().data) or []
    match = next((r for r in rows if _norm_store(r.get("store_code")) == code), None)
    if match is None:
        # Org-scoped by construction: another tenant's store simply is not in `rows`, so it reads as
        # "no such store" rather than being pinned from this tenant's request.
        raise HTTPException(404, f"No store {store_code} in this organisation.")

    if body.clear:
        upd = {"geo_lat": None, "geo_lng": None, "geo_pin_source": None,
               "geo_pinned_at": datetime.now(timezone.utc).isoformat(),
               "geo_pinned_by": mgr.get("email") or mgr.get("employee_id") or "manager"}
    else:
        from app.modules.core import geo as _geo
        lat, lng = _geo.parse_lat(body.geo_lat), _geo.parse_lng(body.geo_lng)
        if lat is None or lng is None:
            raise HTTPException(400, "A pin needs both a latitude and a longitude, each a real "
                                     "coordinate. Nothing was saved.")
        upd = {"geo_lat": lat, "geo_lng": lng, "geo_pin_source": "manual",
               "geo_pinned_at": datetime.now(timezone.utc).isoformat(),
               "geo_pinned_by": mgr.get("email") or mgr.get("employee_id") or "manager"}
    radius = body.geofence_radius_m
    upd["geofence_radius_m"] = None if radius in (None, "") else _geofence_radius_or_400(radius)
    try:
        sb().table("stores").update(upd).eq("id", match["id"]).execute()
    except Exception:
        raise HTTPException(400, "Couldn't save the pin — is migration 1112 applied?")
    # A pin changes which punches get flagged, so the cached lookup must not keep serving the old
    # one. Cleared for every tenant rather than one key: the cache is tiny and a stale fence is not.
    _STORE_PIN_CACHE.clear()
    return {"ok": True, "store_code": match.get("store_code"),
            "pin": _sgeo.store_pin({**upd}), "pinned": not bool(body.clear)}


def _geofence_radius_or_400(value):
    """A per-store radius, or a 400 saying why. Clamped by `core.geo.clamp_radius`, so the stored
    value is always one the judging code will actually obey — a silently-clamped 5 m fence that the
    panel displayed as 5 would be a setting nobody could trust."""
    from app.modules.core import geo as _geo
    try:
        asked = int(float(value))
    except (TypeError, ValueError):
        raise HTTPException(400, "A store's fence radius must be a number of metres.")
    clamped = _geo.clamp_radius(asked)
    if clamped != asked:
        raise HTTPException(400, f"A store's fence must be between {_geo.MIN_RADIUS_M} m and "
                                 f"{_geo.MAX_RADIUS_M} m.")
    return clamped


# ══════════════════════════════════════════════════════════════════════════════════════════════════
# ACCOUNTABILITY — morning lateness alerts (owner directive 2026-08-18). Every morning at the tenant's
# configured time (default 10:30 tenant-local), email every manager ABOVE the DM a lateness digest for
# the CURRENT PAY PERIOD, and email the immediate DM a corrective-action-plan (CAP) email for every
# employee late THAT DAY (with their pay-period late count). Config lives on storeops.tenants
# (migration 433), default OFF. The pure planning/HTML lives in accountability_alerts.py.
# ══════════════════════════════════════════════════════════════════════════════════════════════════
def _lateness_alert_config(org_id, client=None):
    """(enabled, send_time 'HH:MM') for the tenant — graceful defaults when migration 433 hasn't run."""
    client = client or sb()
    try:
        rows = (client.table("tenants").select("lateness_alerts_enabled,lateness_alert_time")
                .eq("org_id", org_id).limit(1).execute().data) or []
        r = rows[0] if rows else {}
        return bool(r.get("lateness_alerts_enabled")), (r.get("lateness_alert_time") or "10:30")
    except Exception:
        return False, "10:30"


def _current_pay_period_bounds(tenant_row, ref_date):
    """[start_iso, end_iso] of the pay period containing ref_date, from the SAME core helper the
    tenant-settings / payroll boards use (core.router.pay_period_for over storeops.tenants config) —
    never a new pay-period definition."""
    from app.modules.core.router import pay_period_for, _pp_settings
    pp = pay_period_for(_pp_settings(tenant_row or {}), ref_date)
    return pp["start"], pp["end"]


def _period_label(start_iso, end_iso):
    from datetime import date as _d
    try:
        s, e = _d.fromisoformat(start_iso), _d.fromisoformat(end_iso)
        if (s.year, s.month) == (e.year, e.month):
            return f"{s.strftime('%b')} {s.day}–{e.day}, {e.year}"
        return f"{s.strftime('%b')} {s.day} – {e.strftime('%b')} {e.day}, {e.year}"
    except Exception:
        return f"{start_iso} – {end_iso}"


# THE SEND RECORD LIVES IN ONE PLACE: `storeops/alert_log.py`, reached through
# `notify/digest_delivery.py`. The two wrappers that used to sit here (`_lateness_already_sent` /
# `_lateness_record_sent`) are gone: they recorded a send without saying which channel carried it,
# which is the defect migration 1051 removes (owner decision 2026-10-04, "fix it properly"). Six
# sweeps imported them; all six now dereference the one home, and no second name for the fact is
# left for a later change to reach for.


def _lateness_late_records(client, org_id, start, end, today):
    """Per-store late records for [start, end] (the pay period, capped at today): one per (employee,
    store) with the employee's pay-period late count, their late incidents, and whether they were late
    TODAY. Reuses the shared attendance engine + accountability.aggregate — no new lateness logic."""
    from app.modules.storeops import accountability as _acc
    rows, _cfg, _av, _lh, _punches = _attendance_rows_for_range(org_id, start, end, client)
    agg = _acc.aggregate(rows, {})
    out = []
    for e in agg["employees"]:
        if (e.get("late") or 0) <= 0:
            continue
        by_store = {}
        for it in (e.get("incidents") or []):
            if it.get("late"):
                by_store.setdefault(it.get("store_code"), []).append(it)
        for store, inc in by_store.items():
            today_inc = next((x for x in inc if str(x.get("work_date"))[:10] == today), None)
            out.append({"store_code": store, "employee": e.get("employee"), "employee_id": e.get("employee_id"),
                        "late_count": e.get("late"), "incidents": inc,
                        "late_today": today_inc is not None, "today_incident": today_inc})
    return out


async def _run_lateness_alerts(org_id_filter=None, respect_time=True, respect_enabled=True, dry_run=False):
    """The morning lateness sweep. Iterates tenants; for each enabled tenant at/after its send time,
    computes current-pay-period lateness, resolves the org hierarchy per store, plans the manager
    summaries + DM CAP emails, and sends them (deduped via storeops.alert_log). NEVER raises."""
    from app.modules.storeops import accountability_alerts as _ala
    from app.modules.notify.channels import email_resend
    from app.modules.notify import digest_delivery as _delivery
    client = sb()
    try:
        tenants = (client.table("tenants").select("*").execute().data) or []
    except Exception:
        tenants = []
    if org_id_filter:
        tenants = [t for t in tenants if str(t.get("org_id")) == str(org_id_filter)]
    email_ok = email_resend.is_configured()
    results = []
    for t in tenants:
        oid = t.get("org_id")
        if respect_enabled and not bool(t.get("lateness_alerts_enabled")):
            continue
        send_time = (t.get("lateness_alert_time") or "10:30")
        now_local = datetime.now(timezone.utc).astimezone(_biz_tz_for(oid))
        today = now_local.date().isoformat()
        if respect_time and now_local.strftime("%H:%M") < send_time:
            continue   # not yet due this tick (HH:MM compare — see migration 433)
        start, end = _current_pay_period_bounds(t, now_local.date())
        rng_end = today if today < end else end
        recs = _lateness_late_records(client, oid, start, rng_end, today)
        if not recs:
            if not dry_run:
                _lateness_mark_run(client, oid, today, "no lateness")
            results.append({"org_id": oid, "sent": 0, "skipped": 0, "late_employees": 0})
            continue
        stores = {r["store_code"] for r in recs if r.get("store_code")}
        hierarchy = {s: _managers_above_dm(oid, s) for s in stores}
        plan = _ala.plan_emails(recs, hierarchy, today, _period_label(start, end))
        sent = skipped = 0
        planned = []
        # Delivery and the per-channel record live in ONE home (notify/digest_delivery.py). This
        # sweep is email-only, so the record simply says so; when a second channel is added here it
        # inherits the retry rule rather than re-implementing it.
        carried = _alert_log.sent_pairs(client, oid, ("lateness_am", "lateness_cap"))
        for spec in plan["summaries"] + plan["caps"]:
            scope = "lateness_am" if spec["kind"] == "manager_summary" else "lateness_cap"
            row = await _delivery.deliver_recipient(
                client, oid, scope, addresses={"email": spec["to"]},
                items=[{"ref_key": spec["dedupe_key"]}], carried=carried,
                channels_ok={"email": email_ok, "whatsapp": False},
                build=lambda _n, _i, _sp=spec: {"subject": _sp["subject"], "html": _sp["html"]},
                to_name=spec.get("to_name"), wa_filename="lateness.txt", dry_run=dry_run)
            planned.append({"kind": spec["kind"], "to": spec["to"], "to_name": spec.get("to_name"),
                            "subject": spec["subject"], "already_sent": row["already_sent"]})
            if row["already_sent"]:
                skipped += 1
            elif row.get("delivered"):
                sent += 1
        if not dry_run:
            _lateness_mark_run(client, oid, today, f"sent {sent}, skipped {skipped}, {len(recs)} late record(s)")
        results.append({"org_id": oid, "sent": sent, "skipped": skipped, "late_employees": len(recs),
                        "email_configured": email_ok, "planned": planned if dry_run else None})
    return {"ran": len(results), "dry_run": dry_run, "results": results}


def _lateness_mark_run(client, org_id, today, detail):
    try:
        client.table("tenants").update({"lateness_alert_last_run": datetime.now(timezone.utc).isoformat(),
                                        "lateness_alert_last_detail": f"{today}: {detail}"}).eq("org_id", org_id).execute()
    except Exception:
        pass


@router.get("/accountability/alert-config")
def get_lateness_alert_config(authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Morning lateness-alert config for the tenant (enabled + send time), plus last-run bookkeeping.
    Any manager may view; the PUT is manager/admin only."""
    client = sb()
    try:
        rows = (client.table("tenants").select(
            "lateness_alerts_enabled,lateness_alert_time,lateness_alert_last_run,lateness_alert_last_detail")
            .eq("org_id", org_id).limit(1).execute().data) or []
        r = rows[0] if rows else {}
        return {"enabled": bool(r.get("lateness_alerts_enabled")),
                "send_time": r.get("lateness_alert_time") or "10:30",
                "last_run": r.get("lateness_alert_last_run"), "last_detail": r.get("lateness_alert_last_detail"),
                "available": True}
    except Exception:
        return {"enabled": False, "send_time": "10:30", "last_run": None, "last_detail": None, "available": False}


class LatenessAlertConfigIn(LaxModel):
    enabled: Any = None
    send_time: Any = None


@router.put("/accountability/alert-config")
def put_lateness_alert_config(body: LatenessAlertConfigIn, authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Manager/admin only. Turn the morning lateness alerts on/off and set the send time (HH:MM,
    tenant-local; default 10:30)."""
    mgr = _require_manager(authorization, org_id)
    org_id = mgr.get("org_id") or org_id
    upd = {}
    sent = body.model_fields_set
    if "enabled" in sent:
        upd["lateness_alerts_enabled"] = bool(body.enabled)
    if "send_time" in sent:
        st = str(body.send_time or "").strip()
        import re as _re
        if not _re.match(r"^([01]\d|2[0-3]):[0-5]\d$", st):
            raise HTTPException(400, "send_time must be HH:MM (24-hour), e.g. 10:30")
        upd["lateness_alert_time"] = st
    if not upd:
        raise HTTPException(400, "Nothing to update — send `enabled` and/or `send_time`.")
    try:
        sb().table("tenants").update(upd).eq("org_id", org_id).execute()
    except Exception:
        raise HTTPException(400, "Couldn't save — is migration 433 applied?")
    return get_lateness_alert_config(authorization=authorization, org_id=org_id)


@router.post("/accountability/alerts/run-due")
async def lateness_alerts_run_due(x_notify_secret: str = Header(default="")):
    """Secret-gated pg_cron entrypoint (hourly). Fires the morning lateness alerts for every enabled
    tenant at/after its send time; deduped so it sends once per day. See migration 433 for the cron."""
    if not verify_notify_secret(x_notify_secret):
        raise HTTPException(403, "forbidden")
    return await _run_lateness_alerts(respect_time=True, respect_enabled=True, dry_run=False)


@router.post("/accountability/alerts/run-now")
async def lateness_alerts_run_now(send: bool = False, authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Manager/admin manual trigger for THIS tenant, bypassing the time gate. Defaults to a DRY RUN
    (returns exactly who WOULD be emailed and what, sending nothing) — pass ?send=true to actually
    send. Dedupe is always honored, so a real send won't duplicate the morning run."""
    mgr = _require_manager(authorization, org_id)
    org_id = mgr.get("org_id") or org_id
    return await _run_lateness_alerts(org_id_filter=org_id, respect_time=False, respect_enabled=False,
                                      dry_run=(not send))


_CHARGEBACK_REASON_LABELS = {
    "missed_closing": "Missed store closing",
    "missed_dm_verify": "Missed DM store-visit verification",
}


def _chargeback_reason_label(reason, policy_labels=None):
    """Plain-language label for a chargeback reason. Prefers a management-set
    commcalc.ops_chargeback_policy.label override for the org (2026-07-22 owner follow-up — pass the
    ONE-per-request map from _chargeback_policy_labels, never re-fetched per row), falling back to
    the code default map when no override is configured for that reason."""
    if policy_labels and policy_labels.get(reason):
        return policy_labels[reason]
    return _CHARGEBACK_REASON_LABELS.get(str(reason or ""), str(reason or "Chargeback").replace("_", " ").title())


@router.get("/my-chargebacks")
def my_chargebacks(authorization: str = Header(default=""), org_id: str = ORG_ID):
    """The SIGNED-IN employee's own commcalc.ops_chargeback rows — identity comes from the auth
    token (SAME rule as every other self-view endpoint here: /timeclock/status, /timeclock/face…),
    NEVER a client-supplied employee_id. Every reason (payroll or commission-side), for the
    Employee Dashboard's "My Chargebacks" card. Degrades to an empty list if the table isn't there
    yet (mod-retail-ops' migration, parallel parked branch). Passes through the CASCADE-settlement
    fields (parent_id, covered_amount — retail-ops schema v2, 2026-07-22) when present so the card
    can show "$X from commission" / overflow-origin context; both are simply absent pre-migration."""
    org_id, employee_id = _caller_identity(authorization)
    ids, _name = _emp_id_variants(org_id, employee_id)
    try:
        rows = (get_supabase().schema("commcalc").table("ops_chargeback").select("*")
                .eq("org_id", org_id).in_("employee_id", list(ids))
                .order("incident_date", desc=True).limit(500).execute().data) or []
    except Exception:
        return {"items": []}
    policy_labels = _chargeback_policy_labels(org_id)
    items = [{
        "id": r.get("id"),
        "reason": r.get("reason"),
        "reason_label": _chargeback_reason_label(r.get("reason"), policy_labels),
        "store_code": r.get("store_code"),
        "incident_date": r.get("incident_date"),
        "amount": r.get("amount"),
        "status": r.get("status"),
        "applied_to": r.get("applied_to"),
        "parent_id": r.get("parent_id"),
        "covered_amount": r.get("covered_amount"),
    } for r in rows]
    return {"items": items}


# ── kiosk clock-in config (configurable face-match sensitivity) ───────────────────────────────
@router.get("/timeclock/config")
def timeclock_config(authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Kiosk clock-in config for the caller's tenant. face_match_threshold = the face-api Euclidean-distance
    cutoff; HIGHER = looser = fewer false rejects for the same rep. Any authed user may read. Default 0.60
    (face-api's own default) when unset or migration 112 hasn't run. Set it on the Failure Logs page."""
    thr = None
    try:
        t = (sb().table("tenants").select("face_match_threshold").eq("org_id", org_id).limit(1).execute().data) or []
        if t:
            thr = t[0].get("face_match_threshold")
    except Exception:
        thr = None
    try:
        thr = float(thr) if thr is not None else 0.60
    except (TypeError, ValueError):
        thr = 0.60
    # clamp to the same safe band the setter enforces
    thr = max(0.45, min(0.72, thr))
    # FACE RECOGNITION ENABLEMENT (owner directive 2026-08-09, migration 420) — resolved for THIS
    # caller: tenant master switch, then their own consent/assignment. The kiosk reads this and skips
    # the entire face-api path (photo-only clock-in, the non-biometric alternative the security plan's
    # Phase 9.3 asks for) when it is false. The backend enforces the SAME answer on the enroll and
    # descriptor endpoints, so a stale kiosk bundle can never keep capturing biometrics after the
    # switch goes off. Identity is best-effort: an unresolvable caller gets the TENANT-level answer
    # with no per-employee assignment applied (still fail-closed when the tenant is off).
    try:
        face_org, face_emp = _caller_identity(authorization)
    except Exception:
        face_org, face_emp = org_id, None
    gate = _face_gate(face_org, face_emp)
    return {"face_match_threshold": thr, **_face_flags(gate)}


# ════════════════════════════════════════════════════════════════════════════════════════════════
# FACE-RECOGNITION SETTINGS (owner directive 2026-08-09, migration 420): OFF for every tenant, with a
# master switch to turn it back on later, a per-employee assignment, and a consent record stamped
# across the whole roster at the moment the switch goes ON ("as if the consent has been signed by all
# employees" — recorded as a dated per-employee row, never a silent assumption).
# ════════════════════════════════════════════════════════════════════════════════════════════════
@router.get("/timeclock/face-config")
def get_face_config(authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Tenant switch + the per-employee assignment/consent roster, for the Time Clock page's
    ⚙ Face Recognition panel and the HR “Employees & Pay” tab. Any signed-in caller may read (same
    posture as GET /timeclock/config and /timeclock/lunch-config — it exposes no biometric data, only
    whether the feature is on). `available=False` whenever migration 420 hasn't run on this tenant."""
    client = sb()
    tenant_cfg, available = _face.get_tenant_face_config(org_id, client)
    rows, roster_available = _face.get_employee_face_rows(org_id, client)
    # How many biometric templates are currently STORED (they are kept, not deleted, while the feature
    # is off — that is what makes re-enabling instant instead of a re-enrollment campaign). Shown in
    # the panel so the retention question stays visible rather than invisible.
    try:
        enrolled = len((client.table("face_descriptors").select("employee_id")
                        .eq("org_id", org_id).limit(10000).execute().data) or [])
    except Exception:
        enrolled = 0
    return {"available": bool(available and roster_available), "tenant": tenant_cfg,
            "summary": _face.consent_summary(rows), "enrolled_templates": enrolled,
            "employees": [{"employee_id": eid,
                           "face_recognition_enabled": r.get("face_recognition_enabled"),
                           "face_consent_status": r.get("face_consent_status"),
                           "face_consent_at": r.get("face_consent_at"),
                           "face_consent_source": r.get("face_consent_source")}
                          for eid, r in rows.items()]}


@router.put("/timeclock/face-config")
def set_face_config(body: dict, authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Manager/admin only (same gate as PUT /timeclock/lunch-config — a tenant-wide toggle, not a
    single-row edit). Body: {enabled?, default_for_employees?}.

    Turning `enabled` ON is what stamps the owner's “consent signed by all employees” across the
    roster: every employee with NO consent record gets status='signed', a real timestamp, and
    source='assumed_on_enable'. An employee already recorded as 'declined' is deliberately never
    overwritten — a refusal has to survive the switch being toggled off and on again."""
    mgr = _require_manager(authorization, org_id)
    org_id = mgr.get("org_id") or org_id
    client = sb()
    before, available = _face.get_tenant_face_config(org_id, client)
    if not available:
        raise HTTPException(400, "Face-recognition settings aren't set up on this tenant yet (migration 420).")
    upd, turning_on = {}, False
    if "enabled" in body:
        want = bool(body["enabled"])
        upd["face_recognition_enabled"] = want
        turning_on = want and not before.get("enabled")
        if turning_on:
            upd["face_recognition_enabled_at"] = datetime.now(timezone.utc).isoformat()
            upd["face_recognition_enabled_by"] = ((mgr.get("email") or "").strip() or None)
    if "default_for_employees" in body:
        upd["face_recognition_default_for_employees"] = bool(body["default_for_employees"])
    if not upd:
        raise HTTPException(400, "no valid fields to update")
    try:
        client.table("tenants").update(upd).eq("org_id", org_id).execute()
    except Exception:
        raise HTTPException(400, "Couldn't save the setting — is migration 420 applied?")
    # Best-effort by design: the switch is already flipped, and a stamping failure must not undo that
    # or 500 the request — it comes back as consent_stamped=None so the panel can say so out loud.
    stamped = _face.stamp_assumed_consent_for_all(org_id, client, who=mgr.get("email")) if turning_on else None
    after, _ = _face.get_tenant_face_config(org_id, client)
    return {"ok": True, "tenant": after, "consent_stamped": stamped}


@router.put("/employees/{emp_id}/face-config")
def set_employee_face_config(emp_id: str, body: dict, authorization: str = Header(default=""),
                             org_id: str = ORG_ID):
    """Per-employee ASSIGNMENT + consent record (“it should be assigned per employee”). Isolated from
    the generic PATCH /employees/{emp_id} for exactly the reason /lunch-config is: a tenant that hasn't
    run migration 420 can then never have an unrelated name/pay_rate save fail because of it.

    Body: {enabled: bool|null, consent: 'signed'|'declined'|null}. `enabled: null` = inherit the tenant
    default. `consent: null` clears the record back to “nothing recorded”. A 'declined' consent turns
    face recognition off for that person regardless of the assignment (face_recognition.py precedence)."""
    row = {}
    if "enabled" in body:
        row["face_recognition_enabled"] = None if body["enabled"] is None else bool(body["enabled"])
    if "consent" in body:
        c = body["consent"]
        if c is None:
            row.update({"face_consent_status": None, "face_consent_at": None, "face_consent_source": None})
        else:
            c = str(c).strip().lower()
            if c not in _face.CONSENT_STATUSES:
                raise HTTPException(400, f"consent must be one of {list(_face.CONSENT_STATUSES)} or null")
            who = (_who_for_log(authorization, org_id) or {}).get("email")
            src = _face.CONSENT_SOURCE_MANUAL if c == _face.CONSENT_SIGNED else _face.CONSENT_DECLINED
            # `consent_at` lets an admin record the date the employee ACTUALLY signed, rather than the
            # date somebody typed it in. This matters more than it looks: back-filling a real paper
            # release with today's timestamp would make the record show consent obtained AFTER the
            # template was collected — manufacturing the appearance of the exact 15(b) violation the
            # paperwork disproves. A future date is refused for the same reason, from the other side.
            _at = body.get("consent_at")
            if _at:
                try:
                    _parsed = datetime.fromisoformat(str(_at).replace("Z", "+00:00"))
                    if _parsed.tzinfo is None:
                        _parsed = _parsed.replace(tzinfo=timezone.utc)
                except Exception:
                    raise HTTPException(400, "consent_at must be a date or timestamp (e.g. 2026-07-01)")
                if _parsed > datetime.now(timezone.utc):
                    raise HTTPException(400, "consent_at cannot be in the future - consent has to "
                                             "precede the collection it authorizes")
                _when = _parsed.isoformat()
            else:
                _when = datetime.now(timezone.utc).isoformat()
            row.update({"face_consent_status": c,
                        "face_consent_at": _when,
                        "face_consent_source": (f"{src}:{who}"[:120] if who else src)})
    if not row:
        raise HTTPException(400, "no valid fields to update")
    try:
        r = sb().table("employees").update(row).eq("id", emp_id).eq("org_id", org_id).execute()
    except Exception:
        raise HTTPException(400, "Couldn't save the setting — is migration 420 applied?")
    if not r.data:
        raise HTTPException(404, "employee not found")
    saved = r.data[0]
    return {"ok": True, "employee_id": saved.get("employee_id"),
            "face_recognition_enabled": saved.get("face_recognition_enabled"),
            "face_consent_status": saved.get("face_consent_status"),
            "face_consent_at": saved.get("face_consent_at"),
            "face_consent_source": saved.get("face_consent_source")}


# ════════════════════════════════════════════════════════════════════════════════════════════════
# FACE-DESCRIPTOR RETENTION SCHEDULE + DELETION JOB (owner decision 2026-08-09, migration 422) —
# closes security-plan Phase 9.2. See docs/BIOMETRIC_RETENTION_POLICY.md (the written policy) and
# face_retention.py (the rule + degrade in full). "whichever is first" of: 90 days (tenant-configurable,
# ceilinged at 1095) after termination_date, or 1095 days (statutory, NEVER configurable) since the
# employee's last interaction with their own descriptor — plus an immediate employee-request path and
# an opt-in "purge everything while the tenant's face recognition is OFF" tenant setting.
# ════════════════════════════════════════════════════════════════════════════════════════════════
@router.get("/timeclock/face-retention/config")
def get_face_retention_config(authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Any signed-in caller may read (same posture as the other face-recognition config GETs — it
    exposes no biometric data, only the tenant's retention settings)."""
    cfg, available = _fret.get_tenant_retention_config(org_id, sb())
    return {"available": available, "tenant": cfg,
            "retention_days_default": _fret.FACE_RETENTION_DAYS_DEFAULT,
            "retention_days_max": _fret.STATUTORY_BACKSTOP_DAYS,
            "statutory_backstop_days": _fret.STATUTORY_BACKSTOP_DAYS}


@router.put("/timeclock/face-retention/config")
def set_face_retention_config(body: dict, authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Manager/admin only (same gate as PUT /timeclock/face-config — a tenant-wide compliance setting,
    not a single-row edit). Body: {retention_days?, purge_on_disable?}. `retention_days` is clamped to
    [1, 1095] server-side — RULE TWO's config table can never be pushed past the statutory ceiling.

    Flipping `purge_on_disable` ON while the tenant's face recognition is ALREADY off (or turning face
    recognition off while `purge_on_disable` is already on, via PUT /timeclock/face-config) fires the
    purge IMMEDIATELY — the owner's "opts to purge" is an action, not merely a future-sweep setting."""
    mgr = _require_manager(authorization, org_id)
    org_id = mgr.get("org_id") or org_id
    client = sb()
    before, available = _fret.get_tenant_retention_config(org_id, client)
    if not available:
        raise HTTPException(400, "Face-retention settings aren't set up on this tenant yet (migration 422).")
    upd = {}
    if "retention_days" in body:
        upd["face_retention_days"] = _fret.clamp_retention_days(body["retention_days"])
    if "purge_on_disable" in body:
        upd["face_recognition_purge_on_disable"] = bool(body["purge_on_disable"])
    if not upd:
        raise HTTPException(400, "no valid fields to update")
    try:
        client.table("tenants").update(upd).eq("org_id", org_id).execute()
    except Exception:
        raise HTTPException(400, "Couldn't save the setting — is migration 422 applied?")
    after, _ = _fret.get_tenant_retention_config(org_id, client)
    purge_result = None
    if after.get("purge_on_disable") and after.get("face_recognition_enabled") is False:
        purge_result = _fret.destroy(org_id, client, dry_run=False, destroyed_by=(mgr.get("email") or "system"))
    return {"ok": True, "tenant": after, "purge_result": purge_result}


class RunFaceRetentionIn(LaxModel):
    dry_run: Any = True


@router.post("/timeclock/face-retention/run")
def run_face_retention_now(body: Optional[RunFaceRetentionIn] = None,
                           authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Manager-triggered run for the caller's own tenant. `dry_run` defaults TRUE — report only,
    nothing destroyed (matches this codebase's dry-run-before-apply convention, e.g.
    POST /hr/onboarding/reconcile). Pass {"dry_run": false} to actually destroy what's due."""
    mgr = _require_manager(authorization, org_id)
    org_id = mgr.get("org_id") or org_id
    dry_run = (body.dry_run if body else True) is not False
    client = sb()
    computed = _fret.compute_due(org_id, client)
    return _fret.destroy(org_id, client, computed=computed, dry_run=dry_run,
                          destroyed_by=(mgr.get("email") or "system"))


@router.post("/timeclock/face-retention/run-due")
def face_retention_run_due(x_notify_secret: str = Header(default="")):
    """pg_cron entrypoint (guarded by NOTIFY_RUN_SECRET, same convention as
    /timeclock/force-clockout/run-due and /google-reviews/sweep/run-due) — runs the REAL (non-dry-run)
    destruction sweep across EVERY tenant. Schedule daily (see docs/handoffs/people.md OPERATOR
    ACTIONS — an operator must add the pg_cron schedule; this endpoint is inert until something calls
    it). Idempotent: a descriptor is destroyed at most once (the row is gone after)."""
    if not verify_notify_secret(x_notify_secret):
        raise HTTPException(403, "forbidden")
    client = sb()
    try:
        orgs = sorted({r.get("org_id") for r in
                       (client.table("tenants").select("org_id").execute().data or [])
                       if r.get("org_id")})
    except Exception:
        orgs = []
    results = []
    for oid in orgs:
        computed = _fret.compute_due(oid, client)
        r = _fret.destroy(oid, client, computed=computed, dry_run=False, destroyed_by="system:pg_cron")
        results.append({"org_id": oid, **{k: v for k, v in r.items() if k != "items"},
                        "employees_affected": len(r.get("items") or [])})
    return {"orgs_processed": len(orgs), "results": results}


@router.get("/timeclock/face-retention/log")
def get_face_retention_log(authorization: str = Header(default=""), org_id: str = ORG_ID, limit: int = 100):
    """The evidence view for the admin panel — org-scoped, most recent first."""
    mgr = _require_manager(authorization, org_id)
    org_id = mgr.get("org_id") or org_id
    return {"rows": _fret.recent_log(org_id, sb(), limit=limit)}


class FaceDeletionIn(LaxModel):
    note: str = ""


@router.post("/employees/{emp_id}/face-retention/request-deletion")
def request_face_deletion(emp_id: str, body: Optional[FaceDeletionIn] = None,
                          authorization: str = Header(default=""), org_id: str = ORG_ID):
    """BIPA gives an employee the right to demand destruction of their biometric data — this is that
    path: immediate, single-employee, logged with trigger='employee_request'. `emp_id` is the internal
    numeric id (matches PATCH /employees/{id}). Body: {note?} — record how/when the request was made;
    it becomes the audit row's `notes`."""
    mgr = _require_manager(authorization, org_id)
    org_id = mgr.get("org_id") or org_id
    client = sb()
    row = (client.table("employees").select("employee_id,name").eq("id", emp_id).eq("org_id", org_id)
           .limit(1).execute().data or [None])[0]
    if not row:
        raise HTTPException(404, "employee not found")
    note = ((body.note if body else "") or "").strip()
    return _fret.destroy_one_employee_request(
        org_id, row.get("employee_id"), row.get("name"), client,
        destroyed_by=(mgr.get("email") or "system"), note=(note or None))


# ════════════════════════════════════════════════════════════════════════════════════════════════
# LUNCH-BREAK AUTO-DEDUCTION CONFIG (owner directive 2026-07-27, Deliverable 3): a tenant-wide default
# {enabled, minutes, min_shift_hours} + a per-employee override {enabled, minutes} — see
# lunch_deduction.py for the full design (guard, precedence, degrade). RULE TWO: config table + admin
# UI, universal for every tenant, nothing hard-coded.
# ════════════════════════════════════════════════════════════════════════════════════════════════
@router.get("/timeclock/lunch-config")
def get_lunch_config_endpoint(authorization: str = Header(default=""), org_id: str = ORG_ID):
    """The tenant's lunch-deduction default + roster of per-employee overrides, for the Time Clock
    page's settings panel and the HR Employees & Pay tab. Any signed-in caller may read (matches
    GET /timeclock/config's posture). `available=False` (owner's stated default shown for reference
    only) whenever migration 418 hasn't run — see lunch_deduction.py DEGRADE."""
    tenant_cfg, overrides, available = _lunch_get_config(org_id, sb())
    return {"available": available, "tenant": tenant_cfg,
            "employee_overrides": [{"employee_id": eid, **v} for eid, v in overrides.items()]}


@router.put("/timeclock/lunch-config")
def set_lunch_config_endpoint(body: dict, authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Manager/admin only (matches PUT /timeoff-conflict-mode's posture — a tenant-wide toggle, not a
    single row edit). Body: {enabled?, minutes?, min_shift_hours?} — only provided keys change."""
    mgr = _require_manager(authorization, org_id)
    org_id = mgr.get("org_id") or org_id
    before, _ = _lunch_get_tenant_config(org_id, sb())
    upd = {}
    if "enabled" in body:
        upd["lunch_deduction_enabled"] = bool(body["enabled"])
    if "minutes" in body:
        try:
            upd["lunch_deduction_minutes"] = max(0, int(body["minutes"]))
        except (TypeError, ValueError):
            raise HTTPException(400, "minutes must be a non-negative integer")
    if "min_shift_hours" in body:
        try:
            upd["lunch_deduction_min_shift_hours"] = max(0.0, float(body["min_shift_hours"]))
        except (TypeError, ValueError):
            raise HTTPException(400, "min_shift_hours must be a non-negative number")
    if not upd:
        raise HTTPException(400, "no valid fields to update")
    try:
        sb().table("tenants").update(upd).eq("org_id", org_id).execute()
    except Exception:
        raise HTTPException(400, "Couldn't save the setting — is migration 418 applied?")
    who = _who_for_log(authorization, org_id)
    field_map = {"lunch_deduction_enabled": "enabled", "lunch_deduction_minutes": "minutes",
                 "lunch_deduction_min_shift_hours": "min_shift_hours"}
    for col, key in field_map.items():
        if col in upd and str(before.get(key)) != str(upd[col]):
            _log_payroll_change(org_id, field=col, entry_point="lunch_deduction_config",
                                 before=before.get(key), after=upd[col], source_table="tenants",
                                 who=who, reason="tenant default")
    after, _ = _lunch_get_tenant_config(org_id, sb())
    return {"ok": True, "tenant": after}


@router.put("/employees/{emp_id}/lunch-config")
def set_employee_lunch_config(emp_id: str, body: dict, authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Per-employee lunch-deduction override. Isolated from the generic PATCH /employees/{emp_id}
    (EMP_FIELDS) so a tenant that hasn't run migration 418 yet can NEVER 500 an unrelated name/pay_rate/
    home_store edit — this endpoint's own failure is caught and reported on its own. Same permission
    posture as pay_rate edits on that same endpoint (org-scoped only, no extra manager gate — pay is
    already editable from the same HR page this control lives on). Body: {enabled: bool|null, minutes:
    int|null} — null explicitly clears the override back to "inherit the tenant default"."""
    row = {}
    if "enabled" in body:
        row["lunch_deduction_enabled"] = None if body["enabled"] is None else bool(body["enabled"])
    if "minutes" in body:
        if body["minutes"] is None:
            row["lunch_deduction_minutes"] = None
        else:
            try:
                row["lunch_deduction_minutes"] = max(0, int(body["minutes"]))
            except (TypeError, ValueError):
                raise HTTPException(400, "minutes must be a non-negative integer or null")
    if not row:
        raise HTTPException(400, "no valid fields to update")
    try:
        _before_raw = (sb().table("employees").select("employee_id,name,lunch_deduction_enabled,lunch_deduction_minutes")
                       .eq("id", emp_id).eq("org_id", org_id).limit(1).execute().data or [None])[0]
        # Explicit copy BEFORE the update — a real PostgREST round-trip always returns a fresh dict, but
        # a test double (or any future client implementation) that aliases select() results by
        # reference would otherwise have this "before" snapshot silently mutated by the .update() call
        # below, making every diff compare a row to itself (the exact class of bug already caught once
        # in update_shift/save_week_as_template — see docs/handoffs/people.md).
        before = dict(_before_raw) if _before_raw is not None else None
        r = sb().table("employees").update(row).eq("id", emp_id).eq("org_id", org_id).execute()
    except Exception:
        raise HTTPException(400, "Couldn't save the setting — is migration 418 applied?")
    if not r.data:
        raise HTTPException(404, "employee not found")
    saved = r.data[0]
    if before is not None:
        who = _who_for_log(authorization, org_id)
        for col in ("lunch_deduction_enabled", "lunch_deduction_minutes"):
            if col in row and str(before.get(col)) != str(saved.get(col)):
                _log_payroll_change(org_id, field=col, entry_point="lunch_deduction_config", employee_row=saved,
                                     before=before.get(col), after=saved.get(col), source_table="employees",
                                     source_id=emp_id, who=who, reason="per-employee override")
    return {"ok": True, "employee_id": saved.get("employee_id"),
            "lunch_deduction_enabled": saved.get("lunch_deduction_enabled"),
            "lunch_deduction_minutes": saved.get("lunch_deduction_minutes")}


# ── face recognition (face-api.js 128-float descriptors) ──────────────────────────────────────
@router.get("/timeclock/face")
def get_face(authorization: str = Header(default=""), action: str = "", org_id: str = ORG_ID):
    """Registration status (and the descriptor itself when action=descriptor, for verify) for the
    SIGNED-IN employee — identity comes from the auth token."""
    org_id, employee_id = _caller_identity(authorization)
    # Migration 420: while face recognition is off for this employee the stored descriptor is NOT
    # handed out (biometric data leaves the table only for a purpose the feature is switched on for).
    # The registration state itself is still reported truthfully, so the admin panel can show that a
    # template exists and re-enabling won't need a re-enrollment.
    gate = _face_gate(org_id, employee_id)
    if action == "descriptor" and not gate["enabled"]:
        raise HTTPException(403, _FACE_OFF_MSG)
    rows = (sb().table("face_descriptors").select("*").eq("org_id", org_id)
            .eq("employee_id", employee_id).limit(1).execute().data) or []
    if not rows:
        return {"registered": False, **_face_flags(gate)}
    if action == "descriptor":
        return {"registered": True, "descriptor": rows[0].get("descriptor"), **_face_flags(gate)}
    return {"registered": True, "register_count": rows[0].get("register_count"), **_face_flags(gate)}


def _face_consent_ok(org_id: str, employee_id: str):
    """(ok, message). A face template may be stored only for an employee whose written release is on
    file and DATED AT OR BEFORE this moment — "we have consent now" is not evidence that consent
    preceded collection, and preceding is the whole of what 15(b) requires.

    Fails CLOSED on a read error or an un-run migration 420: if we cannot prove consent exists, we do
    not collect. That is the opposite of this codebase's usual degrade-open posture and it is
    deliberate — see the note at the call site."""
    try:
        rows = (sb().table("employees")
                .select("face_consent_status,face_consent_at")
                .eq("org_id", org_id).eq("employee_id", employee_id).limit(1).execute().data) or []
    except Exception:
        return (False, "Face enrollment is unavailable right now because your consent record could "
                       "not be read. Nothing was saved - please try again in a moment.")
    row = rows[0] if rows else {}
    if row.get("face_consent_status") != _face.CONSENT_SIGNED:
        return (False, "A signed biometric consent form must be on file before a face template can be "
                       "stored. Ask your manager to record your written release first.")
    at = row.get("face_consent_at")
    if not at:
        return (False, "Your consent record has no date on file, so it cannot show that consent came "
                       "before enrollment. Ask your manager to record the date you signed.")
    try:
        signed_at = datetime.fromisoformat(str(at).replace("Z", "+00:00"))
        if signed_at.tzinfo is None:
            signed_at = signed_at.replace(tzinfo=timezone.utc)
        if signed_at > datetime.now(timezone.utc):
            return (False, "Your consent record is dated in the future, so it cannot show that consent "
                           "came before enrollment. Ask your manager to correct the date.")
    except Exception:
        return (False, "Your consent record has an unreadable date. Ask your manager to re-record it.")
    return (True, "")


class SaveFaceIn(LaxModel):
    descriptor: Any = None


@router.post("/timeclock/face")
def save_face(body: SaveFaceIn, authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Save (or re-register) an averaged 128-float descriptor for the SIGNED-IN employee — identity
    comes from the auth token, so you can only enroll your own face."""
    org_id, employee_id = _caller_identity(authorization)
    # Migration 420 / owner directive 2026-08-09: NO new biometric template is captured while the
    # feature is off for this employee. Server-side, so a stale kiosk bundle still running the old
    # enroll-on-first-clock-in flow cannot create one after the switch was thrown.
    gate = _face_gate(org_id, employee_id)
    if not gate["enabled"]:
        raise HTTPException(403, _FACE_OFF_MSG)
    # CONSENT BEFORE COLLECTION (migration 424, BIPA 740 ILCS 14/15(b)). The feature being ON for this
    # employee is NOT consent. Until now the only consent-shaped check was `declined` (via
    # face_recognition.resolve_employee_face); an employee with NO consent record at all enrolled
    # freely — which is how all 77 descriptors on file as of 2026-08-09 came to have none.
    #
    # This is the readable half of the guarantee; migration 424's trigger is the half that actually
    # holds, because it binds every write path rather than this one endpoint. Both fail CLOSED: the
    # cost of a wrong refusal is one retry at a kiosk, the cost of a wrong acceptance is a per-person
    # statutory exposure that deleting the row afterwards does not undo.
    _consent_ok, _consent_why = _face_consent_ok(org_id, employee_id)
    if not _consent_ok:
        raise HTTPException(403, _consent_why)
    descriptor = body.descriptor
    if not isinstance(descriptor, list) or len(descriptor) != 128:
        raise HTTPException(400, "a 128-float descriptor is required")
    existing = (sb().table("face_descriptors").select("id,register_count").eq("org_id", org_id)
                .eq("employee_id", employee_id).limit(1).execute().data) or []
    now = datetime.now(timezone.utc).isoformat()
    if existing:
        sb().table("face_descriptors").update(
            {"descriptor": descriptor, "register_count": (existing[0].get("register_count") or 1) + 1,
             "updated_at": now}).eq("id", existing[0]["id"]).execute()
    else:
        sb().table("face_descriptors").insert(
            {"org_id": org_id, "employee_id": employee_id, "descriptor": descriptor,
             "register_count": 1, "registered_at": now, "updated_at": now}).execute()
    return {"ok": True, "employee_id": employee_id}


# ════════════════════════════════════════════════════════════════════════════════════════════════
# FORCED CLOCK-OUT AT SCHEDULED END + GRACE + SHIFT-EXTENSION (DM approval) WORKFLOW (migrations 086, 432)
# Owner-approved 2026-08-14: an open punch is auto-closed once now >= scheduled_end + GRACE, and the
# clock-out is STAMPED AT scheduled_end + GRACE (owner's explicit choice — not the bare scheduled end),
# flagged auto_clocked_out. An APPROVED shift-extension pushes the scheduled end later first. Time worked
# BEYOND end+grace needs a rep-initiated DM permission (migration 432) before it counts.
# ════════════════════════════════════════════════════════════════════════════════════════════════
# The grace window (minutes) added to the scheduled end for BOTH the trigger (fire only once now is past
# end+grace) AND the stamp (clock_out recorded at end+grace).
# Owner directive 2026-08-20 (helpdesk cluster TKT-1023/1026/1028/1031/1032/1036 — reps who "work until
# close" were being capped at scheduled_end+20m and having the extra time held DM-pending, read as
# "CLOCK OUT ISSUE"): widen to 3 hours. Within this window a rep's own clock-out now counts their FULL
# actual hours (the same-day cap at line ~3275 only fires PAST end+grace), and the unattended sweep
# becomes a rare last-resort cleanup instead of a daily event. TRADEOFF: when the sweep DOES fire on a
# genuinely forgotten punch, it still stamps at scheduled_end+grace, so a forgotten punch is credited up
# to 3h past schedule (was 20m) — accepted per the "widen the grace window" directive.
FORCE_CLOCKOUT_GRACE_MIN = 180


def _emp_id_variants(org_id, employee_id):
    """The set of ids a shift/extension for this employee might carry — the schedule stores the
    NUMERIC employees.id while the punch carries the BUSINESS employee_id (same mismatch the clock-in
    gate reconciles). Returns ({id-strings}, name).

    Gate-1 N1 fix (2026-07-27, MEDIUM, same class as payroll_identity.business_id_alias_map): this
    employee's own numeric id can collide with a DIFFERENT employee's own all-digit business
    employee_id (e.g. this employee's numeric id is 42, while some OTHER employee's business
    employee_id literally is "42"). Adding "42" as a variant unconditionally would pull that OTHER
    employee's shifts/timelog into THIS employee's result set. Guarded: the numeric id is added only
    when no OTHER employee in the org claims it as their own business employee_id."""
    ids = {str(employee_id)}
    name = None
    try:
        er = (sb().table("employees").select("id,name").eq("org_id", org_id)
              .eq("employee_id", employee_id).limit(1).execute().data) or []
        if er:
            numeric_s = str(er[0]["id"]) if er[0].get("id") is not None else None
            if numeric_s and numeric_s != str(employee_id):
                collision = (sb().table("employees").select("id").eq("org_id", org_id)
                             .eq("employee_id", numeric_s).limit(1).execute().data) or []
                if not collision:
                    ids.add(numeric_s)
            name = er[0].get("name")
    except Exception:
        pass
    return ids, name


def _biz_dt_utc(date_str, hhmm, org_id=None, store_code=None):
    """Combine a 'YYYY-MM-DD' + 'HH:MM' (business-local) into an aware UTC datetime, or None.
    When `store_code` is given the STORE's timezone is used (migration 851), so a shift's "19:00" is
    read in the store's own zone; without it, the tenant default. This is what makes the auto-clock-out
    sweep close a Chicago punch at 7 PM Central and an NY punch at 7 PM Eastern from the same code."""
    try:
        parts = str(hhmm).strip().split(":")
        h, m = int(parts[0]), int(parts[1])
        naive = datetime.fromisoformat(str(date_str)[:10] + f"T{h:02d}:{m:02d}:00")
        if org_id and store_code:
            tz = _biz_tz_for_store(org_id, store_code)
        elif org_id:
            tz = _biz_tz_for(org_id)
        else:
            tz = _BIZ_TZ
        return naive.replace(tzinfo=tz).astimezone(timezone.utc)
    except Exception:
        return None


def _approved_extension_end(org_id, id_variants, work_date):
    """The latest APPROVED extension end ('HH:MM') for this employee/day, or None."""
    try:
        rows = (sb().table("shift_extension").select("requested_end")
                .eq("org_id", org_id).eq("shift_date", str(work_date)[:10]).eq("status", "approved")
                .in_("employee_id", list(id_variants)).execute().data) or []
        ends = [r.get("requested_end") for r in rows if r.get("requested_end")]
        return max(ends) if ends else None
    except Exception:
        return None


def _scheduled_end_for_punch(org_id, punch):
    """The aware-UTC datetime an open punch should be auto-closed at: the matching shift's end_time
    (honoring an approved extension). None when the punch has no scheduled shift (leave it open)."""
    eid = punch.get("employee_id")
    wdate = punch.get("work_date")
    if not (eid and wdate):
        return None
    ids, _ = _emp_id_variants(org_id, eid)
    try:
        shifts = (sb().table("shifts").select("store_code,start_time,end_time")
                  .eq("org_id", org_id).eq("shift_date", str(wdate)[:10]).eq("is_deleted", False)
                  .in_("employee_id", list(ids)).execute().data) or []
    except Exception:
        shifts = []
    if not shifts:
        return None
    store = punch.get("store_code")
    same = [s for s in shifts if _norm_store(s.get("store_code")) == _norm_store(store)] or shifts
    s = max(same, key=lambda x: (x.get("end_time") or ""))
    end_hhmm = _approved_extension_end(org_id, ids, wdate) or s.get("end_time")
    if not end_hhmm:
        return None
    # Read the shift end in THIS STORE's zone (migration 851) — the fix for the multi-zone sweep bug.
    # Prefer the shift's own store_code, falling back to the punch's, then the tenant default.
    st = s.get("store_code") or store
    end_dt = _biz_dt_utc(wdate, end_hhmm, org_id, store_code=st)
    # Overnight shift (helpdesk clock-out cluster, 2026-08-20): a scheduled end at/before the shift's own
    # start crosses midnight (e.g. 18:00→00:30). _biz_dt_utc anchors BOTH to `wdate`, so the end lands ~a
    # day in the PAST — the sweep then force-closes the punch the instant it opens and clamps hours to 0
    # (out_at < clock_in). Roll the end forward one day so a wrap shift closes at its real end. A normal
    # daytime shift (end > start) is never touched.
    start_hhmm = s.get("start_time")
    if end_dt is not None and start_hhmm:
        start_dt = _biz_dt_utc(wdate, start_hhmm, org_id, store_code=st)
        if start_dt is not None and end_dt <= start_dt:
            end_dt = end_dt + timedelta(days=1)
    return end_dt


def _do_force_clockout(org_id=None, grace_min=FORCE_CLOCKOUT_GRACE_MIN, actor=None):
    """Close every open punch whose scheduled shift end + GRACE has passed, stamping the clock-out AT
    scheduled_end + grace (owner directive 2026-08-14 — NOT the bare scheduled end) and flagging the
    row auto_clocked_out. Punches with no scheduled shift are left open.

    A punch that STARTED at/after its own scheduled end is a SECOND session (a re-clock-in after an
    earlier auto-clock-out); it has no future scheduled end to close against, so the sweep leaves it
    open — its clock-out is the rep's own, and its DM-permission status (migration 432) governs pay.

    `actor` = a manager dict (from `_require_manager`) when a DM clicked "run now", or None for the
    unattended pg_cron sweep — either way every punch this closes stamps hours away from a raw
    clock-in/out diff, so it's logged to the Payroll Change Log (Deliverable 4, 2026-07-27) with the
    appropriate entry_point so the two triggers stay distinguishable on that page."""
    client = sb()
    q = client.table("timelog").select("*").is_("clock_out", "null")
    if org_id:
        q = q.eq("org_id", org_id)
    open_punches = q.execute().data or []
    now = datetime.now(timezone.utc)
    has432 = _timeclock_432_present()   # deploy-order safety: don't write auto_clocked_out pre-432
    closed = []
    for p in open_punches:
        oid = p.get("org_id") or ORG_ID
        end_dt = _scheduled_end_for_punch(oid, p)
        if not end_dt:
            continue
        stamp_at = end_dt + timedelta(minutes=grace_min)   # owner: stamp AT scheduled end + grace
        if now < stamp_at:
            continue  # still within the shift + grace
        try:
            ci = datetime.fromisoformat(str(p["clock_in"]).replace("Z", "+00:00"))
        except Exception:
            ci = None
        # A re-clock-in second session starts after the scheduled end — never force it back to end+grace
        # (that would be BEFORE its own clock-in). Leave it open for the rep / its permission to resolve.
        if ci is not None and ci >= end_dt:
            continue
        try:
            hours = round((stamp_at - ci).total_seconds() / 3600.0, 2) if ci is not None else None
            if hours is not None and hours < 0:
                hours = 0.0
        except Exception:
            hours = None
        note = ((p.get("notes") or "") + " | auto clock-out at scheduled end + grace (system)").strip(" |")
        sweep_upd = {"clock_out": stamp_at.isoformat(), "hours": hours, "notes": note}
        if has432:   # only stamp the new flag once migration 432 has added the column
            sweep_upd["auto_clocked_out"] = True
        try:
            client.table("timelog").update(sweep_upd).eq("id", p["id"]).execute()
            closed.append({"employee_id": p.get("employee_id"), "store_code": p.get("store_code"),
                           "clock_out": stamp_at.isoformat(), "hours": hours, "auto_clocked_out": has432})
            try:
                _log_payroll_change(
                    oid, field="clock_out", entry_point=("force_clockout_manual" if actor else "force_clockout_cron"),
                    employee_id=p.get("employee_id"), employee_name=p.get("employee_name"),
                    store_code=p.get("store_code"), work_date=p.get("work_date"),
                    before=None, after=f"{stamp_at.isoformat()} ({hours}h, auto at scheduled end + {grace_min}m grace)",
                    source_table="timelog", source_id=p.get("id"), who=actor)
            except Exception:
                pass
        except Exception:
            pass
    return {"closed": len(closed), "detail": closed}


@router.post("/timeclock/force-clockout/run-due")
def force_clockout_run_due(x_notify_secret: str = Header(default="")):
    """pg_cron entrypoint (guarded by NOTIFY_RUN_SECRET) — auto-close overdue open punches across ALL
    tenants. Schedule it every ~15 min. Idempotent: a punch is closed at most once."""
    if not verify_notify_secret(x_notify_secret):
        raise HTTPException(403, "forbidden")
    return _do_force_clockout(org_id=None)


@router.post("/timeclock/force-clockout/run")
def force_clockout_run_now(authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Manual trigger for the caller's tenant (admin/manager) — same logic as the cron, for testing
    or an ad-hoc sweep."""
    mgr = _require_manager(authorization, org_id)
    return _do_force_clockout(org_id=(mgr.get("org_id") or org_id), actor=mgr)


# ── Shift-extension request → DM approval workflow ─────────────────────────────────────────────
def org_chain_inputs(org_id, store_code=None):
    """The four org-tree tables the walk needs, read ONCE. PUBLIC: the closing module's
    accountability chain reads them for the whole org in one go (index §48.7). `store_code` narrows the stores read to one;
    omitted, every store comes back (what a bulk caller wants). The market overlay is the canonical
    union (`core.scope.market_by_code`, the 2026-09-03 LI-class rule) so a store whose market lives
    only in commcalc.store_mapping still binds the district-by-market fallback."""
    c = sb()

    def _read(table, cols, narrow=None):
        try:
            q = c.table(table).select(cols).eq("org_id", org_id)
            if narrow:
                q = q.eq(*narrow)
            return q.execute().data or []
        except Exception:
            return []

    stores = _read("stores", "store_code,org_unit_id,market",
                   ("store_code", store_code) if store_code else None)
    try:
        overlay = _cscope.market_by_code(c, org_id)
    except Exception:
        overlay = {}
    return {"stores": stores,
            "levels": _read("org_levels", "id,name"),
            "units": _read("org_units", "id,name,level_id,parent_id,code"),
            "managers": _read("org_managers", "unit_id,employee_id"),
            # `phone` is read so an alert can reach a manager on WhatsApp too (owner 2026-10-03).
            # Additive: every existing consumer keys on email. Which channel actually reaches a
            # recipient is decided in ONE place, `commcalc/manager_digest.addresses_for`.
            "employees": _read("employees", "employee_id,name,email,phone"),
            "market_by_code": overlay}


def _dm_for_store(org_id, store_code):
    """Resolve the District Manager for a store: walk the org tree up from the store's org_unit to a
    District-level node (fallback: match a District unit by market), then read org_managers. Returns
    (employee_id, email, name) or (None, None, None) when the org tree isn't configured.

    THE WALK ITSELF IS NOT HERE (index §48.7). It is `storeops.org_chain`, the one home, which this
    function and `_managers_above_dm` below both dereference — they used to walk the tree separately,
    and the second said so in its own docstring. Same rule, same 20-hop guard, same market fallback;
    this wrapper only keeps the (employee_id, email, name) shape its callers pass to the mailer.
    When a district node carries SEVERAL managers this returns the first, exactly as the single
    `.limit(1)` read did before."""
    chain = org_chain.dm_by_store(**org_chain_inputs(org_id, store_code)).get(
        str(store_code or "").strip()) or {}
    dms = chain.get("dm") or []
    if not dms:
        return (None, None, None)
    return (dms[0].get("employee_id"), dms[0].get("email"), dms[0].get("name"))


def _managers_above_dm(org_id, store_code):
    """For a store, resolve (a) the immediate District Manager(s) at the store's district node and
    (b) EVERY manager ABOVE the district up the org tree to the root — each as
    {employee_id, name, email, unit, level}. Returns {"dm": [...], "above": [...]}; empty lists when
    the tree isn't wired (callers skip those emails). Used by the accountability morning lateness
    alert (managers above the DM) + the DM CAP.

    THE WALK IS `storeops.org_chain` (index §48.7), shared with `_dm_for_store` above. This function
    used to mirror that one's district resolution — its own docstring said so — which is two walks
    answering one question, and the one that drifts is the one that emails the wrong manager."""
    chain = org_chain.dm_by_store(**org_chain_inputs(org_id, store_code)).get(
        str(store_code or "").strip()) or {}
    return {"dm": chain.get("dm") or [], "above": chain.get("above") or []}


class ShiftExtensionRequestIn(LaxModel):
    employee_id: str = ""
    employee_name: str = ""
    store_code: str = ""
    shift_date: str = ""
    requested_end: str = ""
    reason: str = ""
    shift_id: Any = None
    original_end: Any = None


@router.post("/shift-extensions")
async def request_shift_extension(body: ShiftExtensionRequestIn, authorization: str = Header(default=""), org_id: str = ORG_ID):
    """A manager files a request to extend an employee's shift past its scheduled end. Resolves the
    District Manager, saves it 'pending', and emails the DM an FYI (the approval itself is the DM's
    in-app tick). Body: {employee_id, employee_name?, store_code, shift_date, requested_end, reason?,
    shift_id?, original_end?}."""
    mgr = _require_manager(authorization, org_id)
    org_id = mgr.get("org_id") or org_id
    employee_id = (body.employee_id or "").strip()
    store_code = (body.store_code or "").strip()
    shift_date = (body.shift_date or "").strip()[:10]
    requested_end = (body.requested_end or "").strip()
    if not (employee_id and shift_date and requested_end):
        raise HTTPException(400, "employee_id, shift_date and requested_end are required")
    dm_eid, dm_email, dm_name = _dm_for_store(org_id, store_code)
    _ids, emp_name = _emp_id_variants(org_id, employee_id)
    row = {"org_id": org_id, "employee_id": employee_id,
           "employee_name": body.employee_name or emp_name,
           "store_code": store_code, "shift_id": body.shift_id, "shift_date": shift_date,
           "original_end": body.original_end, "requested_end": requested_end,
           "reason": body.reason or None, "status": "pending",
           "requested_by": mgr.get("email"), "requested_by_name": mgr.get("email"),
           "dm_employee_id": dm_eid, "dm_email": dm_email}
    try:
        r = sb().table("shift_extension").insert(row).execute()
        ext_id = (r.data or [{}])[0].get("id")
    except Exception as e:
        raise HTTPException(400, f"Could not save — is migration 086 applied? {e}")
    # FYI email to the DM (best-effort; the approval is the in-app tick, not this email)
    emailed = False
    if dm_email:
        try:
            from app.modules.notify.channels import email_resend
            if email_resend.is_configured():
                await email_resend.send_email(
                    org_id=org_id,
                    purpose="shift_extension_approval",
                    to=dm_email,
                    subject=f"Shift-extension approval needed — {row['employee_name'] or employee_id}",
                    html=(f"<p>{mgr.get('email')} requested to extend "
                          f"<b>{row['employee_name'] or employee_id}</b>'s shift at "
                          f"<b>{store_code or '—'}</b> on <b>{shift_date}</b> to <b>{requested_end}</b>.</p>"
                          f"<p>Reason: {body.reason or '—'}</p>"
                          f"<p>Approve or deny it in MetricsPro → Workforce → Shift Extensions.</p>"))
                emailed = True
        except Exception:
            pass
    # Intimation into the UNIFIED approvals inbox (migration 867). notify only when THIS endpoint did
    # not email a DM (no DM configured) — then the engine's admin fallback covers the gap; otherwise
    # notify=False avoids a second email to the DM the endpoint already messaged.
    if ext_id:
        try:
            from app.modules.approvals import engine as _approvals
            _approvals.create_request(
                org_id, type="shift_extension", source_table="shift_extension", source_id=ext_id,
                title=f"{row['employee_name'] or employee_id}: shift extension to {requested_end} at {store_code or 'store'}",
                summary=(body.reason or None),
                payload={"shift_date": shift_date, "requested_end": requested_end},
                requested_by=mgr.get("employee_id"), requested_by_name=mgr.get("email"),
                store_code=store_code, assignee_employee_id=dm_eid, assignee_email=dm_email,
                assignee_kind="dm", notify=(not emailed))
        except Exception:
            pass
    return {"ok": True, "id": ext_id, "status": "pending",
            "dm": {"employee_id": dm_eid, "name": dm_name, "email": dm_email, "emailed": emailed},
            "note": None if dm_eid else "No District Manager is configured for this store — an admin or DM can still approve it."}


@router.get("/shift-extensions")
def list_shift_extensions(status: str = "", authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Extension requests for the caller's tenant (optionally filtered by status), newest first —
    powers the DM/admin approval queue and the manager's history."""
    org_id, _eid = _caller_identity(authorization) if authorization else (org_id, None)
    q = sb().table("shift_extension").select("*").eq("org_id", org_id)
    if status:
        q = q.eq("status", status)
    rows = q.order("requested_at", desc=True).limit(200).execute().data or []
    return {"extensions": rows}


class DecisionNoteIn(LaxModel):
    decision: str = ""
    note: str = ""


@router.post("/shift-extensions/{ext_id}/decision")
def decide_shift_extension(ext_id: str, body: DecisionNoteIn, authorization: str = Header(default=""), org_id: str = ORG_ID):
    """The DM (or an admin) approves/denies a request IN-APP — the tick is the approval, recorded with
    who + when. Body: {decision: 'approve'|'deny', note?}. Once approved, the forced-clockout job
    honors the extended end for that employee/day."""
    mgr = _require_manager(authorization, org_id)
    org_id = mgr.get("org_id") or org_id
    decision = (body.decision or "").strip().lower()
    if decision not in ("approve", "deny"):
        raise HTTPException(400, "decision must be 'approve' or 'deny'")
    rows = (sb().table("shift_extension").select("*").eq("id", ext_id).eq("org_id", org_id)
            .limit(1).execute().data) or []
    if not rows:
        raise HTTPException(404, "unknown request")
    if rows[0].get("status") != "pending":
        raise HTTPException(409, f"already {rows[0].get('status')}")
    upd = {"status": "approved" if decision == "approve" else "denied",
           "decided_by": mgr.get("email"), "decided_by_name": mgr.get("email"),
           "decided_at": datetime.now(timezone.utc).isoformat(),
           "decision_note": body.note or None}
    sb().table("shift_extension").update(upd).eq("id", ext_id).eq("org_id", org_id).execute()
    try:
        from app.modules.approvals import engine as _approvals
        _approvals.sync_source_decision(org_id, type="shift_extension", source_table="shift_extension",
                                        source_id=ext_id, decision=decision, actor=mgr.get("email"),
                                        note=body.note or None)
    except Exception:
        pass
    return {"ok": True, "status": upd["status"], "decided_by": mgr.get("email")}


# ── Rep-initiated time-clock PERMISSIONS → DM approval (migration 432) ──────────────────────────
# The auto-clock-out (scheduled_end + grace) is unconditional; these are the two REP-initiated
# after-the-fact requests to get time that the cap would otherwise drop to count:
#   • reclock_in    — a second session after an auto-clock-out; the whole session is held pending.
#   • late_clockout — extra time worked past scheduled_end + grace; only the extra is held pending.
# Reuses _dm_for_store (the SAME DM resolver the shift-extension workflow uses). Approving is what
# makes the held time COUNT; until then it stays out of every payroll reader (hours held NULL for a
# pending/denied second session; the extra simply not yet on the punch for a late_clockout).


def _tenant_display_name(org_id) -> str:
    try:
        return tenant_identity.display_name(sb(), org_id) or "MetricsPro"
    except Exception:
        return "MetricsPro"


def _admin_fallback_emails(org_id):
    """Emails of the tenant's org-wide admins (role scope 'all', or the 'admin' role) — the last-resort
    approver list when a store has NO District Manager configured, so a pending request is never
    stranded on a board nobody is pointed at. Best-effort; [] on any miss."""
    try:
        roles = (sb().table("roles").select("name,permissions").eq("org_id", org_id).execute().data) or []
        admin_names = {(r.get("name") or "") for r in roles
                       if ((r.get("permissions") or {}).get("scope") or "") == "all"}
        admin_names.add("admin")
        aus = (sb().table("app_users").select("email,role").eq("org_id", org_id).execute().data) or []
        return sorted({(a.get("email") or "").strip() for a in aus
                       if (a.get("role") or "") in admin_names and (a.get("email") or "").strip()})
    except Exception:
        return []


def _send_plain_email(*, emails, subject: str, body: str, org_id=None) -> bool:
    """Send a plain-text email through the notify module's Resend channel. Async send driven from a
    context with NO running loop (our notifier runs in its own daemon thread), so asyncio.run is safe —
    the same rule crm/router._notify documents. Returns True if any address was accepted; never raises."""
    addrs = [a for a in (emails or []) if a]
    if not addrs:
        return False
    try:
        import asyncio
        import html as _h
        from app.modules.notify.channels import email_resend
        if not email_resend.is_configured():
            return False
        html = ("<pre style='font-family:system-ui,-apple-system,sans-serif;white-space:pre-wrap'>"
                + _h.escape(body or "") + "</pre>")

        async def _send_all():
            ok = False
            for addr in addrs:
                try:
                    await email_resend.send_email(addr, subject, html, [], org_id=org_id,
                                                        purpose="storeops_notice")
                    ok = True
                except Exception:
                    pass
            return ok
        return bool(asyncio.run(_send_all()))
    except Exception:
        return False


_PERM_KIND_LABEL = {
    "reclock_in": "a second clock-in session (after being auto-clocked-out earlier today)",
    "late_clockout": "extra time worked past their scheduled shift end",
}


def _permission_approver_emails(org_id, perm: dict, dm_email):
    """Who should be emailed to approve a rep-initiated time-clock permission, as a sorted email list:
    the store's DM + every manager above them; and ONLY when that store has no DM/managers wired, the
    tenant admins (so a request is never stranded). PURE-ish (reads only) and NEVER raises."""
    store_code = perm.get("store_code")
    recips = set()
    if dm_email and str(dm_email).strip():
        recips.add(str(dm_email).strip())
    try:
        roster = _managers_above_dm(org_id, store_code)
        for grp in ("dm", "above"):
            for m in (roster.get(grp) or []):
                if m.get("email"):
                    recips.add(str(m["email"]).strip())
    except Exception:
        pass
    if not recips:   # no DM/managers wired for this store — fall back to tenant admins
        try:
            recips.update(_admin_fallback_emails(org_id))
        except Exception:
            pass
    return sorted({e for e in recips if e})


def _notify_permission_approvers(org_id, perm: dict, dm_email):
    """FIRE-AND-FORGET email to whoever can approve a rep-initiated time-clock permission (see
    _permission_approver_emails). Runs in a daemon thread so it never delays the punch, and NEVER raises."""
    import threading

    def _run():
        try:
            store_code = perm.get("store_code")
            recips = set(_permission_approver_emails(org_id, perm, dm_email))
            if not recips:
                return
            who = perm.get("employee_name") or perm.get("employee_id") or "An employee"
            what = _PERM_KIND_LABEL.get(perm.get("kind"), "a time-clock permission")
            when = str(perm.get("work_date") or "")[:10]
            biz = _tenant_display_name(org_id)
            subject = f"Approval needed: {who} at {store_code or 'their store'}"
            lines = [f"{who} needs your approval for {what} at {store_code or 'their store'}"
                     + (f" on {when}" if when else "") + ".", ""]
            if perm.get("reason"):
                lines += [f"Reason given: {perm['reason']}", ""]
            lines += ["Until you approve it, this time does NOT count toward their hours.", "",
                      f"Approve or deny it in {biz}: Store Ops → Time-clock Permissions."]
            _send_plain_email(emails=sorted(recips), subject=subject, body="\n".join(lines),
                              org_id=org_id)
        except Exception:
            pass

    try:
        threading.Thread(target=_run, daemon=True, name="tc-perm-notify").start()
    except Exception:
        pass
def _create_timeclock_permission(org_id, *, kind, punch, anchor_at=None, requested_clock_out=None,
                                 reason=None, requested_by=None):
    """Insert a pending timeclock_permission linked to `punch`, resolving the store's District Manager.
    Degrades to a DM-less pending row (any admin/DM can still act) when the org tree isn't configured.
    NEVER raises — a permission-log miss must not fail the punch that already happened."""
    if not _timeclock_432_present():
        return {"id": None, "kind": kind, "status": "pending", "error": "migration 432 not applied"}
    try:
        store_code = punch.get("store_code")
        dm_eid, dm_email, _dm_name = _dm_for_store(org_id, store_code)
        row = {"org_id": org_id, "employee_id": punch.get("employee_id"),
               "employee_name": punch.get("employee_name"), "store_code": store_code,
               "work_date": (str(punch.get("work_date") or "")[:10] or None),
               "timelog_id": punch.get("id"), "kind": kind, "status": "pending",
               "reason": reason, "requested_by": requested_by or punch.get("employee_id"),
               "dm_employee_id": dm_eid, "dm_email": dm_email}
        if anchor_at is not None:
            row["anchor_at"] = anchor_at.isoformat() if hasattr(anchor_at, "isoformat") else anchor_at
        if requested_clock_out is not None:
            row["requested_clock_out"] = (requested_clock_out.isoformat()
                                          if hasattr(requested_clock_out, "isoformat") else requested_clock_out)
            try:
                if anchor_at is not None:
                    row["extra_minutes"] = max(0, int(round((requested_clock_out - anchor_at).total_seconds() / 60.0)))
            except Exception:
                pass
        r = sb().table("timeclock_permission").insert(row).execute()
        saved = (r.data or [row])[0]
        pid = saved.get("id")
        if pid and punch.get("id"):
            try:
                sb().table("timelog").update({"permission_id": pid}).eq("id", punch.get("id")).execute()
            except Exception:
                pass
        # Push the approval request so the DM actually learns about it — the board is passive, and a DM
        # who never opens it would otherwise leave the rep's held time uncounted with no signal at all.
        _notify_permission_approvers(org_id, saved, dm_email)
        # Intimation into the UNIFIED approvals inbox (migration 867). Best-effort; notify=False because
        # the timeclock path already emailed the approvers just above (no double email).
        if pid:
            try:
                from app.modules.approvals import engine as _approvals
                _kl = {"reclock_in": "second clock-in session",
                       "late_clockout": "extra time past scheduled end"}.get(kind, "time-clock permission")
                _who = saved.get("employee_name") or saved.get("employee_id") or "An employee"
                _approvals.create_request(
                    org_id, type="timeclock_permission",
                    source_table="timeclock_permission", source_id=pid,
                    title=f"{_who}: {_kl} at {saved.get('store_code') or 'store'}",
                    summary=(saved.get("reason") or None),
                    payload={"kind": kind, "work_date": saved.get("work_date")},
                    requested_by=saved.get("employee_id"), requested_by_name=saved.get("employee_name"),
                    store_code=saved.get("store_code"), assignee_employee_id=dm_eid,
                    assignee_email=dm_email, assignee_kind="dm", notify=False)
            except Exception:
                pass
        return {"id": pid, "kind": kind, "status": "pending",
                "dm": {"employee_id": dm_eid, "email": dm_email},
                "note": None if dm_eid else "No District Manager is configured for this store — an admin or DM can still approve it."}
    except Exception as e:
        return {"id": None, "kind": kind, "status": "pending", "error": str(e)}


@router.get("/timeclock/permissions")
def list_timeclock_permissions(status: str = "", authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Rep-initiated time-clock permissions for the caller's tenant, narrowed to the caller's store
    span (the SAME RBAC keyset every sibling timeclock surface applies) — powers the DM/admin approval
    board. Optional ?status=pending|approved|denied. Newest first."""
    if not _timeclock_432_present():
        return {"permissions": []}   # deploy-order safety: empty until migration 432 is applied
    org_id, _eid = _caller_identity(authorization) if authorization else (org_id, None)
    q = sb().table("timeclock_permission").select("*").eq("org_id", org_id)
    if status:
        q = q.eq("status", status)
    rows = q.order("requested_at", desc=True).limit(300).execute().data or []
    ks = scope_keyset(authorization, org_id)
    if ks is not None:
        rows = [r for r in rows if in_keyset(ks, r.get("store_code"))]
    return {"permissions": rows}


def _apply_timeclock_permission_decision(org_id, perm, new_status, who, note=None):
    """Apply an approve/deny to a rep-initiated time-clock permission and make the held time COUNT.
    Stamps the perm row, then: reclock_in → flip the punch permission_status (stamping its held hours if
    it already closed while pending); late_clockout → extend the capped clock-out to the approved
    departure and recompute hours. SHARED by the /timeclock/permissions decision endpoint AND the unified
    approvals engine adapter, so both routes have byte-identical effects. Caller guards perm is pending.
    `who` is the decider's {email,...} dict (for audit attribution)."""
    decided_by = (who or {}).get("email")
    now = datetime.now(timezone.utc)
    sb().table("timeclock_permission").update(
        {"status": new_status, "decided_by": decided_by, "decided_by_name": decided_by,
         "decided_at": now.isoformat(), "decision_note": note}
    ).eq("id", perm.get("id")).eq("org_id", org_id).execute()

    tlid = perm.get("timelog_id")
    punch = None
    if tlid:
        pr = (sb().table("timelog").select("*").eq("id", tlid).eq("org_id", org_id).limit(1).execute().data) or []
        punch = pr[0] if pr else None
    if punch and perm.get("kind") == "reclock_in":
        if new_status == "approved":
            p_upd = {"permission_status": "approved"}
            if punch.get("clock_out") and punch.get("hours") is None:
                try:
                    ci = datetime.fromisoformat(str(punch["clock_in"]).replace("Z", "+00:00"))
                    co = datetime.fromisoformat(str(punch["clock_out"]).replace("Z", "+00:00"))
                    p_upd["hours"] = max(0.0, round((co - ci).total_seconds() / 3600.0, 2))
                except Exception:
                    pass
            sb().table("timelog").update(p_upd).eq("id", tlid).execute()
            try:
                _log_payroll_change(org_id, field="permission", entry_point="timeclock_permission_approve",
                                    employee_id=punch.get("employee_id"), employee_name=punch.get("employee_name"),
                                    store_code=punch.get("store_code"), work_date=str(punch.get("work_date") or "")[:10],
                                    before="pending (second session)", after=f"approved ({p_upd.get('hours')}h counts)",
                                    source_table="timelog", source_id=tlid, who=who)
            except Exception:
                pass
        else:
            sb().table("timelog").update({"permission_status": "denied", "hours": None}).eq("id", tlid).execute()
    elif punch and perm.get("kind") == "late_clockout" and new_status == "approved":
        rc = perm.get("requested_clock_out")
        if rc:
            try:
                ci = datetime.fromisoformat(str(punch["clock_in"]).replace("Z", "+00:00"))
                co = datetime.fromisoformat(str(rc).replace("Z", "+00:00"))
                h = max(0.0, round((co - ci).total_seconds() / 3600.0, 2))
                sb().table("timelog").update({"clock_out": co.isoformat(), "hours": h,
                                              "auto_clocked_out": False}).eq("id", tlid).execute()
                _log_payroll_change(org_id, field="clock_out", entry_point="timeclock_permission_approve",
                                    employee_id=punch.get("employee_id"), employee_name=punch.get("employee_name"),
                                    store_code=punch.get("store_code"), work_date=str(punch.get("work_date") or "")[:10],
                                    before="capped at scheduled end + grace", after=f"{co.isoformat()} ({h}h, DM-approved extra)",
                                    source_table="timelog", source_id=tlid, who=who)
            except Exception:
                pass


@router.post("/timeclock/permissions/{perm_id}/decision")
def decide_timeclock_permission(perm_id: str, body: DecisionNoteIn, authorization: str = Header(default=""), org_id: str = ORG_ID):
    """The DM (or an admin) approves/denies a rep-initiated permission IN-APP — the tick IS the
    approval, recorded with who + when. Body: {decision:'approve'|'deny', note?}. APPROVING makes the
    held time COUNT: a reclock_in punch's permission_status flips to 'approved' (and its hours are
    stamped if it already closed while pending); a late_clockout punch's clock_out is extended to the
    approved actual departure and its hours recomputed. Denying leaves the held time uncounted.

    Also syncs the linked unified approval_request (migration 867) so the central Approvals inbox
    reflects a decision made on this legacy board."""
    mgr = _require_manager(authorization, org_id)
    org_id = mgr.get("org_id") or org_id
    if not _timeclock_432_present():
        raise HTTPException(404, "unknown request")   # feature not available until migration 432 runs
    decision = (body.decision or "").strip().lower()
    if decision not in ("approve", "deny"):
        raise HTTPException(400, "decision must be 'approve' or 'deny'")
    rows = (sb().table("timeclock_permission").select("*").eq("id", perm_id).eq("org_id", org_id)
            .limit(1).execute().data) or []
    if not rows:
        raise HTTPException(404, "unknown request")
    perm = rows[0]
    if perm.get("status") != "pending":
        raise HTTPException(409, f"already {perm.get('status')}")
    new_status = "approved" if decision == "approve" else "denied"
    _apply_timeclock_permission_decision(org_id, perm, new_status, mgr, note=body.note or None)
    try:
        from app.modules.approvals import engine as _approvals
        _approvals.sync_source_decision(org_id, type="timeclock_permission",
                                        source_table="timeclock_permission", source_id=perm_id,
                                        decision=decision, actor=mgr.get("email"), note=body.note or None)
    except Exception:
        pass
    return {"ok": True, "status": new_status, "decided_by": mgr.get("email")}


class ExtraTimeRequestIn(LaxModel):
    entry_id: str = ""
    requested_clock_out: str = ""
    reason: str = ""


@router.post("/timeclock/request-extra")
def request_extra_time(body: ExtraTimeRequestIn, authorization: str = Header(default=""), org_id: str = ORG_ID):
    """A rep asks for the time they worked PAST their auto-clock-out to be counted (migration 432) —
    the sweep case where they were auto-clocked-out at scheduled_end + grace while still working, so no
    manual clock-out raised the request. Body: {entry_id?, requested_clock_out?(ISO), reason?}. Creates
    a pending late_clockout permission for the DM. Idempotent per punch (a pending one is returned as-is)."""
    org_id, employee_id = _caller_identity(authorization)
    if not _timeclock_432_present():
        raise HTTPException(404, "No auto-clocked-out punch found to request extra time for.")
    now = datetime.now(timezone.utc)
    today = now.astimezone(_biz_tz_for(org_id)).date().isoformat()
    entry_id = body.entry_id
    q = (sb().table("timelog").select("*").eq("org_id", org_id).eq("employee_id", employee_id)
         .eq("auto_clocked_out", True))
    if entry_id:
        q = q.eq("id", entry_id)
    else:
        q = q.eq("work_date", today)
    punches = q.order("clock_in", desc=True).limit(1).execute().data or []
    if not punches:
        raise HTTPException(404, "No auto-clocked-out punch found to request extra time for.")
    punch = punches[0]
    existing = (sb().table("timeclock_permission").select("*").eq("org_id", org_id)
                .eq("timelog_id", punch.get("id")).eq("kind", "late_clockout").eq("status", "pending")
                .limit(1).execute().data) or []
    if existing:
        return {"ok": True, "already_pending": True, "id": existing[0].get("id"), "status": "pending"}
    anchor = punch.get("clock_out")   # the auto-clockout stamp = scheduled_end + grace
    try:
        anchor_dt = datetime.fromisoformat(str(anchor).replace("Z", "+00:00")) if anchor else None
    except Exception:
        anchor_dt = None
    rc = body.requested_clock_out
    try:
        rc_dt = datetime.fromisoformat(str(rc).replace("Z", "+00:00")) if rc else now
    except Exception:
        rc_dt = now
    perm = _create_timeclock_permission(org_id, kind="late_clockout", punch=punch,
                                        anchor_at=anchor_dt, requested_clock_out=rc_dt,
                                        reason=(body.reason or "Worked past auto clock-out"),
                                        requested_by=employee_id)
    return {"ok": True, "status": "pending", "permission": perm}


# ════════════════════════════════════════════════════════════════════════════════════════════════
# PER-STORE WEEKLY HOURS BUDGET + DM-approved overrides (migration 087)
# A store manager can't schedule past the store's weekly budget; exceeding it needs a District
# Manager's in-app approval for that store+week (the tick IS the approval, recorded with who+when).
# ════════════════════════════════════════════════════════════════════════════════════════════════
def _hours_between(start, end):
    """Duration in hours between two 'HH:MM' strings (0 if malformed / end<=start)."""
    try:
        sh, sm = [int(x) for x in str(start).split(":")[:2]]
        eh, em = [int(x) for x in str(end).split(":")[:2]]
        return max(0.0, ((eh * 60 + em) - (sh * 60 + sm)) / 60.0)
    except Exception:
        return 0.0


def _work_week_bounds(org_id, date_str, store_code=None):
    """(week_start_iso, week_end_iso) for the 7-day work-week containing date_str.

    THE WEEK IS NOT ALWAYS THE TENANT'S (owner 2026-11-26, index §STOREOPS-17). This read used to
    select `work_week_start_dow` off `tenants` itself — one of FIVE private copies of that question.
    It now asks `storeops/work_week`, which resolves the STORE'S MARKET first (Luxelink: Chicago
    Thu–Wed, NY Mon–Sun), then the tenant, then the house Monday. `store_code` is optional so every
    existing caller keeps its tenant-wide meaning; a caller that knows the store should pass it,
    because an hours budget enforced over the wrong seven days is enforced against the wrong week."""
    from datetime import date as _d
    from app.modules.storeops import work_week as _ww
    dow = _ww.start_dow_for(org_id, store_code=store_code)["dow"]
    d = _d.fromisoformat(str(date_str)[:10])
    ws = d - timedelta(days=(d.weekday() - dow) % 7)
    return ws.isoformat(), (ws + timedelta(days=6)).isoformat()


def _store_week_hours_sourced(org_id, store_code, ws, we, exclude_id=None):
    """Total scheduled hours at a store across the work-week [ws, we], AND THE ROWS IT CAME FROM.

    THE FIX IS AT THE READ (§CORE-17.3c / §CORE-17.3x). This read knew which shift rows it summed and
    which column of each one answered — a stored `scheduled_hours`, or the two clock times where that
    column is blank — and every caller threw both away, leaving the Hours Budget screen printing a
    figure with no way to the rows behind it. Those facts now travel on the rows, under the field
    names `storeops/scheduled_hours_drilldown` declares (dereferenced, never spelled here), so the
    figure and its evidence come out of ONE read and cannot disagree. The rows are NEW dicts: the
    read's own rows are not mutated.

    `_store_week_hours` below is a thin rows-less wrapper over this, so the over-budget projection
    check stays byte-identical.
    """
    rows = (sb().table("shifts")
            .select("id,employee_name,store_code,shift_date,scheduled_hours,start_time,end_time")
            .eq("org_id", org_id).eq("store_code", store_code).eq("is_deleted", False)
            .gte("shift_date", ws).lte("shift_date", we).execute().data) or []
    total = 0.0
    out = []
    for r in rows:
        if exclude_id and str(r.get("id")) == str(exclude_id):
            continue
        h = r.get("scheduled_hours")
        basis = _shd.BASIS_STORED
        if h is None:
            h = _hours_between(r.get("start_time"), r.get("end_time"))
            basis = _shd.BASIS_DERIVED
        total += float(h or 0)
        out.append(dict(r, **{_shd.HOURS_FIELD: float(h or 0), _shd.BASIS_FIELD: basis}))
    return total, out


def _store_week_hours(org_id, store_code, ws, we, exclude_id=None):
    """Total scheduled hours at a store across the work-week [ws, we]."""
    return _store_week_hours_sourced(org_id, store_code, ws, we, exclude_id=exclude_id)[0]


def _store_budget(org_id, store_code):
    try:
        rows = (sb().table("hours_budget").select("weekly_hours").eq("org_id", org_id)
                .eq("store_code", store_code).limit(1).execute().data) or []
        if rows and rows[0].get("weekly_hours") is not None:
            return float(rows[0]["weekly_hours"])
    except Exception:
        pass
    return None


def _budget_override_ok(org_id, store_code, ws):
    try:
        rows = (sb().table("budget_override").select("id").eq("org_id", org_id)
                .eq("store_code", store_code).eq("week_start", ws).eq("status", "approved")
                .limit(1).execute().data) or []
        return bool(rows)
    except Exception:
        return False


def _enforce_hours_budget(org_id, shift, exclude_id=None):
    """Raise 409 if adding `shift` would push its store's work-week over budget (and no DM override
    exists). No-op when the store has no budget set or on any lookup error (never blocks on a gap)."""
    try:
        store = (shift.get("store_code") or "").strip()
        sdate = (shift.get("shift_date") or "").strip()
        if not (store and sdate):
            return
        budget = _store_budget(org_id, store)
        if budget is None:
            return
        # THIS STORE'S week, not its tenant's (§STOREOPS-17). A budget is a ceiling over seven
        # specific days, so enforcing it over a market's wrong seven days counts the wrong shifts.
        ws, we = _work_week_bounds(org_id, sdate, store_code=store)
        new_h = shift.get("scheduled_hours")
        if new_h is None:
            new_h = _hours_between(shift.get("start_time"), shift.get("end_time"))
        projected = _store_week_hours(org_id, store, ws, we, exclude_id=exclude_id) + float(new_h or 0)
        if projected > budget + 1e-6 and not _budget_override_ok(org_id, store, ws):
            raise HTTPException(409, f"Over the weekly hours budget for {store}: this would schedule "
                                     f"{projected:.1f}h vs the {budget:.0f}h budget for the week of {ws}. "
                                     f"Request District Manager approval to exceed it.")
    except HTTPException:
        raise
    except Exception:
        return  # config/migration gap → don't block scheduling


@router.get("/hours-budgets")
def list_hours_budgets(week: str = "", authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Every store's weekly budget + this-week usage (usage for the work-week containing `week`, or
    today). Powers the budget admin + the over-budget alert."""
    try:
        org_id, _ = _caller_identity(authorization)
    except Exception:
        pass
    ref = (week or datetime.now(timezone.utc).astimezone(_biz_tz_for(org_id)).date().isoformat())
    # BOARD-WIDE: the TENANT's week, for the same reason as the weekly listing above (§STOREOPS-17).
    ws, we = _work_week_bounds(org_id, ref)
    budgets = {b["store_code"]: float(b.get("weekly_hours") or 0)
               for b in (sb().table("hours_budget").select("store_code,weekly_hours").eq("org_id", org_id).execute().data or [])}
    stores = (sb().table("stores").select("store_code,address,market").eq("org_id", org_id).execute().data) or []
    try:   # canonical union overlay (core.scope.market_by_code; 2026-09-03 LI-class fix) — blank rows only
        _hb_mkt = _cscope.market_by_code(sb(), org_id)
        for s in stores:
            if not (s.get("market") or "").strip():
                s["market"] = _hb_mkt.get(str(s.get("store_code") or "").strip().upper(), s.get("market"))
    except Exception:
        pass
    out = []
    shifts_by_store = {}
    for s in stores:
        sc = s.get("store_code")
        if not sc:
            continue
        used, used_rows = _store_week_hours_sourced(org_id, sc, ws, we)
        shifts_by_store[sc] = used_rows
        bud = budgets.get(sc)
        out.append({"store_code": sc, "address": s.get("address"),
                    "address_source": s.get("address_source"),
                    "address_reason": s.get("address_reason"), "market": s.get("market"),
                    "weekly_hours": bud, "used_hours": round(used, 1),
                    "over": (bud is not None and used > bud + 1e-6),
                    "override": _budget_override_ok(org_id, sc, ws)})
    # §CORE-17.3x — the shifts each store-week figure was added up from, served beside it. The
    # declaration folds nothing: `used_hours` above is still this read's own figure, and the panel's
    # tie-out is what says so on the screen.
    return {"week_start": ws, "week_end": we, "budgets": out,
            "drilldown": _shd.budget_drilldowns(out, shifts_by_store,
                                                week_start=ws, week_end=we)}


class HoursBudgetIn(LaxModel):
    store_code: str = ""
    weekly_hours: Any = None


@router.put("/hours-budgets")
def set_hours_budget(body: HoursBudgetIn, authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Set (or clear) a store's standing weekly hours budget. Manager/admin only."""
    mgr = _require_manager(authorization, org_id)
    org_id = mgr.get("org_id") or org_id
    store = (body.store_code or "").strip()
    if not store:
        raise HTTPException(400, "store_code required")
    if body.weekly_hours in (None, "", "null"):
        sb().table("hours_budget").delete().eq("org_id", org_id).eq("store_code", store).execute()
        return {"ok": True, "cleared": True}
    row = {"org_id": org_id, "store_code": store, "weekly_hours": float(body.weekly_hours or 0),
           "updated_by": mgr.get("email"), "updated_at": datetime.now(timezone.utc).isoformat()}
    sb().table("hours_budget").upsert(row, on_conflict="org_id,store_code").execute()
    return {"ok": True, "store_code": store, "weekly_hours": row["weekly_hours"]}


class BudgetOverrideRequestIn(LaxModel):
    store_code: str = ""
    week_start: str = ""
    approved_hours: Any = None
    reason: str = ""


@router.post("/budget-overrides")
async def request_budget_override(body: BudgetOverrideRequestIn, authorization: str = Header(default=""), org_id: str = ORG_ID):
    """A manager requests DM approval to exceed a store's weekly budget. Resolves the DM, saves it
    'pending', emails the DM an FYI. Body: {store_code, week_start, approved_hours?, reason?}."""
    mgr = _require_manager(authorization, org_id)
    org_id = mgr.get("org_id") or org_id
    store = (body.store_code or "").strip()
    week_start = (body.week_start or "").strip()[:10]
    if not (store and week_start):
        raise HTTPException(400, "store_code and week_start are required")
    dm_eid, dm_email, dm_name = _dm_for_store(org_id, store)
    row = {"org_id": org_id, "store_code": store, "week_start": week_start,
           "approved_hours": body.approved_hours, "reason": body.reason or None,
           "status": "pending", "requested_by": mgr.get("email"), "requested_by_name": mgr.get("email"),
           "dm_employee_id": dm_eid, "dm_email": dm_email}
    try:
        r = sb().table("budget_override").insert(row).execute()
        oid = (r.data or [{}])[0].get("id")
    except Exception as e:
        raise HTTPException(400, f"Could not save — is migration 087 applied? {e}")
    emailed = False
    if dm_email:
        try:
            from app.modules.notify.channels import email_resend
            if email_resend.is_configured():
                await email_resend.send_email(
                    org_id=org_id,
                    purpose="hours_budget_override",
                    to=dm_email,
                    subject=f"Hours-budget override needed — {store} (week of {week_start})",
                    html=(f"<p>{mgr.get('email')} requested to schedule <b>{store}</b> past its weekly "
                          f"hours budget for the week of <b>{week_start}</b>.</p>"
                          f"<p>Reason: {body.reason or '—'}</p>"
                          f"<p>Approve or deny it in MetricsPro → Workforce → Hours Budget.</p>"))
                emailed = True
        except Exception:
            pass
    if oid:
        try:
            from app.modules.approvals import engine as _approvals
            _approvals.create_request(
                org_id, type="budget_override", source_table="budget_override", source_id=oid,
                title=f"{store}: hours-budget override for week of {week_start}",
                summary=(body.reason or None), payload={"week_start": week_start, "approved_hours": body.approved_hours},
                requested_by=mgr.get("employee_id"), requested_by_name=mgr.get("email"),
                store_code=store, assignee_employee_id=dm_eid, assignee_email=dm_email,
                assignee_kind="dm", notify=(not emailed))
        except Exception:
            pass
    return {"ok": True, "id": oid, "status": "pending",
            "dm": {"employee_id": dm_eid, "name": dm_name, "email": dm_email, "emailed": emailed},
            "note": None if dm_eid else "No District Manager configured for this store — an admin or DM can still approve."}


@router.get("/budget-overrides")
def list_budget_overrides(status: str = "", authorization: str = Header(default=""), org_id: str = ORG_ID):
    try:
        org_id, _ = _caller_identity(authorization)
    except Exception:
        pass
    q = sb().table("budget_override").select("*").eq("org_id", org_id)
    if status:
        q = q.eq("status", status)
    rows = q.order("requested_at", desc=True).limit(200).execute().data or []
    return {"overrides": rows}


@router.post("/budget-overrides/{ov_id}/decision")
def decide_budget_override(ov_id: str, body: DecisionNoteIn, authorization: str = Header(default=""), org_id: str = ORG_ID):
    """The DM (or admin) approves/denies in-app — the tick is the approval, recorded with who+when.
    Approving unlocks scheduling past budget for that store+week. Body: {decision, note?}."""
    mgr = _require_manager(authorization, org_id)
    org_id = mgr.get("org_id") or org_id
    decision = (body.decision or "").strip().lower()
    if decision not in ("approve", "deny"):
        raise HTTPException(400, "decision must be 'approve' or 'deny'")
    rows = (sb().table("budget_override").select("status").eq("id", ov_id).eq("org_id", org_id)
            .limit(1).execute().data) or []
    if not rows:
        raise HTTPException(404, "unknown request")
    if rows[0].get("status") != "pending":
        raise HTTPException(409, f"already {rows[0].get('status')}")
    upd = {"status": "approved" if decision == "approve" else "denied",
           "decided_by": mgr.get("email"), "decided_by_name": mgr.get("email"),
           "decided_at": datetime.now(timezone.utc).isoformat(), "decision_note": body.note or None}
    sb().table("budget_override").update(upd).eq("id", ov_id).eq("org_id", org_id).execute()
    try:
        from app.modules.approvals import engine as _approvals
        _approvals.sync_source_decision(org_id, type="budget_override", source_table="budget_override",
                                        source_id=ov_id, decision=decision, actor=mgr.get("email"),
                                        note=body.note or None)
    except Exception:
        pass
    return {"ok": True, "status": upd["status"], "decided_by": mgr.get("email")}


# ── payroll settings (W-4 / state) + manual hours ──────────────────────────────────────────────
@router.get("/payroll-settings/{employee_id}")
def get_payroll_settings(employee_id: str, org_id: str = ORG_ID,
                         authorization: str = Header(default="")):
    if not gate_person_rows([{"employee_id": employee_id}], auth_str(authorization),
                            org_id, people_fields=("employee_id",)):
        raise HTTPException(403, "Those payroll settings are not available for this "
                                 "employee — they are not in your team.")
    rows = (sb().table("payroll_settings").select("*").eq("org_id", org_id)
            .eq("employee_id", employee_id).limit(1).execute().data) or []
    if rows:
        return rows[0]
    # §CORE-106 — THE DEFAULT IS FOR A PERSON, NOT FOR AN ID. A saved row is a fact and is returned
    # above whatever the roster says; the blank below is an INVENTION, and it was handed out for any
    # id at all (`/payroll-settings/NOPE-123` answered a complete withholding record on production,
    # access probe run 356, 2026-12-21). Refused with THIS route's own wording — the same sentence
    # `employee_setup_one` already gives an unknown id, so the two cannot be told apart.
    _person.refuse_if_unidentified(
        _employees_with_pay_fields(org_id, "employee_id,name", eq={"employee_id": employee_id}),
        employee_id, "No employee with that ID in this organisation.")
    return {"employee_id": employee_id, "filing_status": "Single", "allowances": 0,
            "state": "NY", "extra_withholding": 0, "skipped": False}


class PayrollSettingsIn(LaxModel):
    filing_status: str = ""
    allowances: Any = None
    state: str = ""
    extra_withholding: Any = None
    skipped: Any = None


@router.put("/payroll-settings/{employee_id}")
def put_payroll_settings(employee_id: str, body: PayrollSettingsIn, org_id: str = ORG_ID,
                         authorization: str = Header(default="")):
    require_person_write(auth_str(authorization), org_id, employee_id,
                         "Changing payroll tax settings", manager_only=True)
    row = {"org_id": org_id, "employee_id": employee_id,
           "filing_status": body.filing_status or "Single",
           "allowances": int(body.allowances or 0),
           "state": (body.state or "NY").upper()[:2],
           "extra_withholding": float(body.extra_withholding or 0),
           "skipped": bool(body.skipped),
           "updated_at": datetime.now(timezone.utc).isoformat()}
    sb().table("payroll_settings").upsert(row, on_conflict="org_id,employee_id").execute()
    return {"ok": True, "employee_id": employee_id}


@router.get("/manual-hours")
def list_manual_hours(employee_id: str = "", start: str = "", end: str = "", authorization: str = Header(default=""), org_id: str = ORG_ID):
    q = sb().table("manual_hours").select("*").eq("org_id", org_id)
    if employee_id:
        q = q.eq("employee_id", employee_id)
    if start:
        q = q.gte("work_date", start)
    if end:
        q = q.lte("work_date", end)
    rows = q.order("work_date", desc=True).limit(2000).execute().data or []
    eids = scope_emp_ids(authorization, org_id, since=start or None, until=end or None)   # None = unrestricted
    if eids is not None:
        rows = [r for r in rows if str(r.get("employee_id")) in eids]
    return rows


class ManualHoursIn(LaxModel):
    employee_id: str = ""
    reason: str = ""
    hours: Any = None
    work_date: str = ""
    added_by: str = ""


@router.post("/manual-hours")
def add_manual_hours(body: ManualHoursIn, authorization: str = Header(default=""), org_id: str = ORG_ID):
    employee_id = (body.employee_id or "").strip()
    reason = (body.reason or "").strip()
    if not employee_id or not reason:
        raise HTTPException(400, "employee_id and reason are required")
    if body.hours in (None, ""):
        raise HTTPException(400, "hours required")
    # WHOSE HOURS (owner 2026-11-04): this route took no authority check at all, so any signed-in
    # person in the org could add payroll hours for any employee id. One answer, dereferenced —
    # `require_person_write` (§14w / §6j). `manager_only` because adjusting hours is a manager act:
    # an individual contributor is refused even for themselves.
    require_person_write(authorization, org_id, employee_id, "Adjusting hours", manager_only=True)
    row = {"org_id": org_id, "employee_id": employee_id,
           "work_date": body.work_date or datetime.now(timezone.utc).date().isoformat(),
           "hours": float(body.hours), "reason": reason,
           "added_by": _acting.audited_actor_label(claimed=body.added_by,
                                                   authorization=authorization)}
    r = sb().table("manual_hours").insert(row).execute()
    saved = r.data[0] if r.data else row
    # Deliverable 4 (Payroll Change Log): a manual-hours adjustment IS a manual change to payroll
    # hours by definition — log it (best-effort, never blocks the write above).
    try:
        who = _who_for_log(authorization, org_id)
        _log_payroll_change(org_id, field="manual_hours", entry_point="manual_hours_add",
                             employee_id=employee_id, work_date=row["work_date"],
                             before=None, after=row["hours"], source_table="manual_hours",
                             source_id=saved.get("id"), who=who, reason=reason)
    except Exception:
        pass
    return saved


@router.delete("/manual-hours/{mid}")
def delete_manual_hours(mid: str, authorization: str = Header(default=""), org_id: str = ORG_ID):
    before = (sb().table("manual_hours").select("*").eq("org_id", org_id).eq("id", mid)
              .limit(1).execute().data or [{}])[0]
    # The same authority as the add (owner 2026-11-04). Read FIRST so the check is against the row's
    # own employee; a row that is already gone (`before` empty) is the no-op the trace rule below
    # wants and is not a reason to refuse — nothing can be removed from anyone.
    if before:
        require_person_write(authorization, org_id, before.get("employee_id"),
                             "Removing an hours adjustment", manager_only=True)
    sb().table("manual_hours").delete().eq("org_id", org_id).eq("id", mid).execute()
    # A repeat DELETE of an entry that is already gone changed nothing, so it records nothing (§19.45) —
    # the same `if before:` guard delete_shift has. Without it a double-click logged a "delete" with no
    # person, no date and no hours (11 such rows in one tenant's live log, 2026-08-07..08-20).
    if not before:
        return {"ok": True}
    try:
        who = _who_for_log(authorization, org_id)
        _log_payroll_change(org_id, field="manual_hours", entry_point="manual_hours_delete",
                             employee_id=before.get("employee_id"), work_date=before.get("work_date"),
                             before=before.get("hours"), after=None, source_table="manual_hours",
                             source_id=mid, who=who, reason=before.get("reason"))
    except Exception:
        pass
    return {"ok": True}


def payroll_raw(start: str, end: str, authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Raw payroll inputs for a pay period — actual clocked hours (timelog) + manual adjustments +
    pay rate + W-4 settings per employee. The browser runs the tax calc (so stored figures never go
    stale when rates change), per the StoreOps payroll spec.

    UNGATED SHARED FUNCTION (the get_payroll route-vs-function split): the mig-434 pay gate lives on
    `payroll_raw_route` below, NOT here, so in-process consumers stay byte-identical — the W3
    scheduled builder (notify/workforce_reports._payroll_tax) pre-checks can_see_pay with the
    caller's own token before calling this (fail closed, ValueError), and harness_payroll_data_flow
    proves the ungated computation. Never expose this function over HTTP without the gate."""
    emps = (sb().table("employees").select("employee_id,name,home_store,pay_rate,is_active")
            .eq("org_id", org_id).eq("is_active", True).execute().data) or []
    tl = (sb().table("timelog").select("employee_id,hours,clock_out,work_date,store_code")
          .eq("org_id", org_id).gte("work_date", start).lte("work_date", end).limit(20000).execute().data) or []
    mh = (sb().table("manual_hours").select("employee_id,hours")
          .eq("org_id", org_id).gte("work_date", start).lte("work_date", end).limit(5000).execute().data) or []
    ps = (sb().table("payroll_settings").select("*").eq("org_id", org_id).execute().data) or []
    settings = {s["employee_id"]: s for s in ps}
    clocked, manual = {}, {}
    # employee_id -> {store_code: clocked hours}. RULE FIVE (§3d) store filter: attribute to the store the
    # employee actually CLOCKED IN AT THE MOST this pay period — was unconditionally home_store before,
    # which made a store filter meaningless for any floater and could hide their hours from the store
    # manager who actually worked with them.
    store_hours: dict = {}
    for t in tl:
        if t.get("clock_out") and t.get("hours") is not None:   # only closed punches count
            eid = t["employee_id"]
            hrs = float(t["hours"] or 0)
            clocked[eid] = clocked.get(eid, 0.0) + hrs
            st = (t.get("store_code") or "").strip()
            if st:
                sh = store_hours.setdefault(eid, {})
                sh[st] = sh.get(st, 0.0) + hrs
    for m in mh:
        manual[m["employee_id"]] = manual.get(m["employee_id"], 0.0) + float(m["hours"] or 0)

    # UNIVERSAL FALLBACK (2026-07-18, payroll data-flow audit): an employee with a real SCHEDULE
    # (shifts) but ZERO clock punches/manual hours this range used to vanish from Payroll-with-Tax
    # entirely — real "existing platform data" (the schedule) that /payroll-raw ignored outright,
    # unlike /payroll which already falls back to scheduled hours. ADDITIVE ONLY: only employees who
    # are otherwise completely absent here (ch==0 and mhh==0) gain a row; anyone with real clocked or
    # manual hours is untouched byte-for-byte. Tagged `basis:"scheduled"` (vs the normal "clocked") so
    # the UI can flag it as an estimate, not a substitute for an actual punch.
    zero_ids = [e["employee_id"] for e in emps
                if round(clocked.get(e["employee_id"], 0.0), 2) == 0
                and round(manual.get(e["employee_id"], 0.0), 2) == 0]
    scheduled_hours, scheduled_store = {}, {}
    if zero_ids:
        sh_rows = (sb().table("shifts").select("employee_id,store_code,scheduled_hours,shift_date")
                   .eq("org_id", org_id).eq("is_deleted", False)
                   .gte("shift_date", start).lte("shift_date", end)
                   .in_("employee_id", zero_ids).execute().data) or []
        sched_store_hours: dict = {}
        for s in sh_rows:
            eid = s.get("employee_id")
            hrs = float(s.get("scheduled_hours") or 0)
            scheduled_hours[eid] = scheduled_hours.get(eid, 0.0) + hrs
            st = (s.get("store_code") or "").strip()
            if st:
                d = sched_store_hours.setdefault(eid, {})
                d[st] = d.get(st, 0.0) + hrs
        for eid, d in sched_store_hours.items():
            scheduled_store[eid] = max(d.items(), key=lambda kv: kv[1])[0]

    out = []
    for e in emps:
        eid = e["employee_id"]
        ch = round(clocked.get(eid, 0.0), 2)
        mhh = round(manual.get(eid, 0.0), 2)
        s = settings.get(eid) or {}
        basis = "clocked"
        if ch == 0 and mhh == 0:
            sched_h = round(scheduled_hours.get(eid, 0.0), 2)
            if sched_h == 0:
                continue   # genuinely nothing this period (no punch, no manual entry, no schedule)
            store = scheduled_store.get(eid) or (e.get("home_store") or "")
            total_hours = sched_h
            basis = "scheduled"
        else:
            sh = store_hours.get(eid)
            # manual_hours carries no store_code (mig 045) — those hours have no shift to attribute to,
            # so the row still falls back to home_store only when the employee clocked ZERO shifts.
            store = (max(sh.items(), key=lambda kv: kv[1])[0] if sh else (e.get("home_store") or ""))
            total_hours = round(ch + mhh, 2)
        out.append({"employee_id": eid, "name": e.get("name"), "store": store,
                    "pay_rate": float(e.get("pay_rate") or 0), "clocked_hours": ch, "manual_hours": mhh,
                    "total_hours": total_hours, "basis": basis,
                    "settings": {"filing_status": s.get("filing_status") or "Single",
                                 "allowances": s.get("allowances") or 0, "state": s.get("state") or "NY",
                                 "extra_withholding": float(s.get("extra_withholding") or 0),
                                 "skipped": bool(s.get("skipped"))}})
    ks = scope_keyset(authorization, org_id)
    if ks is not None:
        out = [r for r in out if in_keyset(ks, r.get("store"))]
    out.sort(key=lambda r: r["name"] or "")
    return {"start": start, "end": end, "rows": out}


@router.get("/payroll-raw")
def payroll_raw_route(start: str, end: str, authorization: str = Header(default=""),
                      org_id: str = ORG_ID):
    """HTTP surface for GET /storeops/payroll-raw: payroll_raw() + the mig-434 pay gate — closes
    index gap §19.12 (2026-09-01; this route served pay_rate + W-4 to any span-scoped caller).

    FAIL-CLOSED (403), not strip — the ONE gated payroll surface with this posture, deliberately:
    this feed is ALL-money BY PURPOSE. Every row exists to carry `pay_rate` + the W-4 `settings`
    into the browser-side tax calc (frontend payroll-tax page — its render dereferences
    `row.settings` and multiplies by `row.pay_rate` unconditionally, so a stripped row is a crashed
    page pretending to be an hours report, and there is NO hours-only consumer of this endpoint:
    hours live on GET /payroll, which strips). Its scheduled twin `storeops_payroll_tax`
    (notify/workforce_reports._require_pay_access) already classifies this exact payload ALL-money
    and denies loudly rather than sending an empty lie — the live route now matches. Same gate, same
    per-org config knobs (storeops.tenants.pay_visibility / pay_visible_roles, `employee_pay_rates`
    grant), same denial semantics."""
    if not _payvis.can_see_pay(authorization or "", org_id, client=get_supabase()):
        raise HTTPException(403, "This feed is payroll money (pay rate + W-4 per employee; "
                            "market-manager-and-up per your org's pay-visibility config). "
                            "An admin can widen the pay-visibility roles in the company settings, "
                            "or grant the 'employee_pay_rates' data permission.")
    return payroll_raw(start=start, end=end, authorization=(authorization or ""), org_id=org_id)


# ═══════════════════════════════════════════════════════════════════════════════════════════════
# ORG HIERARCHY (migration 050) — a configurable tree of org units with user-defined levels.
# Stores/employees attach via org_unit_id; a manager assigned to a node sees that node's subtree.
# Span resolution returns store_codes that drop into the existing per-store rollups. RLS is open_all,
# so this is DEFAULT-SCOPING (not a security boundary) until the Phase 5 backend enforcement lands.
# ═══════════════════════════════════════════════════════════════════════════════════════════════

def _span_codes(rows) -> list:
    """Dedup + clean store_codes returned by the span/subtree RPCs."""
    return sorted({(r.get("store_code") or "").strip() for r in (rows or [])
                   if (r.get("store_code") or "").strip()})


def _market_store_codes(org_id: str, market: str) -> set:
    """store_codes in a market — resolved off the CANONICAL union of storeops.stores.market AND
    commcalc.store_mapping.market (app.core.scope.market_store_codes). Was: storeops.stores.market
    ALONE, which made any market that lives — or is only spelled — in store_mapping resolve to the
    EMPTY set (the "3 markets selected, sees nothing" bug: GET /storeops/markets already offered the
    union for the picker, so the picker could offer a market this resolver could not bind). Same
    signature/contract, org-tree-independent."""
    return _cscope.market_store_codes(get_supabase(), org_id, market)


def _login_extra_codes(au: dict, org_id: str) -> set:
    """store_codes implied by an app_user's market + pinned store(s) — the org-tree-independent span,
    so a market/store manager scopes correctly even before the org units/managers are wired.
    Delegates to app.core.scope.login_grant_codes — same comma-split-markets + store_code +
    store_codes contract, one table read total instead of one per market, and markets resolve
    through the canonical union (see _market_store_codes)."""
    return _cscope.login_grant_codes(get_supabase(), org_id, au)


def _caller_app_user(authorization: str, org_id: str = ORG_ID) -> dict:
    """The signed-in caller's app_user row, or {}.

    ★ THE ROW CARRIES THE ORG IT WAS READ FOR (OWNER DIRECTIVE 2026-12-22, §CORE-108.6) ★
    `org_id` is SELECTED, not only filtered on. A caller that must answer "is this person a manager
    OF THIS ORG" then compares a column that is really there; before this, `location_disclosure`
    compared `au["org_id"]` against an unselected key, so the comparison refused EVERY caller and
    blanked a manager's own Time Clock map links. A predicate may only read what this query selects
    — locked by `harness_location_disclosure_lock.py` §C5.
    """
    from app.modules.core.router import _uid_from_token
    uid = _uid_from_token(authorization)
    if not uid:
        return {}
    rows = (sb().table("app_users").select("org_id,role,employee_id,market,store_code,store_codes")
            .eq("org_id", org_id).eq("auth_id", uid).limit(1).execute().data) or []
    return rows[0] if rows else {}


def _rbac_scope_failclosed() -> bool:
    """Fail-closed switch for RBAC scope resolution (Security Controls Spec §1, item 4b). Default ON:
    an UNRESOLVED role (blank, not in the roles table, misconfigured with no scope, or a read error)
    resolves to the MOST RESTRICTIVE existing scope ('self') instead of widening to the whole org
    ('all'). Real roles carry an explicit scope and are unaffected. Break-glass
    RBAC_SCOPE_FAILCLOSED=0 restores the old 'all' fallback via one Railway env change, same
    never-strand-the-operator posture as REQUIRE_AUTH / STRICT_MEMBERSHIP."""
    import os
    return os.environ.get("RBAC_SCOPE_FAILCLOSED", "1").lower() not in ("0", "false", "no", "off")


# Canonical top-level roles are org-wide by DEFAULT — the same precedent _can_edit_setting already
# applies (an 'admin' role edits every setting even with no explicit roles-table grant). Without this,
# RBAC fail-closed collapses an admin/owner/super_admin whose tenant never seeded a roles row to 'self'
# scope, silently hiding almost all data from a full admin (observed 2026-08-18: a Luxelink admin saw
# only his own ~2 stores on the Time Clock report). An EXPLICIT roles-table scope still wins over this.
_ELEVATED_ROLES = {"admin", "owner", "super_admin"}


def _role_scope(org_id: str, role: str) -> str:
    # An unresolved role must not silently grant org-wide reach. Fail CLOSED to 'self' (break-glass
    # RBAC_SCOPE_FAILCLOSED=0 → old 'all') — EXCEPT the canonical top-level roles, which default to
    # 'all' so a tenant that hasn't seeded its roles table doesn't lock its own admins down to one
    # store. A role that exists WITH an explicit scope is always honored over this default.
    r = (role or "").strip()
    elevated = r.lower() in _ELEVATED_ROLES
    fallback = "all" if elevated else ("self" if _rbac_scope_failclosed() else "all")
    if not r:
        return fallback
    try:
        rr = sb().table("roles").select("permissions").eq("org_id", org_id).eq("name", role).limit(1).execute().data or []
        if not rr:
            return fallback                                    # unknown role → restrictive (elevated → 'all')
        return ((rr[0].get("permissions") or {}).get("scope")) or fallback
    except Exception:
        return fallback                                        # roles read failed → restrictive (elevated → 'all')


def role_is_self_scoped(org_id: str, role, rbac_on=None) -> bool:
    """Is a caller holding `role` SELF-scoped (a rep — sees only their own numbers)? THE one answer both the
    payout surfaces (`commcalc.router._caller_rep_keys` → `payout_audience.resolve`) and `/me`'s viewer payload
    (the nav) ask, so the menu and the server can never disagree about who is an employee (index §6j).
    RBAC off → never. `rbac_on` lets a caller that already checked `_rbac_enabled` skip the second read.

    TWO WAYS TO BE AN INDIVIDUAL CONTRIBUTOR (owner directive 2026-10-05, §14w). `scope == 'self'` is
    the original one, and it is NOT how this tenant's reps are configured: the house `sales_rep` role
    carries `scope = 'store'`, which is why "the flags should only be seen by them for thier own"
    silently did nothing — every per-rep narrowing in the platform hangs off this one answer and this
    answer was False for every rep. A role that DECLARES `people_visibility = 'self'` is now also an
    individual contributor here, so one declaration narrows the schedule, the punch list AND the
    per-rep report rows instead of each surface needing its own switch."""
    on = _rbac_enabled(org_id) if rbac_on is None else bool(rbac_on)
    if not on:
        return False
    role = (role or "").strip()
    scope = _role_scope(org_id, role)
    if scope == "self":
        return True
    # The declaration is read with the CANONICAL scope stamped on it, never off the raw permissions
    # blob: `_role_scope` is the authoritative resolution (it honours the elevated-role and
    # fail-closed defaults for a role whose row carries no `scope` key), and `people_visibility`
    # derives from `scope` when nothing is declared. Reading the blob directly made a DM or an owner
    # whose row omits `scope` derive 'self' and read as an individual contributor — caught by
    # harness_payout_audience.py G5 before it shipped.
    perms = dict(_role_permissions(org_id, role) or {})
    perms["scope"] = scope
    return _cscope.people_visibility(perms) == _cscope.PEOPLE_SELF


def _role_permissions(org_id: str, role: str) -> dict:
    """Full roles.permissions jsonb for a role name (scope, scheduling_reach, page/report
    overrides, …). Empty dict on missing role / read failure — every consumer here treats a blank
    dict as the safe default (app.core.scope.scheduling_reach -> 'org')."""
    if not role:
        return {}
    try:
        rr = sb().table("roles").select("permissions").eq("org_id", org_id).eq("name", role).limit(1).execute().data or []
        return (rr[0].get("permissions") or {}) if rr else {}
    except Exception:
        return {}


def _caller_span_codes(authorization: str, org_id: str = ORG_ID) -> list:
    """store_codes the SIGNED-IN manager may see: the org-unit subtree(s) they manage UNION the
    market + store(s) pinned on their login (so a market manager resolves their stores even before
    the org tree is wired). An individual contributor (scope 'self') has no team → []. Empty list =
    no resolvable scope."""
    au = _caller_app_user(authorization, org_id)
    if not au:
        return []
    if _role_scope(org_id, (au.get("role") or "").strip()) == "self":
        return []
    codes: set = set()
    eid = (au.get("employee_id") or "").strip()
    if eid:
        rows = sb().rpc("org_span_for_manager", {"p_org_id": org_id, "p_employee_id": eid}).execute().data
        codes |= set(_span_codes(rows))
    codes |= _login_extra_codes(au, org_id)
    return sorted(codes)


def _roster_keyset_for(authorization: str, org_id: str, au: dict, perms: dict):
    """-> (keyset|None, why) for an EMPLOYEE PICKER read. The single place the roster reach is
    resolved, shared by GET /employees?all_company=true and GET /employees/visible so the two can
    never drift (they did: /visible carried a hand-rolled address widening and its own 'scope'
    ladder, /employees used the reporting span).

    Each of the two I/O-bearing inputs is fetched ONLY for the reach that actually reads it — the
    employee's home_store for an own-store reach, the org-unit subtree for a market/region reach —
    so this costs no extra round trip on the hot path."""
    reach = _cscope.roster_reach(perms)
    hs = (_cscope.employee_home_store(get_supabase(), org_id, (au or {}).get("employee_id"))
          if reach == _cscope.ROSTER_OWN_STORE else None)
    units = _caller_span_codes(authorization, org_id) if reach == _cscope.ROSTER_SPAN else None
    return _cscope.roster_keyset(get_supabase(), org_id, role_perms=perms, app_user=au,
                                 employee_home_store=hs, org_unit_codes=units)


def _unit_store_codes(org_id: str, unit_id: str) -> list:
    """store_codes under a chosen unit's subtree (for a manager/admin who picks a node)."""
    rows = sb().rpc("org_store_codes_for_unit", {"p_org_id": org_id, "p_unit_id": unit_id}).execute().data
    return _span_codes(rows)


@router.get("/org/tree")
def org_tree(org_id: str = ORG_ID):
    """Full org tree for the admin page: levels + units (with parent/level/store_count/managers) +
    the stores not yet placed in any unit."""
    levels = sb().table("org_levels").select("*").eq("org_id", org_id).order("rank").execute().data or []
    units  = sb().table("org_units").select("*").eq("org_id", org_id).order("sort_order").execute().data or []
    mgrs   = sb().table("org_managers").select("*").eq("org_id", org_id).execute().data or []
    stores = sb().table("stores").select("store_code,address,market,org_unit_id").eq("org_id", org_id).execute().data or []
    emps   = sb().table("employees").select("employee_id,name").eq("org_id", org_id).execute().data or []
    name_by = {e.get("employee_id"): e.get("name") for e in emps if e.get("employee_id")}
    store_cnt, mgr_by = {}, {}
    for s in stores:
        u = s.get("org_unit_id")
        if u:
            store_cnt[u] = store_cnt.get(u, 0) + 1
    for m in mgrs:
        mgr_by.setdefault(m.get("unit_id"), []).append(
            {"employee_id": m.get("employee_id"), "name": name_by.get(m.get("employee_id"), m.get("employee_id"))})
    for u in units:
        u["store_count"] = store_cnt.get(u["id"], 0)
        u["managers"] = mgr_by.get(u["id"], [])
    unassigned = sorted([s for s in stores if not s.get("org_unit_id")],
                        key=lambda s: (s.get("market") or "", s.get("address") or ""))
    return {"levels": levels, "units": units, "unassigned_stores": unassigned}


@router.post("/org/seed")
def org_seed(org_id: str = ORG_ID,
             authorization: str = Header(default="")):
    """(Re)build Company -> Market -> stores from storeops.stores. Idempotent; manual placements survive."""
    require_not_individual_contributor(auth_str(authorization), org_id, "Rebuilding the company structure")
    res = sb().rpc("seed_org_from_stores", {"p_org_id": org_id}).execute()
    return {"ok": True, "result": getattr(res, "data", None)}


# Standard corporate ladder + departments — the one-click scaffold.
_STD_LEVELS = ["Executive", "Director", "Regional Manager", "District Manager", "Store Manager", "Sales Consultant"]
_STD_DEPTS = ["Finance", "Human Resources", "Marketing", "IT", "Inventory", "Operations", "Sales"]


@router.post("/org/build-standard")
def org_build_standard(org_id: str = ORG_ID,
                       authorization: str = Header(default="")):
    """⚠️ REPLACES the org structure with a standard corporate org: Company (Executive) → departments
    (Director) → from existing markets/stores under Sales: Region (Regional Manager) → District
    (District Manager) → Store (Store Manager); sales consultants are the employees under each store
    (via home_store). The user then just assigns the people (CEO/COO/CFO on Company, Directors on
    departments, etc.). Wipes the current units/levels/manager-assignments first (store + employee
    placements are detached, not deleted)."""
    require_not_individual_contributor(auth_str(authorization), org_id, "Replacing the company structure")
    c = sb()
    # 1. detach stores + employees from any unit (avoid FK violations on the wipe)
    unit_ids = [u["id"] for u in (c.table("org_units").select("id").eq("org_id", org_id).execute().data or [])]
    if unit_ids:
        for i in range(0, len(unit_ids), 100):
            chunk = unit_ids[i:i + 100]
            c.table("stores").update({"org_unit_id": None}).eq("org_id", org_id).in_("org_unit_id", chunk).execute()
            c.table("employees").update({"org_unit_id": None}).eq("org_id", org_id).in_("org_unit_id", chunk).execute()
    # 2. wipe units (cascades managers + children) then levels
    c.table("org_units").delete().eq("org_id", org_id).execute()
    c.table("org_levels").delete().eq("org_id", org_id).execute()

    # 3. the 6-level corporate ladder
    lvl = {}
    for rank, name in enumerate(_STD_LEVELS):
        r = c.table("org_levels").insert({"org_id": org_id, "name": name, "rank": rank}).execute()
        lvl[name] = r.data[0]["id"]

    def mk(name, level, parent_id, code=None):
        r = c.table("org_units").insert({"org_id": org_id, "name": name, "level_id": lvl[level],
                                         "parent_id": parent_id, "code": code}).execute()
        return r.data[0]["id"]

    # 4. Company (Executive) + departments (Director)
    root = mk("Company", "Executive", None, "__ROOT__")
    dept = {d: mk(d, "Director", root, f"dept:{d.lower()}") for d in _STD_DEPTS}

    # 5. retail line under Sales, from the existing markets/stores
    sales = dept["Sales"]
    stores = c.table("stores").select("store_code,address,market").eq("org_id", org_id).execute().data or []
    district_by_market = {}
    placed = 0
    for s in stores:
        code = (s.get("store_code") or "").strip()
        if not code:
            continue
        mkt = (s.get("market") or "").strip() or "Unassigned"
        if mkt not in district_by_market:
            reg = mk(f"{mkt} Region", "Regional Manager", sales, f"region:{mkt.lower()}")
            district_by_market[mkt] = mk(f"{mkt} District", "District Manager", reg, f"district:{mkt.lower()}")
        store_node = mk(s.get("address") or code, "Store Manager", district_by_market[mkt])
        c.table("stores").update({"org_unit_id": store_node}).eq("store_code", code).eq("org_id", org_id).execute()
        placed += 1

    return {"ok": True, "levels": _STD_LEVELS, "departments": _STD_DEPTS,
            "markets": len(district_by_market), "stores_placed": placed}


# ── org-structure request models (item 15 part 7a) — LaxModel so existing callers never break; fields
#    the handler validates itself (rank/int, is_active) are Any so a 400/no-op path stands, not a 422;
#    PUT/PATCH handlers use body.model_fields_set to keep "update only the keys actually sent". ──────
class OrgLevelCreateIn(LaxModel):
    name: str = ""
    rank: Any = None


class OrgLevelUpdateIn(LaxModel):
    name: str = ""
    rank: Any = None


class OrgUnitCreateIn(LaxModel):
    name: str = ""
    parent_id: Any = None
    level_id: Any = None
    sort_order: Any = None


class OrgUnitUpdateIn(LaxModel):
    name: str = ""
    parent_id: Any = None
    level_id: Any = None
    sort_order: Any = None
    is_active: Any = None


class OrgManagerAddIn(LaxModel):
    employee_id: str = ""


class OrgUnitRefIn(LaxModel):
    unit_id: Any = None


# ── levels ───────────────────────────────────────────────────────────────────────────────────────
@router.get("/org/levels")
def org_levels_list(org_id: str = ORG_ID):
    return sb().table("org_levels").select("*").eq("org_id", org_id).order("rank").execute().data or []


@router.post("/org/levels")
def org_level_create(body: OrgLevelCreateIn, org_id: str = ORG_ID,
                     authorization: str = Header(default="")):
    require_not_individual_contributor(auth_str(authorization), org_id, "Creating an org level")
    name = (body.name or "").strip()
    if not name:
        raise HTTPException(400, "Level name required.")
    rank = body.rank
    if rank is None:
        top = sb().table("org_levels").select("rank").eq("org_id", org_id).order("rank", desc=True).limit(1).execute().data or []
        rank = (top[0]["rank"] + 1) if top else 0
    row = {"org_id": org_id, "name": name, "rank": int(rank)}
    r = sb().table("org_levels").insert(row).execute()
    return r.data[0] if r.data else row


@router.put("/org/levels/{level_id}")
def org_level_update(level_id: int, body: OrgLevelUpdateIn, org_id: str = ORG_ID,
                     authorization: str = Header(default="")):
    """org_id-scoped so a foreign level_id is a no-op instead of a cross-tenant write."""
    require_not_individual_contributor(auth_str(authorization), org_id, "Editing an org level")
    upd = {}
    sent = body.model_fields_set
    if "name" in sent:
        upd["name"] = (body.name or "").strip()
    if "rank" in sent:
        upd["rank"] = int(body.rank)
    if upd:
        sb().table("org_levels").update(upd).eq("id", level_id).eq("org_id", org_id).execute()
    return {"ok": True}


@router.delete("/org/levels/{level_id}")
def org_level_delete(level_id: int, org_id: str = ORG_ID,
                     authorization: str = Header(default="")):
    """org_id-scoped so a foreign level_id is a no-op instead of a cross-tenant delete."""
    require_not_individual_contributor(auth_str(authorization), org_id, "Deleting an org level")
    used = sb().table("org_units").select("id").eq("org_id", org_id).eq("level_id", level_id).limit(1).execute().data or []
    if used:
        raise HTTPException(409, "This level is in use by one or more units — reassign them first.")
    sb().table("org_levels").delete().eq("id", level_id).eq("org_id", org_id).execute()
    return {"ok": True}


# ── units ────────────────────────────────────────────────────────────────────────────────────────
@router.post("/org/units")
def org_unit_create(body: OrgUnitCreateIn, org_id: str = ORG_ID,
                    authorization: str = Header(default="")):
    require_not_individual_contributor(auth_str(authorization), org_id, "Creating an org unit")
    name = (body.name or "").strip()
    if not name:
        raise HTTPException(400, "Unit name required.")
    row = {"org_id": org_id, "name": name, "parent_id": body.parent_id,
           "level_id": body.level_id, "sort_order": body.sort_order or 0}
    r = sb().table("org_units").insert(row).execute()
    return r.data[0] if r.data else row


@router.put("/org/units/{unit_id}")
def org_unit_update(unit_id: str, body: OrgUnitUpdateIn, org_id: str = ORG_ID,
                    authorization: str = Header(default="")):
    """Rename / re-level / reorder / MOVE (set parent_id). Guards against cycles (can't move a unit
    under itself or a descendant)."""
    require_not_individual_contributor(auth_str(authorization), org_id, "Editing an org unit")
    upd = {}
    sent = body.model_fields_set
    for k in ("name", "parent_id", "level_id", "sort_order", "is_active"):
        if k in sent:
            upd[k] = getattr(body, k)
    if "name" in upd:
        upd["name"] = (upd["name"] or "").strip()
    new_parent = upd.get("parent_id")
    if new_parent:
        if new_parent == unit_id:
            raise HTTPException(400, "A unit can't be its own parent.")
        sub = sb().rpc("org_subtree", {"p_org_id": org_id, "p_unit_id": unit_id}).execute().data or []
        if any(n.get("id") == new_parent for n in sub):
            raise HTTPException(400, "Can't move a unit under its own descendant.")
    upd["updated_at"] = datetime.now(timezone.utc).isoformat()
    sb().table("org_units").update(upd).eq("id", unit_id).eq("org_id", org_id).execute()
    return {"ok": True}


@router.delete("/org/units/{unit_id}")
def org_unit_delete(unit_id: str, org_id: str = ORG_ID,
                    authorization: str = Header(default="")):
    """Delete a unit + its descendants (cascade). Stores/employees in the subtree are detached
    (org_unit_id -> NULL) FIRST so they become 'unassigned' rather than violating the FK.
    org_id-scoped throughout so a foreign unit_id is a no-op instead of a cross-tenant delete —
    the RPC already filters by org, but the final delete previously ran unconditionally even when
    the subtree resolved empty (i.e. the id wasn't the caller's)."""
    require_not_individual_contributor(auth_str(authorization), org_id, "Deleting an org unit")
    sub = sb().rpc("org_subtree", {"p_org_id": org_id, "p_unit_id": unit_id}).execute().data or []
    ids = [n["id"] for n in sub if n.get("id")]
    if ids:
        sb().table("stores").update({"org_unit_id": None}).eq("org_id", org_id).in_("org_unit_id", ids).execute()
        sb().table("employees").update({"org_unit_id": None}).eq("org_id", org_id).in_("org_unit_id", ids).execute()
    sb().table("org_units").delete().eq("id", unit_id).eq("org_id", org_id).execute()
    return {"ok": True}


# ── managers ───────────────────────────────────────────────────────────────────────────────────
@router.post("/org/units/{unit_id}/managers")
def org_unit_add_manager(unit_id: str, body: OrgManagerAddIn, org_id: str = ORG_ID,
                         authorization: str = Header(default="")):
    require_not_individual_contributor(auth_str(authorization), org_id, "Assigning a manager to an org unit")
    eid = (body.employee_id or "").strip()
    if not eid:
        raise HTTPException(400, "employee_id required.")
    existing = (sb().table("org_managers").select("id").eq("org_id", org_id).eq("unit_id", unit_id)
                .eq("employee_id", eid).limit(1).execute().data) or []
    if existing:
        return existing[0]
    row = {"org_id": org_id, "unit_id": unit_id, "employee_id": eid}
    r = sb().table("org_managers").insert(row).execute()
    return r.data[0] if r.data else row


@router.delete("/org/units/{unit_id}/managers/{employee_id}")
def org_unit_remove_manager(unit_id: str, employee_id: str, org_id: str = ORG_ID,
                            authorization: str = Header(default="")):
    """org_id-scoped so a foreign unit_id/employee_id pair is a no-op instead of a cross-tenant delete."""
    require_not_individual_contributor(auth_str(authorization), org_id, "Removing a manager from an org unit")
    sb().table("org_managers").delete().eq("unit_id", unit_id).eq("employee_id", employee_id).eq("org_id", org_id).execute()
    return {"ok": True}


# ── attach a store to a unit (or unassign with unit_id=null) ─────────────────────────────────────
@router.put("/org/stores/{store_code}/unit")
def org_assign_store(store_code: str, body: OrgUnitRefIn, org_id: str = ORG_ID,
                     authorization: str = Header(default="")):
    """org_id-scoped so a foreign store_code is a no-op instead of a cross-tenant write — this
    previously took NO org filter at all."""
    require_not_individual_contributor(auth_str(authorization), org_id, "Moving a store in the company structure")
    sb().table("stores").update({"org_unit_id": body.unit_id}).eq("store_code", store_code).eq("org_id", org_id).execute()
    return {"ok": True}


# ── EMPLOYEE org chart: where each person sits in the tree ────────────────────────────────────────
@router.get("/org/employees")
def org_employees(include_inactive: bool = False, org_id: str = ORG_ID):
    """Every employee with the unit they roll up to — a DIRECT employees.org_unit_id wins, else their
    home_store -> stores.org_unit_id. Plus is_manager (assigned to any node). Powers the org chart."""
    q = sb().table("employees").select("id,employee_id,name,home_store,role,is_active,org_unit_id").eq("org_id", org_id)
    if not include_inactive:
        q = q.eq("is_active", True)
    emps = q.order("name").execute().data or []
    stores = sb().table("stores").select("store_code,address,org_unit_id").eq("org_id", org_id).execute().data or []
    unit_by_store = {}
    for s in stores:
        u = s.get("org_unit_id")
        if not u:
            continue
        for k in (s.get("store_code"), s.get("address")):
            if k:
                unit_by_store[str(k).strip().upper()] = u
    mgr_ids = {m.get("employee_id") for m in (sb().table("org_managers").select("employee_id").eq("org_id", org_id).execute().data or [])
               if m.get("employee_id")}
    out = []
    for e in emps:
        hs = str(e.get("home_store") or "").strip().upper()
        out.append({
            "id": e.get("id"),                                         # stable PK — assign keys on this
            "employee_id": e.get("employee_id"), "name": e.get("name"),
            "home_store": e.get("home_store"), "role": e.get("role"),
            "is_active": e.get("is_active", True),
            "org_unit_id": e.get("org_unit_id"),                       # direct placement (override)
            "resolved_unit_id": e.get("org_unit_id") or unit_by_store.get(hs),  # where they show
            "placed_by": "direct" if e.get("org_unit_id") else ("home_store" if unit_by_store.get(hs) else None),
            "is_manager": e.get("employee_id") in mgr_ids,
        })
    return {"employees": out}


@router.put("/org/employees/{row_id}/unit")
def org_assign_employee(row_id: str, body: OrgUnitRefIn, org_id: str = ORG_ID,
                        authorization: str = Header(default="")):
    """Place an employee directly on a unit (overrides the home-store rollup — for managers / roving /
    overhead staff). unit_id=null clears the override so they fall back to their home store's unit.

    Keys on the employees PRIMARY KEY (id), NOT the optional business employee_id — that field is NULL
    for some staff, so keying on it made unplaced/no-Emp-ID employees impossible to assign (the update
    matched no row and silently no-op'd)."""
    require_not_individual_contributor(auth_str(authorization), org_id, "Placing an employee in the company structure")
    sb().table("employees").update({"org_unit_id": body.unit_id}) \
        .eq("id", row_id).eq("org_id", org_id).execute()
    return {"ok": True}


# ── the signed-in caller's span (powers the portal "My Team" tab + default frontend scoping) ──────
@router.get("/org/my-span")
def org_my_span(authorization: str = Header(default=""), org_id: str = ORG_ID):
    au = _caller_app_user(authorization, org_id)
    codes = _caller_span_codes(authorization, org_id)   # org tree UNION market/store from the login
    eid = (au.get("employee_id") or "").strip()
    uids = []
    if eid:
        mrows = sb().table("org_managers").select("unit_id").eq("org_id", org_id).eq("employee_id", eid).execute().data or []
        uids = [m["unit_id"] for m in mrows if m.get("unit_id")]
    units = (sb().table("org_units").select("id,name,level_id").eq("org_id", org_id).in_("id", uids).execute().data or []) if uids else []
    return {"employee_id": eid, "store_codes": codes, "units": units, "is_manager": bool(codes)}


@router.get("/employees/visible")
def employees_visible(authorization: str = Header(default=""), org_id: str = ORG_ID):
    """The employee roster the SIGNED-IN caller may pick from on the dashboard, scoped by their role:
    self → just themselves, store → their store('s) employees, market/DM → their markets' stores'
    employees, admin/'all' (or an unidentifiable caller) → everyone. Uses _caller_span_codes (org tree
    UNION the market/store pinned on the login) so it works even before the RBAC master switch is on —
    it only bounds a dropdown, it is NOT the security boundary. Returns the caller's own employee_id so
    the dashboard can default to self."""
    c = sb()
    au = _caller_app_user(authorization, org_id)
    my_eid = (au.get("employee_id") or "").strip()
    role = (au.get("role") or "").strip()
    scope = _role_scope(org_id, role) if au else "all"
    # `id` is the NUMERIC primary key: a shift or a time-off row created on the Schedule page
    # stores it, while a login carries the BUSINESS id ("E45") — the two-id-forms trap (§CORE-33.2).
    # A picker that carries only one form cannot name the person on half the rows, so it carries
    # both. Nothing personal is added: this stays names, store and role.
    rows = (c.table("employees").select("id,employee_id,name,home_store,role,is_active")
            .eq("org_id", org_id).execute().data or [])
    rows = [r for r in rows if r.get("employee_id") and r.get("is_active", True)]
    # The store/market resolution now runs through `core.scope.roster_keyset`, the same helper
    # GET /employees?all_company=true uses, so the two pickers cannot drift. It replaced a
    # hand-rolled copy here that re-scanned `stores` for the address widening on every call and
    # missed the Store-Matching SYNONYMS `widen_codes_to_keys` honours — a store whose sales files
    # spell it differently was simply absent from this dropdown. The REACH LADDER below is
    # deliberately unchanged, self-only branch included.
    if not au or scope == "all":
        why = "scope 'all' (or an unidentifiable caller) — the whole roster"
    elif scope == "self":
        # UNCHANGED reach: this dashboard picker has always meant "just me" for a self-scoped
        # person, and widening it is a separate decision from tonight's closing-sheet fix.
        rows, why = [r for r in rows if str(r.get("employee_id")) == my_eid], "scope 'self' — self only"
    else:
        ks, why = _cscope.roster_keyset(
            get_supabase(), org_id, role_perms={"scope": scope, "scheduling_reach": _cscope.REACH_SPAN},
            app_user=au,
            employee_home_store=_cscope.employee_home_store(get_supabase(), org_id, my_eid),
            org_unit_codes=_caller_span_codes(authorization, org_id))
        rows = _cscope.roster_visible(rows, ks, my_employee_id=my_eid)
    rows.sort(key=lambda r: (str(r.get("home_store") or ""), str(r.get("name") or "")))
    return {"employee_id": my_eid, "scope": scope, "roster_why": why,
            "is_manager": scope not in ("self",), "employees": rows}


@router.get("/org/my-team")
def org_my_team(authorization: str = Header(default=""), unit_id: str = "", org_id: str = ORG_ID):
    """The caller's TEAM as the org subtree below the unit(s) they manage: each node = an org unit
    with its manager(s), the employees that roll up to it (via org_unit_id or home_store), and its
    child units (recursive). Drives the hierarchical 'My Team' — regional → market managers → their
    employees → … at any depth. Admins / the /storeops/team picker may pass a unit_id to view a node;
    a manager is restricted to their own assigned units."""
    c = sb()
    try:
        eid = _caller_employee_id(authorization)
    except HTTPException:
        eid = ""
    my_unit_ids = []
    if eid:
        mrows = c.table("org_managers").select("unit_id").eq("org_id", org_id).eq("employee_id", eid).execute().data or []
        my_unit_ids = [m["unit_id"] for m in mrows if m.get("unit_id")]
    unrestricted = caller_scope(authorization, org_id) is None   # admin / 'all' / enforcement off
    if unit_id and (unrestricted or unit_id in my_unit_ids):
        roots = [unit_id]
    else:
        roots = my_unit_ids
    if not roots:
        return {"is_manager": False, "tree": []}
    levels = c.table("org_levels").select("id,name,rank").eq("org_id", org_id).execute().data or []
    lvl_name = {l["id"]: l.get("name") for l in levels}
    lvl_rank = {l["id"]: l.get("rank") for l in levels}
    units = c.table("org_units").select("id,name,parent_id,level_id,sort_order").eq("org_id", org_id).execute().data or []
    unit_by = {u["id"]: u for u in units}
    children = {}
    for u in units:
        children.setdefault(u.get("parent_id"), []).append(u)
    for k in children:
        children[k].sort(key=lambda u: (u.get("sort_order") or 0, u.get("name") or ""))
    mrows_all = c.table("org_managers").select("unit_id,employee_id").eq("org_id", org_id).execute().data or []
    emps = c.table("employees").select("employee_id,name,role,home_store,org_unit_id,is_active").eq("org_id", org_id).execute().data or []
    name_by_eid = {e.get("employee_id"): e.get("name") for e in emps if e.get("employee_id")}
    mgr_eids = {m.get("employee_id") for m in mrows_all}
    mgr_by_unit = {}
    for m in mrows_all:
        mgr_by_unit.setdefault(m.get("unit_id"), []).append(
            {"employee_id": m.get("employee_id"), "name": name_by_eid.get(m.get("employee_id"), m.get("employee_id"))})
    stores = c.table("stores").select("store_code,org_unit_id").eq("org_id", org_id).execute().data or []
    unit_by_storecode = {(s.get("store_code") or "").strip().upper(): s.get("org_unit_id")
                         for s in stores if (s.get("store_code") or "").strip()}
    emp_by_unit = {}
    for e in emps:
        if not e.get("is_active", True):
            continue
        u = e.get("org_unit_id") or unit_by_storecode.get((e.get("home_store") or "").strip().upper())
        if not u:
            continue
        emp_by_unit.setdefault(u, []).append(
            {"employee_id": e.get("employee_id"), "name": e.get("name"), "role": e.get("role"),
             "home_store": e.get("home_store"), "is_manager": e.get("employee_id") in mgr_eids})

    def build(uid, depth=0):
        u = unit_by.get(uid)
        if not u or depth > 12:
            return None
        kids = [build(ch["id"], depth + 1) for ch in children.get(uid, [])]
        return {"unit_id": uid, "name": u.get("name"),
                "level": lvl_name.get(u.get("level_id")), "rank": lvl_rank.get(u.get("level_id")),
                "managers": mgr_by_unit.get(uid, []),
                "employees": sorted(emp_by_unit.get(uid, []), key=lambda x: (x.get("name") or "")),
                "children": [k for k in kids if k]}

    tree = [t for t in (build(r) for r in roots) if t]
    return {"is_manager": True, "tree": tree}


# ═══════════════════════════════════════════════════════════════════════════════════════════════
# PHASE 5 — span ENFORCEMENT for scoped reads. GATED on the RBAC master switch (app_config.
# rbac_enabled): when login enforcement is OFF (today's default) this is a strict NO-OP, so the app
# keeps working exactly as before. When ON, a non-admin manager's reads are filtered to the stores in
# their org-unit span; an 'all'-scope (admin) role and any caller we can't identify stay unrestricted.
# This is application-layer scoping; full DB-level lockdown (RLS keyed on auth.uid) is a later step.
# ═══════════════════════════════════════════════════════════════════════════════════════════════
def _rbac_enabled(org_id: str = ORG_ID) -> bool:
    try:
        rows = sb().table("app_config").select("rbac_enabled").eq("id", 1).limit(1).execute().data or []
        return bool(rows and rows[0].get("rbac_enabled"))
    except Exception:
        return False


def caller_scope(authorization: str, org_id: str = ORG_ID, *, since=None, until=None):
    """How to scope a read for the signed-in caller.
    Returns None  -> UNRESTRICTED (enforcement off, no/invalid token, unprovisioned, or 'all' scope).
    Returns a SET of store_codes the caller may see otherwise (a manager's span; possibly empty).

    `since`/`until` bound the EVIDENCE scan that now resolves the span (see below). They are optional
    because ~90 call sites predate them and a span is honest without a window — the scan is keyed on
    the caller's own employee_id, so unbounded it is one person's shift history, not a table sweep.
    A surface that knows the period it is reporting should pass it: "which stores can I see for
    September" then reads as "where I was in September" rather than "where I have ever been"."""
    if not _rbac_enabled(org_id):
        return None
    from app.modules.core.router import _uid_from_token
    uid = _uid_from_token(authorization)
    if not uid:
        return None
    rows = sb().table("app_users").select("role,employee_id,market,store_code,store_codes").eq("org_id", org_id).eq("auth_id", uid).limit(1).execute().data or []
    if not rows:
        return None
    u = rows[0]
    scope = _role_scope(org_id, (u.get("role") or "").strip())
    if scope == "all":
        return None
    eid = (u.get("employee_id") or "").strip()
    span = set()
    if eid:
        spans = sb().rpc("org_span_for_manager", {"p_org_id": org_id, "p_employee_id": eid}).execute().data
        span = set(_span_codes(spans))
    # Market/store managers not yet wired into the org tree fall back to the store(s) — and, for a
    # scope that can USE a market, the market(s) — pinned on their app_user, so scoping works before
    # the org units/managers are assigned. Reps ('self') are pinned to their own store by the
    # frontend, so their read scope stays empty here.
    #
    # A MARKET PIN DOES NOT WIDEN A STORE-SCOPED ROLE (owner directive 2026-10-05, index §14w:
    # "they shoudl be gated out of all stores other and thier own"). A market is "what area this
    # person covers", which is a manager's fact; `scope = 'store'` says this login covers a STORE.
    # Reading the market here is what made the sales report, the flags queue and every other
    # store-keyed report company-wide for a rep: measured read-only 2026-10-05, 32 of the 90
    # store/self-scoped logins resolved stores they do not work at — one rep at a single Chicago
    # store resolved 27 of them. `self_store_codes` has refused market grants for a store/self scope
    # since ruling #7, and `roster_keyset` already applied that refusal to the name picker; Q1 now
    # draws the same line, so the class is closed instead of one surface at a time.
    #
    # THE BASIS IS EVIDENCE, NOT A PIN (owner directive 2026-10-05, index §14x): *"the store pin is
    # not desired, the employee shoudl have teh visibility in the store they have been schduled and
    # actually worked and only their numbers, the concept of home store does not apply for
    # vistibility into the performance of the store"*.
    #
    # This function no longer decides. It dereferences `core.scope.visible_store_codes`, the ONE home
    # for "whose stores reach this login", which reads the SAME declared `people_visibility` fact the
    # person dimension reads — so an individual contributor resolves where they were scheduled or
    # clocked in (no pin, no home_store, no market), and a manager resolves assigned-or-worked. The
    # tier decision is config, never a role name spelled here (RULE TWO).
    #
    # NOT STRICTLY NARROWING, and that is the point: measured 2026-10-05, the 71 self-visibility
    # logins hold 84 pinned stores and have evidence at 354. A rep sees MORE stores and, at every one
    # of them, only their own rows — the person half of the same declaration. The two ship together;
    # `harness_people_visibility_lock.py` fails the build if a per-rep store-keyed report carries one
    # without the other.
    if scope != "all":
        perms = dict(_role_permissions(org_id, (u.get("role") or "").strip()) or {})
        perms["scope"] = scope
        codes, _why = _cscope.visible_store_codes(
            get_supabase(), org_id, role_perms=perms, app_user=u,
            org_unit_codes=span, since=since, until=until)
        if codes is None:                       # an 'all'-tier role under a non-'all' scope
            return None
        span = set(codes)
    return span


def scope_keyset(authorization: str, org_id: str = ORG_ID, *, since=None, until=None):
    """None = unrestricted; else a set of UPPER store keys (store_codes + their addresses) the caller
    may see — so rows whose store field is EITHER a code or an address still match. caller_scope()
    is UNCHANGED; only the widening (code -> code+address) now runs off app.core.scope's cached,
    unioned market index instead of a fresh storeops.stores scan per request — same contract, and it
    additionally picks up the address for a store_code that exists only in commcalc.store_mapping.

    `since`/`until` are passed straight through to `caller_scope`'s evidence scan; see it for why
    they are optional."""
    codes = caller_scope(authorization, org_id, since=since, until=until)
    if codes is None:
        return None
    return _cscope.widen_codes_to_keys(get_supabase(), org_id, codes)


def in_keyset(keyset, *vals) -> bool:
    """True when unrestricted (keyset None) or any of vals matches an allowed store key."""
    if keyset is None:
        return True
    return any(str(v or "").strip().upper() in keyset for v in vals)


def _emp_ids_window_from_rows(rows, start_key, end_key=None):
    """Derive a bounded (since, until) date window for scope_emp_ids' 'worked at' resolution from
    ROWS THE CALLER ALREADY FETCHED — for the call sites that take no start/end query params of
    their own (time-off, shift-swaps). Falls back to a single-day window anchored on today when
    there's nothing to bound from; that's safe because an empty rows list stays empty after the
    eids filter regardless — this only exists to keep reporting_employee_ids from scanning full
    shift/timelog history on every call."""
    end_key = end_key or start_key
    dates = [str(r.get(start_key))[:10] for r in (rows or []) if r.get(start_key)]
    dates += [str(r.get(end_key))[:10] for r in (rows or []) if r.get(end_key)]
    if not dates:
        today = _date.today().isoformat()
        return today, today
    return min(dates), max(dates)


def scope_emp_ids(authorization: str, org_id: str = ORG_ID, *, since: str = None, until: str = None):
    """employee_ids in the caller's span (None = UNRESTRICTED). For employee-keyed tables
    (time-off, swaps, manual-hours, timeclock) that carry no store column — resolves by HOME STORE
    **union WHERE THEY ACTUALLY WORKED** (a non-deleted shift or a time-log at a store inside the
    span), via app.core.scope.reporting_employee_ids. This is the "employees move around" fix: a
    borrowed rep working a manager's store used to be invisible to that manager on these surfaces
    (home_store-only resolution). It WIDENS visibility versus before — see docs/handoffs/people.md
    for the before/after proof. `since`/`until` bound the "worked at" half so this never turns into
    a full shifts/timelog history scan; every call site passes a window derived from its own query
    (its own start/end params, or _emp_ids_window_from_rows over what it already fetched)."""
    ks = scope_keyset(authorization, org_id)
    if ks is None:
        return None
    return _cscope.reporting_employee_ids(get_supabase(), org_id, ks, since=since, until=until)


# ═══════════════════════════════════════════════════════════════════════════════════════════════
# SCHEDULE VISIBILITY — "whose SHIFTS may this caller READ?" (owner directive 2026-10-05, §14w)
# ═══════════════════════════════════════════════════════════════════════════════════════════════
# THE ONE WIRING POINT. Every schedule / attendance read below dereferences `schedule_emp_ids` and
# nothing re-derives it; `harness_people_visibility_lock.py` fails the build if a second
# derivation appears or a wired read stops calling it. The ruling itself lives in
# `app.core.scope.visible_people_keyset` (Q3 of this platform's scope split) — this function is
# only the I/O that feeds it the caller's identity.
#
# NARROWING ONLY. Each call site keeps the store keyset / `scope_emp_ids` filter it already had and
# applies this ON TOP, so this change can never WIDEN what anyone sees.
def schedule_emp_ids(authorization: str, org_id: str = ORG_ID, *, since: str = None, until: str = None):
    """employee_ids whose SHIFTS/PUNCHES the signed-in caller may read.

    None  -> UNRESTRICTED — enforcement off, or no/invalid token, or an unprovisioned login. Same
             posture as `caller_scope`: an in-process/scheduled caller with no header is not a
             browser and must not be silently blanked.
    set() -> deny-all (a provisioned login we cannot tie to an employee sees nothing).

    `since`/`until` bound the "actually worked here" half of a manager's span, exactly as
    `scope_emp_ids` does, so this never becomes a full-history scan."""
    if not _rbac_enabled(org_id):
        return None
    au = _caller_app_user(authorization, org_id)
    if not au:
        return None
    role = (au.get("role") or "").strip()
    perms = dict(_role_permissions(org_id, role) or {})
    perms["scope"] = _role_scope(org_id, role)      # canonical, fail-closed resolution of the scope
    eid = (au.get("employee_id") or "").strip()
    ids, _why = _cscope.visible_people_keyset(
        get_supabase(), org_id, role_perms=perms, app_user=au,
        employee_home_store=_cscope.employee_home_store(get_supabase(), org_id, eid),
        org_unit_codes=_caller_org_unit_codes(authorization, org_id),
        since=since, until=until)
    return _widen_emp_id_forms(org_id, ids)


def _caller_org_unit_codes(authorization: str, org_id: str = ORG_ID) -> list:
    """store_codes of the org-unit subtree(s) this login MANAGES — the org tree ALONE.

    Deliberately NOT `_caller_span_codes`, which also unions the market/store pinned on the login.
    A market pin is "what area this person covers", and for a store-scoped role that is not the same
    question as "who works under me" — reading it is exactly the 3-markets widening that put the
    whole company on a rep's schedule (§14w). `visible_people_keyset` adds the login's market grant
    itself, and only for a scope that can use one."""
    au = _caller_app_user(authorization, org_id)
    eid = (au.get("employee_id") or "").strip() if au else ""
    if not eid:
        return []
    try:
        spans = sb().rpc("org_span_for_manager", {"p_org_id": org_id, "p_employee_id": eid}).execute().data
    except Exception as e:                                  # pragma: no cover - I/O guard
        print(f"WARN _caller_org_unit_codes org_span_for_manager failed: {e}")
        return []
    return _span_codes(spans)


def _widen_emp_id_forms(org_id: str, ids):
    """BOTH id forms for every allowed person (None passes through). A Schedule-page shift stores
    `employees.id` (numeric "45") while the roster, templates and punches store the BUSINESS id
    ("E45") — the identical mismatch `payroll_identity.business_id_alias_map` exists for. Without
    this, a rep whose own shifts carry the numeric form would be filtered out of their OWN schedule.
    Widens FORMS of an already-allowed person only; it can never admit a different person.

    2026-11-27 — that last sentence WAS NOT TRUE, and it is now. This function paired the two forms
    by itself (`if biz in out: out.add(num)`), while the one home for the pairing,
    `payroll_identity.business_id_alias_map`, has refused an AMBIGUOUS numeric id since 2026-07-27: a
    numeric id can BE a different employee's own all-digit business id (A is numeric 42 / "E42", B's
    business id is the literal "42"), so pairing "E42"→"42" quietly admitted B's shifts into A's
    gate. The guard was a thing one caller happened to have; the pairing is one fact, dereferenced
    here now, so the gate and payroll cannot answer it differently."""
    if ids is None:
        return None
    out = {str(i) for i in ids}
    if not out:
        return out
    try:
        emps = sb().table("employees").select("id,employee_id").eq("org_id", org_id).limit(20000).execute().data or []
    except Exception as e:                                  # pragma: no cover - I/O guard
        print(f"WARN schedule_emp_ids id-form widening failed: {e}")
        return out
    for numeric_s, canonical in _business_id_alias_map(emps).items():
        if canonical in out:
            out.add(numeric_s)
        if numeric_s in out:
            out.add(canonical)
    return out


def own_emp_ids(authorization: str, org_id: str = ORG_ID):
    """The employee_ids that are THE CALLER THEMSELVES, in both id forms — never anybody else's.

    This is the answer to `GET /shifts?mine=1`: "of the rows I am allowed to read, which are MINE".
    `schedule_emp_ids` answers a different question — whose shifts may I read — and for a manager
    that is their whole team, which is exactly right for the schedule grid and exactly wrong for a
    page headed "My schedule".

    POSTURE IS THE OPPOSITE OF `schedule_emp_ids`, DELIBERATELY. That one returns None
    (unrestricted) for a tokenless or unprovisioned caller, because an in-process/scheduled caller is
    not a browser and must not be silently blanked. Here, a caller who ASKED for their own rows and
    cannot be tied to an employee gets `set()` — deny-all. There is no legitimate in-process caller
    of `mine=1`, and the failure mode of the other posture is a rep reading their manager's team.

    The identity comes from the TOKEN (`_caller_app_user`), never from a client-supplied id, so a
    caller cannot ask for somebody else's schedule by passing their employee id."""
    au = _caller_app_user(authorization, org_id)
    eid = (au.get("employee_id") or "").strip() if au else ""
    if not eid:
        return set()
    try:
        emps = (sb().table("employees").select("id,employee_id")
                .eq("org_id", org_id).limit(20000).execute().data) or []
    except Exception as e:                                  # pragma: no cover - I/O guard
        print(f"WARN own_emp_ids roster read failed: {e}")
        emps = []
    return set(_own_id_forms(eid, emps))


def keep_visible_people(rows, eids, *fields):
    """Filter `rows` to the people in `eids` (None = unrestricted), matching on any of `fields`.
    One helper so no call site hand-rolls the comparison and silently forgets to stringify."""
    if eids is None:
        return rows
    allowed = {str(e) for e in eids}
    return [r for r in rows
            if any(str(r.get(f) or "") in allowed for f in (fields or ("employee_id",)))]


def gate_person_rows(rows, authorization: str, org_id: str = ORG_ID, *,
                     people_fields=("employee_id",), store_fields=(), since=None, until=None):
    """THE gate for a person-keyed read (§14w). Returns `rows` as this caller may read them.

    WHEN PEOPLE-VISIBILITY RESTRICTS, THE PERSON SET *IS* THE GATE — the store keyset is NOT
    additionally applied. That is deliberate and it is the whole point: a rep's own shift at a store
    they were borrowed to is still their own shift, and once a market pin stops widening a
    store-scoped span (`caller_scope`) a stacked store gate would hide it from them. The person set
    was derived from that same span to begin with, plus the caller themselves, so this cannot reach
    anyone the span did not already allow.

    OTHERWISE the read keeps exactly the gate it had before: the store keyset for a table that
    carries a store column, `scope_emp_ids` for one that does not (time off, swaps)."""
    eids = schedule_emp_ids(authorization, org_id, since=since, until=until)
    if eids is not None:
        return keep_visible_people(rows, eids, *people_fields)
    if store_fields:
        ks = scope_keyset(authorization, org_id)
        if ks is None:
            return rows
        return [r for r in rows if in_keyset(ks, *[r.get(f) for f in store_fields])]
    ids = scope_emp_ids(authorization, org_id, since=since, until=until)
    return keep_visible_people(rows, ids, *people_fields)


# ═══════════════════════════════════════════════════════════════════════════════════════════════
# WRITING *ABOUT A PERSON* — the mirror of the read gate above (owner directive 2026-11-04)
# ═══════════════════════════════════════════════════════════════════════════════════════════════
# `gate_person_rows` answers "whose rows may this caller READ". Four routes wrote rows ABOUT a person
# and asked NOTHING: `POST /manual-hours` + its DELETE (payroll hours for any employee id, no
# `authorization` parameter at all), `POST /time-off`, `POST /shift-swaps` and, in the HR module,
# `GET/PATCH /hr/onboarding/employee/{id}`. Three of those were REPORTED unfixed on 2026-11-01; the
# owner's "Manan was able to … see the adjustment hours" is the fourth and the same fact.
#
# ONE ANSWER, DEREFERENCED, NEVER COPIED: whose people these are is `schedule_emp_ids` — the §14w one
# home the schedule, the punch list and every per-person read already ask. This adds no second
# derivation of a span, no second roster read and no per-route ladder. `role_is_self_scoped` (§6j) is
# likewise the only answer to "is this caller an individual contributor".
#
# POSTURE. `schedule_emp_ids` returns None for an in-process / tokenless / RBAC-off caller, which is
# UNRESTRICTED and stays so — a sweep, a cron and a tenant with logins off behave exactly as before.
# A provisioned login that resolves to nobody gets `set()` and is refused, which is fail-closed.
def _caller_is_platform_admin(authorization: str) -> bool:
    """Is this login the PLATFORM super admin (org-independent)? Asked only on the foreign-tenant
    branch below, so it costs nothing on a normal request."""
    from app.modules.core.router import _uid_from_token
    uid = _uid_from_token(authorization)
    if not uid:
        return False
    try:
        rows = (sb().table("app_users").select("super_admin").eq("auth_id", uid)
                .eq("super_admin", True).limit(1).execute().data) or []
        return bool(rows)
    except Exception:
        return False


def person_write_allowed(authorization: str, org_id: str = ORG_ID, employee_id=None) -> bool:
    """May this caller write a row ABOUT this person? (themselves, or someone they may see)."""
    eids = schedule_emp_ids(authorization, org_id)
    if eids is None:
        # None is UNRESTRICTED and must stay so for the callers it was written for: an in-process
        # sweep, a cron, a tenant with logins off. But a request that DOES carry a token and yet
        # resolves to no app_user row in the org it names is not one of those — it is a login
        # reaching into a tenant it does not belong to, and `schedule_emp_ids` returns None for it
        # (`if not au: return None`). Tenant isolation otherwise rests entirely on
        # MULTI_TENANT_ENFORCE, which is OFF by default. Refused here, platform admins excepted.
        # DEREFERENCED, not re-derived: a direct caller is handed the `Header` default, which is
        # truthy and has no `.strip()`, so `(authorization or "")` was a 500 (index §CORE-36).
        from app.modules.core.auth_header import auth_str
        if auth_str(authorization).strip() and not _caller_app_user(authorization, org_id):
            return _caller_is_platform_admin(authorization)
        return True
    return str(employee_id or "") in {str(e) for e in eids}


def require_not_individual_contributor(authorization: str, org_id: str, what: str) -> None:
    """Refuse an INDIVIDUAL CONTRIBUTOR a manager/admin action that is not ABOUT a person.

    THE ONE HOME for "this act is a manager's", extracted 2026-11-20 from the `manager_only` branch
    of `require_person_write` below — which still dereferences it, so there is one answer and not
    two. It was extracted because the first act that needed it was not about an employee at all: a
    tenant DECLARING a drop-off label type (`storeops/dropoff_label_api`). Passing that write
    through `require_person_write` would have asked `person_write_allowed(..., employee_id=None)`,
    which refuses a MANAGER too, so a copy of the role test would have appeared beside it — the
    second copy the house rules forbid. `role_is_self_scoped` (§6j) is THE answer to who is an
    individual contributor; no role NAME is tested here, so this holds for every tenant.

    FAILS OPEN only where it cannot identify the caller at all: a request with no recognised
    app_user row is not refused HERE, because that is the tenant boundary's job and refusing it here
    would strand an in-process sweep or a tenant with logins off. The surface this guards is also
    carved out of `app.core.rep_surface`, so a confined employee is refused before the handler runs
    and neither gate is the only one.
    """
    au = _caller_app_user(authorization, org_id) or {}
    if au and role_is_self_scoped(org_id, (au.get("role") or "").strip()):
        raise HTTPException(403, f"{what} is a manager action. Your access does not include it.")


def require_person_write(authorization: str, org_id: str, employee_id, what: str,
                         *, manager_only: bool = False) -> None:
    """Refuse a write about a person this caller may not write about. `manager_only` additionally
    refuses an INDIVIDUAL CONTRIBUTOR writing about themselves — adjusting payroll hours is a
    manager's act, and a rep adjusting their own hours is the very thing the owner stopped. That
    half is DEREFERENCED from the one home above, never re-spelled here."""
    if manager_only:
        require_not_individual_contributor(authorization, org_id, what)
    if not person_write_allowed(authorization, org_id, employee_id):
        raise HTTPException(403, f"{what} is not available for this employee — they are not in your team.")


# ═══════════════════════════════════════════════════════════════════════════════════════════════
# PTO ACCRUAL ("Paid Leave Accumulated") — migration 403, band 400-499. RULE TWO: rate/mode/cap/basis
# are CONFIG (storeops.pto_accrual_config, layered org -> role -> employee override), never hard-coded.
# The pure math lives in pto_accrual.py (unit-tested in harness_pto_accrual.py) — everything here is
# I/O: fetch rows, resolve effective config per employee, call the engine, persist a ledger, and push
# the per-store cost to mod-commission's Store Expenses via the shared "system-line" contract.
#
# MONEY-ADJACENT: this produces a NEW, ADDITIVE expense line. It never touches an existing payroll
# payout number (shifts/pay_rate/timelog are only READ here, never written).
# ═══════════════════════════════════════════════════════════════════════════════════════════════

# The commcalc "system-line" receiver is a SEPARATE mod-commission package (not built as of this
# writing — see docs/handoffs/people.md). Calls degrade gracefully: a 404 just means "not deployed
# yet", logged and swallowed — the ledger is still persisted so the numbers can be pulled later via
# GET /pto-accrual/{period} instead of push. INTERNAL_API_BASE_URL lets an operator point this at a
# non-default loopback if the backend's own bind address ever changes; the Railway container binds
# 0.0.0.0:8000 (Dockerfile), so 127.0.0.1:8000 is the correct same-process default.
from app.core.internal_call import internal_api_base, self_call_headers

# Dereferenced, never re-spelled: `app.core.internal_call` is the ONE home for the self-call
# base URL and for the headers such a call must carry (index §CORE-16) — WHO is calling and
# WHICH TENANT they are acting as. Dropping the second is the 2026-10-24 409.
PTO_INTERNAL_API_BASE = internal_api_base()


def _pto_config_rows(org_id: str) -> dict:
    """Fetch every pto_accrual_config row for the org, split by scope. Degrades gracefully (empty
    dict/None) if migration 403 hasn't run yet — a missing table must never break payroll or the
    Store Expenses fill, per contract §5."""
    try:
        rows = sb().table("pto_accrual_config").select("*").eq("org_id", org_id).execute().data or []
    except Exception:
        rows = []
    org_row = next((r for r in rows if r.get("scope") == "org"), None)
    role_rows = {r.get("role"): r for r in rows if r.get("scope") == "role" and r.get("role")}
    emp_rows = {r.get("employee_id"): r for r in rows if r.get("scope") == "employee" and r.get("employee_id")}
    return {"org": org_row, "roles": role_rows, "employees": emp_rows}


def _pto_cfg_for(cfg_rows: dict, employee_id: str, role: str) -> dict:
    return pto_resolve_effective_config(cfg_rows.get("org"), cfg_rows.get("roles", {}).get(role),
                                         cfg_rows.get("employees", {}).get(employee_id))


@router.get("/pto-accrual-config")
def get_pto_accrual_config(org_id: str = ORG_ID):
    """Admin view of the layered PTO accrual config: the org default (falls back to the code default
    if migration 403 hasn't run / no row saved yet), plus every role- and employee-level override row,
    for the admin UI to render and edit."""
    rows_raw = []
    try:
        rows_raw = sb().table("pto_accrual_config").select("*").eq("org_id", org_id).execute().data or []
    except Exception:
        pass
    org_row = next((r for r in rows_raw if r.get("scope") == "org"), None)
    role_rows = [r for r in rows_raw if r.get("scope") == "role"]
    emp_rows = [r for r in rows_raw if r.get("scope") == "employee"]
    effective_org = pto_resolve_effective_config(org_row, None, None)
    return {"org_row": org_row, "effective_org_defaults": effective_org,
            "role_overrides": role_rows, "employee_overrides": emp_rows,
            "code_defaults": PTO_DEFAULT_CONFIG}


_PTO_CFG_FIELDS = ("enabled", "accrual_rate", "mode", "cost_basis", "max_accrual_hours",
                    "hours_per_pto_day", "counts_as_pto_types")


@router.put("/pto-accrual-config")
def put_pto_accrual_config(body: dict, authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Upsert one config row: {scope:'org'|'role'|'employee', role?, employee_id?, ...fields}. Only
    fields present in the body are written — omitted fields on a role/employee override row mean
    "inherit" (see pto_accrual.resolve_effective_config). Manager-gated (this changes a cost the
    business books every payroll run)."""
    _require_manager(authorization, org_id)
    scope = (body.get("scope") or "org").strip().lower()
    if scope not in ("org", "role", "employee"):
        raise HTTPException(400, "scope must be 'org', 'role', or 'employee'")
    role = (body.get("role") or "").strip() if scope == "role" else None
    employee_id = (body.get("employee_id") or "").strip() if scope == "employee" else None
    if scope == "role" and not role:
        raise HTTPException(400, "role is required when scope='role'")
    if scope == "employee" and not employee_id:
        raise HTTPException(400, "employee_id is required when scope='employee'")

    fields = {k: body[k] for k in _PTO_CFG_FIELDS if k in body}
    if "mode" in fields and fields["mode"] not in ("accrue", "on_use"):
        raise HTTPException(400, "mode must be 'accrue' or 'on_use'")

    q = sb().table("pto_accrual_config").select("id").eq("org_id", org_id).eq("scope", scope)
    q = q.eq("role", role) if scope == "role" else q
    q = q.eq("employee_id", employee_id) if scope == "employee" else q
    existing = (q.execute().data or [])

    row = {**fields, "updated_at": datetime.now(timezone.utc).isoformat(),
           "updated_by": _acting.audited_actor_label(server_label="admin",
                                                     claimed=body.get("updated_by"))}
    if existing:
        sb().table("pto_accrual_config").update(row).eq("id", existing[0]["id"]).eq("org_id", org_id).execute()
        return {"ok": True, "id": existing[0]["id"], "scope": scope}
    row.update({"org_id": org_id, "scope": scope, "role": role, "employee_id": employee_id})
    if scope == "org":
        # The org row is the base every other layer inherits from — always fully populated so a
        # partial PUT (e.g. just {"accrual_rate": 0.04}) never leaves an unset field ambiguous.
        row = {**PTO_DEFAULT_CONFIG, **row}
    r = sb().table("pto_accrual_config").insert(row).execute()
    return {"ok": True, "id": (r.data or [{}])[0].get("id"), "scope": scope}


@router.delete("/pto-accrual-config/{config_id}")
def delete_pto_accrual_config(config_id: str, authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Remove one override row (org-scoped so a foreign id is a no-op). Deleting an override just
    means that role/employee falls back to the next layer down — never destructive to any computed
    ledger data already persisted."""
    _require_manager(authorization, org_id)
    sb().table("pto_accrual_config").delete().eq("id", config_id).eq("org_id", org_id).execute()
    return {"ok": True}


def _pto_gather(org_id: str, period: str):
    """Shared fetch+compute for both the read-only GET and the persisting POST /run. Returns
    (result, meta) where result is compute_pto's {"employees","stores"} and meta carries the
    effective org config + period bounds for the caller to use."""
    period_start, period_end = pto_month_bounds(period)
    ps, pe = period_start.isoformat(), period_end.isoformat()

    # `pay_from_schedule` (mig 1073) is the owner's per-employee tick box; without it on the roster
    # `resolve_shift_row` cannot see it and the tick silently does not apply to PTO's hours.
    employees = (sb().table("employees")
                 .select("employee_id,name,home_store,pay_rate,role,is_active,pay_from_schedule")
                 .eq("org_id", org_id).execute().data) or []
    emp_by_id = {e["employee_id"]: e for e in employees if e.get("employee_id")}

    shifts = (sb().table("shifts").select("employee_id,store_code,scheduled_hours,actual_hours,shift_date")
              .eq("org_id", org_id).eq("is_deleted", False)
              .gte("shift_date", ps).lte("shift_date", pe).execute().data) or []
    # THE DAY'S PUNCHES AND THE INTERLOCK (owner directive 2026-10-12, index §14y). ONE read —
    # `storeops/payroll_evidence.period_evidence` — never a punch query here. Without it
    # `hours_worked_from_shifts` saw only `shifts.actual_hours`, the dead column, and PTO accrued on
    # ZERO hours for a clocked-only org. `pe` is an INCLUSIVE end, so it goes through `day_after`
    # rather than being compared with `lt` against an exclusive boundary it is not.
    _pto_ev = _payevid.period_evidence(sb(), org_id, ps, _payevid.day_after(pe), shifts,
                                       employee_rows=employees)
    hours_by_emp_store = pto_hours_worked_from_shifts(shifts, _pto_ev["cfg"], emp_by_id,
                                                      _pto_ev["evidence"])

    time_off_raw = (sb().table("time_off_requests").select("employee_id,start_date,end_date,type,status")
                     .eq("org_id", org_id).eq("status", "approved")
                     .lte("start_date", pe).gte("end_date", ps).execute().data) or []
    time_off_by_emp = {}
    for r in time_off_raw:
        time_off_by_emp.setdefault(r.get("employee_id"), []).append(r)

    cfg_rows = _pto_config_rows(org_id)
    active_eids = set(hours_by_emp_store) | set(time_off_by_emp)
    cfg_by_emp, rates, home_store, names, taken_by_emp = {}, {}, {}, {}, {}
    for eid in active_eids:
        emp = emp_by_id.get(eid, {})
        cfg = _pto_cfg_for(cfg_rows, eid, (emp.get("role") or ""))
        cfg_by_emp[eid] = cfg
        rates[eid] = float(emp.get("pay_rate") or 0)
        home_store[eid] = emp.get("home_store") or ""
        names[eid] = emp.get("name") or ""
        taken_map = pto_taken_hours_from_time_off(time_off_by_emp.get(eid, []), period_start, period_end,
                                                    cfg["counts_as_pto_types"], cfg["hours_per_pto_day"])
        taken_by_emp[eid] = taken_map.get(eid, 0.0)

    prior_balance = {}
    if active_eids:
        try:
            hist = (sb().table("pto_accrual_ledger").select("employee_id,accrued_hours,taken_hours")
                    .eq("org_id", org_id).lt("period", period).execute().data) or []
            for h in hist:
                eid = h.get("employee_id")
                if eid in active_eids:
                    prior_balance[eid] = prior_balance.get(eid, 0.0) + float(h.get("accrued_hours") or 0) - float(h.get("taken_hours") or 0)
        except Exception:
            prior_balance = {}

    result = compute_pto(hours_by_emp_store, taken_by_emp, rates, cfg_by_emp,
                          home_store_by_employee=home_store, prior_balance_by_employee=prior_balance,
                          employee_names=names)
    org_effective = pto_resolve_effective_config(cfg_rows.get("org"), None, None)
    # THE REFUSAL TRAVELS WITH THE NUMBERS, never instead of them being published silently: the
    # accrual is hours-derived, so a period whose paid hours the interlock refuses has an accrual
    # that is not a measurement either, and the surface says so (CLAUDE.md — a data defect is
    # REPORTED, never hidden behind a figure).
    return result, {"period_start": ps, "period_end": pe, "org_effective": org_effective,
                    "hours_interlock": _pto_ev["interlock"],
                    "hours_refusal": _payevid.refusal(_pto_ev),
                    "hours_blockers": _pto_ev["blockers"]}


@router.get("/pto-accrual/{period}")
def get_pto_accrual(period: str, authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Read-only PTO accrual view for a period (YYYY-MM) — for display/debug and so the expense side
    (mod-commission) can re-pull the numbers directly if the push-on-run didn't land. Always computed
    LIVE from current shifts/time-off/config (never reads the ledger for the numbers themselves — the
    ledger is only consulted for `last_run_at` and for each employee's PRIOR-period running balance)."""
    period = _read_period(period)   # §CORE-66.7 — a read refuses a period it cannot look up
    result, meta = _pto_gather(org_id, period)
    last_run_at = None
    try:
        rows = (sb().table("pto_accrual_ledger").select("run_at").eq("org_id", org_id).eq("period", period)
                .order("run_at", desc=True).limit(1).execute().data) or []
        last_run_at = rows[0]["run_at"] if rows else None
    except Exception:
        pass
    ks = scope_keyset(authorization, org_id)
    stores = [d for s, d in sorted(result["stores"].items()) if in_keyset(ks, s)]
    employees = [e for e in result["employees"].values() if in_keyset(ks, e.get("store"))]
    # PAY VISIBILITY (mig 434, owner directive 2026-09-10). Each employee row carries `rate` — which
    # IS employees.pay_rate verbatim (pto_accrual.compute_pto's `rates` map) — and `cost`, from which
    # the rate divides straight back out. Both are stripped per person, including inside `by_store`.
    # The STORE rollup (`stores`) and every HOURS figure are deliberately LEFT: accrued/taken hours
    # and the store's PTO cost are what a DM runs their stores on, and neither names a person's pay.
    if not _payvis.can_see_pay(authorization or "", org_id, client=get_supabase()):
        _payvis.strip_pay(employees, fields=_payvis.PAY_FIELDS + ("rate", "cost"))
        for _e in employees:
            _payvis.strip_pay(list((_e.get("by_store") or {}).values()), fields=("cost",))
    return {"period": period, "mode": meta["org_effective"]["mode"], "rate": meta["org_effective"]["accrual_rate"],
            "stores": stores, "employees": sorted(employees, key=lambda r: r.get("name") or ""),
            "last_run_at": last_run_at,
            # THE HOURS-BASIS VERDICT, ON THE RESPONSE (owner directive 2026-10-12, index §14y.1).
            # PTO accrues on HOURS, so a period whose paid hours the interlock refuses has an
            # accrual that is not a measurement either — and it says so rather than rendering a
            # figure that reads as counted. CLAUDE.md: a data defect is reported, never hidden.
            "hours_interlock": meta.get("hours_interlock"),
            "hours_refusal": meta.get("hours_refusal"),
            "hours_blockers": meta.get("hours_blockers")}


def _pto_push_expense_line(org_id: str, period: str, cells: list, authorization: str = "") -> dict:
    """POST the per-store cost to mod-commission's Store Expenses system-line endpoint (shared
    contract — see docs/handoffs/people.md). Best-effort: any failure (404 = package not deployed
    yet, timeout, connection error) is caught and reported, NEVER raised — the ledger is already
    persisted by the time this runs, so the numbers aren't lost; they can be pulled later via
    GET /pto-accrual/{period}."""
    url = f"{PTO_INTERNAL_API_BASE}/api/v1/commcalc/expenses/{period}/system-line"
    body = {"source_key": "pto_accrual", "label": "Paid Leave Accumulated", "cells": cells}
    try:
        resp = requests.post(url, params={"org_id": org_id}, json=body,
                             headers=self_call_headers(authorization, org_id), timeout=10)
        if resp.status_code == 404:
            return {"pushed": False, "status": 404, "note": "system-line endpoint not deployed yet (mod-commission package pending) — ledger persisted, pull via GET /pto-accrual/{period} instead"}
        resp.raise_for_status()
        return {"pushed": True, "status": resp.status_code}
    except Exception as e:
        return {"pushed": False, "status": None, "note": f"push failed ({type(e).__name__}: {e}) — ledger persisted, pull via GET /pto-accrual/{{period}} instead"}


@router.post("/pto-accrual/run/{period}")
def run_pto_accrual(period: str, authorization: str = Header(default=""), org_id: str = ORG_ID):
    """The payroll-run hook: compute this period's PTO accrual, persist an idempotent ledger
    (delete-by-(org,period) then insert — safe to re-run e.g. after a shift correction), and push the
    per-store cost to Store Expenses as an ADDITIVE system line. Manager-gated (this is what finalizes
    a cost the business books). NEVER writes to shifts/timelog/employees — read-only against payroll
    inputs, so it cannot change what anyone is paid."""
    u = _require_manager(authorization, org_id)
    from app.modules.core.period_gate import refuse_incomplete_period as _refuse_period
    period = _refuse_period(period)   # §CORE-66 — a month with no year is refused, not dated
    result, meta = _pto_gather(org_id, period)
    run_by = u.get("email") or u.get("employee_id") or "manager"

    rows = pto_ledger_rows(org_id, period, result, run_by=run_by)
    sb().table("pto_accrual_ledger").delete().eq("org_id", org_id).eq("period", period).execute()
    if rows:
        for i in range(0, len(rows), 500):
            sb().table("pto_accrual_ledger").insert(rows[i:i + 500]).execute()

    cells = pto_expense_cells_from_stores(result["stores"])
    push = _pto_push_expense_line(org_id, period, cells, authorization) if cells else {"pushed": False, "status": None, "note": "no store activity this period — nothing to push"}

    return {"period": period, "mode": meta["org_effective"]["mode"], "rate": meta["org_effective"]["accrual_rate"],
            "employees": sorted(result["employees"].values(), key=lambda r: r.get("name") or ""),
            "stores": [d for _, d in sorted(result["stores"].items())],
            "ledger_rows_written": len(rows), "push": push}


# ═══════════════════════════════════════════════════════════════════════════════════════════════
# ═══════════════════════════════════════════════════════════════════════════════════════════════
# DM ACCESSORY-TARGET ATTRIBUTION — migration band 400-499 (no new table; read + rollup only), owner
# directive 2026-08-04 (ledger Q7 answer): "my team accessory numbers are the accessory target for the
# [stores] calculated by the schedule and for the dm it is the total of employees which run under him
# for the stores they worked in, if an employee works under 2 dms then their target for that store
# goes under the dm for that market."
#
# The SCHEDULE-DRIVEN per-rep target is mod-commission's Daily Targets engine
# (`commcalc/targets_engine.py`) — NOT reimplemented here (money-adjacent, cross-file-owned). Per the
# 2026-08-04 "plan for a bigger tenant" directive this section makes exactly ONE internal HTTP call —
# `GET /commcalc/targets/{period}/summary` (the org's existing BULK/all-stores shape) — per rollup,
# instead of one call per (employee, store) pair; the one number that call doesn't carry (a rep's
# SHARE of a store's target) is computed locally, off this module's OWN `storeops.shifts` schedule
# data, by a small pure function that mirrors mod-commission's own proration ratio (see
# `target_attribution.py`'s module docstring for the full "why one call, why local" reasoning).
#
# READ-ONLY / NOT MONEY: nothing here writes a payout, a target, or a schedule row. It only re-groups
# numbers mod-commission already computed (the store's target $ + each rep's achieved $) and this
# module's own schedule already describes, by market → DM. Achieved-$ is read VERBATIM off that ONE
# bulk payload — never recomputed here.
#
# SPAN-SCOPING (Gate-1 rework 2026-08-04): a market-scope caller (District Manager) sees ONLY the DM
# card(s) for market(s) granted to them — see `target_attribution.py`'s span-scoping section for the
# full reasoning (why the FULL org-wide attribution is still computed once, then redacted for
# presentation, rather than narrowing the underlying data fetch).
# ═══════════════════════════════════════════════════════════════════════════════════════════════

_DM_TARGET_CACHE_TTL_S = 120.0
_dm_target_cache: dict = {}   # (org_id, period) -> (fetched_at, summary_json | None)


def _norm_upper(v) -> str:
    return str(v or "").strip().upper()


def _safe_float(v) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def _requote(period: str) -> str:
    """URL-safe period path segment ('August 2026' has a space)."""
    from urllib.parse import quote
    return quote(str(period), safe="")


def _dm_targets_summary_bulk(org_id: str, period: str, authorization: str = "") -> dict:
    """THE one bulk internal-HTTP call this whole package makes: mod-commission's OWN all-stores
    endpoint (`GET /commcalc/targets/{period}/summary?include_untargeted=true`), same
    `INTERNAL_API_BASE_URL` convention the PTO/payroll-tax packages established. TTL-cached per
    (org_id, period) — belt-and-braces on top of already being a single call. Degrades to `{}` on any
    failure (never raises) — the caller turns an empty summary into an honest `warnings` entry, not a
    500 for the whole rollup."""
    key = (str(org_id), str(period))
    now = time.time()
    hit = _dm_target_cache.get(key)
    if hit and (now - hit[0]) < _DM_TARGET_CACHE_TTL_S:
        return hit[1] or {}
    url = f"{PTO_INTERNAL_API_BASE}/api/v1/commcalc/targets/{_requote(period)}/summary"
    data = {}
    try:
        resp = requests.get(url, params={"org_id": org_id, "include_untargeted": "true"},
                            headers=self_call_headers(authorization, org_id), timeout=30)
        resp.raise_for_status()
        data = resp.json() or {}
    except Exception as e:
        print(f"WARN _dm_targets_summary_bulk failed ({org_id}/{period}): {e}")
        data = None
    _dm_target_cache[key] = (now, data)
    return data or {}


def _dm_target_rows(org_id: str, period: str, *, max_pairs: int = 20000, authorization: str = "") -> tuple:
    """Build the (employee, store) attribution rows for the whole org this period: every distinct
    pair with at least one positive-hour, non-deleted shift ("the stores they worked in") this
    module's OWN `storeops.shifts` describes, priced off the ONE bulk `/targets/.../summary` call
    (store monthly $ + each rep's own achieved $) plus a LOCAL hours-share computation (no HTTP per
    pair — see the section banner). Labeled with the store's CANONICAL market (app.core.scope's
    unioned market index — the same source the scope-wiring package used, so a store known only to
    `commcalc.store_mapping` still resolves).

    Returns (rows, warnings, truncated). `max_pairs` is a safety backstop only (not a performance
    cap — the bulk call is O(1) regardless of pair count); it is generous enough that no real tenant
    should ever hit it, and a hit is reported via `truncated`, never silent."""
    client = sb()
    ym = _dmta.parse_period_to_ym(period)
    start, end = pto_month_bounds(ym)
    try:
        shifts = (client.table("shifts")
                  .select("employee_id,employee_name,store_code,scheduled_hours,shift_date,is_deleted")
                  .eq("org_id", org_id).gte("shift_date", start.isoformat())
                  .lte("shift_date", end.isoformat()).limit(50000).execute().data) or []
    except Exception as e:
        print(f"WARN _dm_target_rows shifts read failed: {e}")
        shifts = []
    pairs = _dmta.worked_pairs_from_shifts(shifts)
    truncated = len(pairs) > max_pairs
    if truncated:
        pairs = pairs[:max_pairs]

    idx = _cscope.market_index(get_supabase(), org_id)
    market_by_code, address_by_code = {}, {}
    for s in idx.get("stores") or []:
        code = _norm_upper(s.get("store_code"))
        if code:
            market_by_code[code] = s.get("market") or ""
            address_by_code[code] = s.get("address") or ""

    summary = _dm_targets_summary_bulk(org_id, period, authorization)
    warnings = []
    if not summary:
        warnings.append({"employee_name": "", "store_code": "",
                         "note": "bulk targets summary unavailable this load — every row shows $0 "
                                 "until it can be reached again"})
    store_target_by_code, achieved_by_pair = {}, {}
    for s in (summary.get("stores") or []):
        code = _norm_upper(s.get("store_code"))
        if not code:
            continue
        store_target_by_code[code] = _safe_float((s.get("categories") or {}).get("accessories", {}).get("monthly"))
        for r in (s.get("reps") or []):
            rn = _norm_upper(r.get("rep"))
            if rn:
                achieved_by_pair[(code, rn)] = _safe_float(r.get("accessories"))

    today = _date.today()
    rows = []
    for pr in pairs:
        code = pr["store_code"]
        rep_up = _norm_upper(pr["employee_name"])
        share = _dmta.rep_share_from_shifts(shifts, code, pr["employee_name"], today, end)
        target = round(store_target_by_code.get(code, 0.0) * share, 2)
        achieved = achieved_by_pair.get((code, rep_up), 0.0)
        rows.append({
            "employee_name": pr["employee_name"], "employee_id": pr.get("employee_id"),
            "store_code": code, "address": address_by_code.get(code, ""),
            "market": market_by_code.get(code, ""), "target": target, "achieved": achieved,
            "rep_share": round(share, 4), "ok": bool(summary),
        })
    return rows, warnings, truncated


def _dm_roster(org_id: str) -> dict:
    """{dm_key: {'label','markets','role'}} — every app_user whose role's reporting scope is
    'market' (the shipped DM convention — "set the DM role's reporting grants to the 3 markets",
    ledger Q9/11) with at least one market granted."""
    client = sb()
    try:
        roles = client.table("roles").select("name,permissions").eq("org_id", org_id).execute().data or []
    except Exception:
        roles = []
    scope_by_name = {(r.get("name") or ""): ((r.get("permissions") or {}).get("scope") or "all") for r in roles}
    try:
        emps = client.table("employees").select("employee_id,name").eq("org_id", org_id).execute().data or []
    except Exception:
        emps = []
    name_by_id = {e.get("employee_id"): e.get("name") for e in emps if e.get("employee_id")}
    try:
        aus = (client.table("app_users").select("id,email,full_name,employee_id,role,market")
               .eq("org_id", org_id).execute().data) or []
    except Exception:
        aus = []
    return _dmta.dm_roster_from_app_users(aus, scope_by_name, name_by_id)


@router.get("/dm-accessory-attribution/{period}")
def dm_accessory_attribution(period: str, authorization: str = Header(default=""),
                             dm_id: str = "", org_id: str = ORG_ID):
    """DM accessory-target ATTRIBUTION rollup (owner directive 2026-08-04, ledger Q7) — see the
    section banner above for the rule. Returns `by_dm` (one entry per DM the caller may see, even at
    $0), `unassigned` (rows whose store has no market or no DM grant — never silently dropped),
    `ambiguous_markets` (a market granted to >1 DM — a config collision, flagged not guessed at), and
    `cross_dm_employees` (the "verify a 2-DM split at a glance" view).

    SPAN-SCOPING (Gate-1 rework 2026-08-04): under RBAC, this endpoint reads the CALLER's own role
    scope via the same `_role_scope`/`_caller_app_user` machinery every other storeops read uses:
      - scope 'all' (admin / RBAC off / unresolvable caller — same "unrestricted" default the rest of
        this module uses)  -> every DM card, org-wide totals, full cross_dm_employees detail.
      - scope 'market' (a District Manager) -> `by_dm` narrowed to DM(s) whose granted market(s)
        intersect the caller's OWN granted market(s) (`app.core.scope`'s market-grant machinery,
        resolved via this endpoint's OWN `_dm_roster` — the same resolver every DM card already comes
        from, not a new one). `unassigned` / `ambiguous_markets` narrowed the same way. Grand totals
        recomputed over ONLY the caller's visible DM(s) (never the whole org's). `cross_dm_employees`
        keeps full detail for the caller's own DM(s) on a split row but reduces any OTHER dm on that
        row to a bare identity label (`redacted: true`, no rows, no total) — enough to explain the
        split exists without exposing that other DM's numbers or roster.
      - scope 'self' / 'store' -> 403 (not a manager-level report).

    `dm_id` optionally narrows `by_dm` further to one key — for a market-scope caller it can only ever
    select a key already inside their own visible set (never a way to reach another DM's card)."""
    au = None
    caller_scope_kind = "all"
    if _rbac_enabled(org_id):
        au = _caller_app_user(authorization, org_id)
        if au:
            caller_scope_kind = _role_scope(org_id, (au.get("role") or "").strip())
    if caller_scope_kind in ("self", "store"):
        raise HTTPException(403, "This report is not available to your role.")
    try:
        ym = _dmta.parse_period_to_ym(period)
    except ValueError as e:
        raise HTTPException(400, str(e))

    rows, warnings, truncated = _dm_target_rows(org_id, period, authorization=authorization)
    dm_markets = _dm_roster(org_id)
    attributed = _dmta.attribute_rows_to_dms(rows, dm_markets)
    cross_dm = _dmta.cross_dm_employees(attributed)

    by_dm = attributed["by_dm"]
    unassigned = attributed["unassigned"]
    ambiguous = attributed["ambiguous_markets"]
    total_target = attributed["total_target_all_rows"]
    total_achieved = attributed["total_achieved_all_rows"]
    pairs_considered = len(rows)

    if caller_scope_kind == "market":
        caller_key = str((au or {}).get("id") or "")
        caller_markets = set((dm_markets.get(caller_key) or {}).get("markets") or ())
        visible_keys = _dmta.visible_dm_keys_for_markets(dm_markets, caller_markets)
        by_dm = {k: v for k, v in by_dm.items() if k in visible_keys}
        unassigned = _dmta.visible_unassigned(unassigned, caller_markets)
        ambiguous = _dmta.visible_ambiguous_markets(ambiguous, caller_markets)
        cross_dm = _dmta.redact_cross_dm_employees(cross_dm, visible_keys)
        total_target = round(sum(d["total_target"] for d in by_dm.values()), 2)
        total_achieved = round(sum(d["total_achieved"] for d in by_dm.values()), 2)
        pairs_considered = sum(len(d["rows"]) for d in by_dm.values())
        folded_markets = {m.strip().lower() for m in caller_markets}
        market_by_store = {r["store_code"]: r["market"] for r in rows}
        warnings = [w for w in warnings
                   if not w.get("store_code")
                   or str(market_by_store.get(w["store_code"]) or "").strip().lower() in folded_markets]

    if dm_id:
        by_dm = {dm_id: by_dm[dm_id]} if dm_id in by_dm else {}

    return {"period": period, "period_ym": ym, "by_dm": by_dm,
            "unassigned": unassigned, "ambiguous_markets": ambiguous,
            "cross_dm_employees": cross_dm,
            "total_target_all_rows": total_target,
            "total_achieved_all_rows": total_achieved,
            "pairs_considered": pairs_considered, "truncated": truncated, "warnings": warnings,
            "caller_scope": caller_scope_kind}


# ═══════════════════════════════════════════════════════════════════════════════════════════════
# PAYROLL EXPENSES (payroll tax + operator-customizable employer-burden items) — migration 404, band
# 400-499. RULE TWO: tax rates/wage-bases and every item's calc_method/rate/scope are CONFIG
# (storeops.payroll_tax_config + storeops.payroll_expense_item), never hard-coded. The pure math lives
# in payroll_expenses.py (unit-tested in harness_payroll_expenses.py) — everything here is I/O: fetch
# rows, resolve config, call the engine, persist 2 ledgers, and push ONE rolled-up "Payroll Expenses"
# line to mod-commission's Store Expenses via the same "system-line" contract the PTO package uses.
#
# MONEY-ADJACENT: this produces a NEW, ADDITIVE expense line. It never touches an existing payroll
# payout number (shifts/pay_rate/timelog are only READ here, never written).
# ═══════════════════════════════════════════════════════════════════════════════════════════════

@router.get("/payroll-tax-config")
def get_payroll_tax_config(org_id: str = ORG_ID):
    """Admin view of the org's payroll tax config (falls back to code defaults if migration 404 hasn't
    run / no row saved yet)."""
    org_row = None
    try:
        rows = sb().table("payroll_tax_config").select("*").eq("org_id", org_id).limit(1).execute().data or []
        org_row = rows[0] if rows else None
    except Exception:
        pass
    return {"row": org_row, "effective": payex_resolve_tax_config(org_row), "code_defaults": PAYEX_DEFAULT_TAX_CONFIG}


_PAYEX_TAX_FIELDS = ("enabled", "fica_ss_rate", "fica_ss_wage_base", "medicare_rate",
                      "futa_rate", "futa_wage_base", "suta_rate", "suta_wage_base")


class PayrollTaxConfigIn(LaxModel):
    enabled: Any = None
    fica_ss_rate: Any = None
    fica_ss_wage_base: Any = None
    medicare_rate: Any = None
    futa_rate: Any = None
    futa_wage_base: Any = None
    suta_rate: Any = None
    suta_wage_base: Any = None
    updated_by: str = ""


@router.put("/payroll-tax-config")
def put_payroll_tax_config(body: PayrollTaxConfigIn, authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Upsert the org's ONE payroll tax config row. Manager-gated (changes a cost the business books
    every payroll run)."""
    _require_manager(authorization, org_id)
    sent = body.model_fields_set
    fields = {k: getattr(body, k) for k in _PAYEX_TAX_FIELDS if k in sent}
    row = {**fields, "updated_at": datetime.now(timezone.utc).isoformat(),
           # §CORE-79: the SERVER's answer first; the claim is passed only to be ignored
           "updated_by": _acting.audited_actor(server_label="admin", claimed=body.updated_by)}
    existing = (sb().table("payroll_tax_config").select("id").eq("org_id", org_id).limit(1).execute().data or [])
    if existing:
        sb().table("payroll_tax_config").update(row).eq("id", existing[0]["id"]).eq("org_id", org_id).execute()
        return {"ok": True, "id": existing[0]["id"]}
    row.update({"org_id": org_id, **{k: v for k, v in PAYEX_DEFAULT_TAX_CONFIG.items() if k not in row}})
    r = sb().table("payroll_tax_config").insert(row).execute()
    return {"ok": True, "id": (r.data or [{}])[0].get("id")}


@router.get("/payroll-expense-items")
def get_payroll_expense_items(org_id: str = ORG_ID):
    """List every payroll expense item (Unemployment Insurance / Workers Comp / custom) for the org,
    in the operator's chosen sort_order."""
    try:
        rows = sb().table("payroll_expense_item").select("*").eq("org_id", org_id).order("sort_order").execute().data or []
    except Exception:
        rows = []
    return {"items": rows, "calc_methods": list(PAYEX_CALC_METHODS), "scopes": list(PAYEX_ITEM_SCOPES)}


_PAYEX_ITEM_FIELDS = ("key", "name", "calc_method", "rate_or_amount", "wage_cap", "scope", "enabled", "sort_order")


class PayrollExpenseItemIn(LaxModel):
    key: str = ""
    name: str = ""
    calc_method: str = ""
    rate_or_amount: Any = None
    wage_cap: Any = None
    scope: str = ""
    enabled: Any = True
    sort_order: Any = None
    updated_by: str = ""


@router.post("/payroll-expense-items")
def create_payroll_expense_item(body: PayrollExpenseItemIn, authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Add a custom payroll expense item (Unemployment Insurance / Workers Comp are seeded by
    migration 404; this is for any ADDITIONAL operator-defined item). Manager-gated."""
    _require_manager(authorization, org_id)
    key = (body.key or "").strip().lower().replace(" ", "_")
    name = (body.name or "").strip()
    if not key or not name:
        raise HTTPException(400, "key and name are required")
    calc_method = body.calc_method or "pct_wages"
    if calc_method not in PAYEX_CALC_METHODS:
        raise HTTPException(400, f"calc_method must be one of {PAYEX_CALC_METHODS}")
    scope = body.scope or "store"
    if scope not in PAYEX_ITEM_SCOPES:
        raise HTTPException(400, f"scope must be one of {PAYEX_ITEM_SCOPES}")
    row = {"org_id": org_id, "key": key, "name": name, "calc_method": calc_method,
           "rate_or_amount": float(body.rate_or_amount or 0),
           "wage_cap": (None if body.wage_cap in (None, "") else float(body.wage_cap)),
           "scope": scope, "enabled": bool(body.enabled),
           "sort_order": int(body.sort_order or 0),
           # §CORE-79: the SERVER's answer first; the claim is passed only to be ignored
           "updated_by": _acting.audited_actor(server_label="admin", claimed=body.updated_by)}
    try:
        r = sb().table("payroll_expense_item").insert(row).execute()
    except Exception as e:
        if "duplicate" in str(e).lower() or "unique" in str(e).lower():
            raise HTTPException(400, f"an item with key '{key}' already exists")
        raise
    return {"ok": True, "id": (r.data or [{}])[0].get("id")}


@router.patch("/payroll-expense-items/{item_id}")
def update_payroll_expense_item(item_id: str, body: PayrollExpenseItemIn, authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Edit an existing item (rate, calc_method, scope, enabled, …). Org-scoped so a foreign id is a
    no-op. Manager-gated."""
    _require_manager(authorization, org_id)
    sent = body.model_fields_set
    fields = {k: getattr(body, k) for k in _PAYEX_ITEM_FIELDS if k in sent}
    if "calc_method" in fields and fields["calc_method"] not in PAYEX_CALC_METHODS:
        raise HTTPException(400, f"calc_method must be one of {PAYEX_CALC_METHODS}")
    if "scope" in fields and fields["scope"] not in PAYEX_ITEM_SCOPES:
        raise HTTPException(400, f"scope must be one of {PAYEX_ITEM_SCOPES}")
    if "wage_cap" in fields and fields["wage_cap"] in ("", None):
        fields["wage_cap"] = None
    fields["updated_at"] = datetime.now(timezone.utc).isoformat()
    # §CORE-79: the SERVER's answer first; the claim is passed only to be ignored
    fields["updated_by"] = _acting.audited_actor(server_label="admin", claimed=body.updated_by)
    sb().table("payroll_expense_item").update(fields).eq("id", item_id).eq("org_id", org_id).execute()
    return {"ok": True}


@router.delete("/payroll-expense-items/{item_id}")
def delete_payroll_expense_item(item_id: str, authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Remove a custom item (org-scoped). Manager-gated. Deleting an item stops it from contributing to
    FUTURE runs; past ledger rows already persisted are untouched (historical audit trail)."""
    _require_manager(authorization, org_id)
    sb().table("payroll_expense_item").delete().eq("id", item_id).eq("org_id", org_id).execute()
    return {"ok": True}


# ═══════════════════════════════════════════════════════════════════════════════════════════════
# SALARY -> STORE EXPENSES (owner directive 2026-09-08). Pure math in salary_expense.py; I/O here.
#
# DUPLICATE CHECK (build gate, CLAUDE.md). The per-store salary figure is NOT recomputed here. The
# ONE derivation is `get_payroll_by_store` above — punch-driven pay, manual corrections, scheduled
# fallback, payroll_salary.py's salaried pay-basis allocation, lunch deduction, inactive handling —
# whose own docstring already names "the Store Expenses 'Employee Salaries' auto-fill" as its
# purpose. Until now that figure only ever reached the sheet through the BROWSER (the Expenses page
# fills the cell on load when the month looks fresh and persists it only if a human saves), while the
# one SERVER-side producer, `payroll_expenses.wages_by_store_from_hours`, read a DIFFERENT and poorer
# basis (`shifts.actual_hours` alone — no timelog punches, no salary pay-basis). Two paths answering
# one question: they had drifted. These helpers delete the second one — `_payex_gather` now sources
# the gross-payroll line from `get_payroll_by_store` — and add only what the write path lacked:
# hours PROVENANCE, store-code canonicalization, and a withhold rule.
def _salary_hours_provenance(org_id: str, lo: str, hi: str, fold):
    """{canonical_store_code: {'measured_hours','scheduled_hours'}} for [lo, hi).

    This annotates the money `get_payroll_by_store` already computed; it derives no dollars of its own.
    The split follows salary_expense's three-state rule EXACTLY: a (employee, day) with a CLOSED punch
    or a manual correction is MEASURED (its hours count as measured even when they are 0.0 — a
    measured zero is a fact, not a gap), and ONLY a day with neither falls back to that day's
    scheduled hours. `shifts.actual_hours` is deliberately not consulted as evidence of measurement:
    it is 0 rather than NULL on tenants with no shift-level corrections, so it cannot distinguish
    "worked zero" from "never written" (live Luxelink: 0 on 1,486/1,486 Jul+Aug rows alongside 1,146
    closed punches). A shift row carrying actual_hours > 0 IS a manual correction and is read as one.

    Hours land at the store the measurement happened at (the punch's own store_code), matching
    get_payroll_by_store's attribution; every raw code is folded to canonical first."""
    out: dict = {}

    def _bump(code, key, hrs):
        if not code:
            return
        d = out.setdefault(code, {"measured_hours": 0.0, "scheduled_hours": 0.0})
        d[key] += float(hrs or 0)

    try:
        q = sb().table("shifts").select(
            "employee_id,store_code,shift_date,scheduled_hours,actual_hours").eq(
            "org_id", org_id).eq("is_deleted", False)
        if lo and hi:
            q = q.gte("shift_date", lo).lt("shift_date", hi)
        shifts = q.limit(200000).execute().data or []
    except Exception:
        shifts = []
    try:
        tl = []
        if lo and hi:
            tl = (sb().table("timelog").select("employee_id,hours,clock_out,work_date,store_code")
                  .eq("org_id", org_id).gte("work_date", lo).lt("work_date", hi)
                  .limit(200000).execute().data) or []
    except Exception:
        tl = []

    # Presence-keyed measurement maps: a day is present IFF a measurement exists for it, whatever its
    # hours (0.0 included). This is the SAME evidence _punch_driven_day_maps builds for the pay path.
    manual_by_day: dict = {}
    punch_by_day: dict = {}
    for s in shifts:
        if float(s.get("actual_hours") or 0) > 0:
            manual_by_day.setdefault(s.get("employee_id"), {})[str(s.get("shift_date") or "")[:10]] = \
                float(s.get("actual_hours") or 0)
    for t in tl:
        if t.get("clock_out") and t.get("hours") is not None:
            punch_by_day.setdefault(t.get("employee_id"), {})[str(t.get("work_date") or "")[:10]] = \
                float(t.get("hours") or 0)

    for s in shifts:
        hrs, prov = _salexp.hours_for_shift(s, manual_by_day, punch_by_day)
        if prov == _salexp.NOT_MEASURED and hrs:
            _bump(fold(s.get("store_code"))[0], "scheduled_hours", hrs)
        elif prov == _salexp.MEASURED_NONZERO and float(s.get("actual_hours") or 0) > 0:
            # a manual correction is measured AT THE SHIFT'S OWN STORE (there is no punch to place it)
            _bump(fold(s.get("store_code"))[0], "measured_hours", float(s.get("actual_hours") or 0))
    for t in tl:
        if not (t.get("clock_out") and t.get("hours") is not None):
            continue
        eid = t.get("employee_id")
        day = str(t.get("work_date") or "")[:10]
        if day in (manual_by_day.get(eid) or {}):
            continue                      # the manual correction already counted, at its own store
        _bump(fold(t.get("store_code"))[0], "measured_hours", float(t.get("hours") or 0))
    return out


def _salary_expense_config(org_id: str) -> dict:
    """This org's salary-expense config merged over the house defaults (RULE TWO — the line label and
    the unmeasured-fallback policy are CONFIG rows, never a branch in the code). Degrades to the house
    defaults when migration 435 has not run."""
    row = None
    try:
        rows = (sb().table("salary_expense_config").select("*").eq("org_id", org_id)
                .limit(1).execute().data) or []
        row = rows[0] if rows else None
    except Exception:
        row = None
    return _salexp.resolve_config(row)


def _salary_expense_gather(org_id: str, period: str) -> dict:
    """Compute this period's per-store salary expense + its three-state provenance. READ-ONLY.

    Money comes from `get_payroll_by_store` (unscoped, in-process — the same route-vs-function split
    every payroll consumer uses); provenance from `_salary_hours_provenance`; store codes are folded
    through the platform's existing canonical resolver (`commcalc.router._store_code_resolver`) plus
    an exact-case fold onto the org's roster, because `store_expenses.store_code` is matched by exact
    string on the sheet and a case variant otherwise shows a store half its own payroll."""
    cfg = _salary_expense_config(org_id)
    lo, hi = _resolve_range(period, None, None)
    try:
        roster = [ (s.get("store_code") or "").strip()
                   for s in ((sb().table("stores").select("store_code").eq("org_id", org_id)
                              .execute().data) or []) ]
    except Exception:
        roster = []
    resolve = None
    try:
        from app.modules.commcalc.router import _store_code_resolver
        resolve = _store_code_resolver(get_supabase(), org_id)
    except Exception:
        resolve = None
    fold = _salexp.build_store_folder(roster, resolve)
    # NO SILENT EMPTY. If the canonical payroll read fails, every store would classify as `no_data`
    # and the run would report "nothing to book" — which reads like a clean answer but is an outage.
    # The failure is stated, and it is stated as a FAILURE, never as $0 salary anywhere.
    source_error = None
    try:
        by_store_rows = (get_payroll_by_store(month=period, authorization="", org_id=org_id)
                         or {}).get("stores") or []
    except Exception as e:
        by_store_rows = []
        source_error = f"{type(e).__name__}: {e}"
        print(f"WARN salary-expense: get_payroll_by_store failed for org {org_id} {period}: {e}")
    by_code, unbound = _salexp.fold_store_rows(by_store_rows, fold)
    split = _salary_hours_provenance(org_id, lo, hi, fold)
    out = _salexp.build_salary_expense(by_code, split, roster, cfg, unbound)
    out["source_error"] = source_error
    if source_error:
        # Nothing is pushed off a broken read — a wrong number in the books is worse than no number.
        out["cells"] = []
    return out


def _payex_gather(org_id: str, period: str):
    """Shared fetch+compute for both the read-only GET and the persisting POST /run. Reuses the SAME
    shifts/rate basis pto_accrual.py + /payroll-by-store use (hours = actual if clocked else
    scheduled, wages = hours * pay_rate, attributed to the shift's own store_code)."""
    employees = (sb().table("employees").select("employee_id,name,home_store,pay_rate,pay_from_schedule")
                 .eq("org_id", org_id).execute().data) or []
    rates = {e["employee_id"]: float(e.get("pay_rate") or 0) for e in employees if e.get("employee_id")}
    names = {e["employee_id"]: e.get("name") or "" for e in employees if e.get("employee_id")}
    # `pay_from_schedule` ADDED 2026-10-12: it is the owner's per-employee tick box, and without it
    # on this roster `resolve_shift_row` cannot see it at all and falls to the org default — i.e.
    # the tick box silently did not apply to the payroll-expense and payroll-tax figures.
    emp_by_id = {e["employee_id"]: e for e in employees if e.get("employee_id")}

    period_start, period_end = pto_month_bounds(period)      # reuse the same 'YYYY-MM' bounds helper
    ps, pe = period_start.isoformat(), period_end.isoformat()
    shifts = (sb().table("shifts").select("employee_id,store_code,scheduled_hours,actual_hours,shift_date")
              .eq("org_id", org_id).eq("is_deleted", False)
              .gte("shift_date", ps).lte("shift_date", pe).execute().data) or []
    # THE DAY'S PUNCHES AND THE INTERLOCK (owner directive 2026-10-12, index §14y) — the SAME one
    # read `_pto_gather` uses, so payroll expenses, payroll tax and PTO cannot disagree about how
    # many hours were worked. Before this, all three read `shifts.actual_hours` only.
    _px_ev = _payevid.period_evidence(sb(), org_id, ps, _payevid.day_after(pe), shifts,
                                      employee_rows=employees)
    hours_by_emp_store = pto_hours_worked_from_shifts(shifts, _px_ev["cfg"], emp_by_id,
                                                      _px_ev["evidence"])

    tax_org_row = None
    try:
        rows = sb().table("payroll_tax_config").select("*").eq("org_id", org_id).limit(1).execute().data or []
        tax_org_row = rows[0] if rows else None
    except Exception:
        pass
    tax_cfg = payex_resolve_tax_config(tax_org_row)

    year = str(period).split("-")[0]
    ytd_taxable_before: dict = {}
    try:
        hist = (sb().table(payex.TAX_LEDGER)
                .select(payex.tax_ledger_select("employee", "ss_taxable", "futa_taxable",
                                                "suta_taxable"))
                .eq("org_id", org_id).gte("period", f"{year}-01").lt("period", period).execute().data) or []
        for h in hist:
            eid = h.get("employee_id")
            if not eid:
                continue
            d = ytd_taxable_before.setdefault(eid, {"ss": 0.0, "futa": 0.0, "suta": 0.0})
            d["ss"] += float(h.get("ss_taxable_wages") or 0)
            d["futa"] += float(h.get("futa_taxable_wages") or 0)
            d["suta"] += float(h.get("suta_taxable_wages") or 0)
    except Exception:
        ytd_taxable_before = {}

    tax_result = compute_payroll_tax(hours_by_emp_store, rates, tax_cfg, ytd_taxable_before)

    items = []
    try:
        items = sb().table("payroll_expense_item").select("*").eq("org_id", org_id).order("sort_order").execute().data or []
    except Exception:
        items = []
    wages_by_store = payex_wages_by_store(hours_by_emp_store, rates)
    headcount_by_store = payex_headcount_by_store(hours_by_emp_store)
    company_headcount = len({eid for eid, by_store in hours_by_emp_store.items()
                              if any(float(h or 0) > 0 for h in by_store.values())})
    item_result = compute_expense_items(wages_by_store, headcount_by_store, company_headcount, items)

    cells = payex_rollup_cells(tax_result["stores"], item_result["stores"])
    return {"tax": tax_result, "items": item_result, "cells": cells, "tax_cfg": tax_cfg,
            "wages_by_store": wages_by_store, "headcount_by_store": headcount_by_store,
            "employee_names": names,
            # REPORTED, never hidden: every figure above is hours-derived, so a refused period's
            # payroll tax and payroll expenses are not measurements either and must say so.
            "hours_interlock": _px_ev["interlock"], "hours_refusal": _payevid.refusal(_px_ev),
            "hours_blockers": _px_ev["blockers"]}


@router.get("/payroll-expenses/{period}")
def get_payroll_expenses(period: str, authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Read-only Payroll Expenses view for a period (YYYY-MM): the itemized tax + item breakdown per
    store, and the single rolled-up total that would be pushed to Store Expenses. Always computed
    LIVE (never reads the ledger for the numbers — only for `last_run_at`). Also surfaces the
    separate GROSS PAYROLL cells (source_key='payroll_gross') that /run pushes as its own P&L line —
    see gross_cells / gross_last_run_at (migration 405; degrades to [] / None until it's applied)."""
    period = _read_period(period)   # §CORE-66.7 — a read refuses a period it cannot look up
    g = _payex_gather(org_id, period)
    last_run_at = None
    try:
        rows = (sb().table(payex.EXPENSE_LEDGER).select(payex.EXPENSE_LEDGER_RUN_AT).eq("org_id", org_id).eq("period", period)
                .order("run_at", desc=True).limit(1).execute().data) or []
        last_run_at = rows[0]["run_at"] if rows else None
    except Exception:
        pass
    gross_last_run_at = None
    try:
        rows = (sb().table("payroll_gross_ledger").select("run_at").eq("org_id", org_id).eq("period", period)
                .order("run_at", desc=True).limit(1).execute().data) or []
        gross_last_run_at = rows[0]["run_at"] if rows else None
    except Exception:
        pass
    ks = scope_keyset(authorization, org_id)
    stores = sorted(set(g["tax"]["stores"]) | set(g["items"]["stores"]))
    if ks is not None:
        stores = [s for s in stores if in_keyset(ks, s)]
    stores_out = []
    for s in stores:
        tax_d = g["tax"]["stores"].get(s, {})
        item_d = g["items"]["stores"].get(s, {})
        stores_out.append({
            "store": s, "wages": tax_d.get("wages", 0.0),
            "fica_ss": tax_d.get("fica_ss", 0.0), "medicare": tax_d.get("medicare", 0.0),
            "futa": tax_d.get("futa", 0.0), "suta": tax_d.get("suta", 0.0),
            "tax_total": tax_d.get("total", 0.0),
            "items": item_d, "items_total": round(sum(item_d.values()), 2),
            "total": round(tax_d.get("total", 0.0) + sum(item_d.values()), 2),
        })
    cells = [c for c in g["cells"] if ks is None or in_keyset(ks, c["store"])]
    # GROSS PAYROLL / salary expense (owner directive 2026-09-08) — the canonical per-store salary
    # figure with its THREE-STATE hours provenance. `gross_withheld` is the report the owner asked
    # for: the store-months this run will NOT book, and why. `gross_unbound` is payroll whose raw
    # store string folds onto no store in the roster — money that would otherwise land nowhere.
    sal = _salary_expense_gather(org_id, period)
    gross_cells = [c for c in sal["cells"] if ks is None or in_keyset(ks, c["store"])]
    gross_stores = [s for s in sal["stores"] if ks is None or in_keyset(ks, s["store_code"])]
    gross_withheld = [s for s in sal["withheld"] if ks is None or in_keyset(ks, s["store_code"])]
    return {"period": period, "tax_cfg": g["tax_cfg"], "items": g["items"]["items"],
            "stores": stores_out, "cells": cells, "last_run_at": last_run_at,
            "gross_cells": gross_cells, "gross_last_run_at": gross_last_run_at,
            "gross_label": sal["config"]["line_label"], "gross_stores": gross_stores,
            "gross_withheld": gross_withheld, "gross_unbound": sal["unbound"],
            "gross_totals": sal["totals"], "gross_source_error": sal.get("source_error"),
            # THE HOURS-BASIS VERDICT, ON THE RESPONSE (owner directive 2026-10-12, index §14y.1).
            # Every tax and item figure above is hours-derived, so a period whose paid hours the
            # interlock refuses has a payroll-tax and payroll-expense figure that is not a
            # measurement either. It is REPORTED, never hidden behind the number.
            "hours_interlock": g.get("hours_interlock"),
            "hours_refusal": g.get("hours_refusal"),
            "hours_blockers": g.get("hours_blockers")}


def _payex_push_expense_line(org_id: str, period: str, cells: list, authorization: str = "") -> dict:
    """POST the single rolled-up per-store cost to mod-commission's Store Expenses system-line
    endpoint (source_key='payroll_expenses', label='Payroll Expenses' — the SAME shared contract the
    PTO package pushes 'pto_accrual' through, a DIFFERENT source_key so the two coexist as separate
    lines). Same best-effort contract as PTO's push: any failure is caught and reported, NEVER raised
    — both ledgers are already persisted by the time this runs."""
    url = f"{PTO_INTERNAL_API_BASE}/api/v1/commcalc/expenses/{period}/system-line"
    body = {"source_key": "payroll_expenses", "label": "Payroll Expenses", "cells": cells}
    try:
        resp = requests.post(url, params={"org_id": org_id}, json=body,
                             headers=self_call_headers(authorization, org_id), timeout=10)
        if resp.status_code == 404:
            return {"pushed": False, "status": 404, "note": "system-line endpoint not deployed yet — ledger persisted, pull via GET /payroll-expenses/{period} instead"}
        resp.raise_for_status()
        return {"pushed": True, "status": resp.status_code}
    except Exception as e:
        return {"pushed": False, "status": None, "note": f"push failed ({type(e).__name__}: {e}) — ledger persisted, pull via GET /payroll-expenses/{{period}} instead"}


def _payex_push_gross_line(org_id: str, period: str, cells: list, label: str = "Gross Payroll",
                            expense_type: str = "Fixed", authorization: str = "") -> dict:
    """POST the per-store GROSS PAYROLL — the exact wages basis the burden calc above uses — to
    mod-commission's Store Expenses system-line endpoint as its OWN line: source_key='payroll_gross',
    label='Gross Payroll'. OWNER DECISION 2026-07-15: this is a DIFFERENT source_key than
    'payroll_expenses' (and than PTO's 'pto_accrual') so all three coexist as separate, non-
    double-counting P&L lines — gross wages vs. employer burden vs. accrued PTO are distinct costs.
    Same best-effort contract as the other pushes here: any failure is caught and reported, NEVER
    raised — the gross ledger is already persisted (when migration 405 has run) by the time this
    executes."""
    url = f"{PTO_INTERNAL_API_BASE}/api/v1/commcalc/expenses/{period}/system-line"
    body = {"source_key": "payroll_gross", "label": label, "cells": cells,
            "expense_type": expense_type}
    try:
        resp = requests.post(url, params={"org_id": org_id}, json=body,
                             headers=self_call_headers(authorization, org_id), timeout=10)
        if resp.status_code == 404:
            return {"pushed": False, "status": 404, "note": "system-line endpoint not deployed yet — ledger persisted, pull via GET /payroll-expenses/{period} instead"}
        resp.raise_for_status()
        return {"pushed": True, "status": resp.status_code}
    except Exception as e:
        return {"pushed": False, "status": None, "note": f"push failed ({type(e).__name__}: {e}) — ledger persisted, pull via GET /payroll-expenses/{{period}} instead"}


@router.post("/payroll-expenses/run/{period}")
def run_payroll_expenses(period: str, authorization: str = Header(default=""), org_id: str = ORG_ID):
    """The payroll-run hook: compute this period's payroll tax + expense items, persist BOTH ledgers
    idempotently (delete-by-(org,period) then insert — safe to re-run e.g. after a shift correction),
    and push ONE rolled-up 'Payroll Expenses' line to Store Expenses. Manager-gated. NEVER writes to
    shifts/timelog/employees — read-only against payroll inputs, so it cannot change what anyone is
    paid.

    Also computes + pushes the SEPARATE salary line (source_key='payroll_gross', label per-org config,
    house default 'Gross Payroll') on the SAME run — OWNER DECISION 2026-07-15, REBASED 2026-09-08.

    ITS SOURCE CHANGED (owner directive 2026-09-08). It is now `_salary_expense_gather` — i.e. the
    canonical `get_payroll_by_store` figure (actual hours where measured, scheduled hours where not,
    salaried pay-basis via payroll_salary.py, punches included) folded onto canonical store codes —
    NOT `g['wages_by_store']`, whose `shifts.actual_hours`-only basis silently ignored every timelog
    punch and multiplied a SALARIED employee's per-period pay_rate by their hours. The burden buckets
    above keep `g['wages_by_store']` unchanged; only the gross line moved.

    THREE-STATE, NOT TWO. A store-month with no measured hours AND no schedule is WITHHELD — reported
    in `gross_withheld`, written to the ledger with hours_state='no_data' and booked=false, and never
    pushed as $0.00. Wages whose raw store string folds onto no store in the roster are reported in
    `gross_unbound` rather than booked to an invented code or dropped.

    Purely ADDITIVE with respect to pay: never modifies shifts/timelog/employees, never changes what
    anyone is paid. Degrades gracefully (push still attempted, run still succeeds) if migration
    405/435 hasn't run yet."""
    u = _require_manager(authorization, org_id)
    from app.modules.core.period_gate import refuse_incomplete_period as _refuse_period
    period = _refuse_period(period)   # §CORE-66 — a month with no year is refused, not dated
    run_by = u.get("email") or u.get("employee_id") or "manager"
    g = _payex_gather(org_id, period)

    tax_rows = payex_tax_ledger_rows(org_id, period, g["tax"], run_by=run_by)
    sb().table(payex.TAX_LEDGER).delete().eq("org_id", org_id).eq("period", period).execute()
    if tax_rows:
        for i in range(0, len(tax_rows), 500):
            sb().table(payex.TAX_LEDGER).insert(tax_rows[i:i + 500]).execute()

    exp_rows = payex_expense_ledger_rows(org_id, period, g["tax"], g["items"], run_by=run_by)
    sb().table(payex.EXPENSE_LEDGER).delete().eq("org_id", org_id).eq("period", period).execute()
    if exp_rows:
        for i in range(0, len(exp_rows), 500):
            sb().table(payex.EXPENSE_LEDGER).insert(exp_rows[i:i + 500]).execute()

    push = _payex_push_expense_line(org_id, period, g["cells"], authorization) if g["cells"] else {"pushed": False, "status": None, "note": "no store activity this period — nothing to push"}

    # ── Gross Payroll (additive, migration 405) — org-scoped write, wrapped so a not-yet-applied
    # migration degrades gracefully (the push still fires; only the audit-ledger persist is skipped).
    sal = _salary_expense_gather(org_id, period)
    gross_cells = sal["cells"]
    gross_rows = _salexp.ledger_rows(org_id, period, sal, run_by=run_by)
    for _r, _h in zip(gross_rows, sal["stores"]):
        _r["headcount"] = int((g.get("headcount_by_store") or {}).get(_h["store_code"], 0))
    gross_ledger_rows_written = 0
    try:
        sb().table("payroll_gross_ledger").delete().eq("org_id", org_id).eq("period", period).execute()
        if gross_rows:
            for i in range(0, len(gross_rows), 500):
                sb().table("payroll_gross_ledger").insert(gross_rows[i:i + 500]).execute()
        gross_ledger_rows_written = len(gross_rows)
    except Exception as e:
        gross_ledger_rows_written = None  # migration 405/435 likely not applied yet — ledger skipped, push still attempted below
        _gross_ledger_error = f"{type(e).__name__}: {e}"
    else:
        _gross_ledger_error = None

    gross_push = (_payex_push_gross_line(org_id, period, gross_cells, sal["config"]["line_label"],
                                          sal["config"]["expense_type"], authorization)
                  if gross_cells else
                  {"pushed": False, "status": None,
                   "note": "no bookable store had payroll evidence this period — nothing to push "
                           "(see gross_withheld; a store with no measured hours AND no schedule is "
                           "reported, never booked as $0.00)"})

    return {"period": period, "tax_cfg": g["tax_cfg"], "items": g["items"]["items"],
            "cells": g["cells"], "tax_ledger_rows_written": len(tax_rows),
            "expense_ledger_rows_written": len(exp_rows), "push": push,
            "gross_cells": gross_cells, "gross_ledger_rows_written": gross_ledger_rows_written,
            "gross_ledger_error": _gross_ledger_error, "gross_push": gross_push,
            "gross_label": sal["config"]["line_label"], "gross_stores": sal["stores"],
            "gross_withheld": sal["withheld"], "gross_unbound": sal["unbound"],
            "gross_totals": sal["totals"], "gross_source_error": sal.get("source_error")}


# ═══════════════════════════════════════════════════════════════════════════════════════════════
# DAILY SALARY OWED + CASH ADVANCES + ADDITIONAL PAYROLL (EEP package) — owner directive 2026-08-04,
# migration 419, cross-module spec docs/specs/envelope-expense-payout.md. Pure math lives in
# salary_owed.py (imported as `_owed` above; unit-tested in harness_salary_owed.py) — everything here
# is I/O: fetch shift/timelog/employee/ledger rows, call the engine, and push the SEPARATE
# 'Additional Payroll' system line via the SAME contract PTO/payroll-expenses/payroll-gross already use.
#
# MONEY DOCTRINE (owner rule, verbatim intent): salary paid in cash from the daily-closing envelope
# NEVER changes what payroll counts — GET /storeops/payroll / the 'payroll_gross' P&L line stay
# EXACTLY as they are today (this section only READS shifts/timelog, never writes them, and never
# touches payroll_gross_ledger/payroll_tax_ledger/payroll_expense_ledger). Cash payments recorded here
# are ADVANCES; only the EXCESS of cumulative cash paid over cumulative earned posts to the P&L, as its
# OWN 'additional_payroll' line — never folded into payroll_gross.
# ═══════════════════════════════════════════════════════════════════════════════════════════════

def _salary_owed_group_by_employee(rows):
    out = {}
    for r in rows or ():
        eid = r.get("employee_id")
        if eid:
            out.setdefault(eid, []).append(r)
    return out


def _salary_owed_lunch_by_emp_day(org_id, timelog_rows):
    """{(employee_id, work_date): deduct_hours} for APPLIED days only, off an already-fetched timelog
    set — ONE lunch-config fetch regardless of how many employees are in `timelog_rows` (mirrors
    payroll_actual_hours_detail's own reuse of compute_lunch_deduction_from_rows over rows it already
    has, never a second per-employee query). Degrades to {} pre-migration-418 / on any failure — never
    blocks the owed computation."""
    try:
        tenant_cfg, overrides, available = _lunch_get_config(org_id, sb())
        if not available:
            return {}
        result = _lunch_compute_from_rows(timelog_rows, tenant_cfg, overrides)
        return {(d["employee_id"], d["work_date"]): d["deduct_hours"] for d in result["days"] if d.get("applied")}
    except Exception:
        return {}


def _salary_owed_for_employees(emp_rows, lo_by_emp, hi: _date, shifts_by_emp: dict,
                                timelog_by_emp: dict, lunch_by_emp_day: dict, pp_settings: dict):
    """{employee_id: salary_owed.build_employee_salary_owed(...) result} for a set of employees whose
    shift/timelog rows have ALREADY been fetched + grouped by the caller. `lo_by_emp` is either a
    single `date` (same report-window start for every employee — GET /salary-owed) or a
    {employee_id: date} dict (a hire-date-aware per-employee lookback start — the Additional-Payroll
    gather)."""
    out = {}
    for emp in emp_rows:
        eid = emp.get("employee_id")
        if not eid:
            continue
        lo = lo_by_emp.get(eid) if isinstance(lo_by_emp, dict) else lo_by_emp
        if lo is None or lo > hi:
            continue
        is_inactive = emp.get("is_active") is False
        day_hours = _owed.daily_hours_for_employee(shifts_by_emp.get(eid, []), timelog_by_emp.get(eid, []), is_inactive)
        ded = {d: lunch_by_emp_day.get((eid, d), 0.0) for d in day_hours}
        day_hours = _owed.apply_lunch_deduction(day_hours, ded)
        out[eid] = _owed.build_employee_salary_owed(emp, pp_settings, lo, hi, day_hours)
    return out


def get_salary_owed(start: str, end: str, store_code: str = "", employee_id: str = "",
                     authorization: str = Header(default=""), org_id: str = ORG_ID):
    """(HTTP route: `get_salary_owed_route` below — mig-434 pay gate; this shared function stays
    ungated for harness callers, same split as get_payroll.)
    Per-employee daily salary owed vs cash paid vs balance for [start, end] (both inclusive) — the
    Salary Advances page's data source. Hours basis REUSES /storeops/payroll's exact rules (see
    salary_owed.daily_hours_for_employee's docstring) — this can never diverge from what /payroll shows
    for the SAME employee/range, including its open-punch exclusion and shift-covered no-double-count
    guards. `store_code` narrows to shift/timelog activity actually AT that store (a floater's other-
    store hours don't count toward what's owed from THIS store's envelope, and cash paid is likewise
    narrowed to advances recorded from that store); `employee_id` narrows to one employee (an unknown
    id returns an empty list rather than a 500 — same convention as every other filtered GET here)."""
    try:
        d_lo, d_hi = _date.fromisoformat(str(start)[:10]), _date.fromisoformat(str(end)[:10])
    except ValueError:
        raise HTTPException(400, "start/end must be ISO dates (YYYY-MM-DD)")
    if d_lo > d_hi:
        raise HTTPException(400, "start must be on or before end")
    lo, hi = d_lo.isoformat(), (d_hi + timedelta(days=1)).isoformat()   # half-open bounds for the fetch

    eq = {"employee_id": employee_id} if employee_id else None
    employees = _employees_with_pay_fields(org_id, "id,name,employee_id,pay_rate,home_store,is_active", eq=eq)
    if not employees:
        return {"start": start, "end": end, "employees": []}
    emp_map = {e["employee_id"]: e for e in employees if e.get("employee_id")}

    shift_q = sb().table("shifts").select("*").eq("org_id", org_id).eq("is_deleted", False) \
        .gte("shift_date", lo).lt("shift_date", hi)
    tl_q = sb().table("timelog").select("*").eq("org_id", org_id).gte("work_date", lo).lt("work_date", hi)
    if employee_id:
        shift_q = shift_q.eq("employee_id", employee_id)
        tl_q = tl_q.eq("employee_id", employee_id)
    if store_code:
        shift_q = shift_q.eq("store_code", store_code)
        tl_q = tl_q.eq("store_code", store_code)
    shifts = shift_q.execute().data or []
    timelog = tl_q.limit(20000).execute().data or []

    shifts_by_emp = _salary_owed_group_by_employee(shifts)
    timelog_by_emp = _salary_owed_group_by_employee(timelog)
    lunch_by_emp_day = _salary_owed_lunch_by_emp_day(org_id, timelog)

    # Employee set: whoever has activity in the (possibly store-filtered) window, UNION every salaried
    # employee with a usable pay_amount whose home_store matches (mirrors /payroll's
    # synthesize_zero_activity_rows treatment — a salaried market manager who never clocks in still
    # earns/owes a figure and must not silently vanish from this report).
    if employee_id:
        target_ids = {employee_id} if employee_id in emp_map else set()
    else:
        target_ids = set(shifts_by_emp) | set(timelog_by_emp)
        for e in employees:
            eid = e.get("employee_id")
            if not eid or eid in target_ids or "pay_basis" not in e:
                continue
            basis, amount = payroll_salary.resolve_pay_basis(e)
            if basis == "hourly" or amount is None or amount <= 0:
                continue
            if store_code and (e.get("home_store") or "").strip() != store_code:
                continue
            target_ids.add(eid)

    pp_settings = _tenant_pp_settings(org_id)
    owed_by_emp = _salary_owed_for_employees([emp_map[e] for e in target_ids if e in emp_map],
                                              d_lo, d_hi, shifts_by_emp, timelog_by_emp, lunch_by_emp_day, pp_settings)

    # cash paid IN THIS WINDOW (paid_date within [start,end]) — pairs with the windowed owed_total
    # above. Narrowed by store_code too when given (documented default — "what have I paid this
    # employee from THIS store's envelopes", not their company-wide cash total).
    cash_by_emp = {}
    try:
        adv_q = (sb().table("salary_advance_ledger").select("employee_id,amount")
                 .eq("org_id", org_id).gte("paid_date", start).lte("paid_date", end)
                 .in_("employee_id", list(target_ids) or ["__none__"]))
        if store_code:
            adv_q = adv_q.eq("store_code", store_code)
        for a in adv_q.execute().data or []:
            eid = a.get("employee_id")
            cash_by_emp[eid] = round(cash_by_emp.get(eid, 0.0) + float(a.get("amount") or 0), 2)
    except Exception:
        pass   # migration 419 not applied yet -> cash_paid_total stays 0 for every employee

    # store attribution (dominant store this window, home_store fallback) — informational + drives scope.
    store_hours: dict = {}
    for eid, rows_ in shifts_by_emp.items():
        for s in rows_:
            st = (s.get("store_code") or "").strip()
            if st:
                d = store_hours.setdefault(eid, {})
                d[st] = d.get(st, 0.0) + float(s.get("actual_hours") or 0) + float(s.get("scheduled_hours") or 0)
    for eid, rows_ in timelog_by_emp.items():
        for t in rows_:
            st = (t.get("store_code") or "").strip()
            if st:
                d = store_hours.setdefault(eid, {})
                d[st] = d.get(st, 0.0) + float(t.get("hours") or 0)

    out = []
    for eid, res in owed_by_emp.items():
        emp = emp_map.get(eid, {})
        sh = store_hours.get(eid)
        store = (max(sh.items(), key=lambda kv: kv[1])[0] if sh else (emp.get("home_store") or ""))
        cash_paid = cash_by_emp.get(eid, 0.0)
        out.append({
            "employee_id": eid, "name": emp.get("name") or eid, "store": store,
            "pay_basis": res["basis"], "days": res["days"], "owed_total": res["owed_total"],
            "cash_paid_total": cash_paid, "balance": round(res["owed_total"] - cash_paid, 2),
        })
    ks = scope_keyset(authorization, org_id)
    if ks is not None:
        out = [r for r in out if in_keyset(ks, r.get("store"))]
    return {"start": start, "end": end, "employees": sorted(out, key=lambda r: r["name"])}


@router.get("/salary-owed")
def get_salary_owed_route(start: str, end: str, store_code: str = "", employee_id: str = "",
                           authorization: str = Header(default=""), org_id: str = ORG_ID):
    """HTTP surface for GET /storeops/salary-owed: the shared computation + the mig-434 pay gate
    (see get_payroll_route's docstring for the route-vs-function split). This report is salary
    dollars end-to-end, so a gated caller keeps only the HOURS skeleton: per-employee `owed_total` /
    `cash_paid_total` / `balance` and each day's `rate` / `owed` are stripped (endpoint-local
    tuples — those key names are too generic to globalize into PAY_FIELDS). KNOWN CONSUMER:
    closing's envelope preview reads `balance` over HTTP with the CALLER'S token
    (closing/router.py::_get_salary_owed) — a gated closer's envelope therefore shows no salary due,
    which is the owner rule working as stated (grant `employee_pay_rates` to that role, or list it
    in pay_visible_roles, to restore it)."""
    data = get_salary_owed(start=start, end=end, store_code=store_code, employee_id=employee_id,
                           authorization=(authorization or ""), org_id=org_id)
    allowed = _payvis.can_see_pay(authorization or "", org_id, client=get_supabase())
    if not allowed:
        for r in data.get("employees") or []:
            if isinstance(r, dict):
                _payvis.strip_pay(r.get("days"), fields=("rate", "owed"))
        _payvis.strip_pay(data.get("employees"),
                          fields=_payvis.PAY_FIELDS + ("owed_total", "cash_paid_total", "balance"))
    data["can_see_pay_rates"] = allowed
    return data


def _additional_payroll_store_for(org_id, employee_id, period_end_iso, home_store):
    """The store attribution for an employee's Additional-Payroll excess this period: the store_code
    of their MOST RECENT salary_advance_ledger row on/before period_end (documented default — "the
    store where the advance was paid", per docs/specs/envelope-expense-payout.md), falling back to
    home_store when that row has no store_code, or to 'Unassigned' when even that is blank (never
    silently vanish — same convention as payroll_salary.allocate_across_stores)."""
    try:
        rows = (sb().table("salary_advance_ledger").select("store_code,paid_date")
                .eq("org_id", org_id).eq("employee_id", employee_id).lte("paid_date", period_end_iso)
                .order("paid_date", desc=True).limit(1).execute().data) or []
    except Exception:
        rows = []
    st = (rows[0].get("store_code") or "").strip() if rows else ""
    return st or (home_store or "").strip() or "Unassigned"


def _additional_payroll_gather(org_id, period):
    """Every employee with a cash advance recorded on/before this period's end, their cumulative
    'earned to date' (salary_owed basis, bounded lookback — see salary_owed.EARNED_LOOKBACK_DAYS) and
    cumulative 'cash paid to date' (unbounded — every advance ever recorded through period end), the
    excess (salary_owed.additional_payroll_excess), and the per-store rollup for the P&L push.
    Read-only; NEVER writes shifts/timelog/employees/payroll_gross_ledger — the only side effect any
    caller of this can ever cause is the additive 'additional_payroll' Store Expenses system line."""
    period_start, period_end = pto_month_bounds(period)
    try:
        adv_all = (sb().table("salary_advance_ledger").select("employee_id,amount,paid_date")
                   .eq("org_id", org_id).lte("paid_date", period_end.isoformat()).execute().data) or []
    except Exception:
        return {"employees": [], "stores": {}, "cells": [], "available": False}
    eids = sorted({a.get("employee_id") for a in adv_all if a.get("employee_id")})
    if not eids:
        return {"employees": [], "stores": {}, "cells": [], "available": True}

    employees = _employees_with_pay_fields(org_id, "id,name,employee_id,pay_rate,home_store,is_active")
    emp_map = {e["employee_id"]: e for e in employees if e.get("employee_id")}

    cash_to_date = {}
    for a in adv_all:
        eid = a.get("employee_id")
        cash_to_date[eid] = round(cash_to_date.get(eid, 0.0) + float(a.get("amount") or 0), 2)

    global_lo = _owed.earned_lookback_start(None, period_end)   # widest window any employee could need
    shifts = (sb().table("shifts").select("*").eq("org_id", org_id).eq("is_deleted", False)
              .in_("employee_id", eids).gte("shift_date", global_lo.isoformat())
              .lte("shift_date", period_end.isoformat()).execute().data) or []
    timelog = (sb().table("timelog").select("*").eq("org_id", org_id).in_("employee_id", eids)
               .gte("work_date", global_lo.isoformat()).lte("work_date", period_end.isoformat())
               .limit(20000).execute().data) or []
    shifts_by_emp = _salary_owed_group_by_employee(shifts)
    timelog_by_emp = _salary_owed_group_by_employee(timelog)
    lunch_by_emp_day = _salary_owed_lunch_by_emp_day(org_id, timelog)
    pp_settings = _tenant_pp_settings(org_id)

    lo_by_emp = {}
    for eid in eids:
        emp = emp_map.get(eid, {})
        lo_by_emp[eid] = _owed.earned_lookback_start(payroll_salary.parse_date(emp.get("hire_date")), period_end)

    owed_by_emp = _salary_owed_for_employees([emp_map[e] for e in eids if e in emp_map],
                                              lo_by_emp, period_end, shifts_by_emp, timelog_by_emp,
                                              lunch_by_emp_day, pp_settings)

    out_employees, stores = [], {}
    for eid in eids:
        emp = emp_map.get(eid)
        res = owed_by_emp.get(eid)
        if not emp or res is None:
            continue   # unknown/deleted employee_id on an old ledger row -> can't attribute pay, skip
        earned = res["owed_total"]
        paid = cash_to_date.get(eid, 0.0)
        excess = _owed.additional_payroll_excess(paid, earned)
        store = _additional_payroll_store_for(org_id, eid, period_end.isoformat(), emp.get("home_store"))
        out_employees.append({"employee_id": eid, "name": emp.get("name") or eid, "store": store,
                              "earned_to_date": earned, "cash_paid_to_date": paid, "excess": excess,
                              "lookback_start": lo_by_emp[eid].isoformat()})
        if excess > 0:
            stores[store] = round(stores.get(store, 0.0) + excess, 2)

    cells = [{"store": s, "amount": amt} for s, amt in sorted(stores.items())]
    return {"employees": out_employees, "stores": stores, "cells": cells, "available": True,
            "period_start": period_start.isoformat(), "period_end": period_end.isoformat()}


def _additional_payroll_push_line(org_id, period, cells, authorization=""):
    """POST the per-store Additional Payroll excess to mod-commission's Store Expenses system-line
    endpoint (source_key='additional_payroll', label='Additional Payroll') — a DIFFERENT source_key
    than 'payroll_gross'/'payroll_expenses'/'pto_accrual' so it coexists as its OWN, non-double-
    counting P&L line (mod-finance routes it to the payroll_expenses P&L bucket, NOT wages — see
    docs/specs/envelope-expense-payout.md). Same best-effort contract as every sibling push in this
    file: any failure is caught and reported, NEVER raised."""
    url = f"{PTO_INTERNAL_API_BASE}/api/v1/commcalc/expenses/{period}/system-line"
    body = {"source_key": "additional_payroll", "label": "Additional Payroll", "cells": cells}
    try:
        resp = requests.post(url, params={"org_id": org_id}, json=body,
                             headers=self_call_headers(authorization, org_id), timeout=10)
        if resp.status_code == 404:
            return {"pushed": False, "status": 404, "note": "system-line endpoint not deployed yet — recomputed live, pull via GET /salary-advance/additional-payroll/{period} instead"}
        resp.raise_for_status()
        return {"pushed": True, "status": resp.status_code}
    except Exception as e:
        return {"pushed": False, "status": None, "note": f"push failed ({type(e).__name__}: {e}) — recomputed live, pull via GET /salary-advance/additional-payroll/{{period}} instead"}


@router.get("/salary-advance/additional-payroll/{period}")
def get_additional_payroll(period: str, authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Read-only preview (no push) of this period's Additional Payroll — the Salary Advances page's
    'Additional Payroll preview' card. Always computed LIVE (see _additional_payroll_gather); degrades
    to available:false pre-migration-419."""
    period = _read_period(period)   # §CORE-66.7 — a read refuses a period it cannot look up
    g = _additional_payroll_gather(org_id, period)
    ks = scope_keyset(authorization, org_id)
    employees = [e for e in g["employees"] if in_keyset(ks, e.get("store"))] if ks is not None else g["employees"]
    cells = [c for c in g["cells"] if ks is None or in_keyset(ks, c["store"])]
    # PAY VISIBILITY (mig 434, owner directive 2026-09-10): `earned_to_date` is this person's SALARY
    # earned (salary_owed basis), `cash_paid_to_date` the cash they were handed and `excess` the
    # difference — three per-employee pay figures. Stripped per person; the per-STORE `cells` and the
    # period total are left, because that is the P&L expense a DM legitimately needs.
    if not _payvis.can_see_pay(authorization or "", org_id, client=get_supabase()):
        _payvis.strip_pay(employees,
                          fields=_payvis.PAY_FIELDS + ("earned_to_date", "cash_paid_to_date", "excess"))
    return {"period": period, "employees": sorted(employees, key=lambda r: r["name"]),
            "cells": cells, "total": round(sum(c["amount"] for c in cells), 2), "available": g["available"]}


@router.post("/salary-advance/additional-payroll/run/{period}")
def run_additional_payroll(period: str, authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Manager-triggered explicit recompute + push for one period (mirrors /pto-accrual/run/{period} /
    /payroll-expenses/run/{period}). NEVER writes shifts/timelog/employees/payroll_gross_ledger — the
    ONLY write this can ever cause is the additive 'additional_payroll' Store Expenses system line."""
    _require_manager(authorization, org_id)
    g = _additional_payroll_gather(org_id, period)
    push = _additional_payroll_push_line(org_id, period, g["cells"], authorization) if g["cells"] else \
        {"pushed": False, "status": None, "note": "no excess this period — nothing to push"}
    return {"period": period, "employees": g["employees"], "cells": g["cells"], "push": push}


@router.post("/salary-advance/additional-payroll/run-due")
def additional_payroll_run_due(x_notify_secret: str = Header(default="")):
    """pg_cron entrypoint (secret-gated, same NOTIFY_RUN_SECRET convention as
    /google-reviews/sweep/run-due) — recomputes + pushes the CURRENT calendar-month period's
    Additional Payroll for every org that has EVER recorded a salary advance. An operator must add the
    pg_cron schedule (see docs/handoffs/people.md OPERATOR ACTIONS) — this endpoint is inert (never
    called) until something invokes it; NEVER an unauthenticated trigger."""
    if not verify_notify_secret(x_notify_secret):
        raise HTTPException(403, "forbidden")
    period = datetime.now(_BIZ_TZ).strftime("%Y-%m")
    try:
        orgs = sorted({r.get("org_id") for r in
                       (sb().table("salary_advance_ledger").select("org_id").execute().data or [])
                       if r.get("org_id")})
    except Exception:
        orgs = []
    results = []
    for oid in orgs:
        g = _additional_payroll_gather(oid, period)
        push = _additional_payroll_push_line(oid, period, g["cells"], "") if g["cells"] else \
            {"pushed": False, "status": None, "note": "no excess this period"}
        results.append({"org_id": oid, "stores_written": len(g["cells"]), "push": push})
    return {"period": period, "orgs_processed": len(orgs), "results": results}


class SalaryAdvanceIn(LaxModel):
    employee_id: str = ""
    amount: Any = None
    paid_date: str = ""
    store_code: str = ""
    withdrawal_ref: str = ""
    recorded_by: str = ""


@router.post("/salary-advance/record")
def record_salary_advance(body: SalaryAdvanceIn, authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Records a cash salary advance from the daily-closing envelope, then recomputes + pushes THIS
    employee's period's Additional Payroll. OWNER RULE (verbatim intent): this NEVER touches
    payroll_gross / GET /storeops/payroll — it only appends to storeops.salary_advance_ledger and, if
    cumulative cash now exceeds cumulative earned, updates the SEPARATE 'additional_payroll' P&L line.
    Body: {employee_id, amount, paid_date, store_code, withdrawal_ref, recorded_by}. org_id is the
    QUERY param (RULE ONE). employee_id is validated against the real roster — pick-don't-type, never
    a free-text id (RULE THREE)."""
    u = _require_manager(authorization, org_id)
    employee_id = str(body.employee_id or "").strip()
    if not employee_id:
        raise HTTPException(400, "employee_id is required")
    emp_rows = _employees_with_pay_fields(org_id, "id,name,employee_id,home_store", eq={"employee_id": employee_id})
    # §CORE-106: RULE THREE (pick-don't-type) asked of the one home. 400 and the wording are this
    # route's own — a WRITE refuses differently from a read, and that stays its choice.
    _person.refuse_if_unidentified(
        emp_rows, employee_id,
        "Unknown employee_id — pick an existing employee (no free-text ids).", status=400)
    try:
        amount = float(body.amount)
    except (TypeError, ValueError):
        raise HTTPException(400, "amount must be a number")
    if amount <= 0:
        raise HTTPException(400, "amount must be greater than 0")
    paid_date_raw = str(body.paid_date or "").strip()
    try:
        paid_date = _date.fromisoformat(paid_date_raw[:10])
    except ValueError:
        raise HTTPException(400, "paid_date must be an ISO date (YYYY-MM-DD)")

    row = {
        "org_id": org_id, "employee_id": employee_id, "amount": amount, "paid_date": paid_date.isoformat(),
        # ★ §CORE-104 ★ A cash advance names the store whose envelope it came out of, and until
        # 2026-12-19 that store came from the request body with nothing asking whether it was the
        # caller's. `own_store` is deliberately EMPTY here: this ledger has always stored NULL when
        # no store was named and filling one in would change money data, not just refuse an attack.
        "method": "envelope_cash",
        "store_code": _filing.require_filing_store(
            scope_keyset(authorization, org_id), body.store_code,
            own_store="", unnamed=_filing.UNNAMED_ALLOW) or None,
        "withdrawal_ref": body.withdrawal_ref or None,
        "recorded_by": _acting.audited_actor_label(server_label="manager",
                                                   claimed=body.recorded_by,
                                                   authorization=authorization),
    }
    try:
        ins = sb().table("salary_advance_ledger").insert(row).execute()
    except Exception as e:
        raise HTTPException(503, f"Could not record the advance — is migration 419 applied? ({type(e).__name__}: {e})")

    period = paid_date.strftime("%Y-%m")
    g = _additional_payroll_gather(org_id, period)
    push = _additional_payroll_push_line(org_id, period, g["cells"], authorization) if g["cells"] else \
        {"pushed": False, "status": None, "note": "no excess this period — nothing to push"}
    return {"ok": True, "id": (ins.data or [{}])[0].get("id"), "employee_id": employee_id,
            "amount": amount, "paid_date": row["paid_date"],
            "additional_payroll": {"period": period, "cells": g["cells"], "push": push}}


@router.get("/salary-advance/history")
def salary_advance_history(start: str = "", end: str = "", employee_id: str = "", store_code: str = "",
                            authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Advance history list for the Salary Advances page — RULE FIVE core filters (period/store/rep).
    Degrades to an empty, available:false list pre-migration-419 (never a 500)."""
    try:
        q = sb().table("salary_advance_ledger").select("*").eq("org_id", org_id)
        if start:
            q = q.gte("paid_date", start)
        if end:
            q = q.lte("paid_date", end)
        if employee_id:
            q = q.eq("employee_id", employee_id)
        if store_code:
            q = q.eq("store_code", store_code)
        rows = q.order("paid_date", desc=True).limit(2000).execute().data or []
    except Exception:
        return {"items": [], "available": False}
    ks = scope_keyset(authorization, org_id)
    if ks is not None:
        rows = [r for r in rows if in_keyset(ks, r.get("store_code"))]
    names = {}
    if rows:
        eids = sorted({r.get("employee_id") for r in rows if r.get("employee_id")})
        try:
            emps = (sb().table("employees").select("employee_id,name").eq("org_id", org_id)
                    .in_("employee_id", eids).execute().data) or []
            names = {e["employee_id"]: e.get("name") for e in emps}
        except Exception:
            pass
    for r in rows:
        r["employee_name"] = names.get(r.get("employee_id")) or r.get("employee_id")
    # PAY VISIBILITY (mig 434, owner directive 2026-09-10): every row is "$X of salary handed to this
    # named person" — per-employee pay by any reading. `amount` is stripped (never zeroed: a $0.00
    # advance and a withheld one are different facts); the row itself stays so the ledger's existence,
    # dates and store attribution remain auditable.
    if rows and not _payvis.can_see_pay(authorization or "", org_id, client=get_supabase()):
        _payvis.strip_pay(rows, fields=_payvis.PAY_FIELDS + ("amount",))
    return {"items": rows, "available": True}



# ═══════════════════════════════════════════════════════════════════════════════════════════════
# GOOGLE REVIEWS (Phase 1) — owner directive 2026-07-27. Pure logic + Google Places HTTP calls live
# in google_reviews.py (imported as `_gr` above); everything here is auth/scoping glue using this
# file's OWN caller-identity/span helpers (see the module docstring in google_reviews.py for why the
# split is this way, not a sub-router like hr/letters.py).
# ═══════════════════════════════════════════════════════════════════════════════════════════════
def _require_google_reviews_admin(authorization, x_active_org, org_id):
    """Per-setting edit-permission gate (SETTING_AREAS 'google_reviews' pattern) for the Google
    Reviews CONFIG (api key / target / sweep schedule / place overrides). `google_reviews` is NOT
    yet in core's SETTING_AREAS registry (filed NEEDS CORE — see the people handoff) — that's fine,
    `_can_edit_setting` already degrades correctly for an unregistered key (super_admin always yes;
    a full-scope/'admin' role yes; anyone else no) per its own documented precedence, it just isn't
    yet toggleable per-ROLE in the Roles UI. Falls back to `_require_manager` when the settings-area
    path can't resolve the caller at all (RBAC off / no token), so this never blocks a legitimate
    manager on a resolution hiccup — same posture as commcalc's `_require_import_admin` /
    hr/letters.py's `_require_letters_admin`."""
    try:
        from app.modules.core.router import _can_edit_setting, _resolve_caller, _uid_from_token
        uid = _uid_from_token(authorization)
        if uid:
            caller = _resolve_caller(get_supabase(), uid, x_active_org)
            if caller and caller.get("org_id"):
                if not (caller.get("super_admin") or _can_edit_setting(caller, "google_reviews")):
                    raise HTTPException(403, "You don't have permission to edit Google Reviews settings.")
                return caller.get("org_id")
    except HTTPException:
        raise
    except Exception:
        pass
    u = _require_manager(authorization, org_id)
    return u.get("org_id") or org_id


def _gr_manager_span(authorization, org_id):
    """None = UNRESTRICTED (admin/'all'-scope role, or an unresolvable caller) — same fallback
    posture /employees/visible uses. Otherwise the (possibly empty) list of store_codes the caller's
    role/org-tree position grants them."""
    au = _caller_app_user(authorization, org_id)
    if not au:
        return None
    scope = _role_scope(org_id, (au.get("role") or "").strip())
    if scope == "all":
        return None
    return _caller_span_codes(authorization, org_id)


def _gr_in_chunks(codes, size=200):
    """`.in_` goes into the query STRING, so a tenant with hundreds of stores would overrun the URL.
    Chunking keeps the read count effectively constant (one per 200 stores) instead of one per
    store, which is the whole point of the set read."""
    codes = [c for c in codes if c]
    return [codes[i:i + size] for i in range(0, len(codes), size)] or []


def _GR_CARD_READS(client, org_id, codes, employee_id=None):
    """The four set reads behind a card, each over the WHOLE set of store codes.

    Returns (overview_by_code, newest_snapshot_by_code, reviews_by_code, my_plan_by_code).
    Never raises — every read degrades to empty, exactly as the per-store version did."""
    ov_by, snap_by, rev_by, plan_by = {}, {}, {}, {}
    for chunk in _gr_in_chunks(codes):
        try:
            for r in ((client.table("google_review_store").select("*").eq("org_id", org_id)
                       .in_("store_code", chunk).limit(len(chunk)).execute().data) or []):
                ov_by.setdefault(r.get("store_code"), r)
        except Exception:
            pass
        # newest first, so the FIRST row seen for a store is its newest — same rule the per-store
        # read expressed as `.order(desc).limit(1)`.
        try:
            for r in ((client.table("google_review_snapshot").select("*").eq("org_id", org_id)
                       .in_("store_code", chunk).order("fetched_at", desc=True)
                       .limit(len(chunk) * 50).execute().data) or []):
                snap_by.setdefault(r.get("store_code"), r)
        except Exception:
            pass
        try:
            for r in ((client.table("google_review_item").select("*").eq("org_id", org_id)
                       .in_("store_code", chunk).order("first_seen_at", desc=True)
                       .limit(len(chunk) * 10).execute().data) or []):
                bucket = rev_by.setdefault(r.get("store_code"), [])
                if len(bucket) < 10:          # the per-store read's `.limit(10)`, per store
                    bucket.append(r)
        except Exception:
            pass
        if employee_id:
            try:
                for r in ((client.table("action_plan").select("*").eq("org_id", org_id)
                           .in_("store_code", chunk).eq("employee_id", str(employee_id))
                           .neq("status", "completed").order("created_at", desc=True)
                           .limit(len(chunk) * 5).execute().data) or []):
                    plan_by.setdefault(r.get("store_code"), r)
            except Exception:
                pass
    return ov_by, snap_by, rev_by, plan_by


def _gr_action_plans_by_store(client, org_id, codes, per_store=50):
    """Every store's action plans (all statuses) in a fixed number of reads, for the DM dashboard.
    The per-store `.limit(50)` is preserved per store, not across the set."""
    out = {}
    for chunk in _gr_in_chunks(codes):
        try:
            for r in ((client.table("action_plan").select("*").eq("org_id", org_id)
                       .in_("store_code", chunk).order("created_at", desc=True)
                       .limit(len(chunk) * per_store).execute().data) or []):
                bucket = out.setdefault(r.get("store_code"), [])
                if len(bucket) < per_store:
                    bucket.append(r)
        except Exception:
            pass
    return out


def _gr_card_from_parts(store_code, store_row, cfg, ov0, snap, reviews, my_plan):
    """The card SHAPE — the single place that says what a card is made of. Both the one-store and
    the many-store answers come through here, so they cannot drift."""
    target = _gr.effective_target(ov0 or {}, cfg.get("target_default"))
    rating, review_count = (snap or {}).get("rating"), (snap or {}).get("review_count")
    for r in (reviews or []):
        r["possible_mention"] = bool(r.get("matched_employee_id"))
    return {"store_code": store_code, "address": (store_row or {}).get("address"),
            "market": (store_row or {}).get("market"), "place_id": (ov0 or {}).get("place_id"),
            "rating": rating, "review_count": review_count, "target": target,
            "status": _gr.rating_status(rating, target),
            "reviews_needed": _gr.reviews_needed_for_target(rating, review_count, target),
            "reviews": reviews or [], "action_plan": my_plan,
            "fetched_at": (snap or {}).get("fetched_at")}


def _gr_store_cards(client, org_id, store_codes, store_by_code, cfg, employee_id=None):
    """THE ONE HOME for "the review cards for THESE stores" — a fixed number of reads for any
    number of stores, keyed by store code.

    Before 2026-10-29 only a one-store answer existed, so the three endpoints that wanted many
    looped and paid 3-4 round trips per store: 112 of them on a 28-store tenant, growing with the
    store count. The reads are now four `.in_`s over the whole set (chunked at 200 for URL length).

    `store_by_code` supplies address/market, which the caller has already read from `stores`;
    a code missing from it still gets a card, never a hole."""
    codes = sorted({c for c in (store_codes or []) if c})
    if not codes:
        return {}
    ov_by, snap_by, rev_by, plan_by = _GR_CARD_READS(client, org_id, codes, employee_id)
    return {c: _gr_card_from_parts(c, (store_by_code or {}).get(c) or {"store_code": c}, cfg,
                                   ov_by.get(c), snap_by.get(c), rev_by.get(c),
                                   plan_by.get(c) if employee_id else None)
            for c in codes}


def _gr_store_card(client, org_id, store_code, store_row, cfg, employee_id=None):
    """ONE store's card. A one-element call into `_gr_store_cards`, so there is a single definition
    of what a card is made of. Shared by /google-reviews/store/{store_code} and, through the set
    function, by /google-reviews/my, /dm-dashboard and /employee-summary.
    Never raises — every read degrades to an empty/None default."""
    cards = _gr_store_cards(client, org_id, [store_code], {store_code: store_row}, cfg,
                            employee_id=employee_id)
    return cards.get(store_code) or _gr_card_from_parts(store_code, store_row, cfg,
                                                        None, None, [], None)


def _gr_set_sweep_status(client, org_id, status, detail, mark_run=False):
    now_iso = datetime.now(timezone.utc).isoformat()
    row = {"last_attempt_at": now_iso, "last_status": status, "last_detail": (detail or "")[:500]}
    if mark_run:
        row["last_run_at"] = now_iso
    try:
        client.table("google_review_sweep_config").update(row).eq("org_id", org_id).execute()
    except Exception:
        pass


def _do_google_reviews_sweep(org_id, store_codes=None):
    """Background-task body for both /sweep/run-now and /sweep/run-due. Never raises — every failure
    is recorded on google_review_sweep_config.last_status/last_detail instead."""
    client = sb()
    _gr_set_sweep_status(client, org_id, "running", "Sweep in progress…")
    try:
        res = _gr.sweep_org(client, org_id, only_store_codes=store_codes)
    except Exception as e:
        _gr_set_sweep_status(client, org_id, "error", f"Sweep failed: {e}", mark_run=True)
        return {"ok": False, "error": str(e)}
    if res.get("skipped"):
        _gr_set_sweep_status(client, org_id, "idle", res.get("reason") or "not enabled", mark_run=True)
        return res
    stores_res = res.get("stores") or []
    # Gate-1 N5: a FATAL failure (ok=False, e.g. no place_id resolvable) is a real 'error'; a
    # non-fatal per-row write failure (ok=True but status='partial' — see sweep_store) is reported
    # separately so a transient write hiccup never reads as an outright sweep failure.
    fatal_errs = [s.get("error") for s in stores_res if s.get("error") and not s.get("ok")]
    partials = [s for s in stores_res if s.get("status") == "partial"]
    ok_count = len([s for s in stores_res if s.get("ok")])
    # Incident 2026-08-17/20: BOTH orgs' sweeps failed 20/20 and last_detail said only
    # "OK — 0/20 store(s) · 20 error(s)" — the per-store error TEXT was never persisted anywhere,
    # so root-causing (then-broken Google billing? egress? address data?) required a live re-run
    # weeks later. Two fixes: (a) no "OK —" prefix when nothing succeeded, (b) a sample of the
    # DISTINCT error messages rides along in last_detail. Safe to store: these strings carry the
    # store address / place_id / HTTP status at most — the API key travels in request HEADERS and
    # never appears in requests' exception text. _gr_set_sweep_status still caps at 500 chars.
    detail = f"{'OK — ' if ok_count else ''}{ok_count}/{len(stores_res)} store(s)"
    if partials:
        detail += f" · {len(partials)} partial ({'; '.join(p.get('partial_detail') or '' for p in partials)[:200]})"
    if fatal_errs:
        uniq_errs = list(dict.fromkeys(str(e).strip() for e in fatal_errs))
        detail += f" · {len(fatal_errs)} error(s) — e.g. {' | '.join(uniq_errs[:2])[:280]}"
    status = "ok"
    if fatal_errs and ok_count == 0:
        status = "error"
    elif fatal_errs or partials:
        status = "partial"
    _gr_set_sweep_status(client, org_id, status, detail, mark_run=True)
    all_notes = [n for s in stores_res for n in (s.get("notifications") or [])]
    if all_notes:
        try:
            from app.modules.notify.channels import email_resend
            if email_resend.is_configured():
                import asyncio

                async def _send_all():
                    for n in all_notes:
                        try:
                            await email_resend.send_email(to=n["email"], subject=n["subject"],
                                                          html=f"<p>{n['body']}</p>",
                                                          org_id=org_id,
                                                          purpose="storeops_notice")
                        except Exception:
                            pass
                asyncio.run(_send_all())
        except Exception:
            pass
    return res


# ── config ───────────────────────────────────────────────────────────────────────────────────────
@router.get("/google-reviews/config")
def get_google_reviews_config(authorization: str = Header(default=""),
                              x_active_org: str = Header(default=""), org_id: str = ORG_ID):
    """Masked org config for the admin page — the api_key is NEVER returned raw (has_api_key +
    a trailing-4-char hint only). Any manager may view; `can_edit` tells the page whether THIS
    caller may Save (see _require_google_reviews_admin)."""
    u = _require_manager(authorization, org_id)
    org_id = u.get("org_id") or org_id
    cfg = _gr.get_config(sb(), org_id)
    out = _gr.public_config(cfg)
    try:
        _require_google_reviews_admin(authorization, x_active_org, org_id)
        out["can_edit"] = True
    except HTTPException:
        out["can_edit"] = False
    return out


def _is_db_permission_error(e: Exception) -> bool:
    """A Postgres 42501 (permission denied) surfacing from a Supabase write on a google_review_*
    table — almost always the service-role GRANTs not applied in this tenant's DB (re-run migration
    411). Detecting it lets the handlers say THAT instead of blaming Google Places (2026-08-17)."""
    s = str(e).lower()
    return "42501" in s or "permission denied" in s


_DB_GRANT_HINT = ("Permission error: the Google Reviews data can't be saved for this company yet. "
                  "The server's write permission for it is missing — "
                  "re-run migration 411 (and 412/420/430) on it, then try again.")


class GoogleReviewsConfigIn(LaxModel):
    enabled: Any = None
    target_default: Any = None
    notify_on_new_reviews: Any = None
    lookback_days: Any = None
    search_brand: Any = None
    api_key: str = ""


@router.put("/google-reviews/config")
def put_google_reviews_config(body: GoogleReviewsConfigIn, authorization: str = Header(default=""),
                              x_active_org: str = Header(default=""), org_id: str = ORG_ID):
    """api_key is WRITE-ONLY: send it to (re)set it, omit/blank to keep the existing one — same
    posture as every other credential config (VIP/DLAR/epay sweep configs)."""
    org_id = _require_google_reviews_admin(authorization, x_active_org, org_id)
    row = {"org_id": org_id, "updated_at": datetime.now(timezone.utc).isoformat()}
    sent = body.model_fields_set
    if "enabled" in sent:
        row["enabled"] = bool(body.enabled)
    if "target_default" in sent:
        row["target_default"] = _gr.clamp_target(body.target_default)
    if "notify_on_new_reviews" in sent:
        row["notify_on_new_reviews"] = bool(body.notify_on_new_reviews)
    if "lookback_days" in sent:
        # Phase 1.5: how far back an employee's store-set lookup looks for a shift (migration 420).
        # Pre-migration this key simply doesn't exist on the table yet — the upsert then fails and
        # the generic except below turns it into a clear 400 naming the migration (same posture as
        # every other not-yet-run-migration write here); GET always still returns the code default
        # (30) regardless via google_reviews.get_config's degrade-gracefully shape.
        row["lookback_days"] = _gr.clamp_lookback_days(body.lookback_days)
    if "search_brand" in sent:
        # mig 430 — the business token prepended to the Places text search. Empty string clears it back
        # to address-only (which resolves to the postal address and yields no rating — see the migration).
        row["search_brand"] = (str(body.search_brand or "").strip() or None)
    key = (body.api_key or "").strip()
    if key:
        row["api_key"] = key
    try:
        sb().table("google_review_config").upsert(
            _psec.seal_row("google_review_config", row), on_conflict="org_id").execute()
    except Exception as e:
        if _is_db_permission_error(e):
            raise HTTPException(500, _DB_GRANT_HINT)
        raise HTTPException(400, f"Could not save (run migration 411 first? migration 420 for "
                                 f"lookback_days?): {str(e)[:160]}")
    return _gr.public_config(_gr.get_config(sb(), org_id))


@router.get("/google-reviews/sweep-config")
def get_google_reviews_sweep_config(authorization: str = Header(default=""), org_id: str = ORG_ID):
    u = _require_manager(authorization, org_id)
    org_id = u.get("org_id") or org_id
    cfg = _gr.get_sweep_config(sb(), org_id)
    return {k: cfg.get(k) for k in ("enabled", "frequency", "day_of_week", "hour", "timezone",
                                    "next_run_at", "last_run_at", "last_attempt_at",
                                    "last_status", "last_detail")}


class GoogleReviewsSweepConfigIn(LaxModel):
    enabled: Any = None
    frequency: Any = None
    day_of_week: Any = None
    hour: Any = None
    timezone: Any = None


@router.put("/google-reviews/sweep-config")
def put_google_reviews_sweep_config(body: GoogleReviewsSweepConfigIn, authorization: str = Header(default=""),
                                    x_active_org: str = Header(default=""), org_id: str = ORG_ID):
    org_id = _require_google_reviews_admin(authorization, x_active_org, org_id)
    cur = _gr.get_sweep_config(sb(), org_id)
    row = {"org_id": org_id}
    sent = body.model_fields_set
    for k in ("enabled", "frequency", "day_of_week", "hour", "timezone"):
        if k in sent and getattr(body, k) is not None:
            row[k] = getattr(body, k)
    merged = {**cur, **row}
    row["next_run_at"] = _gr.next_run_at(merged.get("frequency") or "daily", merged.get("day_of_week"),
                                         merged.get("hour"), merged.get("timezone"))
    row["updated_at"] = datetime.now(timezone.utc).isoformat()
    try:
        sb().table("google_review_sweep_config").upsert(row, on_conflict="org_id").execute()
    except Exception as e:
        raise HTTPException(400, f"Could not save (run migration 411 first?): {str(e)[:160]}")
    return get_google_reviews_sweep_config(authorization=authorization, org_id=org_id)


class GoogleReviewsRunNowIn(LaxModel):
    store_codes: Any = None


@router.post("/google-reviews/sweep/run-now")
def post_google_reviews_run_now(background_tasks: BackgroundTasks, body: Optional[GoogleReviewsRunNowIn] = None,
                                authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Manual 'Refresh now' from the admin/DM page."""
    u = _require_manager(authorization, org_id)
    org_id = u.get("org_id") or org_id
    cfg = _gr.get_config(sb(), org_id)
    if not cfg.get("api_key"):
        raise HTTPException(400, "Set the Google Places API key first.")
    store_codes = body.store_codes if body else None
    background_tasks.add_task(_do_google_reviews_sweep, org_id, store_codes)
    return {"status": "started"}


def _ensure_google_reviews_sweep_cron():
    """Self-register the GLOBAL google-reviews-sweep pg_cron job (mig 950) so no one runs SQL by
    hand — called from the main.py startup hook on EVERY boot, exactly like the email-sweep (mig
    922) and account-recompute (mig 940) crons. Found 2026-09-04 while root-causing "still not able
    to pull google reviews": /google-reviews/sweep/run-due called itself a "pg_cron entrypoint"
    since mig 411, but NO migration ever scheduled a job for it — the sweep only ever ran when a
    human clicked "Refresh now". Reads the backend's own API URL + notify secret from settings and
    calls the idempotent storeops.ensure_google_reviews_sweep_cron RPC as service_role, re-embedding
    the CURRENT secret on every deploy (survives rotations, self-heals a lost job).

    NON-FATAL by design (mig 940 posture, verbatim): a missing secret, the RPC not present (mig 950
    not applied yet), or pg_cron/pg_net not installed just means auto-scheduling is skipped — boot
    still succeeds, and the manual "Refresh now" button still works."""
    try:
        url = (getattr(settings, "API_PUBLIC_URL", "") or "").strip()
        secret = (getattr(settings, "NOTIFY_RUN_SECRET", "") or "").strip()
        if not url or not secret:
            return "skipped: API_PUBLIC_URL or NOTIFY_RUN_SECRET not set"
        # .schema("storeops"): the function is storeops.ensure_google_reviews_sweep_cron; the
        # shared client defaults to `public`. Same silent-skip as the two above.
        res = sb().schema("storeops").rpc(
            "ensure_google_reviews_sweep_cron", {"p_url": url, "p_secret": secret}).execute()
        return res.data if isinstance(res.data, str) else (res.data or None)
    except Exception as e:
        print(f"WARN _ensure_google_reviews_sweep_cron skipped: {e}")
        return None


@router.post("/google-reviews/sweep/run-due")
def post_google_reviews_run_due(background_tasks: BackgroundTasks,
                                x_notify_secret: str = Header(default="")):
    """pg_cron entrypoint: run every enabled config whose next_run_at has passed. Secret-gated —
    NEVER an unauthenticated trigger. Reuses NOTIFY_RUN_SECRET so no new env var is needed.
    The pg_cron job itself is installed by mig 950 + the main.py boot hook
    (_ensure_google_reviews_sweep_cron) — before 2026-09-04 nothing ever invoked this endpoint."""
    if not verify_notify_secret(x_notify_secret):
        raise HTTPException(403, "forbidden")
    client = sb()
    now_iso = datetime.now(timezone.utc).isoformat()
    try:
        due = (client.table("google_review_sweep_config").select("*").eq("enabled", True)
               .lte("next_run_at", now_iso).execute().data) or []
    except Exception:
        due = []
    for cfgrow in due:
        oid = cfgrow.get("org_id")
        if not oid:
            continue
        nxt = _gr.next_run_at(cfgrow.get("frequency") or "daily", cfgrow.get("day_of_week"),
                              cfgrow.get("hour"), cfgrow.get("timezone"))
        try:
            client.table("google_review_sweep_config").update({"next_run_at": nxt}).eq("org_id", oid).execute()
        except Exception:
            pass
        background_tasks.add_task(_do_google_reviews_sweep, oid, None)
    return {"triggered": len(due)}


# ── per-store admin overlay (place_id override + target override + auto-resolve) ──────────────────
@router.get("/google-reviews/stores")
def list_google_review_stores(authorization: str = Header(default=""), org_id: str = ORG_ID):
    u = _require_manager(authorization, org_id)
    org_id = u.get("org_id") or org_id
    client = sb()
    cfg = _gr.get_config(client, org_id)
    try:
        stores = (client.table("stores").select("store_code,address,market,is_active")
                  .eq("org_id", org_id).execute().data) or []
    except Exception:
        stores = []
    try:
        overlay_rows = (client.table("google_review_store").select("*")
                        .eq("org_id", org_id).execute().data) or []
    except Exception:
        overlay_rows = []
    overlay = {r["store_code"]: r for r in overlay_rows if r.get("store_code")}
    # Show the address the LOOKUP will use and where it came from (index §STOREOPS-21) — the setup
    # page used to print the roster column, so a store whose address is declared in the mapping read
    # as having none and an operator had no way to see that the sweep could in fact place it.
    stores = _spa.attach_addresses(stores, _spa.address_index(client, org_id))
    try:
        snaps = (client.table("google_review_snapshot")
                 .select("store_code,rating,review_count,fetched_at")
                 .eq("org_id", org_id).order("fetched_at", desc=True).limit(3000).execute().data) or []
    except Exception:
        snaps = []
    latest = {}
    for s in snaps:
        sc = s.get("store_code")
        if sc and sc not in latest:
            latest[sc] = s
    out = []
    for s in stores:
        sc = s.get("store_code")
        ov = overlay.get(sc) or {}
        snap = latest.get(sc) or {}
        target = _gr.effective_target(ov, cfg.get("target_default"))
        rating = snap.get("rating")
        out.append({"store_code": sc, "address": s.get("address"), "market": s.get("market"),
                    "is_active": s.get("is_active"), "place_id": ov.get("place_id"),
                    "place_id_source": ov.get("place_id_source"),
                    "resolved_address": ov.get("resolved_address"),
                    "resolved_display_name": ov.get("resolved_display_name"),
                    "target_override": ov.get("target_override"), "target": target,
                    "rating": rating, "review_count": snap.get("review_count"),
                    "status": _gr.rating_status(rating, target), "fetched_at": snap.get("fetched_at"),
                    "reviews_needed": _gr.reviews_needed_for_target(
                        rating, snap.get("review_count"), target)})
    return {"stores": out, "target_default": cfg.get("target_default", _gr.DEFAULT_TARGET)}


class GoogleReviewStoreConfigIn(LaxModel):
    clear_target_override: Any = None
    target_override: Any = None
    clear_place_id: Any = None
    place_id: str = ""
    resolved_address: Any = None
    resolved_display_name: Any = None


@router.put("/google-reviews/store-config/{store_code}")
def put_google_review_store_config(store_code: str, body: GoogleReviewStoreConfigIn,
                                   authorization: str = Header(default=""),
                                   x_active_org: str = Header(default=""), org_id: str = ORG_ID):
    """Manual place_id / target overrides (pick-don't-type: store_code comes from the existing store
    roster the page already renders, never free-typed)."""
    org_id = _require_google_reviews_admin(authorization, x_active_org, org_id)
    store_code = (store_code or "").strip()
    if not store_code:
        raise HTTPException(400, "store_code is required")
    row = {"org_id": org_id, "store_code": store_code, "updated_at": datetime.now(timezone.utc).isoformat()}
    if body.clear_target_override:
        row["target_override"] = None
    elif "target_override" in body.model_fields_set and body.target_override not in (None, ""):
        row["target_override"] = _gr.clamp_target(body.target_override)
    if body.clear_place_id:
        row["place_id"] = None
        row["place_id_source"] = "manual"
    elif (body.place_id or "").strip():
        row["place_id"] = body.place_id.strip()
        row["place_id_source"] = "manual"
        if body.resolved_address:
            row["resolved_address"] = body.resolved_address
        if body.resolved_display_name:
            row["resolved_display_name"] = body.resolved_display_name
    try:
        sb().table("google_review_store").upsert(row, on_conflict="org_id,store_code").execute()
    except Exception as e:
        if _is_db_permission_error(e):
            raise HTTPException(500, _DB_GRANT_HINT)
        raise HTTPException(400, f"Could not save (run migration 411 first?): {str(e)[:160]}")
    # Return what actually PERSISTED, read back from the table — not an unconditional {"ok": True}
    # (2026-08-10). The old shape could not distinguish a real write from a no-op, so the settings
    # page had no way to show the operator whether a manually-pasted Place ID had landed: it kept
    # rendering the string still sitting in local component state either way. Read-back also catches
    # the case where the upsert reports success but a filtered/again-empty row comes back.
    saved = {}
    try:
        got = (sb().table("google_review_store").select("*").eq("org_id", org_id)
               .eq("store_code", store_code).limit(1).execute().data) or []
        saved = got[0] if got else {}
    except Exception:
        saved = {}
    if not saved:
        raise HTTPException(500, "The save reported success but nothing was stored for "
                                 f"{store_code}. Nothing has been changed — please report this.")
    return {"ok": True, "store_code": store_code, "place_id": saved.get("place_id"),
            "place_id_source": saved.get("place_id_source"),
            "target_override": saved.get("target_override"),
            "resolved_address": saved.get("resolved_address"),
            "resolved_display_name": saved.get("resolved_display_name")}


class ResolvePlaceIn(LaxModel):
    store_code: str = ""
    address: str = ""


@router.post("/google-reviews/resolve-place")
def post_resolve_place(body: ResolvePlaceIn, authorization: str = Header(default=""),
                       x_active_org: str = Header(default=""), org_id: str = ORG_ID):
    """Google Places Text Search on the store's OWN address (from the existing store registry — no
    free-typed address here). Costs a real Places API call, so it's admin-gated."""
    org_id = _require_google_reviews_admin(authorization, x_active_org, org_id)
    store_code = (body.store_code or "").strip()
    if not store_code:
        raise HTTPException(400, "store_code is required")
    client = sb()
    cfg = _gr.get_config(client, org_id)
    if not cfg.get("api_key"):
        raise HTTPException(400, "Set the Google Places API key first.")
    try:
        st = (client.table("stores").select("store_code,address").eq("org_id", org_id)
              .eq("store_code", store_code).limit(1).execute().data) or []
    except Exception:
        st = []
    # The SAME address the sweep would use — asked of the one home (index §STOREOPS-21), so this
    # door cannot answer "no address on file" for a store whose address the org has declared.
    resolved = _spa.postal_address(st[0] if st else {"store_code": store_code},
                                   _spa.address_index(client, org_id))
    address = resolved["address"] or (body.address or "").strip()
    if not address:
        raise HTTPException(400, resolved.get("reason")
                            or "This store has no address on file — add one, or set the place_id manually.")
    try:
        row = _gr.resolve_place_for_store(client, org_id, store_code, address, cfg["api_key"],
                                          brand=cfg.get("search_brand"))
    except Exception as e:
        if _is_db_permission_error(e):
            raise HTTPException(500, _DB_GRANT_HINT)
        raise HTTPException(400, f"Google Places lookup failed: {e}")
    return {"ok": True, **row}


# ── read surfaces: employee ('my') + DM/manager dashboard + one-store detail ───────────────────────
@router.get("/google-reviews/my")
def my_google_reviews(authorization: str = Header(default="")):
    """The SIGNED-IN employee's own highlighted rating card(s), one per store they are scheduled at
    (next 14 days, minus a 2-day lookback) UNION their home store — identity from the token, same
    self-view rule as every other self-service endpoint here."""
    org_id, employee_id = _caller_identity(authorization)
    client = sb()
    cfg = _gr.get_config(client, org_id)
    ids, _name = _emp_id_variants(org_id, employee_id)
    try:
        emp_row = (client.table("employees").select("home_store").eq("org_id", org_id)
                   .eq("employee_id", employee_id).limit(1).execute().data) or []
    except Exception:
        emp_row = []
    home_store = ((emp_row[0].get("home_store") if emp_row else "") or "").strip()
    now = datetime.now(timezone.utc)
    since = (now - timedelta(days=2)).date().isoformat()
    upto = (now + timedelta(days=14)).date().isoformat()
    try:
        shifts = (client.table("shifts").select("store_code").eq("org_id", org_id)
                  .in_("employee_id", list(ids)).eq("is_deleted", False)
                  .gte("shift_date", since).lte("shift_date", upto).execute().data) or []
    except Exception:
        shifts = []
    store_codes = {s.get("store_code") for s in shifts if s.get("store_code")}
    try:
        all_stores = (client.table("stores").select("store_code,address,market")
                      .eq("org_id", org_id).execute().data) or []
    except Exception:
        all_stores = []
    if home_store:
        hs_upper = home_store.upper()
        matched = next((s["store_code"] for s in all_stores
                        if (s.get("store_code") or "").upper() == hs_upper
                        or (s.get("address") or "").upper() == hs_upper), None)
        if matched:
            store_codes.add(matched)
    store_by_code = {s["store_code"]: s for s in all_stores if s.get("store_code")}
    codes = sorted(c for c in store_codes if c)
    by_code = _gr_store_cards(client, org_id, codes, store_by_code, cfg, employee_id=employee_id)
    out = [by_code[c] for c in codes if c in by_code]
    return {"employee_id": employee_id, "stores": out,
           "note": ("Showing Google's highlighted reviews — Google Places returns a curated subset "
                    "(typically ~5), not every review ever left.")}


@router.get("/google-reviews/dm-dashboard")
def google_reviews_dm_dashboard(authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Every store under the caller's span (org-tree/market/store manager scope; unrestricted for a
    full admin — see _gr_manager_span), rating vs target highlighted, with each store's action plans
    (open + history) for the DM review queue."""
    u = _require_manager(authorization, org_id)
    org_id = u.get("org_id") or org_id
    client = sb()
    cfg = _gr.get_config(client, org_id)
    span = _gr_manager_span(authorization, org_id)
    try:
        all_stores = (client.table("stores").select("store_code,address,market,is_active")
                      .eq("org_id", org_id).execute().data) or []
    except Exception:
        all_stores = []
    if span is not None:
        keyset = {c.upper() for c in span}
        stores = [s for s in all_stores if (s.get("store_code") or "").upper() in keyset]
    else:
        stores = all_stores
    codes = [s["store_code"] for s in stores if s.get("store_code")]
    by_code = _gr_store_cards(client, org_id, codes, {s["store_code"]: s for s in stores
                                                      if s.get("store_code")}, cfg)
    plans_by = _gr_action_plans_by_store(client, org_id, codes)
    out = []
    for s in stores:
        code = s.get("store_code")
        card = by_code.get(code)
        if card is None:
            continue
        plans = plans_by.get(code) or []
        card["action_plans"] = plans
        card["open_action_plan_count"] = len([p for p in plans if p.get("status") != "completed"])
        card["is_active"] = s.get("is_active")
        out.append(card)
    return {"stores": out, "target_default": cfg.get("target_default", _gr.DEFAULT_TARGET)}


@router.get("/google-reviews/store/{store_code}")
def google_review_store_detail(store_code: str, authorization: str = Header(default=""),
                               org_id: str = ORG_ID):
    """One store's card — a manager in span, or an employee scheduled/home there, may view."""
    client = sb()
    au = _caller_app_user(authorization, org_id)
    org_id = (au.get("org_id") if au else None) or org_id
    allowed = False
    employee_id = None
    if au:
        role = (au.get("role") or "").strip()
        if role in {"admin", "market_manager", "store_manager", "district_manager",
                    "regional_manager", "director", "executive"} or _role_scope(org_id, role) != "self":
            span = _gr_manager_span(authorization, org_id)
            allowed = span is None or store_code.upper() in {c.upper() for c in span}
    if not allowed:
        try:
            org_id2, eid = _caller_identity(authorization)
            org_id = org_id2 or org_id
            employee_id = eid
            emps = _gr.employees_for_store(client, org_id, store_code)
            allowed = any(str(e.get("employee_id")) == str(eid) for e in emps)
        except HTTPException:
            allowed = False
    if not allowed:
        raise HTTPException(403, "You don't have access to this store's reviews.")
    cfg = _gr.get_config(client, org_id)
    try:
        st = (client.table("stores").select("store_code,address,market").eq("org_id", org_id)
              .eq("store_code", store_code).limit(1).execute().data) or []
    except Exception:
        st = []
    store_row = st[0] if st else {"store_code": store_code}
    return _gr_store_card(client, org_id, store_code, store_row, cfg, employee_id=employee_id)


# ── Phase 1.5 (owner directive 2026-08-06): "google reviews everywhere" — one employee's card(s),
# and a light batched summary for table columns, so a rating can be surfaced next to that employee
# wherever they're shown (action plans, Performance Management, the commission dashboard, their own
# dashboard). Response shapes here are an EXACT contract other agents (mod-commission) code against
# — do not change field names/nesting without updating both sides. ────────────────────────────────
@router.get("/google-reviews/employee/{employee_id}")
def google_review_employee_detail(employee_id: str, authorization: str = Header(default=""),
                                  org_id: str = ORG_ID):
    """One employee's rating card(s) — home_store UNION any store they're scheduled at within the
    tenant's configurable lookback window (google_review_config.lookback_days, default 30) through
    +14 days ahead (same forward window as /google-reviews/my). A manager whose span covers AT LEAST
    ONE of the employee's stores may view it (unrestricted for an admin/'all'-scope role — same
    posture as /google-reviews/store/{code}); the employee may always view their OWN card (same
    self-rule as /google-reviews/my).

    Response (EXACT):
      {"employee_id", "employee_name", "stores": [<same card shape _gr_store_card returns, with
      action_plan scoped to THIS employee>], "note"}"""
    client = sb()
    employee_id = (employee_id or "").strip()
    if not employee_id:
        raise HTTPException(400, "employee_id is required")
    au = _caller_app_user(authorization, org_id)
    try:
        emp_rows = (client.table("employees").select("employee_id,name,home_store")
                    .eq("org_id", org_id).eq("employee_id", employee_id).limit(1).execute().data) or []
    except Exception:
        emp_rows = []
    # §CORE-106: the one home answers "does this organisation hold that id", with THIS route's own
    # wording and status kept exactly as they were.
    _person.refuse_if_unidentified(emp_rows, employee_id, "Unknown employee.")
    emp = emp_rows[0]

    cfg = _gr.get_config(client, org_id)
    lookback = _gr.clamp_lookback_days(cfg.get("lookback_days"))
    store_map = _gr.stores_for_employees(client, org_id, [employee_id], lookback_days=lookback)
    store_codes = store_map.get(employee_id) or []

    allowed = False
    if au:
        role = (au.get("role") or "").strip()
        if role in {"admin", "market_manager", "store_manager", "district_manager",
                    "regional_manager", "director", "executive"} or _role_scope(org_id, role) != "self":
            span = _gr_manager_span(authorization, org_id)
            if span is None:
                allowed = True
            else:
                keyset = {c.upper() for c in span}
                allowed = any(c.upper() in keyset for c in store_codes)
    if not allowed:
        try:
            self_org, self_eid = _caller_identity(authorization)
            if self_org and str(self_eid) == str(employee_id):
                allowed = True
                org_id = self_org or org_id
        except HTTPException:
            allowed = False
    if not allowed:
        raise HTTPException(403, "You don't have access to this employee's reviews.")

    try:
        all_stores = (client.table("stores").select("store_code,address,market")
                      .eq("org_id", org_id).execute().data) or []
    except Exception:
        all_stores = []
    store_by_code = {s["store_code"]: s for s in all_stores if s.get("store_code")}
    codes = sorted(c for c in store_codes if c)
    by_code = _gr_store_cards(client, org_id, codes, store_by_code, cfg, employee_id=employee_id)
    cards = [by_code[c] for c in codes if c in by_code]
    return {"employee_id": employee_id, "employee_name": emp.get("name"), "stores": cards,
           "note": ("Showing Google's highlighted reviews — Google Places returns a curated subset "
                    "(typically ~5), not every review ever left.")}


@router.get("/google-reviews/employee-summary")
def google_reviews_employee_summary(employee_ids: str = "", authorization: str = Header(default=""),
                                    org_id: str = ORG_ID):
    """Batched, LIGHT per-employee rating rows for a ranking/commission TABLE column — one call, not
    N (never a per-employee round trip). No review text. Same span gating as the rest of this file's
    manager reads, but an employee OUTSIDE the caller's span is silently DROPPED from the result
    (a mixed roster on a ranking table is normal) rather than 403-ing the whole call.

    Response (EXACT):
      {"summaries": {"<employee_id>": [{"store_code","rating","review_count","target","status"}, ...]}}"""
    u = _require_manager(authorization, org_id)
    org_id = u.get("org_id") or org_id
    ids = sorted({e.strip() for e in (employee_ids or "").split(",") if e.strip()})
    if not ids:
        return {"summaries": {}}
    client = sb()
    span = _gr_manager_span(authorization, org_id)
    cfg = _gr.get_config(client, org_id)
    lookback = _gr.clamp_lookback_days(cfg.get("lookback_days"))
    try:
        store_rows = (client.table("stores").select("store_code,address,market")
                      .eq("org_id", org_id).execute().data) or []
    except Exception:
        store_rows = []
    store_map = _gr.stores_for_employees(client, org_id, ids, lookback_days=lookback,
                                         store_rows=store_rows)
    if span is not None:
        keyset = {c.upper() for c in span}
        store_map = {eid: [c for c in codes if c.upper() in keyset] for eid, codes in store_map.items()}
    all_codes = sorted({c for codes in store_map.values() for c in codes})
    overlay: dict = {}
    latest: dict = {}
    if all_codes:
        try:
            overlay_rows = (client.table("google_review_store").select("store_code,target_override")
                            .eq("org_id", org_id).in_("store_code", all_codes).execute().data) or []
        except Exception:
            overlay_rows = []
        overlay = {r["store_code"]: r for r in overlay_rows if r.get("store_code")}
        try:
            snaps = (client.table("google_review_snapshot")
                     .select("store_code,rating,review_count,fetched_at")
                     .eq("org_id", org_id).in_("store_code", all_codes)
                     .order("fetched_at", desc=True).limit(3000).execute().data) or []
        except Exception:
            snaps = []
        for s in snaps:
            sc = s.get("store_code")
            if sc and sc not in latest:
                latest[sc] = s
    summaries: dict = {}
    for eid, codes in store_map.items():
        if not codes:
            continue
        rows = []
        for sc in codes:
            ov = overlay.get(sc) or {}
            target = _gr.effective_target(ov, cfg.get("target_default"))
            snap = latest.get(sc) or {}
            rating = snap.get("rating")
            rows.append({"store_code": sc, "rating": rating, "review_count": snap.get("review_count"),
                        "target": target, "status": _gr.rating_status(rating, target),
                        "reviews_needed": _gr.reviews_needed_for_target(
                            rating, snap.get("review_count"), target)})
        summaries[eid] = rows
    return {"summaries": summaries}


# ── action plans ─────────────────────────────────────────────────────────────────────────────────
@router.get("/action-plan-areas")
def list_action_plan_areas(authorization: str = Header(default=""), org_id: str = ORG_ID):
    u = _require_manager(authorization, org_id)
    org_id = u.get("org_id") or org_id
    try:
        rows = (sb().table("action_plan_area").select("*").eq("org_id", org_id)
                .order("area_key").execute().data) or []
    except Exception:
        rows = []
    if not rows:
        rows = [{"org_id": org_id, "area_key": _gr.DEFAULT_AREA_KEY, "label": "Google Reviews",
                "enabled": True}]
    return {"areas": rows}


@router.get("/action-plans/mine")
def my_action_plans(authorization: str = Header(default="")):
    org_id, employee_id = _caller_identity(authorization)
    try:
        rows = (sb().table("action_plan").select("*").eq("org_id", org_id)
                .eq("employee_id", str(employee_id)).order("created_at", desc=True)
                .limit(200).execute().data) or []
    except Exception:
        rows = []
    return {"items": rows}


@router.get("/action-plans")
def list_action_plans(status: str = "", store_code: str = "", authorization: str = Header(default=""),
                      org_id: str = ORG_ID):
    u = _require_manager(authorization, org_id)
    org_id = u.get("org_id") or org_id
    span = _gr_manager_span(authorization, org_id)
    q = sb().table("action_plan").select("*").eq("org_id", org_id)
    if status:
        q = q.eq("status", status)
    if store_code:
        q = q.eq("store_code", store_code)
    try:
        rows = q.order("created_at", desc=True).limit(500).execute().data or []
    except Exception:
        rows = []
    if span is not None:
        keyset = {c.upper() for c in span}
        rows = [r for r in rows if (r.get("store_code") or "").upper() in keyset]
    return {"items": rows}


class ActionPlanSubmitIn(LaxModel):
    plan_text: str = ""


class ActionPlanReviewIn(LaxModel):
    due_date: str = ""
    dm_comments: str = ""


@router.post("/action-plans/{plan_id}/submit")
def submit_action_plan(plan_id: str, body: ActionPlanSubmitIn, authorization: str = Header(default="")):
    """Self-service: an employee submits their OWN required action plan. identity from token."""
    org_id, employee_id = _caller_identity(authorization)
    plan_text = (body.plan_text or "").strip()
    if not plan_text:
        raise HTTPException(400, "plan_text is required")
    try:
        rows = (sb().table("action_plan").select("*").eq("id", plan_id).eq("org_id", org_id)
                .limit(1).execute().data) or []
    except Exception:
        rows = []
    if not rows:
        raise HTTPException(404, "Unknown action plan.")
    row = rows[0]
    if str(row.get("employee_id")) != str(employee_id):
        raise HTTPException(403, "You can only submit your own action plan.")
    if not _gr.can_submit(row.get("status")):
        raise HTTPException(400, f"This plan is already '{row.get('status')}' — it can't be (re)submitted.")
    now_iso = datetime.now(timezone.utc).isoformat()
    upd = {"status": "submitted", "plan_text": plan_text, "submitted_at": now_iso, "updated_at": now_iso}
    (sb().table("action_plan").update(upd).eq("id", plan_id).eq("org_id", org_id).execute())
    return {"ok": True, **row, **upd}


@router.post("/action-plans/{plan_id}/push-back")
def push_back_action_plan(plan_id: str, body: ActionPlanReviewIn, authorization: str = Header(default=""),
                          org_id: str = ORG_ID):
    """DM/manager review: send a submitted plan back with comments + a due date."""
    u = _require_manager(authorization, org_id)
    org_id = u.get("org_id") or org_id
    due_date = (body.due_date or "").strip()[:10]
    dm_comments = (body.dm_comments or "").strip()
    if not due_date:
        raise HTTPException(400, "due_date is required")
    try:
        rows = (sb().table("action_plan").select("*").eq("id", plan_id).eq("org_id", org_id)
                .limit(1).execute().data) or []
    except Exception:
        rows = []
    if not rows:
        raise HTTPException(404, "Unknown action plan.")
    row = rows[0]
    if not _gr.can_push_back(row.get("status")):
        raise HTTPException(400, f"This plan is '{row.get('status')}' — it isn't awaiting review.")
    now_iso = datetime.now(timezone.utc).isoformat()
    upd = {"status": "pushed_back", "dm_comments": dm_comments, "due_date": due_date,
          "reviewed_at": now_iso, "reviewed_by": u.get("email") or u.get("employee_id"),
          "employee_marked_done_at": None, "updated_at": now_iso}
    (sb().table("action_plan").update(upd).eq("id", plan_id).eq("org_id", org_id).execute())
    return {"ok": True, **row, **upd}


@router.post("/action-plans/{plan_id}/approve")
def approve_action_plan(plan_id: str, body: Optional[ActionPlanReviewIn] = None, authorization: str = Header(default=""),
                        org_id: str = ORG_ID):
    """DM/manager accepts a submitted plan as-is (optionally with a due date/comments) — moves it
    straight to in_progress without a 'needs revision' round trip."""
    u = _require_manager(authorization, org_id)
    org_id = u.get("org_id") or org_id
    try:
        rows = (sb().table("action_plan").select("*").eq("id", plan_id).eq("org_id", org_id)
                .limit(1).execute().data) or []
    except Exception:
        rows = []
    if not rows:
        raise HTTPException(404, "Unknown action plan.")
    row = rows[0]
    if row.get("status") != "submitted":
        raise HTTPException(400, f"This plan is '{row.get('status')}' — only a submitted plan can be approved.")
    body = body or ActionPlanReviewIn()
    due_date = (body.due_date or "").strip()[:10] or None
    now_iso = datetime.now(timezone.utc).isoformat()
    upd = {"status": "in_progress", "reviewed_at": now_iso,
          "reviewed_by": u.get("email") or u.get("employee_id"), "updated_at": now_iso}
    if due_date:
        upd["due_date"] = due_date
    if body.dm_comments:
        upd["dm_comments"] = body.dm_comments
    (sb().table("action_plan").update(upd).eq("id", plan_id).eq("org_id", org_id).execute())
    return {"ok": True, **row, **upd}


@router.post("/action-plans/{plan_id}/employee-mark-done")
def employee_mark_action_plan_done(plan_id: str, authorization: str = Header(default="")):
    """Self-service: the employee says the work is done. Status only advances to in_progress here —
    it stays there until the DM confirms (dm-confirm-complete), so nothing is silently closed out."""
    org_id, employee_id = _caller_identity(authorization)
    try:
        rows = (sb().table("action_plan").select("*").eq("id", plan_id).eq("org_id", org_id)
                .limit(1).execute().data) or []
    except Exception:
        rows = []
    if not rows:
        raise HTTPException(404, "Unknown action plan.")
    row = rows[0]
    if str(row.get("employee_id")) != str(employee_id):
        raise HTTPException(403, "You can only update your own action plan.")
    if not _gr.can_employee_mark_done(row.get("status")):
        raise HTTPException(400, f"This plan is '{row.get('status')}' — nothing to mark done yet.")
    now_iso = datetime.now(timezone.utc).isoformat()
    upd = {"employee_marked_done_at": now_iso, "updated_at": now_iso}
    if row.get("status") == "pushed_back":
        upd["status"] = "in_progress"
    (sb().table("action_plan").update(upd).eq("id", plan_id).eq("org_id", org_id).execute())
    return {"ok": True, **row, **upd}


@router.post("/action-plans/{plan_id}/dm-confirm-complete")
def dm_confirm_action_plan(plan_id: str, body: Optional[ActionPlanReviewIn] = None, authorization: str = Header(default=""),
                           org_id: str = ORG_ID):
    """DM/manager confirms the employee's completed work — the ONLY path to 'completed' (terminal)."""
    u = _require_manager(authorization, org_id)
    org_id = u.get("org_id") or org_id
    try:
        rows = (sb().table("action_plan").select("*").eq("id", plan_id).eq("org_id", org_id)
                .limit(1).execute().data) or []
    except Exception:
        rows = []
    if not rows:
        raise HTTPException(404, "Unknown action plan.")
    row = rows[0]
    if not _gr.can_dm_confirm(row.get("status"), row.get("employee_marked_done_at")):
        raise HTTPException(400, "This plan hasn't been marked done by the employee yet.")
    now_iso = datetime.now(timezone.utc).isoformat()
    upd = {"status": "completed", "completed_at": now_iso, "reviewed_at": now_iso,
          "reviewed_by": u.get("email") or u.get("employee_id"), "updated_at": now_iso}
    if body and body.dm_comments:
        upd["dm_comments"] = body.dm_comments
    (sb().table("action_plan").update(upd).eq("id", plan_id).eq("org_id", org_id).execute())
    return {"ok": True, **row, **upd}


# ── Store payment-processor merchant IDs (owner directive 2026-08-20, migration 902) ──────────────
# Per store, per processor (Boost→ePay ID, Total→Vidapay ID, …). Set at store setup, mandatory per
# active processor unless the operator ticks "not required". The ingest of a processor report resolves
# each transaction's terminal/merchant id back to OUR store through this registry.
from app.modules.storeops import merchant_ids as _merchant_ids  # noqa: E402


@router.get("/merchant-ids/processors")
def merchant_id_processors():
    """The known processors + their id labels — powers the store-setup panel's rows."""
    return {"processors": _merchant_ids.PROCESSORS}


@router.get("/merchant-ids")
def list_merchant_ids(store_code: str = "", org_id: str = ORG_ID):
    """Every merchant-id row for the tenant, or just one store's when ?store_code= is given."""
    rows = (_merchant_ids.list_for_store(org_id, store_code) if store_code
            else _merchant_ids.list_all(org_id))
    return {"merchant_ids": rows, "processors": _merchant_ids.PROCESSORS}


@router.put("/merchant-ids")
def upsert_merchant_id(body: dict, authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Set one store's id for one processor. Body: {store_code, processor, merchant_id?, not_required?, note?}.
    Manager-gated (store setup is a management action)."""
    _require_manager(authorization, org_id)
    try:
        data = _merchant_ids.upsert(
            org_id, body.get("store_code"), body.get("processor"),
            merchant_id=body.get("merchant_id"), not_required=bool(body.get("not_required")),
            note=body.get("note"))
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"ok": True, "row": (data or [None])[0]}


@router.get("/merchant-ids/coverage")
def merchant_id_coverage(processor: str = "epay", authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Store-setup audit: which stores still have no id AND no 'not required' opt-out for a processor —
    so an admin can see who is unconfigured before an ingest silently drops their rows."""
    codes = _caller_span_codes(authorization, org_id) or [
        s.get("store_code") for s in (sb().table("stores").select("store_code").eq("org_id", org_id).execute().data or [])
        if s.get("store_code")]
    missing = sorted(_merchant_ids.coverage(org_id, codes, processor))
    return {"processor": processor, "unconfigured": missing, "unconfigured_count": len(missing)}


# ── Admin-attention providers (settings-audit package, 2026-07-26) ────────────────────────────────
# Contribute StoreOps findings to the cross-module attention feed WITHOUT editing the shared
# core/import_health.py (AGENT_CONTRACT §1). Guarded: a missing/renamed core module (e.g. migration
# 717 not applied, or the module simply absent in an older deploy) must never break StoreOps itself.
try:
    from app.modules.core.import_health import register_provider as _register_attention_provider
    from app.modules.storeops import attention as _storeops_attention
    _storeops_attention.register(_register_attention_provider)
except Exception as _attn_e:
    print(f"WARN storeops attention providers not registered: {_attn_e}")


# ── Weekly payroll-hours approval (migration 431, owner directive 2026-08-10) ──────────────────────
# DM approves last week's hours -> HR approves -> dispatch to whoever pays that employee. The routes
# live in their own module (this file is already large) and are mounted onto THIS router, so the
# shared app/main.py needs no edit (AGENT_CONTRACT §1: no agent touches main.py).
#
# Imported LAST, and lazily on the other side: payroll_approval calls back into this module for
# get_payroll / _require_manager / _log_payroll_change / _dm_for_store, so its imports of `router.py`
# all sit INSIDE functions. By the time this line runs, everything it needs is defined.
from app.modules.storeops.payroll_approval import router as _payroll_approval_router  # noqa: E402
router.include_router(_payroll_approval_router)

# ── Clock-in self check (owner directive 2026-08-11) ──────────────────────────────────────────────
# "create a self check module for the failed clockin attempts to verify if the employee is lying or
# actual issue was there." Mounted here for the same reason as the block above: main.py is shared and
# no agent edits it (AGENT_CONTRACT §1). Imports payroll_approval.previous_pay_period lazily, inside
# the endpoint, so this line's position stays irrelevant to import order.
from app.modules.storeops.clockin_evidence import router as _clockin_evidence_router  # noqa: E402
router.include_router(_clockin_evidence_router)


# ═══════════════════════════════════════════════════════════════════════════════════════════════
# THE PER-EMPLOYEE TICK BOX (owner ask 2026-10-10, mig 1073, index §14y)
# Owner: "it is only based on actual hours clocked in unless a button is checked for each employee
# separately against that employee name." This is that button's writer, and it is the ONLY one.
# ═══════════════════════════════════════════════════════════════════════════════════════════════
@router.patch("/employees/{employee_id}/pay-from-schedule")
def set_pay_from_schedule(employee_id: str, body: dict = Body(default={}),
                          authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Tick or untick "pay this person their schedule when nothing measured the day".

    `pay_from_schedule`: true / false / null. **NULL is a real value and it means "use the org
    default"** — not "unknown", and not false. That distinction is the reason nobody's pay moves when
    migration 1073 is applied: an employee row that has never been touched reads NULL, falls to the
    org default (seeded TRUE), and behaves exactly as it does today.

    GATED on pay visibility, because this box decides whether somebody is paid for an unmeasured day
    and that is a pay decision, not a schedule preference. AUDITED through the one change-log writer
    with `entry_point = 'pay_from_schedule_change'`, so "who stopped paying this person's unmeasured
    days, and when" is answerable.
    """
    mgr = _require_manager(authorization, org_id)
    org_id = (mgr.get("org_id") or "").strip() or org_id
    if not _payvis.can_see_pay(authorization or "", org_id, client=sb()):
        raise HTTPException(
            403, "This box decides whether somebody is paid for a day nobody measured, so it needs "
                 "the same permission as seeing pay. Ask whoever administers roles for your "
                 "organisation.")
    eid = (employee_id or "").strip()
    if not eid:
        raise HTTPException(400, "employee_id is required")
    raw = body.get("pay_from_schedule", "__absent__")
    if raw == "__absent__":
        raise HTTPException(400, "pay_from_schedule is required (true, false, or null for the "
                                 "organisation default)")
    if raw is None:
        want = None
    elif isinstance(raw, bool):
        want = raw
    elif str(raw).strip().lower() in ("true", "1", "yes"):
        want = True
    elif str(raw).strip().lower() in ("false", "0", "no"):
        want = False
    else:
        raise HTTPException(400, "pay_from_schedule must be true, false or null")

    rows = (sb().table("employees").select("*").eq("org_id", org_id)
            .eq("employee_id", eid).limit(1).execute().data) or []
    if not rows:
        raise HTTPException(404, "No employee with that id in this organisation")
    emp = rows[0]
    before = emp.get("pay_from_schedule")
    try:
        saved = (sb().table("employees").update({"pay_from_schedule": want})
                 .eq("org_id", org_id).eq("employee_id", eid).execute().data or [emp])[0]
    except Exception as e:
        raise HTTPException(
            400, f"The setting could not be saved — has migration 1073 been applied? ({e})")
    try:
        _log_payroll_change(
            org_id, field=_hours_basis.CHANGE_FIELD,
            entry_point=_hours_basis.CHANGE_ENTRY_POINT,
            employee_id=eid, employee_row=emp, store_code=emp.get("home_store"),
            before=before, after=want, source_table="employees", source_id=emp.get("id"),
            who=_who_for_log(authorization, org_id),
            reason=(str(body.get("reason") or "").strip() or None))
    except Exception:
        pass
    _hours_basis.invalidate_config(org_id)
    cfg = _hours_basis.load_config(sb(), org_id, use_cache=False)
    effective = _hours_basis.pay_from_schedule(saved, cfg)
    return {"employee_id": eid, "pay_from_schedule": saved.get("pay_from_schedule"),
            "effective": effective,
            "org_default": cfg.get("pay_from_schedule_default"),
            "basis_if_unmeasured": (_hours_basis.SCHEDULE_OPT_IN if effective
                                    else _hours_basis.NOT_MEASURED_UNPAID),
            "reason": _hours_basis.basis_reason(
                _hours_basis.SCHEDULE_OPT_IN if effective else _hours_basis.NOT_MEASURED_UNPAID)}


# ═══════════════════════════════════════════════════════════════════════════════════════════════
# WHERE THIS PERSON'S PAY BELONGS (owner directive 2026-12-17, mig 1168, index §STOREOPS-22)
# Owner, on a decision card asking where a market manager's $8,000 a month should land instead of
# the one store that happened to hold it: "Company overhead, no store". This is that declaration's
# writer, and it is the ONLY one.
# ═══════════════════════════════════════════════════════════════════════════════════════════════
@router.patch("/employees/{employee_id}/pay-allocation")
def set_pay_allocation(employee_id: str, body: dict = Body(default={}),
                       authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Declare whether this person's pay belongs to the stores or to the company.

    `pay_allocation`: `'stores'` / `'company'` / null. **NULL means "use the platform's ladder"** —
    an assignment, else hours worked, else the home store — which is what every row reads today, so
    nobody's pay moves when migration 1168 is applied.

    REFUSES AN UNKNOWN WORD rather than storing it: a value this platform cannot read would be
    indistinguishable from an absent declaration at the pay path, and the person who typed it would
    have no way to tell that their instruction had not been followed.

    GATED on pay visibility, like the tick box above, because this moves real money between a store
    and the company. AUDITED through the one change-log writer with
    `entry_point = 'pay_allocation_change'`.
    """
    mgr = _require_manager(authorization, org_id)
    org_id = (mgr.get("org_id") or "").strip() or org_id
    if not _payvis.can_see_pay(authorization or "", org_id, client=sb()):
        raise HTTPException(
            403, "This setting moves somebody's salary between a store and the company, so it needs "
                 "the same permission as seeing pay. Ask whoever administers roles for your "
                 "organisation.")
    eid = (employee_id or "").strip()
    if not eid:
        raise HTTPException(400, "employee_id is required")
    raw = body.get(payroll_salary.ALLOCATION_FIELD, "__absent__")
    if raw == "__absent__":
        raise HTTPException(
            400, f"{payroll_salary.ALLOCATION_FIELD} is required "
                 f"({', '.join(payroll_salary.ALLOCATIONS)}, or null for the platform's own rule)")
    if raw is None or str(raw).strip() == "":
        want = None
    else:
        want = str(raw).strip().casefold()
        if want not in payroll_salary.ALLOCATIONS:
            raise HTTPException(
                400, f"{payroll_salary.ALLOCATION_FIELD} must be one of "
                     f"{', '.join(payroll_salary.ALLOCATIONS)}, or null")

    rows = (sb().table("employees").select("*").eq("org_id", org_id)
            .eq("employee_id", eid).limit(1).execute().data) or []
    if not rows:
        raise HTTPException(404, "No employee with that id in this organisation")
    emp = rows[0]
    before = emp.get(payroll_salary.ALLOCATION_FIELD)
    try:
        saved = (sb().table("employees").update({payroll_salary.ALLOCATION_FIELD: want})
                 .eq("org_id", org_id).eq("employee_id", eid).execute().data or [emp])[0]
    except Exception as e:
        raise HTTPException(
            400, f"The setting could not be saved — has migration 1168 been applied? ({e})")
    try:
        _log_payroll_change(
            org_id, field=payroll_salary.ALLOCATION_FIELD,
            entry_point=payroll_salary.ALLOCATION_ENTRY_POINT,
            employee_id=eid, employee_row=emp, store_code=emp.get("home_store"),
            before=before, after=want, source_table="employees", source_id=emp.get("id"),
            who=_who_for_log(authorization, org_id),
            reason=(str(body.get("reason") or "").strip() or None))
    except Exception:
        pass
    return {"employee_id": eid,
            "pay_allocation": saved.get(payroll_salary.ALLOCATION_FIELD),
            "company_wide": payroll_salary.allocation_is_company(saved),
            "default_rule": ("the stores this person is assigned to, else the stores they worked, "
                             "else their home store")}


# THE CLOCK-REPORT VARIANCE SURFACE (mig 1073, index §14z) — mounted here for the same reason as the
# blocks above: main.py is shared and no agent edits it (AGENT_CONTRACT §1). Its own module imports
# this one lazily, inside each endpoint, so this line's position stays irrelevant to import order.
from app.modules.storeops.clock_variance_api import router as _clock_variance_router  # noqa: E402
router.include_router(_clock_variance_router)

# THE DROP-OFF LABEL RESCUE SURFACE (mig 1127, index §STOREOPS-12) — mounted here for the same
# reason as the block above: main.py is shared and no agent edits it (AGENT_CONTRACT §1).
from app.modules.storeops.dropoff_label_api import router as _dropoff_label_router  # noqa: E402
router.include_router(_dropoff_label_router)

# THE EMPLOYEE SETUP WORKFLOW SURFACE (no migration, index §STOREOPS-14) — mounted here for the same
# reason as the blocks above: main.py is shared and no agent edits it (AGENT_CONTRACT §1).
from app.modules.storeops.employee_setup_api import router as _employee_setup_router  # noqa: E402
router.include_router(_employee_setup_router)

# THE SCHEDULING WORKFLOW SURFACE (no migration, index §STOREOPS-15) — same reason again.
from app.modules.storeops.schedule_week_api import router as _schedule_week_router  # noqa: E402
router.include_router(_schedule_week_router)

# THE PAYROLL-RUN WORKFLOW SURFACE (no migration, index §STOREOPS-16) — same reason again.
from app.modules.storeops.payroll_run_api import router as _payroll_run_router  # noqa: E402
router.include_router(_payroll_run_router)
