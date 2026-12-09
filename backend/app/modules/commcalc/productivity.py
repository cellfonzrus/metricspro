"""Productivity · weighted stack-ranking · performance-review — the PURE compute layer.

NON-money / display-analytics only. Everything here is unit-testable with no DB: the router does the
cross-module reads (the shared sales aggregation, StoreOps time-clock hours, Daily Targets attainment,
KPI metrics, DM store-visit upkeep) and passes plain dicts in.

ONE unified per-org ITEM REGISTRY powers BOTH the stack ranker (items with count_in_stack_ranker) and the
performance review (items with count_in_review). Registry rows are code DEFAULTS overlaid by an org-override
table (commcalc.productivity_item, mig 215) — the report_pull code-default + org-override pattern, NOT
SEED_VERSION provisioning: a brand-new tenant needs zero seed rows and still sees the placeholders.

COMMISSION TIE-IN — INERT / OPT-IN. `perf_kpi_value` exposes a per-rep period score under a KPI key
('performance_score' / 'perf:<item_key>') that a payout engine COULD reference. It is inert: no calc engine
(calculator.py / commission_engine.py) imports this module, so commission outputs are byte-identical whether
or not the productivity tables exist or are populated. Activation is owner-gated (see the module return).
"""

#: "This person could not be measured" has ONE vocabulary on this platform and it is
#: `proportional_split`'s, which draws it in turn from `plan_productivity`. Restating it here would
#: give the target ladder and this report two different lists of the same unmeasured people.
from app.modules.commcalc import proportional_split as _psplit 

MEASURED = _psplit.MEASURED
NOT_MEASURED_NO_PERSON_HOURS = _psplit.NOT_MEASURED_NO_PERSON_HOURS
NOT_MEASURED_NO_DENOMINATOR = _psplit.NOT_MEASURED_NO_DENOMINATOR
HOURS_REASONS = dict(_psplit.REASONS)



# ── SOURCE CATALOG ───────────────────────────────────────────────────────────────────────────────
# Every source_key maps to an EXISTING system read (wired in router.py — never a forked classifier).
# value_type: number | dollar | percent | score.   grain: rep | store (a store metric is applied to the
# store's reps). default_standard: the seed target when an item using this source has none set.
SOURCE_CATALOG = {
    # The shared commission sales aggregation (_sales_cell_agg) — the SAME distinct-txn definitions the
    # Sales Report / Executive MTD / Daily Targets use. NOT a new accessory/activation matcher.
    "acc_sales":     {"label": "Accessory sales", "value_type": "dollar", "grain": "rep",
                      "default_standard": 1000.0, "desc": "Accessory revenue (shared _sales_cell_agg accessory_rev)."},
    "activations":   {"label": "Activations", "value_type": "number", "grain": "rep",
                      "default_standard": 40.0, "desc": "Premium activations, distinct transaction (_prem)."},
    "upgrades":      {"label": "Upgrades", "value_type": "number", "grain": "rep",
                      "default_standard": 10.0, "desc": "Upgrade transactions, distinct (_upg)."},
    "swaps":         {"label": "Swaps", "value_type": "number", "grain": "rep",
                      "default_standard": 10.0, "desc": "Swap transactions, distinct (_swap)."},
    "boxes":         {"label": "Boxes", "value_type": "number", "grain": "rep",
                      "default_standard": 50.0, "desc": "Box units sold (dept in _BOX_DEPTS)."},
    # Feature-1 productivity output (boxes/acc per hour worked).
    "boxes_per_hour": {"label": "Boxes / hour", "value_type": "number", "grain": "rep",
                       "default_standard": 1.0, "desc": "Boxes ÷ hours worked (StoreOps time-clock)."},
    "acc_per_hour":  {"label": "Accessory $ / hour", "value_type": "dollar", "grain": "rep",
                      "default_standard": 25.0, "desc": "Accessory $ ÷ hours worked (StoreOps time-clock)."},
    "hours_worked":  {"label": "Hours worked", "value_type": "number", "grain": "rep",
                      "default_standard": 160.0, "desc": "Closed time-clock punch hours (storeops.timelog)."},
    # Daily Targets attainment (targets_engine — per-rep MTD achieved vs target).
    "targets_attainment": {"label": "Targets attainment", "value_type": "percent", "grain": "rep",
                           "default_standard": 100.0, "desc": "Daily-Targets MTD activations achieved ÷ target × 100."},
    # KPI Metrics module per-rep values (rep_commissions.kpi_values) — cleanly per-rep, whole-number %.
    "kpi_attainment": {"label": "KPI attainment", "value_type": "percent", "grain": "rep",
                       "default_standard": 100.0, "desc": "% of the rep's KPIs (ATU/Protect/BYOD/Family/3MR/AAL) that met target."},
    "kpi_atu":        {"label": "ATU %", "value_type": "percent", "grain": "rep", "default_standard": 55.0, "desc": "rep_commissions.kpi_values.atu"},
    "kpi_protect":    {"label": "Protect %", "value_type": "percent", "grain": "rep", "default_standard": 80.0, "desc": "rep_commissions.kpi_values.protect"},
    "kpi_byod":       {"label": "BYOD %", "value_type": "percent", "grain": "rep", "default_standard": 35.0, "desc": "rep_commissions.kpi_values.byod"},
    "kpi_familyplan": {"label": "Family Plan %", "value_type": "percent", "grain": "rep", "default_standard": 45.0, "desc": "rep_commissions.kpi_values.familyplan"},
    "kpi_tmr3":       {"label": "3MR %", "value_type": "percent", "grain": "rep", "default_standard": 70.0, "desc": "rep_commissions.kpi_values.tmr3"},
    "kpi_aal":        {"label": "AAL %", "value_type": "percent", "grain": "rep", "default_standard": 5.0, "desc": "rep_commissions.kpi_values.aal"},
    # ★ THE SCHEDULE AS THE DENOMINATOR ★ (§COMMCALC-114) — the platform's stated rule. Read from
    # storeops.shifts.scheduled_hours through targets_engine's own scope-hours home, never from a
    # second shift reader, and NEVER blended with the clock: a tenant whose people clock in the
    # carrier back office has structurally no punches (one live tenant: 17 scheduled hours, 0 punches).
    "scheduled_hours": {"label": "Hours scheduled", "value_type": "number", "grain": "rep",
                        "default_standard": 160.0,
                        "desc": "Published scheduled hours (storeops.shifts.scheduled_hours)."},
    "boxes_per_sched_hour": {"label": "Boxes / scheduled hour", "value_type": "number", "grain": "rep",
                             "default_standard": 1.0,
                             "desc": "Boxes \u00f7 hours SCHEDULED (the published schedule)."},
    "acc_per_sched_hour": {"label": "Accessory $ / scheduled hour", "value_type": "dollar", "grain": "rep",
                           "default_standard": 25.0,
                           "desc": "Accessory $ \u00f7 hours SCHEDULED (the published schedule)."},
    # ★ THIS PERSON'S OWN TARGET, AGAINST WHAT THEY ACHIEVED ★ (§COMMCALC-114). The goal is the
    # store's baseline apportioned by the share of its scheduled hours this person holds, computed
    # by `proportional_split` through `rep_target_breakdown` and handed in — a 30-hour rep and a
    # 100-hour rep at one store no longer read identically, which is what `targets_attainment`
    # (their STORE's figure, pinned on them) did. A person whose hours the schedule never recorded
    # carries None here and is NAMED, never apportioned a goal of zero.
    "person_target_activations": {"label": "My activation target", "value_type": "number", "grain": "rep",
                                  "default_standard": None,
                                  "desc": "This person's share of their store's activation goal (proportional_split)."},
    "person_target_accessories": {"label": "My accessory target", "value_type": "dollar", "grain": "rep",
                                  "default_standard": None,
                                  "desc": "This person's share of their store's accessory goal (proportional_split)."},
    "person_achieved_activations": {"label": "Activations achieved", "value_type": "number", "grain": "rep",
                                    "default_standard": None,
                                    "desc": "targets_engine.scope_achieved_mtd for this person at their stores."},
    "person_achieved_accessories": {"label": "Accessories achieved", "value_type": "dollar", "grain": "rep",
                                    "default_standard": None,
                                    "desc": "targets_engine.scope_achieved_mtd for this person at their stores."},
    "target_attainment_activations": {"label": "Activation target attainment", "value_type": "percent",
                                      "grain": "rep", "default_standard": 100.0,
                                      "desc": "Achieved \u00f7 THIS PERSON's own apportioned activation goal \u00d7 100."},
    "target_attainment_accessories": {"label": "Accessory target attainment", "value_type": "percent",
                                      "grain": "rep", "default_standard": 100.0,
                                      "desc": "Achieved \u00f7 THIS PERSON's own apportioned accessory goal \u00d7 100."},
    # DM store-visit upkeep — a STORE metric applied to the store's reps for the period.
    "store_upkeep":  {"label": "Store upkeep", "value_type": "percent", "grain": "store",
                      "default_standard": 90.0, "desc": "Avg DM store-visit checklist pass-rate (storevisit) for the period × 100."},
}


def source_catalog():
    """The pickable source list for the 'add item' affordance (RULE THREE — pick, don't type)."""
    return [{"source_key": k, **v} for k, v in SOURCE_CATALOG.items()]


# ── DEFAULT REGISTRY ITEMS (changeable placeholders) ─────────────────────────────────────────────
# Seeded in code, overlaid by the org-override table. `standard=None` on a ranking item ⇒ it ranks
# RELATIVE to the cohort (value ÷ field-max) instead of against an absolute target.
def _item(item_key, label, source_key, standard, stype, weight, stack, review, sort):
    return {"item_key": item_key, "label": label, "source_key": source_key, "standard": standard,
            "standard_type": stype, "weight": float(weight), "count_in_stack_ranker": bool(stack),
            "count_in_review": bool(review), "enabled": True, "hidden": False,
            "is_seed_default": True, "sort": sort}


DEFAULT_ITEMS = [
    # Stack-ranking placeholders (rank relative to the field — no absolute standard).
    _item("acc_sales", "Accessory sales", "acc_sales", None, "dollar", 1.0, True, False, 10),
    _item("activations", "Activations", "activations", None, "number", 1.0, True, False, 20),
    _item("upgrades", "Upgrades", "upgrades", None, "number", 1.0, True, False, 30),
    _item("swaps", "Swaps", "swaps", None, "number", 1.0, True, False, 40),
    _item("boxes", "Boxes", "boxes", None, "number", 1.0, True, False, 50),
    # Performance-review placeholders (measured against a definable standard).
    _item("targets_achieved", "Targets achieved", "targets_attainment", 100.0, "percent", 1.0, False, True, 60),
    _item("kpi_achieved", "KPI achieved", "kpi_attainment", 100.0, "percent", 1.0, False, True, 70),
    _item("accessory_sales", "Accessory sales (review)", "acc_sales", 1000.0, "dollar", 1.0, False, True, 80),
    _item("store_upkeep", "Store upkeep", "store_upkeep", 90.0, "percent", 1.0, False, True, 90),
    # ★ THE OWNER'S OWN ASK, 2026-12-09 ★ (§COMMCALC-114): productivity per hour the person was
    # SCHEDULED, and their OWN target against what they achieved. Defaults in CODE, so a tenant that
    # has seeded nothing still sees them — the 2026-10-30 rule's "every feature for every tenant",
    # and the report_pull posture this registry already uses. Hidden or re-weighted by an org row
    # like any other item.
    _item("boxes_per_sched_hour", "Boxes / scheduled hour", "boxes_per_sched_hour", None,
          "number", 1.0, True, False, 12),
    _item("acc_per_sched_hour", "Accessory $ / scheduled hour", "acc_per_sched_hour", None,
          "dollar", 1.0, True, False, 14),
    # 100% is the standard because the target IS the standard — this person's own apportioned share
    # of their store's goal, never the store's figure pinned on them.
    _item("target_attainment_activations", "Activation target attainment",
          "target_attainment_activations", 100.0, "percent", 1.0, True, True, 16),
    _item("target_attainment_accessories", "Accessory target attainment",
          "target_attainment_accessories", 100.0, "percent", 1.0, True, True, 18),
]

# The overridable columns an org row may carry (item_key identifies the row).
_OVERRIDE_COLS = ("label", "source_key", "standard", "standard_type", "weight",
                  "count_in_stack_ranker", "count_in_review", "enabled", "hidden", "sort")


def resolve_registry(org_rows):
    """Merge code DEFAULT_ITEMS with the org override rows (commcalc.productivity_item) → the effective
    registry. An org row with a default's item_key OVERRIDES its columns (edit / disable / hide / delete-a-
    default = a hidden override). An org row whose item_key is not a default is a CUSTOM item. Hidden items
    are dropped. Deterministic order: sort, then item_key."""
    by_key = {d["item_key"]: dict(d) for d in DEFAULT_ITEMS}
    for r in (org_rows or []):
        k = str(r.get("item_key") or "").strip()
        if not k:
            continue
        base = by_key.get(k)
        if base is None:
            base = {"item_key": k, "is_seed_default": False, "source_key": "", "label": k,
                    "standard": None, "standard_type": "number", "weight": 1.0,
                    "count_in_stack_ranker": True, "count_in_review": False,
                    "enabled": True, "hidden": False, "sort": 500}
        for c in _OVERRIDE_COLS:
            if c in r and r[c] is not None:
                base[c] = r[c]
        # normalize types
        base["weight"] = _f(base.get("weight"), 1.0)
        base["standard"] = None if base.get("standard") in (None, "") else _f(base.get("standard"))
        base["sort"] = int(_f(base.get("sort"), 500))
        for b in ("count_in_stack_ranker", "count_in_review", "enabled", "hidden"):
            base[b] = bool(base.get(b))
        by_key[k] = base
    items = [v for v in by_key.values() if not v.get("hidden")]
    items.sort(key=lambda x: (int(x.get("sort") or 0), str(x.get("item_key"))))
    return items


def _f(v, default=0.0):
    try:
        if v is None or v == "":
            return default
        return float(v)
    except (TypeError, ValueError):
        return default


# ── ATTAINMENT + WEIGHTED SCORE (shared by ranker + review) ──────────────────────────────────────
def attainment(value, standard, field_max=None):
    """Ratio of a rep's value to its target. Absolute mode when a standard is set (value ÷ standard);
    otherwise RELATIVE mode (value ÷ the cohort field-max) for stack-ranking items with no absolute
    target. Returns None (⇒ n/a, excluded) when the value is missing OR neither a positive standard nor a
    positive field-max exists — never a divide-by-zero, never a 0 that tanks a score."""
    if value is None:
        return None
    v = _f(value)
    if standard is not None and _f(standard) > 0:
        return v / _f(standard)
    if field_max is not None and _f(field_max) > 0:
        return v / _f(field_max)
    return None


def weighted_score(items, values, field_max_by_source):
    """Weighted-attainment score for ONE rep over `items` (already filtered to the surface).
    score = Σ(attainment_i · weight_i) ÷ Σ(weight_i) over items whose attainment is computable — an item
    with a missing value / uncomputable attainment is EXCLUDED from both sums (n/a), so it never zeroes the
    score. Returns (score_pct, breakdown[]). `values` = {source_key: value_or_None} for this rep."""
    num = den = 0.0
    breakdown = []
    for it in items:
        if not it.get("enabled"):
            continue
        src = it.get("source_key")
        val = values.get(src)
        att = attainment(val, it.get("standard"), field_max_by_source.get(src))
        w = _f(it.get("weight"), 1.0)
        entry = {"item_key": it.get("item_key"), "label": it.get("label"), "source_key": src,
                 "value": (None if val is None else round(_f(val), 2)), "standard": it.get("standard"),
                 "standard_type": it.get("standard_type"), "weight": w,
                 "attainment": (None if att is None else round(att * 100, 1)),
                 "met": (None if (att is None or it.get("standard") is None) else att >= 1.0),
                 "weighted": (None if att is None else round(att * w * 100, 2)), "na": att is None}
        breakdown.append(entry)
        if att is not None and w > 0:
            num += att * w
            den += w
    score = round((num / den) * 100, 1) if den > 0 else None
    return score, breakdown


def row_facts(vals):
    """THE FIGURES A READER NEEDS BESIDE A RANK, whether or not an item is configured for each one.

    A stack rank that shows only a score cannot be argued with, and the owner asked for the targets
    and the achieved figures ON this report — so every catalog source's own value travels on the
    row, plus the person's whole declared target axis (the TENANT'S categories, not a list kept
    here), the spellings the row was folded from and the basis the target could or could not be
    measured on. Absent stays absent: a source nothing fed is None, never 0.
    """
    vals = vals or {}
    return {
        "values": {k: vals.get(k) for k in SOURCE_CATALOG},
        "spellings": vals.get("_spellings") or [],
        "person_targets": vals.get("person_targets") or {},
        "person_achieved": vals.get("person_achieved") or {},
        "target_basis": vals.get("person_target_basis"),
        "target_reason": vals.get("person_target_reason"),
    }


def _field_maxes(items, per_rep_values):
    """Max non-None value per source_key across the cohort (for RELATIVE attainment)."""
    srcs = {it.get("source_key") for it in items}
    out = {}
    for src in srcs:
        best = None
        for rv in per_rep_values.values():
            v = rv.get(src)
            if v is None:
                continue
            fv = _f(v)
            if best is None or fv > best:
                best = fv
        out[src] = best
    return out


def compute_rankings(registry, per_rep_values):
    """Stack ranking — the registry items with count_in_stack_ranker, weighted-attainment scored per rep.
    Deterministic ties: score desc, then rep display-name asc. `per_rep_values` = {rep_canon: {source_key:
    value, '_label': display, '_market': m, '_stores': [..]}}."""
    items = [it for it in registry if it.get("count_in_stack_ranker") and it.get("enabled")]
    fmax = _field_maxes(items, per_rep_values)
    rows = []
    for rep, vals in per_rep_values.items():
        score, breakdown = weighted_score(items, vals, fmax)
        rows.append({"rep": vals.get("_label") or rep, "rep_key": rep,
                     "market": vals.get("_market") or "", "stores": vals.get("_stores") or [],
                     "score": score, "breakdown": breakdown, **row_facts(vals)})
    rows.sort(key=lambda r: (-(r["score"] if r["score"] is not None else -1.0), str(r["rep"]).lower()))
    rank = 0
    prev = object()
    for i, r in enumerate(rows):
        if r["score"] != prev:      # standard competition ranking (ties share a rank)
            rank = i + 1
            prev = r["score"]
        r["rank"] = rank
    return {"items": items, "rows": rows}


def compute_review(registry, per_rep_values):
    """Performance review — the registry items with count_in_review, per-rep scorecard vs each item's
    definable standard. Same weighted-attainment core; a missing-source item shows n/a and is excluded
    from the total (never a crash / never a zero that tanks the review)."""
    items = [it for it in registry if it.get("count_in_review") and it.get("enabled")]
    fmax = _field_maxes(items, per_rep_values)
    rows = []
    for rep, vals in per_rep_values.items():
        score, breakdown = weighted_score(items, vals, fmax)
        rows.append({"rep": vals.get("_label") or rep, "rep_key": rep,
                     "market": vals.get("_market") or "", "stores": vals.get("_stores") or [],
                     "review_score": score, "items": breakdown, **row_facts(vals)})
    rows.sort(key=lambda r: (-(r["review_score"] if r["review_score"] is not None else -1.0), str(r["rep"]).lower()))
    return {"items": items, "rows": rows}


# ── FEATURE 1 — per-employee productivity vs the store baseline ──────────────────────────────────
def _rate(numer, hours):
    """Output per hour, guarding zero hours (an employee with sales but no punches must NOT divide by
    zero). Returns None when hours <= 0."""
    h = _f(hours)
    if h <= 0:
        return None
    return _f(numer) / h


def compute_productivity(store_reps, hours_by_key, *, hours_basis):
    """Feature 1. `store_reps` = {(store_code, rep_canon): {store_label, rep_label, boxes, acc_sales,
    market}}. `hours_by_key` = {(store_code, rep_canon): hours}. Returns per-store groups with rep rows,
    each rep's boxes/hr & acc$/hr AND an index vs the STORE's own baseline (store output ÷ store hours).

    ★ `hours_basis` IS REQUIRED and is one of `HOURS_BASES` ★ (§COMMCALC-114). It says WHICH hours
    the rates divided by, and it reaches every row and the totals, because a rate whose denominator
    is unnamed cannot be read: on live November data the clock and the schedule differ by a third of
    the hours on one tenant and the clock has no rows at all on another.

    A KEY ABSENT FROM `hours_by_key` IS UNMEASURED, NOT ZERO. `hours` is None for such a row, its
    rates and index are None, and it carries `hours_reason`, so "nobody recorded this person's
    hours" can no longer print the same as "this person was scheduled no hours" — the distinction
    the old `hours <= 0` flag could not make (it took an absent key as 0.0). `no_hours` is kept, and
    keeps its meaning of "no usable denominator", so existing readers are unchanged.
    """
    basis = hours_basis_or_raise(hours_basis)
    stores = {}
    for (code, rep), cell in store_reps.items():
        g = stores.get(code)
        if not g:
            g = stores[code] = {"store_code": code, "store_label": cell.get("store_label") or code,
                                "market": cell.get("market") or "", "reps": {},
                                "store_boxes": 0.0, "store_acc": 0.0, "store_hours": 0.0}
        raw = hours_by_key.get((code, rep))
        hrs = None if raw is None else _f(raw)
        boxes = _f(cell.get("boxes"))
        acc = _f(cell.get("acc_sales"))
        g["reps"][rep] = {"rep": cell.get("rep_label") or rep, "rep_key": rep,
                          "boxes": round(boxes, 2), "acc_sales": round(acc, 2),
                          "hours": (None if hrs is None else round(hrs, 2)),
                          "hours_basis": basis}
        g["store_boxes"] += boxes
        g["store_acc"] += acc
        g["store_hours"] += (hrs or 0.0)
    out = []
    tot = {"boxes": 0.0, "acc_sales": 0.0, "hours": 0.0}
    for code, g in stores.items():
        sb_rate = _rate(g["store_boxes"], g["store_hours"])   # store box/hr baseline
        sa_rate = _rate(g["store_acc"], g["store_hours"])     # store acc$/hr baseline
        reps = []
        for rep, r in g["reps"].items():
            bhr = None if r["hours"] is None else _rate(r["boxes"], r["hours"])
            ahr = None if r["hours"] is None else _rate(r["acc_sales"], r["hours"])
            r["boxes_per_hr"] = None if bhr is None else round(bhr, 3)
            r["acc_per_hr"] = None if ahr is None else round(ahr, 2)
            r["no_hours"] = r["hours"] is None or r["hours"] <= 0
            r["hours_measured"] = r["hours"] is not None
            r["hours_reason"] = (None if r["hours"] is not None else NOT_MEASURED_NO_PERSON_HOURS)
            r["boxes_index"] = (None if (bhr is None or not sb_rate) else round(bhr / sb_rate, 3))
            r["acc_index"] = (None if (ahr is None or not sa_rate) else round(ahr / sa_rate, 3))
            reps.append(r)
        reps.sort(key=lambda x: (-(x["boxes_per_hr"] if x["boxes_per_hr"] is not None else -1.0), x["rep"].lower()))
        out.append({"store_code": g["store_code"], "store_label": g["store_label"], "market": g["market"],
                    "store_boxes": round(g["store_boxes"], 2), "store_acc": round(g["store_acc"], 2),
                    "store_hours": round(g["store_hours"], 2), "hours_basis": basis,
                    "store_boxes_per_hr": None if sb_rate is None else round(sb_rate, 3),
                    "store_acc_per_hr": None if sa_rate is None else round(sa_rate, 2),
                    "reps": reps})
        tot["boxes"] += g["store_boxes"]; tot["acc_sales"] += g["store_acc"]; tot["hours"] += g["store_hours"]
    out.sort(key=lambda s: str(s["store_label"]).lower())
    t_bhr = _rate(tot["boxes"], tot["hours"])
    t_ahr = _rate(tot["acc_sales"], tot["hours"])
    unmeasured = [{"rep": r["rep"], "rep_key": r["rep_key"], "store_code": s["store_code"],
                   "store_label": s["store_label"], "reason": r["hours_reason"]}
                  for s in out for r in s["reps"] if not r["hours_measured"]]
    return {"stores": out, "hours_basis": basis,
            "hours_basis_source": HOURS_BASIS_SOURCE[basis],
            # NAMED, never silently rated: the people this basis holds no hours for (§COMMCALC-89.3).
            "hours_unmeasured": sorted(unmeasured, key=lambda u: (str(u["store_label"]).lower(),
                                                                  str(u["rep"]).lower())),
            "hours_unmeasured_reason": HOURS_REASONS.get(NOT_MEASURED_NO_PERSON_HOURS),
            "totals": {"boxes": round(tot["boxes"], 2), "acc_sales": round(tot["acc_sales"], 2),
                       "hours": round(tot["hours"], 2), "hours_basis": basis,
                       "boxes_per_hr": None if t_bhr is None else round(t_bhr, 3),
                       "acc_per_hr": None if t_ahr is None else round(t_ahr, 2)}}


# ── COMMISSION TIE-IN (INERT / OPT-IN) ───────────────────────────────────────────────────────────
PERF_KPI_PREFIX = "perf:"
PERF_SCORE_KEY = "performance_score"


def perf_kpi_keys(registry):
    """The KPI keys this module can expose to a payout engine: the overall performance_score plus one
    'perf:<item_key>' per review item. Registerable in a Commission Plan — INERT until an engine is wired
    to resolve them AND the owner recalcs (owner-gated; see the return)."""
    keys = [{"kpi_key": PERF_SCORE_KEY, "label": "Performance review score", "value_type": "percent"}]
    for it in registry:
        if it.get("count_in_review") and it.get("enabled"):
            keys.append({"kpi_key": PERF_KPI_PREFIX + it["item_key"],
                         "label": f"Perf: {it.get('label')}", "value_type": "percent"})
    return keys


def perf_kpi_value(kpi_key, review_score, review_breakdown):
    """Resolve a performance KPI key → a per-rep numeric value a payout engine COULD reference.
    'performance_score' → the rep's weighted review score; 'perf:<item_key>' → that item's attainment %.
    Returns None if unknown / n/a. Pure — reading it changes no payout on its own."""
    if kpi_key == PERF_SCORE_KEY:
        return review_score
    if kpi_key and kpi_key.startswith(PERF_KPI_PREFIX):
        want = kpi_key[len(PERF_KPI_PREFIX):]
        for b in (review_breakdown or []):
            if b.get("item_key") == want:
                return b.get("attainment")
    return None


# ══════════════════════════════════════════════════════════════════════════════════════════════════
# THE HOURS A PERSON WAS SCHEDULED, THEIR OWN TARGET, AND A RANK OF PEOPLE (§COMMCALC-114)
# ══════════════════════════════════════════════════════════════════════════════════════════════════
# OWNER, 2026-12-09, verbatim: *"i need a productivity report per hour the employee has been
# schduled and their assigned targets vs what they have achieved and a stack ranker for all
# companies"*.
#
# THE THREE DEFECTS THIS CLOSES, each measured on live November 2026 data before it was written.
#
# 1. ★ THE DENOMINATOR WAS THE CLOCK, AND THE PLATFORM'S STATED RULE IS THE SCHEDULE. ★
#    `compute_productivity` divided output by CLOSED TIME-CLOCK PUNCHES alone. Measured November
#    punch hours against published scheduled hours, tenant by tenant: 4,921.3 / 5,519.2, 3,650.9 /
#    4,058.0, 356.0 / 543.0 and **0.0 / 17.0** — the fourth tenant publishes shifts and has
#    not one punch row, so this report could tell that whole tenant NOTHING while reading as though
#    its people had produced nothing per hour. That is the 2026-10-30 directive's class exactly: a
#    feature that works for the tenant it was built on and answers another tenant with a plausible
#    blank. So HOURS CARRY THEIR BASIS: `hours_basis` is a REQUIRED argument, every row states which
#    hours it divided by, and a person with no row on that basis is NAMED rather than rated.
#
# 2. THE "TARGET ATTAINMENT" SHOWN AGAINST A PERSON WAS THEIR STORE'S. `_prod_targets_by_code`
#    answers per store_code and the value was pinned onto every rep of that store, so a rep on 30
#    scheduled hours and a rep on 100 at one store read IDENTICALLY — against the platform's own
#    USP (§COMMCALC-89) and against arithmetic that has existed since §CORE-17.3. The person's own
#    apportioned goal already had a home (`proportional_split` → `rep_target_breakdown`); it had
#    simply never reached this report. Nothing here apportions a goal or computes a share: the
#    router hands the goals in and this layer only pairs them with what was achieved.
#
# 3. THE RANKER RANKED SPELLINGS, NOT PEOPLE. Rows are keyed by one canonicalised spelling, so a
#    person who worked under two spellings ranked twice and a person at seven stores could be
#    counted seven times — the §COMMCALC-76.11 class ("we dont have 84 reps", 84 rows naming 40
#    people). `fold_to_people` takes the fold as a REQUIRED argument and the router dereferences
#    `core/person_identity.people`; this layer owns no matching rule of its own.
#
# ★ A RATE IS RE-DERIVED FROM THE SUMMED PARTS, NEVER AVERAGED ★ — the one piece of arithmetic that
# is this module's own. Averaging a person's per-store boxes-per-hour weights a 4-hour Saturday the
# same as a 160-hour month. `SOURCE_FOLD` declares, for EVERY catalog source, how it folds, and a
# source with no declared rule is REFUSED rather than guessed at (the lock fails the build when the
# catalog grows a source the fold has no rule for).

#: The two bases an output-per-hour figure can be taken on. `scheduled` is the platform's stated
#: rule; `clocked` is what a punch measured. They are never blended and never defaulted.
HOURS_BASIS_SCHEDULED = "scheduled"
HOURS_BASIS_CLOCKED = "clocked"
HOURS_BASES = (HOURS_BASIS_SCHEDULED, HOURS_BASIS_CLOCKED)

#: What each basis is READ from, so a row can say so without the page keeping its own copy.
HOURS_BASIS_SOURCE = {
    HOURS_BASIS_SCHEDULED: "storeops.shifts.scheduled_hours (the published schedule)",
    HOURS_BASIS_CLOCKED: "storeops.timelog (closed punches only)",
}
#: Which catalog source holds the hours for each basis.
HOURS_SOURCE_KEY = {HOURS_BASIS_SCHEDULED: "scheduled_hours", HOURS_BASIS_CLOCKED: "hours_worked"}

def hours_basis_or_raise(hours_basis):
    """The basis, or ValueError. A caller that has not said which hours it divided by cannot get a
    rate out of this module at all — the §COMMCALC-87.4 posture, applied to the denominator."""
    b = str(hours_basis or "").strip().lower()
    if b not in HOURS_BASES:
        raise ValueError(
            f"hours_basis must be one of {HOURS_BASES!r}; got {hours_basis!r}. A productivity rate "
            "with no declared basis cannot be read: the schedule and the clock disagree by a third "
            "of the hours on live data, and on one tenant the clock has no rows at all.")
    return b


#: HOW EVERY CATALOG SOURCE FOLDS when one person's several rep-rows become one person-row.
#:   ("sum",)                      additive quantity — add the parts
#:   ("rate", num, den, scale)     RE-DERIVED from the summed parts, never averaged
#:   ("mean",)                     a judgement measured elsewhere (a KPI %, a store's upkeep):
#:                                 averaged over the spellings that carry one, absent if none do
#: A source in SOURCE_CATALOG with no rule here is REFUSED by `fold_to_people`, and the lock fails
#: the build so the catalog cannot grow a column the fold would silently drop.
SOURCE_FOLD = {
    "acc_sales": ("sum",), "activations": ("sum",), "upgrades": ("sum",), "swaps": ("sum",),
    "boxes": ("sum",), "hours_worked": ("sum",), "scheduled_hours": ("sum",),
    "person_target_activations": ("sum",), "person_target_accessories": ("sum",),
    "person_achieved_activations": ("sum",), "person_achieved_accessories": ("sum",),
    "boxes_per_hour": ("rate", "boxes", "hours_worked", 1.0, 3),
    "acc_per_hour": ("rate", "acc_sales", "hours_worked", 1.0, 2),
    "boxes_per_sched_hour": ("rate", "boxes", "scheduled_hours", 1.0, 3),
    "acc_per_sched_hour": ("rate", "acc_sales", "scheduled_hours", 1.0, 2),
    "target_attainment_activations": ("rate", "person_achieved_activations",
                                      "person_target_activations", 100.0, 3),
    "target_attainment_accessories": ("rate", "person_achieved_accessories",
                                      "person_target_accessories", 100.0, 3),
    "targets_attainment": ("mean",), "store_upkeep": ("mean",),
    "kpi_attainment": ("mean",), "kpi_atu": ("mean",), "kpi_protect": ("mean",),
    "kpi_byod": ("mean",), "kpi_familyplan": ("mean",), "kpi_tmr3": ("mean",),
    "kpi_aal": ("mean",),
}

#: The non-source keys a rep-row carries about itself. Folded by their own rules below, never by
#: SOURCE_FOLD, so a new one cannot be mistaken for a metric.
ROW_META_KEYS = ("_label", "_market", "_stores", "_spellings", "_people_count",
                 "person_targets", "person_achieved", "person_target_basis",
                 "person_target_reason")


def fold_rule(source_key):
    """The declared fold rule for a source, or ValueError. Pure."""
    r = SOURCE_FOLD.get(source_key)
    if r is None:
        raise ValueError(
            f"source {source_key!r} has no SOURCE_FOLD rule, so folding rep rows into people would "
            "silently drop it. Declare how it folds (sum / rate / mean) beside the catalog entry.")
    return r


def unfolded_sources():
    """Every catalog source with no fold rule — empty, and the lock asserts it stays empty."""
    return tuple(sorted(k for k in SOURCE_CATALOG if k not in SOURCE_FOLD))


def derive_rates(cell):
    """Fill EVERY rate source on one row from that row's OWN numerator and denominator. PURE, and
    the ONE implementation: a rep row (unfolded) and a person row (folded) are filled by this same
    function, so a per-hour figure on the ranking tab and on the review tab cannot be two different
    divisions. A denominator that is absent or zero yields None — not a rate of zero, because
    output over hours nobody recorded is an unanswerable question and not a low score."""
    for src in SOURCE_CATALOG:
        rule = fold_rule(src)
        if rule[0] != "rate":
            continue
        _, nk, dk, scale, dp = rule
        num, den = cell.get(nk), cell.get(dk)
        cell[src] = (None if (num is None or den is None or _f(den) <= 0)
                     else round(_f(num) / _f(den) * _f(scale), dp))
    return cell


def fold_to_people(per_rep_values, person_of):
    """ONE ROW PER PERSON out of one row per rep SPELLING. PURE.

    `per_rep_values`  {rep_key: {source_key: value_or_None, '_label': .., '_market': .., '_stores': []}}
                      — exactly what `_prod_gather` already builds for the ranker.
    `person_of`       REQUIRED callable rep_key -> person id. The router hands over
                      `core/person_identity.people`, which folds DECLARED alias chains and spelling
                      variants; this module owns no matching rule, because "is this the same person"
                      is one question with one home (§CORE-08.3) and a second answer here would
                      eventually disagree with the one the weekly review counts people by.
                      A key the fold cannot name keeps ITSELF as its person — degrade OPEN, never
                      drop a person because their spelling was not recognised.

    Returns (people_values, folded) where `folded` is {person_id: [rep_key, ...]} so a surface can
    say which spellings a row came from. Quantities add; RATES ARE RE-DERIVED from the summed parts
    (averaging them would weight a four-hour Saturday like a 160-hour month); a judgement measured
    elsewhere is averaged over the rows that carry one; a source nothing carried stays None, which
    is 'not measured' and never 0.
    """
    if not callable(person_of):
        raise ValueError("person_of is required: a rank of PEOPLE cannot be produced from rep "
                         "spellings without the platform's own same-person fold (§CORE-08.3).")
    groups = {}
    for rep_key, vals in (per_rep_values or {}).items():
        try:
            pid = person_of(rep_key) or rep_key
        except Exception:
            pid = rep_key
        groups.setdefault(str(pid), []).append(rep_key)
    out, folded = {}, {}
    for pid, keys in groups.items():
        keys = sorted(keys, key=lambda k: str(k))
        rows = [per_rep_values[k] for k in keys]
        cell = {}
        # 1 — the additive and the averaged, source by source, from the DECLARED rule.
        for src in SOURCE_CATALOG:
            rule = fold_rule(src)
            if rule[0] == "sum":
                present = [_f(r.get(src)) for r in rows if r.get(src) is not None]
                cell[src] = (round(sum(present), 4) if present else None)
            elif rule[0] == "mean":
                present = [_f(r.get(src)) for r in rows if r.get(src) is not None]
                cell[src] = (round(sum(present) / len(present), 1) if present else None)
        # 2 — the rates, from the sums just made, through the one implementation.
        derive_rates(cell)
        stores, spellings, market = [], [], ""
        for k, r in zip(keys, rows):
            for st in (r.get("_stores") or []):
                if st not in stores:
                    stores.append(st)
            lbl = r.get("_label") or k
            if lbl not in spellings:
                spellings.append(lbl)
            if not market:
                market = r.get("_market") or ""
        # The label is the PERSON ID's own spelling where the group still holds it (the id is
        # the group's alphabetically first spelling, so this is reproducible), else the first.
        _own = [r.get("_label") for k, r in zip(keys, rows) if str(k) == str(pid)]
        cell["_label"] = (_own[0] if (_own and _own[0]) else (spellings[0] if spellings else pid))
        # THE TENANT'S OWN TARGET AXIS travels through the fold. A category list is never kept here;
        # the keys are whatever the declaring tenant's goal rows carried. A person measured at one
        # store and not at another keeps the MEASURED basis, and the store that could not measure
        # them is reported by its own block (§COMMCALC-92).
        for _k in ("person_targets", "person_achieved"):
            _acc = {}
            for r in rows:
                for _ck, _cv in (r.get(_k) or {}).items():
                    if _cv is None:
                        continue
                    _acc[_ck] = _f(_acc.get(_ck)) + _f(_cv)
            cell[_k] = {_ck: round(_cv, 2) for _ck, _cv in _acc.items()}
        _bas = [r.get("person_target_basis") for r in rows if r.get("person_target_basis")]
        _meas = [b for b in _bas if b == MEASURED]
        cell["person_target_basis"] = (_meas[0] if _meas else (_bas[0] if _bas else None))
        _rsn = [r.get("person_target_reason") for r in rows
                if r.get("person_target_reason") and r.get("person_target_basis") != MEASURED]
        cell["person_target_reason"] = (None if _meas else (_rsn[0] if _rsn else None))
        cell["_spellings"] = spellings
        cell["_stores"] = sorted(stores, key=lambda x: str(x).lower())
        cell["_market"] = market
        cell["_people_count"] = 1
        out[pid] = cell
        folded[pid] = keys
    return out, folded


def fold_store_keys(store_reps, hours_by_key, person_of):
    """ONE ROW PER PERSON PER STORE, out of one row per rep SPELLING per store. PURE.

    The same fold as `fold_to_people`, one grain lower, because the per-store tab is where a split
    person is most visible and most misleading: two spellings of one name at one store print as a
    colleague who was scheduled and sold nothing beside a colleague who sold everything. Measured on
    live shift data, one person's own shifts are filed under two spellings with no alias row between
    them, which is exactly what `person_identity.people` exists to answer.

    `person_of` is REQUIRED, for the same reason it is required there: this module owns no matching
    rule. The surviving key is the person id, so the drill-down's `rep_key` stays the key the rows
    were folded on.

    Hours fold the same way — and an ABSENT key stays absent, so a person whose spellings carry no
    hours row at all is still unmeasured rather than quietly turned into a measured zero.
    """
    if not callable(person_of):
        raise ValueError("person_of is required: one row per person cannot be produced from rep "
                         "spellings without the platform's own same-person fold (§CORE-08.3).")

    def _pid(rep):
        try:
            return str(person_of(rep) or rep)
        except Exception:
            return str(rep)

    cells, labels = {}, {}
    for (code, rep), cell in (store_reps or {}).items():
        pid = _pid(rep)
        tgt = cells.get((code, pid))
        if tgt is None:
            tgt = cells[(code, pid)] = dict(cell)
            labels[(code, pid)] = [str(cell.get("rep_label") or rep)]
            if str(rep) != pid:
                tgt["rep_label"] = str(cell.get("rep_label") or rep)
        else:
            for k in ("boxes", "acc_sales", "activations", "upgrades", "swaps", "txns"):
                if k in cell or k in tgt:
                    tgt[k] = _f(tgt.get(k)) + _f(cell.get(k))
            labels[(code, pid)].append(str(cell.get("rep_label") or rep))
        # The label is the PERSON ID's own spelling where one of the folded rows carries it.
        if str(rep) == pid and cell.get("rep_label"):
            tgt["rep_label"] = cell.get("rep_label")
    for key, spellings in labels.items():
        uniq = sorted({s for s in spellings if s})
        cells[key]["rep_spellings"] = uniq
        cells[key]["rep_spelling_count"] = len(uniq)
    hours = {}
    for (code, rep), h in (hours_by_key or {}).items():
        if h is None:
            continue
        pid = _pid(rep)
        hours[(code, pid)] = _f(hours.get((code, pid), 0.0)) + _f(h)
    return cells, hours
