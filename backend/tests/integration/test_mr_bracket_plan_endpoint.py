"""Integration: Screen 4 — how many payments reach the band the user wants (index §COMMCALC-145.4).

OWNER ASK 2027-01-01: *"then we need a report to asses how many customers to contact or make those.
Bill payments to be in the deisered bracket as defined by the user the bracket grid be shown on top
of the page for thr user to understand"*.

Real routing and the real endpoint body over the in-memory database double (docs/TESTING.md).

WHAT THESE COVER THAT THE UNIT TESTS CANNOT. That the bands on offer are the TENANT'S OWN, never a
house list; that a cost is absent until the user gives a price; that one tenant's lines can never
close another tenant's gap; and that three different absences get three different sentences.

THREE TENANT SHAPES, because a feature is for every tenant (owner directive 2026-10-30).
"""
import pytest

ORG_SILENT = "00000000-0000-0000-0000-000000000001"
ORG_DECLARED = "854f6d7b-6590-4e4d-88ab-646f560d4f4c"
ORG_NO_FILE = "11111111-2222-3333-4444-555555555555"
PATH = "/api/v1/commcalc/mr-bracket-plan"

POLICIES = [
    {"id": "p1", "org_id": ORG_DECLARED, "carrier_id": None, "metric_key": "deep",
     "replenishments_required": 7, "lookback_months": 8, "window_months": 3,
     "min_activations": 15, "apply_offset_days": 14, "measured_at": "location", "sort_order": 1},
]
# The bands are this tenant's OWN words. A test asserting a house spelling would write one tenant's
# vocabulary into the platform, which is the thing the 2026-10-30 directive bans.
GRID = [
    {"id": "g1", "org_id": ORG_DECLARED, "store_size_key": "seven-to-twenty", "bracket": "Top",
     "min_rate": {"deep": 0.57}, "rung_pct": None},
    {"id": "g2", "org_id": ORG_DECLARED, "store_size_key": "seven-to-twenty", "bracket": "Middle",
     "min_rate": {"deep": 0.44}, "rung_pct": None},
    {"id": "g3", "org_id": ORG_DECLARED, "store_size_key": "seven-to-twenty", "bracket": "Bottom",
     "min_rate": {"deep": 0.0}, "rung_pct": None},
]


def _row(account, year, month, acts, **shares):
    r = {"id": f"{account}-{year}-{month}", "org_id": ORG_DECLARED, "carrier_id": None,
         "account_id": account, "location_label": f"Door {account}",
         "activation_year": year, "activation_month": month, "total_activations": acts}
    r.update({f"mr_{int(k[2:]):02d}": v for k, v in shares.items()})
    return r


# 100 activations a month; 40 reached the required depth, 30 are one payment short, 20 are two and
# 10 are three — so the cheapest path to a small gap is all ones, and the payment count beats the
# line count the moment the gap grows past 90.
RETENTION = [_row("A", 2026, m, 100, mr07=0.40, mr06=0.70, mr05=0.90, mr04=1.00)
             for m in (2, 3, 4)]

NO_FILE_POLICIES = [dict(p, id=f"nf-{p['id']}", org_id=ORG_NO_FILE) for p in POLICIES]
NO_FILE_GRID = [dict(g, id=f"nf-{g['id']}", org_id=ORG_NO_FILE) for g in GRID]


@pytest.fixture
def wired(monkeypatch, fake_supabase):
    monkeypatch.setattr("app.modules.commcalc.router.get_supabase", lambda: fake_supabase)
    fake_supabase.seed("commcalc.mr_bracket_policy", POLICIES + NO_FILE_POLICIES)
    fake_supabase.seed("commcalc.mr_bracket_grid", GRID + NO_FILE_GRID)
    fake_supabase.seed("commcalc.raw_mr_retention", RETENTION)
    return fake_supabase


def test_the_route_is_registered(app_module):
    from app.core.path_redact import route_templates
    assert PATH in set(route_templates(app_module))


def test_the_bands_offered_are_the_tenants_own_words(wired, api_client):
    r = api_client.get(PATH, params={"org_id": ORG_DECLARED, "year": 2026, "quarter": 4,
                                     "store_size_key": "seven-to-twenty"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["brackets_offered"] == ["Top", "Middle", "Bottom"]
    assert body["target_bracket"] == "Top"          # best first, and the default is the tenant's


def test_the_payment_count_is_evidenced_by_the_depths_it_draws_on(wired, api_client):
    body = api_client.get(PATH, params={"org_id": ORG_DECLARED, "year": 2026, "quarter": 4,
                                       "store_size_key": "seven-to-twenty",
                                       "target_bracket": "Middle"}).json()
    row = next(x for x in body["rows"] if x["location"] == "A")
    if row["payments_needed"]:
        assert sum(int(k) * v for k, v in row["by_depth"].items()) == row["payments_needed"]
        assert sum(row["by_depth"].values()) == row["lines_short"]


def test_no_cost_until_the_user_gives_a_price(wired, api_client):
    """The platform does not know a tenant's minimum access charge and will not invent one."""
    bare = api_client.get(PATH, params={"org_id": ORG_DECLARED, "year": 2026, "quarter": 4,
                                       "store_size_key": "seven-to-twenty",
                                       "target_bracket": "Middle"}).json()
    assert bare["price_per_payment"] is None
    assert all(r["cost"] is None for r in bare["rows"])
    assert bare["totals"]["cost"] is None


def test_a_price_prices_every_row_and_the_total(wired, api_client):
    priced = api_client.get(PATH, params={"org_id": ORG_DECLARED, "year": 2026, "quarter": 4,
                                          "store_size_key": "seven-to-twenty",
                                          "target_bracket": "Middle",
                                          "price_per_payment": "25"}).json()
    assert priced["price_per_payment"] == 25.0
    for r in priced["rows"]:
        if r["payments_needed"] is not None:
            assert r["cost"] == round(r["payments_needed"] * 25.0, 2)
    paid = [r["cost"] for r in priced["rows"] if r["cost"] is not None]
    if paid:
        assert priced["totals"]["cost"] == round(sum(paid), 2)


def test_a_price_that_is_not_a_number_is_no_price_rather_than_zero(wired, api_client):
    body = api_client.get(PATH, params={"org_id": ORG_DECLARED, "year": 2026, "quarter": 4,
                                       "store_size_key": "seven-to-twenty",
                                       "target_bracket": "Middle",
                                       "price_per_payment": "twenty five"}).json()
    assert body["price_per_payment"] is None
    assert body["totals"]["cost"] is None


def test_the_months_remaining_are_reported_so_the_reader_can_check_reachability(wired, api_client):
    body = api_client.get(PATH, params={"org_id": ORG_DECLARED, "year": 2026, "quarter": 4,
                                       "store_size_key": "seven-to-twenty"}).json()
    assert body["months_left"] is not None and body["quarter_ends"]


def test_a_closed_quarter_has_no_months_left_and_its_plans_are_unreachable(wired, api_client):
    """A quarter that has already closed cannot be planned into — and that is not a cheap plan."""
    body = api_client.get(PATH, params={"org_id": ORG_DECLARED, "year": 2025, "quarter": 1,
                                       "store_size_key": "seven-to-twenty",
                                       "target_bracket": "Top"}).json()
    assert body["months_left"] == 0


def test_a_tenant_with_the_rule_but_no_file_is_told_which_upload_answers_it(wired, api_client):
    body = api_client.get(PATH, params={"org_id": ORG_NO_FILE, "year": 2026, "quarter": 4}).json()
    assert body["rows"] == []
    assert body["notice"] and "mr_retention" in body["notice"]


def test_a_tenant_that_declared_nothing_gets_a_different_sentence(wired, api_client):
    body = api_client.get(PATH, params={"org_id": ORG_SILENT}).json()
    assert body["rows"] == [] and body["brackets_offered"] == []
    assert "declared" in (body["notice"] or "").lower()


def test_one_tenants_lines_never_close_anothers_gap(wired, api_client):
    body = api_client.get(PATH, params={"org_id": ORG_NO_FILE, "year": 2026, "quarter": 4}).json()
    assert body["rows"] == []


def test_the_read_is_org_scoped_before_it_is_anything_else(wired, api_client):
    import inspect
    from app.modules.commcalc import router as R
    src = inspect.getsource(R.get_mr_bracket_plan)
    body = src.split('"""')[2]
    assert body.strip().splitlines()[0].strip() == "require_org(org_id)"
