"""Unit: a plan OUTSIDE ITS DATE WINDOW is not a plan that pays (payout_structure trap ⑤).

OWNER-REPORTED 2026-12-14: *"i was just cheking the active comision structure it has a double dipping
for sales reps, there shoudl be only one plan - LuxeLink Performance Plan … These are discontinued -
NY / Luxelink Comp and Total Employee Comp Chicago"*.

★ THE CLASS: "which plans pay this tenant" had a FIFTH home, and it was the one employees read.
Index §COMMCALC-113 found four plan-SELECTION paths and taught them `plan_in_force`. The DOCUMENT was
not one of the four, because it selects nothing — it only describes. It was therefore the last
surface still answering with `is_active` alone, which on a tenant that has followed the cutover
procedure correctly is reliably the WRONG question: OWNER DIRECTIVE 2026-11-30 (ruling 4) requires a
retired plan to stay SWITCHED ON so its accrued installments pay to term.

The pay engine was never wrong (`_resolve_plan_by_rep`, December 2026: 35 reps on the new plan, 0 on
either retired plan). The document was — which is the dangerous direction for a page read as policy.

The pure English is also covered by `backend/harness_payout_structure.py` section L; these are the
pytest-visible assertions the project's TDD rule asks for.
"""
import inspect

from app.modules.commcalc import payout_structure as ps

# LuxeLink's real rows, measured live 2026-12-14 (org 854f6d7b-…).
ACC = {"id": "r1", "label": "Accessories", "match_field": "accessory", "match_op": "equals",
       "match_value": "yes", "qualifies": True, "payout_kind": "pct_price", "amount": 10.0,
       "pct": 0.1, "sort": 0}
NEW = {"id": "p-new", "name": "LuxeLink Performance Plan", "is_active": True,
       "effective_from": "2026-12-01", "effective_to": None, "rules": [ACC],
       "assignments": [{"scope": "default"}]}
RETIRED = {"id": "p-chi", "name": "Total Employee Comp Chicago", "is_active": True,
           "effective_from": None, "effective_to": "2026-11-30", "rules": [ACC],
           "assignments": [{"scope": "market", "scope_value": "Chicago"}]}
# Undated ON PURPOSE: dating the manager plans would drop their managers onto the rep plan.
UNDATED = {"id": "p-dm", "name": "Total Comp DM", "is_active": True, "effective_from": None,
           "effective_to": None, "rules": [ACC], "assignments": [{"scope": "employee"}]}
BOTH = [NEW, RETIRED]


def _names(doc):
    return [p["name"] for p in doc["plans"]]


class TestOutsideItsWindowIsNotPays:
    def test_a_plan_whose_window_closed_is_not_listed_as_paying(self):
        assert _names(ps.build_doc(BOTH, as_of="2026-12-31")) == ["LuxeLink Performance Plan"]

    def test_november_gives_the_opposite_answer(self):
        """★ The control that matters as much as the fix: a filter that always hid the old plan would
        pass the test above and be just as wrong."""
        assert _names(ps.build_doc(BOTH, as_of="2026-11-30")) == ["Total Employee Comp Chicago"]

    def test_the_window_is_inclusive_at_both_ends(self):
        """An owner typing "this plan ran through 30 November" means the 30th was paid under it —
        the same reading as `commission_engine.plan_governs_date`."""
        assert "Total Employee Comp Chicago" in _names(ps.build_doc(BOTH, as_of="2026-11-30"))
        assert "Total Employee Comp Chicago" not in _names(ps.build_doc(BOTH, as_of="2026-12-01"))
        assert "LuxeLink Performance Plan" in _names(ps.build_doc(BOTH, as_of="2026-12-01"))
        assert "LuxeLink Performance Plan" not in _names(ps.build_doc(BOTH, as_of="2026-11-30"))

    def test_an_undated_plan_is_described_on_every_date(self):
        for day in ("2025-01-01", "2026-12-31", "2027-12-31"):
            assert _names(ps.build_doc([UNDATED], as_of=day)) == ["Total Comp DM"]

    def test_as_of_none_restores_the_undated_document_exactly(self):
        """`None` means the caller is not asking a dated question — byte-identically what this
        document did before 2026-12-14."""
        undated = ps.build_doc(BOTH, as_of=None, generated_at="x")
        assert _names(undated) == ["LuxeLink Performance Plan", "Total Employee Comp Chicago"]
        assert undated["retired_plans"] == []

    def test_a_paused_plan_is_still_listed_and_labelled(self):
        """`is_active` is deliberately NOT part of the window test: an employee assigned to a paused
        plan has to be able to see why they are earning nothing, and that is a different question."""
        doc = ps.build_doc([dict(UNDATED, is_active=False)], as_of="2026-12-31")
        assert _names(doc) == ["Total Comp DM"]
        assert doc["plans"][0]["active"] is False


class TestItIsReportedNotHidden:
    def test_a_retired_plan_is_named_with_its_end_date(self):
        doc = ps.build_doc(BOTH, as_of="2026-12-31")
        assert [(r["name"], r["ends"], r["starts"]) for r in doc["retired_plans"]] == [
            ("Total Employee Comp Chicago", "2026-11-30", None)]

    def test_the_sentence_says_accrued_multi_month_pay_still_arrives(self):
        """The whole reason a retired plan is left switched on. A rep with months still to come must
        be told which plan services them."""
        why = ps.build_doc(BOTH, as_of="2026-12-31")["retired_plans"][0]["why"]
        assert "still paid out under it" in why

    def test_a_plan_that_has_not_started_says_so_with_its_start_date(self):
        r = ps.build_doc(BOTH, as_of="2026-11-30")["retired_plans"]
        assert [(x["name"], x["starts"]) for x in r] == [("LuxeLink Performance Plan", "2026-12-01")]
        assert "has not started yet" in r[0]["why"]

    def test_the_document_states_the_date_its_answer_is_good_for(self):
        assert ps.build_doc(BOTH, as_of="2026-12-31")["as_of"] == "2026-12-31"
        assert ps.build_doc(BOTH, as_of=None)["as_of"] is None

    def test_no_rates_are_restated_for_a_retired_plan(self):
        """It is not a plan section. A retired plan carrying rates on the page is the double dip the
        owner reported."""
        keys = set().union(*[set(r) for r in ps.build_doc(BOTH, as_of="2026-12-31")["retired_plans"]])
        assert keys == {"name", "starts", "ends", "why"}


class TestTheQuestionCannotStopBeingAsked:
    """A caller that has not asked the date must not be able to answer — the defect §COMMCALC-113
    fixed was a question that was UNASKABLE, not a check somebody forgot."""

    def test_as_of_is_keyword_only_with_no_default(self):
        p = inspect.signature(ps.build_doc).parameters["as_of"]
        assert p.kind == inspect.Parameter.KEYWORD_ONLY
        assert p.default is inspect.Parameter.empty

    def test_the_date_rule_has_one_home_and_this_module_dereferences_it(self):
        assert ps.plan_governs_date is __import__(
            "app.modules.commcalc.commission_engine", fromlist=["x"]).plan_governs_date
