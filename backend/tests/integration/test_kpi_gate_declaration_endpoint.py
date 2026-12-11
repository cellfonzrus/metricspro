"""Integration: a tenant can DECLARE a qualification gate, every tenant's declaration is its own, and
an employee-grain KPI value reaches a reader (index §COMMCALC-120).

What only the wiring can prove, and so is here rather than in the pure tests:

  · the gate columns round-trip through the REAL `PUT`/`GET /commcalc/config/{period}` editor — the
    endpoint passes a body straight to the upsert, so a column the engine reads and the editor cannot
    save would be a feature nobody can switch on;
  · the gate a tenant declared in January is what February is served, LABELLED as inherited — the
    §COMMCALC-109 carry-forward, applied to the gate as well as to the rates;
  · a declaration is ORG-SCOPED at the endpoint, not only in the resolver: tenant B asking for the
    same month must not be served tenant A's gate;
  · ★ `commcalc.kpi_actual` at scope='rep' REACHES A READER ★. The column has allowed 'rep' since
    migration 853 and `_kpi_actuals_by_store` drops every such row, so an employee-grain KPI — the
    owner's "unlock health check", 2026-12-11 — could be saved through the live endpoint and move
    nothing. This drives the real save and the new reader over three tenants.
"""
import pytest

HOUSE = "00000000-0000-0000-0000-000000000001"
ORG_B = "ba084e25-adcf-4d4d-9cc5-d3728775513f"
ORG_C = "c1d2e3f4-5a6b-7c8d-9e0f-112233445566"
ORGS = (HOUSE, ORG_B, ORG_C)

CFG_URL = "/api/v1/commcalc/config/January%202027"
FEB_URL = "/api/v1/commcalc/config/February%202027"

GATE = {"kpi_gate_enabled": True,
        "kpi_gate_metrics": [{"metric_key": "atu", "op": "gte", "threshold": 60},
                             {"metric_key": "unlockhealth"}],
        "kpi_gate_unmeasured": "block",
        "kpi_gate_floor_pct": 0.5}


@pytest.fixture
def wired(monkeypatch, fake_supabase):
    from app.modules.commcalc import router as commcalc_router
    for attr in ("get_supabase", "sb"):
        monkeypatch.setattr(f"{commcalc_router.__name__}.{attr}", lambda: fake_supabase,
                            raising=False)
    return fake_supabase


def test_the_gate_round_trips_through_the_real_editor(wired, api_client):
    r = api_client.put(CFG_URL, params={"org_id": HOUSE}, json=dict(GATE))
    assert r.status_code == 200, r.text
    got = api_client.get(CFG_URL, params={"org_id": HOUSE})
    assert got.status_code == 200, got.text
    body = got.json()
    assert body["kpi_gate_enabled"] is True
    assert body["kpi_gate_floor_pct"] == 0.5
    assert [m["metric_key"] for m in body["kpi_gate_metrics"]] == ["atu", "unlockhealth"]
    # and the engine's own reader agrees with what the editor shows
    from app.modules.commcalc import kpi_gate as kg
    pol = kg.policy(body)
    assert pol["enabled"] is True and pol["floor"] == 0.5
    assert [m["metric_key"] for m in pol["metrics"]] == ["atu", "unlockhealth"]


def test_a_later_month_inherits_the_gate_and_is_told_it_was_inherited(wired, api_client):
    api_client.put(CFG_URL, params={"org_id": HOUSE}, json=dict(GATE))
    feb = api_client.get(FEB_URL, params={"org_id": HOUSE})
    assert feb.status_code == 200, feb.text
    body = feb.json()
    assert body["kpi_gate_enabled"] is True
    assert body["_in_force"] == "inherited" and body["_declared_in"] == "January 2027"


def test_an_earlier_month_is_never_gated_retroactively(wired, api_client):
    api_client.put(CFG_URL, params={"org_id": HOUSE}, json=dict(GATE))
    dec = api_client.get("/api/v1/commcalc/config/December%202026", params={"org_id": HOUSE})
    assert dec.status_code == 200, dec.text
    assert not dec.json().get("kpi_gate_enabled")


@pytest.mark.parametrize("org", ORGS)
def test_one_tenants_gate_is_never_another_tenants(wired, api_client, org):
    api_client.put(CFG_URL, params={"org_id": org}, json=dict(GATE))
    for other in (o for o in ORGS if o != org):
        body = api_client.get(CFG_URL, params={"org_id": other}).json()
        assert not body.get("kpi_gate_enabled"), (org, other)
        assert not body.get("kpi_gate_metrics"), (org, other)


# ── THE EMPLOYEE-GRAIN VALUE REACHES A READER ────────────────────────────────────────────────────

@pytest.mark.parametrize("org", ORGS)
def test_a_rep_scope_kpi_actual_is_saved_and_read_back_at_rep_grain(wired, api_client, org):
    from app.modules.commcalc.router import _kpi_actuals_by_rep, _kpi_actuals_by_store
    who = {HOUSE: "Hajra", ORG_B: "Imran", ORG_C: "Bo"}[org]
    val = {HOUSE: 97.5, ORG_B: 61.0, ORG_C: 12.25}[org]
    r = api_client.post("/api/v1/commcalc/kpi-actuals", params={"org_id": org},
                        json={"period": "January 2027", "scope": "rep",
                              "entries": [{"entity": who, "metric_key": "unlockhealth",
                                           "value": val}]})
    assert r.status_code == 200, r.text
    by_rep = _kpi_actuals_by_rep(wired, org, "January 2027")
    assert by_rep.get(who.upper(), {}).get("unlockhealth") == val
    # the store-grain reader must NOT pick a rep row up — the two grains stay apart
    assert _kpi_actuals_by_store(wired, org, "January 2027") == {}
    # and no other tenant can see it
    for other in (o for o in ORGS if o != org):
        assert _kpi_actuals_by_rep(wired, other, "January 2027") == {}


def test_a_store_scope_value_still_reads_at_store_grain_only(wired, api_client):
    from app.modules.commcalc.router import _kpi_actuals_by_rep, _kpi_actuals_by_store
    r = api_client.post("/api/v1/commcalc/kpi-actuals", params={"org_id": HOUSE},
                        json={"period": "January 2027", "scope": "store",
                              "entries": [{"entity": "7710", "metric_key": "zulu", "value": 88.0}]})
    assert r.status_code == 200, r.text
    assert _kpi_actuals_by_store(wired, HOUSE, "January 2027") == {"7710": {"zulu": 88.0}}
    assert _kpi_actuals_by_rep(wired, HOUSE, "January 2027") == {}
