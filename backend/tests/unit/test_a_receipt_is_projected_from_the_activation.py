"""§PAYABLES-04 — the expected-commission projection, written BEFORE the module (TDD).

OWNER ASK 2026-12-19, verbatim: *"i need to know the date of expected commision when we will get paid
based on the activation date and also with a date range report what amount im getting paid on a
certain days for teh date range selected"*.

The three things these tests exist to pin, each of which was a plausible way to get this wrong:

  1. NOTHING DECLARED MEANS NOTHING PROJECTED, and the caller is TOLD. A trailing-residual rate is
     the tenant's own contract, not a house policy, so there is no default behind it. A projection
     that invented a rate would print a confident cash figure nobody agreed to.
  2. THE RUNG CONVENTION IS DEREFERENCED, never re-derived. `commission_legs.period_of_leg` is its
     one home and these tests prove the two directions are mutual inverses.
  3. A RUNG ALREADY PAST IS NOT PROJECTED AGAIN. Money that has already fallen due is MEASURED
     elsewhere (the declared receipt feed); projecting it too would double-count the same dollar on
     the same calendar.
"""
import datetime
import unittest

import pytest

from app.modules.commcalc import commission_legs as cl
from app.modules.payables import projected_receipts as ecs
from app.modules.payables import projected_receipts as pr

pytestmark = pytest.mark.unit


LADDER = {"first_rung": 2, "last_rung": 6, "rate_type": "pct_mrc", "value": 0.75,
          "day_convention": ecs.DAY_ANNIVERSARY, "fixed_day": None}


class TheRungConventionHasOneHome(unittest.TestCase):
    def test_the_two_directions_are_mutual_inverses(self):
        for act in ("2026-01-31", "2026-06-05", "2026-11-14", "2026-12-19"):
            for n in range(1, 13):
                period = cl.period_of_leg(act, n)
                self.assertEqual(cl.leg_month_from_dates(period, act), n,
                                 f"rung {n} of {act} did not round-trip")

    def test_rung_one_is_the_activation_month_itself(self):
        self.assertEqual(cl.period_of_leg("2026-11-14", 1), "2026-11")

    def test_the_projection_does_not_derive_its_own_month(self):
        """The date the module returns must agree with the one home, month for month."""
        for n in range(2, 7):
            iso = ecs.rung_date("2026-11-14", n, convention=ecs.DAY_ANNIVERSARY)
            self.assertEqual(iso[:7], cl.period_of_leg("2026-11-14", n))


class TheDayWithinTheMonthIsADeclaredConvention(unittest.TestCase):
    def test_anniversary_keeps_the_activation_day(self):
        self.assertEqual(ecs.rung_date("2026-11-14", 2, convention=ecs.DAY_ANNIVERSARY), "2026-12-14")

    def test_an_anniversary_past_the_end_of_a_short_month_clamps_to_its_last_day(self):
        # 31 January has no 31st in February. Clamping is the only answer that stays inside the month
        # the rung convention named; rolling into March would move the money a whole rung.
        self.assertEqual(ecs.rung_date("2026-01-31", 2, convention=ecs.DAY_ANNIVERSARY), "2026-02-28")
        self.assertEqual(ecs.rung_date("2026-03-31", 2, convention=ecs.DAY_ANNIVERSARY), "2026-04-30")

    def test_month_end_puts_every_rung_on_the_last_day(self):
        self.assertEqual(ecs.rung_date("2026-11-14", 2, convention=ecs.DAY_MONTH_END), "2026-12-31")
        self.assertEqual(ecs.rung_date("2026-11-14", 3, convention=ecs.DAY_MONTH_END), "2027-01-31")

    def test_a_fixed_day_is_honoured_and_clamped(self):
        self.assertEqual(ecs.rung_date("2026-11-14", 2, convention=ecs.DAY_FIXED, fixed_day=15),
                         "2026-12-15")
        self.assertEqual(ecs.rung_date("2026-01-14", 2, convention=ecs.DAY_FIXED, fixed_day=31),
                         "2026-02-28")

    def test_a_fixed_convention_with_no_day_refuses(self):
        self.assertIsNone(ecs.rung_date("2026-11-14", 2, convention=ecs.DAY_FIXED))

    def test_an_unknown_convention_refuses_rather_than_guessing(self):
        self.assertIsNone(ecs.rung_date("2026-11-14", 2, convention="whenever"))

    def test_an_unusable_activation_date_refuses(self):
        for bad in (None, "", "not a date", "nan"):
            self.assertIsNone(ecs.rung_date(bad, 2, convention=ecs.DAY_ANNIVERSARY))


class TheAmountComesFromTheDeclaredRate(unittest.TestCase):
    def test_a_percent_rate_is_applied_to_the_list_mrc(self):
        self.assertEqual(ecs.rung_amount(40.0, rate_type="pct_mrc", value=0.75), 30.0)
        self.assertEqual(ecs.rung_amount(55.0, rate_type="pct_mrc", value=0.75), 41.25)

    def test_a_flat_rate_ignores_the_mrc_entirely(self):
        self.assertEqual(ecs.rung_amount(40.0, rate_type="flat", value=25.0), 25.0)
        self.assertEqual(ecs.rung_amount(None, rate_type="flat", value=25.0), 25.0)

    def test_a_percent_rate_with_no_mrc_refuses_rather_than_reading_zero(self):
        # A line whose plan price we do not hold cannot be priced. 0.00 would read as "this line
        # earns nothing", which is a different and false claim.
        self.assertIsNone(ecs.rung_amount(None, rate_type="pct_mrc", value=0.75))
        self.assertIsNone(ecs.rung_amount(0, rate_type="pct_mrc", value=0.75))

    def test_an_undeclared_rate_type_refuses(self):
        self.assertIsNone(ecs.rung_amount(40.0, rate_type="vibes", value=0.75))
        self.assertIsNone(ecs.rung_amount(40.0, rate_type=None, value=0.75))


class NothingDeclaredMeansNothingProjected(unittest.TestCase):
    ACTS = [{"date": "2026-11-14", "mrc": 40.0, "count": 1}]

    def test_no_ladder_at_all_is_refused_in_words(self):
        got = ecs.project(self.ACTS, ladder=None, start="2026-12-01", end="2027-05-31")
        self.assertFalse(got["declared"])
        self.assertEqual(got["rows"], [])
        self.assertIsNone(got["total"])          # never 0.00
        self.assertTrue(got["note"])

    def test_a_ladder_missing_its_rate_is_refused(self):
        for missing in ("rate_type", "value", "first_rung", "last_rung", "day_convention"):
            lad = dict(LADDER)
            lad[missing] = None
            got = ecs.project(self.ACTS, ladder=lad, start="2026-12-01", end="2027-05-31")
            self.assertFalse(got["declared"], f"{missing}=None still produced a projection")

    def test_a_declared_ladder_answers(self):
        got = ecs.project(self.ACTS, ladder=LADDER, start="2026-12-01", end="2027-05-31")
        self.assertTrue(got["declared"])
        self.assertIsNotNone(got["total"])


class TheProjectionPlacesEveryRungOnItsOwnDay(unittest.TestCase):
    ACTS = [{"date": "2026-11-14", "mrc": 40.0, "count": 1}]

    def setUp(self):
        self.got = ecs.project(self.ACTS, ladder=LADDER, start="2026-01-01", end="2027-12-31")

    def test_one_row_per_rung_in_the_declared_span(self):
        self.assertEqual(len(self.got["rows"]), 5)                 # rungs 2..6
        self.assertEqual([r["rung"] for r in self.got["rows"]], [2, 3, 4, 5, 6])

    def test_each_row_carries_the_date_its_rung_falls_due(self):
        self.assertEqual([r["date"] for r in self.got["rows"]],
                         ["2026-12-14", "2027-01-14", "2027-02-14", "2027-03-14", "2027-04-14"])

    def test_the_total_is_the_sum_of_the_rows_and_not_a_second_arithmetic(self):
        self.assertEqual(self.got["total"], round(sum(r["amount"] for r in self.got["rows"]), 2))
        self.assertEqual(self.got["total"], 150.0)                  # 5 x 30.00

    def test_a_count_multiplies_the_rung_amount(self):
        got = ecs.project([{"date": "2026-11-14", "mrc": 40.0, "count": 3}],
                          ladder=LADDER, start="2026-01-01", end="2027-12-31")
        self.assertEqual(got["total"], 450.0)


class ARungAlreadyPastIsNotProjectedAgain(unittest.TestCase):
    """The declared receipt feed already MEASURES money that has landed. Projecting a rung whose date
    has passed would put the same dollar on the calendar twice."""
    ACTS = [{"date": "2026-06-14", "mrc": 40.0, "count": 1}]

    def test_rungs_on_or_before_the_as_of_date_are_held_back_and_counted(self):
        got = ecs.project(self.ACTS, ladder=LADDER, start="2026-01-01", end="2027-12-31",
                          as_of="2026-09-30")
        # rungs 2 (Jul), 3 (Aug), 4 (Sep) have fallen due; 5 (Oct) and 6 (Nov) have not.
        self.assertEqual([r["rung"] for r in got["rows"]], [5, 6])
        self.assertEqual(got["already_due_rows"], 3)
        self.assertEqual(got["already_due_amount"], 90.0)
        self.assertEqual(got["total"], 60.0)

    def test_without_an_as_of_nothing_is_held_back(self):
        got = ecs.project(self.ACTS, ladder=LADDER, start="2026-01-01", end="2027-12-31")
        self.assertEqual(got["already_due_rows"], 0)
        self.assertEqual(len(got["rows"]), 5)


class MoneyOutsideTheWindowIsReportedNeverDropped(unittest.TestCase):
    ACTS = [{"date": "2026-11-14", "mrc": 40.0, "count": 1}]

    def test_a_rung_beyond_the_window_is_counted_apart(self):
        got = ecs.project(self.ACTS, ladder=LADDER, start="2026-12-01", end="2027-01-31")
        self.assertEqual([r["rung"] for r in got["rows"]], [2, 3])
        self.assertEqual(got["out_of_span_rows"], 3)
        self.assertEqual(got["out_of_span_amount"], 90.0)

    def test_the_window_total_is_the_rows_in_it(self):
        got = ecs.project(self.ACTS, ladder=LADDER, start="2026-12-01", end="2027-01-31")
        self.assertEqual(got["total"], 60.0)

    def test_an_activation_that_cannot_be_dated_is_counted_apart(self):
        got = ecs.project([{"date": "nope", "mrc": 40.0, "count": 1}],
                          ladder=LADDER, start="2026-01-01", end="2027-12-31")
        self.assertEqual(got["rows"], [])
        self.assertEqual(got["undated_rows"], 1)

    def test_an_activation_that_cannot_be_priced_is_counted_apart_not_zeroed(self):
        got = ecs.project([{"date": "2026-11-14", "mrc": None, "count": 1}],
                          ladder=LADDER, start="2026-01-01", end="2027-12-31")
        self.assertEqual(got["rows"], [])
        self.assertEqual(got["unpriced_rows"], 1)
        self.assertEqual(got["total"], 0.0)       # measured nothing in the window, not unknown


class TheModuleIsPure(unittest.TestCase):
    def test_it_reads_no_clock_of_its_own(self):
        """`as_of` is an argument. A module that asked `date.today()` would answer differently on two
        days with the same inputs, and no test could pin it."""
        import inspect
        src = inspect.getsource(ecs)
        for forbidden in ("date.today(", "datetime.now(", "utcnow("):
            self.assertNotIn(forbidden, src, f"{forbidden} is a clock of its own")

    def test_it_names_no_carrier_tenant_or_product(self):
        import inspect
        src = inspect.getsource(ecs).lower()
        for word in ("total wireless", "vidapay", "boost", "luxelink", "verizon"):
            self.assertNotIn(word, src, f"RULE TWO: {word!r} is a name, not a declaration")


class TheDayConventionsAreNamedOnce(unittest.TestCase):
    def test_every_convention_is_in_the_tuple_and_the_tuple_has_no_strangers(self):
        self.assertEqual(set(ecs.DAY_CONVENTIONS),
                         {ecs.DAY_ANNIVERSARY, ecs.DAY_MONTH_END, ecs.DAY_FIXED})
        for c in ecs.DAY_CONVENTIONS:
            self.assertIsNotNone(ecs.rung_date("2026-11-14", 2, convention=c, fixed_day=15),
                                 f"{c} is listed but cannot date a rung")

    def test_the_spread_caveat_is_stated_for_a_reader(self):
        """Measured live: a rung's money actually arrives spread across all 31 days of its month, so
        the day this module prints is a CONVENTION and the surface has to say so."""
        self.assertTrue(ecs.SPREAD_NOTE)
        self.assertIn("month", ecs.SPREAD_NOTE.lower())


class TheMrcBasisIsConvertedInOnePlace(unittest.TestCase):
    """A rate is declared against the LIST price. A feed may state a NET one. Applying a list rate to
    a net figure is wrong by exactly the carrier's own cut, in silence."""

    def test_a_list_basis_is_handed_through_untouched(self):
        from app.modules.commcalc import data_lineage_registry as reg
        self.assertEqual(pr.list_mrc(40.0, basis=reg.MRC_BASIS_LIST), 40.0)

    def test_a_list_basis_ignores_a_gross_up_nobody_needs(self):
        from app.modules.commcalc import data_lineage_registry as reg
        self.assertEqual(pr.list_mrc(40.0, basis=reg.MRC_BASIS_LIST, gross_up=0.915), 40.0)

    def test_a_net_basis_is_grossed_up_by_the_declared_share(self):
        from app.modules.commcalc import data_lineage_registry as reg
        self.assertEqual(pr.list_mrc(36.60, basis=reg.MRC_BASIS_NET, gross_up=0.915), 40.0)

    def test_a_net_basis_with_nothing_declared_refuses(self):
        from app.modules.commcalc import data_lineage_registry as reg
        self.assertIsNone(pr.list_mrc(36.60, basis=reg.MRC_BASIS_NET))
        for bad in (0, -0.5, 1.5, "x"):
            self.assertIsNone(pr.list_mrc(36.60, basis=reg.MRC_BASIS_NET, gross_up=bad))

    def test_an_undeclared_basis_refuses(self):
        self.assertIsNone(pr.list_mrc(40.0, basis=None))
        self.assertIsNone(pr.list_mrc(40.0, basis="gross"))

    def test_the_feed_that_states_a_price_is_declared_in_the_registry_not_here(self):
        from app.modules.commcalc import data_lineage_registry as reg
        self.assertEqual(reg.mrc_column(reg.MA_COMMISSION), ("mrc_net_discount", reg.MRC_BASIS_NET))
        self.assertFalse(reg.declares_mrc_column(reg.MA_DAILY_TX))
        self.assertTrue(reg.MRC_NET_BASIS_NOTE)
