"""Request-body size cap — H5 (unbounded uploads), 2026-08-05 security audit.

STEWARD CHANGE (`backend/app/core/**` is on the SHARED list). Registered once in `main.py`; no module
router changes, no per-endpoint edits. Every module's upload route inherits it.

WHAT WAS WRONG. There was NO limit of any kind on a request body. Roughly 25 endpoints do
`contents = await file.read()` and hand the bytes to `pd.read_excel(...)`, so a single unauthenticated
POST of an arbitrarily large body — or a small, highly-compressed xlsx — buffers without bound and
takes the (single-worker) container down for every tenant.

WHAT THIS DOES.
  1. Rejects on the DECLARED `Content-Length` before a single byte of body is read (the normal case).
  2. Counts bytes as they actually arrive, for chunked / `Transfer-Encoding` bodies where the header
     lies or is absent. Over the cap ⇒ the request is aborted with the same 413.
Both paths answer with a plain 413 that NAMES the limit and the knob, so an operator who hits it
knows exactly what to change.

THE NUMBER (`MAX_UPLOAD_MB`, default 64) AND ITS EVIDENCE.
  · Largest upload this app is DOCUMENTED to ingest today: the full-month "Sales Transaction Details"
    workbook the mailbox feed receives — **7 MB** (HANDOFF.md, the hourly-duplicate note).
  · Largest KNOWN dataset re-uploaded in one request: the asset ledger wipe-and-reload, 43,849 rows.
    Rebuilt at that size with high-entropy cell text (worst case for xlsx shared-string compression):
    **9.49 MB**.
  · A deliberately hostile synthetic 50,000-row x 78-column sales workbook — larger than anything the
    product has ever seen — measures **28.3 MB**.
  · Phone-camera evidence photos (storevisit / closing envelope) run well under 15 MB.
  ⇒ 64 MB is 9.1x the largest documented real upload, 6.7x the worst-case asset reload and 2.3x the
    hostile synthetic. Nothing in use today is anywhere near it, and "unbounded" becomes "bounded".

KNOBS (env, no code change):
  · `MAX_UPLOAD_MB` — the cap in MiB. Raise it if a genuine upload ever grows past it.
  · `MAX_UPLOAD_MB=0` — break-glass OFF. Restores the exact pre-2026-08-05 behaviour.

NOT A ZIP-BOMB DEFENCE ON ITS OWN. It bounds the INPUT; the 10-100x inflation of a crafted xlsx is
bounded separately by pandas, whose openpyxl reader already loads every workbook with
`read_only=True, data_only=True, keep_links=False` (pandas 2.2.3, `io/excel/_openpyxl.py`) — see the
harness, which asserts that rather than trusting it.

THE CLASS THIS FILE NOW OWNS (security pass 2026-12-03, §CORE-67). The middleware above answers
"how big may an HTTP REQUEST BODY be". That is a fact about a REQUEST, and two things it does not
cover were measured as reachable by a stranger the day an emailed PDF became a feed
(§COMMCALC-07.7):

  · **A payload that never was a request body.** The email and FTP sweeps fetch bytes from IMAP and
    FTP, so no middleware ever sees them. Anyone who can send mail to a tenant's sweep mailbox hands
    bytes straight to a reader. Measured: a 1.13 MB PDF of 150 ruled pages drove `pdf_table.pages`
    to **735 MB RSS for 11.5 s**, in the API worker process, returning no table at all.
  · **The EXPANSION of an archive, before pandas sees it.** `xlsx_tolerant.repair` exists to rewrite
    a workbook whose string table is missing, and it read every member whole to do it. Measured: a
    412 KB file carrying one 400 MB member reached **879 MB RSS** — about 2100:1 — and then read
    SUCCESSFULLY, so nothing even looked like an error.

So the ceiling is declared here ONCE, for every reader, and the three questions below are answered
off the one number rather than each reader inventing its own:

  · `max_upload_bytes()`   — the request-body cap (the middleware's own).
  · `max_payload_bytes()`  — the same ceiling for bytes that arrived by any other route. One number,
    because "how much is a plausible business file" does not depend on which pipe it came down.
  · `max_expanded_bytes()` — the total UNCOMPRESSED size an archive may claim, derived as
    `MAX_UPLOAD_EXPANSION` (default 20) x the payload cap. A real .xlsx of business text compresses
    about 4-8x; 20x leaves honest files alone and refuses the bomb.
  · `max_archive_members()` / `max_pdf_pages()` — the two COUNTS that make work linear in something
    other than bytes, which is how a small file costs minutes.

Each refusal uses `too_large_note(...)`, so what a person reads names the thing, its measured size
and the ceiling, and the sweep journals that sentence instead of a stack trace. Break-glass is the
SAME knob as the middleware: `MAX_UPLOAD_MB=0` turns every ceiling here off too, so an operator has
one switch, not five.

Locked by `harness_body_limit.py` (the one home and the derivations), `harness_pdf_table.py` and
`harness_xlsx_tolerant.py` (each builds the measured hostile file above and asserts a REFUSAL, not
a parse).
"""
import asyncio
import os
import time

_DEFAULT_MB = 64
_LOG_MIN_GAP = 60.0          # seconds between failure_log rows; a flood must not hammer the DB
_last_log = [0.0]            # list = mutable module state without a `global`


def max_upload_bytes() -> int:
    """The cap in bytes. <= 0 disables the middleware entirely (break-glass)."""
    try:
        mb = float(os.environ.get("MAX_UPLOAD_MB", _DEFAULT_MB))
    except (TypeError, ValueError):
        mb = _DEFAULT_MB
    if mb <= 0:
        return 0
    return int(mb * 1024 * 1024)


#: Default multiple of the payload cap an archive's uncompressed contents may reach. A real
#: workbook of business text compresses 4-8x (measured on the asset-ledger reload, 43,849 rows);
#: 20x is generous to an honest file and refuses the 2100:1 bomb the security pass built.
_DEFAULT_EXPANSION = 20
#: Members a data archive may hold. An .xlsx of 60 sheets carries well under 200 parts.
_DEFAULT_MEMBERS = 4096
#: Pages a PDF report may hold. The longest real emailed report seen here is a 3-page KPI export;
#: this is a backstop, not the real lever.
_DEFAULT_PDF_PAGES = 400
#: THE REAL LEVER for a PDF, measured 2026-12-03: pdfplumber's table finder costs on the number of
#: RULING OBJECTS, not on pages or bytes. The hostile file was 555 KB and 150 pages — inside both of
#: those ceilings — and carried 600 rulings a page: 10.3 s and 384 MB for zero tables. An honest
#: ruled table of 40 columns x 50 rows is about 90 rulings a page, so a 200-page statement reaches
#: ~18,000; 40,000 leaves that alone and refuses the hostile file two thirds of the way in, having
#: spent about 1.7 s at flat memory. Counting a page's rulings is ~3% of the cost of extracting its
#: tables, which is why the ceiling can be enforced page by page in the reader's own single pass.
_DEFAULT_PDF_RULINGS = 40000


def max_payload_bytes() -> int:
    """The same ceiling as `max_upload_bytes`, for bytes that did NOT arrive as a request body.

    An email attachment and an FTP drop reach a reader without passing the middleware, so they need
    the number, not the middleware. It is deliberately the SAME number and the SAME break-glass:
    "how large is a plausible business file" is not a fact about which pipe it came down.
    """
    return max_upload_bytes()


def max_expanded_bytes() -> int:
    """Total UNCOMPRESSED bytes an archive may claim before it is refused. 0 when break-glass is on."""
    base = max_payload_bytes()
    if base <= 0:
        return 0
    try:
        mult = float(os.environ.get("MAX_UPLOAD_EXPANSION", _DEFAULT_EXPANSION))
    except (TypeError, ValueError):
        mult = _DEFAULT_EXPANSION
    if mult <= 0:
        mult = _DEFAULT_EXPANSION
    return int(base * mult)


def max_archive_members() -> int:
    """How many members an archive may hold. 0 when break-glass is on."""
    if max_payload_bytes() <= 0:
        return 0
    try:
        n = int(float(os.environ.get("MAX_ARCHIVE_MEMBERS", _DEFAULT_MEMBERS)))
    except (TypeError, ValueError):
        n = _DEFAULT_MEMBERS
    return n if n > 0 else _DEFAULT_MEMBERS


def max_pdf_pages() -> int:
    """How many pages a PDF may hold before a reader refuses it. 0 when break-glass is on."""
    if max_payload_bytes() <= 0:
        return 0
    try:
        n = int(float(os.environ.get("MAX_PDF_PAGES", _DEFAULT_PDF_PAGES)))
    except (TypeError, ValueError):
        n = _DEFAULT_PDF_PAGES
    return n if n > 0 else _DEFAULT_PDF_PAGES


def max_pdf_rulings() -> int:
    """Total ruling objects a PDF may carry across all pages. 0 when break-glass is on.

    This is the ceiling that actually bounds a PDF's cost — see `_DEFAULT_PDF_RULINGS`. It is a
    RUNNING total, checked by the reader as it goes, so a document is refused as soon as it is known
    to be too expensive rather than after the expense has been paid.
    """
    if max_payload_bytes() <= 0:
        return 0
    try:
        n = int(float(os.environ.get("MAX_PDF_RULINGS", _DEFAULT_PDF_RULINGS)))
    except (TypeError, ValueError):
        n = _DEFAULT_PDF_RULINGS
    return n if n > 0 else _DEFAULT_PDF_RULINGS


def too_large_note(what: str, measured, limit, unit: str = "MB") -> str:
    """ONE sentence for every ceiling here: names the thing, what it measured, and the ceiling.

    A reader that refuses a payload must say something a person can act on — the sweep journals this
    string, and the §19.19 lesson is that a refusal nobody can read becomes a feed that is quietly
    stale. `unit` is "MB" (values given in bytes are shown in MB) or anything countable ("pages",
    "parts"), in which case the numbers are printed as they are.
    """
    if unit == "MB":
        shown, cap = "%.1f MB" % (measured / (1024 * 1024)), "%d MB" % (limit // (1024 * 1024))
    else:
        shown, cap = "%s %s" % (measured, unit), "%s %s" % (limit, unit)
    return ("This %s is larger than this server will read (%s, limit %s). Ask for a smaller export, "
            "or ask an administrator to raise MAX_UPLOAD_MB." % (what, shown, cap))


def _too_large_body(limit: int) -> bytes:
    mb = limit / (1024 * 1024)
    return (
        b'{"detail":"That file is larger than this server accepts (limit '
        + f"{mb:.0f}".encode()
        + b' MB). Split the export into smaller files, or ask an administrator to raise '
          b'MAX_UPLOAD_MB.","code":"request_too_large"}'
    )


async def _reject_413(send, limit: int) -> None:
    body = _too_large_body(limit)
    await send({"type": "http.response.start", "status": 413,
                "headers": [(b"content-type", b"application/json"),
                            (b"content-length", str(len(body)).encode())]})
    await send({"type": "http.response.body", "body": body})


def _log_oversize(path: str, method: str, declared, limit: int) -> None:
    """Best-effort, THROTTLED `core.failure_log` row so an operator can SEE a legitimate upload being
    turned away (the whole risk of this change) instead of guessing. Wrapped end to end: a missing
    mig 112, or the DB being down, must never turn a 413 into a 500."""
    now = time.time()
    if now - _last_log[0] < _LOG_MIN_GAP:
        return
    _last_log[0] = now
    try:
        from app.core.database import get_supabase
        org = os.environ.get("PLATFORM_ORG_ID", "00000000-0000-0000-0000-000000000001")
        get_supabase().schema("core").table("failure_log").insert({
            "org_id": org, "category": "upload", "severity": "warning",
            "source": f"{method} {path}"[:200],
            "message": f"Upload rejected: body larger than the {limit // (1024 * 1024)} MB cap"[:1000],
            "detail": {"path": path, "method": method, "limit_bytes": limit,
                       "declared_content_length": declared},
            "remediation": ("If this was a REAL business file, ask the platform team to raise the upload "
                            "size limit (currently %d MB); it can also be switched off entirely. "
                            "If it was not, this is the DoS guard doing its job."
                            % (limit // (1024 * 1024))),
        }).execute()
    except Exception:
        pass


class _BodyTooLarge(BaseException):
    """Raised out of the wrapped `receive` when a streaming body passes the cap.

    Deliberately a BaseException, NOT an Exception: FastAPI's form parser catches bare `Exception`
    and rewrites it to a generic 400, which would hide the real reason the upload was refused."""


class BodySizeLimitMiddleware:
    """Pure ASGI (same shape as TenantScopeMiddleware — reliable, and it never buffers a body)."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            return await self.app(scope, receive, send)
        limit = max_upload_bytes()
        if limit <= 0:                                  # break-glass: MAX_UPLOAD_MB=0
            return await self.app(scope, receive, send)
        method = (scope.get("method") or "GET").upper()
        if method in ("GET", "HEAD", "OPTIONS"):        # no body to police
            return await self.app(scope, receive, send)

        path = scope.get("path", "")
        headers = scope.get("headers") or []

        # (1) Declared size — reject before reading anything at all.
        declared = None
        for k, v in headers:
            if k.lower() == b"content-length":
                try:
                    declared = int(v)
                except (TypeError, ValueError):
                    declared = None
                break
        if declared is not None and declared > limit:
            await asyncio.to_thread(_log_oversize, path, method, declared, limit)
            return await _reject_413(send, limit)

        # (2) Actual bytes — covers a chunked body and a lying Content-Length.
        #
        # WHY THE 413 IS SENT FROM INSIDE `receive` AND NOT FROM AN `except` CLAUSE.
        # FastAPI wraps its form parsing in a bare `except Exception` and rewrites ANY failure to
        # `400 {"detail":"There was an error parsing the body"}` (fastapi/routing.py). An exception
        # raised out of `receive` therefore never reaches this middleware on a multipart upload —
        # measured, and the reason harness section E7c exists. So the middleware ANSWERS FIRST
        # (its own 413), then swallows whatever the aborted app tries to send afterwards. The
        # exception is still raised to unwind the handler promptly, and it derives from
        # BaseException specifically so a well-meaning `except Exception` cannot turn a refused
        # upload into a confusing 500/400.
        seen = [0]
        answered = [False]
        started = [False]

        async def guarded_receive():
            message = await receive()
            if message.get("type") == "http.request":
                seen[0] += len(message.get("body") or b"")
                if seen[0] > limit:
                    if not answered[0]:
                        answered[0] = True
                        await asyncio.to_thread(_log_oversize, path, method, declared, limit)
                        if not started[0]:
                            await _reject_413(send, limit)
                    raise _BodyTooLarge()
            return message

        async def guarded_send(message):
            if answered[0]:
                return                       # we already answered 413; drop the app's late output
            if message.get("type") == "http.response.start":
                started[0] = True
            await send(message)

        try:
            return await self.app(scope, guarded_receive, guarded_send)
        except _BodyTooLarge:
            return None                      # already answered above
        except BaseException:
            # Some frameworks convert our abort into their own error before it can propagate. If we
            # have already answered, that is expected and harmless — swallow it. Otherwise re-raise.
            if answered[0]:
                return None
            raise
