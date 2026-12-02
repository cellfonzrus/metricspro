"""Integration: /closing/summary's total cash is every register the TENANT declared (§29.15).

Owner report 2026-12-02, verbatim: *"the total cash should be the total for pos a and pos b"* …
*"it should still show the pos a and pos b separately for accounting and dm verification purposes"*.

Real routing, the real router body, the real one homes, over the in-memory database double, with
conftest blocking every outbound socket. There is no staging Supabase, so "integration" here means
the app, not a real database (docs/TESTING.md).

WHAT THIS COVERS THAT THE UNIT TESTS AND THE PROOF HARNESS CANNOT:

  · that the ENDPOINT really reaches the shared classification rather than adding up columns of its
    own — "is the drawer wired to the declaration" is a fact about the router, not about the homes;
  · WHICH ORG'S DECLARATION ANSWERS A REQUEST: all four tenants' rows sit in the same physical
    tables, so the multi-tenant rule is asserted here, not assumed. One tenant's register label
    must not appear in another tenant's response, and one tenant's `recon_class` must not reclass
    another tenant's money;
  · that the per-register breakdown reaches the payload, so the grid can show POS A and POS B
    separately without assembling anything itself;
  · that money on a tender key the org has NOT declared arrives NAMED, not folded in and not
    dropped.

THE ORGS ARE THE REAL FOUR (production org ids, read 2026-12-02).
"""
import pytest

ORG_HOUSE = "00000000-0000-0000-0000-000000000001"     # Cellfonz R Us — declares nothing
ORG_LUXE = "854f6d7b-6590-4e4d-88ab-646f560d4f4c"      # Luxelink Wireless LLC
ORG_VZONE = "f4f1c16e-2acf-4221-854a-c29a605754a7"     # Vzone — declares nothing
ORG_NYL = "ba084e25-adcf-4d4d-9cc5-d3728775513f"       # NY LOGISTICS — two cash registers

DAY = "2026-12-01"
SUMMARY = "/api/v1/closing/summary"
SUBMISSIONS = "/api/v1/closing/submissions"


def _closing(org, store, emp, t_cash, t_credit, custom=None):
    """One mig-103+ daily_closing row, exactly as `create_row` writes it."""
    return {"id": f"{org[:4]}-{store}-{emp}", "org_id": org, "close_date": DAY,
            "store_code": store, "store_name": store, "store_address": f"{store} Main St",
            "employee_name": emp, "source": "manual",
            "t_cash": t_cash, "t_credit": t_credit, "t_ext_cc": 0.0, "t_gift": 0.0,
            "t_store_acct": 0.0, "t_zelle": 0.0, "t_acima": 0.0,
            "store_cash": t_cash, "store_cc": t_credit, "epay_cash": 0.0, "epay_cc": 0.0,
            "other_account": 0.0, "epay_on_cash": 0.0, "epay_on_credit": 0.0, "epay_on_acima": 0.0,
            "acc_sale": 0.0, "upgrade_count": 0, "new_line_count": 0, "postpaid_count": 0,
            "tenders": custom or {}, "counts": {}, "expense_amount": 0.0,
            "envelope_picture": None, "remarks": None, "attempts": 1}


def _def(org, key, label, rclass, in_total=True, order=0):
    return {"id": f"{org[:4]}-{key}", "org_id": org, "tender_key": key, "label": label,
            "recon_class": rclass, "include_in_total": in_total, "is_active": True,
            "sort_order": order}


@pytest.fixture
def wired(monkeypatch, fake_supabase, app_module):
    """The real app, with the closing router's client swapped for the double."""
    monkeypatch.setattr("app.modules.closing.router.get_supabase", lambda: fake_supabase)

    # THE DECLARATIONS. NY LOGISTICS declares a second cash register and a second credit register;
    # Luxelink declares a tender it classes as OTHER; the house org and Vzone declare nothing. That
    # is the production shape, and the two that declared nothing are the half of the rule that
    # hides, because zero looks like an answer.
    fake_supabase.seed("commcalc.closing_tender_def", [
        _def(ORG_NYL, "cash", "Cash POS A", "cash", True, 0),
        _def(ORG_NYL, "cash_pos_b", "Cash POS B", "cash", True, 1),
        _def(ORG_NYL, "credit", "Credit POS A", "card", True, 2),
        _def(ORG_NYL, "credit_pos_b", "Credit POS B", "card", True, 3),
        _def(ORG_LUXE, "cash", "Cash", "cash", True, 0),
        _def(ORG_LUXE, "credit", "Credit", "card", True, 1),
        _def(ORG_LUXE, "external_payment", "External Payment", "other", True, 2),
    ])
    # THE ROWS. The NY row is the one the owner pasted. Every tenant carries the SAME shape of
    # custom tender amounts, so a leak would show rather than be impossible by seeding.
    fake_supabase.seed("commcalc.daily_closing", [
        _closing(ORG_NYL, "7710", "Manan Ali", 53.0, 543.23,
                 {"cash_pos_b": 96.0, "credit_pos_b": 427.45}),
        _closing(ORG_LUXE, "L-204", "Nadia", 400.0, 900.0, {"external_payment": 250.0}),
        _closing(ORG_HOUSE, "B-1115", "Rana", 120.0, 300.0, {"cash_pos_b": 77.0}),
        _closing(ORG_VZONE, "V-1", "Sam", 60.0, 80.0, {}),
    ])
    fake_supabase.seed("storeops.stores", [
        {"id": "s1", "org_id": ORG_NYL, "store_code": "7710", "address": "7710 Main St",
         "market": "NY", "is_active": True},
        {"id": "s2", "org_id": ORG_LUXE, "store_code": "L-204", "address": "L-204 Main St",
         "market": "Chicago", "is_active": True},
        {"id": "s3", "org_id": ORG_HOUSE, "store_code": "B-1115", "address": "B-1115 Main St",
         "market": "Brooklyn", "is_active": True},
        {"id": "s4", "org_id": ORG_VZONE, "store_code": "V-1", "address": "V-1 Main St",
         "market": "NJ", "is_active": True},
    ])
    fake_supabase.seed("storeops.tenants", [
        {"id": "t1", "org_id": ORG_NYL, "name": "NY LOGISTICS", "closing_mode": "per_rep"},
        {"id": "t2", "org_id": ORG_LUXE, "name": "Luxelink Wireless LLC", "closing_mode": "per_rep"},
        {"id": "t3", "org_id": ORG_HOUSE, "name": "Cellfonz R Us", "closing_mode": "per_rep"},
        {"id": "t4", "org_id": ORG_VZONE, "name": "Vzone", "closing_mode": "per_rep"},
    ])
    return app_module


def _store(client, org, store):
    r = client.get(f"{SUMMARY}?date={DAY}&org_id={org}")
    assert r.status_code == 200, r.text
    rows = [s for s in r.json()["stores"] if s.get("store_code") == store]
    assert rows, f"no store row for {store}: {r.json()}"
    return rows[0]


class TestTheOwnersRowThroughTheEndpoint:
    def test_total_store_cash_is_both_registers(self, wired, api_client):
        t = _store(api_client, ORG_NYL, "7710")["totals"]
        assert t["total_store_cash"] == 149.0            # was 53.00 — the reported defect

    def test_the_card_total_is_both_registers(self, wired, api_client):
        t = _store(api_client, ORG_NYL, "7710")["totals"]
        assert t["declared_card"] == 970.68              # was 543.23

    def test_the_breakdown_names_each_register_separately(self, wired, api_client):
        t = _store(api_client, ORG_NYL, "7710")["totals"]
        assert t["declared_cash_label"] == "Cash POS A $53.00 · Cash POS B $96.00"
        assert t["declared_card_label"] == "Credit POS A $543.23 · Credit POS B $427.45"

    def test_the_breakdown_rides_as_data_too_so_a_screen_can_render_it(self, wired, api_client):
        t = _store(api_client, ORG_NYL, "7710")["totals"]
        assert [(p["label"], p["amount"]) for p in t["declared_cash_parts"]] == \
            [("Cash POS A", 53.0), ("Cash POS B", 96.0)]

    def test_the_per_rep_row_carries_the_same_drawer(self, wired, api_client):
        rep = _store(api_client, ORG_NYL, "7710")["reps"][0]
        assert rep["_cash_split"]["total_cash"] == 149.0
        assert rep["_declared_legs"]["card"] == 970.68
        assert rep["_cash_label"] == "Cash POS A $53.00 · Cash POS B $96.00"

    def test_the_custom_tender_cell_still_shows_both_registers(self, wired, api_client):
        # The owner's second requirement: separately AND added up, not one instead of the other.
        rep = _store(api_client, ORG_NYL, "7710")["reps"][0]
        assert "Cash POS B: $96.00" in rep["_custom_tenders_display"]
        assert "Credit POS B: $427.45" in rep["_custom_tenders_display"]

    def test_total_collected_no_longer_drops_the_declared_extras(self, wired, api_client):
        t = _store(api_client, ORG_NYL, "7710")["totals"]
        assert t["total_collected"] == 1119.68           # 149.00 + 970.68

    def test_the_submissions_detail_table_agrees_to_the_cent(self, wired, api_client):
        r = api_client.get(f"{SUBMISSIONS}?date_from={DAY}&date_to={DAY}&org_id={ORG_NYL}")
        assert r.status_code == 200, r.text
        row = [x for x in r.json()["rows"] if x["employee_name"] == "Manan Ali"][0]
        assert (row["declared_cash"], row["declared_card"]) == (149.0, 970.68)
        assert row["declared_cash_label"] == "Cash POS A $53.00 · Cash POS B $96.00"


class TestEveryTenant:
    """Every feature is for every tenant, measured against each tenant's own declaration."""

    def test_a_tenant_that_declares_its_extra_tender_as_other_keeps_its_cash_unmoved(self, wired, api_client):
        t = _store(api_client, ORG_LUXE, "L-204")["totals"]
        assert t["total_store_cash"] == 400.0
        assert t["declared_other"] == 250.0

    def test_that_tenant_gets_no_breakdown_line_for_a_single_cash_register(self, wired, api_client):
        t = _store(api_client, ORG_LUXE, "L-204")["totals"]
        assert t["declared_cash_label"] == ""

    def test_a_tenant_that_declared_nothing_is_unchanged(self, wired, api_client):
        t = _store(api_client, ORG_HOUSE, "B-1115")["totals"]
        assert t["total_store_cash"] == 120.0            # NOT 197.00

    def test_and_says_so_rather_than_silently_dropping_the_money(self, wired, api_client):
        t = _store(api_client, ORG_HOUSE, "B-1115")["totals"]
        assert [p["key"] for p in t["undeclared_tenders"]] == ["cash_pos_b"]
        assert t["undeclared_tenders"][0]["amount"] == 77.0

    def test_a_tenant_with_no_extra_tenders_at_all_is_unchanged(self, wired, api_client):
        t = _store(api_client, ORG_VZONE, "V-1")["totals"]
        assert (t["total_store_cash"], t["declared_card"], t["undeclared_tenders"]) == (60.0, 80.0, [])

    @pytest.mark.parametrize("org,store", [(ORG_LUXE, "L-204"), (ORG_HOUSE, "B-1115"),
                                           (ORG_VZONE, "V-1")])
    def test_no_other_tenant_is_ever_told_a_register_label_it_did_not_declare(self, wired, api_client, org, store):
        # Cross-tenant leakage lives in a tenant-scoped read: NY LOGISTICS' words must not appear
        # anywhere in another tenant's payload, label or key.
        body = str(_store(api_client, org, store))
        assert "POS A" not in body and "POS B" not in body

    def test_a_tenants_rows_are_the_only_rows_in_its_own_response(self, wired, api_client):
        r = api_client.get(f"{SUMMARY}?date={DAY}&org_id={ORG_NYL}")
        assert {s.get("store_code") for s in r.json()["stores"]} == {"7710"}
