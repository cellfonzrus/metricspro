"""Unit: which Ready App (Carrier App %) denominator basis is IN FORCE for a period.

THE MEASURED DEFECT (production, read-only 2026-11-29, house org `…0001`).

`commcalc.payout_config` is keyed (org_id, period), and `kpi_boostapp_basis` — the owner's
2026-09-27 ruling about which denominator the Carrier App % uses — was stored on ONE row:

    March…August 2026   kpi_boostapp_basis = NULL
    September 2026       kpi_boostapp_basis = 'exec_new_activations'   <- the ruling
    October 2026         kpi_boostapp_basis = NULL
    November 2026        no payout_config row at all

The engine read the basis off the ONE row for the period it was calculating, so the ruling applied
to September and evaporated in October. The basis it fell back to (`feed_prepaid`) divides by the
feed's own `ga_prepaid`, and THAT COLUMN STOPPED ARRIVING from Elevate Go in July 2026 —
`raw_dlar_rep.ga_prepaid` is 0 for July/August/September and NULL for October/November, while the
numerator `boost_ready_bounty` arrived every month (Sep 426, Oct 452, Nov 377). So:

    rep_commissions.kpi_values->>'boostapp', house org
      September 2026   40 of 44 reps scored, up to 90.3%     <- the ruling, in force
      October  2026     0 of 44 reps                          <- blank
      November 2026     0 of 42 reps                          <- blank

THE CLASS, not the instance. A POLICY declared for a period must not evaporate when the next period
starts. The declaration in force for a period is the LATEST declaration at or before it — which also
means no closed month before the first declaration is ever re-scored, the property the per-period
column was introduced for (mig 1029).
"""
import pytest

from app.modules.commcalc import kpi_failing as kf

EXEC = kf.BOOSTAPP_BASIS_EXEC
FEED = kf.BOOSTAPP_BASIS_FEED


def _row(period, basis=None):
    return {"period": period, "kpi_boostapp_basis": basis}


# ── the live shape, which is the regression ───────────────────────────────────────────────────────
LIVE = [_row("March 2026"), _row("April 2026"), _row("May 2026"), _row("June 2026"),
        _row("July 2026"), _row("August 2026"), _row("September 2026", EXEC),
        _row("October 2026")]


def test_the_month_that_declared_the_ruling_is_on_it():
    assert kf.basis_in_force(LIVE, "September 2026")["basis"] == EXEC


@pytest.mark.parametrize("period", ["October 2026", "November 2026", "December 2026",
                                    "January 2027"])
def test_the_ruling_stands_for_every_later_month_including_one_with_no_row(period):
    """THE DEFECT. October read NULL and November had no row at all; both must be on the ruling."""
    assert kf.basis_in_force(LIVE, period)["basis"] == EXEC


@pytest.mark.parametrize("period", ["March 2026", "July 2026", "August 2026"])
def test_no_month_before_the_declaration_is_re_scored(period):
    """The property the per-period column exists for: a closed month keeps what it was paid on."""
    assert kf.basis_in_force(LIVE, period)["basis"] == FEED


def test_the_period_that_declared_it_is_reported_so_a_surface_can_say_where_it_came_from():
    got = kf.basis_in_force(LIVE, "November 2026")
    assert got["declared_in"] == "September 2026"


def test_a_period_before_any_declaration_says_nothing_declared_it():
    assert kf.basis_in_force(LIVE, "March 2026")["declared_in"] is None


# ── a declaration is a VALUE, and a later one supersedes ─────────────────────────────────────────
def test_a_later_declaration_supersedes_an_earlier_one():
    rows = LIVE + [_row("November 2026", FEED)]
    assert kf.basis_in_force(rows, "November 2026")["basis"] == FEED
    assert kf.basis_in_force(rows, "December 2026")["basis"] == FEED
    assert kf.basis_in_force(rows, "October 2026")["basis"] == EXEC


def test_going_back_to_the_feed_basis_is_itself_a_declaration_and_carries_forward():
    rows = [_row("September 2026", EXEC), _row("October 2026", FEED)]
    assert kf.basis_in_force(rows, "February 2027")["basis"] == FEED
    assert kf.basis_in_force(rows, "February 2027")["declared_in"] == "October 2026"


def test_a_blank_column_is_not_a_declaration_of_the_feed_basis():
    """October's NULL is 'nobody said', not 'go back to the dead denominator'."""
    rows = [_row("September 2026", EXEC), _row("October 2026", None),
            _row("November 2026", ""), _row("December 2026", "   ")]
    for p in ("October 2026", "November 2026", "December 2026"):
        assert kf.basis_in_force(rows, p)["basis"] == EXEC


# ── garbage, and the order rows happen to arrive in ──────────────────────────────────────────────
def test_an_unrecognised_value_is_not_a_declaration_and_is_reported_rather_than_obeyed():
    rows = [_row("September 2026", EXEC), _row("October 2026", "exec_new_activation")]  # typo
    got = kf.basis_in_force(rows, "October 2026")
    assert got["basis"] == EXEC
    assert ("October 2026", "exec_new_activation") in got["ignored"]


def test_row_order_does_not_decide_the_answer():
    assert kf.basis_in_force(list(reversed(LIVE)), "November 2026")["basis"] == EXEC


def test_both_period_spellings_are_the_same_month():
    """payout_config holds 'September 2026' and '2026-09' alike (router._pvariants)."""
    rows = [{"period": "2026-09", "kpi_boostapp_basis": EXEC}]
    assert kf.basis_in_force(rows, "October 2026")["basis"] == EXEC
    assert kf.basis_in_force(rows, "2026-10")["basis"] == EXEC
    assert kf.basis_in_force(rows, "August 2026")["basis"] == FEED


def test_a_row_whose_period_cannot_be_read_can_never_be_the_latest_declaration():
    rows = [_row("September 2026", EXEC), _row("", FEED), _row("whenever", FEED)]
    assert kf.basis_in_force(rows, "November 2026")["basis"] == EXEC


def test_the_case_a_period_is_typed_in_does_not_matter():
    rows = [{"period": "september 2026", "kpi_boostapp_basis": EXEC.upper()}]
    assert kf.basis_in_force(rows, "OCTOBER 2026")["basis"] == EXEC


# ── missing beats wrong: nothing declared is the pre-ruling default, never a crash ───────────────
@pytest.mark.parametrize("rows", [None, [], (), [{}], [{"period": "October 2026"}]])
def test_nothing_declared_is_the_pre_ruling_default(rows):
    assert kf.basis_in_force(rows, "October 2026")["basis"] == FEED


@pytest.mark.parametrize("period", [None, "", "   ", "not a month", 7])
def test_an_unreadable_period_asked_about_gets_the_pre_ruling_default_and_never_raises(period):
    assert kf.basis_in_force(LIVE, period)["basis"] == FEED


def test_it_is_pure_and_never_mutates_the_rows_it_is_given():
    rows = [dict(r) for r in LIVE]
    before = [dict(r) for r in rows]
    kf.basis_in_force(rows, "November 2026")
    assert rows == before


def test_every_basis_it_can_return_is_one_the_engine_knows():
    for p in ("March 2026", "September 2026", "November 2026", "June 2027"):
        assert kf.basis_in_force(LIVE, p)["basis"] in kf.BOOSTAPP_BASES


# ── one home: the old single-value resolver still answers for its own callers ────────────────────
def test_the_single_value_resolver_is_the_same_decision_about_one_value():
    """`resolve_boostapp_basis` stays the vocabulary check; `basis_in_force` is the one home for
    WHICH period's declaration applies. The two must agree about a value."""
    rows = [_row("October 2026", EXEC)]
    assert (kf.basis_in_force(rows, "October 2026")["basis"]
            == kf.resolve_boostapp_basis(EXEC) == EXEC)
    assert kf.resolve_boostapp_basis("nonsense") == FEED
