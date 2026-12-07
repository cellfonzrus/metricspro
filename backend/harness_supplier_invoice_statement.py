"""Proof harness: A STATEMENT IS NOT AN EXPORT — reading a typeset invoice (§COMMCALC-102).

WHY THIS EXISTS. The weekly carrier invoice arrives as a PDF inside a password-protected zip. It is
not an export: it is a TYPESET STATEMENT, with no ruling lines anywhere, so `pdf_table.pages` — which
reads ruled tables and is right to — found ZERO tables in it and the feed read as empty. `blocks`
is the second answer to "what is this PDF's table", and it measures its columns from the document's
OWN PRINTED HEADINGS rather than guessing them from whitespace.

Everything below is proved against a REAL PDF built here by `reportlab` (a shipped dependency), so
the reader is tested against real glyph positions rather than a hand-written word list. The fixture
reproduces, deliberately, every trap that was measured on the owner's own invoice:

  A  the document's own facts: invoice number, dates, and the THREE money facts a payment is made
     from, read off a page-one summary that is typeset in TWO COLUMNS
  B  a two-line heading is ONE column ("Tracking Number / Parent ID"), so the recon key lands
  C  the money column is the one that is BILLED, not the one that is published
  D  a section TITLE is not a heading, and a sentence about charges is not a table
  E  a day printed with no year takes the invoice's year, and rolls BACK across a new year
  F  a roll-up is not a charge, and a postcode is not money
  G  the crosscheck is performed against the figure the document prints for ITSELF
  Z  negative controls: each refusal is removed in turn and the read must go wrong

No DB, no network, no tenant's document and no tenant's password in this file. Run:
  cd backend && python3 harness_supplier_invoice_statement.py
"""
import io
import sys

sys.path.insert(0, ".")

from reportlab.pdfgen import canvas  # noqa: E402

from app.modules.commcalc import feed_shape as fs  # noqa: E402
from app.modules.commcalc import pdf_table as pt  # noqa: E402
from app.modules.commcalc import supplier_invoice_feed as sif  # noqa: E402

PASS = FAIL = 0


def ok(cond, msg):
    global PASS, FAIL
    if cond:
        PASS += 1
        print("  ok   %s" % msg)
    else:
        FAIL += 1
        print("  FAIL %s" % msg)


def eq(got, want, msg):
    ok(got == want, "%s (got %r, want %r)" % (msg, got, want))


def statement_pdf():
    """A typeset statement with NO ruling lines, carrying every trap named in the docstring."""
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(612, 792))
    c.setFont("Helvetica", 9)

    def put(x, y, t):
        c.drawString(x, y, t)

    y = 740
    put(60, y, "ACME PARCEL SERVICES")
    y -= 12
    # TRAP: a postcode in the sender's own address, printed in a money column further down too.
    put(60, y, "P O BOX 7247  BROOKLYN NY 11229")
    y -= 20
    put(60, y, "Invoice Number")
    put(220, y, "LKMXXPI123")
    y -= 12
    put(60, y, "Invoice Date")
    put(220, y, "12/05/2026")
    y -= 12
    put(60, y, "Due Date")
    put(220, y, "12/22/2026")
    y -= 12
    put(60, y, "Account Number")
    put(220, y, "11229W")
    y -= 20
    # TRAP: the summary is typeset in TWO COLUMNS, so one printed line carries two facts and the
    # LAST number on it is not this fact's value.
    put(60, y, "Charges This Period")
    put(220, y, "$ 2,000.00")
    put(330, y, "24 Service Charges")
    put(470, y, "$ 0.00")
    y -= 12
    put(60, y, "Amount Outstanding")
    put(220, y, "$ 0.00")
    y -= 12
    put(60, y, "Total Amount Outstanding")
    put(220, y, "$ 2,000.00")
    y -= 12
    put(60, y, "Total Incentive Savings This Period")
    put(260, y, "$ 500.00")
    y -= 20
    # TRAP: prose that names charges and savings, in the same type as everything else.
    put(60, y, "Your amount due this period includes these savings. Thank you for shipping.")
    c.showPage()

    c.setFont("Helvetica", 9)
    y = 740
    # TRAP: a section TITLE directly above the heading.
    put(60, y, "Outbound Shipment Detail")
    y -= 18
    # TRAP: a heading printed over TWO lines, one of whose columns is a phrase with spaces in it.
    put(60, y, "Ship")
    put(110, y, "Tracking")
    put(250, y, "Service")
    put(360, y, "Published")
    put(430, y, "Incentive")
    put(500, y, "Billed")
    y -= 10
    put(60, y, "Date")
    put(110, y, "Number / Parent ID")
    put(360, y, "Charge")
    put(430, y, "Credit")
    put(500, y, "Charge")
    y -= 16
    put(60, y, "12/01")
    put(110, y, "1Z999AA10123456784")
    put(250, y, "Next Day Air")
    put(360, y, "107.50")
    put(430, y, "-30.21")
    put(500, y, "77.29")
    y -= 12
    put(60, y, "12/02")
    put(110, y, "1Z999AA10123456785")
    put(250, y, "2nd Day Air")
    put(360, y, "60.00")
    put(430, y, "-10.00")
    put(500, y, "50.00")
    y -= 12
    # TRAP: an address line inside the table, its postcode landing in the BILLED CHARGE column.
    put(110, y, "BROOKLYN NY")
    put(500, y, "11229")
    y -= 12
    # TRAP: a section roll-up, a sum of the two lines already read.
    put(60, y, "Total Outbound")
    put(500, y, "127.29")
    y -= 30
    # TRAP: a second section that bills a FLAT charge and names no shipment at all.
    put(60, y, "Service Charges Summary")
    y -= 18
    put(60, y, "Ship")
    put(110, y, "Explanation")
    put(500, y, "Billed")
    y -= 10
    put(60, y, "Date")
    put(500, y, "Charge")
    y -= 16
    put(60, y, "12/05")
    put(110, y, "Weekly Service Charge")
    put(500, y, "1,872.71")
    c.showPage()
    c.save()
    return buf.getvalue()


PDF = statement_pdf()
LINES = pt.lines(PDF)
FACTS = sif.header_facts(LINES)
BLOCKS = pt.blocks(PDF, synonyms=sif.COLUMN_SYNONYMS, require=sif.STATEMENT_REQUIRE,
                   exact=sif.STATEMENT_EXACT)
TABLES = sif.statement_tables(BLOCKS, facts=FACTS)
ROWS, WARNINGS = [], []
for _t in TABLES:
    _res = sif.normalize(_t, org_id="org", source_id="src", connector="probe",
                         report_key="billing_invoice")
    ROWS += _res["rows"]
    WARNINGS += _res["warnings"]

print("\n== §0  THE DOCUMENT HAS NO RULED TABLE AT ALL ==")
ok(pt.looks_like_pdf(PDF), "the fixture really is a PDF, by its own bytes")
eq(len(pt.pages(PDF)), 0,
   "the ruled reader finds NOTHING here — which is why a second method had to exist")
ok(len(BLOCKS) > 0, "…and the positional reader finds the statement's blocks")

print("\n== §A  THE DOCUMENT'S OWN FACTS ==")
eq(FACTS.get("invoice_number"), "LKMXXPI123", "the invoice number")
eq(FACTS.get("invoice_date"), "12/05/2026", "the invoice date")
eq(FACTS.get("due_date"), "12/22/2026", "the due date")
eq(FACTS.get("account_ref"), "11229W", "the account the bill is addressed to")
eq(FACTS.get("charges_this_period"), "2,000.00",
   "charges THIS PERIOD, read as the FIRST money on a two-column line")
eq(FACTS.get("amount_outstanding"), "0.00", "what earlier periods still owe")
eq(FACTS.get("total_outstanding"), "2,000.00",
   "the total outstanding — NOT read as 'amount outstanding' with the word total in front")
eq(FACTS.get("incentive_savings"), "500.00", "the savings the statement credits")
ok(sif.HEADER_SYNONYMS["total_outstanding"] and sif.HEADER_SYNONYMS["amount_outstanding"],
   "the three money facts are kept apart, because paying the wrong one short-pays or double-pays")

print("\n== §B  A TWO-LINE HEADING IS ONE COLUMN, SO THE RECON KEY LANDS ==")
labels = [c["label"] for c in BLOCKS[0]["columns"]]
ok("Tracking Number / Parent ID" in labels,
   "'Tracking Number / Parent ID' is ONE column, not three fragments")
hdr = sif.map_headers(labels)
ok("shipment_ref" in hdr, "…so the shipment reference has a column at all")
refs = [r.get("shipment_ref") for r in ROWS if r.get("shipment_ref")]
eq(sorted(refs), ["1Z999AA10123456784", "1Z999AA10123456785"],
   "both tracking numbers land, under the field a reconciliation matches on")
runs = pt._heading_runs({"top": 0.0, "words": [
    {"text": "Number", "x0": 110.0, "x1": 142.0, "height": 9.0},
    {"text": "/", "x0": 144.5, "x1": 147.0, "height": 9.0},
    {"text": "Parent", "x0": 149.5, "x1": 176.0, "height": 9.0},
    {"text": "Charge", "x0": 360.0, "x1": 389.5, "height": 9.0},
]})
eq([r["text"] for r in runs], ["Number / Parent", "Charge"],
   "words under one em apart are one phrase; a real column gap is ten times that")

print("\n== §C  THE MONEY IS WHAT WE ARE BILLED, NOT WHAT IS PUBLISHED ==")
shipments = [r for r in ROWS if r.get("shipment_ref")]
eq(sorted(r["amount"] for r in shipments), [50.0, 77.29], "amount is the BILLED charge")
eq(sorted(r["published_amount"] for r in shipments), [60.0, 107.5],
   "the list price is kept, under its own field, where it cannot be mistaken for the bill")
eq(sorted(r["incentive_credit"] for r in shipments), [-30.21, -10.0],
   "and so is the credit between them")
ok(all(r["amount"] != r["published_amount"] for r in shipments),
   "the two really differ here — a fixture where they agreed would prove nothing")

print("\n== §D  A SECTION TITLE IS NOT A HEADING, AND A SENTENCE IS NOT A TABLE ==")
eq(len(BLOCKS), 2, "exactly two charge tables are found: the shipments and the flat charges")
for b in BLOCKS:
    lbls = " ".join(c["label"] for c in b["columns"]).lower()
    ok("outbound shipment detail" not in lbls,
       "the section title is not absorbed into the heading (%s…)" % lbls[:28])
    ok("thank you" not in lbls and "includes these savings" not in lbls,
       "the prose about savings did not become a table")
flat = [r for r in ROWS if not r.get("shipment_ref")]
eq([r.get("service") for r in flat], ["Weekly Service Charge"],
   "the flat-charge section lands too, under its 'Explanation' heading")

print("\n== §E  A DAY WITH NO YEAR TAKES THE INVOICE'S YEAR ==")
eq(sorted(r.get("charge_date") for r in ROWS),
   ["2026-12-01", "2026-12-02", "2026-12-05"],
   "every line is dated to its own printed day, not to the invoice date")
eq(sif.statement_day("12/01", "12/05/2026"), "2026-12-01", "the plain case")
eq(sif.statement_day("12/28", "01/05/2027"), "2026-12-28",
   "a month LATER than the invoice's belongs to the year BEFORE — a January bill pays December")
eq(sif.statement_day("13/40", "12/05/2026"), "",
   "a day that is not a day is refused, never nudged into one")
eq(sif.statement_day("12/01", ""), "",
   "with no invoice date there is no year to borrow, and the answer is nothing")

print("\n== §F  A ROLL-UP IS NOT A CHARGE, AND A POSTCODE IS NOT MONEY ==")
eq(len(ROWS), 3, "three charges are read: two shipments and one flat charge")
ok(all(abs(r["amount"] - 127.29) > 0.001 for r in ROWS),
   "the section roll-up of 127.29 is NOT among them")
ok(all(abs(r["amount"] - 11229.0) > 0.001 for r in ROWS),
   "the address line's postcode is NOT a charge of 11229")
ok(fs.is_rollup_prefix("Total Outbound"), "feed_shape owns 'does this say Total', and says yes")
ok(fs.is_rollup_prefix("Total Wireless") and not fs.is_total_label("Total Wireless"),
   "…and it is PREFIX-ONLY, which is exactly why it may be asked of a charge description and never "
   "of an identity cell — a carrier named 'Total Wireless' would be refused as a roll-up")
ok(fs.is_total_label("Total") and fs.is_total_label("Grand Total")
   and not fs.is_rollup_prefix("Grand Total"),
   "the stricter question stays where it was: the two are different questions, not two copies")
ok(not sif.is_statement_money("11229"), "a bare integer is not a statement's money")
ok(sif.is_statement_money("1,872.71") and sif.is_statement_money("$ 0.00")
   and sif.is_statement_money("-30.21"), "cents, a currency sign and a credit all are")

print("\n== §G  THE CROSSCHECK IS AGAINST THE DOCUMENT'S OWN FIGURE ==")
check = sif.crosscheck(ROWS, FACTS)
ok(check["ok"], "what was read agrees with what the statement prints for itself")
eq(check["read"], 2000.0, "the sum of the charges read")
eq(check["printed"], 2000.0, "the figure the document prints")
eq(check["gap"], 0.0, "no gap")
eq(WARNINGS.count(sif.NO_SHIPMENT_REF_NOTE), 1,
   "the flat-charge block warns about its own missing reference exactly once")
blind = sif.crosscheck(ROWS, {})
ok(not blind["ok"] and blind["printed"] is None,
   "a statement that prints no total of its own is UNVERIFIED, never ok — §CORE-53")

print("\n== §Z  NEGATIVE CONTROLS — each refusal removed in turn must break the read ==")
raw_rows = BLOCKS[0]["rows"]
ok(any(fs.is_rollup_prefix(c) for r in raw_rows for c in r),
   "control: the roll-up line really is among the rows the reader hands over")
ok(any(c == "11229" for r in raw_rows for c in r),
   "control: the postcode really is among them too")
admit = round(sum(sif.rc.money_or_none(r[5]) or 0.0 for r in raw_rows), 2)
ok(abs(admit - 2000.0) > 1.0,
   "control: admitting every printed line reads %.2f, not the 2000.00 the invoice charges" % admit)
no_runs = pt._heading_runs({"top": 0.0, "words": [
    {"text": "Number", "x0": 110.0, "x1": 142.0, "height": 0.0},
    {"text": "Parent", "x0": 149.5, "x1": 176.0, "height": 0.0},
]})
eq(len(no_runs), 2,
   "control: with no printed height to calibrate an em, the join is conservative and does NOT merge")
empty = sif.statement_tables([], facts=FACTS)
eq(empty, [], "control: no blocks is no tables, rather than a table of nothing")
eq(sif.statement_tables([{"columns": [{"label": "Ship Date"}], "rows": [["12/01"]]}],
                        facts=FACTS), [],
   "control: a block with no money column is not a charge table")

print("\n%d passed, %d failed" % (PASS, FAIL))
sys.exit(1 if FAIL else 0)
