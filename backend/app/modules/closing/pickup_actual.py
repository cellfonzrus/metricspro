"""Actual cash picked from the envelope — PURE logic (owner directive 2026-09-04; mig 949).

The owner's words, verbatim: "for cash pick up, one more column is needed actual cash picked
from envelope."

WHAT THIS IS: when the DM confirms a pickup on /closing/pickup, they can now also record the
ACTUAL cash physically taken out of the envelope, beside the system's declared/expected figure
(`cash_pickup.amount` — the mig-034 snapshot of store_cash + epay_cash at confirm time). The
value lands in `cash_pickup.actual_picked_amount` (mig 949; billpay_pickup mirror — the
parameterized machinery is shared, so the sibling gets it for free).

WHY A NEW COLUMN, NOT `envelope_count.counted_amount` (the duplicate-check verdict):
  • DIFFERENT ACTOR, DIFFERENT MOMENT: envelope_count (mig 936) is MANAGEMENT's later count in
    the envelope report (counted_by/counted_at + the envelope_short chargeback machinery). This
    is the DM's own count at the moment of pickup. Overloading counted_amount would let a DM
    pickup overwrite management's count (or block it), and the chargeback flow keys off
    counted_amount — conflating the two would move money on the wrong evidence.
  • DIFFERENT KEY: envelope_count keys on closing_row_id (daily_closing.id — REPLACED on every
    closing-sheet re-sync); cash_pickup deliberately keys the LOGICAL envelope
    (org, close_date, store, employee) so pickups survive re-uploads (mig-034 design note). The
    actual-picked figure belongs on the pickup row, same as the declared snapshot beside it.
  • SAME CONVENTION AS THE DEPOSIT STEP: the flow already pairs deposit_amount (what the slip
    says) with declared_amount (what the system says) on the pickup row (mig 089/942). Actual
    vs declared at pickup time mirrors that exactly.
WHAT IS REUSED (never a sibling derivation): the variance triple (variance + short/over/match)
is `envelope_report.count_fields` — the SAME truth table the envelope report's management count
uses, so "short" means the same thing on both surfaces.

THE MONEY-FLOW POSTURE (the important one): `_cash_position_core` — and through it the mig-938
balance-sheet store-cash line, Cash Position, Store Cash on Hand and the pickup page's by_store
panel — treats the pickup's outflow as `amount` (declared) today. That stays the DEFAULT,
byte-identical. The per-org knob `cash_pickup_config.pickup_actual_relieves_cash` (mig 949,
default false — the mig-942 billpay_relieves_cash precedent) flips the outflow to the ACTUAL
figure where one was recorded (declared where none was): flipping it moves the BS cash number,
so the seed is commented out under the owner-approval convention. The variance itself is
display + a flag everywhere (pickup list, deposit-accountability day view), never a booking.

Everything here is pure (rows in, dicts out) — proof: backend/harness_cash_pickup.py §6 +
harness_deposit_accountability.py §G. The one DB wrapper (the knob) follows the
billpay_relieves_cash adaptive fail-to-default posture.
"""

from .envelope_report import count_fields


def _f(v):
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def has_actual(row):
    """PURE: does this pickup row carry a recorded actual-picked figure? None/absent/'' = the DM
    recorded nothing (an old row, or a confirm without the new input) — NEVER coerced to 0.0
    (a fake 100%-short)."""
    v = (row or {}).get("actual_picked_amount")
    return v is not None and str(v).strip() != ""


def variance_fields(declared, actual):
    """PURE: the actual-vs-declared triple for one pickup row, or None when no actual was
    recorded (honest absence, never a fake zero). REUSES envelope_report.count_fields — the
    envelope report's own short/over/match truth table (variance = actual − declared, negative
    = short, tolerance 0: it ties out to the cent or it doesn't) — so 'short' means the same
    thing at pickup time as it does at management count time. Returns
    {actual, declared, variance, status}."""
    if actual is None or str(actual).strip() == "":
        return None
    cf = count_fields(declared, actual)
    return {"actual": cf["counted_amount"], "declared": cf["expected_amount"],
            "variance": cf["variance"], "status": cf["status"]}


#: WHAT THE DM'S COUNT IS ON. `actual_picked_amount` is the cash physically in the bag — never a
#: netted figure, because nobody nets a bag they are counting. So the comparison is only sound when
#: the EXPECTED figure is on that same footing, which is what `billpay_netting.count_comparable`
#: rules from the row's stored `amount_basis` (mig 1039). One home for that judgement; this module
#: dereferences it and holds no basis opinion of its own.
COUNT_IS_WHOLE_ENVELOPE = True


def row_variance(row):
    """PURE: variance_fields for a pickup ROW (expected = its mig-034 `amount` snapshot, actual =
    mig-949 `actual_picked_amount`), or None when no actual is recorded.

    REFUSES ACROSS BASES (owner question 2026-10-10). `amount` is netted when the tenant nets by the
    POS figure, while the bag was netted by the rep's OWN declared figure — so subtracting them
    produces the POS-versus-declared gap wearing a shortage's clothes. 105 of 135 live 'pos'-basis
    rows read short or over for exactly that reason. Where the basis is not comparable this returns
    the same shape with `status='not_comparable'`, `variance=None` and a `reason` sentence, so a
    caller that renders the status gets the honest answer instead of a number — and a caller that
    reads `variance` arithmetically gets None rather than a misleading float.

    The basis vocabulary and the rule both live in `billpay_netting`; nothing is decided here.
    """
    r = row or {}
    if not has_actual(r):
        return None
    return gate_on_basis(variance_fields(r.get("amount"), r.get("actual_picked_amount")),
                         r.get("amount_basis"))


#: The status a refused comparison carries. A VALUE, so no caller spells it.
NOT_COMPARABLE = "not_comparable"


def gate_on_basis(vf, basis):
    """PURE: the variance triple, gated on whether the expected figure's basis may be compared with
    a count of the whole envelope. THE ONE PLACE that gate is applied, dereferenced by both the READ
    path (`row_variance`, the board and the pickup list) and the WRITE path (`count_patch`, the
    open-and-count save) — so a figure cannot be refused on one surface and scored on the other.

    `vf` is `variance_fields`' output (or None, passed straight through).

    On a comparable basis the triple is returned with `comparable=True` and `reason=None` — the
    pre-existing shape plus two keys, so an older reader is byte-identical. On any other basis the
    STATUS becomes `not_comparable` and `variance` becomes None: not 'match' and not 0.00, either of
    which would read as "it tied out". The expected and actual figures are KEPT, so a screen can
    still show what was expected and say why it cannot be scored.

    The rule itself lives in `billpay_netting.count_comparable` — nothing is decided here.
    """
    if vf is None:
        return None
    from . import billpay_netting as _bn
    out = dict(vf)
    out["amount_basis"] = str(basis).strip().lower() if str(basis or "").strip() else None
    out["comparable"] = _bn.count_comparable(basis)
    if out["comparable"]:
        out["reason"] = None
        return out
    out["variance"] = None
    out["status"] = NOT_COMPARABLE
    out["reason"] = _bn.count_incomparable_reason(basis)
    return out


# ── THE OPENED-ENVELOPE GATE (owner directive 2026-09-08; mig 990) ─────────────────────────────
# Owner: "it should have a check box asking if the cash envelope was opened", reported alongside
# "if the declared cash pick by the dm is less then the sheet does not update the actual cash picked
# up, it only shows the envelope amount".
#
# Those are ONE defect. mig 949 gave the DM somewhere to record the actual count, but recording it
# was optional and nothing ever asked — so a DM could open an envelope, find it short, confirm, and
# leave `actual_picked_amount` NULL. The row then reads "not recorded" and only the declared
# envelope amount stands, which is exactly what the owner is seeing.
#
# The flag is the DM's ASSERTION about what they physically did; the amount is the EVIDENCE. Pairing
# them closes the hole: an opened envelope cannot be confirmed without its count. A SEALED envelope
# still needs no count — a blank there is correct (nobody opened it), and the declared snapshot
# rightly stands until management's own count (mig 936). Inferring "opened" from
# `actual_picked_amount IS NOT NULL` would collapse those two states into one, which is the whole
# reason the short cash went unrecorded.


def envelope_opened(row):
    """PURE: did the DM open this envelope (mig 990)? Absent column / None / '' = NOT opened —
    the pre-990 and pre-checkbox behavior, and the honest default (nobody asserted they opened
    it). Accepts the string forms a form/query round-trip produces ('true'/'false'/'1'/'0'), so
    a JSON boolean and a stringified one can never disagree."""
    v = (row or {}).get("envelope_opened")
    if isinstance(v, str):
        return v.strip().lower() in ("true", "t", "1", "yes", "on")
    return bool(v)


def opened_without_count(item):
    """PURE — THE CONFIRM GATE. True when this pickup item claims the envelope was OPENED but
    carries no actual count. That combination is the defect the owner reported, so the confirm
    is refused rather than recorded as a blank.

    Accepts either wire shape the confirm endpoint takes (`actual_amount` from the page,
    `actual_picked_amount` from a direct/harness caller) through the same has_actual rule, so
    the gate can never disagree with what gets stored.

    NOT opened -> never blocked (a sealed envelope needs no count — the declared snapshot
    stands). Opened WITH a count -> never blocked, including a count of 0.00, which on an
    opened envelope is a real and serious finding ("I opened it and it was empty") rather than
    an absence."""
    it = item or {}
    if not envelope_opened(it):
        return False
    probe = dict(it)
    if "actual_picked_amount" not in probe and "actual_amount" in probe:
        probe["actual_picked_amount"] = probe.get("actual_amount")
    return not has_actual(probe)


def gate_items(items):
    """PURE: the confirm payload's items -> the list of (index, item) that trip
    opened_without_count. Empty list = the batch may be confirmed. Returned as a LIST (not a
    bool) so the caller can name WHICH envelopes are missing their count — a DM confirming
    twenty envelopes must not be told only that "one" of them is wrong."""
    out = []
    for i, it in enumerate(items or []):
        if opened_without_count(it):
            out.append((i, it or {}))
    return out


def gate_message(offenders):
    """PURE: the 400 text for a blocked confirm — names the envelopes, so the DM knows exactly
    which box to fill in. Empty offenders -> None (nothing to say)."""
    if not offenders:
        return None
    names = []
    for _, it in offenders:
        who = (str(it.get("employee_name") or "").strip()
               or str(it.get("store_name") or "").strip()
               or str(it.get("store_code") or "").strip() or "envelope")
        day = str(it.get("close_date") or "").strip()
        names.append(f"{who}{f' ({day})' if day else ''}")
    return ("Enter the actual cash counted for the envelope(s) marked opened: "
            + ", ".join(names) + ".")


def outflow_amount(row, actual_wins):
    """PURE — THE MONEY GATE. The dollars this picked-up envelope relieves from the general
    cash movement (_cash_position_core → BS store-cash line, Cash Position, Store Cash on
    Hand). `actual_wins` False (the house default): the DECLARED snapshot (`amount`) —
    byte-identical to pre-949 behavior, always. True (the org flipped
    cash_pickup_config.pickup_actual_relieves_cash): the recorded ACTUAL where present,
    falling back to the declared snapshot where none was recorded (an unrecorded actual is
    absence of evidence, not evidence of zero cash)."""
    r = row or {}
    if actual_wins and has_actual(r):
        return _f(r.get("actual_picked_amount"))
    return _f(r.get("amount"))


# ── DB wrapper — the knob (mig 949), billpay_relieves_cash adaptive posture ─────────────────────
def actual_relieves_cash(client, org_id):
    """The mig-949 outflow knob for this org — ADAPTIVE: pre-949 schema, no config row, or any
    read failure resolve to False (today's behavior: the declared snapshot relieves the cash
    line). NEVER raises."""
    try:
        rows = (client.schema("commcalc").table("cash_pickup_config")
                .select("pickup_actual_relieves_cash").eq("org_id", org_id).limit(1)
                .execute().data) or []
        return bool(rows and rows[0].get("pickup_actual_relieves_cash"))
    except Exception:
        return False


# ── THE OPEN-AND-COUNT PATCH — ONE HOME (owner directive 2026-10-10) ───────────────────────────
#
# Owner, verbatim: *"if the cash is not opened in cash pickup or epay pick up it should [have] the
# option to open on this module and it should also give the field to enter the cash pick[ed] by the
# manag[e]ment or handed over to the manag[e]ment"*.
#
# THE CLASS, NOT THE INSTANCE. The instance is "the deposit-accountability board cannot open a
# sealed envelope". The class is that "the DM/management opened this envelope and counted it" was
# a fact only ONE writer could record — `_confirm_pickup_impl`, at confirm time — and that writer
# built the stored columns INLINE. A second surface recording the same fact would have had to spell
# `envelope_opened` / `actual_picked_amount` / the mig-1067 counter columns itself, which is the
# divergence the house rules forbid: two paths answering "was it opened, and what was in it".
#
# So the column set is a FUNCTION, dereferenced by every writer:
#   · closing/router._confirm_pickup_impl  — the DM's count at pickup time (the original caller)
#   · closing/router._open_count_impl      — opening a sealed envelope later, from the
#                                            deposit-accountability board (this directive)
# `harness_deposit_accountability.py` §J FAILS THE BUILD if either stops dereferencing it, or if a
# second copy of the column names appears in the router.
#
# WHO COUNTED IT (mig 1067). mig 949 recorded the count and mig 990 recorded that the seal was
# broken, but neither recorded WHO made the count or WHEN — the same gap the index already names on
# the management side (`envelope_count.counted_by` writing the literal string "management"). When
# the opener is not the DM who collected it, `picked_up_by` is the wrong name and overwriting it
# would destroy the collection record. `actual_counted_by` / `actual_counted_at` are that fact's own
# home; they are written only when the caller supplies a counter, and the writer retries without
# them on a pre-1067 schema (the mig-201 precedent every optional statement column here follows).
COUNT_COLUMNS = ("envelope_opened", "actual_picked_amount", "actual_counted_by", "actual_counted_at")


def count_patch(item, declared=None, counted_at=None, basis=None):
    """PURE — THE ONE HOME for the stored shape of an open-and-count statement.

    `item` is either wire shape the pickup surfaces send (`actual_amount` from a page,
    `actual_picked_amount` from a direct/harness caller; `envelope_opened` as a JSON or
    stringified boolean; `counted_by` naming the person). `declared` is the envelope's declared
    snapshot, used only to score the variance for the caller's response — it is never stored by
    this function.

    Returns {"row": {...columns to write...}, "variance": {...} | None, "opened": bool}.

    THE KEY RULES, identical for every caller:
      · a column appears in `row` ONLY when the item actually carries that statement. A key the
        client never sent is never written, so an older frontend stays byte-identical and a blank
        is never recorded as a fake 0.00 (absence of a count, not a count of nothing).
      · `actual_amount` present-but-blank CLEARS the count to NULL — "I recorded nothing", the
        mig-949 blank-clears rule, not a zero.
      · a counted amount of 0.00 on an OPENED envelope is a real finding ("I opened it and it was
        empty") and is stored as 0.00, never dropped.
      · `actual_counted_at` is only ever set alongside a counter name, so a timestamp can never
        stand for a person.
    The variance triple is `envelope_report.count_fields` through `variance_fields` — the same
    truth table the management count and the pickup list already use."""
    it = dict(item or {})
    row, opened = {}, envelope_opened(it)
    if "envelope_opened" in it:
        row["envelope_opened"] = opened
    vf = None
    if "actual_amount" in it or "actual_picked_amount" in it:
        act = it.get("actual_amount", it.get("actual_picked_amount"))
        # GATED ON THE SAME BASIS RULE as the read path (owner question 2026-10-10): the reply this
        # builds is what the screen prints after a save, so scoring a pos-basis row here would
        # announce a shortage the board then refuses to show. `basis` absent -> the gate's own
        # "unknown" answer, never a score.
        vf = gate_on_basis(variance_fields(declared, act), basis)
        row["actual_picked_amount"] = vf["actual"] if vf else None
    who = str(it.get("counted_by") or "").strip()
    if who:
        row["actual_counted_by"] = who
        row["actual_counted_at"] = counted_at
    return {"row": row, "variance": vf, "opened": opened}


# ──────────────────────────────────────────────────────────────────────────────────────────────────
# A STORE-DAY'S VERDICT, not a store-day's arithmetic (owner report 2026-10-12, index §75)
# ──────────────────────────────────────────────────────────────────────────────────────────────────
# The owner was on the Management Recon screen when he asked where $552 came from. That screen does
# not show `row_variance` at all: it summed `actual_picked_amount` per store-day and subtracted the
# WHOLE DECLARED DRAWER (`daily_closing.t_cash`). Under bill-payment netting the bag never holds the
# drawer — it holds the drawer less the bill-pay cash — so the subtraction returns minus the rep's
# bill-pay cash on every netted store-day. Measured on the house org 2026-10-12: 278 of the 470
# counted store-days showed a "shortage" EXACTLY equal to the declared bill-pay cash, $90,280.01 of
# it, on the one surface that names the DM who did the counting.
#
# THE CLASS, not the instance: an envelope count's expected figure is THE ENVELOPE'S expected figure.
# It is `cash_pickup.amount` with its mig-1039 basis, which is what `row_variance` already reads.
# A caller that needs a store-day total therefore needs the ROWS' verdicts aggregated, never a fresh
# subtraction of two sums — because a sum has no basis, and the gate cannot run on it.
#
# So this is the one home for "what did this store-day's envelopes come to", and the management
# screen dereferences it exactly as the pickup list and the accountability board dereference
# `row_variance`. Nothing new is decided here: the per-row judgement is still `row_variance`'s, and
# the basis rule is still `billpay_netting`'s.

def day_variance(rows):
    """PURE: ONE verdict for the counted pickup envelopes of a single store-day, or None when
    nobody counted any of them (honest absence — never a fake zero, which would read as 100% short).

    Returns {expected, counted, variance, status, reason, comparable, counted_rows,
    not_comparable_rows}, the same vocabulary `row_variance` returns so a screen renders both the
    same way.

    FAILS CLOSED ON A MIXED DAY. If ANY counted envelope of the day is refused by the basis gate, the
    DAY is refused: `variance=None`, `status='not_comparable'`, and the reason is that envelope's.
    Summing the comparable ones and quietly dropping the rest would publish a number that is neither
    the day's shortage nor any envelope's — the shape of defect this whole mechanism exists to stop.
    The expected and counted totals are still returned, so a screen can show what was in play.

    Rows that carry no count are skipped, not zeroed: an uncounted envelope is not a tied-out one.
    """
    rs = [r for r in (rows or []) if has_actual(r)]
    if not rs:
        return None
    expected = counted = 0.0
    refused = []
    for r in rs:
        rv = row_variance(r) or {}
        expected = round(expected + _f(rv.get("declared")), 2)
        counted = round(counted + _f(rv.get("actual")), 2)
        if rv.get("comparable") is False:
            refused.append(rv)
    out = {"expected": expected, "counted": counted,
           "counted_rows": len(rs), "not_comparable_rows": len(refused)}
    if refused:
        out.update({"variance": None, "status": NOT_COMPARABLE, "comparable": False,
                    "reason": refused[0].get("reason")})
        return out
    cf = count_fields(expected, counted)
    out.update({"variance": cf["variance"], "status": cf["status"], "comparable": True,
                "reason": None})
    return out


# ══════════════════════════════════════════════════════════════════════════════════════════════════
# WHAT A DISPOSITION IS SCORED AGAINST — ONE HOME (owner report 2026-12-05)
# ══════════════════════════════════════════════════════════════════════════════════════════════════
# The owner's words: *"Rajiv just tried to update the cash at 5135 before picking up and corrected
# the amount but the share did not correct the amount and it took around 668 as it was showing
# earlier and went to the management step"*.
#
# WHAT WAS ACTUALLY WRONG, MEASURED ON THE LIVE ROWS BEFORE TOUCHING THE CODE (2026-12-05, house
# org, read-only). Eight envelopes were opened and counted between 23:02 and 23:09 UTC and then
# handed to management. Every count LANDED. What the hand-over then stored as the figure to score it
# against was the WHOLE DECLARED DRAWER:
#
#     B-196 · 12-01   envelope $661.84   counted $370.00   stored expected $1,340.00   FLAGGED
#     B-196 · 12-02   envelope $380.40   counted $373.00   stored expected $1,606.00   FLAGGED
#     B-196 · 12-03   envelope $300.69   counted $300.00   stored expected $1,200.00   FLAGGED
#     B-196 · 11-30   envelope $274.52   counted $268.00   stored expected   $715.00   FLAGGED
#     B-652 · 12-01   envelope $288.19   counted $245.00   stored expected $1,326.00   FLAGGED
#     B-652 · 12-02   envelope  $11.00   counted  $11.00   stored expected   $380.47   FLAGGED
#     B-652 · 12-03   envelope $139.23   counted $140.00   stored expected $1,071.00   flag n/a
#     B-652 · 11-30   envelope  $20.00   counted  $25.00   stored expected   $321.00   FLAGGED
#
# Seven of eight hand-overs were flagged as a mismatch, and not one of them was one: the gap is the
# bill-payment cash, which is collected on the OTHER screen, plus the POS-versus-declared netting
# gap the basis gate already exists to refuse.
#
# THE CLASS, NOT THE INSTANCE (CLAUDE.md, "A fix is a DESIGN fix or it is not a fix). The instance is
# "the hand-over at 5135 showed the old amount". The class is:
#
#   **"WHAT IS THIS ENVELOPE'S EXPECTED CASH" HAD TWO ANSWERS, AND THE ONE THE DISPOSITION USED WAS
#   NOT THE ENVELOPE'S.** The read path (`row_variance`, the pickup list, the accountability board's
#   chips) answers it from the envelope's own mig-034 `amount` with its mig-1039 basis. The WRITE
#   path (`_record_deposit_impl`) never read the envelope row at all: it re-derived a store-day
#   drawer total from `daily_closing`. Two paths answering one question, which is the duplicate
#   defect the index rules forbid — and the one that moved was the one a human reads as an
#   accusation.
#
# So the figure is a FUNCTION of the envelope row, dereferenced by every writer of a disposition,
# and the basis gate that already guards the read path guards the write path through the same home.
# A count recorded on the envelope is the correction; this is what makes it reach the next step.
#
# 💰 MOVES NO MONEY. `deposit_matched` / `deposit_flagged` are review flags; no payout, ledger or
# cash-position figure reads anything added here (the money gate stays `outflow_amount`, above).
#
# PURE: rows in, dicts out. Proof: backend/harness_cash_pickup.py §14. Index §48.9.

#: Where a disposition's expected figure came from. VALUES, so no caller spells one.
EXPECTED_FROM_ENVELOPE = "envelope_amount"
EXPECTED_ENVELOPE_ABSENT = "envelope_absent"

#: The tolerance a deposit/hand-over is matched within — the pre-existing $1.00 of the deposit
#: writer, kept to the cent so this change moves no verdict it should not. House POLICY, not a
#: tenant's vocabulary.
DISPOSITION_TOLERANCE = 1.0


def disposition_expected(row, table=None):
    """PURE — THE ONE HOME for the figure a deposit or hand-over of this envelope is scored against.

    `row` is the pickup row (`cash_pickup` / `billpay_pickup`) as read; `table` names which, so the
    basis comes from `billpay_netting.pickup_amount_basis_for` exactly as it does on the read path
    and the bill-pay sibling is never refused for lacking a column it has no reason to have.

    Returns {amount, amount_basis, comparable, reason, source, counted}:

      · `amount` is the envelope's OWN expected cash — `amount`, the mig-034 snapshot the pickup
        list offered and the board's chips already score against. Never a store-day drawer total:
        the drawer includes the bill-payment cash collected on the other screen, so scoring a bag
        against it reports a shortage equal to money that is not missing.
      · `amount` is None where the row carries no snapshot at all — absence, never 0.00, which
        would read as "the envelope was expected to be empty".
      · `comparable` / `reason` are `billpay_netting`'s judgement, through the same gate
        `gate_on_basis` applies to the DM's count. Nothing is decided here.
      · `counted` is the count already recorded on the envelope (None where none is), so a caller
        can offer the correction instead of asking for the figure again.
      · `source` says which of the two states produced this, so a reply can be honest about it.
    """
    r = row or {}
    if not r:
        return {"amount": None, "amount_basis": None, "comparable": False,
                "reason": "no pickup row for this envelope, so it has no expected figure",
                "source": EXPECTED_ENVELOPE_ABSENT, "counted": None}
    from . import billpay_netting as _bn
    basis = _bn.pickup_amount_basis_for(table, r.get("amount_basis"))
    raw = r.get("amount")
    amount = None if raw is None or str(raw).strip() == "" else round(_f(raw), 2)
    comparable = bool(_bn.count_comparable(basis)) and amount is not None
    reason = None
    if amount is None:
        reason = "the envelope carries no expected figure, so nothing can be scored against it"
    elif not comparable:
        reason = _bn.count_incomparable_reason(basis)
    return {"amount": amount,
            "amount_basis": (str(basis).strip().lower() if str(basis or "").strip() else None),
            "comparable": comparable, "reason": reason, "source": EXPECTED_FROM_ENVELOPE,
            "counted": (round(_f(r.get("actual_picked_amount")), 2) if has_actual(r) else None)}


def disposition_match(expected, received, tolerance=DISPOSITION_TOLERANCE):
    """PURE: the match verdict for one disposition — {matched, flagged, variance, comparable,
    reason}, in the stored vocabulary (`deposit_matched` / `deposit_flagged`).

    REFUSES RATHER THAN ACCUSES. `matched` is None and `flagged` is False whenever the question
    cannot be asked: no figure received (not recorded is not a shortage), no expected figure, or an
    expected figure on a basis `billpay_netting` will not compare with a count of the whole
    envelope. A refused comparison must never land as `flagged = True` — that is the live defect
    above, where seven true hand-overs were marked mismatched — and it must never land as
    `matched = True` either, which would read as "it tied out".
    """
    exp = expected or {}
    amount = exp.get("amount")
    got = None if received is None or str(received).strip() == "" else round(_f(received), 2)
    if got is None or amount is None or not exp.get("comparable"):
        return {"matched": None, "flagged": False, "variance": None,
                "comparable": bool(exp.get("comparable")) and amount is not None,
                "reason": (exp.get("reason") if amount is None or not exp.get("comparable")
                           else "no figure was recorded for this disposition")}
    variance = round(got - amount, 2)
    matched = abs(variance) <= _f(tolerance)
    return {"matched": matched, "flagged": not matched, "variance": variance,
            "comparable": True, "reason": None}


# ── WHAT A SUMMARY OF A PICKUP SAYS (the other half of the same report) ─────────────────────────
# "the share did not correct the amount". The pickup confirmation's email/WhatsApp summary listed
# `amount` per envelope and totalled it, so an envelope the DM had just opened and counted was
# announced to management at the figure the count replaced. The count is the better evidence — the
# bag was opened and the money in it was counted — so a summary that omits it is reporting the guess
# over the measurement. Both figures are reported, because they answer different questions, and the
# one that was COUNTED is named as such.

def reported_figures(item):
    """PURE: what a human-facing summary must say about one envelope —
    {declared, counted, figure, counted_wins}.

    `declared` is the snapshot the screen offered; `counted` is the DM's recorded count or None;
    `figure` is the count where one was recorded and the snapshot otherwise. Accepts either wire
    shape (`amount`/`cash` for the snapshot, `actual_amount`/`actual_picked_amount` for the count)
    through the same rules the writers use, so a summary can never disagree with what was stored.
    """
    it = dict(item or {})
    declared = round(_f(it.get("amount") if it.get("amount") is not None else it.get("cash")), 2)
    probe = dict(it)
    if "actual_picked_amount" not in probe and "actual_amount" in probe:
        probe["actual_picked_amount"] = probe.get("actual_amount")
    counted = round(_f(probe.get("actual_picked_amount")), 2) if has_actual(probe) else None
    # `figure` DEREFERENCES the collected home (owner report 2026-12-07) rather than asking the
    # pickup count alone: a figure the DM recorded at the deposit door is just as much "what was
    # collected", and reporting the declaration over it is what made the share say 210.00 when
    # Rajiv had recorded 190.00. `counted`/`counted_wins` keep their narrow meaning — the count
    # taken at pickup — because the short/over verdict is still only ever about that.
    col = collected_figures(it)
    return {"declared": declared, "counted": counted,
            "figure": (col["amount"] if col["amount"] is not None else declared),
            "counted_wins": counted is not None,
            "collected_source": col["source"], "collected_measured": col["measured"]}


def reported_total(items):
    """PURE: the totals a pickup summary reports — {declared_total, counted_total, figure_total,
    counted_rows}. `counted_total` is None when nobody counted anything (honest absence, never a
    zero that would read as "the bags were empty"); `figure_total` counts the count where there is
    one and the snapshot where there is not."""
    declared = figure = counted = 0.0
    counted_rows = 0
    for it in items or []:
        f = reported_figures(it)
        declared = round(declared + f["declared"], 2)
        figure = round(figure + f["figure"], 2)
        if f["counted_wins"]:
            counted = round(counted + f["counted"], 2)
            counted_rows += 1
    return {"declared_total": declared, "figure_total": figure,
            "counted_total": (counted if counted_rows else None), "counted_rows": counted_rows}


# ─────────────────────────────────────────────────────────────────────────────────────────────────
# WHAT WAS ACTUALLY COLLECTED — one home, and it asks EVERY door (owner report 2026-12-07).
#
# The owner's words: "when Rajiv updates that he picked up 190 instead of 210 the system still
# captures 210 and the 3 way recon reflects 210 where as the 3 way recon and all related reports
# should show the actual cash picked by the dm or the management … check and fix platform wide."
#
# THE CLASS. "How much cash was actually collected" can be recorded at FOUR doors:
#   1. the DM's count at pickup            `cash_pickup.actual_picked_amount`   (mig 949)
#   2. management's later count            `envelope_count.counted_amount`      (mig 936)
#   3. the deposit / hand-over record      `cash_pickup.deposit_amount`         (mig 089/942)
#   4. the rep's declaration, as the fallback   `cash_pickup.amount` snapshot    (mig 034)
# Every reader asked door 1 alone, through `has_actual`, so a figure entered at any other door
# read as ABSENT and the surface silently fell back to the declaration. MEASURED 2026-12-07:
# 88 `cash_pickup` rows and 55 `billpay_pickup` rows carry a deposit figure and no pickup count —
# $8,992.00 recorded against $12,857.84 reported on the house org, $243.00 against $833.00 on
# Luxelink. B-559 on 2026-11-24 is the row the owner reported: 190.00 recorded, 210.00 reported.
#
# WHY NOT just widen `has_actual`: that predicate guards the SHORT/OVER accusation
# (`row_variance`), which compares a count of the whole bag against the envelope on a comparable
# basis. A deposit is not a count of the bag — the DM may legitimately keep change back, and 5
# live rows carry both figures with different values — so letting it in would invent shortages.
# "What was collected" and "was the bag short" are two questions; this is the first one.
#
# A DECLARATION IS NOT A MEASUREMENT, and `measured` says so on every answer, so no surface can
# print a guess as though somebody had counted it.

COLLECTED_FROM_PICKUP_COUNT = "counted_at_pickup"
COLLECTED_FROM_MGMT_COUNT = "counted_by_management"
COLLECTED_FROM_DEPOSIT = "deposit_record"
COLLECTED_FROM_DECLARED = "declared_envelope"

#: The doors that hold a MEASUREMENT, in the order they answer. A count of the bag outranks a
#: record of what left with it; the DM's count outranks management's later one because the
#: question is what was PICKED UP. A VALUE, so no caller spells the order itself.
COLLECTED_MEASURED_SOURCES = (COLLECTED_FROM_PICKUP_COUNT, COLLECTED_FROM_MGMT_COUNT,
                              COLLECTED_FROM_DEPOSIT)
COLLECTED_SOURCES = COLLECTED_MEASURED_SOURCES + (COLLECTED_FROM_DECLARED,)

#: What each door is called in a sentence a DM reads.
COLLECTED_SOURCE_PHRASE = {
    COLLECTED_FROM_PICKUP_COUNT: "counted at pickup",
    COLLECTED_FROM_MGMT_COUNT: "counted by management",
    COLLECTED_FROM_DEPOSIT: "recorded on the deposit",
    COLLECTED_FROM_DECLARED: "declared, never counted",
}


def _recorded(v):
    """PURE: is there a figure here at all? A stored 0 IS a measurement (an empty bag is a fact
    somebody recorded); None, absent and blank are not. The same rule `has_actual` applies, so a
    figure counts as recorded at every door on identical terms."""
    return v is not None and str(v).strip() != ""


def has_deposit(row):
    """PURE: does this pickup row carry a recorded deposit / hand-over figure? (mig 089/942)"""
    return _recorded((row or {}).get("deposit_amount"))


def _collected_doors(row, mgmt_counted=None):
    """PURE: {source: value} for every door that actually holds a figure on this row. Accepts both
    wire shapes — the stored row (`actual_picked_amount`) and the list endpoints' own spelling
    (`actual_amount`) — through the same rules the writers use."""
    r = dict(row or {})
    if "actual_picked_amount" not in r and "actual_amount" in r:
        r["actual_picked_amount"] = r.get("actual_amount")
    doors = {}
    if _recorded(r.get("actual_picked_amount")):
        doors[COLLECTED_FROM_PICKUP_COUNT] = round(_f(r.get("actual_picked_amount")), 2)
    if _recorded(mgmt_counted):
        doors[COLLECTED_FROM_MGMT_COUNT] = round(_f(mgmt_counted), 2)
    if _recorded(r.get("deposit_amount")):
        doors[COLLECTED_FROM_DEPOSIT] = round(_f(r.get("deposit_amount")), 2)
    return doors


def collected_declared(row):
    """PURE: the envelope's own declared figure, or None where the row carries none — the mig-034
    snapshot (`amount`, or `cash` in the list endpoints' wire shape). NEVER 0.0 for absence."""
    r = row or {}
    raw = r.get("amount") if _recorded(r.get("amount")) else r.get("cash")
    return round(_f(raw), 2) if _recorded(raw) else None


def collected_figures(row, mgmt_counted=None):
    """PURE — THE ONE HOME for "how much cash was actually collected on this envelope".

    Returns {amount, source, measured, counted, mgmt_counted, deposited, declared, label}.
    `amount` is the first door in `COLLECTED_MEASURED_SOURCES` that holds a figure, and the
    declaration where none does; `measured` is False in exactly that case and `source` names the
    door either way, so a caller can show WHERE the figure came from instead of implying a count
    nobody took. `amount` is None only when the row holds no figure anywhere — absence, never 0.00.

    `mgmt_counted` is management's own later count for this envelope (`envelope_count.
    counted_amount`, mig 936) where the caller has it; the argument keeps this function pure and
    keeps the cross-table read at the caller, which already knows that row's key.
    """
    doors = _collected_doors(row, mgmt_counted)
    declared = collected_declared(row)
    source = next((s for s in COLLECTED_MEASURED_SOURCES if s in doors), COLLECTED_FROM_DECLARED)
    amount = doors[source] if source in doors else declared
    shown = declared if amount is None else amount
    label = (f"${shown:,.2f} {COLLECTED_SOURCE_PHRASE[source]}" if shown is not None
             else f"no figure recorded, and nothing was {COLLECTED_SOURCE_PHRASE[source]}")
    # MAY this collected figure be SUBTRACTED from the declared one? Only where the envelope's
    # stored basis is on the same footing as a count of the whole bag — `billpay_netting.
    # count_comparable` is the one home for that, and nothing is decided here. The gate covers the
    # COMPARISON only: the money was collected either way, so `amount` is never withheld over it.
    from . import billpay_netting as _bn
    comparable = bool(_bn.count_comparable((row or {}).get("amount_basis")))
    return {"amount": amount, "source": source, "measured": source != COLLECTED_FROM_DECLARED,
            "counted": doors.get(COLLECTED_FROM_PICKUP_COUNT),
            "mgmt_counted": doors.get(COLLECTED_FROM_MGMT_COUNT),
            "deposited": doors.get(COLLECTED_FROM_DEPOSIT),
            "declared": declared, "label": label, "comparable": comparable}


def collected_total(rows, mgmt_by_key=None, key_fn=None):
    """PURE: the totals a surface reports for "what was collected" —
    {collected_total, measured_total, declared_total, measured_vs_declared, measured_rows,
     unmeasured_rows, by_source}.

    `collected_total` is the collected figure of every row (the measurement where there is one, the
    declaration where there is not). `measured_total` and `measured_vs_declared` cover ONLY the
    rows somebody actually measured, because a difference computed over declarations compares a
    figure with itself and reads as a clean $0.00 — the agreement-manufacturing defect this
    module's own §23p note already names. Every total is None over an empty set: absence, never a
    zero that would read as "the bags were empty".
    """
    rows = list(rows or [])
    collected = measured = declared_all = 0.0
    comparable_measured = comparable_declared = 0.0
    measured_rows = unmeasured_rows = comparable_rows = incomparable_rows = 0
    by_source = {s: 0 for s in COLLECTED_SOURCES}
    for r in rows:
        mc = None
        if mgmt_by_key and key_fn:
            mc = mgmt_by_key.get(key_fn(r))
        f = collected_figures(r, mc)
        by_source[f["source"]] += 1
        if f["declared"] is not None:
            declared_all = round(declared_all + f["declared"], 2)
        if f["amount"] is not None:
            collected = round(collected + f["amount"], 2)
        if f["measured"]:
            measured_rows += 1
            measured = round(measured + (f["amount"] or 0.0), 2)
            # THE DIFFERENCE IS BASIS-GATED (see `collected_figures`): a whole-bag figure minus a
            # NETTED envelope is the netting wearing a variance's clothes. A refused row still
            # counts as collected and is reported as `incomparable_rows`, never dropped in silence.
            if f["comparable"]:
                comparable_rows += 1
                comparable_measured = round(comparable_measured + (f["amount"] or 0.0), 2)
                comparable_declared = round(comparable_declared + (f["declared"] or 0.0), 2)
            else:
                incomparable_rows += 1
        else:
            unmeasured_rows += 1
    if not rows:
        return {"collected_total": None, "measured_total": None, "declared_total": None,
                "measured_vs_declared": None, "measured_rows": 0, "unmeasured_rows": 0,
                "incomparable_rows": 0, "by_source": by_source}
    return {"collected_total": collected, "declared_total": declared_all,
            "measured_total": (measured if measured_rows else None),
            "measured_vs_declared": (round(comparable_measured - comparable_declared, 2)
                                     if comparable_rows else None),
            "measured_rows": measured_rows, "unmeasured_rows": unmeasured_rows,
            "incomparable_rows": incomparable_rows, "by_source": by_source}
