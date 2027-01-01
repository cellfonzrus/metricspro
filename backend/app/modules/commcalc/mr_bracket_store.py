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

from app.modules.core.relation_home import schema_of

POLICY_RELATION = "mr_bracket_policy"
GRID_RELATION = "mr_bracket_grid"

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
