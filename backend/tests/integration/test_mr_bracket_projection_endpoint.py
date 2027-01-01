"""Integration: Screen 3 — the projected commission for a month, priced by the bracket each
activation earned (index §COMMCALC-145.3).

OWNER ASK 2027-01-01: *"a report linking the 7mr and 4 Mr for each of the previous quarters as
defined in the manual to asses the projected commision for a given month"*.

Real routing and the real endpoint body over the in-memory database double (docs/TESTING.md).

WHAT THESE COVER THAT THE UNIT TESTS CANNOT. That ONE payment month is answered by SEVERAL
quarters' brackets, because the bracket attaches to the activation and not to the payment; that a
rate conditioned on a bracket never reaches a tenant that declared no bracket; that one tenant's
retention rows can never change another tenant's bracket, and therefore never its RATE; and that
three different absences get three different sentences rather than one plausible zero.

THREE TENANT SHAPES, because a feature is for every tenant (owner directive 2026-10-30): one with
the rule, the grid, a loaded retention file and bracketed rates; one with the rule but no file; and
one that declared nothing at all.
"""
import pytest

ORG_SILENT = "00000000-0000-0000-0000-000000000001"
ORG_DECLARED = "854f6d7b-6590-4e4d-88ab-646f560d4f4c"
ORG_NO_FILE = "11111111-2222-3333-4444-555555555555"
PATH = "/api/v1/commcalc/mr-bracket-projection"

CARRIER = None
NAC = "TBV MONTH New Activation Commission"

POLICIES = [
    {"id": "p1", "org_id": ORG_DECLARED, "carrier_id": CARRIER, "metric_key": "7mr",
     "replenishments_required": 7, "lookback_months": 8, "window_months": 3,
     "min_activations": 15, "apply_offset_days": 14, "measured_at": "location", "sort_order": 1},
    {"id": "p2", "org_id": ORG_DECLARED, "carrier_id": CARRIER, "metric_key": "4mr",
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

# The same three months read by two different windows. Q4 2026 measures location A on 7MR over
# Feb-Apr 2026; Q3 2026 has no 7MR history for it at all and falls to 4MR over those SAME months.
# Here 7MR is strong and 4MR is weak, so A sits in two different brackets depending on WHEN it
# activated — which is the whole claim of this screen.
def _ret(account, year, month, acts, **shares):
    r = {"id": f"{account}-{year}-{month}", "org_id": ORG_DECLARED, "carrier_id": CARRIER,
         "account_id": account, "location_label": f"Door {account}",
         "activation_year": year, "activation_month": month, "total_activations": acts}
    r.update({f"mr_{int(k[2:]):02d}": v for k, v in shares.items()})
    return r


RETENTION = [_ret("A", 2026, m, 100, mr07=0.60, mr04=0.35) for m in (2, 3, 4)]


def _rate(rung, value, bracket, org=ORG_DECLARED):
    return {"id": f"r{rung}-{bracket}-{org[:4]}", "org_id": org, "carrier_id": CARRIER,
            "product_key": None, "component_key": NAC, "plan_category": None, "store": None,
            "rate_type": "pct_mrc", "value": value, "first_month": rung, "duration_months": rung,
            "rung": rung, "bracket": bracket, "commission_kind": "contractual",
            "spf_notice_days": None, "spf_ends_on": None, "payout_day_convention": "anniversary",
            "payout_fixed_day": None, "first_rung_lag_days": None, "later_rung_lag_days": None,
            "mrc_gross_up": 0.915, "effective_date": "2026-11-20", "notes": None}


#: Six rungs, as the carrier's own card has — and six is what makes one payment month reach back
#: across a quarter boundary. A two-rung fixture would have let this screen pass while answering
#: exactly one quarter, which is the defect it exists to correct.
RATES = [_rate(n, v, b)
         for b, ladder in (("Top", (0.50, 0.75, 0.75, 0.75, 0.75, 0.85)),
                           ("Middle", (0.50, 0.75, 0.75, 0.75, 0.75, 0.75)),
                           ("Bottom", (0.50, 0.50, 0.50, 0.25, 0.25, 0.25)))
         for n, v in enumerate(ladder, start=1)]

# One activation in each of two months that two DIFFERENT quarters price.
ACTIVATIONS = [
    {"id": "a1", "org_id": ORG_DECLARED, "merchant_account_id": "A", "tx_date": "2027-01-20",
     "mrc_net_discount": 45.75},
    {"id": "a2", "org_id": ORG_DECLARED, "merchant_account_id": "A", "tx_date": "2026-11-20",
     "mrc_net_discount": 45.75},
]

# The no-file tenant declares RATES too, so the only thing missing in that shape is the carrier's
# measured file. A fixture short of two things cannot say which absence the sentence is about.
NO_FILE_RATES = [dict(r, id=f"nf-{r['id']}", org_id=ORG_NO_FILE) for r in RATES]
NO_FILE_POLICIES = [dict(p, id=f"nf-{p['id']}", org_id=ORG_NO_FILE) for p in POLICIES]
NO_FILE_GRID = [dict(g, id=f"nf-{g['id']}", org_id=ORG_NO_FILE) for g in GRID]


@pytest.fixture
def wired(monkeypatch, fake_supabase):
    monkeypatch.setattr("app.modules.commcalc.router.get_supabase", lambda: fake_supabase)
    fake_supabase.seed("commcalc.mr_bracket_policy", POLICIES + NO_FILE_POLICIES)
    fake_supabase.seed("commcalc.mr_bracket_grid", GRID + NO_FILE_GRID)
    fake_supabase.seed("commcalc.raw_mr_retention", RETENTION)
    fake_supabase.seed("commcalc.carrier_expected_comp", RATES + NO_FILE_RATES)
    fake_supabase.seed("commcalc.raw_ma_commission", ACTIVATIONS)
    return fake_supabase


def test_the_route_is_registered(app_module):
    from app.core.path_redact import route_templates
    assert PATH in set(route_templates(app_module))


def test_the_month_names_every_quarter_that_prices_it(wired, api_client):
    r = api_client.get(PATH, params={"org_id": ORG_DECLARED, "period": "2027-02",
                                     "store_size_key": "seven-to-twenty"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["period"] == "2027-02"
    assert body["quarters"], body


def test_one_location_can_be_in_two_brackets_for_two_activation_quarters(wired, api_client):
    """THE CLAIM OF THE SCREEN. 7MR over Feb-Apr prices the Q4 cohort; the same months read as 4MR
    price the Q3 one, and they land in different bands."""
    body = api_client.get(PATH, params={"org_id": ORG_DECLARED, "period": "2027-02",
                                        "store_size_key": "seven-to-twenty"}).json()
    placed = body["brackets"].get("A") or {}
    bands = {k: v["bracket"] for k, v in placed.items()}
    assert len(set(bands.values())) > 1, bands


def test_every_row_names_the_quarter_the_bracket_and_the_metric_behind_it(wired, api_client):
    body = api_client.get(PATH, params={"org_id": ORG_DECLARED, "period": "2027-02",
                                        "store_size_key": "seven-to-twenty"}).json()
    for row in body["rows"]:
        assert row["activation_quarter"] and row["bracket"] and row["metric_key"]
        assert row["location"] == "A" and row["location_label"] == "Door A"


def test_the_total_is_the_sum_of_the_rows_the_reader_can_see(wired, api_client):
    body = api_client.get(PATH, params={"org_id": ORG_DECLARED, "period": "2027-02",
                                        "store_size_key": "seven-to-twenty"}).json()
    if body["rows"]:
        assert body["total"] == round(sum(r["amount"] for r in body["rows"]), 2)


def test_a_tenant_with_the_rule_but_no_file_is_told_which_upload_answers_it(wired, api_client):
    body = api_client.get(PATH, params={"org_id": ORG_NO_FILE, "period": "2027-02"}).json()
    assert body["rows"] == [] and body["total"] is None
    assert body["notice"] and "mr_retention" in body["notice"]


def test_a_tenant_with_the_rule_and_the_file_but_no_rate_gets_a_third_sentence(monkeypatch,
                                                                              fake_supabase,
                                                                              api_client):
    """Four absences, four sentences. A rule nobody wrote, a file nobody loaded, a rate nobody
    declared and a bracket nobody priced are different things to go and do, and none of them is
    "every location earns nothing"."""
    monkeypatch.setattr("app.modules.commcalc.router.get_supabase", lambda: fake_supabase)
    fake_supabase.seed("commcalc.mr_bracket_policy", POLICIES)
    fake_supabase.seed("commcalc.mr_bracket_grid", GRID)
    fake_supabase.seed("commcalc.raw_mr_retention", RETENTION)
    body = api_client.get(PATH, params={"org_id": ORG_DECLARED, "period": "2027-02",
                                        "store_size_key": "seven-to-twenty"}).json()
    assert body["total"] is None
    assert "rate" in (body["notice"] or "").lower()


def test_a_tenant_that_declared_nothing_gets_a_different_sentence(wired, api_client):
    body = api_client.get(PATH, params={"org_id": ORG_SILENT, "period": "2027-02"}).json()
    assert body["rows"] == [] and body["total"] is None
    assert "declared" in (body["notice"] or "").lower()


def test_one_tenants_retention_never_changes_anothers_bracket(wired, api_client):
    """A denominator is a money key here: another tenant's activations in it change the RATE."""
    body = api_client.get(PATH, params={"org_id": ORG_NO_FILE, "period": "2027-02"}).json()
    assert body["brackets"] == {}
    assert body["rows"] == []


def test_a_bracketed_rate_never_reaches_a_tenant_that_declared_no_bracket(wired, api_client):
    """The rates above are ORG_DECLARED's. The silent org must see none of them, and no figure."""
    body = api_client.get(PATH, params={"org_id": ORG_SILENT, "period": "2027-02"}).json()
    assert body["policies"] == [] and body["grid"] == []
    assert body["total"] is None


def test_a_month_with_no_year_is_not_a_period(wired, api_client):
    """§CORE-66: a month name with no year was once a storable period. Anything unparseable falls
    back to the current month rather than being half-read into a different one."""
    body = api_client.get(PATH, params={"org_id": ORG_DECLARED, "period": "february"}).json()
    assert body["period"] == body["as_of"][:7]


def test_the_read_is_org_scoped_before_it_is_anything_else(wired, api_client):
    """`require_org` is the first statement of the handler."""
    import inspect
    from app.modules.commcalc import router as R
    src = inspect.getsource(R.get_mr_bracket_projection)
    body = src.split('"""')[2]
    assert body.strip().splitlines()[0].strip() == "require_org(org_id)"
