"""§CORE-108 — a recorded position is disclosed to a caller who may see it, never to whoever reached
the read. Unit tests for the pure half of `app/core/location_disclosure.py`.

WRITTEN BEFORE THE CODE (project rule 2026-10-28). Measured on production 2026-12-22 by the access
probe's blast-radius sweep (run 357): `GET /storeops/timeclock/list` published 384 KB of punch rows
carrying non-null `gps_lat` / `gps_lng` / `gps_accuracy_m` and their clock-out twins, and
`GET /marketing/events/{event_id}` publishes `marketing_event_checkin` rows whole — while the
redactor built for exactly this question had ONE caller, in `storevisit`.
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from app.core import location_disclosure as ld            # noqa: E402
from app.modules.core import geo_retention as gr          # noqa: E402


def _punch(**over):
    row = {"employee_id": "E297", "work_date": "2026-12-01", "hours": 8,
           "gps_lat": 40.65, "gps_lng": -73.95, "gps_accuracy_m": 12,
           "clock_out_gps_lat": 40.66, "clock_out_gps_lng": -73.96,
           "clock_out_gps_accuracy_m": 9,
           "clock_in_geo_decision": "inside", "clock_in_geo_distance_m": 14}
    row.update(over)
    return row


# ── the columns come from the registry, never from a copy ────────────────────────────────────────
def test_fix_columns_are_read_from_the_registry():
    for entry in gr.LOCATION_RELATIONS:
        assert ld.fix_columns(entry["relation"]) == gr.fix_columns_for(entry)


def test_an_unregistered_relation_is_refused_not_published():
    with pytest.raises(LookupError):
        ld.fix_columns("storeops.some_table_nobody_registered")
    with pytest.raises(LookupError):
        ld.visible_rows("storeops.some_table_nobody_registered", [{}],
                        may_see_all=False, own_employee_ids=frozenset(), employee_field=None)


# ── the redaction itself ─────────────────────────────────────────────────────────────────────────
def test_a_caller_who_may_see_all_gets_the_row_unchanged():
    rows = [_punch()]
    out = ld.visible_rows("storeops.timelog", rows, may_see_all=True,
                          own_employee_ids=frozenset(), employee_field="employee_id")
    assert out == rows


def test_a_caller_who_may_not_see_loses_every_coordinate_and_keeps_the_verdict():
    out = ld.visible_rows("storeops.timelog", [_punch()], may_see_all=False,
                          own_employee_ids=frozenset(), employee_field="employee_id")[0]
    for col in ld.fix_columns("storeops.timelog"):
        assert out[col] is None, col
    assert out["clock_in_geo_decision"] == "inside"
    assert out["clock_in_geo_distance_m"] == 14
    assert out["hours"] == 8


def test_the_caller_still_sees_their_own_position():
    """§23.5's transparency promise — a person may always read back what was recorded about them."""
    out = ld.visible_rows("storeops.timelog", [_punch(), _punch(employee_id="E298")],
                          may_see_all=False, own_employee_ids=frozenset({"E297"}),
                          employee_field="employee_id")
    assert out[0]["gps_lat"] == 40.65
    assert out[1]["gps_lat"] is None


def test_no_employee_field_means_no_row_belongs_to_the_caller():
    """`store_visits` carries no employee id, and a visit is not read back by its own subject here —
    so the field is stated as absent rather than guessed at."""
    out = ld.visible_rows("storeops.store_visits",
                          [{"check_in_lat": 1.0, "check_in_lng": 2.0, "check_in_accuracy": 3,
                            "check_in_geo_decision": "inside"}],
                          may_see_all=False, own_employee_ids=frozenset({"E297"}),
                          employee_field=None)[0]
    assert out["check_in_lat"] is None and out["check_in_lng"] is None
    assert out["check_in_geo_decision"] == "inside"


def test_the_input_rows_are_not_mutated():
    rows = [_punch()]
    ld.visible_rows("storeops.timelog", rows, may_see_all=False,
                    own_employee_ids=frozenset(), employee_field="employee_id")
    assert rows[0]["gps_lat"] == 40.65


def test_junk_rows_never_raise():
    assert ld.visible_rows("storeops.timelog", None, may_see_all=False,
                           own_employee_ids=frozenset(), employee_field="employee_id") == []
    out = ld.visible_rows("storeops.timelog", [{}, {"employee_id": None}], may_see_all=False,
                          own_employee_ids=frozenset(), employee_field="employee_id")
    assert len(out) == 2


# ── no argument may default: a disclosure decision nobody made is not a decision ─────────────────
def test_every_disclosure_argument_must_be_stated():
    import inspect
    sig = inspect.signature(ld.visible_rows)
    for name in ("may_see_all", "own_employee_ids", "employee_field"):
        p = sig.parameters[name]
        assert p.kind is inspect.Parameter.KEYWORD_ONLY, name
        assert p.default is inspect.Parameter.empty, name


# ── the manager test may only read what its identity query selects (the 2026-12-22 lockout) ──────
def test_the_manager_test_reads_only_columns_the_identity_query_selects():
    """MEASURED AGAINST THE DEPLOY: the predicate compared `au["org_id"]` and the query selects
    `role,employee_id,market,store_code,store_codes` — so it answered "another tenant" for EVERY
    caller and the Time Clock list blanked a manager's own map link. A hand-built double cannot see
    this (it carries whatever keys the test typed), so the test is asked of the two trees."""
    import ast
    import inspect

    from app.modules.storeops import router as sr

    selected = set()
    for node in ast.walk(ast.parse(inspect.getsource(sr._caller_app_user))):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr == "select"):
            for arg in node.args:
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                    selected |= {c.strip() for c in arg.value.split(",") if c.strip()}
    assert selected, "the identity query's selected columns could not be read"

    read = set()
    for node in ast.walk(ast.parse(inspect.getsource(ld.caller_may_see_fixes))):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr == "get" and isinstance(node.func.value, ast.Name)
                and node.func.value.id == "au" and node.args
                and isinstance(node.args[0], ast.Constant)):
            read.add(node.args[0].value)
    assert read, "the predicate reads nothing off the identity row"
    assert read <= selected, (
        "the manager test reads %s, which the identity query does not select (%s) — a check that "
        "cannot pass is a lockout, not a strict gate" % (sorted(read - selected), sorted(selected)))


def test_a_manager_shaped_identity_row_is_not_refused(monkeypatch):
    """★ NO LOCKOUT ★ — a row carrying exactly the columns the query selects must still read as a
    manager when the role is not self-scoped."""
    from app.modules.storeops import router as sr
    monkeypatch.setattr(sr, "_caller_app_user",
                        lambda *a, **k: {"org_id": "00000000-0000-0000-0000-000000000001",
                                         "role": "admin", "employee_id": "E233", "market": "NYC",
                                         "store_code": "B-103", "store_codes": None},
                        raising=True)
    monkeypatch.setattr(sr, "role_is_self_scoped", lambda *a, **k: False, raising=True)
    assert ld.caller_may_see_fixes("Bearer t", "00000000-0000-0000-0000-000000000001") is True


def test_a_self_scoped_role_is_still_not_a_manager(monkeypatch):
    from app.modules.storeops import router as sr
    monkeypatch.setattr(sr, "_caller_app_user",
                        lambda *a, **k: {"org_id": "00000000-0000-0000-0000-000000000001",
                                         "role": "sales_rep"}, raising=True)
    monkeypatch.setattr(sr, "role_is_self_scoped", lambda *a, **k: True, raising=True)
    assert ld.caller_may_see_fixes("Bearer t", "00000000-0000-0000-0000-000000000001") is False


def test_a_manager_of_another_org_is_refused_this_orgs_coordinates(monkeypatch):
    """§CORE-72 — identity comes from the TOKEN, never from the request. The production read is
    org-bound, so this shape cannot arise there; a hand-built row (a double, or a future caller that
    shapes its own) must still be refused, which is why the key is SELECTED rather than dropped."""
    from app.modules.storeops import router as sr
    monkeypatch.setattr(sr, "_caller_app_user",
                        lambda *a, **k: {"org_id": "ba084e25-0000-0000-0000-000000000000",
                                         "role": "district_manager", "employee_id": "L900"},
                        raising=True)
    monkeypatch.setattr(sr, "role_is_self_scoped", lambda *a, **k: False, raising=True)
    assert ld.caller_may_see_fixes("Bearer t", "00000000-0000-0000-0000-000000000001") is False


def test_the_identity_query_selects_the_org_it_is_filtered_on():
    """The cure for the lockout was to make the row carry the org, not to stop asking for it."""
    import ast
    import inspect

    from app.modules.storeops import router as sr
    tree = ast.parse(inspect.getsource(sr._caller_app_user))
    selected, filtered = set(), set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if node.func.attr == "select":
                for arg in node.args:
                    if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                        selected |= {c.strip() for c in arg.value.split(",") if c.strip()}
            if node.func.attr == "eq" and node.args and isinstance(node.args[0], ast.Constant):
                filtered.add(node.args[0].value)
    assert "org_id" in filtered, "the identity read is no longer org-bound"
    assert "org_id" in selected, "the identity read filters on an org it does not select"
