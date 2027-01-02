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

# ── WHAT A RATE IS A PROMISE OF (§COMMCALC-141) ──────────────────────────────────────────────────
#
# A LADDER HAD ONE RATE AND ONE PROMISE FOR ALL OF ITS RUNGS, and both halves of that were wrong.
#
# The rate half is the `rung` dimension below. The promise half is here: nothing could say whether a
# rung is money the carrier OWES under the contract or money it may stop paying at will. Measured on
# the one tenant that has a trailing ladder, 51.9% of the money arrives as special incentive funding
# — the carrier's own feed spells it, `… New Activation SPF` beside `… New Activation Commission` —
# which its manual lets it withdraw on five days' written notice. A forecast that sums the two
# reports withdrawable money as owed, which is a different and much stronger claim.
#
# THE ABSENT KIND IS A THIRD STATE, NOT A DEFAULT. A row that states no kind is UNSTATED: nobody has
# said either way, and reading silence as "contractual" would manufacture the very promise this
# fixes. Absence is never a declaration (§STOREOPS-22).
KIND_CONTRACTUAL = "contractual"   # the agreement obliges the carrier to pay it
KIND_SPF = "spf"                   # special incentive funding — withdrawable on notice
COMMISSION_KINDS = (KIND_CONTRACTUAL, KIND_SPF)

#: Not one of the kinds, deliberately: it is what a row that declared none resolves to.
KIND_UNSTATED = "unstated"

#: What a human is told each kind IS. One map, so no screen may describe a promise differently from
#: the resolver that read it.
KIND_LABELS = {
    KIND_CONTRACTUAL: "Owed under the agreement",
    KIND_SPF: "Incentive funding — the carrier may withdraw it on notice",
    KIND_UNSTATED: "Nobody has said whether this is owed or withdrawable",
}

KIND_UNSTATED_NOTE = (
    "This rate does not say whether the carrier is obliged to pay it or may stop paying it at will, "
    "so it is reported apart from both. Silence is not a promise: a figure counted as owed on the "
    "strength of an unstated rate overstates what the agreement entitles this company to. State the "
    "kind on Carrier Expected Comp and it moves into the right column.")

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
#:
#: `rung` joins the key in §COMMCALC-141. Without it one component could carry exactly one rate, so
#: the only ladder expressible was a FLAT one — and every real rate card steps (this manual pays 50%
#: at rung 1, 75% at rungs 2 and 3, nothing after). A second row per rung would have COLLIDED on the
#: old key and silently overwritten its sibling, which is why the dimension belongs in the key and
#: not merely on the row.
#: `bracket` joins the key in §COMMCALC-144, for the same reason and with the same semantics. A
#: carrier can make the whole ladder depend on a retention bracket it measures; two brackets of one
#: ladder are two rates, and without the dimension the second would COLLIDE on the key and overwrite
#: its sibling. NULL still means ANY, so every row declared before it keeps the rate it resolves to
#: today and no tenant's figure moves.
KEY_FIELDS = ("org_id", "carrier_id", "product_key", "component_key", "plan_category", "rung",
              "bracket", "effective_date")
ON_CONFLICT = ",".join(KEY_FIELDS)

#: WHAT A CALLER MAY DECLARE, in one place. The editor's payload list is DERIVED from this rather
#: than typed at the call site: a hand-written column list is what let `rung` and `commission_kind`
#: be addable to the table, the row shape and the resolver while the one endpoint that writes them
#: quietly dropped them — the shape of defect this repo has paid for three times (§19.18). Keys here
#: are column names; `org_id` and `updated_by` are the server's and are deliberately absent.
WRITABLE_FIELDS = ("carrier_id", "product_key", "component_key", "plan_category", "rung",
                   "bracket", "rate_type", "value", "duration_months", "commission_kind",
                   "spf_notice_days", "spf_ends_on", "effective_date", "notes")

#: The columns migration 1180 adds. Named so the editor can tell a caller WHICH migration is missing
#: instead of relaying a store error nobody can act on, and so it cannot silently drop one of them:
#: dropping `rung` would make two rungs collide on the key and overwrite each other.
RUNG_KIND_COLUMNS = ("rung", "commission_kind", "spf_notice_days", "spf_ends_on")

#: EVERY COLUMN A MIGRATION ADDS TO THE KEY, IN ONE LIST, BECAUSE THE WRITER DEGRADES ON IT.
#: These columns are in the unique key, so a write cannot simply drop one: dropping `rung` would
#: overwrite the rung beside it, and dropping `bracket` would overwrite the bracket beside it. The
#: router catches a store error naming any of them and tells the caller WHICH migration is missing
#: instead of relaying an error nobody can act on.
#:
#: It is ONE list rather than a name per migration precisely because the router read only the
#: rung list when `bracket` was added, which would have degraded the editor into a raw store error
#: for anyone on a schema without 1186 — the un-wiring this repo has paid for three times (§19.18).
#: A new key column goes here in the same change that adds it, and the harness fails the build if
#: the router reads anything narrower.
SCHEMA_MAY_LAG_COLUMNS = RUNG_KIND_COLUMNS + ("bracket",)

SCHEMA_BEHIND_NOTE = (
    "This rate card can hold a rate per rung, say whether the carrier is obliged to pay it, and say "
    "which retention bracket it prices — but the database has not been given one of those columns "
    "yet: migration 1180 or 1186 is written and not applied. Nothing was saved, because saving a "
    "rung or a bracket the table cannot store would overwrite the one beside it instead of sitting "
    "next to it. Apply the migrations and this works.")

#: The availability declaration's key, same rule.
AVAILABILITY_KEY_FIELDS = ("org_id", "carrier_id", "product_key")
AVAILABILITY_ON_CONFLICT = ",".join(AVAILABILITY_KEY_FIELDS)

#: The canonical row shape. A caller builds rows with `normalize_row`; nothing reads raw dicts.
ROW_FIELDS = ("id", "carrier_id", "product_key", "component_key", "plan_category", "rung",
              "rate_type", "value", "duration_months", "commission_kind", "spf_notice_days",
              "spf_ends_on", "effective_date", "notes", "store")

#: Said, in words, when an org x carrier has declared no products. Nothing declared means nothing
#: identified and the surface says SO, never a silent fall back to another tenant's products.
NOTHING_DECLARED = ("No products are declared for this carrier yet, so none can be offered. "
                    "That is not the same as this carrier selling nothing — nobody has said either "
                    "way. Declare its products to price them.")


class Resolution:
    """The declared rate that applies, and the row that declared it."""

    __slots__ = ("value", "rate_type", "duration_months", "row_id", "carrier_id",
                 "product_key", "component_key", "plan_category", "effective_date", "store",
                 "rung", "asked_rung", "commission_kind", "spf_notice_days", "spf_ends_on")

    def __init__(self, row, asked_rung=None):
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
        #: The rung the ROW declares (None = any rung in its window) and the rung the CALLER asked
        #: about. They are two facts: a window row answers rung 4 without being a rung-4 row, and a
        #: reader that printed the row's own None as "rung 4" would be stating something nobody said.
        self.rung = row.get("rung")
        self.asked_rung = asked_rung
        self.commission_kind = row.get("commission_kind") or KIND_UNSTATED
        self.spf_notice_days = row.get("spf_notice_days")
        self.spf_ends_on = row.get("spf_ends_on")

    def as_dict(self):
        return {k: getattr(self, k) for k in self.__slots__}

    def __repr__(self):  # pragma: no cover - debugging aid
        return "<Resolution %s=%s %s>" % (self.component_key, self.value, self.store)


def _as_date(v):
    """A date, from a date or an ISO string. Anything else is the caller's bug, loudly."""
    if isinstance(v, date):
        return v
    return date.fromisoformat(str(v)[:10])


def _as_int_or_none(v):
    """An int, or None. A value that is not a whole number is NOT silently truncated — a notice
    period of 'five and a half days' is a typo somebody must fix, not a number to round."""
    if v is None or v == "":
        return None
    return int(v)


def _as_date_or_none(v):
    if v is None or v == "":
        return None
    return _as_date(v)


def _as_rung(v):
    """A rung number, or None meaning ANY rung.

    ONE home for reading a rung, so the stored side, the asked side and every surface agree on what a
    rung is. Rungs are counted from 1 because rung 1 is the month of the activation itself; a rung
    below 1 names no month and is refused rather than clamped, because clamping would answer a
    question nobody asked with a figure that looks like an answer.
    """
    if v is None or v == "":
        return None
    n = int(v)
    if n < 1:
        raise ValueError("a rung is counted from 1 (rung 1 is the month of the activation); "
                         "%r names no month" % (v,))
    return n


def kind_is_withdrawable(kind):
    """True only for a kind the carrier may stop paying. ONE test, so the resolver, the projection
    and any screen cannot each hold their own opinion of which money is safe. UNSTATED is False: it
    is not a promise that the money is withdrawable either — it is the absence of any statement, and
    it is reported on its own rather than folded into one side."""
    return kind == KIND_SPF


def spf_has_expired(resolved, *, as_of):
    """True when this resolution's incentive funding has a stated end date that has passed.

    `as_of` is REQUIRED and is a DATE: 'now' is not a date a report may assume (§COMMCALC-109), and a
    forecast dated from the clock would answer differently depending on when it was run. A resolution
    with no end date has not expired — the carrier may still withdraw it on notice, which is a
    different fact and is carried by `spf_notice_days`.
    """
    if resolved is None:
        return False
    ends = getattr(resolved, "spf_ends_on", None)
    if ends is None:
        return False
    return _as_date(ends) < _as_date(as_of)


def normalize_row(row, store=STORE_DECLARED):
    """One stored row -> the canonical shape. Missing optional keys become None, never a sentinel."""
    return {
        "id": row.get("id"),
        "carrier_id": row.get("carrier_id"),
        "product_key": row.get("product_key"),
        "component_key": row.get("component_key"),
        "plan_category": row.get("plan_category"),
        "rung": _as_rung(row.get("rung")),
        # NULL means ANY bracket, exactly as it does for carrier, product, plan category and rung.
        "bracket": row.get("bracket") or None,
        "rate_type": row.get("rate_type") or "flat",
        "value": row.get("value"),
        "duration_months": row.get("duration_months"),
        # The promise, and what it would take to withdraw it. An absent kind stays absent here and
        # becomes UNSTATED only on the resolution, so a stored row and a read of it cannot disagree
        # about whether anybody ever said.
        "commission_kind": row.get("commission_kind") or None,
        "spf_notice_days": _as_int_or_none(row.get("spf_notice_days")),
        "spf_ends_on": _as_date_or_none(row.get("spf_ends_on")),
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


def candidates(rows, *, component, product=None, plan_category=None, as_of=None, carrier_id=None,
               rung=None, bracket=None):
    """Every declared row that COULD apply, in input order.

    THE RULE, in one place and nowhere else: a row applies when its component matches exactly and
    each of carrier / product / plan_category / rung either matches or is NULL ("any"), and its
    effective_date is on or before the as-of date. This is byte-for-byte the rule the retired reader
    applied to `comp_rates`, with three further optional filters that are vacuous for every legacy row
    (which carry carrier NULL, product NULL and rung NULL) — which is why adopting this home moves no
    figure.

    THE BRACKET READS EXACTLY LIKE THE RUNG, and is filtered in the same loop rather than by a
    second pass: a row that names no bracket answers every bracket, which is what every row stored
    before §COMMCALC-144 does; a row that names one answers only that bracket, and `resolve` prefers
    it. Which bracket a location is IN is not decided here — that is `commcalc.mr_bracket`, and it
    arrives as an argument, so this module still holds exactly one kind of fact.

    THE RUNG READS EXACTLY LIKE THE OTHER THREE: a row that names no rung answers every rung in its
    window, which is what every row stored before §COMMCALC-141 does, so none of them move. A row
    that names one answers only that rung; `resolve` then prefers it, because a rate card that
    bothered to step at a rung means that step.
    """
    if as_of is None:
        raise ValueError("as_of is required: a rate is a dated declaration and 'now' is not a date "
                         "a report may assume (index §COMMCALC-109)")
    when = _as_date(as_of)
    asked = _as_rung(rung)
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
        if r.get("rung") is not None and r.get("rung") != asked:
            continue
        if r.get("bracket") is not None and r.get("bracket") != bracket:
            continue
        if _as_date(r.get("effective_date")) > when:
            continue
        out.append(r)
    return out


def _precedence(row):
    """The order rows are preferred in: latest effective_date first, and a row that NAMES this rung
    ahead of one that merely covers it.

    The date half is inherited from the retired reader and is what §B of
    `harness_carrier_expected_comp.py` proves identical. The rung half only ever separates rows that
    TIE on date, and every row stored before §COMMCALC-141 carries rung NULL — so for those the
    second element is equal across the board and `max` keeps the first of equals exactly as it did.
    """
    return (_as_date(row["effective_date"]),
            1 if row.get("rung") is not None else 0,
            1 if row.get("bracket") is not None else 0)


def resolve(rows, *, component, product=None, plan_category=None, as_of=None, carrier_id=None,
            rung=None, bracket=None):
    """The declared rate that applies, as a `Resolution`, or None when nothing is declared.

    None is the honest answer and is never 0.00: a rate nobody declared cannot size a claim, and a
    zero there would read as "the carrier owes nothing", which is the absence-shaped defect
    §COMMCALC-22 already paid for on the gap column.
    """
    cands = candidates(rows, component=component, product=product,
                       plan_category=plan_category, as_of=as_of, carrier_id=carrier_id, rung=rung,
                       bracket=bracket)
    if not cands:
        return None
    return Resolution(max(cands, key=_precedence), asked_rung=_as_rung(rung))


def rate_value(rows, *, component, product=None, plan_category=None, as_of=None, carrier_id=None,
               rung=None, bracket=None):
    """The declared value as a float, or None. The shape the retired `_get_rate` returned, so a
    caller that only needs the number dereferences this home instead of keeping its own filter."""
    r = resolve(rows, component=component, product=product, plan_category=plan_category,
                as_of=as_of, carrier_id=carrier_id, rung=rung, bracket=bracket)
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

#: The rung and the promise, asked for SEPARATELY so that a database without migration 1180 still
#: answers the question it can answer. Selecting a column that does not exist fails the whole read,
#: and a cohort report that goes blank teaches a reader less than one that reports every figure it
#: has with the promise left unstated (§POS-01: the feature degrades, and it says why).
LADDER_RUNG_FIELDS_SQL = ",".join(RUNG_KIND_COLUMNS)


def fetch_ladder_rows(client, *, org_id, schema="commcalc"):
    """Every declared rate for this org that CAN drive a month-of-life figure, newest first.

    Degrades to nothing rather than raising: with migration 1174 unapplied the four day/lag columns
    do not exist, and a report that 500s teaches a reader less than one that says what is not
    declared yet. Returns (rows, error)."""
    def _read(fields):
        return (client.schema(schema).table("carrier_expected_comp")
                .select(fields).eq("org_id", org_id)
                .order("effective_date", desc=True).limit(500).execute().data) or []
    try:
        rows = _read(LADDER_FIELDS_SQL + "," + LADDER_RUNG_FIELDS_SQL)
    except Exception as e:                        # noqa: BLE001 — migration 1180 may not be applied
        print(f"WARN carrier_expected_comp rung/kind columns unavailable, reading without them: {e}")
        try:
            rows = _read(LADDER_FIELDS_SQL)
        except Exception as e2:                   # noqa: BLE001 — a setup fault is reported, not raised
            print(f"WARN carrier_expected_comp ladder read unavailable: {e2}")
            return [], str(e2)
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
                        mrc_gross_up=r.get("mrc_gross_up"),
                        # THE PROMISE TRAVELS WITH THE RATE OR THE BACKWARD SURFACE CANNOT SEE IT.
                        # `rung_rate` already reads it off the ladder; not putting it there was how
                        # every cohort cell read as UNSTATED even where the row said otherwise
                        # (§COMMCALC-141). The rung column is carried too, so `_covering_ladders`
                        # can tell a rung declaration from the window around it.
                        rung=r.get("rung"),
                        # WHICH RETENTION BRACKET THIS RATE PRICES, carried for the same reason the
                        # rung is: §COMMCALC-144 put `bracket` in the key and in `candidates`, and
                        # left it off the LADDER, so the two readers of "which declared ladder prices
                        # rung n" could not see it. Two brackets of one component is what a bracket
                        # grid IS, and without this they read as one declaration stated twice —
                        # which `_covering_ladders` then resolves by precedence, silently pricing
                        # every location at whichever bracket won. §19.18, the fourth time.
                        bracket=r.get("bracket"),
                        commission_kind=r.get("commission_kind"),
                        spf_notice_days=r.get("spf_notice_days"),
                        spf_ends_on=r.get("spf_ends_on")))
    return out, incomplete


def rung_expectation(ladders, rung, list_mrc, lines, *, bracket=None):
    """What the DECLARED contract entitles this company to for one rung of one cohort, or None with
    the reason. A two-value dereference of `rung_expectation_detail`, which is the one walk.

    ★ ZERO IS AN ANSWER AND None IS NOT. A rung declared at 0% returns `(0.0, None)` — the contract
    pays nothing there and that is a figure. A rung no ladder covers returns `(None, reason)`. A
    caller that tests the total for truthiness collapses the two and reports a declared nothing as an
    undeclared one; test `is None`.
    """
    d = rung_expectation_detail(ladders, rung, list_mrc, lines, bracket=bracket)
    return d["total"], d["why"]


#: Said by a TENANT-WIDE figure that has had to set bracketed rates aside. A bracket is earned per
#: LOCATION, so a walk over one set of ladders for the whole company cannot resolve which of two
#: brackets applies, and summing both would report twice what any location can earn. The report that
#: CAN answer them is named, because "a declared rate is missing from this total" without saying
#: where to read it is a dead end rather than a disclosure.
BRACKETED_SET_ASIDE_NOTE = (
    "%d declared rate(s) are conditioned on a retention bracket and are not in this total. A "
    "bracket is earned per location, which a company-wide forecast cannot resolve; read those "
    "rates on the per-location projection instead."
)


def ladders_for(ladders, *, bracket=None):
    """The ladders that can price a location in `bracket` — the ONE home for that selection.

    THE SAME RULE `candidates` APPLIES TO ROWS, applied to ladders, because a ladder is a row that
    has been shaped and the rule cannot be allowed two spellings. A ladder naming no bracket answers
    every bracket (every rate declared before §COMMCALC-144 keeps its meaning); a ladder naming one
    answers only that bracket.

    ★ AN UNASKED CALLER GETS AN ABSENCE, NEVER ANOTHER BRACKET'S RATE. `bracket=None` selects the
    unbracketed ladders alone, so a surface that has not resolved a location's bracket reports
    "nothing declared" in words rather than a plausible figure taken from whichever bracket happened
    to win a precedence tie. That direction is the whole safety of the default (owner directive
    2026-10-30: nothing declared means nothing identified, and the surface says so).
    """
    out = []
    for lad in ladders or ():
        if lad.get("bracket") is not None and lad.get("bracket") != bracket:
            continue
        out.append(lad)
    return out


def _covering_ladders(ladders, n, *, bracket=None):
    """The ladders that price rung `n`, ONE PER DECLARED COMPONENT.

    TWO COMPONENTS PAYING ONE RUNG ARE TWO PAYMENTS; TWO DECLARATIONS OF ONE COMPONENT ARE ONE. A
    company paying a first-month component and a trailing component at the same rung is owed both,
    which is why this sums across components. But a company that declares a rate for a whole window
    and then declares a rate for one RUNG of that window has stated the same fact twice, and summing
    those would DOUBLE its expected figure — measured: a window row at 75% beside a rung row at 75%
    answers 150% of the recurring charge, on a report whose whole purpose is to compare what arrived
    against what was owed.

    So within one (component, product, plan category) the winner is chosen by the SAME precedence
    `resolve` applies: the latest effective date, and on a tie the declaration that named this rung
    rather than the window around it. One rule, two readers, no second opinion (§COMMCALC-141).

    No live figure moves on any tenant today — only one company has declared a ladder at all, and it
    has declared exactly one row — but the day a rung is declared beside it, this is the difference
    between a doubled claim and a true one.
    """
    best = {}
    for lad in ladders_for(ladders, bracket=bracket):
        try:
            first, last = int(lad["first_rung"]), int(lad["last_rung"])
        except (TypeError, ValueError, KeyError):
            continue
        if not (first <= n <= last):
            continue
        group = (lad.get("component"), lad.get("product"), lad.get("plan_category"))
        # A declaration that names this rung alone BEATS one that spans a window containing it.
        names_this_rung = 1 if (lad.get("rung") is not None or first == last == n
                                or lad.get("rungs")) else 0
        # A declaration that names this BRACKET beats the one that covers every bracket, exactly as
        # naming the rung beats covering the window — `_precedence` already ranks rows that way and
        # this is the same ranking over the shaped ladders, never a second opinion about it.
        names_this_bracket = 1 if lad.get("bracket") is not None else 0
        key = (str(lad.get("effective_date") or ""), names_this_bracket, names_this_rung)
        if group not in best or key > best[group][0]:
            best[group] = (key, lad)
    return [lad for _, lad in best.values()]


def rung_expectation_detail(ladders, rung, list_mrc, lines, *, bracket=None):
    """The full answer for one rung of one cohort: what is entitled, why not when there is no figure,
    and WHICH PROMISES the figure rests on — the ONE place "which declared ladder prices rung n" is
    answered.

    The promise split is here and not in the caller because it must come from the same walk that
    produced the total: a reader that re-walked the ladders to classify the money could disagree with
    the figure it is classifying. `contractual` / `withdrawable` / `unstated` always sum to `total`.

    Every declared COMPONENT whose ladder covers `rung` contributes, so a company declaring a
    first-month component and a trailing component is answered by both. Two declarations of ONE
    component are one payment, not two: `_covering_ladders` applies the precedence `resolve` applies
    rather than summing a window rate and a rung rate into 150% of a plan. A rung no declared ladder
    covers returns None, which the caller reports in words — never 0.00, because
    "nobody declared this" and "the carrier owes nothing" are different claims about money and only
    one of them is safe to act on.

    PURE. The arithmetic is `projected_receipts.rung_amount`'s, including its refusal to price a
    percentage over a line whose plan price is unknown.
    """
    from app.modules.payables import projected_receipts as _proj
    # The REFUSAL VOCABULARY belongs to the report that prints it, so it is dereferenced rather than
    # spelled twice — two spellings of one absence is how a grid and its legend come to disagree.
    from app.modules.commcalc import commission_cohort as _why
    blank = {"total": None, "why": None, "contractual": 0.0, "withdrawable": 0.0, "unstated": 0.0,
             "kinds": ()}
    try:
        n = int(rung)
    except (TypeError, ValueError):
        return dict(blank, why=_why.WHY_NO_MONTH)
    total, matched, unpriced = None, 0, 0
    parts = {KIND_CONTRACTUAL: 0.0, KIND_SPF: 0.0, KIND_UNSTATED: 0.0}
    for lad in _covering_ladders(ladders, n, bracket=bracket):
        # WHAT THIS RUNG IS WORTH ON THIS LADDER is the projection's one home for the question, so a
        # ladder that steps is priced rung by rung and a flat one answers the same rate it always did
        # (§COMMCALC-141). Reading `lad["value"]` here would have been a second opinion that could
        # only ever express a flat ladder.
        spec = _proj.rung_rate(lad, n)
        if spec is None:
            continue
        matched += 1
        rate_type, value = spec.get("rate_type"), spec.get("value")
        amt = (_proj.rung_amount(list_mrc, rate_type=rate_type, value=value)
               if rate_type == _proj.RATE_PCT_MRC
               else _proj.rung_amount(None, rate_type=rate_type, value=value))
        if amt is None:
            unpriced += 1
            continue
        # A FLAT rate is per LINE and a percentage is already over the cohort's summed list price:
        # the cohort's size multiplies the first and must not multiply the second.
        if rate_type == _proj.RATE_FLAT:
            amt = round(amt * int(lines or 0), 2)
        kind = spec.get("commission_kind") or KIND_UNSTATED
        parts[kind] = round(parts.get(kind, 0.0) + amt, 2)
        total = round((total or 0.0) + amt, 2)
    if not matched:
        return dict(blank, why=_why.WHY_NO_SCHEDULE)
    if total is None:
        return dict(blank, why=_why.WHY_UNPRICED if unpriced else _why.WHY_NO_SCHEDULE)
    return {"total": total, "why": None,
            "contractual": parts[KIND_CONTRACTUAL], "withdrawable": parts[KIND_SPF],
            "unstated": parts[KIND_UNSTATED],
            "kinds": tuple(k for k in (KIND_CONTRACTUAL, KIND_SPF, KIND_UNSTATED) if parts[k])}
