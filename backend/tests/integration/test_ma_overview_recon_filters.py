"""Integration: GET /commcalc/ma-overview-recon's PICKER and its FILTERS, for every tenant.

Real routing, real middleware, the real endpoint body, over the in-memory database double, with
conftest blocking every outbound socket. "Integration" here means the app, not a real database
(docs/TESTING.md).

WHY THIS TEST EXISTS AND THE UNIT TESTS ARE NOT ENOUGH. The §58.10 post-mortem recorded exactly this
trap: a stamping landed in the wrong function, read a name that function did not have, and the
author's own source-text lock passed because it only asked whether the MODULE mentioned the fold.
*"Verify a stamping through the real handler."* So the label, the store on each row, the day window
and the market binding are all asserted on what the ENDPOINT answers.

MULTI-TENANT (project rule 2026-10-30): every assertion runs for THREE tenants, each with its OWN
accounts, its own store spellings and its own markets, and each tenant's answer is checked to be its
own — a picker that names one tenant's stores for another is the leak this report would hide best,
because a processor account id looks the same in every company.
"""
import pytest

PATH = "/api/v1/commcalc/ma-overview-recon"
PERIOD = "October 2026"

HOUSE = "00000000-0000-0000-0000-000000000001"
ORG_B = "00000000-0000-0000-0000-0000000000b2"
ORG_C = "00000000-0000-0000-0000-0000000000c3"

#: Each tenant owns ONE account per store, deliberately with ids in the same shape, so a leak shows
#: up as another tenant's STORE NAME rather than only as a wrong total.
TENANTS = {
    HOUSE: {"accounts": {"100001": "531 Utica Ave", "100002": "218-80 Hempstead Avenue"},
            "markets": {"531 Utica Ave": "NYC", "218-80 Hempstead Avenue": "LI"},
            "entity": "Novawave Communications INC"},
    ORG_B: {"accounts": {"200001": "2414 W Cermak Rd", "200002": "3352 W 26th St"},
            "markets": {"2414 W Cermak Rd": "Chicago", "3352 W 26th St": "Chicago"},
            "entity": "Luxelink Wireless LLC"},
    ORG_C: {"accounts": {"300001": "1 S 60th St, Philadelphia"},
            "markets": {"1 S 60th St, Philadelphia": "PA"},
            "entity": "Third Tenant LLC"},
}

#: Two activation rows per account, on two different days, so a day window can cut between them.
DAY_IN, DAY_OUT = "2026-10-05", "2026-10-20"


@pytest.fixture
def wired(monkeypatch, fake_supabase):
    monkeypatch.setattr("app.modules.commcalc.router.get_supabase", lambda: fake_supabase,
                        raising=False)
    from app.core import scope as core_scope
    core_scope.invalidate_market_index()

    comm, tx, ful, stores = [], [], [], []
    for org, spec in TENANTS.items():
        for acct, store in spec["accounts"].items():
            ful.append({"org_id": org, "id": f"F{acct}", "tspid": acct,
                        "business_address": store})
            stores.append({"org_id": org, "id": f"S{acct}", "store_code": f"B-{acct[-2:]}",
                           "store_address": store, "market": spec["markets"][store]})
            for i, day in enumerate((DAY_IN, DAY_OUT)):
                comm.append({"org_id": org, "id": f"C{acct}{i}", "period": PERIOD,
                             "tx_date": day, "merchant_account_id": acct,
                             "activation_order": f"AO{acct}{i}", "imei": f"IM{acct}{i}",
                             "activation_type": "New", "commission": -25.0, "rebate": -10.0,
                             "mrc_net_discount": 50.0})
                tx.append({"org_id": org, "id": f"T{acct}{i}", "period": PERIOD, "tx_date": day,
                           "account_id": acct, "account_name": spec["entity"],
                           "order_number": f"ON{acct}{i}", "retail_cost": -5.0,
                           "merchant_discount": 1.0})
    fake_supabase.seed("commcalc.raw_ma_commission", comm)
    fake_supabase.seed("commcalc.raw_ma_daily_tx", tx)
    fake_supabase.seed("commcalc.raw_ma_fulfillment", ful)
    fake_supabase.seed("commcalc.store_mapping", stores)
    return fake_supabase


def _get(api_client, org, **params):
    r = api_client.get(PATH, params={"period": PERIOD, "org_id": org, **params})
    assert r.status_code == 200, r.text
    return r.json()


def test_the_route_is_registered_at_its_documented_path(app_module):
    from app.core.path_redact import route_templates
    assert PATH in set(route_templates(app_module))


# ── THE REPORTED DEFECT ──────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("org", list(TENANTS), ids=lambda o: o[-2:])
def test_the_account_picker_names_the_store_and_not_the_id(wired, api_client, org):
    """THE REGRESSION. Owner 2026-12-15: *"has store id in the drop down list of account and not the
    store name"*. Before the fix every label here was the bare id or the shared legal entity."""
    opts = {o["id"]: o for o in _get(api_client, org)["account_options"]}
    assert set(opts) == set(TENANTS[org]["accounts"])
    for acct, store in TENANTS[org]["accounts"].items():
        assert opts[acct]["label"] == store, f"{acct} must be labelled with its store"
        assert opts[acct]["store"] == store
        assert opts[acct]["resolved"] is True
        # The entity name is still carried — it is a fact about the account, just not its name.
        assert opts[acct]["account_name"] == TENANTS[org]["entity"]


@pytest.mark.parametrize("org", list(TENANTS), ids=lambda o: o[-2:])
def test_the_market_rides_on_every_option(wired, api_client, org):
    opts = {o["id"]: o for o in _get(api_client, org)["account_options"]}
    for acct, store in TENANTS[org]["accounts"].items():
        assert opts[acct]["market"] == TENANTS[org]["markets"][store]


@pytest.mark.parametrize("org", list(TENANTS), ids=lambda o: o[-2:])
def test_the_per_account_table_names_the_store_too(wired, api_client, org):
    rows = {r["account_id"]: r for r in _get(api_client, org)["per_account"]}
    for acct, store in TENANTS[org]["accounts"].items():
        assert rows[acct]["store"] == store
        assert rows[acct]["account_label"] == store


def test_one_tenants_store_names_never_reach_another(wired, api_client):
    """The 2026-10-30 rule's sharpest edge on this report: ids look alike across companies."""
    seen = {}
    for org in TENANTS:
        seen[org] = {o["label"] for o in _get(api_client, org)["account_options"]}
    for org, labels in seen.items():
        mine = set(TENANTS[org]["accounts"].values())
        assert labels == mine
        for other, olabels in seen.items():
            if other != org:
                assert not (labels & olabels)


def test_an_account_the_index_cannot_resolve_is_offered_and_says_so(wired, api_client):
    """NOTHING DECLARED MEANS NOTHING IDENTIFIED — and its rows stay filterable."""
    wired.seed("commcalc.raw_ma_commission", wired.rows("commcalc.raw_ma_commission") + [
        {"org_id": HOUSE, "id": "CX", "period": PERIOD, "tx_date": DAY_IN,
         "merchant_account_id": "999999", "activation_order": "AOX", "imei": "IMX",
         "activation_type": "New", "commission": -25.0, "mrc_net_discount": 50.0}])
    opts = {o["id"]: o for o in _get(api_client, HOUSE)["account_options"]}
    assert "999999" in opts
    assert opts["999999"]["store"] is None and opts["999999"]["resolved"] is False
    assert "999999" in opts["999999"]["label"]


# ── THE DAY WINDOW ───────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("org", list(TENANTS), ids=lambda o: o[-2:])
def test_a_day_window_narrows_our_side(wired, api_client, org):
    whole = _get(api_client, org)
    half = _get(api_client, org, date_from=DAY_IN, date_to=DAY_IN)
    assert half["date_window"] == {"from": DAY_IN, "to": DAY_IN, "active": True}
    acts_whole = next(t for t in whole["tiles"] if t["tile_key"] == "activation_count")
    acts_half = next(t for t in half["tiles"] if t["tile_key"] == "activation_count")
    assert acts_half["system"] == pytest.approx(acts_whole["system"] / 2)


def test_a_window_outside_the_month_measures_nothing_and_says_so(wired, api_client):
    d = _get(api_client, HOUSE, date_from="2026-10-25", date_to="2026-10-26")
    acts = next(t for t in d["tiles"] if t["tile_key"] == "activation_count")
    assert acts["system"] == 0
    assert d["date_window"]["active"] is True


def test_a_backwards_window_is_refused_rather_than_answered(api_client):
    r = api_client.get(PATH, params={"period": PERIOD, "org_id": HOUSE,
                                     "date_from": "2026-10-20", "date_to": "2026-10-05"})
    assert r.status_code == 400
    assert "before" in r.text.lower()


def test_a_window_that_is_not_a_date_is_refused(api_client):
    r = api_client.get(PATH, params={"period": PERIOD, "org_id": HOUSE,
                                     "date_from": "20/10/2026"})
    assert r.status_code == 400
    assert "YYYY-MM-DD" in r.text


def test_the_stated_delta_is_withheld_under_a_window_with_its_reason(wired, api_client):
    """A STATED MONTH IS NOT A MEASURED WEEK. With a report on file the whole month, the delta under
    a day window would be the window's shape printed as a discrepancy."""
    wired.seed("commcalc.ma_overview_upload", [
        {"org_id": HOUSE, "id": "U1", "period": PERIOD, "merchant_account_id": "100001",
         "activation_count": 2, "source_file": "overview.csv"}])
    plain = next(t for t in _get(api_client, HOUSE)["tiles"] if t["tile_key"] == "activation_count")
    assert plain["uploaded"] is not None and plain["delta"] is not None

    d = _get(api_client, HOUSE, date_from=DAY_IN, date_to=DAY_IN)
    acts = next(t for t in d["tiles"] if t["tile_key"] == "activation_count")
    assert acts["uploaded"] is not None, "the stated figure is shown, not hidden"
    assert acts["delta"] is None and acts["delta_pct"] is None
    assert acts["status"] == "window"
    assert "month" in acts["delta_withheld"].lower()
    assert d["date_window_note"]


# ── THE MARKET FILTER ────────────────────────────────────────────────────────────────────────────
def test_a_market_binds_only_its_own_accounts(wired, api_client):
    d = _get(api_client, HOUSE, markets="LI")
    assert [r["account_id"] for r in d["per_account"]] == ["100002"]
    assert d["filters"]["markets"] == ["LI"]


def test_a_market_that_binds_no_account_empties_the_report_rather_than_widening_it(wired, api_client):
    d = _get(api_client, HOUSE, markets="Chicago")      # another tenant's market
    assert d["bound_nothing"] is True
    assert d["per_account"] == []
    assert d["note"]


def test_a_store_pick_and_a_market_pick_intersect(wired, api_client):
    d = _get(api_client, HOUSE, markets="LI", accounts="100001")
    assert d["bound_nothing"] is True                    # 100001 is NYC, so the two agree on nothing


# ── THE DRILL-DOWN AGREES WITH THE TILE ABOVE IT ─────────────────────────────────────────────────
def test_the_drill_down_honours_the_same_window_as_the_tile(wired, api_client):
    """A cross-check that disagrees with itself is worse than one that cannot drill down. The rows
    behind a tile must be the rows the tile counted — the same window, the same market binding."""
    both = api_client.get(PATH + "/drill", params={"tile": "activation_count", "period": PERIOD,
                                                   "org_id": HOUSE})
    assert both.status_code == 200, both.text
    narrowed = api_client.get(PATH + "/drill", params={"tile": "activation_count", "period": PERIOD,
                                                      "org_id": HOUSE, "date_from": DAY_IN,
                                                      "date_to": DAY_IN})
    assert narrowed.status_code == 200, narrowed.text
    assert narrowed.json()["matched"] == both.json()["matched"] / 2
    assert {r["tx_date"] for r in narrowed.json()["rows"]} == {DAY_IN}


def test_the_drill_down_honours_the_market_binding(wired, api_client):
    d = api_client.get(PATH + "/drill", params={"tile": "activation_count", "period": PERIOD,
                                                "org_id": HOUSE, "markets": "LI"}).json()
    assert {r["merchant_account_id"] for r in d["rows"]} == {"100002"}


def test_the_drill_down_refuses_a_backwards_window_too(api_client):
    r = api_client.get(PATH + "/drill", params={"tile": "activation_count", "period": PERIOD,
                                                "org_id": HOUSE, "date_from": "2026-10-20",
                                                "date_to": "2026-10-05"})
    assert r.status_code == 400
