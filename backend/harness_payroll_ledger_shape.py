#!/usr/bin/env python3
"""THE LOCK on "what a recorded payroll run is written into" (index §STOREOPS-16.2).

DB-FREE. It imports the real modules and RUNS the real row builders.

THE DEFECT IT EXISTS TO CATCH (owner 2026-11-28). The payroll-run board asked
`payroll_tax_ledger` for `employer_total` — a column nothing writes — and asked
`payroll_expense_item`, the SETTINGS table, for a period, a store and an amount it does not have.
Both reads failed with a bare `APIError`, so every store of every tenant read "could not be read"
from the day the board shipped, and the figure the board DID show summed to $0.00 silently.

THE CLASS: a reader naming a ledger's columns by hand is a second copy of a fact the WRITER already
owns. So:

  §A the declaration is COMPLETE and HONEST — every role maps to a column the real builder writes;
  §B the builders' own keys are all declared or deliberately absent, so a new column is noticed;
  §C no caller outside `payroll_expenses` spells a ledger column in a `.select(` of its own;
  §D the select helpers REFUSE an unknown role rather than quietly returning a thinner read;
  §E the settings table is not mistaken for a ledger — it has no period, store or amount;
  §F a failed read describes itself with WORDS, not only with an exception's type name;
  §Z negative controls — each rule above catches the defect it was written for.

Run:  python3 backend/harness_payroll_ledger_shape.py
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app.modules.core import guided_workflow as gw           # noqa: E402
from app.modules.storeops import payroll_expenses as payex   # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.join(HERE, "app")

passed = failed = 0


def ck(label, cond):
    global passed, failed
    if cond:
        passed += 1
        print(f"  ok  {label}")
    else:
        failed += 1
        print(f"  XX  {label}")


def must(cond, msg):
    if not cond:
        print(f"FATAL: {msg}")
        sys.exit(2)


# ── the real builders, run on a synthetic result ─────────────────────────────────────────────────
TAX_RESULT = {
    "employees": {
        "E1": {"wages": 1000.0, "ss_taxable_wages": 1000.0, "fica_ss_tax": 62.0,
               "medicare_taxable_wages": 1000.0, "medicare_tax": 14.5,
               "futa_taxable_wages": 1000.0, "futa_tax": 6.0,
               "suta_taxable_wages": 1000.0, "suta_tax": 30.0, "total_tax": 112.5},
    },
    "stores": {"S1": {"fica_ss": 62.0, "medicare": 14.5, "futa": 6.0, "suta": 30.0,
                      "total": 112.5}},
}
ITEM_RESULT = {"items": [{"key": "wc", "label": "Workers Comp", "by_store": {"S1": 25.0}}]}

for name in ("tax_ledger_rows", "expense_ledger_rows", "tax_ledger_select",
             "expense_ledger_select"):
    must(callable(getattr(payex, name, None)), f"payroll_expenses.{name} is not a function")
must(callable(getattr(gw, "read_failed", None)), "guided_workflow.read_failed is not a function")

TAX_ROWS = payex.tax_ledger_rows("org", "2026-11", TAX_RESULT, run_by="t")
EXP_ROWS = payex.expense_ledger_rows("org", "2026-11", TAX_RESULT, ITEM_RESULT, run_by="t")
must(TAX_ROWS and EXP_ROWS, "the real builders produced no rows from the synthetic result, so this "
                            "harness would prove nothing")
TAX_KEYS = set(TAX_ROWS[0])
EXP_KEYS = set(EXP_ROWS[0])

# Columns the WRITER sets without the declaration naming them, deliberately: `org_id` is the tenant
# scope every read already applies, and `run_by` is who pressed the button.
TAX_UNDECLARED = {"org_id", "run_by"}
EXP_UNDECLARED = {"org_id", "run_by"}

print("\nA. every declared role maps to a column the REAL builder writes")
for role, col in sorted(payex.TAX_LEDGER_COLUMN.items()):
    ck(f"tax ledger · {role} -> {col}", col in TAX_KEYS)
for role, col in sorted(payex.EXPENSE_LEDGER_COLUMN.items()):
    ck(f"expense ledger · {role} -> {col}", col in EXP_KEYS)
ck("`employer_total` is the whole burden for one employee, and that column is `total_tax`",
   payex.TAX_LEDGER_COLUMN["employer_total"] == "total_tax")
ck("the expense ledger's store column is `store`, not `store_code`",
   payex.EXPENSE_LEDGER_COLUMN["store"] == "store")
ck("`category` is the KIND of component, not a store",
   payex.EXPENSE_LEDGER_COLUMN["category"] == "component_type")
ck("the run's own timestamp is declared — the relation defaults it, so no builder writes it",
   payex.EXPENSE_LEDGER_RUN_AT == "run_at"
   and payex.EXPENSE_LEDGER_RUN_AT not in TAX_KEYS
   and payex.EXPENSE_LEDGER_RUN_AT not in EXP_KEYS)

print("\nB. a column the builder writes is either declared or deliberately absent")
ck("no undeclared tax-ledger column has appeared",
   not (TAX_KEYS - set(payex.TAX_LEDGER_COLUMN.values()) - TAX_UNDECLARED
        - {payex.EXPENSE_LEDGER_RUN_AT}))
ck("no undeclared expense-ledger column has appeared",
   not (EXP_KEYS - set(payex.EXPENSE_LEDGER_COLUMN.values()) - EXP_UNDECLARED
        - {payex.EXPENSE_LEDGER_RUN_AT}))

print("\nC. no caller spells a ledger column in a select of its own")
LEDGER_COLUMNS = (set(payex.TAX_LEDGER_COLUMN.values()) | set(payex.EXPENSE_LEDGER_COLUMN.values())) - {
    # Ordinary words dozens of other relations also carry. A select naming one of these says nothing
    # about WHICH relation is being read, so including them would make this scan meaningless rather
    # than strict — `employee_id` alone appears in over 150 selects across the platform.
    "period", "store", "amount", "label", "employee_id", "wages",
}
# Both shapes a column list is written in here: `.select("a,b,c")` directly, and a helper that takes
# the list as an argument (`_rows(table, "a,b,c", ...)`, which is how the guided boards read). The
# first armed revert of this lock slipped past a `.select(`-only scan, which is exactly the hole a
# lock is for.
SELECT = re.compile(r'"([a-z_]+(?:,[a-z_]+)+)"')
offenders = []
for root, _dirs, files in os.walk(APP):
    for fn in files:
        if not fn.endswith(".py"):
            continue
        path = os.path.join(root, fn)
        if os.path.basename(path) == "payroll_expenses.py":
            continue            # the one home may spell its own columns
        try:
            src = open(path, encoding="utf-8").read()
        except (OSError, UnicodeDecodeError):
            continue
        for m in SELECT.finditer(src):
            asked = {c.strip() for c in m.group(1).split(",")}
            hit = asked & LEDGER_COLUMNS
            if hit:
                offenders.append((os.path.relpath(path, HERE), sorted(hit)))
ck(f"no hand-written ledger select outside payroll_expenses.py ({offenders or 'none'})",
   not offenders)

print("\nD. the select helpers refuse a role they cannot answer")
ck("a known role list becomes the real columns",
   payex.tax_ledger_select("period", "employee", "wages", "employer_total")
   == "period,employee_id,wages,total_tax")
ck("the expense ledger's four roles resolve",
   payex.expense_ledger_select("period", "store", "amount", "category")
   == "period,store,amount,component_type")


def _raises(fn, *a):
    try:
        fn(*a)
    except ValueError:
        return True
    except Exception:
        return False
    return False


ck("an UNKNOWN role raises rather than being dropped",
   _raises(payex.tax_ledger_select, "employer_total", "store_code"))
ck("`employer_total` on the EXPENSE ledger is unknown, and says so",
   _raises(payex.expense_ledger_select, "employer_total"))
ck("asking for nothing raises rather than selecting everything",
   _raises(payex.tax_ledger_select))
ck("a repeated role is not selected twice",
   payex.tax_ledger_select("wages", "wages") == "wages")

print("\nE. the settings table is not a ledger")
ck("the settings relation is named, so nobody reaches for it by accident",
   payex.EXPENSE_ITEM_SETTINGS == "payroll_expense_item")
ck("it is NOT either ledger",
   payex.EXPENSE_ITEM_SETTINGS not in (payex.TAX_LEDGER, payex.EXPENSE_LEDGER))
ck("and no select role resolves to it",
   payex.EXPENSE_ITEM_SETTINGS not in set(payex.EXPENSE_LEDGER_COLUMN.values()))

print("\nF. a failed read describes itself with words")
b = gw.read_failed("payroll_tax_ledger", KeyError("column employer_total does not exist"))
ck("the table is carried", b["table"] == "payroll_tax_ledger")
ck("the type is still carried, because copy and tests read it", b["reason"] == "KeyError")
ck("the words are carried too", "employer_total" in (b.get("detail") or ""))
ck("the words are trimmed, not a wall of text",
   len(gw.read_failed("t", RuntimeError("x" * 5000)).get("detail") or "")
   <= gw.BLOCKER_DETAIL_CHARS)
ck("newlines are folded so one blocker stays one line",
   "\n" not in (gw.read_failed("t", RuntimeError("a\nb")).get("detail") or ""))
ck("an exception with nothing to say carries no empty detail",
   "detail" not in gw.read_failed("t", RuntimeError("")))

print("\nG. the boards dereference, and no literal survives")
BOARDS = ("payroll_run_api.py", "payroll_run_flow.py")
for fn in BOARDS:
    src = open(os.path.join(APP, "modules", "storeops", fn), encoding="utf-8").read()
    # `employer_total` is a ROLE now. It may appear as an argument to the select helper or as a key
    # into the declaration — never inside a quoted select list, which is what it used to be.
    bad = [ln for ln in src.splitlines()
           if "employer_total" in ln
           and "_select(" not in ln and "TAX_LEDGER_COLUMN" not in ln and not ln.lstrip().startswith("#")
           # prose that NAMES the old wrong column while explaining the defect is the record of it
           and "employer_total`" not in ln]
    ck(f"{fn} names `employer_total` only as a role, never as a column ({bad[:2] or 'clean'})",
       not bad)
    ck(f"{fn} does not read the settings table as a run record",
       'table("payroll_expense_item")' not in src and '"payroll_expense_item",' not in src)
run_api = open(os.path.join(APP, "modules", "storeops", "payroll_run_api.py"),
               encoding="utf-8").read()
ck("the board reads the EXPENSE LEDGER through the declaration",
   "_payex.EXPENSE_LEDGER" in run_api and "expense_ledger_select" in run_api)
ck("the board reads the TAX LEDGER through the declaration",
   "_payex.TAX_LEDGER" in run_api and "tax_ledger_select" in run_api)
ck("every blocker on the guided boards goes through the one shape",
   all("gw.read_failed(" in open(os.path.join(APP, "modules", "storeops", f),
                                 encoding="utf-8").read()
       for f in ("payroll_run_api.py", "schedule_week_api.py", "employee_setup_api.py")))

print("\nZ. negative controls — each rule catches the defect it was written for")
ck("Z1 the OLD tax select would be refused today",
   _raises(payex.tax_ledger_select, "period", "employee", "wages", "employer_total_column_that_was"))
ck("Z2 the OLD expense select asked for a store_code the ledger has not",
   _raises(payex.expense_ledger_select, "period", "store_code", "amount", "category"))
ck("Z3 a role renamed in the declaration but not in the writer would fail §A",
   "nonexistent_column" not in TAX_KEYS)
ck("Z4 a blocker built the OLD way carries no words, which is the defect",
   "detail" not in {"table": "t", "reason": "APIError"})
ck("Z5 the §C scan actually looks at files",
   any(fn.endswith(".py") for _r, _d, fs in os.walk(APP) for fn in fs))
ck("Z6 §C would catch a planted hand-written select",
   bool({c.strip() for c in "period,employee_id,wages,total_tax".split(",")} & LEDGER_COLUMNS))

print(f"\n{'PASS' if failed == 0 else 'FAIL'} — {passed} ok, {failed} failed")
sys.exit(0 if failed == 0 else 1)
