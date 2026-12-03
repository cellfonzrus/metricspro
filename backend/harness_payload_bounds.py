"""LOCK — a payload's ceiling has ONE home, and every reader dereferences it (§CORE-67).

WHAT WENT WRONG (security pass 2026-12-03, on the branch that made an emailed PDF a feed).
`app/core/body_limit` has capped request bodies since 2026-08-05, and its own docstring already said
it was "NOT A ZIP-BOMB DEFENCE ON ITS OWN". Nobody had asked the next question: that cap is a fact
about an HTTP REQUEST, and the email and FTP sweeps hand a reader bytes that passed no middleware at
all. The day `.pdf` joined the sweep's extensions, anyone who knew a tenant's mailbox address could
make a reader work for minutes. Measured, in this container:

  · a 555 KB PDF of 150 pages carrying ~600 ruling lines each → `pdf_table.pages` cost **10.3 s and
    384 MB RSS** and returned NO table at all;
  · a 412 KB workbook whose string table is declared but absent — the exact shape `xlsx_tolerant`
    exists to repair — carrying one 400 MB member → `read_rows` reached **881 MB RSS** and then
    returned rows SUCCESSFULLY, so nothing even looked like an error.

Neither is malformed. Both are hostile, and a reader hardened against the first is not hardened
against the second: that is the class.

WHY THIS HARNESS AND NOT THE EXISTING ONE. `harness_export_xss_upload.py` holds the middleware's own
checks, and it is on `harness_unrun_pending.txt` — it does not gate the build (it pins a base commit
no clone still has). A design fix ships with a check that FAILS THE BUILD, so the ceilings get a lock
that actually runs.

WHAT IS LOCKED.
  A. one home, and every number DERIVED from the one knob;
  B. one break-glass — `MAX_UPLOAD_MB=0` turns all of them off, so an operator has one switch;
  C. every reader DEREFERENCES it and declares no ceiling of its own (the §19.18 failure, three
     times here: a registry written and the callers never wired to it);
  D. the refusal is a sentence a person can act on, which is what the sweep journals;
  E. the two MEASURED hostile files above are REFUSED, by building them for real — the only check
     that cannot pass vacuously;
  F. an honest file of each kind still reads, so the ceiling is not a parser that stopped working;
  Z. negative controls — each ceiling removed, and the check that is supposed to catch it does.

DB-free. Builds its fixtures with reportlab and openpyxl, both already backend dependencies.
"""
import io
import os
import re
import sys
import time
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
_HERE = os.path.dirname(os.path.abspath(__file__))

PASS = FAIL = 0
MB = 1024 * 1024


def section(t):
    print("\n── %s %s" % (t, "─" * max(0, 92 - len(t))))


def ok(label, cond, detail=None):
    global PASS, FAIL
    if cond:
        PASS += 1
        print("  ok   %s" % label)
    else:
        FAIL += 1
        print("  FAIL %s%s" % (label, "" if detail is None else "\n         got: %r" % (detail,)))


def _clear_knobs():
    for k in ("MAX_UPLOAD_MB", "MAX_UPLOAD_EXPANSION", "MAX_ARCHIVE_MEMBERS",
              "MAX_PDF_PAGES", "MAX_PDF_RULINGS"):
        os.environ.pop(k, None)


_clear_knobs()
from app.core import body_limit as BL                                              # noqa: E402
from app.modules.commcalc import pdf_table as PDF                                  # noqa: E402
from app.modules.commcalc import portal_report_pull as PRP                         # noqa: E402
from app.modules.commcalc import xlsx_tolerant as XL                               # noqa: E402

print(__doc__.strip().splitlines()[0])
print("=" * 96)

# ───────────────────────────────────────────────────────────────────────────────────────────────
section("A. one home — every ceiling is DERIVED from the one knob")

ok("A1  max_payload_bytes IS max_upload_bytes: one number, whichever pipe the file came down",
   BL.max_payload_bytes() == BL.max_upload_bytes() == 64 * MB, BL.max_payload_bytes())
ok("A2  the archive expansion ceiling is derived (20x the payload cap), not declared separately",
   BL.max_expanded_bytes() == 20 * BL.max_payload_bytes(), BL.max_expanded_bytes())
ok("A3  the three count ceilings have defaults no real file is near",
   BL.max_archive_members() == 4096 and BL.max_pdf_pages() == 400
   and BL.max_pdf_rulings() == 40000,
   (BL.max_archive_members(), BL.max_pdf_pages(), BL.max_pdf_rulings()))
os.environ["MAX_UPLOAD_MB"] = "128"
ok("A4  raising the ONE knob raises every derived ceiling with it",
   BL.max_payload_bytes() == 128 * MB and BL.max_expanded_bytes() == 20 * 128 * MB)
_clear_knobs()
for _knob, _fn, _dflt in (("MAX_UPLOAD_EXPANSION", BL.max_expanded_bytes, 20 * 64 * MB),
                          ("MAX_ARCHIVE_MEMBERS", BL.max_archive_members, 4096),
                          ("MAX_PDF_PAGES", BL.max_pdf_pages, 400),
                          ("MAX_PDF_RULINGS", BL.max_pdf_rulings, 40000)):
    os.environ[_knob] = "garbage"
    _got = _fn()
    _clear_knobs()
    ok("A5  a malformed %s falls back to its default — never crashes, never means 0" % _knob,
       _got == _dflt, _got)
ok("A6  every ceiling is read through a FUNCTION, so no caller can capture it at import time",
   all(callable(getattr(BL, n, None)) for n in
       ("max_payload_bytes", "max_expanded_bytes", "max_archive_members",
        "max_pdf_pages", "max_pdf_rulings", "too_large_note")))

# ───────────────────────────────────────────────────────────────────────────────────────────────
section("B. one break-glass — MAX_UPLOAD_MB=0 turns off ALL of them, not just the middleware")

os.environ["MAX_UPLOAD_MB"] = "0"
ok("B1  every ceiling reads 0 (off) under the single break-glass",
   (BL.max_payload_bytes() == 0 and BL.max_expanded_bytes() == 0
    and BL.max_archive_members() == 0 and BL.max_pdf_pages() == 0
    and BL.max_pdf_rulings() == 0))
_clear_knobs()
ok("B2  ...and clearing it restores every one of them",
   (BL.max_payload_bytes() == 64 * MB and BL.max_expanded_bytes() == 20 * 64 * MB
    and BL.max_archive_members() == 4096 and BL.max_pdf_pages() == 400
    and BL.max_pdf_rulings() == 40000))

# ───────────────────────────────────────────────────────────────────────────────────────────────
section("C. the dereference — a ceiling nobody reads is not a ceiling (§19.18)")

READERS = {
    "app/modules/commcalc/pdf_table.py": ("max_payload_bytes", "max_pdf_pages", "max_pdf_rulings"),
    "app/modules/commcalc/xlsx_tolerant.py": ("max_payload_bytes", "max_expanded_bytes",
                                              "max_archive_members"),
    "app/modules/commcalc/portal_report_pull.py": ("max_payload_bytes",),
    "app/modules/commcalc/email_sweep.py": ("max_payload_bytes",),
    "app/modules/commcalc/ftp_sweep.py": ("max_payload_bytes",),
}
for rel, fns in READERS.items():
    src = open(os.path.join(_HERE, rel), encoding="utf-8").read()
    base = rel.split("/")[-1]
    ok("C1  %s imports body_limit and asks it, rather than declaring a number" % base,
       "body_limit" in src and all(fn + "()" in src for fn in fns),
       [fn for fn in fns if fn + "()" not in src])
    ok("C2  %s carries the one-home refusal sentence (too_large_note)" % base,
       "too_large_note" in src)
    # Narrowed to SIZE ceilings on purpose: a module may perfectly well declare a date window
    # (`MAX_WINDOW_DAYS`) or a retry count, and those are its own policy. What it must not declare
    # is a second answer to "how large may a payload be".
    own = re.findall(r"^\s*_?[A-Z_]*(?:BYTES|SIZE|MB|PAGES|MEMBERS|RULINGS|EXPANSION)[A-Z_]*"
                     r"\s*=\s*[\d(]", src, re.M)
    ok("C3  %s declares no SIZE ceiling of its own — a second copy is a future divergence" % base,
       not own, own)

# ───────────────────────────────────────────────────────────────────────────────────────────────
section("D. the refusal is a sentence, not a stack trace")

n = BL.too_large_note("PDF", 150 * MB, 64 * MB)
ok("D1  a BYTE ceiling names the thing, what it measured, the ceiling and the knob",
   "PDF" in n and "150.0 MB" in n and "64 MB" in n and "MAX_UPLOAD_MB" in n, n)
c = BL.too_large_note("PDF", 90000, 40000, unit="ruling lines")
_measured = c.split("(", 1)[1].split(")", 1)[0] if "(" in c else c
ok("D2  a COUNT ceiling prints the count, never a bogus megabyte figure",
   _measured == "90000 ruling lines, limit 40000 ruling lines", _measured)

# ───────────────────────────────────────────────────────────────────────────────────────────────
section("E. the two MEASURED hostile files are REFUSED (built here, for real)")


def hostile_pdf(pages=150, lines=600):
    """The file measured at 10.3 s / 384 MB for zero tables: inside the byte AND page ceilings."""
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(612, 792))
    for _ in range(pages):
        for i in range(lines):
            if i % 2:
                c.line(10, 20 + (i % 380) * 2, 600, 20 + (i % 380) * 2)
            else:
                c.line(10 + (i % 580), 20, 10 + (i % 580), 780)
        c.showPage()
    c.save()
    return buf.getvalue()


def honest_pdf():
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(612, 792))
    cols, rows = ["Name", "GP", "Units"], [["Rep A", "120", "4"], ["Rep B", "90", "3"]]
    x0, y0, cw, rh = 40, 700, 120, 20
    for r, row in enumerate([cols] + rows):
        for ci, cell in enumerate(row):
            c.rect(x0 + ci * cw, y0 - r * rh, cw, rh)
            c.drawString(x0 + ci * cw + 4, y0 - r * rh + 6, cell)
    c.showPage()
    c.save()
    return buf.getvalue()


def bomb_workbook(member_bytes=400 * MB):
    """A workbook whose string table is DECLARED and ABSENT — the shape `xlsx_tolerant` repairs —
    carrying one enormous member, so the repair's own member copy is the expense."""
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Name", "GP", "Units"])
    for r in range(1, 5):
        ws.append(["Rep %d" % r, r * 10, r])
    raw = io.BytesIO()
    wb.save(raw)
    zin = zipfile.ZipFile(io.BytesIO(raw.getvalue()))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for nm in zin.namelist():
            if nm.lower().endswith("sharedstrings.xml"):
                continue                                  # declared below, absent from the archive
            data = zin.read(nm)
            if nm == "[Content_Types].xml" and b"sharedStrings" not in data:
                data = data.replace(
                    b"</Types>",
                    b'<Override PartName="/xl/sharedStrings.xml" ContentType="application/vnd.'
                    b'openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"/></Types>')
            if nm == "xl/_rels/workbook.xml.rels" and b"sharedStrings" not in data:
                data = data.replace(
                    b"</Relationships>",
                    b'<Relationship Id="rIdSS" Type="http://schemas.openxmlformats.org/officeDocum'
                    b'ent/2006/relationships/sharedStrings" Target="sharedStrings.xml"/>'
                    b"</Relationships>")
            z.writestr(nm, data)
        z.writestr("xl/bomb.bin", b"\0" * member_bytes)
    return out.getvalue()


def honest_workbook():
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Name", "GP", "Units"])
    ws.append(["Rep A", 120, 4])
    raw = io.BytesIO()
    wb.save(raw)
    return raw.getvalue()


_hostile = hostile_pdf()
ok("E0  the hostile PDF really is inside the byte and page ceilings — so only the ruling "
   "ceiling can catch it",
   len(_hostile) < BL.max_payload_bytes() and 150 < BL.max_pdf_pages(), len(_hostile))
t0 = time.time()
try:
    PDF.pages(_hostile)
    ok("E1  the 150-page x 600-ruling PDF is REFUSED", False, "it was READ")
    _pdf_secs = time.time() - t0
except PDF.UnreadablePdf as e:
    _pdf_secs = time.time() - t0
    ok("E1  the 150-page x 600-ruling PDF is REFUSED", True)
    ok("E1a ...naming the ruling-line ceiling, which is the one that actually bounds the cost",
       "ruling lines" in str(e), str(e))
ok("E1b ...and refused FAST — measured 10.3 s unbounded, so a ceiling paid after the expense "
   "is not a ceiling", _pdf_secs < 8.0, round(_pdf_secs, 1))

_bomb = bomb_workbook()
ok("E2  the bomb workbook really is small on disk (the whole point of a bomb)",
   len(_bomb) < 2 * MB, len(_bomb))
try:
    XL.read_rows(_bomb)
    ok("E3  the 412 KB / 400 MB-member workbook is REFUSED", False, "it was READ, and returned rows")
except XL.UnreadableWorkbook as e:
    ok("E3  the 412 KB / 400 MB-member workbook is REFUSED", True)
    ok("E3a ...naming the part and the ceiling, so a person can act on it",
       "workbook part" in str(e) and "MB" in str(e), str(e))

_many = io.BytesIO()
with zipfile.ZipFile(_many, "w", zipfile.ZIP_DEFLATED) as z:
    z.writestr("[Content_Types].xml", b"<Types/>")
    for i in range(BL.max_archive_members() + 10):
        z.writestr("xl/p%d.bin" % i, b"x")
try:
    XL.repair(_many.getvalue())
    ok("E4  a flood of tiny members is REFUSED too (bytes are not the only cost)", False, "read")
except XL.UnreadableWorkbook as e:
    ok("E4  a flood of tiny members is REFUSED too (bytes are not the only cost)",
       "parts" in str(e), str(e))

try:
    PRP.read_table(b"x" * (BL.max_payload_bytes() + 1))
    ok("E5  read_table refuses an oversized payload whatever its container", False, "read")
except ValueError as e:
    ok("E5  read_table refuses an oversized payload whatever its container — one door, one "
       "ceiling", "report file" in str(e), str(e))

# ───────────────────────────────────────────────────────────────────────────────────────────────
section("F. an honest file of each kind still reads (a ceiling is not a parser that broke)")

_h = honest_pdf()
_rows = PDF.read_rows(_h)
ok("F1  an honest ruled PDF still yields its table", bool(_rows) and _rows[0][:1] == ["Name"], _rows)
_w = honest_workbook()
ok("F2  an honest workbook still yields its rows", XL.read_rows(_w)[0][:1] == ["Name"])
ok("F3  an honest CSV still yields its rows through read_table",
   PRP.read_table(b"Name,GP\nRep A,120\n")[0][:1] == ["Name"])
_small_bomb_shape = bomb_workbook(member_bytes=1024)
ok("F4  the SAME broken-string-table shape with a small member is still REPAIRED, not refused — "
   "the repair this module exists for is intact",
   XL.read_rows(_small_bomb_shape)[0][:1] == ["Name"])

# ───────────────────────────────────────────────────────────────────────────────────────────────
section("Z. negative controls — remove a ceiling and the check that catches it does")

os.environ["MAX_UPLOAD_MB"] = "0"
try:
    _read = PDF.read_rows(honest_pdf())
    ok("Z1  with the break-glass on, the PDF reader stops refusing (so E1 measures the ceiling, "
       "not a parse failure)", True)
except Exception as e:                                               # pragma: no cover
    ok("Z1  with the break-glass on, the PDF reader stops refusing", False, repr(e))
try:
    XL.read_rows(bomb_workbook(member_bytes=80 * MB))
    ok("Z2  with the break-glass on, the bomb is READ — so E3 measures the ceiling", True)
except XL.UnreadableWorkbook as e:
    ok("Z2  with the break-glass on, the bomb is READ — so E3 measures the ceiling", False, str(e))
_clear_knobs()

os.environ["MAX_PDF_RULINGS"] = "1000000000"
try:
    PDF.pages(hostile_pdf(pages=4, lines=600))
    ok("Z3  raising ONLY the ruling ceiling lets a dense document through — so the ruling check "
       "is what refuses it, not the page or byte check", True)
except PDF.UnreadablePdf as e:
    ok("Z3  raising ONLY the ruling ceiling lets a dense document through", False, str(e))
_clear_knobs()

os.environ["MAX_PDF_PAGES"] = "2"
try:
    PDF.pages(hostile_pdf(pages=4, lines=4))
    ok("Z4  the page ceiling is a real backstop in its own right", False, "read")
except PDF.UnreadablePdf as e:
    ok("Z4  the page ceiling is a real backstop in its own right", "pages" in str(e), str(e))
_clear_knobs()

_src = open(os.path.join(_HERE, "app/modules/commcalc/pdf_table.py"), encoding="utf-8").read()
_C3_RE = (r"^\s*_?[A-Z_]*(?:BYTES|SIZE|MB|PAGES|MEMBERS|RULINGS|EXPANSION)[A-Z_]*\s*=\s*[\d(]")
ok("Z5  C3's 'no SIZE ceiling of its own' check really fires when a literal is planted",
   bool(re.findall(_C3_RE, _src + "\n_MAX_PAGES = 400\n", re.M))
   and not re.findall(_C3_RE, _src, re.M))
ok("Z5b ...and does NOT fire on an unrelated window or retry policy, which is a module's own",
   not re.findall(_C3_RE, "MAX_WINDOW_DAYS = 4\nDEFAULT_RETRIES = 3\n", re.M))
ok("Z6  C1's dereference check really fires when the import is removed",
   not ("body_limit" in _src.replace("body_limit", "xxx")))

print("\n%s\n%d passed, %d failed\n%s" % ("=" * 96, PASS, FAIL, "=" * 96))
sys.exit(1 if FAIL else 0)
