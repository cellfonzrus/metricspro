"""A PDF'S BYTES BECOME A TABLE — one home (§COMMCALC-07.7).

WHY THIS EXISTS. The owner, 2026-12-03: *"the email will come as a pdf"*. A back-office report emailed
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

import re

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


# ── A STATEMENT WITH NO RULED TABLE — the SECOND answer to this module's one question ────────────
# WHY THIS IS HERE AND NOT IN A MODULE OF ITS OWN. "What is this PDF's table" must have one home or
# two readers will come to disagree about a document, which is the duplicate defect the house rules
# forbid. `pages()` above reads RULED tables, which is what pdfplumber can see; a parcel carrier's
# weekly invoice has no ruling lines at all (measured on a real 24-page one, 2026-12-07: ZERO tables
# found), and that is not a rare shape — a statement is typeset, not drawn. So the second answer
# lives beside the first, and a caller chooses by asking for it.
#
# THIS IS NOT THE COLUMN-POSITION GUESSING THE HEADER REFUSES. The refusal above is of boundaries
# inferred from WHITESPACE. These boundaries are MEASURED from the document's own printed column
# HEADINGS: the heading words say where each column is, and the only inference is "a word belongs to
# the column it sits under". A row whose cells cannot be placed under a heading is reported, never
# spread across the neighbours.
#
# THE VOCABULARY IS A REQUIRED ARGUMENT (owner directive 2026-10-30). A reader cannot find a header
# without knowing what a header looks like, and "what this tenant's statement calls its columns" is
# the tenant's own declaration. There is no default: a caller that has not asked the org cannot
# answer, because a default would be one tenant's words standing in for everyone's.

#: How many stacked text lines a column heading may occupy. A statement prints "Published / Charge"
#: and "Tracking Number / Parent ID" over two or three lines, and reading only the last of them
#: would score the header as one word and miss it.
_MAX_HEADER_LINES = 3

#: The score a stacked heading must reach to BE a header, OVER AND ABOVE carrying every field of one
#: of the caller's required sets. Two recognised columns, because one is what a page banner scores by
#: accident — measured on a real 24-page statement, a bar of two alone found 119 "headers", most of
#: them the page banner and the two-column incentive summary. The bar that works is the REQUIREMENT:
#: a caller says which fields a line must declare before its block is a table at all.
_MIN_HEADER_SCORE = 2


def _words(page):
    """One page's words with their horizontal extent, or [] when the page cannot be read."""
    try:
        return [{"text": w["text"], "x0": float(w["x0"]), "x1": float(w["x1"]),
                 "top": float(w["top"]),
                 "height": abs(float(w["bottom"]) - float(w["top"]))}
                for w in (page.extract_words() or [])]
    except Exception:
        return []


def _text_lines(words, tol=2.0):
    """Words grouped into printed LINES, top to bottom, each left to right.

    `tol` is the vertical slack within which two words are on one line — a statement's own baseline
    jitter, not a guess about columns.
    """
    out = []
    for w in sorted(words, key=lambda z: (z["top"], z["x0"])):
        if out and abs(w["top"] - out[-1]["top"]) <= tol:
            out[-1]["words"].append(w)
            continue
        out.append({"top": w["top"], "words": [w]})
    for line in out:
        line["words"].sort(key=lambda z: z["x0"])
        line["text"] = " ".join(z["text"] for z in line["words"])
    return out


#: A heading's words are one PHRASE when they sit less than one em apart, and separate COLUMNS when
#: they sit further. One em is the typographic fact, not a tuning knob: a space is about a quarter of
#: an em in a proportional face, and a typeset table pads its columns by much more than a whole one.
#: Measured on a two-line heading here, the inside-a-phrase gaps are 2.5pt at 9pt type and the
#: narrowest gap between two real columns is 27pt — a tenfold separation, so the line sits in the
#: gulf rather than near either side.
#:
#: WHY IT HAD TO BE ASKED. "Tracking Number / Parent ID" is one column printed over two lines. The
#: word extractor split it, the second line's fragments overlapped nothing on the first, and it
#: became three columns — so `shipment_ref` bound to the left third of its own heading while every
#: tracking number, placed by its centre, landed in the middle third under no field at all. The
#: recon key read as ABSENT on a document that prints it on every line, and the only sign was the
#: warning that says a recon cannot match shipment-for-shipment. A reader that drops the one column
#: a reconciliation is about, while reporting success on the money, is the §19.19 class.
#:
#: THE COST, STATED: two genuinely separate columns whose headings are printed less than an em apart
#: merge into one, and the field of the right-hand one is then unclaimed. That is visible — the
#: label becomes a concatenation and `blocks`'s `exact` test refuses it as a money heading — whereas
#: the failure this replaces was silent.
_EM_PER_SPACE_RUN = 1.0


def _heading_runs(line):
    """One heading line's words joined into PHRASES: `[{text, x0, x1, top}]`, left to right.

    Consecutive words closer than one em (taken from the words' own printed height, so the document
    calibrates this rather than a page size or a font name) are one phrase. See `_EM_PER_SPACE_RUN`.
    """
    out = []
    for w in sorted(line.get("words") or (), key=lambda z: z["x0"]):
        em = max(float(w.get("height") or 0.0), 1.0) * _EM_PER_SPACE_RUN
        if out and (w["x0"] - out[-1]["x1"]) < em:
            out[-1]["x1"] = max(out[-1]["x1"], w["x1"])
            out[-1]["text"] = out[-1]["text"] + " " + w["text"]
            continue
        out.append({"text": w["text"], "x0": w["x0"], "x1": w["x1"], "top": line["top"],
                    "height": float(w.get("height") or 0.0)})
    return out


def _cluster_columns(lines):
    """Stacked heading lines → the columns they declare: `[{label, x0, x1}]`, left to right.

    Words from the stacked lines that OVERLAP horizontally are one heading ("Published" over
    "Charge"), which is how a two-line heading becomes one column rather than two.
    """
    groups = []
    for line in lines:
        for w in _heading_runs(line):
            hit = None
            for g in groups:
                if w["x0"] <= g["x1"] and w["x1"] >= g["x0"]:
                    hit = g
                    break
            if hit is None:
                groups.append({"x0": w["x0"], "x1": w["x1"], "parts": [(line["top"], w)]})
                continue
            hit["x0"] = min(hit["x0"], w["x0"])
            hit["x1"] = max(hit["x1"], w["x1"])
            hit["parts"].append((line["top"], w))
    groups.sort(key=lambda g: g["x0"])
    # MERGE GROUPS THAT NOW OVERLAP. Clustering is sequential, so two words of the FIRST heading line
    # can start separate groups ("Tracking", "Number/") and only come to overlap once the second
    # line's words widen one of them ("Parent ID"). Measured on a real statement, leaving them apart
    # bound the shipment-reference field to the left half of its own heading, and every tracking
    # number landed in the right half — under no field at all. A recon that cannot match, silently.
    merged = []
    for g in groups:
        if merged and g["x0"] <= merged[-1]["x1"]:
            merged[-1]["x1"] = max(merged[-1]["x1"], g["x1"])
            merged[-1]["parts"].extend(g["parts"])
            continue
        merged.append(g)
    groups = merged
    out = []
    for g in groups:
        g["parts"].sort(key=lambda p: (p[0], p[1]["x0"]))
        out.append({"label": " ".join(w["text"] for _t, w in g["parts"]),
                    "x0": g["x0"], "x1": g["x1"]})
    return out


def _bounds_for(columns):
    """Each column's catchment: the midpoint between one heading's right edge and the next's left.

    A statement left-aligns its words and RIGHT-aligns its money, so neither edge alone places a
    cell. The midpoint between headings does, and a word is placed by its own CENTRE — which is why
    a long service name that runs past its heading still lands in the service column instead of
    being torn in half.
    """
    edges = []
    for i, col in enumerate(columns):
        left = float("-inf") if i == 0 else (columns[i - 1]["x1"] + col["x0"]) / 2.0
        right = float("inf") if i == len(columns) - 1 else (col["x1"] + columns[i + 1]["x0"]) / 2.0
        edges.append((left, right))
    return edges


def _row_cells(line, columns, edges):
    """One printed line → one cell per column, by each word's centre. Words in a cell keep their
    printed order, so "Standard to Canada" reads as it was written."""
    cells = [[] for _ in columns]
    for w in line["words"]:
        centre = (w["x0"] + w["x1"]) / 2.0
        for i, (left, right) in enumerate(edges):
            if left <= centre < right:
                cells[i].append(w["text"])
                break
    return [" ".join(c).strip() for c in cells]


#: A token that IS a value: money written with its cents, or a date written with its separators.
#: Deliberately tight — a bare "2026" is a plausible column heading on a year-by-year table and is
#: NOT matched, while "51.00", "-51.00", "$ 1,948.56" and "12/05/2026" cannot be headings at all.
_VALUE_TOKEN = re.compile(r"^[-+(]?\$?\d{1,3}(,\d{3})*\.\d{2}\)?$|^\d{1,4}[/-]\d{1,2}([/-]\d{2,4})?$")


def _is_value_heading(columns) -> bool:
    """True when a candidate heading contains a cell that is a VALUE, so it is not a heading at all.

    A HEADING IS A LABEL, NEVER A FIGURE. Measured on a real statement: a section's roll-up line
    ("Total Service Charges 51.00 -51.00 0.00") and an incentive line ("12/05/2026 LKMXXPI Weekly
    Service Charge") each satisfied every other test — the roll-up because "Total" is a legitimate
    name for a money column in an EXPORT — and each became a table whose rows were the paragraphs
    underneath it. This is the test that cannot be satisfied by a line of the document's body.
    """
    for col in columns or ():
        for token in str((col or {}).get("label") or "").split():
            if _VALUE_TOKEN.match(token):
                return True
    return False


def _is_exact_heading(columns, hdr, synonyms, field) -> bool:
    """True when the heading bound to `field` IS one of its declared spellings, not a line of prose
    that happens to contain one. See `blocks`'s `exact`."""
    from app.modules.commcalc import report_columns as rc
    idx = hdr.get(field)
    if idx is None:
        return False
    label = rc.norm((columns[idx] or {}).get("label"))
    return any(rc.norm(w) == label for w in ((synonyms or {}).get(field) or ()))


def blocks(contents, *, synonyms, require, exact, min_score=_MIN_HEADER_SCORE) -> list:
    """Every COLUMN BLOCK of an unruled statement: `[{page, columns, rows}]`. PURE of app state.

    A statement is not one table: it prints a section, its own column headings, its lines, then the
    next section with DIFFERENT headings. Each heading starts a new block, so a section that carries
    an extra column cannot shift another section's cells — the failure that makes one line's charge
    read as another's.

    `synonyms` is the caller's column vocabulary ({field: (spelling, …)}), REQUIRED — see the note
    above. The header is found with `report_columns.map_headers`, the SAME matcher the feeds use, so
    a column a feed can read and a column this reader can find cannot drift apart.

    `exact` is REQUIRED too: the fields whose heading must match a synonym EXACTLY, not merely
    contain one. It is what tells a column heading from prose ABOUT that column, and it was paid for
    on a real statement: `report_columns.map_headers` matches by containment, deliberately, so that
    "Trans Date (local)" still reads as the date — and on a typeset page that same tolerance bound
    the money field to the sentence "Your amount due this period includes these savings", to a
    two-column summary's merged heading, and to a service called "Surcharge". Each of those became
    a table of its own, with figures that were already counted elsewhere or were never money at all.
    A heading that carries money says so exactly: "Billed Charge", "Charge", "Net Charge".

    `require` is also REQUIRED: a tuple of field-name SETS, of which a heading must satisfy at least
    one to start a block. It is what tells a table from a typeset summary, and it is expressed as
    several sets because one document holds several KINDS of section — one billed per shipment, one
    billed per explanation — and a single set would either miss a section's charges or admit a
    two-column summary whose figures are already counted elsewhere. A heading that satisfies none is
    not a table, and the lines under it are not rows.
    """
    from app.modules.commcalc import report_columns as rc
    if not synonyms:
        raise UnreadablePdf(
            "This reader was given no column vocabulary, so it cannot tell a column heading from "
            "any other line of the document. Declare this report's column_synonyms on the source.")
    want = tuple(tuple(s or ()) for s in (require or ()) if s)
    strict = tuple(f for f in (exact or ()) if f)
    if not want:
        raise UnreadablePdf(
            "This reader was given no required columns, so every banner and summary line in the "
            "document would read as the start of a table.")
    if not looks_like_pdf(contents):
        raise UnreadablePdf("These bytes are not a PDF.")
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
                raise UnreadablePdf(
                    _bounds.too_large_note("PDF", n_pages, page_cap, unit="pages"))
            for pi, page in enumerate(pdf.pages, start=1):
                lines = _text_lines(_words(page))
                cur = None
                i = 0
                while i < len(lines):
                    found = None
                    # A heading may be stacked over up to `_MAX_HEADER_LINES` ("Published" over
                    # "Charge"). The stack that RECOGNISES THE MOST COLUMNS wins, and the SHORTEST of
                    # those on a tie.
                    #
                    # WHY NOT SIMPLY THE WIDEST — this cost a wrong column once already, measured on
                    # a real statement. A section prints its own TITLE above the headings, and that
                    # title's words cluster into the headings above them: "Worldwide Service" over
                    # "Pickup Date … " produced a phantom `Service` column at the title's position,
                    # which CLAIMED the service field before the real Service heading could, and
                    # split "Tracking Number / Parent ID" in two so the tracking numbers landed in a
                    # column no field was bound to. Every shipment would have read as having no
                    # reference — a recon that silently cannot match. Taking the best-scoring stack
                    # rejects the title line, because absorbing it recognises FEWER columns.
                    # A heading is the TIGHTEST stack that recognises the MOST columns. Both halves
                    # of that sentence were paid for: a stack that absorbs the section title scores
                    # no better and must lose, so a tie prefers the window that starts LATER and
                    # ends sooner, and the title's words are left as the prose they are.
                    best = None
                    room = len(lines) - i
                    for skip in range(0, min(_MAX_HEADER_LINES, room)):
                        for span in range(1, min(_MAX_HEADER_LINES, room - skip) + 1):
                            cand = _cluster_columns(lines[i + skip:i + skip + span])
                            hdr = rc.map_headers([c["label"] for c in cand], synonyms)
                            if len(hdr) < min_score:
                                continue
                            if not any(all(f in hdr for f in st) for st in want):
                                continue
                            if _is_value_heading(cand):
                                continue
                            if any(not _is_exact_heading(cand, hdr, synonyms, f) for f in strict):
                                continue
                            rank = (len(hdr), -span, skip)
                            if best is None or rank > best[0]:
                                best = (rank, skip, span, cand)
                    if best is not None and best[1] > 0:
                        # The heading is NEARBY but not here: the lines in between are the previous
                        # section's roll-up and the next one's title. Walk to the heading rather than
                        # absorbing those lines INTO it — absorbing is what manufactured the phantom
                        # column that stole the service field.
                        #
                        # THEY ARE STILL THE OPEN BLOCK'S LINES, and that cost a whole section once:
                        # when the walk simply jumped, the lines it stepped over were never offered
                        # to the open block, so a section's heading was found and its three charge
                        # lines were walked past to the NEXT heading — the block ended up with no
                        # rows at all and was dropped as empty. Measured: a real statement's
                        # per-week service charges vanished in silence. A walked line is a row of
                        # whatever block is open; whether it is a CHARGE is the feed's question, not
                        # this reader's.
                        for skipped in lines[i:i + best[1]]:
                            if cur is None:
                                continue
                            cells = _row_cells(skipped, cur["columns"], cur["edges"])
                            if any(c for c in cells):
                                cur["rows"].append(cells)
                        i += best[1]
                        continue
                    if best is not None:
                        found = (best[2], best[3])
                    if found:
                        span, cand = found
                        cur = {"page": pi, "columns": cand, "rows": [],
                               "edges": _bounds_for(cand)}
                        out.append(cur)
                        i += span
                        continue
                    if cur is not None:
                        cells = _row_cells(lines[i], cur["columns"], cur["edges"])
                        if any(c for c in cells):
                            cur["rows"].append(cells)
                    i += 1
                try:
                    page.flush_cache()
                except Exception:
                    pass
    except UnreadablePdf:
        raise
    except Exception as e:
        raise UnreadablePdf("This PDF could not be opened: %s" % e) from e
    for b in out:
        b.pop("edges", None)
    return [b for b in out if b["rows"]]


def lines(contents) -> list:
    """Every printed LINE of the document, in order: `[{page, text}]`. PURE of app state.

    Not `extract_text`'s lines: words are grouped by the baseline they actually sit on, left to
    right, which is what makes a statement's "Invoice Number    0000C099C2496" one line. The label
    and the value are typeset as separate runs a couple of points apart, and `extract_text` returns
    them as two lines in the wrong order — so a document-level fact read from it reads as a label
    with no value, or a value with no label.
    """
    if not looks_like_pdf(contents):
        raise UnreadablePdf("These bytes are not a PDF.")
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
            if page_cap and len(pdf.pages) > page_cap:
                raise UnreadablePdf(
                    _bounds.too_large_note("PDF", len(pdf.pages), page_cap, unit="pages"))
            for pi, page in enumerate(pdf.pages, start=1):
                for line in _text_lines(_words(page)):
                    out.append({"page": pi, "text": line["text"]})
                try:
                    page.flush_cache()
                except Exception:
                    pass
    except UnreadablePdf:
        raise
    except Exception as e:
        raise UnreadablePdf("This PDF could not be opened: %s" % e) from e
    return out
