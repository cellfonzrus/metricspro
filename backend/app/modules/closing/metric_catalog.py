"""THE ONE HOME for "what does this business declare at the end of a day, and what is a unit worth".

Migration 1072. PURE — dicts in, dicts out, no DB, no network.

THE CLASS THIS FIXES (owner 2026-10-10, NY Logistics / UPS Store). A tenant's declarable categories
were expressed in three disconnected places that each carried their own copy of the vocabulary:

  1. `closing/count_config.py` (mig 501) — admin-defined, but COUNTS ONLY, store-day only, with no
     notion of what a unit is worth. "Printing Services, 10% of sales" and "Mailbox 1-Year, $20 each"
     have nowhere to live, and "which employee generated the most revenue today" is unanswerable
     because a declaration has no employee on it.
  2. The targets editor — four wireless categories hard-coded in the page AND as physical columns on
     `commcalc.targets`. A store that sells no activations cannot set a target.
  3. The incentive side — nothing at all. A rule that pays on "drop-offs" had no category to point at.

So: ONE registry says what the tenant declares; every surface DEREFERENCES it. Adding a category is a
config row, never code (RULE TWO), and it reaches the closing form, the incentive rules and the
targets editor with no change to any of them. `harness_metric_catalog_lock.py` fails the build if a
caller stops asking, or if a second copy of the vocabulary appears.

TWO PHYSICAL STORES, ONE READER (the `envelope_report.is_modern_row` precedent, index §29.7). A
count-only, store-level metric keeps writing `daily_closing.counts` jsonb exactly as mig 501 does —
byte-for-byte, so no existing tenant moves. Anything richer (an amount, or a per-employee
declaration) writes `commcalc.closing_metric_line`. NOBODY reads either store directly: callers ask
`declared(...)`, which folds both into one answer. Hand-rolling the fold is the duplicate defect.

MONEY POSTURE: this module measures, it never pays. `commcalc/daily_incentive.py` turns a day's
declared metrics into money, and persisting that is the router's job.
"""

# ── Vocabulary. These four constants ARE the vocabulary; nothing else may spell them. ─────────────

# How a category is measured. A metric may carry both (12 drop-offs worth $84.00).
VALUE_KINDS = ("count", "amount", "both")

# Who declares it. 'store' = one figure for the store-day (mig 501 behaviour). 'employee' = a line per
# person who worked, which is what makes "who generated the most revenue today" answerable.
DECLARED_BY = ("store", "employee")

# Which B2B count-recon bucket a count rolls into. Unchanged from mig 501 — flag-only, never a gate.
RECON_CLASSES = ("activation", "upgrade", "other")

# The default when a tenant has declared nothing: mig 501's hard-coded three, reproduced exactly.
# Mirrors count_config.STANDARD_DEFS; the lock harness asserts the two never drift.
STANDARD_KEYS = ("upgrade_count", "new_line_count", "postpaid_count")

# How an ITEM-level attribute is keyed (owner 2026-11-27). A tenant uploads an item vocabulary with
# their sales report — `NDA Early AM`, `11x17 Color Copies` — and every one of those items used to be
# folded into its category before anything could point at it, so "pay $2 for every NDA Early AM" was
# inexpressible and a rule naming an item was REFUSED. An item joins the catalog on exactly the terms
# a tender does: keyed under a prefix, read-only here, and NEVER revenue, because an item is a finer
# view of money its category already counts. One constant, so no caller may respell it.
ITEM_PREFIX = "item:"


def item_key(item_label) -> str:
    """The catalog key for one uploaded item. Case- and space-folded, so the two spellings a POS
    export carries for one product (`NDA` and `nda`) are ONE payable attribute rather than two that
    would each pay. The one home for that folding — `harness_payable_attributes.py` §F4 pins it."""
    return ITEM_PREFIX + " ".join(str(item_label or "").strip().lower().split())


def item_keys(catalog):
    return [m["key"] for m in (catalog or []) if m.get("source") == "feed_item"]


def _num(v, default=0.0):
    try:
        if v in (None, ""):
            return float(default)
        return float(v)
    except (TypeError, ValueError):
        return float(default)


def _int(v, default=0):
    try:
        if v in (None, ""):
            return int(default)
        return int(float(v))
    except (TypeError, ValueError):
        return int(default)


def _key(v):
    return str(v or "").strip()


# ── The catalog ───────────────────────────────────────────────────────────────────────────────────

def build(count_defs, *, tender_defs=None, item_defs=None):
    """The tenant's declared-metric catalog, in display order.

    `count_defs` are `closing_count_field_def` rows (the editor's own list — pass the ACTIVE ones for
    a live surface, all of them for the editor). `tender_defs` are `closing_tender_def` rows; a tender
    is a MONEY metric a rule may pay a percentage of (the day's card volume, say), so it joins the
    catalog read-only — a tender is edited on its own screen, never here.

    Each entry:
      key           the metric key a rule or a target points at
      label         what the rep and the admin see
      value_kind    'count' | 'amount' | 'both'
      declared_by   'store' | 'employee'
      unit_price    $ per unit, or 0.0 — how a counted category earns its way into revenue
      in_revenue    does this metric's money join the day's gross revenue
      recon_class   'activation' | 'upgrade' | 'other'
      source        'count_field' | 'tender' — which registry owns the row
      editable      can an admin change it on the Count Fields screen
      is_standard    one of mig 501's built-in three (writes a physical daily_closing column)
      feed_counterpart  what in the sales feed answers the same question, or None (mig 1102)
      feed_units_tolerance / feed_amount_tolerance  how far the declaration may differ first

    The counterpart travels on the entry UNPARSED and is read through
    `declared_feed_recon.parse_counterpart` — one parser, so a surface cannot invent a second
    reading of the same string.
    """
    out, seen = [], set()
    for i, d in enumerate(count_defs or []):
        key = _key(d.get("field_key"))
        if not key or key in seen:
            continue
        seen.add(key)
        vk = _key(d.get("value_kind")).lower() or "count"
        if vk not in VALUE_KINDS:
            vk = "count"
        db = _key(d.get("declared_by")).lower() or "store"
        if db not in DECLARED_BY:
            db = "store"
        rc = _key(d.get("recon_class")).lower() or "other"
        if rc not in RECON_CLASSES:
            rc = "other"
        unit_price = _num(d.get("unit_price"))
        # A counted category with a unit price earns revenue unless the admin says otherwise; an
        # amount-valued one is revenue by construction. `in_revenue` False is how a tenant declares a
        # volume it tracks but does not sell (envelopes opened, say).
        default_rev = vk in ("amount", "both") or unit_price > 0
        in_rev = d.get("in_revenue")
        out.append({
            "key": key,
            "label": _key(d.get("label")) or key,
            "value_kind": vk,
            "declared_by": db,
            "unit_price": unit_price,
            "in_revenue": default_rev if in_rev is None else bool(in_rev),
            "recon_class": rc,
            "source": "count_field",
            "editable": True,
            "is_standard": bool(d.get("is_standard")) or key in STANDARD_KEYS,
            "sort_order": _int(d.get("sort_order"), i),
            # mig 1102 — what in the sales feed should agree with this category. Carried, never
            # interpreted here: `declared_feed_recon` is the one parser.
            "feed_counterpart": _key(d.get("feed_counterpart")) or None,
            # mig 1144 — WHAT MEASURES THIS GOAL, when the answer is not a rep typing it in. Carried
            # UNPARSED for the same reason the counterpart is: `commcalc/goal_measure.parse_measure`
            # is the one parser, so a surface cannot invent a second reading of the same string.
            # None is the ordinary case and means the rep declares it, exactly as before mig 1144.
            "goal_measure": _key(d.get("goal_measure")) or None,
            "feed_units_tolerance": (None if d.get("feed_units_tolerance") in (None, "")
                                     else _int(d.get("feed_units_tolerance"))),
            "feed_amount_tolerance": (None if d.get("feed_amount_tolerance") in (None, "")
                                      else _num(d.get("feed_amount_tolerance"))),
        })
    for j, t in enumerate(tender_defs or []):
        key = _key(t.get("tender_key"))
        if not key:
            continue
        ck = "tender:" + key
        if ck in seen:
            continue
        seen.add(ck)
        out.append({
            "key": ck,
            "label": (_key(t.get("label")) or key) + " (tender)",
            "value_kind": "amount",
            "declared_by": "store",
            "unit_price": 0.0,
            "in_revenue": False,     # a tender is HOW money arrived, not additional revenue
            "recon_class": "other",
            "source": "tender",
            "editable": False,
            "is_standard": False,
            "sort_order": 1000 + _int(t.get("sort_order"), j),
            # A tender is HOW money arrived; the feed's own tender split is the same figure, so
            # reconciling it here would duplicate `/closing/tender-recon`.
            "feed_counterpart": None,
            # A tender is not a goal type: it is a payment method, and it is not editable here.
            "goal_measure": None,
            "feed_units_tolerance": None,
            "feed_amount_tolerance": None,
        })
    # ── The tenant's uploaded ITEM vocabulary (owner 2026-11-27) ──────────────────────────────────
    # `item_defs` are {item_label, metric_key} pairs read from the tenant's own feed declaration
    # (`data_source.portal_calibration[*].line_map`, via `pos_report_feed.declared_items` — the one
    # reader). They are a TENANT'S OWN WORDS, so this is a REQUIRED declaration with NO house list
    # behind it: pass nothing and nothing is identified, which is the 2026-10-30 directive's one
    # banned place for a default. An item whose category this tenant does not declare is dropped —
    # a rule may not point at something the engine could never measure.
    cat_now = {m["key"]: m for m in out}
    for n, it in enumerate(item_defs or []):
        label = _key((it or {}).get("item_label"))
        parent = cat_now.get(_key((it or {}).get("metric_key")))
        if not label or not parent:
            continue
        ck = item_key(label)
        if ck in seen or ck == ITEM_PREFIX:
            continue
        # AN ITEM MUST BE STRICTLY FINER THAN THE METRIC IT ROLLS INTO (security pass 2026-11-27).
        #
        # `declared_items` can only assume the keys of a `line_map` are items; they are really report
        # LINE LABELS, and `pos_report_feed`'s `line_label` synonyms begin "product category",
        # "category" — ahead of "product" and "item". So a tenant's export may carry a CATEGORY in
        # the very column the mapping is keyed on, and a source-level map is merged into every
        # report. Where the label IS the category, `item:<label>` would carry the category's WHOLE
        # figure while the editor says "pay on that item alone" — and because
        # `daily_incentive.measure` sums `amount_of` per NAMED key with no notion of parentage, a
        # rule naming both would count one row's money twice.
        #
        # Refused here, at the one place an item entry is created, so no caller can be handed the
        # trap. The category itself is untouched and remains the right thing to pay on. Folded
        # through `item_key`, so case and spacing cannot smuggle the duplicate back in.
        if ck in (item_key(parent.get("label")), item_key(parent["key"])):
            continue
        seen.add(ck)
        out.append({
            "key": ck,
            "label": label,          # the tenant's own spelling, never re-worded
            # An item is measured the way its category is, so a target or a payout on it reads the
            # same kind of number — `figure_unit` must not disagree between the two.
            "value_kind": parent["value_kind"],
            "declared_by": parent["declared_by"],
            "unit_price": 0.0,
            # NEVER revenue. An item is a finer view of money `parent` already counts; counting it
            # again would overstate every day's gross revenue and with it every revenue target and
            # every percent-of-amount payout. Same reason a tender is not revenue.
            "in_revenue": False,
            "recon_class": parent["recon_class"],
            "source": "feed_item",
            "editable": False,       # edited where it was uploaded, not on Count Fields
            "is_standard": False,
            "sort_order": 2000 + _int((it or {}).get("sort_order"), n),
            "parent_key": parent["key"],
            "parent_label": parent["label"],
            # An ITEM is not separately measured: it is a finer view of a figure its category already
            # answers, so it inherits NO measure and a goal on it is typed, never counted twice.
            "goal_measure": None,
            "feed_counterpart": None,
            "feed_units_tolerance": None,
            "feed_amount_tolerance": None,
        })
    out.sort(key=lambda m: (m["sort_order"], m["label"]))
    # Every entry carries WHERE its value lives, so no caller — backend or screen — has to work it
    # out. A surface that decides for itself has reproduced the fold; the lock fails the build on it.
    for m in out:
        m["storage"] = storage_for(m)
    return out


def by_key(catalog):
    return {m["key"]: m for m in (catalog or [])}


def keys(catalog):
    return [m["key"] for m in (catalog or [])]


def revenue_keys(catalog):
    """The metrics whose money IS the day's gross revenue — the base every revenue target and every
    percent-of-amount rule measures against. ONE definition, so a target and a payout can never
    disagree about what 'sales' means."""
    return [m["key"] for m in (catalog or []) if m.get("in_revenue")]


def employee_keys(catalog):
    return [m["key"] for m in (catalog or []) if m.get("declared_by") == "employee"]


def is_employee_declared(catalog, key):
    m = by_key(catalog).get(_key(key))
    return bool(m and m.get("declared_by") == "employee")


def storage_for(metric):
    """WHERE a declared value lives. 'counts_jsonb' = mig 501's `daily_closing.counts` (and, for the
    built-in three, their physical columns); 'metric_line' = `commcalc.closing_metric_line` (mig 1072).

    This is the ONE rule for the two physical stores. A caller that decides for itself has reproduced
    the fold, which is the defect this module exists to prevent."""
    if not metric:
        return "counts_jsonb"
    if metric.get("declared_by") == "employee":
        return "metric_line"
    if metric.get("value_kind") in ("amount", "both"):
        return "metric_line"
    return "counts_jsonb"


# ── The reader: one day, both stores, one answer ──────────────────────────────────────────────────

# ── WHICH NUMBER IS THIS METRIC'S FIGURE ──────────────────────────────────────────────────────────
# A metric declared in money is answered by its MONEY; one declared as a tally is answered by its
# UNITS — even when the tally also earns (two mailbox rentals are "2", not "$360"). Every surface
# that asks "how much of this happened" needs that rule, so it lives here once: the targets engine
# dereferences `figure_unit` for a target's unit and `closing/router._declared_by_day` dereferences
# `figure_of` for the achieved number. A second copy would let a target be set in units and
# measured in dollars, which is the divergence this module exists to prevent.

def figure_unit(value_kind) -> str:
    """'dollars' or 'count' — which kind of number answers this metric."""
    return "dollars" if _key(value_kind).lower() in ("amount", "both") else "count"


def figure_of(entry) -> float:
    """The figure from a `declared()` entry, in the metric's own unit. Zero, never None, so a day
    nobody declared reads as zero achieved rather than as missing."""
    e = entry or {}
    v = e.get("amount") if figure_unit(e.get("value_kind")) == "dollars" else e.get("units")
    return 0 if v is None else v


def money_of(entry) -> float:
    """THE MONEY from a `declared()` entry, in dollars, whatever the metric's own unit is.

    The sibling of `figure_of`, and the one every DOLLAR question must ask. `figure_of` answers in
    the metric's unit — a COUNT for a counted category — so a caller summing figures into a money
    total would add 12 drop-offs to $400 of printing and show $412. `declared()` has already put the
    money on the entry (`_earned`: an amount declared outright, else units x the declared unit
    price), so this reads it rather than recomputing it.

    Zero, never None, so a category nobody declared reads as a real zero of money."""
    v = (entry or {}).get("amount")
    return 0.0 if v is None else round(_num(v), 2)


def _blank(metric):
    return {"key": metric["key"], "label": metric["label"], "units": 0, "amount": 0.0,
            "value_kind": metric["value_kind"], "declared_by": metric["declared_by"],
            "in_revenue": bool(metric.get("in_revenue")), "declared": False}


def _earned(metric, units, amount):
    """A metric's money. An amount declared outright wins; otherwise units x the declared unit price.
    A counted category with no unit price earns nothing — it is a volume, not a sale."""
    if amount:
        return round(float(amount), 2)
    up = _num(metric.get("unit_price"))
    if up and units:
        return round(float(units) * up, 2)
    return 0.0


def declared(catalog, closing_row, metric_lines=None):
    """What a store-day declared, folded across both physical stores.

    Returns {metric_key: {units, amount, declared, label, ...}} for EVERY metric on the catalog —
    a metric nobody declared is present with zeros and `declared: False`, so a caller can tell
    "declared nothing" from "has no such category", which a sparse dict cannot.

    `closing_row` is a `commcalc.daily_closing` row (or None). `metric_lines` are
    `closing_metric_line` rows for this store-day; per-employee lines are SUMMED into the store-day
    figure here, so a store-level consumer never has to know a metric was declared per person.
    """
    row = closing_row or {}
    jcounts = row.get("counts") if isinstance(row.get("counts"), dict) else {}
    out = {}
    for m in (catalog or []):
        out[m["key"]] = _blank(m)
    for m in (catalog or []):
        if storage_for(m) != "counts_jsonb":
            continue
        k = m["key"]
        raw = row.get(k) if k in STANDARD_KEYS else jcounts.get(k)
        if raw in (None, ""):
            continue
        e = out[k]
        e["units"] = _int(raw)
        e["amount"] = _earned(m, e["units"], 0.0)
        e["declared"] = True
    cat = by_key(catalog)
    for ln in (metric_lines or []):
        k = _key(ln.get("metric_key"))
        m = cat.get(k)
        if not m:
            continue                      # a line for a retired category is not revenue, and not an error
        e = out[k]
        e["units"] = _int(e["units"]) + _int(ln.get("units"))
        e["amount"] = round(_num(e["amount"]) + _earned(m, _int(ln.get("units")), _num(ln.get("amount"))), 2)
        e["declared"] = True
    return out


def by_employee(catalog, metric_lines, *, closing_row=None):
    """Per-person declarations for a store-day: {employee_name: {metric_key: {units, amount}}}.

    Only metrics the catalog marks `declared_by='employee'` appear. A store-level metric is the
    store's, not any one person's — attributing it would invent a fact nobody declared.

    `closing_row` is accepted so a caller can pass the same pair it passes `declared()` without
    special-casing; it is deliberately unused, because a `daily_closing` row carries exactly one
    `employee_name` (whoever submitted) and crediting the day's store figures to the submitter is the
    attribution bug this whole module exists to prevent.
    """
    cat = by_key(catalog)
    out = {}
    for ln in (metric_lines or []):
        k = _key(ln.get("metric_key"))
        m = cat.get(k)
        if not m or m.get("declared_by") != "employee":
            continue
        who = _key(ln.get("employee_name"))
        if not who:
            continue
        slot = out.setdefault(who, {})
        e = slot.setdefault(k, {"units": 0, "amount": 0.0, "label": m["label"],
                                "in_revenue": bool(m.get("in_revenue"))})
        e["units"] = _int(e["units"]) + _int(ln.get("units"))
        e["amount"] = round(_num(e["amount"]) + _earned(m, _int(ln.get("units")), _num(ln.get("amount"))), 2)
    return out


def gross_revenue(catalog, declared_map, *, unclassified=0.0):
    """The store-day's gross revenue: the sum over `revenue_keys`, plus any money the day took that
    no declared category claimed. THE definition — a target and a payout rule that both ask here can
    never disagree about what a day's sales were.

    `unclassified` is money this day's own sales report carried on lines no category could be matched to
    (owner 2026-11-17, choosing "Whole day's revenue counts"). It is an ARGUMENT and not a lookup,
    and it defaults to nothing, for two reasons that both matter:

      · WHETHER it counts is the tenant's declared policy, resolved in one home
        (`commcalc/revenue_scope.unclassified_addend`) by the caller that knows the org. This module
        stays pure and stays ignorant of orgs, exactly as it is today.
      · A caller asking "how much did CATEGORY X do" passes nothing and is unmoved. Unclassified
        money is not evidence of any category, and this argument cannot make it so: it joins the
        day's total and never a `revenue_keys` entry's own figure.

    So every existing caller reads the same number it always did."""
    rk = set(revenue_keys(catalog))
    # DEREFERENCED, not reached into: `money_of` is the one home for "the dollars on an entry", so
    # this definition and every other dollar question read the same field by the same rule.
    placed = sum(money_of((declared_map or {}).get(k)) for k in rk)
    return round(placed + _num(unclassified), 2)


def employee_revenue(catalog, per_employee, *, unclassified_by_employee=None):
    """{employee_name: their revenue} from `by_employee` output. Same definition as `gross_revenue`,
    one person at a time — this is the "who generated the most today" answer, and so the weight a
    pool split proportional to individual sales divides on.

    `unclassified_by_employee` is {name: $} of that person's own unclassified lines, on the same terms as
    `gross_revenue`'s `unclassified`: the caller resolved the policy, the default moves nobody. A person
    who appears ONLY there is included — they rang sales all day, and the only reason they are absent
    from the declared map is that nothing they sold could be classified. Leaving them out would read
    as having sold nothing, which is the absence-needs-the-right-reason defect in the place it decides
    a share."""
    extra = {str(k).strip(): _num(v) for k, v in (unclassified_by_employee or {}).items()
             if str(k or "").strip()}
    out = {}
    for who, metrics in (per_employee or {}).items():
        out[who] = round(sum(money_of(v) for v in metrics.values() if v.get("in_revenue"))
                         + extra.get(str(who).strip(), 0.0), 2)
    for who, amt in extra.items():
        if who not in out:
            out[who] = round(amt, 2)
    return out


def units_of(declared_map, key):
    return _int((declared_map or {}).get(_key(key), {}).get("units"))


def amount_of(declared_map, key):
    return round(_num((declared_map or {}).get(_key(key), {}).get("amount")), 2)
