"""An uploaded sheet's CONTAINER is one question, and the custom-report door asked it again.

Owner, 2026-12-03, of a KPI report forwarded as a PDF and then uploaded by hand:
*"email forwarded to person49@example.test but in pdf form … pointed to kpi details"*.

WHAT HAPPENED, measured in production. The upload of `WZ Employee Analysis (1).pdf` under the
declared report `kpi_details` failed at 23:49 UTC with:

    400: Could not read file for 'kpi_details': This file is named like an Excel workbook but its
    content is text. Open it in Excel and save it as .xlsx, or export it as CSV, then upload that.

The file is plainly a PDF, so that sentence is not just unhelpful — it tells the operator to go and
fix a file that is not wrong.

★ THE CLASS: "which container is this payload in" had TWO answers. ★ `portal_report_pull.read_table`
answers it for every sweep and every portal adapter, BY SIGNATURE, and has read CSV, workbooks AND
PDFs since §COMMCALC-07.7. `router._read_upload_df` — the reader behind the custom-report door and
every upload that goes through it — answers it again, BY FILE EXTENSION, and knows nothing about a
PDF. The platform could read the file; the door the owner used could not.

These tests are the ones a pure test can carry: the container question, asked of real bytes made by
reportlab rather than a `b"%PDF"` stub, because a stub proves only that a prefix check fires.
"""
import io

import pytest

# reportlab is imported, NOT `importorskip`ed. It is in `requirements.txt`, which both test jobs
# install, so a missing copy is a broken environment and must be a RED — an `importorskip` would turn
# the one check that reproduces the owner's defect into a silent skip, and a gate that cannot fail is
# documentation with a stopwatch (the sibling `test_feed_declared_metrics_endpoint.py` imports it the
# same way for the same reason).
import reportlab  # noqa: F401

from app.modules.commcalc import router as R                                 # noqa: E402
from app.modules.commcalc import pdf_table as _pdf                           # noqa: E402

ROWS = [["Employee", "Activations", "Accessories"],
        ["Mailk", "31", "412.50"],
        ["Shweta", "21", "308.00"],
        ["Shakhnozakhon", "18", "265.25"]]


def _real_pdf(rows=ROWS) -> bytes:
    """A PDF with a RULED table in it — the shape `pdf_table` extracts from."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import landscape, letter
    from reportlab.platypus import SimpleDocTemplate, Table, TableStyle
    t = Table([list(r) for r in rows])
    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, colors.black)]))
    buf = io.BytesIO()
    SimpleDocTemplate(buf, pagesize=landscape(letter)).build([t])
    return buf.getvalue()


def _xlsx(rows=ROWS) -> bytes:
    import openpyxl
    wb = openpyxl.Workbook()
    for r in rows:
        wb.active.append(list(r))
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ── 1. ★ the reported defect ★ ───────────────────────────────────────────────────────────────────
def test_an_uploaded_pdf_is_read_into_rows_like_any_other_sheet():
    df = R._read_upload_df(_real_pdf(), "WZ Employee Analysis (1).pdf")
    assert list(df.columns)[:3] == ["Employee", "Activations", "Accessories"]
    assert len(df) == 3
    assert "Mailk" in set(df.iloc[:, 0])


def test_the_container_is_decided_by_SIGNATURE_not_by_the_name_on_the_file():
    """A PDF saved with the wrong extension still reads — and a workbook named .pdf does too.

    The extension is what the operator's mail client happened to write. The bytes are the fact.
    """
    df = R._read_upload_df(_real_pdf(), "kpi-export.xlsx")
    assert len(df) == 3, "a PDF named .xlsx is still a PDF"
    df2 = R._read_upload_df(_xlsx(), "kpi-export.pdf")
    assert len(df2) == 3, "a workbook named .pdf is still a workbook"


def test_a_pdf_with_no_readable_table_says_what_to_do_instead_of_blaming_excel():
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    c.drawString(80, 700, "Employee KPI summary — no table rules in this document")
    c.save()
    with pytest.raises(Exception) as e:
        R._read_upload_df(buf.getvalue(), "scan.pdf")
    msg = str(e.value)
    # The one home's own sentence, which DOES suggest asking for Excel or CSV instead — honest
    # advice for a PDF nothing can read. What must never appear is the workbook reader's sentence,
    # which tells the operator to open and re-save a file that is not broken.
    assert msg == _pdf.NO_TABLE_NOTE, msg
    assert "named like an Excel workbook" not in msg
    assert "save it as .xlsx" not in msg


# ── 2. the one home is DEREFERENCED, never copied ────────────────────────────────────────────────
def test_the_reader_asks_the_one_home_and_keeps_no_signature_of_its_own():
    """Asked of the SYNTAX TREE, never of the source text.

    The first spelling of this searched the function's text for `%PDF` — and went red on the
    docstring that explains why there must not be one. A control a comment can break is as wrong as
    one a comment can satisfy (§CORE-57's scar, the other way round). A CALL and a STRING LITERAL are
    facts the tree holds exactly.
    """
    import ast
    src = open("app/modules/commcalc/router.py", encoding="utf-8").read()
    fn = next(n for n in ast.walk(ast.parse(src))
              if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
              and n.name == "_read_upload_df")
    called = {getattr(c.func, "id", getattr(c.func, "attr", None))
              for c in ast.walk(fn) if isinstance(c, ast.Call)}
    assert "looks_like_pdf" in called, "the PDF question is asked of pdf_table, not re-derived"
    assert "looks_like_workbook" in called, "and the workbook question of xlsx_tolerant"
    literals = [n.value for n in ast.walk(fn)
                if isinstance(n, ast.Constant) and isinstance(n.value, (str, bytes))]
    body_only = [v for v in literals if v is not ast.get_docstring(fn)]
    assert not [v for v in body_only
                if (v[:4] == b"%PDF" if isinstance(v, bytes) else v.startswith("%PDF"))], \
        "a second copy of the signature is a future divergence"


def test_the_two_shapes_that_already_worked_are_untouched():
    assert len(R._read_upload_df(_xlsx(), "kpi.xlsx")) == 3
    csv = b"Employee,Activations\nMailk,31\nShweta,21\n"
    assert len(R._read_upload_df(csv, "kpi.csv")) == 2
