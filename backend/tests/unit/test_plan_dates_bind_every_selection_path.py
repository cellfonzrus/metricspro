"""A plan's end date binds EVERY path that picks a plan — not just the rep resolver.

Owner-reported 2026-12-09 (index §COMMCALC-113): after LuxeLink's cutover dated the old rep plans to
2026-11-30, the Rep Incentive Report still paid 16 of 36 December reps under the old NY plan. The rep
resolver was right; the EXEC-MTD basis override, the exec-MTD drill-down and the manager resolver
each asked `is_active` alone. On a tenant that retires a plan correctly that is reliably the WRONG
question, because the plan is deliberately left ACTIVE so its accrued installments pay to term.
"""
import pytest

from app.modules.commcalc import commission_engine as ce
from app.modules.commcalc import management_incentive as mi


def _plan(name, *, basis="rules", active=True, frm=None, to=None, scope="default", value=None):
    return {"id": name, "name": name, "is_active": active, "commission_basis": basis,
            "effective_from": frm, "effective_to": to,
            "assignments": [{"scope": scope, "scope_value": value, "priority": 0}],
            "rules": [], "tiers": []}


# LuxeLink's measured live shape on 2026-12-09.
OLD_NY = _plan("NY / Luxelink Comp", basis="exec_mtd", active=True, to="2026-11-30",
               scope="market", value="NY")
NEW = _plan("LuxeLink Performance Plan", frm="2026-12-01", scope="default")
PLANS = [NEW, OLD_NY]


class TestPeriodAsOf:
    """The derivation has ONE home, so every selection path can ask the same question."""

    def test_month_name_and_year_bound_the_period_at_its_last_day(self):
        assert ce.period_as_of("December 2026")[0] == "2026-12-31"

    def test_first_day_is_reported_too(self):
        assert ce.period_as_of("December 2026")[1].isoformat() == "2026-12-01"

    @pytest.mark.parametrize("period", ["2026-12", "december", "", None, "nonsense"])
    def test_a_period_that_names_no_month_is_undated_never_guessed(self, period):
        # parse_period DEFAULTS rather than raising, so an uncorroborated parse must not produce a
        # date — it would resolve sales through whichever plan governed January.
        assert ce.period_as_of(period)[0] is None


class TestPlanInForce:
    def test_an_active_plan_dated_closed_is_not_in_force(self):
        in_force, reason = ce.plan_in_force(OLD_NY, "2026-12-31")
        assert in_force is False
        assert reason  # it says WHY, never a bare False

    def test_it_is_in_force_on_its_own_last_day(self):
        assert ce.plan_in_force(OLD_NY, "2026-11-30")[0] is True

    def test_inactive_is_still_not_in_force(self):
        assert ce.plan_in_force(_plan("off", active=False), "2026-12-31")[0] is False

    def test_an_undated_plan_is_in_force_on_every_date(self):
        assert ce.plan_in_force(_plan("undated"), "2026-12-31")[0] is True

    def test_no_as_of_means_no_dated_question_was_asked(self):
        assert ce.plan_in_force(OLD_NY, None)[0] is True


class TestPlansOnBasis:
    def test_a_retired_exec_mtd_plan_is_not_selected_for_a_later_period(self):
        as_of = ce.period_as_of("December 2026")[0]
        assert ce.plans_on_basis(PLANS, "exec_mtd", as_of) == []

    def test_but_it_is_selected_for_the_month_it_governed(self):
        as_of = ce.period_as_of("November 2026")[0]
        assert [p["name"] for p in ce.plans_on_basis(PLANS, "exec_mtd", as_of)] == ["NY / Luxelink Comp"]

    def test_undated_selection_is_unchanged(self):
        assert [p["name"] for p in ce.plans_on_basis(PLANS, "exec_mtd", None)] == ["NY / Luxelink Comp"]

    def test_basis_defaults_to_rules_when_the_column_is_unset(self):
        assert ce.plans_on_basis([{**NEW, "commission_basis": None}], "exec_mtd", None) == []


class TestTheThreePathsAgree:
    def test_the_rep_resolver_picks_the_new_plan_for_an_ny_rep_in_december(self):
        plan = ce._resolve_plan_for("KELLIE, MARK", "", "NY", PLANS, as_of="2026-12-31")
        assert plan["name"] == "LuxeLink Performance Plan"

    def test_undated_the_market_scope_old_plan_still_outranks_the_default_new_one(self):
        # Exactly why the date has to be passed: market (rank 1) beats default (rank 0).
        plan = ce._resolve_plan_for("KELLIE, MARK", "", "NY", PLANS, as_of=None)
        assert plan["name"] == "NY / Luxelink Comp"

    def test_the_manager_resolver_honours_the_window(self):
        assert mi.resolve_plan(PLANS, market="NY", as_of="2026-12-31")["name"] == \
            "LuxeLink Performance Plan"

    def test_the_manager_resolver_is_unchanged_without_an_as_of(self):
        assert mi.resolve_plan(PLANS, market="NY")["name"] == "NY / Luxelink Comp"


class TestMultiTenant:
    """Every tenant, not just the one that surfaced it (owner directive 2026-10-30). The predicate
    reads only each plan's OWN columns, so a tenant that has dated nothing is untouched."""

    def test_a_tenant_with_no_dated_plans_is_byte_identical(self):
        undated = [_plan("House A", scope="default"), _plan("House B", basis="exec_mtd")]
        for as_of in ("2026-12-31", "2020-01-01", None):
            assert [p["name"] for p in ce.plans_on_basis(undated, "exec_mtd", as_of)] == ["House B"]

    def test_no_tenant_market_or_carrier_name_decides_the_answer(self):
        # RULE TWO: renaming every plan and market changes nothing about the dated verdict.
        renamed = [{**p, "name": "zzz", "assignments": [{**a, "scope_value": "qqq"}
                                                        for a in p["assignments"]]} for p in PLANS]
        as_of = ce.period_as_of("December 2026")[0]
        assert ce.plans_on_basis(renamed, "exec_mtd", as_of) == []
