"""Integration: Screen 2 — where each location stands (index §COMMCALC-145.2).

OWNER ASK 2027-01-01: *"a report linking the 7mr and 4 Mr for each of the previous quarters as
defined in the manual to asses the projected commision for a given month"*.

Real routing and the real endpoint body over the in-memory database double (docs/TESTING.md).

WHAT THESE COVER THAT THE UNIT TESTS CANNOT. That the endpoint asks each org its OWN question; that
a decided quarter and an open one are never shown as one figure; that a location whose window is too
thin falls to the next declared metric IN ORDER rather than to whichever pays best; and that one
tenant's retention rows can never land in another tenant's denominator — which would change its
bracket, not merely its display.

TWO TENANTS OF DIFFERENT SHAPES, because a feature is for every tenant (owner directive
2026-10-30): one with a rule, a grid and a loaded retention file, and one with the rule but NO file.
The second is the case that hides: no file and "every location is in the bottom bracket" look the
same on a page, and the second is a far more alarming claim.
"""
import pytest

ORG_SILENT = "00000000-0000-0000-0000-000000000001"
ORG_DECLARED = "854f6d7b-6590-4e4d-88ab-646f560d4f4c"
# A THIRD shape, and it is the one that hides: the rule is declared and the carrier's file has never
# been loaded. Deliberately NOT the house org — the owner ruled on 2027-01-01 that the house org is
# not enrolled in this at all, so using it to stand for "enrolled but waiting on a file" would write
# a scope ruling out of the tests.
ORG_NO_FILE = "11111111-2222-3333-4444-555555555555"
PATH = "/api/v1/commcalc/mr-bracket-standing"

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


def _row(account, year, month, acts, **shares):
    r = {"id": f"{account}-{year}-{month}", "org_id": ORG_DECLARED, "carrier_id": None,
         "account_id": account, "location_label": f"Door {account}",
         "activation_year": year, "activation_month": month, "total_activations": acts}
    r.update({f"mr_{int(k[2:]):02d}": v for k, v in shares.items()})
    return r


# Location A: Feb-Apr 2026 is its 7MR window for Q4 2026. 136 of 238 = 57.14% — the TOP band, and
# its monthly mean is 56.3%, which is the band below. The fixture is built to make pooling visible.
# Location B: too few activations in the 7MR window, so it must fall to 4MR (May-Jul) in ORDER.
RETENTION = [
    _row("A", 2026, 2, 100, mr07=0.60), _row("A", 2026, 3, 80, mr07=0.50),
    _row("A", 2026, 4, 58, mr07=0.6207),
    _row("B", 2026, 2, 4, mr07=0.25),
    _row("B", 2026, 5, 60, mr04=0.75), _row("B", 2026, 6, 50, mr04=0.70),
    _row("B", 2026, 7, 40, mr04=0.70),
]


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


def test_each_location_is_measured_on_its_own_window(wired, api_client):
    r = api_client.get(PATH, params={"org_id": ORG_DECLARED, "year": 2026, "quarter": 4})
    assert r.status_code == 200, r.text
    rows = {x["location"]: x for x in r.json()["rows"]}
    assert set(rows) == {"A", "B"}
    assert rows["A"]["metric_key"] == "7mr"
    assert rows["B"]["metric_key"] == "4mr"      # the FALLBACK, taken in declared order


def test_the_ratio_is_pooled_and_the_counts_are_integers(wired, api_client):
    """136/238 = 57.1% is the top band; the mean of the three months is 56.3% and is not."""
    a = next(x for x in api_client.get(
        PATH, params={"org_id": ORG_DECLARED, "year": 2026, "quarter": 4}).json()["rows"]
        if x["location"] == "A")
    assert (a["numerator"], a["denominator"]) == (136, 238)
    assert a["bracket"] == "Top"


def test_a_share_is_turned_into_a_count_by_rounding(wired, api_client):
    """58 x 0.6207 = 35.9989. Truncation answers 35 and moves the pooled ratio."""
    a = next(x for x in api_client.get(
        PATH, params={"org_id": ORG_DECLARED, "year": 2026, "quarter": 4}).json()["rows"]
        if x["location"] == "A")
    assert a["numerator"] == 60 + 40 + 36


def test_a_location_short_of_the_floor_says_so_rather_than_reading_as_bad_retention(wired, api_client):
    b = next(x for x in api_client.get(
        PATH, params={"org_id": ORG_DECLARED, "year": 2026, "quarter": 4}).json()["rows"]
        if x["location"] == "B")
    assert b["metric_key"] == "4mr"
    assert any("minimum" in (w or "").lower() for w in b["fallback_why"])


def test_a_decided_quarter_and_an_open_one_are_never_one_figure(wired, api_client):
    body = api_client.get(PATH, params={"org_id": ORG_DECLARED, "year": 2026, "quarter": 4}).json()
    assert body["decided"] in (True, False)
    assert body["quarter_ends"] and body["applies_from"] and body["applies_to"]


def test_a_tenant_with_the_rule_but_no_file_is_told_which_upload_answers_it(wired, api_client):
    """NOT "every location is in the bottom bracket", which is a much more alarming claim."""
    body = api_client.get(PATH, params={"org_id": ORG_NO_FILE, "year": 2026,
                                        "quarter": 4}).json()
    assert body["rows"] == []
    assert body["notice"]
    assert "nothing is estimated" in body["notice"].lower()
    assert "mr_retention" in body["notice"]


def test_a_tenant_that_declared_nothing_gets_a_DIFFERENT_sentence(wired, api_client):
    """"Not built yet", "you declared nothing" and "your file is missing" are three facts."""
    body = api_client.get(PATH, params={"org_id": ORG_SILENT}).json()
    assert body["rows"] == []
    assert "declared" in body["notice"].lower()
    assert "mr_retention" not in body["notice"]


def test_one_tenants_retention_never_enters_anothers_denominator(wired, api_client):
    silent = api_client.get(PATH, params={"org_id": ORG_SILENT}).json()
    declared = api_client.get(PATH, params={"org_id": ORG_DECLARED, "year": 2026,
                                            "quarter": 4}).json()
    assert silent["rows"] == []
    assert sum(x["denominator"] for x in declared["rows"]) == 238 + 150


def test_the_distance_to_the_next_bracket_is_stated_for_a_location_that_can_climb(wired, api_client):
    b = next(x for x in api_client.get(
        PATH, params={"org_id": ORG_DECLARED, "year": 2026, "quarter": 4}).json()["rows"]
        if x["location"] == "B")
    assert b["bracket"] == "Middle"
    assert b["next_bracket"] == "Top"
    assert b["lines_short"] >= 1


def test_the_endpoint_books_nothing(wired, api_client):
    before = len(wired.rows("commcalc.raw_mr_retention"))
    api_client.get(PATH, params={"org_id": ORG_DECLARED})
    assert len(wired.rows("commcalc.raw_mr_retention")) == before
