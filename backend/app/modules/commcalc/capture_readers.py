"""WHICH REPORT READS A CAPTURED SHEET — the one home (§COMMCALC-143).

OWNER DIRECTIVE 2026-12-28, on the arrivals board, of an Activation Details file that had just
landed by email: *"1726 ingested clean · captured only — no report reads it … map this sheet's
columns to a dataset — until then the file arrives and the figures reach nothing."* Measured the
same hour: those 1,726 rows were ALREADY read — the Activations report moved from 1,008 to 1,085
total activations across 20 stores on the strength of them. The board sent a person to do setup
work that was neither needed nor able to help.

THE CLASS, not the instance. A custom sheet lands as text in the catch-all capture under the
tenant's own report key, and it is read in TWO ways:

  1. **bound onward to a dataset** by an active `column_mapping` row — a fact about SETUP, which
     `arrival_api._declared_reports` already asks the organisation; and
  2. **read out of the capture by a report that resolves it** — the Activations report, Bill
     Payments, Sales by Product, Store Performance. Those readers are DECLARED, in the custom-report
     dataset registry, as entries whose `backing_tables` name the capture table.

The board knew only the first, so it answered "no report reads it" to a question it had never
asked. One question with two answers, one of them wrong, is the duplicate defect CLAUDE.md forbids;
this module is the second answer's one home, and `report_arrival.destination` REFUSES to reach a
verdict without it.

WHY NOT `data_lineage_registry.reader_surface`. That registry answers per TABLE, and the capture
table holds every tenant's every custom sheet — it cannot say which of them a report reads, which is
exactly why it answers `undeclared` for the capture and why the capture-only branch was written to
jump over it. The grain of this question is the SHEET, so its home is here, beside the registry of
sheet readers it dereferences.

Pure and DB-FREE: no client, no org, no network. The tenant's own resolved registry arrives as a
REQUIRED argument, never a house default (owner 2026-10-30 — a tenant's declarations may not be
answered out of another tenant's vocabulary).
"""
from app.modules.commcalc.data_lineage_registry import CUSTOM_CAPTURE

#: Where a capture-backed dataset is read when it has no screen of its own: the Custom Report
#: builder, which reads EVERY dataset in the registry, so this is true for all of them and invented
#: for none. A dataset a tenant registered itself (mig 211) lands here too, correctly.
CAPTURE_BUILDER = ("/commcalc/custom-report", "Open Custom Reports")

#: Dataset keys with a DEDICATED screen, each verified to read the capture through that dataset's
#: own resolver. House vocabulary (the code-default dataset keys), never a tenant's own words, so
#: this is not the per-tenant code RULE TWO forbids. A key that is not here is not guessed at.
#:   • activation_details → `/commcalc/activations` reads `_cr_resolve_activation_details`
#: `bill_payments` is deliberately ABSENT: `/commcalc/bill-payments` answers from the org's
#: `bill_payment` metric rule over the sales feed, NOT from the capture, so linking it here would be
#: sending a reader to a screen that does not show the rows that just arrived.
CAPTURE_SURFACE = {
    "activation_details": ("/commcalc/activations", "Open Activations"),
}


def _fold(v):
    return str(v or "").strip().lower()


def capture_reading_reports(report_key, *, registry):
    """Which declared reports read the captured sheet filed under `report_key`? → a tuple of
    `{"key", "name", "href", "href_label"}`, empty when none does.

    `registry` is THIS organisation's resolved custom-report dataset registry
    (`router._cr_registry` → `custom_report.resolve_registry`). It is required and `None` raises:
    a caller that has not asked the organisation must not be able to answer for it. An empty
    registry is a legitimate answer and yields no readers.
    """
    if registry is None:
        raise ValueError(
            "capture_reading_reports() needs this organisation's own resolved dataset registry for "
            "%r — pass router._cr_registry(client, org_id)[0]; there is no house default for a "
            "tenant's declarations" % (_fold(report_key) or "<no report>",))
    key = _fold(report_key)
    if not key:
        return ()
    out = []
    for d in registry:
        tables = [_fold(t) for t in ((d or {}).get("backing_tables") or ())]
        if _fold(CUSTOM_CAPTURE) not in tables:
            continue
        dkey = _fold((d or {}).get("key"))
        if dkey != key:
            continue
        href, label = CAPTURE_SURFACE.get(dkey, CAPTURE_BUILDER)
        out.append({"key": dkey, "name": str((d or {}).get("name") or "").strip() or dkey,
                    "href": href, "href_label": label})
    return tuple(out)


def capture_backed_keys(registry):
    """The registry's own list of dataset keys that READ the capture table — for the lock, and for
    any surface that needs to say which sheets are readable without a binding. Same dereference,
    never a second list."""
    if registry is None:
        raise ValueError("capture_backed_keys() needs a resolved dataset registry")
    return tuple(sorted({_fold((d or {}).get("key")) for d in registry
                         if _fold(CUSTOM_CAPTURE) in [_fold(t) for t in ((d or {}).get("backing_tables") or ())]
                         and _fold((d or {}).get("key"))}))
