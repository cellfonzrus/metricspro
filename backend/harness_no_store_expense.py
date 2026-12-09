"""PROOF: AN EXPENSE THE BOOKS PLACE AT NO STORE IS STILL AN EXPENSE.

OWNER 2026-12-09, of the last 52c between the Gross Profit report's expenses and the P&L's:
*"Make it exact , again if the source is same , the report and how the data is processed cannot be
different for 2 different reports , there has to be a different formula or way being used ,
investigate and fix platform wide"*. Index §COMMCALC-103.10 / §ACCOUNT-03.11.

THE DEFECT, measured on production (Cellfonz R Us, October 2026). The month's payroll holds
**$0.54 attributable to no store** — somebody on the payroll with no home store — and
`labour_coverage.measured_fill` reports it as `unattributed` precisely so that no reader loses it.
`labour_actuals.as_expense_rows` emits it as a row with a BLANK `store_code`; the P&L books it
company-wide. The Gross Profit report's expense fold was an INLINE loop whose `if code:` skipped it,
so the money reached no bucket, no total and no note: GP read 310,514.76 where the P&L read
310,515.30, and the gap had no name.

THE CLASS, and it is not a rounding question:
***A SUM OF PER-STORE PARTS SILENTLY DROPS WHATEVER THE BOOKS PLACE AT NO PART.***
The same class as the Month Review's company total (§COMMCALC-103.9, PR #865), where a total
re-derived by summing the per-store rows lost the P&L lines the books place at no store.

AND THE DUPLICATE-FOLD CLASS BEHIND IT. `expenses_effective.totals_by_store` is the ONE home for
"what did this store spend that month", and its own docstring says a row with no store "is kept
under '' rather than dropped — the money is visible on a row of its own instead of vanishing". It
also names the GP report among the readers that had re-spelled the fold. Every other reader
dereferences it. The GP report held the last private copy, and the private copy was the one that
lost money — *a registry whose callers do not dereference it is not a fix* (§19.18).

WHAT THIS FILE HOLDS
  §K1  THE ONE HOME still keeps the no-store row, and loses not one cent of the sheet.
  §K2  NO PRIVATE FOLD LEFT: the GP engine dereferences the home and spells no fold of its own.
  §K3  THE DECLARED SET of files that fold the expense sheet per store, by EQUALITY — never a size
       bound (§CORE-10: a subject that leaves a derived set takes its own assertions with it).
  §K4  THE FIGURE IS PUBLISHED, NAMED, and inside the P&L-basis total.
  §K5  THE LONG-STANDING COLUMNS ARE UNMOVED, and no store row collects the blank bucket.
  §K6  NOTHING IS INVENTED where there is no such money.
  §K7  NEGATIVE CONTROLS: re-enact the defect and watch the money vanish; break the home and watch
       this harness go red.

DB-FREE BY CONSTRUCTION: the engine under test is pure. stdlib only.
"""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import _harness_dbfree                                                          # noqa: E402

P = F = 0


def check(label, ok, detail=""):
    global P, F
    if ok:
        P += 1
        print("  PASS  %s" % label)
    else:
        F += 1
        print("  FAIL  %s   %s" % (label, detail))


def section(t):
    print("\n" + t)
    print("-" * len(t))


class _Dead:
    def __getattr__(self, name):
        raise AssertionError("the GP expense fold touched a database client (.%s)" % name)


_harness_dbfree.install(_Dead())

from app.modules.commcalc import expenses_effective as ef                       # noqa: E402
from app.modules.commcalc.gp_report import calc_gp_report                       # noqa: E402

# ── THE FIXTURE: the live shape, in the small ─────────────────────────────────────────────────────
PERIOD = "October 2026"
SALARY = "Employee Salaries"
NO_STORE = 0.54                        # the measured Cellfonz R Us October figure
MAPPING = [
    {"store_code": "S-1", "store_address": "1 First Ave", "salesforce_id": "SF-1",
     "market": "NY", "is_active": True},
    {"store_code": "S-2", "store_address": "2 Second Ave", "salesforce_id": "SF-2",
     "market": "NY", "is_active": True},
]
SALES = [
    {"store": "1 First Ave", "department": "Ondigo", "gp": 100.0, "ext_price": 100.0,
     "product_desc": "case", "salesperson": "r1", "category": "", "product_id": "", "sku": ""},
    {"store": "2 Second Ave", "department": "Ondigo", "gp": 50.0, "ext_price": 50.0,
     "product_desc": "case", "salesperson": "r2", "category": "", "product_id": "", "sku": ""},
]
ON_STORE = [
    {"store_code": "S-1", "expense_name": SALARY, "amount": 1000.0, "source_key": "labour_actual"},
    {"store_code": "S-2", "expense_name": SALARY, "amount": 500.0, "source_key": "labour_actual"},
]
BLANK = {"store_code": "", "expense_name": SALARY, "amount": NO_STORE,
         "source_key": "labour_actual"}
EXPENSES = ON_STORE + [BLANK]
SHEET = round(sum(float(r["amount"]) for r in EXPENSES), 2)          # 1500.54
PER_STORE = round(SHEET - NO_STORE, 2)                               # 1500.00


def _run(expenses):
    return calc_gp_report(SALES, [], [], [], list(expenses), [], MAPPING, PERIOD)


def _totals(expenses):
    """THE TOTALS, READ SO THAT AN ABSENCE IS A VERDICT. An engine that publishes none of these
    keys (origin/main's own, before this fix) must make this file go RED, not raise: a lock that
    CRASHES tells a reader its subject is broken without telling them which claim failed, and a
    traceback is not a finding. Every key this file asserts on is defaulted to the value that
    states "nothing was published" — never to the value that would pass."""
    t = dict(_run(expenses)["totals"])
    t.setdefault("exp_no_store", None)
    t.setdefault("exp_no_store_by_line", None)
    t.setdefault("expenses_pl_basis_note", "")
    t.setdefault("expenses_pl_basis_terms", {})
    return t


R = _run(EXPENSES)
T = _totals(EXPENSES)

GP_SRC = open(os.path.join(HERE, "app/modules/commcalc/gp_report.py"), encoding="utf-8").read()

section("§K1  THE ONE HOME keeps what belongs to no store")
_folded = ef.totals_by_store(EXPENSES)
check("K1a the shared fold files the no-store row under the empty key rather than dropping it",
      _folded.get("") == NO_STORE, _folded)
check("K1b …and the fold loses not one cent of the sheet",
      round(sum(_folded.values()), 2) == SHEET, round(sum(_folded.values()), 2))
check("K1c a WHITESPACE code is the same fact as a blank one, not a store named three spaces",
      ef.totals_by_store([{"store_code": "   ", "amount": 7.0}]).get("") == 7.0)

section("§K2  NO PRIVATE FOLD LEFT IN THE GP ENGINE")
check("K2a the engine DEREFERENCES the one home by name",
      "_expfx.totals_by_store(expenses)" in GP_SRC)
check("K2b …and spells no accumulate-by-store-code loop of its own over the expense rows",
      not re.search(r"exp_by_code\[\s*code\s*\]\s*=\s*exp_by_code\.get", GP_SRC))
check("K2c THE SKIP IS GONE: no `if code:` guard stands between an expense row and its bucket",
      not re.search(r"for e in expenses:\s*\n\s*code\s*=.*\n\s*if code:", GP_SRC))

section("§K3  THE DECLARED SET of per-store expense-sheet folds — by EQUALITY, never a count")
# WHY EQUALITY (§CORE-10, learned on this very thread): a size bound on a code-derived set passes
# when a subject LEAVES the set, taking its own assertions with it. The set below is the files that
# fold the effective expense sheet into per-store totals. Each is named with WHY it may.
# THE SUBJECT IS THE DEREFERENCE, NOT THE NAME. A substring sweep for `totals_by_store` also
# catches `labour_actuals.totals_by_store` (a different function, folding labour halves) and three
# `*_totals_by_store_day` cash-pickup folds in `closing` / `pos_report_feed` / `merchant_portals`.
# Pinning those here would make this check mean something other than what it says — and a check
# whose subject is not the thing it is about goes green for the wrong reason. So the sweep keys on
# the CALL against the expense-sheet home, however the caller aliases the module.
_CALL = re.compile(r"(?:expenses_effective|_expfx|_eff[a-z]*|ef)\s*\.\s*totals_by_store\s*\(")
FOLD_ALLOWED = {
    # the one home itself — it both declares the fold and is read below by its own tests
    "app/modules/commcalc/expenses_effective.py",
    # the GP report (this fix), and `commcalc/router.py` for the expenses trend, the Sales
    # Comparison and the takeover evaluation — every one of them READING the home
    "app/modules/commcalc/gp_report.py",
    "app/modules/commcalc/router.py",
}
_folders = set()
for _root, _dirs, _files in os.walk(os.path.join(HERE, "app")):
    for _f in sorted(_files):
        if not _f.endswith(".py"):
            continue
        _p = os.path.join(_root, _f)
        _rel = os.path.relpath(_p, HERE)
        _body = open(_p, encoding="utf-8").read()
        if _CALL.search(_body) or ("def totals_by_store(" in _body
                                   and _rel.endswith("expenses_effective.py")):
            _folders.add(_rel)
check("K3a the files that fold the expense sheet per store are EXACTLY the declared ones",
      _folders == FOLD_ALLOWED,
      {"unexpected": sorted(_folders - FOLD_ALLOWED), "missing": sorted(FOLD_ALLOWED - _folders)})
check("K3b the allowlist is NOT STALE — every file named in it exists",
      all(os.path.exists(os.path.join(HERE, r)) for r in FOLD_ALLOWED))
check("K3c THE SWEEP CAN SEE A NEW READER (negative control): a line that calls the home is caught",
      bool(_CALL.search("x = _expfx.totals_by_store(rows)")))
check("K3d …and it does NOT mistake the labour-halves fold next door for this one",
      not _CALL.search("totals = _lact.totals_by_store(by_half_store)"))

# ── THE SAME QUESTION IN THE MODULE NEXT DOOR, pinned so this class cannot reappear there ────────
# `labour_actuals.fold` keeps `coa.wages_by_store`'s None key — labour attributable to no store —
# under `''`, which is WHY the GP report had a blank-coded row to drop in the first place. It was
# already right; it is pinned here so a future change cannot quietly make it the second offender.
from app.modules.commcalc import labour_actuals as la                           # noqa: E402
_lf, _lh = la.fold(wage_cells={None: NO_STORE, "S-1": 10.0})
check("K3e the LABOUR fold keeps pay attributable to no store, under the same empty key",
      (_lf.get(la.SALARY) or {}).get("") == NO_STORE, _lf)
check("K3f …and its own per-store total loses none of it",
      la.totals_by_store(_lf).get("") == NO_STORE)

section("§K4  THE FIGURE IS PUBLISHED, NAMED, AND INSIDE THE P&L-BASIS TOTAL")
check("K4a the no-store money is its own published term", T["exp_no_store"] == NO_STORE,
      T.get("exp_no_store"))
check("K4b …named by the expense lines it sits under, so a reader can ask for the mapping row",
      T["exp_no_store_by_line"] == {SALARY: NO_STORE}, T.get("exp_no_store_by_line"))
check("K4c THE OWNER'S FIGURE: `expenses_pl_basis` carries it",
      T["expenses_pl_basis"] == round(T["exp_total"] + T["rep_pay"]
                                      + T["opex_off_the_sheet"] + NO_STORE, 2),
      T["expenses_pl_basis"])
check("K4d …and with nothing else in play that figure IS the whole sheet — the 52c, in the small",
      T["expenses_pl_basis"] == SHEET, T["expenses_pl_basis"])
check("K4e the published TERMS sum to the figure, so it can be taken apart rather than trusted",
      round(sum(float(v) for v in T["expenses_pl_basis_terms"].values()), 2)
      == T["expenses_pl_basis"], T["expenses_pl_basis_terms"])
check("K4f the note says it in WORDS, with the amount, rather than leaving a reader to subtract",
      "no store" in T["expenses_pl_basis_note"].lower()
      and "0.54" in T["expenses_pl_basis_note"], T["expenses_pl_basis_note"])

section("§K5  THE LONG-STANDING COLUMNS ARE UNMOVED")
check("K5a `exp_total` is still exactly the sum of the store rows",
      T["exp_total"] == round(sum(r["exp_total"] for r in R["store_rows"]), 2))
check("K5b …and holds only per-store money — the no-store dollar has no column there to sit in",
      T["exp_total"] == PER_STORE, T["exp_total"])
check("K5c NO STORE ROW COLLECTS THE BLANK BUCKET (the defect this must not introduce)",
      all(round(r["exp_total"], 2) != NO_STORE for r in R["store_rows"]))
_with = {r["store"]: round(r["net_profit"], 2) for r in R["store_rows"]}
_without = {r["store"]: round(r["net_profit"], 2) for r in _run(ON_STORE)["store_rows"]}
check("K5d every store's net profit is byte-identical with and without the blank row",
      _with == _without, {"with": _with, "without": _without})

section("§K6  NOTHING INVENTED WHERE THERE IS NO SUCH MONEY")
T0 = _totals(ON_STORE)
check("K6a a sheet with every row on a store publishes zero, not a phantom",
      T0["exp_no_store"] == 0.0 and T0["exp_no_store_by_line"] == {})
check("K6b …and its P&L-basis figure is what it was before this change",
      T0["expenses_pl_basis"] == PER_STORE, T0["expenses_pl_basis"])
check("K6c the note names no term the month does not have",
      "no store" not in T0["expenses_pl_basis_note"].lower())
T1 = _totals([])
check("K6d an EMPTY sheet raises nothing and claims nothing",
      T1["exp_no_store"] == 0.0
      and T1["expenses_pl_basis"] == round(T1["exp_total"] + T1["rep_pay"]
                                           + T1["opex_off_the_sheet"], 2))

section("§K7  NEGATIVE CONTROLS — re-enact the defect, and prove this file can go red")
_defect = {}
for _e in EXPENSES:                     # the loop as it stood, verbatim in shape
    _c = str(_e.get("store_code") or "").strip()
    if _c:
        _defect[_c] = _defect.get(_c, 0.0) + float(_e["amount"])
check("K7a THE OLD LOOP loses the no-store money, every cent of it",
      round(SHEET - round(sum(_defect.values()), 2), 2) == NO_STORE,
      round(sum(_defect.values()), 2))
check("K7b …and leaves no trace of it: no bucket, no total, no name",
      "" not in _defect)
check("K7c K1a CAN GO RED: a fold that skips the blank key fails it",
      ef.totals_by_store([BLANK], store_key_of=lambda v: str(v or "x").strip()).get("") is None)
check("K7d K4c CAN GO RED: the P&L-basis figure without the term is short by exactly the money",
      round(T["expenses_pl_basis"]
            - round(T["exp_total"] + T["rep_pay"] + T["opex_off_the_sheet"], 2), 2) == NO_STORE)

section("§K8  WHETHER THE NO-STORE DOLLAR BOOKS HAS ONE HOME, AND BOTH READERS DEREFERENCE IT")
# Found by MEASURING §K's first fix on production: booking the cell unconditionally closed Cellfonz
# R Us October to 2c and pushed SEPTEMBER out by 54c, because the P&L withholds the cell where the
# sheet already holds a real payroll figure. The two readers were asking different questions about
# one dollar — the P&L "is there an entered payroll figure", the labour path "did anything get
# suppressed". *A shared plan is not a shared decision: two readers can dereference one plan and
# still each apply their own rule to it.*
from app.modules.commcalc import labour_coverage as lc                          # noqa: E402
from app.modules.commcalc import labour_actuals as la                           # noqa: E402

LA_SRC = open(os.path.join(HERE, "app/modules/commcalc/labour_actuals.py"), encoding="utf-8").read()
COA_SRC = open(os.path.join(HERE, "app/modules/account/coa.py"), encoding="utf-8").read()

# AN ABSENT HOME IS A VERDICT, NOT A TRACEBACK (the same discipline `_totals` keeps above): a
# traceback tells a reader the subject is broken without telling them which claim failed. So the
# home is probed once, every claim that needs it reports FAIL when it is missing, and the two
# stand-ins below keep the rest of the section readable instead of aborting it.
_HOME = getattr(lc, "unattributed_booking", None)
_HAS_HOME = callable(_HOME)


def _decide(plan, rows, names, **kw):
    """The home's answer, or the shape of one that fails every claim when the home is absent."""
    if not _HAS_HOME:
        return {"books": None, "amount": None, "booked": None, "withheld": None, "why": ""}
    return _HOME(plan, rows, names, **kw)


def _exists(rows, names):
    _f2 = getattr(lc, "entered_payroll_exists", None)
    return _f2(rows, names) if callable(_f2) else None


check("K8a the decision has a home", _HAS_HOME)
check("K8b the GP labour path DEREFERENCES it",
      "unattributed_booking(" in LA_SRC)
check("K8c …and restates neither condition of its own",
      not re.search(r"if not _plan\[.suppressed.\]:", LA_SRC))
check("K8d the P&L DEREFERENCES it",
      "unattributed_booking(" in COA_SRC)
check("K8e …and no longer books the cell on its own `has_payroll_gross` branch",
      not re.search(r'elif _cw:\s*\n\s*add\("wages", None, _cw\)', COA_SRC))
check("K8f the source keys that mean 'an exact gross' are named ONCE, in the home",
      len(re.findall(r'"payroll_gross"', COA_SRC)) <= 1,
      re.findall(r'.{0,40}"payroll_gross".{0,20}', COA_SRC))

_VOCAB = {"payroll_names": [SALARY]}
_ACT = {"halves": [la.SALARY], "measured": {la.SALARY: True},
        "by_half_store": {la.SALARY: {"": NO_STORE, "S-1": 10.0}}}
_ENTERED = [{"store_code": "S-9", "expense_name": SALARY, "amount": 500.0}]
_agree = True
for _ent in ([], _ENTERED):
    _plan = la.salary_fill_plan(_ACT, _VOCAB, _ent)
    _want = _decide(_plan, _ent, _VOCAB["payroll_names"])["books"]
    _got = any(not str(r["store_code"]).strip()
               for r in la.as_expense_rows(_ACT, _VOCAB, _ent, halves=[la.SALARY]))
    _agree = _agree and (_got is _want)
check("K8g PARITY: the labour rows book the cell exactly when the home says to, both ways",
      _HAS_HOME and _agree)
check("K8h an entered payroll figure withholds it — the September shape",
      not any(not str(r["store_code"]).strip()
              for r in la.as_expense_rows(_ACT, _VOCAB, _ENTERED, halves=[la.SALARY])))
check("K8i …and none books it — the October shape",
      any(not str(r["store_code"]).strip()
          for r in la.as_expense_rows(_ACT, _VOCAB, [], halves=[la.SALARY])))
check("K8j A ZERO PLACEHOLDER is not an entered figure (the guard the P&L has always kept)",
      _exists([{"expense_name": SALARY, "amount": 0.0}], [SALARY]) is False)
check("K8k …a NEGATIVE correction is one, because money was keyed either way",
      _exists([{"expense_name": SALARY, "amount": -25.0}], [SALARY]) is True)
check("K8l NEVER SILENT: a withheld cell carries its amount and its reason",
      f"{NO_STORE:,.2f}" in _decide(
          {"unattributed_amount": NO_STORE, "suppressed": []}, _ENTERED, [SALARY])["why"])
check("K8m A WITHHELD CELL NEVER COSTS A STORE ITS OWN LABOUR",
      ("S-1", 10.0) in sorted((r["store_code"], round(float(r["amount"]), 2))
                              for r in la.as_expense_rows(_ACT, _VOCAB, _ENTERED,
                                                          halves=[la.SALARY])))

print("\n" + "=" * 78)
print("RESULT: %d passed, %d failed" % (P, F))
print("=" * 78)
sys.exit(1 if F else 0)
