"""Integration: the paths that SHOW a plan ask the same dated question the paths that PAY ask.

Owner 2026-12-09: *"based on this the what will i make shoudl also change given the new commission
structure"*.

§COMMCALC-113 fixed the four paths that pay. FIVE more only showed, and a plan selection made for
showing is a plan selection — the Pay Simulator answers an employee *"what will I make"* in dollars,
and the assignment audit is the screen the owner opens to see which plan a rep is on.

MEASURED LIVE on LuxeLink December 2026 before a line was written, simulator against the paying path
(`router._resolve_plan_by_rep`): **24 of 36 reps were quoted a plan retired on 30 November**, and in
November 11 reps were quoted a plan that did not start until 1 December — wrong in both directions,
because no date was asked at all. One rep, ten units on each of three levers: $300.00 under
"Total Employee Comp Chicago", on levers the governing plan does not pay on, with no warning.

★ AND NOTHING DOWNSTREAM COULD CORRECT IT. `simulate` hands `preview(plan_id=...)`, which becomes
`forced_plan` and makes the engine's own dated resolution unreachable for that run. On that path the
simulator's pick is the only authority there is. ★

These tests drive the REAL `pay_simulator._resolve_my_plan` and the REAL
`router.commission_plan_assignment_audit` against the database double. Both tenants, both periods.
"""
import pytest

from app.modules.commcalc import pay_simulator as PS
from app.modules.commcalc import router as R

ORG = "854f6d7b-6590-4e4d-88ab-646f560d4f4c"
OTHER = "11111111-2222-3333-4444-555555555555"

#: Measured live: the retired plan is STILL ACTIVE on purpose (its accrued instalments must pay to
#: term) and is dated closed. So `is_active` is not half the question here — it is the wrong one.
OLD_CHI = {"id": "p-old", "org_id": ORG, "name": "Total Employee Comp Chicago", "is_active": True,
           "commission_basis": "rules", "effective_from": None, "effective_to": "2026-11-30",
           "base_tier_metric": None}
NEW = {"id": "p-new", "org_id": ORG, "name": "LuxeLink Performance Plan", "is_active": True,
       "commission_basis": "rules", "effective_from": "2026-12-01", "effective_to": None,
       "base_tier_metric": None}
#: Another tenant, nothing dated — it must be untouched in every period.
OTHER_PLAN = {"id": "p-other", "org_id": OTHER, "name": "Other Tenant Plan", "is_active": True,
              "commission_basis": "rules", "effective_from": None, "effective_to": None,
              "base_tier_metric": None}

#: market scope (rank 1) on the retired plan, default (rank 0) on the new one — the live shape, and
#: the reason the date decides the answer: undated, the retired plan OUTRANKS the new one.
ASSIGN_OLD = {"id": "a-old", "org_id": ORG, "plan_id": "p-old", "scope": "market",
              "scope_value": "Chicago", "priority": 0}
ASSIGN_NEW = {"id": "a-new", "org_id": ORG, "plan_id": "p-new", "scope": "default",
              "scope_value": None, "priority": 0}
ASSIGN_OTHER = {"id": "a-other", "org_id": OTHER, "plan_id": "p-other", "scope": "market",
                "scope_value": "Chicago", "priority": 0}

EMPS = [{"id": "e1", "org_id": ORG, "name": "ANTUNEZ, DIANA", "role": "Sales",
         "email": "d@x.test", "home_store": "Diversey", "epay_salesperson": "ANTUNEZ, DIANA",
         "is_active": True},
        {"id": "e2", "org_id": OTHER, "name": "OTHER, REP", "role": "Sales", "email": "o@x.test",
         "home_store": "Elsewhere", "epay_salesperson": "OTHER, REP", "is_active": True}]
STORES = [{"id": "m1", "org_id": ORG, "store_code": "diversey", "store_name": "Diversey",
           "market": "Chicago", "is_active": True},
          {"id": "m2", "org_id": OTHER, "store_code": "elsewhere", "store_name": "Elsewhere",
           "market": "Chicago", "is_active": True}]


@pytest.fixture
def db(fake_supabase):
    fake_supabase.seed("commcalc.commission_plan", [NEW, OLD_CHI, OTHER_PLAN])
    fake_supabase.seed("commcalc.commission_rule", [])
    fake_supabase.seed("commcalc.commission_tier", [])
    fake_supabase.seed("commcalc.commission_plan_assignment",
                       [ASSIGN_OLD, ASSIGN_NEW, ASSIGN_OTHER])
    fake_supabase.seed("commcalc.store_mapping", STORES)
    fake_supabase.seed("storeops.employees", EMPS)
    fake_supabase.seed("commcalc.raw_sales", [])
    return fake_supabase


def _sim(db, period, org=ORG, rep="ANTUNEZ, DIANA", market="Chicago"):
    plan, ready, reason = PS._resolve_my_plan(db, org, rep, "Diversey", market, period=period)
    return ((plan or {}).get("name"), ready, reason)


class TestWhatWillIMake:
    def test_december_is_not_quoted_under_the_plan_retired_in_november(self, db):
        """The owner-reported defect, as a regression. 24 of 36 reps met this."""
        assert _sim(db, "December 2026")[0] != "Total Employee Comp Chicago"

    def test_december_is_quoted_under_the_plan_that_governs_it(self, db):
        assert _sim(db, "December 2026")[0] == "LuxeLink Performance Plan"

    def test_november_is_still_quoted_under_the_plan_that_governed_november(self, db):
        """THE CONTROL that matters as much as the fix: in November the retired plan is the right
        answer, and a projection for November must still use it."""
        assert _sim(db, "November 2026")[0] == "Total Employee Comp Chicago"

    def test_the_period_is_required_and_keyword_only(self, db):
        """An optional period is how this defect comes back: a caller that forgets it gets the
        dateless answer, silently and in dollars."""
        with pytest.raises(TypeError):
            PS._resolve_my_plan(db, ORG, "ANTUNEZ, DIANA", "Diversey", "Chicago")

    def test_a_closed_window_is_named_rather_than_called_an_unassigned_rep(self, db):
        """When every plan a rep matches is out of window, "no plan is assigned to you" is false and
        unactionable. The refusal names the plan and its end date, so a manager reads an unfinished
        cutover instead of a missing assignment."""
        only_retired = [p for p in (OLD_CHI,)]
        db.seed("commcalc.commission_plan", only_retired)
        db.seed("commcalc.commission_plan_assignment", [ASSIGN_OLD])
        name, ready, reason = _sim(db, "December 2026")
        assert name is None and ready is True
        assert "Total Employee Comp Chicago" in reason
        assert "2026-11-30" in reason
        assert "December 2026" in reason

    def test_a_rep_matching_nothing_at_all_still_gets_the_assignment_message(self, db):
        # the default-scope new plan matches unconditionally, so the retired plan's MARKET scope is
        # the only assignment that can miss — a rep outside that market matches nothing at all
        db.seed("commcalc.commission_plan", [OLD_CHI])
        db.seed("commcalc.commission_plan_assignment", [ASSIGN_OLD])
        name, ready, reason = _sim(db, "December 2026", market="NoSuchMarket")
        assert name is None and "assigned to you yet" in reason


class TestTheAssignmentAuditScreen:
    """The screen the owner opens to answer *"where can i see that the plan has been assigned"*. It
    asked `is_active` alone, so all through a cutover it kept naming the retired plan."""

    def test_the_audit_resolves_december_to_the_governing_plan(self, db, monkeypatch):
        monkeypatch.setattr(R, "sb", lambda: db)
        out = R.commission_plan_assignment_audit(org_id=ORG, period="December 2026")
        mine = [e for e in out["employees"] if e["employee"] == "ANTUNEZ, DIANA"]
        assert mine and mine[0]["resolved_plan"] == "LuxeLink Performance Plan"

    def test_the_audit_resolves_november_to_the_plan_that_governed_it(self, db, monkeypatch):
        monkeypatch.setattr(R, "sb", lambda: db)
        out = R.commission_plan_assignment_audit(org_id=ORG, period="November 2026")
        mine = [e for e in out["employees"] if e["employee"] == "ANTUNEZ, DIANA"]
        assert mine and mine[0]["resolved_plan"] == "Total Employee Comp Chicago"

    def test_the_audit_states_the_day_it_asked_about(self, db, monkeypatch):
        """A dated answer that hides its date is the next version of this defect: the reader cannot
        tell a cutover from a mis-assignment."""
        monkeypatch.setattr(R, "sb", lambda: db)
        out = R.commission_plan_assignment_audit(org_id=ORG, period="December 2026")
        assert out["period"] == "December 2026"
        assert out["as_of"] == "2026-12-31"

    def test_a_picker_spelling_is_respelled_before_the_dated_question(self, db, monkeypatch):
        """`2026-12` is what a browser month input produces, and `period_as_of` deliberately refuses
        a period that names no month (§CORE-66). The endpoint respells it through the one
        canonicaliser, so the picker's wire format does not quietly undate the answer."""
        monkeypatch.setattr(R, "sb", lambda: db)
        out = R.commission_plan_assignment_audit(org_id=ORG, period="2026-12")
        assert out["period"] == "December 2026" and out["as_of"] == "2026-12-31"
        mine = [e for e in out["employees"] if e["employee"] == "ANTUNEZ, DIANA"]
        assert mine and mine[0]["resolved_plan"] == "LuxeLink Performance Plan"


class TestEveryTenant:
    """Owner directive 2026-10-30. The predicate reads each plan's OWN columns, so a tenant that has
    dated nothing is unchanged — and one tenant's dates never decide another's plan."""

    def test_the_other_tenant_is_unchanged_in_every_period(self, db):
        for period in ("December 2026", "November 2026", "October 2026"):
            assert _sim(db, period, org=OTHER, rep="OTHER, REP")[0] == "Other Tenant Plan"

    def test_one_tenants_end_date_never_reaches_the_others_answer(self, db, monkeypatch):
        monkeypatch.setattr(R, "sb", lambda: db)
        dec = R.commission_plan_assignment_audit(org_id=OTHER, period="December 2026")
        nov = R.commission_plan_assignment_audit(org_id=OTHER, period="November 2026")
        got = {e["employee"]: e["resolved_plan"] for e in dec["employees"]}
        assert got == {e["employee"]: e["resolved_plan"] for e in nov["employees"]}
        assert got.get("OTHER, REP") == "Other Tenant Plan"
        assert "ANTUNEZ, DIANA" not in got

    def test_no_tenant_or_market_name_decides_the_dated_verdict(self, db):
        """RULE TWO: renaming every plan and market changes nothing about the verdict."""
        db.seed("commcalc.commission_plan",
                [{**NEW, "name": "zzz"}, {**OLD_CHI, "name": "qqq"}])
        assert _sim(db, "December 2026")[0] == "zzz"
        assert _sim(db, "November 2026")[0] == "qqq"
