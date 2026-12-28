"""Unit: an ARRIVAL is not an import until something reads it (§COMMCALC-107).

The owner, 2026-12-07: *"kpi reports are ingested in emails , how to see them in the portal , create a
proper workflow ot see the new reports ingested and make them useful"*.

MEASURED FIRST, in production. Vzone's mailbox matched `*Employee*Analysis*` again that morning and
journalled `ok · 16 rows`; the rows were captured as text in `raw_custom_import` under the report key
`kpi_details`, bound to NO dataset, so no report, dashboard or scorecard reads one of them. Every
surface in the platform said the feed was healthy, because every surface answers *"did it arrive"*
and nothing answers *"can anyone see it"*.

THE CLASS, not the instance: **a journal row is not an answer to "is this report usable"**. These
tests pin the two facts that class needs — the one classification of what a journal row says
happened, and the one verdict on where the figures can be seen — and they pin the REFUSALS, because
a board that guesses either one would eventually show a green tick over a feed nobody can read.
"""
import pytest

from app.modules.commcalc import report_arrival as ra


# ═════ ONE CLASSIFICATION of what a journal row says happened ════════════════════════════════════

@pytest.mark.parametrize("status,detail,want", [
    ("ok", "", ra.OK),
    ("ok", "saved 4 of 9 rows", ra.PARTIAL),
    ("skipped", "price guard refused the file", ra.REFUSED),
    ("skipped", "parsed 0 stores", ra.PARSE_SKIP),
    ("error", "400: could not read file", ra.ERROR),
    # THE TWO THE OLD LADDER DROPPED. `email_processed` writes both; the per-mailbox tally had no
    # branch for either, so a run whose every attachment was superseded tallied as nothing at all.
    ("superseded", "superseded by a newer copy", ra.SUPERSEDED),
    ("duplicate", "", ra.DUPLICATE),
    # A status nobody has classified is VISIBLE as unknown, never silently dropped.
    ("whatever-the-next-lander-writes", "", ra.UNKNOWN),
    ("", "", ra.UNKNOWN),
])
def test_each_journal_status_classifies_to_one_state(status, detail, want):
    assert ra.classify(status, detail) == want


# ═════ THE TWO JOURNALS DO NOT SPEAK THE SAME WORDS — found by the first LIVE run ═══════════════
# Measured on production 2026-12-07, after the board was built and before it shipped: of 4,633
# `upload_trace` rows in a fortnight, 56 carry status `partial` and 5 carry `skipped` with the
# named marker `duplicate_file`. `email_processed` writes neither word. The first draft of this
# classifier was written against the mailbox journal's vocabulary alone, so every one of those 56
# read `unknown` on the live board — the same shape of defect as the ladder it replaced, in the
# other journal. No fixture could have shown it, because every fixture was written from the same
# vocabulary as the code.

@pytest.mark.parametrize("status,detail,want", [
    ("partial", "", ra.PARTIAL),
    ("partial", "Saved 101 tender rows; 1 label not recognised", ra.PARTIAL),
])
def test_the_trace_journals_own_partial_status_is_not_unknown(status, detail, want):
    assert ra.classify(status, detail) == want


def test_a_refused_duplicate_is_recognised_by_its_marker_not_by_its_sentence():
    from app.core.import_batches import DUPLICATE_MARKER
    row = {"status": "skipped", "skipped": DUPLICATE_MARKER,
           "note": "This exact file was already imported as Employee KPI.xlsx. Nothing was inserted."}
    assert ra.row_state(row) == ra.DUPLICATE
    # Without the marker the same sentence is only a guard refusal — prose is not evidence.
    assert ra.row_state({**row, "skipped": None}) == ra.REFUSED


def test_every_state_is_labelled_and_tallied_even_when_absent():
    counts = ra.tally([{"status": "ok"}, {"status": "ok", "detail": "partly"}])
    assert set(counts) == set(ra.STATES), "a tally that omits a state hides it"
    assert counts[ra.OK] == 1 and counts[ra.PARTIAL] == 1
    assert counts[ra.ERROR] == 0
    assert all(ra.LABELS[s] for s in ra.STATES)


def test_a_journal_row_detail_is_read_from_whichever_journal_wrote_it():
    # `email_processed` says `detail`; `upload_trace` says `error` then `note`. One reader for both,
    # so a trace row that errored is not classified as a clean arrival for want of a column name.
    assert ra.row_detail({"detail": "d"}) == "d"
    assert ra.row_detail({"error": "boom"}) == "boom"
    assert ra.row_detail({"note": "n"}) == "n"
    assert ra.row_state({"status": "ok", "note": "saved 4 of 9"}) == ra.PARTIAL


# ═════ ONE VERDICT on where the figures can be seen ══════════════════════════════════════════════

READ = ("read", "")
NO_READER = ("no_reader", "No report reads this table yet.")
UNDECLARED = ("undeclared", "")


def test_a_landing_a_report_reads_points_at_the_report():
    d = ra.destination(table="daily_sales_feed", report_key="daily_sales", reach=READ,
                       surface=("/commcalc/sales-report", "Sales report"), capture_only=False, capture_readers=())
    assert d["state"] == ra.DEST_REPORT
    assert d["href"] == "/commcalc/sales-report"
    assert d["href_label"] == "Sales report"


def test_a_captured_sheet_bound_to_nothing_says_nothing_reads_it_and_what_to_do():
    d = ra.destination(table="raw_custom_import", report_key="kpi_details", reach=UNDECLARED,
                       surface=("", ""), capture_only=True, capture_readers=())
    assert d["state"] == ra.DEST_CAPTURED_ONLY
    # The rows ARE visible — the capture viewer is where — and the advice names the missing step.
    assert d["href"] == ra.CAPTURE_VIEWER + "?report=kpi_details"
    assert "map" in d["advice"].lower() and "kpi_details" in d["advice"]
    # NEVER a green tick: the whole defect was a healthy-looking feed nobody could read.
    assert d["state"] != ra.DEST_REPORT


def test_a_measured_unread_landing_carries_the_registrys_own_sentence():
    d = ra.destination(table="raw_sales_invoice", report_key="sales_by_invoice", reach=NO_READER,
                       surface=("", ""), capture_only=False, capture_readers=())
    assert d["state"] == ra.DEST_NO_READER
    assert d["advice"] == NO_READER[1], "the sentence is the registry's, never re-worded here"


def test_an_unmeasured_landing_claims_nothing():
    d = ra.destination(table="raw_whatever", report_key="whatever", reach=UNDECLARED,
                       surface=("", ""), capture_only=False, capture_readers=())
    assert d["state"] == ra.DEST_UNMEASURED
    assert d["href"] == "" and d["advice"] == ""


# ═════ THE REFUSALS — a caller that has not asked cannot reach a verdict ══════════════════════════

def test_the_verdict_refuses_without_the_registrys_reach():
    with pytest.raises(ValueError):
        ra.destination(table="daily_sales_feed", report_key="daily_sales", reach=None,
                       surface=("", ""), capture_only=False, capture_readers=())


def test_the_verdict_refuses_without_this_organisations_own_binding_answer():
    # `capture_only` is a PER-ORG fact (this tenant bound this sheet to a dataset, or did not).
    # A caller that has not asked the organisation must not be able to answer, because the answer
    # it would reach — "a report reads this" — is the one that hid the defect (owner 2026-10-30).
    with pytest.raises(ValueError):
        ra.destination(table="raw_custom_import", report_key="kpi_details", reach=UNDECLARED,
                       surface=("", ""), capture_only=None, capture_readers=())


def test_no_other_reports_surface_is_ever_borrowed():
    # Two arrivals, one with a declared surface and one without. The second must NOT inherit the
    # first's link — the cross-tenant/cross-report default this house bans.
    first = ra.destination(table="daily_sales_feed", report_key="daily_sales", reach=READ,
                           surface=("/commcalc/sales-report", "Sales report"), capture_only=False, capture_readers=())
    second = ra.destination(table="raw_custom_import", report_key="kpi_details", reach=UNDECLARED,
                            surface=("", ""), capture_only=True, capture_readers=())
    assert first["href"] != second["href"]
    assert "sales-report" not in second["href"]
