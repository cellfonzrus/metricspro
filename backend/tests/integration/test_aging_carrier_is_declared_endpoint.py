"""INTEGRATION: GET /asset/aging through the REAL app — a carrier on the table is a carrier the
tenant declares, for EVERY tenant.

OWNER REPORT 2026-11-29, verbatim: *"i ran performance overview and it showed me total in boost
tenat ... this needs to be fixed here and everywhere"*.

WHAT THIS PINS, and why each one would otherwise be a live defect:

  · A STALE PAYMENT-SOURCE ROW IS NOT A CARRIER. `commcalc.payable_source_map` is seeded one row per
    carrier (mig 095) and the row outlives the carrier. Measured live on the house org 2026-11-29:
    ONE carrier row, TWO active maps, the second naming a carrier id that exists in no carrier row
    anywhere. The gate reads the tenant's own `commcalc.carrier` rows.

  · THE WINDOW BANNER WAS THE SAME DEFECT WEARING A HAT. The aging report prints the SHORTEST
    declared window when carriers disagree, so one stale 12-day row told a 60-day company to sell
    within 12 days and called its windows mixed. Gating the maps is what fixes that too — which is
    why the fix is in the shared reader and not on the report that reported it.

  · EVERY TENANT, AGAINST ITS OWN DECLARATION (project rule 2026-10-30). Three tenants with three
    different carriers: each gets its own carrier and no other tenant's, and a tenant that declares
    nothing identifies nothing and says so.

  · AN ABSENCE IS AN ANSWER. A map the gate did not treat as this tenant's is published in words
    (`carrier_gate.not_this_company`), so the screen can state it rather than quietly showing one
    row fewer.
"""
import pytest

AGING = "/api/v1/asset/aging"

HOUSE = "00000000-0000-0000-0000-000000000001"
ORG_B = "00000000-0000-0000-0000-0000000000b2"
ORG_C = "00000000-0000-0000-0000-0000000000b3"   # declares NO carrier at all
TENANTS = [HOUSE, ORG_B, ORG_C]

#: Each tenant's own carrier row, and the id of the map that belongs to it. Spelled per tenant so a
#: leak is unmistakable: no name below appears under two orgs.
OWN = {
    HOUSE: {"carrier_id": "c0000000-0000-0000-0000-00000000aaaa", "name": "Alpha Mobile",
            "code": "alpha", "sell": 60, "warn": 45},
    ORG_B: {"carrier_id": "c0000000-0000-0000-0000-00000000bbbb", "name": "Bravo Wireless",
            "code": "bravo", "sell": 10, "warn": 7},
}
#: The stale row, under the house org: a map whose carrier was replaced. This is the live shape.
STALE = {"carrier_id": "c0000000-0000-0000-0000-00000000dead", "label": "Delta Comms",
         "sell": 12, "warn": 8}


def _maps():
    rows = []
    for org, own in OWN.items():
        rows.append({"id": f"m-{own['code']}", "org_id": org, "carrier_id": own["carrier_id"],
                     "label": own["name"], "is_active": True, "source_table": "asset_ledger",
                     "imei_field": "esn_imei", "unsold_source": "source_table",
                     "sell_within_days": own["sell"], "warn_after_days": own["warn"]})
    # The stale map, on the house org only, and an ACTIVE map on the tenant that declares nothing.
    rows.append({"id": "m-stale", "org_id": HOUSE, "carrier_id": STALE["carrier_id"],
                 "label": STALE["label"], "is_active": True, "source_table": "asset_ledger",
                 "imei_field": "esn_imei", "unsold_source": "source_table",
                 "sell_within_days": STALE["sell"], "warn_after_days": STALE["warn"]})
    rows.append({"id": "m-undeclared", "org_id": ORG_C,
                 "carrier_id": "c0000000-0000-0000-0000-00000000cccc", "label": "Charlie Telecom",
                 "is_active": True, "source_table": "asset_ledger", "imei_field": "esn_imei",
                 "unsold_source": "source_table", "sell_within_days": 30, "warn_after_days": 20})
    return rows


def _carriers():
    return [{"id": o["carrier_id"], "org_id": org, "name": o["name"], "code": o["code"],
             "is_default": True} for org, o in OWN.items()]


def _shelf():
    """Two unsold on-inventory devices per tenant, one fresh and one well past any window."""
    rows = []
    for i, org in enumerate(TENANTS):
        rows += [
            {"id": f"a{i}f", "org_id": org, "store": f"S-{i}", "esn_imei": f"imei-{i}-fresh",
             "category": "On Inventory", "status": "On Inventory", "acquired_date": "2026-11-27",
             "date_sold": None, "owed_to_vip": 100.0, "device_model": "M1"},
            {"id": f"a{i}o", "org_id": org, "store": f"S-{i}", "esn_imei": f"imei-{i}-old",
             "category": "On Inventory", "status": "On Inventory", "acquired_date": "2026-01-05",
             "date_sold": None, "owed_to_vip": 50.0, "device_model": "M1"},
        ]
    return rows


@pytest.fixture
def wired(monkeypatch, fake_supabase):
    for mod in ("app.modules.asset.router.sb", "app.modules.asset.router.get_supabase"):
        monkeypatch.setattr(mod, lambda: fake_supabase, raising=False)
    fake_supabase.seed("commcalc.payable_source_map", _maps())
    fake_supabase.seed("commcalc.carrier", _carriers())
    fake_supabase.seed("commcalc.asset_ledger", _shelf())
    fake_supabase.seed("storeops.tenants", [{"org_id": o} for o in TENANTS])
    return fake_supabase


def _aging(api_client, org):
    r = api_client.get(AGING, params={"org_id": org})
    assert r.status_code == 200, r.text
    return r.json()


def _labels(body):
    return [c["label"] for c in body["aging_by_carrier"]["by_carrier"]]


# ── A. THE REPORTED DEFECT ───────────────────────────────────────────────────────────────────────
def test_A1_a_carrier_the_tenant_does_not_declare_is_not_on_the_table(wired, api_client):
    body = _aging(api_client, HOUSE)
    assert OWN[HOUSE]["name"] in _labels(body)
    assert STALE["label"] not in _labels(body)


def test_A2_the_absence_is_stated_in_words(wired, api_client):
    gate = _aging(api_client, HOUSE)["carrier_gate"]
    assert [d["label"] for d in gate["not_this_company"]] == [STALE["label"]]
    assert gate["not_this_company"][0]["reason"]
    assert gate["declared"] == [OWN[HOUSE]["code"]]


def test_A3_the_window_banner_reads_the_declared_carriers_window_only(wired, api_client):
    """The second surface the same stale row was answering on: the shortest window printed."""
    by_carrier = _aging(api_client, HOUSE)["aging_policy"]["by_carrier"]
    assert [c["sell_within_days"] for c in by_carrier] == [OWN[HOUSE]["sell"]]
    assert STALE["sell"] not in [c["sell_within_days"] for c in by_carrier]


def test_A4_the_devices_keep_their_carrier_rather_than_falling_to_the_unnamed_row(wired, api_client):
    """Gating must not cost the tenant its own devices: all of them stay on the declared row."""
    fold = _aging(api_client, HOUSE)["aging_by_carrier"]
    assert fold["devices"] == 2
    assert fold["devices_with_no_carrier"] == 0
    assert fold["by_carrier"][0]["devices"] == 2


# ── B. EVERY TENANT, AGAINST ITS OWN DECLARATION ─────────────────────────────────────────────────
def test_B1_each_tenant_sees_its_own_carrier_and_no_other_tenants(wired, api_client):
    for org, own in OWN.items():
        labels = _labels(_aging(api_client, org))
        assert own["name"] in labels, f"{org} lost its own carrier"
        for other_org, other in OWN.items():
            if other_org != org:
                assert other["name"] not in labels, f"{other['name']} leaked into {org}"
        assert STALE["label"] not in labels


def test_B2_each_tenant_gets_its_own_declared_window(wired, api_client):
    for org, own in OWN.items():
        pol = _aging(api_client, org)["aging_policy"]["by_carrier"]
        assert [c["sell_within_days"] for c in pol] == [own["sell"]]


def test_B3_a_tenant_that_declares_no_carrier_identifies_nothing_and_says_so(wired, api_client):
    body = _aging(api_client, ORG_C)
    assert body["carrier_gate"]["nothing_declared"] is True
    assert body["carrier_gate"]["declared"] == []
    assert len(body["carrier_gate"]["not_this_company"]) == 1
    # Its devices are still counted — on the named "carrier not declared" row, never on a carrier
    # it never said. A silent zero here is what makes this class hide.
    fold = body["aging_by_carrier"]
    assert fold["devices"] == 2
    assert fold["devices_with_no_carrier"] == 2


# ── C. THE COLUMN THAT WENT MISSING ──────────────────────────────────────────────────────────────
def test_C1_every_aging_cell_carries_its_own_within_the_window_count(wired, api_client):
    fold = _aging(api_client, HOUSE)["aging_by_carrier"]
    cell = fold["by_carrier"][0]
    assert "within_window" in cell
    assert cell["within_window"] == 1          # the fresh device
    assert cell["missed"] == 1                 # the one from January
    assert cell["within_window"] + cell["missed"] + cell["unknown_age"] == cell["devices"]
    assert fold["within_window"] == 1


# ── D. A FAILED READ IS NOT A CONFIGURATION ANSWER ───────────────────────────────────────────────
# Found by the security pass on PR #779 before it merged. When the carrier read FAILED, the gate
# handed the fold an empty carrier list, so the report said "this company has not declared a carrier
# yet" and told an administrator to add a carrier they already had — a false statement about their
# setup, caused by a transient read. The platform's own rule: an unreadable feed is not an empty one.
def test_D1_a_carrier_read_that_fails_is_reported_as_a_failure_not_as_a_setup_gap(
        wired, api_client, monkeypatch):
    from app.modules.payables import unsold_inventory as U
    real = wired.schema

    class _Boom(Exception):
        pass

    def _schema(name):
        sch = real(name)
        real_table = sch.table

        def table(t):
            if t == "carrier":
                raise _Boom("carrier unreadable")
            return real_table(t)
        sch.table = table
        return sch

    monkeypatch.setattr(wired, "schema", _schema)
    gate = _aging(api_client, HOUSE)["carrier_gate"]
    assert gate["declaration_unreadable"] is True
    assert gate["nothing_declared"] is False, "nobody said nothing — we could not ask"
    assert gate["not_this_company"], "the maps are still reported, with the true reason"
    assert all(d["reason"] == U.DROP_UNREADABLE for d in gate["not_this_company"])


def test_D2_a_failed_carrier_read_still_identifies_no_carrier(wired, api_client, monkeypatch):
    """The safe direction is kept: a failure must not widen what is attributed to a carrier."""
    real = wired.schema

    def _schema(name):
        sch = real(name)
        real_table = sch.table

        def table(t):
            if t == "carrier":
                raise RuntimeError("carrier unreadable")
            return real_table(t)
        sch.table = table
        return sch

    monkeypatch.setattr(wired, "schema", _schema)
    fold = _aging(api_client, HOUSE)["aging_by_carrier"]
    assert [c["carrier_id"] for c in fold["by_carrier"]] == [None]
    assert fold["devices"] == 2 and fold["devices_with_no_carrier"] == 2
