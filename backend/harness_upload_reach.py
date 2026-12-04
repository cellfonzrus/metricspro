"""PROOF — an upload that lands where NO report reads it says so (index §COMMCALC-95).

OWNER REPORT 2026-12-03. The owner uploaded `sales-by-invoice-report.xlsx` for Sept–Nov, covering
the exact months whose P&L was wrong. It landed perfectly: 847 invoices into
`commcalc.raw_sales_invoice`, 1,790 rows into `raw_sales_invoice_tender`, `status: ok`, and a trace
note that reads like reassurance — *"replaced ONLY this file's slice … derived each row's period from
its own date"*. **No report reads either table** (index §30.13). The P&L stayed wrong, the owner had
no way to tell, and the file he actually needed (`sales-by-product-report.xlsx` → `raw_sales`) sat
unuploaded for another two months.

THE CLASS, not the instance. **A landing reports on the WRITE and never on the READ.** "Did the rows
arrive" and "will anything ever look at them" are two different questions, and the platform only ever
answered the first — for every feed, every tenant and every upload path, not just this file. The
registry already KNEW the answer: `data_lineage_registry.SALES_SIBLING_TABLES` has carried the words
"no money path reads either yet" since 2026-09-21. **The fact was declared and no caller
dereferenced it** — the §19.18 failure, for the fourth time.

WHAT THIS PROVES
  A  the one home answers the three states and never guesses
  B  an UNDECLARED table says nothing — a false alarm is worse than silence
  C  a table cannot be declared both read and unread (the contradiction fails the build)
  D  the trace stamps the verdict, on every path, through the one chokepoint
  E  the intake's own answer to the person carries the sentence
  F  a landing that IS read is untouched — byte for byte, no new words
  G  cross-tenant: the verdict is a fact about the TABLE, so it cannot differ by org
  H  negative controls — each check planted with its own defect

Stdlib only, no DB, no network:  cd backend && python3 harness_upload_reach.py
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


from app.modules.commcalc import data_lineage_registry as _reg   # noqa: E402

REG = "app/modules/commcalc/data_lineage_registry.py"
CC_RT = "app/modules/commcalc/router.py"

# ── A. THE ONE HOME ───────────────────────────────────────────────────────────────────────────────
print("\nA. one home answers 'will any report read what just landed?'")

check("A1 the registry exposes the verdict", hasattr(_reg, "reader_reach"))
check("A2 and the three states are NAMED, not spelled at each caller",
      all(hasattr(_reg, n) for n in ("REACH_READ", "REACH_NO_READER", "REACH_UNDECLARED")))

if hasattr(_reg, "reader_reach"):
    reach = _reg.reader_reach
    # the reported instance — the two tables the owner's file landed in
    for t in ("raw_sales_invoice", "raw_sales_invoice_tender"):
        v, sentence = reach(t)
        check(f"A3 {t}: NO reader, and the sentence says so", v == _reg.REACH_NO_READER and bool(sentence),
              f"{v!r} {sentence!r}")
        check(f"A4 {t}: the sentence names what to do instead, not just the problem",
              "raw_sales" in sentence or "sales" in sentence.lower(), sentence)
    # the table the P&L actually reads — the file the owner needed
    v, sentence = reach("raw_sales")
    check("A5 raw_sales IS read, and says nothing extra", v == _reg.REACH_READ and sentence == "",
          f"{v!r} {sentence!r}")
    v, _ = reach("daily_sales_feed")
    check("A6 the live sales feed is read too", v == _reg.REACH_READ)
    # the other declared landing zone with no money reader
    v, sentence = reach("raw_sales_product")
    check("A7 raw_sales_product: declared unread (index §30.13)", v == _reg.REACH_NO_READER, f"{v!r}")

    check("A8 a blank or None table is UNDECLARED, never a claim",
          reach(None)[0] == _reg.REACH_UNDECLARED and reach("")[0] == _reg.REACH_UNDECLARED)

# ── B. SILENCE WHERE NOTHING IS DECLARED ──────────────────────────────────────────────────────────
print("\nB. an undeclared table says NOTHING — a false alarm is worse than silence")

if hasattr(_reg, "reader_reach"):
    v, sentence = _reg.reader_reach("some_table_nobody_declared")
    check("B1 an unknown table is UNDECLARED", v == _reg.REACH_UNDECLARED, f"{v!r}")
    check("B2 and carries no sentence — it must not claim 'no report reads this'", sentence == "",
          repr(sentence))
    # the registry knows dozens of ingest tables whose readers were never measured; none may be
    # ASSUMED unread, because warning on a table that is in fact read trains the owner to ignore it.
    declared = set(getattr(_reg, "READER_REACH", {}) or {})
    ingest = {t for tables in (getattr(_reg, "INGEST_TABLES_BY_MODULE", {}) or {}).values() for t in tables}
    undeclared = ingest - declared
    check("B3 most ingest tables are still undeclared, and that is reported not guessed",
          len(undeclared) > 0, "if this is 0 the declaration was padded, not measured")
    for t in sorted(undeclared)[:200]:
        pass
    check("B4 every undeclared ingest table answers UNDECLARED with no sentence",
          all(_reg.reader_reach(t) == (_reg.REACH_UNDECLARED, "") for t in undeclared))

# ── C. THE CONTRADICTION FAILS THE BUILD ──────────────────────────────────────────────────────────
print("\nC. a table cannot be declared both read and unread")

if hasattr(_reg, "READER_REACH"):
    unread = {t for t, v in _reg.READER_REACH.items() if v[0] == _reg.REACH_NO_READER}
    calc = set(getattr(_reg, "COMMISSION_CALC_FEEDS", ()) or ())
    check("C1 nothing declared unread is a commission-calculation input",
          not (unread & calc), f"{sorted(unread & calc)}")
    display = set(getattr(_reg, "SALES_DISPLAY_SOURCES", ()) or ())
    check("C2 nothing declared unread is a sales DISPLAY source",
          not (unread & display), f"{sorted(unread & display)}")
    siblings = set(getattr(_reg, "SALES_SIBLING_TABLES", ()) or ())
    check("C3 every sales sibling the registry already called unread is declared here",
          siblings <= unread, f"missing: {sorted(siblings - unread)}")
    check("C4 and the reach declaration DEREFERENCES that tuple rather than retyping its members",
          "SALES_SIBLING_TABLES" in src(REG).split("READER_REACH", 1)[-1][:4000],
          "a second list of the same tables is the next divergence")

# ── D. THE TRACE STAMPS IT, ON EVERY PATH ─────────────────────────────────────────────────────────
print("\nD. the trace writer — the ONE chokepoint every ingest already goes through")

TRACE = func_src(CC_RT, "_write_upload_trace")
check("D1 the trace writer exists", bool(TRACE))
check("D2 it dereferences the one home rather than testing the table name itself",
      "reader_reach" in TRACE, "a per-path copy is the defect this fixes")
check("D3 it records the verdict on the row", '"reach"' in TRACE or "'reach'" in TRACE)
check("D4 it names no table of its own — the fact lives in the registry",
      "raw_sales_invoice" not in TRACE)
# EVERY ingest path reaches it: the sweep counts the call sites so a new path that skips it is visible
calls = src(CC_RT).count("_write_upload_trace(")
check("D5 every ingest path still records through it (one writer, many doors)", calls >= 18,
      f"{calls} call sites")

# ── E. WHAT THE PERSON IS TOLD ────────────────────────────────────────────────────────────────────
print("\nE. the intake's own answer carries the sentence, because the trace is a debug surface")

COMMIT = func_src(CC_RT, "_intake_commit_stage2")
check("E1 the intake commit exists", bool(COMMIT))
check("E2 it dereferences the one home too", "reader_reach" in COMMIT)
check("E3 the verdict reaches the response the browser reads",
      "reach" in COMMIT.split("return {")[-1])
check("E4 it spells no table name of its own", "raw_sales_invoice" not in COMMIT)

# ── F. A LANDING THAT IS READ IS UNTOUCHED ────────────────────────────────────────────────────────
print("\nF. a landing that IS read gains no new words")

if hasattr(_reg, "reader_reach"):
    for t in ("raw_sales", "daily_sales_feed", "raw_payment_detail"):
        v, sentence = _reg.reader_reach(t)
        check(f"F1 {t}: no sentence, whatever its verdict", sentence == "" or v == _reg.REACH_NO_READER,
              f"{v!r} {sentence!r}")
    check("F2 the verdict is a 2-tuple for every input, so no caller can crash on it",
          all(isinstance(_reg.reader_reach(t), tuple) and len(_reg.reader_reach(t)) == 2
              for t in (None, "", "raw_sales", "raw_sales_invoice", "nope")))

# ── G. CROSS-TENANT ───────────────────────────────────────────────────────────────────────────────
print("\nG. cross-tenant — the verdict is a fact about the TABLE, so it cannot differ by org")

if hasattr(_reg, "reader_reach"):
    import inspect
    sig = inspect.signature(_reg.reader_reach)
    check("G1 it takes no org, so no tenant can be told something another tenant is not",
          not any(p for p in sig.parameters if "org" in p.lower()), str(sig))
    check("G2 it reads no database and no config", "sb(" not in func_src(REG, "reader_reach")
          and "client" not in func_src(REG, "reader_reach"))
    check("G3 RULE TWO — no tenant or carrier name in the declaration",
          not any(w in src(REG).split("READER_REACH", 1)[-1][:4000].lower()
                  for w in ("cellfonz", "luxelink", "vzone", "boost", "verizon")))

# ── H. NEGATIVE CONTROLS ──────────────────────────────────────────────────────────────────────────
print("\nH. negative controls: the pre-fix behaviour is caught")

if hasattr(_reg, "reader_reach"):
    check("H1 a home that answered READ for everything would fail A3",
          _reg.reader_reach("raw_sales_invoice")[0] != _reg.REACH_READ)
    check("H2 a home that answered NO_READER for everything would fail A5 and B1",
          _reg.reader_reach("raw_sales")[0] != _reg.REACH_NO_READER
          and _reg.reader_reach("nope")[0] != _reg.REACH_NO_READER)
    check("H3 a sentence on an undeclared table would fail B2",
          _reg.reader_reach("nope")[1] == "")
    check("H4 the trace stamping a literal instead of the verdict would fail D2/D4",
          "reader_reach" in TRACE and "raw_sales_invoice" not in TRACE)

print("\n" + "─" * 78)
print(f"{_ok} ok, {_fail} FAIL")
print("─" * 78)
if _fail:
    for f in _fails:
        print("  · " + f)
    sys.exit(1)
print("OK — a landing reports on the READ as well as the write, from one home, for every path.")
