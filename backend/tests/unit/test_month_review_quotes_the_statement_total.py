"""A COMPANY TOTAL IS QUOTED FROM THE AUTHORITY THAT PRODUCED IT, NEVER RE-SUMMED FROM ITS PARTS.

Measured read-only on production 2026-12-08, Cellfonz R Us November 2026: the Month Review PDF's
company net income read **195,378.59** where `statement_engine.statement()` — the books — says
**195,378.11**. Forty-eight cents, and it is not a rounding curiosity: the Month Review's total row
was `sum(per-store figure)`, each of which had already been rounded to the cent, so the total was a
re-derivation of a figure the producer had already answered.

THE CLASS: *the same question with two answers again (§ACCOUNT-03, §19.18) — and the second answer
is the one a reader compares against the P&L screen.* `profit_by_store` publishes `consolidated`,
which IS `statement(...)['pl']` for the company scope, and it publishes a `reconciliation` block
explaining exactly why the store rows may not sum to it (P&L lines the books place at NO store, and
journal entries kept above store grain). So the pack had the authority's own total in its hands and
summed the rows instead.

The SALES-FEED metrics stay sums: there is no company-level producer for them, and a sum of store
tallies IS the company tally.

Owner ruling 2026-12-09: *"the source has to be the same for all and the corresponding reports
should also reflect the same numbers no matter how we look at them"*.
"""
from app.modules.commcalc import month_review as mr

W = ["2026-10", "2026-11"]
KEY = (lambda v: str(v or "").strip())


def _month(stores, consolidated):
    return {"stores": stores, "consolidated": dict(consolidated, scope="consolidated"),
            "reconciliation": {"consolidated_net_income": consolidated.get("net_income"),
                               "stores_net_income_total": round(
                                   sum(float(s.get("net_income") or 0) for s in stores), 2),
                               "reconciles": True, "unexplained": 0.0, "why": []}}


def _pack(profit_by_month, money=None, tally=None):
    return mr.fold(W, tally if tally is not None else {m: {} for m in W}, profit_by_month,
                   store_key_of=KEY, company_label="Test Co", money_by_month=money)


class TestTheCompanyTotalIsTheStatementsOwn:
    def _rounding_pack(self):
        """THE PRODUCTION SHAPE, shrunk: three stores whose cent-rounded figures sum to one cent
        more than the company figure the statement published."""
        stores = [{"store": "1 A St", "revenue": 100.004, "cogs": 0.0, "opex": 0.0,
                   "gross_profit": 100.004, "net_income": 100.004},
                  {"store": "2 B St", "revenue": 100.004, "cogs": 0.0, "opex": 0.0,
                   "gross_profit": 100.004, "net_income": 100.004},
                  {"store": "3 C St", "revenue": 100.004, "cogs": 0.0, "opex": 0.0,
                   "gross_profit": 100.004, "net_income": 100.004}]
        cons = {"revenue": 300.01, "cogs": 0.0, "opex": 0.0,
                "gross_profit": 300.01, "net_income": 300.01}
        return _pack({m: _month(stores, cons) for m in W})

    def test_the_total_row_quotes_the_consolidated_figure(self):
        """300.01 as the books state it, not 300.00 as three rounded rows add up."""
        tot = self._rounding_pack()["totals"]["months"]["2026-11"]
        assert tot["pl_net_income"] == 300.01
        assert tot["pl_revenue"] == 300.01
        assert tot["pl_gross_profit"] == 300.01

    def test_every_pl_metric_comes_from_the_same_consolidated_scope(self):
        """One authority for the whole row, so no two of its figures can disagree about the month."""
        stores = [{"store": "1 A St", "revenue": 10.0, "cogs": 1.0, "opex": 2.0,
                   "gross_profit": 9.0, "net_income": 7.0}]
        cons = {"revenue": 1000.0, "cogs": 100.0, "opex": 200.0,
                "gross_profit": 900.0, "net_income": 700.0}
        tot = _pack({m: _month(stores, cons) for m in W})["totals"]["months"]["2026-11"]
        assert (tot["pl_revenue"], tot["pl_opex"],
                tot["pl_gross_profit"], tot["pl_net_income"]) == (1000.0, 200.0, 900.0, 700.0)

    def test_a_company_wide_line_no_store_carries_reaches_the_total(self):
        """WHY THIS IS NOT COSMETIC. `profit_by_store`'s own reconciliation exists because the books
        hold P&L lines placed at NO store. Summing the store rows DROPS them from the company
        figure, which is how a report can show a company earning more than its own P&L says."""
        stores = [{"store": "1 A St", "revenue": 100.0, "cogs": 0.0, "opex": 0.0,
                   "gross_profit": 100.0, "net_income": 100.0}]
        cons = {"revenue": 100.0, "cogs": 0.0, "opex": 40.0,
                "gross_profit": 100.0, "net_income": 60.0}   # $40 of rent at no store
        tot = _pack({m: _month(stores, cons) for m in W})["totals"]["months"]["2026-11"]
        assert tot["pl_net_income"] == 60.0, "the company figure is the statement's, not the sum"
        assert tot["pl_opex"] == 40.0

    def test_the_store_rows_are_untouched(self):
        """The fix moves the TOTAL only. A store's own figure is still its own row in the statement."""
        stores = [{"store": "1 A St", "revenue": 100.0, "cogs": 0.0, "opex": 0.0,
                   "gross_profit": 100.0, "net_income": 100.0}]
        cons = {"revenue": 100.0, "cogs": 0.0, "opex": 40.0,
                "gross_profit": 100.0, "net_income": 60.0}
        pack = _pack({m: _month(stores, cons) for m in W})
        row = next(r for r in pack["stores"] if r["store_key"] == "1 A St")
        assert row["months"]["2026-11"]["pl_net_income"] == 100.0


class TestWhenTheStatementCannotBeQuoted:
    def test_a_month_with_no_statement_has_no_pl_total_and_says_why(self):
        """An absence, never a zero — the pack's existing device, unchanged by this fix."""
        pack = _pack({m: mr.Unreadable(mr.BUDGET_SPENT) for m in W})
        tot = pack["totals"]["months"]["2026-11"]
        assert tot["pl_net_income"] is None and tot["pl_revenue"] is None

    def test_a_statement_with_no_consolidated_scope_falls_back_to_the_rows_and_SAYS_SO(self):
        """Honesty over silence: an older stored payload may carry rows and no consolidated block.
        The total is then the sum it always was, and the pack records that it is a sum."""
        stores = [{"store": "1 A St", "revenue": 10.0, "cogs": 0.0, "opex": 0.0,
                   "gross_profit": 10.0, "net_income": 7.0}]
        pack = _pack({m: {"stores": stores} for m in W})
        tot = pack["totals"]["months"]["2026-11"]
        assert tot["pl_net_income"] == 7.0
        assert pack["coverage"]["profit"]["2026-11"]["company_total_is_a_sum"] is True

    def test_a_quoted_month_records_that_it_is_quoted(self):
        stores = [{"store": "1 A St", "revenue": 10.0, "net_income": 7.0}]
        pack = _pack({m: _month(stores, {"revenue": 10.0, "net_income": 7.0}) for m in W})
        assert pack["coverage"]["profit"]["2026-11"]["company_total_is_a_sum"] is False


class TestTheReaderIsToldTheColumnsNeedNotAddUp:
    def test_an_unexplained_residual_is_carried_into_the_pack(self):
        """`profit_by_store` already measures this. The pack must not quietly drop a producer's own
        statement that its rows are incomplete — that is the finding, and findings are reported."""
        stores = [{"store": "1 A St", "revenue": 100.0, "net_income": 100.0}]
        month = _month(stores, {"revenue": 100.0, "net_income": 60.0})
        month["reconciliation"].update({"reconciles": False, "unexplained": -40.0,
                                        "why": ["-40.00 of the difference is NOT explained"]})
        cov = _pack({m: month for m in W})["coverage"]["profit"]["2026-11"]
        assert cov["company_total_reconciles"] is False
        assert "-40.00" in " ".join(cov["company_total_why"])

    def test_a_reconciled_month_says_so_without_a_warning_to_act_on(self):
        stores = [{"store": "1 A St", "revenue": 100.0, "net_income": 100.0}]
        cov = _pack({m: _month(stores, {"revenue": 100.0, "net_income": 100.0})
                     for m in W})["coverage"]["profit"]["2026-11"]
        assert cov["company_total_reconciles"] is True

    def test_the_note_names_the_difference_in_words_a_manager_can_act_on(self):
        stores = [{"store": "1 A St", "revenue": 100.0, "net_income": 100.0}]
        month = _month(stores, {"revenue": 100.0, "net_income": 60.0})
        month["reconciliation"].update({"reconciles": False, "unexplained": -40.0, "why": []})
        note = _pack({m: month for m in W})["coverage"]["company_total_note"]
        assert "2026-10" in note or "October" in note
        assert "store" in note.lower()

    def test_no_note_when_every_month_reconciles(self):
        stores = [{"store": "1 A St", "revenue": 100.0, "net_income": 100.0}]
        pack = _pack({m: _month(stores, {"revenue": 100.0, "net_income": 100.0}) for m in W})
        assert pack["coverage"]["company_total_note"] == ""


class TestTheSalesFeedTOTALSAreStillSums:
    def test_the_feed_metrics_are_unmoved_by_this_fix(self):
        """There is no company-level producer for the sale feed, so a sum of the store tallies IS
        the company tally. Quoting applies to the BOOKS half only."""
        stores = [{"store": "1 A St", "revenue": 10.0, "net_income": 7.0}]
        money = {m: {"1 A St": {"revenue": 500.0, "gross_profit": 50.0}} for m in W}
        traded = {m: {"1 A St": {"txns": 3, "cats": {}}} for m in W}   # the feed names the store
        tot = _pack({m: _month(stores, {"revenue": 10.0, "net_income": 7.0}) for m in W},
                    money=money, tally=traded)["totals"]["months"]["2026-11"]
        assert tot["revenue"] == 500.0 and tot["gross_profit"] == 50.0
