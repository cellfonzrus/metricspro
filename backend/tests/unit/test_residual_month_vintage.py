"""A RESIDUAL MONTH PULLED BEFORE THE MONTH ENDED IS A PROVISIONAL FIGURE, AND SAYS SO.

OWNER REPORT 2026-12-10: *"Mi is not showing accuratley for october check and fix"*.

MEASURED LIVE (read-only, house org) before a line of this was written. The per-subscriber rate is
the SAME in every month — about $4.97 — and what changes is how many subscribers had been evaluated
when the carrier's residual report was pulled:

    month       pulled      subscribers paying        MI total
    September   30 Sep      26,513 of 46,047 (58%)    132,368.44
    October      9 Oct       6,991 of 45,510 (15%)     34,766.13   <-- 22 days short
    November    30 Nov      25,825 of 46,099 (56%)    130,054.91

So October is understated by roughly $94,000, and the row count is NORMAL (45,510) — 38,519 rows
arrived carrying a zero payout. Nothing in the platform said a word: the figure printed with the
same confidence as a finalised month.

THE CLASS. ***A MONTH-TO-DATE REPORT FILED UNDER A MONTH IS FROZEN AT WHATEVER DAY IT WAS PULLED,
AND THE DAY IT WAS PULLED IS ALREADY ON THE ROW.*** That is the fact `dlar_sweep.vintage_of_row`
was built for in §19.28 (the DLAR grains, owner defect 2026-09-26) — the residual feed is the THIRD
month-to-date feed with the same contract and it never got the mechanism. Extended, not forked.

It is DERIVED, never a flag somebody has to set: a flag is a fact that rots, and the pull date
already decides it.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))

from app.modules.commcalc import dlar_sweep as ds  # noqa: E402


# ── The live October shape, anonymised: a pull date inside its own month ──────────────────────────
OCT_ROWS = [{'created_at': '2026-10-09T10:05:17.894378+00:00', 'actual_mi_payout': 4.97},
            {'created_at': '2026-10-09T10:05:30.767297+00:00', 'actual_mi_payout': 0}]
NOV_ROWS = [{'created_at': '2026-11-30T11:07:35.208466+00:00', 'actual_mi_payout': 5.04}]
SEP_ROWS = [{'created_at': '2026-09-30T10:07:22.778040+00:00', 'actual_mi_payout': 4.99}]


class TestRowsVintageIsOneHome:
    def test_a_month_pulled_mid_month_is_not_complete_and_says_how_short(self):
        v = ds.rows_vintage('October 2026', OCT_ROWS)
        assert v['complete'] is False
        assert v['days_short'] == 22          # 31 - 9
        assert v['as_of'] == '2026-10-09'
        assert v['rows'] == 2

    def test_a_month_pulled_on_its_last_day_is_complete(self):
        assert ds.rows_vintage('November 2026', NOV_ROWS)['complete'] is True
        assert ds.rows_vintage('September 2026', SEP_ROWS)['complete'] is True

    def test_the_oldest_pull_in_the_slice_governs_it(self):
        mixed = [{'created_at': '2026-10-31T00:00:00+00:00'},
                 {'created_at': '2026-10-09T00:00:00+00:00'}]
        assert ds.rows_vintage('October 2026', mixed)['as_of'] == '2026-10-09'

    def test_no_rows_is_not_a_complete_month(self):
        v = ds.rows_vintage('October 2026', [])
        assert v['rows'] == 0
        assert v['complete'] is None          # absent, never assumed
        assert v['basis'] == 'no_rows'

    def test_a_pull_after_the_month_closed_covers_the_whole_month(self):
        v = ds.rows_vintage('October 2026', [{'created_at': '2026-11-04T00:00:00+00:00'}])
        assert v['complete'] is True
        assert v['upper_bound'] is True       # inferred from the write date, not recorded

    def test_the_dlar_slice_fold_dereferences_this_home_and_is_unchanged(self):
        # The fold was extracted FROM slice_vintage; its answer must not move.
        sl = ds.slice_vintage('October 2026', rep_rows=OCT_ROWS, store_rows=NOV_ROWS)
        assert sl['grains']['raw_dlar_rep']['as_of'] == '2026-10-09'
        assert sl['grains']['raw_dlar_rep']['rows'] == 2
        assert sl['grains']['raw_dlar_store']['as_of'] == '2026-11-30'
        assert sl['incomplete'] == ['raw_dlar_rep']
        assert sl['disagree'] is True

    def test_a_slice_with_no_rows_still_reports_the_grain(self):
        sl = ds.slice_vintage('October 2026', rep_rows=[], store_rows=NOV_ROWS)
        assert sl['grains']['raw_dlar_rep'] == {'rows': 0, 'as_of': None,
                                                'complete': None, 'basis': 'no_rows'}


# ── THE GP REPORT PUBLISHES IT (and renders it — locked separately in the harness) ───────────────
from app.modules.commcalc import gp_report  # noqa: E402

# The MI leg joins on the store's SALESFORCE id, so the fixture carries one — otherwise `mi` is
# 0.00 for a reason that has nothing to do with the vintage.
STORE_MAP = [{'store_address': '1 S 60th street', 'store_code': 'B-60TH', 'is_active': True,
              'salesforce_id': 'SF-1'}]


def _gp(mi_rows, period='October 2026'):
    return gp_report.calc_gp_report(
        sales=[], pay_detail=[], mi_rows=mi_rows, rep_commissions=[], expenses=[], catalog=[],
        store_mapping=STORE_MAP, period=period)['totals']


def _mi_row(created_at, payout=0.0, sfid='SF-1'):
    return {'salesforce_id': sfid, 'created_at': created_at,
            'actual_mi_payout': payout, 'actual_atu_payout': 0.0}


class TestTheGpReportSaysWhatMiRestsOn:
    def test_a_mid_month_pull_is_published_as_provisional_with_the_days(self):
        t = _gp([_mi_row('2026-10-09T10:05:17+00:00', 4.97),
                 _mi_row('2026-10-09T10:05:30+00:00', 0.0)])
        v = t['mi_vintage']
        assert v['complete'] is False
        assert v['days_short'] == 22
        assert v['as_of'] == '2026-10-09'
        assert v['rows'] == 2
        assert v['rows_with_a_payout'] == 1

    def test_the_note_says_provisional_and_understated_not_merely_short(self):
        n = _gp([_mi_row('2026-10-09T10:05:17+00:00', 4.97)])['mi_note']
        assert 'provisional' in n.lower()
        assert 'understated' in n.lower()
        assert '2026-10-09' in n and '22' in n

    def test_a_month_end_pull_is_published_as_final_and_the_note_says_so(self):
        t = _gp([_mi_row('2026-10-31T10:00:00+00:00', 5.01)])
        assert t['mi_vintage']['complete'] is True
        assert 'provisional' not in t['mi_note'].lower()
        assert 'final' in t['mi_note'].lower()

    def test_no_residual_rows_is_said_plainly_and_never_read_as_a_zero_month(self):
        t = _gp([])
        assert t['mi_vintage']['rows'] == 0
        assert t['mi_vintage']['complete'] is None
        n = t['mi_note'].lower()
        assert 'no residual' in n
        # The distinction that matters: the feed was not READ, not nothing was earned.
        assert 'was not read' in n
        assert 'not the same as nothing being earned' in n
        assert 'provisional' not in n

    def test_the_note_admits_the_pull_date_is_an_upper_bound(self):
        # These rows carry no as-of date of their own, only the day they were recorded, so the
        # engine may not claim to know the report's own date.
        t = _gp([_mi_row('2026-10-09T10:05:17+00:00', 4.97)])
        assert t['mi_vintage']['upper_bound'] is True
        assert t['mi_vintage']['basis'] == 'write_date'
        assert 'upper bound' in t['mi_note'].lower()

    def test_the_mi_figure_itself_is_untouched_by_any_of_this(self):
        rows = [_mi_row('2026-10-09T10:05:17+00:00', 4.97),
                _mi_row('2026-10-09T10:05:30+00:00', 1.03)]
        assert round(_gp(rows)['mi'], 2) == 6.00

    def test_a_row_that_never_matched_a_store_still_counts_in_the_slice_vintage(self):
        # The vintage is a fact about the FEED, not about the join: a slice pulled on the 9th is
        # provisional whether or not its rows found a store row to sit on.
        t = _gp([{'salesforce_id': '', 'created_at': '2026-10-09T10:05:17+00:00',
                  'actual_mi_payout': 4.97, 'actual_atu_payout': 0.0}])
        assert t['mi_vintage']['complete'] is False
        assert t['mi_vintage']['rows'] == 1


class TestTheNoteSpeaksOnlyForItsOwnProducer:
    """THE MI COLUMN HAS TWO PRODUCERS AND ONLY ONE HAS A PULL DATE.

    Found by measuring the OTHER tenants, not by reasoning: LuxeLink's residual slice is genuinely
    empty and its MI is a real $39,714.75 of master-agent income, so the first draft's sentence
    "MI is 0.00 because nothing was read" was printed over a figure that was not 0.00.
    """

    def _gp_with_ma(self, mi_rows, ma_mi):
        ma = {'by_store': {'1 S 60th street': {'comm': 0.0, 'mdf': 0.0, 'mi': ma_mi,
                                               'atu': 0.0, 'unmapped': 0.0}}}
        return gp_report.calc_gp_report(
            sales=[], pay_detail=[], mi_rows=mi_rows, rep_commissions=[], expenses=[],
            catalog=[], store_mapping=STORE_MAP, period='October 2026',
            ma_income=ma)['totals']

    def test_the_two_producers_are_published_as_addends_of_the_column(self):
        t = self._gp_with_ma([_mi_row('2026-10-09T10:05:17+00:00', 10.0)], 25.0)
        p = t['mi_by_producer']
        assert round(p['ma_carrier_income'], 2) == 25.00
        assert round(p['residual_feed'], 2) == 10.00
        # Addends, never views: they must add to the published column exactly.
        assert round(p['residual_feed'] + p['ma_carrier_income'], 2) == round(t['mi'], 2)

    def test_an_empty_slice_over_real_ma_money_never_claims_the_figure_is_zero(self):
        t = self._gp_with_ma([], 39714.75)
        assert round(t['mi'], 2) == 39714.75
        n = t['mi_note']
        assert 'master-agent residual income' in n
        assert '39714.75' in n
        # The sentence about the residual feed must be about the FEED, not about the column.
        assert 'nothing in this figure comes from the residual feed' in n

    def test_the_provisional_sentence_names_the_feed_half_not_the_whole_column(self):
        t = self._gp_with_ma([_mi_row('2026-10-09T10:05:17+00:00', 10.0)], 25.0)
        assert "residual feed's 10.00" in t['mi_note']
        assert '25.00 is master-agent residual income' in t['mi_note']

    def test_no_ma_money_means_no_sentence_about_it(self):
        t = self._gp_with_ma([_mi_row('2026-10-31T10:00:00+00:00', 10.0)], 0.0)
        assert 'master-agent' not in t['mi_note']
