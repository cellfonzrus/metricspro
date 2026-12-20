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
    """It is only reached when the whole value binds nothing, so a pick that DID name a store is
    never also read as its own fragments."""
    ev = SI.parse_picks(_resolve, ROSTER, index=INDEX, codes=CODES)
    assert "Philadelphia" not in ev["keys"]


def test_an_empty_filter_is_not_a_filter():
    ev = SI.parse_picks(_resolve, "", index=INDEX, codes=CODES)
    assert ev == {"keys": [], "bound": [], "unbound": [], "basis": "no_pick"}


def test_a_pick_that_binds_nothing_is_still_a_filter():
    """Present and unbound EMPTIES the report; it never widens to the company (§CORE-87's
    bound-is-not-a-filter rule)."""
    ev = SI.parse_picks(_resolve, "9999 Nowhere", index=INDEX, codes=CODES)
    assert ev["keys"] == ["9999 Nowhere"]
    assert ev["bound"] == []
