"""PROOF + LOCK — THE TENDER SPLIT HAD THREE SOURCES AND EVERY ONE WAS AN UPLOAD (index §POS-27).

OWNER ASK 2026-12-19, verbatim: *"the end of the day closing at this time is not important for boost or
ttoal as this is the secondary system but for any other tenant who is unning as the promary pos the
closing report should be reconsiled with the pos sales and a proper x report and a z report be
generated with tender couns etc as a regular pos system does"*.

★ THE CLASS. ★ `closing.router.TENDER_BASES` declared where a store-day's tender split comes from and
listed three values — `x_report`, `invoice`, `x_report_else_invoice`. **Every one of them is a file
somebody uploads**, and the house default is `x_report`. So a tenant running this platform as its
primary till had nothing to declare: its closing reconciled against an X-report that would never
arrive and answered `no_pos_data` for ever. The fix is a FOURTH BASIS, not a second report — every
closing recon already reads through one resolver, so naming the register as a source reconciles the
closing against POS sales with no new comparison anywhere.

**MEASURED 2026-12-19, and reported rather than assumed:** no tenant runs this as its primary POS
today. Vzone's 4,942 `pos.sales` are `source = 'receipt_import'` — receipts scanned out of another
POS — and only 4 sales in the whole platform were ever rung on this register. One tenant declares a
basis at all (`f4f1c16e-…` = `invoice`); three read the house default. `commcalc.pos_tender_summary`
holds 14,849 X-report rows for the house org and 13,572 for LuxeLink, and **none** for Vzone.

★ AND A SECOND MEASURED DEFECT, REPORTED NOT PAPERED OVER. ★ The register has offered a **Check**
button since §POS-15 and `closing.router.tender_class("Check")` places it in NO canonical class — the
house ladder has ten and `check` is not one. `TENDER_RECON_CLASS.get(cls) or "other"` would therefore
have booked a customer's check into `other` on the authority of nobody. `register_legs` reports such
money as `unclassed`, with its key, so the figure is VISIBLE until the owner rules on which gate it
belongs to. §G is the lock that keeps it visible.

  §A  the fourth basis: declared, labelled, with NO upload behind it, and the house default unmoved
  §B  one resolver: the `pos` branch fetches neither upload leg, and the register leg is a DELEGATE
  §C  one author for the gate: the fold is `register_legs`, which dereferences `TENDER_RECON_CLASS`
  §D  the reports dereference §POS-23's sheet rather than re-deriving a tender row
  §E  the X writes nothing and the Z closes nothing — `POST /register/close` is still the only closer
  §F  ★ NOT COUNTED IS NOT ZERO ★, on the module, the endpoints and the report surface
  §G  an unplaced tender is named, never folded; and no second closing recon was added
  §H  negative controls — each lock goes RED on a planted defect

Stdlib only, DB-free: `python3 backend/harness_pos_register_report.py`.
"""
import ast
import os
import re
import sys
from app.core.source_segment import source_segment  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, ".."))

FAILS, N = [], [0]


def check(name, cond, detail=""):
    N[0] += 1
    if not cond:
        FAILS.append(name)
    print(("  ok   " if cond else "  FAIL ") + name + ("" if cond else f"  → {detail}"))


def read(rel):
    return open(os.path.join(ROOT, rel), encoding="utf-8").read()


def strip_ts_comments(src):
    """Line comments FIRST, then block comments — never the other way round (the 2026-11-29 lesson)."""
    out = re.sub(r"(?m)^[ \t]*//.*$", "", src)
    out = re.sub(r"(?<![:\w])//[^\n]*", "", out)
    return re.sub(r"/\*.*?\*/", "", out, flags=re.S)


def sql_strip(src):
    return re.sub(r"(?m)^\s*--.*$", "", src)


def py_code(src):
    """The CODE of a python source: every comment and every docstring removed.

    A lock that greps the raw file can be satisfied by its own prose and defeated by a rename — this
    harness's §G needle (`or "other"`) appears in the very docstring that explains why it is
    forbidden. `ast.unparse` of a tree with the docstrings stripped is the honest text to search.
    """
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            body = getattr(node, "body", [])
            if (body and isinstance(body[0], ast.Expr)
                    and isinstance(body[0].value, ast.Constant)
                    and isinstance(body[0].value.value, str)):
                node.body = body[1:] or [ast.Pass()]
    return ast.unparse(tree)


REPORT = "backend/app/modules/pos/register_report.py"
DAY = "backend/app/modules/pos/register_day.py"
COUNT = "backend/app/modules/pos/register_count.py"
POSR = "backend/app/modules/pos/router.py"
CLOSING = "backend/app/modules/closing/router.py"
MIG = "database/migrations/1176_closing_tender_basis_pos.sql"
PAGE = "frontend/src/app/(platform)/pos/register-reports/page.tsx"

report = read(REPORT)
day = read(DAY)
posr = read(POSR)
closing = read(CLOSING)
mig = sql_strip(read(MIG))
page = strip_ts_comments(read(PAGE))
report_code = py_code(report)
day_code = py_code(day)
closing_code = py_code(closing)
report_tree = ast.parse(report)
day_tree = ast.parse(day)
posr_tree = ast.parse(posr)
closing_tree = ast.parse(closing)


def fn(tree, name):
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            return node
    return None


def body_src(tree, src, name):
    node = fn(tree, name)
    return (source_segment(src, node) or "") if node else ""


# ── §A the fourth basis ─────────────────────────────────────────────────────────────────────────────
print("§A the fourth basis")
_bases = re.search(r"^TENDER_BASES = \(([^)]*)\)", closing, re.M)
DECLARED = tuple(x.strip().strip('"\'') for x in (_bases.group(1) if _bases else "").split(",") if x.strip())
check("A1 the declared bases are EXACTLY these four — a set, never a count (§CORE-10)",
      DECLARED == ("x_report", "invoice", "x_report_else_invoice", "pos"), DECLARED)
check("A2 `pos` carries a label a person can read",
      re.search(r'"pos":\s*"[^"]{10,}"', closing) is not None)
check("A3 ★ THE HOUSE DEFAULT DID NOT MOVE — a tenant that declared nothing reads what it read "
      "yesterday", re.search(r'^TENDER_BASIS_DEFAULT = "x_report"', closing, re.M) is not None)
_kinds = re.search(r"^TENDER_BASIS_UPLOAD_KIND = \{([^}]*)\}", closing, re.M)
check("A4 `pos` has NO upload kind — there is no file to send, which is the point of it",
      '"pos"' not in (_kinds.group(1) if _kinds else '"pos"'))
check("A5 …and the readers of that map use .get(), so an upload-less basis cannot KeyError",
      "TENDER_BASIS_UPLOAD_KIND[tb[" not in closing
      and "TENDER_BASIS_UPLOAD_KIND.get(" in closing)
check("A6 the migration widens the CHECK rather than adding a column or a table",
      "closing_tender_basis" in mig and "'pos'::text" in mig
      and not re.search(r"create (table|view)", mig, re.I))
check("A7 …and carries its own revert note", "-- REVERT:" in read(MIG))
check("A8 a basis the migration has not legalised is named, not a constraint number",
      "1176" in body_src(closing_tree, closing, "put_tender_basis"))

# ── §B one resolver ─────────────────────────────────────────────────────────────────────────────────
print("§B one resolver, one more leg")
split = body_src(closing_tree, closing, "_tender_split_by_store")
check("B1 the one resolver has a `pos` branch", 'if b == "pos":' in split)
_pos_branch = split[split.find('if b == "pos":'):split.find("xr = _xreport_rows_by_store")]
check("B2 …which fetches NEITHER upload leg — there is no file to wait for",
      "_xreport_rows_by_store" not in _pos_branch and "_invoice_tenders_by_store" not in _pos_branch)
check("B3 …and names the leg it read per store, as the other bases do",
      '"basis_by_store": {c: "pos"' in _pos_branch)
leg = body_src(closing_tree, closing, "_pos_register_tenders_by_store")
check("B4 the register leg is a DELEGATE of the POS module, not a second derivation",
      "register_day" in leg and "tenders_by_store(" in leg)
check("B5 …and it computes no gate of its own",
      "TENDER_RECON_CLASS" not in py_code("def f():\n" + "\n".join(
          "    " + ln for ln in leg.splitlines()[1:]) if leg else "def f(): pass"))
check("B6 the leg is defined exactly once", len(re.findall(r"^def _pos_register_tenders_by_store\(", closing, re.M)) == 1)
check("B7 `tenders_by_store` is defined exactly once", len(re.findall(r"^def tenders_by_store\(", day, re.M)) == 1)

# ── §C one author for the fold ──────────────────────────────────────────────────────────────────────
print("§C which gate a tender belongs to has ONE author")
check("C1 the fold lives in `register_legs` and nowhere else",
      len(re.findall(r"^def register_legs\(", report, re.M)) == 1)
check("C2 …and it dereferences the house gate rather than respelling it",
      "TENDER_RECON_CLASS" in report_code)
check("C3 the store-day leg calls it rather than folding on its own",
      "register_legs(" in body_src(day_tree, day, "tenders_by_store")
      and "TENDER_RECON_CLASS" not in day_code)
check("C4 the org's offered tenders are a REQUIRED argument of the store-day leg",
      "offered_for is None" in body_src(day_tree, day, "tenders_by_store")
      and "ask the org, never assume" in day)
_legs = fn(report_tree, "register_legs")
check("C5 `register_legs` refuses a caller that has not asked the org",
      "_require(offered)" in (source_segment(report, _legs) or ""))
for name in ("x_report", "z_report"):
    node = fn(report_tree, name)
    args = [a.arg for a in (node.args.args if node else [])]
    check(f"C6 `{name}` takes `offered` positionally with no default, so it cannot be omitted",
          args == ["offered"] and not (node.args.defaults if node else [1]))

# ── §D the reports dereference §POS-23's sheet ──────────────────────────────────────────────────────
print("§D the tender rows are §POS-23's sheet, not a second one")
check("D1 the report module dereferences `register_count`", "register_count as _rc" in report)
check("D2 …and does not build a tender row of its own",
      "'expected':" not in report_code and "'variance':" not in report_code)
check("D3 the over/short word is the sheet's own variance, not a second subtraction",
      "var = tenders['variance_total']" in report_code)
check("D4 the tolerance is the count sheet's, never a second number",
      re.search(r"^VARIANCE_TOLERANCE = _rc\.VARIANCE_TOLERANCE", report, re.M) is not None)
#: `from __future__ import annotations` is a COMPILER directive, not a dependency — §POS-23's own
#: lock excuses it by name for the same reason. Anything else would be a fact the sheet was handed.
check("D5 the count sheet still depends on nothing — §POS-23's own lock, re-asserted here because "
      "this section is the first caller that could have changed it",
      [n.module for n in ast.walk(ast.parse(read(COUNT)))
       if isinstance(n, ast.ImportFrom)] == ["__future__"]
      and not [n for n in ast.walk(ast.parse(read(COUNT))) if isinstance(n, ast.Import)])

# ── §E the X writes nothing and the Z closes nothing ────────────────────────────────────────────────
print("§E a read is a read")
for name in ("register_x_report", "register_z_report", "register_day_reports"):
    src = body_src(posr_tree, posr, name)
    check(f"E1 `{name}` writes nothing",
          not re.search(r"\.(insert|update|upsert|delete)\(", src)
          and ".rpc(" not in src, name)
check("E2 all three are GET routes", posr.count('@router.get("/register/x-report")') == 1
      and posr.count('@router.get("/register/z-report")') == 1
      and posr.count('@router.get("/register/day-reports")') == 1)
check("E3 `POST /register/close` is still the only thing that closes a register",
      posr.count("pos.close_register") >= 1
      and "close_register" not in body_src(posr_tree, posr, "register_z_report"))
check("E4 every one asks the caller's store bound (§POS-21)",
      all(("_register_session_row(" in body_src(posr_tree, posr, n)) for n in
          ("register_x_report", "register_z_report"))
      and "_span_filter(" in body_src(posr_tree, posr, "register_day_reports"))
check("E5 the session's sales are read ONCE, so the sheet and the report are the same day",
      len(re.findall(r"^def _register_sales\(", posr, re.M)) == 1
      and "_register_sales(" in body_src(posr_tree, posr, "_register_payments"))

# ── §F not counted is not zero ──────────────────────────────────────────────────────────────────────
print("§F ★ NOT COUNTED IS NOT ZERO ★")
zsrc = body_src(posr_tree, posr, "register_z_report")
check("F1 a close from before migration 1172 fills only the leg it really counted",
      "drawer_keys(" in zsrc and "closing_tenders" in zsrc)
check("F2 …and never substitutes a zero for the rest", "or 0.0}" not in zsrc and ": 0}" not in zsrc)
rsrc = body_src(posr_tree, posr, "register_day_reports")
check("F3 the report surface carries None, not 0.00, for a session nothing was counted on",
      "else None" in rsrc and '"variance_total"' in rsrc)
check("F4 the screen renders a dash for an absent figure rather than a number",
      "=== null" in page and "'—'" in page)
check("F5 …and its export column returns null for an uncounted session, so nobody can total it",
      "r.variance_total" in page and "counted_all" in page)

# ── §G the two things that must stay visible ────────────────────────────────────────────────────────
print("§G reported, not decided")
check("G1 an unplaced tender is its own figure, never swept into another gate",
      "'unclassed'" in report_code and "or 'other'" not in report_code
      and 'or "other"' not in report_code,
      "`.get(cls) or \"other\"` books a customer's check as other on the authority of nobody")
check("G2 …and it is named, so a reader can see WHICH tender",
      "'unclassed_keys'" in report_code)
check("G3 the store-day leg carries it out to the closing unchanged",
      "**legs" in body_src(day_tree, day, "tenders_by_store"))
check("G4 the screen shows it beside the gates rather than inside one",
      "unclassed" in page and "Not classed" in read(PAGE))
check("G5 NO second closing recon was added — `money_recon` already compares a declaration with "
      "whatever the one resolver returns", "def closing_recon" not in report)
check("G6 …and the `pos` basis has its own honest-empty sentence, so a reader is not sent to look "
      "for a mailbox rule that has nothing to do with them",
      "'basis') == 'pos'" in closing_code
      and "reconciles against its own register" in closing_code)

# ── §H negative controls ────────────────────────────────────────────────────────────────────────────
print("§H negative controls")
check("H1 the declared-set sweep can go red",
      tuple(x.strip().strip('"\'') for x in
            (re.search(r"^TENDER_BASES = \(([^)]*)\)", 'TENDER_BASES = ("a", "b")\n', re.M).group(1)
             ).split(",")) == ("a", "b"))
check("H2 the write sweep can go red",
      bool(re.search(r"\.(insert|update|upsert|delete)\(", "x.table('t').update({})")))
check("H3 the body reader really reads a function's own source",
      "return 7" in body_src(ast.parse("def g():\n    return 7\n"), "def g():\n    return 7\n", "g"))
check("H4 the TS comment stripper takes line comments before blocks",
      "KEEP" in strip_ts_comments("// a /* comment\nconst KEEP = 1\n")
      and "GONE" not in strip_ts_comments("/* x\nGONE\n*/\n"))
check("H5 the SQL stripper does not eat code",
      "alter" in sql_strip("-- an alter in prose\n  alter table t;\n")
      and sql_strip("-- gone\n").strip() == "")
check("H6 the import sweep can go red",
      [n for n in ast.walk(ast.parse("import os")) if isinstance(n, ast.Import)] != [])
check("H7 the fold-to-other sweep can go red",
      'or \'other\'' in py_code('def f(c):\n    """why"""\n    return M.get(c) or "other"\n'))
check("H8 py_code really removes a docstring, so a needle in prose cannot satisfy a lock",
      "why" not in py_code('def f():\n    """why not"""\n    return 1\n'))

print(f"\n{N[0] - len(FAILS)}/{N[0]} passed")
if FAILS:
    print("FAILED: " + ", ".join(FAILS))
sys.exit(1 if FAILS else 0)
