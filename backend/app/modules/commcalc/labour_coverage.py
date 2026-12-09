"""LABOUR-COST COVERAGE — three states for a store's salary line, never a silent $0.00.

OWNER DIRECTIVE 2026-09-08: "pull the exact salaries paid as per the schedule and update the same in
the expenses as those are not getting updated for a lot of stores; if we have the actual hours then
the salary is based on actual hours, if not then the salary is based on scheduled hours FOR THAT
MONTH to go in the gross profit FOR THAT MONTH."

This module owns the READ side of that sentence: whether the salary a store shows in the GP report
and the P&L was MEASURED for the month on screen, and if so from what. It computes NO dollars — the
dollar derivations already exist and are deliberately NOT duplicated here:

  • `account/coa.wages_by_store` carries the Payroll Report's own per-store money — hourly and salaried
    × monthly equivalent. Since 2026-10-10 it asks `storeops/payroll_hours_basis.resolve_shift_row`
    (index §14y) what those hours are, and so does this module — ONE home, one answer. Before that
    both spelled `actual_hours or scheduled_hours` for themselves, so this report could label a
    store `actual` while the dollars beside it came off the schedule. This module still reports the
    BASIS and never re-derives the amount.
  • `commcalc/expenses_effective.effective_expense_rows` already owns the sticky carry-forward that
    decides WHICH month's rows a period displays. This module reads its `carried_from` answer.

WHY IT EXISTS (the defect class, measured on LUXELINK 854f6d7b-…-646f560d4f4c, 2026-09-08):

  1. SILENT ZERO. July 2026: three stores (`3352 26th`, `3735 26th`, `Chicago heights`) have NO
     'Employee Salaries' expense row at all, and their July shifts carry 0.0 hours on BOTH
     `actual_hours` and `scheduled_hours` (6 / 17 / 15 shifts, zero hours each). Their salary line
     therefore renders $0.00 — indistinguishable on screen from a store that genuinely paid nobody.
     It is not zero, it is UNKNOWN, and the fix for it is an upload, not a code change.
  2. ORG-WIDE SUPPRESSION. `coa.build_inputs` keeps ONE boolean (`has_payroll_gross`) for the whole
     org: the moment ANY store has an authoritative payroll figure, the hours estimate is suppressed
     for EVERY store — so a store with no entry books $0.00 rather than its own hours. Reported
     here per store; the booking behaviour itself is config-gated (`payroll_authority_grain`).
  3. MONTH GRAIN. A period with no `store_expenses` rows of its own carries the previous month's
     MANUAL rows verbatim. Live at the time of writing: September 2026 shows August's
     $295,610.15 — including $158,960.01 of salary — while September's own shifts derive
     $53,059.82. Those dollars belong to August. `carried_from` makes that visible on the report
     instead of leaving a stale figure looking like a measurement.
  4. DOUBLE BOOKING. August 2026 carries twenty $500.00 'Employee Commission' expense rows
     ($10,000.00) while `commcalc.rep_commissions` for the same month totals $11,118.78 and is
     ALREADY deducted separately — by the GP report as `rep_pay` and by the P&L as the `rep_comm`
     line. Same labour dollars, two routes. `commission_collisions` detects and REPORTS it.
     OWNER DECISION 2026-09-08 — "Rep commision should go in p&l" — settled which route is
     authoritative: `rep_commissions` → `rep_comm`, untouched. The EXPENSE-side row is the
     duplicate, and `suppression_plan` (below) is what stops it booking, on BOTH readers at once,
     gated on the org's `labour_commission_expense_names` config and NEVER dropping a cost that
     rep_commissions cannot replace.

SHAPE. Mirrors the house's existing silent-zero detector `exec_metric_defs.bucket_coverage`
(`{'scanned', 'gaps', …, 'note'}`) so the two banners read alike. Every function here is PURE: it
computes no dollar of its own and mutates nothing it is handed, and a caller that ignores the
result gets byte-identical numbers.

  • The COVERAGE half (`labour_coverage`, `commission_collisions` and their helpers) is also
    DISPLAY-ONLY: acting on it changes nothing.
  • The SUPPRESSION half (`suppression_plan` and the two reader helpers below) is NOT display-only.
    It is a routing DECISION its callers act on, so a configured org's `store_opex` / `exp_total`
    genuinely move. It still computes no dollar — it only says which existing rows stop booking.
    It is inert only when its caller hands it NO names. Since 2026-10-07 an org that has configured
    nothing resolves the HOUSE vocabulary (`labour_vocabulary.resolve`, §COMMCALC-71), so the
    suppression is ACTIVE on such an org, not inert — the opposite of what this file said until
    2026-12-09. Callers must take their names from that one home, never off the raw
    `account_config` column, which is what let the GP report and the P&L disagree for three months
    (§ACCOUNT-03.9, locked by `harness_labour_vocabulary.py` §H).

RULE TWO: no tenant, carrier or account name appears in this file. The payroll/commission expense
vocabularies are handed in by the caller from per-org config
(`commcalc.account_config.payroll_expense_names`, `.labour_commission_expense_names`).

Proof: backend/harness_labour_coverage.py (DB-free).
Registered in docs/SYSTEM_DATA_FLOW_INDEX.md §4.
"""
from datetime import date, timedelta

# THE ONE HOME for "which hours is this employee paid for, and on what basis" (index §14y).
from app.modules.storeops import payroll_hours_basis as _hours_basis

# The producer tokens that carry an EXACT gross payroll and therefore make a period authoritative.
# Kept in lockstep with `account/coa._WAGES_AUTHORITATIVE_KEYS` — 'additional_payroll' is an excess
# ON TOP of the clock-in gross and must never appear here (it would delete the wages line).
AUTHORITATIVE_SOURCE_KEYS = frozenset({"payroll_gross"})

# ── the three states, plus the two that say WHICH measurement ────────────────────────────────────
ENTERED = "entered"                    # measured: an authoritative payroll figure for THIS month
DERIVED_ACTUAL = "derived_actual"      # measured: no entry, but the month has actual clocked hours
DERIVED_SCHEDULED = "derived_scheduled"  # measured: no entry, no actual hours, scheduled hours exist
CARRIED = "carried"                    # NOT measured for this month — another month's dollars
NOT_MEASURED = "not_measured"          # NOT measured: no entry, and no hours on either column
NO_STAFF = "no_staff"                  # genuinely zero: the store is inactive and had no shifts

MEASURED_STATES = frozenset({ENTERED, DERIVED_ACTUAL, DERIVED_SCHEDULED})
UNMEASURED_STATES = frozenset({CARRIED, NOT_MEASURED})


def _norm(s):
    """The house store-key normalisation (`coa._norm_store`): strip, blank -> None. Deliberately
    CASE-SENSITIVE, because every existing store join in the finance path is."""
    return (str(s or "").strip()) or None


def _f(v):
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def _names(vocab):
    """PURE: a config name list -> lowercased set. None/empty -> empty set (nothing is configured,
    so nothing is claimed — the byte-identical default for every org)."""
    return {str(n).strip().lower() for n in (vocab or ()) if str(n or "").strip()}


def authoritative_codes(exp_rows, payroll_names):
    """PURE: the store_codes whose salary for this period is an AUTHORITATIVE entered figure.

    Mirrors `coa.build_inputs`'s ruling-K2 predicate EXACTLY, so the coverage banner can never
    disagree with the booking it describes:
      • a producer row whose `source_key` is in AUTHORITATIVE_SOURCE_KEYS (the exact gross), or
      • a MANUAL row (`source_key` NULL/blank) whose `expense_name` is in the org's configured
        `payroll_expense_names`, with a NON-ZERO amount — a $0.00 placeholder is not a measurement.
    A negative amount (a correction) still counts: money was keyed by hand either way.
    """
    want = _names(payroll_names)
    out = set()
    for r in (exp_rows or []):
        code = _norm(r.get("store_code"))
        if not code:
            continue
        sk = str(r.get("source_key") or "").strip()
        if sk in AUTHORITATIVE_SOURCE_KEYS:
            out.add(code)
            continue
        name = str(r.get("expense_name") or "").strip().lower()
        if want and not sk and name in want and _f(r.get("amount")):
            out.add(code)
    return out


def allocated_names(exp_rows, payroll_names, min_stores=3, dominance=0.8):
    """PURE: the payroll names that are a FLAT ALLOCATION rather than a per-store measurement.

    WHY THIS EXISTS (measured, LuxeLink July 2026): the three stores whose employee wage is missing
    entirely still carry a 'DM Salaries' row — $1,275.00, the SAME figure at all twenty stores, and
    'Owner / Mgmt Salaries' $500.00 likewise. Because 'DM Salaries' is one of the org's configured
    `payroll_expense_names`, those stores register as "payroll entered" and their missing employee
    wage never surfaces. A district-manager cost spread evenly over the estate is a real cost, but
    it is not a measurement of THAT store's staff, and treating it as one is what let "a lot of
    stores" go unnoticed.

    The test is evidence, not vocabulary (RULE TWO — no name is hardcoded): a name qualifies when
    ONE non-zero amount is shared by at least `min_stores` stores AND by at least `dominance` of
    the stores carrying that name. One store paying the same as another proves nothing; nineteen
    paying $1,275.00 to the cent is an allocation. Names whose amounts genuinely vary per store (a
    real payroll figure) never reach the threshold and are never flagged.

    `dominance` is a MAJORITY, not unanimity, on purpose: LuxeLink's live July rows carry
    'DM Salaries' at $1,275.00 on nineteen stores and $1,275.01 on the twentieth, and a unanimity
    test let that single cent mask all three under-reported stores. A one-cent rounding residue must
    not be able to turn an allocation back into a measurement.
    """
    want = _names(payroll_names)
    per_name = {}
    for r in (exp_rows or []):
        code = _norm(r.get("store_code"))
        name = str(r.get("expense_name") or "").strip().lower()
        if not code or name not in want or str(r.get("source_key") or "").strip():
            continue
        cells = per_name.setdefault(name, {})
        cells[code] = round(cells.get(code, 0.0) + _f(r.get("amount")), 2)
    out = set()
    for name, cells in per_name.items():
        if len(cells) < min_stores:
            continue
        tally = {}
        for v in cells.values():
            tally[v] = tally.get(v, 0) + 1
        amount, held_by = max(tally.items(), key=lambda kv: (kv[1], -abs(kv[0])))
        if amount and held_by >= min_stores and held_by >= dominance * len(cells):
            out.add(name)
    return out


def payroll_expense_by_key(exp_rows, payroll_names, key_of=None):
    """PURE: {key: Σ authoritative payroll dollars entered for this period}. THE one accumulator
    for "how much salary did this store ENTER", read by `entered_amounts` (store-code space) and by
    `entered_vs_measured`'s caller (whatever space that reader books in) — the same shape, and the
    same reason, as `commission_expense_by_key` below. Reporting only: the P&L books these rows
    itself through its own routing table.

    `key_of` maps a row's raw `store_code` into the CALLER's key space and defaults to the code
    itself. The P&L keys its store lines by canonical store ADDRESS, so it passes its own
    `code -> resolve_store(code2addr[code])`; the comparison is then made in the very key space that
    reader books in, and this module stays DB-free and key-agnostic. Rows with no store key are
    skipped — an unattributable payroll row pairs with nothing.
    """
    want = _names(payroll_names)
    out = {}
    for r in (exp_rows or []):
        code = _norm(r.get("store_code"))
        if not code:
            continue
        sk = str(r.get("source_key") or "").strip()
        name = str(r.get("expense_name") or "").strip().lower()
        if not (sk in AUTHORITATIVE_SOURCE_KEYS or (want and not sk and name in want)):
            continue
        key = _norm(key_of(code)) if key_of else code
        if not key:
            continue
        out[key] = round(out.get(key, 0.0) + _f(r.get("amount")), 2)
    return out


def entered_amounts(exp_rows, payroll_names):
    """PURE: {store_code: Σ authoritative payroll dollars entered for this period}. The store-code
    reading of `payroll_expense_by_key` — DEREFERENCED, never a second copy of the predicate."""
    return payroll_expense_by_key(exp_rows, payroll_names)


def hours_basis_by_code(shifts, hours_basis_cfg=None, emp_by_id=None, evidence=None):
    """PURE: {store_code: {'shifts', 'actual_hours', 'scheduled_hours', 'basis', 'bases'}}.

    `basis` states which side of the owner's rule this store's month actually resolves to, in THE
    platform's one hours-basis vocabulary (`storeops/payroll_hours_basis`, index §14y) rather than a
    second two-word one of its own:
      `clocked` / `clocked_corrected` — at least one of this store's paid hours was MEASURED
      `measured_zero`                 — measured, and the measurement says zero
      `schedule_opt_in`               — nothing measured; the schedule is being paid, and says so
      `not_measured_unpaid`           — nothing measured and no opt-in: these hours are NOT payable
      None                            — shifts exist but carry no hours on either column

    `bases` is the full per-shift tally, so a banner can say "812 of 853 scheduled days were never
    clocked" instead of one word. The per-shift decision is `payroll_hours_basis.resolve_shift_row`,
    the SAME figure `coa.wages_by_store` carries for those hours — which is the whole
    point: before this, the coverage report and the money it reported on each decided for themselves
    what "actual hours" meant, and `basis` could say `actual` while the dollars came off the
    schedule. Deleted shifts must be filtered by the caller's query (`is_deleted = false`), as the
    wage path does.
    """
    cfg = _hours_basis.resolve_config(hours_basis_cfg if isinstance(hours_basis_cfg, dict) else None)
    emp_by_id = emp_by_id or {}
    # THE DAY'S PUNCHES (owner directive 2026-10-12, index §14y). This report used to reach the one
    # home with NO evidence, so its only possible measurement was `shifts.actual_hours` — the dead
    # column — and on a clocked-only org every store therefore read `not_measured_unpaid`: a banner
    # declaring the whole estate unmeasured while the punches sat in `storeops.timelog`. `evidence`
    # is `storeops/payroll_evidence.period_evidence`'s index, read by `load_shift_hours*`'s caller.
    _ph = []
    if isinstance(evidence, dict) and evidence:
        # ONE ROW PER SHIFT ROW, IN ORDER, each carrying its share of its DAY's paid hours (see
        # `storeops/payroll_evidence.paid_hours_rows`). A bare cell is NOT enough on a shift-row
        # loop — it reads 0.0 for every day a punch measured. ZIPPED BY POSITION, never by object
        # identity: two shift rows can be the same dict, and an identity map pays one share twice.
        from app.modules.storeops import payroll_evidence as _payevid
        _ph = _payevid.paid_hours_rows({"evidence": evidence, "cfg": cfg}, shifts or [],
                                       emp_by_id=emp_by_id, cfg=cfg)
    out = {}
    for _si, s in enumerate(shifts or []):
        code = _norm(s.get("store_code"))
        if not code:
            continue
        cell = out.setdefault(code, {"shifts": 0, "actual_hours": 0.0, "scheduled_hours": 0.0,
                                     "paid_hours": 0.0, "basis": None, "bases": {}})
        cell["shifts"] += 1
        cell["actual_hours"] += _f(s.get("actual_hours"))
        cell["scheduled_hours"] += _f(s.get("scheduled_hours"))
        _row = _ph[_si] if _si < len(_ph) else None
        if _row is not None:
            hrs, basis = _row["hours"], _row["basis"]
        else:
            hrs, basis, _detail = _hours_basis.resolve_shift_row(
                s, cfg, emp_by_id.get(s.get("employee_id")))
        cell["paid_hours"] += _f(hrs)
        cell["bases"][basis] = cell["bases"].get(basis, 0) + 1
    for cell in out.values():
        cell["actual_hours"] = round(cell["actual_hours"], 2)
        cell["scheduled_hours"] = round(cell["scheduled_hours"], 2)
        cell["paid_hours"] = round(cell["paid_hours"], 2)
        # The store's basis is the STRONGEST basis any of its shifts resolved on — a measurement
        # outranks the schedule. Ordered off the one home's own vocabulary, never re-spelled.
        for b in (_hours_basis.CLOCKED, _hours_basis.CLOCKED_CORRECTED, _hours_basis.MEASURED_ZERO,
                  _hours_basis.SCHEDULE_OPT_IN, _hours_basis.NOT_MEASURED_UNPAID,
                  _hours_basis.PUNCH_UNUSABLE):
            if cell["bases"].get(b):
                cell["basis"] = b
                break
        if not (cell["actual_hours"] or cell["scheduled_hours"]):
            cell["basis"] = None
    return out


def store_state(code, auth, hours, carried_from, is_active=True):
    """PURE: the coverage state of ONE store for the period. See the state constants above.

    Ordering matters and encodes the owner's rule:
      carried  > entered > derived_actual > derived_scheduled > not_measured / no_staff
    A CARRIED period wins over everything because no figure on it was measured for this month — an
    entered row that came from the previous month is still the previous month's dollars.
    """
    if carried_from:
        return CARRIED
    if code in (auth or ()):
        return ENTERED
    cell = (hours or {}).get(code) or {}
    basis = cell.get("basis")
    # DEREFERENCED, never re-spelled: which bases are a MEASUREMENT is `payroll_hours_basis`'s
    # ruling (index §14y), not a pair of string literals here. The pre-2026-10-10 code compared
    # against its own words 'actual' / 'scheduled', which is how this report could disagree with
    # the money beside it.
    if _hours_basis.basis_is_measurement(basis):
        return DERIVED_ACTUAL
    if basis == _hours_basis.SCHEDULE_OPT_IN:
        return DERIVED_SCHEDULED
    if basis in (_hours_basis.NOT_MEASURED_UNPAID, _hours_basis.PUNCH_UNUSABLE):
        # Hours exist on the schedule but this org does not pay them, so they are NOT a measurement
        # of this store's labour cost and must never read as one.
        return NOT_MEASURED
    if not cell.get("shifts") and not is_active:
        return NO_STAFF
    return NOT_MEASURED


def labour_coverage(store_codes, exp_rows, shifts, payroll_names, period,
                    carried_from=None, active_codes=None, hours_basis_cfg=None,
                    evidence=None, hours_interlock=None, measured_by_code=None,
                    measured_key_of=None, authority=None):
    """PURE: the whole report. DISPLAY-ONLY — moves no figure.

    Returns {'period', 'carried_from', 'scanned', 'states': {code: state},
             'detail': {code: {...}}, 'counts': {state: n}, 'gaps': [code…], 'note': str|None}

    `gaps` are the stores whose salary line is NOT a measurement of this month — the ones whose
    $0.00 (or carried figure) must not be read as "this store paid this". `scanned == 0` returns no
    gaps: an org with no stores is not a broken feed, and a banner that is always on is a banner
    nobody reads (the `bucket_coverage` discipline).
    """
    codes = [c for c in (_norm(x) for x in (store_codes or ())) if c]
    # COVERAGE authority deliberately EXCLUDES flat allocations (see `allocated_names`): a store
    # whose only payroll row is an estate-wide $1,275.00 has no measurement of its own staff. The
    # BOOKING authority in `coa.build_inputs` is unchanged and still uses the full vocabulary — this
    # narrower set only decides what the banner says, never what is booked.
    allocated = allocated_names(exp_rows, payroll_names)
    measuring = [n for n in _names(payroll_names) if n not in allocated]
    auth = authoritative_codes(exp_rows, measuring)
    entered = entered_amounts(exp_rows, measuring)
    # THE EVIDENCE AND THE VERDICT (owner directive 2026-10-12, §14y). `hours_basis_cfg` /
    # `evidence` / `hours_interlock` all come from the ONE read, `payroll_evidence.period_evidence`,
    # passed in by this report's I/O caller. `None` for all three is the pre-2026-10-12 shape and
    # resolves to the house defaults, so a direct caller is byte-identical to before.
    hours = hours_basis_by_code(shifts, hours_basis_cfg, evidence=evidence)
    active = None if active_codes is None else {c for c in (_norm(x) for x in active_codes) if c}

    states, detail, counts = {}, {}, {}
    for c in codes:
        st = store_state(c, auth, hours, carried_from,
                         is_active=(True if active is None else c in active))
        states[c] = st
        counts[st] = counts.get(st, 0) + 1
        cell = hours.get(c) or {}
        detail[c] = {
            "state": st,
            "measured": st in MEASURED_STATES,
            "entered_amount": entered.get(c),
            "hours_basis": cell.get("basis"),
            "actual_hours": cell.get("actual_hours", 0.0),
            "scheduled_hours": cell.get("scheduled_hours", 0.0),
            "shifts": cell.get("shifts", 0),
            "carried_from": carried_from or None,
        }
    gaps = sorted(c for c in codes if states[c] in UNMEASURED_STATES)
    # THE INTERLOCK'S REFUSAL IS REPORTED ON THE BANNER, not folded into a state (owner directive
    # 2026-10-12, §14y). This report's whole job is to say which stores' labour figures are NOT a
    # measurement; a period whose clocked-only basis the interlock refuses is the same claim at
    # period grain, so it belongs in the note the reader already reads — and nowhere else, because
    # this report MOVES NO FIGURE and must not start suppressing one.
    _lock = hours_interlock if isinstance(hours_interlock, dict) else {}
    _note = coverage_note(len(codes), counts, carried_from, period, sorted(allocated))
    # ENTERED vs MEASURED (owner report 2026-11-12, §ACCOUNT-02). The ENTERED side is the same
    # narrowed vocabulary this report already decided on (`measuring` — a flat allocation is not a
    # measurement of a store's own staff, `allocated_names`), so the comparison cannot disagree with
    # the states above about what counts as an entered figure. The MEASURED side is handed over by
    # the I/O caller from `coa.wages_by_store` — this module derives no dollar of its own.
    # `measured_key_of` is for a reader that does NOT book in store-code space: the P&L keys its
    # store lines by canonical store ADDRESS, so it hands over address-keyed measurements and the
    # SAME `code -> resolve_store(code2addr[code])` it books with. Both sides then land in one key
    # space, chosen by the caller — the `commission_expense_by_key` pattern, not a second one.
    _evm = entered_vs_measured(payroll_expense_by_key(exp_rows, measuring, key_of=measured_key_of),
                               measured_by_code, allocated_excluded=sorted(allocated),
                               carried_from=carried_from, authority=authority)
    if _evm.get("note") and _evm["verdict"] == VERDICT_MEASURED:
        _note = " ".join(x for x in (_note, _evm["note"]) if x)
    if _lock.get("refused") and _lock.get("reason"):
        _note = " ".join(x for x in (_note, "PAID HOURS ARE NOT SAFE TO COMPUTE FOR THIS PERIOD: "
                                            + str(_lock["reason"])) if x)
    return {"period": period, "carried_from": carried_from or None,
            "scanned": len(codes), "states": states, "detail": detail,
            "counts": counts, "gaps": gaps, "allocated_names": sorted(allocated),
            "hours_interlock": _lock or None, "entered_vs_measured": _evm, "note": _note}


def superseded_row(plan, expense_name=None, source_key=None, key=None):
    """PURE: does THIS typed expense row stop booking, because the Payroll Report measured the same
    labour? The ONE test, dereferenced by every reader that applies a `measured_fill` plan — the
    P&L's booking loop in `coa.build_inputs` and the Gross Profit sheet through
    `labour_actuals.without_superseded`. Neither re-derives it (owner directive 2026-09-20: one
    fact, one home, dereferenced).

    It mirrors `payroll_expense_by_key`'s membership test exactly, because the dollars reported as
    superseded MUST be the dollars that stop booking: a platform-written payroll row counts by its
    `source_key`, a typed row by its expense NAME, and only names in the plan's own narrowed
    vocabulary count. A FLAT ALLOCATION (§4e) is not in that vocabulary, so a store's estate-wide
    'DM Salaries' keeps booking even where the store's own typed salary does not — it measures no
    store's staff, so the Payroll Report did not replace it.

    `key` is the row's key IN THE PLAN'S KEY SPACE (the caller's `key_of` output). A row whose key
    was never superseded books unchanged, which is the owner's carve-out for a store not running
    payroll.
    """
    sup = (plan or {}).get("superseded") or {}
    k = _norm(key)
    if not k or not sup.get(k):
        return False
    sk = str(source_key or "").strip()
    if sk:
        return sk in AUTHORITATIVE_SOURCE_KEYS
    names = {str(n).strip().lower() for n in ((plan or {}).get("superseded_names") or ())}
    return str(expense_name or "").strip().lower() in names


def coverage_note(scanned, counts, carried_from, period, allocated=()):
    """PURE: the one sentence a reader needs, or None when every store was measured.

    Never claims a dollar figure and never blames the reader — it names the feed to fix, because
    a missing upload is REPORTED, not papered over."""
    if not scanned:
        return None
    if carried_from:
        return (f"Salary for {period} is NOT measured: this month has no expense rows of its own, "
                f"so every store is showing {carried_from}'s figures carried forward. Those dollars "
                f"belong to {carried_from}. Save {period}'s expenses, or post its payroll, before "
                f"reading gross profit for this month.")
    n_missing = counts.get(NOT_MEASURED, 0)
    if not n_missing:
        return None
    tail = ""
    if allocated:
        tail = (f" ({', '.join(allocated)} is charged at one identical amount to every store, so it "
                f"is an allocation and does not measure a store's own staff.)")
    return (f"{n_missing} of {scanned} store(s) have NO salary measurement for {period}: no payroll "
            f"figure was entered and their shifts carry hours on neither the actual nor the "
            f"scheduled column, so their salary is UNKNOWN — it is not $0.00. Enter the hours (or "
            f"the payroll) for those stores; the number on screen understates their labour "
            f"cost.{tail}")


# ── WHICH SOURCE IS THE AUTHORITY (owner decision 2026-11-16, index §ACCOUNT-06) ────────────────
# Ruling K2 (2026-08-10) made a HAND-ENTERED payroll row outrank the platform's own measurement, to
# stop a tenant that typed its salaries into the Expenses sheet getting the typed rows AND an
# estimate on top. That was right while the measurement WAS an estimate. Since §STOREOPS-10 it is
# not an estimate: the books read the Payroll Report's own producer, the figure the payroll run
# publishes.
#
# So the owner was asked, with the figures, and chose **a per-tenant switch with the Payroll Report
# on by default**: *"they should all be updated from here"*, *"payroll and commisison are running at
# actuals"*. Live LuxeLink October 2026, the cost of the old ruling: the typed sheet carried
# $77,668.69 LESS than the hours and punches measure, at 12 stores, and the P&L printed $57,721.13
# of wages against a payroll that ran $121,632.67.
#
# These two strings are the ONE vocabulary for that choice. The house default is MEASURED, so a
# tenant that has declared nothing — and a tenant whose config column does not exist yet — gets the
# Payroll Report. `entered` restores ruling K2 verbatim for a tenant that asks for it.
PAYROLL_AUTHORITY_MEASURED = "measured"
PAYROLL_AUTHORITY_ENTERED = "entered"
HOUSE_PAYROLL_AUTHORITY = PAYROLL_AUTHORITY_MEASURED
PAYROLL_AUTHORITIES = (PAYROLL_AUTHORITY_MEASURED, PAYROLL_AUTHORITY_ENTERED)


def resolve_payroll_authority(value):
    """PURE: a stored config value -> one of PAYROLL_AUTHORITIES. Anything unrecognised, blank or
    missing resolves to the HOUSE default, so a tenant with no row and a database without the
    column behave identically and neither can land in a third state."""
    v = str(value or "").strip().lower()
    return v if v in PAYROLL_AUTHORITIES else HOUSE_PAYROLL_AUTHORITY


def entered_outranks(authority=None):
    """PURE: does a typed payroll row outrank the Payroll Report for this tenant? The ONE predicate
    every reader asks — nobody compares the string themselves."""
    return resolve_payroll_authority(authority) == PAYROLL_AUTHORITY_ENTERED


def measured_fill(entered_rows, measured_by_key, payroll_names,
                  grain=None, key_of=None, authority=None):
    """THE one decision: whose labour figure books this store-month — the ENTERED (approved) figure,
    or the platform's own measurement. Returns the measurement that may be ADDED, and the dollars it
    refuses to add a second time. PURE; derives no dollar of its own.

    OWNER REPORT 2026-11-14 (index §ACCOUNT-03): *"check Gross profit report it shows different
    numbers … if the source of data is the same why are th numbers different, this is conflicting and
    must be fixed in teh code itself"*, and in the same hour the ruling that settles it: *"the
    luxelink salary is updated everyweek by the Dms and that is the approved salary you should be
    counting towards the expenses"*.

    WHY IT EXISTS. This question had TWO answers in two files. `coa.build_inputs` held the rule
    inline (`if st in payroll_auth_stores: continue`) and was right; the GP report summed the
    Expenses sheet — which HOLDS the approved salary rows — and then added the measured payroll ON
    TOP, for every store. Live LuxeLink October 2026: `Diversey` booked the approved $7,308.26 AND a
    measured $12,555.70, so its expense column read $27,789.02 against the P&L's $15,403.41;
    `Belmont` $1,441.50 + $7,097.48 = $14,213.98. **$86,369.22 of one month's labour booked twice**,
    at 15 of 19 measured stores — which is why the owner has been told twice that the two reports
    disagree. One question, one home, both readers dereferencing it.

    `grain` is the org's `payroll_authority_grain` and defaults to the house grain
    (`labour_vocabulary.HOUSE_AUTHORITY_GRAIN`, dereferenced — never respelled here). `'org'` means
    one approved row ANYWHERE suppresses every store's measurement; `'store'` means a store's own
    approved row suppresses only its own.

    `key_of` folds BOTH sides into the caller's key space, and a caller that books in two code
    vocabularies MUST pass it: live, the Expenses sheet spells a store `Utica` while
    `store_mapping` spells it `LUX-NY-UTICA`, and deciding in two key spaces is how one store
    answered twice. Same `key_of` contract as `payroll_expense_by_key` / `commission_expense_by_key`.

    A FLAT ALLOCATION IS NOT AN APPROVED FIGURE (`allocated_names`, §4e): a store whose only payroll
    row is an estate-wide $1,275.00 has no measurement of its OWN staff, so its hours still fill in.
    That ruling is reused, not made again.

    `measured_by_key=None` is NOT a fill of zero (§19.50): `measured` is False, both totals are
    **None**, and the caller reports that it could not measure rather than booking $0.00 of labour.

    Returns {'fill': {key: amount}, 'fill_amount', 'suppressed': [key…], 'suppressed_amount',
             'grain', 'measured', 'allocated_excluded': [name…], 'note'}.
    """
    from app.modules.commcalc import labour_vocabulary as _lvoc
    grain = str(grain or _lvoc.HOUSE_AUTHORITY_GRAIN).strip().lower() or _lvoc.HOUSE_AUTHORITY_GRAIN
    allocated = allocated_names(entered_rows, payroll_names)
    measuring = [n for n in _names(payroll_names) if n not in allocated]

    def _fold(v):
        """The caller's fold, applied ONCE per side. A fold that raises leaves the key as it was
        rather than losing the store's money — the same contract `as_expense_rows`' relabel keeps.
        The decision is then made in the raw spelling, which is what the fold exists to improve on,
        never a dollar dropped on the floor."""
        if not (key_of and v):
            return _norm(v)
        try:
            return _norm(key_of(v)) or _norm(v)
        except Exception:
            return _norm(v)

    authority = resolve_payroll_authority(authority)
    # UNDER THE PAYROLL REPORT'S AUTHORITY NOTHING IS SUPPRESSED. The entered rows do not outrank
    # the measurement, so no store's measured figure is held back; what stops booking instead is the
    # TYPED ROW, named in `superseded` below so both readers drop the same dollars.
    auth = ({k for k in (_fold(c) for c in authoritative_codes(entered_rows, measuring)) if k}
            if entered_outranks(authority) else set())
    if measured_by_key is None:
        # NOTHING WAS MEASURED, so nothing can supersede a typed row either — whatever is on the
        # Expenses sheet is the only labour figure there is, and it keeps booking under either
        # authority. Superseding it here would delete a real cost and book nothing back.
        return {"fill": {}, "fill_amount": None, "suppressed": [], "suppressed_by_key": {},
                "unattributed": {}, "unattributed_amount": None, "suppressed_amount": None,
                "superseded": {}, "superseded_amount": None, "superseded_names": [],
                "authority": authority,
                "grain": grain, "measured": False, "allocated_excluded": sorted(allocated),
                "note": ("Labour could not be measured for this period, so no store's hours were "
                         "added. This is not a finding that they cost nothing.")}
    org_wide_authority = (grain != "store") and bool(auth)
    #: Both dicts are accumulated in the FOLDED key space, in the one pass, so the dollars reported
    #: are the dollars decided on. Looking the suppressed amount back up by its folded key in the
    #: caller's RAW map is what made this report read "$0.00 of measured payroll is NOT added" for
    #: twelve LuxeLink stores holding $19,653.18 — a key space mixed by a second lookup, which is the
    #: very mistake `key_of` exists to prevent.
    fill, suppressed, unattributed = {}, {}, {}
    for raw, amt in (measured_by_key or {}).items():
        key = _fold(raw)
        if not key:
            # PAY ATTRIBUTABLE TO NO STORE (a salaried manager with no home store). It pairs with no
            # store's approved figure, so it is held OUT of the per-store decision — and reported
            # here rather than dropped, because dropping it is a silent loss of real cost. Whether
            # it may be BOOKED is the same question the company-wide cell has always answered: only
            # where nothing was suppressed, i.e. no entered figure exists that it could already be
            # inside. The caller reads `suppressed` to decide, so both readers decide alike.
            unattributed[raw] = round(unattributed.get(raw, 0.0) + _f(amt), 2)
            continue
        if org_wide_authority or key in auth:
            suppressed[key] = round(suppressed.get(key, 0.0) + _f(amt), 2)
            continue
        fill[key] = round(fill.get(key, 0.0) + _f(amt), 2)
    sup_amt = round(sum(suppressed.values()), 2)
    #: THE TYPED ROWS THAT STOP BOOKING, under the Payroll Report's authority. Named here so that
    #: BOTH readers drop the same dollars — the defect this module exists to prevent is one reader
    #: deciding and the other summing the sheet.
    #:
    #: NEVER A SILENT DELETION (the same rule `suppression_plan` keeps for commission): a typed row
    #: is superseded only at a store the Payroll Report actually measured a non-zero figure for.
    #: A store with a typed salary and NO measurement KEEPS its row — dropping it would delete a
    #: real cost and book nothing in its place, which is the silent zero §19.50 forbids.
    #:
    #: THE VOCABULARY HERE IS THE FULL ONE, **not** the narrowed `measuring` set, and that is a
    #: money decision made on evidence rather than on symmetry with the coverage question above.
    #: `allocated_names` excludes a flat allocation from deciding whether a store HAS a measurement
    #: of its own staff — it does not say the allocation is a different cost. Measured live
    #: (LuxeLink, October 2026): the estate-wide 'DM Salaries' spreads $1,275.00 over 15 stores,
    #: $19,125.00, while the managers it pays for are ON the payroll the report measures — one
    #: salaried at $78,000/yr with no home store (booking company-wide) and one at $58,000/yr at
    #: his store. Keeping the spread beside the measurement would book that pay TWICE and put the
    #: books $13,757.15 ABOVE the payroll run, which is the defect this whole change exists to end.
    #: So under the Payroll Report's authority every typed row of the tenant's payroll vocabulary
    #: gives way at a store the report measured — allocation included — and a store it did NOT
    #: measure keeps all of them.
    superseded = {}
    if not entered_outranks(authority):
        for key, amt in payroll_expense_by_key(entered_rows, payroll_names, key_of=key_of).items():
            if fill.get(key):
                superseded[key] = round(_f(amt), 2)
    sprs_amt = round(sum(superseded.values()), 2)
    note = None
    if suppressed:
        note = (f"${sup_amt:,.2f} of measured payroll at {len(suppressed)} store(s) is NOT added: "
                f"those stores have an entered payroll figure of their own, which is the approved "
                f"salary and books on its own row. Adding both would count the same labour twice.")
    elif superseded:
        note = (f"The Payroll Report is this tenant's salary authority, so the payroll it measured "
                f"books and the ${sprs_amt:,.2f} typed into the Expenses sheet at "
                f"{len(superseded)} store(s) does not — the same labour, from the source that runs "
                f"it. A store whose payroll was NOT measured keeps whatever was typed for it.")
    return {"fill": fill, "fill_amount": round(sum(fill.values()), 2),
            "suppressed": sorted(suppressed), "suppressed_by_key": suppressed,
            "superseded": superseded, "superseded_amount": sprs_amt,
            #: THE NAMES the decision was made over — the SAME vocabulary the dollars were summed
            #: from, so a reader applying the plan row by row drops exactly the rows that were
            #: counted. Handing back only the dollars is how one reader can drop a row the other
            #: never counted; `superseded_row` is the one test both of them use.
            "superseded_names": sorted(_names(payroll_names)),
            "authority": resolve_payroll_authority(authority),
            "unattributed": unattributed,
            "unattributed_amount": round(sum(unattributed.values()), 2),
            "suppressed_amount": sup_amt,
            "grain": grain, "measured": True, "allocated_excluded": sorted(allocated),
            "note": note}


#: THE source keys that mean "a producer sent this period's exact payroll gross". Named ONCE, here,
#: beside the decision that reads them — `account/coa` dereferences this set rather than keeping its
#: own copy, so the two readers cannot disagree about what counts as authoritative.
AUTHORITATIVE_PAYROLL_KEYS = frozenset({"payroll_gross"})


def entered_payroll_exists(entered_rows, payroll_names):
    """PURE: does a REAL payroll figure already exist on this period's expense sheet?

    True when either shape is present:
      · a MANUAL row (no `source_key`) whose `expense_name` is in the tenant's payroll vocabulary
        and which carries an amount — money keyed by hand. A $0.00 placeholder is NOT one; a
        NEGATIVE row (a correction) is, because money was keyed either way;
      · a row a PRODUCER sent under `AUTHORITATIVE_PAYROLL_KEYS` — one exact gross.

    Both shapes come off the SAME `store_expenses` columns (`source_key`, `expense_name`, `amount`),
    which is why this can be pure: every reader of the expense sheet already holds the evidence and
    none of them needs a second read to answer it.
    """
    names = {str(n).strip().lower() for n in _names(payroll_names)}
    for r in (entered_rows or []):
        sk = str((r or {}).get("source_key") or "").strip()
        if sk in AUTHORITATIVE_PAYROLL_KEYS:
            return True
        ename = str((r or {}).get("expense_name") or "").strip()
        if names and not sk and ename and ename.lower() in names and _f((r or {}).get("amount")):
            return True
    return False


def unattributed_booking(plan, entered_rows=None, payroll_names=None, *, entered_payroll=None):
    """THE one decision: does labour attributable to NO STORE book, or is it reported?

    OWNER 2026-12-09, of the last cents between the Gross Profit report's expenses and the P&L's:
    *"the report and how the data is processed cannot be different for 2 different reports , there
    has to be a different formula or way being used , investigate and fix platform wide"*.

    WHY IT EXISTS. This question had TWO answers, and they were not even asking the same thing.
    `account/coa.build_inputs` booked the company-wide cell only where NO entered payroll figure
    existed anywhere this period (`has_payroll_gross`), and withheld it otherwise — a dollar that
    cannot be shown to be absent from the entered figures must not be booked on top of them.
    `labour_actuals.as_expense_rows` booked it whenever `measured_fill` had SUPPRESSED nothing,
    which is a different fact: suppression is about per-store measurements giving way to per-store
    approved rows, and it is silent about an exact gross that covers the whole tenant. So the two
    readers were bound to disagree on some month, and did. Live Cellfonz R Us 2026: $0.54 of payroll
    attributable to no store — booked by the Gross Profit path in SEPTEMBER, where the sheet holds a
    real payroll figure and the P&L rightly withheld it.

    THE RULE, which is the conservative union of what both readers were reaching for: the cell books
    only where there is nothing it could already be inside — neither an entered payroll figure for
    the period, nor any store's measurement suppressed by one. Otherwise it is REPORTED, with its
    amount and its reason, and never silently dropped (§19.49: a real cost that vanishes is worse
    than one that is visible and withheld).

    `entered_payroll` lets a caller hand over the fact it has already derived (the P&L computes it
    while booking); otherwise it is derived here from the rows, through `entered_payroll_exists`.

    Returns {'books', 'amount', 'booked', 'withheld', 'why'}. `amount` is the cell itself, `booked`
    and `withheld` are that amount split by the decision, so a caller can publish either without
    recomputing the rule.
    """
    amount = round(_f((plan or {}).get("unattributed_amount") or 0.0), 2)
    suppressed = bool((plan or {}).get("suppressed"))
    if entered_payroll is None:
        entered_payroll = entered_payroll_exists(entered_rows, payroll_names)
    entered_payroll = bool(entered_payroll)
    books = bool(amount) and not entered_payroll and not suppressed
    if not amount:
        why = "No labour this period is attributable to no store."
    elif books:
        why = ("Labour attributable to no store books company-wide: this period has no entered "
               "payroll figure it could already be inside, and no store's measurement was "
               "superseded by one.")
    else:
        _because = ("this period already holds an entered payroll figure"
                    if entered_payroll else
                    "an entered payroll figure superseded at least one store's measurement")
        why = (f"${amount:,.2f} of labour is attributable to no store and is NOT booked, because "
               f"{_because}, so it cannot be shown to be absent from the figures already counted. "
               f"It is reported here rather than dropped.")
    return {"books": books, "amount": amount,
            "booked": amount if books else 0.0,
            "withheld": 0.0 if books else amount,
            "entered_payroll": entered_payroll, "suppressed_any": suppressed, "why": why}


def commission_expense_by_key(exp_rows, commission_names, key_of=None):
    """PURE: {key: Σ commission-named expense dollars}. The ONE accumulator both the collision
    DETECTOR and the suppression PLAN read, so the dollars they talk about can never disagree.

    `key_of` maps a row's raw `store_code` into the CALLER's key space and defaults to the code
    itself (the GP report's space). The P&L keys its store lines by canonical store ADDRESS, so it
    passes its own `code → resolve_store(code2addr[code])`; the pairing is then made in the very
    key space that reader books in, and this module stays DB-free and key-agnostic.
    Rows with no store key are skipped — an unattributable expense pairs with nothing.
    """
    want = _names(commission_names)
    out = {}
    if not want:
        return out
    for r in (exp_rows or []):
        name = str(r.get("expense_name") or "").strip().lower()
        if name not in want:
            continue
        code = _norm(r.get("store_code"))
        key = _norm(key_of(code)) if (key_of and code) else code
        if not key:
            continue
        out[key] = round(out.get(key, 0.0) + _f(r.get("amount")), 2)
    return out


# ── A GATED DETECTOR'S VERDICT, tri-state (owner report 2026-10-06, index §19.50) ───────────────
# "I did not measure this" and "I measured this and found nothing" are different facts, and a single
# float cannot carry both. Same class as the statement crosscheck (§19.49): an ABSENCE reported as a
# RESULT. These two strings are the ONE vocabulary for that verdict.
VERDICT_MEASURED = "measured"
VERDICT_NOT_CONFIGURED = "not_configured"
#: The comparison below could not be run at all — no measurement was handed over, or the month is
#: carried and none of its figures belong to it. NOT the same fact as "measured, and it agrees".
VERDICT_NOT_MEASURED = "not_measured_comparison"

# ── ENTERED vs MEASURED: which direction a stale copy leans ──────────────────────────────────────
UNDERSTATED = "understated"   # the platform measures MORE labour than the entered figure carries
OVERSTATED = "overstated"     # the entered figure carries more than the platform can measure

#: House POLICY defaults for "material" (a rate and a floor — never a tenant's vocabulary, so a
#: default is right here). A cent of rounding residue between two derivations is not a finding, and
#: neither is a few percent of drift on a month still being clocked.
MATERIAL_TOLERANCE_PCT = 0.05
MATERIAL_MIN_GAP = 1.0


def entered_vs_measured(entered_by_key, measured_by_key,
                        tolerance_pct=MATERIAL_TOLERANCE_PCT, min_gap=MATERIAL_MIN_GAP,
                        allocated_excluded=(), carried_from=None, authority=None):
    """PURE: an ENTERED salary figure against the salary the platform MEASURES for the same month.
    DISPLAY-ONLY — moves no figure and nets nothing.

    WHY (owner report 2026-11-12, index §ACCOUNT-02): LuxeLink's October P&L booked $54,044.69 of
    salary against $105,109.69 measurable from the same month's hours and punches. Nothing was
    miscomputed. The Expenses sheet's "fill salaries" button had COPIED a payroll figure into an
    `Employee Salaries` row per store, and a payroll row CONFERS authority, which SUPPRESSES the
    live measurement — so the copy froze and outranked the fact it was copied from: `Belmont`
    $166.50 against $7,339.70, `Utica` $90.00 against $3,699.24, while three stores still agreed to
    the cent. A fact with two homes diverges, and until this nothing on any surface said so.

    WHICH ROUTE SHOULD BOOK IS THE OWNER'S CALL and it moves money, so it is NOT decided here. This
    reports the divergence, in the same shape and for the same reason as `commission_collisions`.

    Returns {'verdict', 'stores': [{'store_key','entered','measured','gap','direction'}…],
             'total_understated': float|None, 'total_overstated': float|None,
             'unmeasured_keys': [key…], 'allocated_excluded': [name…], 'note': str|None}

    THREE ABSENCES, each with its own reason, none of them a $0.00 (§19.50 / §CORE-17):
      • `measured_by_key` is None — nothing was handed over, so nothing was compared. The totals are
        **None**, so an absence can never be summed, charted or believed as agreement.
      • `carried_from` — this month shows another month's rows, which `coverage_note` already says in
        full. Calling each carried row "stale" is a second sentence about one fact, and it would
        send an owner to re-enter a figure the carry rule replaces anyway (§COMMCALC-23).
      • a key with an entered figure and NO measurement is listed in `unmeasured_keys`, never
        compared against an implied zero: reporting its whole salary as OVERSTATED would send an
        owner hunting a code defect when the fault is missing clock data.
    """
    if measured_by_key is None or carried_from:
        _why = ("this month has no expense rows of its own, so its figures are "
                f"{carried_from}'s carried forward and none of them was entered for this month"
                if carried_from else
                "no salary measurement was handed over for this period")
        return {"verdict": VERDICT_NOT_MEASURED, "stores": [],
                "total_understated": None, "total_overstated": None,
                "unmeasured_keys": [], "allocated_excluded": sorted(allocated_excluded or ()),
                "note": ("Entered salary was NOT CHECKED against the platform's own measurement: "
                         + _why + ". This is not a finding of agreement.")}
    stores, unmeasured = [], []
    under = over = 0.0
    for key in sorted(entered_by_key or {}):
        entered = round(_f((entered_by_key or {}).get(key)), 2)
        if key not in (measured_by_key or {}):
            unmeasured.append(key)
            continue
        measured = round(_f((measured_by_key or {}).get(key)), 2)
        gap = round(measured - entered, 2)
        if abs(gap) < min_gap or abs(gap) <= abs(measured) * _f(tolerance_pct):
            continue
        direction = UNDERSTATED if gap > 0 else OVERSTATED
        if gap > 0:
            under = round(under + gap, 2)
        else:
            over = round(over - gap, 2)
        stores.append({"store_key": key, "entered": entered, "measured": measured,
                       "gap": abs(gap), "direction": direction})
    # Worst first: the biggest gap misleads a reader most, and an owner reads the top of a list.
    stores.sort(key=lambda s: (-s["gap"], s["store_key"]))
    note = None
    if stores:
        bits = []
        if under:
            bits.append(f"${under:,.2f} LESS than the hours and punches measure")
        if over:
            bits.append(f"${over:,.2f} MORE than the hours and punches measure")
        # WHICH WAY THE SENTENCE RUNS DEPENDS ON WHICH SOURCE WINS (§ACCOUNT-06). Saying "the
        # figure on screen is whatever was last saved to the Expenses sheet" under the Payroll
        # Report's authority would be the opposite of what the reader is looking at — a right
        # number nobody can explain is the thing this house does not ship.
        _tail = (" An entered payroll figure outranks the platform's own measurement, so the "
                 "figure on screen is whatever was last saved to the Expenses sheet — re-fill the "
                 "salaries for this month, or the labour cost here is not this month's."
                 if entered_outranks(authority) else
                 " The Payroll Report is this tenant's salary authority, so the figure on screen is "
                 "the measured one and the typed rows are reference only — this is a gap between "
                 "the sheet and the payroll, not a gap in what you are reading.")
        note = (f"The entered salary at {len(stores)} store(s) carries " + " and ".join(bits)
                + "." + _tail)
    return {"verdict": VERDICT_MEASURED, "stores": stores,
            "total_understated": under, "total_overstated": over,
            "unmeasured_keys": sorted(unmeasured),
            "allocated_excluded": sorted(allocated_excluded or ()), "note": note}


def commission_collisions(exp_rows, rep_pay_by_code, commission_names, tolerance=0.005):
    """PURE: labour dollars that reach the report by TWO routes at once.

    The GP report deducts `rep_pay` (Σ `rep_commissions.total_payout`) SEPARATELY from `exp_total`,
    and the P&L books the same figures on the `rep_comm` line separately from `store_opex`. So an
    expense row whose name is in the org's `labour_commission_expense_names` is the SAME labour
    cost a second time.

    Returns {'names': [...], 'stores': [{'store_code','expense','rep_pay','double_booked'}…],
             'total_double_booked': float|None, 'measured': bool, 'verdict': str,
             'note': str|None}. Reports only — nothing is netted here, because which route is
    authoritative is a money decision and money decisions are the owner's.

    A DETECTOR GATED ON CONFIG MUST SAY SO (owner report 2026-10-06, index §19.50). This check can
    only run on the org's OWN `account_config.labour_commission_expense_names` (RULE TWO — no expense
    name is spelled in code). An org that has not set it was returning `total_double_booked: 0.0`
    with no note, which reads exactly like "measured, and nothing is double-booked". It is not the
    same fact: `verdict` is `measured` or `not_configured`, and `total_double_booked` is **None**
    when nothing was measured, so an absence can never be summed, charted or believed as a zero.
    `suppression_plan` below already drew this line with its `active` flag; this is the same line.
    """
    want = _names(commission_names)
    if not want:
        return {"names": [], "stores": [], "total_double_booked": None,
                "measured": False, "verdict": VERDICT_NOT_CONFIGURED,
                "note": "Double-booked labour was NOT CHECKED for this org. The check reads the "
                        "org's own commission expense-name list, and it is empty — so this is not "
                        "a finding of zero. Set the commission expense names in Finance settings "
                        "to measure it."}
    by_code = commission_expense_by_key(exp_rows, commission_names)
    stores, total = [], 0.0
    for code in sorted(by_code):
        exp = by_code[code]
        rep = round(_f((rep_pay_by_code or {}).get(code)), 2)
        # The overlap is what BOTH routes carry: neither route can double-book more than it holds.
        dup = min(abs(exp), abs(rep))
        if dup <= tolerance:
            continue
        stores.append({"store_code": code, "expense": exp, "rep_pay": rep,
                       "double_booked": round(dup, 2)})
        total = round(total + dup, 2)
    note = None
    if stores:
        note = (f"${total:,.2f} of commission is booked TWICE across {len(stores)} store(s): once as "
                f"an expense row and again from the calculated rep commissions, which the GP report and "
                f"the P&L already deduct on their own line. Remove one of the two routes.")
    return {"names": sorted(want), "stores": stores, "total_double_booked": total,
            "measured": True, "verdict": VERDICT_MEASURED, "note": note}


# ══════════════════════════════════════════════════════════════════════════════════════════════
# SUPPRESSION — the owner's ruling on WHICH of the two routes books (2026-09-08: "Rep commision
# should go in p&l"). `commission_collisions` above REPORTS the overlap; everything below ACTS on
# it, in exactly one derivation that BOTH readers (the P&L `account/coa.build_inputs` and the GP
# report `commcalc/gp_report.calc_gp_report`) route through. Suppressing on one surface and not the
# other would leave the two reports disagreeing about the same month — the drift the house rules
# forbid — so the decision is made HERE, once, and each reader only asks "is this row suppressed?"
#
# AUTHORITATIVE ROUTE: `commcalc.rep_commissions` → the P&L `rep_comm` line / the GP `rep_pay`
# column. It already exists, already books to the cent, and is NOT touched by anything here.
# THE DUPLICATE: manual `store_expenses` rows whose `expense_name` is in the org's configured
# `labour_commission_expense_names`. Listing a name makes the EXPENSE-side booking disappear.
#
# THREE STATES, NEVER TWO — this is the trap the owner named, and the reason suppression is not a
# blanket filter on the name:
#   `replaced`        the store-month has rep_commissions to book in the expense row's place, so
#                     the expense row is suppressed and the swap is reported (both dollar figures).
#   `no_replacement`  the expense row exists but rep_commissions carries NOTHING for that store in
#                     that month. Suppressing there would delete a REAL cost and book nothing back.
#                     The row is therefore KEPT (still booked) and surfaced with its amount and the
#                     reason, so a missing feed is reported rather than papered over.
#   `not_applicable`  no commission-named expense for that key — nothing to decide.
# A suppressed row is never rendered as $0.00 as though it had been measured: it is removed from
# the expense line entirely and accounted for in the plan's report and note.
# ══════════════════════════════════════════════════════════════════════════════════════════════
REPLACED = "replaced"
NO_REPLACEMENT = "no_replacement"
NOT_APPLICABLE = "not_applicable"


def suppression_state(expense, rep_pay, tolerance=0.005):
    """PURE: the state of ONE store-month. See the three states above.

    A ZERO expense is `not_applicable` (there is nothing to suppress — a $0.00 placeholder row is
    not a booking, the same guard ruling K2 applies to a payroll placeholder). A non-zero expense
    with no rep pay is `no_replacement`: the dangerous case, never suppressed.
    """
    if abs(_f(expense)) <= tolerance:
        return NOT_APPLICABLE
    if abs(_f(rep_pay)) <= tolerance:
        return NO_REPLACEMENT
    return REPLACED


def suppression_plan(exp_rows, rep_pay_by_key, commission_names, key_of=None, tolerance=0.005):
    """PURE: which commission-named expense rows stop booking, and what books in their place.

    `commission_names` empty/None ⇒ `{'active': False}` with no suppressed keys: this function is
    inert when handed nothing, and privileges no expense name of its own (RULE TWO — no tenant or
    expense-name literal appears here). That is NOT the same as "inert for an unconfigured org":
    since 2026-10-07 `labour_vocabulary.resolve` answers an empty `account_config` column with the
    HOUSE names, so an org that configured nothing arrives here WITH names. Callers get them from
    that one home; reading the column raw is what the GP report did wrong until 2026-12-09.

    Returns (JSON-safe, so a reader can hand it straight to its payload):
      {'names': [lowercased configured names], 'active': bool,
       'suppressed_keys': [key…]                       — the keys whose rows stop booking,
       'stores': [{'store_code', 'expense', 'rep_pay', 'state', 'suppressed', 'booked_instead',
                   'reason'}…]                          — EVERY commission-named store, both states,
       'total_suppressed': $ removed from the expense line,
       'total_booked_instead': $ the authoritative route books for those same stores,
       'total_kept': $ NOT suppressed because there was nothing to replace it with,
       'kept': [store_code…], 'note': str|None}

    `total_suppressed` and `total_booked_instead` are deliberately BOTH reported and are NOT equal
    in general (LuxeLink books a flat $500.00 per store against a real payout that ranges $44.87 to
    $1,075.51): a reader must be able to see the swap, not just a moved bottom line.
    """
    want = _names(commission_names)
    if not want:
        return {"names": [], "active": False, "suppressed_keys": [], "stores": [],
                "total_suppressed": 0.0, "total_booked_instead": 0.0, "total_kept": 0.0,
                "kept": [], "note": None}
    by_key = commission_expense_by_key(exp_rows, commission_names, key_of)
    stores, suppressed_keys, kept = [], [], []
    t_supp = t_instead = t_kept = 0.0
    for key in sorted(by_key, key=lambda k: str(k)):
        exp = by_key[key]
        rep = round(_f((rep_pay_by_key or {}).get(key)), 2)
        state = suppression_state(exp, rep, tolerance)
        row = {"store_code": key, "expense": exp, "rep_pay": rep, "state": state,
               "suppressed": state == REPLACED,
               "booked_instead": rep if state == REPLACED else 0.0,
               "reason": None}
        if state == REPLACED:
            suppressed_keys.append(key)
            t_supp = round(t_supp + exp, 2)
            t_instead = round(t_instead + rep, 2)
        elif state == NO_REPLACEMENT:
            kept.append(key)
            t_kept = round(t_kept + exp, 2)
            row["reason"] = ("the calculated rep commissions have nothing for this store this month, so suppressing "
                             "this row would remove a real cost and book no replacement — it is "
                             "still booked as an expense and reported here instead")
        else:
            row["reason"] = "no commission expense to suppress"
        stores.append(row)
    return {"names": sorted(want), "active": bool(suppressed_keys or kept),
            "suppressed_keys": suppressed_keys, "stores": stores,
            "total_suppressed": t_supp, "total_booked_instead": t_instead,
            "total_kept": t_kept, "kept": kept,
            "note": suppression_note(t_supp, t_instead, len(suppressed_keys), t_kept, kept)}


def suppression_note(total_suppressed, total_booked_instead, n_suppressed, total_kept, kept):
    """PURE: the sentence that makes the SWAP legible — both dollar figures, never one.

    Says what left the expense line AND what the authoritative route books in its place, then names
    every store where nothing could replace the cost. None when the config claims nothing."""
    bits = []
    if n_suppressed:
        bits.append(
            f"${total_suppressed:,.2f} of commission entered as a store OPERATING EXPENSE at "
            f"{n_suppressed} store(s) no longer books there: rep commission books on this line "
            f"from commcalc.rep_commissions instead (owner decision 2026-09-08), and it carries "
            f"${total_booked_instead:,.2f} for those same stores. The two figures differ because "
            f"the expense rows are a flat per-store amount and the payout is the real one — this "
            f"is a swap of routes, not a discount.")
    if kept:
        bits.append(
            f"${total_kept:,.2f} at {len(kept)} store(s) — {', '.join(str(k) for k in kept)} — is "
            f"STILL booked as an expense: rep_commissions has nothing for those stores this month, "
            f"so removing the row would delete a real cost and replace it with nothing. Post those "
            f"stores' rep commissions (or correct the expense row); this is a data gap, not a "
            f"figure to net out.")
    return " ".join(bits) or None


def suppression_index(plan):
    """PURE: (names, keys) frozensets hoisted out of a plan for O(1) per-row routing.

    The plan itself stays JSON-safe (lists, not sets) because both readers put it in a payload;
    this is the reader-side companion so a 300-row expense loop does not rebuild a set per row."""
    if not plan or not plan.get("active"):
        return frozenset(), frozenset()
    return frozenset(plan.get("names") or ()), frozenset(plan.get("suppressed_keys") or ())


def suppresses_row(index, expense_name, key):
    """PURE: does the plan suppress THIS expense row? The single predicate BOTH readers call, so
    the P&L and the GP report can never suppress different rows. `index` = suppression_index(plan).
    """
    names, keys = index
    if not names or not keys:
        return False
    return (str(expense_name or "").strip().lower() in names) and (_norm(key) in keys)


# ── the ONE hours reader both surfaces go through (I/O; pure logic above is DB-free) ──────────────
def load_shift_hours_range(client, org_id, date_from, date_to, with_names=False):
    """I/O: the non-deleted shifts overlapping an ISO DATE RANGE. THE one shift read on this path.

    `load_shift_hours` (period grain) delegates here, so there is ONE query that answers "what was
    scheduled" for both the month-grain labour coverage and any date-range caller (the zero-sales
    report's trading days, §15). `with_names=True` additionally selects `employee_name`, which a
    per-person grain needs and the money path does not.

    Org-scoped (multi-tenant contract §2). Never raises — a missing table or column degrades to [],
    which yields NOT_MEASURED / an unknown trading calendar rather than a fabricated zero, the honest
    answer when a feed cannot be read.

    Deliberately NOT a second copy of `coa.wages_by_store`'s employee-joined read: that one exists to
    compute MONEY and must keep its exact shape."""
    # `employee_id` ADDED 2026-10-12: the evidence index is keyed (employee_id, day), so without it
    # this read cannot be matched to a punch at all and `hours_basis_by_code` is back to the dead
    # column. Additive — no existing consumer of these rows reads by position.
    cols = "employee_id,store_code,scheduled_hours,actual_hours,shift_date,is_deleted"
    if with_names:
        cols += ",employee_name"
    try:
        return (client.schema("storeops").table("shifts").select(cols)
                .eq("org_id", org_id).eq("is_deleted", False)
                .gte("shift_date", str(date_from)[:10]).lte("shift_date", str(date_to)[:10])
                .range(0, 19999).execute().data) or []
    except Exception:
        return []


def load_hours_evidence(client, org_id, period, shifts):
    """I/O: this period's punch evidence + the interlock verdict, for `labour_coverage`.

    ONE LINE OF WORK, and deliberately a pass-through: the read itself is
    `storeops/payroll_evidence.period_evidence` — THE one punch read on the pay path (index §14y) —
    so this report cannot grow a punch query of its own and then disagree with the money beside it,
    which is the exact defect `hours_basis_by_code`'s docstring already warns about one layer down.

    Never raises. A failed read comes back as a REFUSAL, which the banner states; it never comes
    back as "everything measured".
    """
    from app.modules.commcalc.expenses_effective import period_sort_key
    from app.modules.storeops import payroll_evidence as _payevid
    y, m = period_sort_key(period)
    if not y or not m:
        return None
    nxt = (date(y + 1, 1, 1) if m == 12 else date(y, m + 1, 1)).isoformat()
    try:
        return _payevid.period_evidence(client.schema("storeops"), org_id,
                                        f"{y:04d}-{m:02d}-01", nxt, shifts or ())
    except Exception:
        return None


def load_shift_hours(client, org_id, period):
    """I/O: the period's non-deleted shifts, hours columns only, for `hours_basis_by_code`.

    `period` is either house spelling ('August 2026' or '2026-08') — parsed by the ONE shared
    parser `expenses_effective.period_sort_key`, never a second copy of it. The read itself is
    `load_shift_hours_range` (above): one query, one home, so a month-grain and a range-grain caller
    can never disagree about what was scheduled."""
    from app.modules.commcalc.expenses_effective import period_sort_key
    y, m = period_sort_key(period)
    if not y or not m:
        return []
    last = (date(y + 1, 1, 1) if m == 12 else date(y, m + 1, 1)) - timedelta(days=1)
    return load_shift_hours_range(client, org_id, f"{y:04d}-{m:02d}-01", last.isoformat())
