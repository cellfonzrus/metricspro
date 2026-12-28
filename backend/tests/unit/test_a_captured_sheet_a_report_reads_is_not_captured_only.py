"""Unit: a captured sheet a REPORT reads is not "captured only" (§COMMCALC-143).

OWNER DIRECTIVE 2026-12-28, pasting the arrivals board's own line for an Activation Details file
that had arrived by email minutes earlier: *"1726 ingested clean · captured only — no report reads
it … map this sheet's columns to a dataset — until then the file arrives and the figures reach
nothing."*

MEASURED FIRST, in production, the same hour. The 1,726 rows were in `commcalc.raw_custom_import`
under `activation_details` for the one tenant that uploads that sheet, and `activation_counts` for
December moved from 1,008 to **1,085 total activations over 20 stores** on the strength of them —
so a report was reading them while the board said nothing did. The verdict asked only whether the
sheet was BOUND onward to a dataset, and never whether a report reads the sheet out of the capture.

THE CLASS: **"nothing reads this" is a claim, and a surface may only make it after asking every way
a thing is read.** These tests pin both halves of the answer, the refusal that stops a caller
answering without asking, and — the 2026-10-30 rule — that one tenant's declarations never answer
for another's.
"""
import pytest

from app.modules.commcalc import capture_readers as cap
from app.modules.commcalc import custom_report as cr
from app.modules.commcalc import report_arrival as ra

CAPTURE = "raw_custom_import"

# ── The four live tenant SHAPES, as declarations, not as names ──────────────────────────────────
# house + LuxeLink run the code-default registry (every capture-backed dataset declared in code);
# Vzone has datasets but none of them reads the capture, which is the shape the board got wrong in
# the other direction (§COMMCALC-107: its `kpi_details` sheet is captured and nothing reads it); the
# UPS store declares nothing at all.
HOUSE = cr.code_registry()
LUXELINK = cr.code_registry()
VZONE = [{"key": "sales_line", "name": "Sales \u2014 line items", "backing_tables": ["raw_sales"]}]
UPS = []


def _dest(**kw):
    base = {"table": CAPTURE, "report_key": "", "reach": ("undeclared", ""),
            "surface": ("", ""), "capture_only": False, "capture_readers": ()}
    base.update(kw)
    return ra.destination(**base)


# ═════ THE DEFECT, REPRODUCED ════════════════════════════════════════════════════════════════════

def test_the_sheet_the_activations_report_reads_is_not_called_unread():
    readers = cap.capture_reading_reports("activation_details", registry=LUXELINK)
    assert readers, "the registry declares a report that reads this captured sheet"
    d = _dest(report_key="activation_details", capture_only=True, capture_readers=readers)
    assert d["state"] == ra.DEST_REPORT
    assert d["href"] == "/commcalc/activations"
    assert d["advice"] == "", "a readable sheet is given no setup work to do"


def test_a_captured_sheet_no_report_reads_still_says_so():
    readers = cap.capture_reading_reports("kpi_details", registry=VZONE)
    assert readers == ()
    d = _dest(report_key="kpi_details", capture_only=True, capture_readers=readers)
    assert d["state"] == ra.DEST_CAPTURED_ONLY
    assert "kpi_details" in d["advice"] and d["href"].startswith(ra.CAPTURE_VIEWER)


def test_a_bound_sheet_is_unaffected_by_the_reader_question():
    # capture_only False means the rows flow on into a dataset; the readers list changes nothing.
    assert _dest(report_key="activation_details", capture_only=False,
                 capture_readers=cap.capture_reading_reports("activation_details", registry=HOUSE),
                 reach=("read", ""), surface=("/commcalc/sales-report", "Sales report"),
                 table="daily_sales_feed")["href"] == "/commcalc/sales-report"


# ═════ THE REFUSAL — a caller that has not asked cannot answer ═══════════════════════════════════

def test_destination_refuses_without_the_reader_answer():
    with pytest.raises(ValueError) as e:
        _dest(report_key="activation_details", capture_only=True, capture_readers=None)
    assert "capture_reading_reports" in str(e.value)


def test_the_one_home_refuses_without_the_orgs_own_registry():
    with pytest.raises(ValueError) as e:
        cap.capture_reading_reports("activation_details", registry=None)
    assert "activation_details" in str(e.value)


# ═════ EVERY TENANT, AND NO LEAKAGE BETWEEN THEM (owner 2026-10-30) ═════════════════════════════

@pytest.mark.parametrize("registry,key,want_read", [
    (HOUSE, "activation_details", True),
    (LUXELINK, "activation_details", True),
    (HOUSE, "bill_payments", True),
    (HOUSE, "product_sales", True),
    (HOUSE, "store_performance", True),
    (VZONE, "activation_details", False),    # no capture-backed dataset at all
    (VZONE, "kpi_details", False),           # captured, and nothing reads it
    (UPS, "activation_details", False),      # declares nothing
])
def test_each_tenants_shape_answers_from_its_own_declarations(registry, key, want_read):
    assert bool(cap.capture_reading_reports(key, registry=registry)) is want_read


def test_one_tenants_declaration_never_answers_for_another():
    # Vzone's registry holds no activation_details, so Vzone's board may not be told the Activations
    # report reads one — the shape of defect the 2026-10-30 rule exists to stop.
    assert cap.capture_reading_reports("activation_details", registry=VZONE) == ()
    d = _dest(report_key="activation_details", capture_only=True, capture_readers=())
    assert d["state"] == ra.DEST_CAPTURED_ONLY
    assert "activations" not in d["href"]


def test_an_empty_registry_is_an_answer_and_not_a_crash():
    assert cap.capture_reading_reports("activation_details", registry=UPS) == ()
    assert cap.capture_backed_keys(UPS) == ()


# ═════ THE REGISTRY IS DEREFERENCED, NOT COPIED ═════════════════════════════════════════════════

def test_the_capture_backed_list_comes_from_the_registry_itself():
    keys = cap.capture_backed_keys(HOUSE)
    assert "activation_details" in keys
    # every key it names really declares the capture as a backing table
    by_key = {d["key"]: d for d in HOUSE}
    assert all(CAPTURE in by_key[k]["backing_tables"] for k in keys)
    # and a dataset backed by a real table is NOT in it
    assert "sales_line" not in keys


# ═════ THE BOARD MAY NOT MAKE A CLAIM IT CANNOT SEE FAR ENOUGH TO MAKE ══════════════════════════
# Measured live 2026-12-28 on the tenant that uploads these sheets: its `bill_payment_transactions`
# capture is read by the Bill Payments dataset (2,821 December rows) and `my_sales_by_product` by
# Sales by Product (111 rows) — under keys that match NO dataset key, because a capture resolver
# finds its sheet by the COLUMNS it carries. So "no report reads it" is a claim the board cannot
# make; what it knows is that nothing is DECLARED to read that key, and it must say that instead.

def test_the_unread_verdict_states_its_basis_and_claims_no_more():
    d = _dest(report_key="bill_payment_transactions", capture_only=True, capture_readers=())
    assert d["state"] == ra.DEST_CAPTURED_ONLY
    said = (d["advice"] + " " + ra.DEST_LABELS[ra.DEST_CAPTURED_ONLY]).lower()
    assert "no report reads" not in said, "a universal negative the board cannot see far enough for"
    assert "declared" in said, "the verdict names what it actually measured"
    assert "columns" in said, "and says a capture report may still pick the sheet up by them"
    assert "map" in said, "while still naming the step that makes it certain"


def test_a_dataset_with_no_dedicated_screen_still_gets_a_true_link():
    r = cap.capture_reading_reports("product_sales", registry=HOUSE)[0]
    assert r["href"] == cap.CAPTURE_BUILDER[0]
