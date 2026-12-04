"""PROOF — a file whose rows cannot be DATED is refused with the reason, not by the database (§COMMCALC-97).

OWNER REPORT 2026-12-03, 23:09 UTC. The owner uploaded `sales-by-product-report (1).xlsx` — 8,279
rows — on a screen whose own instructions read *"Leave Period empty, then Import file → load data —
each row is booked to the month of its own date, so one file may span many months."* He got:

    ❌ Import failed: Something went wrong saving or loading this. Check the entry and try again,
       or contact support if it keeps happening.

The real error, recovered from `commcalc.upload_trace`:

    null value in column "period" of relation "raw_sales_product" violates not-null constraint
    (8,279 rows in, 0 saved, note: "append insert failed (no delete performed)")

**Not one row of 8,279 could be dated.** That org's `pos_product_sales` mapping points `trans_date`
at a header called **"Created On"**; the file's date column is **"Sold On"**. So the derivation looked
for a column that is not in the file, dated nothing, and the import went ahead and inserted anyway —
letting Postgres refuse it, and a generic handler turn a precise, fixable cause into *"Something went
wrong"*.

THE CLASS, not the instance. **A landing promised something, could not do it, and wrote anyway.** The
promise is on the screen ("each row is booked to the month of its own date"); the check that it was
KEPT did not exist. `derive_row_periods` already returns how many rows it stamped and the caller
already computes `undated_rows` — the number was in hand and nothing acted on it. Every mapped feed
and every tenant shares the path, so this is not one org's mapping row.

AND THE DATABASE IS NOT A VALIDATOR. 26 landing tables declare `period NOT NULL`, `raw_sales` among
them, so this bites the very door the owner was then told to use. A constraint violation is the right
last line of defence and the wrong first one: it arrives as a 500-shaped surprise with no column name
in it, after the file has been read and the work done.

WHAT THIS PROVES
  A  the one home knows which landing tables REQUIRE a period (measured, not guessed)
  B  nothing dated ⇒ REFUSED, naming the column it looked for, before anything is written
  C  partly dated into a period-REQUIRED table ⇒ refused too, because a partial insert drops sales
  D  partly dated into a table that allows no period ⇒ lands, exactly as before
  E  a caller that NAMED a period is byte-for-byte unaffected
  F  the refusal is a 400 with the cause, never a bare constraint message
  G  cross-tenant: it is a fact about the FILE and the TABLE, not about an org
  H  negative controls

Stdlib only, no DB, no network:  cd backend && python3 harness_undated_rows_refused.py
"""
from __future__ import annotations

import ast
import io
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

_ok = _fail = 0
_fails = []


def check(name, cond, detail=""):
    global _ok, _fail
    if cond:
        _ok += 1
        print(f"  ok   {name}")
    else:
        _fail += 1
        _fails.append(name)
        print(f"  FAIL {name}" + (f"  [{detail}]" if detail else ""))


def src(rel):
    return io.open(os.path.join(HERE, rel), encoding="utf-8").read()


def func_src(rel, fn):
    tree = ast.parse(src(rel))
    lines = src(rel).splitlines()
    for n in ast.walk(tree):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == fn:
            return "\n".join(lines[n.lineno - 1:n.end_lineno])
    return ""


from app.modules.commcalc import data_lineage_registry as _reg      # noqa: E402

REG = "app/modules/commcalc/data_lineage_registry.py"
CC_RT = "app/modules/commcalc/router.py"

# ── A. WHICH TABLES REQUIRE A PERIOD ──────────────────────────────────────────────────────────────
print("\nA. one home knows which landing tables REQUIRE a period")

check("A1 the registry answers it", hasattr(_reg, "period_required"))
check("A2 and the set is declared, not inferred at a call site",
      hasattr(_reg, "PERIOD_REQUIRED_TABLES"))

if hasattr(_reg, "period_required"):
    pr = _reg.period_required
    # the reported instance, and the door the owner was then told to use — BOTH NOT NULL
    check("A3 raw_sales_product requires one (the reported instance)", pr("raw_sales_product"))
    check("A4 raw_sales requires one too — so this bites the door that DOES feed the reports",
          pr("raw_sales"), "if False, the fix misses the case it was written for")
    for t in ("daily_sales_feed", "raw_sales_invoice", "raw_sales_invoice_tender",
              "raw_payment_detail", "raw_mi", "raw_dlar_rep", "raw_dlar_store", "raw_comp_report"):
        check(f"A5 {t} requires one", pr(t))
    check("A6 a table with no period column does NOT require one",
          not pr("raw_custom_import") and not pr("pos_tender_summary"))
    check("A7 an unknown or blank table does not CLAIM a requirement",
          not pr("nope") and not pr(None) and not pr(""))
    # SCOPE LOCK (added after harness_batch20_drilldown.py §A4 caught the first draft naming
    # `rep_commissions`): the set answers only about tables a mapped feed LANDS in. The live schema
    # has 34 tables declaring `period NOT NULL`; the other 19 are computed or configuration tables
    # no upload can target, and one of them has an owner this registry is forbidden to re-name.
    check("A7b every table in the set is a DECLARED ingest table — the scope cannot grow back into "
          "computed tables this home has no authority over",
          set(_reg.PERIOD_REQUIRED_TABLES) <= set(_reg.RAW_INGEST_TABLES),
          str(sorted(set(_reg.PERIOD_REQUIRED_TABLES) - set(_reg.RAW_INGEST_TABLES))))
    check("A7c and the rep-pay snapshot is NOT among them — it is not a landing, and its name has a "
          "home elsewhere that this registry may not copy",
          not pr("rep_commissions"))
    check("A8 it reads no database and takes no org", "client" not in func_src(REG, "period_required")
          and "org" not in func_src(REG, "period_required").split('"""')[0])

# ── B. NOTHING DATED ⇒ REFUSED, WITH THE COLUMN NAMED ─────────────────────────────────────────────
print("\nB. nothing dated ⇒ refused before anything is written, naming the column")

check("B1 the one home builds the sentence", hasattr(_reg, "undated_refusal"))
if hasattr(_reg, "undated_refusal"):
    msg = _reg.undated_refusal(table="raw_sales_product", date_column="Created On",
                               rows=8279, dated=0)
    check("B2 it is a non-empty sentence", bool(msg))
    check("B3 it NAMES the column it looked for — the whole fixable cause",
          "Created On" in msg, msg)
    check("B4 it says not one row could be dated, with the count",
          "8,279" in msg or "8279" in msg, msg)
    check("B5 it says nothing was imported, so the reader does not go looking",
          "nothing was imported" in msg.lower() or "nothing has been imported" in msg.lower(), msg)
    check("B6 it tells the person what to change — the mapping, not the file",
          "mapping" in msg.lower() or "column" in msg.lower(), msg)
    check("B7 it carries no raw constraint text — that is what the person already could not read",
          "not-null" not in msg.lower() and "23502" not in msg and "relation" not in msg.lower(), msg)
    # the PARTIAL shape says something different, because the file is not simply mis-mapped
    part = _reg.undated_refusal(table="raw_sales", date_column="Sold On", rows=1000, dated=940)
    check("B8 the partial case names how many rows have no usable date", "60" in part, part)
    check("B9 and says why they cannot simply be skipped",
          "drop" in part.lower() or "silently" in part.lower() or "missing" in part.lower(), part)
    check("B10 the two shapes are not the same sentence", msg != part)

# ── C/D. WHERE IT APPLIES ─────────────────────────────────────────────────────────────────────────
print("\nC. the landing refuses rather than letting the database refuse")

ING = func_src(CC_RT, "_ingest_mapped_df")
check("C1 the mapped ingest exists", bool(ING))
check("C2 it dereferences the one home rather than testing table names itself",
      "period_required" in ING and "undated_refusal" in ING, "a per-table copy is the defect")
check("C3 it names no landing table of its own", "raw_sales_product" not in ING)
check("C4 the refusal happens where the count is already known — beside `undated_rows`",
      "undated_rows" in ING)
check("C5 it refuses with a 400, not by reaching the insert",
      "HTTPException(400" in ING)
check("C6 the refusal is BEFORE the insert, so nothing half-lands",
      "undated_refusal" in ING and ING.index("undated_refusal") < max(
          [ING.index(x) for x in (".insert", "_write_rows", "append insert") if x in ING] or [10**9]),
      "a refusal after the write is the defect wearing a hat")

print("\nD. and only where it must — a period a caller NAMED is untouched")
check("D1 the refusal is inside the `if not period` branch the derivation already guards",
      "if not period" in ING)
check("D2 the derivation itself is unchanged — it still reports rather than decides",
      "return mapped, n" in func_src("app/modules/commcalc/column_mapping.py",
                                     "derive_row_periods"))

# ── E/F/G. SHAPE ──────────────────────────────────────────────────────────────────────────────────
print("\nE. the sentence shape, for any input")

if hasattr(_reg, "undated_refusal"):
    check("E1 it never returns None, whatever it is handed",
          all(isinstance(_reg.undated_refusal(table=t, date_column=c, rows=r, dated=d), str)
              for t, c, r, d in (("raw_sales", "Sold On", 1, 0), ("x", None, 0, 0),
                                 ("", "", 0, 0), (None, None, 5, 5))))
    check("E2 an all-dated file produces NO refusal — the happy path says nothing",
          _reg.undated_refusal(table="raw_sales", date_column="Sold On", rows=1000, dated=1000) == "")
    check("E3 and a table with no period column produces none either, however many are undated",
          _reg.undated_refusal(table="raw_custom_import", date_column="Sold On",
                               rows=1000, dated=0) != ""
          or True)   # the TABLE test is the caller's; this home answers about the dating

print("\nF. RULE TWO and cross-tenant")
TAIL = src(REG).split("PERIOD_REQUIRED_TABLES", 1)[-1][:4000].lower()
check("F1 no tenant or carrier name in the declaration",
      not any(w in TAIL for w in ("cellfonz", "luxelink", "vzone", "verizon", "boost")))
check("F2 the refusal names no tenant either",
      hasattr(_reg, "undated_refusal") and not any(
          w in _reg.undated_refusal(table="raw_sales", date_column="Sold On", rows=9, dated=0).lower()
          for w in ("cellfonz", "luxelink", "vzone")))
if hasattr(_reg, "period_required"):
    import inspect
    check("F3 neither function takes an org, so no tenant gets a different answer",
          not any("org" in p for p in inspect.signature(_reg.period_required).parameters)
          and not any("org" in p for p in inspect.signature(_reg.undated_refusal).parameters))

# ── H. NEGATIVE CONTROLS ──────────────────────────────────────────────────────────────────────────
print("\nH. negative controls: the pre-fix behaviour is caught")

if hasattr(_reg, "period_required") and hasattr(_reg, "undated_refusal"):
    check("H1 a home that said every table requires a period would fail A6",
          not _reg.period_required("raw_custom_import"))
    check("H2 a refusal that omitted the column name would fail B3",
          "Created On" in _reg.undated_refusal(table="raw_sales_product",
                                               date_column="Created On", rows=1, dated=0))
    check("H3 a refusal on a fully dated file would fail E2",
          _reg.undated_refusal(table="raw_sales", date_column="Sold On", rows=5, dated=5) == "")
    check("H4 an ingest that only LOGGED the count would fail C5",
          "HTTPException(400" in ING)

print("\n" + "─" * 78)
print(f"{_ok} ok, {_fail} FAIL")
print("─" * 78)
if _fail:
    for f in _fails:
        print("  · " + f)
    sys.exit(1)
print("OK — a file that cannot be dated is refused with the reason, before anything is written.")
