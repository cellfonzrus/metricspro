"""Integration: a report that arrives as a PDF lands through the hand-upload door, for every tenant.

Index §COMMCALC-07.9. Owner, 2026-12-03, of a KPI report forwarded as a PDF and uploaded by hand
under his declared report `kpi_details`: *"email forwarded to person49@example.test but in pdf form …
pointed to kpi details"*. Measured in production, that upload failed with the WORKBOOK reader's
sentence — *"named like an Excel workbook but its content is text … open it in Excel and save it as
.xlsx"* — about a file plainly named `.pdf`.

WHAT ONLY THE WIRING CAN PROVE, which is why these are here and not in the unit file:
  · the real multipart door (`POST /commcalc/upload/{file_type}`) reaches the custom-report ingest
    and lands ROWS from a PDF — the unit test proves the reader, not the route;
  · ★ for EVERY tenant ★ (owner directive 2026-10-30), against each one's OWN declared report row,
    and one tenant's upload never lands under another's org;
  · a PDF with no readable table lands NOTHING and says so in the one home's words — an empty parse
    is never a green tick, and it must never again advise repairing a file that is not wrong.

The PDFs are built by reportlab, not stubbed with `b"%PDF"`: a stub would prove a prefix check fires
and nothing about whether a table can actually be read out of the bytes.
"""
import io

import pytest

# reportlab is imported, NOT `importorskip`ed. It is in `requirements.txt`, which both test jobs
# install, so a missing copy is a broken environment and must be a RED — an `importorskip` would turn
# the one check that reproduces the owner's defect into a silent skip, and a gate that cannot fail is
# documentation with a stopwatch (the sibling `test_feed_declared_metrics_endpoint.py` imports it the
# same way for the same reason).
import reportlab  # noqa: F401

ORGS = {
    "house": "00000000-0000-0000-0000-000000000001",
    "second": "ba084e25-adcf-4d4d-9cc5-d3728775513f",
    "third": "f4f1c16e-2acf-4221-854a-c29a605754a7",
}
REPORT = "kpi_details"
PATH = f"/api/v1/commcalc/upload/{REPORT}"
TABLE = "commcalc.raw_custom_import"

ROWS = [["Employee", "Activations", "Accessories"],
        ["Mailk", "31", "412.50"],
        ["Shweta", "21", "308.00"]]


def _pdf(rows=ROWS) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import landscape, letter
    from reportlab.platypus import SimpleDocTemplate, Table, TableStyle
    t = Table([list(r) for r in rows])
    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, colors.black)]))
    buf = io.BytesIO()
    SimpleDocTemplate(buf, pagesize=landscape(letter)).build([t])
    return buf.getvalue()


def _textonly_pdf() -> bytes:
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    c.drawString(80, 700, "Employee KPI summary — this document rules no table")
    c.save()
    return buf.getvalue()


@pytest.fixture
def wired(monkeypatch, fake_supabase):
    monkeypatch.setattr("app.modules.commcalc.router.sb", lambda: fake_supabase, raising=False)
    monkeypatch.setattr("app.modules.commcalc.router.get_supabase", lambda: fake_supabase,
                        raising=False)
    # Each tenant declares the SAME report key for itself — which is what the owner did on the
    # Custom Reports screen, and what makes "one tenant's row answered another's upload" testable.
    fake_supabase.seed("commcalc.report_definitions", [
        {"org_id": o, "report_key": REPORT, "label": "KPI Details",
         "upload_endpoint": "custom", "target_table": "raw_custom_import"}
        for o in ORGS.values()
    ])
    fake_supabase.seed(TABLE, [])
    return fake_supabase


def _post(api_client, org, payload, filename="WZ Employee Analysis (1).pdf"):
    return api_client.post(PATH, params={"org_id": org},
                           files={"file": (filename, payload, "application/pdf")})


# ── 1. ★ the reported defect ★ ───────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("tenant", sorted(ORGS))
def test_a_pdf_report_lands_rows_through_the_real_upload_door(api_client, wired, tenant):
    res = _post(api_client, ORGS[tenant], _pdf())
    assert res.status_code == 200, res.text
    assert "Excel" not in res.text
    landed = [r for r in wired.rows(TABLE) if r.get("org_id") == ORGS[tenant]]
    assert landed, f"nothing landed for {tenant}: {res.text}"


@pytest.mark.parametrize("tenant", sorted(ORGS))
def test_the_rows_land_under_the_asking_org_only(api_client, wired, tenant):
    _post(api_client, ORGS[tenant], _pdf())
    others = [r for r in wired.rows(TABLE) if r.get("org_id") != ORGS[tenant]]
    assert others == [], others


# ── 2. the extension is a label; the bytes are the fact ──────────────────────────────────────────
def test_a_pdf_whose_name_says_xlsx_still_lands(api_client, wired):
    """What a mail client named the attachment is not what the reader will meet."""
    res = _post(api_client, ORGS["house"], _pdf(), filename="kpi-export.xlsx")
    assert res.status_code == 200, res.text
    assert wired.rows(TABLE)


# ── 3. an unreadable PDF lands nothing, and says the honest thing ────────────────────────────────
def test_a_pdf_with_no_table_lands_nothing_and_does_not_advise_repairing_the_file(api_client, wired):
    res = _post(api_client, ORGS["house"], _textonly_pdf(), filename="scan.pdf")
    assert res.status_code == 400, res.text
    assert wired.rows(TABLE) == []
    assert "named like an Excel workbook" not in res.text
    assert "save it as .xlsx" not in res.text
    assert "ruled table" in res.text or "table" in res.text.lower()


def test_an_empty_file_is_refused_rather_than_reported_as_success(api_client, wired):
    res = _post(api_client, ORGS["house"], b"", filename="empty.pdf")
    assert res.status_code >= 400, res.text
    assert wired.rows(TABLE) == []
