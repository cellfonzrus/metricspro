"""§CORE-33.9 — the derivation that turned 13 store managers into reps inside one harness.

`core.scope.people_visibility` FAILS NARROW for a role whose row declares `scope = 'store'` and no
`people_visibility`: the ambiguous case is treated as an individual contributor, because being shown
too little of a schedule is a support ticket and being shown everybody's is a leak. That is correct,
and it is also why a role snapshot taken BEFORE migration 1058 (which added the declaration) makes
every store manager read as a rep. These tests pin both halves so neither can be "tidied".
"""
import pytest

from app.core import scope as CSCOPE


@pytest.mark.parametrize("perms,expected", [
    # ── the trap: nothing declared, scope 'store' → narrow, i.e. an individual contributor
    ({"scope": "store"}, CSCOPE.PEOPLE_SELF),
    # ── and an unknown scope word is narrow for the same reason
    ({"scope": "whatever"}, CSCOPE.PEOPLE_SELF),
    ({}, CSCOPE.PEOPLE_SELF),
    # ── the declaration migration 1058 added is what lifts a store manager out of it
    ({"scope": "store", "people_visibility": "span"}, CSCOPE.PEOPLE_SPAN),
    # ── the other scopes derive without needing a declaration
    ({"scope": "all"}, CSCOPE.PEOPLE_ALL),
    ({"scope": "company"}, CSCOPE.PEOPLE_ALL),
    ({"scope": "market"}, CSCOPE.PEOPLE_SPAN),
    ({"scope": "region"}, CSCOPE.PEOPLE_SPAN),
    ({"scope": "self"}, CSCOPE.PEOPLE_SELF),
    # ── an explicit declaration always wins over the scope it sits beside
    ({"scope": "all", "people_visibility": "self"}, CSCOPE.PEOPLE_SELF),
])
def test_people_visibility_derivation(perms, expected):
    assert CSCOPE.people_visibility(perms) == expected


def test_the_declaration_is_what_separates_a_store_manager_from_a_rep():
    """The exact pair that made the harness read 72/2: same scope, different declaration."""
    undeclared = CSCOPE.people_visibility({"scope": "store"})
    declared = CSCOPE.people_visibility({"scope": "store", "people_visibility": "span"})
    assert undeclared == CSCOPE.PEOPLE_SELF
    assert declared == CSCOPE.PEOPLE_SPAN
    assert undeclared != declared, "if these ever agree, a pre-1058 snapshot stops being detectable"


def test_the_derivation_never_raises_and_never_widens_on_junk():
    """Pure and total: anything unrecognisable must land on the NARROW answer, never PEOPLE_ALL."""
    for junk in (None, "not a dict", 7, [], {"scope": None}, {"scope": ""}, {"people_visibility": "?"}):
        assert CSCOPE.people_visibility(junk) == CSCOPE.PEOPLE_SELF
