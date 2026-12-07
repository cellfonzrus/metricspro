"""Unit: "whose person does this route answer about" is asked of the shared one home (§CORE-72).

Added 2026-12-07 by the daily access pass. `route_authority` already answered "does this route ask
WHO IS CALLING" (§CORE-55/§CORE-57); a route can answer that correctly and still hand back a
stranger's row, which is what §STOREOPS-07.65's hours drill-down did and what two closing reads were
doing when this was written. So the second question lives beside the first, over the same AST rows.

PURE: a temporary module directory, no import of the app, no DB, no network.
"""
import os

import pytest

from app.core import route_authority as ra

MODULE = '''
from fastapi import Header

@router.get("/mine")
def mine(employee_name: str = "", authorization: str = Header(default="")):
    _require_own_person(client, org_id, authorization, employee_name)
    return {}

@router.get("/theirs")
def theirs(employee_name: str = "", authorization: str = Header(default="")):
    return {"rows": _read(employee_name)}

@router.get("/nobodys")
def nobodys(store_code: str = ""):
    return {}

@router.post("/file")
def file_one(employee_id: str = "", authorization: str = Header(default="")):
    return {}
'''


@pytest.fixture
def rows(tmp_path):
    (tmp_path / "router.py").write_text(MODULE)
    return ra.classify_routes(str(tmp_path), gates=("_require_own_person",), secret_gates=())


def test_the_rows_carry_the_handlers_own_parameter_names(rows):
    by = {r["key"]: r for r in rows}
    assert "employee_name" in by["GET /theirs"]["params"]
    assert "store_code" in by["GET /nobodys"]["params"]


def test_person_keyed_routes_finds_only_the_routes_that_name_a_person(rows):
    found = {r["key"]: r["person_params"] for r in
             ra.person_keyed_routes(rows, person_params=("employee_name", "employee_id"))}
    assert set(found) == {"GET /mine", "GET /theirs", "POST /file"}
    assert found["POST /file"] == ("employee_id",)


def test_a_read_that_does_not_dereference_the_gate_is_reported(rows):
    open_reads = ra.person_reads_not_gated(rows, person_params=("employee_name",),
                                           gate="_require_own_person", excused={})
    assert [r["key"] for r in open_reads] == ["GET /theirs"]


def test_an_excuse_is_by_name_and_silences_only_that_route(rows):
    open_reads = ra.person_reads_not_gated(rows, person_params=("employee_name",),
                                           gate="_require_own_person",
                                           excused={"GET /theirs": "a reason"})
    assert open_reads == []


def test_a_write_is_not_judged_by_the_read_rule(rows):
    """Writes are §CORE-55's question and are gated by their own map; this predicate must not claim
    them, or one module's read excuse would start forgiving its writes."""
    open_reads = ra.person_reads_not_gated(rows, person_params=("employee_id",),
                                           gate="_require_own_person", excused={})
    assert [r["key"] for r in open_reads] == []


def test_the_vocabulary_is_required_never_defaulted(rows):
    """Owner directive 2026-10-30: a caller that has not said which parameters name a person must
    not be able to answer, because the answer would silently be another module's."""
    with pytest.raises(ValueError):
        ra.person_keyed_routes(rows, person_params=())
    with pytest.raises(ValueError):
        ra.person_reads_not_gated(rows, person_params=("employee_name",), gate="", excused={})
    with pytest.raises(ValueError):
        ra.person_reads_not_gated(rows, person_params=("employee_name",),
                                  gate="_require_own_person", excused=None)


def test_the_closer_pick_message_for_a_caller_nobody_identified_has_one_home():
    """The sentence a 403 and a submit refusal both use lives in the pure rule, so the two faces of
    the gate cannot word it differently."""
    from app.modules.closing import closer_pick as cp
    assert isinstance(cp.NO_CALLER_MESSAGE, str) and len(cp.NO_CALLER_MESSAGE) > 40
    # The trap this exists for: an empty perms dict reads as company-wide, which is right for a role
    # row with no scope recorded and wrong for "we resolved nobody".
    assert cp.may_pick_any({}) is True
