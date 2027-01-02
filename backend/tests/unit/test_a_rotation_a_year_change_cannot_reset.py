"""The security probe's rotation is a monotonic day count, never the day of the year (§CORE-124).

The scheduled routine picked the run number with `date -u +%j`. `rotation_pick` is
`order[n % 24]`, so 31 December 2026 (day 365) picked index 5 and 1 January 2027 (day 1) would have
picked index 1: the cycle restarts mid-round. Measured on the live rotation, the year change repeats
five modules already probed that round and skips the other eighteen — and every individual run is
valid, which is why nothing in the probe could report it.

Also here: the risk tier asked for by OWNER DIRECTIVE 2027-01-01, whose only safety property that matters is
that an unclassified module is treated as CRITICAL and that weighting never DROPS a module.
"""
import security_probe as sp

MODULES = (sp.ROTATION_ANCHOR_MODULE, "core", "hr", "commcalc", "closing", "payables")
SCHEMA = {"paths": {f"/api/v1/{m}/x": {"get": {}} for m in MODULES}}


class TestTheRunNumber:
    def test_the_anchor_day_probes_the_module_the_declaration_names(self):
        assert sp.rotation_pick_for_date(SCHEMA, sp.ROTATION_ANCHOR_DATE) == sp.ROTATION_ANCHOR_MODULE

    def test_a_span_across_the_new_year_repeats_nothing(self):
        order = sp.rotation(SCHEMA)
        span = [m for _d, m, _t in sp.rotation_schedule(SCHEMA, "2026-12-29", len(order))]
        assert len(set(span)) == len(order)
        assert sorted(set(span)) == sorted(order)

    def test_the_run_number_counts_days_across_the_year_end(self):
        cycle = sp.rotation_cycle(SCHEMA)
        before = sp.run_index_for_date("2026-12-28", cycle)
        after = sp.run_index_for_date("2027-01-03", cycle)
        assert after - before == 6

    def test_the_same_date_always_names_the_same_module(self):
        assert (sp.rotation_pick_for_date(SCHEMA, "2027-05-09")
                == sp.rotation_pick_for_date(SCHEMA, "2027-05-09"))

    def test_an_anchor_no_longer_served_refuses_rather_than_re_anchors(self):
        """A rotation nobody can predict is not a rotation: answering from index 0 instead would
        quietly re-order every future run."""
        without = {"paths": {"/api/v1/hr/x": {"get": {}}}}
        assert sp.rotation_pick_for_date(without, sp.ROTATION_ANCHOR_DATE) is None


class TestTheRiskTier:
    def test_an_unclassified_module_is_critical(self):
        assert sp.risk_tier("a-module-that-ships-tomorrow") == "critical"

    def test_every_declared_tier_carries_a_reason(self):
        assert all(len(reason) > 20 for _tier, reason in sp.RISK_TIERS.values())

    def test_weighting_drops_no_module(self):
        order = sp.rotation(SCHEMA)
        cycle = sp.weighted_cycle(order)
        assert set(cycle) == set(order)
        for m in order:
            assert cycle.count(m) == sp.TIER_WEIGHTS[sp.risk_tier(m)]

    def test_the_default_mode_is_todays_schedule(self):
        """A cadence change is a coverage decision and belongs to the owner, not to this file."""
        assert sp.ROTATION_MODE == "round_robin"
        assert sp.rotation_cycle(SCHEMA) == sp.rotation(SCHEMA)
