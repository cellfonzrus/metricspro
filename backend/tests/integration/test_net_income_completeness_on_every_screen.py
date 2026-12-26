"""INTEGRATION: the completeness of a net income reaches all three screens, through the real reads.

OWNER REPORT 2026-12-26: *"the net income is totally different from the gross profit and the p&l for
cellular services … fix it from the root problem - been doing this a long time and it is not getting
fixed, look at the sources and the index"*. Index §ACCOUNT-10.

MEASURED READ-ONLY FIRST (house org, 2026-12-26). The Account hub and the P&L agree to the cent on
every month. What made December's agreed figure unusable was that FIVE of its lines had not landed
through the period — `device_cost` to 2026-12-09 against `vip_reimb` to 2026-12-24, ~$230k of cost
absent — and the verdict saying so was computed, attached to the inputs, carried into the on-demand
statement's META, **and stored nowhere**, while all three screens read the stored snapshot.

WHAT THIS FILE TESTS, through the REAL reads over a seeded double:
  1. an incomplete month reads `incomplete` on the hub, the P&L read AND the Gross Profit report —
     one verdict, one sentence, three surfaces;
  2. a snapshot that stored no verdict reads `not_stated` and NEVER `complete` (the defect itself);
  3. a complete month says `complete` and the screens add nothing;
  4. the figures are byte-identical whether the verdict is there or not — display only;
  5. CROSS-TENANT: each tenant's verdict is its own, and one tenant's incompleteness never reaches
     the other's read (the 2026-10-30 multi-tenant rule);
  6. a withheld figure (§CORE-80) withholds its completeness too.

    python3 -m pytest tests/integration/test_net_income_completeness_on_every_screen.py -q
"""
import pytest

HOUSE = "00000000-0000-0000-0000-000000000001"
OTHER = "854f6d7b-6590-4e4d-88ab-646f560d4f4c"
PERIOD = "December 2026"
HOUSE_STORE = "1 House St"
OTHER_STORE = "2 Other Ave"

HOUSE_COVERAGE = {
    "period": PERIOD, "month_state": "open", "horizon": "2026-12-26", "basis": "deepest_feed",
    "measured": True, "short": ["vip_fees", "device_cost", "carrier_comm"],
    "note": "3 of this statement's lines have not landed through 2026-12-26.",
    "lines": {"device_cost": {"state": "short", "through": "2026-12-09", "days_short": 17,
                              "source": "asset_ledger.date_sold"}},
}
OTHER_COVERAGE = {
    "period": PERIOD, "month_state": "closed", "horizon": "2026-12-31", "basis": "calendar",
    "measured": True, "short": [],
    "note": "Every one of the 9 dated line(s) in this statement has landed through 2026-12-31.",
    "lines": {},
}


def _pl_payload(revenue, cogs, opex, scope_key, scope_label=None, coverage=None):
    gp = round(revenue - cogs, 2)
    p = {"scope_key": scope_key, "scope_label": scope_label, "statement_type": "pl",
         "period": PERIOD, "gross_profit": gp, "net_income": round(gp - opex, 2),
         "net_operating_income": round(gp - opex, 2),
         "sections": [{"name": "Revenue", "type": "revenue", "subtotal": revenue, "lines": []},
                      {"name": "Cost of Goods Sold", "type": "cogs", "subtotal": cogs, "lines": []},
                      {"name": "Operating Expenses", "type": "opex", "subtotal": opex, "lines": []},
                      {"name": "Other", "type": "other", "subtotal": 0.0, "lines": []}]}
    if coverage is not None:
        p["feed_coverage"] = coverage
    return p


def _seed(db, house_coverage=HOUSE_COVERAGE, other_coverage=OTHER_COVERAGE):
    db.seed("storeops.stores", [
        {"id": "s1", "org_id": HOUSE, "store_code": "B-1", "store_address": HOUSE_STORE,
         "address": HOUSE_STORE, "is_active": True},
        {"id": "s2", "org_id": OTHER, "store_code": "L-1", "store_address": OTHER_STORE,
         "address": OTHER_STORE, "is_active": True}])
    db.seed("commcalc.store_mapping", [
        {"id": "m1", "org_id": HOUSE, "store_code": "B-1", "store_address": HOUSE_STORE,
         "is_active": True},
        {"id": "m2", "org_id": OTHER, "store_code": "L-1", "store_address": OTHER_STORE,
         "is_active": True}])
    db.seed("commcalc.account_statements", [
        {"id": "a1", "org_id": HOUSE, "period": PERIOD, "statement_type": "pl",
         "scope_key": "consolidated", "scope_label": None, "crosscheck_ok": True,
         "computed_at": "2026-12-26T21:16:36+00:00",
         "payload": _pl_payload(727095.55, 118670.93, 278388.64, "consolidated",
                                coverage=house_coverage)},
        {"id": "a2", "org_id": HOUSE, "period": PERIOD, "statement_type": "pl",
         "scope_key": "store:" + HOUSE_STORE, "scope_label": HOUSE_STORE, "crosscheck_ok": True,
         "computed_at": "2026-12-26T21:16:36+00:00",
         "payload": _pl_payload(1000.0, 400.0, 200.0, "store:" + HOUSE_STORE, HOUSE_STORE,
                                coverage=house_coverage)},
        {"id": "b1", "org_id": OTHER, "period": PERIOD, "statement_type": "pl",
         "scope_key": "consolidated", "scope_label": None, "crosscheck_ok": True,
         "computed_at": "2026-12-26T21:16:36+00:00",
         "payload": _pl_payload(500.0, 100.0, 50.0, "consolidated", coverage=other_coverage)},
    ])
    return db


@pytest.fixture
def books(fake_supabase):
    return _seed(fake_supabase)


def _hub(db, org, period=PERIOD, scope="consolidated"):
    """What the Account hub's headline reads — its one home for the figures."""
    from app.modules.account import statement_filter as SF
    return SF.scope_pl_totals(db, org, period, scope)


def _pl_read(db, org, period=PERIOD):
    """What the P&L page's own read returns, through the real function the endpoint calls."""
    from app.modules.account import router as AR
    return AR.pl_single_month(period, "consolidated", "", "", org)


def _gp(db, org, period=PERIOD):
    from app.modules.commcalc import router as R
    return R._compute_gp(db, org, period)


class TestOneVerdictOnThreeScreens:
    def test_the_hub_figure_carries_the_verdict_with_it(self, books):
        t = _hub(books, HOUSE)
        assert t["net_income"] == 330035.98
        assert t["completeness"]["state"] == "incomplete"
        assert t["completeness"]["short"] == ["vip_fees", "device_cost", "carrier_comm"]

    def test_the_pl_read_carries_the_same_verdict(self, books, monkeypatch):
        from app.modules.account import router as AR
        monkeypatch.setattr(AR, "sb", lambda: books)
        d = _pl_read(books, HOUSE)
        assert d["completeness"]["state"] == "incomplete"
        assert d["completeness"]["note"] == HOUSE_COVERAGE["note"]

    def test_the_gross_profit_report_carries_the_same_verdict(self, books):
        basis = _gp(books, HOUSE)["totals"]["net_income_basis"]
        assert basis["completeness"]["state"] == "incomplete"
        assert HOUSE_COVERAGE["note"] in basis["note"]

    def test_all_three_quote_one_sentence_never_three_wordings(self, books, monkeypatch):
        from app.modules.account import router as AR
        monkeypatch.setattr(AR, "sb", lambda: books)
        hub = _hub(books, HOUSE)["completeness"]["note"]
        pl = _pl_read(books, HOUSE)["completeness"]["note"]
        gp = _gp(books, HOUSE)["totals"]["net_income_basis"]["completeness"]["note"]
        assert hub == pl == gp == HOUSE_COVERAGE["note"]


class TestSilenceIsNotAFinishedMonth:
    def test_a_snapshot_with_no_stored_verdict_reads_not_stated(self, fake_supabase):
        """THE DEFECT, as a regression: before this, a statement that said nothing about its own
        completeness was indistinguishable on screen from one whose every feed had landed."""
        db = _seed(fake_supabase, house_coverage=None)
        assert _hub(db, HOUSE)["completeness"]["state"] == "not_stated"
        assert _hub(db, HOUSE)["completeness"]["state"] != "complete"
        assert _gp(db, HOUSE)["totals"]["net_income_basis"]["completeness"]["state"] == "not_stated"

    def test_a_not_stated_month_still_says_something_on_the_gp_panel(self, fake_supabase):
        db = _seed(fake_supabase, house_coverage=None)
        note = _gp(db, HOUSE)["totals"]["net_income_basis"]["note"]
        assert "not a finished figure" in note


class TestACompleteMonthSaysComplete:
    def test_the_other_tenant_reads_complete(self, books):
        assert _hub(books, OTHER)["completeness"]["state"] == "complete"

    def test_a_complete_month_adds_no_caveat_to_the_panel(self, books):
        note = _gp(books, OTHER)["totals"]["net_income_basis"]["note"]
        assert "not a finished figure" not in note


class TestDisplayOnly:
    def test_not_one_figure_moves_with_or_without_the_verdict(self):
        """The constraint that makes this safe on a money line, ASSERTED rather than asserted of:
        two books identical but for the stored verdict must report identical money."""
        money_keys = ("revenue", "cogs", "opex", "other", "expenses", "gross_profit", "net_income")
        with_v = {k: _hub(_seed(_fresh()), HOUSE)[k] for k in money_keys}
        without_v = {k: _hub(_seed(_fresh(), house_coverage=None), HOUSE)[k] for k in money_keys}
        assert with_v == without_v
        assert with_v["net_income"] == 330035.98

    def test_the_gp_report_s_own_column_does_not_move_either(self):
        a = _gp(_seed(_fresh()), HOUSE)["totals"]["net_profit"]
        b = _gp(_seed(_fresh(), house_coverage=None), HOUSE)["totals"]["net_profit"]
        assert a == b


class TestCrossTenant:
    def test_one_tenants_incompleteness_never_reaches_the_others_read(self, books):
        """The 2026-10-30 rule: a feature works for every tenant, measured against each tenant's own
        declarations — and one tenant's answer may never leak into another's."""
        assert _hub(books, HOUSE)["completeness"]["state"] == "incomplete"
        assert _hub(books, OTHER)["completeness"]["state"] == "complete"
        assert _hub(books, OTHER)["completeness"]["note"] == OTHER_COVERAGE["note"]
        assert HOUSE_COVERAGE["note"] not in _hub(books, OTHER)["completeness"]["note"]

    def test_a_tenant_with_no_statement_at_all_gets_no_verdict_not_a_clean_one(self, books):
        assert _hub(books, HOUSE, period="November 2026") is None


class TestTheFinanceGateStillHolds:
    def test_a_withheld_figure_withholds_its_completeness(self, books):
        """§CORE-80 — the gate is on the FIGURE. A caller without the finance grant may not learn
        the books' net income, and must not learn about its completeness either."""
        from app.modules.commcalc import gp_report
        basis, _rows = gp_report.net_income_basis(
            45534.63,
            {"consolidated": _hub(books, HOUSE), "by_store": {}},
            finance_permitted=False)
        assert basis["withheld"] is True
        assert basis["completeness"] is None
        assert "incomplete" not in basis["note"]


def _fresh():
    """A fresh, independent in-memory double — the money-identical assertions need two books that
    differ in nothing but the stored verdict."""
    from tests.fakes.supabase import FakeSupabase
    return FakeSupabase()
