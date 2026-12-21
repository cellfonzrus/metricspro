"""Integration (§CORE-106): a person-keyed READ must not present the typed id as the person.

Measured on production 2026-12-21 (access probe run 356, rotation module `storeops`) as a tenant
admin, with an employee id the organisation does not hold:

    GET /api/v1/storeops/payroll/actual-hours-detail?employee_id=NOPE-123&start=…&end=…
    -> 200 {"employee_id":"NOPE-123","name":"NOPE-123","pay_rate":0.0,"days":[],
            "total_actual_hours":0, ...}
    GET /api/v1/storeops/payroll-settings/NOPE-123
    -> 200 {"employee_id":"NOPE-123","filing_status":"Single","state":"NY", ...}

Both answered about nobody, under a name the caller had typed. These tests reproduce that through
the REAL app and pin the honest answers: the drill-down keeps answering (it explains a payroll
figure that may be carried under a spelling the roster does not hold — refusing it would be a
lockout) but says `resolved: false` and never names the person, and the settings read refuses with
its own wording rather than inventing a withholding record.
"""
import pytest

ORG = "00000000-0000-0000-0000-000000000001"
TOKEN = "Bearer admin"
ABSENT = "NOPE-123"
KNOWN = "E233"

ROSTER = [{"employee_id": KNOWN, "name": "A Real Person", "pay_rate": 0.0, "is_active": True,
           "id": 42, "home_store": "7710"}]


class _Query:
    def __init__(self, rows=()):
        self._rows = list(rows)
        self._eq = {}

    def eq(self, column, value):
        self._eq[column] = value
        return self

    def __getattr__(self, _name):
        return lambda *a, **k: self

    def execute(self):
        from types import SimpleNamespace
        wanted = self._eq.get("employee_id")
        rows = [r for r in self._rows
                if wanted is None or str(r.get("employee_id")) == str(wanted)]
        return SimpleNamespace(data=rows)


class _Store:
    """Only the roster has rows; every other table is empty, which is the production shape for an
    employee with no punches, no shifts and no saved settings."""

    def table(self, name):
        return _Query(ROSTER if name == "employees" else [])

    def schema(self, _name):
        return self

    def __getattr__(self, _name):
        return lambda *a, **k: _Query()


@pytest.fixture
def signed_in_admin(monkeypatch):
    import app.modules.storeops.router as sr
    monkeypatch.setattr(sr, "sb", lambda: _Store(), raising=False)
    monkeypatch.setattr(sr, "gate_person_rows", lambda *a, **k: True, raising=False)
    monkeypatch.setattr(sr, "_employees_with_pay_fields",
                        lambda org_id, cols, eq=None, **k: [
                            r for r in ROSTER
                            if not eq or str(r.get("employee_id")) == str(eq.get("employee_id"))],
                        raising=False)
    monkeypatch.setattr(sr, "get_supabase", lambda *a, **k: _Store(), raising=False)
    monkeypatch.setattr(sr._payvis, "can_see_pay", lambda *a, **k: True, raising=False)
    return {"Authorization": TOKEN}


DETAIL = "/api/v1/storeops/payroll/actual-hours-detail?employee_id=%s&start=2026-11-01&end=2026-11-02"


def test_the_drilldown_does_not_print_the_typed_id_as_a_name(api_client, signed_in_admin):
    r = api_client.get(DETAIL % ABSENT, headers=signed_in_admin)
    assert r.status_code == 200, r.text[:200]
    body = r.json()
    assert body.get("name") != ABSENT, (
        "the typed id was presented as the person's name: %r" % body.get("name"))
    assert body.get("resolved") is False, (
        "a drill-down about nobody did not say so: %r" % body)


def test_the_drilldown_says_what_it_could_not_do(api_client, signed_in_admin):
    body = api_client.get(DETAIL % ABSENT, headers=signed_in_admin).json()
    limits = body.get("limits") or []
    assert limits, "no limit was stated for an employee id the roster does not hold"
    assert any("employee" in str(x).lower() for x in limits), limits


def test_a_real_person_still_drills_down(api_client, signed_in_admin):
    """★ NO LOCKOUT ★ — the roster's own name is still returned, and `resolved` says so."""
    body = api_client.get(DETAIL % KNOWN, headers=signed_in_admin).json()
    assert body.get("name") == "A Real Person", body
    assert body.get("resolved") is True, body
    assert not (body.get("limits") or []), body


def test_payroll_settings_are_not_invented_for_somebody_who_does_not_exist(
        api_client, signed_in_admin):
    r = api_client.get("/api/v1/storeops/payroll-settings/%s" % ABSENT, headers=signed_in_admin)
    assert r.status_code == 404, (
        "a withholding record was invented for an absent employee: %s %s"
        % (r.status_code, r.text[:200]))
    assert "organisation" in r.text or "employee" in r.text.lower()


def test_payroll_settings_still_answer_for_a_real_person(api_client, signed_in_admin):
    """★ NO LOCKOUT ★ — an employee the org DOES hold, with no settings row saved yet, still gets
    the blank default the screen is built to edit."""
    r = api_client.get("/api/v1/storeops/payroll-settings/%s" % KNOWN, headers=signed_in_admin)
    assert r.status_code == 200, r.text[:200]
    assert r.json().get("employee_id") == KNOWN
