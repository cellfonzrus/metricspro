"""The MR bracket is the manual's arithmetic, and every number in it is a DECLARATION.

Red before the code. Each assertion names the clause it comes from, so a future reader can check
the test against the contract rather than against our memory of it.

Manual: Total Wireless *Exclusive Retailer Manual* effective 11/20/2026, ss1.26 (7MR), ss1.27 (4MR),
Exhibit 1 (the fifteen-day application), Chart 1 + footnote 2 (the grid and the fallback order).
"""
from datetime import date

import pytest

from app.modules.commcalc import mr_bracket as mb


# ---------------------------------------------------------------- declarations, not literals

def policy(metric, *, replenishments, lookback, **kw):
    """A policy ROW. Nothing below may work without one being handed in."""
    out = {
        "metric_key": metric,
        "replenishments_required": replenishments,
        "lookback_months": lookback,
        "window_months": 3,
        "min_activations": 15,
        "apply_offset_days": 15,
        "counted_until": "quarter_end",
    }
    out.update(kw)
    return out


POLICIES = [policy("7MR", replenishments=7, lookback=8),
            policy("4MR", replenishments=4, lookback=5)]

# Chart 1 at Store Size 3 (7-20 doors). Thresholds are the FLOOR of each bracket.
GRID = [
    {"bracket": "Bracket 1", "store_size_key": "s3", "min_rate": {"7MR": 0.57, "4MR": 0.80}},
    {"bracket": "Bracket 2", "store_size_key": "s3", "min_rate": {"7MR": 0.44, "4MR": 0.69}},
    {"bracket": "Bracket 3", "store_size_key": "s3", "min_rate": {"7MR": 0.31, "4MR": 0.55}},
    {"bracket": "Bracket 4", "store_size_key": "s3", "min_rate": {"7MR": 0.0, "4MR": 0.0}},
]


def row(year, month, acts, reached=None, ratio_excluded=0, location="L1"):
    return {"year": year, "month": month, "location": location,
            "activations": acts, "reached": reached or {}, "ratio_excluded": ratio_excluded}


# ---------------------------------------------------------------- ss1.26: the window derivation

def test_the_7mr_window_is_the_three_months_commencing_eight_months_before_the_quarter():
    """ss1.26 'three (3) calendar month period commencing eight (8) months prior to the
    commencement of the calendar quarter during which the metric is measured'."""
    assert mb.window_months(POLICIES[0], year=2026, quarter=4) == [(2026, 2), (2026, 3), (2026, 4)]


def test_the_4mr_window_commences_five_months_before():
    """ss1.27, same sentence with five in place of eight."""
    assert mb.window_months(POLICIES[1], year=2026, quarter=4) == [(2026, 5), (2026, 6), (2026, 7)]


def test_the_lookback_crosses_a_year_boundary_without_special_casing():
    assert mb.window_months(POLICIES[0], year=2027, quarter=2) == [(2026, 8), (2026, 9), (2026, 10)]


def test_the_offsets_come_from_the_policy_and_nowhere_else():
    """Hand it a different look-back and it must answer differently. A module that knows
    'eight' on its own would pass the first test and fail this one."""
    nine = policy("7MR", replenishments=7, lookback=9)
    assert mb.window_months(nine, year=2026, quarter=4) == [(2026, 1), (2026, 2), (2026, 3)]


# ---------------------------------------------------------------- Exhibit 1: the fifteen days

def test_the_bracket_applies_fifteen_days_after_the_quarter_ends():
    """Exhibit 1 states our own band outright: 'January 15th-April 14th 2027'."""
    assert mb.application_window(POLICIES[0], year=2026, quarter=4) == (date(2027, 1, 15), date(2027, 4, 14))


# ---------------------------------------------------------------- ss1.26: the worked example

def test_the_manuals_own_worked_example_clears_the_minimum():
    """'two (2) Activations in February 2026, and seven (7) in each of March and April 2026
    (i.e. for a total of 16 Activations)' -> a valid 7MR for Q4 2026."""
    rows = [row(2026, 2, 2), row(2026, 3, 7), row(2026, 4, 7)]
    reading = mb.measure(rows, policy=POLICIES[0], year=2026, quarter=4)
    assert reading.denominator == 16
    assert reading.valid is True


def test_one_short_of_the_minimum_is_not_a_valid_window():
    """'if the Exclusive Retailer had less than fifteen (15) Activations total ... it would not
    meet the minimum requirements for calculation of 7MR'."""
    rows = [row(2026, 2, 2), row(2026, 3, 6), row(2026, 4, 6)]
    reading = mb.measure(rows, policy=POLICIES[0], year=2026, quarter=4)
    assert reading.denominator == 14
    assert reading.valid is False
    assert "fifteen" in reading.why or "15" in reading.why


def test_the_minimum_is_pooled_across_the_window_not_required_each_month():
    """February contributes two, which no month-by-month reading of the minimum would allow."""
    rows = [row(2026, 2, 2), row(2026, 3, 7), row(2026, 4, 7)]
    assert mb.measure(rows, policy=POLICIES[0], year=2026, quarter=4).valid is True


def test_months_outside_the_window_are_not_counted():
    rows = [row(2026, 1, 40), row(2026, 2, 2), row(2026, 3, 7), row(2026, 4, 7), row(2026, 5, 40)]
    assert mb.measure(rows, policy=POLICIES[0], year=2026, quarter=4).denominator == 16


# ---------------------------------------------------------------- ss1.26: the ratio is pooled

def test_the_ratio_is_pooled_and_not_an_average_of_the_months():
    """Numerator over denominator across the whole window. Pennsylvania Ave really does differ:
    pooled 136/238 = 57.1% (Bracket 1) against a simple monthly mean of 56.3% (Bracket 2)."""
    rows = [row(2026, 2, 100, {7: 60}), row(2026, 3, 100, {7: 60}), row(2026, 4, 38, {7: 16})]
    reading = mb.measure(rows, policy=POLICIES[0], year=2026, quarter=4)
    assert reading.numerator == 136
    assert reading.denominator == 238
    assert reading.rate == pytest.approx(136 / 238)


def test_the_numerator_reads_the_replenishment_count_the_policy_requires():
    """A 4MR policy must read the 4-replenishment column, not the 7."""
    rows = [row(2026, 5, 50, {4: 40, 7: 5}), row(2026, 6, 50, {4: 30, 7: 5})]
    assert mb.measure(rows, policy=POLICIES[1], year=2026, quarter=4).numerator == 70


# ---------------------------------------------------------------- ss1.26: Lifeline+

def test_lifeline_counts_towards_the_minimum_but_not_towards_the_ratio():
    """'Lifeline+ Activations contribute towards calculating a location's total minimum number of
    Activations within a calendar month but do not contribute to the denominator or numerator'."""
    rows = [row(2026, 2, 10, {7: 4}, ratio_excluded=6),
            row(2026, 3, 10, {7: 4}, ratio_excluded=0)]
    reading = mb.measure(rows, policy=POLICIES[0], year=2026, quarter=4)
    assert reading.minimum_count == 20          # clears fifteen
    assert reading.valid is True
    assert reading.denominator == 14            # but the six are out of the ratio
    assert reading.numerator == 8


# ---------------------------------------------------------------- Chart 1 + footnote 2

def test_the_bracket_comes_from_the_grid_it_is_handed():
    reading = mb.measure([row(2026, 2, 100, {7: 58})], policy=POLICIES[0], year=2026, quarter=4)
    assert mb.bracket_for(reading, grid=GRID, store_size_key="s3") == "Bracket 1"


def test_a_different_grid_gives_a_different_answer_so_no_threshold_is_in_the_code():
    strict = [dict(g, min_rate={"7MR": 0.99, "4MR": 0.99}) for g in GRID[:1]] + GRID[1:]
    reading = mb.measure([row(2026, 2, 100, {7: 58})], policy=POLICIES[0], year=2026, quarter=4)
    assert mb.bracket_for(reading, grid=strict, store_size_key="s3") == "Bracket 2"


def test_the_grid_is_read_for_the_store_size_asked_for():
    other = [dict(g, store_size_key="s1") for g in GRID]
    reading = mb.measure([row(2026, 2, 100, {7: 58})], policy=POLICIES[0], year=2026, quarter=4)
    with pytest.raises(mb.NotDeclared):
        mb.bracket_for(reading, grid=other, store_size_key="s3")


# ---------------------------------------------------------------- the fallback order

def test_seven_falls_back_to_four_when_the_seven_window_is_short():
    """Chart 1 fn 2: 7MR if it can be measured, else 4MR, else New Dealer."""
    rows = [row(2026, 2, 5), row(2026, 5, 40, {4: 30}), row(2026, 6, 40, {4: 20})]
    res = mb.resolve(rows, policies=POLICIES, grid=GRID, year=2026, quarter=4, store_size_key="s3")
    assert res.metric_key == "4MR"
    assert res.bracket == "Bracket 3"           # 50/80 = 62.5%, inside 55-68%


def test_neither_window_measurable_is_new_dealer_and_says_why():
    rows = [row(2026, 2, 3), row(2026, 5, 4)]
    res = mb.resolve(rows, policies=POLICIES, grid=GRID, year=2026, quarter=4, store_size_key="s3")
    assert res.bracket == mb.NEW_DEALER
    assert res.metric_key is None
    assert res.why


def test_seven_is_used_whenever_it_can_be_even_if_four_would_pay_better():
    """The fallback is an ORDER, not a choice. A store must not be able to pick its best window."""
    rows = [row(2026, 2, 20, {7: 2}), row(2026, 5, 20, {4: 20})]
    res = mb.resolve(rows, policies=POLICIES, grid=GRID, year=2026, quarter=4, store_size_key="s3")
    assert res.metric_key == "7MR"
    assert res.bracket == "Bracket 4"


# ---------------------------------------------------------------- absence is never a default

def test_no_policy_refuses_rather_than_assuming_the_house_card():
    with pytest.raises(mb.NotDeclared):
        mb.resolve([row(2026, 2, 50)], policies=[], grid=GRID,
                   year=2026, quarter=4, store_size_key="s3")


def test_no_grid_refuses_rather_than_answering():
    with pytest.raises(mb.NotDeclared):
        mb.resolve([row(2026, 2, 50)], policies=POLICIES, grid=[],
                   year=2026, quarter=4, store_size_key="s3")


def test_a_store_size_nobody_declared_refuses():
    with pytest.raises(mb.NotDeclared):
        mb.resolve([row(2026, 2, 50, {7: 30})], policies=POLICIES, grid=GRID,
                   year=2026, quarter=4, store_size_key="s9")


# ---------------------------------------------------------------- locations are kept apart

def test_each_location_is_measured_on_its_own_window():
    rows = [row(2026, 2, 20, {7: 18}, location="A"),
            row(2026, 2, 20, {7: 2}, location="B")]
    out = mb.resolve_by_location(rows, policies=POLICIES, grid=GRID,
                                 year=2026, quarter=4, store_size_key="s3")
    assert out["A"].bracket == "Bracket 1"
    assert out["B"].bracket == "Bracket 4"


def test_one_locations_activations_never_reach_another():
    rows = [row(2026, 2, 16, location="A"), row(2026, 2, 3, {7: 3}, location="B")]
    out = mb.resolve_by_location(rows, policies=POLICIES, grid=GRID,
                                 year=2026, quarter=4, store_size_key="s3")
    assert out["B"].bracket == mb.NEW_DEALER     # B has three of its own, not nineteen
