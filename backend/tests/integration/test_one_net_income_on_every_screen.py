"""INTEGRATION: the Gross Profit report, the Account module and the P&L agree on NET INCOME.

OWNER REPORT 2026-12-12: *"gross profit numbers still dont match up with teh account module or the
p&l they are all 3 different numbers for net income for cellfonzr us"*. Index §58.9.

MEASURED READ-ONLY FIRST, house org October 2026: the P&L report and the Account module already
publish ONE figure to the cent (-28,442.30 — the dashboard reads the very snapshot the P&L reads),
and the Gross Profit report publishes -10,757.30, which is not net income: it books no device cost
at all, so a month that lost $20,476 on devices cannot show it. So the fix is the books' figure
QUOTED on the GP report, not a fourth derivation.

TWO MORE DEFECTS OF THE SAME CLASS, both regressions here:
  · the executive dashboard asked `account_statements` for `period = '2026-10'` while the writer
    STORES the month-name form, so its P&L panel was EMPTY for every month ever computed;
  · five copies of "the newest stored statement of this scope for this month" existed, and a month
    stored under BOTH spellings was decided by row order.

WHAT THIS FILE TESTS, through the REAL handlers over a seeded double:
  1. the three surfaces return ONE net income for the same month — the owner's question, asserted
  2. the GP report quotes it per store too, and a store with no statement is BLANK, never $0.00
  3. THE REGRESSION — the executive dashboard finds a month stored under the month-name spelling
  4. a month stored under BOTH spellings is read ONCE, newest wins, and nothing doubles
  5. a month the books have not computed quotes NOTHING (None, never 0.00)
  6. two tenants, and neither one's statements reach the other's read

    python3 -m pytest tests/integration/test_one_net_income_on_every_screen.py -q
"""
import pytest

HOUSE = "00000000-0000-0000-0000-000000000001"
OTHER = "854f6d7b-6590-4e4d-88ab-646f560d4f4c"
PERIOD = "October 2026"
EMPTY_PERIOD = "September 2026"

HOUSE_STORE = "1 House St"
OTHER_STORE = "2 Other Ave"


def _pl_payload(revenue, cogs, opex, scope_key, scope_label=None):
    """A statement payload shaped exactly as `engine._assemble` writes one: the sections carry the
    subtotals, and `gross_profit` / `net_income` ride on the payload. `analysis.pl_totals` reads
    both, so a fixture that supplies only one of them would let a reader pass for the wrong reason.
    """
    gp = round(revenue - cogs, 2)
    return {"scope_key": scope_key, "scope_label": scope_label, "statement_type": "pl",
            "period": PERIOD, "gross_profit": gp, "net_income": round(gp - opex, 2),
            "net_operating_income": round(gp - opex, 2),
            "sections": [{"name": "Revenue", "type": "revenue", "subtotal": revenue, "lines": []},
                         {"name": "Cost of Goods Sold", "type": "cogs", "subtotal": cogs,
                          "lines": []},
                         {"name": "Operating Expenses", "type": "opex", "subtotal": opex,
                          "lines": []},
                         {"name": "Other", "type": "other", "subtotal": 0.0, "lines": []}]}


@pytest.fixture
def books(fake_supabase):
    db = fake_supabase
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
    # THE BOOKS. Stored under the MONTH-NAME spelling alone — which is what
    # `_period.canonical_period` writes, and what the executive dashboard's own read could not find.
    db.seed("commcalc.account_statements", [
        {"id": "a1", "org_id": HOUSE, "period": PERIOD, "statement_type": "pl",
         "scope_key": "consolidated", "scope_label": None, "crosscheck_ok": True,
         "computed_at": "2026-12-10T23:19:14+00:00",
         "payload": _pl_payload(756711.98, 462768.94, 322385.34, "consolidated")},
        {"id": "a2", "org_id": HOUSE, "period": PERIOD, "statement_type": "pl",
         "scope_key": "store:" + HOUSE_STORE, "scope_label": HOUSE_STORE, "crosscheck_ok": True,
         "computed_at": "2026-12-10T23:19:14+00:00",
         "payload": _pl_payload(1000.0, 400.0, 200.0, "store:" + HOUSE_STORE, HOUSE_STORE)},
        {"id": "b1", "org_id": OTHER, "period": PERIOD, "statement_type": "pl",
         "scope_key": "consolidated", "scope_label": None, "crosscheck_ok": True,
         "computed_at": "2026-12-10T23:19:14+00:00",
         "payload": _pl_payload(500.0, 100.0, 50.0, "consolidated")},
    ])
    return db


def _gp(db, org, period=PERIOD):
    from app.modules.commcalc import router as R
    return R._compute_gp(db, org, period)


def _overview_net_income(db, org, period=PERIOD):
    from app.modules.account import statement_filter as SF
    t = SF.scope_pl_totals(db, org, period, "consolidated")
    return (t or {}).get("net_income")


class TestTheThreeScreensAgree:
    def test_the_gp_report_quotes_the_books_figure_and_it_is_the_pl_s(self, books):
        """THE OWNER'S QUESTION, as one assertion: the figure the GP report shows for net income is
        the figure the P&L and the Account module show, to the cent."""
        gp = _gp(books, HOUSE)["totals"]
        assert gp["net_income_pl_basis"] == _overview_net_income(books, HOUSE)
        assert gp["net_income_pl_basis"] == -28442.30

    def test_the_difference_is_stated_by_the_server_not_left_to_the_reader(self, books):
        basis = _gp(books, HOUSE)["totals"]["net_income_basis"]
        assert basis["difference"] == round(basis["gp_basis"] - basis["pl_basis"], 2)
        assert "device" in basis["note"].lower()

    def test_net_profit_itself_does_not_move(self, books):
        """This change adds a figure beside the long-standing column; it may never restate it."""
        gp = _gp(books, HOUSE)
        assert gp["totals"]["net_profit"] == round(
            sum(float(r["net_profit"]) for r in gp["store_rows"]), 2)


class TestEachStoreQuotesItsOwnStatement:
    def test_a_store_with_a_statement_carries_the_books_figure(self, books):
        rows = {r["store"]: r for r in _gp(books, HOUSE)["store_rows"]}
        assert HOUSE_STORE in rows, "the fixture trades at one store, so there must be a row"
        assert rows[HOUSE_STORE]["net_income_pl_basis"] == 400.00     # 1000 - 400 - 200

    def test_a_store_with_no_statement_is_blank_and_named_never_zero(self, books):
        """The other tenant's consolidated P&L exists but it has no per-store scope, so its one
        store must come back ABSENT and be named — a store the books place no money at has not
        earned zero."""
        gp = _gp(books, OTHER)
        rows = {r["store"]: r for r in gp["store_rows"]}
        if OTHER_STORE in rows:
            assert rows[OTHER_STORE]["net_income_pl_basis"] is None
        assert gp["totals"]["net_income_basis"]["stores_quoted"] == 0


class TestTheExecutiveDashboardFindsTheMonth:
    def test_the_month_name_spelling_is_found(self, books):
        """THE REGRESSION. The dashboard read `.eq('period', '2026-10')` while the writer stores
        'October 2026', so this panel was empty on a tenant whose books were complete."""
        from app.modules.account import statement_filter as SF
        for spelling in (PERIOD, "2026-10"):
            t = SF.scope_pl_totals(books, HOUSE, spelling, "consolidated")
            assert t is not None, "every spelling of the month must find the stored statement"
            assert t["net_income"] == -28442.30


class TestOneVintagePerMonth:
    def test_both_spellings_present_reads_once_and_newest_wins(self, books):
        """Widening the period filter without deduping turns one month into two and sums them. The
        newest snapshot must win and nothing may double."""
        books.seed("commcalc.account_statements", [
            {"id": "a1", "org_id": HOUSE, "period": PERIOD, "statement_type": "pl",
             "scope_key": "consolidated", "scope_label": None, "crosscheck_ok": True,
             "computed_at": "2026-12-10T23:19:14+00:00",
             "payload": _pl_payload(756711.98, 462768.94, 322385.34, "consolidated")},
            {"id": "a1b", "org_id": HOUSE, "period": "2026-10", "statement_type": "pl",
             "scope_key": "consolidated", "scope_label": None, "crosscheck_ok": True,
             "computed_at": "2026-12-11T01:00:00+00:00",
             "payload": _pl_payload(756711.98, 462768.94, 300000.00, "consolidated")}])
        t = _overview_net_income(books, HOUSE)
        assert t == round(756711.98 - 462768.94 - 300000.00, 2), "the NEWER vintage must win"


class TestAnAbsenceStaysAnAbsence:
    def test_a_month_the_books_have_not_computed_quotes_nothing(self, books):
        totals = _gp(books, HOUSE, EMPTY_PERIOD)["totals"]
        assert totals["net_income_pl_basis"] is None
        assert totals["net_income_basis"]["difference"] is None
        assert "not been computed" in totals["net_income_basis"]["note"]


class TestNeitherTenantReadsTheOther:
    def test_each_org_quotes_only_its_own_statements(self, books):
        assert _overview_net_income(books, HOUSE) == -28442.30
        assert _overview_net_income(books, OTHER) == 350.00          # 500 - 100 - 50
        assert _gp(books, OTHER)["totals"]["net_income_pl_basis"] == 350.00
