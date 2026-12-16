"""COMMISSION DISCREPANCY — A LINE THE CARRIER PAID FOR AND THEN STOPPED PAYING RESIDUAL ON.

OWNER ASK 2026-12-15, verbatim (the two readings this module answers):

    "Commission received in 1st month but not in any of the following month even after the payment
     was made and the line is active in system - this can be found by the residual report
     Commission received for a certain number but residual not received"

ONE MECHANISM, TWO VERDICTS — never two derivations of one question
───────────────────────────────────────────────────────────────────
The two asks overlap: both are *"we were paid for this line and then the residual did not come."*
They differ only in WHICH first-month evidence starts the clock, so they are produced by ONE pass
over ONE per-line evidence record (`LineEvidence` below) and `assess()` returns the verdict. A second
module asking the same question of the same feed is the duplicate defect the index rules forbid.

  RESIDUAL_STOPPED_AFTER_FIRST  the residual report paid this line in its FIRST month and in no month
                                after it, the feed carried later months, and the line is still live.
  RESIDUAL_NEVER_RECEIVED       an ACTIVATION commission was received for this number and the
                                residual report has never paid it at all.

A FOURTH VERDICT DROPS IN AS A ROW, NOT A BRANCH — WHEN ITS EVIDENCE IS PER-LINE.
`_VERDICT_RULES` is an ordered tuple of (flag_type, predicate), keyed on ONE per-line evidence
record, and a verdict about a phone line belongs here rather than in a module of its own.

★ THE THIRD FLAG THE OWNER HELD DID NOT COME HERE, AND THE REASON IS THE GRAIN (OWNER DIRECTIVE
2026-12-16). "Commission not received but store made the payment" was answered on 2026-12-16 as *the
store paid the carrier* — a bill payment taken at the counter and remitted on. Its evidence is not a
phone line at all: a remittance is reconciled per (STORE, DAY) against the settlement report, so the
finding's grain is the store-period and the record it is made from carries no number, no device and
no subscriber. Forcing it into `_VERDICT_RULES` would have meant inventing a per-line evidence record
that the feeds do not produce — a grain that is not there — so it lives in the pure module beside
this one, `billpay_settlement_gap` (§COMMCALC-134), which READS the rows of the bill-pay recon that
already exists rather than deriving a second answer to the same question. What the two share — "can
this company's records answer this check at all, and the sentence that says so" — was factored into
`flag_answerability` in that change, so there is one home for it and not two copies.

EVIDENCE-FIRST (CLAUDE.md, reconciliation rule). Every finding names the evidence that produced it:
which record proved the activation payment, which months the residual report paid, what the feed says
about the line still being live, and — where a business rule EXPLAINS the absence — the finding is not
raised and the explanation is counted instead. A line that ported out or was transferred to another
dealer has a reason for its missing residual; a line nobody can place has none and says so.

WHAT COUNTS AS "A RESIDUAL WAS RECEIVED FOR THIS NUMBER IN THIS MONTH"
─────────────────────────────────────────────────────────────────────
NOT the presence of a row. The per-subscriber residual report carries EVERY active subscriber every
month whether or not a cent was paid on it, so presence is tenure, not payment (`imei_rebate_report`
says the same, and warns that treating presence as payment invents thousands of false gaps). The
receipt is a NON-ZERO payout, which is the residual report's own test
(`account/residual_subs._aggregate_boost`: a phone counts as a paid subscriber when
`actual_mi_payout + actual_atu_payout <> 0`). This module takes the months ALREADY FILTERED that way
and never re-decides it.

★ WHICH FEEDS CAN ANSWER THE QUESTION AT ALL — measured, and stated on the surface
─────────────────────────────────────────────────────────────────────────────────
This is the "every feature is for EVERY tenant" rule (owner directive 2026-10-30) applied before a
line of detection was written, because the silent-zero here is lethal: a residual flag that assumes a
per-number residual row answers "nothing wrong" for a whole tenant.

`EVIDENCE_SHAPES` declares, per feed family, whether a trailing-month receipt can be attributed to ONE
phone line. Both shapes were measured live on 2026-12-16:

  per_number_residual  the per-subscriber residual report is keyed on the phone number and carries the
                       payout per number per month. ANSWERS the question.
                       House org: 418,149 rows, 44,672 numbers, Mar–Dec 2026.
  order_linked_cash    the master-agent feeds. The commission sheet is keyed on IMEI and states what
                       was EARNED AT ACTIVATION; the trailing legs are paid on the CASH feed, which
                       carries no IMEI and no phone number and is keyed on an order number.
                       DOES NOT ANSWER, and the reason is not a shrug:
                         · 5,948 of 5,950 IMEIs paid at activation have an UNAMBIGUOUS activation
                           order, so the order link itself is sound, and
                         · every one of those orders appears in the cash feed EXACTLY ONCE — as its
                           own `Activation Order` row. 24,330 trailing-month rows worth $529,043.19
                           exist on that feed and NOT ONE of them carries an activation order: the
                           trailing legs are booked under their own, contemporaneous order numbers.
                         · the commission sheet's own trailing columns are empty (344 / 4 / 294 / 0 / 0
                           non-zero across m2…m6 of 6,454 rows) and its line status is NULL on 6,435
                           of them, so it cannot answer "was a residual received" NOR "is the line
                           still live" either.
                       So the finding is NOT RAISED and `unanswerable_note()` says so in words on the
                       surface. Zero findings and "this feed cannot answer" are different sentences,
                       and only one of them is true here.

RULE TWO — CONFIG, NEVER CODE. No carrier, tenant, product or store name appears in this file. The
thresholds are the house defaults in `flag_registry.DEFAULT_PARAMS`, overridden per org by a
`commcalc.watchdog_rule` row (mig 1056) through `flag_registry.rule_params` — the mechanism this
platform already has for exactly this, so NO NEW TABLE AND NO MIGRATION ships with it.

★ THE ONE VOCABULARY QUESTION, AND WHY THERE IS NO HOUSE WORD BEHIND IT. "Is the line still live?"
can be answered from a carrier's STATUS WORD, and a status word is a tenant's vocabulary — which the
2026-10-30 directive forbids defaulting. So `live_statuses` is a DECLARATION a tenant makes
(`watchdog_rule.params.live_statuses`) and the house default is EMPTY. It is never required, because
the two higher-precedence tests are STRUCTURAL and name no words at all: an END DATE on the line, and
whether the carrier still reported the line in the latest month loaded. A tenant that declares nothing
is still answered, from its feed's own shape, and the reason is published with the verdict. See
`line_live`.

💰 MOVES NO MONEY. This produces visibility records. It writes no amount basis, rate, tier, plan,
schedule or paid/earned column, and no payout path reads anything it produces. The `amount` on a
finding is the activation commission ALREADY RECEIVED, carried for triage only — pricing a claim is
`carrier_claim_value`'s job (§COMMCALC-22) and this module never does it.

PURE, stdlib only. No DB, no clock, no framework import. The sweep that feeds it is
`watchdog_router._run_for_org`; the proof is `backend/harness_residual_gap.py`.

Registered in docs/SYSTEM_DATA_FLOW_INDEX.md §COMMCALC-131.
"""
from __future__ import annotations

from app.modules.commcalc import flag_answerability as _answerability

#: The `source` this writer owns on `commcalc.flags`. `flag_persist.sync` scopes its retire step to
#: this value, so a run of this detector can never retire another module's finding.
SOURCE = "residual_gap"

#: The two flag types, which are also the verdict keys. They are the STORED `flag_type`, and
#: `flag_persist._material` puts `flag_type` inside the identity hash — so these spellings are
#: permanent. The words a manager reads are `flag_registry.label_of`, which is where the
#: "Commission discrepancy" wording lives and where it can be changed without orphaning a ruling.
V_STOPPED = "RESIDUAL_STOPPED_AFTER_FIRST"
V_NEVER = "RESIDUAL_NEVER_RECEIVED"
VERDICTS = (V_STOPPED, V_NEVER)


# ── Which feed family can answer "was a residual received for THIS line in month N". ──────────────
# A shape is a property of the FEED, not of a tenant, so it is declared here once and the sweep picks
# the shape by which data the org actually holds — the same existence test `residual_subs._aggregate`
# makes for the store-grain report, so the two cannot disagree about which feed answers.
PER_NUMBER = "per_number_residual"
ORDER_LINKED = "order_linked_cash"
NO_FEED = "none"

EVIDENCE_SHAPES: dict[str, dict] = _answerability.declare({
    PER_NUMBER: {
        "answers": True,
        "label": "the per-subscriber residual report — one row per phone line per month, "
                 "with the payout on that line",
    },
    ORDER_LINKED: {
        "answers": False,
        "label": "the master-agent commission sheet and cash feed",
        # Written for a manager to read (no table or column names — index §19.38).
        "reason": "this company's commission report states only what was earned when the line was "
                  "activated, and the trailing months are paid on a separate cash report that does "
                  "not name the phone line or the device. Measured: every activation appears on the "
                  "cash report exactly once, in its activation month, so there is no record that "
                  "ties a later month's payment to one number. The question cannot be answered for "
                  "this company until the carrier reports a trailing payment against the line it "
                  "was paid for.",
    },
    NO_FEED: {
        "answers": False,
        "label": "no residual report has been loaded",
        "reason": "no residual or commission report has been loaded for this company, so there is "
                  "nothing to measure a missing residual against. Load one and the check runs.",
    },
})


def shape_answers(shape) -> bool:
    """PURE. Can this feed family answer the per-line residual question at all?

    DEREFERENCES `flag_answerability.answers` — the one home for this property since §COMMCALC-134,
    when a second detector needed the identical ladder. An UNKNOWN shape answers False (the §66
    allowlist posture): a shape this version has never heard of must not be treated as able to
    answer, because the cost of being wrong is a whole tenant told it has no findings.
    """
    return _answerability.answers(EVIDENCE_SHAPES, shape)


def unanswerable_note(shape) -> str:
    """PURE. The sentence a surface prints when the tenant's feed cannot answer. Never empty for a
    shape that cannot answer, and empty for one that can — a caller renders it or renders nothing.
    DEREFERENCES `flag_answerability.note`; the unknown-shape sentence is that module's own."""
    return _answerability.note(EVIDENCE_SHAPES, shape)


# ── "Is the line still live?" ────────────────────────────────────────────────────────────────────
LIVE_END_DATED = "end_dated"
LIVE_DECLARED_STATUS = "declared_status"
LIVE_STILL_REPORTED = "still_reported"
LIVE_NOT_REPORTED = "not_reported_latest"
LIVE_NOT_MEASURED = "not_measured"


def line_live(ev, live_statuses=()) -> tuple:
    """PURE. (True | False | None, reason_key, sentence) — is this phone line still live?

    PRECEDENCE, highest first, and the first two name no carrier's words at all:

      1. the feed carries an END DATE for the line (deactivated, or its residual transferred to
         another dealer) -> NOT live. A date is a date in every carrier's vocabulary.
      2. the tenant has DECLARED which status words mean live, and the line carries a status
         -> that declaration decides. `live_statuses` is the tenant's own list; the house default is
         EMPTY, because a status word is a tenant's vocabulary and a house default here would be one
         company's words answering another company's question (owner directive 2026-10-30).
      3. the carrier still REPORTED the line in the latest month loaded -> live. Structural, and the
         reason a tenant that has declared nothing is still answered rather than silently skipped.
      4. nothing above applies -> None, "not measured". None is never "the line is dead", and no
         finding that requires a live line is raised on it.
    """
    ev = ev or {}
    if ev.get("end_dated"):
        return (False, LIVE_END_DATED,
                "the carrier reports an end date on this line — it was deactivated or its residual "
                "was transferred to another dealer")
    declared = {str(s or "").strip().upper() for s in (live_statuses or ()) if str(s or "").strip()}
    status = str(ev.get("status") or "").strip().upper()
    if declared and status:
        if status in declared:
            return (True, LIVE_DECLARED_STATUS,
                    "the carrier reports this line as " + status.lower()
                    + ", which this company declares as live")
        return (False, LIVE_DECLARED_STATUS,
                "the carrier reports this line as " + status.lower()
                + ", which this company does not declare as live")
    latest = ev.get("feed_latest")
    seen = ev.get("last_seen")
    if latest is not None and seen is not None:
        if seen == latest:
            return (True, LIVE_STILL_REPORTED,
                    "the carrier still reported this line in the most recent month loaded")
        return (False, LIVE_NOT_REPORTED,
                "the carrier stopped reporting this line before the most recent month loaded")
    return (None, LIVE_NOT_MEASURED,
            "there is nothing on file that says whether this line is still live")


# ── The verdicts. ────────────────────────────────────────────────────────────────────────────────
def _ym_gap(a, b) -> int:
    """PURE. Whole months from YYYYMM `a` to YYYYMM `b`, or 0 when either is unusable."""
    try:
        ay, am = divmod(int(a), 100)
        by, bm = divmod(int(b), 100)
    except (TypeError, ValueError):
        return 0
    if not (1 <= am <= 12 and 1 <= bm <= 12 and ay and by):
        return 0
    return (by - ay) * 12 + (bm - am)


def _ym_label(ym) -> str:
    """PURE. 'YYYY-MM' from a YYYYMM integer, for a sentence a manager reads."""
    try:
        y, m = divmod(int(ym), 100)
    except (TypeError, ValueError):
        return ""
    return "%04d-%02d" % (y, m) if 1 <= m <= 12 and y else ""


def _money(v) -> float:
    try:
        return round(float(v or 0), 2)
    except (TypeError, ValueError):
        return 0.0


def _stopped(ev, params, live):
    """(b) Paid in its FIRST month and in no month after it, while the line is still live."""
    months = sorted(int(m) for m in (ev.get("residual_months") or ()))
    if len(months) != 1:
        return None
    latest = ev.get("feed_latest")
    if latest is None:
        return None
    elapsed = _ym_gap(months[0], latest)
    if elapsed < int(params.get("min_months_after") or 1):
        return None
    if live is not True:
        return None
    paid = _money(ev.get("residual_paid"))
    return ("The residual report paid this line in " + _ym_label(months[0])
            + (" ($%.2f)" % paid if paid else "")
            + " and in no month after it, through " + _ym_label(latest) + " ("
            + str(elapsed) + " month" + ("s" if elapsed != 1 else "") + " later), although "
            + str(ev.get("live_sentence") or "the line is still live") + ".")


def _never(ev, params, live):
    """(c) An activation commission was received and the residual report never paid the line."""
    act = ev.get("activation") or {}
    if not act.get("period"):
        return None
    if ev.get("residual_months"):
        return None
    if live is False:
        # A business rule EXPLAINS the absence: a line that ended pays no residual. Counted as
        # explained by `summarise`, never raised as a finding against anybody.
        return None
    latest = ev.get("feed_latest")
    if latest is None:
        return None
    first_seen = ev.get("first_seen")
    base = first_seen if first_seen is not None else act.get("period")
    elapsed = _ym_gap(base, latest)
    if elapsed < int(params.get("min_months_after") or 1):
        return None
    amt = _money(act.get("amount"))
    return ("The carrier paid an activation commission on this number in "
            + _ym_label(act.get("period")) + (" ($%.2f)" % amt if amt else "")
            + " and the residual report has never paid it — not in "
            + str(elapsed) + " month" + ("s" if elapsed != 1 else "")
            + " of residual reporting through " + _ym_label(latest) + ". "
            + str(ev.get("live_sentence") or "").capitalize() + ".")


#: ORDERED. First match wins, so a line that is BOTH never-paid and stopped (impossible by
#: construction, but a future verdict may overlap) raises one finding and not two. A new verdict is a
#: ROW here — this is the extension point the held third flag drops into.
_VERDICT_RULES = (
    (V_NEVER, _never),
    (V_STOPPED, _stopped),
)


def assess(lines, *, params=None, live_statuses=(), shape=PER_NUMBER):
    """PURE. (findings, summary) for a set of per-line evidence records.

    `lines`          an iterable of LineEvidence dicts (see the module docstring and
                     `watchdog_router._residual_gap_inputs`, the one place they are built).
    `params`         the thresholds in force — `flag_registry.rule_params(V_*, rows)`.
    `live_statuses`  the tenant's DECLARED live status words. Empty is normal and is not a failure.
    `shape`          the feed family. A shape that cannot answer raises NOTHING and the summary
                     carries the sentence that says why.

    A finding is a dict shaped for `flag_persist.sync` — it carries no store/rep identity of its own
    beyond what the evidence record supplied, because resolving a store is
    `flag_store_resolver.stamp_flags`'s job and doing it twice is how two spellings appear.
    """
    params = dict(params or {})
    findings: list[dict] = []
    summary = {"shape": shape, "answers": shape_answers(shape),
               "note": unanswerable_note(shape),
               "lines_examined": 0, "explained_by_end_date": 0, "live_not_measured": 0,
               "by_verdict": {v: 0 for v in VERDICTS}}
    if not shape_answers(shape):
        return [], summary
    for ev in lines or ():
        if not isinstance(ev, dict):
            continue
        summary["lines_examined"] += 1
        live, reason, sentence = line_live(ev, live_statuses)
        ev = dict(ev)
        ev["live_sentence"] = sentence
        if reason == LIVE_END_DATED:
            summary["explained_by_end_date"] += 1
        if live is None:
            summary["live_not_measured"] += 1
        for ftype, rule in _VERDICT_RULES:
            desc = rule(ev, params, live)
            if not desc:
                continue
            summary["by_verdict"][ftype] += 1
            findings.append({
                "flag_type": ftype,
                "source": SOURCE,
                "period": ev.get("period"),
                "period_month": ev.get("period_month"),
                "period_year": ev.get("period_year"),
                "store_address": ev.get("store_address") or "",
                "store_code": ev.get("store_code") or None,
                "epay_salesperson": ev.get("rep") or "",
                "mdn": ev.get("mdn") or "",
                "imei": ev.get("imei") or "",
                "subscriber_id": ev.get("subscriber_id") or "",
                "customer_plan": ev.get("customer_plan") or "",
                # The activation commission ALREADY RECEIVED — triage size, never a claim value.
                "amount": _money((ev.get("activation") or {}).get("amount")),
                "description": desc,
                "coaching_note": COACHING[ftype],
            })
            break
    return findings, summary


#: What a manager should DO about each finding. Not a rep's fault and the words say so: this is a
#: carrier-payment question, and a flag stamped with a rep's name reads as an accusation unless the
#: note says otherwise (the §COMMCALC-53 lesson about `sales_leak` on an employee's dashboard).
COACHING = {
    V_STOPPED: "Nothing the rep did. The carrier paid this line once and then stopped while the "
               "line is still live — check it against the carrier's residual statement and claim it "
               "if the line should still be paying.",
    V_NEVER: "Nothing the rep did. The carrier paid for the activation and has never paid a "
             "residual on the line — check whether the line is registered to this dealer on the "
             "carrier's residual statement.",
}
