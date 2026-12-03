"""Unit: a measure that sits in a COLUMN, and a workbook that arrives as bytes (§COMMCALC-07.7).

The pure half of the change, pinned where a reader of the code will look for it. The DB-free proof
harnesses carry the wider fixture work (`harness_pos_report_feed.py` §L–Q for the shape,
`harness_xlsx_tolerant.py` §I–J for the container, `harness_rq_ingest.py` §7 for the one-home lock);
these are the assertions that must never be allowed to drift quietly, stated one per behaviour.

WHAT IS DELIBERATELY ABSENT. There is no fixture here naming any real tenant's columns. A default
list of column names is one tenant's vocabulary wearing a house default's clothes — the 2026-10-30
class — so the mechanism is proved on invented words only.
"""
import io

import pytest

from app.modules.commcalc import feed_shape as fs
from app.modules.commcalc import portal_report_pull as prp
from app.modules.commcalc import pos_report_feed as feed
from app.modules.commcalc import xlsx_tolerant as xt

CATALOG = [{"key": "margin", "label": "Margin", "value_kind": "amount"},
           {"key": "parcels", "label": "Parcels", "value_kind": "count"},
           {"key": "either", "label": "Either", "value_kind": "both"}]
HEADER = ["Worker", "Day", "Margin", "Parcels", "Either"]


# ── the declaration decides the shape, and there is no default ───────────────────────────────────

def test_nothing_declared_reads_as_nothing_declared():
    assert feed._declared_metric_columns({}) == []
    assert feed._declared_metric_columns({"metric_columns": None}) == []


@pytest.mark.parametrize("declared,want", [
    (["A"], [{"column": "A"}]),
    ([{"column": "A", "measure": "amount"}], [{"column": "A", "measure": "amount"}]),
    ({"A": "units"}, [{"column": "A", "measure": "units"}]),
])
def test_every_shape_an_editor_could_save_is_accepted(declared, want):
    assert feed._declared_metric_columns({"metric_columns": declared}) == want


# ── a declared column is found, or it is named ────────────────────────────────────────────────────

def test_a_declared_column_resolves_to_where_it_really_is():
    res, probs = feed.resolve_metric_columns(HEADER, [{"column": "Parcels", "measure": "units"}])
    assert probs == []
    assert res[0]["index"] == HEADER.index("Parcels")
    assert res[0]["label"] == "Parcels", "the file's own header is what the match ladder is asked"


def test_the_spelling_is_normalised_the_same_way_the_matcher_normalises():
    res, _ = feed.resolve_metric_columns(["  margin "], [{"column": "MARGIN"}])
    assert [r["index"] for r in res] == [0]


def test_a_declared_column_this_export_does_not_carry_is_named():
    _, probs = feed.resolve_metric_columns(HEADER, [{"column": "Referrals", "measure": "units"}])
    assert probs == [{"column": "Referrals", "why": "this export has no such column"}]


def test_two_declarations_on_one_column_is_refused_rather_than_doubled():
    res, probs = feed.resolve_metric_columns(["Margin"], [{"column": "Margin"}, {"column": "margin"}])
    assert len(res) == 1 and probs[0]["why"] == "two declarations name the same column"


def test_a_measure_that_is_neither_money_nor_a_count_is_refused():
    _, probs = feed.resolve_metric_columns(["Margin"], [{"column": "Margin", "measure": "dollars"}])
    assert "measure must be" in probs[0]["why"]


# ── money or a count is DECLARED, never guessed ──────────────────────────────────────────────────

def test_a_column_with_no_declared_measure_is_not_read_and_says_why():
    measure, note = feed._measure_for({"column": "Margin"}, "margin", CATALOG)
    assert measure == ""
    assert "money or a count" in note and "Margin" in note


def test_the_files_own_declaration_is_used_and_a_disagreement_is_reported():
    measure, note = feed._measure_for({"column": "Margin", "measure": "units"}, "margin", CATALOG)
    assert measure == feed.MEASURE_UNITS, "the file is what is being read"
    assert "declared as units" in note and "declared amount" in note


def test_agreement_is_silent():
    assert feed._measure_for({"column": "Margin", "measure": "amount"}, "margin", CATALOG) == \
        (feed.MEASURE_AMOUNT, "")


def test_a_category_declared_both_cannot_stand_in_for_a_missing_declaration():
    measure, note = feed._measure_for({"column": "Either"}, "either", CATALOG)
    assert measure == "" and note, "'both' implies nothing, so there is nothing to fall back to"


# ── the totals word has one home ─────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("cell,want", [("Total", True), ("Totals:", True), ("Grand Total", True),
                                       ("Sub-total", True), ("Total Wireless", False),
                                       ("Summary", False), ("", False), (None, False)])
def test_a_totals_cell_is_the_whole_word_and_never_a_substring(cell, want):
    assert fs.is_total_label(cell) is want


def test_a_portals_rollup_vocabulary_is_the_wider_question():
    assert fs.is_rollup_label("Summary") and fs.is_rollup_label("Total")
    assert not fs.is_rollup_label("Summary of charges")


# ── the container ────────────────────────────────────────────────────────────────────────────────

def _workbook(rows):
    from openpyxl import Workbook
    wb = Workbook()
    for r in rows:
        wb.active.append(list(r))
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_a_workbook_is_recognised_by_its_bytes_not_its_name():
    assert xt.looks_like_workbook(_workbook([["a"]]))
    assert not xt.looks_like_workbook(b"a,b\n1,2\n")
    assert not xt.looks_like_workbook(b"")


def test_workbook_bytes_become_the_sheets_own_table():
    rows = xt.read_rows(_workbook([["Worker", "Day"], [None, None],
                                   ["Asha", "12/01/2026"]]))
    assert rows[0] == ["Worker", "Day"]
    assert rows[1] == ["", ""], "a blank cell is an empty string, never the text 'nan'"
    assert rows[2][0] == "Asha"


def test_the_adapters_table_reader_takes_a_workbook_as_well_as_csv():
    """THE REGRESSION: an .xlsx payload decoded as latin-1 and raised `_csv.Error` out of the csv
    reader — an uncaught 500 on the upload door and a swallowed failure in the mail sweep."""
    wb = _workbook([["Worker", "Day"], ["Asha", "12/01/2026"]])
    assert prp.read_table(wb, "export.xlsx")[0] == ["Worker", "Day"]
    assert prp.read_table(b"a,b\n1,2\n") == [["a", "b"], ["1", "2"]]


# ── the third container: a PDF (owner 2026-12-03) ────────────────────────────────────────────────

def _ruled_pdf(rows):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import landscape, letter
    from reportlab.platypus import SimpleDocTemplate, Table, TableStyle
    t = Table([list(r) for r in rows])
    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, colors.black)]))
    buf = io.BytesIO()
    SimpleDocTemplate(buf, pagesize=landscape(letter)).build([t])
    return buf.getvalue()


def test_a_pdf_is_recognised_by_its_bytes_not_its_name():
    from app.modules.commcalc import pdf_table as pdf
    assert pdf.looks_like_pdf(_ruled_pdf([["Worker"], ["Asha"]]))
    assert not pdf.looks_like_pdf(b"Worker,Day\nAsha,12/01/2026\n")
    assert not pdf.looks_like_pdf(b"")


def test_a_pdfs_ruled_table_reads_back_cell_for_cell():
    from app.modules.commcalc import pdf_table as pdf
    rows = pdf.read_rows(_ruled_pdf([["Worker", "Day"], ["Asha", "12/01/2026"]]))
    assert rows == [["Worker", "Day"], ["Asha", "12/01/2026"]]


def test_a_pdf_with_no_readable_table_reads_as_no_table_in_words():
    from reportlab.pdfgen import canvas

    from app.modules.commcalc import pdf_table as pdf
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    c.drawString(72, 720, "No table here.")
    c.save()
    assert pdf.read_rows(buf.getvalue()) == [], "never an invented header"
    assert "Excel or CSV" in pdf.NO_TABLE_NOTE


def test_the_adapters_table_reader_takes_a_pdf_too():
    rows = prp.read_table(_ruled_pdf([["Worker", "Day"], ["Asha", "12/01/2026"]]), "report.pdf")
    assert rows[0] == ["Worker", "Day"]
