"""Integration: A REFUSAL THE PLATFORM DID NOT MAKE IS NOT REPORTED AS ITS OWN (index §CORE-110).

Through the REAL app, the REAL middleware stack and the REAL route — the only place this class can
be proved, because the defect was never in a handler: it was in what the error-masking middleware
did with an exception it could not place.

Found by access-probe run 362 (2026-12-27, module `approvals`), measured on production:
`GET /api/v1/approvals?status=' or 1=1--` answered `500 "A system error occurred"` 6 times out of 6,
while `?status=abc`, `?status=a'b` and `?status=1=1` all answered 200. One layer down, the data API
had answered the app `APIError {'code': '403', 'message': 'Forbidden', 'details': '<!DOCTYPE html>…'}`
— the hop in FRONT of the store refusing the request, not the store failing.

WHAT THIS COVERS THAT THE UNIT TEST CANNOT (it proves the pure classification):

  • THE ANSWER THE CALLER ACTUALLY GETS is 400 with a sentence that says what happened, not 500.
  • ★ NO LOCKOUT ★ A route whose data API answers normally is untouched, and a GENUINE crash still
    answers 500 with the masked reference — the masking this change reaches into must not weaken.
  • NOTHING INTERNAL REACHES THE CLIENT either way: no markup, no status code, no product name.

    python3 -m pytest tests/integration/test_upstream_refusal_through_the_app.py -q
"""
import pytest

URL = "/api/v1/approvals"
HOUSE = "00000000-0000-0000-0000-000000000001"

EDGE_403 = {"message": "Forbidden", "code": "403", "hint": None,
            "details": "<!DOCTYPE html>\n<html class=\"no-js\" lang=\"en-US\"><title>Access denied"}
EDGE_503 = {"message": "Service Unavailable", "code": "503", "hint": None,
            "details": "<!DOCTYPE html><html><body>origin error"}
REAL_DB_ERROR = {"message": "column approval_requests.nope does not exist", "code": "42703",
                 "details": None, "hint": None}


class _APIError(Exception):
    def __init__(self, d):
        super().__init__(d)
        self.code, self.message = d.get("code"), d.get("message")
        self.details, self.hint = d.get("details"), d.get("hint")


@pytest.fixture()
def signed_in(monkeypatch):
    """A signed-in member, so the router-level gate is satisfied and the HANDLER is reached — the
    only state in which the question this file asks can even arise."""
    from app.modules.storeops import router as S
    monkeypatch.setattr(S, "_require_member", lambda *a, **k: {"org_id": HOUSE, "role": "admin"})
    return {"Authorization": "Bearer t"}


def _raise(payload):
    def _boom(*a, **k):
        raise _APIError(payload)
    return _boom


def _answer(api_client, headers, monkeypatch, payload):
    from app.modules.approvals import engine
    monkeypatch.setattr(engine, "_sb", _raise(payload))
    return api_client.get(URL, headers=headers)


# ── the finding ──────────────────────────────────────────────────────────────────────────────────
def test_an_edge_refusal_is_answered_400_and_not_a_system_error(api_client, signed_in, monkeypatch):
    r = _answer(api_client, signed_in, monkeypatch, EDGE_403)
    assert r.status_code == 400, r.text
    assert "system error" not in r.text.lower()
    assert "could not be used as written" in r.json()["detail"]


def test_an_unreachable_store_is_answered_503(api_client, signed_in, monkeypatch):
    r = _answer(api_client, signed_in, monkeypatch, EDGE_503)
    assert r.status_code == 503, r.text
    assert "temporarily unreachable" in r.json()["detail"]


def test_the_answer_still_carries_a_reference_id_for_triage(api_client, signed_in, monkeypatch):
    r = _answer(api_client, signed_in, monkeypatch, EDGE_403)
    assert "Reference:" in r.json()["detail"]


def test_nothing_internal_reaches_the_client(api_client, signed_in, monkeypatch):
    body = _answer(api_client, signed_in, monkeypatch, EDGE_403).text.lower()
    for needle in ("doctype", "<html", "access denied", "403", "forbidden", "postgrest",
                   "supabase", "traceback", "approval_requests"):
        assert needle not in body, needle


# ── ★ NO LOCKOUT ★ the masking this reaches into must not weaken ─────────────────────────────────
def test_a_genuine_crash_still_answers_a_masked_500(api_client, signed_in, monkeypatch):
    r = _answer(api_client, signed_in, monkeypatch, REAL_DB_ERROR)
    assert r.status_code == 500, r.text
    assert "A system error occurred" in r.json()["detail"]
    assert "approval_requests" not in r.text


def test_a_non_database_crash_still_answers_a_masked_500(api_client, signed_in, monkeypatch):
    from app.modules.approvals import engine

    def _boom(*a, **k):
        raise ValueError("boom")
    monkeypatch.setattr(engine, "_sb", _boom)
    r = api_client.get(URL, headers=signed_in)
    assert r.status_code == 500 and "A system error occurred" in r.json()["detail"]
    assert "boom" not in r.text


def test_the_route_is_untouched_when_the_data_api_answers(api_client, signed_in, monkeypatch,
                                                          fake_supabase):
    from app.modules.approvals import engine
    monkeypatch.setattr(engine, "_sb", lambda: fake_supabase.schema("storeops"))
    monkeypatch.setattr(engine, "_scope_keyset", lambda *a, **k: None)
    fake_supabase.seed("storeops.approval_requests", [])
    r = api_client.get(URL, headers=signed_in)
    assert r.status_code == 200, r.text
    assert r.json()["approvals"] == []
