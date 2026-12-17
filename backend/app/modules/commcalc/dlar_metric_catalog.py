"""WHICH STORE-DLAR COLUMN IS WHICH METRIC — ONE HOME (index §COMMCALC-60).

WHY THIS MODULE EXISTS. On 2026-11-10 the owner asked for the 21 columns the carrier portal sends at
store grain that nothing read to become part of KPI reporting, filterable by KPI alongside the
standard filters, with the Send bar. The columns were the easy half. The hard half was that "which
store-DLAR column means what" had FOUR homes:

  1. `dlar_sweep.STORE_FIELDS`         — which SOURCE field feeds which of our columns (§COMMCALC-16)
  2. `kpi_failing.STORE_KPI_COLUMNS`   — which of our columns carries a SCORED KPI (§19.28)
  3. `router.get_dlar_store_kpis`      — a PostgREST `select("location,address,…")` literal
  4. `router._cr_resolve_kpi_metrics`  — the SAME literal again, written out a second time
     (plus a hand-typed `KPIS` array in `frontend/src/app/(platform)/commcalc/kpi/page.tsx`)

So landing a column meant editing four lists, and the first one anybody forgot would render as a
store that sold nothing — a plausible-looking zero, which is the class of defect that hides. The same
shape has already cost this platform a month of activations (§COMMCALC-16) and a tenant's whole
device-line report (§COMMCALC-49.10).

WHAT THIS MODULE IS. The single place that answers "what can the store KPI report show, what is each
figure called, and which of them are scored" — DERIVED from (1) and (2) and copying neither:

    dlar_sweep.STORE_FIELDS ─┐
                             ├─ catalog() ─→ display rows, select_columns(), filter_keys()
    kpi_failing.STORE_KPI_COLUMNS ─┘

A column declared in the sweep is therefore IN the report the moment it is declared; nobody has to
remember a second list, and the lock (`harness_dlar_metric_catalog.py`) fails the build if a caller
stops dereferencing this one or a second copy of the column list appears.

WHAT IT DOES NOT DECIDE. Not targets (`payout_config` / `carrier_kpi_metric`, resolved by
`_kpi_defs`), not grain (`kpi_failing.grain_of`), not whether a figure ARRIVED (`portal_cell`
/ `field_arrival`). Those are other modules' facts and this one reads or ignores them.

RULE TWO. The only proper nouns here are the SOURCE's own field spellings, which is what a feed
mapping is made of. No carrier, tenant or product name appears, and the labels below are English for
the portal's own words — not any tenant's vocabulary, which the multi-tenant rule requires be a
declared argument rather than a house default.

EVERY TENANT. The catalog is a statement about the SHAPE of this feed, identical for every org; what
differs per tenant is whether that org has rows at all. A tenant whose carrier publishes no store
DLAR gets an empty read and a surface that SAYS the feed published nothing — never another tenant's
figures and never a zero that reads as "sold none" (§COMMCALC-49.10).

TWO GRAINS, ONE MODULE (owner 2026-12-10, index §COMMCALC-118). The same question — "what can a
DLAR surface show, what is each figure called, which are scored" — is asked of the STORE table and of
the ADVOCATE (per-employee) table. The store grain got this home at §COMMCALC-60; the rep grain never
got one, so `REP_FIELDS` had no reader outside the sweep and three trade-in columns the portal sends
reached no surface. Adding a second module would have been the sibling derivation the index rules
forbid, so `catalog(grain=…)` answers for either table and every existing caller keeps the store
grain as its default.

WHY THE LABELS ARE PER GRAIN AND THAT IS NOT A SECOND COPY. A column name does not mean the same
thing on both tables: `atu` is a RATE on the store table and a COUNT of ATU activations on the
advocate table. "What does this column mean" is therefore a fact about a column ON A TABLE, and two
tables are two facts, not one fact twice. Each grain's label map is checked against its own field map
by the lock, so a column declared in the sweep and left unnamed is still a build failure.

PURE: stdlib only, no DB, no network, no app config. Proof: `backend/harness_dlar_metric_catalog.py`
and `backend/tests/unit/test_dlar_metric_catalog.py`.
"""
from app.modules.commcalc import dlar_sweep as _ds
from app.modules.commcalc import kpi_failing as _kf

# ── HOW A FIGURE IS GROUPED ON A SURFACE ────────────────────────────────────────────────────────
# Display grouping, in display order. A group is presentation, so it lives beside the labels and not
# in the feed mapping — but it is DECLARED (not guessed from the column name) so a surface cannot
# invent its own grouping and drift from the next one.
GROUPS = ("scored", "activations", "trade_ins", "attach", "loyalty", "target", "trend")

# ── WHICH TABLE IS BEING ASKED ABOUT ────────────────────────────────────────────────────────────
GRAIN_STORE = "store"   # commcalc.raw_dlar_store — one row per door
GRAIN_REP = "rep"       # commcalc.raw_dlar_rep  — one row per advocate (the employee grain)
GRAINS = (GRAIN_STORE, GRAIN_REP)
#: The store grain is the default so that every caller written before the rep grain existed keeps
#: answering the question it was asking. A default here is a POLICY, not a tenant's vocabulary, which
#: is the one thing the 2026-10-30 rule bans a default from being.
GRAIN_DEFAULT = GRAIN_STORE

# our column → (human label, display group). The ONE place a store-DLAR figure is named.
#
# A column declared in `dlar_sweep.STORE_FIELDS` and absent here is a BUILD FAILURE, not a silently
# unnamed metric: `harness_dlar_metric_catalog.py` checks the two sides against each other. That is
# the lock that stops the next column from landing in the table and never reaching a surface.
LABELS = {
    # scored KPIs (which ones are scored is NOT decided here — see `_scored_by_column`)
    "atu":                          ("ATU %", "scored"),
    "protect_pct":                  ("Protect %", "scored"),
    "byod_pct":                     ("BYOD %", "scored"),
    "family_plan_pct":              ("Family Plan %", "scored"),
    "tmr3":                         ("3MR %", "scored"),
    "aal_conversion":               ("AAL %", "scored"),
    # activations
    "total_acts":                   ("Total Activations", "activations"),
    "gross_adds":                   ("Gross Adds", "activations"),
    "pay_now_acts":                 ("Pay-Now Activations", "activations"),
    "pay_later_acts":               ("Pay-Later Activations", "activations"),
    "total_upgrades":               ("Upgrades", "activations"),
    "swaps_total":                  ("Swaps", "activations"),
    "auxiliary_device_acts":        ("Auxiliary Device Acts", "activations"),
    "starlink_activations":         ("Satellite Activations", "activations"),
    "starlink_sales":               ("Satellite Sales", "activations"),
    "rpl_count":                    ("RPL Count", "activations"),
    # trade-ins
    "total_trade_ins":              ("Trade-Ins", "trade_ins"),
    "value_trade_ins":              ("Value Trade-Ins", "trade_ins"),
    "upgrade_value_trade_ins":      ("Upgrade Value Trade-Ins", "trade_ins"),
    "offer_trade_ins":              ("Offer Trade-Ins", "trade_ins"),
    "trade_in_unlocked_activations": ("Trade-In Unlocked Acts", "trade_ins"),
    # attach / quality
    "acc_attach_rate":              ("Accessory Attach %", "attach"),
    "protection_dop":               ("Protection DOP", "attach"),
    "protection_upgrades":          ("Protection Upgrades", "attach"),
    "byod_total":                   ("BYOD Total", "attach"),
    "byod_unlocked_activations":    ("BYOD Unlocked Acts", "attach"),
    "total_health_checks":          ("Health Checks", "attach"),
    "conversion_rate":              ("Conversion %", "attach"),
    "shopper_trak_conversion":      ("Foot-Traffic Conversion %", "attach"),
    "port_pct":                     ("Port-In %", "attach"),
    "avg_first_mrc":                ("Avg First MRC", "attach"),
    # loyalty
    "avg_platinum_points":          ("Avg Loyalty Points", "loyalty"),
    # target
    "sales_target":                 ("Sales Target", "target"),
    "psa_projected":                ("Projected % to Target", "target"),
    "projection":                   ("Projected Units", "target"),
    "zero_selling_days":            ("Non-Selling Days", "target"),
    # trend
    "mom_percent_change":           ("Month-over-Month %", "trend"),
    "yoy_percent_change":           ("Year-over-Year %", "trend"),
}

# ── THE ADVOCATE (EMPLOYEE) GRAIN'S OWN LABELS ──────────────────────────────────────────────────
# our `commcalc.raw_dlar_rep` column → (human label, display group). A SEPARATE map from `LABELS`
# above because the two tables spell different facts with some of the same words — see the module
# docstring. Derived from nothing: this is the naming, and `dlar_sweep.REP_FIELDS` is the feed.
REP_LABELS = {
    # scored KPIs (which ones are scored is NOT decided here — see `_scored_by_column`)
    "atu_pct":                      ("ATU %", "scored"),
    "protect_pct":                  ("Protect %", "scored"),
    "device_insurance_pct":         ("Device Insurance %", "scored"),
    "byod_pct":                     ("BYOD %", "scored"),
    # activations
    "gross_adds":                   ("Gross Adds", "activations"),
    "ga_prepaid":                   ("Prepaid Activations", "activations"),
    "ga_postpaid":                  ("Postpaid Activations", "activations"),
    "upgrades":                     ("Upgrades", "activations"),
    "atu":                          ("ATU Activations", "activations"),
    "tablet_ga":                    ("Tablet Activations", "activations"),
    # trade-ins (owner 2026-12-10) — the funnel, in funnel order, which is why the labels say so
    "trade_ins":                    ("Trade-Ins", "trade_ins"),
    "trade_ins_received":           ("Trade-Ins Received", "trade_ins"),
    "trade_ins_reimbursed":         ("Trade-Ins Reimbursed", "trade_ins"),
    # attach / quality
    "device_insurance_total":       ("Device Insurance Total", "attach"),
    "device_insurance_ga":          ("Device Insurance on Activations", "attach"),
    "device_insurance_upgrades":    ("Device Insurance on Upgrades", "attach"),
    # loyalty
    "platinum_pts":                 ("Loyalty Points", "loyalty"),
    "avg_platinum_pts":             ("Avg Loyalty Points", "loyalty"),
    "platinum_pts_5plus":           ("Loyalty Sales (5+)", "loyalty"),
}

# The store-identity columns every read of this table needs before any figure. Not metrics — they
# answer WHICH store, which is why they are excluded from the catalog by KIND (TEXT) and named here.
IDENTITY_COLUMNS = ("location", "address", "store_code")

# The same, at the employee grain: which PERSON, and which door they sold at. `rep_name` is the
# spelling a pay row reaches a person under (`commcalc.name_map`), so it leads.
REP_IDENTITY_COLUMNS = ("rep_name", "advocate_name", "store", "door_name", "salesforce_id")

#: A rep column that is the NUMERATOR OF A DERIVED KPI, not a figure of its own. The Ready App rate
#: is the one KPI this platform computes rather than reads: its numerator is a count on the feed and
#: its denominator is the store's own transactions, resolved at score time from a declared basis
#: (`kpi_failing.REP_DERIVED_RATES`, §COMMCALC-86). Showing the bare numerator beside the rate would
#: offer a person two numbers for one fact, the smaller of which looks like a shortfall.
#:
#: DEREFERENCED, never listed. The column is named in `kpi_failing`'s own map and read from there, so
#: there is no second copy of "which column feeds the derived rate" — and RULE TWO is kept, because
#: the source's own word for it is not spelled anywhere in this module.
DERIVED_INPUT_COLUMNS = tuple(num for num, _basis in _kf.REP_DERIVED_RATES.values())

# A column the sweep DERIVES rather than reads: `normalize_store` sums two source fields into it
# (`dlar_sweep.STORE_DERIVED_FROM`). It is a stored column a surface shows, so it belongs in the
# catalog; it has no source spelling of its own, and saying so stops a reader hunting for one.
DERIVED_COLUMNS = ("total_acts",)

# WHICH COLUMNS MIGRATION 002 ALREADY CREATED. Everything else arrives by hand-applied migration
# 1118 and is therefore PROBED per column before the one real select (`core.column_tolerant`,
# index §4b.1) — never assumed, because an unapplied migration would otherwise 400 the whole read
# and the page would show nothing rather than the columns that do exist.
PREEXISTING_COLUMNS = (
    "total_acts", "port_pct", "psa_projected", "family_plan_pct", "tmr3", "aal_conversion",
    "protect_pct", "atu", "byod_pct", "gross_adds", "pay_now_acts", "pay_later_acts",
    "total_upgrades", "conversion_rate", "acc_attach_rate", "avg_first_mrc", "sales_target",
    "zero_selling_days", "shopper_trak_conversion",
)

# The same, at the employee grain. MEASURED against production on 2026-12-10 (house org, read-only:
# `raw_dlar_rep` carried 40 columns and these are the catalogued ones among them), so this list is a
# record of the table rather than a hope about it. Everything else the catalog names arrives by
# migration 1157 and is probed. A column of the table that the catalog does not NAME is absent here
# too — the list answers "which catalogued column does the table already have", so the derived-rate
# numerator above is not in it and is therefore not selected either.
REP_PREEXISTING_COLUMNS = (
    "atu", "atu_pct", "avg_platinum_pts", "byod_pct",
    "device_insurance_ga", "device_insurance_pct", "device_insurance_total",
    "device_insurance_upgrades", "ga_postpaid", "ga_prepaid", "gross_adds",
    "platinum_pts", "platinum_pts_5plus", "protect_pct", "tablet_ga", "upgrades",
)

#: WHICH MIGRATION BRINGS A GRAIN'S OPTIONAL COLUMNS. Named per grain because the sentence a platinum
#: admin reads must say the number they have to run, and one number for both grains would send them
#: to the wrong file. Store columns arrive by 1118, employee trade-ins by 1157.
STORE_MIGRATION = "1118"
REP_MIGRATION = "1157"


def _scored_by_column(grain=GRAIN_DEFAULT):
    """{our column → metric_key} for the SCORED KPIs at this grain. DEREFERENCES the pay engine's own
    maps — `kpi_failing.STORE_KPI_COLUMNS` at store grain, `.REP_DLAR_COLUMNS` at rep grain — so the
    report's columns and the paid score cannot name a different set. A second copy here is the
    §19.28 defect wearing a reporting hat.

    The rep map is metric_key → a TUPLE of columns in fallback order (one KPI may be carried by
    either of two columns), so every spelling in the chain is marked scored: a surface that shows
    `protect_pct` and a surface that shows `device_insurance_pct` are showing the same scored KPI,
    and marking only the first would make the second read as an unscored extra. PURE."""
    if grain == GRAIN_REP:
        return {col: key for key, cols in _kf.REP_DLAR_COLUMNS.items() for col in cols}
    return {col: key for key, col in _kf.STORE_KPI_COLUMNS.items()}


def _grain_parts(grain):
    """(field map, label map, identity columns, derived columns, pre-existing columns, migration) for
    a grain. The ONE place a grain is turned into the four declarations that describe it, so a new
    reader cannot pick three of them and miss the fourth. PURE; an unknown grain reads as the
    default rather than raising, because a surface asking a bad question must still render."""
    if grain == GRAIN_REP:
        return (_ds.REP_FIELDS, REP_LABELS, REP_IDENTITY_COLUMNS, (),
                REP_PREEXISTING_COLUMNS, REP_MIGRATION)
    return (_ds.STORE_FIELDS, LABELS, IDENTITY_COLUMNS, DERIVED_COLUMNS,
            PREEXISTING_COLUMNS, STORE_MIGRATION)


def catalog(grain=GRAIN_DEFAULT):
    """Every DLAR figure a surface may show at this grain, in display order. PURE, DERIVED.

    One entry per measurable column:
      key      — the `commcalc.raw_dlar_store` (or `raw_dlar_rep`) column
      label    — what a person calls it
      group    — one of `GROUPS`
      kind     — `dlar_sweep.COUNT` or `.RATE` (how to format, and what absence means)
      scored   — the KPI metric_key when this column carries a scored KPI, else None
      source   — the source field spelling(s) the sweep reads for it; () when derived
      derived  — True when the sweep computes it from other fields
      optional — True when the column arrives by a hand-applied migration and must be probed
    """
    fields, labels, _ident, derived, preexisting, _mig = _grain_parts(grain)
    scored, out, seen = _scored_by_column(grain), [], set()
    rows = [(r[0], r[1], tuple(r[2:])) for r in fields
            if r[1] in (_ds.COUNT, _ds.RATE) and r[0] not in DERIVED_INPUT_COLUMNS]
    rows += [(c, _ds.COUNT, ()) for c in derived]
    for col, kind, source in rows:
        if col in seen:
            continue
        seen.add(col)
        label, group = labels.get(col, ("", ""))
        out.append({"key": col, "label": label, "group": group, "kind": kind,
                    "scored": scored.get(col), "source": source,
                    "derived": col in derived,
                    "optional": col not in preexisting})
    out.sort(key=lambda m: (GROUPS.index(m["group"]) if m["group"] in GROUPS else len(GROUPS),
                            m["label"]))
    return tuple(out)


# The column list EVERY reader of this table dereferences, so there is one spelling of it.
REQUIRED_COLUMNS = IDENTITY_COLUMNS + PREEXISTING_COLUMNS
OPTIONAL_COLUMNS = tuple(m["key"] for m in catalog() if m["optional"])


def required_columns(grain=GRAIN_DEFAULT):
    """Identity + the columns the table is known to have already. PURE."""
    _f, _l, ident, _d, preexisting, _m = _grain_parts(grain)
    return tuple(ident) + tuple(preexisting)


def optional_columns(grain=GRAIN_DEFAULT):
    """The catalogued columns that arrive by a hand-applied migration and must therefore be PROBED
    before the one real select (`core.column_tolerant`, §4b.1) — never assumed, because an unapplied
    migration would 400 the whole read and show a page nothing rather than the columns that do
    exist. PURE."""
    return tuple(m["key"] for m in catalog(grain) if m["optional"])


def select_columns(grain=GRAIN_DEFAULT):
    """Identity first, then every catalogued figure — the whole column list, no duplicates. PURE."""
    cols, seen = [], set()
    for c in required_columns(grain) + optional_columns(grain):
        if c not in seen:
            seen.add(c)
            cols.append(c)
    return tuple(cols)


def filter_keys(grain=GRAIN_DEFAULT):
    """The metric keys a "filter by the KPI" picker may offer (owner 2026-11-10). They ARE the
    catalog, in catalog order, so a picker can never offer a figure the read does not return."""
    return tuple(m["key"] for m in catalog(grain))


def by_key(grain=GRAIN_DEFAULT):
    """{column → catalog entry} for a caller holding a column name. PURE."""
    return {m["key"]: m for m in catalog(grain)}


# WHY THE SENTENCE GOES UNDER `reason` AND NOT `unavailable_reason` (§19.36, caught by CI
# 2026-11-10 on the first push of this change). It names a migration, which is a SETUP INTERNAL: a
# tenant must see the one neutral house sentence and the platform super admin the detail. That
# swap is `SetupNoticeMiddleware`'s job and the boundary reads ONLY the message-shaped keys in
# `core.setup_notice.MESSAGE_KEYS` — `reason` is one of them, `unavailable_reason` is not. Under the
# wrong key the internals would have gone straight to the customer, so the key IS the fix, not the
# wording. `available` carries the machine-readable half, so a surface can still say "not stored yet"
# without reading the sentence at all.
UNAVAILABLE_REASON_KEY = "reason"


def present_catalog(present_columns, grain=GRAIN_DEFAULT):
    """The catalog as it is TRUE OF THIS DATABASE: each entry stamped with whether the column exists
    yet. A figure whose migration has not been applied is reported as unavailable WITH its reason —
    never omitted (which reads as "this carrier does not publish it") and never shown as 0 (which
    reads as "the store sold none"). `present_columns` is what `core.column_tolerant.present_columns`
    probed. PURE."""
    present = set(present_columns or ())
    mig = _grain_parts(grain)[5]
    out = []
    for m in catalog(grain):
        avail = (not m["optional"]) or m["key"] in present
        out.append(dict(m, available=avail,
                        **{UNAVAILABLE_REASON_KEY:
                           None if avail else f"column not yet applied (migration {mig})"}))
    return tuple(out)


# ── IS A SCORED KPI A COUNT OR A RATE — ONE HOME (owner 2026-12-17, index §COMMCALC-135) ────────
#: Re-exported so a caller comparing a kind never has to reach past this module for the words, and
#: so there is one spelling of them rather than a literal 'count' in every surface.
COUNT = _ds.COUNT
RATE = _ds.RATE


# ── A KPI CAN BE POINTED AT A COLUMN OF THE PULLED REPORT (owner 2026-12-17, index §COMMCALC-135) ─
#
# OWNER DIRECTIVE, verbatim: *"if the system pull the trade in report then it shoudl ask teh user to
# map the new kpi added to data being pulled for the kpi so it is easy and we dont land in to the
# manual issue"*.
#
# THE DEFECT IT ANSWERS. "Which column fills this KPI" lived only in `kpi_failing`'s maps — in CODE —
# so a tenant could declare a metric on the KPI Definitions screen and had no way to say what feeds
# it. The screen normalises a typed name to snake_case, so "Trade In" became `trade_in` while the
# house map spells the same metric `tradein`; measured on the house org at 16:42:35Z on the day of
# the directive, that declaration matched no column, every rep resolved `no_data`, and because
# `score()` leaves no_data out of the met-count the category looked like a working KPI while nothing
# could ever fill it. Spelling now decides nothing: the tenant names the COLUMN.
#
# RULE TWO IS KEPT. The house maps stay the default for every org; a declaration is a per-org CONFIG
# ROW (`carrier_kpi_metric.feed_column`, migration 1170), never a branch in code and never a second
# map. And the override flows into the scorer through `rep_kpi_values`'s own `rep_columns` /
# `store_columns` arguments, which already exist — no money path changes shape to honour it.


def mappable_columns(grain=None):
    """Every column a KPI may be MAPPED to, for a picker. PURE, DERIVED.

    IT IS THE CATALOG ITSELF, so a picker can never offer a column the read does not return — the
    same property §COMMCALC-60 gave the filter picker. Identity columns are excluded by construction
    (they are not figures: `rep_name` says WHICH person, and a KPI mapped to it would score a name).

    Each entry: key, label, group, kind, grain — enough for a screen to group the list and say what
    unit the figure is in, with no second declaration of any of it."""
    out = []
    for g in (GRAINS if grain is None else (grain,)):
        for m in catalog(g):
            out.append({"key": m["key"], "label": m["label"], "group": m["group"],
                        "kind": m["kind"], "grain": g})
    return tuple(out)


def effective_column_maps(declarations=None):
    """The house column maps with THIS ORG'S declared feed columns layered on ->
    {"rep": {...}, "store": {...}, "ignored": ((metric_key, column), ...)}. PURE, never raises.

    `declarations` is `{metric_key: feed_column}` from `carrier_kpi_metric.feed_column`. With nothing
    declared the maps come back byte-identical to `kpi_failing`'s own, which is every tenant today.

    MISSING BEATS WRONG (§19.26). A column this feed does not carry is IGNORED AND NAMED, never
    obeyed: accepting it would leave a KPI reading `no_data` for ever while the screen showed a
    mapping, which is the silence this whole change came out of. The caller reports `ignored` so a
    person is told which declaration could not be used and why.

    THE GRAIN COMES FROM THE COLUMN, not from the caller. A column of the advocate table feeds the
    rep map and one of the store table feeds the store map, because that is where the value will be
    read from — asking the declarer to also state the grain would be a second fact to get wrong."""
    rep = dict(_kf.REP_DLAR_COLUMNS)
    store = dict(_kf.STORE_KPI_COLUMNS)
    ignored = []
    rep_cols, store_cols = by_key(GRAIN_REP), by_key(GRAIN_STORE)
    for key, col in (declarations or {}).items() if isinstance(declarations, dict) else ():
        k, c = str(key or "").strip(), str(col or "").strip()
        if not k or not c:
            continue
        if c in rep_cols:
            rep[k] = (c,)
        elif c in store_cols:
            store[k] = c
        else:
            ignored.append((k, c))
    return {"rep": rep, "store": store, "ignored": tuple(ignored)}


def metric_kind(metric_key, grain=None, maps=None):
    """COUNT / RATE / None for a SCORED KPI metric_key — the unit a surface must render it in. PURE.

    THE REPORTED DEFECT (owner 2026-12-17). `commcalc/kpi/page.tsx` printed every scored KPI as
    `value.toFixed(1) + '%'` against `target <n>%`. That is right for the house seven, which are all
    rates, and wrong for the eighth: trade-ins are a COUNT (`kpi_failing.REP_DLAR_COLUMNS["tradein"]`,
    and the reason it is a count rather than a rate is recorded there). It is also wrong TODAY for the
    count metrics other tenants already declare — `acts`, `quota`, `tablets` have been rendering as
    percentages on that page for every tenant that declared them.

    DERIVED FROM THE PAY ENGINE'S OWN MAPS, copying neither. A scored metric is carried by a rep
    column, a store column, or by a derived rate; the catalog already knows what each COLUMN is, so
    the metric's unit is that column's `kind` and never a second declaration that can drift from it.

    THREE ANSWERS, AND None IS ONE OF THEM. A metric that no feed fills — a tenant's hand-entered
    `commcalc.kpi_actual` value — has no declared unit, and claiming one is exactly how a count came
    to be printed as a percentage. `None` means "say nothing about the unit", so the surface prints
    the number the tenant typed and no suffix this module cannot justify.

    RESOLUTION ORDER, and it is not arbitrary: a DERIVED rate first (its numerator is a count column,
    so reading the column would answer `count` for a metric that is a percentage), then the rep
    grain, then the store grain. `grain` pins the question to one table when a caller knows which it
    is asking about; the default asks both, rep first, which is the grain a scored KPI is reported at.
    """
    key = str(metric_key or "").strip()
    if not key:
        return None
    if key in _kf.REP_DERIVED_RATES:
        return RATE
    # `maps` is `effective_column_maps`'s answer when the caller has the org's declarations in hand,
    # so a MAPPED metric is described in its column's unit exactly as a house one is. Omitted, the
    # house maps answer — which is what every caller without an org in scope must get.
    rep_map = (maps or {}).get("rep") or _kf.REP_DLAR_COLUMNS
    store_map = (maps or {}).get("store") or _kf.STORE_KPI_COLUMNS
    want = (GRAIN_REP, GRAIN_STORE) if grain is None else (grain,)
    for g in want:
        cols = (rep_map.get(key) or ()) if g == GRAIN_REP \
            else ((store_map.get(key),) if store_map.get(key) else ())
        entries = by_key(g)
        for col in cols:
            got = entries.get(col)
            if got and got["kind"] in (COUNT, RATE):
                return got["kind"]
    return None
