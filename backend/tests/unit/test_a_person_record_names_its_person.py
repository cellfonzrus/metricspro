"""Unit (§CORE-106): the one home that answers "does this organisation hold this person".

Pins the three properties the fix rests on — the predicate is TOTAL, the identification never
invents a name, and the raiser carries the route's own wording so the refusal is no oracle.
"""
import pytest

from app.core import person_in_org as person

ROSTER = [{"employee_id": "E233", "name": "A Real Person"},
          {"employee_id": "E297", "name": "Another Person"}]


def test_a_roster_hit_is_the_rosters_own_name():
    found = person.identify(ROSTER, "E233")
    assert found == {"resolved": True, "employee_id": "E233", "name": "A Real Person"}


def test_an_absent_id_is_never_given_a_name():
    found = person.identify(ROSTER, "NOPE-123")
    assert found["resolved"] is False
    assert found["name"] is None, "the typed id must never come back as the person's name"
    assert found["employee_id"] == "NOPE-123"


def test_there_is_no_argument_that_can_make_the_typed_id_the_name():
    """The shape of the fix removes the fallback rather than defaulting it — a `fallback=` parameter
    is exactly how `name = emp.get("name") or variant_name or employee_id` came to exist."""
    import inspect
    params = set(inspect.signature(person.identify).parameters)
    assert not (params & {"fallback", "default", "default_name", "or_id"}), params


def test_a_roster_row_with_no_name_resolves_without_inventing_one():
    found = person.identify([{"employee_id": "E9", "name": ""}], "E9")
    assert found["resolved"] is True and found["name"] is None


def test_the_id_is_compared_stripped_and_never_case_folded():
    assert person.holds([{"employee_id": " E233 "}], "E233") is True
    assert person.holds([{"employee_id": "e233"}], "E233") is False


@pytest.mark.parametrize("rows", [None, (), [], [None], ["E233"], [{"name": "x"}], 7, "E233"])
def test_the_predicate_is_total_on_any_input(rows):
    """A predicate that throws while deciding whether to refuse is the defect this closes."""
    assert person.holds(rows, "E233") in (True, False)
    out = person.identify(rows, "E233")
    assert set(out) == {"resolved", "employee_id", "name"}


def test_rows_that_carry_no_id_column_are_not_evidence_of_the_person():
    """A caller that selected the wrong column must find out, not pass vacuously."""
    assert person.holds([{"name": "A Real Person"}], "E233") is False


def test_an_empty_id_names_nobody():
    for blank in ("", "   ", None):
        assert person.holds(ROSTER, blank) is False
        assert person.identify(ROSTER, blank)["resolved"] is False


def test_the_raiser_uses_the_routes_own_words_and_status():
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as e:
        person.refuse_if_unidentified(ROSTER, "NOPE-123", "Unknown employee.", status=400)
    assert e.value.status_code == 400 and e.value.detail == "Unknown employee."


def test_the_raiser_has_no_house_sentence_of_its_own():
    """`detail` is REQUIRED. A default sentence here would make every route's refusal identical and
    tell a caller which surfaces were wired — and it would be wrong wherever a route already had
    its own wording."""
    import inspect
    detail = inspect.signature(person.refuse_if_unidentified).parameters["detail"]
    assert detail.default is inspect.Parameter.empty


def test_the_raiser_returns_the_person_it_just_proved():
    assert person.refuse_if_unidentified(ROSTER, "E297", "x")["name"] == "Another Person"
