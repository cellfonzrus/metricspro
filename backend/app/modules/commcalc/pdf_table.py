"""A PDF'S BYTES BECOME A TABLE — one home (§COMMCALC-07.7).

WHY THIS EXISTS. Sanjot, 2026-12-03: *"the email will come as a pdf"*. A back-office report emailed
as a PDF is a perfectly ordinary feed — but the platform could only read a PDF table in ONE place,
inside the carrier-statement preview endpoint (`router.carrier_comm_file_extract`), where it was
written inline and **decided it was a PDF from the FILENAME**. So no feed, no sweep and no portal
adapter could read one, and the one reader that could was keyed on a label an exporter chose and a
mail client may have rewritten.

THE QUESTION HAS ONE ANSWER FOR EVERY CALLER, which is the same argument this module's xlsx sibling
makes: "which container is this payload in, and what is its table" belongs in one place that every
reader dereferences. `portal_report_pull.read_table` asks here; so does the statement preview, which
keeps its per-page/per-table shape by asking for `pages()` rather than the flattened table.

BY SIGNATURE, NEVER BY NAME. `%PDF-` is the first five bytes of every PDF. `core/upload_format`
(§CORE-20.10) is the standing lesson: a media type guessed from the filename made the vision provider
400 every drop-off photo.

WHAT THIS DOES NOT DO, STATED RATHER THAN GUESSED AT. It extracts RULED tables, which is what
pdfplumber can see. A PDF that is a scan, or whose table has no ruling lines pdfplumber can detect,
yields NOTHING — and that reads as nothing, with a sentence saying so, never as an empty report that
looks like a quiet day. There is no OCR here and no column-position guessing: a column boundary
inferred from whitespace is exactly how a 38-column KPI report comes to read one rep's margin as
another's, which is a money misstatement dressed as a parse.

A REPORT THAT RUNS OVER PAGES repeats its header on each one. The echo rule is NOT reinvented here:
`multisheet.is_header_echo` already answers "is this row a repeat of the header" for the workbook
continuation-sheet case, and it is dereferenced, so a PDF and a workbook cannot come to disagree
about what a header echo is.

HOSTILE BYTES ARE NOT MALFORMED BYTES (security pass 2026-12-03, §CORE-67). Everything above is
about a file this reader cannot UNDERSTAND. It said nothing about a file built to make it work
forever: measured here, a 1.13 MB PDF of 150 pages carrying ~600 ruling lines each drove this
function to **735 MB RSS for 11.5 s** and returned no table, and since `.pdf` became a sweep
extension the sender needs no account at all — only the mailbox address. pdfplumber's cost is linear
in pages x ruling lines, so 10 MB is gigabytes and minutes, inside the API worker.

The ceiling is NOT declared here. `app/core/body_limit` already owns "how large may a payload be",
with the evidence and the `MAX_UPLOAD_MB` break-glass, and it is dereferenced for both the byte
length and the page count — so a PDF arriving by email is bounded by the same number as one arriving
as a request body, and there is no second place to raise.

Proof: `backend/harness_pdf_table.py` (DB-free; builds a real ruled PDF with reportlab, which is
already a backend dependency, an image-only one, and the measured 150-page hostile one, asserting a
refusal rather than a parse).
"""
from __future__ import annotations

from app.core import body_limit as _bounds
from app.modules.commcalc import multisheet

#: The first bytes of every PDF, however it was produced.
MAGIC = b"%PDF-"

#: What a caller is told when the bytes are a PDF and no table could be seen in it. One sentence,
#: actionable, and the same words wherever it surfaces.
NO_TABLE_NOTE = ("No ruled table could be read from this PDF — it may be a scan, or its table may "
                 "have no ruling lines. Ask for the report as Excel or CSV and use that instead.")


class UnreadablePdf(ValueError):
    """Raised with a sentence a person can act on, never a library stack trace."""


def looks_like_pdf(contents) -> bool:
    """True when these bytes ARE a PDF, by signature. Never by filename — see the header."""
    return bool(contents) and bytes(contents)[:len(MAGIC)] == MAGIC


def _clean(table) -> list:
    """One extracted table → list-of-lists of trimmed strings, blank rows dropped."""
    out = []
    for row in table or ():
        cells = ["" if c is None else " ".join(str(c).split()) for c in row]
        if any(c for c in cells):
            out.append(cells)
    return out


def pages(contents) -> list:
    """Every ruled table in the document, in order: `[{page, table, rows}]`. PURE of app state.

    The per-page shape is kept because the statement preview shows a sheet per table and must keep
    doing so; `read_rows` below flattens it for the feeds, which want one table.
    """
    if not looks_like_pdf(contents):
        raise UnreadablePdf("These bytes are not a PDF.")
    # BOUND THE WORK BEFORE DOING ANY OF IT — the ceiling is read from the one home, never declared
    # here. Both are checked because the two costs are independent: a short file of dense pages and
    # a long file of plain ones are both expensive, and only the byte check can be made before the
    # library touches the payload at all.
    size_cap = _bounds.max_payload_bytes()
    n_bytes = len(bytes(contents))
    if size_cap and n_bytes > size_cap:
        raise UnreadablePdf(_bounds.too_large_note("PDF", n_bytes, size_cap))
    try:
        import io

        import pdfplumber
    except Exception as e:                                    # pragma: no cover - dependency guard
        raise UnreadablePdf("This server cannot read PDFs: %s" % e) from e
    out = []
    try:
        with pdfplumber.open(io.BytesIO(bytes(contents))) as pdf:
            page_cap = _bounds.max_pdf_pages()
            n_pages = len(pdf.pages)
            if page_cap and n_pages > page_cap:
                # Refused BEFORE the first `extract_tables()`, which is where the cost lives.
                raise UnreadablePdf(
                    _bounds.too_large_note("PDF", n_pages, page_cap, unit="pages"))
            ruling_cap = _bounds.max_pdf_rulings()
            rulings = 0
            for pi, page in enumerate(pdf.pages, start=1):
                if ruling_cap:
                    # THE CEILING THAT ACTUALLY BITES, and the reason the page and byte caps above
                    # are only backstops: the measured hostile file was inside BOTH of them. Counting
                    # a page's ruling objects costs ~3% of extracting its tables, and the running
                    # total is checked BEFORE the expensive call, so the document is refused as soon
                    # as it is known to be too expensive — one parse per page, not two.
                    try:
                        rulings += len(page.lines) + len(page.rects) + len(page.curves)
                    except Exception:
                        pass                        # an unreadable page is skipped below anyway
                    if rulings > ruling_cap:
                        try:
                            page.flush_cache()
                        except Exception:
                            pass
                        raise UnreadablePdf(_bounds.too_large_note(
                            "PDF", rulings, ruling_cap, unit="ruling lines"))
                try:
                    tables = page.extract_tables() or []
                except Exception:
                    # ONE BAD PAGE IS NOT A BAD DOCUMENT. A page that cannot be parsed is skipped
                    # and the rest are read; a document with no readable page reads as no table,
                    # which `read_rows` reports in words.
                    continue
                for ti, tbl in enumerate(tables, start=1):
                    rows = _clean(tbl)
                    if rows:
                        out.append({"page": pi, "table": ti, "rows": rows})
                # RELEASE THE PAGE'S PARSED OBJECTS. pdfplumber caches them on the page, so without
                # this a long document's memory grows with every page whether or not it is hostile:
                # measured on the 150-page file, 384 MB without, flat with. The rows we keep are
                # plain strings, so nothing we still need lives in that cache.
                try:
                    page.flush_cache()
                except Exception:
                    pass
    except UnreadablePdf:
        raise
    except Exception as e:
        raise UnreadablePdf("This PDF could not be opened: %s" % e) from e
    return out


def read_rows(contents) -> list:
    """PDF bytes → ONE table, header row first, the way a feed's reader wants it. PURE of app state.

    Tables are concatenated in document order and a later table's repeat of the FIRST table's header
    is dropped (`multisheet.is_header_echo`, dereferenced), because a report that runs over pages
    prints its header again on each one and a feed would otherwise read it as a data row — the same
    rule, and the same code, as the workbook continuation-sheet case.

    A PDF with no readable table returns `[]`. The caller says `NO_TABLE_NOTE`; this function does
    not invent a header or a row to make the result look successful.
    """
    found = pages(contents)
    if not found:
        return []
    rows = list(found[0]["rows"])
    header = multisheet.norm_header(rows[0]) if rows else []
    for block in found[1:]:
        for row in block["rows"]:
            if header and multisheet.is_header_echo(row, header):
                continue
            rows.append(row)
    return rows
