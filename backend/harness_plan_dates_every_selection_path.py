"""LOCK — A PLAN'S END DATE BINDS EVERY PATH THAT PICKS A PLAN, not just the resolver.

OWNER-REPORTED, 2026-12-09: *"Rep Incentive Report still shows teh employees o teh old plan, where
can i see that the plan has been assigned, it is not seen in teh inceniotve plans"*.

WHAT WENT WRONG. LuxeLink's cutover dated the two old rep plans to `effective_to = 2026-11-30` and
switched the new plan on from 2026-12-01. It was verified by running `_resolve_plan_for`, which was
right: for every one of the 36 December reps it returned the NEW plan, and the run's own
`plan_window` block reported the old NY plan as `governs: false`. The owner then pressed Calculate
and **16 of 36 reps were paid under the old plan anyway** ($4,205.15 stored for December).

THE CLASS, not the instance:

    **"Which plan pays this rep for this period" was answered in THREE places, and only ONE of them
    had been taught that a plan has dates.** The other two ask `is_active` alone. A plan switched on
    but dated closed therefore reads as eligible — and because the owner deliberately leaves a
    retired plan ACTIVE so its accrued installments pay to term (ruling 4, 2026-11-30), `is_active`
    is exactly the wrong question to ask on its own. The cutover's end date was not ignored by
    accident; it was never consulted on these paths at all.

      1  `commission_engine._resolve_plan_for`        — consulted the date. CORRECT.
      2  the EXEC-MTD basis override (`router._resolve_plan_by_rep`) — `commission_basis=='exec_mtd'
         and is_active`, no date. It then DROPS the rules-based entry and overrides the correct
         answer, which is why the engine REPORTED `governs: false` in the same run that paid it.
      3  `management_incentive.resolve_plan`          — "Mirrors commission_engine._resolve_plan_for",
         a second copy of the ranking loop, with no date predicate and no `as_of` to pass one.

AND THE DERIVATION ITSELF WAS NOT SHAREABLE. `as_of` was computed INSIDE `preview` as a local
(`_as_of`), so a second caller could not dereference it even having been taught to want it — the
"write the registry but leave the callers un-wired" shape CLAUDE.md §19.18 names. So the fix gives
BOTH facts one home each and makes every path read them:

    `period_as_of(period)`        -> (as_of, first_day, last_day) — the ONE derivation.
    `plan_in_force(plan, as_of)`  -> (bool, reason) — is_active AND plan_governs_date, together.
    `plans_on_basis(plans, b, a)` -> the plans paying on basis `b` for that period.

WHAT FAILS THE BUILD
  A  the one homes are missing, or the derivation disagrees with what `preview` reports.
  B  THE REPORTED DEFECT — an exec-MTD plan dated closed is selected for a later period.
  C  the manager path picks a plan whose window has closed.
  D  a caller stops dereferencing the shared predicate (source-text locks, per path).
  E  negative controls — each check planted with its own defect, so none can pass vacuously.

Stdlib only, no DB, no network:  cd backend && python3 harness_plan_dates_every_selection_path.py
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app.modules.commcalc import commission_engine as ce  # noqa: E402
from app.modules.commcalc import management_incentive as mi  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
_FAIL: list = []


def check(label, got, want=True):
    ok = (got == want)
    print(("  PASS  " if ok else "  FAIL  ") + label)
    if not ok:
        print(f"          got {got!r}, want {want!r}")
        _FAIL.append(label)


def _plan(name, *, basis="rules", active=True, frm=None, to=None, scope="default", value=None):
    """A plan shaped exactly as `_load_plans` returns one."""
    return {"id": name, "name": name, "is_active": active, "commission_basis": basis,
            "effective_from": frm, "effective_to": to,
            "assignments": [{"scope": scope, "scope_value": value, "priority": 0}],
            "rules": [], "tiers": []}


# LuxeLink's real shape, as measured live 2026-12-09: the retired NY plan is on the exec-MTD basis,
# is STILL ACTIVE on purpose (its accrued installments must pay to term) and is dated closed.
OLD_NY = _plan("NY / Luxelink Comp", basis="exec_mtd", active=True, to="2026-11-30",
               scope="market", value="NY")
OLD_CHI = _plan("Total Employee Comp Chicago", active=True, to="2026-11-30",
                scope="market", value="Chicago")
NEW = _plan("LuxeLink Performance Plan", active=True, frm="2026-12-01", scope="default")
PLANS = [NEW, OLD_NY, OLD_CHI]

print("== A. the one homes exist, and the derivation is the one `preview` reports ==")
check("A1 `period_as_of` exists on the engine — the derivation is shareable, not a local in preview",
      callable(getattr(ce, "period_as_of", None)))
check("A2 `plan_in_force` exists — 'switched on AND inside its window' is ONE question",
      callable(getattr(ce, "plan_in_force", None)))
check("A3 `plans_on_basis` exists — 'which plans pay on this basis for this period' has one home",
      callable(getattr(ce, "plans_on_basis", None)))

if callable(getattr(ce, "period_as_of", None)):
    check("A4 a month NAME with a year bounds the period at its LAST day — an owner dating a plan "
          "to start in this month means it takes effect in this month",
          ce.period_as_of("December 2026")[0], "2026-12-31")
    check("A5 …and names the period's first day too, which is what the split-window warning needs",
          ce.period_as_of("December 2026")[1].isoformat(), "2026-12-01")
    check("A6 a period that cannot be bounded is UNDATED, never guessed — `as_of` None restores the "
          "pre-1142 resolution byte-for-byte (see period-month-no-year-refused: '2026-12' parses to "
          "a month but names none, so it must NOT be dated)",
          ce.period_as_of("2026-12")[0], None)
    check("A7 CONTROL — the derivation is not simply always None",
          ce.period_as_of("October 2026")[0], "2026-10-31")

if callable(getattr(ce, "plan_in_force", None)):
    check("B0 an ACTIVE plan dated closed is NOT in force — the whole defect in one assertion. "
          "`is_active` is deliberately true so accrued installments pay to term, which is exactly "
          "why asking it alone is wrong",
          ce.plan_in_force(OLD_NY, "2026-12-31")[0], False)
    check("B0b …and IS in force for its own last month (the window is inclusive at both ends)",
          ce.plan_in_force(OLD_NY, "2026-11-30")[0], True)
    check("B0c an INACTIVE plan inside its window is still not in force",
          ce.plan_in_force(_plan("off", active=False), "2026-12-31")[0], False)
    check("B0d an UNDATED, active plan is in force on every date — every plan before mig 1142",
          ce.plan_in_force(_plan("undated"), "2026-12-31")[0], True)
    check("B0e as_of None means nobody asked a dated question, so the window cannot exclude",
          ce.plan_in_force(OLD_NY, None)[0], True)

print("\n== B. THE REPORTED DEFECT — the exec-MTD basis override ==")
if callable(getattr(ce, "plans_on_basis", None)):
    _dec = ce.period_as_of("December 2026")[0]
    _nov = ce.period_as_of("November 2026")[0]
    check("B1 the retired exec-MTD plan is NOT picked for DECEMBER — the 16 reps the owner saw paid "
          "on the old plan after the cutover",
          [p["name"] for p in ce.plans_on_basis(PLANS, "exec_mtd", _dec)], [])
    check("B2 CONTROL — it IS picked for NOVEMBER, its own last month. A fix that simply stopped "
          "paying it would break the months it really governed",
          [p["name"] for p in ce.plans_on_basis(PLANS, "exec_mtd", _nov)], ["NY / Luxelink Comp"])
    check("B3 CONTROL — with no date asked, it is picked exactly as before the fix, so a caller "
          "that has not been taught the period is unchanged",
          [p["name"] for p in ce.plans_on_basis(PLANS, "exec_mtd", None)], ["NY / Luxelink Comp"])
    check("B4 a rules-basis plan is never in the exec-MTD set, whatever its dates",
          [p["name"] for p in ce.plans_on_basis(PLANS, "rules", _dec)],
          ["LuxeLink Performance Plan"])
    check("B5 the basis default is `rules` — a plan with the column unset is not exec-MTD",
          [p["name"] for p in ce.plans_on_basis([{**NEW, "commission_basis": None}], "exec_mtd", _dec)],
          [])

print("\n== C. the resolver and the manager path answer the SAME dated question ==")
check("C1 the rules resolver already picked the new plan for an NY rep in December — this is the "
      "answer the override was overriding",
      (ce._resolve_plan_for("KELLIE, MARK", "", "NY", PLANS, as_of="2026-12-31") or {}).get("name"),
      "LuxeLink Performance Plan")
check("C2 CONTROL — undated, the market-scope old plan outranks the default-scope new one, which is "
      "precisely why the date must be passed",
      (ce._resolve_plan_for("KELLIE, MARK", "", "NY", PLANS, as_of=None) or {}).get("name"),
      "NY / Luxelink Comp")
check("C3 the MANAGER path takes an `as_of` at all — it mirrors the resolver and must mirror its "
      "dated question too",
      "as_of" in getattr(mi.resolve_plan, "__code__").co_varnames)
try:
    check("C4 a manager's retired plan is not picked after its window closes",
          (mi.resolve_plan(PLANS, market="NY", as_of="2026-12-31") or {}).get("name"),
          "LuxeLink Performance Plan")
    check("C5 CONTROL — and IS picked inside its window",
          (mi.resolve_plan(PLANS, market="NY", as_of="2026-11-30") or {}).get("name"),
          "NY / Luxelink Comp")
    check("C6 CONTROL — with no as_of the manager path is byte-identical to before",
          (mi.resolve_plan(PLANS, market="NY") or {}).get("name"), "NY / Luxelink Comp")
except TypeError as e:
    check(f"C4-C6 the manager path accepts as_of ({e})", False)

print("\n== D. the callers DEREFERENCE the shared facts — a lock, so this cannot un-wire ==")
_eng = open(os.path.join(HERE, "app/modules/commcalc/commission_engine.py"), encoding="utf-8").read()
_rtr = open(os.path.join(HERE, "app/modules/commcalc/router.py"), encoding="utf-8").read()
_mgr = open(os.path.join(HERE, "app/modules/commcalc/management_incentive.py"), encoding="utf-8").read()
check("D1 `preview` reads the shared derivation rather than deriving `as_of` inline — one home, "
      "dereferenced, never copied",
      "period_as_of(" in _eng)
check("D2 the month-name derivation exists EXACTLY ONCE in the engine — inside `period_as_of`. "
      "Not zero: the one home has to do the work. More than one is the second copy this fixes",
      _eng.count("_cal.month_name["), 1)
_pao = _eng[_eng.index("def period_as_of("):]
_pao = _pao[:_pao.index("\ndef ", 1)]
check("D2b …and that one occurrence is the one inside `period_as_of`, not a survivor elsewhere",
      "_cal.month_name[" in _pao)
check("D2c `sale_as_of` reads the shared derivation for its no-date-on-the-line fallback",
      "period_as_of(sale_period)" in _eng)
check("D3 the EXEC-MTD override asks the shared basis question — the path that paid the 16 reps",
      "plans_on_basis(" in _rtr)
check("D4 …and NO exec-MTD selection in the router asks `is_active` alone any more — there were "
      "FOUR copies of this question (the money override, the drill-down explain, and the two homes "
      "above); a fix that left any of them would have the drill disagree with the paid total",
      'commission_basis") or "rules").strip().lower() == "exec_mtd"' in _rtr, False)
check("D4b both router selections go through the shared one home",
      _rtr.count("plans_on_basis("), 2)
check("D5 the manager path asks the shared in-force question",
      "plan_in_force(" in _mgr)
check("D6 CONTROL — these searches can fail. A name this lock does not expect is absent",
      "plan_in_force_but_not_really(" in _mgr, False)

print("\n== E. negative controls — each check above planted with its own defect ==")
if callable(getattr(ce, "plans_on_basis", None)):
    _dec = ce.period_as_of("December 2026")[0]
    check("E1 B1 goes RED if the date stops being consulted — the pre-fix behaviour, replayed",
          [p["name"] for p in PLANS
           if str(p.get("commission_basis") or "rules").lower() == "exec_mtd"
           and p.get("is_active", True)],
          ["NY / Luxelink Comp"])
    check("E2 B1 goes RED if the plan were merely switched off instead of dated — the undo the owner "
          "must NOT use, because it stops the accrued installments too",
          [p["name"] for p in ce.plans_on_basis(
              [{**OLD_NY, "is_active": False, "effective_to": None}], "exec_mtd", _dec)], [])
    check("E3 a window that CLOSES MID-PERIOD is still excluded at the period's last day, and is "
          "the case the engine must warn about rather than round silently",
          ce.plan_in_force({**OLD_NY, "effective_to": "2026-12-15"}, _dec)[0], False)
    check("E4 a plan starting mid-period IS in force at the period's last day",
          ce.plan_in_force({**NEW, "effective_from": "2026-12-15"}, _dec)[0], True)

# ══════════════════════════════════════════════════════════════════════════════════════════════════
# THE SECOND HALF OF THE SAME CLASS, owner 2026-12-09:
#   *"based on this the what will i make shoudl also change given the new commission structure"*
#
# §A–E above fixed the paths that PAY. They left the paths that SHOW, and a plan selection made for
# showing is a plan selection: the Pay Simulator ("what will I make") answers an employee in dollars.
# MEASURED LIVE on LuxeLink December 2026 before a line was written — 36 reps resolved through the
# paying path (`router._resolve_plan_by_rep`) and through the simulator's own `_resolve_my_plan`:
#
#     December 2026   agree 12 / 36   —   24 reps quoted a plan RETIRED ON 30 NOVEMBER
#     November 2026   agree 22 / 34   —   11 reps quoted a plan that did not START until 1 December
#
# so it is wrong in BOTH directions: the simulator asked no date at all. One rep measured end to end
# (ANTUNEZ, DIANA, Diversey / Chicago, December 2026, 10 units on each of three levers) was quoted
# **$300.00 under "Total Employee Comp Chicago"**, with levers (`edge`, `vhi1`, `twp`, `upgrade`) the
# new plan does not pay on at all, and NO warning.
#
# ★ AND THE ENGINE COULD NOT CORRECT IT. `simulate` hands `preview(plan_id=plan["id"])`, which
#   becomes `forced_plan` and makes `_resolve_plan_for` unreachable for that run. So on this path the
#   dateless pick is not merely a second opinion — it is the ONLY authority. ★
#
# THE REMAINING PATHS, swept by AST rather than by eye (§H), were FIVE:
#   1  `pay_simulator._resolve_my_plan`        — "what will I make". The owner's instance.
#   2  `plan_impact._rep_context`              — the pay-warning / blast-radius preview.
#   3  `commission_drilldown._no_plan_narration` — the drill-down's "why no plan" narration.
#   4  `router.commission_plan_assignment_audit` — the "who is on which plan" audit screen.
#   5  `commission_engine._unassigned_diagnosis` — the near-miss list and the alias attach preview.
#
# ONE HOME, not five threadings of the same derivation: `resolve_plan_for_period(..., period)` takes
# the PERIOD and derives the day itself, so a caller cannot hold a second copy of the derivation and
# cannot forget it. It REFUSES an `as_of` keyword outright — a caller with a day in hand is a caller
# carrying the copy this fixes.
# ══════════════════════════════════════════════════════════════════════════════════════════════════
print("\n== F. the period one home — a caller passes the PERIOD, never a derived day ==")
check("F1 `resolve_plan_for_period` exists — the one home for 'which plan governs this rep in this "
      "period', so a SHOWING path cannot re-derive the day",
      callable(getattr(ce, "resolve_plan_for_period", None)))
if callable(getattr(ce, "resolve_plan_for_period", None)):
    check("F2 THE OWNER'S INSTANCE — in December the retired market-scope plan is NOT the answer",
          (ce.resolve_plan_for_period("ANTUNEZ, DIANA", "", "Chicago", PLANS,
                                      "December 2026") or {}).get("name"),
          "LuxeLink Performance Plan")
    check("F3 CONTROL — in November it IS, so this dates the question rather than preferring the "
          "newest plan",
          (ce.resolve_plan_for_period("ANTUNEZ, DIANA", "", "Chicago", PLANS,
                                      "November 2026") or {}).get("name"),
          "Total Employee Comp Chicago")
    check("F4 CONTROL — a period that names no month is UNDATED, and the pre-mig-1142 answer is "
          "restored byte-for-byte rather than a day being guessed (index §CORE-66)",
          (ce.resolve_plan_for_period("ANTUNEZ, DIANA", "", "Chicago", PLANS, "2026-12") or {}).get("name"),
          "Total Employee Comp Chicago")
    check("F5 it IS the dated resolver and not a second ranking loop — identical to passing the day",
          (ce.resolve_plan_for_period("ANTUNEZ, DIANA", "", "Chicago", PLANS, "December 2026") or {}).get("name"),
          (ce._resolve_plan_for("ANTUNEZ, DIANA", "", "Chicago", PLANS,
                                as_of=ce.period_as_of("December 2026")[0]) or {}).get("name"))
    check("F6 `explain=True` still reaches the real matcher through the one home — the audit and the "
          "drill-down need the nearest-miss list, so the home must not narrow the answer",
          bool((ce.resolve_plan_for_period("ANTUNEZ, DIANA", "", "Chicago", PLANS, "December 2026",
                                           explain=True) or {}).get("considered") is not None))
    _refused = False
    try:
        ce.resolve_plan_for_period("X", "", "", PLANS, "December 2026", as_of="2026-11-30")
    except TypeError:
        _refused = True
    check("F7 it REFUSES an `as_of` — a caller holding a day is a caller holding the second copy",
          _refused)

import inspect as _inspect  # noqa: E402

print("\n== G. every path that SHOWS a plan asks the dated question ==")
from app.modules.commcalc import pay_simulator as ps  # noqa: E402
from app.modules.commcalc import plan_impact as pi  # noqa: E402
check("G1 the Pay Simulator's resolver takes the period — the owner's reported instance",
      "period" in getattr(ps._resolve_my_plan, "__code__").co_varnames)
check("G2 …and REQUIRES it, keyword-only and with no default. An optional period is how this "
      "defect comes back: a caller that forgets it gets the dateless answer, in dollars",
      [(_p.kind.name, _p.default is _inspect.Parameter.empty)
       for _n, _p in _inspect.signature(ps._resolve_my_plan).parameters.items()
       if _n == "period"],
      [("KEYWORD_ONLY", True)])
check("G3 the plan-impact preview takes the period too",
      "period" in getattr(pi._rep_context, "__code__").co_varnames)
check("G4 the near-miss / alias diagnosis takes the day it is already standing in — `preview` has "
      "it, so the narration must not answer undated while the payout answers dated",
      "as_of" in getattr(ce._unassigned_diagnosis, "__code__").co_varnames)

print("\n== H. THE SWEEP — no path picks a plan without a date, and nothing may be added that does ==")
import ast as _ast  # noqa: E402

_APP = os.path.join(HERE, "app")
_DATELESS: list = []
_SEEN = 0
for _root, _dirs, _files in os.walk(_APP):
    _dirs[:] = [d for d in _dirs if d != "__pycache__"]
    for _fn in sorted(_files):
        if not _fn.endswith(".py"):
            continue
        _path = os.path.join(_root, _fn)
        try:
            _tree = _ast.parse(open(_path, encoding="utf-8").read())
        except Exception:
            continue
        for _node in _ast.walk(_tree):
            if not isinstance(_node, _ast.Call):
                continue
            _f = _node.func
            _nm = _f.attr if isinstance(_f, _ast.Attribute) else getattr(_f, "id", None)
            if _nm != "_resolve_plan_for":
                continue
            _SEEN += 1
            if "as_of" not in [k.arg for k in _node.keywords]:
                _DATELESS.append(f"{os.path.relpath(_path, HERE)}:{_node.lineno}")

check("H1 every `_resolve_plan_for` call in the app NAMES `as_of` — an AST sweep, not a text "
      "search, so a call split over lines or renamed through an alias cannot slip past. Writing "
      "`as_of=None` out is allowed and is the point: a deliberately undated question becomes a "
      "declaration instead of a silence, and silence is what hid this for a month. There were FIVE "
      "silent calls on 2026-12-10 and they are listed in the header above",
      _DATELESS, [])
check("H2 …and the sweep actually found calls to judge. A sweep that matched nothing would pass "
      "vacuously, which is how a lock stops being a lock",
      _SEEN >= 8)
_ONEHOME = 0
for _root, _dirs, _files in os.walk(_APP):
    _dirs[:] = [d for d in _dirs if d != "__pycache__"]
    for _fn in sorted(_files):
        if _fn.endswith(".py"):
            _ONEHOME += open(os.path.join(_root, _fn), encoding="utf-8").read().count(
                "resolve_plan_for_period(")
check("H3 the one home is DEREFERENCED by the showing paths, not merely written — the "
      "'registry with no callers' shape CLAUDE.md §19.18 names. Its definition plus at least four "
      "call sites",
      _ONEHOME >= 5)
check("H4 CONTROL — the sweep can see a dateless call. Planted here as an AST node rather than "
      "trusted to be catchable",
      [k.arg for k in _ast.parse("f._resolve_plan_for(a, b, c, d, rep_role=r)"
                                 ).body[0].value.keywords], ["rep_role"])

print("\n" + "=" * 78)
print(f"  {'FAILED: ' + str(len(_FAIL)) if _FAIL else 'OK'} — a plan's end date binds every path that picks a plan")
print("=" * 78)
for f in _FAIL:
    print("  FAILED:", f)
sys.exit(1 if _FAIL else 0)
