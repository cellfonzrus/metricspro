#!/usr/bin/env python3
"""§COMMCALC-07.9 — "WHICH CONTAINER IS THIS UPLOAD IN" IS ONE QUESTION, ASKED OF THE BYTES.

DB-FREE. Pure AST over the shipped source: no import of the app package, no network, no database.

THE DEFECT THIS REPRODUCES (owner 2026-12-03, verbatim: *"email forwarded to person49@example.test but
in pdf form … pointed to kpi details"*). The KPI report was forwarded as a PDF and then uploaded by
hand under the declared report `kpi_details`. Measured in production, the upload of
`WZ Employee Analysis (1).pdf` failed at 23:49 UTC with:

    This file is named like an Excel workbook but its content is text. Open it in Excel and save it
    as .xlsx, or export it as CSV, then upload that.

★ THE CLASS: the question had TWO answers and they disagreed. ★
`portal_report_pull.read_table` answers "which container is this payload in" BY SIGNATURE for every
sweep and portal adapter, and has read CSV, workbooks AND PDFs since §COMMCALC-07.7.
`router._read_upload_df` — the reader behind the custom-report door the owner used — answered it
again BY FILE EXTENSION and knew nothing of a PDF. So the platform could read his file and the door
he used could not, and the sentence it gave him told him to repair a file that was not wrong.

WHAT THIS LOCK HOLDS
 §A the two upload readers DEREFERENCE the signature homes and keep no copy of a magic number;
 §B a reader that can answer "PDF" must also answer the NO-TABLE case from the one home's sentence,
    never with the workbook reader's "open it in Excel" advice;
 §C the doors that still decide a container from a FILENAME are a DECLARED, REASONED LEDGER that may
    only SHRINK — the §CORE-57 pattern, because fixing ten more doors in this change would be a
    bigger defect than the one it cures, and leaving them undeclared is how this class hid.
 §Z negative controls.
"""
from __future__ import annotations

import ast
import os
import sys

PASS: list[str] = []
FAIL: list[str] = []

APP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "app")
EXTS = (".csv", ".txt", ".tsv", ".xlsx", ".xls", ".xlsm", ".pdf")


def ok(label, cond, detail=""):
    (PASS if cond else FAIL).append(label)
    print(f"  {'PASS' if cond else 'FAIL'}  {label}" + (f"   {detail}" if detail and not cond else ""))


def _functions(path):
    src = open(path, encoding="utf-8").read()
    return src, {n.name: n for n in ast.walk(ast.parse(src))
                 if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}


def _called(fn):
    return {getattr(c.func, "id", getattr(c.func, "attr", None))
            for c in ast.walk(fn) if isinstance(c, ast.Call)}


def _body_literals(fn):
    """Every string/bytes literal in the function EXCEPT its docstring.

    Excluding the docstring is the point. The first spelling of §A2 searched the function's source
    TEXT for `%PDF` and went red on the sentence explaining why there must not be one — a control a
    comment can BREAK, which is §CORE-57's scar inverted. A literal is a fact the tree holds.
    """
    # The docstring is excluded by NODE, never by value. `ast.get_docstring` returns a CLEANED copy
    # (dedented through `inspect.cleandoc`), so `value is not doc` is an identity test that never
    # matches and silently keeps the docstring in — which is how the first run of this file reported
    # both readers as carrying their own PDF sentence. The node is the fact.
    doc_node = (fn.body[0].value if (fn.body and isinstance(fn.body[0], ast.Expr)
                                     and isinstance(getattr(fn.body[0], "value", None), ast.Constant)
                                     and isinstance(fn.body[0].value.value, str)) else None)
    return [n.value for n in ast.walk(fn)
            if isinstance(n, ast.Constant) and isinstance(n.value, (str, bytes)) and n is not doc_node]


def _ext_doors():
    """Every function in `app/` that decides a container from a filename EXTENSION."""
    found = {}
    for base, dirs, files in os.walk(APP):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        for f in sorted(files):
            if not f.endswith(".py"):
                continue
            path = os.path.join(base, f)
            try:
                _, fns = _functions(path)
            except SyntaxError:
                continue
            rel = os.path.relpath(path, os.path.dirname(APP))
            for name, fn in fns.items():
                for c in ast.walk(fn):
                    if not (isinstance(c, ast.Call) and getattr(c.func, "attr", "") == "endswith"):
                        continue
                    lits = []
                    for a in c.args:
                        if isinstance(a, ast.Constant) and isinstance(a.value, str):
                            lits.append(a.value)
                        elif isinstance(a, ast.Tuple):
                            lits += [e.value for e in a.elts
                                     if isinstance(e, ast.Constant) and isinstance(e.value, str)]
                    if any(l.lower() in EXTS for l in lits):
                        found[f"{rel}::{name}"] = tuple(sorted(set(lits)))
                        break
    return found


# ══════════════════════════════════════════════════════════════════════════════════════════════════
print("\n§A  the upload readers ask the SIGNATURE homes, and keep no magic number of their own")
# ══════════════════════════════════════════════════════════════════════════════════════════════════
RT = os.path.join(APP, "modules", "commcalc", "router.py")
_RSRC, RFNS = _functions(RT)

#: The readers every hand-upload door in commcalc goes through. Both, because one of two is the
#: defect with a different door number.
READERS = ("_read_upload_df", "_read_upload_grids")
for name in READERS:
    fn = RFNS.get(name)
    ok(f"A1 {name} exists", fn is not None)
    if fn is None:
        continue
    called = _called(fn)
    ok(f"A2 {name} asks pdf_table.looks_like_pdf (the PDF question's one home)",
       "looks_like_pdf" in called, sorted(called))
    ok(f"A3 {name} asks xlsx_tolerant.looks_like_workbook, so a workbook named .csv still reads",
       "looks_like_workbook" in called, sorted(called))
    ok(f"A4 {name} reads a PDF's table through pdf_table.read_rows, never its own extractor",
       "read_rows" in called, sorted(called))
    bad = [v for v in _body_literals(fn)
           if (v[:4] == b"%PDF" if isinstance(v, bytes) else v.startswith("%PDF"))]
    ok(f"A5 {name} holds NO copy of the PDF signature (a second copy is a future divergence)",
       not bad, bad)

# ══════════════════════════════════════════════════════════════════════════════════════════════════
print("\n§B  a PDF nothing can read is answered by the one home's sentence, not by Excel advice")
# ══════════════════════════════════════════════════════════════════════════════════════════════════
PDF_SRC, PDF_FNS = _functions(os.path.join(APP, "modules", "commcalc", "pdf_table.py"))
ok("B1 pdf_table declares the no-table sentence", "NO_TABLE_NOTE" in PDF_SRC)
for name in READERS:
    fn = RFNS.get(name)
    if fn is None:
        continue
    names = {n.attr for n in ast.walk(fn) if isinstance(n, ast.Attribute)}
    ok(f"B2 {name} raises the one home's NO_TABLE_NOTE on a PDF with no table",
       "NO_TABLE_NOTE" in names, sorted(names))
    lits = [v for v in _body_literals(fn) if isinstance(v, str)]
    ok(f"B3 {name} writes no sentence of its own about a PDF",
       not [v for v in lits if "pdf" in v.lower() and len(v) > 40],
       [v for v in lits if "pdf" in v.lower() and len(v) > 40])

# ══════════════════════════════════════════════════════════════════════════════════════════════════
print("\n§C  the doors that still decide by FILENAME are declared, reasoned, and may only shrink")
# ══════════════════════════════════════════════════════════════════════════════════════════════════
# WHY A LEDGER AND NOT A CLEAN BILL. Sixteen functions in `app/` branch on a filename extension.
# Three of them are not sheet readers at all, and ten are doors for ONE shape of file whose audience
# and parser were chosen for it. Teaching all ten to read a PDF in this change would be the §CORE-57
# judgement again: a reader guessed for a report nobody has asked about is worse than the defect it
# cures. So the debt is DECLARED rather than discovered — a NEW extension-only door has to be
# written into this ledger by a person, with a reason somebody can argue with.
TEXT_ONLY_IS_CORRECT = {
    # Text has no signature to test, so routing `.csv`/`.txt`/`.tsv` by extension is the right
    # answer, not debt. These are the readers that now ask a signature FIRST and fall through to it.
    "app/modules/commcalc/router.py::_read_upload_df",
    "app/modules/commcalc/router.py::_read_upload_grids",
    "app/modules/commcalc/portal_report_pull.py::read_table",
}
NOT_A_SHEET = {
    "app/modules/account/royalty_router.py::_text_of":
        "reads a PDF's TEXT, not a table — it is already the PDF branch, not a door that misses one",
    "app/modules/hr/router.py::_do_onboard_upload":
        "stores an onboarding DOCUMENT (a signed form); nothing parses rows out of it",
    # `email_sweep._is_zip_archive` was here until 2026-12-07 and its row is DELETED rather than
    # re-worded, which is what C5 asks for: the function no longer decides anything, it dereferences
    # `archive_read.looks_like_archive` (§COMMCALC-102). That one home is NOT declared here because
    # the walk does not see it as a door and a row the walk cannot find would fail C2 — it requires
    # the PK SIGNATURE before it will call anything an archive, and reads the filename only to tell
    # a workbook (which is also a PK container) from an archive to unwrap.
}
EXTENSION_ONLY: dict[str, str] = {
    "app/modules/commcalc/router.py::_upload_file_impl":
        "the built-in feed doors (daily_sales, x_report, …). Each built-in has a declared column map "
        "for a workbook or CSV shape; which of them a carrier would ever send as a PDF is the "
        "owner's call, report by report",
    "app/modules/commcalc/router.py::_intake_merchant_table":
        "onboarding intake's merchant-statement table; reached through _read_upload_grids for the "
        "grid itself, so a PDF already reads there — this branch picks the TEXT delimiter",
    "app/modules/commcalc/router.py::_ingest_ma_overview":
        "the MA Overview recon report, a single declared shape (mig 268)",
    "app/modules/commcalc/router.py::carrier_comm_file_extract":
        "extracts a carrier commission statement; the PDF path for statements is §ACCOUNT-08's, not "
        "this door's",
    "app/modules/commcalc/router.py::epay_upload":
        "the ePay workbook door, one declared shape",
    "app/modules/commcalc/report_pull.py::parse_export_bytes":
        "a portal EXPORT whose format the portal itself chose; the sweep's own reader handles PDFs",
    "app/modules/commcalc/email_sweep.py::fetch_new_attachments":
        "picks which ATTACHMENTS to take, which is a routing question (the filename rules) and not "
        "a parsing one — the reader downstream decides the container",
    "app/modules/closing/router.py::upload_closing":
        "the daily-closing CSV door; a closing is typed by a rep, so a PDF has no audience here yet",
    "app/modules/closing/tender_config.py::classify_sample_file":
        "classifies a SAMPLE a tenant uploads while declaring its tender columns",
    "app/modules/supply/ordering_logic.py::parse_products_upload":
        "a vendor product list; supply's own catalog reader is the PDF path (§51)",
}
DOORS = _ext_doors()
#: The platform's ceiling, so that splitting a door cannot launder its debt into two modest rows.
CEILING = 10

declared = set(TEXT_ONLY_IS_CORRECT) | set(NOT_A_SHEET) | set(EXTENSION_ONLY)
ok("C1 every extension-deciding door is declared here — a new one fails this lock",
   not (set(DOORS) - declared), sorted(set(DOORS) - declared))
ok("C2 and every declared door still exists (a stale row excuses nothing)",
   not (declared - set(DOORS)), sorted(declared - set(DOORS)))
ok("C3 every pinned door states WHY in words, not just a name",
   all(str(v).strip() for v in {**NOT_A_SHEET, **EXTENSION_ONLY}.values()),
   [k for k, v in {**NOT_A_SHEET, **EXTENSION_ONLY}.items() if not str(v).strip()])
ok(f"C4 the extension-only ledger is within its ceiling ({CEILING}) — it may only shrink",
   len(EXTENSION_ONLY) <= CEILING, len(EXTENSION_ONLY))
ok("C5 the ledger is not stale high: teaching a door the signature means DELETING its row",
   len(EXTENSION_ONLY) >= CEILING - 1, f"{len(EXTENSION_ONLY)} pinned, ceiling {CEILING} — lower it")
ok("C6 NON-VACUOUS: the walk really found the readers it is about",
   set(TEXT_ONLY_IS_CORRECT) <= set(DOORS), sorted(set(TEXT_ONLY_IS_CORRECT) - set(DOORS)))

# ══════════════════════════════════════════════════════════════════════════════════════════════════
print("\n§Z  negative controls — each goes RED when the thing it claims is removed")
# ══════════════════════════════════════════════════════════════════════════════════════════════════
_SPY = ast.parse('''
def spy(contents, filename):
    """A door that asks pdf_table nothing and carries its own signature."""
    if bytes(contents)[:4] == b"%PDF":
        return []
    if filename.endswith(".csv"):
        return []
''').body[0]
ok("Z1 ARMED: a reader carrying its own %PDF literal is caught by A5's own derivation",
   [v for v in _body_literals(_SPY)
    if (v[:4] == b"%PDF" if isinstance(v, bytes) else v.startswith("%PDF"))] != [])
ok("Z2 ARMED: and it fails A2, because it asks the one home nothing",
   "looks_like_pdf" not in _called(_SPY))
ok("Z3 CONTROL: the spy IS seen as an extension-deciding door, so C1 would report it",
   any(isinstance(c, ast.Call) and getattr(c.func, "attr", "") == "endswith"
       for c in ast.walk(_SPY)))
ok("Z4 CONTROL: a real reader's docstring mentioning %PDF does NOT trip A5",
   not [v for v in _body_literals(RFNS["_read_upload_df"])
        if isinstance(v, str) and v.startswith("%PDF")])

print("\n" + "=" * 96)
print(f"  one container question: {len(PASS)} passed, {len(FAIL)} failed")
print("=" * 96)
if FAIL:
    for f in FAIL:
        print("    FAILED: " + f)
    sys.exit(1)
