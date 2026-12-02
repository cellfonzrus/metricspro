"""WHAT TIER AM I ON, AND HOW MANY MORE BOXES TO THE NEXT ONE (index §COMMCALC-88).

OWNER ASK (Sanjot, 2026-12-02), verbatim: *"in teh system what the targets wil be based on tier
1 2 and 3 to make it easy for the reps to understand."*

A rep cannot act on a multiplier they are told about after the month closes. This module answers
three questions for ONE rep, at any point in the month: what their own figure is, which band that
puts them in, and HOW MANY MORE BOXES would reach the next band. It answers the same three for the
accessory ladder in accessory dollars per box.

★ THE LADDER IS THE PLAN'S OWN TIER ROWS, DEREFERENCED — NEVER A SECOND COPY ★
No threshold, multiplier, percentage or band count is written in this file. Every band comes from
`commcalc.commission_tier` rows the owner typed, read through the SAME module the PAY path reads
them through (`plan_productivity.ratio_rows` / `.select_tier`), so the targets a rep is shown and the
band they are paid on cannot disagree. That is the whole point: a rep-facing "your target is 20
boxes" panel with its own copy of 20 is a lie waiting for the next config edit, and this platform has
already had that defect three times (§19.18).

★ A TENANT WHOSE PLAN HAS NO RATIO TIERS GETS A SURFACE THAT SAYS SO ★ (owner directive 2026-10-30,
§COMMCALC-49.10). `ladder()` returns an EMPTY ladder with basis `no_ratio_tiers`, and the surface
renders "no performance bands are configured" — never LuxeLink's 20/30, never any other tenant's
numbers, never a house default. There is no default ladder in this module and there cannot be one:
`tiers` is positional and required. A ladder is a TENANT'S OWN POLICY, not a platform policy, so the
permitted-house-default carve-out for `device_vocabulary.DEFAULT_BOX_CLASSES` does not reach here.

★ A REP WHOSE HOURS CANNOT BE MEASURED SEES THAT PLAINLY ★ (§COMMCALC-87.4). 12 of LuxeLink's 35
October reps join to no shift row. Their ratio is UNKNOWN, not zero, so `standing()` carries the
`plan_productivity` basis through untouched and `to_next` is None — never a fabricated "you need 7
more boxes" computed off hours nobody recorded. And because an unmeasured rep silently keeps x1.00,
`unmeasured_roster()` names them FOR THEIR MANAGER: 12 of 35 drawing the middle multiplier for free
is a management problem before it is a pay problem (owner, 2026-12-02).

★ A LABEL THAT LIES ABOUT ITS OWN THRESHOLD IS CAUGHT, NOT RENDERED ★
Measured live 2026-12-02: LuxeLink's three productivity rows carried `min_ratio` 0 / 20 / 30 under
labels reading "under 15" / "15 to 24.99" / "25 or more" — the thresholds had been raised and the
labels had not. This surface renders the owner's own label beside the owner's own number, so it would
have shown every rep a target 5 boxes below the one they were paid on. `label_disagreements()` reads
the numbers OUT of the label text and compares them to the row they sit on, the surface reports the
disagreement instead of displaying it, and `harness_rep_tier_targets_lock.py` fails the build if a
caller renders a label without asking. A label is free text, so this is a REPORT, never a rewrite.

PURE — every function takes its config as an argument. The composed answer for a live rep is glued
together by `router.rep_tier_targets`, which dereferences `commission_engine.preview` for the rep's
own measured quantities rather than re-deriving boxes, accessory dollars or hours here. There is
exactly one home for each of those and this is not it.

Proof: `backend/harness_rep_tier_targets.py`. Lock: `backend/harness_rep_tier_targets_lock.py`.
"""
import math
import re

from app.modules.commcalc import plan_productivity as PP

#: The two ladders a plan can carry, told apart exactly as the pay path tells them apart: the
#: PLAN-WIDE ladder (`rule_id IS NULL`, selects `multiplier`) and a RULE'S OWN ladder (`rule_id` set,
#: selects `tier_pct`). Spelled once, here, so a surface cannot invent a third kind.
PLAN_WIDE = "plan_wide"
RULE_SCOPED = "rule_scoped"

#: What a band pays with, per kind. Read rather than branched on in the callers.
PAYS_WITH = {PLAN_WIDE: "multiplier", RULE_SCOPED: "tier_pct"}

#: No ladder at all. The SAME word `plan_productivity` uses, because it is the same fact and a
#: surface comparing two spellings of it would eventually compare them wrongly.
NO_LADDER = PP.NO_RATIO_TIERS

#: Said to a rep, and to their manager, when the plan carries no bands. One home for the words so no
#: surface composes its own explanation of a pay decision.
NO_LADDER_MESSAGE = ("No performance bands are configured on this commission plan, so there is no "
                     "tier target to show and nothing is being re-rated.")

#: Said when the plan HAS bands but this rep could not be measured against them.
NOT_MEASURED_MESSAGE = ("Your figure for this month could not be measured, so no tier applies and "
                        "your pay was not scaled. This is a data gap, not a performance result.")


def _f(v, default=None):
    return PP._f(v, default)


def _num(v):
    return PP._num_or_none(v)


# ── THE LADDER, READ OFF THE PLAN'S OWN ROWS ──────────────────────────────────────────────────────
def ladder(tiers, *, metric_key, rule_id=None):
    """The ordered bands of ONE ladder, lowest threshold first. PURE.

    `tiers` is POSITIONAL AND REQUIRED and there is no default: a caller that has not been handed
    this plan's own rows must not be able to produce a ladder (§COMMCALC-49.10). An empty or
    ratio-less `tiers` yields `[]`, which every caller must render as NO_LADDER_MESSAGE.

    Band numbering is 1-based and is the ORDER OF THE THRESHOLDS, which is what makes "tier 1, 2 and
    3" in the owner's words a derived fact rather than a stored one: a plan with four bands numbers
    them 1..4 and the surface says so, with no code change.

    Rows are selected through `plan_productivity._ladder_for`, the same helper the pay path uses, so
    a row belonging to another metric or another rule is excluded identically in both.
    """
    rows = PP._ladder_for(tiers or (), metric_key, rule_id=rule_id)
    rows = sorted(rows, key=lambda t: _num(t.get("min_ratio")))
    kind = RULE_SCOPED if rule_id is not None else PLAN_WIDE
    out = []
    for i, t in enumerate(rows):
        out.append({
            "tier": i + 1,
            "kind": kind,
            "min_ratio": _num(t.get("min_ratio")),
            # BOTH payout columns are carried, and neither is defaulted. A plan-wide row's
            # `tier_pct` is genuinely None and a rule row's `multiplier` is the NOT-NULL 1 the count
            # ladder left behind; the surface reads `PAYS_WITH[kind]` rather than guessing.
            "multiplier": _num(t.get("multiplier")),
            "tier_pct": _num(t.get("tier_pct")),
            "label": (str(t.get("label")) if t.get("label") is not None else None),
            "ratio_metric": (str(t.get("ratio_metric") or "").strip().lower() or None),
        })
    return out


def ladder_metric(ladder_rows, metrics):
    """The metric DEFINITION a ladder is measured in, or None. PURE.

    Taken from `commcalc.plan_ratio_metric` (the org's own vocabulary with the house floor), never
    from the ladder rows, because a row names a metric KEY and only the vocabulary says what the key
    MEANS — which quantity over which quantity, at which scale.
    """
    keys = {r.get("ratio_metric") for r in (ladder_rows or ()) if r.get("ratio_metric")}
    key = next(iter(keys)) if len(keys) == 1 else None
    return (metrics or {}).get(key) if key else None


# ── WHERE THIS REP STANDS, AND WHAT THE NEXT BAND COSTS ───────────────────────────────────────────
def standing(ladder_rows, measurement):
    """`{basis, value, tier, current, next, to_next_ratio, message}` for ONE rep. PURE.

    `measurement` is a `plan_productivity.measure()` result — passed in whole, so the BASIS this
    surface shows is the same object the pay path banded on and cannot drift from it.

    `tier` / `current` are None on every non-measuring basis, and `to_next_ratio` is None whenever
    there is nothing honest to put there. **Nothing is ever estimated in place of a measurement**: a
    rep with no schedule row is told their figure could not be measured, not told they need N more
    boxes against hours nobody recorded.
    """
    rows = list(ladder_rows or ())
    if not rows:
        return {"basis": NO_LADDER, "value": None, "tier": None, "current": None, "next": None,
                "to_next_ratio": None, "message": NO_LADDER_MESSAGE}
    m = measurement or {}
    basis, value = m.get("basis"), m.get("value")
    if not PP.basis_is_measured(basis) or value is None:
        return {"basis": basis, "value": None, "tier": None, "current": None,
                # The FIRST band is still named, because "what would I have to reach" is answerable
                # even when "where am I" is not, and a rep with a data gap still deserves the target.
                "next": rows[0], "to_next_ratio": None,
                "message": (m.get("reason") or NOT_MEASURED_MESSAGE)}
    # ★ THE BAND IS CHOSEN BY THE PAY PATH'S OWN SELECTOR, NEVER BY A COMPARISON HERE ★
    # `select_tier` is the function that decides which band a figure lands in for PAY, and
    # `select_next_tier` is its sibling for "what is left to reach". A threshold comparison written
    # in this module would be a second answer to the same question, and the target a rep is shown
    # would eventually disagree with the band that pays them. Enforced by lock check e4.
    # `rows` ARE the band dicts this module built, so the selector hands one of them straight back
    # — there is no mapping step in which a display row and a pay row could come apart.
    cur, _why = PP.select_tier(rows, value, basis)
    nxt, _nwhy = PP.select_next_tier(rows, value, basis)
    if cur is None:
        # Measured, and under every declared band. A real fact with its own word in the pay path.
        return {"basis": PP.BELOW_LOWEST_TIER, "value": value, "tier": None, "current": None,
                "next": rows[0],
                "to_next_ratio": _round_up_gap(rows[0].get("min_ratio"), value),
                "message": PP.REASONS[PP.BELOW_LOWEST_TIER]}
    return {"basis": PP.MEASURED, "value": value, "tier": cur.get("tier"), "current": cur,
            "next": nxt,
            "to_next_ratio": (_round_up_gap(nxt.get("min_ratio"), value) if nxt else None),
            "message": PP.REASONS[PP.MEASURED]}


def _round_up_gap(threshold, value):
    if threshold is None or value is None:
        return None
    return round(max(0.0, float(threshold) - float(value)), 4)


# ── THE ASK, IN THE UNIT THE REP WORKS IN ─────────────────────────────────────────────────────────
def units_for_ratio(target_ratio, denominator, *, scale):
    """The smallest WHOLE numerator that reaches `target_ratio`. PURE, or None when it cannot be said.

    This is the translation that makes the owner's ask actionable: a rep does not control "boxes per
    100 hours", they control BOXES. With 160 scheduled hours and a band at 20 per 100, the ask is
    `ceil(20 * 160 / 100)` = 32 boxes — and `ceil`, never `round`, because 31.2 boxes does not reach
    the band and telling a rep 31 would be telling them a number that does not pay.

    `scale` comes from the metric's own `plan_ratio_metric` row (100 for `boxes_per_100_hours`, 1 for
    `accessory_dollars_per_box`), so the per-100 is config and not an arithmetic literal here.

    Returns None for a denominator that is absent, zero or negative — the §87.4 refusal. A rep with
    no recorded hours has no box target, and a fabricated one would be worse than none.
    """
    den, sc = _num(denominator), _f(scale, None)
    tr = _num(target_ratio)
    if den is None or den <= 0 or sc is None or sc <= 0 or tr is None:
        return None
    return int(math.ceil(round(tr * den / sc, 9)))


def more_units_needed(target_ratio, numerator, denominator, *, scale):
    """How many MORE whole units reach `target_ratio`, or None. PURE.

    The owner's actual question — *"how many more boxes they need to reach the next tier"* — and it
    is deliberately not `units_for_ratio` minus a float: a rep who has written 31 of the 32 boxes
    needs ONE, and subtracting a measured ratio would say 0.8.
    """
    need = units_for_ratio(target_ratio, denominator, scale=scale)
    if need is None:
        return None
    have = _f(numerator, None)
    if have is None:
        return None
    return max(0, need - int(math.floor(have + 1e-9)))


def targets_table(ladder_rows, hour_rows, *, scale):
    """The PDF's "find your scheduled hours" table, DERIVED from the ladder. PURE.

    One row per candidate denominator, one column per band above the first — because the lowest band
    is the floor nobody has to reach. `hour_rows` is the caller's choice of rows to show and has no
    default here either: it is a display choice, and a plan whose reps work 25-hour weeks should not
    be shown LuxeLink's 80-180.
    """
    out = []
    for den in (hour_rows or ()):
        cells = []
        for b in (ladder_rows or ()):
            if b.get("tier") == 1:
                continue
            cells.append({"tier": b.get("tier"), "min_ratio": b.get("min_ratio"),
                          "multiplier": b.get("multiplier"), "tier_pct": b.get("tier_pct"),
                          "units": units_for_ratio(b.get("min_ratio"), den, scale=scale)})
        out.append({"denominator": den, "bands": cells})
    return out


# ── A LABEL THAT LIES ABOUT ITS OWN THRESHOLD ─────────────────────────────────────────────────────
#: The numbers a band label is allowed to restate. A label is FREE TEXT the owner types, so this
#: compares and REPORTS; it never rewrites one, and it never blocks a payout.
_NUM = re.compile(r"\d+(?:[.,]\d+)?")


def _numbers_in(text):
    out = []
    for tok in _NUM.findall(str(text or "")):
        try:
            out.append(float(tok.replace(",", "")))
        except ValueError:
            continue
    return out


def label_disagreements(tiers):
    """Bands whose LABEL restates a threshold or a payout that its own row does not carry. PURE.

    WHY THIS EXISTS, measured: on 2026-12-02 LuxeLink's three productivity rows carried `min_ratio`
    0 / 20 / 30 under labels reading "under 15" / "15 to 24.99" / "25 or more". The thresholds had
    been raised in place and the labels had not, and the rep-facing surface renders the owner's own
    label — so every rep would have been shown a target five boxes below the one they were paid on.
    A label is the only part of a band a human writes, which is exactly why it is the part that rots.

    THE TEST, STATED EXACTLY, because a looser one would cry wolf on ordinary wording and a tighter
    one would have missed the live defect. A band's LEGITIMATE BOUNDARY NUMBERS are three: its own
    `min_ratio`, the threshold of the band immediately above it (how a floor band is naturally
    worded — "under 20"), and that threshold a hundredth below (the open-top spelling — "20 to
    29.99"). A row is reported when its label mentions NONE of those three AND mentions at least one
    number that is not its own payout in either spelling. So:

      · "x1.00 — 20 to 29.99 boxes" on `min_ratio` 20 → silent (states its own boundary)
      · "x0.75 — under 20 boxes"    on `min_ratio` 0  → silent (states the boundary it bounds against)
      · "x1.00 — 15 to 24.99 boxes" on `min_ratio` 20 → REPORTED (states neither; 15 and 24.99 are
                                                        numbers from a ladder that no longer exists)
      · "Productivity x1.15"        on any row        → silent (states no boundary at all, which is
                                                        not a claim and so cannot be a false one)

    Note what the live defect would have defeated: comparing the label against *any* of the row's own
    figures passes "x1.00 — 15 to 24.99" on a 20.00 row, because the MULTIPLIER in the label matches.
    The number that lies is the THRESHOLD, so the threshold is what is checked.
    """
    out = []
    rows = PP.ratio_rows(tiers or ())
    by_ladder = {}
    for t in rows:
        by_ladder.setdefault((str(t.get("rule_id") or ""), str(t.get("ratio_metric") or "")), []).append(t)
    for _key, group in by_ladder.items():
        ordered = sorted(group, key=lambda x: (_num(x.get("min_ratio")) is None,
                                               _num(x.get("min_ratio")) or 0.0))
        for i, t in enumerate(ordered):
            lbl = t.get("label")
            if not str(lbl or "").strip():
                continue
            nums = set(_numbers_in(lbl))
            if not nums:
                continue
            own_thr = _num(t.get("min_ratio"))
            nxt = _num(ordered[i + 1].get("min_ratio")) if i + 1 < len(ordered) else None
            legit = {v for v in (own_thr, nxt, (round(nxt - 0.01, 6) if nxt is not None else None))
                     if v is not None}
            if nums & legit:
                continue
            pay = {v for v in (_num(t.get("multiplier")), _num(t.get("tier_pct"))) if v is not None}
            # A percentage is typed as 12 and stored as 0.12; accept either spelling of the row's
            # own rate, so "Accessories 12%" on `tier_pct` 0.12 is never read as a claim about a
            # threshold.
            pay |= {round(v * 100, 6) for v in pay if 0 < v < 1}
            if not (nums - pay):
                continue
            out.append({
                "rule_id": t.get("rule_id"), "ratio_metric": t.get("ratio_metric"),
                "min_ratio": own_thr, "multiplier": _num(t.get("multiplier")),
                "tier_pct": _num(t.get("tier_pct")), "label": str(lbl),
                "numbers_in_label": sorted(nums), "boundary_numbers": sorted(legit),
                "reason": ("This band's label states no boundary of the band it sits on — neither "
                           "its own threshold nor the one above it — so the target a rep is shown "
                           "and the number they are paid on disagree. Re-word the label under "
                           "Commission Plans; the payout itself is unaffected."),
            })
    return out


# ── THE MANAGER'S HALF: WHO COULD NOT BE MEASURED ─────────────────────────────────────────────────
def unmeasured_roster(rep_standings):
    """The reps a ladder could not measure, for their MANAGER. PURE.

    Owner, 2026-12-02: *"the surface must make a rep's unmeasured state visible to their manager
    too"* — 12 of 35 silently drawing x1.00 is a management problem before it is a pay problem. This
    is the same `reps_not_measured` fact the pay run already reports, re-shaped for a roster view and
    counted so the share is visible at a glance; it is not a second measurement of it.
    """
    rows, measured, by_basis = [], 0, {}
    for s in (rep_standings or ()):
        st = (s or {}).get("standing") or {}
        basis = st.get("basis")
        by_basis[basis] = by_basis.get(basis, 0) + 1
        if PP.basis_is_measured(basis):
            measured += 1
            continue
        if basis == NO_LADDER:
            continue
        rows.append({"rep": s.get("rep"), "store": s.get("store"), "market": s.get("market"),
                     "basis": basis, "reason": st.get("message"),
                     # What a manager acts on: an unmeasured rep who SOLD is the urgent one, because
                     # they are the one being paid an unearned multiplier.
                     "boxes": (s.get("quantities") or {}).get("boxes"),
                     "scheduled_hours": (s.get("quantities") or {}).get("scheduled_hours")})
    total = len(rep_standings or ())
    return {"reps": rows, "count": len(rows), "measured": measured, "total": total,
            "by_basis": by_basis,
            "message": (None if not rows else
                        f"{len(rows)} of {total} reps could not be measured against this plan's "
                        f"performance bands, so their pay was not scaled and they were neither "
                        f"rewarded nor penalised by it. Each is named with the reason.")}
