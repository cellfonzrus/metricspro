"""Unit: a tenant's SLUG is an identity, so it is derived once, kept unique, and never guessed
when two rows answer to it (index §CORE-107).

OWNER DIRECTIVE 2026-12-22 renamed the house tenant `Cellfonz R Us` -> `Cellular Services`, because
the first name is to be reused by a NEW, separate multi-carrier company in January 2027. The rename
itself was one database row: nothing in this platform keys on a tenant's display name.

Its SLUG is a different matter, and that is the class this file locks.

**The slug is a key, in one place, and nothing kept it unique.** `commcalc/agency.lookup_sub_tenant`
resolves a tenant by exact slug — the anti-enumeration lookup that links one company as another's
sub-agency, and so the door to a cross-org roster pull once consent is accepted. It took
`next(... active ...)`, the FIRST active row, from a column with **no unique index** (measured on
production 2026-12-22: `storeops.tenants` carries `tenants_pkey` on `org_id` and nothing else), fed
by a derivation that never asked whether the slug was already somebody's. Two tenants answering to
one slug is therefore reachable, and it resolves to whichever row Postgres hands back first.

Three facts had no single home:
  · HOW a slug is derived from a name (inline in `_provision_tenant`, nowhere else).
  · WHETHER a slug is already taken (asked by nobody, on create OR on rename).
  · WHICH tenant a typed slug names (answered with `rows[0]` instead of a refusal).

The company names below are FIXTURE DATA about this platform's live tenants — the permitted kind
(CLAUDE.md) — never a vocabulary the code matches on.
"""
import pytest

from app.modules.core import tenant_identity as ti


# ══ the derivation has ONE home ═════════════════════════════════════════════════════════════════
@pytest.mark.parametrize("name,expected", [
    ("Cellular Services", "cellular-services"),
    ("Cellfonz R Us", "cellfonz-r-us"),
    ("NY LOGISTICS", "ny-logistics"),
    ("  spaced   out  ", "spaced-out"),
    ("Acme, Inc.", "acme-inc"),
    ("", ""),
    (None, ""),
])
def test_slug_from_name_is_the_one_derivation(name, expected):
    assert ti.slug_from_name(name) == expected


def test_a_derived_slug_is_bounded():
    """The column the app writes is capped at 60 characters; the derivation, not each caller, is
    where that is known."""
    assert len(ti.slug_from_name("x" * 400)) <= ti.SLUG_MAX_LEN


# ══ "is this slug already somebody's" is asked, and the answer names them ════════════════════════
HOUSE = "00000000-0000-0000-0000-000000000001"
OTHER = "854f6d7b-6590-4e4d-88ab-646f560d4f4c"

ROWS = [
    {"org_id": HOUSE, "name": "Cellular Services", "slug": "cellfonzrus", "is_active": True},
    {"org_id": OTHER, "name": "Luxelink Wireless LLC", "slug": "luxelink-wireless-llc", "is_active": True},
]


def test_a_free_slug_is_free():
    assert ti.slug_taken_by(ROWS, "cellfonz-r-us") == []


def test_a_taken_slug_names_who_holds_it():
    """January's new company must not be able to take the renamed tenant's slug by accident."""
    assert ti.slug_taken_by(ROWS, "cellfonzrus") == [HOUSE]


def test_case_and_padding_do_not_hide_a_collision():
    assert ti.slug_taken_by(ROWS, "  CellfonzRUs ") == [HOUSE]


def test_a_tenant_does_not_collide_with_itself_on_rename():
    """Saving the house tenant's own row again is not a collision — excluding itself is the whole
    reason this takes an org id."""
    assert ti.slug_taken_by(ROWS, "cellfonzrus", exclude_org=HOUSE) == []


def test_an_inactive_tenant_still_holds_its_slug():
    """Deactivating a company does not release its identity: the agency lookup skips inactive rows,
    so handing their slug to a live company is exactly how one row's history starts reading as
    another's."""
    rows = [{"org_id": HOUSE, "name": "Gone", "slug": "cellfonzrus", "is_active": False}]
    assert ti.slug_taken_by(rows, "cellfonzrus") == [HOUSE]


# ══ "which tenant is this slug" REFUSES rather than guesses ══════════════════════════════════════
def test_one_match_resolves():
    org, why = ti.resolve_slug(ROWS, "cellfonzrus")
    assert (org, why) == (HOUSE, "match")


def test_no_match_is_a_miss_not_an_error():
    assert ti.resolve_slug(ROWS, "nobody") == (None, "no_match")


def test_two_matches_refuse_instead_of_taking_the_first():
    """THE DEFECT, stated as a test. With two rows answering to one slug the old `rows[0]` returned
    a company at random; the answer to an ambiguous identity is no company."""
    ambiguous = ROWS + [{"org_id": OTHER, "name": "Cellfonz R Us", "slug": "cellfonzrus", "is_active": True}]
    assert ti.resolve_slug(ambiguous, "cellfonzrus") == (None, "ambiguous")


def test_an_inactive_row_is_not_resolved_but_still_blocks():
    """The two questions have deliberately different answers: an inactive tenant cannot be LINKED
    (`resolve_slug` misses) and cannot have its slug REUSED (`slug_taken_by` names it)."""
    rows = [{"org_id": HOUSE, "name": "Gone", "slug": "cellfonzrus", "is_active": False}]
    assert ti.resolve_slug(rows, "cellfonzrus") == (None, "no_match")
    assert ti.slug_taken_by(rows, "cellfonzrus") == [HOUSE]


def test_a_blank_slug_names_nobody():
    """A row with no slug must not be reachable by typing nothing."""
    rows = [{"org_id": HOUSE, "name": "Cellular Services", "slug": "", "is_active": True}]
    assert ti.resolve_slug(rows, "") == (None, "no_match")
    assert ti.resolve_slug(rows, "   ") == (None, "no_match")
    assert ti.slug_taken_by(rows, "") == []


# ══ a NAME two live companies share is not a label a person can pick by ══════════════════════════
def test_a_duplicate_name_names_who_holds_it():
    """§CORE-26 makes the name what a human PICKS a company by. Two identical buttons is that
    promise broken, and January is when it becomes reachable."""
    assert ti.name_taken_by(ROWS, "cellular services") == [HOUSE]
    assert ti.name_taken_by(ROWS, "Cellfonz R Us") == []
    assert ti.name_taken_by(ROWS, "Cellular Services", exclude_org=HOUSE) == []


def test_an_inactive_company_does_not_hold_a_name():
    """Unlike the slug, a name is a LABEL and not a key: a closed company releases it, so the owner
    can reuse the name of a company that is gone."""
    rows = [{"org_id": HOUSE, "name": "Cellfonz R Us", "slug": "x", "is_active": False}]
    assert ti.name_taken_by(rows, "Cellfonz R Us") == []
