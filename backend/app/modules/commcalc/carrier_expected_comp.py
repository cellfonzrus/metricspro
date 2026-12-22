"""THE ONE HOME for "what should the carrier pay US" — expected commission, per org x carrier x
product x payment component x effective date.

Index §COMMCALC-130, migration 1165. PURE — rows in, answers out. No DB handle is imported here; the
one function that reads a store takes the client as an argument, so this module can be proved
DB-free and cannot acquire a hidden second source.

OWNER ASK 2026-12-15: *"Then we need to have e place where the expected commission should be set up
for each carrier let us do that for all products offered like activations upgrades , tablet s, home
internet , xfinity , starlink etc based on which product is avaibke with which carrier , and the same
should be back wired into boost without changing anything so the data does not move on the boost
front"*.

THE CLASS THIS FIXES, named as a class and not as an instance (owner directive 2026-09-20). The
general fact that was wrong is not "one carrier's rate card has no carrier column". It is that THE
EXPECTED SIDE OF COMMISSION HAD ONE UNKEYED TABLE. A rate could not say which carrier owes it or
which product it is for, so:
  · a platform with four carriers could hold exactly one carrier's rates;
  · three of the four live tenants had an EMPTY expected side, which means every claim they could
    have made was unpriced, not wrong — invisible;
  · and the editor was carrier-gated to the one tenant whose rates happened to fit, so the others
    could not even see the screen.
The fix is not a second rate table for the carriers that were missing. It is the KEY: one home,
keyed properly, read by every caller, with the old table kept in place and dereferenced through the
same resolver so that no figure anybody is already looking at moves.

ONE FACT, ONE HOME, DEREFERENCED, NEVER COPIED. `resolve` is the only implementation of "which
declared rate applies here" on the expected side. `discrepancy_engine._get_rate` is now a one-line
dereference of it, and `harness_carrier_expected_comp.py` §D fails the build if that call goes away
or if a second candidate-filter appears anywhere in the backend.

WHY THE LEGACY STORE IS KEPT RATHER THAN MIGRATED. "Back wired into boost without changing anything
so the data does not move" is a measurable claim, so it is measured, not reassured about:
`comp_rates` rows are ADAPTED into this module's row shape (`adapt_legacy_rows`) and resolved by the
same function, and `harness_carrier_expected_comp.py` §B replays the 20 live rows of the house org
through both the retired semantics and this resolver over an exhaustive cross-product of component x
plan category x as-of date and asserts the returned float is IDENTICAL in every cell, Nones
included. Copying the rows into the new table would have been a data move with nothing proving it.

NULL MEANS ANY, AND THAT IS NOT NEW. `comp_rates.plan_category IS NULL` already meant "any
category", so carrier and product take the same semantics: NULL = any. That is exactly what makes a
legacy row a (carrier NULL, product NULL) row of the new table, and it is why the resolution rule
below is the old rule with two more optional filters that are vacuous for every legacy row.

A VOCABULARY A TENANT DECLARES IS A REQUIRED ARGUMENT (owner directive 2026-10-30). `products_for`
will not answer without being handed the org's own availability rows, and an org x carrier that has
declared nothing gets an EMPTY list with a reason in words — never another tenant's product mix, and
never the platform pick-list standing in for a declaration. The pick-list (`carrier_product_catalog`)
says only what a product may be CALLED; it is not a claim that any carrier has it.

WHAT IS DECLARED HERE AND NOT YET OBEYED, reported rather than quietly fixed (§COMMCALC-130). The
retired reader ignored `duration_months` and `rate_type` entirely: the month window was hardcoded in
the engine's body and flat-versus-percent was implicit in each call site. This module carries both
facts on the resolution so a caller CAN obey them, and changes no caller's arithmetic in this
change — teaching the engine to read them moves money and is its own decision.

MONEY POSTURE: this resolves. It writes nothing, rounds nothing and recomputes nothing.
"""

from datetime import date

# ── Vocabulary. These constants ARE the vocabulary; nothing else may spell them. ─────────────────

#: How a declared value is to be applied. `pct_mrc` = a fraction of the line's recurring charge,
#: `flat` = the amount itself. Carried on every resolution; see the module docstring for why no
#: caller's arithmetic changes in this change.
RATE_TYPES = ("pct_mrc", "flat")

#: Which store answered. Two words, so no surface may coin a third.
STORE_DECLARED = "declared"   # commcalc.carrier_expected_comp — the keyed home
STORE_LEGACY = "legacy"       # commcalc.comp_rates — the unkeyed card this supersedes
STORES = (STORE_DECLARED, STORE_LEGACY)

#: What a human is told each store IS. One map, so a screen cannot name a store differently from the
#: resolver that read it.
STORE_LABELS = {
    STORE_DECLARED: "Declared per carrier and product",
    STORE_LEGACY: "The unkeyed rate card this replaces (no carrier, no product)",
}

#: THE TABLE'S OWN KEY, in the migration's order, and the ONLY place it is written down. The upsert's
#: on-conflict target is DERIVED from it (`ON_CONFLICT`) rather than spelled at the call site, so the
#: key the router upserts on and the key the unique index enforces cannot drift apart — and no caller
#: hand-writes a column list of this table. `harness_carrier_expected_comp.py` §D checks both the
#: migration's index and the router against this tuple.
KEY_FIELDS = ("org_id", "carrier_id", "product_key", "component_key", "plan_category",
              "effective_date")
ON_CONFLICT = ",".join(KEY_FIELDS)

#: The availability declaration's key, same rule.
AVAILABILITY_KEY_FIELDS = ("org_id", "carrier_id", "product_key")
AVAILABILITY_ON_CONFLICT = ",".join(AVAILABILITY_KEY_FIELDS)

#: The canonical row shape. A caller builds rows with `normalize_row`; nothing reads raw dicts.
ROW_FIELDS = ("id", "carrier_id", "product_key", "component_key", "plan_category",
              "rate_type", "value", "duration_months", "effective_date", "notes", "store")

#: Said, in words, when an org x carrier has declared no products. Nothing declared means nothing
#: identified and the surface says SO, never a silent fall back to another tenant's products.
NOTHING_DECLARED = ("No products are declared for this carrier yet, so none can be offered. "
                    "That is not the same as this carrier selling nothing — nobody has said either "
                    "way. Declare its products to price them.")


class Resolution:
    """The declared rate that applies, and the row that declared it."""

    __slots__ = ("value", "rate_type", "duration_months", "row_id", "carrier_id",
                 "product_key", "component_key", "plan_category", "effective_date", "store")

    def __init__(self, row):
        self.value = float(row["value"])
        self.rate_type = row["rate_type"]
        self.duration_months = row["duration_months"]
        self.row_id = row["id"]
        self.carrier_id = row["carrier_id"]
        self.product_key = row["product_key"]
        self.component_key = row["component_key"]
        self.plan_category = row["plan_category"]
        self.effective_date = row["effective_date"]
        self.store = row["store"]

    def as_dict(self):
        return {k: getattr(self, k) for k in self.__slots__}

    def __repr__(self):  # pragma: no cover - debugging aid
        return "<Resolution %s=%s %s>" % (self.component_key, self.value, self.store)


def _as_date(v):
    """A date, from a date or an ISO string. Anything else is the caller's bug, loudly."""
    if isinstance(v, date):
        return v
    return date.fromisoformat(str(v)[:10])


def normalize_row(row, store=STORE_DECLARED):
    """One stored row -> the canonical shape. Missing optional keys become None, never a sentinel."""
    return {
        "id": row.get("id"),
        "carrier_id": row.get("carrier_id"),
        "product_key": row.get("product_key"),
        "component_key": row.get("component_key"),
        "plan_category": row.get("plan_category"),
        "rate_type": row.get("rate_type") or "flat",
        "value": row.get("value"),
        "duration_months": row.get("duration_months"),
        "effective_date": row.get("effective_date"),
        "notes": row.get("notes"),
        "store": row.get("store") or store,
    }


def normalize_rows(rows, store=STORE_DECLARED):
    """INPUT ORDER IS PRESERVED, deliberately. `max()` keeps the FIRST of equal keys, so two rows
    that tie on effective_date resolve to whichever the store returned first. That tie-break is
    inherited from the retired reader and is part of what §B proves identical; re-sorting here would
    break identity in exactly the cells nobody checks."""
    return [normalize_row(r, store) for r in (rows or [])]


def adapt_legacy_rows(comp_rates_rows):
    """`commcalc.comp_rates` rows -> canonical rows.

    A legacy row IS a (carrier NULL, product NULL) row of the keyed home: the old table could not say
    which carrier or product a rate belonged to, and NULL already meant "any" for the one dimension
    it did have. `comp_type` is the component. Nothing is renamed, re-rounded or dropped.
    """
    out = []
    for r in (comp_rates_rows or []):
        out.append(normalize_row({
            "id": r.get("id"),
            "carrier_id": None,
            "product_key": None,
            "component_key": r.get("comp_type"),
            "plan_category": r.get("plan_category"),
            "rate_type": r.get("rate_type"),
            "value": r.get("value"),
            "duration_months": r.get("duration_months"),
            "effective_date": r.get("effective_date"),
            "notes": r.get("notes"),
        }, store=STORE_LEGACY))
    return out


def candidates(rows, *, component, product=None, plan_category=None, as_of=None, carrier_id=None):
    """Every declared row that COULD apply, in input order.

    THE RULE, in one place and nowhere else: a row applies when its component matches exactly and
    each of carrier / product / plan_category either matches or is NULL ("any"), and its
    effective_date is on or before the as-of date. This is byte-for-byte the rule the retired reader
    applied to `comp_rates`, with two further optional filters that are vacuous for every legacy row
    (which carry carrier NULL and product NULL) — which is why adopting this home moves no figure.
    """
    if as_of is None:
        raise ValueError("as_of is required: a rate is a dated declaration and 'now' is not a date "
                         "a report may assume (index §COMMCALC-109)")
    when = _as_date(as_of)
    out = []
    for r in rows or []:
        if r.get("component_key") != component:
            continue
        if r.get("carrier_id") is not None and r.get("carrier_id") != carrier_id:
            continue
        if r.get("product_key") is not None and r.get("product_key") != product:
            continue
        if r.get("plan_category") is not None and r.get("plan_category") != plan_category:
            continue
        if _as_date(r.get("effective_date")) > when:
            continue
        out.append(r)
    return out


def resolve(rows, *, component, product=None, plan_category=None, as_of=None, carrier_id=None):
    """The declared rate that applies, as a `Resolution`, or None when nothing is declared.

    None is the honest answer and is never 0.00: a rate nobody declared cannot size a claim, and a
    zero there would read as "the carrier owes nothing", which is the absence-shaped defect
    §COMMCALC-22 already paid for on the gap column.
    """
    cands = candidates(rows, component=component, product=product,
                       plan_category=plan_category, as_of=as_of, carrier_id=carrier_id)
    if not cands:
        return None
    return Resolution(max(cands, key=lambda r: _as_date(r["effective_date"])))


def rate_value(rows, *, component, product=None, plan_category=None, as_of=None, carrier_id=None):
    """The declared value as a float, or None. The shape the retired `_get_rate` returned, so a
    caller that only needs the number dereferences this home instead of keeping its own filter."""
    r = resolve(rows, component=component, product=product, plan_category=plan_category,
                as_of=as_of, carrier_id=carrier_id)
    return None if r is None else r.value


# ── WHICH PRODUCTS A CARRIER HAS ─────────────────────────────────────────────────────────────────

def products_for(availability_rows, *, carrier_id, catalog=None):
    """The products THIS carrier is declared to have, and the reason when there are none.

    `availability_rows` is a REQUIRED argument with no default behind it (owner directive
    2026-10-30). A caller that has not asked the org must not be able to answer, so passing None is
    an error rather than an empty-but-plausible list: a silent empty would render as "this carrier
    sells nothing", and a plausible-looking answer is exactly how this class hides.

    A declared `is_available = false` is a declared NO and is excluded from the offer while still
    counting as a declaration — different from no row at all, which is "nobody has said".
    """
    if availability_rows is None:
        raise ValueError("availability_rows is required: which products a carrier has is the org's "
                         "own declaration and there is no house default for it "
                         "(owner directive 2026-10-30)")
    declared = [r for r in availability_rows if r.get("carrier_id") == carrier_id]
    keys = [r.get("product_key") for r in declared if r.get("is_available")]
    labels = {c.get("product_key"): c.get("label") for c in (catalog or [])}
    order = {c.get("product_key"): c.get("sort_order", 100) for c in (catalog or [])}
    keys = sorted(set(k for k in keys if k), key=lambda k: (order.get(k, 100), k))
    return {
        "carrier_id": carrier_id,
        "products": [{"product_key": k, "label": labels.get(k) or k} for k in keys],
        "declared": len(declared),
        "notice": "" if declared else NOTHING_DECLARED,
    }


def catalog_for(catalog_rows, *, org_id, house_org_id):
    """The pick-list this org may choose from: the platform rows plus the org's own, the org's own
    winning on a shared key. A WORD TO PICK IS NOT AN AVAILABILITY CLAIM — nothing here says any
    carrier has any of it; `products_for` is the only thing that answers that."""
    by_key = {}
    for r in (catalog_rows or []):
        if not r.get("is_active", True):
            continue
        key = r.get("product_key")
        if not key:
            continue
        own = r.get("org_id") == org_id and org_id != house_org_id
        if key not in by_key or own:
            by_key[key] = {"product_key": key, "label": r.get("label") or key,
                           "sort_order": r.get("sort_order", 100),
                           "source": "org" if own else "platform"}
    return sorted(by_key.values(), key=lambda c: (c["sort_order"], c["product_key"]))


# ── THE ONE READ. Impure by exactly one argument: the caller's client. ───────────────────────────

def fetch_rows(client, *, org_id, schema="commcalc"):
    """Every declared expected-comp row for this org, with the store that answered.

    PRECEDENCE, stated once so nobody re-derives it: the keyed home wins where the org has declared
    anything in it; otherwise the LEGACY card answers, unchanged. An org that has declared nothing
    new is therefore answered exactly as it was before this shipped, and an org that declares
    something is answered by what it declared. The legacy table is not a second home — it is the same
    fact in an older shape, read through this one function and adapted by this one module.

    DEGRADES CORRECTLY WITHOUT MIGRATION 1165. The new relations may not exist yet (the migration is
    surfaced for approval, not applied), so a failing select falls through to the legacy card rather
    than taking a surface down. Org-scoped on every leg.
    """
    rows = []
    try:
        # EVERY declared row for the org, never narrowed by carrier here. `resolve` applies the
        # carrier filter, and narrowing the SELECT would make "has this org declared anything" mean
        # "has it declared anything for THIS carrier" — which would send an org that has declared one
        # carrier's rates back to the legacy card for its second carrier.
        rows = ((client.schema(schema).table("carrier_expected_comp")
                 .select("*").eq("org_id", org_id).execute().data) or [])
    except Exception:
        rows = []
    if rows:
        return normalize_rows(rows, STORE_DECLARED), STORE_DECLARED
    legacy = (client.schema(schema).table("comp_rates")
              .select("*").eq("org_id", org_id).execute().data) or []
    return adapt_legacy_rows(legacy), STORE_LEGACY


# ── THE LADDERS A TENANT HAS DECLARED — one read, every caller ───────────────────────────────────
# A "ladder" is a declared rate that also says WHERE it starts, HOW LONG it runs and WHICH DAY it
# pays on: the four facts a month-of-life figure needs before it may be drawn at all (§PAYABLES-04.3).
# Two surfaces ask for them now — the forward projection of money still coming and the backward
# cohort view of what a trailing payment was earned by (§COMMCALC-140) — so the read and the shaping
# live HERE, in the module that owns the declaration, and both dereference them.
#
# WHICH COMPONENT IS A LADDER IS NOT A WORD THIS PLATFORM MAY CHOOSE. `component_key` is the TENANT'S
# OWN statement vocabulary, so a ladder is recognised by its SHAPE and never by its name: a company
# spelling its component "residual", "trailing spiff" or "TBV month" all get the same answer, and a
# company spelling it a fourth way needs no edit here.
LADDER_FIELDS_SQL = ("component_key,product_key,plan_category,rate_type,value,first_month,"
                     "duration_months,payout_day_convention,payout_fixed_day,mrc_gross_up,"
                     "first_rung_lag_days,later_rung_lag_days,effective_date,notes")


def fetch_ladder_rows(client, *, org_id, schema="commcalc"):
    """Every declared rate for this org that CAN drive a month-of-life figure, newest first.

    Degrades to nothing rather than raising: with migration 1174 unapplied the four day/lag columns
    do not exist, and a report that 500s teaches a reader less than one that says what is not
    declared yet. Returns (rows, error)."""
    try:
        rows = (client.schema(schema).table("carrier_expected_comp")
                .select(LADDER_FIELDS_SQL).eq("org_id", org_id)
                .order("effective_date", desc=True).limit(500).execute().data) or []
    except Exception as e:                        # noqa: BLE001 — a setup fault is reported, not raised
        print(f"WARN carrier_expected_comp ladder read unavailable: {e}")
        return [], str(e)
    return rows, None


def ladders_from_rows(rows):
    """PURE: (ladders, incomplete) — each ladder in `payables.projected_receipts`' own shape, plus the
    words the tenant used, so a surface can name whose declaration produced a figure.

    A row that declares too little is left OUT and COUNTED, never completed with an assumption:
    absence is not a declaration (§STOREOPS-22), and a half-declared ladder is no ladder.
    """
    from app.modules.payables import projected_receipts as _proj   # the ladder vocabulary's home
    out, incomplete = [], 0
    for r in rows or []:
        lad = {"first_rung": r.get("first_month"), "last_rung": r.get("duration_months"),
               "rate_type": r.get("rate_type"), "value": r.get("value"),
               "day_convention": r.get("payout_day_convention"),
               "fixed_day": r.get("payout_fixed_day"),
               # OWNER RULING 2026-12-19: the carrier pays a fixed number of days after an event, not
               # on a day of the month. Read as declared and handed on — which of the two applies to a
               # given rung is `projected_receipts.lag_for_rung`'s to answer, never this read's.
               _proj.FIRST_RUNG_LAG: r.get("first_rung_lag_days"),
               _proj.LATER_RUNG_LAG: r.get("later_rung_lag_days")}
        if not _proj.ladder_is_declared(lad):
            incomplete += 1
            continue
        out.append(dict(lad, component=r.get("component_key"), product=r.get("product_key"),
                        plan_category=r.get("plan_category"), notes=r.get("notes"),
                        effective_date=r.get("effective_date"),
                        mrc_gross_up=r.get("mrc_gross_up")))
    return out, incomplete


def rung_expectation(ladders, rung, list_mrc, lines):
    """What the DECLARED contract entitles this company to for one rung of one cohort, or None with
    the reason — the ONE place "which declared ladder prices rung n" is answered.

    Every ladder whose own first..last rung covers `rung` contributes, exactly as the forward
    projection sums its ladders, so a company declaring a first-month component and a trailing
    component is answered by both and neither surface can disagree about which applied. A rung no
    declared ladder covers returns None, which the caller reports in words — never 0.00, because
    "nobody declared this" and "the carrier owes nothing" are different claims about money and only
    one of them is safe to act on.

    PURE. The arithmetic is `projected_receipts.rung_amount`'s, including its refusal to price a
    percentage over a line whose plan price is unknown.
    """
    from app.modules.payables import projected_receipts as _proj
    # The REFUSAL VOCABULARY belongs to the report that prints it, so it is dereferenced rather than
    # spelled twice — two spellings of one absence is how a grid and its legend come to disagree.
    from app.modules.commcalc import commission_cohort as _why
    try:
        n = int(rung)
    except (TypeError, ValueError):
        return None, _why.WHY_NO_MONTH
    total, matched, unpriced = None, 0, 0
    for lad in ladders or []:
        try:
            first, last = int(lad["first_rung"]), int(lad["last_rung"])
        except (TypeError, ValueError, KeyError):
            continue
        if not (first <= n <= last):
            continue
        matched += 1
        amt = (_proj.rung_amount(list_mrc, rate_type=lad["rate_type"], value=lad["value"])
               if lad["rate_type"] == _proj.RATE_PCT_MRC
               else _proj.rung_amount(None, rate_type=lad["rate_type"], value=lad["value"]))
        if amt is None:
            unpriced += 1
            continue
        # A FLAT rate is per LINE and a percentage is already over the cohort's summed list price:
        # the cohort's size multiplies the first and must not multiply the second.
        if lad["rate_type"] == _proj.RATE_FLAT:
            amt = round(amt * int(lines or 0), 2)
        total = round((total or 0.0) + amt, 2)
    if not matched:
        return None, _why.WHY_NO_SCHEDULE
    if total is None:
        return None, _why.WHY_UNPRICED if unpriced else _why.WHY_NO_SCHEDULE
    return total, None
