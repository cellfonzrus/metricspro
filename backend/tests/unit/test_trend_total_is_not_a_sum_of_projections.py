"""A PROJECTION IS A FUNCTION OF A TOTAL, NEVER A SUM OF PROJECTIONS (index §CORE-85.7).

FOUND 2026-12-14 while diagnosing why two Executive MTD exports disagreed. They disagreed because
they were run under different filters — but inside ONE run, over ONE set of sales, the report's own
TOTAL row contradicted itself between its two tabs:

    by_location   Trending Box 1,110   Trending Acc. Sales 66,324.56
    by_employee   Trending Box 1,112   Trending Acc. Sales 66,324.58

Both tabs fold the SAME 466 activations and the SAME $27,813.53 of accessories; only the GRAIN
differs (16 stores against 25 people). The total row summed each row's already-ROUNDED projection,
so the answer depended on how many rows the rounding was spread across. Neither figure was the
projection of the total: 466 x 2.384615 is 1,111.

THE CLASS is the one the owner's 2026-12-09 ruling already named in the P&L — *a sum of per-store
parts is not the figure the books place at no part*. Here it is the rounding, not an unattributed
dollar, but the shape is the same: a total that is assembled from its parts answers a different
question from the total itself, and a reader comparing two grains of one report sees the report
disagree with itself.

THE FIX is that a projected figure is computed ONCE, from the figure being projected, through the
ONE home for "what is this month trending to" (`month_trend.carry`). The rows had been multiplying
inline, which is why the totals could sum something nobody had declared a projection.
"""
import pytest

from app.modules.commcalc import month_trend


# ── THE ONE HOME ──────────────────────────────────────────────────────────────────────────────────
def test_carry_projects_a_count_to_a_whole_number():
    assert month_trend.carry(466, 2.384615, unit='count') == 1111


def test_carry_projects_money_to_the_cent():
    # 27,813.53 x 2.384615 = 66,324.5558… -> 66,324.56. (That the by-LOCATION tab already printed
    # this is a coincidence of 16 roundings nearly cancelling; the by-EMPLOYEE tab's 25 roundings
    # left it 2c out. Neither tab was computing it — both were summing their rows.)
    assert month_trend.carry(27813.53, 2.384615, unit='dollars') == 66324.56


def test_a_finished_month_carries_nothing():
    assert month_trend.carry(466, 1.0, unit='count') == 466


def test_zero_sold_is_a_measurement_and_projects_to_zero():
    # Nothing sold IS an answer. It must not come back None and print as "not measured".
    assert month_trend.carry(0, 2.384615, unit='count') == 0
    assert month_trend.carry(0.0, 2.384615, unit='dollars') == 0.0


@pytest.mark.parametrize("bad", [None, "", "abc", object()])
def test_an_unmeasurable_input_carries_to_zero_rather_than_raising(bad):
    # A report must not 500 over a projected column. The row builders have always treated an absent
    # cell as 0 here (`round(x or 0 * f)`), and that behaviour is preserved exactly.
    assert month_trend.carry(bad, 2.0, unit='count') == 0


def test_carry_agrees_with_project_over_the_same_window():
    # `carry` is the factor-shaped door to the same arithmetic `project` does from a window, so the
    # two cannot answer differently for a complete window — otherwise this module would hold the very
    # divergence it exists to prevent.
    w = {'complete': True, 'elapsed': 13, 'days_in_month': 31}
    f = month_trend.factor(w)
    assert month_trend.carry(466, f, unit='count') == month_trend.project(466, w, unit='count')
    assert month_trend.carry(27813.53, f, unit='dollars') == month_trend.project(27813.53, w, unit='dollars')


# ── THE REGRESSION: THE TWO TABS OF ONE RUN ───────────────────────────────────────────────────────
# The measured December 2026 rows, by store and by person, of the SAME 466 activations. The old
# "sum the rows' projections" rule produced 1,110 from one grain and 1,112 from the other; the
# projection of the total is one number whatever the grain.
BY_STORE = [58, 53, 47, 39, 38, 31, 27, 25, 22, 21, 21, 19, 18, 18, 16, 13]
BY_PERSON = [47, 43, 42, 38, 29, 27, 24, 19, 18, 17, 17, 16, 15, 15, 14, 13, 12, 11, 10, 10, 9, 8, 7, 4, 1]
FACTOR = 2.384615


def test_the_two_grains_fold_the_same_activations():
    assert sum(BY_STORE) == sum(BY_PERSON) == 466


def test_summing_the_rows_projections_is_what_made_the_tabs_disagree():
    # The defect, reproduced from the real figures — this is the rule being replaced, not the fix.
    old_by_store = sum(round(n * FACTOR) for n in BY_STORE)
    old_by_person = sum(round(n * FACTOR) for n in BY_PERSON)
    assert (old_by_store, old_by_person) == (1110, 1112)
    assert old_by_store != old_by_person


def test_projecting_the_total_gives_one_answer_at_either_grain():
    a = month_trend.carry(sum(BY_STORE), FACTOR, unit='count')
    b = month_trend.carry(sum(BY_PERSON), FACTOR, unit='count')
    assert a == b == 1111


def test_the_total_is_the_projection_of_the_total_not_of_its_parts():
    # The property, stated once so a future grain cannot reintroduce the defect: the total must not
    # depend on how the same figure was split up.
    for grain in (BY_STORE, BY_PERSON, [466], [233, 233], [1] * 466):
        assert month_trend.carry(sum(grain), FACTOR, unit='count') == 1111
