"""Integration: `GET /commcalc/config/{period}` serves the terms IN FORCE, and says so.

Real routing, the real endpoint body, over the in-memory database double (docs/TESTING.md — there is
no staging Supabase). What this covers that the unit layer cannot: that the ENDPOINT dereferences
`boost_terms.read_config_in_force` at all. Until 2026-12-08 it read the ONE row stored under the
month's name and answered `{}` for November 2026 — and the settings page then displayed its own copy
of the house defaults, which is what made $20/upgrade look configured on a tenant that had declared
$0 six months running (index §COMMCALC-109).

Two tenant shapes, because a feature is for every tenant (owner directive 2026-10-30): one with a
declaration history and one with no rows at all, and neither tenant's declaration may be reachable
from the other's request.
"""
CELLFONZ = "00000000-0000-0000-0000-000000000001"   # declares rates, no November row
LUXELINK = "854f6d7b-6590-4e4d-88ab-646f560d4f4c"   # zero payout_config rows
PATH = "/api/v1/commcalc/config"

ROWS = [
    {"org_id": CELLFONZ, "period": "September 2026", "upgrade_flat": 0, "trade_in_spiff": 5},
    {"org_id": CELLFONZ, "period": "October 2026", "upgrade_flat": 0, "trade_in_spiff": 5,
     "premium_flat": 5},
    {"org_id": LUXELINK, "period": "October 2026", "upgrade_flat": 99},
]


def _wire(monkeypatch, fake_supabase):
    monkeypatch.setattr("app.modules.commcalc.router.get_supabase", lambda: fake_supabase)
    fake_supabase.seed("commcalc.payout_config", ROWS)
    return fake_supabase


def test_the_route_is_registered(app_module):
    from app.core.path_redact import route_templates
    assert f"{PATH}/{{period}}" in set(route_templates(app_module))


def test_a_month_with_no_row_inherits_the_latest_declaration_and_is_labelled(
        monkeypatch, fake_supabase, api_client):
    _wire(monkeypatch, fake_supabase)
    r = api_client.get(f"{PATH}/November%202026", params={"org_id": CELLFONZ})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["upgrade_flat"] == 0            # the DECLARED rate, not the house 20
    assert body["trade_in_spiff"] == 5
    assert body["_in_force"] == "inherited"
    assert body["_declared_in"] == "October 2026"
    assert body["_period"] == "November 2026"


def test_a_month_with_its_own_row_is_not_reported_as_inherited(
        monkeypatch, fake_supabase, api_client):
    _wire(monkeypatch, fake_supabase)
    body = api_client.get(f"{PATH}/October%202026", params={"org_id": CELLFONZ}).json()
    assert body["_in_force"] == "exact"
    assert body["_declared_in"] == "October 2026"


def test_a_tenant_that_has_declared_nothing_is_told_so_and_sees_no_other_tenants_rates(
        monkeypatch, fake_supabase, api_client):
    _wire(monkeypatch, fake_supabase)
    body = api_client.get(f"{PATH}/November%202026", params={"org_id": LUXELINK}).json()
    # Luxelink's OWN October row is the only thing it may inherit — never Cellfonz's.
    assert body["upgrade_flat"] == 99
    assert body["_declared_in"] == "October 2026"
    body2 = api_client.get(f"{PATH}/August%202026", params={"org_id": LUXELINK}).json()
    assert body2["_in_force"] == "none"
    assert "upgrade_flat" not in body2


def test_a_month_name_with_no_year_is_refused_rather_than_answered(
        monkeypatch, fake_supabase, api_client):
    _wire(monkeypatch, fake_supabase)
    r = api_client.get(f"{PATH}/november", params={"org_id": CELLFONZ})
    assert r.status_code == 400
    assert "names a month but no year" in r.text


def test_saving_strips_the_provenance_keys_so_an_inherited_row_is_never_stored_as_a_copy(
        monkeypatch, fake_supabase, api_client):
    _wire(monkeypatch, fake_supabase)
    loaded = api_client.get(f"{PATH}/November%202026", params={"org_id": CELLFONZ}).json()
    assert "_in_force" in loaded                      # the editor round-trips what it loaded
    r = api_client.put(f"{PATH}/November%202026", params={"org_id": CELLFONZ}, json=loaded)
    assert r.status_code == 200, r.text
    stored = r.json()
    assert not [k for k in stored if str(k).startswith("_")]
    assert stored["period"] == "November 2026"
    assert stored["upgrade_flat"] == 0
