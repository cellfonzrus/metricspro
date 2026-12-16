"""THE MONTHS WE WERE NEVER PAID — month 2 to month 7 of a line's commission ladder.

OWNER ASK 2026-12-16, verbatim:

    "803 paid with no residual - are they a part of the 1179 , the it could be the customer never
     paid a bill , make the dashboard for these lines where we never got paid the second to the 7
     mo th commision witha checkbox agains it to have somebody annually check these lines in vidapay
     if thr customer made those payments or not and do we qualify for the commission and residual ,
     if they are checked off then it should create a discrepancy statement based on the expected
     commission and ready to export"

Index §COMMCALC-133. PURE, stdlib only.

★ THE OWNER'S FIRST QUESTION IS ANSWERED IN WORDS, NOT LEFT TO BE WONDERED ABOUT
────────────────────────────────────────────────────────────────────────────────
*"are they a part of the 1179"* — NO, and not by coincidence. `residual_gap._VERDICT_RULES` is an
ORDERED table and `assess` breaks on the first match, `_never` returns nothing once any residual
month exists and `_stopped` requires exactly one, so the two verdicts are DISJOINT BY CONSTRUCTION:
no phone line can carry both. `OVERLAP_NOTE` says that on the screen, and `overlap` MEASURES it on
whatever rows it is given rather than asserting it, so the sentence can never drift from the code.

★ WHAT "NEVER PAID FOR MONTH N" MEANS, AND THE ABSENCE IT REFUSES TO INVENT
──────────────────────────────────────────────────────────────────────────
A month of life is MISSING only when the feed has actually reached it. A line activated in October
has no month 7 yet, and reporting one as unpaid would be the absence-shaped defect §COMMCALC-22 paid
for: six invented claims per line, on every line, forever. So each month lands in exactly one of:

  paid        the residual report paid this line in that month of life (a NON-ZERO payout, which is
              the residual report's own test — `residual_gap` states why presence is not payment).
  missing     the feed reached that month of life and paid nothing.
  not_yet_due the feed has not reached that month of life. NOT a claim, counted on its own, and
              never folded into the missing count.

★ THE LADDER WINDOW IS CONFIG (RULE TWO). `DEFAULT_LADDER` is a house default for a POLICY — a month
range, not anybody's vocabulary — which is the kind of default this house allows. A tenant whose
carrier pays a different ladder overrides it with a `commcalc.watchdog_rule` row, exactly as every
other threshold in this family is overridden.

★ PRICING A CLAIM IS NEVER 0.00 (§COMMCALC-22, at the rate grain §COMMCALC-130). A month the expected
commission structure declares nothing for is priced `None` and SORTS LAST. A zero there reads as "the
carrier owes nothing for that month", which is the opposite of what an undeclared rate means. This
module never holds a rate of its own: `price_claim` takes the resolver as an argument, and the one
home behind it is `carrier_expected_comp.resolve`.

★ THE CHECK-OFF IS A DIFFERENT FACT FROM AN APPEAL, AND THAT IS WHY IT HAS ITS OWN HOME. The duplicate
check (§COMMCALC-133.1) weighed `discrepancy_appeals`' state machine, which already governs
`commcalc.flags` and `commcalc.discrepancy_results`. It answers *"what are we DOING about this
claim"*. The owner's checkbox answers *"has anybody LOOKED at this line in the carrier portal, and did
the customer actually pay"* — a PREREQUISITE to there being a claim at all, with two answers an appeal
state cannot carry (did the customer pay / do we qualify) and an ANNUAL cadence that keeps a history
rather than a latest value. Folding "the customer never paid, so nothing is owed" into "appeal denied"
would say the carrier refused a claim nobody made. So the verification is its own relation and the
appeal machine is untouched — and a line that is verified as NOT qualifying produces NO claim, with
the reason recorded, rather than a claim with a zero on it.

💰 MOVES NO MONEY. It reads stored receipts and declared rates and produces a STATEMENT a human
exports. No payout path reads it, and nothing here writes an amount to any pay or ledger table.
"""
from __future__ import annotations

#: Which months of life this report asks about. OWNER ASK 2026-12-16: "the second to the 7 mo th
#: commision". A POLICY, per org, overridable by a `commcalc.watchdog_rule` row.
DEFAULT_LADDER = {"month_from": 2, "month_to": 7}

#: The three states a month of life can be in. Named so no surface can coin a fourth.
PAID = "paid"
MISSING = "missing"
NOT_YET_DUE = "not_yet_due"
MONTH_STATES = (PAID, MISSING, NOT_YET_DUE)

#: The owner's own first question, answered on the screen.
OVERLAP_NOTE = (
    "These are not the same lines as the ones that were paid once and then stopped. A line can be in "
    "one list or the other and never both: the check pays out its first matching verdict and stops, "
    "so a line that was paid in some month can never also be a line that was never paid. The overlap "
    "is measured on every run and shown beside this sentence rather than assumed.")

#: Said when the expected commission structure prices nothing for this line's missing months.
NOT_PRICED = (
    "No expected commission is declared for these months, so this claim cannot be sized. It is listed "
    "unpriced and sorted last — an undeclared rate is not a rate of zero, and showing $0.00 here would "
    "read as the carrier owing nothing.")

#: The three answers the person doing the annual portal check can give, per the owner's own words
#: ("if thr customer made those payments or not and do we qualify for the commission and residual").
ANSWER_YES = "yes"
ANSWER_NO = "no"
ANSWER_UNKNOWN = "unknown"
ANSWERS = (ANSWER_YES, ANSWER_NO, ANSWER_UNKNOWN)


def _s(v) -> str:
    return "" if v is None else str(v).strip()


def _answer(v) -> str:
    a = _s(v).lower()
    return a if a in ANSWERS else ANSWER_UNKNOWN


def _ym_gap(a, b) -> int | None:
    """PURE. Whole months from YYYYMM `a` to YYYYMM `b`, or None when either is unusable."""
    try:
        ay, am = divmod(int(a), 100)
        by, bm = divmod(int(b), 100)
    except (TypeError, ValueError):
        return None
    if not (1 <= am <= 12 and 1 <= bm <= 12 and ay and by):
        return None
    return (by - ay) * 12 + (bm - am)


def _add_months(ym, n) -> int | None:
    try:
        y, m = divmod(int(ym), 100)
    except (TypeError, ValueError):
        return None
    if not (1 <= m <= 12 and y):
        return None
    t = y * 12 + (m - 1) + int(n)
    return (t // 12) * 100 + (t % 12) + 1


def ladder_window(params=None) -> tuple:
    """PURE. (month_from, month_to) in force. A reversed or nonsensical window falls back to the
    house policy rather than silently answering for no months at all."""
    p = dict(DEFAULT_LADDER)
    p.update({k: v for k, v in (params or {}).items() if k in DEFAULT_LADDER})
    try:
        lo, hi = int(p["month_from"]), int(p["month_to"])
    except (TypeError, ValueError):
        return DEFAULT_LADDER["month_from"], DEFAULT_LADDER["month_to"]
    if lo < 1 or hi < lo:
        return DEFAULT_LADDER["month_from"], DEFAULT_LADDER["month_to"]
    return lo, hi


def months_of_life(ev, *, params=None):
    """PURE. One evidence record -> the state of each month of life in the declared window.

    `ev` is a `residual_gap` LineEvidence record — the SAME record the two residual verdicts are
    decided from, so this report and those findings can never disagree about which months were paid.
    MONTH 1 is the activation month (the line's own first month), so month of life N is N-1 whole
    months after the start.
    """
    lo, hi = ladder_window(params)
    ev = ev or {}
    start = ev.get("first_seen")
    if start is None:
        start = (ev.get("activation") or {}).get("period")
    paid = {int(m) for m in (ev.get("residual_months") or ()) if m}
    latest = ev.get("feed_latest")
    months = []
    for n in range(lo, hi + 1):
        ym = _add_months(start, n - 1) if start is not None else None
        if ym is None:
            state = NOT_YET_DUE
        elif ym in paid:
            state = PAID
        elif latest is not None and _ym_gap(ym, latest) is not None and _ym_gap(ym, latest) >= 0:
            state = MISSING
        else:
            state = NOT_YET_DUE
        months.append({"month_of_life": n, "period": ym, "state": state})
    return {
        "start_period": start,
        "months": months,
        "paid_count": sum(1 for m in months if m["state"] == PAID),
        "missing_count": sum(1 for m in months if m["state"] == MISSING),
        "not_yet_due_count": sum(1 for m in months if m["state"] == NOT_YET_DUE),
        "window": {"month_from": lo, "month_to": hi},
    }


def price_claim(ladder, *, resolve, as_of=None):
    """PURE. What the declared structure says the MISSING months are worth, or None.

    `resolve` is a callable `(month_of_life, period) -> value | None`, bound by the caller to
    `carrier_expected_comp.resolve` / `.rate_value` — the ONE home for "what should the carrier pay
    us". This module holds no rate, no product key and no component word.

    Returns `amount: None` — never 0.00 — when nothing is declared for any missing month, and prices
    the months it CAN while naming the ones it cannot, because a partly-declared ladder is a real
    state and rounding it to either extreme is a lie in one direction.
    """
    priced, unpriced, total = [], [], 0.0
    for m in (ladder or {}).get("months") or ():
        if m.get("state") != MISSING:
            continue
        try:
            v = resolve(m["month_of_life"], m.get("period"))
        except Exception:
            v = None
        if v is None:
            unpriced.append(m["month_of_life"])
            continue
        v = round(float(v), 2)
        priced.append({"month_of_life": m["month_of_life"], "period": m.get("period"), "value": v})
        total += v
    return {
        "amount": round(total, 2) if priced else None,
        "priced_months": priced,
        "unpriced_months": unpriced,
        "fully_priced": bool(priced) and not unpriced,
        "note": "" if priced else (NOT_PRICED if unpriced else ""),
        "as_of": as_of,
    }


def verification_of(row):
    """PURE. One `commcalc.line_payment_verification` row -> the check-off a surface renders.

    An ABSENT row is not a negative answer: `checked` is False and both questions read `unknown`,
    which is what "nobody has looked" means. The actor is carried exactly as stored — the audited
    actor has ONE home (`core/acting_actor`) and this module never invents a label for it.
    """
    row = row or {}
    return {
        "checked": bool(row.get("checked")),
        "customer_paid": _answer(row.get("customer_paid")),
        "qualifies": _answer(row.get("qualifies")),
        "note": _s(row.get("note")),
        "checked_by": _s(row.get("checked_by")),
        "checked_at": _s(row.get("checked_at")),
        "as_of_period": _s(row.get("as_of_period")),
    }


#: A verification that has been made and says we DO qualify is the owner's own trigger: *"if they are
#: checked off then it should create a discrepancy statement"*. Both halves are required — a line
#: somebody looked at and found the customer never paid is NOT a claim, and saying so is the whole
#: point of asking.
def claim_is_due(verification) -> tuple:
    """PURE. (bool, reason sentence). Never raises a claim nobody has checked."""
    v = verification or {}
    if not v.get("checked"):
        return (False, "nobody has checked this line in the carrier portal yet, so no claim is made "
                       "from it. Check it and the statement is built.")
    if v.get("qualifies") == ANSWER_NO:
        return (False, "this line was checked and we do not qualify, so no claim is made. The reason "
                       "recorded with the check is the evidence for that.")
    if v.get("customer_paid") == ANSWER_NO:
        return (False, "this line was checked and the customer did not make the payments, so the "
                       "carrier owes nothing for those months.")
    if v.get("qualifies") == ANSWER_UNKNOWN and v.get("customer_paid") == ANSWER_UNKNOWN:
        return (False, "this line was marked as checked but neither question was answered, so there "
                       "is nothing to claim on yet.")
    return (True, "this line was checked in the carrier portal and we qualify, so the months the "
                  "carrier never paid are claimed at the declared rate.")


def build(lines, *, verifications=None, params=None, resolve=None, as_of=None, line_key="mdn"):
    """PURE. The report: one row per line, its ladder, its check-off and its priced claim.

    `lines`         `residual_gap` evidence records (the same ones the verdicts are decided from).
    `verifications` {line key -> stored verification row}. Absent means nobody has looked.
    `resolve`       the rate resolver (see `price_claim`). REQUIRED to price anything; without it
                    every claim is unpriced and SAYS so, rather than silently reading as zero.

    Rows are returned WORST-CLAIM-FIRST with every unpriced row LAST — the §COMMCALC-132 ordering,
    for the same reason: an unpriced claim must never sort as though it were worth nothing.
    """
    verifications = verifications or {}
    out = []
    for ev in lines or ():
        if not isinstance(ev, dict):
            continue
        key = _s(ev.get(line_key))
        ladder = months_of_life(ev, params=params)
        if not ladder["missing_count"]:
            continue
        ver = verification_of(verifications.get(key))
        due, reason = claim_is_due(ver)
        claim = (price_claim(ladder, resolve=resolve, as_of=as_of) if (due and resolve)
                 else {"amount": None, "priced_months": [], "unpriced_months": [
                     m["month_of_life"] for m in ladder["months"] if m["state"] == MISSING],
                     "fully_priced": False, "note": "", "as_of": as_of})
        out.append({
            "line_key": key,
            "mdn": _s(ev.get("mdn")),
            "imei": _s(ev.get("imei")),
            "subscriber_id": _s(ev.get("subscriber_id")),
            "customer_plan": _s(ev.get("customer_plan")),
            "store_address": _s(ev.get("store_address")),
            "store_code": _s(ev.get("store_code")),
            "rep": _s(ev.get("rep") or ev.get("epay_salesperson")),
            "activation_period": (ev.get("activation") or {}).get("period"),
            "activation_amount": (ev.get("activation") or {}).get("amount"),
            "ladder": ladder,
            "verification": ver,
            "claim_due": due,
            "claim_reason": reason,
            "claim": claim,
        })
    out.sort(key=lambda r: (r["claim"]["amount"] is None, -(r["claim"]["amount"] or 0.0),
                            r["line_key"]))
    return out


def overlap(never_keys, stopped_keys):
    """PURE. The owner's own first question, MEASURED: how many lines are in both lists.

    Measured rather than asserted, so `OVERLAP_NOTE`'s claim is checked against the data on every run
    instead of being a sentence somebody wrote once and nobody re-checked (the stale-prose defect
    OWNER INSTRUCTION 2026-12-09 names).
    """
    a = {_s(k) for k in (never_keys or ()) if _s(k)}
    b = {_s(k) for k in (stopped_keys or ()) if _s(k)}
    both = sorted(a & b)
    return {
        "never_count": len(a),
        "stopped_count": len(b),
        "both_count": len(both),
        "both": both[:50],
        "note": OVERLAP_NOTE,
        "disjoint": not both,
    }


def summarize(rows):
    """PURE. The counts a surface needs so a ZERO IS NEVER READ AS 'nothing is owed'."""
    rows = list(rows or ())
    priced = [r for r in rows if r["claim"]["amount"] is not None]
    checked = [r for r in rows if r["verification"]["checked"]]
    return {
        "line_count": len(rows),
        "missing_month_count": sum(r["ladder"]["missing_count"] for r in rows),
        "not_yet_due_count": sum(r["ladder"]["not_yet_due_count"] for r in rows),
        "checked_count": len(checked),
        "unchecked_count": len(rows) - len(checked),
        "claim_due_count": sum(1 for r in rows if r["claim_due"]),
        "priced_count": len(priced),
        "unpriced_count": len(rows) - len(priced),
        "claim_amount": round(sum(r["claim"]["amount"] or 0.0 for r in priced), 2) if priced else None,
        "not_priced_note": "" if not (len(rows) - len(priced)) else NOT_PRICED,
    }
