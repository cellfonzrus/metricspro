"""Unit: THE UPLOAD CATALOG and the fourth visibility axis (owner 2026-12-03, index §COMMCALC-98).

`backend/harness_upload_catalog.py` is the broad DB-free proof over the whole house seed. These are the
narrow units for the two functions this change added or widened, each written before the code that made
it pass:

  · `report_kinds.generic_wireless` / the `uses_carriers` axis on `applies` — the rule that a business
    running no carrier is not asked for the general wireless POS reports. It EXISTED, in
    `setup_documents.is_generic`, and only the document checklist dereferenced it, so the upload
    surfaces offered a franchise tenant tiles it is never asked for (measured live 2026-12-03).
  · `setup_documents.catalog` / `withheld_documents` — the one projection every surface that LISTS
    uploads reads.
"""
import pytest

from app.modules.commcalc import report_kinds as RK
from app.modules.commcalc import setup_documents as SD

pytestmark = pytest.mark.unit

GENERIC = {"key": "g", "label": "A general POS report", "applies_to_pos": [], "applies_to_carrier": [],
           "applies_to_vertical": [], "is_active": True, "landing": "sales", "upload_types": ["sales"],
           "defined_by": "house"}
CARRIER_SCOPED = {**GENERIC, "key": "c", "label": "A carrier report", "applies_to_carrier": ["boost"]}
VERTICAL_SCOPED = {**GENERIC, "key": "v", "label": "A franchise report", "applies_to_vertical": ["ups_store"],
                   "upload_types": []}


def decl(**kw):
    base = {"pos": [], "carriers": [], "vertical": None, "uses_carriers": True, "reasons": []}
    base.update(kw)
    return base


# ── generic_wireless: the one test, in one home ───────────────────────────────────────────────────
def test_a_row_scoped_to_no_carrier_and_no_business_type_is_a_general_wireless_report():
    assert RK.generic_wireless(GENERIC) is True


def test_a_carrier_scoped_row_is_not_generic():
    assert RK.generic_wireless(CARRIER_SCOPED) is False


def test_a_business_type_scoped_row_is_not_generic():
    assert RK.generic_wireless(VERTICAL_SCOPED) is False


def test_setup_documents_dereferences_the_one_test_rather_than_keeping_a_copy():
    """A second copy of this rule is what let the checklist and the upload surfaces disagree."""
    for row in (GENERIC, CARRIER_SCOPED, VERTICAL_SCOPED):
        assert SD.is_generic(row) == RK.generic_wireless(row)


# ── the fourth axis on the ONE visibility function ────────────────────────────────────────────────
def test_a_business_that_runs_no_carrier_is_not_offered_the_general_wireless_reports():
    assert RK.applies(GENERIC, decl(uses_carriers=False)) is False


def test_the_same_business_is_still_offered_a_report_scoped_to_its_own_business_type():
    assert RK.applies(VERTICAL_SCOPED, decl(vertical="ups_store", uses_carriers=False)) is True


def test_a_business_that_does_run_carriers_is_offered_the_general_reports():
    assert RK.applies(GENERIC, decl(uses_carriers=True)) is True


def test_a_declaration_that_never_heard_of_the_axis_reads_as_the_wider_answer():
    """Every caller that built a declaration by hand keeps its behaviour — nothing is newly hidden."""
    assert RK.applies(GENERIC, {"pos": [], "carriers": [], "vertical": None}) is True


def test_the_visibility_function_subtracts_it_so_every_surface_inherits_it():
    rows = [RK.normalise_row(r) for r in (GENERIC, CARRIER_SCOPED, VERTICAL_SCOPED)]
    keys = {r["key"] for r in RK.visible_kinds(rows, decl(vertical="ups_store", uses_carriers=False), {})}
    assert keys == {"v"}, keys
    # and the upload surfaces, which are derived from that same set
    assert {r["key"] for r in RK.for_surface(
        RK.visible_kinds(rows, decl(vertical="ups_store", uses_carriers=False), {}), "upload")} == set()


def test_what_is_withheld_says_the_business_type_is_the_reason_not_the_declaration():
    """A company told 'you declared no carrier' goes and fixes a declaration that was never the
    reason — the posture class of owner 2026-11-10, one axis over."""
    rows = [RK.normalise_row(r) for r in (GENERIC,)]
    hid = RK.hidden_kinds(rows, decl(vertical="ups_store", uses_carriers=False), {})
    assert len(hid) == 1 and "runs no carrier" in hid[0]["why"], hid


def test_the_declaration_itself_records_the_reason_in_words():
    d = RK.declaration_from("", "neutral_default", [], [], vertical="ups_store", uses_carriers=False)
    assert d["uses_carriers"] is False
    assert any("runs no carrier" in r for r in d["reasons"]), d["reasons"]


def test_a_declaration_built_without_the_axis_defaults_to_running_carriers():
    assert RK.declaration_from("", "neutral_default", [], [])["uses_carriers"] is True


# ── the catalog projection ────────────────────────────────────────────────────────────────────────
DOCS = [{"key": "a", "label": "A", "required": True}, {"key": "b", "label": "B", "required": False}]
HIDDEN = [{"key": "z", "label": "Z", "why": "applies to another carrier"}]


def test_the_catalog_carries_every_document_and_what_was_withheld():
    out = SD.catalog(DOCS, HIDDEN)
    assert [d["key"] for d in out["documents"]] == ["a", "b"]
    assert out["withheld"] == [{"key": "z", "label": "Z", "why": "applies to another carrier"}]


def test_the_catalog_does_not_re_order_its_rows():
    """The registry's own sort order is the order a person is asked in."""
    assert [d["key"] for d in SD.catalog(list(reversed(DOCS)))["documents"]] == ["b", "a"]


def test_the_catalog_keeps_the_optional_rows_the_wizard_used_to_drop():
    assert "b" in {d["key"] for d in SD.catalog(DOCS)["documents"]}


@pytest.mark.parametrize("hidden", [None, []])
def test_nothing_withheld_is_an_empty_list_never_an_invented_row(hidden):
    assert SD.catalog(DOCS, hidden)["withheld"] == []


def test_a_withheld_row_with_no_reason_still_carries_the_key_and_a_label():
    out = SD.withheld_documents([{"key": "k"}])
    assert out == [{"key": "k", "label": "k", "why": ""}]


@pytest.mark.parametrize("docs", [None, []])
def test_the_catalog_is_safe_on_no_documents(docs):
    assert SD.catalog(docs, None) == {"documents": [], "withheld": []}
