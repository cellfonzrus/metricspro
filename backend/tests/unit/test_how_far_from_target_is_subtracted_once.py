"""Unit (§COMMCALC-126): "how far from target" is subtracted once, by the home that owns the
subtraction — and the box gate is a bound predicate, not a second field extractor.

Two pure modules are under test here and neither is allowed to own an answer:

  · `summary_targets` carries a store's `need` straight from the targets report that publishes it and
    asks `targets_engine.rate_to_close` for a person's. If it ever subtracts for itself, the report
    and the Daily Targets page can differ about the same goal in front of the same reader.
  · `device_vocabulary.box_line_test` binds a company's declaration into a per-line predicate, so the
    shared sales cell pass can ask the one gate for every row of a feed without re-reading it — and
    cannot be tempted back into the `department in <values>` test that read a whole company as zero.
"""
import pytest

from app.modules.commcalc import device_vocabulary as dv
from app.modules.commcalc import summary_targets as st
from app.modules.commcalc import targets_engine as te

UNITS = {"activations": "count", "accessories": "dollars"}


def _person(targets, achieved, **kw):
    base = {"targets": targets, "achieved": achieved, "basis": "measured", "reason": None,
            "stores": [], "scheduled_hours": 40.0}
    base.update(kw)
    return base


# ══ the subtraction has one home ════════════════════════════════════════════════════════════════
def test_a_persons_gap_is_rate_to_close_and_nothing_else():
    out = st.person_needs({"P": _person({"activations": 30.0}, {"activations": 12.0})}, units=UNITS)
    assert out["P"]["activations"]["need"] == te.rate_to_close(30.0, 12.0, 0)["need"] == 18.0


def test_over_achievement_needs_nothing_and_never_a_negative():
    out = st.person_needs({"P": _person({"activations": 10.0}, {"activations": 25.0})}, units=UNITS)
    assert out["P"]["activations"]["need"] == 0.0


def test_a_store_s_gap_is_carried_from_the_report_that_publishes_it():
    """Not recomputed: a second subtraction would be a second answer the first time one of them
    learned to treat a zero goal differently."""
    summary = {"stores": [{"address": "A", "categories": {
        "activations": {"monthly": 50.0, "achieved_mtd": 20.0, "need": 30.0}}}]}
    assert st.store_needs(summary)["A"]["activations"] == {"goal": 50.0, "achieved": 20.0,
                                                           "need": 30.0}


# ══ absent is not zero ══════════════════════════════════════════════════════════════════════════
def test_no_goal_means_no_gap_rather_than_a_gap_of_zero():
    out = st.person_needs({"P": _person({}, {"activations": 4.0},
                                        basis="not_measured_no_person_hours",
                                        reason="no published shifts")}, units=UNITS)
    assert out["P"]["activations"]["goal"] is None
    assert out["P"]["activations"]["need"] is None
    assert out["P"]["reason"], "the blank says why"


def test_a_stored_zero_is_the_absence_of_a_target_not_a_target_of_zero():
    summary = {"stores": [{"address": "A", "categories": {
        "activations": {"monthly": 0.0, "achieved_mtd": 7.0, "need": 0.0}}}]}
    cell = st.store_needs(summary)["A"]["activations"]
    assert cell["goal"] is None and cell["need"] is None


def test_an_unmeasured_achievement_cannot_be_subtracted_from():
    out = st.person_needs({"P": _person({"activations": 30.0}, {})}, units=UNITS)
    assert out["P"]["activations"]["goal"] == 30.0
    assert out["P"]["activations"]["achieved"] is None
    assert out["P"]["activations"]["need"] is None


# ══ the company's vocabulary is asked, never assumed ════════════════════════════════════════════
def test_units_is_required_and_has_no_house_default():
    with pytest.raises(TypeError):
        st.person_needs({"P": _person({}, {})})


def test_an_undeclared_category_is_refused_by_name():
    with pytest.raises(ValueError) as e:
        st.person_needs({"P": _person({"tablets": 5.0}, {})}, units={"activations": "count"})
    assert "tablets" in str(e.value)


def test_a_declared_category_with_no_goal_still_appears():
    """A company that declared a goal type nobody has a target for yet must see the column, empty —
    not have it silently left out, which looks identical to the category not existing."""
    out = st.person_needs({"P": _person({"activations": 1.0}, {"activations": 1.0})},
                          units={**UNITS, "tablets": "count"})
    assert out["P"]["tablets"] == {"goal": None, "achieved": None, "need": None}


# ══ the spelling bridge binds, it does not copy ═════════════════════════════════════════════════
def test_an_alias_reaches_the_same_cell_and_never_replaces_a_measured_one():
    cells = {"ROSTER": {"activations": {"goal": 5.0, "achieved": 1.0, "need": 4.0}},
             "FEED": {"activations": {"goal": 9.0, "achieved": 9.0, "need": 0.0}}}
    out = st.bind_spellings(cells, {"OTHER": "ROSTER", "FEED": "ROSTER", "UNKNOWN": "MISSING"})
    assert out["OTHER"] is out["ROSTER"], "an alias is bound to the cell, never a copy of it"
    assert out["FEED"]["activations"]["goal"] == 9.0, "a measured cell is never overwritten"
    assert "UNKNOWN" not in out, "an alias of a store nobody measured invents no row"


# ══ the box gate, bound once ════════════════════════════════════════════════════════════════════
def test_the_bound_gate_agrees_with_the_primitive_on_every_field_and_operator():
    row = {"department": "IPHONE - XP", "category": ">> Cellular Equipment >> Apple",
           "product_desc": "APPLE IPHONE 16", "sku": "IP16"}
    for field in dv.GATE_FIELDS:
        for op in dv.GATE_OPS:
            for values in (["IPHONE - XP"], ["Cellular Equipment"], [], ["nothing like it"]):
                assert dv.box_line_test(values, field=field, op=op)(row) is \
                    dv.is_box_line(row, values, field=field, op=op), (field, op, values)


def test_the_bound_gate_cannot_be_built_without_being_told_the_field():
    with pytest.raises(TypeError):
        dv.box_line_test(["IPHONE - XP"])


def test_nothing_declared_identifies_nothing():
    assert dv.box_line_test([], field="department", op="equals")({"department": "IPHONE - XP"}) is False


def test_an_undeclarable_gate_falls_back_exactly_as_the_declaration_reader_does():
    """Same fallback as `declared_box_gate`, so one declaration cannot behave two ways depending on
    which entry point read it. The REFUSAL is reported by that reader; the predicate still works."""
    assert dv.box_line_test(["IPHONE - XP"], field="made_up", op="regex")(
        {"department": "IPHONE - XP"}) is True
