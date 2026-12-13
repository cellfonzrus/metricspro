"""INTEGRATION: the Account module's store/market filter IS the P&L's, over a seeded double.

OWNER REPORT 2026-12-12: *"ALSO THE store filter in p&l should be same as in the gross profit and
account module should have the store picker and market filters"*. Index §58.10.

The Account hub had no filter at all, and the rule for the one it gets is that it must not be a
second one: both pages answer a filtered question through `statement_filter.filtered_statement`,
so a tile and the report it links to cannot disagree. What this file asserts through the REAL
handlers:

  1. the hub unfiltered is byte-for-byte what it was — the filter arguments change nothing absent
  2. a store filter returns the SAME net income the P&L's filtered read returns, to the cent
  3. a market filter returns the sum of that market's stores, and no other market's
  4. a filter that binds NO store publishes no figures and says so — never a statement of zeros
  5. COMPANY rollups are dropped under a filter and the reason is stated, because a company total
     over a store subset is a figure this read cannot state
  6. two tenants, and one tenant's stores can never be bound from the other's request

    python3 -m pytest tests/integration/test_report_filters_one_vocabulary.py -q
"""
import pytest

HOUSE = "00000000-0000-0000-0000-000000000001"
OTHER = "854f6d7b-6590-4e4d-88ab-646f560d4f4c"
PERIOD = "October 2026"

PA_STORE = "1 S 60th street"
PA_STORE_ROSTER = "1 S 60th St, Philadelphia"
NJ_STORE = "228 N Wood Ave"
LUX_STORE = "18226 Kedzie Ave"


def _pl_payload(revenue, cogs, opex, scope_key, scope_label=None):
    gp = round(revenue - cogs, 2)
    return {"scope_key": scope_key, "scope_label": scope_label, "statement_type": "pl",
            "period": PERIOD, "gross_profit": gp, "net_income": round(gp - opex, 2),
            "net_operating_income": round(gp - opex, 2),
            # THE LINES ARE NOT DECORATION. `statement_filter.aggregate` re-adds a filtered
            # statement FROM THE LINES of the stores it bound — it may not read a subtotal, because
            # a subtotal is the figure for a scope nobody selected. A fixture that supplied
            # subtotals alone passed `pl_totals` and aggregated to 0.00, which is exactly the
            # fixture-shaped blindness §58.9 was bitten by.
            "sections": [{"name": "Revenue", "type": "revenue", "subtotal": revenue,
                          "lines": [{"key": "carrier_comm", "label": "Carrier commission",
                                     "amount": revenue}]},
                         {"name": "Cost of Goods Sold", "type": "cogs", "subtotal": cogs,
                          "lines": [{"key": "device_cost", "label": "Device cost",
                                     "amount": cogs}]},
                         {"name": "Operating Expenses", "type": "opex", "subtotal": opex,
                          "lines": [{"key": "rent", "label": "Rent", "amount": opex}]},
                         {"name": "Other", "type": "other", "subtotal": 0.0, "lines": []}]}


@pytest.fixture
def books(fake_supabase):
    db = fake_supabase
    # THE ROSTER spells the PA store differently from the statements and the feed rows — the live
    # divergence this work exists for.
    db.seed("storeops.stores", [
        {"id": "s1", "org_id": HOUSE, "store_code": "B-1", "store_address": PA_STORE_ROSTER,
         "address": PA_STORE_ROSTER, "market": "PA", "is_active": True},
        {"id": "s2", "org_id": HOUSE, "store_code": "B-2", "store_address": NJ_STORE,
         "address": NJ_STORE, "market": "NJ", "is_active": True},
        {"id": "s3", "org_id": OTHER, "store_code": "L-1", "store_address": LUX_STORE,
         "address": LUX_STORE, "market": "Chicago", "is_active": True}])
    db.seed("commcalc.store_mapping", [
        {"id": "m1", "org_id": HOUSE, "store_code": "B-1", "store_address": PA_STORE,
         "market": "PA", "is_active": True},
        {"id": "m2", "org_id": HOUSE, "store_code": "B-2", "store_address": NJ_STORE,
         "market": "NJ", "is_active": True},
        {"id": "m3", "org_id": OTHER, "store_code": "L-1", "store_address": LUX_STORE,
         "market": "Chicago", "is_active": True}])
    db.seed("commcalc.account_statements", [
        {"id": "a0", "org_id": HOUSE, "period": PERIOD, "statement_type": "pl",
         "scope_key": "consolidated", "scope_label": None, "crosscheck_ok": True,
         "computed_at": "2026-12-10T23:19:14+00:00",
         "payload": _pl_payload(10000.0, 4000.0, 7000.0, "consolidated")},
        {"id": "a1", "org_id": HOUSE, "period": PERIOD, "statement_type": "pl",
         "scope_key": "store:" + PA_STORE, "scope_label": PA_STORE, "crosscheck_ok": True,
         "computed_at": "2026-12-10T23:19:14+00:00",
         "payload": _pl_payload(1000.0, 400.0, 200.0, "store:" + PA_STORE, PA_STORE)},
        {"id": "a2", "org_id": HOUSE, "period": PERIOD, "statement_type": "pl",
         "scope_key": "store:" + NJ_STORE, "scope_label": NJ_STORE, "crosscheck_ok": True,
         "computed_at": "2026-12-10T23:19:14+00:00",
         "payload": _pl_payload(500.0, 100.0, 90.0, "store:" + NJ_STORE, NJ_STORE)},
        {"id": "b1", "org_id": OTHER, "period": PERIOD, "statement_type": "pl",
         "scope_key": "store:" + LUX_STORE, "scope_label": LUX_STORE, "crosscheck_ok": True,
         "computed_at": "2026-12-10T23:19:14+00:00",
         "payload": _pl_payload(800.0, 300.0, 100.0, "store:" + LUX_STORE, LUX_STORE)},
    ])
    return db


def _overview(db, org, stores="", markets="", period=PERIOD):
    from app.modules.account import router as R
    R.sb = lambda: db                       # the handler reads its client through sb()
    # §CORE-80 2026-12-13: every endpoint of this module now asks the finance permission gate. THIS
    # FILE IS ABOUT THE STORE VOCABULARY, not about who may read it, so the gate is answered here as
    # "an administrator asked". Who may read the books is proved by
    # tests/integration/test_finance_read_needs_a_grant.py, which drives the real handlers with real
    # callers, and by harness_finance_read_needs_a_grant.py.
    # RESTORED AFTERWARDS, not left assigned: a module-level stub that outlives the call leaks into
    # every later test in the session, and the first thing it broke was the finance-gate suite
    # itself (which asserts that an ungranted caller is REFUSED). A stub that silently disables
    # another file's subject is worse than no stub.
    _real = R.require_finance_access
    R.require_finance_access = lambda *a, **k: None
    try:
        return R.overview(period, stores=stores, markets=markets, org_id=org)
    finally:
        R.require_finance_access = _real


def _pl_filtered(db, org, stores="", markets="", period=PERIOD):
    from app.modules.account import statement_filter as SF
    return SF.filtered_statement(db, org, period, "pl", "consolidated", stores, markets)


def _head(out):
    for s in out.get("scopes") or ():
        if s.get("scope_key") == "consolidated":
            return s
    return {}


class TestTheFilterArgumentsChangeNothingWhenAbsent:
    def test_the_unfiltered_hub_is_unchanged(self, books):
        out = _overview(books, HOUSE)
        assert out.get("filtered") is None and out.get("bound_nothing") is None
        assert _head(out)["net_income"] == -1000.00      # 10000 - 4000 - 7000


class TestOneMechanism:
    def test_a_store_filter_matches_the_pl_s_filtered_read_to_the_cent(self, books):
        hub = _overview(books, HOUSE, stores=PA_STORE)
        pl = _pl_filtered(books, HOUSE, stores=PA_STORE)
        from app.modules.account import analysis
        assert _head(hub)["net_income"] == analysis.pl_totals(pl["statement"])["net_income"]
        assert _head(hub)["net_income"] == 400.00        # 1000 - 400 - 200

    def test_the_roster_spelling_binds_the_statement_spelled_otherwise(self, books):
        """The owner picks what the roster offers; the books hold another spelling of it."""
        assert _overview(books, HOUSE, stores=PA_STORE_ROSTER).get("matched_stores") == 1

    def test_a_market_filter_binds_that_market_only(self, books):
        out = _overview(books, HOUSE, markets="PA")
        assert out["matched_stores"] == 1
        assert _head(out)["net_income"] == 400.00
        assert NJ_STORE not in (out.get("filtered_stores") or [])

    def test_two_stores_sum(self, books):
        out = _overview(books, HOUSE, stores=PA_STORE + "|" + NJ_STORE)
        assert out["matched_stores"] == 2
        assert _head(out)["net_income"] == 710.00        # 400 + (500-100-90)


class TestAFilterThatBindsNothingPublishesNoFigures:
    def test_an_unknown_store_states_its_refusal(self, books):
        out = _overview(books, HOUSE, stores="99 Nowhere Rd")
        assert out["bound_nothing"] is True
        assert out["matched_stores"] == 0
        assert _head(out).get("net_income") is None, "absent, never 0.00"
        assert "no stored statement" in (out.get("filter_note") or "").lower()

    def test_a_market_with_no_statements_states_its_refusal(self, books):
        out = _overview(books, HOUSE, markets="NYC")
        assert out["bound_nothing"] is True
        assert _head(out).get("net_income") is None


class TestCompanyRollupsAreDroppedAndSaidToBe:
    def test_a_company_scope_is_not_shown_beside_filtered_figures(self, books):
        # `seed` REPLACES a table, so the company row is appended to what the fixture already
        # stored — seeding it alone would have wiped the store statements and the test would then
        # have passed for the wrong reason (no company row shows when no row shows at all).
        books.seed("commcalc.account_statements", books.rows("commcalc.account_statements") + [
            {"id": "c1", "org_id": HOUSE, "period": PERIOD, "statement_type": "pl",
             "scope_key": "company:11111111-1111-1111-1111-111111111111",
             "scope_label": "A Company", "crosscheck_ok": True,
             "computed_at": "2026-12-10T23:19:14+00:00",
             "payload": _pl_payload(9000.0, 3000.0, 1000.0, "company:x", "A Company")}])
        # The entity must be DECLARED, or `coa.filter_org_scopes` drops its scope before this
        # read ever sees it and the test would pass with nothing to hide.
        books.seed("commcalc.companies", [{"id": "11111111-1111-1111-1111-111111111111",
                                           "org_id": HOUSE, "name": "A Company"}])
        unfiltered = _overview(books, HOUSE)
        assert [s for s in unfiltered["scopes"] if str(s["scope_key"]).startswith("company:")], \
            "the premise: the company rollup shows when nothing is filtered"
        out = _overview(books, HOUSE, stores=PA_STORE)
        assert not [s for s in out["scopes"] if str(s["scope_key"]).startswith("company:")]
        assert out.get("companies_hidden_by_filter") == 1


class TestOneTenantNeverReachesAnother:
    def test_the_other_tenants_store_cannot_be_bound_from_this_tenants_request(self, books):
        out = _overview(books, HOUSE, stores=LUX_STORE)
        assert out["bound_nothing"] is True
        assert _head(out).get("net_income") is None

    def test_each_tenant_filters_its_own_stores(self, books):
        assert _overview(books, OTHER, stores=LUX_STORE)["matched_stores"] == 1
