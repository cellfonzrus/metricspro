"""Integration: the bracket rule and grid are declarable, by administrators, against each tenant's
own vocabulary (§COMMCALC-147).

Real routing and the real endpoint bodies over the in-memory database double (docs/TESTING.md).

WHAT THESE COVER THAT THE UNIT TESTS AND THE LOCK CANNOT. That the gate is the API's and not the
browser's; that a floor against a metric this org has no rule for is REFUSED with the declared ones
named; that one tenant cannot reach another's rows; and that the editor's own shape is served by
Screen 1's read rather than by a second endpoint.

THREE TENANT SHAPES, because a feature is for every tenant (owner directive 2026-10-30): an org with
a rule and bands declared, one with a rule and no bands yet, and one that has declared nothing.
"""
import pytest

ORG_DECLARED = "854f6d7b-6590-4e4d-88ab-646f560d4f4c"
ORG_RULE_ONLY = "11111111-2222-3333-4444-555555555555"
ORG_SILENT = "22222222-3333-4444-5555-666666666666"
READ = "/api/v1/commcalc/mr-bracket-grid"
POLICY = "/api/v1/commcalc/mr-bracket-policy"
BAND = "/api/v1/commcalc/mr-bracket-grid-row"

POLICIES = [
    {"id": "p1", "org_id": ORG_DECLARED, "carrier_id": None, "metric_key": "deep",
     "sort_order": 1, "replenishments_required": 7, "lookback_months": 8, "window_months": 3,
     "min_activations": 15, "apply_offset_days": 14, "measured_at": "location",
     "effective_date": "2026-11-20"},
    {"id": "p2", "org_id": ORG_DECLARED, "carrier_id": None, "metric_key": "shallow",
     "sort_order": 2, "replenishments_required": 4, "lookback_months": 5, "window_months": 3,
     "min_activations": 15, "apply_offset_days": 14, "measured_at": "location",
     "effective_date": "2026-11-20"},
    {"id": "p3", "org_id": ORG_RULE_ONLY, "carrier_id": None, "metric_key": "other",
     "sort_order": 1, "replenishments_required": 6, "lookback_months": 7, "window_months": 3,
     "min_activations": 10, "apply_offset_days": 0, "measured_at": "location",
     "effective_date": "2026-11-20"},
]
GRID = [
    {"id": "g1", "org_id": ORG_DECLARED, "carrier_id": None, "store_size_key": "seven-to-twenty",
     "bracket": "Top", "min_rate": {"deep": 0.57}, "rung_pct": {},
     "effective_date": "2026-11-20"},
]

#: An administrator, and a signed-in person who is not one. The gate resolves a caller from the
#: token; these stand in for that resolution so the REAL grant rule is what the tests exercise.
ADMIN = {"role": "admin", "perms": {}}
PLAIN = {"role": "employee", "perms": {}}


@pytest.fixture
def wired(monkeypatch, fake_supabase):
    monkeypatch.setattr("app.modules.commcalc.router.get_supabase", lambda: fake_supabase)
    fake_supabase.seed("commcalc.mr_bracket_policy", list(POLICIES))
    fake_supabase.seed("commcalc.mr_bracket_grid", list(GRID))
    fake_supabase.seed("commcalc.raw_mr_retention", [])
    return fake_supabase


@pytest.fixture
def as_admin(monkeypatch):
    monkeypatch.setattr("app.modules.account.report_gates._resolve_caller_safe",
                        lambda _auth: ADMIN)


@pytest.fixture
def as_plain(monkeypatch):
    monkeypatch.setattr("app.modules.account.report_gates._resolve_caller_safe",
                        lambda _auth: PLAIN)


def _read(api_client, org):
    r = api_client.get(READ, params={"org_id": org})
    assert r.status_code == 200, r.text
    return r.json()


def test_the_four_write_routes_are_registered(app_module):
    from app.core.path_redact import route_templates
    paths = set(route_templates(app_module))
    assert POLICY in paths and BAND in paths
    assert POLICY + "/{row_id}" in paths and BAND + "/{row_id}" in paths


def test_the_editor_has_no_endpoint_of_its_own(app_module):
    """The editor reads through Screen 1. A second read of these two tables would be a second answer
    to one question, and the day a column is added only one of them would grow."""
    from app.core.path_redact import route_templates
    assert not [t for t in route_templates(app_module)
                if "mr-bracket" in t and "setup" in t]


def test_screen_one_serves_the_editors_shape(wired, api_client, as_admin):
    ed = _read(api_client, ORG_DECLARED)["editor"]
    assert ed["may_declare"] is True
    assert ed["columns"] == ["deep", "shallow"], "the tenant's own metrics, in its declared order"
    assert ed["policy_fields"] and ed["grid_fields"]


def test_a_caller_without_the_grant_is_told_so_and_is_not_shown_a_blank_screen(
        wired, api_client, as_plain):
    ed = _read(api_client, ORG_DECLARED)["editor"]
    assert ed["may_declare"] is False
    assert ed["locked_note"], "the reader needs the sentence, not an empty page"


def test_an_org_that_declared_nothing_is_offered_no_columns(wired, api_client, as_admin):
    ed = _read(api_client, ORG_SILENT)["editor"]
    assert ed["columns"] == []
    assert ed["no_policy_note"], "and the screen says which declaration comes first"


def test_one_tenants_vocabulary_never_appears_in_anothers_editor(wired, api_client, as_admin):
    assert _read(api_client, ORG_RULE_ONLY)["editor"]["columns"] == ["other"]
    assert _read(api_client, ORG_DECLARED)["editor"]["columns"] == ["deep", "shallow"]


def test_the_api_refuses_a_write_from_a_caller_without_the_grant(wired, api_client, as_plain):
    """The button is a courtesy; this is the control."""
    r = api_client.post(POLICY, params={"org_id": ORG_DECLARED},
                        json={"metric_key": "x", "replenishments_required": 7,
                              "lookback_months": 8, "effective_date": "2027-01-01"})
    assert r.status_code == 403, r.text


def test_the_api_refuses_a_delete_from_a_caller_without_the_grant(wired, api_client, as_plain):
    r = api_client.delete(POLICY + "/p1", params={"org_id": ORG_DECLARED})
    assert r.status_code == 403, r.text


def test_an_administrator_can_declare_a_rule(wired, api_client, as_admin):
    r = api_client.post(POLICY, params={"org_id": ORG_SILENT},
                        json={"metric_key": "fresh", "sort_order": 1,
                              "replenishments_required": 7, "lookback_months": 8,
                              "window_months": 3, "min_activations": 15,
                              "apply_offset_days": 14, "measured_at": "location",
                              "effective_date": "2027-01-01"})
    assert r.status_code == 200, r.text
    assert _read(api_client, ORG_SILENT)["editor"]["columns"] == ["fresh"]


def test_a_rule_with_no_metric_is_refused_rather_than_stored_nameless(wired, api_client, as_admin):
    r = api_client.post(POLICY, params={"org_id": ORG_SILENT},
                        json={"replenishments_required": 7, "lookback_months": 8,
                              "effective_date": "2027-01-01"})
    assert r.status_code == 400 and "metric_key" in r.text


def test_a_rule_with_no_window_counts_is_refused_because_nothing_here_has_a_house_default(
        wired, api_client, as_admin):
    r = api_client.post(POLICY, params={"org_id": ORG_SILENT},
                        json={"metric_key": "fresh", "effective_date": "2027-01-01"})
    assert r.status_code == 400 and "replenishments_required" in r.text


def test_a_rule_with_an_unknown_measured_at_is_refused_before_the_database_refuses_it(
        wired, api_client, as_admin):
    r = api_client.post(POLICY, params={"org_id": ORG_SILENT},
                        json={"metric_key": "fresh", "replenishments_required": 7,
                              "lookback_months": 8, "effective_date": "2027-01-01",
                              "measured_at": "somewhere-else"})
    assert r.status_code == 400 and "measured_at" in r.text


def test_a_band_before_any_rule_is_refused_and_says_the_rule_comes_first(
        wired, api_client, as_admin):
    r = api_client.post(BAND, params={"org_id": ORG_SILENT},
                        json={"store_size_key": "s", "bracket": "Top",
                              "min_rate": {"anything": 0.5}, "effective_date": "2027-01-01"})
    assert r.status_code == 400
    assert "rule" in r.text.lower()


def test_a_floor_against_an_undeclared_metric_is_refused_and_the_declared_ones_are_named(
        wired, api_client, as_admin):
    """The defect: a floor stored against a metric nothing reads looks declared and does nothing."""
    r = api_client.post(BAND, params={"org_id": ORG_DECLARED},
                        json={"store_size_key": "seven-to-twenty", "bracket": "Middle",
                              "min_rate": {"not-a-metric": 0.44}, "effective_date": "2027-01-01"})
    assert r.status_code == 400
    assert "deep" in r.text and "shallow" in r.text


def test_a_band_with_no_floor_is_refused(wired, api_client, as_admin):
    r = api_client.post(BAND, params={"org_id": ORG_DECLARED},
                        json={"store_size_key": "seven-to-twenty", "bracket": "Middle",
                              "min_rate": {}, "effective_date": "2027-01-01"})
    assert r.status_code == 400 and "min_rate" in r.text


def test_a_band_naming_a_declared_metric_is_stored_and_reaches_the_read(
        wired, api_client, as_admin):
    r = api_client.post(BAND, params={"org_id": ORG_DECLARED},
                        json={"store_size_key": "seven-to-twenty", "bracket": "Middle",
                              "min_rate": {"deep": 0.44}, "rung_pct": {},
                              "effective_date": "2027-01-01"})
    assert r.status_code == 200, r.text
    bands = {g["bracket"] for g in _read(api_client, ORG_DECLARED)["grid"]}
    assert "Middle" in bands


def test_an_org_id_in_the_payload_is_ignored_so_no_tenant_writes_into_anothers_grid(
        wired, api_client, as_admin):
    api_client.post(POLICY, params={"org_id": ORG_SILENT},
                    json={"org_id": ORG_DECLARED, "metric_key": "planted",
                          "replenishments_required": 7, "lookback_months": 8,
                          "effective_date": "2027-01-01"})
    assert "planted" not in _read(api_client, ORG_DECLARED)["editor"]["columns"]


def test_a_delete_cannot_reach_another_tenants_row_by_guessing_its_id(
        wired, api_client, as_admin):
    r = api_client.delete(BAND + "/g1", params={"org_id": ORG_SILENT})
    assert r.status_code == 200, r.text
    assert [g for g in _read(api_client, ORG_DECLARED)["grid"] if g["id"] == "g1"], \
        "another org's delete must not have removed it"


def test_an_administrator_can_withdraw_their_own_band(wired, api_client, as_admin):
    r = api_client.delete(BAND + "/g1", params={"org_id": ORG_DECLARED})
    assert r.status_code == 200, r.text
    assert not [g for g in _read(api_client, ORG_DECLARED)["grid"] if g["id"] == "g1"]
