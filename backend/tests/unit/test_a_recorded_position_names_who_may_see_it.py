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
