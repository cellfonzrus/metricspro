"""THE SHIPMENT RECONCILIATION — what the carrier BILLED against what the till RANG. PURE.

WHY THIS EXISTS, in the owner's words (2026-12-07): the weekly carrier invoice must be reviewable
*"and also tied in to teh employee commission bnased on the shipments for next day . 2day etc and
also for payment purposes"*.

**THE GRAIN, AND WHY IT IS NOT FINER.** §COMMCALC-38.8 said the matching grain depended on whether
the tenant's POS export carries the supplier's shipment reference, *"which the first real pull will
show"*. It has shown (measured live, 2026-12-07): the invoice carries a tracking number on EVERY
shipment line and the POS side carries NONE — `raw_sales` holds `trans_id`, `product_desc`,
`quantity` and the rep, and no tracking column exists to join on. So a package-for-package match is
NOT AVAILABLE, and this module answers the finest question the data can actually answer: for one DAY
and one DECLARED SERVICE, how many did the carrier bill and how many did the store ring. That is a
COUNT match, `GRAIN_NOTE` says so on the report's own face, and nobody may read a precision into it
that the feeds cannot support.

**ONE DECLARATION, BOTH SIDES.** "Which declared service is this feed line" is NOT answered here: it
is `pos_report_feed.match_metric`, the existing one home, with its ladder (the tenant's own
`line_map` → the catalog's exact label → a single containment → unmatched/ambiguous). Each side
brings its OWN labels — the invoice says *Next Day Air*, the till says *NDA* — and the tenant's
`portal_calibration.line_map` on each source is what makes them one service. A second matcher here
would let a service mean one thing on the invoice and another on the till, which is the precise
defect a reconciliation exists to find rather than to commit.

**THE CATALOG IS A REQUIRED ARGUMENT** (owner 2026-10-30). A caller that has not asked the org what
it declares cannot answer for it, and there is no house vocabulary behind it: a tenant that declares
no metric identifies NOTHING and `NOTHING_DECLARED_NOTE` says so. Zero is a plausible-looking answer,
which is why this class hides.

**A REP IS THE TILL'S OWN FACT.** `by_rep` counts only the POS side. The invoice names no employee,
so a billed count per rep would be an invention — and this report feeds a per-unit incentive, so an
invented count is somebody's pay.
"""
# THE one ladder for "which declared service is this feed line", bound as the function object itself
# so the dereference is provable by identity rather than by grep (`harness_shipment_recon.py` §A).
from app.modules.commcalc.pos_report_feed import match_metric

#: Which side of the reconciliation a line came from. Named, because an unmatched service on the
#: invoice calls for a different action (declare it, or ask the carrier) from an unmatched till line
#: (declare it, or it is not a shipment at all).
SIDE_INVOICE = "invoice"
SIDE_POS = "pos"

#: The verdicts. Three, deliberately: a gap in each direction means something different and costs
#: something different, and one "mismatch" verdict would hide which.
VERDICT_MATCH = "match"                      # the counts agree
VERDICT_BILLED_NOT_SOLD = "billed_not_sold"  # the carrier charged for more than the till rang
VERDICT_SOLD_NOT_BILLED = "sold_not_billed"  # the till rang more than the carrier charged for

GRAIN_NOTE = ("This is a COUNT match at day and service, not a package match. The invoice carries a "
              "tracking number on every shipment line and the point-of-sale export carries none, so "
              "there is nothing to join one package to one sale on. A row says how many of a service "
              "the carrier billed for a day and how many the till rang that day.")

NO_POS_NOTE = ("Nothing has landed from the point-of-sale side for these days, so every row below is "
               "the invoice alone. That is an absent feed, not a store that sold nothing — until the "
               "sales report lands, no gap here is evidence of anything.")

NO_INVOICE_NOTE = ("No carrier invoice has landed for these days, so every row below is the till "
                   "alone and nothing is reconciled against anything. Until an invoice lands, a row "
                   "reading 'sold, not billed' means only that the bill has not arrived yet.")

UNDECLARED_NOTE = ("A service this company has not declared is LISTED below as unmatched, with its "
                   "money, and is never counted as zero. Declare it on the feed's own settings and it "
                   "joins the rows above.")

NOTHING_DECLARED_NOTE = ("This company has declared no shipment metrics, so nothing on either side "
                         "can be identified and no row can be reconciled. Declare the services you "
                         "count at the end of a day, and map each feed's own wording to them.")

#: Said when a side's lines carry no store of their own. The standard store and market filters are on
#: this report because every report here has them, and a filter that silently drops every line of a
#: feed that names no store would read as "that store shipped nothing" — which is the §CORE-17.3i
#: class. So a store filter NARROWS what carries a store and this sentence states what it could not
#: narrow. Measured 2026-12-07: the carrier statement names no store on any line, and the live POS
#: sales feed for this tenant declares no store column either (one store on the account).
STORE_UNKNOWN_NOTE = ("Some lines here name no store of their own, so a store or market filter cannot "
                      "narrow them and they are shown whichever store you picked. They are not "
                      "evidence about that store on its own.")

#: Said when a declared metric appears on the till side and this carrier bills nothing like it.
#: WHY THIS EXISTS, measured live 2026-12-07: this tenant declares 16 metrics and the till rang two of
#: them on the day read — `2nd_day_3rd_day` and `printing`. Printing is not a shipment, so its row
#: read "10 sold, 0 billed, gap 10" and looked exactly like ten packages the carrier had failed to
#: charge for. **Which metrics does this carrier bill** is not a new vocabulary to invent: it is the
#: INVOICE source's own `line_map`, the same declaration that tells the reader what *Next Day Air*
#: means. A metric outside it is listed here instead of reconciled, because a gap against a side that
#: never bills it is not a gap.
#: Said when the statement's own source declares NO wording at all. Measured live 2026-12-07: the
#: billing source's `portal_calibration` held no `line_map`, so `billable_metrics` was EMPTY — and an
#: empty set is "we have not been told", not "this carrier bills nothing". `reconcile` reads it as
#: no filter and therefore reconciles every service the tenant counts, printing included, which is
#: how a non-shipment service reads as a gap the carrier failed to pay for. The rows are still shown,
#: because hiding them would hide the invoice; what is withheld is the CLAIM that a gap is a finding.
#: (The pay path refuses to act on this set for the same reason — `shipment_authority` treats an
#: empty billable set as unknown and moves nothing.)
NO_BILLING_VOCABULARY_NOTE = (
    "This carrier's feed has no wording declared for it yet, so nothing below is known to be a "
    "service this carrier bills at all. Every gap shown is therefore unverified: a service the "
    "carrier never bills looks exactly like one it billed nothing for. Map this carrier's own "
    "wording to the services you count on its feed's settings, and these rows become real "
    "verdicts.")

NOT_BILLED_NOTE = ("These are services this company counts that this carrier does not bill for at "
                   "all, so there is nothing to reconcile them against. They are listed rather than "
                   "shown as a gap.")

#: Said when the window asked for was wider than `date_window.MAX_DAYS` and was narrowed to it. The
#: response's `filters` always echo the window actually used, so the two together say what was read;
#: a scan bound applied in silence would have the report answer about a different range than the one
#: on the screen.
WINDOW_CLAMPED_NOTE = ("The date range asked for was wider than this report will scan, so it was "
                       "narrowed. The dates it actually read are the ones shown in its filters.")

REP_BASIS_NOTE = ("A rep's shipment count is the till's own — the invoice names no employee. Where "
                  "the till side has not landed, a rep's count is absent rather than zero.")


def _day(value):
    return str(value or "").strip()[:10]


def _count_of(line, field):
    """A line's units, as a whole number. A line with no quantity is ONE unit, which is what a
    statement's per-shipment line and a till line without a quantity column both mean. Never zero:
    zero would silently drop a shipment that was certainly made."""
    raw = line.get(field)
    try:
        n = int(round(float(raw)))
    except (TypeError, ValueError):
        return 1
    return n if n > 0 else 1


def _money_of(line, *fields):
    for f in fields:
        try:
            v = float(line.get(f))
        except (TypeError, ValueError):
            continue
        return round(v, 2)
    return 0.0


def _side(lines, *, side, catalog, line_map, label_field, day_field, count_field, money_fields,
          rep_field=None):
    """One side's lines → `({(day, metric): {...}}, [unmatched], [rep rows], lines_read)`. PURE."""
    out, unmatched, reps, read = {}, [], {}, 0
    for line in lines or ():
        read += 1
        label = str(line.get(label_field) or "").strip()
        key, basis = match_metric(label, catalog=catalog, line_map=line_map)
        day = _day(line.get(day_field))
        units = _count_of(line, count_field)
        money = _money_of(line, *money_fields)
        if not key:
            unmatched.append({"side": side, "label": label or "(no description)", "day": day,
                              "count": units, "amount": money, "basis": basis})
            continue
        cell = out.setdefault((day, key), {"count": 0, "amount": 0.0, "lines": 0})
        cell["count"] += units
        cell["amount"] = round(cell["amount"] + money, 2)
        cell["lines"] += 1
        if rep_field:
            who = str(line.get(rep_field) or "").strip()
            if who:
                reps.setdefault(who, {})
                reps[who][key] = reps[who].get(key, 0) + units
    return out, unmatched, reps, read


def billed_side(invoice_lines, *, catalog, line_map=None):
    """THE BILL'S OWN SIDE, folded to `{(day, metric_key): {count, amount, lines}}`. PURE.

    One home for "how a carrier statement line is read" — which column is the service, which is the
    charge day, which is the quantity and which is the money. `reconcile` reads the bill THROUGH
    here, and so does the pay path, so the count a rep is paid on and the count the report shows can
    never come from two different readings of the same statement.

    Returns `(billed, unmatched, lines_read)`.
    """
    billed, unmatched, _no_reps, read = _side(
        invoice_lines, side=SIDE_INVOICE, catalog=catalog, line_map=line_map or {},
        label_field="service", day_field="charge_date", count_field="quantity",
        money_fields=("amount",))
    return billed, unmatched, read


def billable_metrics(line_map, billed=None):
    """WHICH SERVICES THIS CARRIER BILLS AT ALL — the invoice source's OWN declaration, plus anything
    it has actually billed. PURE.

    Not a new vocabulary to invent: it is the same `portal_calibration.line_map` that tells the
    reader what the statement's wording means. A service outside it is one the carrier does not bill,
    so its silence is not a gap and may never reduce anybody's pay — see `NOT_BILLED_NOTE`. An EMPTY
    set means the tenant has declared nothing on the invoice source, and a caller must read that as
    "unknown", never as "nothing is billable".
    """
    out = {str(v or "").strip() for v in (line_map or {}).values() if str(v or "").strip()}
    out |= {key for _day, key in (billed or ())}
    return out


def reconcile(invoice_lines, pos_lines, *, catalog, invoice_line_map=None, pos_line_map=None,
              store_blind=False):
    """The reconciliation: `{rows, unmatched, by_rep, summary, notes}`. PURE, no DB, no network.

    `catalog` is the org's declared metric catalog (`closing.router._metric_catalog`) and is REQUIRED.
    `store_blind` is True when either side's lines carry no store — see `STORE_UNKNOWN_NOTE`; the
    caller knows that, because it is the caller that read the columns.

    `invoice_line_map` / `pos_line_map` are each SOURCE's own
    `portal_calibration.line_map` (assembled by `pos_report_sweep._line_map`), so each feed's own
    wording is the tenant's to declare and neither side's words leak into the other's read.
    """
    labels = {str(m.get("key") or "").strip(): (m.get("label") or m.get("key") or "")
              for m in (catalog or ()) if m.get("key")}
    billed, inv_unmatched, inv_read = billed_side(
        invoice_lines, catalog=catalog, line_map=invoice_line_map)
    sold, pos_unmatched, reps, pos_read = _side(
        pos_lines, side=SIDE_POS, catalog=catalog, line_map=pos_line_map or {},
        label_field="product_desc", day_field="trans_date", count_field="quantity",
        money_fields=("ext_price", "amount"), rep_field="salesperson")

    # WHICH METRICS THIS CARRIER BILLS — the invoice source's OWN declaration, plus anything it has
    # actually billed. A key outside it is not reconciled: see `NOT_BILLED_NOTE`.
    billable = billable_metrics(invoice_line_map, billed)
    rows, not_billed = [], {}
    for day, key in sorted(set(billed) | set(sold)):
        if billable and key not in billable:
            cell = not_billed.setdefault(key, {"metric_key": key, "metric_label": labels.get(key, key),
                                               "sold_count": 0, "sold_amount": 0.0, "days": 0})
            s_ = sold.get((day, key)) or {"count": 0, "amount": 0.0}
            cell["sold_count"] += s_["count"]
            cell["sold_amount"] = round(cell["sold_amount"] + s_["amount"], 2)
            cell["days"] += 1
            continue
        b = billed.get((day, key)) or {"count": 0, "amount": 0.0, "lines": 0}
        s = sold.get((day, key)) or {"count": 0, "amount": 0.0, "lines": 0}
        gap = s["count"] - b["count"]
        verdict = (VERDICT_MATCH if gap == 0
                   else VERDICT_SOLD_NOT_BILLED if gap > 0 else VERDICT_BILLED_NOT_SOLD)
        rows.append({"day": day, "metric_key": key, "metric_label": labels.get(key, key),
                     "billed_count": b["count"], "billed_amount": b["amount"],
                     "billed_lines": b["lines"],
                     "sold_count": s["count"], "sold_amount": s["amount"], "sold_lines": s["lines"],
                     "gap": gap, "verdict": verdict})

    unmatched = inv_unmatched + pos_unmatched
    notes = [GRAIN_NOTE]
    if not labels:
        notes.append(NOTHING_DECLARED_NOTE)
    if pos_read == 0:
        notes.append(NO_POS_NOTE)
    if inv_read == 0:
        notes.append(NO_INVOICE_NOTE)
    if unmatched:
        notes.append(UNDECLARED_NOTE)
    if not_billed:
        notes.append(NOT_BILLED_NOTE)
    if labels and not billable:
        notes.append(NO_BILLING_VOCABULARY_NOTE)
    if store_blind:
        notes.append(STORE_UNKNOWN_NOTE)
    notes.append(REP_BASIS_NOTE)

    by_rep = [{"salesperson": who, "counts": dict(sorted(counts.items())),
               "shipments": sum(counts.values())}
              for who, counts in sorted(reps.items())]
    summary = {
        "days": len({r["day"] for r in rows}),
        "services": len({r["metric_key"] for r in rows}),
        "invoice_lines_read": inv_read,
        "pos_lines_read": pos_read,
        "billed_count": sum(r["billed_count"] for r in rows),
        "billed_amount": round(sum(r["billed_amount"] for r in rows), 2),
        "sold_count": sum(r["sold_count"] for r in rows),
        "sold_amount": round(sum(r["sold_amount"] for r in rows), 2),
        "rows_with_gap": sum(1 for r in rows if r["gap"] != 0),
        "unmatched_lines": len(unmatched),
        "unmatched_amount": round(sum(u["amount"] for u in unmatched), 2),
        "declared_metrics": len(labels),
        "billable_metrics": len(billable),
        "not_billed_metrics": len(not_billed),
    }
    return {"rows": rows, "unmatched": unmatched, "by_rep": by_rep, "summary": summary,
            # The billable set ITSELF, not just its size, because the pay path and anything that
            # rules on these rows must ask the same question of the same answer rather than
            # recomputing it from a line_map that may since have been re-read.
            "billable": sorted(billable),
            "not_billed_by_carrier": [v for _k, v in sorted(not_billed.items())], "notes": notes}
