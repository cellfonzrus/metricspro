"""UPSTREAM REFUSAL — the ONE home for "whose refusal was this" (access-probe run 362, index §CORE-110).

★ THE MEASUREMENT THAT FOUND IT (2026-12-27, module `approvals`, as the tenant admin). ★

    GET /api/v1/approvals?status=pending            -> 200
    GET /api/v1/approvals?status=abc                -> 200  {"approvals":[], ...}
    GET /api/v1/approvals?status=a'b                -> 200
    GET /api/v1/approvals?status=1%3D1              -> 200
    GET /api/v1/approvals?status=' or 1=1--         -> 500  "A system error occurred. Reference: …"

Deterministic, 6 of 6. Reproduced one layer down, in-process against the same production project:

    sb.table("approval_requests").eq("status", "' or 1=1--")
      -> APIError {'message': 'Forbidden', 'code': '403', 'details': '<!DOCTYPE html> …'}

So the refusal is **not ours and not the database's**. `status` is a text column that can store that
string perfectly well; nothing in `stored_id.can_name_a_stored_row` (§CORE-71) can ever answer here,
because the value IS storable. The request was stopped by an edge control sitting in FRONT of the
data API, which answered a 403 HTML page — and the platform, catching an exception it could not
place, reported somebody else's refusal as its OWN crash: a masked 500, and a `system_error` row in
Failure Logs carrying a traceback for an incident that was not a fault.

★ THE CLASS: A REFUSAL THE PLATFORM DID NOT MAKE MUST NOT BE REPORTED AS THE PLATFORM'S OWN FAILURE. ★

What the instance costs, in order of weight:

  • ★ NO LOCKOUT ★ — the edge rule fires on the CONTENT the app forwards, which includes the
    tenant's own data and the user's own typed text. Any legitimate value that reads as an attack to
    that control becomes "A system error occurred" on the screen: unexplainable to the user,
    undiagnosable from the reference id (the traceback says only that the data API said Forbidden).
    This is the half that will hurt a real person, and it is why the answer must say what happened.
  • Failure Logs cannot tell a BLOCKED ATTACK from a BUG. Every such request files `system_error`
    with a traceback, so the one log an operator reads to find faults is salted with refusals.
  • A 500-vs-200 split is a free oracle telling an attacker exactly which payloads that control
    notices. Honesty does not close it (a 400 is still distinguishable from a 200) and answering as
    if the filter matched nothing would be the §CORE-66.7 defect — a plausible-looking zero. The
    oracle is the edge control's, not ours; what is ours is not mislabelling it.

NOT A LEAK, measured: the request fails CLOSED, no row crosses, and no internal text reaches the
client either way (the masked sentence is `app/core/setup_notice`'s business, and stays its business).

THE NEIGHBOUR, named rather than duplicated (CLAUDE.md duplicate gate). `app/core/setup_notice.py`
already classifies an exception — but it asks of customer-facing TEXT *"does this sentence name an
internal fact"* and rewrites the WORDS, after the status has been chosen. This home asks the earlier
question — *"whose refusal was this, so what status and what log category is honest"* — and leaves
every sentence to that boundary. Two questions, two homes, no overlap; `classify` returns a status
and a category and never a message a caller must copy.

DETECTED BY SHAPE, NEVER BY A VENDOR'S NAME (RULE TWO). PostgREST answering always carries a
SQLSTATE-shaped or `PGRST`-prefixed code (`42703`, `23505`, `PGRST116`). A BARE three-digit HTTP
status in that field is already the hop in front answering instead, and the payload then carries
markup or a bare HTTP reason phrase rather than PostgREST's JSON. Both facts are required, so a
future data-API release that starts reporting numeric codes cannot be silently swallowed as
"somebody else's refusal".

PURE: no I/O, no imports of app code, every input an exception object. Locked by
`harness_upstream_refusal.py` (index §CORE-110).
"""
from __future__ import annotations

# ── What an honest answer is, per the status the hop in front gave ───────────────────────────────
# A status is mapped by what it MEANS to the caller, never by a list of the codes one product emits.
REFUSED = "blocked_upstream"            # the request itself was refused before it reached the store
RATE_LIMITED = "rate_limited_upstream"  # too many requests, from the hop in front
UNREACHABLE = "data_store_unreachable"  # the store could not be reached at all

# The sentence a caller sees. Says what happened and what to do; names no product, host or column.
SENTENCES = {
    REFUSED: ("That request could not be used as written. Check the values in it and try again, or "
              "contact support if they look right to you."),
    RATE_LIMITED: "Too many requests just now. Wait a moment and try again.",
    UNREACHABLE: "The data service is temporarily unreachable. Try again in a moment.",
}

# severity for the Failure Logs row: a refusal is not an error of ours; unreachability is an outage.
SEVERITIES = {REFUSED: "warning", RATE_LIMITED: "warning", UNREACHABLE: "error"}

_STATUS_FOR = {REFUSED: 400, RATE_LIMITED: 429, UNREACHABLE: 503}

# A PostgREST code is SQLSTATE-shaped (five characters) or prefixed. Nothing here lists an HTTP code:
# the question is only "is this field a BARE HTTP status", which is a shape.
_MARKUP = ("<!doctype", "<html", "<head", "<body", "<title")

# Bare HTTP reason phrases — a payload that is ONLY a reason phrase is the hop in front, not an answer
# about the data. Lower-cased, compared whole.
_REASON_PHRASES = (
    "forbidden", "unauthorized", "not acceptable", "bad request", "request entity too large",
    "too many requests", "bad gateway", "service unavailable", "gateway timeout", "request timeout",
    "origin error", "web server is down", "connection timed out", "unknown error",
)


def _fields(exc):
    """The (code, message, details, hint) an exception carries, however it carries them. Never raises.

    A PostgREST `APIError` exposes them as attributes AND as its single dict argument; a bare
    Exception carries neither. Reading both is not a second copy of the question — it is the one
    reader of one exception's two spellings.
    """
    got = {}
    for name in ("code", "message", "details", "hint"):
        v = getattr(exc, name, None)
        if v is not None:
            got[name] = v
    for arg in getattr(exc, "args", ()) or ():
        if isinstance(arg, dict):
            for name in ("code", "message", "details", "hint"):
                if got.get(name) is None and arg.get(name) is not None:
                    got[name] = arg.get(name)
    return (str(got.get("code") or ""), str(got.get("message") or ""),
            str(got.get("details") or ""), str(got.get("hint") or ""))


def _bare_http_status(code: str):
    """The int, when `code` is a BARE HTTP status and not a SQLSTATE / PGRST code. Else None."""
    c = code.strip()
    if len(c) != 3 or not c.isdigit():
        return None                      # 42703, PGRST116, '' — the data API answering about data
    n = int(c)
    return n if 400 <= n <= 599 else None


def _answered_by_the_hop_in_front(message: str, details: str, hint: str) -> bool:
    """True when the payload is markup or a bare reason phrase rather than PostgREST's own JSON.

    The SECOND required fact. Without it, a data API that one day reports numeric codes would read
    as somebody else's refusal and its real errors would be reported as refusals — the mirror of the
    defect this file exists for.
    """
    blob = f"{message}\n{details}\n{hint}".lower()
    if any(m in blob for m in _MARKUP):
        return True
    return message.strip().lower() in _REASON_PHRASES


def _category_for(status: int) -> str:
    if status == 429:
        return RATE_LIMITED
    if status in (408, 502, 503, 504) or 520 <= status <= 530:
        return UNREACHABLE
    if 500 <= status <= 599:
        return UNREACHABLE
    return REFUSED


def _classify_one(exc):
    """The condition itself, asked of ONE exception object. `None` when that object is ours."""
    code, message, details, hint = _fields(exc)
    upstream = _bare_http_status(code)
    if upstream is None:
        return None
    if not _answered_by_the_hop_in_front(message, details, hint):
        return None
    category = _category_for(upstream)
    return {"status": _STATUS_FOR[category], "category": category,
            "detail": SENTENCES[category], "severity": SEVERITIES[category],
            "upstream_status": upstream}


# How far up the cause chain to look. A handler wraps once or twice ("could not read X: {…}" inside a
# retry inside a route); a depth beyond that is a chain nobody built on purpose, and walking it
# forever is how a classifier becomes the fault it exists to prevent.
_CHAIN_DEPTH = 8


def _chain(exc):
    """`exc` and the exceptions it was raised FROM, nearest first, bounded and cycle-safe.

    ★ §CORE-111 ★ `raise X` inside an `except` block sets `X.__context__`, and `raise X from e` sets
    `X.__cause__`. Either way the original refusal is still ATTACHED to whatever a catching handler
    raised, which is why no handler has to be edited to be wired to this home. Reading both spellings
    is one reader of one chain's two spellings, not a second copy of the question — the same reason
    `_fields` reads an attribute and a dict argument.
    """
    seen, cur = set(), exc
    for _ in range(_CHAIN_DEPTH):
        if cur is None or id(cur) in seen:
            return
        seen.add(id(cur))
        yield cur
        nxt = getattr(cur, "__cause__", None)
        cur = nxt if nxt is not None else getattr(cur, "__context__", None)


# ── ★ §CORE-112 ★ DOES THIS DETAIL QUOTE THE EXCEPTION THAT CAUSED IT ───────────────────────────
# The question `classify` asks is "WHOSE refusal was this". This is the next one along, and only the
# frame holding the exception object can answer it: "is the sentence this handler chose actually the
# exception's own text?" It cannot be asked of the sentence alone, which is why
# `core/setup_notice` — the one home for "does this sentence name an internal fact" — can only
# recognise the SHAPES it has enumerated, and why `ValueError: invalid literal for int()` walked out
# of two production reads on 2026-12-29 while `{'code': '23505', …}` was caught.
#
#     MEASURED, production commit `ff8ce37`, as the tenant admin (access probe run 364):
#       GET /api/v1/commcalc/payout-schedule/preview?period=' or 1=1--
#         -> 500 {"detail":"payout preview failed: ValueError: invalid literal for int() with base 10: 'or'"}
#       GET /api/v1/account/liabilities-due?date=' or 1=1--
#         -> 500 {"detail":"liabilities-due failed: ValueError: Invalid isoformat string: \"' or 1=1--\""}
#     while 15 sibling reads sent the same value answered the masked house sentence.
#
# DERIVED FROM THE EXCEPTION, NEVER FROM A LIST OF WORDS (RULE TWO, and the reason this is not a
# second detector): the answer is a comparison between the detail and the cause chain this request
# actually built, so a shape nobody has thought of yet is covered the day it is written.
_QUOTE_MIN = 6      # below this a match is a coincidence ("1", "", "x"), not a quotation


def quotes_its_cause(exc) -> bool:
    """True when `exc`'s own `detail` carries the text — or the class name — of an exception in its
    cause chain, i.e. the handler composed its message out of `{e}`. Never raises, for any input."""
    detail = getattr(exc, "detail", None)
    if not isinstance(detail, str) or not detail:
        return False
    try:
        for cause in _chain(exc):
            if cause is exc:
                continue
            for text in (str(cause), repr(cause), type(cause).__name__):
                if isinstance(text, str) and len(text) >= _QUOTE_MIN and text in detail:
                    return True
    except Exception:
        return False
    return False


def classify(exc):
    """`None` when this exception is OURS — a genuine crash, or the data API answering about data.

    Otherwise the record of somebody else's refusal:
        {"status": int, "category": str, "detail": str, "severity": str, "upstream_status": int}

    `detail` is the whole sentence a caller may be shown; `category` and `severity` are what the
    Failure Logs row is filed under. Never raises, for any input, including None.

    ★ ASKED OF THE WHOLE CAUSE CHAIN (§CORE-111). ★ Asked only of the outermost object, this home was
    reachable from the global middleware alone: a handler doing `except Exception as e: raise
    HTTPException(500, str(e))` answered for itself, kept the one home unasked, and — because the
    detail was `str(e)` — handed the upstream control's own error page back to the caller. Measured
    on production commit `e539afe`, 2026-12-28: 24 filtered reads across 6 modules, 11 of them
    echoing the markup. `detail` here is still only ever `SENTENCES[...]`, so an answer built from
    this verdict cannot carry an upstream body whatever the handler put in its own message.
    """
    try:
        for link in _chain(exc):
            verdict = _classify_one(link)
            if verdict is not None:
                return verdict
        return None
    except Exception:
        return None                      # a classifier fault must never replace the real error
