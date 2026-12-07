"""EVERY FIGURE THE MONTH REVIEW PRINTS NAMES THE ROWS BEHIND IT — index §CORE-17, §COMMCALC-102.

OWNER ASK 2026-10-24, verbatim (OWNER-QUOTE-BEGIN):
  "update in index thta drilldown is needed for every report geenerated from any data which comming
   from within the platforma as a defalut"
(OWNER-QUOTE-END)

That rule is enforced rather than remembered: `harness_drilldown_coverage.py` fails the build when a
report route the platform serves is missing from `harness_drilldown_pending.txt`, and it refused this
pack — correctly — the moment the Month Review's route appeared. This module is that route's answer.

WHAT A PANEL IS HERE. The pack's grain is one STORE per MONTH, and the figure a reader acts on is the
month's company total at the foot of each column. So each panel opens that total to the store rows it
was folded from: one row per store, its own figure, whether the figure counts it, and — for a store
that was not trading, or a month whose classification fields were too blank to read — the reason it
carries no number instead of a $0.00 that would read as a measurement.

ONE FACT, ONE HOME, DEREFERENCED (CLAUDE.md). Three homes are read and none is copied:

  · `core/report_drilldown.served_tiles` builds every panel, computes every tie-out and decides
    which figures may honestly be explained at all. This module writes no fold and no subtraction.
  · `processor_money_drilldown.sales_union_tables` answers "which relations did this period's sales
    read actually come from", off the read's OWN meta. Bound BY IDENTITY below, so a change there
    reaches here and `harness_month_review.py` §H7 fails the build if the binding is replaced with a
    copy.
  · `month_review.METRICS` is the pack's metric catalogue, and this module's own catalogue is
    DERIVED from it rather than typed out beside it — so a metric added to the pack cannot be
    silently left without a panel (§H16 locks the two together).

THE FOUR P&L FIGURES ARE REFUSED A PANEL, IN WRITING. `account.statement_engine.profit_by_store`
does not read a stored figure: it derives a whole P&L per store through `coa.build_inputs_full` over
the chart of accounts, so the rows behind one store's net income are that statement's own lines, from
dozens of relations this pack never read. Naming any relation here would be a provenance claim
nothing checked — the lie the drill-down mechanism exists to refuse (§CORE-17.3j). The refusal is a
DIRECTION, not a dead end: it names `/accounts/pl`, whose own drill-down explains those lines. This
is the same posture as `statement_drilldown.why_no_feed` and `CONFIG_RESOLVED_LINES`, and it is
written down because "an excuse nobody wrote down is indistinguishable from an oversight".

THE CHANGE COLUMNS GET NO PANEL EITHER, and that needs no excuse of its own: a change is the
subtraction of two figures that EACH have a panel, so a reader who opens either lands on the rows the
difference is made of. That is §CORE-17.3k's rule, already settled for the Tax Collected report.

💰 MOVES NO MONEY. Read-only presentation of figures `month_review.fold` already computed.

PURE: no I/O, no framework import, no clock, no org/carrier/tenant/product name (RULE TWO).
"""
from __future__ import annotations

from app.modules.commcalc import month_review as _mrev
from app.modules.commcalc.processor_money_drilldown import sales_union_tables as _sut
from app.modules.core import report_drilldown as _rd

#: THE ONE HOME for "which relations did this sales read come from", bound by identity and never
#: copied (§H7). `processor_money_drilldown` owns it; batches 14, 17, 18 and 20 bind it the same way.
sales_union_tables = _sut

#: The schema every relation this pack's sales half reads lives in.
SCHEMA = "commcalc"

#: What addresses one of this report's rows in those relations, so a reader can find it again.
ROW_KEYS = ("store", "period")

#: WHY A FIGURE GETS NO PANEL — per metric, in the words a reader is shown. A refusal with no
#: sentence beside it is an oversight wearing the clothes of a decision.
NO_PANEL = {
    k: ("This figure is a whole profit-and-loss statement derived per store from the chart of "
        "accounts, not a sum of this report's rows, so the records behind it are that statement's "
        "own lines rather than anything read here. Open the P&L report (/accounts/pl) to reach "
        "them: naming a feed on this screen would claim a source this report never read.")
    for k in _mrev.PL_FIELD_OF
}

#: Said on every panel, so the reader knows what grain they are looking at.
NOTE = ("One row per store, for this month alone, exactly as the column above was added up. A store "
        "with no number was not trading that month, or the month was too blank to classify — the "
        "row says which, and the total does not count it as nothing.")


def why_no_panel(metric):
    """PURE: the written reason this metric is served no panel, or None when it is served one."""
    return NO_PANEL.get(str(metric or ""))


def month_key(period, metric):
    """PURE: the key the screen asks for — the month's own total for one metric."""
    return f"month.{str(period or '').strip()}.{str(metric or '').strip()}"


def _unit(kind):
    return _rd.UNIT_MONEY if kind == "money" else _rd.UNIT_COUNT


def _spec(metric):
    """PURE: one catalogue entry, DERIVED from the pack's own metric declaration."""
    m = next(x for x in _mrev.METRICS if x["key"] == metric["key"])
    return {
        "metric": m["key"],
        "key": m["key"],
        "label": m["label"],
        "total": m["key"],
        "value": m["key"],
        "unit": _unit(m["kind"]),
        "row_label": "store",
        "keys": ROW_KEYS,
        "column": m["key"],
        "measured": "measured",
        "reason": "reason",
        "note": NOTE,
    }


#: EVERY SALES FIGURE THE PACK PRINTS, derived from `month_review.METRICS` rather than typed out
#: beside it — so a metric added to the pack arrives here too, or §H16 fails the build.
CATALOGUE = tuple(_spec(m) for m in _mrev.METRICS
                  if m["source"] == "sales" and why_no_panel(m["key"]) is None)


def _rows_for(pack, period):
    """PURE: this report's own store rows for ONE month, in the shape a panel reads.

    `measured` / `reason` are the pack's three absences spoken in the shared vocabulary: a store that
    was not trading, and a month whose classification fields were too blank for the field-dependent
    counts, are different facts and stay different sentences.
    """
    out = []
    for s in (pack or {}).get("stores") or ():
        cell = dict(((s.get("months") or {}).get(period)) or {})
        absent = cell.get("absent")
        row = {
            "store": s.get("label") or s.get("store_key") or "",
            "period": period,
            "measured": absent is None,
            "reason": (None if absent is None else
                       ("this store was not trading in this month" if absent == _mrev.NOT_TRADING
                        else "this month was too blank to classify")),
        }
        for m in _mrev.METRICS:
            row[m["key"]] = cell.get(m["key"])
        out.append(row)
    return out


def drilldowns(pack, *, sales_meta=None, cap=None):
    """PURE: every panel for `GET /commcalc/month-review`.

    The keys are `month.<period>.<metric>` — each month's company total opened to its store rows.
    A pack with no stores drills to nothing: an empty panel asserts rows that are not there.

    `served_tiles` decides what may honestly be served, so a metric the pack WITHHELD for a month
    (the field-dependent counts in a month whose fields were too blank) gets no panel for that month
    while keeping one for every month it was measured in — without this module testing for it.
    """
    pack = pack or {}
    stores = [s for s in (pack.get("stores") or ()) if s]
    months = list(pack.get("months") or ())
    totals = dict((pack.get("totals") or {}).get("months") or {})
    if not stores or not months:
        return {}
    tables = tuple(sales_union_tables(sales_meta))
    out = {}
    for period in months:
        rows = _rows_for(pack, period)
        month_totals = dict(totals.get(period) or {})
        catalogue = tuple({k: v for k, v in dict(s, tables=tables).items()
                           if k != "metric"} for s in CATALOGUE)
        served = _rd.served_tiles(catalogue, rows, month_totals, cap=cap)
        for key, panel in served.items():
            panel["subject"] = period
            panel["subject_kind"] = "month"
            out[month_key(period, key)] = panel
    return out
