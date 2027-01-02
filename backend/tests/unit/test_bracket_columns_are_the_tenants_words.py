"""Unit: the metric columns an editor offers are the TENANT's own, with nothing behind them.

DB-free. These are the owner's 2026-10-30 class at the narrowest grain it has: a vocabulary a tenant
declares is a required argument, never a default with another tenant's words behind it.
"""
import pytest

from app.modules.commcalc import mr_bracket as mrb


def _p(key, order=0):
    return {"metric_key": key, "sort_order": order}


def test_nothing_declared_means_no_columns():
    """Zero columns is the honest answer. An invented one would let a floor be written against a
    metric the measurement never reads, which looks declared and does nothing."""
    assert mrb.bracket_columns(policies=[], grid=[]) == ()


def test_none_is_not_a_reason_to_guess():
    assert mrb.bracket_columns(policies=None, grid=None) == ()


def test_the_policies_lead_in_their_declared_order():
    """The same order the resolver tries the windows in, so the editor and the measurement show one
    sequence rather than two that can disagree."""
    assert mrb.bracket_columns(policies=[_p("B", 2), _p("A", 1)], grid=[]) == ("A", "B")


def test_an_absent_order_sorts_by_name_rather_than_by_dictionary_accident():
    assert mrb.bracket_columns(policies=[{"metric_key": "B"}, {"metric_key": "A"}],
                               grid=[]) == ("A", "B")


def test_a_metric_only_the_grid_carries_is_appended_not_dropped():
    """A floor already declared for a metric the rule no longer names is still a row an admin has to
    be able to see and correct."""
    assert mrb.bracket_columns(policies=[_p("A", 1)],
                               grid=[{"min_rate": {"Z": 0.5}}]) == ("A", "Z")


def test_a_metric_in_both_is_named_once():
    assert mrb.bracket_columns(policies=[_p("A", 1)],
                               grid=[{"min_rate": {"A": 0.5}}]) == ("A",)


def test_two_policies_of_one_metric_name_it_once():
    assert mrb.bracket_columns(policies=[_p("A", 1), _p("A", 2)], grid=[]) == ("A",)


def test_a_policy_with_no_metric_contributes_nothing():
    assert mrb.bracket_columns(policies=[{"sort_order": 1}, _p("A", 2)], grid=[]) == ("A",)


def test_a_grid_row_with_no_floors_contributes_nothing():
    assert mrb.bracket_columns(policies=[_p("A")], grid=[{"min_rate": None}, {}]) == ("A",)


def test_grid_only_metrics_are_sorted_so_the_answer_does_not_depend_on_row_order():
    one = mrb.bracket_columns(policies=[], grid=[{"min_rate": {"Z": 1, "Y": 1}}])
    two = mrb.bracket_columns(policies=[], grid=[{"min_rate": {"Y": 1, "Z": 1}}])
    assert one == two == ("Y", "Z")


def test_one_tenants_vocabulary_never_reaches_anothers_answer():
    """The leak this guards is the whole reason the arguments are required: a reader that asked for
    one org's columns must not be handed the other's."""
    a = mrb.bracket_columns(policies=[_p("ALPHA")], grid=[])
    b = mrb.bracket_columns(policies=[_p("BETA")], grid=[])
    assert a == ("ALPHA",) and b == ("BETA",)
    assert not set(a) & set(b)


def test_both_declarations_must_be_named():
    """Positionally is not allowed: a caller that has not asked the org which metrics it declared
    must not be able to answer by accident."""
    with pytest.raises(TypeError):
        mrb.bracket_columns([], [])                                   # type: ignore[misc]


def test_the_answer_is_a_tuple_so_a_caller_cannot_append_to_the_vocabulary():
    assert isinstance(mrb.bracket_columns(policies=[_p("A")], grid=[]), tuple)
