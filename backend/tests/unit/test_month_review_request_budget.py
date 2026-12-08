"""Unit: the Month Review may not spend more than one request's budget on statements.

Owner, 2026-12-07, verbatim: *"the month over momnth shows in cellfonz rus but does not give any
data"*.

THE DEFECT, measured against production the same day. The pack builds one statement per month, and
`statement_engine.profit_by_store` costs what the tenant's books cost:

| | the sales half | ONE month's P&L | the whole 4-month pack |
|---|---|---|---|
| LuxeLink (24 stores) | 4.3s | 15.8s | **67s** — answers |
| Cellfonz R Us (30 stores) | 12.3s | 55.1s | **267s** — never answers |

`backend/Dockerfile` runs gunicorn with `--timeout 120`, so a request that has not answered in two
minutes has its worker killed. Cellfonz needed four and a half. Nothing was wrong with the figures —
built here with no time limit, the pack returns all 30 stores with every month's profit and loss —
and nothing was wrong with the gate. The report simply could not finish, and a killed worker has no
way to say so, so the screen fell through to "no store in this scope traded".

THE CLASS, named: *a read whose cost grows with the tenant has a BUDGET, and a read that cannot
finish inside it is not a slow report, it is a broken one.* It is also the owner's 2026-10-30 rule in
its purest form — one tenant's pack answers in 67 seconds and another's never answers, so the feature
was finished for exactly one company. The fix may not be "make Cellfonz a special case": the pack
spends what it may, says plainly which months it did not reach, and the screen asks for those one at
a time, each of which is comfortably inside the budget on any tenant measured.

So the two decisions this module now owns, both PURE and both clock-free (the caller measures, this
module decides):

* `pl_order(months, asked)` — WHICH months' P&L a request may compute, newest first, because the
  newest month is the one somebody opened the report to see.
* `may_start_another(...)` — whether there is room for one more statement, judged on what the LAST
  one actually cost. The first is always allowed: a tenant must never be handed a pack with no
  profit and loss at all because a budget was spent before anything was tried.

    python3 -m pytest tests/unit/test_month_review_request_budget.py -q
"""
import pytest

from app.modules.commcalc import month_review as mr

W = ["2026-08", "2026-09", "2026-10", "2026-11"]


class TestWhichMonthsAreComputed:
    def test_nothing_asked_means_every_month_newest_first(self):
        """Newest first so that a budget spent part-way leaves the most useful month computed."""
        assert mr.pl_order(W, "") == ["2026-11", "2026-10", "2026-09", "2026-08"]

    def test_a_caller_can_ask_for_one_month(self):
        """This is how the screen fills the columns in: one request per month, each inside the
        budget on every tenant measured."""
        assert mr.pl_order(W, "2026-09") == ["2026-09"]

    def test_several_months_come_back_newest_first_whatever_order_they_were_asked_in(self):
        assert mr.pl_order(W, "2026-08,2026-10") == ["2026-10", "2026-08"]

    @pytest.mark.parametrize("asked", ["2026-07", "2027-01", "nonsense", "2026-9"])
    def test_a_month_outside_the_window_is_not_computed(self, asked):
        """A read must not be talked into a month the pack is not showing — the budget is the
        window's, and a figure nothing displays is spend with no reader."""
        assert mr.pl_order(W, asked) == []

    def test_whitespace_and_empties_are_ignored_not_treated_as_months(self):
        assert mr.pl_order(W, " 2026-11 , , ") == ["2026-11"]

    @pytest.mark.parametrize("months", [None, [], ""])
    def test_no_window_means_nothing_to_compute(self, months):
        assert mr.pl_order(months, "") == []

    def test_it_never_invents_a_month_the_window_lacks(self):
        assert set(mr.pl_order(W, ",".join(W + ["2026-12"]))) == set(W)


class TestWhetherThereIsRoomForOneMore:
    def test_the_first_statement_is_always_allowed(self):
        """Nothing has been measured yet, so nothing can be predicted. A tenant whose single month
        is slower than the whole budget still gets that month rather than an empty P&L."""
        assert mr.may_start_another(elapsed_s=0.0, last_cost_s=None) is True
        assert mr.may_start_another(elapsed_s=119.0, last_cost_s=None) is True

    def test_room_is_judged_on_what_the_last_one_cost(self):
        """LuxeLink: 15.8s a month. Four of them fit inside the budget with room over."""
        assert mr.may_start_another(elapsed_s=47.4, last_cost_s=15.8) is True

    def test_and_refused_when_the_next_one_would_not_fit(self):
        """Cellfonz: 12.3s of sales, then 55.1s a month. The first statement is allowed (nothing is
        measured yet); after it the clock stands at 67.4s and a second would land at 122.5s — past
        the budget AND past the worker timeout, which is exactly where it used to be killed. So this
        tenant is served ONE month per request and the screen asks for the rest."""
        assert mr.may_start_another(elapsed_s=12.3, last_cost_s=None) is True
        assert mr.may_start_another(elapsed_s=67.4, last_cost_s=55.1) is False

    def test_while_the_faster_tenant_still_gets_all_four_in_one_request(self):
        """LuxeLink: 4.3s of sales then 15.8s a month — all four land at 67.5s, inside the budget.
        The budget must not cost a tenant something it could afford."""
        elapsed = 4.3
        served = 0
        last = None
        for _ in range(4):
            if not mr.may_start_another(elapsed_s=elapsed, last_cost_s=last):
                break
            elapsed += 15.8
            last = 15.8
            served += 1
        assert served == 4 and elapsed < mr.PL_BUDGET_S

    def test_the_budget_leaves_the_worker_room_to_answer(self):
        """The budget is a SLICE of the 120s the worker has, not the whole of it: the pack still
        has to fold, serialise and travel. A budget equal to the timeout would just move the kill
        to the response."""
        assert 0 < mr.PL_BUDGET_S < 120

    def test_a_statement_already_over_the_budget_stops_the_next_one(self):
        """The real guard against a tenant bigger than any measured here: one month that takes
        longer than the whole budget is served, and the second is not attempted."""
        assert mr.may_start_another(elapsed_s=100.0, last_cost_s=95.0) is False

    def test_the_budget_can_be_narrowed_by_a_caller_but_not_widened_silently(self):
        assert mr.may_start_another(elapsed_s=30.0, last_cost_s=10.0, budget_s=20.0) is False

    def test_NO_BUDGET_means_off_the_request_entirely(self):
        """`budget_s=None` is the BACKGROUND build (§COMMCALC-103.8): nothing is waiting on an HTTP
        response, so there is no worker to kill and every month is computed. It has to be an
        explicit value — `float(None)` would raise, and a budget that raises refuses everything,
        which would make the background build serve no profit and loss at all."""
        assert mr.may_start_another(elapsed_s=10_000.0, last_cost_s=5_000.0,
                                    budget_s=None) is True


class TestTheMonthsItDidNotReachSayWhy:
    def _pack(self, profit_by_month):
        return mr.fold(W, {m: {} for m in W}, profit_by_month,
                       store_key_of=lambda v: str(v or "").strip(),
                       company_label="Test")

    def test_an_uncomputed_month_is_an_absence_with_a_reason_never_a_zero(self):
        """THE WHOLE POINT. A month the budget did not reach must read as "not worked out yet", not
        as a store that earned nothing — the pack's existing `Unreadable` device, reused rather than
        a second spelling of absence."""
        reached = {"stores": [{"store": "1 Main St", "revenue": 10.0, "net_income": 2.0}]}
        pack = self._pack({"2026-11": reached,
                           **{m: mr.Unreadable(mr.BUDGET_SPENT) for m in W[:3]}})
        row = next(r for r in pack["stores"] if r["store_key"] == "1 Main St")
        assert row["months"]["2026-11"]["pl_net_income"] == 2.0
        for m in W[:3]:
            cell = row["months"][m]
            assert cell["pl_net_income"] is None, "a budget is not a measurement of zero"
            assert cell["pl"] is None
            assert mr.BUDGET_SPENT in str(cell["pl_reason"])

    def test_the_reason_says_it_is_about_this_request_and_not_the_books(self):
        """A reader must not be sent to check an upload for a figure that only needs asking again."""
        words = mr.BUDGET_SPENT.lower()
        assert "budget" in words or "longer" in words or "again" in words
        assert "unreadable" not in words and "error" not in words

    def test_the_month_coverage_block_names_it_too(self):
        """So a caller that reads the coverage summary, not the cells, sees the same answer."""
        pack = self._pack({m: mr.Unreadable(mr.BUDGET_SPENT) for m in W})
        for m in W:
            assert mr.BUDGET_SPENT in str(pack["coverage"]["profit"][m]["reason"])
