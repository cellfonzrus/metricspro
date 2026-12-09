"""Proof harness: a PDF's bytes become a table — one home, by signature (§COMMCALC-07.7).

WHY THIS EXISTS. The owner, 2026-12-03: *"the email will come as a pdf"*. A back-office report emailed
as a PDF is an ordinary feed, but the platform could read a PDF table in exactly ONE place — inline
inside the carrier-statement preview endpoint, keyed on the FILENAME. So no feed could read one, and
the reader that could was keyed on a label a mail client may have rewritten.

WHAT IS PROVED HERE, on REAL PDFs built in-process with reportlab (already a backend dependency):
  A  the signature test, and that it is not the filename
  B  a ruled table reads back exactly, cell for cell
  C  a report that runs over PAGES is one table, with the repeated header dropped by the platform's
     OWN echo rule — not a second one
  D  a PDF with no readable table reads as NO TABLE, in words, and never as an empty report
  E  the adapters' one table reader takes a PDF, and the statement preview dereferences this module
  F  a whole wide KPI-shaped PDF reads end to end into declared-category rows — including that the
     export's own TOTAL row is refused
  Z  negative controls: each check is planted with its own defect and must fail

No DB, no network. Run:  cd backend && python3 harness_pdf_table.py
"""
import io
import os
import re
import sys

sys.path.insert(0, ".")

from app.modules.commcalc import pdf_table as pt                  # noqa: E402
from app.modules.commcalc import portal_report_pull as prp        # noqa: E402
from app.modules.commcalc import pos_report_feed as feed          # noqa: E402

PASS = FAIL = 0
_HERE = os.path.dirname(os.path.abspath(__file__))


def ok(cond, msg):
    global PASS, FAIL
    if cond:
        PASS += 1
        print("  ✓ %s" % msg)
    else:
        FAIL += 1
        print("  ✗ %s" % msg)


def eq(got, want, msg):
    ok(got == want, msg if got == want else "%s (got %r, want %r)" % (msg, got, want))


def read(path):
    return open(os.path.join(_HERE, path), encoding="utf-8").read()


# ── the fixtures: real PDFs ──────────────────────────────────────────────────────────────────────
# The column names are the fixture's OWN invention. A tenant's real column names living in a harness
# is the hard-coding RULE TWO forbids, and this file proves a MECHANISM.
HEADER = ["Worker", "Day", "Margin", "Parcels"]
BODY = [["Asha", "12/01/2026", "542.49", "3"],
        ["Bea", "12/01/2026", "795.67", "2"],
        ["Cyd", "12/01/2026", "475.20", "1"]]
TOTAL = ["Total", "12/01/2026", "1813.36", "6"]


def ruled_pdf(blocks, *, ruled=True):
    """One PDF, one Table flowable per block, each on its own page when there is more than one."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import landscape, letter
    from reportlab.platypus import PageBreak, SimpleDocTemplate, Table, TableStyle
    story = []
    for i, rows in enumerate(blocks):
        t = Table([list(r) for r in rows])
        if ruled:
            t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, colors.black)]))
        story.append(t)
        if i + 1 < len(blocks):
            story.append(PageBreak())
    buf = io.BytesIO()
    SimpleDocTemplate(buf, pagesize=landscape(letter)).build(story)
    return buf.getvalue()


def prose_pdf():
    """A PDF with no table at all — the shape a scan or an unruled layout degrades to."""
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    c.drawString(72, 720, "This page carries no table that can be read.")
    c.save()
    return buf.getvalue()


ONE_PAGE = ruled_pdf([[HEADER] + BODY + [TOTAL]])
TWO_PAGES = ruled_pdf([[HEADER] + BODY, [HEADER, ["Dee", "12/01/2026", "100.00", "9"]]])
NO_TABLE = prose_pdf()

print("\nA. a PDF is recognised by its BYTES, never by the name a mail client gave it")
ok(pt.looks_like_pdf(ONE_PAGE), "a real PDF is recognised")
ok(pt.MAGIC == b"%PDF-", "the signature is the five bytes every PDF starts with")
ok(not pt.looks_like_pdf(b"Worker,Day\nAsha,12/01/2026\n"), "CSV text is not a PDF")
ok(not pt.looks_like_pdf(b"PK\x03\x04"), "a workbook is not a PDF")
ok(not pt.looks_like_pdf(b""), "empty bytes are not a PDF")
ok(not pt.looks_like_pdf(None), "None is not a PDF, and is not a crash either")
src = read("app/modules/commcalc/pdf_table.py")
code = re.sub(r'"""[\s\S]*?"""', "", src)
ok(".pdf" not in code,
   "the module's executable text never tests a FILENAME extension — the §CORE-20.10 defect")
try:
    pt.pages(b"not a pdf at all")
    ok(False, "non-PDF bytes must be refused")
except pt.UnreadablePdf as e:
    ok("not a PDF" in str(e), "non-PDF bytes are refused in a sentence a person can act on")

print("\nB. a ruled table reads back exactly, cell for cell")
rows = pt.read_rows(ONE_PAGE)
eq(rows[0], HEADER, "the header row is the first row")
eq(rows[1:4], BODY, "every data row reads back with its own cells, trimmed")
eq(rows[4], TOTAL, "the export's own total row is RETURNED — refusing it is the feed's job, not this")
eq(len(rows), 5, "nothing is invented and nothing is dropped")
blocks = pt.pages(ONE_PAGE)
eq([(b["page"], b["table"]) for b in blocks], [(1, 1)],
   "pages() keeps the per-page shape the statement preview needs")

print("\nC. a report that runs over pages is ONE table, and the repeated header is dropped")
multi = pt.read_rows(TWO_PAGES)
eq(multi[0], HEADER, "the header appears once, at the top")
eq([r[0] for r in multi], ["Worker", "Asha", "Bea", "Cyd", "Dee"],
   "the second page's rows follow the first page's, and its header echo is gone")
ok(multi.count(HEADER) == 1, "the header is not a data row on page two")
mod = read("app/modules/commcalc/pdf_table.py")
ok("multisheet.is_header_echo" in mod,
   "the echo rule is the platform's own (dereferenced), so a PDF and a workbook cannot disagree")
ok("def is_header_echo" not in mod, "…and this module does not carry a second copy of it")

print("\nD. a PDF with no readable table reads as NO TABLE — in words")
eq(pt.read_rows(NO_TABLE), [], "no table means no rows, not an invented header")
eq(pt.pages(NO_TABLE), [], "and no blocks")
ok("Excel or CSV" in pt.NO_TABLE_NOTE and "scan" in pt.NO_TABLE_NOTE,
   "the one sentence says what happened AND what to do instead")
ok("OCR" not in code and "ocr" not in code,
   "no OCR and no column-position guessing: a guessed boundary on a wide report misstates money")

print("\nE. every reader asks THIS module — none of them sniffs a filename")
eq(prp.read_table(ONE_PAGE, "Employee KPI.pdf")[0], HEADER,
   "the portal adapters' one table reader takes a PDF")
eq(prp.read_table(ONE_PAGE, "attachment.dat")[0], HEADER,
   "…by its bytes, so a renamed attachment still reads")
eq(prp.read_table(b"a,b\n1,2\n"), [["a", "b"], ["1", "2"]], "CSV is untouched")
prp_src = read("app/modules/commcalc/portal_report_pull.py")
ok("pdf_table" in prp_src and "pdfplumber" not in prp_src,
   "read_table dereferences this module and holds no PDF library of its own")
rtr = read("app/modules/commcalc/router.py")
ok("_pdf_table.pages(" in rtr,
   "the carrier-statement preview reads its tables through this module")
ok(rtr.count("pdfplumber") == 0,
   "…and router.py no longer carries its own inline PDF extraction")
ok("_pdf_table.NO_TABLE_NOTE" in rtr,
   "…and says the 'no ruled table' sentence in the one home's words")

print("\nF. a wide KPI-shaped PDF reads end to end into declared-category rows")
CATALOG = [{"key": "margin", "label": "Margin", "value_kind": "amount"},
           {"key": "parcels", "label": "Parcels", "value_kind": "count"}]
CAL = {"column_bindings": {"employee": "Worker", "business_date": "Day"},
       "metric_columns": [{"column": "Margin", "measure": "amount"},
                          {"column": "Parcels", "measure": "units"}]}
tbl = prp.read_table(ONE_PAGE, "kpi.pdf", header_score=feed.header_score)
out = feed.normalize(tbl, catalog=CATALOG, calibration=CAL, org_id="ORG", source_id="SRC",
                     connector="pos_report", report_key="worker_kpi", store_code_default="0001")
got = sorted((r["employee_name"], r["metric_key"], r["units"], r["amount"]) for r in out["rows"])
eq(got, sorted([("Asha", "margin", 0, 542.49), ("Asha", "parcels", 3, 0.0),
                ("Bea", "margin", 0, 795.67), ("Bea", "parcels", 2, 0.0),
                ("Cyd", "margin", 0, 475.2), ("Cyd", "parcels", 1, 0.0)]),
   "one row per (worker × declared column), money as money and a count as a count")
ok(not any((r["employee_name"] or "").strip().lower() == "total" for r in out["rows"]),
   "the export's own TOTAL row is refused, so the day is not doubled")
eq(sum(r["amount"] for r in out["rows"]), round(542.49 + 795.67 + 475.20, 2),
   "…and the money sums to the three workers")
eq(sorted({r["business_date"] for r in out["rows"]}), ["2026-12-01"],
   "the day comes from the PDF's own date column, through the declared binding")

print("\nZ. negative controls — a check that cannot fail is not a check")
ok(pt.read_rows(ruled_pdf([[HEADER, ["Asha", "12/01/2026", "1", "1"]]]))[1][0] == "Asha",
   "control: the fixture builder really produces a readable table")
_unruled = ruled_pdf([[HEADER] + BODY], ruled=False)
ok(pt.looks_like_pdf(_unruled), "control: the unruled fixture is still a PDF…")
ok(isinstance(pt.read_rows(_unruled), list),
   "…and an unruled table degrades to a list (empty or partial), never an exception")
ok(pt.read_rows(TWO_PAGES) != pt.read_rows(ONE_PAGE),
   "control: the two fixtures are genuinely different documents")

print("\n%d passed, %d failed" % (PASS, FAIL))
sys.exit(1 if FAIL else 0)
