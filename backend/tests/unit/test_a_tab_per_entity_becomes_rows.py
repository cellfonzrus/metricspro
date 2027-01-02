"""§COMMCALC-07.12 — per-entity tabs become rows on the tenant's own declaration.

Every one of these was RED before the change: the per-tab workbook imported its first tab alone, and
the same-header one stitched every tab with no column saying which location a row belonged to.
"""
import io

import openpyxl
import pytest

from app.modules.commcalc import column_mapping as cm
from app.modules.commcalc import multisheet as ms


def book(tabs, first_header="per_tab", months=("July 2026", "August 2026"), total=False):
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for t in tabs:
        ws = wb.create_sheet(title=str(t))
        ws.append([str(t) if first_header == "per_tab" else "Sheet 1", "Total Activations", "2MR"])
        for i, m in enumerate(months):
            ws.append([m, 10 + i, 0.5])
        if total:
            ws.append(["Grand Total", 99, 0.5])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


@pytest.fixture
def router():
    from app.modules.commcalc import router as R
    R._XLSX_REPAIR.sheets = None
    yield R
    R._XLSX_REPAIR.sheets = None


DECL = {"entity_header": "Account ID", "row_key_header": "Month"}


# ── the two real shapes ──────────────────────────────────────────────────────────────────────────
def test_tabs_headed_with_their_own_account_become_rows(router):
    df = router._read_upload_df(book(["170078", "170085", "170075"]), "mr.xlsx", DECL)
    assert len(df) == 6
    assert sorted(set(df["Account ID"])) == ["170075", "170078", "170085"]
    assert list(df.columns) == ["Account ID", "Month", "Total Activations", "2MR"]


def test_tabs_headed_with_one_literal_also_name_their_location(router):
    """★ The worse defect. These headers match EXACTLY, so all the tabs stitched as continuation
    pages and the rows LANDED — with nothing saying which location each belonged to."""
    df = router._read_upload_df(book(["168872", "168873"], first_header="same"), "nova.xlsx", DECL)
    assert len(df) == 4
    assert sorted(set(df["Account ID"])) == ["168872", "168873"]


def test_undeclared_the_workbook_reads_exactly_as_it_does_today(router):
    """No existing feed may change shape under anyone."""
    assert len(router._read_upload_df(book(["170078", "170085"]), "mr.xlsx")) == 2


@pytest.mark.parametrize("decl", [
    {"entity_header": "Account ID", "row_key_header": ""},
    {"entity_header": "", "row_key_header": "Month"},
    {},
    None,
])
def test_half_a_declaration_stacks_nothing(router, decl):
    assert len(router._read_upload_df(book(["a", "b"]), "f.xlsx", decl)) == 2


def test_a_tab_that_is_not_this_shape_is_not_stacked_and_is_still_reported(router):
    wb = openpyxl.Workbook(); wb.remove(wb.active)
    ws = wb.create_sheet(title="Data"); ws.append(["Month", "Total"]); ws.append(["July 2026", 1])
    ws = wb.create_sheet(title="Notes"); ws.append(["Note"]); ws.append(["ask the carrier"])
    buf = io.BytesIO(); wb.save(buf)
    df = router._read_upload_df(buf.getvalue(), "x.xlsx", DECL)
    note = router._take_sheets_dropped()
    assert len(df) == 1
    assert note and not note.get("stacked") and note["dropped"] == ["Notes"]


def test_what_was_stacked_is_on_the_record(router):
    router._read_upload_df(book(["170078", "170085"]), "mr.xlsx", DECL)
    note = router._take_sheets_dropped()
    assert note["stacked"] is True and note["kept"] == ["170078", "170085"]
    assert "tab name" in note["note"] and "170078" in note["note"]


# ── every tenant, against its own words ──────────────────────────────────────────────────────────
SHAPES = [
    (["170078", "170085"], "per_tab", "Account ID", "Month"),
    (["168872", "168873"], "same", "Sub Agent ID", "Activation Month"),
    (["North", "South", "East"], "per_tab", "Store", "Week"),
]


@pytest.mark.parametrize("tabs,style,entity,key", SHAPES)
def test_each_tenant_gets_its_own_column_names(router, tabs, style, entity, key):
    df = router._read_upload_df(book(tabs, first_header=style), "f.xlsx",
                                {"entity_header": entity, "row_key_header": key})
    assert list(df.columns)[:2] == [entity, key]
    assert len(df) == 2 * len(tabs)


def test_one_tenants_declaration_never_leaks_into_anothers_read(router):
    """★ The 2026-10-30 class: a default that is really one tenant's vocabulary."""
    df = router._read_upload_df(book(["A", "B"]), "f.xlsx",
                                {"entity_header": "Store", "row_key_header": "Week"})
    assert "Account ID" not in list(df.columns) and "Month" not in list(df.columns)


def test_nothing_declared_means_no_entity_column_at_all_not_anothers(router):
    assert "Account ID" not in list(router._read_upload_df(book(["A", "B"]), "f.xlsx").columns)


# ── a row missing a required field is not a row ──────────────────────────────────────────────────
ORG = "00000000-0000-0000-0000-000000000001"
COMPLETE = {"org_id": ORG, "account_id": "1", "activation_year": "2026", "activation_month": "7",
            "total_activations": "5"}
TOTALS_ROW = {"org_id": ORG, "account_id": "1", "activation_year": "", "activation_month": "",
              "total_activations": "99"}


def test_the_grand_total_row_is_set_aside_with_its_columns_named():
    """Its identity column is PRESENT — it is the tab name — so the footer rule cannot see it."""
    kept, aside, cols = cm.split_incomplete_rows([COMPLETE, TOTALS_ROW], "mr_retention",
                                                 None, None, {"org_id": ORG})
    assert kept == [COMPLETE] and len(aside) == 1
    assert cols == ["activation_month", "activation_year"]


def test_a_complete_row_set_is_untouched():
    kept, aside, cols = cm.split_incomplete_rows([COMPLETE], "mr_retention", None, None,
                                                 {"org_id": ORG})
    assert kept == [COMPLETE] and aside == [] and cols == []


def test_a_report_declaring_nothing_required_sets_nothing_aside():
    kept, aside, _ = cm.split_incomplete_rows([TOTALS_ROW], "__no_such_report__", None, None)
    assert kept == [TOTALS_ROW] and aside == []


def test_a_field_the_caller_supplies_is_never_the_rows_to_carry():
    """org_id is on `base`, so a row need not repeat it to be complete."""
    row = {k: v for k, v in COMPLETE.items() if k != "org_id"}
    kept, aside, _ = cm.split_incomplete_rows([row], "mr_retention", None, None, {"org_id": ORG})
    assert kept == [row] and aside == []


# ── one cell holding a month becomes a year and a month ──────────────────────────────────────────
@pytest.mark.parametrize("cell,year,month", [
    ("July 2026", "2026", "7"),
    ("Sept 2026", "2026", "9"),
    ("2026-08", "2026", "8"),
    ("december 2025", "2025", "12"),
    ("october", "", "10"),          # ★ §CORE-66: a month with no year is not dated
    ("Grand Total", "", ""),
    ("", "", ""),
])
def test_the_month_cell_answers_only_what_it_states(cell, year, month):
    assert cm.apply_transform(cell, "period_year") == year
    assert cm.apply_transform(cell, "period_month") == month
