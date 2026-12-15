"""WHAT TIER AM I ON, AND HOW MANY MORE BOXES TO THE NEXT ONE (index §COMMCALC-88).

OWNER ASK (2026-12-02), verbatim: *"in teh system what the targets wil be based on tier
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
    """`{basis, value, tier, current, next, to_next_ratio, top, at_top,
    to_top_ratio, to_top_pct, of, message}`. PURE. `of` is how many bands the ladder has, so
    "tier 2" is never shown without its "of 3" — a band number without its denominator is the same
    half-fact as a KPI score of "0". `to_top_pct` is the share of the way to the top band, served so
    that no rep-facing progress bar is computed twice and disagrees with itself.

    ★ `top` / `at_top` / `to_top_ratio` ANSWER THE OWNER'S 2026-12-09 ASK ★ — *"the employee
    dashboard shoudl show them how far they are from reaching teh top tier"*. `top` is
    `plan_productivity.select_top_tier`'s band, never a comparison written here; `at_top` is True
    only for a rep the pay path's own selector put ON that band, and `to_top_ratio` is None whenever
    there is nothing honest to put there — for an unmeasured rep (no figure to measure a distance
    from) and for a rep already at the top (whose distance is not 0, it does not exist). `top` itself
    IS given to an unmeasured rep, because the highest band is a fact about the plan.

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
                "to_next_ratio": None, "top": None, "at_top": None, "to_top_ratio": None,
                "to_top_pct": None, "of": 0, "message": NO_LADDER_MESSAGE}
    m = measurement or {}
    basis, value = m.get("basis"), m.get("value")
    top, _twhy = PP.select_top_tier(rows, value, basis)
    if not PP.basis_is_measured(basis) or value is None:
        return {"basis": basis, "value": None, "tier": None, "current": None,
                # The FIRST band is still named, because "what would I have to reach" is answerable
                # even when "where am I" is not, and a rep with a data gap still deserves the target.
                "next": rows[0], "to_next_ratio": None,
                # …and so is the LAST one. `at_top` stays None rather than False: we do not know
                # whether they are on it, and False would be an assertion we cannot make.
                "top": top, "at_top": None, "to_top_ratio": None, "to_top_pct": None,
                "of": len(rows),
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
                "top": top, "at_top": False,
                "to_top_ratio": _round_up_gap((top or {}).get("min_ratio"), value),
                "to_top_pct": _top_share(top, value), "of": len(rows),
                "message": PP.REASONS[PP.BELOW_LOWEST_TIER]}
    _at_top = bool(top) and cur.get("tier") == top.get("tier")
    return {"basis": PP.MEASURED, "value": value, "tier": cur.get("tier"), "current": cur,
            "next": nxt,
            "to_next_ratio": (_round_up_gap(nxt.get("min_ratio"), value) if nxt else None),
            "top": top, "at_top": _at_top,
            # NOT 0.0 for a rep already there: a distance of zero reads as a target they have yet to
            # hit. They have no distance to the top, which is a different fact and is spelled None.
            "to_top_ratio": (None if _at_top else _round_up_gap((top or {}).get("min_ratio"), value)),
            "to_top_pct": (1.0 if _at_top else _top_share(top, value)),
            "of": len(rows),
            "message": PP.REASONS[PP.MEASURED]}


def _top_share(top, value):
    """How far along to the TOP band, 0..1, or None when it cannot be said. PURE.

    A progress bar is the one thing a rep-facing surface is most tempted to work out for itself, and
    the moment two surfaces do it they disagree about what "nearly there" means. It lives here, with
    the band it is a share of. A single-band ladder has a top threshold of 0 and nothing to climb, so
    a measured rep on it is simply ALL the way there — not a division by zero, and not 0%.
    """
    thr, val = _num((top or {}).get("min_ratio")), _num(value)
    if thr is None or val is None:
        return None
    if thr <= 0:
        return 1.0
    return round(min(1.0, max(0.0, val / thr)), 4)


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


# ── WHAT TIER AM I ON, IN WORDS — THE ONE HOME FOR THE ANSWER NINE SURFACES WERE GUESSING ────────
#: The THREE answers, because there are three cases and no surface may decide which it is in.
DISPLAY_BANDS = "bands"          # a plan tenant with ratio ladders: one band per ladder
DISPLAY_KPI = "kpi"              # a KPI-tiered tenant: the stored `tier` IS a score, shown as one
DISPLAY_NO_LADDER = "no_ladder"  # a plan tenant with no ladders: SAID SO, never a number

#: The `tier_source` a PLAN-mode `rep_commissions` row carries. Spelled once, and deliberately the
#: same literal `payout_slice_evidence.PLAN_MODE_TIER_SOURCE` already uses for the same fact.
PLAN_TIER_SOURCE = "plan"

#: Said when the plan tenant's stored `tier` is asked to stand in for a score it never was.
NOT_A_SCORE_MESSAGE = (
    "This commission plan does not score reps out of a total, so there is no percentage to show. "
    "The bands below are what the plan actually pays on.")

NO_BANDS_BADGE = "No bands"

#: WHAT A QUANTITY IS CALLED IN A SENTENCE, for the one home that composes those sentences.
#:
#: These keys are SCHEMA keys — `plan_productivity.RATIO_NUMERATORS` / `.RATIO_DENOMINATORS`, the
#: allowlist of quantities this engine can measure at all — and NOT a tenant's own vocabulary. The
#: words a tenant declares (which departments hold its boxes) stay a required argument with no
#: default (`boxes_declared`, §COMMCALC-49.10); this maps a fixed schema key to English so that a
#: count is never printed with the wrong noun. One home, because `boxes` reads "boxes" and
#: `accessory_dollars` reads "accessory dollars" — a field called `boxes_*` on a dollar band is a
#: lie waiting to be printed, which is why the served fields below are named neutrally.
#:
#: A key with no entry yields None and the sentence is WITHHELD rather than composed with a
#: placeholder noun: an unnameable quantity is a gap to report, not one to paper over.
UNIT_NOUNS = {
    "boxes": ("box", "boxes"),
    "accessory_dollars": ("accessory dollar", "accessory dollars"),
    "scheduled_hours": ("scheduled hour", "scheduled hours"),
}


def unit_noun(key, count=None):
    """What `key` is called, singular when `count` is exactly 1. PURE. None for an unknown key."""
    pair = UNIT_NOUNS.get(str(key or "").strip().lower())
    if not pair:
        return None
    n = _num(count)
    return pair[0] if (n is not None and abs(n - 1.0) < 1e-9) else pair[1]


def _qty(v):
    """A quantity as a reader sees it: 138.0 reads 138, 137.25 reads 137.25. PURE."""
    n = _num(v)
    return None if n is None else f"{n:g}"


def _first_word(text, fallback):
    w = str(text or "").strip().split()
    return w[0] if w else fallback


def _count_sentence(*, has_figure, nxt, top, of, unit_kind, den_kind, den_value,
                    units_next, more_next, units_top, more_top):
    """THE COUNT, IN ONE SENTENCE, COMPOSED ONCE HERE. PURE. None when there is nothing to say.

    OWNER DIRECTIVE 2026-12-14: *"these targets should be shown in employee dashboards also"*, after
    *"how does the productivity per hour calculated in terms of numbers for easy understanding of
    sales reps rather than doing per hour"*. The dashboards rendered the RATIO distance ("14.78 from
    the top band"), which is the per-hour language the owner asked to be replaced by a count, while
    the count itself sat on the rep row and was printed by one page only. The sentence lives HERE so
    the headline the server composes, the dashboard and the portal cannot tell three stories.

    ★ THE REFUSALS ARE THE POINT ★ `has_figure` is False for a rep the ladder could not measure — no
    recorded hours, an undeclared box vocabulary — and they get None and keep the "could not be
    measured" sentence, never a fabricated count and never a 0 (§COMMCALC-87.4). A rep already ON the
    top band has no distance to it, which is None rather than zero. A quantity this module cannot
    NAME yields None too, rather than a sentence with a placeholder noun in it.

    It is composed in the SERVER because `frontend/src/lib/tierDisplay.ts` says in its own header
    that no figure and no sentence is composed in the browser (§COMMCALC-116.5).
    """
    if not has_figure:
        return None
    noun = unit_noun(unit_kind)
    if not noun:
        return None
    den_noun, den_txt = unit_noun(den_kind), _qty(den_value)
    on = f" on {den_txt} {den_noun}" if (den_txt is not None and den_noun) else ""
    out = []
    if nxt and units_next is not None and more_next is not None:
        out.append(f"You need {more_next} more {unit_noun(unit_kind, more_next)} "
                   f"({units_next} in total{on}) to reach tier {nxt.get('tier')} of {of}.")
    if top and units_top is not None and more_top is not None \
            and (not nxt or top.get("tier") != nxt.get("tier")):
        out.append(f"The top tier {top.get('tier')} of {of} needs {more_top} more "
                   f"{unit_noun(unit_kind, more_top)} ({units_top} in total).")
    return " ".join(out) or None


def _band_display(what, st, *, kind, metric, quantities):
    """ONE ladder's standing, in words AND IN THE UNIT THE REP WORKS IN. PURE.

    Every sentence here comes from `plan_productivity`, and every COUNT from this module's own
    `units_for_ratio` / `more_units_needed` — the one home the router used to keep a second copy of.

    `metric` and `quantities` are REQUIRED keyword arguments with no default: the band's own metric
    definition says which quantity is the numerator, which is the denominator and at what scale, and
    a caller that has not been handed them must not be able to produce a count. The plan-wide
    ladder's numerator is `boxes` and a rule ladder's is `accessory_dollars`, which is why the served
    fields below are named `units_*` rather than `boxes_*`.
    """
    cur = st.get("current") or {}
    nxt = st.get("next") or {}
    top = st.get("top") or {}
    measured = PP.basis_is_measured(st.get("basis"))
    pays_with = PAYS_WITH[kind]
    m = metric or {}
    q = quantities or {}
    unit_kind, den_kind, scale = m.get("numerator"), m.get("denominator"), m.get("scale")
    numerator = q.get(unit_kind) if unit_kind else None
    den_value = q.get(den_kind) if den_kind else None
    # ★ ONE HOME, DEREFERENCED ★ — the same two functions `/my/targets`, the exports and the PDF
    # tie-out read through. Computed for every band that HAS a next / top row, measured or not, so
    # the six rep-row fields the router now dereferences keep their exact values; the SENTENCE is
    # what the refusals withhold, keyed on whether a figure was measured at all.
    units_next = (units_for_ratio(nxt.get("min_ratio"), den_value, scale=scale)
                  if nxt and scale else None)
    more_next = (more_units_needed(nxt.get("min_ratio"), numerator, den_value, scale=scale)
                 if nxt and scale else None)
    units_top = (units_for_ratio(top.get("min_ratio"), den_value, scale=scale)
                 if top and scale else None)
    # NOT 0 for a rep already there: they have no distance to the top, which is a different fact.
    more_top = (more_units_needed(top.get("min_ratio"), numerator, den_value, scale=scale)
                if top and scale and not st.get("at_top") else None)
    return {
        "what": what,
        "short": _first_word(what, "Productivity"),
        "metric_label": m.get("label"),
        # ── THE COUNT, IN THE UNIT THE REP CONTROLS (owner directive 2026-12-14) ───────────────
        "unit_kind": unit_kind,
        "unit_noun": unit_noun(unit_kind),
        "denominator_kind": den_kind,
        "denominator_value": den_value,
        "denominator_noun": unit_noun(den_kind),
        "units_for_next": units_next,
        "more_units_needed": more_next,
        "units_for_top": units_top,
        "more_units_to_top": more_top,
        "count_sentence": _count_sentence(
            has_figure=(st.get("value") is not None), nxt=(nxt or None), top=(top or None),
            of=(st.get("of") or None), unit_kind=unit_kind, den_kind=den_kind,
            den_value=den_value, units_next=units_next, more_next=more_next,
            units_top=units_top, more_top=more_top),
        "kind": kind,
        "basis": st.get("basis"),
        "measured": bool(measured),
        # `tier` is None for a rep the ladder could not measure AND for a measured rep under every
        # band — two different facts, told apart by `basis`, never by a 0 in this field.
        "tier": st.get("tier"),
        "of": st.get("of") or None,
        "label": (cur.get("label") if measured else None),
        "pays_with": pays_with,
        "pays": (cur.get(pays_with) if measured else None),
        "value": st.get("value"),
        "next": (nxt or None),
        "to_next_ratio": st.get("to_next_ratio"),
        "top": (top or None),
        "at_top": st.get("at_top"),
        "to_top_ratio": st.get("to_top_ratio"),
        "to_top_pct": st.get("to_top_pct"),
        "message": st.get("message"),
    }


def _gate_answer(gate_row):
    """The qualification gate's verdict for a stored pay row, for `tier_display` → dict | None. PURE.

    DEREFERENCE, NOT A SECOND READING: the verdict and its sentence were decided by the pay engine
    and written on the row (`kpi_gate.stamp`), and this only hands them to the surfaces. `None` when
    the gate never applied to this row, which is every tenant that has not declared one."""
    from app.modules.commcalc import kpi_gate as _kg

    row = gate_row or {}
    if _kg.ROW_QUALIFIED not in row and _kg.ROW_DETAIL not in row:
        return None
    detail = row.get(_kg.ROW_DETAIL) if isinstance(row.get(_kg.ROW_DETAIL), dict) else {}
    if row.get(_kg.ROW_QUALIFIED) is None and not detail:
        return None
    return {"qualified": row.get(_kg.ROW_QUALIFIED),
            "incomplete": bool(detail.get("incomplete")),
            "multiplier": row.get(_kg.ROW_MULTIPLIER),
            "reason": _kg.sentence(row),
            "failed": list(detail.get("failed") or ()),
            "unmeasured": list(detail.get("unmeasured") or ()),
            "metrics": list(detail.get("metrics") or ())}


def tier_display(rep_row, *, stored_tier=None, tier_source=None, gate_row=None):
    """THE answer to "what tier is this rep on", for every surface that shows one. PURE.

    OWNER ASK (2026-12-09): *"teh rep commision is showing 100% as thier tier on luxelink it shoudl
    show whioch accessory tier they fall under and which activatiomn tier they fall under"*.

    ★ WHY THIS IS A SHARED ANSWER AND NOT NINE REPAIRED STRINGS ★
    `calculator.py` writes `tier: 1.0, tier_source: 'plan'` for a PLAN tenant, under its own comment
    "A PLAN TENANT IS NOT KPI-TIERED". That 1.0 is the identity element of a multiplication the plan
    engine never performs — the platform saying *this question does not apply here*. Nine surfaces
    printed it as `round(tier * 100) + '%'`, so a LuxeLink rep read "tier 100%" where there was no
    score at all, while their REAL standing sat measured on one page nobody sends them to. A surface
    cannot be trusted to tell the three cases apart, so it does not get to: it reads `kind`.

    `rep_row` is a `router.rep_tier_targets` rep row — `standing` plus `rule_standings`, each of them
    a `standing()` result. Nothing is re-measured here and no threshold is compared: every band
    number, payout and distance already came out of `plan_productivity`'s own selectors.

    `stored_tier` / `tier_source` are the `rep_commissions` columns. A `tier_source` that is absent,
    or that is this module's `PLAN_TIER_SOURCE`, NEVER yields a percentage — unknown provenance is
    not a licence to print the stored number.
    """
    row = rep_row or {}
    # ── AND WHETHER A QUALIFICATION GATE WITHHELD THE MONTH (§COMMCALC-120) ───────────────────────
    # The gate caps the tier, so "what tier am I on" is incomplete without it: a rep reading `0%` with
    # no reason is exactly the bare zero `kpi_gate` exists to refuse. `gate_row` is the stored
    # `rep_commissions` row; the sentence is the ONE the engine already wrote (`kpi_gate.sentence`),
    # never composed again here or in the browser. `None` for every row the gate never touched.
    _gate = _gate_answer(gate_row)
    pw = dict(row.get("standing") or {})
    rules = list(row.get("rule_standings") or ())
    # The rep's own measured quantities, as `router.rep_tier_targets` put them on the row. Each band
    # is handed THESE plus ITS OWN metric definition, which is what lets the count be computed once,
    # here, in the unit that band is measured in (owner directive 2026-12-14).
    quantities = row.get("quantities") or {}
    bands = []
    if pw.get("basis") != NO_LADDER:
        bands.append(_band_display(
            str((row.get("metric") or {}).get("label") or "Productivity"), pw,
            kind=PLAN_WIDE, metric=(row.get("metric") or {}), quantities=quantities))
        # `rule_id` identifies the band so a caller can DEREFERENCE it instead of matching on the
        # order of this list. None is the plan-wide ladder, which has no rule.
        bands[-1]["rule_id"] = None
    for rs in rules:
        st = dict((rs or {}).get("standing") or {})
        if st.get("basis") == NO_LADDER:
            continue
        bands.append(_band_display(str(rs.get("rule") or "Rule"), st, kind=RULE_SCOPED,
                                   metric=((rs or {}).get("metric") or {}),
                                   quantities=quantities))
        bands[-1]["rule_id"] = (str(rs.get("rule_id")) if rs.get("rule_id") is not None else None)

    is_plan = (not tier_source) or str(tier_source).strip().lower() == PLAN_TIER_SOURCE
    if not is_plan:
        # ★ A KPI-TIERED TENANT KEEPS THE PERCENTAGE IT ALWAYS HAD ★ The stored tier IS a score
        # there (`tier_source` 'dlar' — scored off the carrier's own KPI rows), so taking it away
        # would be this fix breaking the tenant it was never about. Every feature is for every
        # tenant, and so is every repair.
        _pct = PP._f(stored_tier, None)
        _txt = (f"{round(_pct * 100)}%" if _pct is not None else "—")
        return {"kind": DISPLAY_KPI, "badge": _txt,
                "headline": f"KPI tier {_txt}." + (" " + _gate["reason"] if _gate and _gate.get("reason") else ""),
                "bands": bands,
                "stored_tier": _pct, "tier_source": tier_source, "gate": _gate,
                "message": None, "plan_name": row.get("plan_name")}

    if not bands:
        return {"kind": DISPLAY_NO_LADDER, "badge": NO_BANDS_BADGE,
                "headline": NO_LADDER_MESSAGE, "bands": [],
                "stored_tier": PP._f(stored_tier, None), "tier_source": tier_source, "gate": _gate,
                "message": NO_LADDER_MESSAGE, "plan_name": row.get("plan_name")}

    badge = " · ".join(
        f"{b['short']} {b['tier'] if b['tier'] is not None else '—'}/{b['of'] or '—'}"
        for b in bands)
    parts = []
    for b in bands:
        if b["measured"] and b["tier"] is not None:
            _v = b["value"]
            parts.append(f"{b['what']} tier {b['tier']} of {b['of']}"
                         + (f" at {round(float(_v), 2):g}" if _v is not None else "")
                         + (" — the top band" if b["at_top"] else
                            (f", {round(float(b['to_top_ratio']), 2):g} from the top band "
                             f"({(b.get('top') or {}).get('tier')} of {b['of']})"
                             if b.get("to_top_ratio") is not None else "")))
        else:
            parts.append(f"{b['what']}: not measured — {b['message']}")
        # ★ AND THE COUNT, IN THE SENTENCE THE SERVER COMPOSES (owner directive 2026-12-14) ★
        # A ratio distance is not something a rep can act on; a number of boxes is. The sentence is
        # the band's own `count_sentence`, so the headline, the dashboard and the portal print the
        # SAME words. None for every rep the ladder could not measure, and for one already on top.
        if b.get("count_sentence"):
            parts.append(b["count_sentence"])
    return {"kind": DISPLAY_BANDS, "badge": badge,
            "headline": (" ".join(p.rstrip(".") + "." for p in parts)
                         + (" " + _gate["reason"] if _gate and _gate.get("reason") else "")),
            "bands": bands, "stored_tier": PP._f(stored_tier, None), "tier_source": tier_source,
            "gate": _gate, "message": NOT_A_SCORE_MESSAGE, "plan_name": row.get("plan_name")}
