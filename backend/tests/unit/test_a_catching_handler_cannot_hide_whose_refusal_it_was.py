"""Unit: A CATCHING HANDLER CANNOT HIDE WHOSE REFUSAL IT WAS (index §CORE-111, access-probe run 363).

§CORE-110 put "whose refusal was this" in ONE home and asked it from the global exception middleware.
A handler that catches the exception ITSELF and raises its own `HTTPException(500, str(e))` never
reaches that middleware, so the one home is never asked — and because the detail is `str(e)`, the
upstream control's own body travels back to the caller.

    MEASURED ON PRODUCTION commit e539afe (2026-12-28), as the tenant admin:
        GET /api/v1/asset/po?status=' or 1=1--
          -> 500 {"detail":"{'message': 'Forbidden', 'code': '403', 'hint': None,
                             'details': '<!DOCTYPE html> … Attention Required! | Cloudflare …'}"}
    while four sibling asset reads answered §CORE-110's honest 400 for the same input.

★ THE CLASS: a one home reached only from the outermost frame is not wired to the callers that
catch. ★ The wiring is the CAUSE CHAIN: `raise X` inside an `except` block sets `__context__` (and
`raise X from e` sets `__cause__`), so the original refusal is still attached to whatever the
handler raised. The one home follows it; no handler is edited, and no second classifier appears.

    python3 -m pytest tests/unit/test_a_catching_handler_cannot_hide_whose_refusal_it_was.py -q
"""
from app.core import upstream_refusal as ur


class _APIError(Exception):
    def __init__(self, d):
        super().__init__(d)
        self.code = d.get("code")
        self.message = d.get("message")
        self.details = d.get("details")
        self.hint = d.get("hint")


EDGE = {"message": "Forbidden", "code": "403", "hint": None,
        "details": "<!DOCTYPE html>\n<title>Attention Required! | Cloudflare</title>"}


def _wrapped(detail, *, explicit=False):
    """What a catching handler actually produces: an exception raised INSIDE an except block."""
    try:
        raise _APIError(EDGE)
    except _APIError as e:
        try:
            if explicit:
                raise RuntimeError(detail) from e
            raise RuntimeError(detail)
        except RuntimeError as wrapper:
            return wrapper


# ── the measured instance ────────────────────────────────────────────────────────────────────────
def test_the_refusal_is_found_through_an_implicit_context():
    """`raise HTTPException(500, str(e))` inside `except` — /asset/po's exact shape."""
    v = ur.classify(_wrapped(str(EDGE)))
    assert v is not None, "the refusal is still attached as __context__"
    assert v["status"] == 400
    assert v["category"] == ur.REFUSED
    assert v["upstream_status"] == 403


def test_the_refusal_is_found_through_an_explicit_cause():
    v = ur.classify(_wrapped("could not read daily_closing", explicit=True))
    assert v is not None and v["status"] == 400


def test_the_answer_never_carries_the_upstream_body():
    """The whole point of the second half: the caller is told what happened, not shown the page."""
    v = ur.classify(_wrapped(str(EDGE)))
    assert "Cloudflare" not in v["detail"] and "DOCTYPE" not in v["detail"]
    assert v["detail"] == ur.SENTENCES[ur.REFUSED]


# ── the mirror direction: ours stays ours ────────────────────────────────────────────────────────
def test_a_genuine_crash_wrapped_by_a_handler_is_still_ours():
    try:
        raise KeyError("store_code")
    except KeyError:
        try:
            raise RuntimeError("could not read daily_closing")
        except RuntimeError as wrapper:
            assert ur.classify(wrapper) is None


def test_a_data_api_answering_about_data_is_still_ours_through_the_chain():
    try:
        raise _APIError({"code": "42703", "message": 'column "x" does not exist', "details": None})
    except _APIError:
        try:
            raise RuntimeError("boom")
        except RuntimeError as wrapper:
            assert ur.classify(wrapper) is None


def test_a_bare_exception_is_unchanged():
    assert ur.classify(RuntimeError("boom")) is None
    assert ur.classify(None) is None


def test_the_chain_walk_is_bounded_and_survives_a_cycle():
    a, b = RuntimeError("a"), RuntimeError("b")
    a.__context__ = b
    b.__context__ = a                       # a cycle must not hang or raise
    assert ur.classify(a) is None
