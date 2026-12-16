"""Unit: ONE declared home for what the carrier should pay US (index §COMMCALC-130).

THE REGRESSION FIRST. The reported defect is not "a rate is wrong"; it is that the expected side of
commission had ONE UNKEYED TABLE — a rate could not say which carrier owed it or which product it was
for, so a platform with four carriers could hold exactly one carrier's rates and three live tenants
had an empty expected side. `test_the_defect_*` below reproduce that and the fix.

The byte-identical replay of the live rows is `backend/harness_carrier_expected_comp.py` §B, which
runs in CI as a program; these are the behaviours a reader needs stated as assertions.
"""
from datetime import date

import pytest

from app.modules.commcalc import carrier_expected_comp as cec

AS_OF = date(2026, 12, 15)


def row(**kw):
    base = {"id": kw.get("id", "r"), "carrier_id": None, "product_key": None,
            "component_key": "COMP", "plan_category": None, "rate_type": "flat",
            "value": 10, "duration_months": None, "effective_date": "2026-01-01"}
    base.update(kw)
    return cec.normalize_row(base)


# ── the defect, reproduced ───────────────────────────────────────────────────────────────────────

def test_the_defect_a_rate_could_not_say_which_carrier_owed_it():
    """The legacy shape answers every carrier alike — that IS the defect, and it is preserved for
    rows that still live in the legacy card so nothing moves."""
    legacy = cec.adapt_legacy_rows([{"id": 1, "comp_type": "COMP", "rate_type": "flat", "value": 10,
                                     "duration_months": None, "plan_category": None,
                                     "effective_date": "2026-01-01"}])
    assert legacy[0]["carrier_id"] is None and legacy[0]["product_key"] is None
    assert cec.rate_value(legacy, component="COMP", carrier_id="any-carrier", as_of=AS_OF) == 10.0


def test_the_fix_a_keyed_rate_belongs_to_one_carrier_and_one_product():
    rows = [row(id="a", carrier_id="C1", product_key="tablet", value=40)]
    assert cec.rate_value(rows, component="COMP", carrier_id="C1", product="tablet", as_of=AS_OF) == 40.0
    assert cec.rate_value(rows, component="COMP", carrier_id="C2", product="tablet", as_of=AS_OF) is None
    assert cec.rate_value(rows, component="COMP", carrier_id="C1", product="phone", as_of=AS_OF) is None


# ── resolution ──────────────────────────────────────────────────────────────────────────────────

def test_null_means_any_on_every_dimension():
    rows = [row(id="any")]
    assert cec.rate_value(rows, component="COMP", carrier_id="Z", product="z",
                          plan_category="z", as_of=AS_OF) == 10.0


def test_the_latest_effective_declaration_wins():
    rows = [row(id="old", value=1, effective_date="2026-01-01"),
            row(id="new", value=2, effective_date="2026-06-01")]
    assert cec.rate_value(rows, component="COMP", as_of=date(2026, 5, 31)) == 1.0
    assert cec.rate_value(rows, component="COMP", as_of=date(2026, 6, 1)) == 2.0


def test_a_tie_on_effective_date_keeps_the_first_row_given():
    """The live card contains such a pair. The retired reader resolved it this way and so must this,
    or a figure moves in exactly the cell nobody checks."""
    rows = [row(id="first", value=5), row(id="second", value=25)]
    assert cec.resolve(rows, component="COMP", as_of=AS_OF).row_id == "first"


def test_nothing_declared_is_none_and_never_zero():
    assert cec.rate_value([], component="COMP", as_of=AS_OF) is None


def test_a_rate_cannot_be_asked_for_without_a_date():
    with pytest.raises(ValueError):
        cec.rate_value([row()], component="COMP")


def test_the_resolution_carries_what_the_declaration_said():
    r = cec.resolve([row(rate_type="pct_mrc", value=0.2, duration_months=6)],
                    component="COMP", as_of=AS_OF)
    assert (r.rate_type, r.duration_months, r.value) == ("pct_mrc", 6, 0.2)
    assert r.store == cec.STORE_DECLARED


# ── every tenant, measured against its OWN declaration ──────────────────────────────────────────

CATALOG = [{"org_id": "HOUSE", "product_key": "phone", "label": "Phones", "sort_order": 10,
            "is_active": True},
           {"org_id": "HOUSE", "product_key": "tablet", "label": "Tablets", "sort_order": 20,
            "is_active": True}]
AVAIL_A = [{"carrier_id": "CA", "product_key": "tablet", "is_available": True}]
AVAIL_B = [{"carrier_id": "CB", "product_key": "phone", "is_available": True}]


def test_each_carrier_is_offered_exactly_what_it_declares():
    assert [p["product_key"] for p in
            cec.products_for(AVAIL_A, carrier_id="CA", catalog=CATALOG)["products"]] == ["tablet"]
    assert [p["product_key"] for p in
            cec.products_for(AVAIL_B, carrier_id="CB", catalog=CATALOG)["products"]] == ["phone"]


def test_one_carriers_declaration_cannot_be_reached_from_anothers_read():
    assert cec.products_for(AVAIL_A, carrier_id="CB", catalog=CATALOG)["products"] == []
    assert cec.products_for(AVAIL_B, carrier_id="CA", catalog=CATALOG)["products"] == []


def test_nothing_declared_offers_nothing_and_says_so():
    out = cec.products_for([], carrier_id="CA", catalog=CATALOG)
    assert out["products"] == [] and out["notice"] == cec.NOTHING_DECLARED


def test_a_caller_that_has_not_asked_the_org_cannot_answer():
    with pytest.raises(ValueError):
        cec.products_for(None, carrier_id="CA", catalog=CATALOG)


def test_a_declared_no_is_a_declaration_and_not_silence():
    avail = [{"carrier_id": "CA", "product_key": "phone", "is_available": False}]
    out = cec.products_for(avail, carrier_id="CA", catalog=CATALOG)
    assert out["products"] == [] and out["declared"] == 1 and out["notice"] == ""


def test_the_pick_list_alone_is_not_an_availability_claim():
    assert cec.products_for([], carrier_id="CA", catalog=CATALOG)["products"] == []


def test_a_tenants_own_catalog_word_wins_over_the_platform_word():
    cat = cec.catalog_for(CATALOG + [{"org_id": "T1", "product_key": "phone", "label": "Handsets",
                                      "sort_order": 5, "is_active": True}],
                          org_id="T1", house_org_id="HOUSE")
    by = {c["product_key"]: c for c in cat}
    assert by["phone"]["label"] == "Handsets" and by["phone"]["source"] == "org"
    assert by["tablet"]["source"] == "platform"


def test_an_inactive_catalog_row_is_not_offered():
    cat = cec.catalog_for([{"org_id": "HOUSE", "product_key": "phone", "label": "Phones",
                            "sort_order": 10, "is_active": False}],
                          org_id="T1", house_org_id="HOUSE")
    assert cat == []
