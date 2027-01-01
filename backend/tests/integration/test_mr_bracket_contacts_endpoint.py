"""Integration: Screen 5 — the contact list states the grain it can stand behind (§COMMCALC-145.5).

Real routing and the real endpoint body over the in-memory database double (docs/TESTING.md).

WHAT THESE COVER THAT THE UNIT TESTS CANNOT. That the GRAIN is chosen by which feed the company
actually holds, measured through the same declaration the residual watchdog reads; that a company
whose feed cannot name a line is told so in words on the same screen rather than getting a shorter
one; and that one company's lines never appear in another's list.

FOUR TENANT SHAPES, because a feature is for every tenant (owner directive 2026-10-30): a company
whose feed CAN name a line, one whose feed cannot, one that declared the bands but loaded no measured
file, and one that declared nothing at all.
"""
import pytest

ORG_SILENT = "00000000-0000-0000-0000-000000000001"
ORG_DECLARED = "854f6d7b-6590-4e4d-88ab-646f560d4f4c"          # feed cannot name a line
ORG_NO_FILE = "11111111-2222-3333-4444-555555555555"
ORG_PER_LINE = "22222222-3333-4444-5555-666666666666"          # feed CAN name a line
PATH = "/api/v1/commcalc/mr-bracket-contacts"

POLICIES = [
    {"id": "p1", "org_id": ORG_DECLARED, "carrier_id": None, "metric_key": "deep",
     "replenishments_required": 7, "lookback_months": 8, "window_months": 3,
     "min_activations": 15, "apply_offset_days": 14, "measured_at": "location", "sort_order": 1},
]
GRID = [
    {"id": "g1", "org_id": ORG_DECLARED, "store_size_key": "seven-to-twenty", "bracket": "Top",
     "min_rate": {"deep": 0.57}, "rung_pct": None},
    {"id": "g2", "org_id": ORG_DECLARED, "store_size_key": "seven-to-twenty", "bracket": "Middle",
     "min_rate": {"deep": 0.44}, "rung_pct": None},
    {"id": "g3", "org_id": ORG_DECLARED, "store_size_key": "seven-to-twenty", "bracket": "Bottom",
     "min_rate": {"deep": 0.0}, "rung_pct": None},
]


def _row(org, account, year, month, acts, **shares):
    r = {"id": f"{org[:4]}-{account}-{year}-{month}", "org_id": org, "carrier_id": None,
         "account_id": account, "location_label": f"Door {account}",
         "activation_year": year, "activation_month": month, "total_activations": acts}
    r.update({f"mr_{int(k[2:]):02d}": v for k, v in shares.items()})
    return r


#: Months 2-4 are the window of a quarter that has CLOSED and 5-7 the window of one still OPEN, so
#: these tests can tell "nobody to contact" from "the months have run out" instead of conflating them.
_WINDOW = (2, 3, 4, 5, 6, 7)
RETENTION = [_row(ORG_DECLARED, "A", 2026, m, 100, mr07=0.20, mr06=0.50, mr05=0.80, mr04=1.00)
             for m in _WINDOW]
PER_LINE_RETENTION = [_row(ORG_PER_LINE, "Z", 2026, m, 100,
                           mr07=0.20, mr06=0.50, mr05=0.80, mr04=1.00) for m in _WINDOW]

NO_FILE_POLICIES = [dict(p, id=f"nf-{p['id']}", org_id=ORG_NO_FILE) for p in POLICIES]
NO_FILE_GRID = [dict(g, id=f"nf-{g['id']}", org_id=ORG_NO_FILE) for g in GRID]
PER_LINE_POLICIES = [dict(p, id=f"pl-{p['id']}", org_id=ORG_PER_LINE) for p in POLICIES]
PER_LINE_GRID = [dict(g, id=f"pl-{g['id']}", org_id=ORG_PER_LINE) for g in GRID]

#: The company that CAN name a line holds the per-subscriber feed; the one that cannot holds only the
#: master-agent feeds. Nothing here names a carrier: the shape is a property of which data exists.
MI_ROWS = [{"id": "mi1", "org_id": ORG_PER_LINE, "phone_number": "5550000001", "period": "2026-11"}]
MA_ROWS = [{"id": "ma1", "org_id": ORG_DECLARED, "merchant_account_id": "A",
            "tx_date": "2026-11-20", "mrc_net_discount": 45.75}]


@pytest.fixture
def wired(monkeypatch, fake_supabase):
    monkeypatch.setattr("app.modules.commcalc.router.get_supabase", lambda: fake_supabase)
    fake_supabase.seed("commcalc.mr_bracket_policy",
                       POLICIES + NO_FILE_POLICIES + PER_LINE_POLICIES)
    fake_supabase.seed("commcalc.mr_bracket_grid", GRID + NO_FILE_GRID + PER_LINE_GRID)
    fake_supabase.seed("commcalc.raw_mr_retention", RETENTION + PER_LINE_RETENTION)
    fake_supabase.seed("commcalc.raw_mi", MI_ROWS)
    fake_supabase.seed("commcalc.raw_ma_commission", MA_ROWS)
    return fake_supabase


#: The quarter these tests plan for is one that is still OPEN. A closed quarter has no months left,
#: which is a true answer and a different one — `test_a_closed_quarter...` asserts that separately.
OPEN = {"year": 2027, "quarter": 1}


def _get(api_client, org, **params):
    r = api_client.get(PATH, params=dict(org_id=org, store_size_key="seven-to-twenty",
                                         **OPEN, **params))
    assert r.status_code == 200, r.text
    return r.json()


def test_the_route_is_registered(app_module):
    from app.core.path_redact import route_templates
    assert PATH in set(route_templates(app_module))


def test_a_company_whose_feed_cannot_name_a_line_gets_counts_and_the_reason(wired, api_client):
    body = _get(api_client, ORG_DECLARED, target_bracket="Top")
    assert body["grain"] == "per_depth"
    assert body["why_no_names"], "the reader needs the sentence, not an empty column"
    assert body["rows"] and body["payments"]


def test_a_company_whose_feed_can_name_a_line_gets_the_finer_grain_and_no_excuse(wired, api_client):
    body = _get(api_client, ORG_PER_LINE, target_bracket="Top")
    assert body["grain"] == "per_line"
    assert body["why_no_names"] == ""


def test_the_grain_is_the_same_answer_the_residual_watchdog_reads(wired, api_client):
    """Not a second derivation: the endpoint's grain must equal the declaration's own verdict."""
    from app.modules.commcalc import residual_gap as rg
    for org in (ORG_DECLARED, ORG_PER_LINE):
        shape = rg.evidence_shape(wired, org_id=org)
        assert _get(api_client, org, target_bracket="Top")["grain"] == (
            "per_line" if rg.shape_answers(shape) else "per_depth")


def test_every_row_says_what_backs_its_count(wired, api_client):
    rows = _get(api_client, ORG_DECLARED, target_bracket="Top")["rows"]
    assert all(r["evidence"] for r in rows if r["lines"])


def test_the_payments_agree_with_screen_four_for_the_same_band(wired, api_client):
    plan = api_client.get("/api/v1/commcalc/mr-bracket-plan",
                          params={"org_id": ORG_DECLARED, "store_size_key": "seven-to-twenty",
                                  "target_bracket": "Top", **OPEN}).json()
    body = _get(api_client, ORG_DECLARED, target_bracket="Top")
    assert body["payments"] == plan["totals"]["payments"]
    assert body["lines"] == plan["totals"]["lines"]


def test_one_companys_doors_never_appear_in_anothers_list(wired, api_client):
    mine = {r["location"] for r in _get(api_client, ORG_DECLARED, target_bracket="Top")["rows"]}
    theirs = {r["location"] for r in _get(api_client, ORG_PER_LINE, target_bracket="Top")["rows"]}
    assert mine and theirs and not (mine & theirs)


def test_the_bands_offered_are_the_tenants_own_words(wired, api_client):
    assert _get(api_client, ORG_DECLARED)["brackets_offered"] == ["Top", "Middle", "Bottom"]


def test_a_company_that_declared_the_bands_but_loaded_no_file_says_which_absence_it_is(
        wired, api_client):
    body = _get(api_client, ORG_NO_FILE, target_bracket="Top")
    assert body["rows"] == [] and body["notice"]
    assert body["payments"] is None, "zero here would read as 'nobody to contact'"


def test_a_company_that_declared_nothing_is_told_so_and_not_shown_anothers_bands(wired, api_client):
    body = _get(api_client, ORG_SILENT)
    assert body["rows"] == [] and body["brackets_offered"] == []
    assert body["notice"] or body["grain"]


def test_the_reason_there_are_no_names_is_given_even_when_nothing_else_can_be(wired, api_client):
    """Both absences can hold at once, and neither sentence stands in for the other."""
    body = _get(api_client, ORG_NO_FILE, target_bracket="Top")
    assert body["why_no_names"]


def test_an_undeclared_band_refuses_rather_than_listing_nobody(wired, api_client):
    body = _get(api_client, ORG_DECLARED, target_bracket="a band nobody declared")
    assert body["rows"] == []
    assert body["notice"]


def test_a_closed_quarter_says_the_months_have_run_out_rather_than_showing_nobody(
        wired, api_client):
    """A quarter whose last month has passed cannot be moved at any price, and that is not the same
    answer as a location already in the band. Both print zero; only one is an opportunity."""
    r = api_client.get(PATH, params={"org_id": ORG_DECLARED, "year": 2026, "quarter": 4,
                                     "store_size_key": "seven-to-twenty",
                                     "target_bracket": "Top"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["months_left"] == 0
    assert body["payments"] == 0
    assert body["rows"] and all(r["why"] for r in body["rows"])
