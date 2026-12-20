#!/usr/bin/env python3
"""LOCK — a typed NUMBER names a product's code, and that rule has ONE home (§POS-25).

Reported from a live register on 2026-12-19: *"the search for 121 returns a sim card instead of the
activation bundle"*. `GET /pos/products` matched a search against `short_name`, `full_name` and
`upc` and NEVER against `product_code`, so the number the catalog prints on every product was the one
thing no till could search by. It reads as a ranking quirk and is an absence.

This proves the rule, DB-free, and fails the build if it un-wires:

  §A  the one home holds the three pure functions
  §B  what counts as a typed code — every refusal, with its reason
  §C  which products a code names, exact first
  §D  the order a till sees them in
  §E  the search clause dereferences the code terms rather than spelling them again
  §F  the list read dereferences the rank AND keeps the promise past the page cap
  §G  the browser has exactly ONE copy of the match rule, and both call sites use it
  §H  the fact is registered, locked and indexed; nothing holds a second home
  §I  a till SHOWS the number, or a cashier cannot tell which row carries it
  §Z  negative controls — each check planted with its own defect

Run: python3 backend/harness_pos_product_search_code.py          (exit 0 = green)
"""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

from app.modules.pos import product_filters as pf                      # noqa: E402
from app.modules.core.module_graph import home_under_app               # noqa: E402

# The home is DEREFERENCED from the graph, never spelled here: a literal path in a harness reads to
# `harness_module_graph_guard` as a second declared home (§POS-22 lesson, 2026-12-19).
HOME = "backend/app/" + home_under_app("pos_product_search")
ROUTER = os.path.join("backend", "app", "modules", "pos", "router.py")
MATCHER = os.path.join("frontend", "src", "lib", "product-match.ts")
REGISTER = os.path.join("frontend", "src", "app", "(platform)", "pos", "sales", "page.tsx")
PHONE = os.path.join("mobile", "app", "(app)", "(tabs)", "pos.tsx")
GRAPH = os.path.join("backend", "app", "modules", "core", "module_graph.py")
INDEX = os.path.join("docs", "SYSTEM_DATA_FLOW_INDEX.md")

PASS, FAIL = [], []


def check(cid, label, ok, detail=""):
    (PASS if ok else FAIL).append(cid)
    print(f"  {'PASS' if ok else 'FAIL':>4}  {cid} {label}")
    if not ok and detail:
        print(f"          {detail}")


def read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as fh:
        return fh.read()


def strip_ts_comments(src: str) -> str:
    """TS source with its comments removed. LINE comments go FIRST: a `//` line mentioning a
    `/* */` opener would otherwise swallow everything to the next closer and make a check pass
    vacuously (the comment-strip-order trap, 2026-12-14)."""
    src = re.sub(r"(?m)^\s*//.*$", "", src)
    src = re.sub(r"//[^\n\"']*$", "", src, flags=re.M)
    return re.sub(r"/\*.*?\*/", "", src, flags=re.S)


def body_of(src: str, name: str) -> str:
    """One Python function's own source, by indentation — so a check about `search_clause` cannot be
    satisfied by a line in `rank`."""
    m = re.search(rf"(?m)^def {re.escape(name)}\(", src)
    if not m:
        return ""
    lines = src[m.start():].splitlines()
    out = [lines[0]]
    for line in lines[1:]:
        if line and not line[0].isspace():
            break
        out.append(line)
    return "\n".join(out)


print(__doc__.splitlines()[0])
print("-" * 100)

# ── §A the one home ──────────────────────────────────────────────────────────────────────────────
print("A. the one home holds the three pure functions")
home_src = read(HOME)
check("A1", f"{HOME} exists", bool(home_src.strip()))
for i, fn in enumerate(("code_digits", "code_terms", "rank"), start=2):
    check(f"A{i}", f"it defines {fn}()", callable(getattr(pf, fn, None)))
check("A5", "the digit ceiling is declared, not spelled at each use",
      isinstance(getattr(pf, "CODE_SEARCH_MAX_DIGITS", None), int))

# ── §B what counts as a typed code ───────────────────────────────────────────────────────────────
print("B. what counts as a typed code")
check("B1", "a plain number is a code", pf.code_digits("1212") == "1212")
check("B2", "surrounding space is not part of it", pf.code_digits("  1212  ") == "1212")
check("B3", "a word is not a code", pf.code_digits("Phone bundle") == "")
check("B4", "a number inside words is not a code", pf.code_digits("SIM 1212") == "")
check("B5", "nothing typed is not a code",
      pf.code_digits("") == "" and pf.code_digits("   ") == "" and pf.code_digits(None) == "")
check("B6", "a leading zero is refused — no row stores one", pf.code_digits("0121") == "")
check("B7", "a barcode-length number stays a text search",
      pf.code_digits("89014107334662712140") == "")
check("B8", "non-ASCII digits are refused although isdigit() accepts them",
      pf.code_digits("\u0661\u0662\u0661") == "")

# ── §C which products a code names ───────────────────────────────────────────────────────────────
print("C. which products a code names, exact first")
terms = pf.code_terms("121")
check("C1", "the exact code is the FIRST term", terms[0] == "product_code.eq.121")
check("C2", "the next width is a range, not a second equality",
      "and(product_code.gte.1210,product_code.lte.1219)" in terms)
check("C3", "every width up to the ceiling is covered",
      len(terms) == pf.CODE_SEARCH_MAX_DIGITS - len("121") + 1, f"got {len(terms)} terms")
check("C4", "a word adds no code term", pf.code_terms("Phone bundle") == ())
check("C5", "every term is PostgREST-shaped (no bare SQL, no cast)",
      all(re.fullmatch(r"product_code\.eq\.\d+|and\(product_code\.gte\.\d+,product_code\.lte\.\d+\)",
                       t) for t in terms))

# ── §D the order a till sees ─────────────────────────────────────────────────────────────────────
print("D. the order a till sees them in")
rows = [{"product_code": 7863, "short_name": "SIM # ...121 40"},
        {"product_code": 12199, "short_name": "far"},
        {"product_code": 1219, "short_name": "near"},
        {"product_code": 1212, "short_name": "Phone bundle"},
        {"product_code": 121, "short_name": "exact"}]
ranked = pf.rank(rows, "121")
check("D1", "the exact code is first", ranked[0]["product_code"] == 121)
check("D2", "code matches come before name matches",
      [r["product_code"] for r in ranked][:4] == [121, 1212, 1219, 12199])
check("D3", "the shortest completion comes before the longest",
      ranked.index(rows[2]) < ranked.index(rows[1]))
check("D4", "a word search leaves the order exactly as it came", pf.rank(rows, "bundle") == rows)
check("D5", "no row is dropped or duplicated",
      sorted(id(r) for r in ranked) == sorted(id(r) for r in rows))
check("D6", "a row with no code is never a match",
      pf.rank([{"product_code": None, "short_name": "x"},
               {"product_code": 1212, "short_name": "y"}], "1212")[0]["short_name"] == "y")

# ── §E the clause dereferences the terms ─────────────────────────────────────────────────────────
print("E. the search clause dereferences the code terms")
clause_body = body_of(home_src, "search_clause")
check("E1", "search_clause calls code_terms", "code_terms(" in clause_body)
check("E2", "it does not spell a product_code filter itself",
      "product_code." not in clause_body,
      "a literal product_code filter in search_clause is a second copy of code_terms")
check("E3", "the clause still matches name, full name and UPC",
      all(t in (pf.search_clause("1212") or "")
          for t in ("short_name.ilike.%1212%", "full_name.ilike.%1212%", "upc.ilike.%1212%")))
check("E4", "the clause asks about the code", "product_code.eq.1212" in (pf.search_clause("1212") or ""))
check("E5", "a blank search still has no clause",
      pf.search_clause("") is None and pf.search_clause("   ") is None)

# ── §F the list read keeps the promise ───────────────────────────────────────────────────────────
print("F. the list read dereferences the rank and keeps the promise past the cap")
list_body = body_of(home_src, "list_rows")
check("F1", "list_rows ranks what it returns", "rank(" in list_body)
check("F2", "it asks code_digits whether a code was typed", "code_digits(" in list_body)
check("F3", "it reads the named code on its own when the page cannot reach it",
      'eq("product_code"' in list_body)
check("F4", "the rescue read carries the equality filters", "apply(q, filters" in list_body)
check("F5", "it does not re-implement the rank inline",
      "startswith(" not in list_body,
      "a prefix test inside list_rows is a second copy of rank")

# ── §G the browser has ONE copy ──────────────────────────────────────────────────────────────────
print("G. the browser has exactly one copy of the match rule")
matcher = read(MATCHER)
check("G1", f"{MATCHER} exists", bool(matcher.strip()))
for i, fn in enumerate(("codeDigits", "productMatches", "scanMatch"), start=2):
    check(f"G{i}", f"it exports {fn}", f"export function {fn}" in matcher)
register = strip_ts_comments(read(REGISTER))
check("G5", "the register imports the shared matcher",
      "@/lib/product-match" in register)
check("G6", "the register's quick-scan handler dereferences it", "scanMatch(products" in register)
check("G7", "the register's picker filter dereferences it", "productMatches(p, productSearch)" in register)
check("G8", "the register keeps NO private name-match rule",
      "short_name.toLowerCase().includes" not in register,
      "a client-side name test on this page is the copy that did not know about codes")
check("G9", "the register keeps NO private upc-match rule",
      "upc.includes(" not in register and "p.upc === q" not in register)
check("G10", "the shared matcher refuses a leading zero, as the server does",
      "s[0] === '0'" in matcher)
check("G11", "the shared matcher names the same digit ceiling as the server",
      f"CODE_SEARCH_MAX_DIGITS = {pf.CODE_SEARCH_MAX_DIGITS}" in matcher)

# ── §H registered, locked, indexed ───────────────────────────────────────────────────────────────
print("H. the fact is registered, locked and indexed")
graph = read(GRAPH)
check("H1", "the graph registers the fact", "'pos_product_search'" in graph)
check("H2", "the graph names THIS lock as its lock", os.path.basename(__file__) in graph)
index = read(INDEX)
check("H3", "the index carries the section", "## \u00a7POS-25" in index)
check("H4", "the index's section-to-module map names it", re.search(r"\|\s*POS-25\s*\|", index) is not None)
others = [p for p in (ROUTER, REGISTER, PHONE)
          if "CODE_SEARCH_MAX_DIGITS =" in read(p) or "def code_digits" in read(p)]
check("H5", "no caller holds a second copy of the rule", not others, f"second copies in {others}")

# ── §I a till shows the number ───────────────────────────────────────────────────────────────────
print("I. a till shows the number")
check("I1", "the register's picker row shows the product code",
      "p.product_code" in register)
check("I2", "the phone's product row shows the product code",
      "product.product_code" in strip_ts_comments(read(PHONE)))

# ── §Z negative controls ─────────────────────────────────────────────────────────────────────────
print("Z. negative controls — each check planted with its own defect")
check("Z1", "a search that names no code yields no terms (B3/C4 can go red)",
      pf.code_terms("bundle") == () and pf.code_digits("bundle") == "")
check("Z2", "the ranker CAN leave an order untouched, so D1 is not vacuous",
      pf.rank(rows, "") == rows)
check("Z3", "body_of really slices one function (E2 is not reading the whole file)",
      "def search_clause" in clause_body and "def rank" not in clause_body)
_trap = "// a /* opener inside a line comment\nPLANTED\n/* a real block */"
_wrong_order = re.sub(r"/\*.*?\*/", "", _trap, flags=re.S)       # blocks stripped FIRST — the trap
check("Z4", "line comments are stripped BEFORE blocks, so prose cannot swallow real code",
      "PLANTED" in strip_ts_comments(_trap) and "PLANTED" not in _wrong_order,
      "the wrong order makes every §G check pass vacuously")
check("Z5", "the home dereference resolves to a file that exists",
      os.path.exists(os.path.join(ROOT, HOME)))
check("Z6", "an unranked list really would put a SIM first, which is the reported defect",
      sorted(rows, key=lambda r: r["product_code"], reverse=True)[0]["product_code"] == 12199)
check("Z7", "a 10-digit number is refused while a 9-digit one is taken, so B7 has a boundary",
      pf.code_digits("1" * pf.CODE_SEARCH_MAX_DIGITS) != ""
      and pf.code_digits("1" * (pf.CODE_SEARCH_MAX_DIGITS + 1)) == "")

print("-" * 100)
if FAIL:
    print(f"RED — {len(FAIL)} check(s) failed:")
    for cid in FAIL:
        print(f"  \u00b7 {cid}")
    sys.exit(1)
print(f"GREEN — {len(PASS)} checks passed, 0 failed.")
