"""A TIER THRESHOLD THAT IS A RATIO — and a ratio that answers WITH ITS BASIS (index §COMMCALC-87).

OWNER ASK (slide 12 of the LuxeLink Zoom deck, 17 Nov 2026), one plan for both markets:
*"$8.00 a device box, $4.00 a BYOD line, $0.00 an upgrade, accessories at 8% below $60 a box / 12%
from $60 to $89 / 16% at $90 and above — then a productivity multiplier of x0.75 under 15, x1.00 from
15 to 24 and x1.15 at 25 and above boxes per 100 SCHEDULED hours, on everything earned above."*

WHY THIS FILE EXISTS. Two of those gates are RATIOS of two measured quantities, and before migration
1142 the plan engine could not express either. `commcalc.commission_tier` had a unit COUNT
(`min_count`, mig 059) and a financing-target ATTAINMENT PERCENT (`min_attainment_pct`, mig 273) to
threshold on, and a MULTIPLIER and a per-unit DOLLAR RATE (`unit_rate`) to pay with. A ratio is
neither threshold, and a percentage is neither payout. Separately, `commission_engine.py` carried
ZERO references to `scheduled_hours` or `shifts`, so an hours denominator had no reader at all.

WHY IT EXTENDS `commission_tier` RATHER THAN BUILDING A SECOND TIER SYSTEM — the reasoning migration
273 wrote down for the same table, for the same reason: the plan engine already loads, resolves,
edits and audits tiers, and two tier tables would drift. A ratio tier is a tier that answers *"what
did this rep produce per unit of something"* instead of *"how many did they sell"*, and `tier_pct` is
the percentage sibling of the `unit_rate` migration 273 already added.

★ IT ANSWERS WITH THE BASIS, NEVER THE NUMBER ALONE ★ — the §14y rule, here because this is exactly
where it bites. A rep with no schedule row has an UNKNOWN ratio, not a ratio of zero. Scoring them
zero would cut the pay of whoever the schedule failed to record; scoring them 1.0 in silence would
pay full rate to precisely the people an hours-weighted gate was written to measure, and no reader
could tell that 1.0 apart from a 1.0 somebody earned. So every answer here carries a `basis`, the
paying bases are an ALLOWLIST (`MEASURING_BASES`), and an unmeasured rep keeps 1.0 *and is reported*.
That is the same refusal `financing_tiers` makes for a store with no target: keep the flat figure,
say why, never guess.

★ INERT BY CONSTRUCTION ★ — `active()` is False unless the tenant has at least one `commission_tier`
row carrying a `min_ratio`. With no such row — every tenant today, and every tenant after migration
1142 runs — the commission engine never calls anything else in this module and its payout is
byte-identical, line for line. NO RATE, THRESHOLD, DEPARTMENT OR DOLLAR FIGURE IS WRITTEN IN THIS
FILE. The bands are `commission_tier` rows the owner types; the metric definitions are
`commcalc.plan_ratio_metric` rows; the departments a box is counted from are that org's own
`accessory_config.box_departments` declaration, dereferenced through `device_vocabulary`.

★ A VOCABULARY A TENANT DECLARES IS A REQUIRED ARGUMENT ★ (owner directive 2026-10-30,
§COMMCALC-49.10). Every ratio built on `boxes` needs to know which POS departments this org calls a
box. That is the org's own declaration, and an org that has declared none is UNMEASURABLE
(`NOT_MEASURED_VOCABULARY_UNDECLARED`) — never backfilled with another tenant's words, which is the
defect that read 1,034 handsets as zero. The caller passes `boxes_declared`; it has no default here.

PURE except `load_metrics` and `load_scheduled_hours`. Every resolver takes its config as an
argument, which is what lets the proof harness exercise the real business rules with no database.

Proof: `backend/harness_plan_ratio_tiers.py`. Lock: `backend/harness_plan_ratio_tiers_lock.py`.
"""

#: The quantities a ratio may be built from. THE one home for what this engine can measure — a
#: `plan_ratio_metric` row naming anything else is refused by `normalise_metrics` and REPORTED, never
#: measured as zero. Adding a quantity means teaching `measure` to read it, which is the point of the
#: allowlist: it cannot be widened by a config row alone.
RATIO_NUMERATORS = ("boxes", "accessory_dollars")
RATIO_DENOMINATORS = ("scheduled_hours", "boxes")

#: The synthetic `commission_rule.match_field` that says WHAT KIND OF BOX a line is, among the
#: departments the ORG ITSELF declared a box department. Spelled ONCE, here, and dereferenced by
#: `commission_engine.MATCH_FIELDS`, by the engine's stamping block and by the lock — so a rename
#: cannot leave a second spelling behind.
#:
#: ITS VALUE IS A CLASS, NOT A YES/NO, and the owner's ruling of 2026-11-30 is why: *"Home internet
#: routers count as a line."* A boolean "is this department a box" cannot express that, because on
#: LuxeLink's live feed 160 Home Internet Router lines sit in the SAME department AND the SAME
#: category as 1,062 real handsets — there is nothing to exclude at either grain. So the field
#: resolves to `device_vocabulary.box_class_of(...)`: '' outside the declared departments, else the
#: ONE DEVICE CLASSIFIER's category (`phone` / `tablet` / `home_internet` / `sim` / …). The owner then
#: writes `box_class in phone,tablet` for the box rate and `box_class in home_internet` for the line
#: rate — two rates, one classification, no product-name pattern anywhere in code (RULE TWO).
BOX_CLASS_FIELD = "box_class"

#: The quantity key a box-based ratio needs the org's vocabulary for.
BOXES = "boxes"

# ── the bases an answer can carry ────────────────────────────────────────────────────────────────
MEASURED = "measured"
NOT_MEASURED_NO_DENOMINATOR = "not_measured_no_denominator"
NOT_MEASURED_METRIC_UNDECLARED = "not_measured_metric_undeclared"
NOT_MEASURED_METRIC_MALFORMED = "not_measured_metric_malformed"
NOT_MEASURED_VOCABULARY_UNDECLARED = "not_measured_vocabulary_undeclared"
#: Not a measurement failure: the ratio WAS measured and landed under the lowest declared band.
BELOW_LOWEST_TIER = "below_lowest_tier"
#: Not a measurement failure either: this rule/plan has no ratio ladder, so nothing is re-rated.
NO_RATIO_TIERS = "no_ratio_tiers"

#: An ALLOWLIST, on the `carrier_dollar_class.component_is_evidence` pattern (§66): a basis that is
#: not named here does NOT count as a measurement, so a basis added in 2027 cannot silently start
#: scoring reps. `basis_is_measured` is derived from it rather than from a list of exclusions.
MEASURING_BASES = (MEASURED,)

ALL_BASES = (MEASURED, NOT_MEASURED_NO_DENOMINATOR, NOT_MEASURED_METRIC_UNDECLARED,
             NOT_MEASURED_METRIC_MALFORMED, NOT_MEASURED_VOCABULARY_UNDECLARED,
             BELOW_LOWEST_TIER, NO_RATIO_TIERS)

#: Words, so no surface ever composes its own explanation of a pay decision.
REASONS = {
    MEASURED:
        "Measured from this rep's own sales and their own schedule.",
    NOT_MEASURED_NO_DENOMINATOR:
        "Nothing measured the figure this ratio divides by for this rep this period, so no band "
        "applies and their pay was not scaled. This is a data gap, not a performance result.",
    NOT_MEASURED_METRIC_UNDECLARED:
        "The plan names a performance measure this company has not declared, so no band applies and "
        "nobody's pay was scaled. Declare the measure under Commission Plans.",
    NOT_MEASURED_METRIC_MALFORMED:
        "The declared performance measure names a quantity this platform cannot measure, so no band "
        "applies. Nothing was estimated in its place.",
    NOT_MEASURED_VOCABULARY_UNDECLARED:
        "This company has not declared which point-of-sale departments count as a box, so boxes "
        "could not be counted and no band applies. Declare them under Accessory settings.",
    BELOW_LOWEST_TIER:
        "This rep's measured figure is below the lowest band on the plan, so the plan's own "
        "below-the-lowest-band setting applied.",
    NO_RATIO_TIERS:
        "No performance bands are configured here, so nothing was re-rated.",
}


def _f(v, default=None):
    """float(v) or `default`. A BLANK or None stays `default` — 'not stated', never 0.0."""
    if v is None or (isinstance(v, str) and not str(v).strip()):
        return default
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def _num_or_none(v):
    return _f(v, None)


def round_money(v):
    """Money is rounded ONCE, at the end, to the cent. One home so two callers cannot round twice."""
    return round(_f(v, 0.0) + 0.0, 2)


def basis_is_measured(basis):
    """True only for a basis the ALLOWLIST names. An unruled basis is NOT a measurement."""
    return basis in MEASURING_BASES


# ── the metric vocabulary ─────────────────────────────────────────────────────────────────────────
def normalise_metrics(rows, *, org_id, house_org="00000000-0000-0000-0000-000000000001"):
    """`(metrics, refused)` from `commcalc.plan_ratio_metric` rows. PURE.

    `metrics` is {metric_key: {metric_key, label, numerator, denominator, scale}}. House rows are the
    floor and a row belonging to `org_id` OVERRIDES the house row on the same `metric_key` — the
    `report_pull_map` inheritance shape (mig 207). A row belonging to any OTHER org is ignored
    entirely, so one tenant's vocabulary can never be reached from another tenant's read.

    `refused` lists the rows whose `numerator` / `denominator` is not in this module's allowlist, so
    an undeclarable metric is REPORTED rather than measured as zero — zero is a plausible-looking
    answer, which is how this class hides (§COMMCALC-49.10).
    """
    out, refused = {}, []
    want = str(org_id or "").strip().lower()
    house = str(house_org or "").strip().lower()
    # House first, then the org's own, so the org's row lands last and wins the key. When the caller
    # IS the house org the two passes are the same pass, and running it twice would report every
    # refusal twice — a double-counted defect is its own small lie about how many there are.
    for pref in ([house] if want == house else [house, want]):
        for r in (rows or []):
            if str(r.get("org_id") or "").strip().lower() != pref:
                continue
            key = str(r.get("metric_key") or "").strip().lower()
            if not key:
                continue
            if not bool(r.get("is_active", True)):
                out.pop(key, None)
                continue
            num = str(r.get("numerator") or "").strip().lower()
            den = str(r.get("denominator") or "").strip().lower()
            if num not in RATIO_NUMERATORS or den not in RATIO_DENOMINATORS:
                refused.append({"metric_key": key, "org_id": r.get("org_id"),
                                "numerator": num, "denominator": den,
                                "reason": REASONS[NOT_MEASURED_METRIC_MALFORMED]})
                out.pop(key, None)
                continue
            out[key] = {"metric_key": key, "label": str(r.get("label") or key),
                        "numerator": num, "denominator": den,
                        "scale": _f(r.get("scale"), 1.0) or 1.0}
    # A key refused on the org's own row must not be served by the house row underneath it: the org
    # restated the metric and got it wrong, and silently answering with the house definition would be
    # the per-tenant-words defect in reverse.
    return out, refused


def load_metrics(client, org_id, house_org="00000000-0000-0000-0000-000000000001"):
    """`(metrics, refused)` read from `commcalc.plan_ratio_metric`. The only metric I/O in the module.

    A database that has not run migration 1142 has no such relation; the read fails and returns an
    EMPTY vocabulary, which makes every ratio metric undeclared, which makes `active()`'s callers
    report rather than guess. Nothing degrades into a count ladder.
    """
    try:
        rows = (client.schema("commcalc").table("plan_ratio_metric").select("*")
                .in_("org_id", [org_id, house_org]).execute().data) or []
    except Exception:
        return {}, []
    return normalise_metrics(rows, org_id=org_id, house_org=house_org)


# ── what a rep produced, measured over the lines the engine is already paying on ──────────────────
#: The engine's synthetic accessory field (migs 230/231) — the SAME classification an `accessory`
#: rule pays on, so the ratio and the dollars it re-rates can never be classified differently.
ACCESSORY_FIELD = "accessory"


def quantities_from_lines(lines, *, scheduled_hours, boxes_declared, box_classes, is_return, price_of):
    """`{boxes, accessory_dollars, scheduled_hours, boxes_declared}` for ONE rep. PURE.

    `lines` are the rep's own sale lines as the engine already filtered them (voided lines are
    already gone). `is_return` and `price_of` are INJECTED so this module defines neither the return
    vocabulary (that is `gp_report.RETURN_TOKENS`, one home) nor the money parser (that is
    `calculator.safe_float`) — a local copy of either would be a future divergence.

    A RETURN SUBTRACTS rather than being dropped: a box that came back must not leave a rep's
    productivity looking the same as never having sold it, and the same goes for the dollars.

    `boxes_declared` is passed through untouched. It is the org's answer to "which departments are a
    box", and this function does not get to guess it (§COMMCALC-49.10).

    `box_classes` is REQUIRED and has no default — which `box_class` values this PLAN counts as a
    device box (`device_vocabulary.box_classes_for_plan`). It is required for a different reason from
    `boxes_declared`: not because it is a tenant's vocabulary (it is the platform's own category
    keys, a POLICY, and the house default lives in `device_vocabulary`) but because the PRODUCTIVITY
    ratio and the PAY rules must count the same thing. A default here would let a plan pay a box rate
    on home internet while its multiplier silently did not count those boxes, and nobody could see
    the disagreement. An EMPTY set counts no boxes, which `measure` then reports as unmeasurable
    rather than as a productivity of zero.
    """
    want = {str(k).strip().lower() for k in (box_classes or ()) if str(k).strip()}
    boxes, dollars = 0, 0.0
    for r in (lines or []):
        sign = -1 if is_return(r.get("trans_type")) else 1
        if str(r.get(BOX_CLASS_FIELD) or "").strip().lower() in want:
            boxes += sign
        if str(r.get(ACCESSORY_FIELD) or "").strip().lower() == "yes":
            dollars += sign * price_of(r.get("ext_price"))
    return {"boxes": boxes, "accessory_dollars": round(dollars, 2),
            "scheduled_hours": scheduled_hours, "boxes_declared": bool(boxes_declared)}


# ── is this a ratio plan at all ───────────────────────────────────────────────────────────────────
def ratio_rows(tiers):
    """The tier rows that carry a `min_ratio`. PURE."""
    return [t for t in (tiers or []) if _num_or_none(t.get("min_ratio")) is not None]


def pct_banded_rule_ids(tiers):
    """The ids of the rules whose own ratio ladder substitutes a PERCENTAGE. PURE.

    Lives here rather than in the engine so that `min_ratio` and `tier_pct` are interpreted in one
    place only — the engine collects the lines and applies the delta, and never decides what a tier
    row MEANS. `harness_plan_ratio_tiers_lock.py` §e fails the build if that moves.
    """
    return {str(t.get("rule_id")) for t in ratio_rows(tiers)
            if t.get("rule_id") and _num_or_none(t.get("tier_pct")) is not None}


def active(plan, tiers):
    """True when ANY tier row carries a `min_ratio`. PURE.

    False for every tenant today, and the engine then calls nothing else here. Note it does NOT
    require `plan.tier_ratio_metric`: a RULE-scoped accessory ladder is a ratio ladder even on a plan
    whose own multiplier is still a count — the two gates are independent, as the slide has them.
    """
    return bool(ratio_rows(tiers))


# ── measurement ───────────────────────────────────────────────────────────────────────────────────
def measure(metric, quantities):
    """`{value, basis, reason, metric_key, label, numerator, denominator, scale}`. PURE.

    `value` is None for every non-measuring basis. It is never 0.0 as a stand-in for "unknown": a
    measured zero and an unmeasured rep are different facts and a reader must be able to tell them
    apart from the row alone.
    """
    def _out(basis, value=None, m=None):
        return {"value": value, "basis": basis, "reason": REASONS[basis],
                "metric_key": (m or {}).get("metric_key"), "label": (m or {}).get("label"),
                "numerator": (m or {}).get("numerator"), "denominator": (m or {}).get("denominator"),
                "scale": (m or {}).get("scale")}

    if not isinstance(metric, dict) or not metric.get("metric_key"):
        return _out(NOT_MEASURED_METRIC_UNDECLARED)
    num_key, den_key = metric.get("numerator"), metric.get("denominator")
    if num_key not in RATIO_NUMERATORS or den_key not in RATIO_DENOMINATORS:
        return _out(NOT_MEASURED_METRIC_MALFORMED, m=metric)
    q = quantities or {}
    # THE REQUIRED VOCABULARY. A ratio built on boxes cannot be measured by a caller that has not
    # asked this org which departments its boxes are in. Unmeasurable, never another tenant's words.
    if BOXES in (num_key, den_key) and not bool(q.get("boxes_declared")):
        return _out(NOT_MEASURED_VOCABULARY_UNDECLARED, m=metric)
    den = _num_or_none(q.get(den_key))
    if den is None or den <= 0:
        return _out(NOT_MEASURED_NO_DENOMINATOR, m=metric)
    num = _f(q.get(num_key), 0.0)
    return _out(MEASURED, value=(num / den) * _f(metric.get("scale"), 1.0), m=metric)


def _metric_for(key, metrics):
    return (metrics or {}).get(str(key or "").strip().lower())


def select_tier(tiers, value, basis):
    """`(tier, reason_code)` — the highest `min_ratio` <= `value` wins, exactly as `min_count` does.

    PURE, and it refuses on an unmeasured basis rather than banding an unknown. Returns
    `(None, BELOW_LOWEST_TIER)` when the rep was measured and fell under every declared band, which
    is a different fact from not being measured and is reported as such.
    """
    rows = ratio_rows(tiers)
    if not rows:
        return None, NO_RATIO_TIERS
    if not basis_is_measured(basis) or value is None:
        return None, basis
    best = None
    for t in rows:
        thr = _num_or_none(t.get("min_ratio"))
        if thr is None or value < thr:
            continue
        if best is None or thr > _num_or_none(best.get("min_ratio")):
            best = t
    if best is None:
        return None, BELOW_LOWEST_TIER
    return best, MEASURED


def select_next_tier(tiers, value, basis):
    """`(tier, reason_code)` — the LOWEST band STRICTLY ABOVE `value`, i.e. the one to aim at. PURE.

    The sibling of `select_tier`, and it lives here for the same reason `select_tier` does: *which
    band does this number land in* is one question with one answer, and a rep-facing "your next
    target" panel that worked it out for itself would be a second comparison against the same column
    — which is how a target comes to disagree with the band that actually pays (§COMMCALC-88).

    `(None, …)` when the rep is unmeasured (nothing honest to aim at from an unknown figure) and when
    they are already on the highest band (nothing left to reach), which are different facts the
    caller distinguishes by the reason code.
    """
    rows = ratio_rows(tiers)
    if not rows:
        return None, NO_RATIO_TIERS
    if not basis_is_measured(basis) or value is None:
        return None, basis
    best = None
    for t in rows:
        thr = _num_or_none(t.get("min_ratio"))
        if thr is None or value >= thr:
            continue
        if best is None or thr < _num_or_none(best.get("min_ratio")):
            best = t
    return best, MEASURED


def select_top_tier(tiers, value, basis):
    """`(tier, reason_code)` — the HIGHEST declared band, i.e. the one there is nothing above. PURE.

    The third sibling of `select_tier` / `select_next_tier`, added 2026-12-09 for the owner's ask
    that a rep be shown *"how far they are from reaching teh top tier"*. It exists for the same
    reason the other two do: a dashboard that found the highest threshold by its own comparison
    would be a second answer to a question the pay path already answers, and the "top" a rep is
    reaching for would eventually stop being the band that actually pays the most.

    ★ IT DIFFERS FROM ITS SIBLINGS ON PURPOSE, and this is the whole point of the function ★
    An UNMEASURED rep still gets the band, with their own basis as the reason code. *Which is the
    highest band on my plan* is a fact about the PLAN and is answerable when *where am I* is not —
    unlike `select_next_tier`, whose answer depends on a figure that does not exist. What such a rep
    must not be given is a DISTANCE to it, and that refusal lives in `plan_tier_targets.standing`,
    where every other "nothing is estimated in place of a measurement" refusal already lives.

    Ordering of the rows decides nothing: the band with the greatest `min_ratio` wins, exactly as
    `select_tier` picks the greatest one at or below the figure. A row carrying no `min_ratio` is not
    a band at all (`ratio_rows`) and so can never be the top.
    """
    rows = ratio_rows(tiers)
    if not rows:
        return None, NO_RATIO_TIERS
    best = None
    for t in rows:
        thr = _num_or_none(t.get("min_ratio"))
        if best is None or thr > _num_or_none(best.get("min_ratio")):
            best = t
    if not basis_is_measured(basis) or value is None:
        return best, basis
    return best, MEASURED


def _ladder_for(tiers, metric_key, *, rule_id=None):
    """The ratio rows of ONE ladder: the plan-wide ladder (`rule_id` None) or one rule's own.

    A row whose `ratio_metric` names a DIFFERENT metric belongs to another ladder and is ignored
    rather than misapplied. A row with no `ratio_metric` inherits the ladder's metric — which for a
    plan-wide ladder is the plan's own declaration, and for a rule-scoped ladder is nothing, so such
    a row is reported undeclared by `measure` rather than guessed at.
    """
    out = []
    want = str(metric_key or "").strip().lower()
    for t in ratio_rows(tiers):
        own = str(t.get("rule_id") or "") or None
        if (own or None) != (str(rule_id) if rule_id is not None else None):
            continue
        rm = str(t.get("ratio_metric") or "").strip().lower()
        if rm and rm != want:
            continue
        out.append(t)
    return out


def multiplier_for(plan, tiers, quantities, metrics):
    """THE PLAN-WIDE multiplier, selected by a RATIO. PURE.

    `{multiplier, basis, reason, value, tier, metric_key, label}`. The multiplier is ALWAYS a usable
    number so the caller's arithmetic cannot break on a data gap, and the basis always says whether
    it was earned:
      · a band reached            -> that band's `multiplier`,                     basis `measured`
      · measured, below the floor -> `plan.tier_below_min_multiplier` or 1.0,      basis `below_lowest_tier`
      · not measured              -> 1.0,                                          basis says WHY
    The unmeasured 1.0 is deliberately NOT silent: the caller puts the basis on the rep's row and the
    run reports it, which is what stops an hours-weighted gate from quietly paying full rate to the
    reps nobody measured.
    """
    key = (plan or {}).get("tier_ratio_metric")
    metric = _metric_for(key, metrics)
    ladder = _ladder_for(tiers, key, rule_id=None)
    if not ladder:
        return {"multiplier": 1.0, "basis": NO_RATIO_TIERS, "reason": REASONS[NO_RATIO_TIERS],
                "value": None, "tier": None, "metric_key": key, "label": None}
    m = measure(metric, quantities)
    tier, reason = select_tier(ladder, m["value"], m["basis"])
    if tier is not None:
        return {"multiplier": _f(tier.get("multiplier"), 1.0), "basis": MEASURED,
                "reason": REASONS[MEASURED], "value": m["value"], "tier": tier,
                "metric_key": m["metric_key"], "label": m["label"]}
    below = _num_or_none((plan or {}).get("tier_below_min_multiplier"))
    mult = below if (reason == BELOW_LOWEST_TIER and below is not None) else 1.0
    return {"multiplier": mult, "basis": reason, "reason": REASONS[reason],
            "value": m["value"], "tier": None, "metric_key": m["metric_key"], "label": m["label"]}


def rule_pct_for(rule, tiers, quantities, metrics):
    """ONE RULE's percentage, re-rated by a RATIO band. PURE.

    `{pct, basis, reason, value, tier, metric_key, label}`. **`pct` is None whenever nothing applies**
    — no ladder for this rule, an unmeasured rep, or a measured rep under the lowest band — and the
    caller then leaves the rule's own `pct` exactly as configured. That is the `financing_tiers`
    contract: a band that cannot be chosen keeps the declared rate and says why, so a config hole or
    a missing schedule can never silently cut a rep's accessory rate.
    """
    rid = (rule or {}).get("id")
    ladder = [t for t in ratio_rows(tiers) if str(t.get("rule_id") or "") == str(rid)]
    if not ladder:
        return {"pct": None, "basis": NO_RATIO_TIERS, "reason": REASONS[NO_RATIO_TIERS],
                "value": None, "tier": None, "metric_key": None, "label": None}
    # A rule-scoped ladder names its OWN metric; there is no plan-level fallback for it, because
    # borrowing the plan's multiplier metric would band accessory dollars by productivity.
    keys = {str(t.get("ratio_metric") or "").strip().lower() for t in ladder}
    keys.discard("")
    key = next(iter(keys)) if len(keys) == 1 else None
    metric = _metric_for(key, metrics)
    ladder = _ladder_for(tiers, key, rule_id=rid) if key else ladder
    m = measure(metric, quantities)
    tier, reason = select_tier(ladder, m["value"], m["basis"])
    if tier is None or _num_or_none(tier.get("tier_pct")) is None:
        return {"pct": None, "basis": (reason if tier is None else NO_RATIO_TIERS),
                "reason": REASONS[reason if tier is None else NO_RATIO_TIERS],
                "value": m["value"], "tier": None, "metric_key": m["metric_key"],
                "label": m["label"]}
    return {"pct": _num_or_none(tier.get("tier_pct")), "basis": MEASURED,
            "reason": REASONS[MEASURED], "value": m["value"], "tier": tier,
            "metric_key": m["metric_key"], "label": m["label"]}


# ── the one impure read: this period's SCHEDULED hours, per rep ───────────────────────────────────
def scheduled_hours_by_key(shift_rows, *, canon):
    """{canonical rep key: scheduled hours} from `storeops.shifts` rows. PURE.

    `canon` is REQUIRED and is THE platform's own cross-system person key
    (`core.person_identity.token_key`, §CORE-08), injected rather than re-implemented.

    WHY THAT KEY AND NOT `person_key`, which is what the plan RESOLVER uses: these two questions are
    not the same one. `person_key` answers "is this the same spelling" and handles "Last, First" with
    one comma; it does NOT match 'Kellie Mark' against 'Kellie, Mark', which is a real LuxeLink rep.
    `token_key` throws word ORDER away, and its own docstring records the measurement that justifies
    it — a plain compare matched ZERO of that org's reps and every per-employee daily target silently
    multiplied by a share of zero. An hours denominator failing the same way would hand every rep an
    unmeasured 1.0, so the join uses the key built for crossing systems. Explicit `name_map` /
    `rep_aliases` rows canonicalise FIRST, upstream of this; this is the format fallback beneath them.

    Two spellings this key still refuses to merge ('Cabrera, Natasha' against 'Natasha Nicole
    Cabrera') stay unmatched BY DESIGN, and that rep is reported `not_measured` rather than guessed
    at — data hygiene, not matching.

    SCHEDULED, not actual, and that is a measurement decision rather than a preference:
    `storeops.shifts.actual_hours` carries a figure on 7 of 7,740 live rows (index §14y), so an
    `actual or scheduled` expression here would read as the schedule on essentially every row while
    telling no reader which of the two it had used.
    """
    out = {}
    for s in (shift_rows or []):
        if bool(s.get("is_deleted")):
            continue
        nm = str(s.get("employee_name") or "").strip()
        if not nm:
            continue
        h = _f(s.get("scheduled_hours"), 0.0)
        k = canon(nm)
        out[k] = out.get(k, 0.0) + h
    return out


#: The month spellings a period string may use. `calculator.parse_period` understands the first and
#: ANSWERS JANUARY for everything else, including the second — and the second is what the sales
#: readers accept, so the two vocabularies disagreed. ONE home, so they cannot disagree again.
_MONTHS = ("january", "february", "march", "april", "may", "june",
           "july", "august", "september", "october", "november", "december")


def month_window(period):
    """`(start, end)` ISO dates bounding the month `period` names, or `(None, None)`. PURE.

    ★ IT CORROBORATES, IT DOES NOT GUESS ★ — the §COMMCALC-87.10 posture, here because this is the
    second place the same parser bit. `calculator.parse_period` reads "October 2026" correctly and
    returns **JANUARY** for anything it does not recognise, with no signal that it failed. The sales
    side of this very engine accepts `"2026-10"` (`router._sales_rows_union_txn`), so a caller using
    that spelling got October's sales measured against JANUARY's schedule: measured 2026-12-02,
    `hours_window` read `['2026-01-01', '2026-02-01']`, zero reps joined, and all 35 reps were
    reported `not_measured_no_denominator` and silently paid a multiplier of 1.0. That is precisely
    the silence §COMMCALC-87.4 exists to refuse, arriving through a date parser instead of a name
    bridge.

    So both spellings are read HERE, each confirmed against the string it came from, and anything
    else returns `(None, None)` — which makes every rep unmeasured AND REPORTED, rather than
    measured against the wrong month. A wrong window is worse than no window: no window says so.
    """
    import datetime as _dt
    s = str(period or "").strip().lower()
    if not s:
        return None, None
    y = m = None
    # "2026-10" / "2026/10" / "2026-10-01" — ISO-ish, and unambiguous.
    parts = s.replace("/", "-").split("-")
    if len(parts) >= 2 and parts[0].isdigit() and len(parts[0]) == 4 and parts[1].isdigit():
        y, m = int(parts[0]), int(parts[1])
    else:
        # "October 2026" — and the month NAME is corroborated against the string rather than taken
        # from a `.get(..., 1)` default, which is the whole defect.
        toks = s.replace(",", " ").split()
        for i, tok in enumerate(toks):
            for mi, name in enumerate(_MONTHS):
                if tok == name or (len(tok) >= 3 and name.startswith(tok)):
                    m = mi + 1
                    for other in toks[i + 1:] + toks[:i]:
                        if other.isdigit() and len(other) == 4:
                            y = int(other)
                            break
                    break
            if m is not None:
                break
    if y is None or m is None or not (1 <= m <= 12) or not (1900 <= y <= 2999):
        return None, None
    try:
        start = _dt.date(y, m, 1)
        end = _dt.date(y + (m == 12), 1 if m == 12 else m + 1, 1)
    except ValueError:
        return None, None
    return start.isoformat(), end.isoformat()


def load_scheduled_hours(client, org_id, *, start, end, canon):
    """{canonical rep key: scheduled hours} for `[start, end)`. The only hours I/O in the module.

    Returns `{}` when the read fails or the period cannot be bounded — and `{}` makes every rep
    UNMEASURED, which is reported, rather than making every rep a zero, which would be a pay cut
    manufactured by a failed query.
    """
    if not start or not end:
        return {}
    try:
        rows = (client.schema("storeops").table("shifts")
                .select("employee_name,scheduled_hours,shift_date,is_deleted")
                .eq("org_id", org_id).gte("shift_date", start).lt("shift_date", end)
                .execute().data) or []
    except Exception:
        return {}
    return scheduled_hours_by_key(rows, canon=canon)
