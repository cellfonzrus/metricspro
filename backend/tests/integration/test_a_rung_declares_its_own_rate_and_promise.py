"""Integration: the declaration screen can STATE which rung a rate prices and whether the carrier is
obliged to pay it, and every surface reads that back (index §COMMCALC-141).

OWNER, 2026-12-22, on the carrier's new Exclusive Retailer Manual: *"Start building the expected
commissions so we are ready with the commision when they come in"*.

WHY A UNIT PROOF IS NOT ENOUGH. A registry nobody can write to is not a fix — that has happened
three times in this repo (§19.18). The rung and the promise could be resolved perfectly and still be
unreachable if the writer dropped the columns or the reader never served them, so every assertion
below goes through real routing, the real middleware and the real handler body over the in-memory
database double.

MULTI-TENANT (directive 2026-10-30) — FOUR tenants, each measured against its OWN declaration:
  • STEP  — a stepped ladder: its own rate at each rung, contractual at the early rungs and
            withdrawable incentive funding at the later ones. Production's MA-fed shape.
  • FLAT  — ONE window row naming no rung at all, which is what every row declared before migration
            1180 looks like. It must keep meaning "any rung in this window".
  • MUTE  — has declared a rate but has said NOTHING about the promise: unstated, reported as
            unstated, folded into neither side.
  • NONE  — has declared nothing at all, and the payload says so in words.

A leak would show as another tenant's RATE or another tenant's RUNG, which is money, rather than as
an absence — so the four shapes disagree in every field on purpose.
"""
import pytest

PATH = "/api/v1/commcalc/carrier-expected-comp"

STEP = "00000000-0000-0000-0000-0000000000c1"
FLAT = "00000000-0000-0000-0000-0000000000d2"
MUTE = "00000000-0000-0000-0000-0000000000e3"
NONE = "00000000-0000-0000-0000-0000000000f4"

#: Each tenant's own statement vocabulary. No two alike, and none of them written in the code.
COMPONENT = {STEP: "TBV MONTH New Activation Commission",
             FLAT: "trailing residual",
             MUTE: "Loyalty Bonus"}

#: The stepped card: rung -> (rate, kind). Nothing here is a house default.
STEP_CARD = {1: (0.50, "contractual"), 2: (0.75, "contractual"), 3: (0.75, "contractual"),
             4: (0.75, "spf"), 5: (0.75, "spf")}


@pytest.fixture
def wired(monkeypatch, fake_supabase):
    monkeypatch.setattr("app.modules.commcalc.router.get_supabase", lambda: fake_supabase,
                        raising=False)
    carriers, rows = [], []
    for org in (STEP, FLAT, MUTE, NONE):
        carriers.append({"org_id": org, "id": f"K{org[-3:]}", "name": "Total", "code": "total",
                         "engine_mode": "plan", "is_default": True})
    for rung, (rate, kind) in STEP_CARD.items():
        rows.append({"org_id": STEP, "id": f"S{rung}", "carrier_id": None, "product_key": None,
                     "component_key": COMPONENT[STEP], "plan_category": None, "rung": rung,
                     "rate_type": "pct_mrc", "value": rate, "duration_months": None,
                     "commission_kind": kind,
                     "spf_notice_days": 5 if kind == "spf" else None,
                     "spf_ends_on": None, "effective_date": "2026-11-20", "notes": ""})
    rows.append({"org_id": FLAT, "id": "F1", "carrier_id": None, "product_key": None,
                 "component_key": COMPONENT[FLAT], "plan_category": None, "rung": None,
                 "rate_type": "pct_mrc", "value": 0.40, "duration_months": 6,
                 "commission_kind": "contractual", "spf_notice_days": None, "spf_ends_on": None,
                 "effective_date": "2026-01-01", "notes": ""})
    rows.append({"org_id": MUTE, "id": "M1", "carrier_id": None, "product_key": None,
                 "component_key": COMPONENT[MUTE], "plan_category": None, "rung": 2,
                 "rate_type": "flat", "value": 3.00, "duration_months": None,
                 "commission_kind": None, "spf_notice_days": None, "spf_ends_on": None,
                 "effective_date": "2026-06-01", "notes": ""})
    fake_supabase.seed("commcalc.carrier", carriers)
    fake_supabase.seed("commcalc.carrier_expected_comp", rows)
    fake_supabase.seed("commcalc.carrier_product_availability", [])
    fake_supabase.seed("commcalc.carrier_product_catalog", [])
    fake_supabase.seed("commcalc.comp_rates", [])
    return fake_supabase


def _get(api_client, org):
    r = api_client.get(PATH, params={"org_id": org})
    assert r.status_code == 200, r.text
    return r.json()


def _row(out, rung):
    return next((r for r in out["rows"] if r["rung"] == rung), None)


def test_the_route_is_registered_at_its_documented_path(app_module):
    from app.core.path_redact import route_templates
    assert PATH in set(route_templates(app_module))


# ── THE RUNG IS READ BACK ────────────────────────────────────────────────────────────────────────
def test_every_rung_of_a_stepped_ladder_comes_back_with_its_own_rate(wired, api_client):
    """THE REGRESSION. One rate had to answer every rung, so a card paying 50% at the first month
    and 75% at the second could not be stated at all."""
    out = _get(api_client, STEP)
    assert {r["rung"]: r["value"] for r in out["rows"]} == \
        {rung: rate for rung, (rate, _) in STEP_CARD.items()}


def test_a_row_naming_no_rung_still_means_any_rung_in_its_window(wired, api_client):
    out = _get(api_client, FLAT)
    assert [r["rung"] for r in out["rows"]] == [None]
    assert out["rows"][0]["value"] == 0.40


# ── THE PROMISE IS READ BACK, AND WORDED IN ONE PLACE ────────────────────────────────────────────
def test_each_rate_says_whether_the_carrier_owes_it(wired, api_client):
    out = _get(api_client, STEP)
    assert {r["rung"]: r["commission_kind"] for r in out["rows"]} == \
        {rung: kind for rung, (_, kind) in STEP_CARD.items()}


def test_withdrawable_money_carries_what_it_would_take_to_withdraw_it(wired, api_client):
    out = _get(api_client, STEP)
    assert _row(out, 4)["spf_notice_days"] == 5
    assert _row(out, 2)["spf_notice_days"] is None


def test_an_unstated_promise_reads_as_unstated_rather_than_as_owed(wired, api_client):
    """Silence is not a promise. The row keeps its silence and the label says what that means."""
    out = _get(api_client, MUTE)
    assert out["rows"][0]["commission_kind"] is None
    assert out["rows"][0]["commission_kind_label"] == out["commission_kind_unstated_label"]
    assert out["commission_kind_unstated_note"]


def test_the_human_wording_of_a_promise_is_served_and_never_typed_into_the_screen(wired,
                                                                                 api_client):
    from app.modules.commcalc import carrier_expected_comp as CEC
    out = _get(api_client, STEP)
    assert [k["key"] for k in out["commission_kinds"]] == list(CEC.COMMISSION_KINDS)
    assert all(k["label"] == CEC.KIND_LABELS[k["key"]] for k in out["commission_kinds"])
    assert [k["key"] for k in out["commission_kinds"] if k["withdrawable"]] == [CEC.KIND_SPF]
    assert _row(out, 4)["commission_kind_label"] == CEC.KIND_LABELS[CEC.KIND_SPF]


def test_a_company_that_has_declared_nothing_is_told_so(wired, api_client):
    out = _get(api_client, NONE)
    assert out["rows"] == []
    assert out["notice"]


# ── NO TENANT'S DECLARATION REACHES ANOTHER'S REQUEST ────────────────────────────────────────────
#: What each tenant declared, and therefore the ONLY values its own payload may contain.
OWN_RATES = {STEP: {0.50, 0.75}, FLAT: {0.40}, MUTE: {3.00}, NONE: set()}


@pytest.mark.parametrize("org", [STEP, FLAT, MUTE, NONE])
def test_one_tenants_rungs_and_rates_never_appear_in_anothers_payload(wired, api_client, org):
    out = _get(api_client, org)
    assert {r["component_key"] for r in out["rows"]} <= ({COMPONENT[org]} if org in COMPONENT
                                                         else set())
    assert {r["value"] for r in out["rows"]} == OWN_RATES[org]
    # And nothing another tenant declared and this one did not can be reached from here.
    others = set().union(*(v for k, v in OWN_RATES.items() if k != org)) - OWN_RATES[org]
    assert not ({r["value"] for r in out["rows"]} & others)


def test_a_stepped_tenants_rungs_do_not_reach_the_window_tenant(wired, api_client):
    assert [r["rung"] for r in _get(api_client, FLAT)["rows"]] == [None]
    assert [r["rung"] for r in _get(api_client, MUTE)["rows"]] == [2]


# ── THE WRITE PATH — a declaration that cannot be typed is not a declaration ─────────────────────
def _post(api_client, org, **fields):
    body = {"component_key": COMPONENT.get(org, "trailing"), "rate_type": "pct_mrc",
            "value": 0.75, "effective_date": "2026-11-20"}
    body.update(fields)
    return api_client.post(PATH, params={"org_id": org}, json=body)


def test_a_rung_and_a_promise_can_actually_be_declared(wired, api_client):
    assert _post(api_client, STEP, rung=6, commission_kind="spf",
                 spf_notice_days=5, spf_ends_on="2027-06-30").status_code == 200
    out = _get(api_client, STEP)
    assert _row(out, 6)["commission_kind"] == "spf"
    assert _row(out, 6)["spf_ends_on"] == "2027-06-30"


def test_a_rung_below_one_is_refused_with_a_reason(wired, api_client):
    r = _post(api_client, STEP, rung=0)
    assert r.status_code == 400 and "rung" in r.text.lower()


def test_a_kind_the_resolver_cannot_read_is_refused(wired, api_client):
    r = _post(api_client, STEP, rung=2, commission_kind="probably")
    assert r.status_code == 400


def test_notice_days_cannot_be_attached_to_money_declared_as_owed(wired, api_client):
    """A notice period describes withdrawable funding. Allowing it on a contractual rate would let
    the screen state a promise and a way out of it at the same time."""
    r = _post(api_client, STEP, rung=2, commission_kind="contractual", spf_notice_days=5)
    assert r.status_code == 400


def test_a_rate_with_no_rung_is_still_accepted(wired, api_client):
    """The window row is not deprecated: one rate for a whole ladder is a real declaration."""
    assert _post(api_client, FLAT, commission_kind="contractual").status_code == 200
