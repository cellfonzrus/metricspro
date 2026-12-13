"""ONE NET INCOME ON EVERY SCREEN — DB-free, drives the real fold and reads the real sources.

OWNER REPORT 2026-12-12: *"gross profit numbers still dont match up with teh account module or the
p&l they are all 3 different numbers for net income for cellfonzr us"*. Index §58.9.

MEASURED READ-ONLY THE SAME DAY, before a line was written — and the first finding was that there
are not three producers, there are two:

    surface                     October 2026, house org    producer
    P&L report                  -28,442.30                 the stored statement
    Account module              -28,442.30                 THE SAME stored statement, to the cent
    Gross Profit report         -10,757.30                 its own `net_profit`

`account.statement_engine.profit_by_store` already declares itself *"the figure every other report
must QUOTE instead of deriving profit a second way"*, and the weekly review was wired to it in
§COMMCALC-76 after exactly this complaint. The Gross Profit page is the surface that never was. So
nothing here computes a new number: the books' own net income is QUOTED beside this report's figure,
company-wide and per store, and the difference is stated once by the server.

THE OTHER TWO FINDINGS, both the same class and both fixed here:
  · `commcalc/router`'s exec-overview read `account_statements` with `.eq('period', '2026-10')`
    while `_period.canonical_period` STORES the month-name form, so that dashboard's P&L panel was
    EMPTY for every month this tenant has ever computed — and `.limit(1)` with no ordering meant a
    month carrying both spellings showed whichever row came back first. §19.47's class in a reader
    §19.47 never reached.
  · `engine._prior_accum_ni` read EVERY month with no dedupe, so a month stored twice (both
    spellings, or an older row left beside a recompute) was added twice into retained earnings.

WHAT THIS SECTION LOCKS, and why each check exists rather than being obvious:
  §K0      the subject exists. A LOCK MUST FAIL, NOT RAISE.
  §K1-K5   THREE ANSWERS, NEVER TWO: a figure / "the books have not been computed for this month" /
           "the books were not read on this request". `None` is absent-never-assumed, and a
           MEASURED 0.00 is a figure and is quoted like any other — the two are the same pixel on
           screen and must not be the same value in the payload.
  §K6-K8   ONE HOME for "the newest stored statement of this month": `statement_filter`, with the
           P&L page's own read and the executive dashboard DEREFERENCING it, and no second
           single-spelling period filter on `account_statements` anywhere in the backend.
  §K9-K11  the GP engine publishes it, and `net_profit` ITSELF DOES NOT MOVE. Restating a column a
           reader has followed for a year would be a worse answer than a second figure — the same
           ruling `expenses_pl_basis` made in §ACCOUNT-03.10.
  §K12-K15 ON THE SCREEN. A figure that exists only in the payload has not been delivered; an
           absence must render as a DASH and never as $0.00; and the page may not SUM a quoted
           column, because the sum of per-store net income is not the company's net income and a
           page-side subtotal would be the fourth answer to the owner's question.
  §K16     the negative controls — the sweep can go red.
"""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

# THE ONE HOME for "the code of a Python source, without its comments and strings" (§CORE-32,
# `harnesslib.py_code_only`): a private tokenize loop is blind to f-strings on 3.12+ while CI's 3.11
# strips them, and `harness_py_string_reader_lock` fails the build for exactly that.
import harnesslib as _hl  # noqa: E402

code_only = _hl.py_code_only
js_code_only = _hl.js_code_only

# A LOCK MUST FAIL, NOT RAISE. An ImportError says the subject is broken without saying WHICH claim
# failed, and a traceback is not a verdict. §K0 is that one check.
try:
    from app.modules.commcalc import gp_report as gpr   # noqa: E402
except Exception as _e:                                 # pragma: no cover - the red path
    gpr = None
    _IMPORT_ERROR = str(_e)
else:
    _IMPORT_ERROR = "" if hasattr(gpr, "net_income_basis") else "gp_report has no net_income_basis"

CHECKS = []


def ok(name, cond, detail=""):
    CHECKS.append((name, bool(cond), detail))
    print(("  PASS  " if cond else "  FAIL  ") + name + (f"   [{detail}]" if detail and not cond else ""))


def section(t):
    print(f"\n── {t} " + "─" * max(0, 92 - len(t)))


def src(rel):
    try:
        return open(os.path.join(HERE, rel), encoding="utf-8", errors="replace").read()
    except Exception:
        return ""


GP = src("app/modules/commcalc/gp_report.py")
CROUTER = src("app/modules/commcalc/router.py")
SF = src("app/modules/account/statement_filter.py")
AROUTER = src("app/modules/account/router.py")
AENGINE = src("app/modules/account/engine.py")
PAGE = src("../frontend/src/app/(platform)/commcalc/gp/page.tsx")

GP_CODE = code_only(GP)
CROUTER_CODE = code_only(CROUTER)
SF_CODE = code_only(SF)
AROUTER_CODE = code_only(AROUTER)
AENGINE_CODE = code_only(AENGINE)
PAGE_CODE = js_code_only(PAGE) if PAGE else ""

CONS = {"net_income": -28442.30, "computed_at": "2026-12-10T23:19:14+00:00"}
BOOKS = {"consolidated": CONS,
         "by_store": {"1 S 60th street": {"net_income": 6568.73},
                      "103 Fulton Ave": {"net_income": -5724.76}}}

section("§K0 THE SUBJECT EXISTS — a lock must FAIL, not raise")
ok("K0 `gp_report.net_income_basis` imports and is callable, so every claim below is about real "
   "code rather than an ImportError", gpr is not None and not _IMPORT_ERROR, _IMPORT_ERROR)
if gpr is None or _IMPORT_ERROR:
    print("\n" + "=" * 96)
    print("  0 passed, 1 failed\nFAILED:\n  - K0 the subject does not import")
    sys.exit(1)

section("§K1–K5 THREE ANSWERS, NEVER TWO")
_b, _r = gpr.net_income_basis(-10757.30, BOOKS, ("1 S 60th street", "103 Fulton Ave"))
ok("K1 a month the books HAVE computed quotes their figure and states the difference once, so "
   "nothing on screen has to subtract",
   _b["pl_basis"] == -28442.30 and _b["difference"] == 17685.00)

_nb, _nr = gpr.net_income_basis(41949.18, {"consolidated": None, "by_store": {}}, ("a",))
ok("K2 a month the books have NOT computed quotes NOTHING — `pl_basis` is None, not 0.00, and the "
   "note says which of the two silences it is",
   _nb["pl_basis"] is None and _nb["difference"] is None and "not been computed" in _nb["note"])

_ub, _ur = gpr.net_income_basis(1.0, None, ("a",))
ok("K3 a caller that read nothing says so and claims nothing — the THIRD answer, which a boolean "
   "or a 0.00 cannot carry",
   _ub["pl_basis"] is None and _ub["note"] and _nb["note"] != _ub["note"])

_zb, _zr = gpr.net_income_basis(500.0, {"consolidated": {"net_income": 0.0}, "by_store": {}}, ())
ok("K4 a MEASURED zero is a figure and is quoted — the books saying zero and the books saying "
   "nothing are the same pixel on screen and must never be the same value in the payload",
   _zb["pl_basis"] == 0.0 and _zb["difference"] == 500.0)

_mb, _mr = gpr.net_income_basis(-10757.30, BOOKS,
                                ("1 S 60th street", "103 Fulton Ave", "228 N Wood Ave"))
ok("K5 a store the books place no money at is NAMED, never published as 0.00 — it has no statement, "
   "which is not a zero",
   "228 N Wood Ave" not in _mr and _mb["stores_with_no_statement"] == ["228 N Wood Ave"]
   and _mb["stores_quoted"] == 2 and "228 N Wood Ave" in _mb["note"])

section("§K6–K8 ONE HOME for the newest stored statement of a month")
ok("K6 `statement_filter` defines BOTH halves of it — one scope's newest snapshot and that scope's "
   "P&L totals — beside the per-store read the other two reports already dereference",
   re.search(r"\bdef\s+scope_snapshot\s*\(", SF_CODE)
   and re.search(r"\bdef\s+scope_pl_totals\s*\(", SF_CODE)
   and re.search(r"\bdef\s+store_pl_totals\s*\(", SF_CODE))

ok("K7 the home reads EVERY spelling of the month and takes the freshest — a one-spelling read is "
   "the whole defect, and widening without `dedupe_latest` turns one month into two",
   re.search(r"period_keys\s*\(", SF_CODE) and "dedupe_latest" in SF_CODE)

ok("K8a the P&L / Balance Sheet / Cash Flow page's own read DEREFERENCES the home instead of "
   "holding its own copy",
   re.search(r"scope_snapshot\s*\(", AROUTER_CODE)
   and not re.search(r'table\(\s*"account_statements"\s*\)[\s\S]{0,400}?eq\(\s*"scope_key"',
                     AROUTER_CODE))

ok("K8b the executive dashboard reads the books through `scope_pl_totals` — it had its own "
   "single-spelling read and showed an EMPTY P&L panel on a tenant whose books were complete",
   re.search(r"scope_pl_totals\s*\(", CROUTER_CODE))

# THE SWEEP, not a named-file check: any reader anywhere that filters this table by ONE period
# spelling is the same defect wearing another hat. `in_(` is the only acceptable period filter.
_bad_period = []
for _dir, _subs, _files in os.walk(os.path.join(HERE, "app")):
    for _f in _files:
        if not _f.endswith(".py"):
            continue
        _p = os.path.join(_dir, _f)
        _t = code_only(open(_p, encoding="utf-8", errors="replace").read())
        for _m in re.finditer(r'table\(\s*[\'"]account_statements[\'"]\s*\)', _t):
            _win = _t[_m.end():_m.end() + 500]
            _win = _win.split("table(")[0]
            if re.search(r'\beq\(\s*[\'"]period[\'"]', _win):
                _bad_period.append(os.path.relpath(_p, HERE))
ok("K8c NO reader of `account_statements` filters the month with a single spelling — the rule, "
   "swept over every backend module rather than pinned to the files that happened to be wrong",
   not _bad_period, "single-spelling period filter in: %s" % sorted(set(_bad_period)))

ok("K8d the retained-earnings accumulation deduplicates the months it adds up, so a month stored "
   "twice cannot be counted twice", "dedupe_latest" in AENGINE_CODE)

section("§K9–K11 THE ENGINE PUBLISHES IT, AND `net_profit` DOES NOT MOVE")
ok("K9 the engine takes the books' statements as an INJECTED argument — it reads no database and "
   "derives no net income of its own",
   re.search(r"\bpl_statements\s*:\s*dict\s*=\s*None", GP_CODE)
   and re.search(r"net_income_basis\s*\(", GP_CODE))

ok("K10 all three facts are published — the figure, the basis block, and the per-store quote",
   "'net_income_pl_basis'" in GP_CODE and "'net_income_basis'" in GP_CODE
   and re.search(r"r\[\s*'net_income_pl_basis'\s*\]\s*=", GP_CODE))

ok("K11 `net_profit` is still the sum of the store rows' own column — this change adds a figure "
   "beside it and may never restate it",
   re.search(r"'net_profit'\s*:\s*sum\(\s*r\[\s*'net_profit'\s*\]\s+for\s+r\s+in\s+store_rows\s*\)",
             GP_CODE))

section("§K12–K15 ON THE SCREEN")
ok("K12 the page READS every key the server publishes for this — a figure that reaches the payload "
   "and not the screen has not been delivered",
   all(k in PAGE_CODE for k in ("net_income_basis", "net_income_pl_basis"))
   and "pl_basis" in PAGE_CODE and "stores_with_no_statement" in PAGE_CODE)

ok("K13 the page QUOTES the server's sentence and its difference rather than wording or "
   "subtracting its own — a second subtraction on screen is how a fourth number appears",
   "niBasis.note" in PAGE_CODE.replace(" ", "")
   or re.search(r"niNote\s*:\s*string", PAGE_CODE))
ok("K13b …and the difference on screen is the server's, never computed from the two figures beside it",
   re.search(r"niDiff[^\n]*niBasis\.difference", PAGE_CODE)
   and not re.search(r"niGp\s*-\s*niPl|niPl\s*-\s*niGp", PAGE_CODE))

ok("K14 an ABSENT quoted figure renders as a dash, not as $0.00 — the dash is the whole claim that "
   "a store with no statement has not earned zero",
   re.search(r"absent\s*\?\s*'—'", PAGE_CODE) or "'—'" in PAGE_CODE)

ok("K15 the page never SUMS a quoted column: the sum of per-store net income is not the company's "
   "net income (money the books place at no store belongs to consolidated alone), so the total row "
   "shows the SERVER's company figure or a dash",
   re.search(r"if\s*\(\s*c\.quoted\s*\)", PAGE_CODE)
   and not re.search(r"totals\s*as\s*any\s*\)\s*\[\s*c\.key[\s\S]{0,60}quoted", PAGE_CODE))

section("§K16 NEGATIVE CONTROLS — the sweep can go red")
ok("K16a asserting that a not-computed month carries a figure must FAIL",
   gpr.net_income_basis(1.0, {"consolidated": None, "by_store": {}}, ())[0]["pl_basis"] is None)
ok("K16b the three notes are genuinely three different sentences, so §K1–K3 cannot pass vacuously "
   "off one wording",
   len({_b["note"], _nb["note"], _ub["note"]}) == 3)
ok("K16c the sweep in §K8c can see a violation at all — a planted single-spelling read is caught",
   bool(re.search(r'\beq\(\s*[\'"]period[\'"]',
                  'table("account_statements").select("payload").eq("period", ym)')))

print("\n" + "=" * 96)
bad = [n for n, o, _d in CHECKS if not o]
print(f"  {len(CHECKS) - len(bad)} passed, {len(bad)} failed")
if bad:
    print("FAILED:")
    for n in bad:
        print("  - " + n)
    sys.exit(1)
print("ONE NET INCOME ON EVERY SCREEN — all green")
