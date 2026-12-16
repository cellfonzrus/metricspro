"""Unit: does this store still accept new operational entry?

Index §CORE-94. OWNER DIRECTIVE 2026-12-16 — close two stores, keep tracking their commission,
without expenses or schedule.

Closing a store on the roster already stopped SCHEDULING (`schedule_week_api` reads §CORE-45) and
already kept COMMISSION (a closed store keeps its identity, §ACCOUNT-04). It did not stop ENTRY:
`GET /closing/stores` never read the active flag at all, so a closed store was still offered on the
Daily Closing form, and the write endpoints behind it asked nothing either.

THE CLASS: "this store is closed" is one fact, and every surface that acts on it must ask the same
question. §CORE-45 owns the predicate; this module owns what follows from it for a WRITE.
"""
import pytest

from app.modules.core import roster_visibility as rv
from app.modules.core import store_open_for_entry as soe

HOUSE = "00000000-0000-0000-0000-000000000001"


class TestThePredicateIsNotASecondCopy:
    @pytest.mark.parametrize("flag,expected", [
        (True, True), (False, False), (None, True), ("false", False), ("FALSE", False),
        ("true", True), (0, False), (1, True), ("no", False), ("off", False),
    ])
    def test_it_answers_exactly_what_core_45_answers(self, flag, expected):
        row = {"store_code": "B-1", "is_active": flag}
        assert soe.accepts_entry(row) is expected
        assert soe.accepts_entry(row) is rv.is_active(row), "diverged from the one home"

    def test_a_missing_flag_and_none_are_both_active(self):
        assert soe.accepts_entry({}) is True
        assert soe.accepts_entry(None) is True


class TestTheTwoPosturesThatKeepItFromBeingAnOutage:
    """Both failure directions PERMIT. A write gate that fails closed is a store that cannot file its
    cash with no reason on screen, which is worse than the thing the gate prevents."""

    def test_unknown_is_not_closed(self):
        idx = {"B-103": False}
        assert soe.refusal_for("B-NEVER-SEEN", idx) is None, \
            "a feed spelling, an alias or an onboarding twin is not a closure"

    def test_unreadable_is_not_closed(self):
        assert soe.refusal_for("B-103", {}) is None
        assert soe.refusal_for("B-103", None) is None

    def test_a_blank_code_is_left_to_the_identity_check(self):
        assert soe.refusal_for("", {"B-103": False}) is None
        assert soe.refusal_for(None, {"B-103": False}) is None


class TestTheCodesOwnCaseDoesNotDecideIt:
    @pytest.mark.parametrize("asked", ["B-103", "b-103", " B-103 ", "B-103\n"])
    def test_a_closed_store_is_closed_however_it_is_spelled(self, asked):
        """§CORE-33: `coa._norm_store` only stripped, and a lower-cased code once became a phantom
        store holding $289."""
        assert soe.refusal_for(asked, soe.open_index(_Client(_ROSTER), HOUSE)) is not None

    def test_an_open_store_is_open_however_it_is_spelled(self):
        idx = soe.open_index(_Client(_ROSTER), HOUSE)
        assert soe.refusal_for("b-1115", idx) is None


class TestTheSentence:
    def test_it_names_the_store_the_state_and_the_way_out(self):
        msg = soe.refusal_message("B-103")
        assert "B-103" in msg
        assert "closed" in msg.lower()
        assert "reopen" in msg.lower()

    def test_it_says_commission_is_unaffected(self):
        """The whole point of the directive: a submitter must not read this as "the store is gone"."""
        assert "commission" in soe.refusal_message("B-103").lower()

    def test_it_names_no_person(self):
        """Owner instruction 2026-12-09 — never attribute a declaration to a person by name."""
        assert "owner" not in soe.refusal_message("B-103").lower()

    def test_a_blank_code_still_yields_a_usable_sentence(self):
        assert soe.refusal_message("").startswith("This store is closed")


class TestEveryTenant:
    """Owner directive 2026-10-30 — a feature is not finished until it works for every tenant."""

    def test_one_orgs_closure_never_refuses_anothers_store(self):
        c = _Client(_ROSTER)
        house = soe.open_index(c, HOUSE)
        other = soe.open_index(c, "00000000-0000-0000-0000-0000000000bb")
        assert soe.refusal_for("B-103", house) is not None
        assert soe.refusal_for("B-103", other) is None, "the SAME code is open for the other tenant"

    def test_an_org_with_no_roster_refuses_nothing(self):
        assert soe.open_index(_Client([]), HOUSE) == {}


class TestOneLiveRowMakesAStoreOpen:
    def test_a_stale_duplicate_never_closes_a_live_store(self):
        """§ACCOUNT-04 settled this for identity: a tenant carrying two rows for one code (an
        onboarding import beside the friendly code) must not be closed by the stale one."""
        rows = [{"org_id": HOUSE, "store_code": "B-DUP", "is_active": False},
                {"org_id": HOUSE, "store_code": "B-DUP", "is_active": True}]
        assert soe.open_index(_Client(rows), HOUSE).get("B-DUP") is True
        assert soe.open_index(_Client(list(reversed(rows))), HOUSE).get("B-DUP") is True


_ROSTER = [
    {"org_id": HOUSE, "store_code": "B-1115", "is_active": True},
    {"org_id": HOUSE, "store_code": "B-103", "is_active": False},
    {"org_id": "00000000-0000-0000-0000-0000000000bb", "store_code": "B-103", "is_active": True},
]


class _Client:
    """The smallest client the index needs: schema/table/select/eq/limit/execute."""

    def __init__(self, rows):
        self._rows, self._eq = rows, {}

    def schema(self, _s):
        return self

    def table(self, _t):
        self._eq = {}
        return self

    def select(self, *_a, **_k):
        return self

    def eq(self, col, val):
        self._eq[col] = val
        return self

    def limit(self, *_a):
        return self

    def execute(self):
        out = [r for r in self._rows if all(str(r.get(k)) == str(v) for k, v in self._eq.items())]
        return type("R", (), {"data": out})()
