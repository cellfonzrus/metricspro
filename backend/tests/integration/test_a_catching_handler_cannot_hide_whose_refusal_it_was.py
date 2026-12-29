"""Integration: A CATCHING HANDLER CANNOT HIDE WHOSE REFUSAL IT WAS (index §CORE-111, probe run 363).

§CORE-110's sibling, measured on production commit `e539afe` on 2026-12-28 as the tenant admin:

    GET /api/v1/asset/po?status=' or 1=1--
      -> 500 {"detail": "{'message': 'Forbidden', 'code': '403', 'hint': None,
                         'details': '<!DOCTYPE html> … Attention Required! | Cloudflare …'}"}
    GET /api/v1/asset/summary?store=' or 1=1--
      -> 400 "That request could not be used as written…"        (§CORE-110, working)

Four sibling asset reads answered honestly and this one did not, because `list_pos` catches the
exception ITSELF (`except Exception as e: … raise HTTPException(500, str(e))`) and so never reaches
the HardeningMiddleware that asks the one home. 24 filtered reads across 6 modules behaved that way;
11 echoed the upstream markup into `detail`.

WHAT THIS COVERS THAT THE UNIT TEST CANNOT: the answer a caller actually receives from a route that
catches its own exception, through the real app and the real middleware stack — and that nothing the
handler chose to put in its own message travels out of it.

    python3 -m pytest tests/integration/test_a_catching_handler_cannot_hide_whose_refusal_it_was.py -q
"""
import pytest

HOUSE = "00000000-0000-0000-0000-000000000001"
URL = "/api/v1/asset/po"

EDGE_403 = {"message": "Forbidden", "code": "403", "hint": None,
            "details": "<!DOCTYPE html>\n<title>Attention Required! | Cloudflare</title>"}
EDGE_503 = {"message": "Service Unavailable", "code": "503", "hint": None,
            "details": "<!DOCTYPE html><html><body>origin error"}
# A genuine data-API answer ABOUT DATA. Deliberately NOT a missing-relation code: `list_pos` maps
# those to its own 200 "feature isn't switched on" notice (the `setup-notice-hides-db-errors` class,
# named here and untouched — this change may not quietly restate another boundary's answer).
REAL_DB_ERROR = {"message": 'duplicate key value violates unique constraint', "code": "23505",
                 "details": None, "hint": None}


class _APIError(Exception):
    def __init__(self, d):
        super().__init__(d)
        self.code, self.message = d.get("code"), d.get("message")
        self.details, self.hint = d.get("details"), d.get("hint")


class _RaisingQuery:
    """A query builder that accepts the whole chain and refuses at `.execute()` — which is where the
    data API answers, and the ONLY place inside `list_pos`' own `try` block. Raising from `sb()`
    instead would escape before the handler could catch it, and the test would prove §CORE-110 over
    again while reporting that it had proved this."""
    def __init__(self, payload):
        self._payload = payload

    def __getattr__(self, _name):
        return lambda *a, **k: self

    def execute(self):
        if isinstance(self._payload, dict):
            raise _APIError(self._payload)
        raise self._payload


@pytest.fixture()
def answer(api_client, monkeypatch):
    """Drive the REAL route whose own `except Exception as e: raise HTTPException(500, str(e))` was
    the hiding place. Asserted below: the exception really is caught THERE, not by the middleware."""
    from app.modules.asset import purchase_orders as po

    def _go(payload):
        monkeypatch.setattr(po, "sb", lambda *a, **k: _RaisingQuery(payload))
        return api_client.get(URL, headers={"Authorization": "Bearer t"})
    return _go


def test_the_handler_really_is_the_one_that_catches_it(answer, monkeypatch):
    """★ THE GUARD ON THIS FILE ITSELF ★ If the exception escaped `list_pos` unhandled it would be
    §CORE-110's middleware answering and every assertion below would pass without this fix existing.
    Prove the handler's own `except` runs: with the one home blinded, the answer is the handler's own
    500 carrying `str(e)` — the production defect, reproduced here."""
    from app.core import upstream_refusal as ur
    monkeypatch.setattr(ur, "classify", lambda exc: None)
    # §CORE-112 added the SECOND half of this answer — a 5xx whose detail quotes its own cause is
    # masked even when nobody refused anything upstream — so blinding `classify` alone no longer
    # reproduces the defect, and leaving it blinded alone would make this guard pass vacuously.
    monkeypatch.setattr(ur, "quotes_its_cause", lambda exc: False)
    r = answer(EDGE_403)
    assert r.status_code == 500, r.text
    assert "Cloudflare" in r.text, "the handler, not the middleware, must be the one answering"


# ── the finding ──────────────────────────────────────────────────────────────────────────────────
def test_the_refusal_is_answered_400_through_a_handler_that_caught_it(answer):
    r = answer(EDGE_403)
    assert r.status_code == 400, r.text
    assert "could not be used as written" in r.json()["detail"]


def test_an_unreachable_store_is_answered_503_through_the_same_handler(answer):
    r = answer(EDGE_503)
    assert r.status_code == 503, r.text
    assert "temporarily unreachable" in r.json()["detail"]


def test_the_upstream_body_the_handler_copied_never_reaches_the_client(answer):
    """`raise HTTPException(500, str(e))` put the whole page in `detail`. It must not travel."""
    body = answer(EDGE_403).text.lower()
    for needle in ("doctype", "<html", "<title", "cloudflare", "attention required", "forbidden",
                   "403", "postgrest", "supabase", "traceback", "purchase_order"):
        assert needle not in body, needle


def test_the_answer_still_carries_a_reference_id_for_triage(answer):
    assert "Reference:" in answer(EDGE_403).json()["detail"]


# ── ★ NO LOCKOUT ★ nothing that answers today stops answering ────────────────────────────────────
def test_a_genuine_data_api_error_still_answers_the_handlers_own_500(answer):
    """The mirror direction: the store ANSWERING about data is ours, and reads exactly as before."""
    r = answer(REAL_DB_ERROR)
    assert r.status_code == 500, r.text
    assert "could not be used as written" not in r.text


def test_a_plain_crash_in_the_handler_no_longer_hands_over_its_own_text(answer):
    """★ THE PIN THIS FILE LEFT, NOW RESOLVED (§CORE-112, probe run 364) ★ It used to assert that
    `raise HTTPException(500, str(e))` still handed the caller the exception's own text for EVERY
    exception — true on 2026-12-28, measured again on 2026-12-29 as
    `"payout preview failed: ValueError: invalid literal for int() with base 10: 'or'"`. A 5xx whose
    detail QUOTES its own cause is now the house sentence plus a reference, from the same mint an
    unhandled crash uses; a 5xx the platform WROTE is untouched (see the next test)."""
    r = answer(ValueError("could not read daily_closing for org 0000-0001"))
    assert r.status_code == 500, r.text
    assert "daily_closing" not in r.text
    assert "A system error occurred." in r.json()["detail"] and "Reference:" in r.json()["detail"]


def test_a_5xx_sentence_the_platform_wrote_is_untouched(api_client, monkeypatch):
    """★ NO LOCKOUT ★ The mirror direction: a 5xx the platform composed itself — no `{e}` in it —
    still says exactly what it said, because nothing in it quotes the exception that caused it."""
    import fastapi

    from app.core import upstream_refusal as ur
    try:
        try:
            raise RuntimeError("Invalid isoformat string: '2026-13-99'")
        except RuntimeError:
            # RAISED inside the except, so `__context__` really is attached — the same shape the
            # leaking handlers have. The only difference is that this sentence is OURS.
            raise fastapi.HTTPException(503, "The nightly rebuild is still running. Try again shortly.")
    except fastapi.HTTPException as chosen:
        assert chosen.__context__ is not None, "the fixture must build the real cause chain"
        assert ur.quotes_its_cause(chosen) is False
        assert ur.classify(chosen) is None


def test_a_4xx_the_platform_chose_is_untouched(api_client):
    """The gate's own refusals must read exactly as before — this handler may only reach 5xx."""
    r = api_client.get("/api/v1/asset/po/not-a-po")
    assert r.status_code in (401, 403, 404, 422), r.text
    if r.status_code == 404 and r.headers.get("content-type", "").startswith("application/json"):
        assert "could not be used as written" not in r.text
