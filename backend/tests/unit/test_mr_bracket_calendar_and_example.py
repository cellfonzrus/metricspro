"""SCREEN 1's arithmetic — the window calendar and the worked example (index §COMMCALC-145).

OWNER ASK 2027-01-01: *"showing the exact workflow with an example ... the bracket grid be shown on
top of the page for thr user to understand ... use everything from thr manual to build a proper
workflow nothing should be random and lead to the other screen one by one"*.

TWO RULES THESE TESTS EXIST TO HOLD.

ONE — THE EXAMPLE USES THE TENANT'S OWN MEASURED ROWS, NEVER INVENTED ONES. A worked example that
makes up activations to illustrate a rule is simulated data wearing a real page's clothes: the
reader cannot tell it from a measurement, and the first person to act on it acts on a number nobody
measured. So `worked_example` takes the SAME rows `measure` takes and shows the real arithmetic
step by step. With no rows it says there is nothing to work through, and shows nothing.

TWO — NOTHING IS DECLARED MEANS NOTHING IS ANSWERED (owner directive 2026-10-30). Both functions
raise `NotDeclared` rather than reaching for a house default, because the look-back, the window
length and the offset are a tenant's own contract and there is no correct value to guess.
"""
import datetime
import pytest

from app.modules.commcalc import mr_bracket as mb

# A declaration shaped like a real one, with numbers that are this fixture's and nobody else's.
SEVEN = {"metric_key": "7mr", "replenishments_required": 7, "lookback_months": 8,
         "window_months": 3, "min_activations": 15, "apply_offset_days": 14, "sort_order": 1}
FOUR = {"metric_key": "4mr", "replenishments_required": 4, "lookback_months": 5,
        "window_months": 3, "min_activations": 15, "apply_offset_days": 14, "sort_order": 2}
GRID = [
    {"store_size_key": "s3", "bracket": "B1", "min_rate": {"7mr": 0.57, "4mr": 0.80}},
    {"store_size_key": "s3", "bracket": "B2", "min_rate": {"7mr": 0.44, "4mr": 0.69}},
    {"store_size_key": "s3", "bracket": "B3", "min_rate": {"7mr": 0.31, "4mr": 0.55}},
    {"store_size_key": "s3", "bracket": "B4", "min_rate": {"7mr": 0.0, "4mr": 0.0}},
]
ROWS = [
    {"year": 2026, "month": 2, "location": "A", "activations": 100, "reached": {7: 60}},
    {"year": 2026, "month": 3, "location": "A", "activations": 80, "reached": {7: 40}},
    {"year": 2026, "month": 4, "location": "A", "activations": 58, "reached": {7: 36}},
]


# --------------------------------------------------------------- the calendar

def test_the_calendar_names_each_quarter_its_window_and_when_it_applies():
    """§1.26 + Exhibit 1: a quarter is measured over a window and prices a LATER band of dates."""
    plans = mb.calendar(policies=[SEVEN, FOUR], year=2026, quarter=4, count=1)
    assert len(plans) == 1
    p = plans[0]
    assert (p.year, p.quarter) == (2026, 4)
    assert p.starts == datetime.date(2026, 10, 1)
    assert p.ends == datetime.date(2026, 12, 31)
    # The offset is declared in days, so the band it prices is derived, never typed.
    assert p.applies_from == datetime.date(2027, 1, 14)
    assert p.applies_to == datetime.date(2027, 4, 13)


def test_the_calendar_carries_one_window_per_declared_policy_in_the_declared_order():
    """THE FALLBACK IS AN ORDER, so the calendar must show it as one."""
    p = mb.calendar(policies=[SEVEN, FOUR], year=2026, quarter=4, count=1)[0]
    assert [w.metric_key for w in p.windows] == ["7mr", "4mr"]
    assert p.windows[0].months == [(2026, 2), (2026, 3), (2026, 4)]
    assert p.windows[1].months == [(2026, 5), (2026, 6), (2026, 7)]


def test_the_calendar_walks_forward_and_rolls_the_year():
    plans = mb.calendar(policies=[SEVEN], year=2026, quarter=4, count=4)
    assert [(p.year, p.quarter) for p in plans] == [(2026, 4), (2027, 1), (2027, 2), (2027, 3)]


def test_the_calendar_says_which_window_is_still_open():
    """A quarter not yet ended can still change; saying so is the whole point of the screen."""
    plans = mb.calendar(policies=[SEVEN], year=2026, quarter=4, count=2, today=datetime.date(2027, 1, 1))
    assert plans[0].decided is True      # Q4 closed on 31 December
    assert plans[1].decided is False     # Q1 2027 is open


def test_the_calendar_refuses_to_invent_a_window_nobody_declared():
    with pytest.raises(mb.NotDeclared):
        mb.calendar(policies=[], year=2026, quarter=4, count=1)


def test_the_calendar_refuses_a_count_that_asks_for_no_quarters():
    with pytest.raises(mb.NotDeclared):
        mb.calendar(policies=[SEVEN], year=2026, quarter=4, count=0)


# --------------------------------------------------------------- the worked example

def test_the_worked_example_shows_each_month_of_the_real_window():
    ex = mb.worked_example(ROWS, policy=SEVEN, grid=GRID, year=2026, quarter=4, store_size_key="s3")
    assert [s.month for s in ex.steps] == [(2026, 2), (2026, 3), (2026, 4)]
    assert [s.activations for s in ex.steps] == [100, 80, 58]
    assert [s.reached for s in ex.steps] == [60, 40, 36]


def test_the_worked_example_pools_and_never_averages():
    """136 / 238 = 57.1% is Bracket 1; the mean of the three months is 56.3% and is Bracket 2."""
    ex = mb.worked_example(ROWS, policy=SEVEN, grid=GRID, year=2026, quarter=4, store_size_key="s3")
    assert ex.numerator == 136
    assert ex.denominator == 238
    assert round(ex.rate, 4) == round(136 / 238, 4)
    assert ex.bracket == "B1"


def test_the_worked_example_states_the_floor_it_had_to_clear():
    ex = mb.worked_example(ROWS, policy=SEVEN, grid=GRID, year=2026, quarter=4, store_size_key="s3")
    assert ex.minimum_count == 238
    assert ex.minimum_required == 15
    assert ex.meets_minimum is True


def test_the_worked_example_names_the_band_it_fell_in_and_the_next_one_up():
    """Screen 1 ends with "so where do we stand" — the distance to the next band is that question."""
    ex = mb.worked_example(ROWS, policy=SEVEN, grid=GRID, year=2026, quarter=4, store_size_key="s3")
    assert ex.band_floor == 0.57
    assert ex.next_bracket is None          # already the top band
    lower = [dict(r, reached={7: 30}) for r in ROWS]
    ex2 = mb.worked_example(lower, policy=SEVEN, grid=GRID, year=2026, quarter=4, store_size_key="s3")
    assert ex2.bracket == "B3"
    assert ex2.next_bracket == "B2"
    assert ex2.next_floor == 0.44


def test_the_worked_example_invents_nothing_when_there_is_nothing_to_work_through():
    """A page that shows a made-up example cannot be told from one that shows a measurement."""
    ex = mb.worked_example([], policy=SEVEN, grid=GRID, year=2026, quarter=4, store_size_key="s3")
    assert ex.steps == []
    assert ex.rate is None
    assert ex.bracket is None
    assert "no activation" in ex.why.lower()


def test_the_worked_example_says_when_the_floor_is_not_met_rather_than_showing_a_bracket():
    thin = [{"year": 2026, "month": 2, "location": "A", "activations": 4, "reached": {7: 4}}]
    ex = mb.worked_example(thin, policy=SEVEN, grid=GRID, year=2026, quarter=4, store_size_key="s3")
    assert ex.meets_minimum is False
    assert ex.bracket is None
    assert "minimum" in ex.why.lower()


def test_the_worked_example_refuses_a_store_size_nobody_declared():
    with pytest.raises(mb.NotDeclared):
        mb.worked_example(ROWS, policy=SEVEN, grid=GRID, year=2026, quarter=4,
                          store_size_key="a size this tenant never declared")


def test_the_worked_example_requires_the_store_size_rather_than_defaulting_to_one():
    """The one place a house default is BANNED: a size band is a tenant's own vocabulary."""
    with pytest.raises(TypeError):
        mb.worked_example(ROWS, policy=SEVEN, grid=GRID, year=2026, quarter=4)


def test_the_worked_example_agrees_with_measure_because_it_calls_it():
    """Two paths answering one question is the duplicate defect; this asserts there is one path."""
    reading = mb.measure(ROWS, policy=SEVEN, year=2026, quarter=4)
    ex = mb.worked_example(ROWS, policy=SEVEN, grid=GRID, year=2026, quarter=4, store_size_key="s3")
    assert (ex.numerator, ex.denominator, ex.rate) == (
        reading.numerator, reading.denominator, reading.rate)


# --------------------------------------------- how far from the next band (Screen 2's last column)

def test_the_distance_to_the_next_band_is_whole_lines_rounded_up():
    """A part of a customer cannot replenish. 0.57 x 238 = 135.66, so 136 is the line to clear."""
    reading = mb.measure([{"year": 2026, "month": 2, "location": "A", "activations": 238,
                           "reached": {7: 130}}],
                         policy=dict(SEVEN, lookback_months=8, window_months=1),
                         year=2026, quarter=4)
    d = mb.distance_to(reading, grid=GRID, store_size_key="s3")
    assert d.next_bracket == "B1"
    assert d.next_floor == 0.57
    assert d.lines_short == 136 - 130


def test_a_location_already_in_the_top_band_has_no_next_one():
    reading = mb.measure([{"year": 2026, "month": 2, "location": "A", "activations": 100,
                           "reached": {7: 90}}],
                         policy=dict(SEVEN, window_months=1), year=2026, quarter=4)
    d = mb.distance_to(reading, grid=GRID, store_size_key="s3")
    assert d.next_bracket is None and d.lines_short is None


def test_a_window_that_could_not_be_measured_has_no_distance_rather_than_a_zero():
    reading = mb.measure([], policy=SEVEN, year=2026, quarter=4)
    d = mb.distance_to(reading, grid=GRID, store_size_key="s3")
    assert d.next_bracket is None and d.lines_short is None and d.why


def test_the_resolution_keeps_the_reasons_the_earlier_windows_were_skipped():
    """Screen 2 must be able to say WHY a location fell to its second metric."""
    thin = [{"year": 2026, "month": 5, "location": "A", "activations": 60, "reached": {4: 45}}]
    res = mb.resolve(thin, policies=[SEVEN, FOUR], grid=GRID, year=2026, quarter=4,
                     store_size_key="s3")
    assert res.metric_key == "4mr"
    assert any("minimum" in t.lower() for t in res.tried)
