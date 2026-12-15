"""Unit: "what postal address does this store have" is one question with one answer.

Owner report 2026-12-14 — *"why is only 1 store shwoing google reviews 1115 and not anytother in
cellfonz rus"*. The Google Places lookup read the roster column alone, and 27 of the house org's 29
roster rows are blank while the org has always DECLARED each of those addresses in the store
mapping. Index §STOREOPS-20; the full narrative and the cross-tenant pass live in
`harness_store_postal_address.py`, which runs in CI beside this file.

These are the pure-logic assertions: the precedence, the refusals, and that an absent answer is a
named state rather than a blank.
"""
import pytest

from app.modules.account import store_identity as sid
from app.modules.account import store_postal_address as spa

#: The org's declarations, as `commcalc.store_mapping` holds them (live shape, 2026-12-14).
MAPPING = [
    {"store_code": "B-1115", "store_address": "1115 Liberty Ave"},
    {"store_code": "B-103", "store_address": "103 Fulton Ave"},
    {"store_code": "B-509", "store_address": "509 Nostrand Ave"},
]


@pytest.fixture
def index():
    return sid.build_code_index(MAPPING)


def test_the_roster_address_wins_when_the_store_has_one(index):
    got = spa.postal_address({"store_code": "B-1115", "address": "1115 Liberty Ave"}, index)
    assert got["address"] == "1115 Liberty Ave"
    assert got["source"] == "roster"


@pytest.mark.parametrize("blank", [None, "", "   "])
def test_a_blank_roster_address_falls_to_the_orgs_own_declaration(index, blank):
    got = spa.postal_address({"store_code": "B-103", "address": blank}, index)
    assert got["address"] == "103 Fulton Ave", "the declared address is the answer, not nothing"
    assert got["source"] == "declared", "and the surface is told which home answered"


def test_nothing_declared_is_a_named_state_and_never_another_stores_address(index):
    got = spa.postal_address({"store_code": "B-NOTHING", "address": None}, index)
    assert got["address"] is None
    assert got["source"] is None
    assert got["reason"], "an unanswerable store must carry a sentence an operator can act on"


def test_a_box_holding_the_store_code_is_not_a_location():
    idx = sid.build_code_index([{"store_code": "B-1800", "store_address": "B-1800"}])
    got = spa.postal_address({"store_code": "B-1800", "address": None}, idx)
    assert got["address"] is None, "'B-1800' is a code, not a door — never sent to a geocoder"
    assert got["reason"]


def test_an_address_the_code_was_named_after_is_kept():
    """The §64 distinction: `1800GreatNeckRd` is a code derived FROM a real street address."""
    got = spa.postal_address({"store_code": "1800GreatNeckRd", "address": "1800 Great Neck Rd"},
                             sid.build_code_index([]))
    assert got["address"] == "1800 Great Neck Rd"


def test_the_code_fold_comes_with_the_declaration(index):
    """A feed's capitals find the declaration — the §ACCOUNT-01 fold, dereferenced not re-derived."""
    assert spa.postal_address({"store_code": "b-509"}, index)["address"] == "509 Nostrand Ave"


def test_an_ambiguous_fold_answers_nothing_rather_than_a_winner():
    amb = sid.build_code_index([{"store_code": "Grand", "store_address": "3966 W Grand Ave"},
                                {"store_code": "GRAND", "store_address": "99 Other Ave"}])
    assert spa.postal_address({"store_code": "grand"}, amb)["address"] is None
    assert spa.postal_address({"store_code": "Grand"}, amb)["address"] == "3966 W Grand Ave"


def test_a_missing_row_or_index_is_nothing_declared_not_a_crash(index):
    assert spa.postal_address(None, index)["address"] is None
    assert spa.postal_address({}, None)["address"] is None
    assert spa.postal_address({"store_code": "B-103"}, None)["source"] is None


def test_attach_addresses_answers_a_whole_roster_without_mutating_it(index):
    roster = [{"store_code": "B-103", "address": None},
              {"store_code": "B-1115", "address": "1115 Liberty Ave"},
              {"store_code": "B-NOTHING", "address": None}]
    out = spa.attach_addresses(roster, index)
    assert [r["address"] for r in out] == ["103 Fulton Ave", "1115 Liberty Ave", None]
    assert [r["address_source"] for r in out] == ["declared", "roster", None]
    assert out[2]["address_reason"]
    assert roster[0]["address"] is None, "the caller's roster rows are copied, never rewritten"


def test_one_tenants_declaration_never_answers_another_tenants_store():
    """Owner directive 2026-10-30 — every tenant, each against its own declarations."""
    a = sid.build_code_index([{"store_code": "B-103", "store_address": "103 Fulton Ave"}])
    b = sid.build_code_index([{"store_code": "Graham", "store_address": "64 Graham Ave Brooklyn"}])
    assert spa.postal_address({"store_code": "Graham"}, a)["address"] is None
    assert spa.postal_address({"store_code": "B-103"}, b)["address"] is None
    assert spa.postal_address({"store_code": "Graham"}, b)["address"] == "64 Graham Ave Brooklyn"
