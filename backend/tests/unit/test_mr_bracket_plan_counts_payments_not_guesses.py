"""SCREEN 4 — how many payments reach the bracket the user wants, and which of them can arrive in
time (index §COMMCALC-145.4).

OWNER DIRECTIVE 2027-01-01: *"then we need a report to asses how many customers to contact or make
those. Bill payments to be in the deisered bracket as defined by the user"*.

★ THE FUNNEL, AND WHY IT IS NOT "LINES SHORT x ONE PAYMENT". A line already two replenishments in
needs fewer payments to reach seven than a line that has made one. So the cheapest way to close a
numerator gap is to take the DEEPEST lines first, and the number of PAYMENTS is not the number of
LINES — which is what every "how many do we need" answer gets wrong.

★ AND A LINE CANNOT BE REACHED IF THE MONTHS HAVE RUN OUT. A replenishment happens once a month, so
a line five payments short of the depth with three months left in the quarter cannot get there at
any price. Counting it would put a figure on a plan that cannot be executed.

Red before the code.
"""
import datetime
import pytest

from app.modules.commcalc import mr_bracket as MB
from app.modules.commcalc import mr_bracket_plan as MP

D = datetime.date

POLICY = {"metric_key": "deep", "replenishments_required": 7, "lookback_months": 8,
          "window_months": 3, "min_activations": 15, "apply_offset_days": 14, "sort_order": 1}

GRID = [{"store_size_key": "s", "bracket": "top", "min_rate": {"deep": 0.57}},
        {"store_size_key": "s", "bracket": "mid", "min_rate": {"deep": 0.44}},
        {"store_size_key": "s", "bracket": "low", "min_rate": {"deep": 0.0}}]

#: One location, 100 activations a month over the window. 40 of each month reached the required
#: depth; of the rest, 30 are one payment short, 20 are two short and 10 are three short.
ROWS = [{"year": 2026, "month": m, "location": "L", "activations": 100, "ratio_excluded": 0,
         "reached": {7: 40, 6: 70, 5: 90, 4: 100}}
        for m in (2, 3, 4)]


# ------------------------------------------------------------------ the funnel

def test_the_pool_is_read_per_depth_cheapest_first():
    pool = MP.funnel(ROWS, policy=POLICY, year=2026, quarter=4)
    # 70 reached six but only 40 reached seven, so 30 lines are ONE payment short. Per month.
    assert pool[1] == 90      # 3 months x 30
    assert pool[2] == 60      # 3 months x (90 - 70)
    assert pool[3] == 30      # 3 months x (100 - 90)


def test_a_depth_the_file_does_not_carry_is_absent_not_empty():
    rows = [dict(r, reached={7: 40, 6: 70}) for r in ROWS]
    pool = MP.funnel(rows, policy=POLICY, year=2026, quarter=4)
    assert pool[1] == 90
    assert 2 not in pool


def test_the_funnel_refuses_without_a_declaration():
    with pytest.raises(MB.NotDeclared):
        MP.funnel(ROWS, policy=None, year=2026, quarter=4)


# ------------------------------------------------------------------ the plan

def test_the_payments_are_not_the_lines():
    """THE CLAIM OF THE SCREEN. Closing a gap of 40 lines costs 40 payments only if every one of
    them is a single payment short — which is never true."""
    plan = MP.plan(ROWS, policy=POLICY, grid=GRID, year=2026, quarter=4, store_size_key="s",
                   target_bracket="mid", months_left=6)
    assert plan.lines_short > 0
    assert plan.payments_needed >= plan.lines_short


def test_the_deepest_lines_are_taken_first():
    """90 lines are one payment short, so a small gap is closed entirely out of those."""
    plan = MP.plan(ROWS, policy=POLICY, grid=GRID, year=2026, quarter=4, store_size_key="s",
                   target_bracket="mid", months_left=6)
    assert plan.payments_needed == plan.lines_short
    assert plan.by_depth[1] == plan.lines_short


def test_a_line_more_payments_short_than_months_left_cannot_be_reached_at_any_price():
    plan = MP.plan(ROWS, policy=POLICY, grid=GRID, year=2026, quarter=4, store_size_key="s",
                   target_bracket="top", months_left=1)
    assert plan.unreachable_lines > 0
    assert all(depth <= 1 for depth in plan.by_depth)


def test_a_target_out_of_reach_says_so_rather_than_naming_a_number():
    """An impossible plan is not a plan with a big number on it."""
    thin = [dict(r, reached={7: 1}) for r in ROWS]
    plan = MP.plan(thin, policy=POLICY, grid=GRID, year=2026, quarter=4, store_size_key="s",
                   target_bracket="top", months_left=1)
    assert plan.reachable is False and plan.why


def test_a_location_already_in_the_target_needs_nothing_and_says_so():
    strong = [dict(r, reached={7: 90, 6: 95, 5: 100}) for r in ROWS]
    plan = MP.plan(strong, policy=POLICY, grid=GRID, year=2026, quarter=4, store_size_key="s",
                   target_bracket="mid", months_left=6)
    assert plan.payments_needed == 0 and plan.lines_short == 0
    assert plan.already_there is True


def test_the_lines_to_clear_are_rounded_up():
    """At a floor of 0.44 over a denominator of 300 the line to clear is 132, not 131.99."""
    plan = MP.plan(ROWS, policy=POLICY, grid=GRID, year=2026, quarter=4, store_size_key="s",
                   target_bracket="mid", months_left=6)
    assert plan.numerator_needed == 132


def test_an_undeclared_target_refuses_rather_than_choosing_one():
    with pytest.raises(MB.NotDeclared):
        MP.plan(ROWS, policy=POLICY, grid=GRID, year=2026, quarter=4, store_size_key="s",
                target_bracket="a band nobody declared", months_left=6)


def test_an_unmeasurable_window_has_no_plan_and_not_a_plan_of_zero():
    plan = MP.plan([], policy=POLICY, grid=GRID, year=2026, quarter=4, store_size_key="s",
                   target_bracket="mid", months_left=6)
    assert plan.payments_needed is None and plan.why


# ------------------------------------------------------------------ the cost

def test_a_cost_needs_a_price_and_is_absent_without_one():
    """Nothing here invents what a replenishment costs. No price, no cost — never 0.00."""
    plan = MP.plan(ROWS, policy=POLICY, grid=GRID, year=2026, quarter=4, store_size_key="s",
                   target_bracket="mid", months_left=6)
    assert plan.cost is None
    priced = MP.plan(ROWS, policy=POLICY, grid=GRID, year=2026, quarter=4, store_size_key="s",
                     target_bracket="mid", months_left=6, price_per_payment=25.0)
    assert priced.cost == round(priced.payments_needed * 25.0, 2)


def test_a_price_of_zero_is_a_figure_and_not_an_absence():
    priced = MP.plan(ROWS, policy=POLICY, grid=GRID, year=2026, quarter=4, store_size_key="s",
                     target_bracket="mid", months_left=6, price_per_payment=0.0)
    assert priced.cost == 0.0


# ------------------------------------------------------------------ across locations

def test_each_location_is_planned_on_its_own_window():
    rows = ROWS + [dict(r, location="M", reached={7: 10, 6: 20, 5: 30}) for r in ROWS]
    plans = MP.plan_by_location(rows, policies=[POLICY], grid=GRID, year=2026, quarter=4,
                               store_size_key="s", target_bracket="mid", months_left=6)
    assert set(plans) == {"L", "M"}
    assert plans["L"].payments_needed != plans["M"].payments_needed


def test_one_locations_lines_never_close_anothers_gap():
    rows = ROWS + [dict(r, location="M", reached={7: 10, 6: 99, 5: 100}) for r in ROWS]
    plans = MP.plan_by_location(rows, policies=[POLICY], grid=GRID, year=2026, quarter=4,
                               store_size_key="s", target_bracket="mid", months_left=6)
    alone = MP.plan(ROWS, policy=POLICY, grid=GRID, year=2026, quarter=4, store_size_key="s",
                    target_bracket="mid", months_left=6)
    assert plans["L"].payments_needed == alone.payments_needed


# ------------------------------------------------------------------ what the band would pay

from app.modules.commcalc import mr_bracket_projection as PROJ   # noqa: E402
from app.modules.commcalc import carrier_expected_comp as CEC     # noqa: E402

NAC = "component"


def _rate(rung, value, bracket):
    return {"id": "%s-%s" % (rung, bracket), "component_key": NAC, "rate_type": "pct_mrc",
            "value": value, "first_month": rung, "duration_months": rung, "rung": rung,
            "payout_day_convention": "anniversary", "commission_kind": CEC.KIND_CONTRACTUAL,
            "bracket": bracket, "effective_date": "2026-11-20", "carrier_id": None,
            "product_key": None, "plan_category": None, "store": None}


RATE_ROWS = [_rate(n, v, b)
             for b, ladder in (("top", (0.50, 0.85)), ("mid", (0.50, 0.75)), ("low", (0.50, 0.50)))
             for n, v in enumerate(ladder, start=1)]
ACTS = {"L": [{"date": "2027-01-20", "mrc": 1000.0, "count": 10}]}


def _month(override=None):
    return PROJ.project(ACTS, retention_rows=ROWS, ladder_rows=RATE_ROWS, policies=[POLICY],
                        grid=GRID, store_size_key="s", start="2027-02-01", end="2027-02-28",
                        as_of="2027-01-01", day_convention="anniversary",
                        override_bracket=override)


def test_what_a_band_would_pay_is_the_same_composer_and_not_a_second_one():
    """One money path. Screen 4 needs what a band WOULD pay, and a second composition would give
    the platform two figures for one question."""
    now, better = _month(), _month("top")
    assert now["total"] is not None and better["total"] is not None
    assert better["total"] > now["total"]


def test_a_what_if_figure_is_labelled_on_the_answer_and_on_every_row():
    """A projected figure at a band nobody has reached is not a forecast, and nothing may show it
    as one."""
    better = _month("top")
    assert better["what_if"] is True and better["priced_at_bracket"] == "top"
    assert all(r["what_if"] for r in better["rows"])


def test_the_measurement_is_untouched_by_the_what_if():
    """Where a location actually stands must still be readable beside what it would earn."""
    now, better = _month(), _month("top")
    assert better["brackets"] == now["brackets"]
    assert all(r["standing_bracket"] == now["rows"][0]["bracket"] for r in better["rows"])


def test_the_real_projection_is_never_labelled_a_what_if():
    now = _month()
    assert now["what_if"] is False and now["priced_at_bracket"] is None
    assert not any(r["what_if"] for r in now["rows"])
