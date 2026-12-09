"""WHEN THE CARRIER'S BILL AND THE TILL DISAGREE ABOUT A DAY'S SHIPMENTS, WHICH ONE PAYS — the one
home. PURE (no DB, no network, no clock).

THE OWNER'S RULING (the owner, 2026-12-07). Asked which side wins when the weekly carrier invoice and
the till disagree about a day's shipment count, he answered: *"invocie wins"*. The carrier's bill is
what books and what pays. This module is that ruling and nothing else; it is not a reconciliation
(that is `shipment_recon`, which REPORTS the disagreement and names no winner) and it is not a payout
engine (that is `daily_incentive`, which measures whatever lines it is given).

THE CLASS, NAMED. The general fact that was missing is this: a reconciliation that reports a
difference has not said which side is TRUE, and every surface downstream was free to decide for
itself. Two sides answering one question with no declared authority between them is the duplicate
defect wearing its most expensive hat, because the question is somebody's pay.

**THE THREE ZEROS, which is the whole design.** "The invoice wins" taken literally would, on the one
day of live data measured when the ruling was given, have paid NOBODY: the invoice side held zero
lines while the till had rung eighteen shipments — because no invoice had arrived yet. A billed count
of zero therefore means three different things, and conflating any two of them is a wage theft or a
free lunch:

    the invoice COVERED the day and billed none of this service   a real zero. It wins.
    no invoice has landed for this day at all                     an ABSENCE. The till stands.
    this carrier does not bill this service at all                not its question. The till stands.

So `invoice_landed` and `carrier_bills` are REQUIRED facts the caller must bring, not things inferred
from a count. `invoice_landed` deliberately has no default: every default for it would be a lie in
one direction or the other.

**WHY A DECLARATION AND NOT HOUSE BEHAVIOUR.** Reading the carrier's bill into pay house-wide would
restate every tenant's shipment counts, and those counts feed per-unit payouts and the qualifier
gates above them. That is a money move nobody approved. So the authority is a per-org DECLARATION
whose absence reads as `AUTHORITY_TILL` — byte-for-byte today's behaviour for every tenant, this one
included, until an operator declares otherwise.

**AND WHY A DEFAULT IS LEGITIMATE HERE AT ALL.** The 2026-10-30 rule bans a house default that is
really one tenant's VOCABULARY. This is not vocabulary: it names no carrier, no service, no product
and no tenant. It is a POLICY — a switch — and a house default is still right for exactly that. Which
services a carrier bills, and what each side's wording means, stay the tenant's own declarations and
are never defaulted; they arrive here as `carrier_bills`, already answered by the tenant's own
`line_map`.

**A SPLIT MAY NOT PICK A REP.** The invoice names no employee — measured, not assumed — so when the
authority moves a day's count the question "whose shipments changed" has no evidence behind it.
`apportion` therefore spreads the payable count over the reps the TILL named, in proportion to what
each of them rang, with the remainder going to the largest share and ties broken on the rep's own
name so the answer is stable rather than arbitrary. It never invents a rep, and when the till named
nobody it returns nothing rather than guessing.
"""

# ── Vocabulary. These constants ARE the vocabulary; nothing else may spell them. ─────────────────
AUTHORITY_TILL = "till"        # what the store rang is what pays (today's behaviour, and the default)
AUTHORITY_INVOICE = "invoice"  # the carrier's bill is what pays (the owner's ruling, 2026-12-07)
AUTHORITIES = (AUTHORITY_TILL, AUTHORITY_INVOICE)
AUTHORITY_DEFAULT = AUTHORITY_TILL
AUTHORITY_LABELS = {
    AUTHORITY_TILL: "What the store rang is what pays",
    AUTHORITY_INVOICE: "The carrier's bill is what pays",
}

#: WHY a count was what it was. Six, because six situations cost six different things and a single
#: "adjusted" reason would hide the three that must never reduce anybody's pay.
REASON_TILL_IS_AUTHORITY = "till_is_the_authority"   # the org has not declared the bill as authority
REASON_NO_INVOICE_YET = "no_invoice_for_this_day"    # declared, but no bill has arrived for the day
REASON_NOT_BILLED = "carrier_does_not_bill_this"    # the service is outside this carrier's own billing
REASON_AGREE = "both_sides_agree"                   # nothing to decide
REASON_INVOICE_LOWER = "invoice_billed_fewer"       # the bill wins and pay FALLS
REASON_INVOICE_HIGHER = "invoice_billed_more"       # the bill wins and pay RISES

REASONS = (REASON_TILL_IS_AUTHORITY, REASON_NO_INVOICE_YET, REASON_NOT_BILLED, REASON_AGREE,
           REASON_INVOICE_LOWER, REASON_INVOICE_HIGHER)

#: The reasons under which the till's own figure stands untouched. A caller that needs to know
#: "was anything decided here" asks this rather than comparing reason strings itself.
REASONS_UNADJUSTED = (REASON_TILL_IS_AUTHORITY, REASON_NO_INVOICE_YET, REASON_NOT_BILLED,
                      REASON_AGREE)


def resolve(raw):
    """The declared authority. Blank/None reads as the house default — today's behaviour for every
    tenant, so an unanswered question moves nobody. Anything else is REFUSED rather than guessed: a
    mistyped value that silently fell back would move pay. PURE."""
    v = str(raw or "").strip().lower() or AUTHORITY_DEFAULT
    if v not in AUTHORITIES:
        raise ValueError("shipment authority must be one of %s" % ", ".join(AUTHORITIES))
    return v


def invoice_wins(raw) -> bool:
    """Does this tenant pay off the carrier's bill? The ONLY predicate on the switch; a caller that
    compares the string itself next to the arithmetic is the second copy the house rules forbid, and
    it is the copy that would keep paying after the tenant changed its mind."""
    return resolve(raw) == AUTHORITY_INVOICE


def _whole(n):
    try:
        v = int(round(float(n or 0)))
    except (TypeError, ValueError):
        return 0
    return v if v > 0 else 0


def payable_count(raw, *, till_count, billed_count, invoice_landed, carrier_bills=True):
    """How many of ONE service on ONE day may pay, and why.

    `invoice_landed` is a fact about the DAY, not about the service: a service with no billed line on
    a day the bill DID cover is a real zero, and the same zero on a day no bill arrived is an
    absence. That distinction is the one thing this function exists for, which is why the argument is
    required and has no default.

    `carrier_bills` is the tenant's own declaration, already resolved by the caller from the invoice
    source's `line_map` (`shipment_recon` computes exactly this set). A service this carrier never
    bills is never reduced by its silence.

    Returns `{count, reason, till_count, billed_count, adjustment, note}`. PURE.
    """
    till = _whole(till_count)
    billed = _whole(billed_count)
    base = {"till_count": till, "billed_count": billed}

    def answer(count, reason, note):
        out = dict(base)
        out.update({"count": _whole(count), "reason": reason, "note": note})
        out["adjustment"] = out["count"] - till
        return out

    if not invoice_wins(raw):
        return answer(till, REASON_TILL_IS_AUTHORITY, _NOTE_TILL % till)
    if not carrier_bills:
        return answer(till, REASON_NOT_BILLED, _NOTE_NOT_BILLED % till)
    if not invoice_landed:
        return answer(till, REASON_NO_INVOICE_YET, _NOTE_NO_INVOICE % till)
    if billed == till:
        return answer(till, REASON_AGREE, _NOTE_AGREE % (till, till))
    if billed < till:
        return answer(billed, REASON_INVOICE_LOWER, _NOTE_LOWER % (billed, till, till - billed, billed))
    return answer(billed, REASON_INVOICE_HIGHER, _NOTE_HIGHER % (billed, till, billed - till, billed))


_NOTE_TILL = ("This company pays off what the store rang, so the till's %d stands. The carrier's "
              "bill is reported beside it and decides nothing until the company declares that it "
              "should.")
_NOTE_NOT_BILLED = ("This carrier does not bill for this service at all, so its bill says nothing "
                    "about it and the till's %d stands. This is not a gap.")
_NOTE_NO_INVOICE = ("No carrier bill has arrived covering this day, so there is nothing to pay from "
                    "and the till's %d stands. A bill that has not arrived is not a bill for zero — "
                    "when it arrives this day is answered again.")
_NOTE_AGREE = "The carrier billed for %d and the till rang %d. The two agree, so nothing is decided."
_NOTE_LOWER = ("The carrier billed for %d and the till rang %d, so %d shipment(s) the store rang are "
               "not on the bill. The bill is this company's declared authority, so %d is what pays "
               "and the difference is withheld.")
_NOTE_HIGHER = ("The carrier billed for %d and the till rang only %d, so %d shipment(s) on the bill "
                "were never rung at the till. The bill is this company's declared authority, so %d "
                "is what pays — and a shipment the till never recorded is worth asking about.")


def apportion(payable, by_rep):
    """Spread ONE day's payable count for ONE service over the reps the TILL named.

    The bill names no employee, so there is no evidence about WHOSE shipments moved. Each rep keeps
    their proportional share of what they themselves rang; the remainder goes to the largest share,
    and a tie is broken on the rep's own name so the same inputs always give the same pay. Sums to
    `payable` exactly — a shipment lost to rounding is somebody's money.

    An empty `by_rep` returns `{}`: the till named nobody, and inventing a rep here would be
    inventing a payment. PURE.
    """
    counts = {str(k): _whole(v) for k, v in (by_rep or {}).items()}
    if not counts:
        return {}
    want = _whole(payable)
    total = sum(counts.values())
    if not total:
        # Nobody rang anything, so there is no proportion to spread along. An even split would be an
        # invention; the honest answer is that nobody is credited.
        return {k: 0 for k in counts}
    if want == total:
        return dict(counts)
    exact = {k: (v * want) / total for k, v in counts.items()}
    floors = {k: int(v) for k, v in exact.items()}
    left = want - sum(floors.values())
    # Largest remainder, then the larger original share, then the name — three keys, so the order is
    # total and the answer cannot depend on dictionary iteration order.
    order = sorted(counts, key=lambda k: (-(exact[k] - floors[k]), -counts[k], k))
    for k in order[:max(left, 0)]:
        floors[k] += 1
    return floors


def authority_sentence(raw, *, rows_adjusted=0, shipments_withheld=0) -> str:
    """One line naming which side this company's shipment pay comes from, for every surface that
    shows a shipment figure. A count shown without it is one of two disagreeing answers presented as
    the only one. PURE."""
    a = resolve(raw)
    if a == AUTHORITY_TILL:
        return ("%s: shipment pay follows what the store rang at the till. The carrier's bill is "
                "reconciled against it and changes no figure here." % a)
        
    n, w = _whole(rows_adjusted), _whole(shipments_withheld)
    if not n:
        return ("%s: shipment pay follows the carrier's bill. Nothing in this range disagreed with "
                "the till, so no figure moved." % a)
    return ("%s: shipment pay follows the carrier's bill. %d day/service figure(s) in this range "
            "disagreed with the till, and %d shipment(s) the till rang are not on a bill that "
            "covers their day. Days no bill has reached yet are unchanged and say so."
            % (a, n, w))


def days_a_bill_covers(invoice_lines, *, day_field="charge_date"):
    """WHICH DAYS A LANDED BILL ANSWERS FOR — the set of days, derived in ONE place. PURE.

    **THIS IS A DERIVATION AND IT IS DELIBERATELY CONSERVATIVE, so read the limit before relying on
    it.** The right source would be a billing PERIOD declared on the statement's own header row, and
    `commcalc.supplier_invoice` (mig 1148) carries `invoice_date` and `due_date` but no period. So
    "covered" is taken from the days the statement's own lines name.

    The cost of that is known and is in the safe direction: a day the statement really covered but
    billed nothing on reads here as a day no statement has reached, so the till's figure stands and
    nobody's pay falls on an inference. The opposite derivation — treating the whole window between
    the first and last billed day as covered — would withhold pay for a day on no evidence at all.
    Declaring the period on the header is what turns that absence into the real zero it may be, and
    until then the reconciliation's own `NO_INVOICE_NOTE` says which it is.
    """
    out = set()
    for line in invoice_lines or ():
        day = str((line or {}).get(day_field) or "").strip()[:10]
        if day:
            out.add(day)
    return out


def rule_on_rows(rows, raw, *, covered_days, billable, day_field="day",
                 metric_field="metric_key", till_field="sold_count", billed_field="billed_count"):
    """Rule on every day/service row of a reconciliation, and say what it cost. PURE.

    `billable` is `shipment_recon.billable_metrics` and is REQUIRED. `reconcile` already lists a
    service this carrier does not bill separately rather than as a gap, so in the ordinary case every
    row here is billable and this argument changes nothing. It is asked anyway because of the one
    case where `reconcile` cannot filter: a tenant that has declared no `line_map` on the statement's
    source has an EMPTY billable set, which `reconcile` reads as "no filter" and which must be read
    HERE as "unknown". Without that, the first bill to land would zero every service the tenant
    counts — printing included — on a declaration nobody had made yet.

    Returns `(decorated rows, summary)`. The rows are NEW dicts carrying every original field plus
    `payable_count`, `payable_reason`, `payable_adjustment` and `payable_note`, so a surface can show
    the verdict beside the two counts that produced it and nothing is replaced in silence.
    """
    covered = {str(d or "").strip()[:10] for d in (covered_days or ())}
    bills = {str(k or "").strip() for k in (billable or ()) if str(k or "").strip()}
    out, adjusted, withheld, added = [], 0, 0, 0
    for row in rows or ():
        r = dict(row or {})
        v = payable_count(raw,
                          till_count=r.get(till_field),
                          billed_count=r.get(billed_field),
                          invoice_landed=str(r.get(day_field) or "")[:10] in covered,
                          carrier_bills=bool(bills) and str(r.get(metric_field) or "") in bills)
        r.update({"payable_count": v["count"], "payable_reason": v["reason"],
                  "payable_adjustment": v["adjustment"], "payable_note": v["note"]})
        if v["adjustment"]:
            adjusted += 1
            if v["adjustment"] < 0:
                withheld += -v["adjustment"]
            else:
                added += v["adjustment"]
        out.append(r)
    summary = {
        "shipment_authority": resolve(raw),
        "rows_adjusted": adjusted,
        "shipments_withheld": withheld,
        "shipments_added": added,
        "days_a_bill_covers": len(covered),
        "payable_count": sum(r["payable_count"] for r in out),
        "shipment_authority_note": authority_sentence(raw, rows_adjusted=adjusted,
                                                      shipments_withheld=withheld),
    }
    return out, summary


def rule_on_day(declared_map, per_employee, raw, *, billed_counts, invoice_landed, billable):
    """Rule on ONE store-day's declared counts — the store's figure and each rep's — and say what it
    cost. PURE.

    **IT RULES ON THE COUNT AND NOT ON THE MONEY, deliberately.** The carrier's statement says how
    many packages it carried; it says nothing about what the store charged the customer for them. So
    `units` move and `amount` does not, which means a per-unit payout follows the bill (it measures
    units) and a percent-of-revenue payout follows the store's own takings (it measures amount). A
    reader who expected the money to move should read that as the design, not an omission.

    `billed_counts` is `{metric_key: count}` for THIS day, folded from the statement through
    `shipment_recon.billed_side` — never a second reading of the statement. `billable` is
    `shipment_recon.billable_metrics`; a metric outside it is untouched, and an EMPTY `billable` means
    the tenant has declared nothing on the statement's source, which is read as "unknown" and
    therefore touches nothing.

    EVERY KEY OF THE TRAIL IS PREFIXED `shipment_authority_`, because the caller merges it into a
    payout response that already carries a `metrics` key of its own — an unprefixed trail would
    silently replace the tenant's metric catalog with this function's working notes.

    Returns `(declared_map, per_employee, trail)`, all new objects — the caller's own are not
    mutated, so the figures a surface shows as declared stay the declared ones.
    """
    dec = {k: dict(v or {}) for k, v in (declared_map or {}).items()}
    emp = {who: {k: dict(v or {}) for k, v in (slots or {}).items()}
           for who, slots in (per_employee or {}).items()}
    trail = {"shipment_authority": resolve(raw), "shipment_authority_metrics": [],
             "shipment_authority_rows_adjusted": 0, "shipment_authority_withheld": 0, "shipment_authority_added": 0}
    if not invoice_wins(raw) or not billable:
        trail["shipment_authority_note"] = authority_sentence(raw)
        return dec, emp, trail

    for key in sorted(dec):
        if key not in billable:
            continue
        till = _whole((dec.get(key) or {}).get("units"))
        v = payable_count(raw, till_count=till,
                          billed_count=(billed_counts or {}).get(key),
                          invoice_landed=invoice_landed, carrier_bills=True)
        step = dict(v)
        step["metric_key"] = key
        trail["shipment_authority_metrics"].append(step)
        if not v["adjustment"]:
            continue
        trail["shipment_authority_rows_adjusted"] += 1
        if v["adjustment"] < 0:
            trail["shipment_authority_withheld"] += -v["adjustment"]
        else:
            trail["shipment_authority_added"] += v["adjustment"]
        dec[key]["units"] = v["count"]
        # The bill names no employee, so WHOSE shipments moved has no evidence behind it: each rep
        # keeps their proportional share of what they themselves rang. A rep the till never named
        # gains nothing, which is why this spreads over `emp` and never over a roster.
        share = apportion(v["count"], {who: _whole((slots.get(key) or {}).get("units"))
                                       for who, slots in emp.items() if key in slots})
        for who, units in share.items():
            emp[who][key]["units"] = units
    trail["shipment_authority_note"] = authority_sentence(
        raw, rows_adjusted=trail["shipment_authority_rows_adjusted"],
        shipments_withheld=trail["shipment_authority_withheld"])
    return dec, emp, trail
