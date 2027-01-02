"""THE ONE HOME for "what tabular data is in this message body" — HTML or plain text.

OWNER 2027-01-02: *"the email have data in teh body of the email not the attachment for all emails
coming from paramount which is the master agent, need a way to read those emails and then attach them
to the proper reporting"*.

THE CLASS, named rather than the instance (directive 2026-09-20). "What data did this message carry"
was answered in exactly ONE place — `email_sweep._attachments` — and that function can only see MIME
parts that have bytes of their own. A report printed INTO the body is therefore invisible to every
mailbox rule, every freshness check and every ingest journal: it cannot go stale, because it never
arrived. The only way in was a person pasting it, and only ONE such report had a door at all
(`paramount_kpi`, §COMMCALC-135), whose parser walked the document itself with BeautifulSoup — so it
could read an HTML copy of that one report and nothing else, not even the plain-text alternative of
the SAME report, which is exactly what a mail client hands you when you copy one out.

So there is one home, it reads both shapes a body arrives in, and every caller dereferences it.

WHAT A BODY TABLE BECOMES: a CSV part with a FILENAME. That is deliberate and it is the whole reason
this module is small. The platform already has a routing vocabulary — the mailbox's filename globs
(`ftp_sweep.match_upload_type`) — an ingest pipeline, a processed-message journal keyed on
(message_id, filename), payload ceilings and backlog collapse. A body rule of its own would be a
SECOND routing vocabulary answering the same question, which is the duplicate defect the house rules
forbid. So a body table is named from the message SUBJECT and flows through the door a file flows
through, unchanged.

SHAPES MEASURED on the master agent's own mail, 2027-01-02 (five reports: MTD Sales Performance,
Quota & Performance Targets, Retention & Operational Alerts, Zulu Alert, Marketplace Exposure):
  • an HTML <table>, and the tab-separated plain-text alternative of the same table;
  • every address cell wrapped in a maps hyperlink (HTML) or a [label](url) (copied out);
  • several tables in one body, told apart only by the line printed above them;
  • a row SHORTER than its header — the export simply stops mid-row;
  • a row LONGER than its header by a BLANK spacer cell, on eight of ten rows of one table and not
    on the other two, so one table carries both widths.

The last two are why alignment is a named decision here and not an accident of zip(): a value read
under the wrong heading is the silent-wrong-number class this house has paid for repeatedly.
"""
import csv
import io
import re
from html import unescape

# A run must be a header plus at least one row; a single tabbed line is a sentence with a tab in it.
_MIN_TEXT_ROWS = 2
# A part's name is derived from text a stranger wrote (the subject). Keep it to characters that can
# only ever be a name — no separator, no dot run, no control character can survive this.
_NAME_SAFE = re.compile(r"[^A-Za-z0-9 _+&()-]+")
_MD_LINK = re.compile(r"\[([^\]]*)\]\((?:[^)]*)\)")


def clean_cell(s):
    """One cell's text. Markdown links collapse to their LABEL, entities are unescaped, and all
    whitespace collapses to single spaces — a value is what a human reads in that box, never the URL
    behind it."""
    t = unescape(str(s if s is not None else ""))
    t = _MD_LINK.sub(r"\1", t)
    return re.sub(r"\s+", " ", t).strip()


def align(header, cells):
    """(row, note) — the row laid out under `header`, and the one-sentence reason it had to be moved.

    THE DECISION, kept in one named place because getting it wrong reads a value under the wrong
    heading and nothing goes red:
      • same width — as printed.
      • SHORTER — padded on the RIGHT. The export stopped mid-row, so the values it did print are its
        leading ones and each stays under the heading it was printed beneath.
      • LONGER — BLANK cells are dropped until the widths agree (the measured spacer column). A row
        still wider after that carries a value under no heading at all: it is truncated and REPORTED,
        never guessed into place.
    """
    w = len(header)
    row = list(cells)
    if len(row) == w:
        return row, ""
    if len(row) < w:
        return row + [""] * (w - len(row)), "a row was shorter than the header and was padded on the right"
    note = ""
    if len(row) > w:
        kept = []
        drop = len(row) - w
        for c in row:
            if drop and not c:
                drop -= 1
                continue
            kept.append(c)
        row = kept
        note = "a blank spacer cell was dropped to keep the values under their headings"
    if len(row) > w:
        row = row[:w]
        note = "a row was wider than the header: the cells under no heading were not read"
    return row, note


def _table(heading, rows):
    """Build the record from a header row plus data rows, aligning each and collecting the notes."""
    header = [clean_cell(c) for c in rows[0]]
    while header and not header[-1]:
        header.pop()
    if not header or not any(header):
        return None
    out, notes = [], []
    for raw in rows[1:]:
        cells = [clean_cell(c) for c in raw]
        if not any(cells):
            continue
        row, note = align(header, cells)
        if note and note not in notes:
            notes.append(note)
        out.append(row)
    if not out:
        return None
    return {"heading": clean_cell(heading), "header": header, "rows": out, "notes": notes}


def _tables_from_text(text):
    """Runs of consecutive tab-separated lines. The line above a run NAMES it."""
    lines = (text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    tables, run, heading, last_plain = [], [], "", ""
    for line in lines:
        if "\t" in line.strip():
            if not run:
                heading = last_plain
            run.append(line.split("\t"))
            continue
        if run:
            if len(run) >= _MIN_TEXT_ROWS:
                t = _table(heading, run)
                if t:
                    tables.append(t)
            run = []
        if line.strip():
            last_plain = line.strip()
    if run and len(run) >= _MIN_TEXT_ROWS:
        t = _table(heading, run)
        if t:
            tables.append(t)
    return tables


def _html_heading(table):
    """The nearest printed line ABOVE an HTML table — its own caption, else the previous text."""
    cap = table.find("caption")
    if cap is not None and cap.get_text(strip=True):
        return cap.get_text(" ", strip=True)
    node = table
    for _ in range(12):
        node = node.find_previous(string=True)
        if node is None:
            return ""
        txt = clean_cell(str(node))
        if txt:
            return txt
    return ""


def _tables_from_html(html):
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html or "", "html.parser")
    out = []
    for tb in soup.find_all("table"):
        trs = tb.find_all("tr")
        if len(trs) < 2:
            continue
        rows = [[c.get_text(" ", strip=True) for c in tr.find_all(["th", "td"])] for tr in trs]
        t = _table(_html_heading(tb), rows)
        if t:
            out.append(t)
    return out


def tables_in_body(html="", text=""):
    """Every table in this message body: [{heading, header, rows, notes}].

    Both shapes are read and the HTML wins when a message carries both, because a multipart/alternative
    mail sends the SAME report twice and the HTML copy is the one with the cell boundaries in it. Prose
    is never a table: a run needs a header and at least one row, which is what keeps "Zulu data updated
    through: 2026-12-07" from becoming a one-row feed.
    """
    if html and str(html).strip():
        got = _tables_from_html(html)
        if got:
            return got
    return _tables_from_text(text or "")


def as_csv(table):
    """One table → CSV bytes, so it can ride the upload doors a file rides."""
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(table.get("header") or [])
    for r in table.get("rows") or []:
        w.writerow(r)
    return buf.getvalue().encode("utf-8")


def safe_name(s, limit=80):
    """Text a stranger wrote → something that can only be a filename. The subject names the part, so
    it is carried into a filename comparison and an ingest journal: a separator, a dot run or a
    newline in it has no business surviving."""
    t = _NAME_SAFE.sub(" ", clean_cell(s))
    t = re.sub(r"\s+", " ", t).strip()
    return t[:limit].strip() or "message body"


def body_parts(subject, tables):
    """[(filename, csv_bytes)] — this body's tables as named CSV parts.

    Named from the SUBJECT so the mailbox's EXISTING filename rules route them, with no second
    routing vocabulary to keep in step. With more than one table the heading distinguishes them (and
    a position when two headings are the same), so a rule can name one section of a report.
    """
    tables = list(tables or [])
    base = safe_name(subject)
    out, used = [], set()
    for i, t in enumerate(tables, 1):
        if len(tables) == 1:
            stem = base
        else:
            tail = safe_name(t.get("heading") or "", limit=40)
            stem = f"{base} - {tail}" if tail else f"{base} - table {i}"
        name = f"{stem}.csv"
        if name.lower() in used:
            name = f"{stem} ({i}).csv"
        used.add(name.lower())
        out.append((name, as_csv(t)))
    return out
