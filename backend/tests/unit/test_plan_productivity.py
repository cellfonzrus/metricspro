"""A COMMISSION BAND MAY BE CHOSEN BY A RATIO — and a rep nobody measured is never scored (mig 1142).

THE ASK these lock (Sanjot, slide 12 of the LuxeLink Zoom deck, 17 Nov 2026): accessories paid at
8% / 12% / 16% on the REP'S OWN accessory dollars per box, and then a productivity multiplier of
x0.75 / x1.00 / x1.15 on their own boxes per 100 SCHEDULED hours, applied to everything earned.

WHAT COULD NOT BE SAID BEFORE: `commission_tier` could threshold on a unit COUNT or on a financing
target's ATTAINMENT PERCENT, and could pay a MULTIPLIER or a per-unit DOLLAR RATE. A ratio is
neither threshold and a percentage is neither payout, and the plan engine read no hours at all.

THE DEFECT CLASS THESE GUARD, which is not the arithmetic: an hours-weighted band quietly paying
full rate to every rep the schedule failed to record. `storeops.shifts.actual_hours` carries a
figure on 7 of 7,740 live rows (index §14y), so "the hours are missing" is the NORMAL case here, not
the edge — and a 1.0 that nobody earned must not be indistinguishable from a 1.0 that somebody did.

CROSS-TENANT, per owner directive 2026-10-30: every ratio built on boxes needs the asking org's own
box-department declaration, and one tenant's vocabulary must never answer for another's.
"""
import pytest

from app.modules.commcalc import plan_productivity as pp

HOUSE = "00000000-0000-0000-0000-000000000001"
LUXE = "854f6d7b-6590-4e4d-88ab-646f560d4f4c"
OTHER = "f4f1c16e-0000-0000-0000-000000000000"

# The two tenants' REAL box declarations, read from production 2026-11-30. Fixtures, not config.
HOUSE_BOX_DEPTS = ("Android - XP", "IPHONE - XP", "TABLET - XP")
LUXE_BOX_DEPTS = ("Android - XP", "IPHONE - XP", "TABLET - XP", "BrandedHandset", "Handset")

HOUSE_METRIC_ROWS = [
    {"org_id": HOUSE, "metric_key": "boxes_per_100_hours", "label": "Boxes per 100 scheduled hours",
     "numerator": "boxes", "denominator": "scheduled_hours", "scale": 100, "is_active": True},
    {"org_id": HOUSE, "metric_key": "accessory_dollars_per_box", "label": "Accessory dollars per box",
     "numerator": "accessory_dollars", "denominator": "boxes", "scale": 1, "is_active": True},
]

MULT_LADDER = [{"min_ratio": 0, "multiplier": 0.75, "ratio_metric": "boxes_per_100_hours"},
               {"min_ratio": 15, "multiplier": 1.00, "ratio_metric": "boxes_per_100_hours"},
               {"min_ratio": 25, "multiplier": 1.15, "ratio_metric": "boxes_per_100_hours"}]
ACC_LADDER = [{"rule_id": "R1", "min_ratio": 0, "tier_pct": 0.08,
               "ratio_metric": "accessory_dollars_per_box"},
              {"rule_id": "R1", "min_ratio": 60, "tier_pct": 0.12,
               "ratio_metric": "accessory_dollars_per_box"},
              {"rule_id": "R1", "min_ratio": 90, "tier_pct": 0.16,
               "ratio_metric": "accessory_dollars_per_box"}]
ACC_RULE = {"id": "R1", "payout_kind": "pct_price", "pct": 0.10, "tiered": True}
PLAN = {"id": "P", "tier_ratio_metric": "boxes_per_100_hours"}


@pytest.fixture
def metrics():
    m, refused = pp.normalise_metrics(HOUSE_METRIC_ROWS, org_id=LUXE)
    assert refused == []
    return m


def q(boxes=0, dollars=0.0, hours=None, declared=True):
    return {"boxes": boxes, "accessory_dollars": dollars, "scheduled_hours": hours,
            "boxes_declared": declared}


class TestNothingIsActiveUntilSomebodyDeclaresABand:
    def test_a_plan_with_no_ratio_row_is_not_a_ratio_plan(self):
        """Every tenant today. The engine then calls nothing in this module at all."""
        assert pp.active({"id": "P"}, [{"min_count": 10, "multiplier": 1.2}]) is False
        assert pp.active({"id": "P"}, []) is False
        assert pp.active({"id": "P"}, None) is False

    def test_a_null_min_ratio_is_not_a_band(self):
        assert pp.active({"id": "P"}, [{"min_ratio": None, "multiplier": 2}]) is False
        assert pp.active({"id": "P"}, [{"min_ratio": "", "multiplier": 2}]) is False

    def test_a_rule_scoped_ladder_counts_even_with_no_plan_level_metric(self):
        assert pp.active({"id": "P"}, ACC_LADDER) is True


class TestTheAccessoryBands:
    """8% below $60 a box, 12% from $60 to $89, 16% at $90 and above — on ten boxes, so the dollars
    read straight through as dollars-per-box."""

    @pytest.mark.parametrize("dollars,want", [
        (0.00, 0.08), (599.90, 0.08), (600.00, 0.12), (899.90, 0.12),
        (900.00, 0.16), (10000.00, 0.16),
    ])
    def test_each_band(self, metrics, dollars, want):
        assert pp.rule_pct_for(ACC_RULE, ACC_LADDER, q(10, dollars), metrics)["pct"] == want

    def test_a_rep_with_no_boxes_keeps_the_rules_own_rate_and_is_reported(self, metrics):
        """No denominator, so there is no ratio to band them by. Zeroing them, or dropping them to
        the bottom band, would both be inventions about a rep nobody measured."""
        got = pp.rule_pct_for(ACC_RULE, ACC_LADDER, q(0, 450.0), metrics)
        assert got["pct"] is None
        assert got["basis"] == pp.NOT_MEASURED_NO_DENOMINATOR
        assert got["reason"]

    def test_a_tier_scoped_to_another_rule_never_re_rates_this_one(self, metrics):
        other = dict(ACC_RULE, id="R2")
        assert pp.rule_pct_for(other, ACC_LADDER, q(10, 900.0), metrics)["pct"] is None


class TestTheProductivityMultiplier:
    @pytest.mark.parametrize("boxes,hours,want", [
        (0, 100, 0.75), (1499, 10000, 0.75), (15, 100, 1.00), (2499, 10000, 1.00),
        (25, 100, 1.15), (100, 100, 1.15),
    ])
    def test_each_band(self, metrics, boxes, hours, want):
        assert pp.multiplier_for(PLAN, MULT_LADDER, q(boxes, hours=hours),
                                 metrics)["multiplier"] == want

    def test_below_the_lowest_band_the_plans_own_floor_applies(self, metrics):
        ladder = [t for t in MULT_LADDER if t["min_ratio"] > 0]
        bare = pp.multiplier_for(PLAN, ladder, q(5, hours=100), metrics)
        assert bare["multiplier"] == 1.0
        assert bare["basis"] == pp.BELOW_LOWEST_TIER
        floored = pp.multiplier_for(dict(PLAN, tier_below_min_multiplier=0.5), ladder,
                                    q(5, hours=100), metrics)
        assert floored["multiplier"] == 0.5


class TestARepNobodyMeasuredIsNeverScored:
    """The defect class. Not the arithmetic — the silence."""

    @pytest.mark.parametrize("hours", [None, 0, 0.0, "", -5])
    def test_no_usable_hours_is_not_measured(self, metrics, hours):
        got = pp.multiplier_for(PLAN, MULT_LADDER, q(40, hours=hours), metrics)
        assert got["basis"] == pp.NOT_MEASURED_NO_DENOMINATOR
        assert got["multiplier"] == 1.0, "their pay is not cut on a data gap"
        assert got["value"] is None, "and no ratio is invented for them"
        assert pp.basis_is_measured(got["basis"]) is False

    def test_an_unmeasured_one_is_distinguishable_from_an_earned_one(self, metrics):
        unmeasured = pp.multiplier_for(PLAN, MULT_LADDER, q(40, hours=None), metrics)
        earned = pp.multiplier_for(PLAN, MULT_LADDER, q(15, hours=100), metrics)
        assert unmeasured["multiplier"] == earned["multiplier"] == 1.0
        assert unmeasured["basis"] != earned["basis"]

    def test_a_measured_zero_is_a_measurement(self, metrics):
        got = pp.multiplier_for(PLAN, MULT_LADDER, q(0, hours=100), metrics)
        assert got["basis"] == pp.MEASURED and got["multiplier"] == 0.75

    def test_the_measuring_bases_are_an_allowlist(self):
        assert pp.MEASURING_BASES == (pp.MEASURED,)
        assert pp.basis_is_measured("a_basis_added_in_2027") is False

    def test_every_basis_has_words_for_a_human(self):
        assert set(pp.ALL_BASES) == set(pp.REASONS)
        assert all(pp.REASONS[b].strip() for b in pp.ALL_BASES)


class TestEveryTenantNotTheOneWhoseWordsAreInTheCode:
    """Owner directive 2026-10-30, §COMMCALC-49.10."""

    def test_a_ratio_on_boxes_is_unmeasurable_for_an_org_that_declared_none(self, metrics):
        got = pp.multiplier_for(PLAN, MULT_LADDER, q(40, hours=200, declared=False), metrics)
        assert got["basis"] == pp.NOT_MEASURED_VOCABULARY_UNDECLARED
        assert got["multiplier"] == 1.0
        assert got["value"] is None

    def test_the_accessory_band_is_refused_on_the_same_fact(self, metrics):
        got = pp.rule_pct_for(ACC_RULE, ACC_LADDER, q(40, 3600.0, declared=False), metrics)
        assert got["pct"] is None
        assert got["basis"] == pp.NOT_MEASURED_VOCABULARY_UNDECLARED

    def test_a_tenant_metric_row_overrides_the_house_row_on_the_same_key(self):
        rows = HOUSE_METRIC_ROWS + [
            {"org_id": LUXE, "metric_key": "boxes_per_100_hours",
             "label": "Boxes per 100 rostered hours", "numerator": "boxes",
             "denominator": "scheduled_hours", "scale": 100, "is_active": True}]
        luxe, _ = pp.normalise_metrics(rows, org_id=LUXE)
        house, _ = pp.normalise_metrics(rows, org_id=HOUSE)
        assert luxe["boxes_per_100_hours"]["label"] == "Boxes per 100 rostered hours"
        assert house["boxes_per_100_hours"]["label"] == "Boxes per 100 scheduled hours"

    def test_a_tenants_row_never_leaks_into_a_third_tenants_read(self):
        rows = HOUSE_METRIC_ROWS + [
            {"org_id": LUXE, "metric_key": "luxe_only", "label": "LuxeLink only",
             "numerator": "boxes", "denominator": "scheduled_hours", "scale": 100,
             "is_active": True}]
        assert "luxe_only" in pp.normalise_metrics(rows, org_id=LUXE)[0]
        assert "luxe_only" not in pp.normalise_metrics(rows, org_id=OTHER)[0]
        assert "luxe_only" not in pp.normalise_metrics(rows, org_id=HOUSE)[0]

    def test_an_org_that_declared_nothing_has_no_vocabulary_and_that_is_not_an_error(self):
        assert pp.normalise_metrics([], org_id=LUXE) == ({}, [])

    def test_a_metric_naming_an_unmeasurable_quantity_is_refused_and_reported(self):
        rows = HOUSE_METRIC_ROWS + [
            {"org_id": LUXE, "metric_key": "vibes_per_hour", "label": "Vibes",
             "numerator": "vibes", "denominator": "scheduled_hours", "scale": 1,
             "is_active": True}]
        metrics, refused = pp.normalise_metrics(rows, org_id=LUXE)
        assert "vibes_per_hour" not in metrics
        assert [r["metric_key"] for r in refused] == ["vibes_per_hour"]
        assert refused[0]["reason"]


class TestQuantitiesAreMeasuredOverTheLinesThatPay:
    def _line(self, box="", acc="no", price=0.0, trans_type="Sale"):
        return {"box_class": box, "accessory": acc, "ext_price": price,
                "trans_type": trans_type}

    def _q(self, lines, declared=True, classes=("phone", "tablet")):
        return pp.quantities_from_lines(
            lines, scheduled_hours=100.0, boxes_declared=declared, box_classes=classes,
            is_return=lambda v: str(v or "").strip().lower() == "return",
            price_of=lambda v: float(v or 0))

    def test_boxes_and_accessory_dollars_come_off_the_stamped_lines(self):
        got = self._q([self._line(box="phone"), self._line(box="tablet"),
                       self._line(acc="yes", price=49.99)])
        assert got["boxes"] == 2 and got["accessory_dollars"] == 49.99

    def test_a_router_in_a_box_department_is_not_a_box(self):
        """Owner ruling 2026-11-30: *"Home internet routers count as a line."* On the live feed the
        routers share both the department and the category of the handsets beside them, so the class
        is the only thing that can tell them apart."""
        got = self._q([self._line(box="phone"), self._line(box="home_internet"),
                       self._line(box="sim"), self._line(box="unclassified")])
        assert got["boxes"] == 1

    def test_a_plan_that_pays_a_box_rate_on_home_internet_counts_those_boxes(self):
        got = self._q([self._line(box="phone"), self._line(box="home_internet")],
                      classes=("phone", "tablet", "home_internet"))
        assert got["boxes"] == 2

    def test_a_return_subtracts_rather_than_being_dropped(self):
        """A box that came back must not leave a rep's productivity looking the same as never
        having sold it."""
        got = self._q([self._line(box="phone"), self._line(box="phone", trans_type="Return"),
                       self._line(acc="yes", price=20.0),
                       self._line(acc="yes", price=20.0, trans_type="Return")])
        assert got["boxes"] == 0 and got["accessory_dollars"] == 0.0

    def test_the_declaration_is_passed_through_and_never_guessed(self):
        assert self._q([], declared=False)["boxes_declared"] is False
        assert self._q([], declared=True)["boxes_declared"] is True

    def test_the_declaration_is_a_required_keyword(self):
        with pytest.raises(TypeError):
            pp.quantities_from_lines([], scheduled_hours=1.0, box_classes=("phone",),
                                     is_return=lambda v: False, price_of=float)

    def test_the_box_classes_are_a_required_keyword_too(self):
        """The ratio and the rules must count the same thing: a default here would let a plan pay a
        box rate on home internet while its multiplier silently did not count those boxes."""
        with pytest.raises(TypeError):
            pp.quantities_from_lines([], scheduled_hours=1.0, boxes_declared=True,
                                     is_return=lambda v: False, price_of=float)


class TestTheHoursAreTheSchedule:
    def test_hours_are_summed_per_rep_through_the_injected_name_bridge(self):
        rows = [{"employee_name": "Kellie Mark", "scheduled_hours": 9, "is_deleted": False},
                {"employee_name": "Kellie Mark", "scheduled_hours": 8.5, "is_deleted": False},
                {"employee_name": "Silvia Nava", "scheduled_hours": 7, "is_deleted": False}]
        got = pp.scheduled_hours_by_key(rows, canon=lambda s: s.upper())
        assert got == {"KELLIE MARK": 17.5, "SILVIA NAVA": 7.0}

    def test_a_deleted_shift_does_not_count(self):
        rows = [{"employee_name": "A", "scheduled_hours": 9, "is_deleted": True}]
        assert pp.scheduled_hours_by_key(rows, canon=str) == {}

    def test_a_nameless_shift_cannot_be_attributed_to_anybody(self):
        rows = [{"employee_name": "   ", "scheduled_hours": 9}]
        assert pp.scheduled_hours_by_key(rows, canon=str) == {}


class TestOneArithmetic:
    def test_the_band_re_rates_the_dollars_then_the_multiplier_scales_the_total(self, metrics):
        """The slide's order, worked on one rep: 25 boxes on 100 scheduled hours is 25.0 boxes per
        100 hours (x1.15); $22,500 of accessories on 25 boxes is $900 a box (16%); so
        25 x $8.00 + 16% of $22,500 = $3,800.00, and x1.15 = $4,370.00."""
        quantities = q(25, 22500.00, hours=100)
        pct = pp.rule_pct_for(ACC_RULE, ACC_LADDER, quantities, metrics)["pct"]
        mult = pp.multiplier_for(PLAN, MULT_LADDER, quantities, metrics)["multiplier"]
        assert (pct, mult) == (0.16, 1.15)
        assert pp.round_money((25 * 8.00 + 22500.00 * pct) * mult) == 4370.00

    def test_the_ladder_is_order_independent(self, metrics):
        a = pp.multiplier_for(PLAN, MULT_LADDER, q(25, hours=100), metrics)["multiplier"]
        b = pp.multiplier_for(PLAN, list(reversed(MULT_LADDER)), q(25, hours=100),
                              metrics)["multiplier"]
        assert a == b == 1.15


class TestMonthWindowCorroboratesRatherThanGuesses:
    """§COMMCALC-87.15. `calculator.parse_period` reads "October 2026" and answers **January** for
    everything else — including `"2026-10"`, which this engine's own sales reader accepts. So the
    hours denominator was bounded to the wrong month with no signal, every rep read
    `not_measured_no_denominator`, and every multiplier was a silent 1.0: the precise failure
    §COMMCALC-87.4 exists to refuse, arriving through a date parser instead of a name bridge."""

    @pytest.mark.parametrize("period", ["October 2026", "october 2026", "Oct 2026",
                                        "2026-10", "2026/10", "2026-10-01", " 2026-10 "])
    def test_every_accepted_spelling_of_october_bounds_october(self, period):
        assert pp.month_window(period) == ("2026-10-01", "2026-11-01")

    def test_december_rolls_the_year(self):
        assert pp.month_window("December 2026") == ("2026-12-01", "2027-01-01")
        assert pp.month_window("2026-12") == ("2026-12-01", "2027-01-01")

    @pytest.mark.parametrize("period", ["nonsense", "", None, "October", "2026", "2026-13",
                                        "Octobre", "13/2026", "zzz 2026"])
    def test_anything_it_cannot_read_REFUSES_rather_than_answering_january(self, period):
        assert pp.month_window(period) == (None, None), (
            "a wrong window is worse than no window: no window says so")

    def test_the_refusal_is_what_load_scheduled_hours_already_honours(self):
        """`load_scheduled_hours` returns {} for an unbounded period, which makes every rep
        unmeasured AND REPORTED — never measured against another month's schedule."""
        assert pp.load_scheduled_hours(None, "org", start=None, end=None, canon=str) == {}

    def test_it_never_silently_agrees_with_the_parser_it_replaced(self):
        """The regression, stated as the comparison that failed: the old bound came from
        `parse_period`, which maps "2026-10" to month 1."""
        from app.modules.commcalc.calculator import parse_period
        assert parse_period("2026-10")["month"] == 1, "the parser's behaviour, unchanged"
        assert pp.month_window("2026-10")[0] == "2026-10-01", "and the one this engine now asks"


class TestSelectNextTierIsTheSiblingOfSelectTier:
    """§COMMCALC-88. "What do I have to reach" must be answered by the same module that answers
    "what band am I in", or the target a rep is shown drifts from the band that pays them."""

    LADDER = [{"min_ratio": 0.0, "multiplier": 0.75}, {"min_ratio": 20.0, "multiplier": 1.0},
              {"min_ratio": 30.0, "multiplier": 1.15}]

    def test_the_next_band_is_the_lowest_one_strictly_above(self):
        t, why = pp.select_next_tier(self.LADDER, 21.0, pp.MEASURED)
        assert t["min_ratio"] == 30.0 and why == pp.MEASURED

    def test_a_value_exactly_on_a_threshold_aims_at_the_one_above_it(self):
        t, _ = pp.select_next_tier(self.LADDER, 20.0, pp.MEASURED)
        assert t["min_ratio"] == 30.0

    def test_the_top_band_has_nothing_left_to_reach(self):
        t, why = pp.select_next_tier(self.LADDER, 44.0, pp.MEASURED)
        assert t is None and why == pp.MEASURED

    def test_an_unmeasured_rep_is_given_no_target_and_the_reason_says_why(self):
        t, why = pp.select_next_tier(self.LADDER, None, pp.NOT_MEASURED_NO_DENOMINATOR)
        assert t is None and why == pp.NOT_MEASURED_NO_DENOMINATOR

    def test_no_ladder_says_no_ladder(self):
        assert pp.select_next_tier([], 5.0, pp.MEASURED) == (None, pp.NO_RATIO_TIERS)

    def test_it_agrees_with_select_tier_on_every_band_boundary(self):
        """The two selectors partition the ladder: whatever `select_tier` picks, `select_next_tier`
        picks something strictly above it, for every value either side of every threshold."""
        for v in (-1, 0, 0.01, 19.99, 20, 20.01, 29.99, 30, 30.01, 1000):
            cur, _ = pp.select_tier(self.LADDER, v, pp.MEASURED)
            nxt, _ = pp.select_next_tier(self.LADDER, v, pp.MEASURED)
            if cur is not None and nxt is not None:
                assert nxt["min_ratio"] > cur["min_ratio"], v
            if nxt is not None:
                assert nxt["min_ratio"] > v, v
