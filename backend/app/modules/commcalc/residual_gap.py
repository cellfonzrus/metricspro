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


#: The tables that decide the shape, best evidence first. ORDER MATTERS and it is not a preference:
#: a tenant can hold both families at once, and the per-line feed is the only one that ANSWERS, so it
#: must be asked first or a tenant that holds both would be told its question is unanswerable.
_SHAPE_BY_TABLE = (("MI_RESIDUAL", PER_NUMBER),
                   ("MA_COMMISSION", ORDER_LINKED),
                   ("MA_DAILY_TX", ORDER_LINKED))


def evidence_shape(client, *, org_id: str) -> str:
    """WHICH FEED FAMILY ANSWERS THE PER-LINE QUESTION FOR THIS ORG — the ONE home for that read.

    ★ WHY IT MOVED HERE (owner directive 2026-09-20, the design-fix rule). The shapes are declared in
    this module and the answer is a property of the FEED, so the test for which one a tenant holds
    belongs beside them. It lived as a private helper inside one router, which meant the next surface
    that needed to ask "can this company's data name a phone line at all" had to re-derive it from
    the same three tables — and a second derivation of which feed answers is a second answer waiting
    to disagree with the first about whether a tenant can be told anything.

    ★ CHOSEN BY WHICH DATA EXISTS, NEVER BY A TENANT OR CARRIER NAME (RULE TWO). The declared feed
    names come from `data_lineage_registry`, so a feed renamed there is renamed here.

    ★ A READ THAT FAILED IS NOT AN ABSENT FEED. A probe that raises is reported and the next table is
    tried; if every probe fails the answer is NO_FEED, which cannot answer and says so in words —
    never a shape that would let a surface claim it checked.
    """
    from app.modules.commcalc import data_lineage_registry as _lineage
    for name, shape in _SHAPE_BY_TABLE:
        table = getattr(_lineage, name)
        try:
            if (client.schema("commcalc").table(table).select("org_id")
                    .eq("org_id", org_id).limit(1).execute().data):
                return shape
        except Exception as e:                      # pragma: no cover - I/O guard
            print(f"WARN evidence-shape probe {table} failed: {e}")
    return NO_FEED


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


# ── "WAS THE LINE ACTIVE AT ANY POINT?" — the owner's own detection rule ─────────────────────────
# OWNER DIRECTIVE 2026-12-16, verbatim: *"If any line is active at any point both residual is due and
# commission is due as per laid out in the expected commision structure"*.
#
# ★ THIS IS A DIFFERENT QUESTION FROM `line_live` AND IT IS ASKED ON PURPOSE. `line_live` answers
# *"is this line live NOW"*, which is what §COMMCALC-131's first reading needed. The owner has now
# declared that EVER having been active is what makes both legs due — so a line the carrier
# deactivated last month is still owed what it earned while it was running, and the end date that
# EXPLAINED the absence under the old reading is, under this one, POSITIVE EVIDENCE that the line
# lived. An end date cannot be put on a line that never existed.
#
# ★ THE WIDENING IS VISIBLE AND COUNTED, NEVER SILENT. `assess` carries `widened_by_ever_live` in its
# summary: the findings this ruling raises that the "live now" test would have suppressed. A detection
# rule that quietly starts matching more lines is how a queue triples overnight with nobody able to
# say why, so the number is on the surface and `harness_residual_gap.py` §H fails the build if either
# verdict goes back to asking `line_live` for its gate.
#
# PRECEDENCE, highest first, and — exactly as in `line_live` — the structural tests come FIRST and
# name no carrier's words at all, with the tenant's declared vocabulary last and its house default
# EMPTY (owner directive 2026-10-30):
EVER_PAID_RESIDUAL = "paid_residual"
EVER_PAID_ACTIVATION = "paid_activation"
EVER_END_DATED = "end_dated"
EVER_DECLARED_STATUS = "declared_status"
EVER_STILL_REPORTED = "still_reported"
EVER_NOT_MEASURED = "not_measured"


def ever_live(ev, live_statuses=()) -> tuple:
    """PURE. (True | None, reason_key, sentence) — was this phone line ACTIVE AT ANY POINT?

      1. the carrier PAID a residual on it in some month -> it was live in that month. Nothing is
         more structural than the carrier's own payment, and it names no vocabulary.
      2. the carrier paid an ACTIVATION commission on the number -> the line was activated. A
         carrier does not pay to activate a line that was never active.
      3. the feed carries an END DATE -> the line ran and then ended. The one rung whose meaning is
         INVERTED relative to `line_live`, and the reason this predicate exists.
      4. the line is live NOW by the tenant's declaration or by still being reported -> ever live.
      5. nothing above applies -> None, "not measured".

    ★ THERE IS NO `False`. "This line was never active at any point" is a claim nothing in these feeds
    can support: a line absent from every month may be a line the feed never carried. Returning False
    would invite a caller to read absence as proof, which is the §COMMCALC-131.4 rule (an absence a
    business rule explains is counted, not accused) pointed the other way. A caller gates on
    `is True` and treats None as unmeasured.
    """
    ev = ev or {}
    if ev.get("residual_months"):
        return (True, EVER_PAID_RESIDUAL,
                "the carrier paid a residual on this line, so it was live at that point")
    if (ev.get("activation") or {}).get("period"):
        return (True, EVER_PAID_ACTIVATION,
                "the carrier paid an activation commission on this number, so the line was activated")
    if ev.get("end_dated"):
        return (True, EVER_END_DATED,
                "the carrier reports an end date on this line, so the line ran before it ended")
    live, reason, sentence = line_live(ev, live_statuses)
    if live is True:
        return (True, EVER_DECLARED_STATUS if reason == LIVE_DECLARED_STATUS
                else EVER_STILL_REPORTED, sentence)
    return (None, EVER_NOT_MEASURED,
            "there is nothing on file that says this line was ever active")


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


def _stopped(ev, params, live, ever):
    """(b) Paid in its FIRST month and in no month after it, on a line that was active at any point.

    GATED ON `ever`, not on `live` — OWNER DIRECTIVE 2026-12-16. The sentence still reports what
    `line_live` said, so a manager reads whether the line is live TODAY beside a finding raised
    because it was live THEN."""
    months = sorted(int(m) for m in (ev.get("residual_months") or ()))
    if len(months) != 1:
        return None
    latest = ev.get("feed_latest")
    if latest is None:
        return None
    elapsed = _ym_gap(months[0], latest)
    if elapsed < int(params.get("min_months_after") or 1):
        return None
    if ever is not True:
        return None
    paid = _money(ev.get("residual_paid"))
    return ("The residual report paid this line in " + _ym_label(months[0])
            + (" ($%.2f)" % paid if paid else "")
            + " and in no month after it, through " + _ym_label(latest) + " ("
            + str(elapsed) + " month" + ("s" if elapsed != 1 else "") + " later), although "
            + str(ev.get("live_sentence") or "the line is still live") + ".")


def _never(ev, params, live, ever):
    """(c) An activation commission was received and the residual report never paid the line.

    GATED ON `ever`, not on `live` — OWNER DIRECTIVE 2026-12-16. Under the previous reading an END
    DATE suppressed this finding entirely ("a line that ended pays no residual"); under the owner's
    ruling a line that was active at any point is owed both legs for the months it ran, and the end
    date is evidence it ran. The suppression is therefore gone, and `assess` COUNTS each finding this
    changed so the widening is a number on the screen and not a surprise in a queue."""
    act = ev.get("activation") or {}
    if not act.get("period"):
        return None
    if ev.get("residual_months"):
        return None
    if ever is not True:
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
               "widened_by_ever_live": 0, "ever_live_not_measured": 0,
               "by_verdict": {v: 0 for v in VERDICTS}}
    if not shape_answers(shape):
        return [], summary
    for ev in lines or ():
        if not isinstance(ev, dict):
            continue
        summary["lines_examined"] += 1
        live, reason, sentence = line_live(ev, live_statuses)
        ever, ever_reason, ever_sentence = ever_live(ev, live_statuses)
        ev = dict(ev)
        ev["live_sentence"] = sentence
        ev["ever_sentence"] = ever_sentence
        if reason == LIVE_END_DATED:
            summary["explained_by_end_date"] += 1
        if live is None:
            summary["live_not_measured"] += 1
        if ever is None:
            summary["ever_live_not_measured"] += 1
        for ftype, rule in _VERDICT_RULES:
            desc = rule(ev, params, live, ever)
            if not desc:
                continue
            summary["by_verdict"][ftype] += 1
            # THE WIDENING, MEASURED. Would the retired "live NOW" gate have raised this? If not,
            # this finding exists because of OWNER DIRECTIVE 2026-12-16 and says so.
            if live is not True:
                summary["widened_by_ever_live"] += 1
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
                # THE EVIDENCE A MANAGER RULES ON (owner ask 2026-12-16). Facts, never a verdict:
                # what the feed SAYS about the line, so "is it a carrier problem or a deliberate
                # sale" is answered by the person who can act on it. See `pattern_evidence`.
                "line_live": live,
                "line_live_reason": reason,
                "line_live_sentence": sentence,
                "ever_live": ever,
                "ever_live_reason": ever_reason,
                "ever_live_sentence": ever_sentence,
                "raised_by_ever_live": live is not True,
                "transaction_date": ev.get("transaction_date") or "",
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


# ── "IS IT A CARRIER PROBLEM OR A DELIBERATE SALE?" — EVIDENCE, AND THE MANAGER RULES ────────────
# OWNER ASK 2026-12-16, verbatim: *"1179 paid at activation then over again should be a part of the
# flag with details to be drilled in which store when what phone was sold rep etc all pertinent
# details - is it a carrier problem or it is deliberate sale don't by the employee or customer
# driven"*.
#
# ★ THIS NAMES WHAT THE FEED SAYS AND RULES ON NOTHING. The question the owner asked is an
# ACCUSATION question, and this platform has already paid for answering one of those automatically:
# §COMMCALC-53 records a `sales_leak` finding landing on an employee's own dashboard as though the
# rep had done something. So every signal below is a FACT with its own sentence, the verdict field is
# absent by construction, and the coaching note on both verdicts still opens "Nothing the rep did."
# A manager with the facts rules; a report that rules is a report that is wrong in public.
#
# RULE TWO: no carrier, tenant, store, product or rep name appears here, and the clustering threshold
# is a `commcalc.watchdog_rule` param like every other threshold in this module.

#: A signal a finding can carry. Each is a statement about the FEED, not about a person.
SIG_ENDED = "line_ended"
SIG_NEVER_LIVE = "never_confirmed_live"
SIG_SHORT_LIFE = "ended_within_window"
SIG_REP_CLUSTER = "rep_cluster"
SIG_STORE_CLUSTER = "store_cluster"
SIG_CARRIER_WIDE = "carrier_wide"

SIGNAL_SENTENCES = {
    SIG_ENDED: "the carrier reports an end date on this line",
    SIG_NEVER_LIVE: "nothing on file confirms this line was ever reported live",
    SIG_SHORT_LIFE: "the line stopped being reported within the window this company counts as short",
    SIG_REP_CLUSTER: "this salesperson has several lines in the same condition in this range",
    SIG_STORE_CLUSTER: "this store has several lines in the same condition in this range",
    SIG_CARRIER_WIDE: "most of the lines in this condition are spread across stores and salespeople, "
                      "which points at the carrier's payment rather than at any one sale",
}

#: The share of a range's findings above which the condition is read as spread rather than local.
#: A HOUSE DEFAULT FOR A POLICY, which is the one kind of default this house allows (owner directive
#: 2026-10-30) — it is a threshold, not anybody's vocabulary.
DEFAULT_PATTERN_PARAMS = {"cluster_min": 3, "spread_share": 0.6}


def pattern_evidence(findings, *, params=None):
    """PURE. (findings, summary) — every finding stamped with the signals the feed supports.

    IN PLACE on copies: each returned finding gains `signals` (the keys) and `signal_sentences` (the
    words), and NOTHING gains a verdict. The summary says how the condition is distributed, which is
    the only honest way to answer "carrier or sale": one rep with fourteen of them and one carrier
    paying nobody look identical on a single row and completely different on a population.
    """
    p = dict(DEFAULT_PATTERN_PARAMS)
    p.update({k: v for k, v in (params or {}).items() if k in DEFAULT_PATTERN_PARAMS})
    try:
        cluster_min = max(2, int(p["cluster_min"]))
    except (TypeError, ValueError):
        cluster_min = DEFAULT_PATTERN_PARAMS["cluster_min"]
    try:
        spread_share = float(p["spread_share"])
    except (TypeError, ValueError):
        spread_share = DEFAULT_PATTERN_PARAMS["spread_share"]

    rows = [dict(f) for f in (findings or ()) if isinstance(f, dict)]
    by_rep: dict[str, int] = {}
    by_store: dict[str, int] = {}
    for f in rows:
        rep = str(f.get("epay_salesperson") or "").strip()
        store = str(f.get("store_code") or f.get("store_address") or "").strip()
        if rep:
            by_rep[rep] = by_rep.get(rep, 0) + 1
        if store:
            by_store[store] = by_store.get(store, 0) + 1
    total = len(rows)
    biggest_rep = max(by_rep.values()) if by_rep else 0
    # SPREAD: no single salesperson holds more than `spread_share` of the findings. Computed on the
    # population, stated on every row, and deciding nothing on its own.
    spread = bool(total) and (biggest_rep / float(total)) <= spread_share
    for f in rows:
        sigs = []
        # ★ A SIGNAL IS ONLY RAISED WHERE ITS EVIDENCE IS ON THE ROW. The three rungs below are
        # detector-time facts; a STORED finding read back off `commcalc.flags` does not carry them,
        # and asserting "nothing confirms this line was ever live" about a row that simply never
        # carried the field would be an accusation manufactured by a missing key. The clustering
        # signals below need only what every stored row has, which is why they still answer.
        if "line_live_reason" in f and f["line_live_reason"] == LIVE_END_DATED:
            sigs.append(SIG_ENDED)
        if "ever_live" in f and f["ever_live"] is not True:
            sigs.append(SIG_NEVER_LIVE)
        if "line_live_reason" in f and f["line_live_reason"] == LIVE_NOT_REPORTED:
            sigs.append(SIG_SHORT_LIFE)
        rep = str(f.get("epay_salesperson") or "").strip()
        store = str(f.get("store_code") or f.get("store_address") or "").strip()
        if rep and by_rep.get(rep, 0) >= cluster_min:
            sigs.append(SIG_REP_CLUSTER)
        if store and by_store.get(store, 0) >= cluster_min:
            sigs.append(SIG_STORE_CLUSTER)
        if spread:
            sigs.append(SIG_CARRIER_WIDE)
        f["signals"] = sigs
        f["signal_sentences"] = [SIGNAL_SENTENCES[s] for s in sigs]
        f["rep_finding_count"] = by_rep.get(rep, 0) if rep else 0
        f["store_finding_count"] = by_store.get(store, 0) if store else 0
    summary = {
        "total": total,
        "distinct_reps": len(by_rep),
        "distinct_stores": len(by_store),
        "largest_rep_share": round(biggest_rep / float(total), 4) if total else None,
        "spread_across_reps": spread,
        "cluster_min": cluster_min,
        "reading": (
            "These findings are spread across salespeople and stores, which is what a carrier-side "
            "payment problem looks like. Nothing here says any sale was wrong."
            if spread and total else
            "These findings are concentrated on a few salespeople or stores. That is a reason to "
            "LOOK, not a finding against anybody — the same concentration happens when one store "
            "sells most of a promotion."
            if total else
            "No findings in this range, so there is no pattern to read."),
    }
    return rows, summary
