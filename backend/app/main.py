"""MetricsPro Platform API — FastAPI main entry point"""
import os
import secrets
import sys
import traceback

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.responses import JSONResponse
from app.core import forwarded_tls
from app.core import upstream_refusal          # §CORE-110: whose refusal was this (one home)
from app.core.body_limit import BodySizeLimitMiddleware
from app.core.tenant_middleware import TenantScopeMiddleware
from app.modules.commcalc.router import router as commcalc_router
from app.modules.storeops.router import router as storeops_router
from app.modules.asset.router import router as asset_router
from app.modules.notify.router import router as notify_router
from app.modules.core.router import router as core_router
from app.modules.account.router import router as account_router
from app.modules.account.royalty_router import router as account_royalty_router
from app.modules.commcalc.setup_router import router as setup_documents_router
from app.modules.storevisit.router import router as storevisit_router
from app.modules.storevisit.visit_plan_router import router as storevisit_plan_router
from app.modules.closing.router import router as closing_router
from app.modules.helpdesk.router import router as helpdesk_router
from app.modules.hr.router import router as hr_router
from app.modules.billing.router import router as billing_router
from app.modules.billing.pricing import router as pricing_router
from app.modules.payables.router import router as payables_router
from app.modules.remediation.router import router as remediation_router
from app.modules.recovery.router import router as recovery_router
from app.modules.pos.router import router as pos_router
from app.modules.pos.inventory_integrity_router import router as pos_inventory_integrity_router
from app.modules.pos.vendor_api import router as pos_vendor_api_router
from app.modules.approvals.router import router as approvals_router
from app.modules.chat.router import router as chat_router
from app.modules.crm.router import router as crm_router
from app.modules.marketing.router import router as marketing_router
from app.modules.supply.router import router as supply_router
from app.modules.referral.router import router as referral_router
from app.modules.vision.router import router as vision_router
from app.modules.commcalc.processor_ledger_api import router as processor_ledger_router
from app.modules.commcalc.watchdog_router import router as watchdog_router
from app.modules.core.control_box_api import router as control_box_router
from app.modules.billing.usage_api import router as billing_usage_router

app = FastAPI(
    title="MetricsPro Platform API",
    description="Commission Intelligence & Business Operations for Cellular Services",
    version="1.0.0",
    docs_url="/docs",
    redoc_url="/redoc",
)

# ── THE PUBLISHED MAP CARRIES THE ROUTE SHAPE, NEVER THE PROSE BESIDE THE CODE (§CORE-101) ────────
# OWNER DIRECTIVE 2026-12-17, answering the access probe's run-351 card: *strip the internal notes,
# keep the route list.* `/openapi.json`, `/docs` and `/redoc` answer any stranger 200 BY DECLARATION
# and stay that way — the probe reads its own daily module rotation from the deployed schema
# (§CORE-42), so closing it would break the control that found this. What changes is the CONTENT:
# FastAPI publishes every handler docstring verbatim as the operation's `description`, which on
# 2026-12-16 was measured at 620 KB of internal engineering prose (owner directives quoted word for
# word, four tenant and partner names, internal landing tables, migration numbers).
#
# Wired by WRAPPING the framework's own `openapi()` rather than re-calling `get_openapi(...)` with a
# hand-copied argument list: the framework keeps its contract (and any argument a later version
# adds), and the stripper is `published_api`'s single answer rather than a second copy of it here.
# `app.openapi_schema` is then the PUBLISHED document, so `/docs`, `/redoc`, `/openapi.json` and
# every in-process caller (`core.route_table`, §CORE-52) read one answer. `without_internal_prose`
# is idempotent, which is what makes the re-entry on the cached document harmless.
_framework_openapi = app.openapi


def _published_openapi() -> dict:
    """The app's OpenAPI document as it is PUBLISHED — one home decides what it may carry."""
    from app.core import published_api
    schema = published_api.without_internal_prose(_framework_openapi())
    app.openapi_schema = schema
    return schema


app.openapi = _published_openapi

# ── Auth hardening (2026-07-17): masked errors + security headers (fleet-wide, steward change) ─────
# A generic message + security headers on EVERY response. Any UNHANDLED exception (a real 500) is
# converted to {"detail":"A system error occurred. Reference:<id>"} with the full traceback logged to
# core.failure_log keyed by that id — no stack trace / SQL / file path ever reaches a client.
# HTTPExceptions (intentional 4xx/5xx with a chosen detail) are handled INNER of this by Starlette's
# ExceptionMiddleware, so this only catches genuine unhandled crashes — validation/auth messages are
# untouched (directive item 5c). Best-effort logging never itself raises.
# THE masked 5xx sentence, one home in this file: the unhandled-crash path (HardeningMiddleware) and
# the handled-crash path (§CORE-112, `_refusal_before_our_own_5xx`) must answer the SAME words, or a
# caller can tell which frame answered — and a second copy is how they drift.
_MASKED_5XX = "A system error occurred."


def _masked_detail(ref: str) -> str:
    return f"{_MASKED_5XX} Reference: {ref}"


def _log_system_error(request, exc, verdict=None) -> str:
    # `verdict` is `app.core.upstream_refusal.classify(exc)` when the hop in FRONT of the data
    # API refused the request (§CORE-110). It is not ours to call a crash, so the row is filed
    # under that category and severity instead of `system_error`/`error`. Read, never re-derived:
    # this function does not ask the question a second time.
    ref = secrets.token_hex(4)
    # The crash path logs the URL too, so it needs the same credential stripping as the access log:
    # a 500 inside a capability-URL endpoint would otherwise write the token to stderr AND to
    # core.failure_log. `path_redact` reads the app's own route templates (see its header).
    from app.core import path_redact as _pr
    safe_path = _pr.redact_for_app(getattr(request, "app", None), request.url.path)
    # STDERR FIRST (2026-08-21). The failure_log insert below is best-effort and its `except` is silent,
    # so until now a ref handed to a user was only recoverable IF that insert had succeeded — when the DB
    # was the thing that was broken (the most likely cause of a 500) the reference led nowhere, forever,
    # and the incident could not be diagnosed at all. The ref is minted here and printed nowhere else, so
    # this line is the only thing that makes it recoverable unconditionally. Written to stderr, which the
    # container platform captures, BEFORE the DB is touched; costs one write on a path that only runs
    # when the request has already failed. Never raises (a logging fault must not replace the real error).
    try:
        print(f"[system-error {ref}] {request.method} {safe_path} "
              f"{type(exc).__name__}: {exc}\n{traceback.format_exc()}", file=sys.stderr, flush=True)
    except Exception:
        pass
    try:
        from app.core.database import get_supabase
        # THE PLATFORM'S OWN ORG, NEVER THE CALLER'S CLAIM (security review 2026-10-28). This read
        # `request.query_params.get("org_id")`, which is the UNVERIFIED value the caller typed — so
        # anyone who could provoke a 500 could write rows, including a truncated traceback, into any
        # tenant's Failure Logs page. `tenant_middleware._log_identity_outage` was already fixed not
        # to do this and says why in its own comment; this was the sibling that was never brought in
        # line (CLAUDE.md: "find the siblings before you ship"). Super-admins see every org's
        # failures, so filing a platform fault under the platform org loses nothing. The acting
        # tenant, where the middleware resolved one, is recorded in `detail` for triage.
        from app.core.tenant_middleware import _PLATFORM_ORG_ID, acting_org
        try:
            _acting = acting_org()
        except Exception:
            _acting = None
        org_id = _PLATFORM_ORG_ID
        _cat = (verdict or {}).get("category") or "system_error"
        _sev = (verdict or {}).get("severity") or "error"
        _msg = (f"Refused upstream [{ref}] on {safe_path}" if verdict
                else f"Unhandled server error [{ref}] on {safe_path}")
        get_supabase().schema("core").table("failure_log").insert({
            "org_id": org_id, "category": _cat, "severity": _sev,
            "source": f"{request.method} {safe_path}"[:200],
            "message": _msg[:1000],
            "detail": {"ref": ref, "method": request.method, "path": safe_path,
                       "exc_type": type(exc).__name__,
                       "acting_org": (str(_acting) if _acting else None),
                       "upstream_status": (verdict or {}).get("upstream_status"),
                       "traceback": traceback.format_exc()[-4000:]},
            "remediation": (
                ("The request was REFUSED by the control in front of the data service, which answered "
                 "the status in `upstream_status` — the platform itself did not fail. Nothing was "
                 "read or written. If the caller's values were legitimate, the edge rule is what "
                 "needs changing, not this code (index §CORE-110).")
                if verdict else
                ("An unexpected server error. Search the failure log for this reference id to "
                 "see the full trace. Fix the underlying cause; the masked message shields the "
                 "internals from the client.")),
        }).execute()
    except Exception:
        pass  # mig 112 un-run / logging blocked → still return the masked message (never a stack trace)
    return ref


# HSTS (2026-08-13): tell browsers to only ever reach this API over HTTPS, platform-wide. TLS is
# terminated at the edge (Railway), so this is a single response header, not crypto — zero measurable
# cost. `includeSubDomains` scopes to the API host's own subtree; `preload` is intentionally OMITTED
# (it is an irreversible commitment to the browser preload list). Tune via env HSTS_MAX_AGE
# (default 1 year); HSTS_MAX_AGE=0 disables the header entirely (e.g. a plain-HTTP staging box).
# Harmless to native clients (they ignore it) and to plain-HTTP responses (browsers ignore HSTS
# unless it arrives over TLS), so it is safe to stamp unconditionally.
_HSTS_MAX_AGE = os.environ.get("HSTS_MAX_AGE", "31536000").strip()

_SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "geolocation=(), microphone=(), camera=()",
}
if _HSTS_MAX_AGE not in ("", "0"):
    _SECURITY_HEADERS["Strict-Transport-Security"] = f"max-age={_HSTS_MAX_AGE}; includeSubDomains"


class HardeningMiddleware(BaseHTTPMiddleware):
    """Masks unhandled 500s (generic message + ref, full trace to failure_log) and stamps security
    headers on every response. Placed INNER of CORS so masked responses still carry CORS headers."""
    async def dispatch(self, request, call_next):
        try:
            response = await call_next(request)
        except Exception as exc:   # genuine unhandled crash only (HTTPException handled inner)
            # ★ §CORE-110 ★ WHOSE REFUSAL WAS THIS. A control in FRONT of the data API can refuse the
            # request the app forwards (measured 2026-12-27: a 403 markup page for a filter value that
            # reads as an attack). That is not a crash, and reporting it as one tells the caller
            # nothing, hands Failure Logs a traceback for a non-fault, and leaves a legitimate value
            # that trips the rule unexplainable on the screen. ASK the one home; never re-derive it.
            verdict = upstream_refusal.classify(exc)
            ref = _log_system_error(request, exc, verdict=verdict)
            if verdict:
                response = JSONResponse(
                    status_code=verdict["status"],
                    content={"detail": f"{verdict['detail']} Reference: {ref}"})
            else:
                response = JSONResponse(status_code=500, content={"detail": _masked_detail(ref)})
        for k, v in _SECURITY_HEADERS.items():
            response.headers.setdefault(k, v)
        # NEVER REDIRECT A CALLER OFF TLS (access probe run 326, index §CORE-43). The root fix is the
        # Dockerfile's --forwarded-allow-ips, which makes scope["scheme"] correct for every URL the
        # framework builds. This is the outbound backstop, so a deploy that loses that flag cannot
        # silently restore the downgrade. The RULE lives in app/core/forwarded_tls.py; this asks it.
        if forwarded_tls.outbound_rewrite_enabled():
            loc = response.headers.get("location")
            if loc:
                fixed = forwarded_tls.secure_location(
                    loc,
                    scheme=forwarded_tls.effective_scheme(
                        request.url.scheme,
                        request.headers.get(forwarded_tls.FORWARDED_PROTO_HEADER)),
                    host=request.headers.get("host"))
                if fixed != loc:
                    response.headers["location"] = fixed
        return response


# SETUP NOTICE (owner 2026-09-29, index §19.36) — INNERMOST, so it reads the uncompressed JSON body and
# runs inner of TenantScope. A response carrying an internal setup fact ("run migration 068_….sql",
# "SQL editor", PostgREST's "relation … does not exist") reaches a non-super-admin as ONE neutral sentence
# (`setup_notice.SETUP_NOTICE`); the platform super-admin (THE one gate, core.router._require_super_admin)
# sees the detail, and the server log keeps it. Every other response passes through after a byte search.
# Lock: harness_carrier_vocab_guard.py §SETUP (this line must stay registered BEFORE the GZip line).
from app.core.setup_notice import SetupNoticeMiddleware  # noqa: E402
app.add_middleware(SetupNoticeMiddleware)

# gzip every response over ~1KB — JSON compresses ~10x, so big payloads (e.g. the 5MB flags list)
# transfer far faster. System-wide latency win, zero behavior change.
app.add_middleware(GZipMiddleware, minimum_size=1024)

# SaaS P3 hardening (GATED OFF: enable with env MULTI_TENANT_ENFORCE=1 only AFTER the org_id leak
# fixes are done + isolation test passes). Derives org_id from the verified token. Default = no-op.
app.add_middleware(TenantScopeMiddleware)

# THE INDIVIDUAL CONTRIBUTOR'S REACH (owner 2026-11-04, index §CORE-33). ALWAYS ON — deliberately
# NOT a branch of TenantScopeMiddleware above, which is gated behind MULTI_TENANT_ENFORCE: a
# permission fix that needs an unrelated env flag is the browser-only gate wearing a disguise.
# Added AFTER TenantScope ⇒ OUTER of it, so a manager's API path is refused before the identity
# rewrite and before any handler. A declared path costs one pure prefix match and no I/O.
# Break-glass REP_CONFINE=0.
from app.core.tenant_middleware import RepSurfaceMiddleware  # noqa: E402
app.add_middleware(RepSurfaceMiddleware)

# Inbound rate limiting (Security Controls Spec §4, P0). Per-IP fixed-window limiter — strict on
# auth-sensitive paths, generous elsewhere. Added AFTER TenantScope but BEFORE AccessLog ⇒ OUTER of
# TenantScope (a flood is refused before the expensive identity/DB path) and INNER of AccessLog (a
# throttled 429 is still recorded, so a scraper still shows up in the access log). Break-glass:
# RATE_LIMIT_ENFORCE=0. Fail-open on any limiter fault.
from app.core.rate_limit import RateLimitMiddleware
app.add_middleware(RateLimitMiddleware)

# System access log (owner 2026-08-16): one row per request — actor / path / status / IP / GPS. Added
# AFTER TenantScope ⇒ OUTER of it, so it sees the actor the tenant middleware resolved (via context var)
# and records the final status even on a middleware rejection (401/403). Best-effort — never blocks or
# fails a request; writes with the service-role client.
from app.core.access_log import AccessLogMiddleware
app.add_middleware(AccessLogMiddleware)

# H5 (2026-08-05 security audit): cap the request BODY. There was no limit of any kind, so one large
# POST buffered without bound into `await file.read()` → `pd.read_excel(...)` and took the single-worker
# container down for every tenant. Added AFTER TenantScope ⇒ OUTER of it, so an oversized body is
# refused before the middleware does any identity/DB work; INNER of HardeningMiddleware ⇒ the 413 still
# carries the security headers (and, being inner of CORS, the CORS headers too).
# Default 64 MB — 9.1x the largest upload this app is documented to ingest (a 7 MB full-month Sales
# workbook); env `MAX_UPLOAD_MB` tunes it, `MAX_UPLOAD_MB=0` restores the old unbounded behaviour.
app.add_middleware(BodySizeLimitMiddleware)


# ── Browser-work proxy (VidaPay autonomous-pull restoration, 2026-09-02) ─────────────────────────
# With the deploy split into API + sweeps worker (SERVICE_ROLE=api on this service), the UI's
# interactive portal-login endpoints (Log in / 2FA verify / live login) hit require_browser_service's
# 503 here — and the human flow that seeds a portal session became unreachable, because the frontend
# only knows ONE API URL. When BROWSER_SERVICE_URL names the sweeps worker, the gate raises
# BrowserWorkProxy instead and this handler forwards the ORIGINAL request — method, path, query,
# auth headers, body — to the worker and relays its response verbatim. The worker re-authenticates
# the forwarded JWT and re-runs every org check itself, so this adds no trust; unset URL keeps
# exactly the old 503. Long timeout: the 2FA verify launches Chromium inline and can take a minute.
from app.core.service_role import BrowserWorkProxy, browser_service_url  # noqa: E402

# ONE POOLED CLIENT, not one per request (§COMMCALC-24). This handler was built for endpoints a human
# presses a few times a minute, where a fresh connection per call costs nothing visible. The live-login
# VIEW now travels through it too — `/live-login/frame` is polled ~3x/s and `/state` ~1x/s for as long
# as the operator watches the browser — and a new TCP+TLS handshake per frame would spend more time
# connecting than the 80ms screencast pump spends producing, turning a low-latency view into a
# slideshow. A module-level AsyncClient keeps the connection to the worker open across polls.
_browser_cx = None


def _browser_client():
    """The pooled client for worker forwarding, created on first use (inside the running loop)."""
    global _browser_cx
    import httpx
    if _browser_cx is None:
        _browser_cx = httpx.AsyncClient(timeout=180.0,
                                        limits=httpx.Limits(max_keepalive_connections=8, max_connections=32))
    return _browser_cx


# ── ★ §CORE-111 ★ A CATCHING HANDLER CANNOT HIDE WHOSE REFUSAL IT WAS ────────────────────────────
# §CORE-110 asked `upstream_refusal.classify` from the HardeningMiddleware above, which Starlette only
# reaches for an UNHANDLED exception. A route that catches its own — `except Exception as e: raise
# HTTPException(500, str(e))` — answers for itself, so the one home was never asked and the detail it
# chose was the upstream control's own body.
#
#     MEASURED ON PRODUCTION commit e539afe, 2026-12-28, as the tenant admin (access-probe run 363):
#       GET /api/v1/asset/po?status=' or 1=1--
#         -> 500 {"detail": "{'message': 'Forbidden', 'code': '403', 'hint': None,
#                            'details': '<!DOCTYPE html> … Attention Required! | Cloudflare …'}"}
#     while four sibling asset reads answered §CORE-110's honest 400 for the same input. 24 filtered
#     reads across 6 modules reported the refusal as their own 5xx; 11 echoed the markup.
#
# THE WIRING IS THE CAUSE CHAIN, so NO HANDLER IS EDITED and no second classifier appears: raising
# inside an `except` block attaches the original refusal as `__context__` (or `__cause__`), and
# `classify` now follows it. Every present and future catching handler is wired by construction —
# the thing that un-wires here is a handler that catches and raises OUTSIDE its except block, which
# `harness_upstream_refusal.py` §R sweeps for.
#
# NARROW ON PURPOSE, so this can only make an answer more honest and never take a screen away
# (★ NO LOCKOUT ★): a 4xx we chose is untouched, a 5xx with no upstream refusal in its chain is
# untouched, and only the status and the sentence change — never the fact that the request failed.
@app.exception_handler(StarletteHTTPException)
async def _refusal_before_our_own_5xx(request, exc):
    from fastapi.exception_handlers import http_exception_handler
    status = getattr(exc, "status_code", 500)
    verdict = upstream_refusal.classify(exc) if status >= 500 else None
    if verdict:
        # Filed under the refusal's own category/severity, exactly as the middleware files it, and the
        # caller is told WHAT HAPPENED — never shown the page. `detail` is `SENTENCES[...]` by
        # construction, so whatever the handler put in its own message cannot travel from here.
        ref = _log_system_error(request, exc, verdict=verdict)
        return JSONResponse(status_code=verdict["status"],
                            content={"detail": f"{verdict['detail']} Reference: {ref}"})
    # ── ★ §CORE-112 ★ A 5xx WE CHOSE MAY NOT QUOTE THE EXCEPTION THAT CAUSED IT ─────────────────
    # §CORE-111's own report named this as the next class and PINNED it with a passing test:
    # `HTTPException(500, f"… {e}")` hands the caller the exception's own text for EVERY exception,
    # not only somebody else's refusal — live on 2026-12-29 as `"payout preview failed: ValueError:
    # invalid literal for int() with base 10: 'or'"` (probe run 364) and on 2026-12-28 as
    # `"could not read daily_closing: {…}"`, a table name reaching a client. ~264 sites in 16
    # modules compose a 5xx that way, and the house rule is that no stack trace, SQL or file path
    # ever reaches a client — a rule this very file's own middleware enforces three screens up, for
    # the unhandled case only. The handled case opted out by answering for itself.
    #
    # ASKED OF THE ONE HOME, never re-derived here, and derived from the exception rather than from
    # a list of words: `quotes_its_cause` compares the detail with the cause chain this request
    # actually built. ★ NO LOCKOUT, narrow on purpose ★ — a 4xx we chose is untouched, a 5xx whose
    # sentence the platform WROTE (no `{e}` in it) is untouched and still says what it said, and the
    # status never changes. Only a sentence that is the exception's own text becomes the house
    # sentence, with the reference id that makes it diagnosable — the same answer, from the same
    # mint, that an unhandled crash down this path already gets.
    if status >= 500 and upstream_refusal.quotes_its_cause(exc):
        ref = _log_system_error(request, exc)
        return JSONResponse(status_code=status, content={"detail": _masked_detail(ref)})
    return await http_exception_handler(request, exc)


@app.exception_handler(BrowserWorkProxy)
async def _proxy_browser_work(request, exc):
    import httpx
    from fastapi.responses import Response as _Resp
    base = browser_service_url()
    url = base + request.url.path + (("?" + request.url.query) if request.url.query else "")
    # Hop-by-hop / recomputed headers stay behind; auth + content + org headers travel.
    fwd = {k: v for k, v in request.headers.items()
           if k.lower() not in ("host", "content-length", "connection", "accept-encoding")}
    body = await request.body()
    try:
        r = await _browser_client().request(request.method, url, headers=fwd, content=body)
    except httpx.HTTPError as e:
        # Name the worker address tried (a URL, never a secret) so a mistyped BROWSER_SERVICE_URL reads as one.
        return _Resp(content=('{"detail":"browser service unreachable at %s: %s"}'
                              % (base.replace('"', "'")[:120], str(e).replace('"', "'")[:160])).encode(),
                     status_code=502, media_type="application/json")
    return _Resp(content=r.content, status_code=r.status_code,
                 media_type=r.headers.get("content-type"))


# Error masking + security headers — added AFTER tenant/gzip (outer of them, so it catches their
# exceptions) but BEFORE CORS (inner of CORS, so a masked 500 still gets Access-Control-Allow-Origin).
app.add_middleware(HardeningMiddleware)

# CORS (security-plan step 7.4, finding F2 in docs/PLAN_REVIEW_2026-08-09.md). This was
# `allow_origins=["*"]` together with `allow_credentials=True` — and because a browser will not accept
# a literal `*` alongside credentials, Starlette REFLECTS whatever Origin the request carries. The
# effective policy was therefore "every website on the internet is an allowed origin".
#
# Honest severity: LOW in practice, because this API authenticates with an `Authorization: Bearer`
# token read from localStorage, not with cookies — a malicious page has nothing the browser would
# attach on its behalf, so it cannot ride an existing session. But "low" is not "none", it costs
# nothing to name the origins we actually serve, and it removes the whole class before someone
# later adds cookie auth and turns it into a real one.
#
# One domain (owner 2026-09-28, index §40): the browser now calls the API SAME-ORIGIN through the
# site's proxy, so CORS governs only the genuinely cross-origin callers. The policy is config and lives
# in ONE place — app/core/cors_policy.py (proved by harness_cors_policy.py): `CORS_ORIGINS` names the
# origins (unset ⇒ its defaults, incl. the marketing site's two origins for GET /billing/public-pricing),
# the app's own canonical origin (APP_PUBLIC_URL) is always allowed, a `*` is never honoured, and
# `CORS_ORIGIN_REGEX` is OFF unless set — the old default pattern matched platform hostnames anyone can
# register, and previews no longer need it (they reach their API through their own proxy).
from app.core.config import settings as _settings  # noqa: E402
from app.core.cors_policy import cors_policy  # noqa: E402

CORS_ORIGINS, CORS_ORIGIN_REGEX, _cors_notes = cors_policy(os.environ, _settings.APP_PUBLIC_URL)
for _note in _cors_notes:
    print(f"[cors] {_note}", file=sys.stderr)

app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_origin_regex=CORS_ORIGIN_REGEX,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(commcalc_router, prefix="/api/v1")
app.include_router(storeops_router, prefix="/api/v1")
app.include_router(asset_router, prefix="/api/v1/asset")
app.include_router(notify_router, prefix="/api/v1")
app.include_router(core_router, prefix="/api/v1")
app.include_router(account_router, prefix="/api/v1")  # router carries its own /account prefix
app.include_router(account_royalty_router, prefix="/api/v1")  # franchise royalty + cost/profit centers (mig 1022, index §37; gated on the royalty module)
app.include_router(setup_documents_router, prefix="/api/v1")  # setup documents: per-carrier required uploads, the setup wizard, reminders (mig 1028, index §39)
app.include_router(storevisit_router, prefix="/api/v1")  # router carries its own /storevisit prefix
# The DM visit PLAN surface (quota, assignments, priority order) — same /storevisit prefix, a
# separate file because the router above is the visit-LOGGING flow (mig 1050).
app.include_router(storevisit_plan_router, prefix="/api/v1")
app.include_router(closing_router, prefix="/api/v1")     # router carries its own /closing prefix
app.include_router(helpdesk_router, prefix="/api/v1")    # router carries its own /helpdesk prefix
app.include_router(hr_router, prefix="/api/v1")          # router carries its own /hr prefix
app.include_router(billing_router, prefix="/api/v1")     # router carries its own /billing prefix (super-admin)
# Pricing & trial (mig 908) — shares the /billing prefix. Super-admin except ONE anonymous endpoint,
# GET /billing/public-pricing, which the marketing site reads (allowlisted GET-only in tenant_middleware).
app.include_router(pricing_router, prefix="/api/v1")
app.include_router(payables_router, prefix="/api/v1/payables")  # Device Forecasting & Vendor Payables (mig 095)
app.include_router(remediation_router, prefix="/api/v1")  # router carries its own /remediation prefix (mig 097)
app.include_router(recovery_router, prefix="/api/v1")     # Denied-Appeal Commission Recovery (mig 098)
app.include_router(pos_router, prefix="/api/v1")          # POS module — Phase 0 product catalog (mig 724)
app.include_router(pos_inventory_integrity_router, prefix="/api/v1")  # POS inventory integrity — flags, adjust, landing guard (mig 1018, index §11b)
app.include_router(pos_vendor_api_router, prefix="/api/v1")  # POS special-order vendor-facing API (token-authed, mig 866)
app.include_router(crm_router, prefix="/api/v1")          # CRM — sales pipeline + Customer 360 (mig 800)
app.include_router(marketing_router, prefix="/api/v1")    # Marketing & Events — outside-store event management (migs 986/987)
app.include_router(supply_router, prefix="/api/v1")       # Supply Ordering — vendor price compare, cart optimizer, assisted order (mig 1021, index §36)
app.include_router(referral_router, prefix="/api/v1")     # Referral — QR referrals + gated commission (mig 850)
app.include_router(approvals_router, prefix="/api/v1")    # Unified Approvals Engine (mig 867)
app.include_router(chat_router, prefix="/api/v1")         # Internal Chat — Phase 1 (mig 868)
app.include_router(vision_router, prefix="/api/v1")       # Vision — Nest live view + heat map + behavior (mig 900)
app.include_router(processor_ledger_router, prefix="/api/v1")  # Processor daily debit/credit ledger (owner 2026-09-04)
app.include_router(watchdog_router, prefix="/api/v1")  # Management Watchdog — the flags table cut by review area, plus the cash + void detectors (owner 2026-10-05, mig 1056, index §53)
app.include_router(control_box_router, prefix="/api/v1")  # Super-admin control box (owner 2026-09-05; carries its own /core prefix)
app.include_router(billing_usage_router, prefix="/api/v1")  # Billing: AI + per-module usage, pricing grid, itemized statement (owner 2026-09-05)

# Security posture check (Spec §2/§5): log the enforcement posture and warn on missing secrets /
# break-glass states at boot. Best-effort; STARTUP_STRICT=1 makes prod findings fail the boot.
@app.on_event("startup")
def _serving_capacity_startup():
    """Widen this worker's blocking-endpoint thread pool, and SAY what capacity it is running.

    §CORE-74, owner 2026-12-08. Every endpoint here is a blocking function by deliberate policy
    (`harness_nav_perf`), so FastAPI runs each on a thread from anyio's pool and holds it for the
    request's whole chain of Supabase round trips — which makes `workers x threads` the number of
    requests the whole platform can serve at once. That number was invisible: it lived as a literal
    in a shell string in the Dockerfile, so nothing could read it and no deploy ever said what it
    was. Both halves are fixed here — the pool is set FROM the one home, and the shape is printed
    once per worker so a slow evening can be diagnosed from the logs instead of guessed at.
    """
    try:
        from app.core import capacity
        from app.core.db_resilience import pool_limits
        threads = capacity.configure_thread_pool()
        shape = capacity.describe(
            workers=capacity.resolved_workers(),
            threads=threads or capacity.THREADS_PER_WORKER,
            connections=pool_limits().max_connections,
            db_ceiling=os.getenv("SUPABASE_CONCURRENCY_CEILING"),
        )
        print("[capacity] %d workers x %d threads = %d requests in flight, %ds worker timeout, "
              "%d connections per worker" % (shape["workers"], shape["threads_per_worker"],
                                             shape["in_flight"], shape["worker_timeout_s"],
                                             shape["connections_per_worker"]), flush=True)
        if shape["remedy"]:
            print("WARN [capacity] %s" % shape["remedy"], flush=True)
    except Exception as e:
        print("WARN [capacity] not configured: %s" % str(e)[:200], flush=True)


@app.on_event("startup")
def _security_posture_startup():
    try:
        from app.core.security_posture import check_and_log
        check_and_log()
    except RuntimeError:
        raise           # STARTUP_STRICT opted into fail-to-boot
    except Exception:
        pass


# One-shot encryption backfill for operators WITHOUT shell access: set ENCRYPTION_BACKFILL_ON_BOOT=1
# and redeploy, and this seals any data that predates a field becoming encrypted (currently the carrier
# PINs in pos.customers.password). Runs in a daemon thread so it never blocks or fails the boot; each
# sweep is idempotent, so leaving the flag on across deploys/replicas is safe (clear it once done).
@app.on_event("startup")
def _encryption_backfill_startup():
    import os
    if os.environ.get("ENCRYPTION_BACKFILL_ON_BOOT", "0").strip().lower() not in ("1", "true", "yes"):
        return
    import threading

    def _work():
        import logging
        log = logging.getLogger("encryption_backfill")
        try:
            from app.core import crypto
            if not crypto.is_enabled():
                log.warning("ENCRYPTION_BACKFILL_ON_BOOT set but FIELD_ENCRYPTION_KEY is missing — skipping.")
                return
            from app.core.database import get_supabase
            from app.core.encryption_backfill import run_all
            res = run_all(get_supabase())
            log.warning("encryption backfill complete: %s (you can now clear ENCRYPTION_BACKFILL_ON_BOOT)", res)
        except Exception as e:  # never let a backfill crash the app
            log.exception("encryption backfill failed: %s", e)

    threading.Thread(target=_work, name="encryption-backfill", daemon=True).start()


@app.on_event("startup")
def _service_role_startup():
    # Announce which service this process is: the API service (SERVICE_ROLE=api/web) blocks
    # Chromium/Playwright portal sweeps; unset or any other value (sweeps/worker) allows them.
    try:
        from app.core.service_role import role_banner
        print("[service-role] " + role_banner(), flush=True)
    except Exception:
        pass


@app.on_event("startup")
def _email_sweep_cron_startup():
    """Self-heal the email-sweep schedule on EVERY boot.

    Incident 2026-08-25→09-01: the pg_cron job driving /email-sweep/run-due stopped firing (job lost
    or its embedded notify secret went stale — either way, silently), and the ONLY re-registration
    path was a HUMAN re-saving the mailbox form. Every scheduled sweep sat dead for days while the
    report mail piled up in the tenant mailboxes — LuxeLink's daily sales feed went dark from 08/27.
    An automation whose repair step is a human click defeats the automation (owner, 2026-09-01).

    cron.schedule() with the same job name REPLACES it (mig 922), so this is idempotent, re-embeds
    the CURRENT API_PUBLIC_URL + NOTIFY_RUN_SECRET on every deploy, and survives secret rotations
    with no flag day. Best-effort by design: missing cron infra or an unset secret logs the exact
    reason and never blocks boot — and that log line is the first thing to read when sweeps are
    quiet."""
    try:
        from app.modules.commcalc.router import _ensure_email_sweep_cron
        print(f"[email-sweep-cron] self-register on boot: {_ensure_email_sweep_cron() or 'no status returned'}",
              flush=True)
    except Exception as e:
        print(f"WARN [email-sweep-cron] self-register failed (sweeps stay on their last-known schedule): {e}",
              flush=True)


@app.on_event("startup")
def _goal_rollforward_cron_startup():
    """Self-heal the monthly GOAL ROLL-FORWARD schedule on every boot (mig 1131, §COMMCALC-84).

    Owner 2026-11-25 chose auto-fill for every tenant, so next month's goals must appear without
    anyone pressing anything. Same posture as the email-sweep hook above and for the same reason —
    "an automation whose repair step is a human click defeats the automation" (owner, 2026-09-01).
    Idempotent (cron.schedule with the same job name REPLACES it), re-embeds the CURRENT
    API_PUBLIC_URL + NOTIFY_RUN_SECRET so a rotation needs no flag day, and best-effort: a missing
    secret or absent pg_cron logs the reason, never blocks boot, and leaves the manual "Roll forward
    from last month" button working."""
    try:
        from app.modules.commcalc.router import _ensure_goal_rollforward_cron
        print(f"[goal-rollforward-cron] self-register on boot: "
              f"{_ensure_goal_rollforward_cron() or 'no status returned'}", flush=True)
    except Exception as e:
        print(f"WARN [goal-rollforward-cron] self-register failed (goals stay on their "
              f"last-known schedule): {e}", flush=True)


@app.on_event("startup")
def _google_reviews_sweep_cron_startup():
    """Self-heal the google-reviews sweep schedule on EVERY boot (mig 950).

    Found 2026-09-04 root-causing the owner's "still not able to pull google reviews":
    POST /storeops/google-reviews/sweep/run-due called itself a "pg_cron entrypoint" since mig 411,
    but no migration ever scheduled a job for it — the daily sweep never ran unless a human clicked
    "Refresh now" (index §19-class gap, same shape as the account-recompute one below). Same
    idempotent replace-by-name semantics and best-effort posture as the two hooks above: a missing
    secret / RPC / cron infra logs the reason and never blocks boot. Each tick is one indexed read;
    per-org sweeps only fire where sweep-config is enabled AND next_run_at has passed."""
    try:
        from app.modules.storeops.router import _ensure_google_reviews_sweep_cron
        print(f"[google-reviews-sweep-cron] self-register on boot: "
              f"{_ensure_google_reviews_sweep_cron() or 'no status returned'}", flush=True)
    except Exception as e:
        print(f"WARN [google-reviews-sweep-cron] self-register failed (sweep stays manual): {e}",
              flush=True)


@app.on_event("startup")
def _account_recompute_cron_startup():
    """Self-heal the statement auto-recompute schedule on EVERY boot (mig 940 — finance roadmap
    Phase 1). POST /account/run-due (the staleness-gated statement sweep) had NO pg_cron
    registration at all — the exact gap that bit the owner twice on 2026-09-02: journal entries
    entered minutes AFTER the snapshot computed simply "never showed up" until a human clicked
    Recompute. Same idempotent replace-by-name semantics and the same best-effort posture as the
    email-sweep hook above: a missing secret / RPC / cron infra logs the reason and never blocks
    boot. Deterministic books — the cron changes WHEN compute runs, never WHAT it computes."""
    try:
        from app.modules.account.router import _ensure_account_recompute_cron
        print(f"[account-recompute-cron] self-register on boot: "
              f"{_ensure_account_recompute_cron() or 'no status returned'}", flush=True)
    except Exception as e:
        print(f"WARN [account-recompute-cron] self-register failed (statements recompute on manual "
              f"clicks only): {e}", flush=True)


@app.on_event("startup")
def _data_sources_cron_startup():
    """Self-heal the PORTAL-PULL schedule on EVERY boot (mig 956).

    POST /commcalc/data-sources/sweep/run-due is the scheduled entrypoint for every portal login in
    the platform — VidaPay / T-CETRA, b2bsoft, and (owner directive 2026-09-04) the three merchant
    card processors whose reports are tallied against the daily-closing external-credit-card field.
    Mig 241 shipped its pg_cron job as a COMMENTED-OUT "run this ONCE in the Supabase SQL editor"
    note, so whether it was ever scheduled depended on a human remembering, and a secret rotation
    silently killed it. Exactly the gap the google-reviews hook above closed four days earlier.

    Same idempotent replace-by-name semantics and best-effort posture as the hooks above: a missing
    secret / RPC / cron infra logs the reason and never blocks boot. Prefers BROWSER_SERVICE_URL
    (portal pulls launch Chromium, which SERVICE_ROLE=api refuses) and falls back to API_PUBLIC_URL."""
    try:
        from app.modules.commcalc.router import _ensure_data_sources_cron
        print(f"[data-sources-cron] self-register on boot: "
              f"{_ensure_data_sources_cron() or 'no status returned'}", flush=True)
    except Exception as e:
        print(f"WARN [data-sources-cron] self-register failed (portal pulls stay on manual clicks): "
              f"{e}", flush=True)


@app.on_event("startup")
def _system_check_cron_startup():
    """Self-heal the DAILY system-check schedule on EVERY boot (mig 971 — super-admin control box,
    owner directive 2026-09-05: "a daily check required to make sure the system is working").

    A health check is the LAST automation that may depend on a human remembering to schedule it: its
    entire job is to notice what nobody is looking at. Mig 241 (portal pulls) shipped its cron as a
    commented-out block for someone to paste, and mig 411's "daily 6am" review sweep had no job at
    all — both were discovered only when data was already missing. Same idempotent replace-by-name
    semantics and the same best-effort posture as the four hooks above: a missing secret / RPC / cron
    infra logs the reason and never blocks boot, and the manual "Run check now" button still works."""
    try:
        from app.modules.core.control_box_api import _ensure_system_check_cron
        print(f"[system-check-cron] self-register on boot: "
              f"{_ensure_system_check_cron() or 'no status returned'}", flush=True)
    except Exception as e:
        print(f"WARN [system-check-cron] self-register failed (the daily health check stays manual): "
              f"{e}", flush=True)


@app.on_event("startup")
def _vision_health_cron_startup():
    """Self-heal the DAILY camera check schedule on EVERY boot (mig 1034 — owner directive
    2026-10-02: "check every day if they working and if they are not working trouble shoot
    autonomously and initiate a fix").

    The cameras on the first estate were dark for weeks and nothing said so, because the only thing
    that ever asked /vision/status was a person opening the settings page. Detection now rides the
    attention/control-box machinery that already existed; THIS hook schedules the repair half. Same
    best-effort posture as the hooks around it: a missing secret / RPC / cron infra logs the reason
    and never blocks boot, and POST /vision/health/run-due still works by hand."""
    try:
        from app.modules.vision.router import ensure_vision_health_cron
        print(f"[vision-health-cron] self-register on boot: "
              f"{ensure_vision_health_cron() or 'no status returned'}", flush=True)
    except Exception as e:
        print(f"WARN [vision-health-cron] self-register failed (the daily camera check stays "
              f"manual): {e}", flush=True)


@app.on_event("startup")
def _doc_expiry_cron_startup():
    """Self-heal the lease/COI expiry-alert schedule on EVERY boot (mig 967 — owner directive
    2026-09-05: notify "at least 60 days in advance or as per lease requirement").

    Mig 967 shipped while `main.py` was being edited by a concurrent build, so its registrar was
    wired LAZILY — the job registered on the first policy/expiry request. That is the weaker home
    for exactly the reason this hook exists: an expiry sweep whose scheduling waits for someone to
    open a page is not a safety net, and the pages it depends on are ones nobody visits between
    renewals. Same idempotent replace-by-name semantics and best-effort posture as the five hooks
    above: a missing secret / RPC / cron infra logs the reason and never blocks boot. The lazy
    registration stays in place as a belt-and-braces second chance."""
    try:
        from app.modules.storeops.router import _ensure_doc_expiry_alert_cron
        print(f"[doc-expiry-cron] self-register on boot: "
              f"{_ensure_doc_expiry_alert_cron() or 'no status returned'}", flush=True)
    except Exception as e:
        print(f"WARN [doc-expiry-cron] self-register failed (expiry alerts stay manual): {e}",
              flush=True)


@app.on_event("startup")
def _auto_calc_poller_startup():
    """Start this process's AUTO-CALCULATION poller (owner 2026-09-28: "when sept is uploaded the system should
    calculate automatically without manual intervention"; index §6l).

    Every lander calls `auto_calc.landed(...)`, which only QUEUES a request per (org, month) — the upload never
    waits for a calculation. This daemon thread claims each request once that month's uploads have been quiet
    for the org's debounce window and runs the standard Run Calculation. Started on EVERY boot, so a request
    queued before a deploy/restart is picked up by the next process; the claim is one conditional UPDATE, so
    with several workers exactly one runs it. Best-effort: a failure to start logs and never blocks boot (the
    requests stay queued and the Run Calculation button still works). AUTO_CALC_POLLER=0 disables it."""
    try:
        from app.modules.commcalc.auto_calc import start_poller
        print(f"[auto-calc-poller] {start_poller()}", flush=True)
    except Exception as e:
        print(f"WARN [auto-calc-poller] not started (queued auto-calculations wait for the next boot): {e}",
              flush=True)


@app.on_event("startup")
def _month_review_build_poller_startup():
    """Start this process's MONTH REVIEW BUILD poller (owner choice 2026-12-07: *"Build it in the
    background"*; index §COMMCALC-103.8).

    `profit_by_store` costs ~2s a store, so a four-month Month Review pack is 267 seconds on a
    30-store tenant and gunicorn abandons any request after 120. §COMMCALC-103.7 bounded the READ so
    the SCREEN can fill its columns in one month at a time, but a DOCUMENT cannot be filled in month
    by month — so `POST /commcalc/month-review/pdf/request` queues one row and this daemon thread
    builds the pack with no request budget, because nothing is waiting on an HTTP response.

    Exactly the shape of the auto-calculation poller above, and for the same reasons: started on
    EVERY boot so a request queued before a deploy is picked up by the next process; the claim is one
    conditional UPDATE so with several workers exactly one builds it; a job whose build DIED becomes
    claimable again after `STALE_CLAIM_S` rather than wedging somebody's download for ever.
    Best-effort — a failure to start logs and never blocks boot, and the download still serves the
    live budgeted pack. MONTH_REVIEW_POLLER=0 disables it."""
    try:
        from app.modules.commcalc.month_review_build import start_poller
        print(f"[month-review-build] {start_poller()}", flush=True)
    except Exception as e:
        print(f"WARN [month-review-build] not started (queued documents wait for the next boot): {e}",
              flush=True)


@app.on_event("startup")
async def _usage_flusher_startup():
    """Start the per-module usage flusher (owner 2026-09-05, migs 974/975).

    Counting happens on the request path as a dict increment; THIS drains those counters into
    core.module_usage_daily every 30s in ONE additive RPC, on a worker thread. Best-effort: if it
    cannot start, requests are unaffected and the counters simply accumulate in memory."""
    try:
        from app.modules.billing.usage_flush import start
        print(f"[usage-flush] {start()}", flush=True)
    except Exception as e:
        print(f"WARN [usage-flush] not started (module usage will not be recorded): {e}", flush=True)


@app.on_event("shutdown")
async def _usage_flusher_shutdown():
    """Flush pending usage counters on a graceful shutdown so a deploy loses no billable calls."""
    try:
        from app.modules.billing.usage_flush import stop
        await stop()
    except Exception:
        pass


# ── /health: report what this image ACTUALLY has, not what someone remembered ────────────────────
# The modules list here used to be a hardcoded literal, and it went stale the moment a module was
# added without someone editing it — by 2026-08 it was missing pos, crm, referral, payables, billing,
# recovery, remediation, asset, approvals, chat and vision. That is worse than useless: it is a
# health endpoint that CONFIDENTLY MISREPORTS the deployment.
#
# It cost a real support round trip. After the vision module merged, the frontend deployed and the
# backend had not; every /api/v1/vision/* call 404'd, and there was no cheap way to confirm "does the
# running API have this module" — /health said nothing about it either way, so the answer had to come
# from reading the OpenAPI page by eye.
#
# Now the list is DERIVED from the routes mounted on this app, so it cannot drift, and the deployed
# commit is surfaced from the platform's own build env (Railway sets RAILWAY_GIT_COMMIT_SHA). Between
# them, "is my change live?" is one request with an unambiguous answer.
_MOUNTED_MODULES = None


def _mounted_modules():
    """Module prefixes under /api/v1 on this running image. Computed once; never raises — a health
    check that can fail is not a health check."""
    global _MOUNTED_MODULES
    if _MOUNTED_MODULES is None:
        try:
            mods = set()
            for path in (app.openapi().get("paths") or {}):
                parts = path.strip("/").split("/")
                if len(parts) >= 3 and parts[0] == "api" and parts[1] == "v1":
                    mods.add(parts[2])
            _MOUNTED_MODULES = sorted(mods)
        except Exception:
            return []
    return _MOUNTED_MODULES


def _deployed_commit():
    """Short sha of the commit this image was built from, when the platform tells us. Railway sets
    RAILWAY_GIT_COMMIT_SHA; the generic names cover other hosts and local runs."""
    for var in ("RAILWAY_GIT_COMMIT_SHA", "SOURCE_COMMIT", "GIT_COMMIT", "VERCEL_GIT_COMMIT_SHA"):
        sha = (os.environ.get(var) or "").strip()
        if sha:
            return sha[:7]
    return None


@app.get("/health")
def health():
    return {"status": "ok", "version": "1.0.0",
            "commit": _deployed_commit(),
            "modules": _mounted_modules()}
