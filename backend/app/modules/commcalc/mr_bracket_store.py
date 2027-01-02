"""THE ONE PLACE THE BRACKET DECLARATIONS ARE LOADED FROM (index §COMMCALC-145).

`mr_bracket.py` is PURE and must stay so — its proof harness is DB-free and its AST lock sweeps it
for literals. So the reading of the two declaration tables lives here, in ONE function, rather than
being typed again at each of the five screens. Five screens with their own SELECT is five chances to
narrow one of them differently and have two screens disagree about what a tenant declared; that is
the duplicate defect the house rules forbid, and this file exists to make it impossible.

ORG-SCOPED ON EVERY LEG. `.eq("org_id", org_id)` on both tables, with no house-org fallback: a
bracket grid is a tenant's own contract and the house org's grid is not a default for anybody
(owner directive 2026-10-30). An org that has declared nothing is told so in words.

DEGRADES CORRECTLY WITHOUT ITS MIGRATIONS. 1184 and 1185 are surfaced for approval and not applied,
so these relations may not exist. A failing select is reported as a schema notice in words — never
as an empty grid, which would read exactly like a tenant that declared nothing, and which would let
a reader conclude "we are in no bracket" from a missing table.

READ-ONLY. Books nothing, pays nobody, moves no money.
"""

from app.modules.commcalc import data_lineage_registry
from app.modules.core.relation_home import schema_of

POLICY_RELATION = "mr_bracket_policy"
GRID_RELATION = "mr_bracket_grid"
#: Dereferenced, never spelled: the lineage registry is where a feed's table name lives, and a
#: second copy at this call site is the divergence that registry exists to stop (§CORE-17.3k).
RETENTION_RELATION = data_lineage_registry.MR_RETENTION

#: Shown when the declaration tables are not in the database yet.
#:
#: WORDED IN THE SHAPE `SETUP_INTERNAL` RECOGNISES ("migration NNN is not applied"), so the response
#: boundary can neutralise it into the one customer sentence rather than handing a tenant the
#: platform's own file names — `harness_carrier_vocab_guard.py`'s setup-internals axis caught this
#: note in its first wording and was right to: a hint that names internals in a shape the detector
#: cannot see is a hint the boundary cannot protect. The reason the note exists at all is unchanged:
#: an empty grid reads exactly like a tenant that has declared no brackets.
SCHEMA_BEHIND_NOTE = (
    "The bracket rule and its grid cannot be read yet: migration 1184 is not applied, and "
    "migration 1185 is not applied. Nothing is shown rather than an empty grid, because an empty "
    "grid reads exactly like having declared no brackets at all.")

#: Shown when the rule is declared but the carrier's retention file has never been loaded. A
#: DIFFERENT fact again from the two below: the tenant has done its part and the FEED is missing, so
#: the sentence says which upload answers it rather than implying nothing was declared.
NO_RETENTION_FEED_NOTE = (
    "No retention file has been loaded for this organization, so no location can be measured yet. "
    "This is the carrier's own statement of how many of each month's activations kept paying, and "
    "nothing in our own data can stand in for it: the residual feed names no subscriber and the "
    "transaction feed carries no phone number. Load it through the mapped upload as report "
    "\"mr_retention\"; nothing is estimated in the meantime.")

#: Shown when the relations exist and this org has put nothing in them. A DIFFERENT sentence from the
#: one above on purpose: "not built yet" and "nothing declared" are two facts and a reader acts on
#: them differently.
NOTHING_DECLARED_NOTE = (
    "No replenishment bracket is declared for this organization, so nothing here can be measured. "
    "A bracket rule is a carrier contract: it is declared per organization and there is no house "
    "default behind it, because another tenant's thresholds are not this one's.")

Declarations = tuple  # (policies, grid, notice) — kept a plain tuple so callers cannot mutate it.


def fetch_declarations(client, *, org_id, carrier_id=None):
    """Every bracket policy and grid row this org has declared, policies in their declared order.

    `carrier_id` narrows the POLICIES only, and only when given: the grid is keyed by store size,
    not by carrier, so narrowing it here would hide the bands a policy points at.

    Returns `(policies, grid, notice)`. `notice` is empty when there is something to show, and
    otherwise says in words which of the two reasons applies.
    """
    schema = schema_of(POLICY_RELATION)
    behind = False
    policies = []
    grid = []
    try:
        q = (client.schema(schema).table(POLICY_RELATION)
             .select("*").eq("org_id", org_id))
        if carrier_id:
            q = q.eq("carrier_id", carrier_id)
        policies = (q.order("sort_order").execute().data) or []
    except Exception:
        behind = True
    try:
        grid = ((client.schema(schema_of(GRID_RELATION)).table(GRID_RELATION)
                 .select("*").eq("org_id", org_id).execute().data) or [])
    except Exception:
        behind = True

    if behind:
        return [], [], SCHEMA_BEHIND_NOTE
    if not policies or not grid:
        return policies, grid, NOTHING_DECLARED_NOTE
    return policies, grid, ""


def store_sizes(grid):
    """The size bands this org declared, in the order its own grid gives them.

    THE ONE PLACE A HOUSE DEFAULT IS BANNED (owner directive 2026-10-30). A size band is a tenant's
    own vocabulary, so the picker is built from the tenant's rows and from nothing else. A tenant
    that declared none is offered none and told so, never shown another tenant's bands.
    """
    seen = []
    for g in grid or ():
        key = g.get("store_size_key")
        if key and key not in seen:
            seen.append(key)
    return seen


def fetch_retention(client, *, org_id, months=None, carrier_id=None):
    """THE carrier's retention rows for this org, landed by the mapped upload (mig 1187).

    `months` narrows to a list of (year, month) activation months when given — the windows the
    tenant's own policies name. Narrowed in the QUERY rather than after, because a tenant with years
    of history should not have it all crossing the wire to answer one quarter.

    ORG-SCOPED, with no house-org fallback: another tenant's activations in this denominator would
    change this tenant's bracket. Returns `(rows, notice)`; `notice` is empty when there is
    something to measure.
    """
    schema = schema_of(RETENTION_RELATION)
    try:
        q = (client.schema(schema).table(RETENTION_RELATION)
             .select("*").eq("org_id", org_id))
        if carrier_id:
            q = q.eq("carrier_id", carrier_id)
        if months:
            # One OR over the window's months. The years and months are integers from the tenant's
            # own declaration, never from a request, and they go through the filter builder rather
            # than into a string.
            years = sorted({int(y) for y, _ in months})
            nums = sorted({int(m) for _, m in months})
            q = q.in_("activation_year", years).in_("activation_month", nums)
        rows = (q.execute().data) or []
    except Exception:
        return [], SCHEMA_BEHIND_NOTE
    if not rows:
        return [], NO_RETENTION_FEED_NOTE
    return rows, ""


# ------------------------------------------------------- what an admin may declare, and how

#: The fields a POLICY row is declared with, in the order an editor should present them.
#:
#: ★ THE ONE HOME FOR THE WRITABLE SHAPE. The writer derives its column list from this and the
#: editor derives its controls from it, so a column added to the table by a later migration cannot
#: be added to the reader and forgotten by the only writer — which is exactly what happened to the
#: rate home when it gained a rung (§19.18, and §COMMCALC-141 fixed it the same way).
#: `id`, `org_id`, `created_at` and `updated_at` are NOT here: they are the store's to set, never the
#: caller's, and accepting an `org_id` from a payload is how one tenant writes into another's grid.
POLICY_WRITABLE_FIELDS = (
    "carrier_id", "metric_key", "sort_order", "replenishments_required", "lookback_months",
    "window_months", "min_activations", "apply_offset_days", "counted_until", "measured_at",
    "ratio_excluded_categories", "effective_date", "notes",
)

#: The fields a GRID row is declared with. `min_rate` and `rung_pct` are objects keyed by the
#: tenant's own metric and rung names — which names exist is `mr_bracket.bracket_columns`' answer
#: and never a list spelled here.
GRID_WRITABLE_FIELDS = (
    "carrier_id", "store_size_key", "store_size_label", "size_min_doors", "size_max_doors",
    "bracket", "min_rate", "rung_pct", "ladder_total_pct", "effective_date", "notes",
)

#: The key tuples, DERIVED from the unique indexes migrations 1184 and 1185 create and passed to
#: PostgREST as the on-conflict target. Spelled once each: a column list written at a call site is a
#: second statement of the table's key, and the two drift.
POLICY_ON_CONFLICT = "org_id,carrier_id,metric_key,effective_date"
GRID_ON_CONFLICT = "org_id,carrier_id,store_size_key,bracket,effective_date"

#: Every column a write may name that a database without 1184/1185 does not have. A write that
#: cannot land is REFUSED in words naming the migration, never quietly shorn of a field: dropping a
#: key column would overwrite the row beside it rather than sit next to it (§COMMCALC-141's
#: `SCHEMA_MAY_LAG_COLUMNS`, the same rule for these two tables).
SCHEMA_MAY_LAG_COLUMNS = (POLICY_RELATION, GRID_RELATION, "store_size_key", "bracket",
                          "metric_key", "min_rate", "rung_pct", "carrier_id",
                          "effective_date")
#: EVERY KEY COLUMN OF BOTH TABLES IS IN THAT LIST, and the lock holds it there. A key column
#: silently dropped from a write does not save a partial row — it overwrites the row beside it,
#: because the two then collide on the same on-conflict target.

#: Refused when an admin sends a floor against a metric this org has not declared a policy for.
#:
#: A floor stored against a metric the measurement never reads is a number that looks declared and
#: does nothing — the reader believes a band is set and no location is ever judged against it. The
#: refusal names the metrics that ARE declared, because a vocabulary an admin cannot see is a ruling
#: they cannot make (§69.7).
UNDECLARED_METRIC_NOTE = (
    "A band floor can only be declared for a metric this organization has a window rule for, "
    "otherwise the floor is stored and never read. Declared here: %s. Add the window rule first, "
    "or correct the metric's name to match it.")

#: Refused when nothing at all is declared and a grid row arrives first.
NO_POLICY_FIRST_NOTE = (
    "No window rule is declared for this organization yet, so there is no metric a band floor could "
    "be set against. The rule comes first: it is what says how the ratio is measured, over which "
    "months, and how many activations a location needs before it is measured at all.")


#: Who may CHANGE these two declarations (index §COMMCALC-147).
#:
#: ★ IT LIVES HERE AND NOT IN `account/report_gates`, AND THAT WAS A CI FINDING. That module's
#: `REPORT_LABELS` is the FINANCE grant registry: `harness_finance_read_needs_a_grant` §M20c/§M20d
#: require its keys to partition into the finance PAGE set the /accounts layout opens on and the
#: FIGURE set that opens no page, and it compares that page set against the browser's own mirror.
#: A commission key in there is a second meaning for one registry — the class the house rules forbid
#: — and it went red the moment it was added. The KEY belongs to the declaration it gates; only the
#: RULE for holding one is shared, and that rule is `app/core/data_grant.holds`.
#:
#: Default-closed on that rule: administrators hold it without anything being granted, and an admin
#: can grant it on a role, which is the owner's 2027-01-01 "with admin rights" stated once and
#: delegable rather than admin-forever.
DECLARE_GRANT = "mr_bracket_declare"

#: The human wording, served to the refusal and mirrored in the Roles screen's tickable list, so the
#: permission an admin is granting is spelled the same in both places.
DECLARE_GRANT_LABEL = "Replenishment bracket rule and grid (changing it)"
