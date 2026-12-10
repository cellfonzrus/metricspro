"""Two-stage weekly payroll-hours approval + disbursement routing (migration 431).

OWNER DIRECTIVE 2026-08-10, verbatim: "dm needs to approve the hours for the employees who have
worked and then the hr approves it to send to accounting or the related parties to pay it."

THE CHAIN
    computed hours  ->  DM reviews (may CORRECT, then approves)  ->  HR approves  ->  dispatch to
    whoever actually pays that employee (accounting / their stores' DM / a third-party disburser).

OWNER RULINGS taken before building — they are the reason the shapes below look the way they do:
  • The DM may correct hours inline. Every correction writes before/after/who/REASON to
    storeops.payroll_change_log (migration 414's existing trail, the same one shift edits and
    manual-hours use) so a payroll number can never move without a name and a reason attached.
  • A row missing either approval is WARNED and held out of dispatch by default, but an admin may
    override with a recorded reason — nobody misses a paycheque because a DM was on holiday.
  • The payer is a STORE default with a per-employee override, so a normal week only touches
    exceptions.

MONEY POSTURE. This module computes NO pay. It reads the hours GET /storeops/payroll already
produces, records a review decision beside them, and emails a statement to a human. The only number
it can change is `hours_approved`, which is (a) explicit, (b) reason-gated and (c) fully logged.

MULTI-TENANCY. org_id is a query param on every read AND write (AGENT_CONTRACT rule one) and every
statement filters on it. Reads are additionally span-scoped: a DM sees their own stores, an admin
sees everything.

IN-PROCESS CALL SAFETY. `_hours_for_period` calls GET /storeops/payroll's handler as a plain
function and passes `authorization=` EXPLICITLY. Omitting it would bind FastAPI's `Header(default="")`
sentinel object instead of a string — the exact class of bug that made the HR Documents board answer
"401: not authenticated" on 2026-08-10 (fix ec75567) and that broke POST /notify/send on 2026-07-17.
Never call a route handler in-process without passing its header params as real strings.
"""
from datetime import date, datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Header, HTTPException

from app.core.database import get_supabase
from app.core.schemas import LaxModel
from app.modules.storeops import pay_visibility as _payvis
from app.modules.storeops import work_week as _ww   # the ONE home for "which seven days" (§STOREOPS-17)
# the ONE home for "who is being paid in this period, and why not the rest" (§STOREOPS-18). Both the
# email to the payer and the board's downloadable document dereference it, so they cannot describe
# two different populations.
from app.modules.storeops import payroll_dispatch_set as _dset
from app.modules.core import tenant_identity  # one home for the tenant's name (§POS-02)

router = APIRouter()

ORG_ID = "00000000-0000-0000-0000-000000000001"


class PayrollDecideIn(LaxModel):
    stage: Any = None
    period_start: Any = None
    period_end: Any = None
    rows: Any = None


class SetPayerIn(LaxModel):
    period_start: Any = None
    period_end: Any = None
    employee_ids: Any = None
    payer_id: Any = None


class PayrollOverrideIn(LaxModel):
    period_start: Any = None
    period_end: Any = None
    employee_ids: Any = None
    clear: Any = None
    reason: Any = None


class CreatePayerIn(LaxModel):
    name: Any = None
    kind: Any = None
    email: Any = None
    phone: Any = None
    dm_employee_id: Any = None
    note: Any = None
    is_default: Any = None


class UpdatePayerIn(LaxModel):
    name: Any = None
    email: Any = None
    phone: Any = None
    dm_employee_id: Any = None
    note: Any = None
    kind: Any = None
    is_active: Any = None
    is_default: Any = None


class SetStorePayersIn(LaxModel):
    stores: Any = None


class PayrollDispatchIn(LaxModel):
    period_start: Any = None
    period_end: Any = None
    employee_ids: Any = None
    dry_run: Any = None


class PayrollDispatchSetIn(LaxModel):
    """Who is being paid, asked WITHOUT sending anything (the board's export reads this).

    `employee_ids` is the SELECTION — the rows ticked on the board. `visible_ids` is what the view
    was narrowed to by a chip. `store_code` / `market` / `person` are the standard filter bar's own
    parameters, passed through so the set is taken over exactly the rows the screen is showing.
    """
    period_start: Any = None
    period_end: Any = None
    employee_ids: Any = None
    visible_ids: Any = None
    store_code: Any = None
    market: Any = None
    person: Any = None

_STAGES = ("dm", "hr")
# `save` (owner report 2026-10-26: *"there is a lag in saving and updating the hours ... i had to
# enter hours for simarjyot 3 times"*) RECORDS a correction and touches NEITHER approval stage. It is
# an ACTION on the existing decide path, deliberately not a sibling endpoint: the reason gate, the
# negative-hours guard, the change-log write and the org scoping are the same rules, and a second
# write path for the same field is the duplicate defect the index rules forbid. Before it existed the
# ONLY way to persist a typed figure was to approve in the same click, so a reviewer who corrected
# hours and then did anything else lost the number with no error — measured on E043 / 2026-10-05..18,
# where three typed attempts produced exactly ONE storeops.payroll_change_log row.
_ACTIONS = ("approve", "send_back", "reset", "save")
#: Actions that move an approval stage. `save` is absent, which is the whole point of it.
_STATUS_ACTIONS = {"approve": "approved", "send_back": "sent_back", "reset": "pending"}


def sb():
    return get_supabase().schema("storeops")


def _now():
    return datetime.now(timezone.utc).isoformat()


def _d(v):
    """Parse an ISO date, or None."""
    try:
        return date.fromisoformat(str(v)[:10])
    except Exception:
        return None


def _num(v):
    if v is None or v == "":
        return None
    try:
        return round(float(v), 2)
    except Exception:
        return None


# ── period resolution ─────────────────────────────────────────────────────────────────────────────
# OWNER 2026-08-11: "for payroll hour approval the system should show the default dates as per the
# payroll cycle set up in the system which should also tally with the schedule set up — for ref we are
# running 07/23-08/05 payable on 08/14."
#
# TWO defects sat between this board and that sentence, and they compounded:
#
#   ① THE WEEKDAY CONVENTION WAS INVERTED HERE, AND ONLY HERE. `storeops.tenants.work_week_start_dow`
#      is 0=MONDAY across the product — `core.router.pay_period_for` indexes `ref.weekday()` with it
#      directly, `storeops/router.py::_work_week_bounds` does `dow % 7`, and the schedule grid states
#      it outright ("0=Mon..6=Sun; e.g. Luxelink=3/Thursday"). This module alone converted it as if
#      0=Sunday, shifting every default back one day: Luxelink's dow=3 read as WEDNESDAY, so the board
#      opened on a Wed–Tue window while the schedule ran Thu–Wed. That is precisely the "doesn't tally
#      with the schedule" symptom. All three tenants' `biweekly_anchor` dates independently confirm
#      0=Monday (Cellfonz dow=0/anchor Mon 2026-06-29, Vzone dow=0/anchor Mon 2026-07-27, Luxelink
#      dow=3/anchor Thu 2026-07-02).
#
#   ② THE BOARD DEFAULTED TO A WEEK, NEVER A PAY PERIOD. `pay_period_type` was not read at all, so a
#      BIWEEKLY tenant was asked to approve 7 of its 14 payable days — half a pay period, which is
#      exactly as un-approvable as half a week. The period now comes from the tenant's own cycle.
#
# The canonical period math is core.router.pay_period_for and is IMPORTED, never reimplemented — the
# same read-only dependency payroll_salary.py already takes. A second copy of this arithmetic is how
# two payroll surfaces come to disagree about which fortnight is being paid.
def _week_start_dow(org_id, *, store_code=None, market=None):
    """The work-week start as a Python weekday (0=Mon .. 6=Sun), from the ONE home.

    `work_week_start_dow` is ALREADY 0=Monday (see ① above) and is never converted here.

    ①① AND THE ANSWER IS NO LONGER THE TENANT'S ALONE (owner 2026-11-26, index §STOREOPS-17).
    A tenant whose markets run different weeks — Luxelink: Chicago Thu–Wed, NY Mon–Sun — could not
    say so, because the column holds one value per tenant. `storeops/work_week` resolves MARKET, then
    tenant, then the house Monday, and is the only module that reads either store. Pass `store_code`
    or `market` to get that store's week; with neither, this answers for the tenant as before, so
    every existing caller keeps its meaning.
    """
    return _ww.start_dow_for(org_id, store_code=store_code, market=market)["dow"]


def _pay_settings(org_id):
    """The tenant's pay-cycle settings, normalized by core (`_pp_settings`), or None if unreadable.
    Returning None lets every caller fall back to the plain-week behaviour rather than 500."""
    try:
        from app.modules.core.router import _pp_settings
        rows = (sb().table("tenants").select(
            "work_week_start_dow,pay_period_type,payday_dow,payday_weeks_after,biweekly_anchor")
            .eq("org_id", org_id).limit(1).execute().data) or []
        return _pp_settings(rows[0]) if rows else None
    except Exception:
        return None


def previous_week(org_id, ref=None):
    """The last COMPLETE work week before `ref` (default: today). Returns (start_date, end_date).

    Kept as the weekly primitive and as the fallback when the pay-cycle settings can't be read.
    `previous_pay_period` is what the board and the notice actually use."""
    ref = ref or date.today()
    wsd = _week_start_dow(org_id)
    # Start of the week `ref` falls in, then step back one full week.
    this_start = ref - timedelta(days=(ref.weekday() - wsd) % 7)
    start = this_start - timedelta(days=7)
    return start, start + timedelta(days=6)


def previous_pay_period(org_id, ref=None):
    """The last COMPLETE PAY PERIOD before `ref` (default: today), per the tenant's configured cycle.
    Returns (start_date, end_date, payday_date_or_None).

    This is the period a DM can actually approve: the one that has FINISHED. The in-progress period is
    never the default — half a fortnight of hours is not approvable, which is the same reason
    `previous_week` never returned the current week.

    Luxelink, asked on 2026-08-11 (cycle: biweekly, Thursday start, anchor 2026-07-09, payday Friday
    +2): the current period is 08/06–08/19, so this returns **07/23 – 08/05, payable 08/14** — the
    owner's stated reference, to the day.

    Degrades to `previous_week` (+ no payday) whenever the settings are unreadable or the tenant is
    weekly-with-no-config, so this can never leave the board with no period at all."""
    ref = ref or date.today()
    s = _pay_settings(org_id)
    if not s:
        a, b = previous_week(org_id, ref)
        return a, b, None
    try:
        from app.modules.core.router import pay_period_for
        cur = pay_period_for(s, ref)
        # One day before the current period starts is, by construction, inside the previous one.
        prev = pay_period_for(s, date.fromisoformat(cur["start"]) - timedelta(days=1))
        return (date.fromisoformat(prev["start"]), date.fromisoformat(prev["end"]),
                date.fromisoformat(prev["payday"]) if prev.get("payday") else None)
    except Exception:
        a, b = previous_week(org_id, ref)
        return a, b, None


DOW_NAMES = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def _cycle_meta(org_id, s, e):
    """What CYCLE the shown period belongs to: {pay_period_type, week_starts_on, payday, matches_cycle}.

    `payday` is filled ONLY when the shown range IS one of the tenant's configured periods. A
    hand-picked range gets `matches_cycle: false` and NO payday — inventing a pay date for an
    arbitrary window is exactly the kind of confident-but-wrong number this board must not show.
    Returns None when the cycle can't be read, and the UI simply omits the line."""
    cfg = _pay_settings(org_id)
    if not cfg:
        return None
    out = {"pay_period_type": cfg.get("pay_period_type") or "weekly",
           "week_starts_on": DOW_NAMES[int(cfg.get("work_week_start_dow") or 0) % 7],
           "payday": None, "matches_cycle": False}
    try:
        from app.modules.core.router import pay_period_for
        p = pay_period_for(cfg, s)
        if p.get("start") == s.isoformat() and p.get("end") == e.isoformat():
            out["matches_cycle"] = True
            out["payday"] = p.get("payday")
    except Exception:
        pass
    return out


def _resolve_period(org_id, start, end):
    """(start, end) from explicit params, else the last complete PAY PERIOD (not merely a week)."""
    s, e = _d(start), _d(end)
    if s and e:
        if e < s:
            raise HTTPException(400, "end is before start")
        return s, e
    a, b, _payday = previous_pay_period(org_id)
    return a, b


# ── payer resolution ──────────────────────────────────────────────────────────────────────────────
def _payers(org_id):
    try:
        return (sb().table("payroll_payer").select("*").eq("org_id", org_id)
                .order("name").execute().data) or []
    except Exception:
        return []      # migration 431 not applied yet — the endpoint says so rather than 500ing


def _store_payer_map(org_id):
    try:
        rows = (sb().table("payroll_store_payer").select("store_code,payer_id")
                .eq("org_id", org_id).execute().data) or []
    except Exception:
        return {}
    return {r["store_code"]: r["payer_id"] for r in rows if r.get("store_code")}


def _resolve_payer(row_payer_id, store_code, store_map, payers_by_id, default_payer):
    """Effective payer for one employee-period: explicit override -> their store's default -> the
    org default. Resolved at READ time so a config change is picked up without rewriting history."""
    for pid in (row_payer_id, store_map.get(store_code or "")):
        if pid and pid in payers_by_id:
            return payers_by_id[pid], ("employee" if pid == row_payer_id else "store")
    return (default_payer, "org-default") if default_payer else (None, None)


def _is_admin(authorization, org_id, who=None):
    """Thin alias — the algorithm moved VERBATIM to pay_visibility.is_full_admin (mig 434 refactor)
    so the new tenant-configurable pay gate and this board resolve admins identically."""
    return _payvis.is_full_admin(authorization, org_id, who)


# ── pay-rate visibility (OWNER 2026-08-11) ────────────────────────────────────────────────────────
# "DM / market manager should be able to see the payroll hours and deducted hours but not the actual
# payscale for any employee."
#
# A DM approves HOURS — worked, lunch, adjustment, payable. None of that requires knowing what anyone
# earns per hour, and the board was handing over `pay_rate` and `pay_effective` for every employee in
# their span. The gate is applied SERVER-SIDE, on the payload, before it leaves the endpoint: hiding
# the columns in the UI alone would still ship the rates to the browser and straight into the Excel /
# PDF export (RULE FOUR — "a gated money column never leaks through an export").
#
# MIG-434 REFACTOR: the mechanism now lives in pay_visibility.py, which also serves the general
# payroll/workforce money surfaces under the tenant-configurable 'manager_up' allow-list (market
# manager and above see pay). THIS board deliberately keeps its ORIGINAL, STRICTER deny-list —
# market managers are hidden here too, because approving hours never requires a pay scale — by
# passing PAY_RATE_HIDDEN_ROLES below. Behavior is byte-identical to pre-434; only the code moved.
#
# The role list is a seeded DEFAULT VALUE, not a branch — the same convention as
# plan_pay_gate.DEFAULT_EXCLUSIONS. It lives in ONE place so a tenant that names its roles differently
# is a one-line change here rather than a hunt through the module.
PAY_RATE_HIDDEN_ROLES = set(_payvis.APPROVALS_PAY_HIDDEN_ROLES)


def _can_see_pay_rates(authorization, org_id, who=None):
    """May this caller see per-employee pay RATES and dollar amounts on the approvals board?
    Thin alias over pay_visibility.can_see_pay_deny_list (moved verbatim, mig 434 refactor) —
    admin/full-scope/super-admin always may; PAY_RATE_HIDDEN_ROLES may not; anyone else unchanged
    (HR, accountant, company keep the money view). FAIL-CLOSED on an unresolvable caller."""
    return _payvis.can_see_pay_deny_list(authorization, org_id, PAY_RATE_HIDDEN_ROLES, who)


# The row keys that carry an employee's pay scale, and the totals key derived from them. Kept as this
# board's OWN narrow tuples (not pay_visibility.PAY_FIELDS) so the approvals payload stays
# byte-identical for every caller class it already served.
PAY_FIELDS = ("pay_rate", "pay_effective")
PAY_TOTALS_FIELDS = ("payable_pay",)


def _strip_pay(rows, totals):
    """Remove every pay-scale figure from an outgoing payload. Returns (rows, totals) with the keys
    DELETED rather than zeroed — a 0.00 rate reads as "this person earns nothing", which is a
    different and worse lie than "you cannot see this". Delegates to pay_visibility.strip_pay with
    this board's own narrow field tuples (mig 434 refactor — same behavior, one implementation)."""
    return _payvis.strip_pay(rows, totals, fields=PAY_FIELDS, totals_fields=PAY_TOTALS_FIELDS)


def _payer_recipient(org_id, payer, store_code):
    """(email, label) for a resolved payer. A 'dm' payer with no pinned employee resolves the DM of
    the row's OWN store — that is what "send it to the dm for those stores" means."""
    if not payer:
        return None, None
    kind = payer.get("kind")
    if kind == "dm":
        pinned = (payer.get("dm_employee_id") or "").strip()
        if pinned:
            try:
                emp = (sb().table("employees").select("name,email").eq("org_id", org_id)
                       .eq("employee_id", pinned).limit(1).execute().data) or []
                if emp and emp[0].get("email"):
                    return emp[0]["email"], f"{payer.get('name')} · {emp[0].get('name') or pinned}"
            except Exception:
                pass
            return None, payer.get("name")
        from app.modules.storeops.router import _dm_for_store
        _eid, email, name = _dm_for_store(org_id, store_code)
        return email, (f"{payer.get('name')} · {name}" if name else payer.get("name"))
    return (payer.get("email") or None), payer.get("name")


# ── the review list ───────────────────────────────────────────────────────────────────────────────
def _hours_for_period(org_id, start, end, authorization):
    """Rows from GET /storeops/payroll for the period — already span-scoped to the caller.

    `authorization` is passed EXPLICITLY and must be a real string (see the module docstring)."""
    from app.modules.storeops.router import get_payroll
    rows = get_payroll(month=None, start=start.isoformat(), end=end.isoformat(),
                       authorization=(authorization or ""), org_id=org_id, response=None)
    return rows or []


def _active_in_span(org_id, authorization):
    """Every ACTIVE employee the caller may see, span-scoped exactly as /storeops/employees is.

    Scoping is not optional here. `_hours_for_period` returns rows already narrowed to the caller's
    span; appending an unscoped roster on top would show a DM every employee in the tenant — a
    cross-span leak introduced by a feature meant to add rows. The SAME `scope_keyset` / `in_keyset`
    pair the roster endpoint uses is applied, so a DM's board grows only by their own people."""
    try:
        from app.modules.storeops.router import scope_keyset, in_keyset
        rows = (sb().table("employees")
                .select("employee_id,name,home_store,pay_rate,is_active")
                .eq("org_id", org_id).eq("is_active", True).order("name").execute().data) or []
        ks = scope_keyset(authorization or "", org_id)
        if ks is not None:
            rows = [e for e in rows if in_keyset(ks, e.get("home_store"))]
        return [r for r in rows if r.get("employee_id")]
    except Exception:
        return []          # never let the roster read break the board


def _sales_name_resolver(org_id):
    """(resolve, canon) — turn a raw POS salesperson string into a canonical employee-name key.

    TWO HOPS, and both are needed:
      1. commcalc.name_map + commcalc.rep_aliases (via commcalc.router._rep_canon_map) — the tenant's
         OWN merge table, which is where a real misspelling is resolved. It is keyed on the raw string
         UPPER-cased, exactly as the commission side keys it.
      2. commission_engine._canon_person — the format hop, 'Last, First' -> 'first last'.

    Hop 1 alone is not enough (it only knows strings a human has merged); hop 2 alone is not enough
    (it is deliberately not fuzzy, so 'Lopez, Zuleicka' never reaches employee 'Zuliecka Lopez').
    MEASURED 2026-08-11: with hop 1 missing, 18 of 48 Luxelink salespersons resolved to nobody, and
    all 12 alias rows pointed at a canonical that was not an employee at all.
    """
    try:
        from app.modules.commcalc.commission_engine import _canon_person as _canon
    except Exception:
        def _canon(s):
            return " ".join(("" if s is None else str(s)).lower().split())
    cmap = {}
    try:
        from app.modules.commcalc.router import _rep_canon_map
        cmap = _rep_canon_map(sb(), org_id) or {}
    except Exception:
        cmap = {}

    def resolve(raw):
        s = ("" if raw is None else str(raw)).strip()
        if not s:
            return ""
        return _canon(cmap.get(s.upper(), s))
    return resolve, _canon


def _worked_days_from_sales(org_id, start, end):
    """{canonical employee name -> sorted worked dates} from the POS. Best-effort.

    WHY THIS IS ON THE PAYROLL BOARD AT ALL (owner 2026-08-11, from a real case): four active
    Luxelink employees rang 27 days of sales inside 2026-07-23..08-05 while holding zero punches and
    zero shifts. Listing them with 0.00 hours and nothing else would tell the DM "this person did not
    work" — the opposite of the truth. The sale lines are independent proof they were on the floor, so
    a zero-hours row can say WHICH days need correcting instead of just sitting at zero.

    Name vocabulary: raw_sales is 'Last, First', storeops is 'First Last' — matched through
    commission_engine._canon_person, the canonicalizer that already exists for this, never a second
    local one. A name that still does not match (a real misspelling) simply yields no days rather than
    being fuzzily attached to the wrong person."""
    resolve, _canon = _sales_name_resolver(org_id)
    out = {}
    try:
        rows = (sb().schema("commcalc").table("raw_sales").select("salesperson,trans_date")
                .eq("org_id", org_id)
                .gte("trans_date", start.isoformat()).lte("trans_date", end.isoformat())
                .limit(200000).execute().data) or []
    except Exception:
        return {}
    for r in rows:
        who = resolve(r.get("salesperson"))
        d = str(r.get("trans_date") or "")[:10]
        if who and d:
            out.setdefault(who, set()).add(d)
    return {k: sorted(v) for k, v in out.items()}


def _manual_hours_uncounted(org_id, start, end):
    """{employee_id: {"hours": <signed total>, "days": [{work_date, hours, reason}, ...]}} for the
    period, from `storeops.manual_hours`.

    WHY THIS IS ON THE BOARD AT ALL, and why it changes NO figure.
    `GET /storeops/payroll` deliberately does not read `storeops.manual_hours` on any path — the
    router says so in its own comment (~:2051) and `payroll_hours_drilldown` reports it as live defect
    1. So a correction a manager typed on the Time Clock screen never reaches `hours_source`, and a
    reviewer standing on THIS board could not see that it existed.

    MEASURED, production, read-only, 2026-10-26: E043 / 2026-10-05..18 carries SIX `manual_hours`
    rows totalling **-16.00 h**, every one of them reasoned "wrong clock out", filed 2026-10-19 by
    the district manager — against 102.84 h of clock the board was showing as the only truth. With
    the correction invisible, the reviewer hand-rebuilt it as a -10.97 adjustment: 5.03 h adrift of a
    figure the system already held.

    So it is REPORTED, never folded. Folding it would change a pay figure, which is the owner's call
    and not a side effect of a display fix (house rule: a defect found in live data is reported, and
    the router's own comment forbids the fold in those words). Every key this adds is additive and
    `counted: false` by name — the same `counted` vocabulary the payroll drill-down already uses for
    exactly these rows."""
    try:
        rows = (sb().table("manual_hours")
                .select("employee_id,work_date,hours,reason")
                .eq("org_id", org_id)
                .gte("work_date", start.isoformat()).lte("work_date", end.isoformat())
                .limit(20000).execute().data) or []
    except Exception:
        return {}          # table absent (mig 045 not applied) -> the board simply says nothing
    out: dict = {}
    for r in rows:
        eid = r.get("employee_id")
        if not eid:
            continue
        hrs = _num(r.get("hours")) or 0.0
        slot = out.setdefault(eid, {"hours": 0.0, "days": []})
        slot["hours"] = round(slot["hours"] + hrs, 2)
        slot["days"].append({"work_date": str(r.get("work_date") or "")[:10],
                             "hours": round(hrs, 2), "reason": r.get("reason") or ""})
    for slot in out.values():
        slot["days"].sort(key=lambda d: d["work_date"])
    return out


def _existing(org_id, start, end):
    try:
        rows = (sb().table("payroll_approval").select("*").eq("org_id", org_id)
                .eq("period_start", start.isoformat()).eq("period_end", end.isoformat())
                .execute().data) or []
    except Exception:
        return None        # migration 431 not applied
    return {r["employee_id"]: r for r in rows}


@router.get("/payroll/approvals")
def list_approvals(start: str = "", end: str = "", store_code: str = "", market: str = "",
                   employee_id: str = "", status: str = "",
                   authorization: str = Header(default=""), org_id: str = ORG_ID):
    """The review board: everyone who WORKED in the period, their hours, both approval stages, and who
    is set to pay them.

    Filters mirror the standard bar (RULE FIVE): store_code / market / employee_id are comma-separated
    multi-selects; `status` is one of pending_dm | pending_hr | approved | sent_back | held.
    Span-scoped — a DM sees their stores, an admin sees all."""
    s, e = _resolve_period(org_id, start, end)
    hours = _hours_for_period(org_id, s, e, authorization)

    # OWNER 2026-08-11: "we need to add all to the payroll report even as they are active employees in
    # hours correction." An employee with no punch and no shift never reached this board, so there was
    # no row on which to correct their hours — the four Luxelink employees who worked 27 days between
    # them (proven by their own sale lines) were simply absent, and absence reads as "did not work".
    # Every ACTIVE employee in the caller's span now gets a row; those with no clock record come in at
    # 0.00 hours, flagged, carrying the days the POS says they worked so the correction is informed
    # rather than invented. This ADDS rows only — no existing row's hours change.
    present = {h.get("employee_id") for h in hours if h.get("employee_id")}
    roster = _active_in_span(org_id, authorization)
    missing = [emp for emp in roster if emp.get("employee_id") not in present]
    # LAZY, and that is the save lag (owner report 2026-10-26). `_worked_days_from_sales` scans up to
    # 200,000 `commcalc.raw_sales` rows, and its ONLY consumer is the evidence list on a row the clock
    # holds nothing for. It used to run on every single GET — including the reload after every save,
    # so one correction paid for two full scans that answered a question nobody had asked. Skipped
    # outright when every employee in span already has a clock record; the rows it produces are
    # byte-identical when it does run.
    _sales_days = _worked_days_from_sales(org_id, s, e) if missing else {}
    try:
        from app.modules.commcalc.commission_engine import _canon_person as _canon
    except Exception:
        _canon = None   # employee names are already 'First Last'; only the POS side needs the merge
    for emp in missing:
        eid = emp.get("employee_id")
        worked = _sales_days.get(_canon(emp.get("name")), []) if _canon else []
        hours.append({
            "employee_id": eid, "name": emp.get("name"), "store": emp.get("home_store") or "",
            "pay_rate": float(emp.get("pay_rate") or 0),
            "scheduled_hours": 0, "actual_hours": 0, "shifts": 0,
            # Distinguishes "the clock has nothing for this person" from a genuine zero — the board
            # must never present the two as the same fact.
            "no_clock_record": True,
            "worked_days_evidence": worked,
        })

    saved = _existing(org_id, s, e)
    if saved is None:
        return {"ready": False, "period_start": s.isoformat(), "period_end": e.isoformat(),
                "rows": [], "payers": [],
                "note": "Run migration 431 to activate payroll approvals."}

    payers = _payers(org_id)
    by_id = {p["id"]: p for p in payers}
    default_payer = next((p for p in payers if p.get("is_default")), None)
    store_map = _store_payer_map(org_id)

    want_stores = {x.strip() for x in store_code.split(",") if x.strip()}
    want_markets = {x.strip().lower() for x in market.split(",") if x.strip()}
    # THE PERSON FILTER TAKES AN ID **OR** A NAME (owner report 2026-10-26: *"i selected mohammed sami
    # but nothing showed up"*).
    #
    # THE CLASS, not the instance: `GET /core/filter-options` keys its `reps` options by NAME — the
    # roster is folded into a {name: email} map there, so the picker's option id IS the person's
    # spelling. Every other board sends that value to a name-matching parameter (`reps` / `rep` /
    # `employees`); this one alone sent it as `employee_id`, which is compared against 'E043'. So the
    # filter could not match ANYBODY, ever — not a wrong answer, a guaranteed empty one.
    #
    # Fixed by resolving the token through `core.person_identity.folded_token_key` — THE one home for
    # "is this the same human" (§owner report 2026-10-14), order-free and accent-folded, so
    # 'Sami, Mohammed' and 'MOHAMMED SAMI' are the same person. An id still matches as an id first, so
    # an existing caller passing 'E043' is byte-identical. A token that resolves to neither is kept as
    # an id, which still filters everyone out — an unknown person is an empty board, not every board.
    want_emp_tokens = {x.strip() for x in employee_id.split(",") if x.strip()}
    want_emps = set(want_emp_tokens)
    if want_emp_tokens:
        try:
            from app.modules.core.person_identity import folded_token_key as _pkey
        except Exception:
            _pkey = None
        if _pkey is not None:
            by_person = {}
            for h in hours:
                k = _pkey(h.get("name"))
                if k:
                    by_person.setdefault(k, set()).add(h.get("employee_id"))
            for tok in want_emp_tokens:
                want_emps |= by_person.get(_pkey(tok), set())

    # market lookup, only when a market filter is actually in play — THE canonical union map
    # (core.scope.market_by_code: storeops.stores ∪ store_mapping ∪ store_aliases; 2026-09-03
    # "1115 Liberty Ave"/LI class fix — was storeops.stores-only, so a market spelled only in
    # store_mapping filtered every hours row out).
    market_of = {}
    if want_markets:
        try:
            from app.core import scope as _cscope
            market_of = {code: (mk or "").lower()
                         for code, mk in _cscope.market_by_code(sb(), org_id).items()}
        except Exception:
            market_of = {}

    # Corrections a manager already typed that this board's figure does NOT contain. Read once for
    # the period, never folded into a number — see the helper's own docstring.
    uncounted = _manual_hours_uncounted(org_id, s, e)

    out = []
    for h in hours:
        eid = h.get("employee_id")
        if not eid:
            continue
        st = h.get("store") or ""
        if want_stores and st not in want_stores:
            continue
        if want_markets and market_of.get(str(st).strip().upper(), "") not in want_markets:
            continue
        if want_emps and eid not in want_emps:
            continue

        row = saved.get(eid) or {}
        # ⚠️ `actual_hours` arrives ALREADY NET of the lunch deduction (router.py subtracts it and
        # reports what it took in `lunch_deduction_hours`). Treating it as gross and subtracting
        # lunch again here would short every shift by the deduction — 30 minutes a day on luxelink.
        src = _num(h.get("actual_hours"))
        lunch = _num(h.get("lunch_deduction_hours")) or 0.0
        worked_gross = round((src or 0.0) + lunch, 2)
        adj = _num(row.get("adjustment_hours")) or 0.0
        payable = round((src or 0.0) + adj, 2)      # ≡ worked_gross − lunch + adj, without the double count
        approved = _num(row.get("hours_approved"))
        # The DM approves the PAYABLE figure; an explicit hours_approved override still wins over it.
        effective = approved if approved is not None else payable
        payer, payer_from = _resolve_payer(row.get("payer_id"), st, store_map, by_id, default_payer)
        rate = _num(h.get("pay_rate")) or 0.0
        dm_s = row.get("dm_status") or "pending"
        hr_s = row.get("hr_status") or "pending"
        blocked = not (dm_s == "approved" and hr_s == "approved")
        overridden = bool(row.get("override_by"))

        out.append({
            "employee_id": eid, "name": h.get("name"), "store": st,
            # An active employee the clock holds NOTHING for. Not the same as a real 0.00, and the
            # evidence list says which days the POS proves they worked (empty = none found, which is
            # not the same as "did not work" either — see clockin_evidence).
            "no_clock_record": bool(h.get("no_clock_record")),
            "worked_days_evidence": h.get("worked_days_evidence") or [],
            "scheduled_hours": _num(h.get("scheduled_hours")),
            "hours_source": src, "hours_approved": approved, "hours_effective": effective,
            "hours_corrected": approved is not None and src is not None and approved != src,
            # The four columns the owner asked for, in the order they read on the board.
            "hours_worked": worked_gross,          # gross, before the lunch deduction
            "lunch_hours": round(lunch, 2),        # what the previous screen already took out
            "adjustment_hours": round(adj, 2),
            "adjustment_reason": row.get("adjustment_reason"),
            "hours_payable": payable,              # worked − lunch + adjustment = what gets approved
            # A CORRECTION THIS FIGURE DOES NOT CONTAIN. `counted: false` by name, so no reader can
            # mistake it for part of `hours_payable` — it is shown so the reviewer stops rebuilding by
            # hand a correction the system already holds. Moves no money (see _manual_hours_uncounted).
            "manual_hours_uncounted": (uncounted.get(eid) or {}).get("hours") or 0.0,
            "manual_hours_days": (uncounted.get(eid) or {}).get("days") or [],
            "manual_hours_counted": False,
            # A punch or lunch-config edit AFTER sign-off would otherwise restate an approved week
            # in silence; report the drift instead of hiding it.
            "worked_at_approval": _num(row.get("worked_at_approval")),
            "lunch_at_approval": _num(row.get("lunch_at_approval")),
            "hours_drifted": bool(
                row.get("worked_at_approval") is not None
                and abs((_num(row.get("worked_at_approval")) or 0.0) - worked_gross) > 0.001),
            "pay_rate": rate,
            "pay_effective": round((effective or 0) * rate, 2),
            "dm_status": dm_s, "dm_by": row.get("dm_by"), "dm_at": row.get("dm_at"), "dm_note": row.get("dm_note"),
            "hr_status": hr_s, "hr_by": row.get("hr_by"), "hr_at": row.get("hr_at"), "hr_note": row.get("hr_note"),
            "payer_id": row.get("payer_id"), "payer_name": (payer or {}).get("name"),
            "payer_kind": (payer or {}).get("kind"), "payer_from": payer_from,
            "override_by": row.get("override_by"), "override_reason": row.get("override_reason"),
            "dispatch_status": row.get("dispatch_status") or "none",
            "dispatched_at": row.get("dispatched_at"), "dispatch_to": row.get("dispatch_to"),
            # `held` is the loud warning: not fully approved AND not overridden => will not be sent.
            "held": blocked and not overridden,
            "payable": (not blocked) or overridden,
        })

    if status:
        keep = {
            "pending_dm": lambda r: r["dm_status"] == "pending",
            "pending_hr": lambda r: r["dm_status"] == "approved" and r["hr_status"] == "pending",
            "approved": lambda r: r["dm_status"] == "approved" and r["hr_status"] == "approved",
            "sent_back": lambda r: "sent_back" in (r["dm_status"], r["hr_status"]),
            "held": lambda r: r["held"],
        }.get(status)
        if keep:
            out = [r for r in out if keep(r)]

    out.sort(key=lambda r: (r.get("store") or "", r.get("name") or ""))
    totals = {
        "employees": len(out),
        "hours": round(sum(r["hours_effective"] or 0 for r in out), 2),
        "lunch_hours": round(sum(r["lunch_hours"] or 0 for r in out), 2),
        "adjustment_hours": round(sum(r["adjustment_hours"] or 0 for r in out), 2),
        # Reported beside the figure it is NOT part of, never added to it.
        "manual_hours_uncounted": round(sum(r["manual_hours_uncounted"] or 0 for r in out), 2),
        "pay": round(sum(r["pay_effective"] or 0 for r in out), 2),
        "pending_dm": sum(1 for r in out if r["dm_status"] == "pending"),
        "pending_hr": sum(1 for r in out if r["dm_status"] == "approved" and r["hr_status"] == "pending"),
        "held": sum(1 for r in out if r["held"]),
        "payable_pay": round(sum(r["pay_effective"] or 0 for r in out if r["payable"]), 2),
    }
    # Pay-scale gate (owner 2026-08-11) — applied to the PAYLOAD, so the export can't carry what the
    # screen hides. `can_see_pay_rates` tells the UI to drop the columns instead of rendering blanks.
    can_see_pay = _can_see_pay_rates(authorization, org_id)
    if not can_see_pay:
        out, totals = _strip_pay(out, totals)

    return {"ready": True, "period_start": s.isoformat(), "period_end": e.isoformat(),
            "rows": out, "totals": totals, "can_see_pay_rates": can_see_pay,
            # The cycle this period belongs to, so the board can SAY "payable on ..." instead of
            # showing two bare dates the DM has to reconcile against the schedule in their head.
            "cycle": _cycle_meta(org_id, s, e),
            "payers": [{"id": p["id"], "name": p["name"], "kind": p["kind"],
                        "email": p.get("email"), "is_default": p.get("is_default")}
                       for p in payers if p.get("is_active") is not False]}


def _intimate_payroll_decision(org_id, s, e, eid, name, store, rid, stage, action):
    """Intimation-only bridge to the unified approvals inbox for the two-stage payroll-hours board.

    payroll_hours is NOT a single binary approve/deny: it runs DM stage -> HR stage with per-employee
    corrections, adjustments, and send-back/reset — a multi-actor, multi-state, batch workflow. It
    therefore has NO acting on_decide on the engine (the adapter blocks any inbox decision); the decision
    stays on THIS board and we only MIRROR its state into the unified inbox:
        DM approve  -> open the HR-release request (pending, one per employee-period)
        HR approve  -> sync the request to approved
        HR send_back-> sync the request to denied
    Best-effort; never raises (an approvals miss must never affect a real payroll decision)."""
    if not rid:
        return
    try:
        from app.modules.approvals import engine as _approvals
        period = f"{s.isoformat()} – {e.isoformat()}"
        if stage == "dm" and action == "approve":
            _approvals.create_request(
                org_id, type="payroll_hours", source_table="payroll_approval", source_id=rid,
                title=f"Payroll hours — {name or eid} ({period}): awaiting HR",
                summary="DM-approved; HR to release these hours for payment.",
                store_code=store, assignee_kind="role", priority="normal", notify=False)
        elif stage == "hr" and action == "approve":
            _approvals.sync_source_decision(org_id, type="payroll_hours",
                                            source_table="payroll_approval", source_id=rid,
                                            decision="approve")
        elif stage == "hr" and action == "send_back":
            _approvals.sync_source_decision(org_id, type="payroll_hours",
                                            source_table="payroll_approval", source_id=rid,
                                            decision="deny")
    except Exception:
        pass


# ── decisions ─────────────────────────────────────────────────────────────────────────────────────
def _base_row(org_id, s, e, eid, store, src):
    return {"org_id": org_id, "period_start": s.isoformat(), "period_end": e.isoformat(),
            "employee_id": eid, "store_code": store, "hours_source": src, "updated_at": _now()}


@router.post("/payroll/approvals/decide")
def decide(body: PayrollDecideIn, authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Record DM or HR decisions for one or more employees.

    Body: {stage:'dm'|'hr', period_start, period_end, rows:[{employee_id, action:'approve'|
    'send_back'|'reset', hours_approved?, reason?, note?}]}

    A `hours_approved` that differs from the computed value is a CORRECTION: it requires a reason and
    is written to storeops.payroll_change_log. HR cannot approve a row the DM has not approved — the
    chain is the point of the feature, so it is enforced server-side, not just hidden in the UI.
    Management-gated (the same tier as every other hours-affecting write)."""
    from app.modules.storeops.router import _require_manager, _log_payroll_change

    stage = (body.stage or "").strip().lower()
    if stage not in _STAGES:
        raise HTTPException(400, "stage must be 'dm' or 'hr'")
    rows = body.rows or []
    if not isinstance(rows, list) or not rows:
        raise HTTPException(400, "rows[] required")

    who = _require_manager(authorization, org_id) or {}
    actor = (who.get("email") or "").strip() or "unknown"
    s, e = _resolve_period(org_id, body.period_start, body.period_end)

    hours = {h.get("employee_id"): h for h in _hours_for_period(org_id, s, e, authorization)}
    saved = _existing(org_id, s, e)
    if saved is None:
        raise HTTPException(400, "payroll approvals not installed — run migration 431")

    applied, errors = [], []
    for r in rows:
        eid = str(r.get("employee_id") or "").strip()
        action = (r.get("action") or "approve").strip().lower()
        if not eid:
            errors.append({"employee_id": None, "error": "employee_id required"})
            continue
        if action not in _ACTIONS:
            errors.append({"employee_id": eid, "error": f"unknown action '{action}'"})
            continue
        h = hours.get(eid)
        if not h:
            errors.append({"employee_id": eid, "error": "did not work in this period (or outside your span)"})
            continue

        cur = saved.get(eid) or {}
        # A `save` is a CORRECTION, not a sign-off, so it is only ever made at the correcting stage.
        if action == "save" and stage != "dm":
            errors.append({"employee_id": eid,
                           "error": "hours are corrected at the DM stage — 'save' is not an HR action"})
            continue
        if stage == "hr" and action == "approve" and (cur.get("dm_status") != "approved"):
            errors.append({"employee_id": eid,
                           "error": "the DM has not approved these hours yet — HR is the second gate"})
            continue

        src = _num(h.get("actual_hours"))
        lunch = _num(h.get("lunch_deduction_hours")) or 0.0
        worked_gross = round((src or 0.0) + lunch, 2)
        row = _base_row(org_id, s, e, eid, h.get("store"), src)

        # ── adjustment (DM only) ──────────────────────────────────────────────────────────────────
        # Same gate as a correction: it moves a payroll number, so it needs a name and a reason.
        # Carried forward when this call doesn't mention it, so an HR approval cannot quietly drop
        # the DM's adjustment back to zero.
        adj = _num(cur.get("adjustment_hours")) or 0.0
        if stage == "dm" and "adjustment_hours" in r:
            new_adj = _num(r.get("adjustment_hours"))
            if new_adj is None:
                new_adj = 0.0
            a_reason = (r.get("adjustment_reason") or r.get("reason") or "").strip()
            if new_adj != adj and not a_reason:
                errors.append({"employee_id": eid,
                               "error": "an hours adjustment needs a reason — it moves a payroll number"})
                continue
            if (src or 0.0) + new_adj < 0:
                errors.append({"employee_id": eid,
                               "error": "that adjustment would make payable hours negative"})
                continue
            if new_adj != adj:
                _log_payroll_change(
                    org_id, field="adjustment_hours", entry_point="payroll_approval",
                    employee_id=eid, employee_name=h.get("name"), store_code=h.get("store"),
                    work_date=e, before=adj, after=new_adj,
                    source_table="payroll_approval", source_id=cur.get("id"),
                    who=who, reason=a_reason)
            adj = new_adj
            row["adjustment_reason"] = a_reason or cur.get("adjustment_reason")
        row["adjustment_hours"] = adj

        # ── correction (DM only) ──────────────────────────────────────────────────────────────────
        # An EXPLICIT empty value CLEARS the correction back to the computed figure. Before this the
        # empty string was indistinguishable from "this call does not mention hours", so a reviewer
        # who typed the wrong number could never take it back from this screen — only type over it,
        # which is half of "i had to enter hours 3 times". The clear is reason-gated and logged
        # exactly like the correction it removes; a payroll number may not move anonymously in
        # either direction.
        if (stage == "dm" and "hours_approved" in r and r.get("hours_approved") in ("", None)
                and cur.get("hours_approved") is not None):
            reason = (r.get("reason") or "").strip()
            if not reason:
                errors.append({"employee_id": eid,
                               "error": "clearing the corrected hours needs a reason — it moves a payroll number"})
                continue
            was = _num(cur.get("hours_approved"))
            row["hours_approved"] = None
            _log_payroll_change(
                org_id, field="approved_hours", entry_point="payroll_approval",
                employee_id=eid, employee_name=h.get("name"), store_code=h.get("store"),
                work_date=e, before=was, after=src,
                source_table="payroll_approval", source_id=cur.get("id"),
                who=who, reason=reason)
        elif stage == "dm" and "hours_approved" in r and r.get("hours_approved") not in ("", None):
            new_hours = _num(r.get("hours_approved"))
            if new_hours is None or new_hours < 0:
                errors.append({"employee_id": eid, "error": "hours_approved must be a number >= 0"})
                continue
            reason = (r.get("reason") or "").strip()
            if new_hours != src and not reason:
                errors.append({"employee_id": eid,
                               "error": "changing the hours needs a reason — it moves a payroll number"})
                continue
            row["hours_approved"] = new_hours
            if new_hours != src:
                _log_payroll_change(
                    org_id, field="approved_hours", entry_point="payroll_approval",
                    employee_id=eid, employee_name=h.get("name"), store_code=h.get("store"),
                    work_date=e, before=src, after=new_hours,
                    source_table="payroll_approval", source_id=cur.get("id"),
                    who=who, reason=reason)

        # Freeze the figures behind a DM sign-off. Punches and lunch config both change after the
        # fact; without this an approved week silently restates itself and nobody can tell what the
        # DM actually approved. Cleared on reset so a re-approval snapshots afresh.
        if stage == "dm" and action != "save":
            if action == "approve":
                row["worked_at_approval"] = worked_gross
                row["lunch_at_approval"] = round(lunch, 2)
            elif action == "reset":
                row["worked_at_approval"] = None
                row["lunch_at_approval"] = None

        # `save` records the figure and leaves BOTH stages exactly as they were — an approval is a
        # separate, deliberate click, and a correction typed into an already-approved row must not
        # quietly re-sign it in the corrector's name.
        stamp = _STATUS_ACTIONS.get(action)
        if stamp is not None:
            row[f"{stage}_status"] = stamp
            row[f"{stage}_by"] = actor if action != "reset" else None
            row[f"{stage}_at"] = _now() if action != "reset" else None
        if r.get("note"):
            row[f"{stage}_note"] = str(r["note"])[:500]

        # A DM un-approving or bouncing a row invalidates any HR approval sitting on top of it —
        # otherwise HR's sign-off would survive the removal of the thing it was signing off on.
        if stage == "dm" and action in ("send_back", "reset") and (cur.get("hr_status") == "approved"):
            row.update({"hr_status": "pending", "hr_by": None, "hr_at": None,
                        "hr_note": "reset — the DM withdrew their approval"})

        try:
            res = sb().table("payroll_approval").upsert(
                row, on_conflict="org_id,period_start,period_end,employee_id").execute()
        except Exception as ex:
            errors.append({"employee_id": eid, "error": str(ex)[:200]})
            continue
        applied.append({"employee_id": eid, "stage": stage, "action": action,
                        "status": stamp or (cur.get(f"{stage}_status") or "pending"),
                        "hours_effective": round((row.get("hours_approved")
                                                  if "hours_approved" in row and row["hours_approved"] is not None
                                                  else (src or 0.0) + adj), 2)})
        # Intimation-only mirror into the unified inbox (never affects this decision — see the helper).
        _intimate_payroll_decision(org_id, s, e, eid, h.get("name"), h.get("store"),
                                   ((res.data or [{}])[0].get("id") if res else None) or cur.get("id"),
                                   stage, action)

    return {"period_start": s.isoformat(), "period_end": e.isoformat(),
            "applied": len(applied), "results": applied, "errors": errors}


@router.post("/payroll/approvals/payer")
def set_payer(body: SetPayerIn, authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Route employees to a payer for THIS period. Body: {period_start, period_end, employee_ids[],
    payer_id | null}. null clears the override so the row falls back to its store's default."""
    from app.modules.storeops.router import _require_manager
    _require_manager(authorization, org_id)
    ids = [str(i).strip() for i in (body.employee_ids or []) if str(i).strip()]
    if not ids:
        raise HTTPException(400, "employee_ids[] required")
    payer_id = body.payer_id or None
    if payer_id and not any(p["id"] == payer_id for p in _payers(org_id)):
        raise HTTPException(400, "unknown payer for this company")
    s, e = _resolve_period(org_id, body.period_start, body.period_end)
    hours = {h.get("employee_id"): h for h in _hours_for_period(org_id, s, e, authorization)}
    n = 0
    for eid in ids:
        h = hours.get(eid)
        if not h:
            continue
        row = _base_row(org_id, s, e, eid, h.get("store"), _num(h.get("actual_hours")))
        row["payer_id"] = payer_id
        sb().table("payroll_approval").upsert(
            row, on_conflict="org_id,period_start,period_end,employee_id").execute()
        n += 1
    return {"updated": n, "payer_id": payer_id}


@router.post("/payroll/approvals/override")
def override(body: PayrollOverrideIn, authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Admin escape hatch: include an employee in the payout despite a missing approval.

    Body: {period_start, period_end, employee_ids[], reason}. The reason is REQUIRED and recorded
    against the admin — this is the documented key to the gate, not a way around it. Pass
    {clear:true} to withdraw an override."""
    from app.modules.storeops.router import _require_manager, _log_payroll_change
    who = _require_manager(authorization, org_id) or {}
    # _require_manager admits every manager tier and returns no super_admin flag, so the admin test is
    # resolved through core (super_admin -> full-scope role -> the 'admin' role), the SAME precedence
    # every other admin-only control in the product uses. Checking `who["super_admin"]` here would
    # have been a silent always-false: that key is not in _require_manager's payload.
    if not _is_admin(authorization, org_id, who):
        raise HTTPException(403, "only an admin can pay hours that were never approved")
    ids = [str(i).strip() for i in (body.employee_ids or []) if str(i).strip()]
    if not ids:
        raise HTTPException(400, "employee_ids[] required")
    clear = bool(body.clear)
    reason = (body.reason or "").strip()
    if not clear and not reason:
        raise HTTPException(400, "a reason is required to pay unapproved hours")
    s, e = _resolve_period(org_id, body.period_start, body.period_end)
    hours = {h.get("employee_id"): h for h in _hours_for_period(org_id, s, e, authorization)}
    actor = (who.get("email") or "").strip() or "unknown"
    n = 0
    for eid in ids:
        h = hours.get(eid)
        if not h:
            continue
        row = _base_row(org_id, s, e, eid, h.get("store"), _num(h.get("actual_hours")))
        row.update({"override_by": None if clear else actor,
                    "override_at": None if clear else _now(),
                    "override_reason": None if clear else reason})
        sb().table("payroll_approval").upsert(
            row, on_conflict="org_id,period_start,period_end,employee_id").execute()
        _log_payroll_change(org_id, field=("approval_override_cleared" if clear else "approval_override"),
                            entry_point="payroll_approval", employee_id=eid,
                            employee_name=h.get("name"), store_code=h.get("store"), work_date=e,
                            before=None, after=("cleared" if clear else "included without approval"),
                            source_table="payroll_approval", who=who, reason=reason or None)
        n += 1
    return {"updated": n, "cleared": clear}


# ── payer registry (RULE TWO: config, not code · RULE THREE: the UI picks from this) ──────────────
@router.get("/payroll/payers")
def list_payers(authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Who can be paid BY. Plus the per-store default map, so one call fills the whole config screen."""
    try:
        rows = (sb().table("payroll_payer").select("*").eq("org_id", org_id).order("name")
                .execute().data)
    except Exception:
        return {"ready": False, "payers": [], "stores": {},
                "note": "Run migration 431 to activate payroll approvals."}
    return {"ready": True, "payers": rows or [], "stores": _store_payer_map(org_id)}


@router.post("/payroll/payers")
def create_payer(body: CreatePayerIn, authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Add a payer. Body: {name, kind:'accounting'|'dm'|'third_party', email?, phone?,
    dm_employee_id?, note?, is_default?}.

    An 'accounting' or 'third_party' payer needs an email — it is the address the payout statement is
    sent to, and a payer that cannot be reached is not a payer. A 'dm' payer may omit it: the DM of
    each row's own store is resolved at send time."""
    from app.modules.storeops.router import _require_manager
    who = _require_manager(authorization, org_id) or {}
    if not _is_admin(authorization, org_id, who):
        raise HTTPException(403, "only an admin can change who payroll is paid by")
    name = (body.name or "").strip()
    kind = (body.kind or "").strip().lower()
    if not name:
        raise HTTPException(400, "name required")
    if kind not in ("accounting", "dm", "third_party"):
        raise HTTPException(400, "kind must be accounting, dm or third_party")
    email = (body.email or "").strip().lower() or None
    if kind in ("accounting", "third_party") and not email:
        raise HTTPException(400, f"a '{kind}' payer needs an email — that is where the payout statement goes")
    row = {"org_id": org_id, "name": name, "kind": kind, "email": email,
           "phone": (body.phone or "").strip() or None,
           "dm_employee_id": (body.dm_employee_id or "").strip() or None,
           "note": (body.note or "").strip() or None,
           "created_by": (who.get("email") or "")[:200] or None}
    if body.is_default:
        _clear_default(org_id)
        row["is_default"] = True
    try:
        return (sb().table("payroll_payer").insert(row).execute().data or [{}])[0]
    except Exception as e:
        raise HTTPException(400, f"could not save that payer: {str(e)[:200]}")


def _clear_default(org_id):
    """Only one default per org (a partial unique index enforces it) — clear the incumbent first."""
    try:
        sb().table("payroll_payer").update({"is_default": False}) \
            .eq("org_id", org_id).eq("is_default", True).execute()
    except Exception:
        pass


@router.patch("/payroll/payers/{payer_id}")
def update_payer(payer_id: str, body: UpdatePayerIn, authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Edit a payer. Only the fields present are touched. Setting is_default demotes the incumbent."""
    from app.modules.storeops.router import _require_manager
    who = _require_manager(authorization, org_id) or {}
    if not _is_admin(authorization, org_id, who):
        raise HTTPException(403, "only an admin can change who payroll is paid by")
    patch = {}
    for k in ("name", "email", "phone", "dm_employee_id", "note"):
        if k in body.model_fields_set:
            patch[k] = (str(getattr(body, k)).strip() or None)
    if "kind" in body.model_fields_set:
        if body.kind not in ("accounting", "dm", "third_party"):
            raise HTTPException(400, "kind must be accounting, dm or third_party")
        patch["kind"] = body.kind
    if "is_active" in body.model_fields_set:
        patch["is_active"] = bool(body.is_active)
    if body.is_default:
        _clear_default(org_id)
        patch["is_default"] = True
    elif "is_default" in body.model_fields_set:
        patch["is_default"] = False
    if not patch:
        raise HTTPException(400, "nothing to update")
    res = (sb().table("payroll_payer").update(patch)
           .eq("org_id", org_id).eq("id", payer_id).execute().data) or []
    if not res:
        raise HTTPException(404, "payer not found for this company")
    return res[0]


@router.delete("/payroll/payers/{payer_id}")
def delete_payer(payer_id: str, authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Remove a payer. Stores routed to it fall back to the org default (the FK cascades the store
    map); approval rows keep their history and resolve to the default on the next read."""
    from app.modules.storeops.router import _require_manager
    who = _require_manager(authorization, org_id) or {}
    if not _is_admin(authorization, org_id, who):
        raise HTTPException(403, "only an admin can change who payroll is paid by")
    sb().table("payroll_payer").delete().eq("org_id", org_id).eq("id", payer_id).execute()
    return {"deleted": payer_id}


@router.put("/payroll/store-payers")
def set_store_payers(body: SetStorePayersIn, authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Set the DEFAULT payer for one or more stores. Body: {stores:{store_code: payer_id|null}}.
    null removes the mapping so the store falls back to the org default."""
    from app.modules.storeops.router import _require_manager
    who = _require_manager(authorization, org_id) or {}
    if not _is_admin(authorization, org_id, who):
        raise HTTPException(403, "only an admin can change who payroll is paid by")
    stores = body.stores
    if not isinstance(stores, dict) or not stores:
        raise HTTPException(400, "stores{} required")
    valid = {p["id"] for p in _payers(org_id)}
    actor = (who.get("email") or "")[:200] or None
    n = 0
    for code, pid in stores.items():
        code = str(code).strip()
        if not code:
            continue
        if pid:
            if pid not in valid:
                raise HTTPException(400, f"unknown payer for store {code}")
            sb().table("payroll_store_payer").upsert(
                {"org_id": org_id, "store_code": code, "payer_id": pid,
                 "updated_at": _now(), "updated_by": actor},
                on_conflict="org_id,store_code").execute()
        else:
            sb().table("payroll_store_payer").delete() \
                .eq("org_id", org_id).eq("store_code", code).execute()
        n += 1
    return {"updated": n}


# ── dispatch: hand each payer their own list ──────────────────────────────────────────────────────
def _routing_for(org_id, rows):
    """`{employee_id: {"email", "label", "why"}}` — where each row's payroll would actually be sent.

    Payer resolution is I/O; deciding who is being paid is not. So the I/O happens HERE and the
    DECISION happens in `payroll_dispatch_set.build`, which is pure and provable without a database.
    A row that resolves to nobody carries the reason in `why` rather than being left out — a tenant
    with no default payer (measured: one live tenant has two payers and neither is the default) must
    be TOLD, never answered with a quiet zero.
    """
    payers = _payers(org_id)
    payers_by_id = {p["id"]: p for p in payers}
    store_map = _store_payer_map(org_id)
    default_payer = next((p for p in payers if p.get("is_default")), None)
    memo: dict = {}
    out: dict = {}
    for r in rows:
        eid = str(r.get("employee_id") or "").strip()
        if not eid:
            continue
        store = r.get("store") or ""
        key = (r.get("payer_id") or "", store)
        if key not in memo:
            payer, _from = _resolve_payer(r.get("payer_id"), store, store_map,
                                          payers_by_id, default_payer)
            email, label = _payer_recipient(org_id, payer, store)
            why = None
            if not email:
                why = ("no payer is configured for this store, and this company has no default payer"
                       " — set one under “Who pays”" if not payer
                       else f"{label or payer.get('name')} has no email address"
                            " (or no district manager resolves for this store)")
            memo[key] = {"email": email, "label": label, "why": why}
        out[eid] = memo[key]
    return out


def _dispatch_set(org_id, s, e, authorization, selection, visible=None,
                  store_code="", market="", person=""):
    """THE one answer, for every caller: the board's rows for the period, partitioned.

    `selection` is passed through verbatim — this helper never invents one. Returns
    `(listing, set)`; `listing` is None when hours approval is not installed for the tenant.
    """
    listing = list_approvals(start=s.isoformat(), end=e.isoformat(), store_code=store_code or "",
                             market=market or "", employee_id=person or "",
                             authorization=authorization, org_id=org_id)
    if not listing.get("ready"):
        return listing, None
    rows = listing.get("rows") or []
    return listing, _dset.build(rows, selection=selection, visible=visible,
                                routing=_routing_for(org_id, rows))


@router.post("/payroll/approvals/dispatch-set")
def dispatch_set(body: PayrollDispatchSetIn, authorization: str = Header(default=""), org_id: str = ORG_ID):
    """Who would be paid for this period, and why not the rest — sending NOTHING and writing nothing.

    This is what the board's PDF / Excel / Print / email-a-report bar exports, so the downloadable
    document and the statement the payer receives are the same population from the same source
    (§STOREOPS-18). It is readable by any manager who may see the board — the export is not an admin
    action — and the rows come back through `list_approvals`, so org scoping, span scoping and the
    pay-visibility gate all apply exactly as they do on screen.
    """
    from app.modules.storeops.router import _require_manager
    _require_manager(authorization, org_id)
    s, e = _resolve_period(org_id, body.period_start, body.period_end)
    listing, dset = _dispatch_set(
        org_id, s, e, authorization,
        selection=body.employee_ids, visible=body.visible_ids,
        store_code=str(body.store_code or ""), market=str(body.market or ""),
        person=str(body.person or ""))
    if dset is None:
        return {"ready": False, "period_start": s.isoformat(), "period_end": e.isoformat(),
                "note": listing.get("note") or "payroll approvals not installed",
                "included": [], "excluded": [], "included_empty": True,
                "summary": "Hours approval is not switched on for this company."}
    return {"ready": True, "period_start": s.isoformat(), "period_end": e.isoformat(),
            "can_see_pay_rates": listing.get("can_see_pay_rates"), **dset}


@router.post("/payroll/approvals/preview")
def preview(body: PayrollDispatchSetIn, authorization: str = Header(default=""), org_id: str = ORG_ID):
    """READ THE DOCUMENT BEFORE IT IS SENT — every statement that pressing Send would post, in full,
    sending nothing and writing nothing (§STOREOPS-18.6, owner report 2026-12-10).

    Returns one entry per payer with the recipient, the subject and the FULL body, produced by
    `statement_for` — the same call `dispatch` makes — so this is not a rendering OF the email, it is
    the email. `employee_ids` is the ticked selection and is passed through verbatim, so the preview
    answers for the rows on screen rather than for some other population.

    GATED AS THE SEND IS, deliberately: the document carries every person's hours and pay, so the
    authority to read it is the authority to post it. A manager who may see the board but not the
    money gets the export (`/dispatch-set`), whose rows the pay gate has already stripped.
    """
    from app.modules.storeops.router import _require_manager
    who = _require_manager(authorization, org_id) or {}
    if not _is_admin(authorization, org_id, who):
        raise HTTPException(403, "only an admin or HR lead can read the payroll statements")
    s, e = _resolve_period(org_id, body.period_start, body.period_end)
    listing, dset = _dispatch_set(
        org_id, s, e, authorization,
        selection=body.employee_ids, visible=body.visible_ids,
        store_code=str(body.store_code or ""), market=str(body.market or ""),
        person=str(body.person or ""))
    base = {"period_start": s.isoformat(), "period_end": e.isoformat()}
    if dset is None:
        return {**base, "ready": False, "documents": [], "nothing_to_send": True,
                "note": listing.get("note") or "payroll approvals not installed",
                "summary": "Hours approval is not switched on for this company.",
                "excluded": [], "excluded_counts": {}}
    try:
        tname = tenant_identity.display_name(sb(), org_id) or ""
    except Exception:
        tname = ""
    # A DOCUMENT FOR NOBODY IS NOT RENDERED EMPTY — the reason IS the answer, and the screen shows
    # the summary instead of an empty table somebody could mistake for a finished statement.
    docs = [statement_for(tname, g, s.isoformat(), e.isoformat(), population_note=dset["summary"])
            for g in dset["groups"]]
    return {**base, "ready": True, "documents": docs,
            "nothing_to_send": dset["included_empty"],
            "selection_mode": dset["selection_mode"],
            "included_count": dset["included_count"],
            "summary": dset["summary"],
            "excluded": dset["excluded"], "excluded_counts": dset["excluded_counts"],
            "can_see_pay_rates": listing.get("can_see_pay_rates")}


def _statement_html(tenant_name, payer_label, s, e, rows, total_hours, total_pay,
                    population_note="", show_pay=True):
    """The payout statement one payer receives. Deliberately plain: a table someone can act on, with
    every corrected or overridden line called out rather than quietly blended in.

    NOT A PUBLIC DOOR. Reach it through `statement_for`, which is the one producer of the finished
    message and the only thing both the send and the preview may call (§STOREOPS-18.6). Rendering
    from anywhere else is how the document a person READ stops being the document that was SENT.

    `population_note` is `payroll_dispatch_set.summary` — the SAME sentence the board's downloadable
    document carries, so the payroll company can see that this list is the whole approved population
    or read why it is not (§STOREOPS-18). A statement that does not say what it covers invites the
    reader to assume it covers everybody.

    `show_pay` false DROPS the money column outright rather than printing it as 0.00: a figure the
    pay gate withheld is ABSENT, and a $0.00 payroll statement is a worse lie than a shorter table
    (the same reason `_strip_pay` deletes those keys instead of zeroing them)."""
    tr = []
    for r in rows:
        flags = []
        if r.get("hours_corrected"):
            flags.append(f"corrected from {r.get('hours_source')}")
        if r.get("override_reason"):
            flags.append(f"PAID WITHOUT FULL APPROVAL — {r['override_reason']}")
        note = (f"<div style='font-size:11px;color:#b45309'>{' · '.join(flags)}</div>" if flags else "")
        pay_cell = (f"<td style='padding:6px 10px;border-bottom:1px solid #e5e7eb;text-align:right'>"
                    f"${r.get('pay_effective') or 0:,.2f}</td>") if show_pay else ""
        tr.append(
            f"<tr><td style='padding:6px 10px;border-bottom:1px solid #e5e7eb'>{r.get('name') or r['employee_id']}"
            f"{note}</td>"
            f"<td style='padding:6px 10px;border-bottom:1px solid #e5e7eb'>{r.get('store') or ''}</td>"
            f"<td style='padding:6px 10px;border-bottom:1px solid #e5e7eb;text-align:right'>{r.get('hours_effective') or 0}</td>"
            f"{pay_cell}</tr>")
    # NEVER "Week of" (owner-visible defect, 2026-12-10): two live tenants are BIWEEKLY, so the
    # heading called a fortnight a week while the subject line beside it said "pay period". "Pay
    # period" is true of every cycle this platform supports — weekly, biweekly, semi-monthly — so it
    # is the one wording that cannot be wrong, and it now matches the subject word for word.
    # THE DOCUMENT DECLARES ITS OWN CANVAS. The text colour is dark, so an email client (or the
    # board's preview frame) that supplies a dark background would render this unreadable. A
    # statement must not depend on where it is opened: it states both halves of its own contrast.
    return f"""
<div style="font-family:system-ui,-apple-system,sans-serif;color:#0f172a;background:#ffffff;padding:4px">
  <h2 style="margin:0 0 4px;font-size:18px">Payroll to disburse — {tenant_name}</h2>
  <div style="color:#475569;font-size:13px;margin-bottom:14px">
    Pay period <b>{s}</b> to <b>{e}</b> · for <b>{payer_label}</b><br>
    Hours below were approved by the district manager and then by HR.
    {f"<br>{population_note}" if population_note else ""}
  </div>
  <table style="border-collapse:collapse;font-size:13px;min-width:520px">
    <thead><tr style="background:#f1f5f9">
      <th style="padding:6px 10px;text-align:left">Employee</th>
      <th style="padding:6px 10px;text-align:left">Store</th>
      <th style="padding:6px 10px;text-align:right">Hours</th>
      {'<th style="padding:6px 10px;text-align:right">Pay</th>' if show_pay else ''}
    </tr></thead>
    <tbody>{''.join(tr)}</tbody>
    <tfoot><tr style="font-weight:700">
      <td style="padding:8px 10px" colspan="2">{len(rows)} employee(s)</td>
      <td style="padding:8px 10px;text-align:right">{total_hours}</td>
      {f'<td style="padding:8px 10px;text-align:right">${total_pay:,.2f}</td>' if show_pay else ''}
    </tr></tfoot>
  </table>
</div>"""


#: The subject line of the statement. ONE home, because the subject and the heading are two halves of
#: the same claim about what period was paid, and they drifted once already.
def statement_subject(tenant_name, s, e):
    return f"Payroll to disburse — {tenant_name} — pay period {s} to {e}"


def statement_for(tenant_name, group, s, e, population_note=""):
    """THE ONE PRODUCER of the finished statement for one payer: recipient, subject and body together.

    OWNER REPORT 2026-12-10, verbatim: *"i shoudl eb able to see teh content of what is being snt
    nefore sending"*.

    THE CLASS, not the instance: **the only way to find out what the document said was to send it.**
    "Preview send" described the SEND — recipient, head count, total — while the DOCUMENT existed
    only inside the send loop, rendered one line below the `await send_email(...)` that posted it. So
    the one artefact a person is accountable for was the one thing no surface could show, and
    inspecting it meant producing the side effect.

    A second template for the preview would GUARANTEE drift — the thing read and the thing sent
    would be two renderings of one intent, and the house has paid for that shape repeatedly. So
    there is one producer, it returns the WHOLE message, and both `dispatch` (which posts it) and
    `preview` (which does not) dereference it. What a person reads is byte-for-byte what is sent, by
    construction rather than by diligence.

    `group` is one entry of `payroll_dispatch_set.build(...)["groups"]` — already the resolved
    recipient and that recipient's OWN rows, so this function chooses no population and can leak
    none. A group whose `pay` is None is a caller the pay gate withheld money from; the money column
    is then DROPPED, never rendered as 0.00.
    """
    pay = group.get("pay")
    show_pay = pay is not None
    return {
        "to": group["to"],
        "label": group.get("label") or group["to"],
        "subject": statement_subject(tenant_name, s, e),
        "html": _statement_html(tenant_name, group.get("label") or group["to"], s, e,
                                group["rows"], group["hours"], pay if show_pay else 0.0,
                                population_note=population_note, show_pay=show_pay),
        "employees": group.get("employees", len(group["rows"])),
        "hours": group["hours"],
        "pay": pay,
    }


@router.post("/payroll/approvals/dispatch")
async def dispatch(body: PayrollDispatchIn, authorization: str = Header(default=""), org_id: str = ORG_ID):
    """HR's final action: send each payer the employees THEY pay.

    Body: {period_start, period_end, employee_ids?[] (default: every payable row), dry_run?}.
    Only rows that are DM-approved AND HR-approved — or explicitly overridden — are ever sent; a held
    row is reported back, never quietly included. Grouped by payer so each party gets one statement.
    """
    from app.modules.storeops.router import _require_manager
    who = _require_manager(authorization, org_id) or {}
    if not _is_admin(authorization, org_id, who):
        raise HTTPException(403, "only an admin or HR lead can send payroll to the payers")
    s, e = _resolve_period(org_id, body.period_start, body.period_end)
    # THE SELECTION IS PASSED THROUGH, NEVER RE-DERIVED (owner report 2026-12-09). This endpoint used
    # to answer "who is being paid" from the approval state alone while the board's export answered
    # it from every row of the period, and the screen sent no selection at all — three answers to one
    # question. There is now one: payroll_dispatch_set.build (§STOREOPS-18).
    listing, dset = _dispatch_set(org_id, s, e, authorization, selection=body.employee_ids)
    if dset is None:
        raise HTTPException(400, listing.get("note") or "payroll approvals not installed")
    groups = dset["groups"]
    # Kept under their original names so an older client still reads them, but DERIVED from the one
    # answer rather than computed a second time.
    held = [x for x in dset["excluded"] if x["reason"] == _dset.NOT_PAYABLE]
    unroutable = [x for x in dset["excluded"] if x["reason"] == _dset.UNROUTABLE]
    not_selected = [x for x in dset["excluded"] if x["reason"] == _dset.NOT_SELECTED]

    try:
        tname = tenant_identity.display_name(sb(), org_id) or "your company"
    except Exception:
        tname = "your company"

    # A SEND THAT CANNOT HAPPEN SAYS SO, IN WORDS, BEFORE IT PRETENDS TO. The screen used to render
    # "Sent 0 employee(s) to 0 payer(s)" over this exact state, which is how a tenant whose rows were
    # all unapproved believed its payroll had gone to the payroll company for weeks.
    common = {"period_start": s.isoformat(), "period_end": e.isoformat(),
              "selection_mode": dset["selection_mode"], "included_count": dset["included_count"],
              "included_empty": dset["included_empty"], "summary": dset["summary"],
              "excluded": dset["excluded"], "excluded_counts": dset["excluded_counts"],
              "held": held, "unroutable": unroutable, "not_selected": not_selected}

    if body.dry_run:
        return {**common, "dry_run": True,
                "would_send": [{"to": g["to"], "label": g["label"], "employees": g["employees"],
                                "pay": g["pay"]} for g in groups]}

    if dset["included_empty"]:
        # Not an exception: the caller asked a legitimate question and this is the honest answer to
        # it, with every reason attached. A 400 here would lose the reasons behind a red banner.
        return {**common, "sent": [], "failed": [], "nothing_sent": True}

    from app.modules.notify.channels.email_resend import send_email, is_configured
    if not is_configured():
        raise HTTPException(400, "Email sending isn't set up yet — cannot send statements. Contact support to switch it on.")

    sent, failed = [], []
    for g in groups:
        # THE SAME PRODUCER THE PREVIEW READS (§STOREOPS-18.6). This loop renders nothing of its own,
        # so the document the person approved on screen and the document that leaves here cannot be
        # two different things.
        msg = statement_for(tname, g, s.isoformat(), e.isoformat(),
                            population_note=dset["summary"])
        email = msg["to"]
        tp = msg["pay"] if msg["pay"] is not None else 0.0
        try:
            await send_email(email, msg["subject"], msg["html"],
                             org_id=org_id, purpose="payroll_disbursement")
            stamp = {"dispatch_status": "sent", "dispatched_at": _now(),
                     "dispatch_to": email, "dispatch_error": None}
            sent.append({"to": email, "employees": len(g["rows"]), "pay": tp})
        except Exception as ex:
            stamp = {"dispatch_status": "failed", "dispatched_at": _now(),
                     "dispatch_to": email, "dispatch_error": str(ex)[:300]}
            failed.append({"to": email, "error": str(ex)[:200]})
        for r in g["rows"]:
            try:
                sb().table("payroll_approval").upsert(
                    {**_base_row(org_id, s, e, r["employee_id"], r.get("store"), r.get("hours_source")),
                     **stamp}, on_conflict="org_id,period_start,period_end,employee_id").execute()
            except Exception:
                pass
    return {**common, "sent": sent, "failed": failed, "nothing_sent": False}


# ── Monday morning: tell each DM their week is waiting ────────────────────────────────────────────
@router.post("/payroll/approvals/run-weekly-notice")
async def run_weekly_notice(x_notify_secret: str = Header(default=""), eval_date: str = ""):
    """pg_cron entrypoint — schedule WEEKLY on Monday morning (same NOTIFY_RUN_SECRET guard as the
    notify / closing / asset / hr-letters sweeps).

    For every tenant, resolves LAST week's hours, groups the not-yet-approved employees by the DM of
    their store, and emails each DM only their own list. A DM with nothing pending is not emailed —
    a weekly "you have 0 things to do" trains people to ignore the alert.

    Idempotent: it sends a reminder, it writes no decision, so a retry is harmless."""
    from app.core.config import settings
    from app.core.run_secret import verify_notify_secret
    if not verify_notify_secret(x_notify_secret):
        raise HTTPException(403, "forbidden")
    from app.modules.notify.channels.email_resend import send_email, is_configured
    from app.modules.storeops.router import _dm_for_store

    try:
        tens = [{"org_id": o, "name": n} for o, n in tenant_identity.display_names(sb()).items()]
    except Exception as ex:
        return {"tenants_checked": 0, "results": [], "note": f"tenants unreadable: {str(ex)[:200]}"}

    ref = _d(eval_date) or date.today()
    results = []
    for t in tens:
        oid, tname = t.get("org_id"), (t.get("name") or "your company")
        # The notice must ask about the period that is actually PAYABLE. On a biweekly tenant a weekly
        # window is half a pay period, so the DM would be chased to approve something that never lines
        # up with a payday — the same mismatch the board had.
        s, e, _pd = previous_pay_period(oid, ref)
        try:
            # No caller: "" is a REAL empty string, deliberately — the org-wide path. Passing nothing
            # would bind the Header sentinel (see the module docstring).
            listing = list_approvals(start=s.isoformat(), end=e.isoformat(),
                                     authorization="", org_id=oid)
        except Exception as ex:
            results.append({"org_id": oid, "error": str(ex)[:200]})
            continue
        if not listing.get("ready"):
            results.append({"org_id": oid, "skipped": "hours approval is not switched on for this company"})
            continue
        pending = [r for r in listing["rows"] if r["dm_status"] == "pending"]
        if not pending:
            results.append({"org_id": oid, "pending": 0, "emailed": 0})
            continue

        by_dm = {}
        for r in pending:
            _eid, email, name = _dm_for_store(oid, r.get("store"))
            if not email:
                continue
            by_dm.setdefault(email, {"name": name, "rows": []})["rows"].append(r)

        emailed = 0
        if is_configured():
            for email, g in by_dm.items():
                hrs = round(sum(x["hours_effective"] or 0 for x in g["rows"]), 2)
                stores = sorted({x.get("store") or "—" for x in g["rows"]})
                html = f"""
<div style="font-family:system-ui,-apple-system,sans-serif;color:#0f172a">
  <h2 style="margin:0 0 4px;font-size:18px">Approve last week's hours</h2>
  <div style="color:#475569;font-size:13px;line-height:1.6">
    Good morning{(' ' + g['name']) if g.get('name') else ''} — the week of
    <b>{s.isoformat()}</b> to <b>{e.isoformat()}</b> has closed and
    <b>{len(g['rows'])} employee(s)</b> across {', '.join(stores)} are waiting on you
    ({hrs} hours in total).<br><br>
    Check the hours, correct anything that is wrong, and tick them approved. HR cannot send payroll
    on for payment until you do.
  </div>
  <p style="margin:18px 0">
    <a href="{settings.APP_PUBLIC_URL}/storeops/payroll/approvals?start={s.isoformat()}&end={e.isoformat()}"
       style="background:#1e3a5f;color:#fff;text-decoration:none;padding:10px 18px;border-radius:8px;
              font-weight:600;font-size:14px">Review last week's hours</a>
  </p>
</div>"""
                try:
                    await send_email(email, f"Approve last week's hours — {tname}", html,
                                     org_id=oid, purpose="payroll_hours_approval")
                    emailed += 1
                except Exception:
                    pass
        results.append({"org_id": oid, "period": f"{s.isoformat()}..{e.isoformat()}",
                        "pending": len(pending), "dms": len(by_dm), "emailed": emailed})
    return {"tenants_checked": len(tens), "results": results}
