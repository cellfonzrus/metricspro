"""A net income is published WITH the completeness of the figures it was built from.

OWNER REPORT 2026-12-26: *"https://app.metricspro.tech/accounts the net income is totally different
from the gross profit and the p&l for cellular services, cant run business like this involve a
senior analyst to asses what is going on an fix it from the root problem - been doing this a long
time and it is not getting fixed, look at the sources and the index"*.

MEASURED READ-ONLY FIRST, house org (`Cellular Services`), 2026-12-26. The Account hub and the P&L
report agree to the CENT on every month — both read the same stored snapshot, and the live
recompute lands on it too (November 46,262.99; December 330,035.98). What makes December's figure
unusable is not a second producer: **five of the statement's lines had not landed through the
period's own horizon** — `device_cost` only to 2026-12-09 against `vip_reimb` to 2026-12-24, so
~$230k of the cost that reimbursement pays for is not in the books.

***THAT FACT WAS ALREADY MEASURED AND REACHED NO SCREEN.*** §77's `feed_day_coverage.period_depth`
computes it, `coa.build_inputs` attaches it, and `statement_engine.side_meta` carries it into the
statement META "for a reader that never drills in" — but META belongs to the ON-DEMAND recompute,
and all three screens read the STORED snapshot, whose payload never carried it. A figure that
exists only in a payload nobody serves has not been delivered (the §58.8 lesson, in the one place
it was not applied).

THE CLASS: *a derived total was published without the completeness of its own inputs travelling
with it.* The fix is one home read by every surface that prints the figure — and FOUR answers, never
two: complete / incomplete / not measured / **not stated** (a snapshot written before the verdict was
stored says nothing, and nothing is not "fine").
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from app.modules.account import analysis  # noqa: E402
from app.modules.commcalc import gp_report  # noqa: E402


DEC_SHORT = {
    "period": "December 2026",
    "month_state": "open",
    "horizon": "2026-12-26",
    "basis": "deepest_feed",
    "measured": True,
    "short": ["vip_fees", "device_cost", "carrier_comm"],
    "note": "3 of this statement's lines have not landed through 2026-12-26 …",
    "lines": {"device_cost": {"state": "short", "through": "2026-12-09", "days_short": 17,
                              "source": "asset_ledger.date_sold"}},
}
NOV_COMPLETE = {
    "period": "November 2026", "month_state": "closed", "horizon": "2026-11-30",
    "basis": "calendar", "measured": True, "short": [],
    "note": "Every one of the 9 dated line(s) in this statement has landed through 2026-11-30.",
    "lines": {},
}


def _payload(coverage=None, net_income=330035.98):
    p = {"statement_type": "pl", "net_income": net_income, "gross_profit": 608424.62,
         "sections": [{"type": "revenue", "subtotal": 727095.55, "lines": []}]}
    if coverage is not None:
        p["feed_coverage"] = coverage
    return p


class TestFourAnswersNeverTwo:
    def test_a_statement_with_short_lines_is_incomplete_and_names_them(self):
        c = analysis.pl_completeness(_payload(DEC_SHORT))
        assert c["state"] == "incomplete"
        assert c["short"] == ["vip_fees", "device_cost", "carrier_comm"]
        assert c["horizon"] == "2026-12-26"
        assert "2026-12-26" in c["note"]

    def test_a_statement_whose_feeds_all_landed_is_complete(self):
        c = analysis.pl_completeness(_payload(NOV_COMPLETE))
        assert c["state"] == "complete"
        assert c["short"] == []

    def test_a_month_nothing_could_be_measured_about_is_not_complete(self):
        c = analysis.pl_completeness(_payload(dict(NOV_COMPLETE, measured=False, horizon=None,
                                                   note="No feed behind this statement …")))
        assert c["state"] == "not_measured"

    def test_a_snapshot_that_stored_no_verdict_says_so_and_never_reads_as_fine(self):
        """The whole defect: silence was indistinguishable from a finished month."""
        c = analysis.pl_completeness(_payload(None))
        assert c["state"] == "not_stated"
        assert c["short"] == []
        assert c["note"]                      # it still SAYS something
        assert "not" in c["note"].lower()

    def test_the_four_states_are_four_distinct_words(self):
        seen = {analysis.pl_completeness(_payload(x))["state"]
                for x in (DEC_SHORT, NOV_COMPLETE,
                          dict(NOV_COMPLETE, measured=False, horizon=None), None)}
        assert len(seen) == 4

    def test_the_stored_sentence_is_quoted_never_re_worded(self):
        c = analysis.pl_completeness(_payload(DEC_SHORT))
        assert c["note"] == DEC_SHORT["note"]

    def test_an_absent_payload_asserts_nothing(self):
        for bad in (None, {}, [], "nope"):
            assert analysis.pl_completeness(bad)["state"] == "not_stated"

    def test_it_moves_no_dollar(self):
        """DISPLAY ONLY — the same constraint §77's own rule ships under."""
        before = dict(analysis.pl_totals(_payload(DEC_SHORT)))
        analysis.pl_completeness(_payload(DEC_SHORT))
        assert analysis.pl_totals(_payload(DEC_SHORT)) == before
        assert analysis.pl_totals(_payload(None))["net_income"] == \
            analysis.pl_totals(_payload(DEC_SHORT))["net_income"]


class TestTheGrossProfitPageCarriesTheSameVerdict:
    """One fact, one home, dereferenced: the quoted net income and its completeness travel together,
    so the three screens cannot disagree about how finished the month is either."""

    def test_the_quoted_figure_carries_the_books_own_completeness(self):
        basis, _rows = gp_report.net_income_basis(
            45534.63,
            {"consolidated": {"net_income": 330035.98, "computed_at": "2026-12-26T21:16:36+00:00",
                              "completeness": {"state": "incomplete", "short": ["device_cost"],
                                               "horizon": "2026-12-26",
                                               "note": "device_cost has not landed …"}},
             "by_store": {}})
        assert basis["completeness"]["state"] == "incomplete"
        assert "device_cost" in basis["note"] or "not landed" in basis["note"]

    def test_an_incomplete_month_says_so_in_the_panel_sentence(self):
        basis, _rows = gp_report.net_income_basis(
            45534.63,
            {"consolidated": {"net_income": 330035.98, "computed_at": "x",
                              "completeness": {"state": "incomplete", "short": ["device_cost", "vip_fees"],
                                               "horizon": "2026-12-26",
                                               "note": "2 lines short."}},
             "by_store": {}})
        assert "2 lines short." in basis["note"]

    def test_a_complete_month_claims_nothing_extra(self):
        basis, _rows = gp_report.net_income_basis(
            26125.02,
            {"consolidated": {"net_income": 46262.99, "computed_at": "x",
                              "completeness": {"state": "complete", "short": [], "note": "all landed"}},
             "by_store": {}})
        assert basis["completeness"]["state"] == "complete"
        assert "all landed" not in basis["note"]

    def test_books_that_were_never_read_carry_no_completeness_claim(self):
        basis, _rows = gp_report.net_income_basis(26125.02, None)
        assert basis["completeness"] is None

    def test_a_withheld_figure_withholds_its_completeness_too(self):
        basis, _rows = gp_report.net_income_basis(
            26125.02, {"consolidated": {"net_income": 46262.99, "completeness": {"state": "incomplete"}},
                       "by_store": {}}, finance_permitted=False)
        assert basis["withheld"] is True
        assert basis["completeness"] is None
