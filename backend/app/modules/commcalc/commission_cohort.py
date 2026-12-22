"""WHICH ACTIVATION MONTH EARNED THIS TRAILING PAYMENT — the ONE cohort fold, per store.

OWNER ASK 2026-12-22, verbatim: *"i need to see in teh m2-m6 columns the amount of money paid for the
activations done in the previous months, for a given store, the actiuvaiton done in january are m1
and the commisison recd for the same nunmber in feb is m2 and so forth so if the foirst month the mrc
is 50 we got paid \\$25 and the second month we got paid \\$37.5, so if we did 100 activaiton in
januray on \\$50 plans then comm for jan should be 2500 and feb should be 3750 now in march the comm i
sshoukd receive should be m1 for feb and m2 for feb and m3 for jan and so forth for the following
months"*.

WHAT WAS WRONG, STATED AS A CLASS. The Commission Received report's M1..M6 columns are summed over
the whole window, so one column reads like one month's pay when it is as many cohorts' pay as the
window has months. Nothing on the report said which activation month a trailing dollar belonged to,
and a reader has no way to tell a store whose cohort is shrinking from one whose carrier is
short-paying — the two look identical in a window total. The missing fact is not a number, it is a
KEY: every rung already knows its own cohort, because a rung IS a distance in months from an
activation.

WHAT THIS MODULE IS, AND IS NOT. It is PURE and it computes NO money. It RE-PARTITIONS the per-store,
per-rung cells the Commission Received report has already produced (`commission_leg_store_trend.pivot`
rows, the same pivot the leg trend uses) onto the activation month that earned each one, and places a
DECLARED expectation beside each cell. Every received figure here is a figure that report already
shows; Σ(cohort cells) == Σ(the rung cells they were folded from), asserted by the lock.

NOTHING ABOUT A RUNG, A RATE OR A MONTH IS DECIDED HERE:
  • WHICH ACTIVATION MONTH a rung belongs to is `commission_legs.cohort_period_of` — the third
    direction of one measured convention whose other two directions already lived there. Deriving
    `payment month - (n-1)` in this file would be the second copy the house rules forbid.
  • WHICH RUNGS EXIST is the data's own ladder (`commission_legs.months_present` / `ladder_key`).
    There is no month COUNT in this file and no `range(1, 7)`.
  • WHAT A RUNG IS WORTH is the TENANT'S declared contract, injected as `expected_for`. The rate, the
    first and last rung, and the share of list price the statement column holds are read by the
    caller from `commcalc.carrier_expected_comp` and priced by `payables.projected_receipts`
    (`list_mrc` / `rung_amount`) — the one home for both. No rate, no gross-up and no ladder length is
    spelled here, and a tenant that has declared nothing gets a SENTENCE, never a figure.

THE TWO LIMITS THAT TRAVEL WITH EVERY ANSWER, in words, because smoothing them over would make a
confident-looking cohort grid out of data that cannot support one:

  1. **A COHORT OLDER THAN THE ACTIVATION STATEMENT CANNOT BE COMPLETED.** The received side reaches
     back as far as the payment feed goes; the EXPECTED side can only reach as far back as the feed
     that records activations. A cohort whose activation month is before the statement's first month
     has payments with no activation record to sit against, so its expectation is UNKNOWN and not
     zero. The statement's own FIRST month is flagged as well, because the first month of any feed is
     the month most likely to be part-loaded — measured live on the MA-fed tenant, its earliest
     activation month holds roughly a quarter of a normal month's rows, which would make a complete
     cohort read as a 4x over-payment.
  2. **A PAYMENT ROW CANNOT BE MATCHED TO AN ACTIVATION ROW.** This fold is per (store, month, rung)
     and never per line, because the two feeds carry DISJOINT order-number spaces — measured, 0 of
     22,563 trailing payment rows match any activation order (index §4a.2). So a cell says what the
     cohort was paid in total, and "the carrier short-paid these lines" and "these lines stopped
     paying their bill" cannot be told apart from it. `LINE_MATCH_NOTE` says so on every answer.

A cell whose rung states no month at all keeps the ladder's own unlabelled key and is reported as its
own row: it belongs to NO cohort and is never guessed onto one.
"""
from app.modules.commcalc import commission_legs as _legs

#: The rung key for money whose label names no month — the ladder's own, never a third spelling.
UNLABELLED_KEY = _legs.LADDER_UNKNOWN

#: Why a cell's expectation is unknown. One vocabulary, so the grid, the export and the lock cannot
#: each word the same absence differently. An absence is always SAID; it is never a 0.00.
WHY_NO_SCHEDULE = "no_schedule_declared"
WHY_BEFORE_FEED = "before_the_activation_statement"
WHY_NO_COHORT = "no_activation_record_for_that_month"
WHY_NO_STATEMENT = "no_activation_statement_at_all"
WHY_NO_MONTH = "the_rung_names_no_month"
WHY_UNPRICED = "the_cohort_has_no_priced_plan"

WHY_TEXT = {
    WHY_NO_SCHEDULE: (
        "This company has declared no commission schedule for this rung, so there is nothing to "
        "expect against. The rate, the first and last month paid and the share of list price the "
        "statement states are this company's own contract — declare them on Carrier Expected Comp "
        "and this column fills in. Nothing is assumed from another company's contract."),
    WHY_BEFORE_FEED: (
        "This cohort activated before the earliest month the activation statement carries, so the "
        "activations that earned this payment are not in the data at all. The payment is real and is "
        "shown; what it SHOULD have been cannot be known until that month's statement is loaded."),
    WHY_NO_COHORT: (
        "The activation statement carries no rows for this store in that month, so there is no "
        "cohort to measure this payment against. That is a loading gap or a store that genuinely "
        "activated nothing — the report will not guess which."),
    WHY_NO_MONTH: (
        "This payment's own label names no month of life, so it belongs to no activation cohort. It "
        "is shown on its own row rather than being placed on a cohort it may not belong to."),
    WHY_NO_STATEMENT: (
        "This company has no activation statement loaded at all, so there is no cohort anywhere to "
        "measure these payments against. Every payment shown is real; none of them has an expected "
        "figure, and that is a loading gap rather than a shortfall. Said once, here, rather than "
        "repeated on every cell."),
    WHY_UNPRICED: (
        "The statement carries no monthly plan price for that cohort's lines, so a percentage rate "
        "has nothing to apply to. A rate over an unpriced line is reported as unknown and never as "
        "0.00, which would read as 'the carrier owes nothing'."),
}

FEED_EDGE_NOTE = (
    "The earliest month the activation statement carries is usually part-loaded — a cohort sitting "
    "on it can read as a large over-payment simply because most of its activations are missing. "
    "Those cells are marked rather than quietly compared.")

LINE_MATCH_NOTE = (
    "A cohort here is a store and a month, never a list of lines. The payment feed and the "
    "activation statement carry different order numbers for the same subscriber, so no payment can "
    "be tied to the line that earned it. That is why a shortfall below cannot say whether the "
    "carrier underpaid or whether those subscribers stopped paying their bills.")

BASIS = (
    "Every trailing payment, tied back to the month its subscribers activated. A rung is a distance "
    "in months from an activation: rung 1 arrives in the activation month itself, rung 2 the month "
    "after, and so on — so November's M4 is money for the lines that activated in August. RECEIVED "
    "is this report's own money, re-partitioned and not re-derived. EXPECTED is what this company's "
    "declared contract entitles it to for that cohort, and is blank — never 0.00 — wherever nothing "
    "is declared or the cohort's activations are not in the data. Each expected figure also says how "
    "much of itself the carrier is OBLIGED to pay and how much it may withdraw on notice, because "
    "those are two different claims about money and only one of them is safe to count on.")

# ── HOW MUCH OF AN EXPECTED FIGURE IS A PROMISE (§COMMCALC-141, read here per §COMMCALC-142) ──────
#
# WHAT WAS WRONG, AS A CLASS. This report showed ONE "expected" figure. About half of the trailing
# ladder on the tenant that has one is special incentive funding the carrier may withdraw on five
# days' written notice, not commission the agreement obliges it to pay — measured read-only
# 1 Nov - 18 Dec 2026, $65,743.68 contractual against $70,955.74 withdrawable. A single figure
# reports the discretionary half as owed, which is a stronger claim than the contract supports, and
# a reader has no way to see which half is which.
#
# THE SPLIT IS NOT DERIVED HERE AND MUST NOT BE. It arrives from the SAME walk that produced the
# total (`carrier_expected_comp.rung_expectation_detail`), because a surface that re-walked the
# ladders to classify the money could disagree with the figure it is classifying. This module folds
# what it is handed and words it; it classifies nothing.
#
#: The three parts of an expected figure, in the one vocabulary the forward projection already uses
#: (`payables.projected_receipts` / `carrier_expected_comp`): owed under the agreement, withdrawable
#: on notice, and — a THIRD state, never a default — nobody has said which (§STOREOPS-22).
PART_CONTRACTUAL = "contractual"
PART_WITHDRAWABLE = "withdrawable"
PART_UNSTATED = "unstated"
PARTS = (PART_CONTRACTUAL, PART_WITHDRAWABLE, PART_UNSTATED)

#: What a window total of each part is called on the payload. The same words the Cash Calendar's
#: forward split uses, so the forward and the backward surface cannot name one fact two ways.
PART_TOTALS = {PART_CONTRACTUAL: "contractual_total", PART_WITHDRAWABLE: "withdrawable_total",
               PART_UNSTATED: "unstated_total"}


def _f(v):
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


#: The month NAMES, inverted from the one vocabulary the leg split itself parses with. A literal list
#: here would be a second spelling of the calendar, and the count of months in a year would be a
#: magic number in a module whose whole job is that no month count is ever written down.
_MONTH_NAMES = {i: n.title() for n, i in _legs._MONTHS.items()}


def _ym_label(ym):
    """'2026-08' -> 'August 2026'. The spelling every other month column on this report uses,
    produced from `commission_legs`' own parse and its own month vocabulary."""
    parsed = _legs._period_ym(ym)
    if not parsed:
        return "" if not ym else str(ym)
    return "%s %d" % (_MONTH_NAMES.get(parsed[1], parsed[1]), parsed[0])


def month_key(period):
    """'November 2026' | '2026-11' -> '2026-11', through the one parse every leg surface uses."""
    ym = _legs._period_ym(period)
    return None if not ym else "%04d-%02d" % (ym[0], ym[1])


def cells(labels, store_rows, *, partials=()):
    """PURE: the cohort GRAIN — one cell per (store, activation month, rung).

    `store_rows` are `commission_leg_store_trend.pivot`'s rows, whose `months[label]['ladder']` is
    already {rung key: $} per store per payment month. This walks them and names the activation month
    each rung belongs to; it adds no money and reads no feed.

    A rung with no month keeps `UNLABELLED_KEY` and `activation_month` None — its own row, on no
    cohort. A payment month the caller marked partial is carried with `partial` set, because a
    half-collected month under-states a cohort and must not be read as a shortfall.
    """
    partial = {str(p) for p in (partials or ())}
    out = {}
    for row in store_rows or []:
        skey = str(row.get("store_key") or "")
        ident = {"store_key": skey, "store": row.get("store") or "",
                 "store_code": row.get("store_code") or "", "market": row.get("market") or "",
                 "unattributed": bool(row.get("unattributed"))}
        for label, cell in (row.get("months") or {}).items():
            for rung, amount in ((cell or {}).get("ladder") or {}).items():
                key = _legs.ladder_key(rung)
                am = (None if key == UNLABELLED_KEY
                      else _legs.cohort_period_of(label, key))
                k = (skey, am, key)
                e = out.get(k)
                if e is None:
                    e = out[k] = dict(ident, activation_month=am,
                                      activation_month_label=_ym_label(am),
                                      rung=key, rung_label=_legs.ladder_label(key),
                                      payment_period=label, received=0.0,
                                      partial=str(label) in partial)
                e["received"] = round(e["received"] + _f(amount), 2)
    return sorted(out.values(),
                  key=lambda c: (c["unattributed"], c["store"].lower(),
                                 c["activation_month"] or "", _legs.ladder_sort_key(c["rung"])))


def _expectation(answer):
    """PURE: read ONE expectation answer into (total, why, parts) — never classifying anything.

    The answer is `carrier_expected_comp.rung_expectation_detail`'s: the total AND how much of it is
    owed under the agreement, withdrawable on notice, or of a promise nobody has stated — all from
    the SAME walk that priced it. This module re-walks nothing, because a second walk can disagree
    with the figure it is classifying.

    A caller that answers only `(amount, why)` has stated NO promise, so its money is UNSTATED. It is
    never quietly counted as owed: silence is not a declaration (§STOREOPS-22, directive 2026-10-30).
    """
    if isinstance(answer, dict):
        return (answer.get("total"), answer.get("why"),
                {p: round(_f(answer.get(p)), 2) for p in PARTS})
    total, why = answer
    return total, why, {PART_CONTRACTUAL: 0.0, PART_WITHDRAWABLE: 0.0,
                        PART_UNSTATED: round(_f(total), 2)}


def price(cell, cohort, *, expected_for=None, first_activation_month=None):
    """PURE: put the DECLARED expectation beside one cell, or say why there is none.

    `cohort` is {lines, list_mrc, priced_lines} for that store's activation month, or None when the
    statement carries no such month. `expected_for(rung, list_mrc, lines)` is the caller's injection
    of the tenant's own declared ladder — this module never holds a rate. Its answer carries the
    PROMISE SPLIT as well as the total, and the three parts always sum to the total.

    The order of the refusals is the order a reader needs them in: a rung with no month belongs to no
    cohort at all; a cohort before the statement's first month has no activations to measure; a month
    the statement does not carry for this store has none either; and only then does the declaration
    get asked. Each refusal is NAMED (`why`), never rendered as 0.00.
    """
    cell = dict(cell)
    cell["expected"] = None
    cell["realisation"] = None
    cell["why"] = None
    # NONE IS NOT ZERO ANYWHERE ON THIS REPORT. A cell with no expected figure has no owed part and
    # no withdrawable part either — printing 0.00 against each would be a statement about a contract
    # nobody has made.
    for _p in PARTS:
        cell[_p] = None
    cell["kinds"] = []
    cell["cohort_lines"] = None if cohort is None else int(cohort.get("lines") or 0)
    cell["cohort_list_mrc"] = None if cohort is None else round(_f(cohort.get("list_mrc")), 2)
    am = cell.get("activation_month")
    if am is None:
        cell["why"] = WHY_NO_MONTH
        return cell
    if first_activation_month and am < str(first_activation_month):
        cell["why"] = WHY_BEFORE_FEED
        return cell
    if cohort is None or not int(cohort.get("lines") or 0):
        # ONE SENTENCE FOR AN ABSENT FEED, a per-month one for an absent MONTH. A company whose
        # statement has never been loaded would otherwise collect one "this month is missing" per
        # cell — a thousand of them on the house org, measured — which buries the one fact that
        # matters: the statement itself is not there.
        cell["why"] = WHY_NO_COHORT if first_activation_month else WHY_NO_STATEMENT
        return cell
    amount, why, parts = ((None, WHY_NO_SCHEDULE, None) if expected_for is None
                          else _expectation(expected_for(cell["rung"], cohort.get("list_mrc"),
                                                         cohort.get("lines"))))
    if amount is None:
        cell["why"] = why or WHY_NO_SCHEDULE
        return cell
    cell["expected"] = round(_f(amount), 2)
    for p in PARTS:
        cell[p] = parts[p]
    # WHICH PROMISES THIS FIGURE RESTS ON, in the words a reader is shown rather than the carrier's.
    # It is the parts that carry money, so a cell cannot claim a promise its own figures do not.
    cell["kinds"] = [p for p in PARTS if parts[p]]
    # THE ONE TRUTHINESS TEST IN THIS MODULE, and it guards the DIVISION alone. A rung declared at 0%
    # answers 0.00 and stays comparable; `is None` is what tells a declared nothing from an
    # undeclared one everywhere else (§COMMCALC-141).
    if cell["expected"]:
        cell["realisation"] = round(_f(cell["received"]) / cell["expected"] * 100, 1)
    return cell


def withdrawable_note(notice_days=None):
    """PURE: the sentence that travels with withdrawable money, with the notice period NAMED.

    The words a reader is owed are plain ones — "can be withdrawn on 5 days' written notice", not the
    carrier's three letters. The SENTENCE is the forward projection's own (one home for the house's
    wording of this fact, `payables.projected_receipts.WITHDRAWABLE_NOTE`); the NUMBER OF DAYS is the
    tenant's declaration and is never assumed here. When no notice period is declared, that is said
    rather than guessed — a withdrawal with no stated warning is worse news, not better.
    """
    # The wording's home, imported where it is used exactly as `carrier_expected_comp` imports the
    # projection: the two modules' import-time graphs must stay acyclic.
    from app.modules.payables import projected_receipts as _proj
    try:
        days = int(notice_days)
    except (TypeError, ValueError):
        days = None
    if days is None:
        return (_proj.WITHDRAWABLE_NOTE + " How much notice the carrier must give is not declared "
                "for this company, so this report cannot say how much warning to expect — declare "
                "it with the rate on Carrier Expected Comp.")
    return (_proj.WITHDRAWABLE_NOTE + " On this company's own declaration it can be withdrawn on "
            "%d %s written notice." % (days, "day's" if days == 1 else "days'"))


def unstated_promise_note():
    """PURE: the sentence for money whose promise nobody has stated — the forward projection's own
    wording, dereferenced rather than re-spelled, so the two surfaces cannot describe one silence
    two ways."""
    from app.modules.payables import projected_receipts as _proj
    return _proj.UNSTATED_KIND_NOTE


def fold(labels, store_rows, *, cohorts=None, expected_for=None, first_activation_month=None,
         partials=(), withdrawable_notice_days=None):
    """PURE: the whole cohort view — the grain, and the two shapes a reader asks for, from ONE fold.

    Returns {cells, cohort_rows, payment_rows, rungs, activation_months, totals, limits}.

      • `cells`        — the grain: (store, activation month, rung).
      • `cohort_rows`  — store x ACTIVATION MONTH, the rungs across: "what has the August cohort paid
                         us so far, and what was it meant to".
      • `payment_rows` — store x PAYMENT MONTH, the rungs across, each naming the cohort it came
                         from: the owner's own reading — *"in the m2-m6 columns the amount of money
                         paid for the activations done in the previous months"*.

    Both row sets are folded from `cells` and never computed a second time from the inputs, so the
    two shapes cannot disagree with each other or with the report they came from (§CORE-17.3h).
    """
    labels = list(labels or [])
    cohorts = dict(cohorts or {})
    raw = cells(labels, store_rows, partials=partials)
    priced = [price(c, cohorts.get((c["store_key"], c["activation_month"])),
                    expected_for=expected_for,
                    first_activation_month=first_activation_month)
              for c in raw]
    # THE RUNG COLUMNS COME FROM THE DATA (the one home), and a rung is a column when EITHER side
    # of it carries something: a cohort that was owed a rung and paid nothing is the finding this
    # report exists for, and a received-only column list would hide exactly that row.
    rungs = _legs.months_present(
        {c["rung"]: c["received"] for c in priced},
        {c["rung"]: (1.0 if c["expected"] is not None else 0.0) for c in priced})
    cohort_rows = _rows(priced, "activation_month", "payment_period", rungs, labels)
    payment_rows = _rows(priced, "payment_period", "activation_month", rungs, labels)
    # THE HEADLINE REALISATION COMPARES LIKE WITH LIKE, and that is not a nicety. Most cells here
    # have no expected figure at all (measured live: 386 of 575 on the MA-fed tenant — rungs outside
    # the declared ladder, cohorts older than the statement, months the statement does not carry), so
    # dividing ALL the received money by the expected figure of SOME of it reads as a large
    # over-payment when it is really a comparison of two different populations. The ratio is
    # therefore taken over the cells that have BOTH sides, and the rest is reported as its own
    # figure so nothing disappears.
    comparable = [c for c in priced if c["expected"] is not None]
    totals = {"received": round(sum(_f(c["received"]) for c in priced), 2),
              "expected": (round(sum(_f(c["expected"]) for c in comparable), 2)
                           if comparable else None),
              "received_compared": round(sum(_f(c["received"]) for c in comparable), 2),
              "received_without_expected": round(
                  sum(_f(c["received"]) for c in priced if c["expected"] is None), 2),
              "cells": len(priced),
              "cells_compared": len(comparable),
              "cells_without_expected": len(priced) - len(comparable)}
    totals["realisation"] = (round(totals["received_compared"] / totals["expected"] * 100, 1)
                             if totals["expected"] else None)
    # HOW MUCH OF THE EXPECTED FIGURE IS OWED AND HOW MUCH MAY BE WITHDRAWN. Folded from the cells'
    # own parts, which came from the walk that priced them — so the split and the total it splits
    # cannot disagree. Blank, not zero, wherever the expected figure itself is blank.
    for part, field in PART_TOTALS.items():
        totals[field] = (round(sum(_f(c[part]) for c in comparable), 2) if comparable else None)
    totals["withdrawable_share"] = (
        round(_f(totals[PART_TOTALS[PART_WITHDRAWABLE]]) / totals["expected"] * 100, 1)
        if totals["expected"] else None)
    return {"cells": priced, "cohort_rows": cohort_rows, "payment_rows": payment_rows,
            "rungs": rungs, "rung_labels": {k: _legs.ladder_label(k) for k in rungs},
            "activation_months": sorted({c["activation_month"] for c in priced
                                         if c["activation_month"]}),
            "totals": totals,
            "limits": limits(priced, first_activation_month=first_activation_month),
            # THE SENTENCES ARE CLAIMED ONLY WHERE THERE IS MONEY TO EXPLAIN. A notice nobody needs
            # trains a reader to ignore the ones that matter.
            "withdrawable_note": (withdrawable_note(withdrawable_notice_days)
                                  if _f(totals[PART_TOTALS[PART_WITHDRAWABLE]]) else None),
            "withdrawable_notice_days": (int(withdrawable_notice_days)
                                         if str(withdrawable_notice_days or "").isdigit() else None),
            "unstated_kind_note": (unstated_promise_note()
                                   if _f(totals[PART_TOTALS[PART_UNSTATED]]) else None),
            "basis": BASIS, "line_match_note": LINE_MATCH_NOTE, "why_text": WHY_TEXT}


def _rows(priced, major, other, rungs, labels):
    """PURE: fold the grain into store x `major` rows with one cell per rung, each cell naming its
    `other` month. One helper for both shapes, so a column cannot mean one thing on one grid and
    something else on the sibling."""
    grp = {}
    for c in priced:
        key = (c["store_key"], c.get(major) or "")
        g = grp.get(key)
        if g is None:
            g = grp[key] = {"store_key": c["store_key"], "store": c["store"],
                            "store_code": c["store_code"], "market": c["market"],
                            "unattributed": c["unattributed"],
                            major: c.get(major), "rungs": {},
                            "received": 0.0, "received_compared": 0.0, "expected": None,
                            # THE PROMISE SPLIT TRAVELS ONTO THE ROW TOO, blank until a cell on it
                            # carries an expected figure — a row cannot claim 0.00 owed either.
                            **{p: None for p in PARTS}}
            if major == "activation_month":
                g["activation_month_label"] = c.get("activation_month_label")
        cell = {"received": c["received"], "expected": c["expected"],
                "realisation": c["realisation"], "why": c["why"], other: c.get(other),
                "partial": c.get("partial"), "cohort_lines": c.get("cohort_lines"),
                "kinds": list(c.get("kinds") or []),
                **{p: c.get(p) for p in PARTS}}
        prev = g["rungs"].get(c["rung"])
        if prev is None:
            g["rungs"][c["rung"]] = cell
        else:
            prev["received"] = round(prev["received"] + cell["received"], 2)
            if cell["expected"] is not None:
                prev["expected"] = round(_f(prev["expected"]) + cell["expected"], 2)
                for p in PARTS:
                    prev[p] = round(_f(prev[p]) + _f(cell[p]), 2)
                prev["kinds"] = sorted(set(prev["kinds"]) | set(cell["kinds"]),
                                       key=PARTS.index)
            prev["realisation"] = (round(prev["received"] / prev["expected"] * 100, 1)
                                   if prev["expected"] else None)
        g["received"] = round(g["received"] + c["received"], 2)
        if c["expected"] is not None:
            g["expected"] = round(_f(g["expected"]) + c["expected"], 2)
            g["received_compared"] = round(g["received_compared"] + c["received"], 2)
            for p in PARTS:
                g[p] = round(_f(g[p]) + _f(c[p]), 2)
    rows = list(grp.values())
    for g in rows:
        # LIKE WITH LIKE on the row too — see the note in `fold`. A row mixing a priced rung with an
        # unpriced one must not divide the whole row's money by the priced part's expectation.
        g["realisation"] = (round(g["received_compared"] / g["expected"] * 100, 1)
                            if g["expected"] else None)
    rows.sort(key=lambda r: (r["unattributed"], r["store"].lower(), str(r.get(major) or "")))
    return rows


def limits(priced, *, first_activation_month=None):
    """PURE: the two limits, as WORDS and as the cells they actually touch.

    A limit stated in the abstract is decoration; a limit that names the cells it affects is part of
    the answer. So each entry carries its sentence AND the count of cells it applies to, and the
    whole block is empty when no cell is affected."""
    out = []
    before = [c for c in priced if c.get("why") == WHY_BEFORE_FEED]
    if before:
        out.append({"limit": WHY_BEFORE_FEED, "note": WHY_TEXT[WHY_BEFORE_FEED],
                    "cells": len(before),
                    "received": round(sum(_f(c["received"]) for c in before), 2),
                    "months": sorted({c["activation_month"] for c in before if c["activation_month"]}),
                    "first_activation_month": str(first_activation_month or "") or None})
    edge = [c for c in priced
            if first_activation_month and c.get("activation_month") == str(first_activation_month)]
    if edge:
        out.append({"limit": "activation_statement_first_month", "note": FEED_EDGE_NOTE,
                    "cells": len(edge),
                    "received": round(sum(_f(c["received"]) for c in edge), 2),
                    "months": [str(first_activation_month)]})
    absent = [c for c in priced if c.get("why") == WHY_NO_STATEMENT]
    if absent:
        out.append({"limit": WHY_NO_STATEMENT, "note": WHY_TEXT[WHY_NO_STATEMENT],
                    "cells": len(absent),
                    "received": round(sum(_f(c["received"]) for c in absent), 2),
                    "months": []})
    missing = [c for c in priced if c.get("why") == WHY_NO_COHORT]
    if missing:
        out.append({"limit": WHY_NO_COHORT, "note": WHY_TEXT[WHY_NO_COHORT],
                    "cells": len(missing),
                    "received": round(sum(_f(c["received"]) for c in missing), 2),
                    "months": sorted({c["activation_month"] for c in missing if c["activation_month"]})})
    unlabelled = [c for c in priced if c.get("why") == WHY_NO_MONTH]
    if unlabelled:
        out.append({"limit": WHY_NO_MONTH, "note": WHY_TEXT[WHY_NO_MONTH],
                    "cells": len(unlabelled),
                    "received": round(sum(_f(c["received"]) for c in unlabelled), 2),
                    "months": []})
    return out
