"""WHAT ONE LINE OF A SUPPLIER'S INVOICE SAYS — pure, supplier-neutral (index §COMMCALC-38).

THE OWNER'S WORDS (2026-10-27): *"i want to pull in invoices from ups and then compare to the sales
reports to make sure every single shipment is being paid for and cash collected by the sales reps,
the time should be recorded so incase the payment is not taken then it shoudl be addressed with the
employees … make it as a recon under supplier / distribuot"*.

WHAT THIS MODULE IS. The parse half: a downloaded supplier-invoice export → normalized invoice lines.
PURE — rows in, dicts out, no DB, no browser, no network. The pull is the existing one loop
(`portal_report_pull`, §COMMCALC-07) and the recon is its own change that READS these rows.

WHY IT IS SUPPLIER-NEUTRAL, AND WHY IT IS NOT `vip_invoices`. The platform already holds distributor
invoices in `commcalc.vip_invoices` / `vip_invoice_lines` (mig 008). Those tables are keyed on one
portal's internal invoice id, carry no supplier or source column at all, and are read by the P&L, the
balance sheet, device COGS and the Distributor Invoices report. Landing a second supplier's invoices
in them would make every one of those readers wrong, silently, on money. So "a supplier invoice" gets
a home that names no supplier — and `vip_invoices` is named in the index as the sibling that should
fold into this one, with the reason it has not yet (it sits on money paths another change owns).
That is an EXCUSED sibling, stated, not an unnoticed duplicate.

THE COLUMN VOCABULARY IS DECLARED. House synonyms below cover what a parcel-carrier or distributor
export usually calls these facts; a tenant whose export says something else adds it in
`portal_calibration.column_synonyms` (RULE TWO — config, never a code change). No supplier's name, no
service name and no tenant's spelling appears in this file.

WHAT A BLANK MEANS, DELIBERATELY. A charge cell that says nothing reads as None, never 0.0. A $0.00
charge asserts the supplier billed nothing for this shipment; a blank asserts nothing at all, and a
recon that cannot tell them apart will report a shipment as "collected in full" because both sides
were zero. Same lesson as §COMMCALC-33, in the place it would have cost the most.

Proof: `backend/harness_supplier_invoice_feed.py` (DB-free, browser-free).
"""
import re

from app.modules.commcalc import feed_shape as _fs       # THE one home for "is this a totals line"
from app.modules.commcalc import report_columns as rc
from app.modules.commcalc.merchant_portals import iso_date
from datetime import date as _date

# ── the facts an invoice line can carry ──────────────────────────────────────────────────────────
# The AXES of an invoice, never a supplier's or a service's name: which invoice, when, who was billed,
# what the charge was for, what it cost, and the two references that let a shipment be found again.
COLUMN_SYNONYMS = {
    "invoice_number": ("invoice number", "invoice no", "invoice", "invoice id", "bill number",
                       "statement number", "document number"),
    "invoice_date": ("invoice date", "bill date", "statement date", "billing date", "issue date"),
    "due_date": ("due date", "payment due", "payment due date", "net due date"),
    "charge_date": ("shipped date", "ship date", "pickup date", "transaction date", "service date",
                    "delivery date", "date"),
    "store_code": ("store code", "store number", "store no", "store id", "center", "center number",
                   "location code", "location number", "account number", "shipper number",
                   "account", "franchise id"),
    "store_label": ("store", "store name", "location", "location name", "shipper name", "branch",
                    "site", "bill to", "bill to name", "dba"),
    # THE recon key: the supplier's own per-shipment identifier.
    "shipment_ref": ("tracking number", "tracking no", "tracking", "shipment number",
                     "shipment id", "package id", "waybill", "waybill number", "airbill",
                     "pro number", "barcode"),
    # What the counter typed when the shipment was created — a receipt or transaction number on the
    # POS side. Where the export carries it the recon match is exact rather than inferred.
    "counter_ref": ("reference", "reference number", "reference 1", "reference no",
                    "customer reference", "shipper reference", "receipt", "receipt number",
                    "transaction number", "transaction id", "order number", "po number"),
    # "explanation" joined 2026-12-07: a statement's per-shipment sections name the SERVICE, and its
    # flat-charge sections (a weekly fee, a per-device rental) name the charge under a heading that
    # explains it. Both answer "what was this charge for", so both are this field — a statement whose
    # flat charges had no recognised description column would have landed its shipments and silently
    # dropped the rest of the bill.
    "service": ("service", "service type", "service level", "service description", "description",
                "charge description", "explanation", "product", "item", "charge type", "detail"),
    "quantity": ("quantity", "qty", "pieces", "packages", "units", "count"),
    "weight": ("weight", "billed weight", "actual weight", "dim weight"),
    "amount": ("billed charge", "net charge", "net amount", "total charge", "charge", "amount",
               "line total", "extended amount", "billed amount", "total"),
    # THE TWO HALVES OF A DISCOUNTED CHARGE, added 2026-12-07 (§COMMCALC-102). A statement that
    # negotiates rates prints THREE money columns — what the charge would list at, the credit, and
    # what we are actually billed — and `amount` must be the last of those: it is the money that
    # leaves the bank account, so it is the money a reconciliation and a payment are about.
    #
    # THIS IS NOT COSMETIC. Before these two fields existed, every one of those columns matched
    # `amount` through the bare synonym "charge", and the FIRST of them won: measured on a real
    # statement, every line's amount read as the LIST price. One shipment billed $77.29 would have
    # reconciled, and been paid, as $107.50. Naming the other two columns is what makes the one that
    # matters unambiguous — the same reason `net sales` has to outrank `sales`.
    "published_amount": ("published charge", "published amount", "list charge", "list amount",
                         "gross charge", "standard charge", "rate charge"),
    "incentive_credit": ("incentive credit", "incentive discount", "discount credit", "discount",
                         "credit", "rebate"),
}

# Why a line could not be used, as a shared vocabulary rather than local prose — a consumer must be
# able to tell "the export did not carry this" from "the export said nothing on this row".
SKIP_NO_INVOICE = "no_invoice_number"
SKIP_NO_DATE = "no_date"
SKIP_NO_AMOUNT = "no_amount"
SKIP_REASONS = (SKIP_NO_INVOICE, SKIP_NO_DATE, SKIP_NO_AMOUNT)

# Which reference a recon may match a shipment on. An ALLOWLIST: a reference kind added later reads
# as NOT matchable until somebody rules on it, rather than silently becoming a join key (the
# `component_is_evidence` shape, index §66).
MATCH_KEYS = ("shipment_ref", "counter_ref")

#: Said ONCE when nothing in a report carries a shipment reference, because it decides how a recon
#: can match at all. A CONSTANT because a statement is read a block at a time: a document whose
#: shipments are all referenced still has sections that bill a flat fee and name no shipment, and a
#: per-block warning told the owner his fully-referenced invoice could not be matched at all.
NO_SHIPMENT_REF_NOTE = ("No line of this export carries a shipment reference, so a reconciliation "
                        "against the sales reports cannot match shipment-for-shipment. Declare the "
                        "shipment_ref column for this report if the export has one.")

_LINE_FIELDS = ("invoice_number", "invoice_date", "due_date", "charge_date", "store_code",
                "store_label", "store_key", "shipment_ref", "shipment_key", "counter_ref",
                "counter_key", "service", "quantity", "weight", "amount", "published_amount",
                "incentive_credit", "source_line")


def match_key(value):
    """A reference as the recon will compare it. `report_columns.norm` and only that — the supplier
    prints `1Z 999 AA1 01 2345 6784` and the POS prints `1Z999AA1012345 6784`, and if the two sides
    normalize under different rules the shipment is reported as unbilled on one side and uncollected
    on the other. ONE rule, dereferenced."""
    return rc.norm(value)


def column_vocabulary(extra=None):
    """THIS feed's column vocabulary, with a tenant's declared spellings merged in. PURE.

    Exists so the statement reader and `normalize` cannot be handed different vocabularies: the
    reader finds a heading with it and `normalize` binds the columns with it, and a second merge
    would be two answers to "what does this tenant call its columns" — one of them finding a header
    the other cannot read.
    """
    return rc.merge_synonyms(COLUMN_SYNONYMS, extra if isinstance(extra, dict) else None)


def map_headers(header_row, synonyms=None):
    """{field: column index} over THIS feed's vocabulary. The mechanism is the one home's
    (§COMMCALC-38); what is local is the vocabulary above."""
    return rc.map_headers(header_row, COLUMN_SYNONYMS, synonyms)


def header_score(row, synonyms=None) -> int:
    """How many of our fields a row looks like — what `portal_report_pull.read_table` uses to tell
    the real header from the banner a portal prints above it."""
    return rc.header_score(row, COLUMN_SYNONYMS, synonyms)


def normalize(table, *, calibration=None, org_id=None, source_id=None, connector=None,
              report_key=None, resolve_store=None, store_code_default=None):
    """One exported supplier invoice → `{rows, skipped, warnings, headers}`. PURE.

    One row per invoice LINE. A line is kept when it names its invoice, a date and a charge; anything
    else is SKIPPED with its reason and reported, never coerced into a usable-looking row. The store
    is resolved through the platform's one resolver when the caller passes it (`coa.store_resolver`,
    §64) — this module resolves nothing itself, so there is no second store vocabulary to drift.
    """
    cal = calibration if isinstance(calibration, dict) else {}
    syn = cal.get("column_synonyms") if isinstance(cal.get("column_synonyms"), dict) else None
    rows, skipped, warnings = [], [], []
    table = [r for r in (table or []) if r is not None]
    if not table:
        return {"rows": [], "skipped": [], "warnings": ["This export held no rows."], "headers": {}}

    hdr = map_headers(table[0], syn)
    if not hdr:
        return {"rows": [], "skipped": [],
                "warnings": ["No column of this export was recognised. Declare this report's "
                             "column_synonyms on the source and pull it again."],
                "headers": {}}
    for field in ("invoice_number", "amount"):
        if field not in hdr:
            warnings.append("This export carries no %s column, so every line of it is unusable "
                            "until one is declared." % field.replace("_", " "))

    for raw in table[1:]:
        if not any(str(c or "").strip() for c in (raw or [])):
            continue
        get = lambda f: rc.cell(raw, hdr.get(f))                      # noqa: E731
        inv = str(get("invoice_number") or "").strip()
        amount = rc.money_or_none(get("amount"))
        charge_date = iso_date(get("charge_date")) or iso_date(get("invoice_date"))
        if not inv:
            skipped.append({"why": SKIP_NO_INVOICE, "line": raw[:8]})
            continue
        if not charge_date:
            skipped.append({"why": SKIP_NO_DATE, "line": raw[:8], "invoice_number": inv})
            continue
        if amount is None:
            # Reported, never filled in with a zero: a blank charge is not a free shipment, and a
            # recon told it was free would close the line as collected.
            skipped.append({"why": SKIP_NO_AMOUNT, "line": raw[:8], "invoice_number": inv})
            continue
        code = str(get("store_code") or "").strip() or (store_code_default or "")
        label = str(get("store_label") or "").strip()
        if resolve_store is not None:
            try:
                hit = resolve_store(code or label) or resolve_store(label) or None
            except Exception:
                hit = None
            if hit:
                code = str(hit.get("store_code") or code or "").strip()
                label = str(hit.get("store_label") or hit.get("address") or label or "").strip()
        ship = str(get("shipment_ref") or "").strip()
        counter = str(get("counter_ref") or "").strip()
        rows.append({
            "org_id": org_id, "source_id": source_id, "supplier_key": connector,
            "report_key": report_key,
            "invoice_number": inv,
            "invoice_date": iso_date(get("invoice_date")),
            "due_date": iso_date(get("due_date")),
            "charge_date": charge_date,
            "store_code": code or None, "store_label": label or None,
            "store_key": rc.norm(code or label) or "",
            "shipment_ref": ship or None, "shipment_key": match_key(ship),
            "counter_ref": counter or None, "counter_key": match_key(counter),
            "service": str(get("service") or "").strip() or None,
            "quantity": rc.money_or_none(get("quantity")),
            "weight": rc.money_or_none(get("weight")),
            "amount": amount,
            # Blank stays blank, never 0.0: a statement that does not negotiate rates prints no
            # published column at all, and a zero there would assert a 100% discount.
            "published_amount": rc.money_or_none(get("published_amount")),
            "incentive_credit": rc.money_or_none(get("incentive_credit")),
            "source_line": [None if c is None else str(c) for c in raw][:40],
        })
    if rows and not any(r["shipment_key"] for r in rows):
        # Said once, up front, because it decides how the recon can match at all — and a recon that
        # matched on day and amount without saying so would read as exact when it is not.
        warnings.append(NO_SHIPMENT_REF_NOTE)
    return {"rows": rows, "skipped": skipped, "warnings": warnings, "headers": hdr}


def line_key(r):
    """The natural key of one invoice line. A re-pull of an invoice must RESTATE its lines rather
    than landing them twice, and an invoice's own line numbering is not in every export — so the key
    is what identifies the charge: the invoice, the shipment, the service and the day."""
    return (str(r.get("invoice_number") or ""), str(r.get("shipment_key") or ""),
            rc.norm(r.get("service")), str(r.get("charge_date") or ""))


def dedupe(rows):
    """Lines that share the natural key SUMMED, not overwritten. A supplier that bills one shipment
    twice on one invoice (a surcharge printed as its own line with the same description) is $X + $Y
    owed, and keeping the last line would silently drop the rest."""
    out, order = {}, []
    for r in rows or []:
        k = line_key(r)
        if k not in out:
            out[k] = dict(r)
            order.append(k)
            continue
        cur = out[k]
        for f in ("amount", "published_amount", "incentive_credit", "quantity", "weight"):
            a, b = cur.get(f), r.get(f)
            cur[f] = b if a is None else (a if b is None else a + b)
    return [out[k] for k in order]


def totals_by_invoice(rows):
    """Σ per invoice — what a header check compares against the supplier's own printed total."""
    out = {}
    for r in rows or []:
        k = str(r.get("invoice_number") or "")
        out[k] = round((out.get(k) or 0.0) + (r.get("amount") or 0.0), 2)
    return out


# ── A TYPESET STATEMENT, AS OPPOSED TO AN EXPORT (§COMMCALC-102) ──────────────────────────────────
# Owner, 2026-12-07: *"i added a billing invoice as a email ingest from the ups billing which will
# come every week in a zip pdf file with a password"*.
#
# WHAT IS DIFFERENT ABOUT A STATEMENT, and why `normalize` above could not simply be pointed at one.
# An EXPORT is one table: a header, then a row per record, every fact of a record on its own row. A
# statement is a DOCUMENT:
#
#   · its invoice number, its date and its totals are printed ONCE, in the page header — not on any
#     line. `normalize` refuses a line with no invoice number, correctly, so every line of every
#     statement would be skipped with `no_invoice_number` and the file would read as unusable.
#   · one shipment is several printed lines: the service and its charge, then each surcharge with
#     its own charge, then the shipment's own printed TOTAL, then its references and addresses.
#     Only the first line carries the day and the tracking number.
#   · the document holds SEVERAL tables with different columns, and roll-up lines between them.
#
# So the geometry is `pdf_table`'s (one home for what a PDF's table is) and the MEANING is here: what
# carries down, what is a charge, and what is a sum of charges already counted.
#
# THE SAFETY NET IS ARITHMETIC, NOT CLEVERNESS. Every rule below could be wrong on a statement
# nobody has seen yet, so `crosscheck` compares what was read against the total the document PRINTS
# for itself. A statement that does not add up is REPORTED, never landed quietly — the lesson of
# §ACCOUNT-08, where both arithmetic identities held and the one that mattered was never asked.

#: The field whose heading must say so EXACTLY — see `pdf_table.blocks`'s `exact`. The money one,
#: because that is the one a sentence about charges, a merged summary heading or a service called
#: "Surcharge" was otherwise able to claim.
STATEMENT_EXACT = ("amount",)

#: The field sets a heading must declare before its block is a charge table at all. A statement
#: bills per SHIPMENT in its detail sections and per EXPLANATION in its flat-charge sections, and a
#: reader that knew only the first would land the shipments and silently drop the rest of the bill.
STATEMENT_REQUIRE = (("shipment_ref", "amount"), ("service", "amount"))

#: The facts a statement prints ONCE for itself, and the words it prints them under. Same posture as
#: `COLUMN_SYNONYMS`: the AXES of an invoice, no supplier's name, and a tenant whose statement says
#: something else adds it in `portal_calibration.header_synonyms`.
HEADER_SYNONYMS = {
    "invoice_number": ("invoice number", "invoice no", "invoice id", "statement number",
                       "document number", "bill number"),
    "invoice_date": ("invoice date", "bill date", "statement date", "billing date", "issue date"),
    "due_date": ("due date", "payment due date", "payment due", "net due date"),
    "account_ref": ("account number", "account no", "shipper number", "payer number",
                    "customer number"),
    # The three money facts a payment is made from. `charges_this_period` is what this statement
    # bills; `amount_outstanding` is what earlier ones still owe; `total_outstanding` is the sum the
    # supplier will actually take. They are kept apart because paying the wrong one of them is
    # either a short payment or paying an old invoice twice.
    "charges_this_period": ("charges this period", "current charges", "charges for this period",
                            "this period charges", "new charges"),
    "amount_outstanding": ("amount outstanding", "previous balance", "prior balance",
                           "balance forward", "past due amount"),
    "total_outstanding": ("total amount outstanding", "total amount due", "total due",
                          "amount due", "balance due", "total balance"),
    "incentive_savings": ("total incentive savings this period", "total incentive savings",
                          "total savings", "incentive savings", "total discount"),
}

#: What a header fact is read off: "<label>  <value>" on ONE printed line. Anchored at the START of
#: the line, because a label that may appear anywhere matches the sentence that merely mentions it.
_FACT_SPLIT = ("$", ":")


#: A statement's money, as a statement prints it: with its cents, or behind a currency sign.
#: Whole-cell, so "11229" is not money and "$ 1,948.56" and "-30.21" are.
_STATEMENT_MONEY = re.compile(r"^[-+(]?\s*[$\u00a3\u20ac]?\s*\d{1,3}(,\d{3})*\.\d{2}\)?$"
                              r"|^[-+(]?\s*[$\u00a3\u20ac]\s*\d{1,3}(,\d{3})*(\.\d+)?\)?$")


def is_statement_money(value) -> bool:
    """True when this cell is money as a STATEMENT prints it. PURE.

    WHY A SHAPE TEST AND NOT JUST `money_or_none`. On a typeset page the charge columns run down the
    same x-positions as the body text, so an address line's postcode, a package count and a billed
    weight all land in a money column. `money_or_none("11229")` is 11229.0, and one such line read
    as a charge of $128,667,351 on a real invoice — a number no crosscheck could have missed, which
    is luck, not a control. A statement prints its money with cents or behind a currency sign; a
    bare integer in a money column is something else entirely.

    The cost is stated rather than hidden: a statement that printed a whole-dollar charge as "5"
    with no sign would have that line dropped, and `crosscheck` would show the gap.
    """
    return bool(_STATEMENT_MONEY.match(" ".join(str(value or "").split())))


def _first_money(text):
    """The FIRST money-shaped token of a value, or the value itself when it holds none.

    A statement's summary is typeset in COLUMNS, so one printed line can carry two facts:
    "Charges This Period $ 2,253.77" and "24 Service Charges $ 0.00" are printed side by side and
    read as one line. Taking the whole remainder as the value gave `money` the LAST number on it —
    measured, the bill's own total read as $0.00, and the crosscheck it exists to feed compared
    everything against nothing.
    """
    s = " ".join(str(text or "").split())
    tokens = s.split()
    for i, token in enumerate(tokens):
        joined = token
        if token in ("$", "\u00a3", "\u20ac") and i + 1 < len(tokens):
            joined = token + " " + tokens[i + 1]
        if is_statement_money(joined):
            return joined
    return s


def _fact_value(text, label):
    """The value printed after `label` on this line, or "" when the line is not that fact.

    The label must START the line. A statement's prose says "Your amount due this period includes
    these savings" — a label matched mid-sentence would read that as the amount due, which is how a
    document reader comes to publish a sentence as a figure.
    """
    s = " ".join(str(text or "").split())
    if rc.norm(s).startswith(rc.norm(label)):
        # Count WORDS, not characters: the label was matched on its normalized spelling, whose
        # length is not the printed one.
        rest = " ".join(s.split()[len(str(label).split()):]).strip()
        for ch in _FACT_SPLIT:
            rest = rest.lstrip(ch).strip()
        return _first_money(rest)
    return ""


def header_facts(lines, *, synonyms=None):
    """The facts a statement prints once for itself: `{field: value}`. PURE.

    `lines` is `pdf_table.lines(payload)` — the document's own printed lines, where a label and its
    value are on ONE line. LONGEST LABEL FIRST, so "total amount outstanding" is not read as
    "amount outstanding" with the word total in front of it, which would make a statement that owes
    nothing from earlier periods read as owing the whole bill again.

    FIRST OCCURRENCE WINS, because a statement prints its summary on page one and repeats fragments
    of it later; and an unmatched fact is ABSENT from the result rather than present and empty.
    """
    syn = rc.merge_synonyms(HEADER_SYNONYMS, synonyms if isinstance(synonyms, dict) else None)
    pairs = []
    for field, words in syn.items():
        for w in words or ():
            pairs.append((len(rc.norm(w)), rc.norm(w), field))
    pairs.sort(reverse=True)
    out = {}
    for line in lines or []:
        text = line.get("text") if isinstance(line, dict) else line
        for _n, label, field in pairs:
            if field in out:
                continue
            value = _fact_value(text, label)
            if value:
                out[field] = value
                break
    return out


#: A day printed with no year, as a statement prints it in its detail columns: "12/01", "11/19".
_DAYLESS_YEAR = re.compile(r"^(\d{1,2})[/-](\d{1,2})$")


def statement_day(value, invoice_date):
    """A statement's "12/01" as a real date, using the INVOICE's year. PURE. "" when it cannot.

    A STATEMENT'S DETAIL COLUMNS PRINT NO YEAR, and the platform already refuses a period that
    names no year at fourteen landings (§CORE-66) for the reason this function exists: a day with
    no year is not a day. `iso_date("12/01")` is None, correctly — so without this every line of
    every statement fell back to the INVOICE date, which it does when the export carries no charge
    date at all. Measured on a real invoice: 223 lines spanning 11/19 to 12/05 all landed on
    12/05, and a reconciliation of what was shipped on a day against what was sold on it would have
    compared one day's bill with seventeen days of sales.

    THE YEAR ROLLS BACK, never forward. A statement dated 5 January bills the shipments of late
    December, so a month LATER than the invoice's belongs to the year before. The opposite guess
    would date December's shipments a year early and they would reconcile against nothing.
    """
    text = " ".join(str(value or "").split())
    exact = iso_date(text)
    if exact:
        return exact
    m = _DAYLESS_YEAR.match(text)
    base = iso_date(invoice_date)
    if not m or not base:
        return ""
    month, day = int(m.group(1)), int(m.group(2))
    year, inv_month = int(base[:4]), int(base[5:7])
    if month > inv_month:
        year -= 1
    try:
        return "%04d-%02d-%02d" % (year, month, day) if _date(year, month, day) else ""
    except ValueError:
        return ""


def statement_tables(blocks, *, facts=None, calibration=None):
    """A statement's column blocks → one TABLE per block, in `normalize`'s shape. PURE.

    `blocks` is `pdf_table.blocks(payload, synonyms=COLUMN_SYNONYMS, require=STATEMENT_REQUIRE)`;
    `facts` is `header_facts`. Each block keeps ITS OWN header, so a section with an extra column
    cannot shift another section's cells — one table flattened across sections is how a later
    section's weight comes to be read as an earlier section's charge.

    THE FOUR RULES OF A STATEMENT LINE, each of which is a thing that would otherwise be wrong:

      1. THE DOCUMENT'S FACTS ARE ON EVERY LINE. The invoice number, its date and its due date are
         appended as columns, because `normalize` refuses a line that does not name its invoice —
         and it is right to: a charge nobody can attribute to an invoice cannot be paid or disputed.
      2. THE DAY AND THE SHIPMENT CARRY DOWN. A surcharge is printed under its shipment with both
         cells blank. Left blank it becomes a charge on no day and no shipment, which lands under
         the wrong natural key and reconciles against nothing.
      3. A ROLL-UP IS NOT A CHARGE (`feed_shape.is_rollup_prefix`). The shipment's own "Total" line
         and the section's "Total <section>" line are sums of lines already read. One real invoice:
         admitting them would have doubled the bill almost exactly.
      4. A LINE WITH NO CHARGE IS NOT A LINE. An address, a reference, a dimension note and a
         message code are printed in the same columns as the charges. They carry no money, and
         `normalize`'s own `no_amount` skip would report every one of them as a defect — hundreds of
         them, burying the handful that are real.
    """
    cal = calibration if isinstance(calibration, dict) else {}
    syn = cal.get("column_synonyms") if isinstance(cal.get("column_synonyms"), dict) else None
    facts = facts or {}
    invoice_date = facts.get("invoice_date")
    carried = ("invoice_number", "invoice_date", "due_date")
    extra_labels = [f.replace("_", " ") for f in carried]
    extra_values = [str(facts.get(f) or "") for f in carried]
    out = []
    for block in blocks or ():
        labels = [c.get("label") for c in (block.get("columns") or ())]
        hdr = map_headers(labels, syn)
        if "amount" not in hdr:
            # Not a charge table: whatever it is, nothing here is money we owe.
            continue
        rows, last = [], {"charge_date": "", "shipment_ref": ""}
        for raw in block.get("rows") or ():
            row = list(raw)
            # THE TWO REFUSALS COME FIRST, BEFORE ANYTHING IS REWRITTEN. This order was paid for:
            # resolving the day first wrote "" over the cell that held the word "Total" (a roll-up's
            # first word lands in the day column), so the roll-up test then saw a blank row and
            # passed it — and the invoice's own section totals were booked as charges, nearly
            # quadrupling the bill. A row is refused on what the document PRINTED, never on what
            # this function has done to it since.
            if any(_fs.is_rollup_prefix(c) for c in row):
                continue
            if not is_statement_money(rc.cell(row, hdr.get("amount"))):
                continue
            for field in ("charge_date", "shipment_ref"):
                idx = hdr.get(field)
                if idx is None:
                    continue
                while len(row) <= idx:
                    row.append("")
                value = str(row[idx] or "").strip()
                if field == "charge_date" and value:
                    # Resolved HERE, where the invoice's own year is known, so `normalize` is handed
                    # a real date and never has to fall back to the invoice's own.
                    resolved = statement_day(value, invoice_date)
                    value = resolved
                    row[idx] = resolved
                if value:
                    last[field] = value
                elif last[field]:
                    row[idx] = last[field]
            rows.append(row + extra_values)
        if rows:
            out.append([list(labels) + extra_labels] + rows)
    return out


def crosscheck(rows, facts):
    """Does what was READ add up to what the statement PRINTS for itself? `{ok, read, printed, gap}`.

    THE ONE CHECK THAT IS NOT A JUDGEMENT. Every rule in `statement_tables` is a reading of a layout
    nobody has promised will not change, and a misread drops or doubles money silently — a section
    whose heading moved, a roll-up whose wording changed, a column that shifted. The document states
    its own total, from the supplier's own system, and that total was computed by neither this
    reader nor its rules. So it is the independent fact to test against.

    `ok` is False when the two disagree by more than a cent, and `printed` is None when the document
    states no total — in which case there is nothing to check and `ok` says so by being False, never
    True. A crosscheck that passes because it could not be performed is the §CORE-53 defect.
    """
    read = round(sum((r.get("amount") or 0.0) for r in (rows or ())), 2)
    printed = rc.money_or_none((facts or {}).get("charges_this_period"))
    if printed is None:
        printed = rc.money_or_none((facts or {}).get("total_outstanding"))
    if printed is None:
        return {"ok": False, "read": read, "printed": None, "gap": None,
                "note": ("This statement states no total of its own, so what was read from it "
                         "cannot be checked against anything. Treat the figures as unverified.")}
    gap = round(read - printed, 2)
    if abs(gap) <= 0.01:
        return {"ok": True, "read": read, "printed": printed, "gap": gap, "note": None}
    return {"ok": False, "read": read, "printed": printed, "gap": gap,
            "note": ("What was read from this statement (%.2f) does not match the total it prints "
                     "for itself (%.2f) — a gap of %.2f. Its layout has probably changed; the lines "
                     "are kept and flagged rather than trusted." % (read, printed, gap))}
