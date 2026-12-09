"""THE one home where money enters a P&L line — pure, and deliberately below `engine`.

§ACCOUNT-09. `engine._scoped` rounds ONCE where a line is READ; this is the other half of that
pair, and it accumulates UNROUNDED so the rounding happens exactly once in the whole path.

WHY IT IS ITS OWN MODULE and not beside `_scoped` in `engine.py`: `coa` books through it, and
`coa` must stay importable with nothing installed but the pure calculator — every DB-free proof
harness in this repo imports it, while `engine` reaches `app.core.config` for the AI client.
*A lower layer that imports an upper one takes the upper one's whole dependency set with it*, and
CI found that the only honest way: a lazy import of `engine` from inside `coa.build_inputs` passed
every test here and broke a harness that had never needed FastAPI installed.
"""
from app.modules.commcalc.calculator import safe_float


def book(line, store, amt, detail_label=None, resolve_store=None, accrue_detail=None):
    """THE one way money enters a P&L line, and it accumulates UNROUNDED.

    OWNER RULING 2026-12-09, on a decision card, option A *"Round once, at the total"*, asked after
    the last 2c between the Gross Profit report's expenses and the P&L's was traced to this and
    nothing else: the ledger's own sum is the money, and rounding each part first accumulates error.
    The consequence he was shown and accepted: a line's store rows may not add up to the exact
    figure the total shows.

    WHY IT IS HERE. `engine._scoped` was already right — it rounds ONCE, at the end. It was being
    handed cells that had already lost the cents, because `coa.add()` rounded TWICE on the way in:
    `round(amt, 2)` on each incoming row, and again on each store cell. Measured live on one tenant's
    October 2026: `rep_commissions.total_payout` carries sub-cent tails on 26 of its 28 stores, so 45
    rows of half-cent error reached the line and the statement published a figure a cent under what
    the ledger sums to. The figures per tenant are in the index (§ACCOUNT-09.4), not here, because a
    tenant's name in this module would be the per-tenant code RULE TWO forbids.

    AND THE SHARPEST FORM OF IT: the old rule's answer depended on HOW THE ROWS ARRIVED — the same
    money booked as four rows or as five gave two different totals.

    *Rounding is a presentation step, and a presentation step performed inside an accumulator is
    arithmetic.* So reading and booking are one pair of facts and live in one place: anything that
    rounds on the way in cannot be fixed by rounding correctly on the way out.

    `resolve_store` canonicalises the store key (one physical store never splits across spellings —
    the existing contract, unchanged). `accrue_detail` records the drill-down dollar at both grains;
    it is injected so this module stays import-free of `coa`. A FALSY amount books nothing, but
    "falsy" is now tested on the amount itself rather than on its rounded form: a third of a cent is
    real money, and `if not round(amt, 2)` threw it away.
    """
    amt = safe_float(amt)
    if not amt:
        return
    s = (resolve_store(store) if (resolve_store and store) else (store or None))
    if s:
        line["by_store"][s] = line["by_store"].get(s, 0.0) + amt
    else:
        line["company_wide"] = safe_float(line.get("company_wide")) + amt
    if detail_label and accrue_detail is not None:
        accrue_detail(line, s, detail_label, amt)
