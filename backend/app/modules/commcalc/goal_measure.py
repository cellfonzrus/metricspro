"""THE ONE HOME for "what MEASURES this goal type" — so a tenant's own goal is not one a rep types.

Migration 1144. PURE — rows in, dicts out, no DB, no network.

OWNER ASK (Sanjot, 2026-12-03, verbatim): *"im not able to add a target for tablets as a goal in
vzone , im sure that is not avaivle in other tenansta also , need to let the user decide what goals
are tehre rather than have them hard coded, add a page to define goals also unless it is already
there m, then make it visible in taregts and coaching page"*.

MEASURED FIRST, live, 2026-12-03 — the report was right and wider than it read. `target_axis([])`,
which is Vzone's axis because Vzone holds ZERO `closing_count_field_def` rows, returns exactly four
categories: activations, upgrades, byod, accessories. Those are physical columns on
`commcalc.targets` (mig 006) spelling one tenant's wireless vocabulary. Across all four tenants
fifteen categories are declared — house 4, Luxelink 4, NY Logistics 7, Vzone 0 — and not one of them
is a tablet. So Tablets was unreachable everywhere, exactly as the owner suspected.

THE HALF THAT ALREADY EXISTED, AND IS THEREFORE NOT BUILT AGAIN (the duplicate-check gate). A tenant
has declared its own categories since mig 1072, those categories have been TARGETABLE since mig 1074
(`commcalc.target_line`), and `targets_engine.target_axis` has been the one answer to "what is
targetable" since then. There is no second goal table here and no second axis: this module adds ONE
FACT to the registry that already exists.

THE CLASS THIS FIXES. "What answers this goal's ACHIEVED figure" had exactly TWO answers, both
written in code. `targets_engine.source_of` read:

    return SOURCE_SALES_FEED if cat in BUILTIN_UNITS else SOURCE_DECLARED

— the four built-in wireless words come from the sales feed, and EVERYTHING ELSE comes from a rep's
hand declaration at closing. So a tenant could add a goal type, but only one somebody types in every
day. Meanwhile the platform has known since 2026-09-28 which sale lines are tablets: the ONE device
classifier, `installment_category`, resolves a sale to `phone` / `tablet` / `watch` /
`home_internet` / `sim` / `accessory` from each org's own `installment_category_rule` rows ahead of a
built-in tail. A goal type had no way to point at it. Naming the measure is that pointer.

★ IT IS A DEREFERENCE, NOT A SIXTH CLASSIFIER ★ — every class word in this file comes from
`installment_category.CATEGORY_KEYS` / `CATEGORY_LABELS`, and the classification itself is
`resolve_chain_category`. `harness_goal_measure.py` §F fails the build if a product, department or
category literal appears here, or if the dereference stops happening.

WHY A CHAIN AND NOT A LINE. One tablet activation carries a tablet device line, a "Min $50 tablet
plan" line and a SIM line — three rows of one sale. Counting lines would report three tablets.
`resolve_chain_category`'s priority ladder (home internet 10s < tablet 20s < phone 30s < sim 40s)
exists for precisely this, so the measure groups by `trans_id` and asks once per sale.

WHY THE PAY SWITCH DOES NOT GATE A MEASURE. `line_class.device_of` asks the same classifier but
returns None unless the org switched on `activation_details_rules.devices.enabled`. That switch
exists so that turning the device dimension on cannot silently MOVE WHAT ANYONE IS PAID — a money
posture. A goal is display-only: it pays nobody and books nothing. Gating a goal on a pay switch
would mean an admin declares a Tablets goal, sees zero, and is told nothing. Two gates over one
classifier for two different questions; `harness_goal_measure.py` §G pins that both still
dereference it.

ONE AUTHORITY PER GOAL TYPE, NEVER A SUM. This is §ACCOUNT-03's defect at the goal grain: the GP
report added MEASURED payroll on top of the sheet's APPROVED salary rows and counted $86,369.22 of
LuxeLink October twice. Where a goal type names a measure, the measure IS the figure and a typed
number is DROPPED, not added — see `merge_authorities`.

NULL IS THE REP'S DECLARATION, so nothing moves on apply. Every one of the fifteen categories live
today has no measure and keeps being answered exactly as before.

MONEY POSTURE: this measures, it never pays. A goal is a target to hit; `targets_engine` spreads it
and `daily_incentive` is the only thing that turns a declaration into money, and it does not read
this module.
"""
from app.modules.commcalc import installment_category as _icat

# ── Vocabulary. These constants ARE the measure vocabulary; nothing else may spell them. ──────────

#: Which registry answers a goal's achieved figure. A kind is added here AND in `_measured_counts`,
#: never by a caller inventing a prefix. Deliberately NOT `financing:` or `recon_class:` — those are
#: `declared_feed_recon`'s counterpart kinds (mig 1102), which COMPARE a rep's declaration against
#: the feed. A second home for that comparison is the duplicate defect; a tenant wanting it declares
#: a `feed_counterpart`, which is a different column answering a different question.
MEASURE_KINDS = ("device_class",)

#: What `authority_of` answers. Two words, so no caller may coin a third.
AUTHORITY_SALES_FEED = "sales_feed"
AUTHORITY_DECLARED = "declared"

#: The classes a goal may be measured by: the ONE classifier's own keys, minus `unknown`. `unknown`
#: means the classifier could not name the sale — a mapping a human fixes. A goal measured by it
#: would count every unclassifiable sale and could never be hit on purpose, so it is not offerable.
NOT_A_GOAL_CLASS = "unknown"


def measurable_classes() -> tuple:
    """Every device class a goal may be measured by, DEREFERENCED from the one classifier so a class
    it learns to name is offerable here with no change to this file."""
    return tuple(k for k in _icat.CATEGORY_KEYS if k != NOT_A_GOAL_CLASS)


def measure_options() -> list:
    """[{value, label, kind, ref}] — what an admin may pick on the Goal Types editor.

    PICK-DON'T-TYPE (RULE THREE). The label is the CLASSIFIER'S own
    (`installment_category.CATEGORY_LABELS`), so the editor and the engine cannot name one class two
    ways, and a tenant whose own rules name a class differently still reads the platform's word for
    the kind of thing it is."""
    return [{"value": f"device_class:{k}", "kind": "device_class", "ref": k,
             "label": f"{_icat.CATEGORY_LABELS.get(k, k)} — counted from your sales feed"}
            for k in measurable_classes()]


def _s(v) -> str:
    return str(v if v is not None else "").strip()


def parse_measure(value):
    """`'device_class:tablet'` → `{'kind': 'device_class', 'ref': 'tablet'}`, else None.

    None is the ORDINARY case, not an error: a mailbox rental or a printing dollar has nothing in a
    sales feed that answers it, and such a category is answered by the rep exactly as before. An
    unknown kind, an unknown class and a blank ref are all refused for the reason
    `parse_counterpart` gives — a prefix this module does not serve would otherwise measure against
    nothing and read as "the store sold none", which is a plausible-looking answer and therefore the
    worst one."""
    raw = _s(value)
    if ":" not in raw:
        return None
    kind, _, ref = raw.partition(":")
    kind, ref = _s(kind).lower(), _s(ref).lower()
    if kind not in MEASURE_KINDS or not ref:
        return None
    if kind == "device_class" and ref not in measurable_classes():
        return None
    return {"kind": kind, "ref": ref}


def measure_key(parsed) -> str:
    """The canonical string a measure stores — the same spelling the category carries, so the picker
    and the resolver cannot drift."""
    return "" if not parsed else f"{parsed['kind']}:{parsed['ref']}"


def measure_of(metric):
    """This catalog entry's measure, or None. THE one reader of the column."""
    return parse_measure((metric or {}).get("goal_measure"))


def authority_of(metric) -> str:
    """WHICH FACT ANSWERS THIS GOAL'S ACHIEVED FIGURE — the one answer, asked by the target axis,
    by the achievement merge and by the editor. A second copy of this `if` is how a goal would come
    to be measured on one screen and typed on another."""
    return AUTHORITY_SALES_FEED if measure_of(metric) else AUTHORITY_DECLARED


def feed_keys(catalog) -> list:
    """The declared goal types this tenant MEASURES from its feed, in catalog order. A caller that
    filters the catalog itself has reproduced the rule."""
    return [m["key"] for m in (catalog or []) if measure_of(m)]


def declared_keys(catalog) -> list:
    """The declared goal types a REP still types in. The complement, from the same one answer."""
    return [m["key"] for m in (catalog or []) if not measure_of(m)]


def measures_by_key(catalog) -> dict:
    """{metric_key: parsed measure} for the measured ones alone."""
    return {m["key"]: measure_of(m) for m in (catalog or []) if measure_of(m)}


# ── THE MEASURE ──────────────────────────────────────────────────────────────────────────────────

def _is_voided(row) -> bool:
    v = row.get("voided")
    if isinstance(v, str):
        return v.strip().lower() in ("true", "t", "yes", "y", "1", "voided", "void")
    return bool(v)


def _day(row) -> str:
    """The sale's day as a 'YYYY-MM-DD' string — the key `merge_declared_actuals` reconciles against
    the actuals' own `date` objects. Ten characters, never re-parsed here."""
    return _s(row.get("trans_date"))[:10]


def feed_measured_by_store_day(sale_rows, catalog, *, rules, catalog_cat_of=None,
                               is_accessory=None, resolve_store=None, resolve_chain=None) -> dict:
    """{STORE_CODE: {'YYYY-MM-DD': {metric_key: count}}} for every goal type that NAMES a measure.

    PURE. `catalog` and `rules` are both REQUIRED and there is no house list behind either — the
    2026-10-30 directive's one banned default. A caller that has not asked the org cannot answer:
    a tenant that declared no measured goal gets `{}`, and a tenant whose classifier rules were not
    loaded identifies nothing rather than falling back to another tenant's shape. `{}` here means
    "nothing declared", which is why `authority_of` exists for a surface to tell that apart from a
    measured zero.

    `resolve_store` is INJECTED, never folded here: the feed spells a store "3 Palisade Ave Yonkers"
    and a goal is keyed on "B-3PL". `router._store_code_resolver` is the platform's one answer to
    that, and a second folding is how a store silently reads zero (the `_compute_feed_actuals_py`
    comment of 2026-07 says so in its own words). Omitted, the raw spelling is used upper-cased,
    which is right only for a test.

    `resolve_chain` is injected only so the proof harness can prove the dereference happens; the
    default is the one device classifier itself.

    A VOIDED LINE IS NOT A SALE, and a whole chain is dropped when every line of it is voided —
    never a partial chain, because a void on the SIM line of a real tablet sale would otherwise
    unsell the tablet.
    """
    wanted = measures_by_key(catalog)
    if not wanted:
        return {}
    if resolve_chain is None:
        resolve_chain = _icat.resolve_chain_category
    _store = resolve_store if resolve_store is not None else (lambda s: _s(s).upper())

    # Group by transaction, because the classifier resolves a SALE and not a line.
    chains: dict = {}
    order: list = []
    for r in (sale_rows or []):
        if _is_voided(r):
            continue
        day = _day(r)
        if not day:
            continue
        tid = _s(r.get("trans_id"))
        # A row with no transaction id is its own chain: it is a sale we cannot group, and folding
        # every such row into one bucket would resolve them as a single activation.
        k = (_s(r.get("store")), day, tid or f"\x00{len(order)}")
        if k not in chains:
            chains[k] = []
            order.append(k)
        chains[k].append(r)

    out: dict = {}
    for k in order:
        store_raw, day, _tid = k
        cat_key, _ev = resolve_chain(chains[k], rules or (), catalog_cat_of, is_accessory)
        cat_key = _s(cat_key).lower()
        code = _s(_store(store_raw))
        if not code:
            continue
        for metric_key, m in wanted.items():
            if m["kind"] == "device_class" and m["ref"] == cat_key:
                out.setdefault(code, {}).setdefault(day, {})
                out[code][day][metric_key] = out[code][day].get(metric_key, 0.0) + 1.0
    # A MEASURED GOAL IS ZERO ON A DAY IT SOLD NONE, and that zero has to be WRITTEN, because
    # `merge_authorities` drops the rep's typed figure only where a figure replaces it.
    return out


def merge_authorities(declared_by_day, feed_by_day, catalog) -> dict:
    """ONE FIGURE PER GOAL TYPE PER DAY, from ONE authority — never the sum of two.

    §ACCOUNT-03 at the goal grain. Where a goal type names a measure the FEED answers and the rep's
    typed number is dropped; where it names none the rep answers exactly as before. The two are
    never added, because a tenant that both measures tablets and leaves the old typed box on the
    form would otherwise show double and look like a store beating its goal.

    A measured goal with no sale on a day becomes an explicit 0.0 rather than being left to the
    typed number, which is the whole point: `{}` from the feed means "no sale", not "no opinion".

    Non-destructive; the inputs are not mutated, so a caller may still read the raw declarations.
    """
    measured = set(feed_keys(catalog))
    out: dict = {}
    for day, vals in (declared_by_day or {}).items():
        out[str(day)] = {k: v for k, v in (vals or {}).items() if k not in measured}
    for day, vals in (feed_by_day or {}).items():
        out.setdefault(str(day), {}).update({k: v for k, v in (vals or {}).items()})
    # Every measured key is answered on every day either side mentions: a measured zero.
    if measured:
        for day in list(out.keys()):
            for k in measured:
                out[day].setdefault(k, 0.0)
    return out


def merge_authorities_by_store(declared_by_store, feed_by_store, catalog) -> dict:
    """`merge_authorities` over the per-store map the targets endpoints already loop. ONE
    construction site, so the four target surfaces cannot disagree about a goal's achievement."""
    out: dict = {}
    for code in set(list((declared_by_store or {}).keys()) + list((feed_by_store or {}).keys())):
        out[code] = merge_authorities((declared_by_store or {}).get(code) or {},
                                      (feed_by_store or {}).get(code) or {}, catalog)
    return out
