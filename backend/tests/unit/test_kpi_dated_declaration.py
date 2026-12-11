"""WHEN DID A KPI START COUNTING — the pure rules (index §COMMCALC-119).

Owner directive 2026-12-11: *"Trade ins are the 8th kpi, and they will be measured for payout,
effective January"*. `commcalc.carrier_kpi_metric` had no start date, so saving a metric made it
scored for every period that has ever existed — and the commission engine recalculates closed months
on demand, so the row would have re-scored months that were already paid.

The money that turns on it is measured, not invented (house org, `rep_commissions`): the reduced tier
needs 5 of the metrics met and 8 of November's 42 reps sit at 4 on a $2,394.15 subtotal, so one more
met metric is about $598.54 of a closed month's pay. A month is the unit of pay here, so the date is
a month, spelled either way the platform spells one.
"""

from app.modules.commcalc import kpi_failing as kf


TRADEIN = ("tradein", "Trade-ins", "kpi_tradein_target", 3)
SEVEN = [tuple(d) for d in kf.BUILTIN_KPI_DEFS]
EIGHT = SEVEN + [TRADEIN]


def in_force(period, starts=None):
    # `starts is None`, not `starts or` — an EMPTY starts map is a real case here ("nobody dated
    # anything") and `or` would quietly substitute the dated one for it.
    return [d[0] for d in kf.defs_in_force(
        EIGHT, {"tradein": "January 2027"} if starts is None else starts, period)]


# ── WHAT COUNTS AS A START ───────────────────────────────────────────────────────────────────────

def test_a_metric_nobody_dated_is_in_force_for_every_period():
    assert kf.metric_in_force(None, "July 2026") is True
    assert kf.metric_in_force("", "July 2026") is True
    assert in_force("July 2026", {}) == [d[0] for d in EIGHT]


def test_the_start_month_itself_counts():
    assert "tradein" in in_force("January 2027")
    assert "tradein" not in in_force("December 2026")


def test_a_later_month_whose_name_sorts_earlier_still_counts():
    # 'December 2027' is eleven months AFTER 'January 2027' and sorts before it as text. A string
    # comparison would drop the metric for most of its first year and read perfectly.
    assert "December 2027" < "January 2027"
    assert "tradein" in in_force("December 2027")
    assert "tradein" in in_force("August 2027")


def test_either_period_spelling_works_on_either_side():
    assert "tradein" in in_force("2027-01")
    assert "tradein" in in_force("January 2027", {"tradein": "2027-01"})
    assert "tradein" not in in_force("2026-12", {"tradein": "2027-01"})


# ── WHAT UNREADABLE MEANS, AND IT IS NOT THE SAME ON BOTH SIDES ──────────────────────────────────

def test_an_unreadable_start_leaves_the_metric_in_force():
    # The metric WAS declared. Dropping it because its date is a typo is the blank that looks like
    # "nobody sold any" — the §COMMCALC-86 defect wearing the opposite hat.
    assert kf.metric_in_force("banana", "January 2027") is True
    assert "tradein" in in_force("January 2027", {"tradein": "banana"})


def test_an_unreadable_period_cannot_judge_a_dated_metric():
    # A month name with no year is not a period (§CORE-66). Missing beats wrong on a money gate.
    assert kf.metric_in_force("January 2027", "october") is False
    assert "tradein" not in in_force("october")
    assert "tradein" not in in_force("")


def test_no_period_asked_means_the_question_was_not_asked():
    assert [d[0] for d in kf.defs_in_force(EIGHT, {"tradein": "January 2027"}, None)] \
        == [d[0] for d in EIGHT]


# ── WHAT IT DOES TO A SCORE ──────────────────────────────────────────────────────────────────────

VALUES = {"atu": 60, "protect": 90, "boostapp": 70, "familyplan": 50,
          "byod": 40, "tmr3": 75, "aal": 6, "tradein": 9}
TARGETS = {k: t for (k, _l, _c, t) in EIGHT}


def test_a_closed_month_is_not_re_scored():
    met, total, _ev, _nd = kf.score(VALUES, kf.defs_in_force(EIGHT, {"tradein": "January 2027"},
                                                             "November 2026"), TARGETS)
    assert (met, total) == (7, 7)


def test_from_the_start_month_it_is_scored():
    met, total, _ev, _nd = kf.score(VALUES, kf.defs_in_force(EIGHT, {"tradein": "January 2027"},
                                                             "January 2027"), TARGETS)
    assert (met, total) == (8, 8)


def test_a_declared_metric_nothing_feeds_scores_nobody():
    # The honest denominator: a metric with no value is no_data, not a failed zero. So declaring the
    # unlock health check before its number has a source moves no payout at all.
    defs = kf.defs_in_force([("unlockhealth", "Unlock health check",
                              "kpi_unlockhealth_target", 1)],
                            {"unlockhealth": "January 2027"}, "January 2027")
    assert kf.score({}, defs, {"unlockhealth": 1})[:2] == (0, 0)


# ── THE EIGHTH METRIC'S OWN SHAPE ────────────────────────────────────────────────────────────────

def test_the_scored_figure_is_the_reps_own_count():
    values, sources = kf.rep_kpi_values([TRADEIN], rep_row={"trade_ins": 4})
    assert values["tradein"] == 4.0
    assert sources["tradein"] == kf.SOURCE_REP_DLAR


def test_a_rep_with_no_advocate_row_reads_no_data_not_the_stores_number():
    values, _ = kf.rep_kpi_values([TRADEIN], rep_row={}, store_row={"trade_ins": 9})
    assert values["tradein"] is None


def test_zero_trade_ins_is_a_measurement():
    assert kf.rep_kpi_values([TRADEIN], rep_row={"trade_ins": 0})[0]["tradein"] == 0.0


def test_it_is_not_a_house_default_for_every_tenant():
    assert "tradein" not in [k for (k, _l, _c, _d) in kf.BUILTIN_KPI_DEFS]


def test_the_carriers_logistics_columns_score_nobody():
    for col in ("trade_ins_received", "trade_ins_reimbursed"):
        assert not any(col in cols for cols in kf.REP_DLAR_COLUMNS.values())
        assert col not in kf.STORE_KPI_COLUMNS.values()


def test_it_needs_no_hand_entry_box():
    assert kf.auto_fed("tradein") is True
    assert kf.grain_of("tradein") == kf.GRAIN_REP
