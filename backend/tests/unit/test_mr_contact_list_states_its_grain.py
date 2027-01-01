"""Screen 5 — the contact list never pretends to a finer grain than its evidence (§COMMCALC-145.5).

WHAT THESE HOLD. That a company whose feed cannot name a phone line gets COUNTS and a sentence rather
than names; that whether it can is the declaration's answer and not this module's; that the counts are
the planner's own breakdown and not a second funnel; and that "nobody to contact" is never the same
answer as "we could not work it out".
"""
import math

import pytest

from app.modules.commcalc import mr_bracket as mb
from app.modules.commcalc import mr_contact_list as cl
from app.modules.commcalc import residual_gap as rg

POLICY = {"metric_key": "deep", "replenishments_required": 7, "lookback_months": 8,
          "window_months": 3, "min_activations": 15, "apply_offset_days": 14, "sort_order": 1}
GRID = [{"store_size_key": "s", "bracket": "Top", "min_rate": {"deep": 0.57}},
        {"store_size_key": "s", "bracket": "Middle", "min_rate": {"deep": 0.44}},
        {"store_size_key": "s", "bracket": "Bottom", "min_rate": {"deep": 0.0}}]
ROWS = [{"year": 2026, "month": m, "location": "A", "activations": 100, "ratio_excluded": 0,
         "reached": {7: 20, 6: 50, 5: 80, 4: 100}} for m in (2, 3, 4)]


def _list(**kw):
    args = dict(policies=[POLICY], grid=GRID, year=2026, quarter=4, store_size_key="s",
                target_bracket="Top", months_left=6, shape=rg.ORDER_LINKED)
    args.update(kw)
    rows = args.pop("retention_rows", ROWS)
    return cl.contact_list(rows, **args)


# ── the grain ────────────────────────────────────────────────────────────────────────────────────

def test_a_feed_that_can_name_a_line_gets_the_finer_grain():
    assert cl.grain(rg.PER_NUMBER) == cl.PER_LINE


def test_a_feed_that_cannot_gets_counts_and_says_so():
    assert cl.grain(rg.ORDER_LINKED) == cl.PER_DEPTH
    assert cl.why_no_names(rg.ORDER_LINKED)


def test_a_shape_this_version_has_never_heard_of_buys_no_grain_it_cannot_prove():
    """The §66 allowlist posture: an unknown shape must never be read as able to name a line."""
    assert cl.grain("a shape from a later version") == cl.PER_DEPTH


def test_no_feed_at_all_is_its_own_sentence_and_not_the_other_one():
    assert cl.why_no_names(rg.NO_FEED) != cl.why_no_names(rg.ORDER_LINKED)
    assert cl.why_no_names(rg.NO_FEED)


def test_a_feed_that_can_name_a_line_prints_nothing_rather_than_an_excuse():
    assert cl.why_no_names(rg.PER_NUMBER) == ""


def test_the_grain_is_the_declarations_answer_and_not_this_modules():
    """If `shape_answers` changed its mind, the grain must change with it — no second ladder."""
    for shape in (rg.PER_NUMBER, rg.ORDER_LINKED, rg.NO_FEED):
        assert (cl.grain(shape) == cl.PER_LINE) is rg.shape_answers(shape)


# ── the rows ─────────────────────────────────────────────────────────────────────────────────────

def test_every_row_carries_the_evidence_for_its_count():
    got = _list()
    assert got["rows"] and all(r["evidence"] for r in got["rows"] if r["lines"])


def test_the_payments_on_a_row_are_its_lines_times_its_depth():
    for r in _list()["rows"]:
        if r["depth"]:
            assert r["payments"] == r["lines"] * r["depth"]


def test_the_totals_are_the_planners_own_answer_and_not_a_second_funnel():
    from app.modules.commcalc import mr_bracket_plan as plan
    p = plan.plan(ROWS, policy=POLICY, grid=GRID, year=2026, quarter=4, store_size_key="s",
                  target_bracket="Top", months_left=6)
    got = _list()
    assert got["payments"] == p.payments_needed
    assert got["lines"] == p.lines_short


def test_the_deepest_lines_come_first_because_they_are_the_cheapest_to_finish():
    depths = [r["depth"] for r in _list()["rows"] if r["depth"]]
    assert depths == sorted(depths)


def test_a_location_already_in_the_band_is_told_so_rather_than_left_out():
    got = _list(retention_rows=[dict(r, reached={7: 90, 6: 95, 5: 100}) for r in ROWS])
    assert len(got["rows"]) == 1
    assert got["rows"][0]["payments"] == 0
    assert got["rows"][0]["why"] == cl.NOTHING_NEEDED


def test_a_location_the_months_have_run_out_on_says_that_instead_of_showing_nobody():
    got = _list(retention_rows=[dict(r, reached={7: 1}) for r in ROWS], months_left=1)
    assert got["rows"][0]["payments"] == 0
    assert got["rows"][0]["why"] and got["rows"][0]["why"] != cl.NOTHING_NEEDED


def test_one_locations_lines_are_never_offered_to_close_anothers_gap():
    mixed = ROWS + [dict(r, location="B", reached={7: 10, 6: 20, 5: 30}) for r in ROWS]
    got = _list(retention_rows=mixed)
    assert {r["location"] for r in got["rows"]} == {"A", "B"}
    only_a = [r for r in got["rows"] if r["location"] == "A"]
    assert sum(r["payments"] for r in only_a) == _list()["payments"]


def test_a_label_the_tenant_gave_its_location_is_what_the_caller_sees():
    got = _list(labels={"A": "The one on the corner"})
    assert {r["location"] for r in got["rows"]} == {"The one on the corner"}


# ── the absences ─────────────────────────────────────────────────────────────────────────────────

def test_a_band_nobody_declared_refuses_in_words_instead_of_listing_nobody():
    got = _list(target_bracket="a band nobody declared")
    assert got["rows"] == [] and got["notice"]
    assert got["payments"] is None, "a count of zero here would read as 'nobody to contact'"


def test_a_file_nobody_loaded_is_not_a_list_of_nobody():
    got = _list(retention_rows=[])
    assert got["rows"] == []
    assert got["payments"] in (None, 0)


def test_the_refusal_still_says_why_there_are_no_names():
    """Both absences can be true at once, and the reader needs both sentences."""
    got = _list(target_bracket="a band nobody declared")
    assert got["why_no_names"]


# ── house rules ──────────────────────────────────────────────────────────────────────────────────

def test_the_module_names_no_carrier_tenant_or_band():
    import inspect
    import pathlib
    src = pathlib.Path(inspect.getsourcefile(cl)).read_text().lower()
    for word in ("total wireless", "boost", "verizon", "luxelink", "novawave", "7mr", "4mr"):
        assert word not in src, word


def test_the_module_holds_no_number_of_its_own():
    import ast
    import inspect
    import pathlib
    tree = ast.parse(pathlib.Path(inspect.getsourcefile(cl)).read_text())
    lits = {n.value for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, (int, float))
            and not isinstance(n.value, bool)}
    assert lits <= {0, 1, 2}, lits
