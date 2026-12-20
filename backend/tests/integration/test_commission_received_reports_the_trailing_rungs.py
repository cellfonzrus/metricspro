"""Integration: the Commission Received breakout and the commission leg trend REPORT THE TRAILING
RUNGS THE CARRIER ACTUALLY PAYS (index §COMMCALC-139).

OWNER, 2026-12-20, reading the report: *"as per teh report are we saying that we are not receiving
the m2-m6 for any of the stores and the rest of the commssioin we are receiving is for only m1"*.

Measured live, the three months to November 2026 on the MA/VidaPay-fed tenant: **$6,486.26** of
M2-M12 reported against **$263,331.61** the carrier paid as cash rows and the P&L had already booked.

WHY THE UNIT PROOF IS NOT ENOUGH, again (§58.10). Nothing was wrong with any pure function: the rung
resolver, the per-rung feed map and the order-type vocabulary all existed, were correct, and had been
dereferenced by the P&L for months. THE REPORT NEVER ASKED. A defect that lives in the wiring has to
be asserted on what the ENDPOINT answers, so every assertion below goes through real routing, the
real middleware and the real handler body, over the in-memory database double.

MULTI-TENANT (directive 2026-10-30) — FOUR tenants, each measured against its OWN declaration:
  • CASH   — states the first month on the commission SHEET and the trailing rungs on the cash feed,
             exactly as production's MA-fed tenant does. The reported defect lives here.
  • SHEET  — states every rung on the sheet. Must be byte-identical to before, and must NOT read the
             cash tenant's order-type families even though its own feed carries rows under them.
  • WORDS  — on the cash feed with its OWN, different vocabulary. Proves the answer comes from the
             org's declaration and not from the house's.
  • MUTE   — on the cash feed having declared NO vocabulary. Nothing declared means nothing
             identified and the surface SAYS SO; it must never fall back to another tenant's words.
"""
import pytest

PATH = "/api/v1/commcalc/commission-received-breakout"
TREND = "/api/v1/commcalc/commission-leg-trend"
PERIOD = "October 2026"

CASH = "00000000-0000-0000-0000-0000000000e5"
SHEET = "00000000-0000-0000-0000-0000000000f6"
WORDS = "00000000-0000-0000-0000-000000000a07"
MUTE = "00000000-0000-0000-0000-000000000b18"

#: The two tenants' own words for "this row is a month spiff". Nothing like each other on purpose.
CASH_FAMILIES = ["PostPaid Additional Spiff", "Retroactive Postpaid Spiff"]
WORDS_FAMILIES = ["Loyalty Bonus Payout"]

STORE = {CASH: ("2414 W Cermak Rd", "170075", "Chicago"),
         SHEET: ("103 Fulton Ave", "170082", "LI"),
         WORDS: ("2723 Ave U Brooklyn", "170090", "NY"),
         MUTE: ("5601 W Belmont Ave", "170099", "Chicago")}

#: The sheet's spiff columns, in the shape production holds them (negative = paid to the dealer).
#: `spiff_m3/m5/m6` are 0.00 every month on the live feed, which is the whole reason the trailing
#: rungs were invisible.
SHEET_SPIFFS = {"spiff_m1": -2400.00, "spiff_m2": -96.50, "spiff_m3": 0.0,
                "spiff_m4": -108.00, "spiff_m5": 0.0, "spiff_m6": 0.0}
#: What the carrier really pays, as cash rows whose product label names the rung.
CASH_RUNGS = ((2, -2060.95), (3, -1953.44), (4, -1802.28), (5, -1294.46), (6, -1136.95))
CASH_TRAILING = round(sum(-a for _n, a in CASH_RUNGS), 2)            # 8248.08
SHEET_TRAILING = 204.50                                              # spiff_m2 + spiff_m4


@pytest.fixture
def wired(monkeypatch, fake_supabase):
    monkeypatch.setattr("app.modules.commcalc.router.get_supabase", lambda: fake_supabase,
                        raising=False)
    from app.core import scope as core_scope
    core_scope.invalidate_market_index()

    mapping, ful, comm, tx, carriers, cfgs = [], [], [], [], [], []
    for org, (store, account, market) in STORE.items():
        tag = org[-3:]
        mapping.append({"org_id": org, "id": f"M{tag}", "store_code": f"C{tag}",
                        "store_address": store, "market": market, "is_active": True})
        ful.append({"org_id": org, "id": f"F{tag}", "tspid": account, "business_address": store})
        carriers.append({"org_id": org, "id": f"K{tag}", "name": "Total", "code": "total",
                         "engine_mode": "plan", "is_default": True})
        comm.append({"org_id": org, "id": f"C{tag}", "period": PERIOD,
                     "merchant_account_id": account, **SHEET_SPIFFS})
        # EVERY tenant's feed carries rows under BOTH vocabularies, so a tenant reading another
        # tenant's words would be visible as money rather than as an absence.
        for n, amt in CASH_RUNGS:
            tx.append({"org_id": org, "id": f"T{tag}-{n}", "period": PERIOD, "account_id": account,
                       "order_type": "PostPaid Additional Spiff",
                       "product_name": f"TBV MONTH {n} New Activation SPF",
                       "merchant_discount": 0.0, "retail_cost": amt})
            tx.append({"org_id": org, "id": f"W{tag}-{n}", "period": PERIOD, "account_id": account,
                       "order_type": "Loyalty Bonus Payout",
                       "product_name": f"TBV MONTH {n} Bonus",
                       "merchant_discount": 0.0, "retail_cost": amt})
        # A spiff row naming no month, and a residual row that is NOT trailing commission.
        tx.append({"org_id": org, "id": f"U{tag}", "period": PERIOD, "account_id": account,
                   "order_type": "PostPaid Additional Spiff", "product_name": "Premium Store Spiff",
                   "merchant_discount": 0.0, "retail_cost": -50.0})
        tx.append({"org_id": org, "id": f"R{tag}", "period": PERIOD, "account_id": account,
                   "order_type": "Postpaid Residual Order", "product_name": "Total Residual",
                   "merchant_discount": 7.0, "retail_cost": -900.0})

    cfgs = [
        {"org_id": CASH, "id": "G1", "pl_ma_store_attribution": True,
         "pl_ma_month_spiff_source": "daily_tx", "pl_ma_spiff_order_types": CASH_FAMILIES,
         "pl_ma_month_spiff_source_by_rung": {"m1": "commission_sheet"}},
        {"org_id": SHEET, "id": "G2", "pl_ma_store_attribution": True,
         "pl_ma_month_spiff_source": "commission_sheet",
         "pl_ma_spiff_order_types": CASH_FAMILIES},
        {"org_id": WORDS, "id": "G3", "pl_ma_store_attribution": True,
         "pl_ma_month_spiff_source": "daily_tx", "pl_ma_spiff_order_types": WORDS_FAMILIES},
        {"org_id": MUTE, "id": "G4", "pl_ma_store_attribution": True,
         "pl_ma_month_spiff_source": "daily_tx", "pl_ma_spiff_order_types": []},
    ]

    fake_supabase.seed("commcalc.store_mapping", mapping)
    fake_supabase.seed("commcalc.raw_ma_fulfillment", ful)
    fake_supabase.seed("commcalc.raw_ma_commission", comm)
    fake_supabase.seed("commcalc.raw_ma_daily_tx", tx)
    fake_supabase.seed("commcalc.carrier", carriers)
    fake_supabase.seed("commcalc.commission_org_config", cfgs)
    return fake_supabase


def _get(api_client, org, path=PATH, **params):
    r = api_client.get(path, params={"period": PERIOD, "months": 1, "org_id": org, **params})
    assert r.status_code == 200, r.text
    return r.json()


def _stream(payload, key):
    return next((s for s in payload["streams"] if s["key"] == key), None)


def _group(payload, key="m2_12", group="commission"):
    return next((g[key] for g in payload["groups"] if g["group"] == group), 0.0)


def test_the_routes_are_registered_at_their_documented_paths(app_module):
    from app.core.path_redact import route_templates
    paths = set(route_templates(app_module))
    assert PATH in paths and TREND in paths


# ── THE REPORTED DEFECT ──────────────────────────────────────────────────────────────────────────
def test_the_trailing_rungs_the_carrier_pays_reach_the_report(wired, api_client):
    """THE REGRESSION for the measured gap. Before the fix this read `SHEET_TRAILING` — the sheet's
    spiff columns, which this carrier leaves blank — and nothing else."""
    out = _get(api_client, CASH)
    assert _group(out, "m2_12") == CASH_TRAILING
    assert _group(out, "m2_12") != SHEET_TRAILING


def test_each_rung_appears_as_its_own_column(wired, api_client):
    cash = _stream(_get(api_client, CASH), "comm_ma_tx")
    assert {k: v for k, v in cash["legs"].items() if k.isdigit()} == {
        str(n): round(-a, 2) for n, a in CASH_RUNGS}
    assert set(_get(api_client, CASH)["leg_columns"]) >= {2, 3, 4, 5, 6}


def test_the_first_month_still_comes_from_the_feed_this_tenant_states_it_on(wired, api_client):
    out = _get(api_client, CASH)
    assert _group(out, "m1") == 2400.00
    assert _stream(out, "comm_ma")["legs"].get("1") == 2400.00
    assert _stream(out, "comm_ma_tx")["m1"] == 0.0


def test_a_rung_is_never_reported_out_of_both_feeds(wired, api_client):
    """The sheet's own M2/M4 are suppressed for this tenant, because it states those rungs on the
    cash feed. Reporting both would count one rung twice out of two feeds holding the same money at
    a lag (§COMMCALC-17.5)."""
    assert _stream(_get(api_client, CASH), "comm_ma")["m2_12"] == 0.0


def test_a_spiff_row_naming_no_month_stays_unsplit_and_is_counted(wired, api_client):
    assert _stream(_get(api_client, CASH), "comm_ma_tx")["unsplit"] == 50.0


def test_the_residual_order_is_not_swept_in_as_trailing_commission(wired, api_client):
    out = _get(api_client, CASH)
    assert all(abs(v) != 900.0 for v in _stream(out, "comm_ma_tx")["legs"].values())
    assert _stream(out, "ma_residual_orders") is not None


def test_the_ladder_resums_to_every_stream_total(wired, api_client):
    for org in STORE:
        out = _get(api_client, org)
        assert out["identity_ok"], (org, out["identity"])


# ── THE STORE GRAIN — THE OWNER'S ACTUAL ASK ────────────────────────────────────────────────────
def test_the_trailing_rungs_are_attributed_to_the_store_that_earned_them(wired, api_client):
    out = _get(api_client, CASH, by_store=1)
    rows = {r["store"]: r for r in out["stores"]["commission"]["rows"]}
    assert STORE[CASH][0] in rows
    assert out["stores"]["commission"]["all_ties"] is True
    assert out["store_streams"][STORE[CASH][0]]["comm_ma_tx"]["total"] == \
        round(CASH_TRAILING + 50.0, 2)


def test_a_store_pick_selects_the_trailing_rungs_too(wired, api_client):
    picked = _get(api_client, CASH, store=STORE[CASH][0])
    assert picked["filtered"] is True
    assert _group(picked, "m2_12") == CASH_TRAILING


def test_a_pick_that_binds_no_declared_store_selects_no_trailing_rung_either(wired, api_client):
    out = _get(api_client, CASH, store="9999 Nowhere")
    assert _group(out, "m2_12") == 0.0
    assert out["store_picks"]["unbound"] == ["9999 Nowhere"]


def test_a_market_filter_selects_them(wired, api_client):
    assert _group(_get(api_client, CASH, market="Chicago"), "m2_12") == CASH_TRAILING
    assert _group(_get(api_client, CASH, market="LI"), "m2_12") == 0.0


# ── EVERY TENANT ANSWERS FROM ITS OWN DECLARATION (directive 2026-10-30) ────────────────────────
def test_a_tenant_that_states_every_rung_on_the_sheet_is_unchanged(wired, api_client):
    out = _get(api_client, SHEET)
    assert _group(out, "m2_12") == SHEET_TRAILING
    assert _stream(out, "comm_ma_tx") is None, \
        "its feed carries those rows, but this tenant does not state its rungs there"
    assert _stream(out, "comm_ma")["m2_12"] == SHEET_TRAILING


def test_a_tenant_reads_its_own_vocabulary_and_not_the_other_tenants(wired, api_client):
    """Both tenants' feeds carry rows under BOTH families. Each must see only its own."""
    assert _group(_get(api_client, WORDS), "m2_12") == CASH_TRAILING
    words = _stream(_get(api_client, WORDS), "comm_ma_tx")
    assert words["unsplit"] == 0.0, \
        "the other tenant's unlabelled spiff row is not in this tenant's vocabulary"
    cash = _stream(_get(api_client, CASH), "comm_ma_tx")
    assert cash["unsplit"] == 50.0


def test_nothing_declared_means_nothing_identified_and_the_surface_says_so(wired, api_client):
    out = _get(api_client, MUTE)
    assert _stream(out, "comm_ma_tx") is None
    assert any("declared no order-type family" in n for n in out["notes"]), out["notes"]
    # AND THE MONEY IS REPORTED AS ABSENT, NOT AS ZERO. This tenant states EVERY rung on the cash
    # feed, so the sheet's spiff columns are suppressed exactly as the P&L suppresses them (mig 314)
    # — the two surfaces must not disagree about which feed states a rung. What is left is a figure
    # no feed could answer, which §COMMCALC-16 requires be NAMED rather than shown as $0.00 in
    # silence; the note above is that naming, and it says which declaration would fix it.
    assert _group(out, "m2_12") == 0.0
    assert _group(out, "m1") == 0.0


def test_a_tenant_off_the_cash_feed_is_told_nothing_about_a_vocabulary_it_does_not_need(
        wired, api_client):
    assert not any("order-type family" in n for n in _get(api_client, SHEET)["notes"])


# ── THE SIBLING: the commission leg trend asked the same question and had the same gap ───────────
def test_the_leg_trend_reports_the_same_trailing_rungs(wired, api_client):
    out = _get(api_client, CASH, path=TREND)
    assert round(sum(d["m2_12"] for d in out["company"]), 2) == CASH_TRAILING
    assert set(out["ladder_months"]) >= {2, 3, 4, 5, 6}


def test_the_leg_trend_names_the_feed_the_trailing_money_came_out_of(wired, api_client):
    srcs = _get(api_client, CASH, path=TREND)["company"][0]["sources"]
    assert any("spiff" in k.lower() for k in srcs), srcs


def test_the_leg_trend_reads_no_cash_rung_for_a_sheet_tenant(wired, api_client):
    """Its feed carries those rows; it does not state its rungs there, so no dollar of them and no
    mention of that feed may appear."""
    out = _get(api_client, SHEET, path=TREND)
    assert round(sum(d["m2_12"] for d in out["company"]), 2) == 0.0
    assert not any("spiff" in k.lower() for d in out["company"] for k in d["sources"])
