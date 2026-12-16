"""A DAY WINDOW IS NOT THE MONTH THE REPORT STATES (owner ask 2026-12-15: *"add date arange"*).

The MA Overview cross-check puts the carrier's STATED tile next to OURS and prints the delta. The
stated side comes from an uploaded "Overview of Accounts" export, which states **a whole month** —
so the moment a reader narrows our side to a week, the delta stops being a disagreement and becomes
the shape of the window. Printing it anyway would manufacture a discrepancy on a reconciliation
screen, which is the one place a false discrepancy costs the most.

So the window narrows OURS, the stated figure stays on screen labelled as the month's, and the
DELTA IS WITHHELD WITH ITS REASON — the same posture as §58.10's `bound_nothing` and §CORE-80's
withheld figure: a measured refusal, never a zero and never a number nobody can act on.

Two more rules pinned here:
  • A MARKET FILTER BINDS ACCOUNTS THROUGH THE ORG'S OWN INDEX. An account no market can claim is
    not quietly included — nor quietly dropped: it is NAMED.
  • A FILTER THAT BINDS NOTHING EMPTIES THE REPORT. It must never fall back to the org-wide figures,
    which is what passing an empty account list to an unguarded reader does.
"""
import pytest

from app.modules.commcalc import ma_overview as mo


class TestTheWindowItself:
    def test_absent_is_no_window(self):
        w = mo.parse_day_window("", "")
        assert w == {"from": "", "to": "", "active": False}

    def test_either_end_alone_is_a_window(self):
        assert mo.parse_day_window("2026-10-05", "")["active"] is True
        assert mo.parse_day_window("", "2026-10-09") == {"from": "", "to": "2026-10-09",
                                                         "active": True}

    def test_a_timestamp_is_taken_as_its_day(self):
        assert mo.parse_day_window("2026-10-05T13:45:00Z", "")["from"] == "2026-10-05"

    def test_an_unparseable_day_is_refused_not_ignored(self):
        # Ignoring it would answer a question nobody asked with month-wide numbers.
        with pytest.raises(ValueError) as e:
            mo.parse_day_window("05/10/2026", "")
        assert "YYYY-MM-DD" in str(e.value)

    def test_an_end_before_its_start_is_refused_not_silently_swapped(self):
        with pytest.raises(ValueError) as e:
            mo.parse_day_window("2026-10-09", "2026-10-05")
        assert "before" in str(e.value).lower()


class TestNarrowingOurRows:
    ROWS = [{"tx_date": "2026-10-01", "n": 1}, {"tx_date": "2026-10-05", "n": 2},
            {"tx_date": "2026-10-09T08:00:00", "n": 3}, {"tx_date": "", "n": 4},
            {"n": 5}]

    def test_both_ends_are_inclusive(self):
        got = mo.rows_in_window(self.ROWS, {"from": "2026-10-01", "to": "2026-10-05",
                                            "active": True})
        assert [r["n"] for r in got] == [1, 2]

    def test_a_row_with_no_date_cannot_be_placed_in_a_window(self):
        # It is NOT silently kept: a dateless row inside a day range is an unanswerable claim.
        got = mo.rows_in_window(self.ROWS, {"from": "2026-10-01", "to": "2026-10-31",
                                            "active": True})
        assert [r["n"] for r in got] == [1, 2, 3]

    def test_an_inactive_window_changes_nothing_at_all(self):
        assert mo.rows_in_window(self.ROWS, {"from": "", "to": "", "active": False}) is self.ROWS


class TestTheStatedSideUnderAWindow:
    TILE = {"tile_key": "activations", "label": "Activation Count", "agg": "count",
            "source_table": "raw_ma_commission", "uploaded_field": "activation_count"}

    def test_a_delta_is_withheld_with_its_reason(self):
        t = mo.withhold_window_delta(
            {"tile_key": "activations", "uploaded": 1000.0, "system": 210.0, "delta": -790.0,
             "delta_pct": -79.0, "status": "off"}, active=True)
        assert t["delta"] is None and t["delta_pct"] is None
        assert t["status"] == "window"
        assert t["uploaded"] == 1000.0                     # the stated figure is NOT hidden
        assert "month" in (t.get("delta_withheld") or "").lower()

    def test_without_a_window_the_tile_is_untouched(self):
        src = {"tile_key": "activations", "uploaded": 1000.0, "system": 1000.0, "delta": 0.0,
               "delta_pct": 0.0, "status": "ok"}
        assert mo.withhold_window_delta(dict(src), active=False) == src

    def test_a_tile_with_nothing_stated_keeps_its_own_status(self):
        # No report uploaded is a different sentence from "narrowed"; it must not be overwritten.
        t = mo.withhold_window_delta({"tile_key": "x", "uploaded": None, "system": 3.0,
                                      "delta": None, "status": "no_report"}, active=True)
        assert t["status"] == "no_report"


class TestAMarketBindsAccounts:
    IDX = {"168876": "218-80 Hempstead Avenue", "169288": "531 Utica Ave",
           "170073": "18226 Kedzie Ave"}

    def market_of(self, store):
        return {"218-80 Hempstead Avenue": "LI", "531 Utica Ave": "NYC"}.get(store, "")

    def test_a_market_resolves_to_its_accounts(self):
        got = mo.accounts_in_markets(self.IDX, self.market_of, ["li"])
        assert got["accounts"] == ["168876"]

    def test_the_match_ignores_case_and_spacing(self):
        assert mo.accounts_in_markets(self.IDX, self.market_of, [" LI "])["accounts"] == ["168876"]

    def test_an_account_no_market_claims_is_named_not_guessed(self):
        got = mo.accounts_in_markets(self.IDX, self.market_of, ["LI"])
        assert got["accounts_with_no_market"] == ["170073"]

    def test_no_market_asked_binds_nothing_and_narrows_nothing(self):
        got = mo.accounts_in_markets(self.IDX, self.market_of, [])
        assert got["accounts"] is None                      # None = no narrowing, [] = bound none

    def test_a_market_that_binds_no_account_returns_an_empty_binding(self):
        got = mo.accounts_in_markets(self.IDX, self.market_of, ["PA"])
        assert got["accounts"] == []                        # EMPTY, which must empty the report


class TestAFilterThatBindsNothing:
    def test_an_empty_binding_is_distinguishable_from_no_filter(self):
        assert mo.bound_nothing(accounts=[]) is True
        assert mo.bound_nothing(accounts=None) is False
        assert mo.bound_nothing(accounts=["168876"]) is False
