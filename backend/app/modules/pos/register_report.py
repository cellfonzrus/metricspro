"""THE X REPORT, THE Z REPORT, AND THE CLOSING BESIDE THE TILL'S OWN SALES — the one shape (§POS-26).

OWNER ASK 2026-12-19, verbatim: *"the end of the day closing at this time is not important for boost
or ttoal as this is the secondary system but for any other tenant who is unning as the promary pos
the closing report should be reconsiled with the pos sales and a proper x report and a z report be
generated with tender couns etc as a regular pos system does"*.

★ THE CLASS, and it is the reason this module exists. ★ *"Where does this store-day's tender split
come from"* had THREE declared answers — `x_report`, `invoice`, `x_report_else_invoice`
(`closing.router.TENDER_BASES`) — and **all three are a file somebody uploads**. The platform's own
register was not one of them, and the house default is `x_report`, so a tenant running this as its
primary till reads an X-report nobody will ever upload and its closing answers `no_pos_data` forever.
The fix is a FOURTH basis, `pos`, resolved by the same one home and read by the same one resolver —
not a second path for "the tenants who run our till".

**Measured live 2026-12-19, and reported rather than assumed:** no tenant runs this as its primary
POS today. Vzone's 4,942 `pos.sales` are `source = 'receipt_import'` — receipts scanned out of
another POS — and only **4** sales in the whole platform were ever rung on this register. One tenant
declares a basis at all (Vzone: `invoice`); the other three read the house default. So this section is
for the tenant that will declare it, and the proof is each tenant's declarations and the tests, never
a production day.

WHAT THIS MODULE IS. PURE: no database, no HTTP. It is HANDED the org's offered tenders, the day's
payments, the day's sales and (for a Z) the counts. The shape of the tender rows is NOT re-derived
here: `register_count.sheet` (§POS-23) already answers *"what must this till count, and what should
each leg be"* off the org's own `tender_vocabulary.offered`, and this module DEREFERENCES it. An X is
that sheet with nothing counted; a Z is that sheet counted and final.

★ AN UNPLACED TENDER IS NAMED, NEVER FOLDED. ★ Measured the same day: the register has offered a
**Check** button since §POS-15 and `closing.router.tender_class("Check")` places it in NO canonical
class, so `TENDER_RECON_CLASS` has nothing to say about it. `register_legs` therefore reports such
money as `unclassed` instead of sweeping it into `other` — `.get(cls) or "other"` would have booked a
customer's check as "other" on the authority of nobody. Which gate a check belongs to is the owner's
ruling to make, and until it is made the figure is visible rather than decided.
"""
from app.modules.pos import register_count as _rc

#: Two decimal places, and the same tolerance the count sheet balances on — never a second number.
VARIANCE_TOLERANCE = _rc.VARIANCE_TOLERANCE

#: The cash / card / other gate every closing recon reads. Reached LAZILY for the reason
#: `tender_vocabulary._house_tender_class` already documents: `closing.router` is a large module and
#: importing it at POS module scope would make every POS import pay for it.
def _recon_gate(tender_key_class):
    from app.modules.closing import router as _cr
    return _cr.TENDER_RECON_CLASS.get(tender_key_class)


def _f(value) -> float:
    return _rc._amount(value)


def _require(offered):
    if offered is None:
        raise ValueError("the tenders this org offers are required — ask the org, never assume")


# ── WHAT THE TILL RANG ───────────────────────────────────────────────────────────────────────────
def sales_summary(sales) -> dict:
    """The day's own figures, as a till prints them.

    A VOID is counted as a void and not as a sale — it is not a zero sale, and a reader asking "how
    many sales" must not be handed a number that includes one. A REFUND is a real, negative line of
    the day: it reduces gross and is named, because "we took $800" and "we took $800 and gave $60
    back" are different days.
    """
    rows = [s for s in (sales or []) if isinstance(s, dict)]
    live = [s for s in rows if str(s.get("status") or "").lower() != "voided"]
    voided = [s for s in rows if str(s.get("status") or "").lower() == "voided"]
    refunds = [s for s in live if str(s.get("receipt_type") or "").lower() in ("refund", "return")]
    sold = [s for s in live if s not in refunds]
    gross = round(sum(_f(s.get("total")) for s in live), 2)
    tax = round(sum(_f(s.get("tax_total")) for s in live), 2)
    return {
        "sales": len(sold),
        "gross": gross,
        "tax": tax,
        "net": round(gross - tax, 2),
        "discounts": round(sum(_f(s.get("discount_total")) for s in live), 2),
        "average_sale": round(gross / len(sold), 2) if sold else 0.0,
        "voids": len(voided),
        "voided_value": round(sum(_f(s.get("total")) for s in voided), 2),
        "refunds": len(refunds),
        "refunded_value": round(sum(_f(s.get("total")) for s in refunds), 2),
    }


# ── WHAT THE TILL TOOK, ON THE HOUSE'S OWN RECON AXIS ────────────────────────────────────────────
def register_legs(offered, payments) -> dict:
    """`{cash, card, other, unclassed, unclassed_keys, total}` — the day's takings folded to the gate
    the HOUSE declares for each tender class, so the closing recon compares like with like.

    Two dereferences and no third opinion: `register_count.totals_by_method` says how much came in on
    each of THIS org's tenders, and `closing.TENDER_RECON_CLASS` says which gate that tender's class
    belongs to. A tender whose class the house does not place lands in `unclassed` WITH ITS KEY, so
    the figure is reported rather than decided (see this module's docstring).
    """
    _require(offered)
    totals = _rc.totals_by_method(payments)
    out = {"cash": 0.0, "card": 0.0, "other": 0.0, "unclassed": 0.0,
           "unclassed_keys": [], "total": 0.0}
    for t in offered:
        key = str(t.get("key") or "")
        amount = _f(totals.get(key))
        out["total"] = round(out["total"] + amount, 2)
        gate = _recon_gate(t.get("recon_class"))
        if gate in ("cash", "card", "other"):
            out[gate] = round(out[gate] + amount, 2)
        else:
            out["unclassed"] = round(out["unclassed"] + amount, 2)
            if key and key not in out["unclassed_keys"]:
                out["unclassed_keys"].append(key)
    # Money on a tender this org does not offer at all is NOT silently added to the total: it is
    # `register_count.unrecognised`'s business and rides the sheet, where it can be seen.
    return out


# ── THE TWO REPORTS ──────────────────────────────────────────────────────────────────────────────
def _report(kind, offered, opening_float, payments, sales, counts, *, final):
    _require(offered)
    tenders = _rc.sheet(offered, opening_float, payments, counts)
    view = {
        "kind": kind,
        "final": final,
        "opening_float": tenders["opening_float"],
        "drawer_expected": tenders["drawer_expected"],
        "tenders": tenders,
        "legs": register_legs(offered, payments),
        "sales": sales_summary(sales),
        "variance_total": tenders["variance_total"],
        "over_short": None,
        "sentence": _rc.sentence(tenders),
    }
    if final and any(r["counted"] is not None for r in tenders["rows"]):
        var = tenders["variance_total"]
        view["over_short"] = ("balanced" if abs(var) < VARIANCE_TOLERANCE
                              else ("over" if var > 0 else "short"))
    return view


def x_report(offered, *, opening_float, payments, sales) -> dict:
    """THE X: what the drawer SHOULD hold right now, read mid-shift. It counts nothing, keeps
    nothing and closes nothing — a manager may take one at any hour without touching the day.

    `offered` is positional-with-no-default and every other argument is keyword-only, so a caller
    that has not asked the org what its register offers cannot call this at all.
    """
    return _report("X", offered, opening_float, payments, sales, None, final=False)


def z_report(offered, *, opening_float, payments, sales, counts) -> dict:
    """THE Z: the same sheet, counted, and FINAL. The over/short is stated once, from the sheet's own
    variance — never recomputed here, or the screen and the record could disagree."""
    return _report("Z", offered, opening_float, payments, sales, counts, final=True)


# ── WHY THERE IS NO `closing_recon` HERE ─────────────────────────────────────────────────────────
# The first draft of this module carried one: declared legs beside register legs, leg by leg. The
# duplicate check killed it. `closing/router._closing_summary_for_date` ALREADY compares a store-day's
# declared cash and credit against whatever `_tender_split_by_store` returns (`money_recon`, with its
# own tolerance, shortage / overage flags and honest-pending shape), and every closing page reads it.
# Declaring the `pos` basis therefore reconciles the closing against this platform's own sales with no
# new comparison at all — which is the whole point of adding a BASIS rather than a report. A second
# leg-by-leg comparison living here would have been the sibling derivation the house forbids, and the
# two would have drifted the first time the tolerance moved.
