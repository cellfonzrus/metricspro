"""Integration: Screen 1 serves EVERY tenant from its OWN declarations (index §COMMCALC-145).

Real routing and the real endpoint body, over the in-memory database double (docs/TESTING.md — there
is no staging Supabase). What these cover that the unit tests cannot: that the endpoint asks the
org's own question at all, that a tenant which declared nothing is TOLD so rather than shown an empty
grid, and that one tenant's thresholds can never be reached from another tenant's request.

OWNER ASK 2027-01-01: *"the bracket grid be shown on top of the page for thr user to understand ...
the grid could be customizable with admin rights ... nothing should be random"*.

TWO TENANTS OF DIFFERENT SHAPES, because a feature is for every tenant (owner directive 2026-10-30):
one that has declared a bracket rule and a grid, and one that has declared nothing. The second is
the case that hides — an empty grid and "we are in no bracket" look identical on a page, and zero is
a plausible-looking answer, so the test asserts the words as well as the emptiness.

CROSS-TENANT VOCABULARY IS THE POINT OF `test_one_tenants_grid_is_never_reachable...`: the thresholds
and the size-band names are a tenant's own contract, and the 2026-10-30 directive bans a default
with another tenant's words behind it.
"""
import pytest

ORG_SILENT = "00000000-0000-0000-0000-000000000001"
# NOT a credential: the live org id other test modules already pin. Deliberately not named with
# "key" in it — a constant called ORG_KEYED made the secret scan read the UUID as an API key.
ORG_DECLARED = "854f6d7b-6590-4e4d-88ab-646f560d4f4c"
PATH = "/api/v1/commcalc/mr-bracket-grid"

# One tenant's rule, in its own vocabulary. Every number here is this fixture's, not the platform's.
POLICIES = [
    {"id": "p1", "org_id": ORG_DECLARED, "carrier_id": None, "metric_key": "7mr",
     "replenishments_required": 7, "lookback_months": 8, "window_months": 3,
     "min_activations": 15, "apply_offset_days": 14, "measured_at": "location", "sort_order": 1},
    {"id": "p2", "org_id": ORG_DECLARED, "carrier_id": None, "metric_key": "4mr",
     "replenishments_required": 4, "lookback_months": 5, "window_months": 3,
     "min_activations": 15, "apply_offset_days": 14, "measured_at": "location", "sort_order": 2},
]
GRID = [
    {"id": "g1", "org_id": ORG_DECLARED, "store_size_key": "seven-to-twenty", "bracket": "Top",
     "min_rate": {"7mr": 0.57, "4mr": 0.80}, "rung_pct": None},
    {"id": "g2", "org_id": ORG_DECLARED, "store_size_key": "seven-to-twenty", "bracket": "Middle",
     "min_rate": {"7mr": 0.44, "4mr": 0.69}, "rung_pct": None},
    {"id": "g3", "org_id": ORG_DECLARED, "store_size_key": "seven-to-twenty", "bracket": "Bottom",
     "min_rate": {"7mr": 0.0, "4mr": 0.0}, "rung_pct": None},
]


@pytest.fixture
def wired(monkeypatch, fake_supabase):
    monkeypatch.setattr("app.modules.commcalc.router.get_supabase", lambda: fake_supabase)
    fake_supabase.seed("commcalc.mr_bracket_policy", POLICIES)
    fake_supabase.seed("commcalc.mr_bracket_grid", GRID)
    return fake_supabase


def test_the_route_is_registered(app_module):
    from app.core.path_redact import route_templates
    assert PATH in set(route_templates(app_module))


def test_a_tenant_that_declared_a_rule_is_answered_from_its_own_rows(wired, api_client):
    r = api_client.get(PATH, params={"org_id": ORG_DECLARED, "year": 2026, "quarter": 4})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["notice"] == ""
    assert [p["metric_key"] for p in body["policies"]] == ["7mr", "4mr"]
    assert [g["bracket"] for g in body["grid"]] == ["Top", "Middle", "Bottom"]
    assert body["store_sizes"] == ["seven-to-twenty"]


def test_the_calendar_is_derived_from_the_declaration_and_not_from_the_code(wired, api_client):
    body = api_client.get(PATH, params={"org_id": ORG_DECLARED, "year": 2026, "quarter": 4,
                                        "quarters": 1}).json()
    q = body["calendar"][0]
    assert (q["year"], q["quarter"]) == (2026, 4)
    assert q["starts"] == "2026-10-01" and q["ends"] == "2026-12-31"
    # 14 declared days after the quarter ends — the fixture's offset, not a constant in the code.
    assert q["applies_from"] == "2027-01-14"
    assert [w["metric_key"] for w in q["windows"]] == ["7mr", "4mr"]
    assert q["windows"][0]["months"] == [{"year": 2026, "month": 2}, {"year": 2026, "month": 3},
                                         {"year": 2026, "month": 4}]


def test_the_calendar_walks_forward_as_many_quarters_as_asked(wired, api_client):
    body = api_client.get(PATH, params={"org_id": ORG_DECLARED, "year": 2026, "quarter": 4,
                                        "quarters": 4}).json()
    assert [(q["year"], q["quarter"]) for q in body["calendar"]] \
        == [[2026, 4], [2027, 1], [2027, 2], [2027, 3]] \
        or [(q["year"], q["quarter"]) for q in body["calendar"]] \
        == [(2026, 4), (2027, 1), (2027, 2), (2027, 3)]


def test_a_tenant_that_declared_nothing_is_told_so_and_shown_no_grid(wired, api_client):
    """THE CASE THAT HIDES. An empty grid and "we are in no bracket" read the same on a page."""
    body = api_client.get(PATH, params={"org_id": ORG_SILENT}).json()
    assert body["grid"] == [] and body["policies"] == []
    assert body["calendar"] == []
    assert "declared" in body["notice"].lower()
    assert "house default" in body["notice"].lower()


def test_one_tenants_grid_is_never_reachable_from_anothers_request(wired, api_client):
    """A size band and a threshold are a tenant's own words; neither may leak into another's read."""
    silent = api_client.get(PATH, params={"org_id": ORG_SILENT}).json()
    declared = api_client.get(PATH, params={"org_id": ORG_DECLARED}).json()
    assert silent["store_sizes"] == []
    assert "seven-to-twenty" not in str(silent)
    assert declared["store_sizes"] == ["seven-to-twenty"]
    assert all(g["org_id"] == ORG_DECLARED for g in declared["grid"])


def test_the_store_size_offered_comes_from_the_tenants_own_grid(wired, api_client):
    body = api_client.get(PATH, params={"org_id": ORG_DECLARED}).json()
    assert body["store_size_key"] == "seven-to-twenty"


def test_the_worked_example_is_absent_and_says_why_rather_than_being_invented(wired, api_client):
    """No feed loaded here carries per-location replenishment counts; the page states that."""
    body = api_client.get(PATH, params={"org_id": ORG_DECLARED}).json()
    assert body["example"] is None
    assert body["example_notice"]
    assert "estimated" in body["example_notice"].lower()


def test_the_endpoint_books_nothing(wired, api_client):
    before = len(wired.rows("commcalc.mr_bracket_grid"))
    api_client.get(PATH, params={"org_id": ORG_DECLARED})
    assert len(wired.rows("commcalc.mr_bracket_grid")) == before
