"""§COMMCALC-07.10 — a workbook carrying more tables than the reader took says so.

Every one of these was RED before the change: the reader returned the first sheet's rows and there
was nothing, anywhere, to say the other sheets existed.
"""
import io

import openpyxl
import pytest

from app.modules.commcalc import xlsx_tolerant as xt


def book(sheets, rows=1, header_per_sheet=False):
    """A workbook of `sheets` tabs.

    header_per_sheet mirrors the CARRIER'S OWN SHAPE, which is why this defect was found: each tab's
    first column header is the account number itself, so no tab is a continuation page of the first.
    The default shape — every tab with the same header — is the b2bsoft continuation split of
    2026-09-01, which must now STITCH at this door too.
    """
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for name in sheets:
        ws = wb.create_sheet(title=name)
        ws.append([str(name) if header_per_sheet else "Month", "Total"])
        for i in range(rows):
            ws.append(["July 2026", i])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


@pytest.fixture
def router():
    from app.modules.commcalc import router as R
    R._XLSX_REPAIR.sheets = None
    yield R
    R._XLSX_REPAIR.sheets = None


# ── the one home ─────────────────────────────────────────────────────────────────────────────────
def test_the_mapped_door_has_no_workbook_read_of_its_own():
    """★ The fix IS this: one reader, dereferenced. `xlsx_tolerant.sheet_names` was written for this
    change and then DELETED, because the reader asks the book it has already opened and a helper with
    no caller is not a fix. (The per-store grid readers legitimately open a workbook sheet by sheet;
    the harness partitions those. This asserts the door that was WRONG.)"""
    import inspect
    from app.modules.commcalc import router as R
    assert not hasattr(xt, "sheet_names")
    src = inspect.getsource(R._read_upload_df)
    assert "_read_excel_all_sheets(" in src
    assert "_xlsx_read(" not in src and "read_excel(" not in src

# ── the sentence ─────────────────────────────────────────────────────────────────────────────────
def test_the_sentence_counts_every_sheet_names_the_one_read_and_counts_the_rest():
    note = xt.sheets_dropped_note("first", ["b", "c"])
    assert "3 sheets" in note and "(first)" in note and "2 were not imported" in note
    assert "b, c" in note


def test_a_long_list_is_truncated_and_the_remainder_counted_never_silently_cut():
    note = xt.sheets_dropped_note("k", list("abcdefgh"))
    assert "a, b, c, d, e" in note and "and 3 more" in note
    assert "f" not in note.split("and 3 more")[0].split(":")[-1]


def test_the_sentence_says_what_the_file_needs():
    """The person reading a sweep status is the person who has to fix the file."""
    note = xt.sheets_dropped_note("k", ["a"])
    assert "flattened onto one sheet" in note and "in a column" in note


# ── the reader ───────────────────────────────────────────────────────────────────────────────────
def test_a_one_tab_per_location_workbook_is_noted(router):
    """★ THE CARRIER'S OWN SHAPE. Each tab heads its month column with the account number, so none is
    a continuation of the first and none can be stitched — correctly. What was wrong is that they
    were dropped in SILENCE."""
    df = router._read_upload_df(book(["170078", "170085", "170075"], header_per_sheet=True),
                                "LuxMR.xlsx")
    note = router._take_sheets_dropped()
    assert note and note["kept"] == ["170078"] and note["dropped"] == ["170085", "170075"]
    assert note["filename"] == "LuxMR.xlsx"
    assert len(df) == 1          # still the first tab's rows: what it READS has not changed
    assert "3 sheets" in note["note"] and "2 were not imported" in note["note"]


def test_continuation_pages_now_STITCH_at_this_door_too_and_nothing_is_dropped(router):
    """★ THE 2026-09-01 FEED FREEZE, AT THE OTHER NINE DOORS. A big export split across tabs with the
    SAME header is more rows of one table. `/upload/{file_type}` has stitched them since the freeze;
    everything reading through here took the first tab alone until this change — including the mapped
    upload every tenant-declared feed lands through. Three tabs of one row each now read as three."""
    df = router._read_upload_df(book(["Sheet1", "Sheet2", "Sheet3"]), "big_export.xlsx")
    assert len(df) == 3
    assert router._take_sheets_dropped() is None


def test_a_summary_tab_beside_continuation_pages_is_both_excluded_and_named(router):
    """Both rules at once, which is the shape a real export has."""
    wb = openpyxl.Workbook(); wb.remove(wb.active)
    for name in ("Page1", "Page2"):
        ws = wb.create_sheet(title=name); ws.append(["Month", "Total"]); ws.append(["July 2026", 1])
    ws = wb.create_sheet(title="Summary"); ws.append(["Note"]); ws.append(["ask the carrier"])
    buf = io.BytesIO(); wb.save(buf)
    df = router._read_upload_df(buf.getvalue(), "export.xlsx")
    note = router._take_sheets_dropped()
    assert len(df) == 2
    assert note["kept"] == ["Page1", "Page2"] and note["dropped"] == ["Summary"]
    assert "of which 2 was read (Page1, Page2)" in note["note"]


def test_a_single_sheet_workbook_notes_nothing_so_no_feeds_behaviour_moves(router):
    router._read_upload_df(book(["only"]), "one.xlsx")
    assert router._take_sheets_dropped() is None


def test_a_csv_notes_nothing_because_it_has_no_sheets_to_drop(router):
    router._read_upload_df(b"Month,Total\nJuly 2026,1\n", "plain.csv")
    assert router._take_sheets_dropped() is None


def test_the_note_is_cleared_on_read_so_one_files_note_is_never_reported_against_the_next(router):
    router._read_upload_df(book(["a", "b"], header_per_sheet=True), "first.xlsx")
    assert router._take_sheets_dropped() is not None
    assert router._take_sheets_dropped() is None
    router._read_upload_df(book(["only"]), "second.xlsx")
    assert router._take_sheets_dropped() is None


def test_both_doors_read_the_same_way(router):
    """★ ONE FACT, ONE HOME. The fixed-upload door and every mapped door must answer "what is in this
    workbook" identically — two paths answering one question is the duplicate defect, and one of them
    fixed and the other not is that defect wearing a hat."""
    payload = book(["Sheet1", "Sheet2"], header_per_sheet=True)
    a = router._read_excel_all_sheets(payload, "x.xlsx")
    router._take_sheets_dropped()
    b = router._read_upload_df(payload, "x.xlsx")
    router._take_sheets_dropped()
    assert list(a.columns) == list(b.columns) and len(a) == len(b)


# ── what the sweep reports ───────────────────────────────────────────────────────────────────────
def test_a_successful_ingest_that_dropped_sheets_carries_the_caveat(router):
    """★ THE WHOLE POINT. Rows landed, so every other branch reports a clean ✓ — and the locations
    in the unread tabs read as locations that sold nothing, which is a plausible answer and is why
    nobody catches it."""
    out = router._sweep_ingest_outcome({"saved": 7, "sheets_dropped": {"note": "NINE TABS UNREAD"}},
                                       upload_type="mr_retention")
    assert out["status"] == "ok" and out["rows_saved"] == 7
    assert out["detail"] == "NINE TABS UNREAD"


def test_an_ingest_with_nothing_dropped_is_unchanged(router):
    out = router._sweep_ingest_outcome({"saved": 7}, upload_type="mr_retention")
    assert out["status"] == "ok" and out["detail"] is None


def test_the_caveat_wins_over_a_caveat_marker_so_the_wording_cannot_be_lost(router):
    out = router._sweep_ingest_outcome(
        {"saved": 7, "sheets_dropped": {"note": "NINE TABS UNREAD"}, "skipped": "price_guard"},
        upload_type="mr_retention")
    assert out["detail"] == "NINE TABS UNREAD"
