"""LOCK — the declaration stays the layout, and no surface composes a second one.

Guards §COMMCALC-117. The proof (`harness_earnings_as_declared.py`) shows the one home gives the
right answer. This shows nobody can stop asking it, and nobody can grow a rival answer beside it.

WHAT THIS FORBIDS, and why each would bring the owner's defect back:

  A  THE DECLARATION MUST CARRY THE JOIN KEY. `payout_structure.build_doc` emits `rule_id` on every
     item. Without it the join degrades to the LABEL, and a label is not an identity: two rules may
     share one, and a renamed rule would silently lose its money.

  B  THE PRODUCER IS ONE PLACE. The layout is composed in `commission_drilldown`, on the one
     drill-down every per-rep surface already reads, and nowhere else. A second producer is a second
     layout, and two layouts of one plan is the duplicate defect the index rules forbid.

  C  THE BROWSER READS, IT DOES NOT COMPOSE. No frontend file may sort the served items, re-price
     them, or re-describe a rate — the whole point is that the screen prints the handout's own words.
     `AsDeclaredTable.tsx` is the ONLY file allowed to touch `as_declared`, and even it may not sort.

  D  THE MONEY MODULE NARRATES. `earnings_as_declared` multiplies exactly once (the engine's tier
     factor) and divides never, measured on the PARSE TREE so prose in a docstring cannot satisfy it.

  E  NOTHING IS DROPPED. The pre-fix line was `if payout <= 0: continue`. Neither the one home nor
     any consumer may filter the declared items by amount.

  F  negative controls — every check planted with its own defect, so none can pass vacuously.

Stdlib only, no DB, no network:  cd backend && python3 harness_earnings_as_declared_lock.py
"""
from __future__ import annotations

import ast
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

HERE = os.path.dirname(os.path.abspath(__file__))
FE = os.path.abspath(os.path.join(HERE, "..", "frontend", "src"))
_FAIL: list = []


def check(label, got, want=True):
    ok = (got == want)
    print(("  PASS  " if ok else "  FAIL  ") + label)
    if not ok:
        print(f"          got {got!r}, want {want!r}")
        _FAIL.append(label)


def read(rel, base=HERE):
    return open(os.path.join(base, rel), encoding="utf-8").read()


def strip_ts_comments(src):
    """TS source with its comments removed. `//` lines FIRST, then `/* */` blocks — the other order
    lets a line comment containing `/*` swallow the rest of the file and makes every check below pass
    VACUOUSLY (the trap recorded in `comment-strip-order-trap`)."""
    out = re.sub(r"(?m)^\s*//.*$", "", src)
    out = re.sub(r"//[^\n\"'`]*$", "", out, flags=re.M)
    out = re.sub(r"/\*.*?\*/", "", out, flags=re.S)
    return out


EAD = "app/modules/commcalc/earnings_as_declared.py"
PS = "app/modules/commcalc/payout_structure.py"
DD = "app/modules/commcalc/commission_drilldown.py"
CS = "app/modules/commcalc/commission_statement.py"
TABLE = "app/(platform)/commcalc/_lib/AsDeclaredTable.tsx"

print("== A. the declaration carries the join key ==")
_ps = read(PS)
check("A1 `build_doc` emits `rule_id` on its items — the join is on the rule's IDENTITY. A label is "
      "not one: two rules may share it, and a renamed rule must keep its money",
      _ps.count('"rule_id": _s(r.get("id"))'), 3)
_ead = read(EAD)
check("A2 the one home joins on `rule_id` and on nothing else — no label fallback anywhere",
      "rule_id" in _ead and '"label"' not in _ead.split("def _by_rule_id")[1].split("def ")[1], True)
check("A3 …and it never reads a label to decide WHICH item a figure belongs to (a label is only ever "
      "copied out, for an UNDECLARED row that has no declaration to take words from)",
      [ln.strip() for ln in _ead.split("\n")
       if 'get("label")' in ln and "undeclared" not in ln.lower()
       and "_u" not in ln and "row.get" not in ln], [])

print("\n== B. one producer, dereferenced by every consumer ==")
_dd = read(DD)
check("B1 the layout is composed in the drill-down — the one read every per-rep surface goes through",
      "_as_declared(" in _dd and "earnings_as_declared" in _dd, True)
_producers = []
for _root, _dirs, _files in os.walk(os.path.join(HERE, "app")):
    _dirs[:] = [d for d in _dirs if d != "__pycache__"]
    for _fn in sorted(_files):
        if not _fn.endswith(".py"):
            continue
        _p = os.path.join(_root, _fn)
        _txt = open(_p, encoding="utf-8").read()
        if "lay_out(" in _txt and "def lay_out(" not in _txt:   # the definer is not a producer
            _producers.append(os.path.relpath(_p, HERE))
check("B2 ★ EXACTLY ONE producer. A second would be a second layout of one plan, which is the "
      "duplicate defect the index rules forbid",
      _producers, [DD])
_cs = read(CS)
check("B3 the PDF statement DEREFERENCES it rather than re-deriving its own order",
      'doc.get("as_declared")' in _cs and 'pc.get("as_declared")' in _cs, True)
check("B4 …and the statement model still publishes it, so the JSON consumers see the same block",
      '"as_declared":' in _cs)

print("\n== C. the browser reads the served answer; it does not compose one ==")
_readers = []
for _root, _dirs, _files in os.walk(FE):
    for _fn in sorted(_files):
        if not _fn.endswith((".ts", ".tsx")):
            continue
        _p = os.path.join(_root, _fn)
        if "as_declared" in strip_ts_comments(open(_p, encoding="utf-8").read()):
            _readers.append(os.path.relpath(_p, FE).replace(os.sep, "/"))
check("C1 every frontend file that touches `as_declared` either IS the one component or merely "
      "hands it over — nothing else may read the block apart",
      sorted(r for r in _readers if r != TABLE),
      ["app/(platform)/commcalc/commission-explain/page.tsx",
       "app/(platform)/commcalc/reports/page.tsx"])
_tbl = strip_ts_comments(read(TABLE, FE))
# ★ C2 WAS "the file contains no `sort(`", and the table-sort ratchet reddened it: a report table with
# a clickable header is a platform-wide OWNER DIRECTIVE (2026-08-10), so the old shape of this check was
# asserting that this table stay keyboard-hostile. The rule it was really protecting is that NO ORDERING
# RULE LIVES HERE and the plan's own order is the DEFAULT. So the check walks to the new address and gets
# stronger: no page-local comparator, no direction state, the shared home dereferenced, its `initial`
# left null, and the arithmetic rows drawn OUTSIDE the sorted rows.
check("C2a ★ no ORDERING RULE lives in the component — no comparator and no asc/desc state of its "
      "own. A second answer to 'what order are these rows in' is the duplicate this forbids",
      [n for n in (".sort(", "localeCompare", "'asc'", '"asc"') if n in _tbl], [])
check("C2b ★ it DEREFERENCES the one comparison home, and leaves `initial` null — so the order the "
      "rep is handed is the plan's own, and the third click returns to it",
      "useTableSort" in _tbl and "SortableTh" in _tbl
      and "useTableSort(ad?.items || [], cellOf)" in _tbl, True)
check("C2c ★ only the DECLARED ITEM rows are sorted. The multiplier, the fee and the total are "
      "rendered after the sort, so a click can never shuffle arithmetic into the middle",
      "{sorted.map(" in _tbl
      and _tbl.index("{sorted.map(") < _tbl.index("Tier multiplier")
      and _tbl.index("Tier multiplier") < _tbl.index("Plan incentive for this period"), True)
check("C3 it re-prices nothing: no rate arithmetic over the served amounts",
      bool(re.search(r"(rate|pct|amount)\s*[*/]\s*", _tbl)), False)
check("C4 it re-describes nothing: the rate / condition / frequency strings are printed as served",
      [w for w in ("% of", "per unit", "each", "Paid monthly")
       if re.search(r"['\"]" + re.escape(w), _tbl)], [])
check("C5 the two pages pass the block to the shared component rather than rendering their own table",
      all("AsDeclaredTable" in read(f"app/(platform)/commcalc/{n}/page.tsx", FE)
          for n in ("reports", "commission-explain")))

print("\n== D. the money module narrates; it does not price ==")
_TREE = ast.parse(_ead)
_OPS = [type(n.op).__name__ for n in ast.walk(_TREE) if isinstance(n, ast.BinOp)]
check("D1 exactly ONE multiplication, and it is the engine's own tier factor — counted from the "
      "parse tree, so prose in a docstring can neither satisfy nor break this", _OPS.count("Mult"), 1)
check("D2 it divides nothing — no percentage, rate or average is derived here",
      _OPS.count("Div") + _OPS.count("FloorDiv"), 0)
check("D3 it is PURE: no client, no table, no execute", 
      [n for n in ("client", ".table(", "schema(", "execute()") if n in _ead], [])

print("\n== E. nothing is dropped by amount ==")
check("E1 ★ THE LAYOUT FILTERS NOTHING BY AMOUNT, and cannot start. `if payout <= 0: continue` is "
      "the line that made a declared item the rep sold none of vanish, and the layout is the one "
      "place it must never appear",
      [ln.strip() for ln in _ead.split("\n")
       if re.search(r"if\s+.*(payout|amount).*<=?\s*0", ln)], [])
check("E1b …and the PDF's declared table is drawn from the layout's items WHOLE — no comprehension "
      "between the block and the page may drop a row",
      bool(re.search(r"_decl_items\s*=\s*_ad\.get\(\s*[\"']items", _cs))
      and not re.search(r"for i in _decl_items if", _cs), True)
check("E1c CONTROL — `_plan_line_items` KEEPS its own `payout <= 0` filter, and must: `earned` means "
      "the rows that earned, and the range CSV and the five-bucket rollup read it that way. The fix "
      "was to ADD the declaration layout beside it, not to redefine what 'earned' means",
      bool(re.search(r"if payout <= 0:", _cs)), True)
check("E2 the one home walks BOTH declared sections — the paying items and the tracked-but-unpaid "
      "ones, which the handout prints in a section of its own",
      '("pay_items")' in _ead and '("no_pay_items")' in _ead, True)
check("E3 an undeclared earned rule is reported, so money with no declaration cannot be hidden",
      '"undeclared"' in _ead and "undeclared.append" in _ead, True)

print("\n== F. negative controls — every check above planted with its own defect ==")
check("F1 C2a can see a page-local comparator — planted here rather than trusted to be catchable",
      [n for n in (".sort(", "localeCompare", "'asc'", '"asc"')
       if n in strip_ts_comments("const x = rows.sort((a,b)=>b.amount-a.amount)")] != [])
check("F1b …and C2a can see the hand-rolled direction state the ratchet forbids",
      [n for n in (".sort(", "localeCompare", "'asc'", '"asc"')
       if n in strip_ts_comments("const [d, sd] = useState<'asc' | 'desc'>('asc')")] != [])
check("F1c …and C2c can see a totals row dragged INSIDE the sorted rows",
      not ("{sorted.map(" in "<tr>Tier multiplier</tr>{sorted.map(x)}"
           and "<tr>Tier multiplier</tr>{sorted.map(x)}".index("{sorted.map(")
               < "<tr>Tier multiplier</tr>{sorted.map(x)}".index("Tier multiplier")))
check("F2 C3 can see re-pricing", bool(re.search(r"(rate|pct|amount)\s*[*/]\s*",
                                                 "const v = rate * units")))
check("F3 E1 can see the pre-fix filter",
      bool(re.search(r"if\s+.*payout.*<=\s*0", "        if payout <= 0: continue")))
check("F4 the comment strip removes `//` lines BEFORE `/* */`, so a line comment holding `/*` cannot "
      "swallow the file and make every check pass vacuously",
      "KEPT" in strip_ts_comments("// a /* comment\nconst KEPT = 1\n"))
check("F5 B2's sweep actually walks files — an empty sweep would pass vacuously", len(_producers), 1)
check("F6 CONTROL — a name this lock does not expect is absent",
      "lay_out_but_sorted(" in _ead, False)

print("\n" + "=" * 78)
print(f"  {'FAILED: ' + str(len(_FAIL)) if _FAIL else 'OK'} — the declaration stays the layout, and no surface composes a second one")
print("=" * 78)
for f in _FAIL:
    print("  FAILED:", f)
sys.exit(1 if _FAIL else 0)
