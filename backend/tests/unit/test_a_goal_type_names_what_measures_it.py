"""A GOAL TYPE NAMES WHAT MEASURES IT — and a goal nobody types in is still measured.

OWNER ASK (Sanjot, 2026-12-03, verbatim): *"im not able to add a target for tablets as a goal in
vzone , im sure that is not avaivle in other tenansta also , need to let the user decide what goals
are tehre rather than have them hard coded"*.

MEASURED BEFORE THIS CHANGE (live, 2026-12-03). `targets_engine.target_axis([])` — Vzone's axis,
because Vzone has ZERO `closing_count_field_def` rows — returns exactly four categories:
activations, upgrades, byod, accessories. Those are Cellfonz's wireless words, held as physical
columns on `commcalc.targets` since mig 006. Tablets is unreachable in EVERY tenant, not just Vzone:
the house org has 4 declared categories, Luxelink 4, NY Logistics 7, and none of the fifteen is a
tablet.

THE CLASS. "What answers this goal's ACHIEVED figure" had exactly TWO answers, both written in code:
`targets_engine.source_of` returned the sales feed for a built-in wireless word and a rep's hand
DECLARATION for everything else. So a tenant could declare a goal type, but only one a rep types in
at closing every day — and the platform already knows, from its own one device classifier, which
sale lines are tablets. A goal type could not point at that.

THE FIX UNDER TEST. A declared goal type names its MEASURE (`closing_count_field_def.goal_measure`,
mig 1144). `commcalc/goal_measure.py` is the one home for that vocabulary, and it DEREFERENCES
`installment_category` — the one device classifier since 2026-09-28 — rather than carrying a second
one. NULL stays the rep's declaration, so no tenant's figure moves until someone declares a measure.
"""
import pytest

from app.modules.closing import metric_catalog as MC
from app.modules.commcalc import goal_measure as GM
from app.modules.commcalc import installment_category as ICAT
from app.modules.commcalc import targets_engine as TE

HOUSE = "00000000-0000-0000-0000-000000000001"

# ── The four tenants' real shapes, as read from production on 2026-12-03 ──────────────────────────
# Vzone declares NOTHING, which is the whole report. NY Logistics declares seven rep-typed
# categories and must stay rep-typed byte-for-byte.
VZONE_DEFS: list[dict] = []
NYL_DEFS = [
    {"field_key": "new_line_count", "label": "Drop Off", "value_kind": "count", "sort_order": 20},
    {"field_key": "printing", "label": "Printing", "value_kind": "amount", "sort_order": 50},
]


def _tablet_goal(**over):
    """A tenant declaring 'Tablets', measured from its own sales feed. A CONFIG ROW — RULE TWO."""
    d = {"field_key": "tablets", "label": "Tablets", "value_kind": "count",
         "goal_measure": "device_class:tablet", "sort_order": 40}
    d.update(over)
    return d


# One tablet activation as the feed really carries it: three lines, one transaction. The device, its
# plan and its SIM. `resolve_chain_category`'s priority ladder exists for exactly this.
TABLET_CHAIN = [
    {"trans_id": "T1", "trans_date": "2026-12-01", "store": "V-1", "salesperson": "AMIR",
     "department": "BrandedHandset", "category": "KittedBranded",
     "product_desc": "Samsung Galaxy Tab A11+ 5G", "serial_1": "356938035643809"},
    {"trans_id": "T1", "trans_date": "2026-12-01", "store": "V-1", "salesperson": "AMIR",
     "department": "RatePlan", "category": "", "product_desc": "Min $50 tablet plan"},
    {"trans_id": "T1", "trans_date": "2026-12-01", "store": "V-1", "salesperson": "AMIR",
     "department": "SimMarketplace", "category": "", "product_desc": "SIM Kit",
     "serial_1": "8901260882909876543"},
]
PHONE_CHAIN = [
    {"trans_id": "P1", "trans_date": "2026-12-01", "store": "V-1", "salesperson": "AMIR",
     "department": "BrandedHandset", "category": "KittedBranded",
     "product_desc": "Apple iPhone 16 128GB", "serial_1": "356938035643810"},
]


def _rules():
    """The one classifier's rules for a tenant that has configured nothing: the built-in tail."""
    return ICAT.effective_rules([])


# ── §A  The vocabulary is the ONE classifier's, never a second list ───────────────────────────────

def test_measure_options_are_the_one_classifiers_categories():
    opts = GM.measure_options()
    refs = [o["ref"] for o in opts]
    # Every device class the one classifier can name is offerable, and nothing else is invented.
    assert refs == [k for k in ICAT.CATEGORY_KEYS if k != "unknown"], refs
    assert all(o["value"] == f"device_class:{o['ref']}" for o in opts)
    # The label the admin reads is the classifier's own, so two screens cannot name one class twice.
    by_ref = {o["ref"]: o for o in opts}
    assert ICAT.CATEGORY_LABELS["tablet"] in by_ref["tablet"]["label"]


def test_unknown_is_never_offerable_as_a_goal():
    """`unknown` means the classifier could not name the line. A goal measured by it would count
    every unclassifiable sale, which is a mapping a human fixes — not a target anyone can hit."""
    assert GM.parse_measure("device_class:unknown") is None
    assert "device_class:unknown" not in [o["value"] for o in GM.measure_options()]


@pytest.mark.parametrize("raw", ["", None, "tablet", "device_class:", "device_class:   ",
                                 "nonsense:tablet", "financing:edge", ":tablet"])
def test_a_measure_that_is_not_served_is_refused_not_guessed(raw):
    """A prefix this module does not serve must be None, never a measure that silently counts zero —
    the `parse_counterpart` doctrine. `financing:` is deliberately refused: financed-sale recon has
    its own home (`declared_feed_recon`, mig 1102) and a second one would drift."""
    assert GM.parse_measure(raw) is None


# ── §B  ONE authority per goal type — never a declaration ON TOP of a measure ─────────────────────

def test_authority_is_the_feed_when_a_measure_is_named_and_the_rep_otherwise():
    cat = MC.build([_tablet_goal(), NYL_DEFS[0]])
    by_key = {m["key"]: m for m in cat}
    assert GM.authority_of(by_key["tablets"]) == GM.AUTHORITY_SALES_FEED
    assert GM.authority_of(by_key["new_line_count"]) == GM.AUTHORITY_DECLARED


def test_a_feed_measured_goal_ignores_a_hand_declaration_rather_than_adding_it():
    """§ACCOUNT-03's class, at the goal grain: measured labour was added ON TOP of the approved
    salary rows and LuxeLink's October payroll counted twice. Two authorities for one figure must
    never be summed — the named measure wins and the typed number is dropped."""
    cat = MC.build([_tablet_goal(), NYL_DEFS[0]])
    merged = GM.merge_authorities(
        {"2026-12-01": {"tablets": 9.0, "new_line_count": 4.0}},   # what reps typed
        {"2026-12-01": {"tablets": 1.0}},                          # what the feed measured
        cat)
    assert merged == {"2026-12-01": {"tablets": 1.0, "new_line_count": 4.0}}


def test_a_feed_measured_goal_with_no_sale_that_day_is_a_measured_zero_not_the_typed_number():
    cat = MC.build([_tablet_goal()])
    merged = GM.merge_authorities({"2026-12-01": {"tablets": 9.0}}, {}, cat)
    assert merged["2026-12-01"]["tablets"] == 0.0


def test_nothing_declared_means_nothing_measured():
    """Vzone's shape before anyone declares a goal. The 2026-10-30 directive: a tenant that declared
    nothing identifies nothing, and never falls back to another tenant's words."""
    assert GM.feed_measured_by_store_day(TABLET_CHAIN, MC.build(VZONE_DEFS), rules=_rules()) == {}


# ── §C  The measure counts TRANSACTIONS, because that is what the classifier resolves ────────────

def test_one_tablet_sale_counts_once_not_once_per_line():
    """A tablet sale carries a tablet line, a 'tablet plan' line AND a SIM line. Counting lines
    would report three tablets for one sale; the one classifier resolves a CHAIN for this reason."""
    out = GM.feed_measured_by_store_day(TABLET_CHAIN, MC.build([_tablet_goal()]), rules=_rules(),
                                        resolve_store=lambda s: str(s or "").upper())
    assert out == {"V-1": {"2026-12-01": {"tablets": 1.0}}}


def test_a_phone_sale_is_not_a_tablet():
    out = GM.feed_measured_by_store_day(TABLET_CHAIN + PHONE_CHAIN, MC.build([_tablet_goal()]),
                                        rules=_rules(), resolve_store=lambda s: str(s or "").upper())
    assert out["V-1"]["2026-12-01"]["tablets"] == 1.0


def test_a_voided_sale_is_not_a_sale():
    voided = [dict(r, trans_id="T9", voided=True) for r in TABLET_CHAIN]
    out = GM.feed_measured_by_store_day(TABLET_CHAIN + voided, MC.build([_tablet_goal()]),
                                        rules=_rules(), resolve_store=lambda s: str(s or "").upper())
    assert out["V-1"]["2026-12-01"]["tablets"] == 1.0


def test_the_store_spelling_is_resolved_by_the_injected_resolver_never_folded_here():
    """The feed spells a store '3 Palisade Ave Yonkers' and a goal is keyed on 'B-3PL'. The platform
    already has one resolver; a second folding here is how a store silently reads zero."""
    rows = [dict(r, store="3 palisade ave yonkers") for r in TABLET_CHAIN]
    out = GM.feed_measured_by_store_day(rows, MC.build([_tablet_goal()]), rules=_rules(),
                                        resolve_store=lambda s: "B-3PL")
    assert out == {"B-3PL": {"2026-12-01": {"tablets": 1.0}}}


# ── §D  The axis — the owner's actual report ──────────────────────────────────────────────────────

def test_vzone_can_now_put_tablets_on_its_axis_and_it_is_feed_sourced():
    axis = TE.target_axis(MC.build([_tablet_goal()]))
    tab = [a for a in axis if a["key"] == "tablets"]
    assert tab, [a["key"] for a in axis]            # THE regression: it was not there at all
    assert tab[0]["label"] == "Tablets"
    assert tab[0]["store"] == "line"                 # a declared target, in commcalc.target_line
    # And it is measured, not typed: the screen must not ask a rep for it.
    assert tab[0]["source"] == TE.SOURCE_SALES_FEED


def test_a_rep_typed_goal_is_still_declared_sourced():
    axis = TE.target_axis(MC.build(NYL_DEFS))
    by_key = {a["key"]: a for a in axis}
    assert by_key["printing"]["source"] == TE.SOURCE_DECLARED


def test_the_four_builtins_are_byte_for_byte_unmoved():
    """No tenant's existing number may move. The axis for a tenant that declares nothing is exactly
    what it was before mig 1144."""
    assert TE.target_axis([]) == [
        {"key": "activations", "label": "Activations", "unit": "count",
         "store": "column", "source": "sales_feed"},
        {"key": "upgrades", "label": "Upgrades", "unit": "count",
         "store": "column", "source": "sales_feed"},
        {"key": "byod", "label": "BYOD", "unit": "count",
         "store": "derived", "source": "sales_feed"},
        {"key": "accessories", "label": "Accessories", "unit": "dollars",
         "store": "column", "source": "sales_feed"},
    ]


# ── §E  EVERY TENANT, and one tenant's words never reach another's read (2026-10-30) ─────────────

def test_each_tenants_shape_produces_its_own_answer():
    """Four tenants, four shapes, measured from each one's OWN declarations."""
    shapes = {
        "vzone": VZONE_DEFS,
        "nyl": NYL_DEFS,
        "vzone_with_tablets": [_tablet_goal()],
        "house": [{"field_key": "fin_acima", "label": "ACIMA lease-to-own", "value_kind": "both"}],
    }
    got = {t: sorted(GM.feed_keys(MC.build(defs))) for t, defs in shapes.items()}
    assert got == {"vzone": [], "nyl": [], "vzone_with_tablets": ["tablets"], "house": []}


def test_one_tenants_declaration_never_leaks_into_anothers_read():
    """The catalog is a REQUIRED argument. A caller holding Vzone's rows cannot be handed NY
    Logistics' categories, and the feed measure answers over the catalog it was given alone."""
    nyl_cat = MC.build(NYL_DEFS)
    out = GM.feed_measured_by_store_day(TABLET_CHAIN, nyl_cat, rules=_rules(),
                                        resolve_store=lambda s: str(s or "").upper())
    assert out == {}      # NY Logistics declares no tablet goal, so its read finds none


def test_the_catalog_is_required_and_has_no_house_list_behind_it():
    with pytest.raises(TypeError):
        GM.feed_measured_by_store_day(TABLET_CHAIN)      # type: ignore[call-arg]
    with pytest.raises(TypeError):
        GM.feed_measured_by_store_day(TABLET_CHAIN, MC.build([_tablet_goal()]))  # type: ignore
