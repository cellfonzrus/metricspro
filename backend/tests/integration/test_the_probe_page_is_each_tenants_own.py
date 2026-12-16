"""§COMMCALC-133, for EVERY tenant: the page a session is judged on is that login's own declaration.

The unit tests pin the choice; these pin that it is driven by each source's OWN declared addresses,
on two tenants with different portals and different report vocabularies, through the real
`specs_for` → `report_specs` chain for two different connectors. Neither tenant's declaration may
reach the other's probe, and no house address may stand in for either (the 2026-10-30 rule).

DB-free: `session_check_url` is pure and every fact it reads is on the row it is handed.
"""
import pytest

from app.modules.commcalc import portal_report_pull as prp

HOUSE = "00000000-0000-0000-0000-000000000001"
OTHER = "854f6d7b-3b6b-4f4a-9f2f-6a6bd1d2f0aa"

# Two tenants, two portals, two vocabularies. Each spelling is that tenant's own.
HOUSE_ROW = {
    "org_id": HOUSE, "processor": "trade_in_return",
    "portal_url": "https://returns.house.example",
    "portal_reports": [{"key": "unified_report", "label": "Unified Report"}],
    "portal_calibration": {
        "unified_report": {"report_url": "https://returns.house.example/app/main/unifiedreport"}},
}
OTHER_ROW = {
    "org_id": OTHER, "processor": "pos_report",
    "portal_url": "https://till.other.example",
    "portal_reports": [{"key": "consolidated_register_totals", "label": "Consolidated Register Totals"}],
    "portal_calibration": {
        "consolidated_register_totals": {
            "report_url": "https://till.other.example/UI/Reporting/POS/Register.aspx"}},
}


@pytest.mark.parametrize("row,want", [
    (HOUSE_ROW, "https://returns.house.example/app/main/unifiedreport"),
    (OTHER_ROW, "https://till.other.example/UI/Reporting/POS/Register.aspx"),
])
def test_each_tenant_is_judged_on_its_own_declared_page(row, want):
    assert prp.session_check_url(row, row["portal_url"]) == want


def test_one_tenants_address_never_reaches_the_others_probe():
    house = prp.session_check_url(HOUSE_ROW, HOUSE_ROW["portal_url"])
    other = prp.session_check_url(OTHER_ROW, OTHER_ROW["portal_url"])
    assert "other.example" not in house and "house.example" not in other
    assert house != other


@pytest.mark.parametrize("row", [HOUSE_ROW, OTHER_ROW])
def test_a_tenant_that_declares_no_address_gets_its_own_portal_not_a_house_one(row):
    """Nothing declared means the source's OWN portal address — never another tenant's, and never a
    literal in the mechanism."""
    bare = dict(row, portal_calibration={})
    got = prp.session_check_url(bare, bare["portal_url"])
    assert got == bare["portal_url"]


@pytest.mark.parametrize("row", [HOUSE_ROW, OTHER_ROW])
def test_the_probe_is_reached_through_the_connectors_own_spec_reader(row):
    """`specs_for` resolves the declaration through the ADAPTER for that connector, so a tenant on a
    different connector is read by that connector's own `report_specs` — not by a shared guess."""
    specs = prp.specs_for(row)
    assert specs, row["processor"]
    assert prp.session_check_url(row, row["portal_url"]).endswith(
        prp.calibrated(row, specs[0]["key"], "report_url").rsplit("/", 1)[-1])


def test_the_mechanism_names_no_tenant_portal_or_vendor():
    import inspect
    src = inspect.getsource(prp.session_check_url)
    for word in ("boost", "assurant", "theupsstore", "vidapay", "epay", "unifiedreport"):
        assert word not in src.lower(), word
