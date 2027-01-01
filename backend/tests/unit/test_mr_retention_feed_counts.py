"""THE FEED STATES SHARES; THE RULE COUNTS LINES (index §COMMCALC-146).

THE DEFECT THIS EXISTS TO PREVENT, because it already happened by hand in this project's analysis.
The carrier's retention file gives a PERCENTAGE per activation month, rounded to four decimals, and
the manual's rule is a COUNT of customer accounts. 48 activations x 0.7083 = 33.9984, where the true
count is 34. One working sheet used `round` and another used `int`, and the `int` one reported a
store as "cannot be reached in time" against a gap of four lines it actually held.

So the conversion is ONE function that every caller dereferences, and the harness fails the build if
a second rounding appears. The ratio and the funnel depth must come from the same integers or they
will disagree, and disagreeing about a count is how a reachable store reads as unreachable.

A SHARE IS NOT A COUNT AND NEITHER IS A COUNT A SHARE. The feed's own `total_activations` is a count
already and is never multiplied; only the nMR columns are shares.
"""
import pytest

from app.modules.commcalc import mr_retention_feed as feed


# One tenant's file, in the shape the carrier sends: a row per account per activation month, with
# shares out of that month's activations. These numbers are this fixture's own.
RAW = [
    {"org_id": "o1", "account_id": "A", "activation_year": 2026, "activation_month": 2,
     "total_activations": 48, "mr_shares": {"3": 0.7083, "4": 0.6250, "7": 0.5000}},
    {"org_id": "o1", "account_id": "A", "activation_year": 2026, "activation_month": 3,
     "total_activations": 100, "mr_shares": {"3": 0.8000, "4": 0.7000, "7": 0.6000}},
]


def test_a_share_becomes_a_count_by_rounding_not_by_truncation():
    """48 x 0.7083 = 33.9984. Truncation answers 33 and is wrong by one whole customer."""
    assert feed.count_at(RAW[0], 3) == 34
    assert int(48 * 0.7083) == 33          # the wrong answer, stated so the test names it


def test_the_rounded_count_never_exceeds_the_months_activations():
    row = {"total_activations": 10, "mr_shares": {"2": 1.0}}
    assert feed.count_at(row, 2) == 10


def test_a_share_the_file_does_not_carry_is_absent_rather_than_zero():
    """A month whose seventh replenishment has not happened yet is NOT a month of zero retention."""
    assert feed.count_at(RAW[0], 12) is None


def test_the_activation_total_is_a_count_already_and_is_never_multiplied():
    assert feed.activations(RAW[0]) == 48


def test_the_rows_handed_to_the_resolver_carry_counts_not_shares():
    rows = feed.resolver_rows(RAW, replenishments=[3, 4, 7])
    first = next(r for r in rows if (r["year"], r["month"]) == (2026, 2))
    assert first["activations"] == 48
    assert first["reached"] == {3: 34, 4: 30, 7: 24}
    assert first["location"] == "A"


def test_one_conversion_feeds_the_ratio_and_the_funnel_alike():
    """The divergence that caused the defect: two readings of one month's count."""
    rows = feed.resolver_rows(RAW, replenishments=[3, 7])
    row = next(r for r in rows if (r["year"], r["month"]) == (2026, 2))
    assert row["reached"][7] == feed.count_at(RAW[0], 7)
    assert row["reached"][3] == feed.count_at(RAW[0], 3)


def test_a_replenishment_nobody_asked_for_is_not_invented():
    rows = feed.resolver_rows(RAW, replenishments=[7])
    assert set(rows[0]["reached"]) == {7}


def test_a_month_with_no_activations_is_carried_rather_than_dropped():
    """Dropping it would shorten the denominator and quietly raise the ratio."""
    rows = feed.resolver_rows(
        RAW + [{"org_id": "o1", "account_id": "A", "activation_year": 2026,
                "activation_month": 4, "total_activations": 0, "mr_shares": {}}],
        replenishments=[7])
    assert (2026, 4) in [(r["year"], r["month"]) for r in rows]
    assert next(r for r in rows if r["month"] == 4)["activations"] == 0


def test_rows_of_another_tenant_are_never_folded_in():
    """The loader is org-scoped, and this asserts the pure side cannot undo that."""
    mixed = RAW + [{"org_id": "o2", "account_id": "A", "activation_year": 2026,
                    "activation_month": 2, "total_activations": 999, "mr_shares": {"7": 1.0}}]
    rows = feed.resolver_rows(mixed, replenishments=[7], org_id="o1")
    assert sum(r["activations"] for r in rows) == 148


def test_asking_for_one_org_from_rows_that_carry_several_without_saying_which_is_refused():
    mixed = RAW + [{"org_id": "o2", "account_id": "A", "activation_year": 2026,
                    "activation_month": 2, "total_activations": 999, "mr_shares": {"7": 1.0}}]
    with pytest.raises(feed.MixedOrgs):
        feed.resolver_rows(mixed, replenishments=[7])


def test_a_share_outside_nought_to_one_is_refused_rather_than_rounded():
    """A file column read as 70.83 instead of 0.7083 would otherwise make a store 70x its size."""
    with pytest.raises(ValueError):
        feed.count_at({"total_activations": 48, "mr_shares": {"3": 70.83}}, 3)


# --------------------------------------------- the stored columns are read in ONE place

LANDED = {"org_id": "o1", "account_id": "A", "activation_year": 2026, "activation_month": 2,
          "total_activations": 48, "mr_03": 0.7083, "mr_04": 0.6250, "mr_07": 0.5000,
          "mr_12": None, "port_in_share": 0.4}


def test_the_stored_columns_become_shares_through_one_reader():
    """The table keeps a column per depth; nothing else may spell those column names."""
    assert feed.shares_from_row(LANDED) == {3: 0.7083, 4: 0.6250, 7: 0.5000}


def test_a_null_column_is_absent_rather_than_zero():
    """A month that has not reached its twelfth replenishment has not churned at it."""
    assert 12 not in feed.shares_from_row(LANDED)


def test_a_landed_row_measures_the_same_as_the_feed_shape():
    """One conversion, whichever shape the row arrived in."""
    a = feed.resolver_rows([dict(LANDED)], replenishments=[3, 7])
    b = feed.resolver_rows([{"org_id": "o1", "account_id": "A", "activation_year": 2026,
                             "activation_month": 2, "total_activations": 48,
                             "mr_shares": {3: 0.7083, 7: 0.5000}}], replenishments=[3, 7])
    assert a[0]["reached"] == b[0]["reached"] == {3: 34, 7: 24}


def test_the_column_name_for_a_depth_is_derived_not_listed_twice():
    assert feed.share_column(7) == "mr_07"
    assert feed.share_column(12) == "mr_12"
