"""SUPPLIER-INVOICE FEED ADAPTER — what a supplier BILLED us, pulled from the supplier's own portal.

WHY THIS FEED EXISTS. Owner, 2026-10-27: *"i want to pull in invoices from ups and then compare to
the sales reports to make sure every single shipment is being paid for and cash collected by the
sales reps"*. He had already created the login row; it sat on `processor = 'other'`, which no
dispatcher serves, so Run now stamped *"scraper for 'other' not wired yet"* and stopped. This module
is the pull side. The reconciliation is its own change and READS these rows.

WHAT IT IS, EXACTLY. The THIRD adapter of `portal_report_pull.py` (index §COMMCALC-07) — it supplies
the four contract functions and nothing else. The login, the second factor, the durable session, the
cron, the route gate, the session-health chip, the cooldown, the declared per-report filters
(§COMMCALC-35) and the pull loop are all the EXISTING machinery, unchanged and not copied. What is
new here is only: which invoice reports to pull (config on the source row), how an invoice line is
read (`supplier_invoice_feed`, PURE) and the one table they land in.

A CONNECTOR KIND, NOT A SUPPLIER. `CONNECTOR = "supplier_invoice"` is the `data_source.processor` of
*a supplier portal that publishes the invoices it has billed us* — the same posture as
`pos_report_sweep.CONNECTOR` and `supply.portal.SUPPLY_PROCESSOR`. No supplier's name, URL, menu
wording, report name or service name appears in this repository: the portal's address is
`data_source.portal_url`, its report list is `data_source.portal_reports`, its selectors and filters
are `data_source.portal_calibration` captured once on the live-login screencast, and its column
vocabulary is `portal_calibration.column_synonyms`. That is RULE TWO, and it is also the owner's own
standing requirement that none of this be hard-coded. The consequence is deliberate and stated: this
connector does nothing at all until an operator declares a portal and at least one report — and it
says so rather than pulling zero rows and looking healthy.

Proof: `backend/harness_supplier_invoice_feed.py` (the parser + the adapter contract, DB-free and
browser-free).
"""
from app.modules.commcalc import pdf_table as _pdf
from app.modules.commcalc import portal_report_pull as prp
from app.modules.commcalc import supplier_invoice_feed as feed

# The `data_source.processor` value this feed serves. Spelled ONCE, here — `router._SOURCE_SCRAPERS`
# and the connector-registry seed both dereference this constant rather than re-spelling it.
CONNECTOR = "supplier_invoice"

# The table these rows land in, named only by this module (the §76 convention: a table is named by
# its owning module through a constant, and the lock fails the build on a second speller).
TABLE = "supplier_invoice_line"
SCHEMA = "commcalc"

# The grain of a landed row, and the natural key a re-pull RESTATES an invoice line on. Mirrors the
# unique index in the migration — the harness reads both and fails if they drift.
ON_CONFLICT = "org_id,source_id,invoice_number,shipment_key,service_key,charge_date"

_LAND_COLS = ("org_id", "source_id", "supplier_key", "report_key", "invoice_number", "invoice_date",
              "due_date", "charge_date", "store_code", "store_key", "store_label", "shipment_ref",
              "shipment_key", "counter_ref", "counter_key", "service", "service_key", "quantity",
              "weight", "amount", "source_line")

# THE INVOICE ITSELF, as opposed to its lines (§COMMCALC-102). Owner 2026-12-07: *"and also for
# payment purposes"*. A statement states three money facts about ITSELF — what this period bills,
# what earlier periods still owe, and the total it will take — and none of them is a line. Summing
# the lines is not the same fact and must not be made to stand in for it: a line this reader could
# not read would quietly reduce the amount somebody pays.
INVOICE_TABLE = "supplier_invoice"
INVOICE_ON_CONFLICT = "org_id,source_id,invoice_number"
_INVOICE_COLS = ("org_id", "source_id", "supplier_key", "report_key", "invoice_number",
                 "invoice_date", "due_date", "account_ref", "charges_this_period",
                 "amount_outstanding", "total_outstanding", "incentive_savings", "lines_read",
                 "lines_amount", "crosscheck_ok", "crosscheck_gap", "note")

DEFAULT_WINDOW_DAYS = 31
SESSION_TTL_HOURS = 8


# ── THE ADAPTER CONTRACT (portal_report_pull.REQUIRED) ───────────────────────────────────────────
def connector_keys():
    return (CONNECTOR,)


def portal_descriptor(connector=None):
    """The feed's house descriptor. `base_url` is deliberately None: the portal's address is the
    operator's declaration on the source row, not a constant in this repo.

    The window is a MONTH, not the POS feed's week, because a supplier bills on its own cycle and a
    week-long window would miss an invoice that arrives fortnightly. It is still only a default — the
    source's `portal_window_days` overrides it."""
    if connector is not None and prp.connector(connector) != CONNECTOR:
        return None
    return {"key": CONNECTOR,
            "label": "Supplier invoices (what a supplier billed us)",
            "base_url": None,
            "date_window_days": DEFAULT_WINDOW_DAYS,
            "session_ttl_hours": SESSION_TTL_HOURS}


def report_specs(connector=None, enabled_keys=None, src_row=None):
    """The invoice reports to pull, DECLARED on the source row (`data_source.portal_reports`).

    The SAME declaration shapes the POS-report feed accepts, read by the SAME code: a bare key, or
    the full object. Re-deriving it here would be a second reader of one config column, so this
    dereferences `pos_report_sweep.report_specs` and only overrides the grain word."""
    from app.modules.commcalc.pos_report_sweep import report_specs as _specs
    out = []
    for spec in _specs(connector=None, enabled_keys=enabled_keys, src_row=src_row):
        s = dict(spec)
        s["grain"] = "invoice_line"
        out.append(s)
    return tuple(out)


def setup_hint(src_row=None):
    """What an operator must do before this connector can pull anything. The loop appends it when no
    report is declared, so an unconfigured source reads as unconfigured — not as a failed pull."""
    return ("No invoice report is declared on this source yet. Open the live login, reach the "
            "invoice or billing-detail report once, and save it on this source (its name, the menu "
            "words that reach it, its date filters and the export control) — then the scheduled "
            "pull rides the saved session.")


# ── ingest ───────────────────────────────────────────────────────────────────────────────────────
def _store_resolver(client, org_id):
    """The platform's ONE store resolver (`account/store_identity` via `coa.store_resolver`, §64).
    None on any failure — `normalize` then keeps the supplier's own spelling and the row reads as
    unplaced, which is the honest degradation rather than a guess."""
    try:
        from app.modules.account import coa
        return coa.store_resolver(client, org_id)
    except Exception:
        return None


def read_table(payload, filename=""):
    """Payload → list-of-lists, with the banner above the real header skipped by THIS feed's own
    synonym table (the parsing itself is the one home's)."""
    return prp.read_table(payload, filename, header_score=feed.header_score)


def _calibration(src_row, spec):
    """The source's column/header vocabulary for THIS report: the source's own, with the report's
    own overriding it. One merge, so the two readers below cannot be given different vocabularies."""
    cal = (src_row or {}).get("portal_calibration") or {}
    cal = cal if isinstance(cal, dict) else {}
    key = (spec or {}).get("key")
    per_report = cal.get(key) if isinstance(cal.get(key), dict) else {}
    merged = dict(cal)
    merged.update(per_report or {})
    return merged


def parse_report(connector, spec, payload, *, src_row=None, filename="", resolve_store=None):
    """One downloaded or delivered invoice report → normalized lines. No DB, no browser (the
    resolver is passed in, which is what keeps `supplier_invoice_feed` pure and provable).

    TWO SHAPES, ONE PARSER. A portal EXPORT is a table and reads exactly as before. A STATEMENT is a
    typeset document — the shape the owner's weekly invoice actually arrives in — and it is read
    through the same `feed.normalize`, with `pdf_table` supplying the geometry and
    `feed.statement_tables` the meaning. The statement path is reached only when the ordinary one
    finds no table, so nothing that imports today changes.

    The result carries two extra keys on the statement path: `facts`, the invoice-level figures a
    payment is made from, and `crosscheck`, whether what was read adds up to the total the document
    prints for itself. A failed crosscheck is a WARNING on the import, never a refusal: the lines
    are the evidence a person needs in order to see what went wrong.
    """
    src_row = src_row or {}
    merged = _calibration(src_row, spec)
    args = dict(calibration=merged, org_id=src_row.get("org_id"), source_id=src_row.get("id"),
                connector=prp.connector(connector), report_key=(spec or {}).get("key"),
                resolve_store=resolve_store, store_code_default=src_row.get("account_id"))
    table = read_table(payload, filename)
    if table and len(table) > 1:
        return feed.normalize(table, **args)
    if not _pdf.looks_like_pdf(payload):
        return feed.normalize(table, **args)
    return _parse_statement(payload, merged, args)


def _parse_statement(payload, calibration, args):
    """A typeset statement → the same result shape as a table export, plus `facts`/`crosscheck`."""
    syn = calibration.get("column_synonyms")
    syn = syn if isinstance(syn, dict) else None
    hsyn = calibration.get("header_synonyms")
    hsyn = hsyn if isinstance(hsyn, dict) else None
    try:
        facts = feed.header_facts(_pdf.lines(payload), synonyms=hsyn)
        blocks = _pdf.blocks(payload,
                             synonyms=feed.column_vocabulary(syn),
                             require=feed.STATEMENT_REQUIRE,
                             exact=feed.STATEMENT_EXACT)
    except _pdf.UnreadablePdf as e:
        return {"rows": [], "skipped": [], "warnings": [str(e)], "headers": {},
                "facts": {}, "crosscheck": None}
    rows, skipped, warnings, headers = [], [], [], {}
    for part in feed.statement_tables(blocks, facts=facts, calibration=calibration):
        out = feed.normalize(part, **args)
        rows += out["rows"]
        skipped += out["skipped"]
        headers = headers or out["headers"]
        for note in out["warnings"] or ():
            # THE SHIPMENT-REFERENCE WARNING IS ABOUT THE DOCUMENT, not a block of it. A statement's
            # flat-charge sections name no shipment and never could, so carrying their warning up
            # told the owner that his fully-referenced invoice could not be reconciled at all.
            # Re-asked below, once, against every row that was read.
            if note == feed.NO_SHIPMENT_REF_NOTE:
                continue
            if note not in warnings:
                warnings.append(note)
    if rows and not any(r.get("shipment_key") for r in rows):
        warnings.append(feed.NO_SHIPMENT_REF_NOTE)
    if not rows:
        warnings.insert(0, _pdf.NO_TABLE_NOTE)
    check = feed.crosscheck(rows, facts)
    if rows and not check.get("ok"):
        warnings.insert(0, check.get("note") or "")
    return {"rows": rows, "skipped": skipped, "warnings": [w for w in warnings if w],
            "headers": headers, "facts": facts, "crosscheck": check}


def _project(rows, org_id, source_id):
    """Rows → the table's columns, with the KEY columns the upsert needs. `service_key` is DERIVED
    here by the same `match_key` the recon will use — never a second normalizer."""
    out = []
    for r in rows or []:
        d = dict(r)
        d["org_id"] = org_id
        d["source_id"] = source_id
        d["service_key"] = feed.match_key(d.get("service"))
        d["shipment_key"] = d.get("shipment_key") or ""
        d["counter_key"] = d.get("counter_key") or ""
        d["store_key"] = d.get("store_key") or ""
        out.append({c: d.get(c) for c in _LAND_COLS})
    return out


def store_rows(client, org_id, source_id, rows, chunk=400):
    """Upsert on the natural key, so a re-pull of an invoice RESTATES its lines instead of
    duplicating them. `feed.dedupe` has already summed the lines that share the grain — upserting
    them one at a time would let the last line overwrite the rest and a shipment's charge would read
    as one surcharge's amount."""
    payload = _project(feed.dedupe(rows), org_id, source_id)
    saved = 0
    for i in range(0, len(payload), chunk):
        client.schema(SCHEMA).table(TABLE).upsert(payload[i:i + chunk],
                                                  on_conflict=ON_CONFLICT).execute()
        saved += len(payload[i:i + chunk])
    return saved


def invoice_row(org_id, source_id, rows, facts, check):
    """The invoice's OWN record, from the facts it printed about itself. PURE. None when there is no
    invoice to record.

    WHAT IS STORED AS WRITTEN AND WHAT IS MEASURED, kept apart deliberately. The four money columns
    are the statement's own figures, parsed and not recomputed — they are what a payment is made
    from, and a figure this platform derived is a different kind of fact from one the supplier
    stated. `lines_amount` is what was READ, beside them, with `crosscheck_ok` saying whether the
    two agree. A screen can then show "the supplier is taking $2,253.77 and we have accounted for
    all of it" or say plainly that it cannot.
    """
    facts = facts or {}
    number = str(facts.get("invoice_number") or "").strip()
    if not number:
        # Without the invoice's own number there is nothing to pay against, nothing to dispute and
        # nothing to restate on a re-pull. Reported by the caller, never stored under a made-up key.
        return None
    from app.modules.commcalc import report_columns as rc
    check = check or {}
    return {"org_id": org_id, "source_id": source_id, "supplier_key": CONNECTOR,
            "invoice_number": number,
            "invoice_date": feed.iso_date(facts.get("invoice_date")),
            "due_date": feed.iso_date(facts.get("due_date")),
            "account_ref": str(facts.get("account_ref") or "").strip() or None,
            "charges_this_period": rc.money_or_none(facts.get("charges_this_period")),
            "amount_outstanding": rc.money_or_none(facts.get("amount_outstanding")),
            "total_outstanding": rc.money_or_none(facts.get("total_outstanding")),
            "incentive_savings": rc.money_or_none(facts.get("incentive_savings")),
            "lines_read": len(rows or ()),
            "lines_amount": check.get("read"),
            "crosscheck_ok": bool(check.get("ok")),
            "crosscheck_gap": check.get("gap"),
            "note": (check.get("note") or None)}


def store_invoice(client, org_id, source_id, rows, facts, check, *, report_key=None):
    """Upsert the invoice's own record. Returns how many were stamped (0 or 1). Never raises.

    NEVER RAISES, deliberately: the LINES are the evidence, and a statement whose header record
    could not be written must not lose them. A failure here is silent in this function and visible
    as a missing invoice record on the report, which is a gap a person can see.
    """
    row = invoice_row(org_id, source_id, rows, facts, check)
    if not row:
        return 0
    row["report_key"] = report_key
    payload = {c: row.get(c) for c in _INVOICE_COLS}
    try:
        client.schema(SCHEMA).table(INVOICE_TABLE).upsert(
            [payload], on_conflict=INVOICE_ON_CONFLICT).execute()
        return 1
    except Exception:
        return 0


def ingest_report(client, org_id, src_row, connector, spec, payload, filename=""):
    """Parse → persist ONE invoice report. `delivered` is True only when rows actually landed,
    mirroring `router._pull_delivered`, so the live session, the data_source stamp and the UI can
    never disagree about what success means.

    A line the export could not account for is carried up as an `unresolved` item — a human declares
    the missing column or fixes the export, and until then its charge is REPORTED rather than folded
    into another line or counted as a store's."""
    parsed = parse_report(connector, spec, payload, src_row=src_row, filename=filename,
                          resolve_store=_store_resolver(client, org_id))
    rows = parsed["rows"]
    saved = store_rows(client, org_id, (src_row or {}).get("id"), rows) if rows else 0
    unresolved = []
    for s in (parsed.get("skipped") or [])[:50]:
        item = {"why": s.get("why"), "invoice_number": s.get("invoice_number")}
        if item not in unresolved:
            unresolved.append(item)
    for r in rows:
        if not r.get("store_code"):
            item = {"store_label": r.get("store_label"),
                    "why": "this store spelling is not mapped"}
            if item not in unresolved:
                unresolved.append(item)
    header_saved = store_invoice(client, org_id, (src_row or {}).get("id"), rows,
                                 parsed.get("facts"), parsed.get("crosscheck"),
                                 report_key=spec.get("key"))
    return {"report": spec["key"], "label": spec.get("label"), "rows_parsed": len(rows),
            "rows_ingested": saved, "delivered": saved > 0,
            "warnings": parsed.get("warnings") or [],
            "invoice_totals": feed.totals_by_invoice(rows),
            "invoices_stamped": header_saved,
            "crosscheck": parsed.get("crosscheck"),
            "unresolved": unresolved[:50], "unresolved_count": len(unresolved)}


def run_supplier_invoice_sweep(client, org_id, src_row):
    """The SCHEDULED (cold) pull — `router._SOURCE_SCRAPERS` dispatches here. The restore itself is
    the one home's `run_cold_sweep`."""
    return prp.run_cold_sweep(client, org_id, src_row)
