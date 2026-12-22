"""Integration: the cash calendar through the real endpoint, for every tenant (§PAYABLES-02).

Real routing, the real router body, the real one homes — over the in-memory database double, with
conftest blocking every outbound socket. There is no staging Supabase, so "integration" here means
the app, not a real database (docs/TESTING.md).

WHAT THIS COVERS THAT THE PROOF HARNESS CANNOT. `harness_cash_calendar.py` drives the three pure
homes and a fake PostgREST directly, so it cannot see the four things only the WIRING can get wrong:

  · that the endpoint really reaches the SHARED owed read rather than a query of its own — the
    duplicate defect the index rules gate on is a fact about the router, not about the homes;
  · which ORG's declaration answers, so one tenant's payout cycle cannot date another tenant's
    money even though both tenants' rows sit in the same physical tables (the multi-tenant rule,
    asserted rather than assumed);
  · that an UNMEASURED inbound reaches the response as `null` and withholds the net, instead of
    being coerced to 0.00 somewhere between the home and the JSON;
  · that the drill-downs are built over the response's OWN rows, so a panel cannot total something
    the screen refused to show.

THE FOUR TENANTS ARE THE REAL FOUR (production org ids, read 2026-11-09), because "works for every
tenant" is a claim about these orgs and not about two placeholders.
"""
import calendar
import datetime

import pytest

from app.modules.commcalc import commission_legs as cl

ORG_HOUSE = "00000000-0000-0000-0000-000000000001"     # Cellfonz R Us
ORG_LUXE = "854f6d7b-6590-4e4d-88ab-646f560d4f4c"      # Luxelink Wireless LLC
ORG_VZONE = "f4f1c16e-2acf-4221-854a-c29a605754a7"     # Vzone
ORG_NYL = "ba084e25-adcf-4d4d-9cc5-d3728775513f"       # NY LOGISTICS

PATH = "/api/v1/payables/cash-calendar"
PROJ_PATH = "/api/v1/payables/projected-receipts"
SOURCES_PATH = "/api/v1/payables/receipt-sources"
WIN = "start=2026-11-01&end=2026-11-30"

STORE_HOUSE = "B-1115"
STORE_LUXE = "L-204"
#: The processor account the commission sheet names, and the store the mig-314 index resolves it to.
ACCOUNT_LUXE = "170405"


def _q(org, extra=""):
    return f"{PATH}?{WIN}&org_id={org}" + (f"&{extra}" if extra else "")


@pytest.fixture
def wired(monkeypatch, fake_supabase, app_module, api_client):
    """The real app, with the payables router's client swapped for the double.

    THE CALLER IS A GRANTED ADMIN, ON PURPOSE (§CORE-89, owner decision 2026-12-15). Payables now
    sits behind `report_gates.require_finance_dependency()`, so an ungranted caller never reaches
    the body these tests are about. This fixture therefore stands in the shoes of the person the
    owner said may read it, and the tests below stay tests of the CASH CALENDAR.

    This is not a hole in the gate and it does not excuse one: whether the gate refuses everybody
    else is asserted in `test_payables_reads_need_a_finance_grant.py`, over a route list DERIVED
    from the router, and that file holds the ★ NO LOCKOUT ★ control proving an admin still gets
    served. Two files, two questions, neither answering the other's.
    """
    monkeypatch.setattr("app.modules.payables.router.get_supabase", lambda: fake_supabase)
    # The gate resolves the bearer token through core, which reaches for the REAL client; without
    # the double here it degrades CLOSED (by design) and nothing below is reached.
    monkeypatch.setattr("app.core.database.get_supabase", lambda: fake_supabase, raising=False)
    monkeypatch.setattr("app.modules.core.router._uid_from_token", lambda *a, **k: "uid-cashcal")
    monkeypatch.setattr("app.modules.core.router._resolve_caller", lambda *a, **k: {
        "org_id": ORG_HOUSE, "role": "admin", "super_admin": False, "perms": {}})
    # The gate reads an Authorization HEADER, so the stand-in admin has to carry one; without it
    # the real dependency refuses before any of this seeded data is reached.
    api_client.headers.update({"Authorization": "Bearer cashcal-admin"})

    # THE DECLARATIONS — two tenants declare, two have declared nothing. That is the production
    # shape, and the two that declared nothing are the half of the rule that hides: zero looks like
    # an answer.
    fake_supabase.seed("commcalc.receipt_source_map", [
        {"id": "r1", "org_id": ORG_HOUSE, "label": "carrier statement",
         "source_table": "raw_payment_detail", "amount_field": "amount",
         "payout_cadence": "semi_monthly", "payout_days": [6, 21],
         "payout_weekday": None, "payout_day_of_month": None, "payout_net_days": None,
         "is_active": True},
        {"id": "r2", "org_id": ORG_LUXE, "label": "processor statement",
         "source_table": "raw_ma_commission", "amount_field": "total_commission",
         "payout_cadence": "monthly", "payout_day_of_month": 15,
         "payout_days": None, "payout_weekday": None, "payout_net_days": None,
         "is_active": True},
    ])
    # THE FEEDS — each tenant's rows, and deliberately one tenant's rows inside the OTHER tenant's
    # declared table. An unscoped read would hand the house $9,999 of Luxelink's money.
    fake_supabase.seed("commcalc.raw_payment_detail", [
        {"id": "pd-1", "org_id": ORG_HOUSE, "payment_date": "2026-11-02", "amount": 400.00,
         "business_address": STORE_HOUSE},
        {"id": "pd-2", "org_id": ORG_HOUSE, "payment_date": "2026-11-03", "amount": 100.00,
         "business_address": STORE_HOUSE},
        {"id": "pd-3", "org_id": ORG_LUXE, "payment_date": "2026-11-03", "amount": 9999.00,
         "business_address": STORE_LUXE},
    ])
    # ★ THE REAL COLUMN, NOT THE ONE THIS FIXTURE USED TO INVENT ★ (§PAYABLES-03). These rows carried
    # `business_address`, a column `raw_ma_commission` has never had — the in-memory double validates
    # no columns, so the fixture agreed with a defaulted literal instead of with the database, and a
    # tenant whose calendar was blank in production read green here for five weeks. The sheet names a
    # processor ACCOUNT (`merchant_account_id`), which reaches a store only through the mig-314 index.
    # `mrc_net_discount` is the column §PAYABLES-04 prices a trailing rung off, and `id` is the key
    # the paged read now cuts its pages on — a fixture without one is a fixture the real feed could
    # not be (every registered feed carries it, verified live 2026-12-19).
    fake_supabase.seed("commcalc.raw_ma_commission", [
        {"id": "mc-1", "org_id": ORG_LUXE, "tx_date": "2026-11-04", "total_commission": 250.00,
         "merchant_account_id": ACCOUNT_LUXE, "mrc_net_discount": 36.60},
        {"id": "mc-2", "org_id": ORG_HOUSE, "tx_date": "2026-11-04", "total_commission": 7777.00,
         "merchant_account_id": "acct-house", "mrc_net_discount": 36.60},
    ])
    # ONE TENANT DECLARES A TRAILING LADDER AND THREE DECLARE NONE (§PAYABLES-04) — the same split
    # the multi-tenant rule asks for, and the three are the half that hides, because an undeclared
    # schedule drawn as $0.00 looks exactly like a quiet month.
    fake_supabase.seed("commcalc.carrier_expected_comp", [
        {"id": "ec-1", "org_id": ORG_LUXE, "carrier_id": None, "product_key": None,
         "component_key": "trailing residual", "plan_category": None, "rate_type": "pct_mrc",
         "value": 0.75, "first_month": 2, "duration_months": 6,
         "payout_day_convention": "anniversary", "payout_fixed_day": None, "mrc_gross_up": 0.915,
         # OWNER RULING 2026-12-19: no payout day. Rung 1 lands a few days after the ACTIVATION;
         # every later rung lands once the subscriber has paid that month's bill. This ladder starts
         # at rung 2, so only the later lag is ever read — the first is seeded anyway so a test can
         # prove it is NOT applied to a rung it does not govern.
         "first_rung_lag_days": 10, "later_rung_lag_days": 7,
         "effective_date": "2026-01-01", "notes": "OWNER DIRECTIVE 2026-12-09"},
        # A rate that says WHAT but not WHEN. It must be counted as incomplete and must not be
        # completed with an assumption — absence is never a declaration.
        {"id": "ec-2", "org_id": ORG_HOUSE, "carrier_id": None, "product_key": None,
         "component_key": "activation", "plan_category": None, "rate_type": "flat", "value": 25.0,
         "first_month": None, "duration_months": None, "payout_day_convention": None,
         "payout_fixed_day": None, "mrc_gross_up": None,
         "first_rung_lag_days": None, "later_rung_lag_days": None, "effective_date": "2026-01-01",
         "notes": None},
    ])
    # THE OWED SIDE — the per-IMEI payable ledger the SHARED read answers off.
    fake_supabase.seed("commcalc.device_payable_ledger", [
        {"org_id": ORG_HOUSE, "due_date": "2026-11-06", "net_owed": 120.00, "owed": 120.00,
         "store": STORE_HOUSE, "imei": "111", "device_model": "A", "status": "on_inventory"},
        {"org_id": ORG_HOUSE, "due_date": "2026-11-10", "net_owed": 80.00, "owed": 80.00,
         "store": STORE_HOUSE, "imei": "222", "device_model": "A", "status": "on_inventory"},
        {"org_id": ORG_LUXE, "due_date": "2026-11-06", "net_owed": 55.00, "owed": 55.00,
         "store": STORE_LUXE, "imei": "333", "device_model": "B", "status": "on_inventory"},
        # Vzone owes money but has declared no payout cycle — the asymmetric case, which is the one
        # that proves an unknown half does not hide the known half.
        {"org_id": ORG_VZONE, "due_date": "2026-11-06", "net_owed": 40.00, "owed": 40.00,
         "store": "V-1", "imei": "444", "device_model": "C", "status": "on_inventory"},
    ])
    # The mig-314 account -> store index, so the account-keyed feed can be narrowed by store at all.
    fake_supabase.seed("commcalc.raw_ma_fulfillment", [
        {"org_id": ORG_LUXE, "tspid": ACCOUNT_LUXE, "business_address": STORE_LUXE},
    ])
    fake_supabase.seed("commcalc.store_mapping", [
        {"org_id": ORG_HOUSE, "store_address": STORE_HOUSE, "market": "LI"},
        {"org_id": ORG_LUXE, "store_address": STORE_LUXE, "market": "NJ"},
    ])
    return fake_supabase


# ── the tenant that declares a semi-monthly cycle ────────────────────────────────────────────────
def test_house_tenant_sees_its_own_money_on_its_own_declared_pay_day(wired, api_client):
    r = api_client.get(_q(ORG_HOUSE))
    assert r.status_code == 200
    out = r.json()
    # Both earning days are before the 6th, so both land on the 6th — the tenant's own declaration.
    assert out["total_in"] == 500.00
    assert out["expected_declared"] is True
    assert out["expected_source"] == "raw_payment_detail"
    by_day = {d["date"]: d for d in out["days"]}
    assert by_day["2026-11-06"]["expected_in"] == 500.00
    # The OWED side is the shared read's own figure, unchanged.
    assert out["total_out"] == 200.00
    assert out["owed_source"] == "device_ledger"
    # And the net is folded per day, then added up.
    assert by_day["2026-11-06"]["net"] == 380.00
    assert by_day["2026-11-10"]["net"] == -80.00
    assert out["total_net"] == 300.00


def test_the_running_position_carries_an_opening_balance_forward(wired, api_client):
    out = api_client.get(_q(ORG_HOUSE, "opening_balance=1000")).json()
    by_day = {d["date"]: d for d in out["days"]}
    assert by_day["2026-11-05"]["running"] == 1000.00
    assert by_day["2026-11-06"]["running"] == 1380.00
    assert by_day["2026-11-10"]["running"] == 1300.00
    assert out["closing_balance"] == 1300.00


# ── the tenant whose feed, column and cadence are all different ──────────────────────────────────
def test_a_second_tenant_answers_off_a_different_feed_column_and_cadence(wired, api_client):
    out = api_client.get(_q(ORG_LUXE)).json()
    assert out["expected_source"] == "raw_ma_commission"
    assert out["total_in"] == 250.00
    # Earned 4 Nov, a declared monthly 15th → the 15th.
    assert {d["date"]: d["expected_in"] for d in out["days"]}["2026-11-15"] == 250.00
    assert out["total_out"] == 55.00


def test_no_tenants_declaration_answers_another_tenants_read(wired, api_client):
    """THE NEGATIVE, and it is the half of the multi-tenant rule that hides. Both tenants' rows sit
    in both physical tables; only org-scoping on every read keeps them apart."""
    house = api_client.get(_q(ORG_HOUSE)).json()
    luxe = api_client.get(_q(ORG_LUXE)).json()
    assert house["total_in"] == 500.00          # never 500 + 9,999
    assert luxe["total_in"] == 250.00           # never 250 + 7,777
    assert house["total_out"] == 200.00         # never 200 + 55
    assert luxe["total_out"] == 55.00


# ── the two tenants that have declared nothing ───────────────────────────────────────────────────
def test_an_undeclared_tenant_is_not_measured_and_never_zero(wired, api_client, org=ORG_VZONE):
    """$0.00 would read as "no carrier owes us anything", which is a sentence about the carrier while
    the truth is a sentence about the setup. The two must not be the same answer."""
    out = api_client.get(_q(org)).json()
    assert out["expected_declared"] is False
    assert out["in_measured"] is False
    assert out["total_in"] is None
    assert all(d["expected_in"] is None for d in out["days"])
    # AND IT REFUSES TO NET: a cash position computed against an unknown is wrong by exactly the
    # amount nobody measured.
    assert out["total_net"] is None
    assert out["closing_balance"] is None
    assert all(d["net"] is None and d["running"] is None for d in out["days"])
    # The side it DID measure is still shown in full — one unknown half must not hide the known one.
    assert out["out_measured"] is True
    assert out["total_out"] == 40.00
    # And it says what is missing, in words.
    assert "declare" in (out["expected_note"] or "").lower()


def test_a_tenant_with_neither_side_measured_says_so_on_both(wired, api_client):
    """NY Logistics has no declaration and no payable rows. BOTH sides read not measured — and an
    empty owed read is not $0.00 owed either, which is `owed_read`'s own contract."""
    out = api_client.get(_q(ORG_NYL)).json()
    assert out["expected_declared"] is False and out["in_measured"] is False
    assert out["owed_source"] is None and out["out_measured"] is False
    assert out["total_in"] is None and out["total_out"] is None and out["total_net"] is None


# ── the filters are the window the money is READ through, not a client narrowing ─────────────────
def test_the_store_filter_narrows_both_sides_server_side(wired, api_client):
    out = api_client.get(_q(ORG_HOUSE, f"store={STORE_HOUSE}")).json()
    assert out["total_in"] == 500.00 and out["total_out"] == 200.00
    # A STORE THAT HAS NOTHING IS A MEASURED ZERO, not an unknown: the declaration answered and
    # nothing was there. Reading row count as measurement printed "not measured" here, which would
    # have made a quiet store look like a setup fault forever.
    none = api_client.get(_q(ORG_HOUSE, "store=B-9999")).json()
    assert none["in_measured"] is True and none["total_in"] == 0.0
    # THE OUT SIDE IS ASYMMETRIC HERE, and it is the SHARED home's contract rather than this
    # report's choice: `owed_read` returns `source: None` when neither of its sources produced a
    # row, deliberately, so that an empty read is never "$0.00 is owed". Under a filter that matches
    # nothing that reads as not measured — the same answer the Daily Owed screen gives — and
    # overriding it here would be a SECOND opinion about whether we owe anything, which is worse
    # than the asymmetry. Stated in the module docstring and index §PAYABLES-02.6, not papered over.
    assert none["out_measured"] is False and none["total_out"] is None
    assert none["total_net"] is None


def test_the_market_filter_narrows_both_sides_server_side(wired, api_client):
    assert api_client.get(_q(ORG_HOUSE, "market=LI")).json()["total_in"] == 500.00
    other = api_client.get(_q(ORG_HOUSE, "market=NJ")).json()
    assert other["in_measured"] is True and other["total_in"] == 0.0


def test_a_narrower_window_is_applied_at_READ_time_and_nothing_lands_on_the_edge_day(wired, api_client):
    """Both sides are read THROUGH the window, so money dated outside it never reaches the fold at
    all — `out_of_span` is a guard against a caller handing wider rows, and must stay zero here. The
    thing that must never happen is the 6th's 500.00 being clamped onto the 8th."""
    out = api_client.get(f"{PATH}?start=2026-11-08&end=2026-11-09&org_id={ORG_HOUSE}").json()
    assert out["in_measured"] is True and out["total_in"] == 0.0
    assert out["out_of_span_in"] == 0.0
    assert all(d["expected_in"] == 0.0 for d in out["days"])
    # Nothing from the 6th was clamped onto the edge day, which is the thing that must never happen.
    assert all(d["owed_out"] in (0.0, None) for d in out["days"])


# ── every figure names its rows, and a panel cannot total what the screen refused ────────────────
def test_the_three_figures_drill_and_tie_out(wired, api_client):
    out = api_client.get(_q(ORG_HOUSE)).json()
    drills = out["drilldowns"]
    assert sorted(drills) == ["total_in", "total_net", "total_out"]
    for key in drills:
        assert drills[key]["tie_out"]["ties"] is True
    # The panels name THIS TENANT'S OWN declared relation, not a literal.
    tables = {o["table"] for r in drills["total_in"]["rows"] for o in r["origins"]}
    assert tables == {"raw_payment_detail"}
    # The closing balance deliberately has NO panel: the opening balance is not a row, so no set of
    # records adds up to it (§CORE-17.3h).
    assert "closing_balance" not in drills


def test_an_unmeasured_side_gets_no_panel_at_all(wired, api_client):
    """A panel over an unmeasured figure would total something the cell above it refused to show."""
    out = api_client.get(_q(ORG_NYL)).json()
    assert out["drilldowns"] == {}
    half = api_client.get(_q(ORG_VZONE)).json()
    assert sorted(half["drilldowns"]) == ["total_out"]


# ── the declaration endpoints ────────────────────────────────────────────────────────────────────
def test_the_declaration_read_offers_only_cadences_and_feeds_that_can_answer(wired, api_client):
    from app.modules.payables import receipt_schedule as rs
    out = api_client.get(f"{SOURCES_PATH}?org_id={ORG_HOUSE}").json()
    assert [r["label"] for r in out["rows"]] == ["carrier statement"]
    assert out["cadences"] == list(rs.CADENCES)
    # A feed the lineage registry declares has NO day column cannot be placed on a calendar, so it
    # is not offered as a choice — the registry's None is a declaration and is honoured.
    assert "raw_payment_detail" in out["candidate_tables"]
    assert "mi_residual" not in out["candidate_tables"]


def test_a_declaration_naming_an_undatable_feed_is_refused_rather_than_stored(wired, api_client):
    r = api_client.put(f"{SOURCES_PATH}?org_id={ORG_VZONE}",
                       json={"source_table": "mi_residual", "amount_field": "amount",
                             "payout_cadence": "monthly", "payout_day_of_month": 15})
    assert r.status_code == 400
    assert "day" in r.json()["detail"].lower()


def test_a_cadence_the_home_has_never_ruled_on_cannot_be_saved(wired, api_client):
    r = api_client.put(f"{SOURCES_PATH}?org_id={ORG_VZONE}",
                       json={"source_table": "raw_payment_detail", "amount_field": "amount",
                             "payout_cadence": "whenever_they_feel_like_it"})
    assert r.status_code == 400


def test_declaring_a_cycle_fills_a_previously_unmeasured_calendar(wired, api_client):
    """The whole loop, end to end: the tenant that read NOT MEASURED declares its cycle and the
    calendar answers — with no code change, which is what config-never-code means here."""
    fake = wired
    fake.seed("commcalc.raw_payment_detail", fake._store["commcalc.raw_payment_detail"] + [
        {"org_id": ORG_VZONE, "payment_date": "2026-11-02", "amount": 300.00,
         "business_address": "V-1"}])
    before = api_client.get(_q(ORG_VZONE)).json()
    assert before["total_in"] is None

    r = api_client.put(f"{SOURCES_PATH}?org_id={ORG_VZONE}",
                       json={"label": "carrier statement", "source_table": "raw_payment_detail",
                             "amount_field": "amount", "payout_cadence": "weekly",
                             "payout_weekday": 4})
    assert r.status_code == 200

    after = api_client.get(_q(ORG_VZONE)).json()
    assert after["expected_declared"] is True
    # Earned Mon 2 Nov, declared pay weekday Friday → Fri 6 Nov 2026.
    assert {d["date"]: d["expected_in"] for d in after["days"]}["2026-11-06"] == 300.00
    assert after["total_in"] == 300.00
    # And it still sees only ITS OWN money, with the two other tenants' rows in the same table.
    assert after["total_in"] == 300.00


# ═════════════════════════════════════════════════════════════════════════════════════════════════
# §PAYABLES-03 — the calendar reads the feed that states the dates.
#
# EVERY TEST BELOW WAS RED BEFORE THE FIX, and the first one is the live defect itself: measured
# against production on 2026-12-17 the processor-fed tenant's calendar was entirely blank, with
# `column raw_ma_commission.business_address does not exist` as its only content, while the house
# org's showed $268,202.70 in against $75,724.20 out for the same month.
# ═════════════════════════════════════════════════════════════════════════════════════════════════

def test_the_account_keyed_tenant_can_read_its_own_declaration_at_all(wired, api_client):
    """★ THE LIVE DEFECT ★. The declared feed names its store `merchant_account_id`; the read asked
    every feed for `business_address`, so this tenant's inbound half reported a setup fault."""
    out = api_client.get(_q(ORG_LUXE)).json()
    assert out["expected_error"] is None, out["expected_error"]
    assert out["expected_declared"] is True
    assert out["in_measured"] is True
    assert out["total_in"] == 250.00


def test_a_blank_inbound_no_longer_blanks_the_measured_owed_half(wired, api_client):
    """THE BLAST RADIUS, asserted rather than described. An unmeasured inbound correctly refuses to
    net — which means a read fault on one side erased the other side's real figures from the screen.
    With the declaration readable, both halves answer."""
    out = api_client.get(_q(ORG_LUXE)).json()
    assert out["out_measured"] is True
    assert out["total_out"] == 55.00
    by_day = {d["date"]: d for d in out["days"]}
    assert by_day["2026-11-06"]["owed_out"] == 55.00
    assert by_day["2026-11-06"]["net"] is not None


def test_the_response_names_which_column_named_the_store_and_what_kind_of_key_it_is(wired, api_client):
    """A reader must be able to tell an account-keyed feed from a store-keyed one without opening
    the setup screen — the two narrow differently and one of them cannot name a door."""
    out = api_client.get(_q(ORG_LUXE)).json()
    src = out["expected_sources"][0]
    assert src["store_column"] == "merchant_account_id"
    assert src["store_key_kind"] == "account"
    house = api_client.get(_q(ORG_HOUSE)).json()["expected_sources"][0]
    assert house["store_column"] == "business_address"
    assert house["store_key_kind"] == "store"


def test_a_store_filter_on_an_account_keyed_feed_resolves_through_the_account_index(wired, api_client):
    """The account number is never compared with store spellings — that matches nothing and reads as
    "this store sold none". It is resolved to a store through the mig-314 index first."""
    kept = api_client.get(_q(ORG_LUXE, f"store={STORE_LUXE}")).json()
    assert kept["total_in"] == 250.00
    missed = api_client.get(_q(ORG_LUXE, "store=NOT-A-STORE-OF-THIS-TENANT")).json()
    # A complete declaration that matched no row is a real $0.00, not a setup fault (§PAYABLES-02).
    assert missed["in_measured"] is True
    assert missed["total_in"] == 0.00


def test_one_tenants_declaration_still_never_answers_anothers_read(wired, api_client):
    """The multi-tenant rule, re-asserted on the NEW path: both tenants' rows sit in the same
    physical tables and the house org has a $7,777 row inside the other tenant's declared feed."""
    house = api_client.get(_q(ORG_HOUSE)).json()
    assert house["expected_source"] == "raw_payment_detail"
    assert house["total_in"] == 500.00            # not 500 + 7777, and not 9999
    luxe = api_client.get(_q(ORG_LUXE)).json()
    assert luxe["total_in"] == 250.00             # not 250 + 9999


def test_a_tenant_that_declared_nothing_still_reads_as_unknown_and_not_as_zero(wired, api_client):
    """The half of the rule that hides: zero looks like an answer. Vzone owes money and has declared
    no payout cycle, so its inbound is UNKNOWN and the net is withheld."""
    out = api_client.get(_q(ORG_VZONE)).json()
    assert out["expected_declared"] is False
    assert out["in_measured"] is False
    assert out["total_in"] is None and out["total_net"] is None
    assert out["total_out"] == 40.00              # the measured half is still shown in full


def test_the_fourth_tenant_declares_nothing_and_owes_nothing_and_says_both(wired, api_client):
    out = api_client.get(_q(ORG_NYL)).json()
    assert out["expected_declared"] is False
    assert out["owed_source"] is None             # never "$0.00 is owed"
    assert out["total_net"] is None


# ══════════════════════════════════════════════════════════════════════════════════════════════════
# §PAYABLES-04 — THE FORWARD HALF: WHAT IS STILL COMING, AND WHEN
#
# OWNER ASK 2026-12-19: *"i need to know the date of expected commision when we will get paid based on
# the activation date and also with a date range report what amount im getting paid on a certain days
# for teh date range selected ... then it will give one report where the commision date is coinciding
# with the invoice due date and what is the net amount postive or negative for that day"*.
#
# The IN side above reads a feed, so it can only show money that has already posted; asked for a
# future month it is empty, and an empty future reads as "nothing is coming". These tests are about
# the leg that fills it — and mostly about what it REFUSES to fill it with. Three of the four tenants
# declare no trailing schedule, and every assertion that they get a SENTENCE rather than a zero is
# the multi-tenant rule's other half: nothing declared means nothing identified, and the surface says
# so.
# ══════════════════════════════════════════════════════════════════════════════════════════════════
FUTURE = "start=2027-01-01&end=2027-01-31"


def _pq(org, extra=""):
    return f"{PROJ_PATH}?{FUTURE}&org_id={org}" + (f"&{extra}" if extra else "")


def test_the_tenant_that_declared_a_ladder_gets_dated_future_money(wired, api_client):
    out = api_client.get(_pq(ORG_LUXE, "as_of=2026-12-19")).json()
    assert out["declared"] is True
    assert out["total"] > 0
    assert out["days"], "a declared ladder over real activations must place money on days"
    # The total is the SUM OF THE DAYS and never a second arithmetic over the same inputs
    # (§CORE-17.3h): a figure with no set of rows adding up to it cannot be tied out.
    assert out["total"] == round(sum(d["projected_in"] for d in out["days"]), 2)


def test_every_projected_rung_is_inside_the_declared_ladder(wired, api_client):
    out = api_client.get(_pq(ORG_LUXE, "as_of=2026-12-19")).json()
    for d in out["days"]:
        for rung in d["rungs"]:
            assert 2 <= rung <= 6, f"rung {rung} is outside the declared months 2-6"


def test_the_amount_is_the_declared_rate_over_the_grossed_up_list_price(wired, api_client):
    """36.60 net / 0.915 = 40.00 list; 75% of that is 30.00 a rung. The gross-up is the part that
    moves money: applying the rate to the netted column would quietly pay 27.45."""
    out = api_client.get(_pq(ORG_LUXE, "as_of=2026-12-19")).json()
    amounts = {d["projected_in"] for d in out["days"]}
    assert amounts, "no projected days to check"
    assert amounts == {30.0}, f"expected 30.00 a rung, got {sorted(amounts)}"


def test_a_tenant_that_declared_nothing_is_told_rather_than_shown_a_zero(wired, api_client):
    for org in (ORG_VZONE, ORG_NYL):
        out = api_client.get(_pq(org)).json()
        assert out["declared"] is False
        assert out["total"] is None, "an undeclared schedule must never total 0.00"
        assert out["days"] == []
        assert out["note"], "a refusal has to say what to declare"


def test_a_rate_that_says_what_but_not_when_is_counted_not_completed(wired, api_client):
    """The house org declares a flat $25 activation rate with no first month, no duration and no day
    convention. A partial ladder is NO ladder, and the count is on the face of the report so the
    owner can see there is a declaration half-made rather than none at all."""
    out = api_client.get(_pq(ORG_HOUSE)).json()
    assert out["declared"] is False
    assert out["ladders_incomplete"] == 1
    assert out["total"] is None


def test_one_tenants_ladder_never_reaches_another(wired, api_client):
    """Luxelink's declaration and the house org's activations sit in the same physical tables. An
    unscoped read would price one company's lines with the other's contract."""
    luxe = api_client.get(_pq(ORG_LUXE, "as_of=2026-12-19")).json()
    assert luxe["declared"] is True and luxe["total"] > 0
    for org in (ORG_HOUSE, ORG_VZONE, ORG_NYL):
        other = api_client.get(_pq(org)).json()
        assert other["declared"] is False
        assert other["total"] is None


def test_the_caveats_travel_with_every_answer(wired, api_client):
    """The day is a convention and the figure is a ceiling. Both are the server's words, so the page
    cannot word them a second way and drift."""
    out = api_client.get(_pq(ORG_LUXE, "as_of=2026-12-19")).json()
    assert out["spread_note"] and "month" in out["spread_note"].lower()
    assert out["ceiling_note"]
    assert out["feed"]["table"] == "raw_ma_commission"
    assert out["feed"]["mrc_basis"] == "net"


def test_a_rung_that_has_already_fallen_due_is_held_back_and_counted(wired, api_client):
    """What has already landed is MEASURED on the other side of the calendar. Projecting it again
    would put one dollar on the calendar twice — so it is held back, and counted, because a rung that
    fell due and was never paid is itself worth seeing."""
    out = api_client.get(f"{PROJ_PATH}?start=2026-11-01&end=2027-06-30&as_of=2026-12-19"
                         f"&org_id={ORG_LUXE}").json()
    leg = out["ladders"][0]
    assert leg["already_due_rows"] >= 1
    assert leg["already_due_amount"] > 0
    for d in out["days"]:
        assert d["date"] > "2026-12-19", "a rung at or before the as-of date must not be projected"


# ── the combined grid: commission coming in against phone invoices falling due ────────────────────
def test_the_calendar_carries_both_halves_and_nets_them_per_day(wired, api_client):
    out = api_client.get(f"{PATH}?{FUTURE}&as_of=2026-12-19&org_id={ORG_LUXE}").json()
    assert out["projected_total"] is not None
    for d in out["days"]:
        if d["net_with_projected"] is None:
            continue
        assert d["net_with_projected"] == round(
            (d["expected_in"] or 0.0) + (d["projected_in"] or 0.0) - (d["owed_out"] or 0.0), 2)


def test_turning_the_forecast_on_moves_no_measured_figure(wired, api_client):
    """The forecast is drawn BESIDE the proven netting, never inside it. A cent of movement here
    would mean the two had been folded together somewhere, and a reader could no longer tell which
    of the two they were acting on."""
    for org in (ORG_HOUSE, ORG_LUXE, ORG_VZONE, ORG_NYL):
        off = api_client.get(_q(org, "with_projection=false")).json()
        on = api_client.get(_q(org)).json()
        for k in ("total_in", "total_out", "total_net", "opening_balance", "closing_balance",
                  "in_measured", "out_measured"):
            assert off[k] == on[k], f"{k} moved for {org} when the forecast was switched on"
        for a, b in zip(off["days"], on["days"]):
            for k in ("date", "expected_in", "owed_out", "net", "running"):
                assert a[k] == b[k], f"{k} moved on {a['date']} for {org}"


def test_the_combined_net_is_withheld_unless_both_halves_exist(wired, api_client):
    """A forecast plus an unknown is not a cash position. Two of these tenants have no measured owed
    read and three have no declared ladder, and none of them gets a combined figure."""
    for org in (ORG_HOUSE, ORG_VZONE, ORG_NYL):
        out = api_client.get(f"{PATH}?{FUTURE}&org_id={org}").json()
        assert out["projected_total"] is None
        assert out["total_net_with_projected"] is None
        for d in out["days"]:
            assert d["net_with_projected"] is None


# ── the regression for the defect this change found in production ────────────────────────────────
def test_the_inbound_total_is_the_same_on_every_read(wired, api_client):
    """THE DEFECT, REPRODUCED. The inbound read paged `.order(payment_date).range(...)` — an order
    that is only PARTIAL, because a payment date is not unique. The rows sharing a date had no
    position of their own, so PostgREST was free to serve a different slice of each page boundary on
    every request: measured live on the house org, three successive reads of December 2026 returned
    $291,655.15, $312,712.39 and $341,146.07 from a table nothing was writing to. The read was
    drawing a different sample each time."""
    for org in (ORG_HOUSE, ORG_LUXE, ORG_VZONE, ORG_NYL):
        seen = {tuple(api_client.get(_q(org)).json()[k]
                      for k in ("total_in", "total_out", "total_net")) for _ in range(4)}
        assert len(seen) == 1, f"{org} returned {len(seen)} different totals from one window"


# ═════════════════════════════════════════════════════════════════════════════════════════════════
# §PAYABLES-04.8 — OWNER RULING 2026-12-19: THE CARRIER PAYS N DAYS AFTER AN EVENT, NOT ON A DAY
#
# *"we are not decalring a fixed day as the first commission comes within 10-3 days of the date a line
# is activated and the second month is paid when after the customer pays the second bill and there
# on."* The seeded LuxeLink ladder declares both lags; the house rate declares neither and is
# incomplete for other reasons besides. These assert the lag END TO END, through the real endpoint.
# ═════════════════════════════════════════════════════════════════════════════════════════════════
def test_a_projected_rung_lands_the_declared_days_after_its_billing_day(wired, api_client):
    """The seeded ladder is rungs 2-6, anniversary, later lag 7 days. An activation on the 14th is
    therefore billed on the 14th and paid on the 21st — the 21st is the assertion, because the 14th
    would mean the lag never reached the arithmetic."""
    out = api_client.get(_pq(ORG_LUXE)).json()
    assert out["declared"] is True
    rows = out["rows"]
    assert rows, "no projected rows to check"
    acts = {r["activation_date"] for r in rows}
    assert acts, "a projected row must name the activation it came from"
    for r in rows:
        billing_day = int(r["activation_date"][8:10])
        landed = datetime.date.fromisoformat(r["date"])
        # The lag may carry the money into the next month, so the day-of-month is not billing_day + 7
        # in general. What IS invariant is the gap from the rung's own billing day.
        period = cl.period_of_leg(r["activation_date"], r["rung"])
        billed = datetime.date(int(period[:4]), int(period[5:7]),
                              min(billing_day, calendar.monthrange(int(period[:4]),
                                                                   int(period[5:7]))[1]))
        assert (landed - billed).days == 7, (
            f"rung {r['rung']} of {r['activation_date']} billed {billed} landed {landed}")


def test_the_endpoint_reports_the_lags_it_used_and_does_not_nag_about_one_it_never_needed(
        wired, api_client):
    out = api_client.get(_pq(ORG_LUXE)).json()
    lad = out["ladders"][0]
    assert lad["later_rung_lag_days"] == 7.0
    # The ladder starts at rung 2, so it has no rung 1 and the first-rung lag governs nothing here.
    # The notice must stay silent rather than training the reader to ignore it.
    assert lad["lag_note"] is None
    assert out["lag_note"] is None


def test_the_bill_payment_mechanism_is_on_the_payload_so_the_screen_need_not_invent_it(
        wired, api_client):
    out = api_client.get(_pq(ORG_LUXE)).json()
    assert out["bill_paid_note"], "why a trailing month arrives when it does belongs on the answer"
    assert "bill" in out["bill_paid_note"].lower()


def test_a_lag_crossing_a_month_boundary_is_placed_in_the_month_it_actually_LANDS_in(
        wired, api_client):
    """The calendar is a cash calendar, so a rung billed on the 28th and paid a week later belongs on
    the following month's grid. Asserted against the day grid, not just the rows, because the grid is
    what a reader nets an invoice against."""
    out = api_client.get(_pq(ORG_LUXE)).json()
    by_date = {d["date"]: d for d in out["days"]}
    for r in out["rows"]:
        assert r["date"] in by_date, "every projected row must appear on the day it lands on"
    assert round(sum(d["projected_in"] for d in out["days"]), 2) == out["total"]


def test_a_tenant_with_no_declared_ladder_still_gets_no_lag_sentence_instead_of_a_date(
        wired, api_client):
    for org in (ORG_HOUSE, ORG_VZONE, ORG_NYL):
        out = api_client.get(_pq(org)).json()
        assert out["declared"] is False
        assert out["total"] is None
        assert out["note"], "an undeclared tenant is told so in words"


# ══════════════════════════════════════════════════════════════════════════════════════════════════
# HOW MUCH OF THE FORECAST THE CARRIER IS OBLIGED TO PAY (index §COMMCALC-141)
#
# `projected_receipts.project` answered this from the day it shipped and the ENDPOINT dropped it, so
# the figure existed and no human could see it — the un-wired-registry class (§19.18). Measured live
# on the tenant with a stepped ladder, 23 Dec 2026 - 31 Jan 2027: $190,437.56, of which $115,896.47
# (60.9%) is incentive funding the agreement does not oblige the carrier to pay.
# ══════════════════════════════════════════════════════════════════════════════════════════════════
SPLIT = ("contractual_total", "withdrawable_total", "unstated_total")


def test_the_forecast_says_how_much_of_itself_the_carrier_may_withdraw(wired, api_client):
    out = api_client.get(_pq(ORG_LUXE, "as_of=2026-12-19")).json()
    assert all(f in out for f in SPLIT), [f for f in SPLIT if f not in out]
    assert round(sum(out[f] or 0.0 for f in SPLIT), 2) == out["total"]


def test_a_ladder_that_states_no_promise_is_reported_as_unstated_not_as_owed(wired, api_client):
    """This tenant's seeded ladder says nothing about whether the money is owed. Silence must not be
    read as a promise: it is reported on its own, and the sentence saying so travels with it."""
    out = api_client.get(_pq(ORG_LUXE, "as_of=2026-12-19")).json()
    assert out["unstated_total"] == out["total"]
    assert out["contractual_total"] == 0.0 and out["withdrawable_total"] == 0.0
    assert out["unstated_kind_note"]
    assert out["withdrawable_note"] is None


def test_a_withdrawable_rate_moves_the_money_into_the_withdrawable_column(wired, api_client):
    """THE REGRESSION, from the other side: declare the promise and the split must move. Without it
    every one of these dollars reads as owed under the agreement."""
    before = api_client.get(_pq(ORG_LUXE, "as_of=2026-12-19")).json()
    wired.seed("commcalc.carrier_expected_comp", [
        {"id": "ec-1", "org_id": ORG_LUXE, "carrier_id": None, "product_key": None,
         "component_key": "trailing residual", "plan_category": None, "rate_type": "pct_mrc",
         "value": 0.75, "first_month": 2, "duration_months": 6,
         "payout_day_convention": "anniversary", "payout_fixed_day": None, "mrc_gross_up": 0.915,
         "first_rung_lag_days": 10, "later_rung_lag_days": 7, "rung": None,
         "commission_kind": "spf", "spf_notice_days": 5, "spf_ends_on": None,
         "effective_date": "2026-01-01", "notes": "OWNER DIRECTIVE 2026-12-09"},
    ])
    after = api_client.get(_pq(ORG_LUXE, "as_of=2026-12-19")).json()
    assert after["total"] == before["total"], "declaring the PROMISE must not move the MONEY"
    assert after["withdrawable_total"] == after["total"]
    assert after["unstated_total"] == 0.0
    assert after["withdrawable_note"]


def test_the_calendar_carries_the_split_on_to_its_reader(wired, api_client):
    """The cash calendar embeds the forecast. A total that arrives there without its split would
    report discretionary money as owed on the screen the owner actually reads."""
    out = api_client.get(_q(ORG_LUXE, "with_projection=1&as_of=2026-12-19")).json()
    proj = out.get("projected") or {}
    assert all(f in proj for f in SPLIT), [f for f in SPLIT if f not in proj]
    assert round(sum(proj[f] or 0.0 for f in SPLIT), 2) == (proj["total"] or 0.0)


def test_a_tenant_that_declared_no_ladder_gets_no_split_to_misread(wired, api_client):
    for org in (ORG_HOUSE, ORG_VZONE, ORG_NYL):
        out = api_client.get(_pq(org, "as_of=2026-12-19")).json()
        assert out["declared"] is False
        assert out.get("total") is None
        assert all(out.get(f) is None for f in SPLIT)
