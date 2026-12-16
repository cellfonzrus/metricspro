"""COMMISSION DISCREPANCY — A BILL PAYMENT THE STORE REMITTED THAT THE SETTLEMENT REPORT NEVER CARRIED.

OWNER ASK 2026-12-15, verbatim, and his answer of 2026-12-16:

    "for commission not received but store made the payment"

    asked which payment he meant, he chose: "The store paid the carrier"

So: a bill payment taken at the counter and passed on to the carrier, on which nothing ever came
back. The reading he REJECTED — "we sold and bought the device" — is `sales_recon` → `sales_leak`,
which already exists and already holds its findings; nothing here duplicates it.

★ A BILL PAYMENT EARNS NO ACTIVATION COMMISSION. Stated first because it is the fact that decides
what this module is. Nobody is paid an activation commission for taking a customer's phone bill over
the counter. What the dealer is owed on a remittance rides the carrier's own SETTLEMENT report — and
a remittance that report never carried has had nothing paid on it at all, commission included,
because the settlement record is the only place the payment exists on the carrier's side. So the
question is a REMITTANCE-VS-SETTLEMENT reconciliation, not an activation-commission one.

THE DUPLICATE CHECK, AND WHAT THIS MODULE THEREFORE IS (CLAUDE.md build gate)
────────────────────────────────────────────────────────────────────────────
That reconciliation ALREADY EXISTS: the mig-`944` three-way bill-payment recon
(`metric_recon.reconcile_billpay_three_way_days`, on `GET /closing/cash-recon-management` and
`/metric-recon`), whose Leg B is the point-of-sale bill-payment lines under each org's own declared
vocabulary and whose Leg C is the settlement feed that org resolved. **This module derives NOTHING.
It reads that recon's own rows** and turns the Leg-B-vs-Leg-C verdict into a finding a manager
reviews. There is one derivation of "what did the counter remit and what did the carrier settle", it
is the one that was already there, and the only thing this change added to it was the honest-gap
treatment of Leg A its two sibling legs already had (so a caller asking only the B-vs-C question runs
the same function instead of writing a second one). A private re-read of either feed here would be
the sibling derivation the index rules forbid, and the lock below fails the build if one appears.

WHY THIS IS NOT A ROW IN `residual_gap._VERDICT_RULES` — THE GRAIN, DECIDED ON THE EVIDENCE
──────────────────────────────────────────────────────────────────────────────────────────
`residual_gap` (§COMMCALC-131) states that its third verdict "is one more row here plus one more
registry entry", and that invitation was taken seriously and declined, for one reason: its rules are
predicates over a PER-LINE evidence record, and a remittance has no line. The recon that answers this
question is keyed on (store, day); a bill payment carries no phone number, no device and no
subscriber, and the finding is honest only at the STORE-PERIOD grain. Forcing it into `_VERDICT_RULES`
would have required inventing a per-line evidence record the feeds do not produce — a grain that is
not there, which is worse than a module beside it. What the two genuinely share is "can this
company's records answer this check at all, and the sentence that says so when they cannot"; that was
factored into `flag_answerability` and BOTH dereference it, so the shared part is shared and only the
part that differs is separate.

EVERY TENANT, AGAINST ITS OWN DECLARATIONS (OWNER DIRECTIVE 2026-10-30)
──────────────────────────────────────────────────────────────────────
Two declarations are REQUIRED and neither has a house default, because both are a company's own
words about its own business:

  · WHICH POINT-OF-SALE LINES ARE BILL PAYMENTS — the org's `exec_metric_config` row for the
    `bill_payment` bucket, the predicate every bill-pay surface already rides. A company may also
    declare the bucket `applicable: false` (mig 963), which means this reading does not apply to it at
    all — a different sentence from "nothing found".
  · WHICH REPORT SETTLES THEM — the feed that org resolved through
    `data_lineage_registry.billpay_processor_feed`.

`shape` is therefore a REQUIRED keyword of `assess` with NO default. A caller that has not asked the
org must not be able to answer; nothing declared means nothing identified, and `unanswerable_note`
gives the surface the sentence to print instead of a zero. Measured live 2026-12-16 across the four
live companies: two declare the bucket and a settlement feed, one declares the bucket NOT APPLICABLE,
and one declares nothing at all — so all four shapes below are reachable, and three of the four
companies would be lied to by a zero.

RULE TWO — CONFIG, NEVER CODE. No carrier, tenant, product or store name appears in this file. The
thresholds are the house defaults in `flag_registry.DEFAULT_PARAMS`, overridden per org by a
`commcalc.watchdog_rule` row (mig 1056) through `flag_registry.rule_params` — the mechanism this
platform already has, so NO NEW TABLE AND NO MIGRATION ships with this.

EVIDENCE-FIRST (CLAUDE.md reconciliation rule). A finding names the days it is made from, both sides
of the comparison, and the fact that the settlement report is the side with nothing on it. A
store-day either side cannot answer for is EXCLUDED and COUNTED, never compared against an absent
feed and never silently dropped: an absent settlement feed is a data gap, and calling a data gap a
settlement gap is the defect `sales_basis_not_loaded` exists to keep out of the money queue.

💰 MOVES NO MONEY. This produces visibility records. It writes no amount basis, rate, tier, plan,
schedule or paid/earned column, and no payout path reads anything it produces. The `amount` on a
finding is the measured difference between the two reports, carried as a TRIAGE SIZE so a reviewer
knows which store to open first — pricing a claim is `carrier_claim_value` / `carrier_expected_comp`'s
job (§COMMCALC-22) and this module never does it.

PURE, stdlib only (plus the sibling pure `flag_answerability`). No DB, no clock, no framework import.
The sweep that feeds it is `watchdog_router._run_for_org`; the proof and the lock are
`backend/harness_billpay_settlement_gap.py`.

Registered in docs/SYSTEM_DATA_FLOW_INDEX.md §COMMCALC-134.
"""
from __future__ import annotations

from app.modules.commcalc import flag_answerability as _answerability

#: The `source` this writer owns on `commcalc.flags`. `flag_persist.sync` scopes its retire step to
#: this value, so a run of this detector can never retire another module's finding.
SOURCE = "billpay_settlement_gap"

#: The stored `flag_type`. `flag_persist._material` puts it inside the identity hash, so this
#: spelling is permanent; the words a manager reads are `flag_registry.label_of`.
V_NOT_SETTLED = "BILLPAY_REMITTED_NOT_SETTLED"
VERDICTS = (V_NOT_SETTLED,)


# ── Can this company's declarations answer the question at all? ──────────────────────────────────
# A shape is a property of what the COMPANY DECLARED, never of which company it is. `declare` refuses
# an entry that cannot answer and cannot say why, which is what stops a silent zero shipping here.
DECLARED = "declared_bucket_and_feed"
NOT_APPLICABLE = "declared_not_applicable"
NO_BUCKET = "no_billpay_vocabulary"
NO_FEED = "no_settlement_feed"

DECLARATION_SHAPES: dict[str, dict] = _answerability.declare({
    DECLARED: {
        "answers": True,
        "label": "this company has declared which point-of-sale lines are bill payments and which "
                 "report settles them",
    },
    NOT_APPLICABLE: {
        "answers": False,
        "label": "this company has declared that it does not take bill payments",
        # Written for a manager to read — no table or column names (index §19.38).
        "reason": "this company has declared that bill payments are not part of its business, so "
                  "there is nothing to reconcile and no finding is raised. That is a declaration, "
                  "not an empty result.",
    },
    NO_BUCKET: {
        "answers": False,
        "label": "this company has not declared which of its sales lines are bill payments",
        "reason": "this company has not declared which of its point-of-sale lines are bill "
                  "payments, so the check cannot tell a remittance from any other sale and raises "
                  "nothing. It is not that nothing was found — the question has not been asked yet. "
                  "Declare the bill-payment lines, or mark bill payments as not applicable, and the "
                  "check runs.",
    },
    NO_FEED: {
        "answers": False,
        "label": "no settlement report has been loaded for this company",
        "reason": "no settlement report has been loaded for this company, so there is nothing to "
                  "measure the counter's remittances against. A missing report is a data gap, not a "
                  "settlement gap, and this check will not call it one. Load the report and the "
                  "check runs.",
    },
})


def declaration_shape(*, bucket_declared, applicable, settlement_feed) -> str:
    """PURE. Which shape this company's DECLARATIONS put it in. Every argument is REQUIRED.

    `bucket_declared`   did this org declare its own bill-payment vocabulary (its own
                        `exec_metric_config` row for the bucket)? A house preset standing in for it
                        is NOT a declaration — that is the one place the house-default pattern is
                        banned (owner directive 2026-10-30), because it would answer one company's
                        question with another company's words.
    `applicable`        the org's own `applicable` flag on that bucket. False ⇒ the reading does not
                        apply to this company at all. None is treated as "not stated", which with a
                        declared bucket means applicable (the mig-963 default).
    `settlement_feed`   the feed key this org resolved for its settlement report, or a falsey value
                        when it has none loaded.

    PRECEDENCE: a company that says the reading does not apply is answered FIRST, so it is never told
    it has no vocabulary for a thing it has told us it does not do.
    """
    if applicable is False:
        return NOT_APPLICABLE
    if not bucket_declared:
        return NO_BUCKET
    if not settlement_feed:
        return NO_FEED
    return DECLARED


def shape_answers(shape) -> bool:
    """PURE. DEREFERENCES `flag_answerability.answers` — unknown shape ⇒ False (allowlist posture)."""
    return _answerability.answers(DECLARATION_SHAPES, shape)


def unanswerable_note(shape) -> str:
    """PURE. DEREFERENCES `flag_answerability.note` — the sentence a surface prints instead of a
    zero, or '' when this company's declarations can answer."""
    return _answerability.note(DECLARATION_SHAPES, shape)


def _money(v) -> float:
    try:
        return round(float(v or 0), 2)
    except (TypeError, ValueError):
        return 0.0


def _n(v) -> int:
    try:
        return int(v or 0)
    except (TypeError, ValueError):
        return 0


#: The keys this module reads off a recon row. Named so the lock can prove it reads the recon's own
#: output and never a feed: there is no table name, no column name and no classifier in this file.
RECON_ROW_KEYS = ("store", "day", "sales", "processor", "delta_sales_processor")


def fold_by_store(recon_rows) -> dict:
    """PURE. (store → rollup) over the rows of `metric_recon.reconcile_billpay_three_way_days`.

    A store-day enters the comparison ONLY when BOTH sides answered for it: `sales is None` means the
    point-of-sale side produced nothing for the range, `processor is None` means the settlement
    report did. Either way there is no pair, so the day is counted under `unanswerable_days` and
    compared against nothing. Deltas are taken from the recon's own `delta_sales_processor` rather
    than recomputed, so the two can never disagree about the subtraction.
    """
    out: dict = {}
    for r in recon_rows or ():
        if not isinstance(r, dict):
            continue
        st = str(r.get("store") or "").strip() or "—"
        f = out.setdefault(st, {
            "store": st, "days": 0, "unanswerable_days": 0,
            "remitted": 0.0, "settled": 0.0, "unsettled": 0.0,
            "days_short": 0, "days_over": 0,
            "first_day": "", "last_day": "",
        })
        b, c = r.get("sales"), r.get("processor")
        if b is None or c is None:
            f["unanswerable_days"] += 1
            continue
        d = r.get("delta_sales_processor")
        if d is None:
            f["unanswerable_days"] += 1
            continue
        day = str(r.get("day") or "")[:10]
        f["days"] += 1
        f["remitted"] = round(f["remitted"] + _money(b), 2)
        f["settled"] = round(f["settled"] + _money(c), 2)
        f["unsettled"] = round(f["unsettled"] + _money(d), 2)
        if _money(d) > 0:
            f["days_short"] += 1
        elif _money(d) < 0:
            f["days_over"] += 1
        if day:
            f["first_day"] = day if not f["first_day"] else min(f["first_day"], day)
            f["last_day"] = day if not f["last_day"] else max(f["last_day"], day)
    return out


def _describe(f, period_label) -> str:
    """PURE. The sentence a manager reads: both sides, the days it is made from, and the fact that
    the settlement report is the side with nothing on it."""
    days = f["days"]
    span = ""
    if f["first_day"] and f["last_day"]:
        span = (" on " + f["first_day"]) if f["first_day"] == f["last_day"] \
            else (" between " + f["first_day"] + " and " + f["last_day"])
    return ("The counter took $%.2f of bill payments over %d day%s%s%s and passed them to the "
            "carrier. The settlement report this company declared carries $%.2f against the same "
            "days, leaving $%.2f the carrier has no record of settling — and nothing can have been "
            "paid on a payment the settlement report never carried. %d of those days %s short. "
            "A bill payment earns no activation commission, so this is a question about the "
            "settlement report and not about an activation."
            % (f["remitted"], days, "s" if days != 1 else "", span,
               (" in " + period_label) if period_label else "",
               f["settled"], f["unsettled"],
               f["days_short"], "are" if f["days_short"] != 1 else "is"))


def assess(recon_rows, *, shape, params=None, period="", period_month=None, period_year=None):
    """PURE. (findings, summary) from the rows of the bill-pay recon that already exists.

    `recon_rows`  rows as `metric_recon.reconcile_billpay_three_way_days` returns them. Nothing is
                  re-derived from a feed here and no feed is read.
    `shape`       REQUIRED, no default — which shape this company's DECLARATIONS put it in
                  (`declaration_shape`). A company whose declarations cannot answer raises NOTHING
                  and the summary carries the sentence that says why, in words.
    `params`      the thresholds in force — `flag_registry.rule_params(V_NOT_SETTLED, rows)`.

    A finding is a dict shaped for `flag_persist.sync`, at the STORE-PERIOD grain: it names no phone
    number, device or subscriber, because a remittance has none and inventing one would be a grain
    that is not there.
    """
    params = dict(params or {})
    min_amt = abs(_money(params.get("min_unsettled_amt")))
    min_days = max(1, _n(params.get("min_store_days")) or 1)
    summary = {
        "shape": shape, "answers": shape_answers(shape), "note": unanswerable_note(shape),
        "stores_examined": 0, "store_days_compared": 0, "store_days_unanswerable": 0,
        "stores_below_threshold": 0, "stores_settled_above_remitted": 0,
        "remitted": 0.0, "settled": 0.0, "unsettled": 0.0,
        "by_verdict": {v: 0 for v in VERDICTS},
    }
    if not shape_answers(shape):
        return [], summary

    findings: list[dict] = []
    for st, f in sorted(fold_by_store(recon_rows).items()):
        summary["stores_examined"] += 1
        summary["store_days_compared"] += f["days"]
        summary["store_days_unanswerable"] += f["unanswerable_days"]
        summary["remitted"] = round(summary["remitted"] + f["remitted"], 2)
        summary["settled"] = round(summary["settled"] + f["settled"], 2)
        summary["unsettled"] = round(summary["unsettled"] + f["unsettled"], 2)
        if f["unsettled"] < 0:
            # The settlement report carried MORE than the counter recorded. That is a real finding
            # about somebody's records, but it is not this one and this module will not dress it up
            # as one — it is counted and named, and left to the recon screen that shows both sides.
            summary["stores_settled_above_remitted"] += 1
            continue
        if f["days"] < min_days or f["unsettled"] <= min_amt:
            summary["stores_below_threshold"] += 1
            continue
        summary["by_verdict"][V_NOT_SETTLED] += 1
        findings.append({
            "flag_type": V_NOT_SETTLED,
            "source": SOURCE,
            "period": period,
            "period_month": period_month,
            "period_year": period_year,
            "store_address": st,
            "store_code": None,
            "epay_salesperson": "",
            "mdn": "",
            "imei": "",
            "subscriber_id": "",
            # The measured difference between the two reports — TRIAGE SIZE, never a claim value.
            "amount": f["unsettled"],
            "description": _describe(f, str(period or "")),
            "coaching_note": COACHING[V_NOT_SETTLED],
        })
    return findings, summary


#: What a manager should DO about the finding. Not a rep's fault and the words say so: a remittance
#: that did not settle is a carrier-side record, and a flag stamped on a store reads as an accusation
#: unless the note says otherwise (the §COMMCALC-53 lesson about `sales_leak`).
COACHING = {
    V_NOT_SETTLED: "Nothing the rep did. The counter took these bill payments and passed them to "
                   "the carrier, and the carrier's own settlement report has no record of them — "
                   "check them against the settlement statement and claim what was never settled, "
                   "including anything owed on handling them.",
}
