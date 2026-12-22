"""Integration (§CORE-108): every read of a stored position asks who may see it.

Measured on production 2026-12-22 (access probe run 357, rotation module `storevisit`, whose own
door measured sound) as a tenant admin:

    GET /api/v1/storeops/timeclock/list?start=2026-12-01&end=2026-12-22
    -> 200, 384,430 bytes, non-null gps_lat / gps_lng / gps_accuracy_m and their clock-out twins

and, code-proved on the same run, `GET /api/v1/marketing/events/{event_id}` returned
`core.marketing_event_checkin` rows whole — `check_in_lat` / `_lng` / `_accuracy` included — while
taking no `authorization` parameter at all, so it could not have asked.

These tests drive the REAL app and pin both directions: a positively identified manager still gets
every coordinate (★ NO LOCKOUT ★), and a caller who is not one gets the verdict and the distance —
exactly what the retention sweep leaves behind — with the coordinates blanked.
"""
from types import SimpleNamespace

import pytest

ORG = "00000000-0000-0000-0000-000000000001"
PUNCH = {"id": "p1", "employee_id": "E297", "employee_name": "A Rep", "work_date": "2026-12-01",
         "store_code": "7710", "clock_in": "2026-12-01T09:00:00Z", "clock_out": "2026-12-01T17:00:00Z",
         "hours": 8, "gps_lat": 40.65, "gps_lng": -73.95, "gps_accuracy_m": 12,
         "clock_out_gps_lat": 40.66, "clock_out_gps_lng": -73.96, "clock_out_gps_accuracy_m": 9,
         "clock_in_geo_decision": "inside", "clock_in_geo_distance_m": 14}
CHECKIN = {"id": "c1", "event_id": "ev1", "employee_id": "E297", "employee_name": "A Rep",
           "checked_in_at": "2026-12-01T10:00:00Z", "check_in_lat": 41.88, "check_in_lng": -87.63,
           "check_in_accuracy": 8, "distance_m": 21, "decision": "inside",
           "purge_after_date": "2027-05-30"}
VISIT = {"id": "v1", "org_id": ORG, "store_code": "7710", "status": "submitted",
         "check_in_lat": 40.7, "check_in_lng": -73.9, "check_in_accuracy": 11,
         "check_in_geo_decision": "inside", "check_in_geo_distance_m": 18}

COORDS = {"timelog": ("gps_lat", "gps_lng", "gps_accuracy_m", "clock_out_gps_lat",
                      "clock_out_gps_lng", "clock_out_gps_accuracy_m"),
          "checkin": ("check_in_lat", "check_in_lng", "check_in_accuracy")}


class _Q:
    def __init__(self, rows=()):
        self._rows = list(rows)

    def __getattr__(self, _n):
        return lambda *a, **k: self

    def execute(self):
        return SimpleNamespace(data=list(self._rows))


class _Store:
    def __init__(self, by_table):
        self._by = by_table

    def table(self, name):
        return _Q(self._by.get(name, []))

    def schema(self, _n):
        return self

    def __getattr__(self, _n):
        return lambda *a, **k: _Q()


def _as(monkeypatch, *, manager, employee_id="E999"):
    """Make the one home answer as a manager, or as somebody who is not one."""
    from app.core import location_disclosure as ld
    monkeypatch.setattr(ld, "caller_may_see_fixes", lambda *a, **k: manager, raising=True)
    monkeypatch.setattr(ld, "caller_own_employee_ids",
                        lambda *a, **k: frozenset({employee_id}), raising=True)


@pytest.fixture
def punches(monkeypatch):
    import app.modules.storeops.router as sr
    store = _Store({"timelog": [PUNCH]})
    monkeypatch.setattr(sr, "sb", lambda: store, raising=False)
    monkeypatch.setattr(sr, "schedule_emp_ids", lambda *a, **k: None, raising=False)
    monkeypatch.setattr(sr, "scope_emp_ids", lambda *a, **k: None, raising=False)
    monkeypatch.setattr(sr, "caller_scope", lambda *a, **k: None, raising=False)
    return {"Authorization": "Bearer t"}


LIST = "/api/v1/storeops/timeclock/list?start=2026-12-01&end=2026-12-02"


def test_a_manager_still_sees_the_punch_coordinates(api_client, punches, monkeypatch):
    """★ NO LOCKOUT ★ — the Time Clock screen's map link is a manager's to follow."""
    _as(monkeypatch, manager=True)
    rows = api_client.get(LIST, headers=punches).json()
    assert rows and rows[0]["gps_lat"] == 40.65, rows


def test_a_caller_who_is_not_a_manager_gets_no_coordinates(api_client, punches, monkeypatch):
    _as(monkeypatch, manager=False)
    rows = api_client.get(LIST, headers=punches).json()
    assert rows, rows
    for col in COORDS["timelog"]:
        assert rows[0][col] is None, "%s was published to a non-manager: %r" % (col, rows[0][col])


def test_the_verdict_and_the_distance_survive_the_redaction(api_client, punches, monkeypatch):
    """What a redacted read keeps is exactly what a PURGE keeps, so no flag or report moves."""
    _as(monkeypatch, manager=False)
    row = api_client.get(LIST, headers=punches).json()[0]
    assert row["clock_in_geo_decision"] == "inside"
    assert row["clock_in_geo_distance_m"] == 14
    assert row["hours"] == 8 and row["employee_id"] == "E297"


def test_a_person_reads_their_own_position_back(api_client, punches, monkeypatch):
    """§23.5's transparency promise, through the real route."""
    _as(monkeypatch, manager=False, employee_id="E297")
    row = api_client.get(LIST, headers=punches).json()[0]
    assert row["gps_lat"] == 40.65, row


@pytest.fixture
def event(monkeypatch):
    import app.modules.marketing.router as mr
    store = _Store({"marketing_event_checkin": [CHECKIN]})
    monkeypatch.setattr(mr, "sb", lambda: store, raising=False)
    monkeypatch.setattr(mr, "_event", lambda *a, **k: {"id": "ev1", "org_id": ORG,
                                                       "status": "planned", "title": "An event"},
                        raising=False)
    monkeypatch.setattr(mr, "_child_rows", lambda *a, **k: [], raising=False)
    monkeypatch.setattr(mr, "_event_store_codes", lambda *a, **k: [], raising=False)
    return {"Authorization": "Bearer t"}


def test_an_event_check_in_keeps_its_coordinates_from_a_non_manager(api_client, event, monkeypatch):
    _as(monkeypatch, manager=False)
    r = api_client.get("/api/v1/marketing/events/ev1", headers=event)
    assert r.status_code == 200, r.text[:200]
    row = (r.json().get("checkins") or [{}])[0]
    for col in COORDS["checkin"]:
        assert row.get(col) is None, "%s was published to a non-manager: %r" % (col, row.get(col))
    # the screen's own columns are untouched
    assert row.get("decision") == "inside" and row.get("distance_m") == 21
    assert row.get("purge_after_date") == "2027-05-30"


def test_an_event_check_in_still_reaches_a_manager(api_client, event, monkeypatch):
    """★ NO LOCKOUT ★"""
    _as(monkeypatch, manager=True)
    row = (api_client.get("/api/v1/marketing/events/ev1", headers=event).json()["checkins"])[0]
    assert row["check_in_lat"] == 41.88


@pytest.fixture
def visits(monkeypatch):
    import app.modules.storevisit.router as vr
    store = _Store({"store_visits": [VISIT]})
    monkeypatch.setattr(vr, "sb", lambda: store, raising=False)
    return {"Authorization": "Bearer t"}


def test_the_visit_list_behaviour_is_unchanged(api_client, visits, monkeypatch):
    """The module this run probed keeps exactly the answers it already gave, through the one home."""
    _as(monkeypatch, manager=False)
    rows = api_client.get("/api/v1/storevisit/visits", headers=visits).json()
    assert rows and rows[0]["check_in_lat"] is None
    assert rows[0]["check_in_geo_decision"] == "inside"
    _as(monkeypatch, manager=True)
    rows = api_client.get("/api/v1/storevisit/visits", headers=visits).json()
    assert rows[0]["check_in_lat"] == 40.7
