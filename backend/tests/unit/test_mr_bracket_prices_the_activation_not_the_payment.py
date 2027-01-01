"""SCREEN 3 — the projected commission for a month, priced by the bracket each ACTIVATION earned.

OWNER DIRECTIVE 2027-01-01: *"a report linking the 7mr and 4 Mr for each of the previous quarters as
defined in the manual to asses the projected commision for a given month"*.

THE WHOLE POINT OF THE SCREEN, AND THE REASON IT IS NOT A FILTER ON AN EXISTING REPORT. The bracket
attaches to the ACTIVATION, not to the payment. A carrier's own worked example pays the bracket
"for Activations which occur in the following calendar quarter", so one payment month carries
trailing rungs from several activation months, and those activation months can have been priced by
DIFFERENT quarters' brackets. A month's figure is therefore a sum over cohorts at different rates,
and no report that holds one rate per tenant can express it.

Red before the code.
"""
import datetime
import pytest

from app.modules.commcalc import mr_bracket as MB
from app.modules.commcalc import mr_bracket_projection as MP
from app.modules.commcalc import carrier_expected_comp as CEC

D = datetime.date

POLICY = {"metric_key": "7mr", "replenishments_required": 7, "lookback_months": 8,
          "window_months": 3, "min_activations": 15, "apply_offset_days": 14,
          "sort_order": 1, "measured_at": "location"}
SLOW = dict(POLICY, metric_key="4mr", replenishments_required=4, lookback_months=5, sort_order=2)

GRID = [{"store_size_key": "s3", "bracket": "B1", "min_rate": {"7mr": 0.57, "4mr": 0.69},
         "rung_pct": None},
        {"store_size_key": "s3", "bracket": "B2", "min_rate": {"7mr": 0.44, "4mr": 0.55},
         "rung_pct": None},
        {"store_size_key": "s3", "bracket": "B3", "min_rate": {"7mr": 0.31, "4mr": 0.31},
         "rung_pct": None}]


# ------------------------------------------------------------------ the inverse of the window

def test_governing_quarter_is_the_inverse_of_application_window():
    """A date inside the band `application_window` draws is answered by the quarter that drew it.

    One convention asked from two directions, the way `commission_legs.period_of_leg` and
    `leg_month_from_dates` are — never a second derivation.
    """
    for year in (2026, 2027):
        for quarter in (1, 2, 3, 4):
            begins, ends = MB.application_window(POLICY, year=year, quarter=quarter)
            assert MB.governing_quarter(POLICY, on=begins) == (year, quarter)
            assert MB.governing_quarter(POLICY, on=ends) == (year, quarter)
            mid = begins + datetime.timedelta(days=(ends - begins).days // 2)
            assert MB.governing_quarter(POLICY, on=mid) == (year, quarter)


def test_the_day_before_a_band_belongs_to_the_quarter_before_it():
    begins, _ = MB.application_window(POLICY, year=2026, quarter=4)
    assert begins == D(2027, 1, 14)
    assert MB.governing_quarter(POLICY, on=begins) == (2026, 4)
    assert MB.governing_quarter(POLICY, on=begins - datetime.timedelta(days=1)) == (2026, 3)


def test_governing_quarter_refuses_without_a_declaration():
    with pytest.raises(MB.NotDeclared):
        MB.governing_quarter(None, on=D(2027, 2, 1))


# ------------------------------------------------------------------ the rate home knows the bracket

def _row(component, rung, value, bracket):
    return {"id": "%s-%s-%s" % (component, rung, bracket), "component_key": component, "rate_type": "pct_mrc", "value": value,
            "first_month": rung, "duration_months": rung, "rung": rung,
            "payout_day_convention": "anniversary", "commission_kind": CEC.KIND_CONTRACTUAL,
            "bracket": bracket, "effective_date": "2026-11-20",
            "carrier_id": None, "product_key": None, "plan_category": None, "store": None}


NAC = "TBV MONTH New Activation Commission"


def test_a_ladder_carries_the_bracket_it_prices():
    lads, _ = CEC.ladders_from_rows([_row(NAC, 2, 0.75, "B2")])
    assert lads[0]["bracket"] == "B2"


def test_two_brackets_of_one_component_are_never_summed():
    """THE DEFECT THIS SCREEN FOUND. Two brackets for one component is what a bracket grid IS, and
    summing them reports twice what any location can earn."""
    lads, _ = CEC.ladders_from_rows([_row(NAC, 2, 0.75, "B2"), _row(NAC, 2, 0.70, "B3")])
    assert CEC.rung_expectation_detail(lads, 2, 1000.0, 10, bracket="B2")["total"] == 750.0
    assert CEC.rung_expectation_detail(lads, 2, 1000.0, 10, bracket="B3")["total"] == 700.0


def test_a_caller_that_asked_no_bracket_gets_an_absence_not_another_brackets_rate():
    """Never a silent fall back to a bracket the caller did not ask for (owner, 2026-10-30)."""
    lads, _ = CEC.ladders_from_rows([_row(NAC, 2, 0.75, "B2")])
    detail = CEC.rung_expectation_detail(lads, 2, 1000.0, 10)
    assert detail["total"] is None and detail["why"]


def test_a_row_naming_no_bracket_still_answers_every_bracket():
    """Every rate declared before the bracket existed keeps its meaning."""
    lads, _ = CEC.ladders_from_rows([_row(NAC, 2, 0.75, None)])
    for asked in (None, "B1", "B4"):
        assert CEC.rung_expectation_detail(lads, 2, 1000.0, 10, bracket=asked)["total"] == 750.0


def test_a_bracket_row_beats_the_unbracketed_row_beside_it():
    lads, _ = CEC.ladders_from_rows([_row(NAC, 2, 0.75, None), _row(NAC, 2, 0.70, "B3")])
    assert CEC.rung_expectation_detail(lads, 2, 1000.0, 10, bracket="B3")["total"] == 700.0
    assert CEC.rung_expectation_detail(lads, 2, 1000.0, 10, bracket="B2")["total"] == 750.0


def test_ladders_for_selects_by_the_same_rule():
    lads, _ = CEC.ladders_from_rows([_row(NAC, 2, 0.75, None), _row(NAC, 2, 0.70, "B3")])
    assert len(CEC.ladders_for(lads, bracket=None)) == 1
    assert CEC.ladders_for(lads, bracket=None)[0]["bracket"] is None
    assert len(CEC.ladders_for(lads, bracket="B3")) == 2


# ------------------------------------------------------------------ the composer

ACTS = {"168872": [{"date": "2027-01-20", "mrc": 1000.0, "count": 20},
                   {"date": "2026-12-20", "mrc": 1000.0, "count": 20}]}

RET = [{"year": 2026, "month": m, "location": "168872", "activations": 100,
        "reached": {7: 60, 4: 80}, "ratio_excluded": 0}
       for m in (2, 3, 4, 5, 6, 7)]

ROWS = [_row(NAC, 1, 0.50, "B1"), _row(NAC, 1, 0.50, "B2"), _row(NAC, 1, 0.50, "B3"),
        _row(NAC, 2, 0.75, "B1"), _row(NAC, 2, 0.70, "B2"), _row(NAC, 2, 0.50, "B3")]


def _project(start, end):
    return MP.project(ACTS, retention_rows=RET, ladder_rows=ROWS, policies=[POLICY, SLOW],
                      grid=GRID, store_size_key="s3", start=start, end=end, as_of="2027-01-01",
                      day_convention="anniversary")


def test_one_payment_month_can_hold_two_brackets():
    """A January activation is priced by the Q4 bracket; a December one by Q3's. The month's figure
    is their sum, and the response names both."""
    got = _project("2027-01-01", "2027-03-31")
    quarters = {row["activation_quarter"] for row in got["rows"]}
    assert quarters == {"2026Q3", "2026Q4"}


def test_the_total_is_the_sum_of_the_rows_and_never_a_second_arithmetic():
    got = _project("2027-01-01", "2027-03-31")
    assert got["total"] == round(sum(r["amount"] for r in got["rows"]), 2)


def test_each_row_says_which_window_priced_it():
    got = _project("2027-01-01", "2027-03-31")
    for row in got["rows"]:
        assert row["bracket"] and row["metric_key"] and row["location"]


def test_nothing_declared_is_a_sentence_and_never_a_zero():
    got = MP.project(ACTS, retention_rows=RET, ladder_rows=[], policies=[POLICY], grid=GRID,
                     store_size_key="s3", start="2027-01-01", end="2027-03-31")
    assert got["declared"] is False and got["total"] is None and got["note"]


def test_no_retention_file_is_a_different_sentence_from_no_declaration():
    got = MP.project(ACTS, retention_rows=[], ladder_rows=ROWS, policies=[POLICY], grid=GRID,
                     store_size_key="s3", start="2027-01-01", end="2027-03-31")
    assert got["total"] is None
    assert got["note"] != MP.project(ACTS, retention_rows=RET, ladder_rows=[], policies=[POLICY],
                                     grid=GRID, store_size_key="s3", start="2027-01-01",
                                     end="2027-03-31")["note"]


def test_a_location_with_no_retention_rows_is_named_and_not_priced_at_another_brackets_rate():
    acts = dict(ACTS, unknown=[{"date": "2027-01-20", "mrc": 1000.0, "count": 5}])
    got = MP.project(acts, retention_rows=RET, ladder_rows=ROWS, policies=[POLICY, SLOW],
                     grid=GRID, store_size_key="s3", start="2027-01-01", end="2027-03-31",
                     as_of="2027-01-01", day_convention="anniversary")
    assert "unknown" in got["unmeasured_locations"]
    assert all(r["location"] != "unknown" for r in got["rows"])


# ------------------------------------------------------------------ the decisive case

#: The same three months read by two different windows. Q4 2026 measures them on 7MR (8 months back
#: from 1 October) and Q3 2026 has no 7MR history at all, so it falls to 4MR over those same months.
#: Here 7MR is strong and 4MR is weak, so one location is in two different brackets depending on
#: WHEN it activated — which is the whole claim of this screen, and a figure priced at one bracket
#: for the month would be wrong by the difference between them.
SPLIT = [{"year": 2026, "month": m, "location": "168872", "activations": 100,
          "reached": {7: 60, 4: 35}, "ratio_excluded": 0} for m in (2, 3, 4)]


def test_two_activation_quarters_of_one_location_can_be_in_different_brackets():
    got = MP.project(ACTS, retention_rows=SPLIT, ladder_rows=ROWS, policies=[POLICY, SLOW],
                     grid=GRID, store_size_key="s3", start="2027-01-01", end="2027-03-31",
                     as_of="2027-01-01", day_convention="anniversary")
    placed = got["brackets"]["168872"]
    assert placed["2026Q4"]["bracket"] == "B1" and placed["2026Q4"]["metric_key"] == "7mr"
    assert placed["2026Q3"]["bracket"] == "B3" and placed["2026Q3"]["metric_key"] == "4mr"
    assert {r["bracket"] for r in got["rows"]} == {"B1", "B3"}


def test_the_figure_differs_from_pricing_the_whole_month_at_one_bracket():
    """The measurable consequence: one rate for the tenant is not the same money."""
    split = MP.project(ACTS, retention_rows=SPLIT, ladder_rows=ROWS, policies=[POLICY, SLOW],
                       grid=GRID, store_size_key="s3", start="2027-01-01", end="2027-03-31",
                       as_of="2027-01-01", day_convention="anniversary")
    flat = MP.project(ACTS, retention_rows=RET, ladder_rows=ROWS, policies=[POLICY, SLOW],
                      grid=GRID, store_size_key="s3", start="2027-01-01", end="2027-03-31",
                      as_of="2027-01-01", day_convention="anniversary")
    assert split["total"] != flat["total"]


def test_a_bracket_nothing_prices_is_named_rather_than_priced_at_the_bracket_below():
    """B3 has no declared rate in these rows, so its cohort contributes nothing AND is listed."""
    rows_b1_only = [r for r in ROWS if r["bracket"] == "B1"]
    got = MP.project(ACTS, retention_rows=SPLIT, ladder_rows=rows_b1_only,
                     policies=[POLICY, SLOW], grid=GRID, store_size_key="s3",
                     start="2027-01-01", end="2027-03-31", as_of="2027-01-01",
                     day_convention="anniversary")
    assert ["B3", "2026Q3"] in got["unpriced_brackets"]
    assert {r["bracket"] for r in got["rows"]} == {"B1"}
