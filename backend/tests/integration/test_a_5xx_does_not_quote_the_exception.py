"""Integration: A 5xx WE CHOSE MAY NOT QUOTE THE EXCEPTION THAT CAUSED IT (§CORE-112, probe run 364).

§CORE-111 named this class in its own report and PINNED it with a passing test. MEASURED on
production commit `ff8ce37`, 2026-12-29, signed in as the tenant admin:

    GET /api/v1/commcalc/payout-schedule/preview?period=' or 1=1--
      -> 500 {"detail":"payout preview failed: ValueError: invalid literal for int() with base 10: 'or'"}
    GET /api/v1/account/liabilities-due?date=' or 1=1--
      -> 500 {"detail":"liabilities-due failed: ValueError: Invalid isoformat string: \"' or 1=1--\""}

while 15 sibling reads sent the same value answered the masked house sentence. Both leaking handlers
compose their own 5xx out of `{type(e).__name__}: {e}`, so they answer INNER of the middleware that
masks a crash — the §CORE-111 shape one question along.

WHAT THIS COVERS THAT THE UNIT TEST CANNOT: the answer a caller actually receives, through the real
app, the real middleware stack and the real route that leaked it — including that the house sentence
arrives with a reference id and that a 5xx the platform WROTE still says what it said.

    python3 -m pytest tests/integration/test_a_5xx_does_not_quote_the_exception.py -q
"""
import pytest

URL = "/api/v1/commcalc/payout-schedule/preview"

# The interpreter's own words for the production input, and a database fact in the same shape.
PARSE_ERROR = ValueError("invalid literal for int() with base 10: 'or'")
TABLE_ERROR = KeyError("could not read commcalc.daily_closing for this org")


@pytest.fixture()
def answer(api_client, monkeypatch):
    """Drive the REAL route whose `except Exception as e: raise HTTPException(500, f"… {type(e).
    __name__}: {e}")` is the production leak. The exception is raised INSIDE that `try` — raising it
    from `sb()` instead would escape unhandled and the middleware would answer, which is the trap
    §CORE-111's own fixture fell into (it would prove §CORE-110 while reporting it proved this)."""
    from app.modules.commcalc import router as cr

    def _go(exc):
        def _boom(*a, **k):
            raise exc
        # `sb()` is called INSIDE the same try and before the engine, and without a key it raises
        # first — the §CORE-111 fixture trap in its other direction: the test would be measuring
        # "supabase_key is required" and reporting it had measured the production exception.
        monkeypatch.setattr(cr, "sb", lambda *a, **k: object())
        monkeypatch.setattr(cr.installment_engine, "compute_installments", _boom)
        return api_client.get(URL, params={"period": "2026-11"},
                              headers={"Authorization": "Bearer t"})
    return _go


def test_the_handler_really_is_the_one_that_answers(answer, monkeypatch):
    """★ THE GUARD ON THIS FILE ITSELF ★ With the fix blinded, the production defect must come back —
    otherwise every assertion below could pass with this fix absent.

    BOTH halves have to be blinded, and that is the measurement this guard really makes: the answer
    path (`quotes_its_cause`, which knows the exception) and the sentence boundary
    (`setup_notice.SYSTEM_INTERNAL`, which knows only the words) each close this instance on their
    own. Two questions, two homes — neither is a spare copy of the other: the boundary cannot see a
    bare `{e}` whose text names nothing it has enumerated, and the answer path cannot see a sentence
    that reaches a caller in a 200 payload."""
    from app.core import setup_notice as sn
    from app.core import upstream_refusal as ur
    monkeypatch.setattr(ur, "quotes_its_cause", lambda exc: False)
    monkeypatch.setattr(sn, "is_system_internal", lambda text: False)
    r = answer(PARSE_ERROR)
    assert r.status_code == 500, r.text
    assert "invalid literal for int" in r.text, "the handler's own message must be what reaches us"


# ── the finding ──────────────────────────────────────────────────────────────────────────────────
def test_the_interpreters_own_message_never_reaches_the_caller(answer):
    r = answer(PARSE_ERROR)
    assert r.status_code == 500, r.text
    for needle in ("invalid literal", "ValueError", "int()", "base 10", "payout preview"):
        assert needle not in r.text, needle


def test_a_table_name_in_the_exception_never_reaches_the_caller(answer):
    r = answer(TABLE_ERROR)
    assert r.status_code == 500, r.text
    for needle in ("daily_closing", "commcalc.", "KeyError"):
        assert needle not in r.text, needle


def test_the_caller_gets_the_same_sentence_an_unhandled_crash_gets(answer):
    detail = answer(PARSE_ERROR).json()["detail"]
    assert detail.startswith("A system error occurred.")
    assert "Reference:" in detail


def test_the_status_the_handler_chose_is_kept(api_client):
    """Only the sentence changes. A handler that chose 503 still answers 503 — the caller must not
    lose the difference between "we crashed" and "this is temporarily unavailable"."""
    import asyncio

    from fastapi import HTTPException

    from app.main import _refusal_before_our_own_5xx
    try:
        try:
            raise PARSE_ERROR
        except ValueError as e:
            raise HTTPException(503, f"rebuild failed: {type(e).__name__}: {e}")
    except HTTPException as chosen:
        # NOT `asyncio.run`: it closes the loop it made and leaves the thread with NO current
        # loop, which breaks every later test in the session that calls `get_event_loop()`
        # (11 of them, measured in CI). Leave a usable loop behind.
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            answer = loop.run_until_complete(
                _refusal_before_our_own_5xx(_FakeRequest(api_client.app), chosen))
        finally:
            loop.close()
            asyncio.set_event_loop(asyncio.new_event_loop())
    assert answer.status_code == 503
    body = answer.body.decode()
    assert "invalid literal" not in body and "A system error occurred." in body


class _FakeRequest:
    """The handler reads only `request.app` and `request.url.path` (for the redaction the failure log
    does). A real TestClient request cannot carry a 503 raised outside a route."""
    def __init__(self, app):
        self.app = app
        self.url = type("U", (), {"path": URL})()
        self.headers = {}
        self.method = "GET"
        self.client = None


# ── ★ NO LOCKOUT ★ ───────────────────────────────────────────────────────────────────────────────
def test_a_4xx_the_platform_chose_is_untouched(api_client):
    """A validation refusal (no `period`) must read exactly as before — this handler may only ever
    reach a 5xx, so a 4xx the platform chose can never be masked."""
    r = api_client.get(URL, headers={"Authorization": "Bearer t"})
    assert r.status_code == 422, r.text
    assert "A system error occurred" not in r.text
    assert "period" in r.text


def test_a_successful_read_is_untouched(api_client, monkeypatch):
    """The route still answers normally when nothing raises."""
    from app.modules.commcalc import router as cr
    monkeypatch.setattr(cr, "sb", lambda *a, **k: object())
    monkeypatch.setattr(cr.installment_engine, "compute_installments",
                        lambda *a, **k: {"rows": [], "total": 0})
    r = api_client.get(URL, params={"period": "2026-11"}, headers={"Authorization": "Bearer t"})
    assert r.status_code == 200, r.text
    assert r.json() == {"rows": [], "total": 0}
