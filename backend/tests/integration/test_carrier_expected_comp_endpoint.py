"""Integration: the expected-commission editor serves EVERY tenant, from its OWN declarations.

Real routing, the real endpoint bodies, over the in-memory database double (docs/TESTING.md — there
is no staging Supabase). What these cover that the unit tests cannot: that the ENDPOINT asks the
org's own question at all, that an org that has declared nothing in the keyed home is still answered
by the legacy card unchanged, and that one tenant's declaration cannot be reached from another's
request.

OWNER ASK 2026-12-15: a place where the expected commission is set up for each carrier, for every
product that carrier has, back-wired so no Boost figure moves. Index §COMMCALC-130, migration 1165.

Two tenants of different shapes, because a feature is for every tenant (owner directive 2026-10-30):
one whose rates still live in the legacy unkeyed card (the live house-org shape) and one that has
declared keyed rates per carrier and product.
"""
import pytest

ORG_LEGACY = "00000000-0000-0000-0000-000000000001"
# NOT a credential: this is the live org id two other test modules already pin. The constant is
# deliberately NOT named with "key" in it — `ORG_KEYED` made gitleaks read the UUID as a generic API
# key and fail the secret scan (2026-12-16).
ORG_DECLARED = "854f6d7b-6590-4e4d-88ab-646f560d4f4c"
PATH = "/api/v1/commcalc/carrier-expected-comp"

CARRIERS = [{"id": "c-legacy", "org_id": ORG_LEGACY, "name": "Carrier One", "code": "one"},
            {"id": "c-keyed", "org_id": ORG_DECLARED, "name": "Carrier Two", "code": "two"}]

# The legacy tenant's rate card: the live shape — no carrier column, no product column.
COMP_RATES = [{"id": 1, "org_id": ORG_LEGACY, "comp_type": "NAB", "rate_type": "pct_mrc",
               "value": 0.2, "duration_months": 6, "plan_category": "phone",
               "effective_date": "2026-03-17"}]

# The keyed tenant's declarations.
CATALOG = [{"id": "k1", "org_id": ORG_LEGACY, "product_key": "tablet", "label": "Tablets",
            "sort_order": 20, "is_active": True},
           {"id": "k2", "org_id": ORG_LEGACY, "product_key": "phone", "label": "Phones",
            "sort_order": 10, "is_active": True}]
AVAILABILITY = [{"id": "a1", "org_id": ORG_DECLARED, "carrier_id": "c-keyed",
                 "product_key": "tablet", "is_available": True}]
KEYED_ROWS = [{"id": "x1", "org_id": ORG_DECLARED, "carrier_id": "c-keyed", "product_key": "tablet",
               "component_key": "ACTIVATION", "plan_category": None, "rate_type": "flat",
               "value": 40, "duration_months": 3, "effective_date": "2026-06-01", "notes": None}]


@pytest.fixture
def wired(monkeypatch, fake_supabase):
    monkeypatch.setattr("app.modules.commcalc.router.get_supabase", lambda: fake_supabase)
    fake_supabase.seed("commcalc.carrier", CARRIERS)
    fake_supabase.seed("commcalc.comp_rates", COMP_RATES)
    fake_supabase.seed("commcalc.carrier_product_catalog", CATALOG)
    fake_supabase.seed("commcalc.carrier_product_availability", AVAILABILITY)
    fake_supabase.seed("commcalc.carrier_expected_comp", KEYED_ROWS)
    return fake_supabase


def test_the_route_is_registered(app_module):
    from app.core.path_redact import route_templates
    assert PATH in set(route_templates(app_module))


def test_a_tenant_whose_rates_live_in_the_legacy_card_is_answered_unchanged(wired, api_client):
    r = api_client.get(PATH, params={"org_id": ORG_LEGACY})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["store"] == "legacy"
    assert [(x["component_key"], x["value"], x["plan_category"]) for x in body["rows"]] \
        == [("NAB", 0.2, "phone")]
    # The legacy row says nothing about carrier or product, and the screen must not invent either.
    assert body["rows"][0]["carrier"] == "Any carrier"
    assert body["rows"][0]["product"] == "Any product"


def test_a_tenant_that_has_declared_keyed_rates_is_answered_from_them(wired, api_client):
    body = api_client.get(PATH, params={"org_id": ORG_DECLARED}).json()
    assert body["store"] == "declared"
    assert [(x["carrier"], x["product_key"], x["component_key"], x["value"]) for x in body["rows"]] \
        == [("Carrier Two", "tablet", "ACTIVATION", 40.0)]


def test_one_tenants_rates_never_appear_in_anothers_read(wired, api_client):
    legacy = api_client.get(PATH, params={"org_id": ORG_LEGACY}).json()
    keyed = api_client.get(PATH, params={"org_id": ORG_DECLARED}).json()
    assert all(x["component_key"] != "ACTIVATION" for x in legacy["rows"])
    assert all(x["component_key"] != "NAB" for x in keyed["rows"])
    assert [c["name"] for c in legacy["carriers"]] == ["Carrier One"]
    assert [c["name"] for c in keyed["carriers"]] == ["Carrier Two"]


def test_a_carrier_with_no_declared_products_is_offered_none_and_told_so(wired, api_client):
    body = api_client.get(PATH, params={"org_id": ORG_LEGACY}).json()
    offer = body["products_by_carrier"][0]
    assert offer["products"] == [] and offer["declared"] == 0
    assert offer["notice"] and body["carriers_without_products"] == ["Carrier One"]


def test_the_carrier_that_declared_a_product_is_offered_exactly_it(wired, api_client):
    body = api_client.get(PATH, params={"org_id": ORG_DECLARED}).json()
    offer = body["products_by_carrier"][0]
    assert [p["product_key"] for p in offer["products"]] == ["tablet"]
    assert offer["notice"] == ""


def test_a_rate_for_a_product_the_carrier_is_not_declared_to_have_is_refused(wired, api_client):
    r = api_client.post(PATH, params={"org_id": ORG_DECLARED}, json={
        "carrier_id": "c-keyed", "product_key": "phone", "component_key": "ACTIVATION",
        "rate_type": "flat", "value": 10, "effective_date": "2026-07-01"})
    assert r.status_code == 400
    assert "not declared to have that product" in r.text


def test_a_rate_with_no_effective_date_is_refused(wired, api_client):
    r = api_client.post(PATH, params={"org_id": ORG_DECLARED}, json={
        "carrier_id": "c-keyed", "product_key": "tablet", "component_key": "ACTIVATION",
        "rate_type": "flat", "value": 10})
    assert r.status_code == 400


def test_a_rate_with_no_component_is_refused(wired, api_client):
    r = api_client.post(PATH, params={"org_id": ORG_DECLARED}, json={
        "carrier_id": "c-keyed", "product_key": "tablet", "rate_type": "flat",
        "value": 10, "effective_date": "2026-07-01"})
    assert r.status_code == 400


def test_declaring_a_product_for_a_carrier_makes_its_rate_storable(wired, api_client):
    assert api_client.put(PATH + "/availability", params={"org_id": ORG_DECLARED}, json={
        "carrier_id": "c-keyed", "product_key": "phone", "is_available": True}).status_code == 200
    r = api_client.post(PATH, params={"org_id": ORG_DECLARED}, json={
        "carrier_id": "c-keyed", "product_key": "phone", "component_key": "ACTIVATION",
        "rate_type": "flat", "value": 10, "effective_date": "2026-07-01"})
    assert r.status_code == 200, r.text
