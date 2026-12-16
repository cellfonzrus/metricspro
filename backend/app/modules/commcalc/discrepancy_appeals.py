"""Commission Discrepancy hub — APPEAL STATE on discrepancy rows (owner directive 2026-09-03).

The owner's ask, verbatim: "new tile for Commission Discrepancy which will include any reports or
query for the commission not received and the appeals which need to be done."

WHAT THIS IS: a MINIMAL appeal state machine layered onto the EXISTING
commcalc.discrepancy_results rows (mig 312 canonical DDL; appeal columns added by mig 946) so
management can mark a commission-not-received row "appeal filed / appeal won / written off" with
who/when. It deliberately does NOT create a second discrepancy store, a second recon engine, or a
second claims pipeline (duplicate-check build gate):

  · The rows THEMSELVES stay the two existing engines' output (discrepancy_engine source='boost',
    ma_recon source='ma') — this module never inserts or recomputes a discrepancy, it only
    annotates appeal state onto rows the engines already wrote. Ingest/compute stay separate from
    the human appeal workflow (money posture: nothing here touches expected/received/gap).
  · The DENIED-appeal claw-back pipeline (mig 098 appeal_recovery/appeal_claim, the /recovery/*
    module) is a DIFFERENT lifecycle — asset-ledger denials chased as weekly carrier claim
    batches — and is REUSED as-is: the Commission Discrepancy hub links its open-claims chase
    list, it does not re-derive it.

Everything in this file is PURE (stdlib only) and proven DB-free in
backend/harness_discrepancy_appeals.py: the transition truth table, the patch builder (who/when
stamps), the period-range spelling expansion, and the summary bucketing. The two thin endpoints in
router.py (`GET /discrepancy-appeals`, `PATCH /discrepancy-appeals/{row_id}`) only run queries and
delegate every decision here.

STATES (NULL / '' = no appeal activity — the honest default on every engine-written row):
    ''            --file-->  appeal_filed        (an appeal has been submitted to the carrier/MA)
    ''            ---------> written_off         (management decides not to chase it)
    appeal_filed  --------->  appeal_won         (the carrier paid / credited after the appeal)
    appeal_filed  --------->  appeal_denied      (the carrier rejected the appeal)
    appeal_filed  --------->  written_off        (abandoned mid-appeal)
    appeal_denied --------->  appeal_filed       (re-appeal) | written_off
    written_off   --------->  appeal_filed       (reopened — write-off was premature)
    any state     --------->  ''                 (undo/clear — a mis-click must be reversible)

RULE TWO: no carrier/tenant names anywhere here; states are workflow words, not carrier words.
"""
import calendar as _calendar

# ── The state machine ─────────────────────────────────────────────────────────────────────────────
# '' is the canonical "no appeal state" spelling (stored as NULL). Order = display order.
APPEAL_STATES = ("appeal_filed", "appeal_won", "appeal_denied", "written_off")

ALLOWED_TRANSITIONS = {
    "": ("appeal_filed", "written_off"),
    "appeal_filed": ("appeal_won", "appeal_denied", "written_off", ""),
    "appeal_denied": ("appeal_filed", "written_off", ""),
    "appeal_won": ("",),
    "written_off": ("appeal_filed", ""),
}

MAX_NOTE_LEN = 2000


def normalize_state(value):
    """None/NULL/whitespace -> ''; known state -> itself; anything else raises ValueError."""
    s = str(value or "").strip().lower()
    if s in ("", "none", "null"):
        return ""
    if s not in APPEAL_STATES:
        raise ValueError(f"unknown appeal state {value!r} — one of {', '.join(APPEAL_STATES)} or empty to clear")
    return s


def validate_transition(current, new):
    """PURE. Returns (current, new) normalized, or raises ValueError with the human reason.
    A no-op (same state) is rejected too — the caller should not stamp who/when for nothing."""
    cur = normalize_state(current)
    nxt = normalize_state(new)
    if nxt == cur:
        raise ValueError(f"row is already in state {cur or '(no appeal)'!r}")
    if nxt not in ALLOWED_TRANSITIONS.get(cur, ()):
        cur_h = cur or "(no appeal)"
        nxt_h = nxt or "(no appeal)"
        raise ValueError(f"cannot go from {cur_h!r} to {nxt_h!r}")
    return cur, nxt


def apply_appeal(current, new, note, actor, now_iso):
    """PURE. Validate the transition and build the row PATCH dict (the only fields the appeal
    workflow may touch — never expected/received/gap/status). Clearing back to '' resets the
    appeal fields to NULL entirely (the row returns to pristine engine output)."""
    _, nxt = validate_transition(current, new)
    if nxt == "":
        return {"appeal_status": None, "appeal_note": None, "appealed_by": None, "appealed_at": None}
    note_s = str(note or "").strip()[:MAX_NOTE_LEN] or None
    # WHO: the router's `_caller_uid` (a UUID or None). None stays None — the database's own "unknown";
    # never a sentinel string (index §19.34). The hub shows "system" for it.
    actor_s = str(actor or "").strip()[:200] or None
    return {"appeal_status": nxt, "appeal_note": note_s,
            "appealed_by": actor_s, "appealed_at": str(now_iso)}


def allowed_next(current):
    """The states a row may move to from `current` (drives the hub's action buttons)."""
    return list(ALLOWED_TRANSITIONS.get(normalize_state(current), ()))


# ── Period-range expansion (spelling-agnostic, the _pvariants doctrine) ───────────────────────────
MAX_RANGE_MONTHS = 36


def parse_month(period):
    """'2026-04' | 'April 2026' -> (2026, 4). Raises ValueError on anything else (strict — never
    leniently mapped to January; same posture as router._pvariants)."""
    p = str(period or "").strip()
    if len(p) >= 7 and p[:4].isdigit() and p[4] == "-" and p[5:7].isdigit():
        yr, mo = int(p[:4]), int(p[5:7])
    else:
        parts = p.split()
        names = {m.lower(): i for i, m in enumerate(_calendar.month_name) if m}
        if len(parts) == 2 and parts[0].lower() in names and parts[1].isdigit():
            yr, mo = int(parts[1]), names[parts[0].lower()]
        else:
            raise ValueError(f"not a month period: {period!r} (use YYYY-MM)")
    if not (1 <= mo <= 12 and 2000 <= yr <= 2100):
        raise ValueError(f"month period out of range: {period!r}")
    return yr, mo


def month_spellings(yr, mo):
    """Both stored spellings of one month: ['2026-04', 'April 2026']."""
    return [f"{yr:04d}-{mo:02d}", f"{_calendar.month_name[mo]} {yr}"]


def period_range_variants(period_from, period_to):
    """PURE. Every stored spelling of every month in [period_from, period_to] inclusive — the
    `.in_('period', …)` list for a date-range query over the spelling-mixed period column.
    Missing side defaults to the other side (single-month). Raises ValueError on a reversed or
    over-long (> MAX_RANGE_MONTHS) range."""
    pf = str(period_from or "").strip() or str(period_to or "").strip()
    pt = str(period_to or "").strip() or pf
    if not pf:
        raise ValueError("period_from (YYYY-MM) is required")
    y0, m0 = parse_month(pf)
    y1, m1 = parse_month(pt)
    n = (y1 - y0) * 12 + (m1 - m0) + 1
    if n < 1:
        raise ValueError("period_from is after period_to")
    if n > MAX_RANGE_MONTHS:
        raise ValueError(f"period range too long (max {MAX_RANGE_MONTHS} months)")
    # the months themselves come from THE one enumeration (account/_period.month_range, 2026-09-25);
    # this module keeps only its strict parse and its two-spelling expansion
    from app.modules.account import _period as _pd
    out = []
    for name in _pd.month_range(f"{y0:04d}-{m0:02d}", f"{y1:04d}-{m1:02d}"):
        mo, yy = _pd.parse_period(name)
        out.extend(month_spellings(yy, mo))
    return out


# ── Summary bucketing (the hub's headline cards) ──────────────────────────────────────────────────
NO_RULE_TEXT = "no business rule configured"   # ma_recon's literal honest-absence marker (mig 312)


def _f(v):
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def summarize_appeals(rows):
    """PURE. Bucket discrepancy rows for the hub's cards. Evidence-first: the 'no_rule' bucket
    counts rows whose engines explicitly said 'no business rule configured' (never inferred).
    Appeal buckets key on appeal_status ('' bucket = 'none'). gap totals are rounded once."""
    by_appeal = {}
    open_gap = 0.0
    open_count = 0
    no_rule_count = 0
    for r in rows:
        st = str(r.get("appeal_status") or "").strip() or "none"
        b = by_appeal.setdefault(st, {"count": 0, "gap": 0.0})
        b["count"] += 1
        b["gap"] += _f(r.get("gap"))
        if (r.get("status") or "") == "open":
            open_count += 1
            open_gap += _f(r.get("gap"))
        blob = f"{r.get('notes') or ''} {r.get('rule_reason') or ''}".lower()
        if NO_RULE_TEXT in blob:
            no_rule_count += 1
    for b in by_appeal.values():
        b["gap"] = round(b["gap"], 2)
    return {"by_appeal": by_appeal, "open_count": open_count,
            "open_gap": round(open_gap, 2), "no_rule_count": no_rule_count,
            "total_rows": len(rows)}


# ═══ "WHAT IS PENDING AN APPEAL" — ONE HOME, TWO TABLES (owner ask 2026-12-15) ═════════════════════
#
# OWNER ASK, verbatim: *"All of these must end up in the appeals report generated everyday of what
# has been pending under these flags"* — said of the commission-discrepancy findings.
#
# ★ THE STRUCTURAL PROBLEM THIS SOLVES, STATED ONCE SO NOBODY RE-DERIVES IT.
# The appeal STATE MACHINE above is already one home for two tables: migration 947 put four appeal
# columns on `commcalc.discrepancy_results` and migration 1060 put the BYTE-IDENTICAL four on
# `commcalc.flags`, which is why `apply_appeal` patches both and `harness_appeal_one_machine_lock.py`
# fails the build if a second machine appears. But "WHAT IS PENDING" had no home at all: the hub
# endpoint read `discrepancy_results` only, the withholding report read `flags` of ONE type only, and
# a daily report of "everything pending under these flags" spans both. Writing a third reader to
# answer it is the duplicate defect the index rules forbid, so the ANSWER lives here, beside the
# machine whose states define it, and both the hub endpoint and the daily report dereference it.
#
# ★ WHAT "PENDING" MEANS, AND WHY — a DECLARATION, not an inference.
# A finding is pending an appeal when nobody has concluded it: either no appeal activity at all, or
# an appeal FILED and not yet answered. `appeal_won`, `appeal_denied` and `written_off` are
# conclusions and are reported as counts, never as pending work. A retired finding (status left
# 'open' — mig 287) is not pending either: its condition has cleared, and a cleared accusation must
# not follow anybody into a daily queue. Both halves of that are stated here rather than re-decided
# per surface, which is how the hub's cards and the mailed file cannot disagree.
#
# ★ WHICH FINDINGS COUNT IS THE REGISTRY'S RULING, NEVER THIS MODULE'S.
# `pending_items` reads `is_commission_discrepancy` as `flag_registry.decorate` STAMPED it, and
# RAISES when it is absent. A caller that has not dereferenced the one home cannot get an answer out
# of here — the un-wiring CLAUDE.md records as having happened three times fails loudly instead of
# returning a plausible-looking list.

#: The appeal states that mean "still to be worked". '' is the stored NULL.
PENDING_APPEAL_STATES = ("", "appeal_filed")

#: The states that mean somebody has concluded the finding. Derived, so a new state cannot be
#: forgotten here: every state that is not pending is a conclusion, by definition.
CONCLUDED_APPEAL_STATES = tuple(s for s in APPEAL_STATES if s not in PENDING_APPEAL_STATES)

#: The row status (mig 287 / mig 312) a finding must still carry to be worked. A finding whose
#: condition cleared is retired in place and drops out.
ACTIVE_ROW_STATUS = "open"

#: The two shapes a pending item can have, and the table each comes from. A surface shows the kind
#: so a reader can tell a recon row from a detector finding without guessing at the id's type.
ITEM_KINDS = ("discrepancy", "flag")


def is_pending_appeal(appeal_status) -> bool:
    """PURE. Is this appeal state one that still needs working? (See PENDING_APPEAL_STATES.)"""
    return normalize_state(appeal_status) in PENDING_APPEAL_STATES


def _row_is_active(row) -> bool:
    """A finding still in the active queue. A row with NO status at all counts as active: the
    pre-287 shape had no column, and dropping those would silently empty the queue."""
    st = str((row or {}).get("status") or "").strip().lower()
    return st in ("", ACTIVE_ROW_STATUS)


#: THE DRILL-DOWN FIELDS (owner ask 2026-12-16): *"details to be drilled in which store when what
#: phone was sold rep etc all pertinent details"*. Carried THROUGH from whichever row the item came
#: from, never composed here, and ABSENT rather than blank when that table has no such column — a
#: reconciliation row and a detector finding do not carry the same facts, and printing an empty cell
#: for a column that does not exist invites a reader to conclude the value is empty.
DRILL_FIELDS = ("subscriber_id", "customer_plan", "device_model", "activation_date",
                "transaction_date", "order_number", "store_code", "signals", "signal_sentences",
                "line_live_sentence", "ever_live_sentence", "rep_finding_count",
                "store_finding_count")


def _drill(row):
    """PURE. The pertinent details this row actually carries, and only those."""
    return {k: row[k] for k in DRILL_FIELDS if k in (row or {}) and row[k] not in (None, "")}


def _item(kind, row, *, item_id, label, amount, number, device, store, rep, period, detail):
    """The ONE normalized pending-appeal item shape. Both tables fold into this and nothing else."""
    st = normalize_state((row or {}).get("appeal_status"))
    return {
        "drill": _drill(row or {}),
        "item_kind": kind,
        "item_id": str(item_id),
        "appeal_status": st,
        "appeal_state_label": st or "no appeal yet",
        "appeal_note": (row or {}).get("appeal_note") or "",
        "appealed_by": (row or {}).get("appealed_by") or "",
        "appealed_at": (row or {}).get("appealed_at") or "",
        "allowed_next": allowed_next(st),
        "finding": label,
        "amount": amount,
        "mdn": number or "",
        "imei": device or "",
        "store": store or "",
        "rep": rep or "",
        "period": period or "",
        "detail": detail or "",
    }


def _f_or_none(v):
    if v is None or str(v).strip() == "":
        return None
    try:
        return round(float(v), 2)
    except (TypeError, ValueError):
        return None


def discrepancy_item(row):
    """PURE. ONE `commcalc.discrepancy_results` row → the normalized item.

    The money carried is the GAP the engine measured — what it says the carrier still owes. A row
    whose engine said `no business rule configured` carries that sentence as its detail rather than
    an invented reason (evidence-first; the hub's `no_rule` bucket counts the same sentence)."""
    detail = str(row.get("rule_reason") or row.get("notes") or "").strip()
    return _item("discrepancy", row,
                 item_id=row.get("id"),
                 label=str(row.get("comp_type") or "Commission not received").strip(),
                 amount=_f_or_none(row.get("gap")),
                 number=row.get("mdn"), device=row.get("imei"),
                 store=row.get("store"), rep=row.get("rep_username"),
                 period=row.get("period"), detail=detail)


def flag_item(row):
    """PURE. ONE DECORATED `commcalc.flags` row → the normalized item.

    `type_label` and `is_commission_discrepancy` must already be on the row — this reads the
    registry's answer, it does not re-spell it (`flag_registry.decorate`, §COMMCALC-131). The money
    carried is the finding's own `amount`, which for these types is what the detector measured and
    NOT a priced claim: pricing one is `carrier_claim_value`'s job and nothing here does it."""
    if "is_commission_discrepancy" not in row:
        raise ValueError(
            "a flags row reached the pending fold without flag_registry.decorate — the label and the "
            "commission-discrepancy ruling are the registry's and must be dereferenced, never re-spelled")
    return _item("flag", row,
                 item_id=row.get("id"),
                 label=str(row.get("type_label") or row.get("flag_type") or "").strip(),
                 amount=_f_or_none(row.get("amount")),
                 number=row.get("mdn"), device=row.get("imei"),
                 store=row.get("store_address") or row.get("store_code"),
                 rep=row.get("epay_salesperson"),
                 period=row.get("period"),
                 detail=str(row.get("description") or "").strip())


def pending_items(discrepancy_rows=(), flag_rows=()):
    """PURE. THE one answer to *"what is pending an appeal"*, across both tables.

    `flag_rows` must be DECORATED (see `flag_item`) and only the rows the registry ruled IN as
    commission discrepancy are folded — the predicate is the registry's, never this module's.
    Returned worst-money-first so a mailed file leads with the biggest unworked claim; an item with
    no measured amount sorts last rather than as a zero, because nobody measured it.
    """
    items = []
    for r in discrepancy_rows or ():
        if isinstance(r, dict) and _row_is_active(r) and is_pending_appeal(r.get("appeal_status")):
            items.append(discrepancy_item(r))
    for r in flag_rows or ():
        if not isinstance(r, dict):
            continue
        it = flag_item(r)               # raises when the caller skipped the registry
        if r.get("is_commission_discrepancy") and _row_is_active(r) \
                and is_pending_appeal(r.get("appeal_status")):
            items.append(it)
    items.sort(key=lambda i: (i["amount"] is None, -(i["amount"] or 0.0), i["finding"]))
    return items


def summarize_pending(items, *, discrepancy_rows=(), flag_rows=()):
    """PURE. The counts a surface needs so a ZERO IS NEVER READ AS 'nothing is pending'.

    `by_kind` says WHICH HALF ANSWERED — the recon rows, the detector findings, or neither — which
    is the whole point on a tenant where one half raises nothing (owner directive 2026-10-30). The
    concluded counts ride along so "0 pending" can be read beside "and 12 were concluded" rather
    than beside silence.
    """
    by_kind = {k: {"count": 0, "amount": 0.0} for k in ITEM_KINDS}
    unpriced = 0
    for it in items:
        b = by_kind[it["item_kind"]]
        b["count"] += 1
        if it["amount"] is None:
            unpriced += 1
        else:
            b["amount"] += it["amount"]
    for b in by_kind.values():
        b["amount"] = round(b["amount"], 2)
    concluded = {s: 0 for s in CONCLUDED_APPEAL_STATES}
    # NOT IN THE ACTIVE QUEUE — a finding retired in place (mig 287 moved its status off 'open') or a
    # reconciliation row the engine filed under a status of its own. Counted and named rather than
    # dropped, because "0 pending" beside "997 are not in the active queue" is a different sentence
    # from "0 pending" alone, and only one of them can be read as a clean bill of health.
    inactive = 0
    for r in list(discrepancy_rows or ()) + list(flag_rows or ()):
        if not isinstance(r, dict):
            continue
        st = normalize_state(r.get("appeal_status"))
        if st in concluded:
            concluded[st] += 1
        elif not _row_is_active(r):
            inactive += 1
    return {"pending_count": len(items),
            "pending_amount": round(sum(i["amount"] or 0.0 for i in items), 2),
            "unpriced_count": unpriced,
            "by_kind": by_kind,
            "concluded": concluded,
            "inactive_count": inactive}
