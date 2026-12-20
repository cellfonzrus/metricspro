"""THE STORE-DAY LEG: what this platform's own register took, per store, on one day (§POS-27).

The closing recons already have two legs — the imported X-report (`pos_tender_summary`) and the
invoice export's tender columns (`raw_sales_invoice_tender`). Both are a FILE SOMEBODY UPLOADS. This
is the third: the till itself.

WHY IT IS NOT IN `closing/router.py` BESIDE ITS SIBLINGS. The two legs there read `commcalc` tables,
which that module owns. These are `pos` tables, read through the POS config home and the POS tender
vocabulary, and `closing.router` reaching into them at module scope would invert the dependency
(`pos.tender_vocabulary` already reaches BACK into `closing.router` for the house tender ladder).
`closing.router._pos_register_tenders_by_store` is therefore a DELEGATE of this function — the shape
§POS-21 used when `_span_filter` became a delegate of `pos/store_bound`.

★ THIS GRAIN IS NOT §POS-23'S. ★ The close sheet answers a DRAWER / SHIFT ("what must this register
count before it closes"); this answers a STORE-DAY ("what did this store take today"), which is what
a closing declaration is measured against. The same distinction §29.15 already records, now with the
register as a source rather than a form. Both fold through the SAME `register_report.register_legs`,
so the two never disagree about which gate a tender belongs to.
"""
from app.modules.pos import register_report as _rr


def _day_bounds(date: str) -> tuple[str, str]:
    """A bare local date is treated as a calendar day, exactly as `pos/router._date_bound` does — one
    convention for "which day is this row on", not a second one here."""
    d = (date or "").strip()[:10]
    return d + "T00:00:00", d + "T23:59:59"


def day_rows(client, org_id: str, date: str, store_code: str = "") -> tuple[list, list]:
    """ONE read of "which sales happened that day, and what was paid on them" — `(sales, payments)`.

    Voided sales are dropped from both, because a void took no money. A read that fails answers two
    empty lists: a closing page that cannot reach the till must say it has no POS figure, never
    claim the till rang nothing (that is the `no_pos_data` honesty the X-report leg already keeps).
    """
    lo, hi = _day_bounds(date)
    try:
        q = (client.schema("pos").table("sales")
             .select("id,store_code,status,receipt_type,subtotal,discount_total,tax_total,total")
             .eq("org_id", org_id).gte("created_at", lo).lte("created_at", hi)
             .neq("status", "voided"))
        if store_code:
            q = q.eq("store_code", store_code)
        sales = q.limit(20000).execute().data or []
    except Exception:
        return [], []
    ids = [s["id"] for s in sales if s.get("id")]
    if not ids:
        return sales, []
    payments: list = []
    # Chunked: an `in_` of twenty thousand ids is a URL no PostgREST will answer.
    for i in range(0, len(ids), 200):
        try:
            payments += (client.schema("pos").table("sale_payments")
                         .select("sale_id,payment_method,amount")
                         .in_("sale_id", ids[i:i + 200]).limit(5000).execute().data) or []
        except Exception:
            continue
    return sales, payments


def tenders_by_store(client, org_id: str, date: str, offered_for) -> dict:
    """`{store_code: {cash, card, other, total, unclassed, unclassed_keys, sales}}` for one day.

    `offered_for(store_code) -> offered` is a REQUIRED argument, not a default with house tenders
    behind it (owner directive 2026-10-30): which tenders a register offers is the org's own
    vocabulary, and a caller that has not asked may not answer. It is called once per store that
    actually rang something, so a day at one store costs one config resolution, not thirty.

    A store that rang nothing is ABSENT from the result, exactly as the other two legs leave out a
    store with no row — the closing page's "no POS figure for this store-day" is the same answer
    whichever leg it read.
    """
    if offered_for is None:
        raise ValueError("the tenders this org offers are required — ask the org, never assume")
    sales, payments = day_rows(client, org_id, date)
    if not sales:
        return {}
    store_of = {s["id"]: (s.get("store_code") or "") for s in sales if s.get("id")}
    by_store_payments: dict = {}
    for p in payments:
        code = store_of.get(p.get("sale_id"))
        if code is None:
            continue
        by_store_payments.setdefault(code, []).append(p)
    by_store_sales: dict = {}
    for s in sales:
        by_store_sales.setdefault(s.get("store_code") or "", []).append(s)
    out: dict = {}
    for code, rows in by_store_payments.items():
        legs = _rr.register_legs(offered_for(code), rows)
        out[code] = {**legs, "sales": _rr.sales_summary(by_store_sales.get(code) or [])}
    return out
