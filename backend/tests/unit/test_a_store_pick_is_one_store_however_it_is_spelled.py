"""A store PICK names one store, however the picker spells it (index §COMMCALC-138, §CORE-87).

The server half of the §CORE-87 class. `/core/filter-options` offers ONE spelling per physical store —
the roster's postal address — and a report's rows are keyed on canonical store identity, which is
whatever that org's own mapping and aliases say. Comparing the two letter-for-letter answers nothing,
and an empty report under a store's own name reads as "this store earned nothing".

Two facts are proven here, both PURE:
  • `pick_keys` / `picks_bound` — a pick resolved into the key space the rows live in, and whether it
    bound a store this org can name at all.
  • `parse_picks` — the wire format is a COMMA-SEPARATED list and a postal address contains commas.
    The live house roster spells one store "1 S 60th St, Philadelphia, PA 19139"; split on commas it
    becomes three fragments and none of them is a store.
"""
import pytest

from app.modules.account import store_identity as SI

pytestmark = pytest.mark.unit

ROSTER = "1 S 60th St, Philadelphia, PA 19139"
CANON = "1 S 60th street"
CODE = "B-60TH"
OTHER = "103 Fulton Ave"

#: One org's declared vocabulary. Every spelling it knows resolves onto one canonical key.
RESOLVE = {ROSTER: CANON, CANON: CANON, CODE: CANON, OTHER: OTHER}.get
INDEX = {CANON: {"store": CANON, "store_code": CODE, "market": "PA"},
         OTHER: {"store": OTHER, "store_code": "B-103", "market": "LI"}}
CODES = [e["store_code"] for e in INDEX.values()]


def _resolve(s):
    return RESOLVE(str(s).strip(), s)


def test_the_only_spelling_the_picker_offers_resolves_to_the_row_key():
    assert SI.pick_keys(_resolve, [ROSTER]) == [CANON]


def test_a_carrier_code_names_the_same_store():
    assert SI.pick_keys(_resolve, [CODE]) == [CANON]


def test_picks_are_deduped_and_keep_their_order_and_blanks_are_dropped():
    assert SI.pick_keys(_resolve, [ROSTER, "", CODE, OTHER, None]) == [CANON, OTHER]


def test_a_spelling_nothing_can_place_survives_verbatim():
    """`store_key`'s own posture: an unplaceable value groups with itself and is never merged with
    another store, so nothing a report can show becomes unselectable."""
    assert SI.pick_keys(_resolve, ["9999 Nowhere"]) == ["9999 Nowhere"]


def test_no_resolver_means_the_picks_themselves():
    assert SI.pick_keys(None, [ROSTER]) == [ROSTER]


def test_what_a_pick_bound_is_reported_rather_than_assumed():
    ev = SI.picks_bound(_resolve, [ROSTER, "9999 Nowhere"], index=INDEX, codes=CODES)
    assert ev["bound"] == [CANON]
    assert ev["unbound"] == ["9999 Nowhere"]


def test_an_org_that_declares_nothing_binds_nothing():
    """Nothing declared means nothing identified — never another tenant's vocabulary."""
    ev = SI.picks_bound(_resolve, [ROSTER], index={}, codes=[])
    assert ev["bound"] == []
    assert ev["unbound"] == [CANON]


# ── the parse rule ───────────────────────────────────────────────────────────────────────────────
def test_an_address_with_commas_is_one_pick_and_not_three():
    """THE REGRESSION. Split on commas this pick is ['1 S 60th St', 'Philadelphia', 'PA 19139'],
    and a report that answered anything for it answered on whichever fragment happened to resolve."""
    ev = SI.parse_picks(_resolve, ROSTER, index=INDEX, codes=CODES)
    assert ev["basis"] == "whole_value"
    assert ev["keys"] == [CANON]
    assert ev["bound"] == [CANON]


def test_a_comma_list_of_stores_is_still_a_list():
    ev = SI.parse_picks(_resolve, f"{CANON},{OTHER}", index=INDEX, codes=CODES)
    assert ev["basis"] == "comma_separated"
    assert sorted(ev["keys"]) == sorted([CANON, OTHER])


def test_the_list_reading_cannot_widen_a_selection():
    """A reading only ever yields stores this org declared, so the loser of the two readings can
    never have bound more — a pick that names ONE comma-ful store is never also read as its own
    fragments, because those fragments are no store at all."""
    ev = SI.parse_picks(_resolve, ROSTER, index=INDEX, codes=CODES)
    assert "Philadelphia" not in ev["keys"]


# ── §COMMCALC-138b: the whole-value reading could NARROW a pick, which is the same wrong ─────────
#: A resolver that places a string by its LEADING STREET NUMBER as well as by its exact spelling —
#: what `build_store_resolver` really does, and what the exact-match double above cannot show.
def _lead_num_resolve(s):
    t = str(s).strip()
    if t in RESOLVE_MAP:
        return RESOLVE_MAP[t]
    lead = t.split(" ")[0].strip()
    for spelling, key in RESOLVE_MAP.items():
        if spelling.split(" ")[0].strip() == lead:
            return key
    return t


RESOLVE_MAP = {ROSTER: CANON, CANON: CANON, CODE: CANON, OTHER: OTHER}


def test_two_stores_ticked_at_once_are_two_stores_not_the_first_one():
    """THE SECOND REGRESSION, found by the carrier-vs-pay endpoint test 2026-12-20. A real resolver
    places a string by its leading street number too, so the WHOLE of "1 S 60th street,103 Fulton
    Ave" bound the 60th St store on that leading "1" — and the second store was dropped in silence.
    A reader who ticked two stores saw one store's money under both their names."""
    ev = SI.parse_picks(_lead_num_resolve, f"{CANON},{OTHER}", index=INDEX, codes=CODES)
    assert sorted(ev["bound"]) == sorted([CANON, OTHER])
    assert ev["basis"] == "comma_separated"


def test_a_single_comma_ful_address_still_binds_as_one_store():
    """The rule that fixes the narrowing must not undo the one it replaced: this pick's fragments
    are "Philadelphia" and "PA 19139", which are no stores, so the whole value still wins."""
    ev = SI.parse_picks(_lead_num_resolve, ROSTER, index=INDEX, codes=CODES)
    assert ev["bound"] == [CANON]
    assert ev["basis"] == "whole_value"


def test_the_reading_that_names_more_of_the_orgs_own_stores_wins():
    """Stated as the rule itself, so it cannot be re-derived as "whole value first" again."""
    both = f"{ROSTER},{OTHER}"
    ev = SI.parse_picks(_lead_num_resolve, both, index=INDEX, codes=CODES)
    assert sorted(ev["bound"]) == sorted([CANON, OTHER]), \
        "a comma-ful address beside a second store must still name both stores"


def test_neither_reading_binding_anything_reports_the_fragments_it_tried():
    ev = SI.parse_picks(_lead_num_resolve, "9999 Nowhere,8888 Elsewhere", index=INDEX, codes=CODES)
    assert ev["bound"] == []
    assert sorted(ev["unbound"]) == ["8888 Elsewhere", "9999 Nowhere"]


def test_an_empty_filter_is_not_a_filter():
    ev = SI.parse_picks(_resolve, "", index=INDEX, codes=CODES)
    assert ev == {"keys": [], "bound": [], "unbound": [], "basis": "no_pick"}


def test_a_pick_that_binds_nothing_is_still_a_filter():
    """Present and unbound EMPTIES the report; it never widens to the company (§CORE-87's
    bound-is-not-a-filter rule)."""
    ev = SI.parse_picks(_resolve, "9999 Nowhere", index=INDEX, codes=CODES)
    assert ev["keys"] == ["9999 Nowhere"]
    assert ev["bound"] == []
