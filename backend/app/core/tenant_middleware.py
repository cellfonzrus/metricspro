"""Tenant-scope middleware (SaaS P3 hardening) — GATED OFF by default.

When env MULTI_TENANT_ENFORCE=1, every request's org_id is DERIVED FROM THE VERIFIED TOKEN, not
trusted from the query string: the middleware verifies the Supabase bearer token, resolves the
caller's storeops.app_users.org_id, and REWRITES the org_id query param to that value — so a user
can't reach another tenant by passing a different org_id (the residual risk left by P2's client-side
scoping). Public routes are allowlisted; token→org_id is cached briefly to avoid a Supabase auth
call per request. Default OFF ⇒ pure pass-through, zero behavior change.

2026-07-14 hardening (owner-approved) — CLOSE THE UNAUTHENTICATED CROSS-TENANT HOLE:
Previously, a request with NO bearer token (or a bogus one) fell straight through with the caller's
own `?org_id=` honored — so an unauthenticated caller could read/write ANY tenant by guessing an
org_id. Now, when enforcement is on, a request to a NON-public route that does not carry a VALID
Supabase token is REJECTED (401 `{"detail":"authentication required"}`) instead of falling through.

  • The authenticated path is UNCHANGED: valid normal-user token → org_id rewrite; super-admin
    (or a verified user with no app_users row) → NO rewrite (client org_id honored, cross-tenant
    admin intact).
  • Only genuinely-anonymous / self-authenticating routes are allowlisted (see `_is_public`):
    health + docs; the pre-login core auth endpoints; token-verified /core/me; the self-serve
    signup pair; the dual-auth /core/tenants/sync; the Meta WhatsApp webhook; the HR onboarding
    public token endpoints; the notify no-login report download (/api/v1/notify/dl/{token} — the HMAC
    token IS the capability, scoped to one file); and every `*/run-due` sweep (each verifies its own
    x-notify-secret and is called by pg_cron with no JWT). Each of these authenticates by another
    mechanism (its own token/secret/handshake), so bypassing the JWT check for them is safe.
  • KILL SWITCH: env REQUIRE_AUTH (default ON when unset). Set REQUIRE_AUTH=0 to revert to the old
    pass-through (client org_id honored on tokenless requests) via a single Railway env change — no
    code rollback. The authenticated rewrite still runs regardless.

2026-07-14 multi-tenant login switcher (platform-core-9) — ONE login may belong to MANY tenants:
A login's org is no longer a single app_users.org_id; it is the SET of tenants the auth_id is a
member of (one storeops.app_users row per tenant, mig 706). The caller declares which tenant it is
acting as via the `x-active-org` request header. The middleware VERIFIES that choice against the
membership set (never trusts a bare client value): if the header names a tenant the login belongs to,
org_id is rewritten to it; otherwise it falls back to the login's DEFAULT membership (is_default_org,
else earliest-created). A single-membership login (which includes every mig-088 aliased login) always
resolves to its one org regardless of the header — so nothing changes for them. Super-admins still
bypass (no rewrite, client org_id honored). The token→identity cache holds the whole membership set,
so switching tenants (a new header value on the same token) needs no re-auth and no cache bust.

2026-08-03 auth-ux hardening (filed by tenant-triage after the house-org TEST DM incident) — TELL
THE TRUTH ABOUT *WHY* IDENTITY FAILED:
`_resolve_identity` used to wrap token verification AND the membership fetch in ONE broad
`except Exception -> (False, ...)`, so an infrastructure hiccup (stale singleton pool,
DatabaseUnavailable, PostgREST down) came back to the user as 401 "authentication required" and was
never logged anywhere. Two consequences, both fixed here:

  • HONESTY. Token verification failing is a 401 (byte-identical body, unchanged). The membership
    store being UNREADABLE is now a 503 with its own message + a best-effort core.failure_log row,
    so an outage stops looking like "your password is wrong" / "the app is broken".
  • ISOLATION. `_fetch_memberships` used to swallow its LAST fallback's error and return `[]`. An
    empty membership set means "verified user with no app_users row" ⇒ NO org_id rewrite ⇒ the
    CLIENT-SUPPLIED org_id is honored. So a transient failure to read app_users silently degraded
    tenant scoping to "whatever org_id the caller passed". That fallback now raises.

The column-ladder in `_fetch_memberships` still exists for its original purpose (mig 706/711 columns
un-run); only the FINAL, pre-706 `org_id,super_admin` select — which cannot fail for a schema reason
— is treated as infrastructure.

  • KILL SWITCH: env IDENTITY_BACKEND_503 (default ON when unset). IDENTITY_BACKEND_503=0 restores
    the pre-2026-08-03 behaviour EXACTLY (membership-read failure -> `[]` -> pass-through), via a
    single Railway env change and no code rollback. Same break-glass posture as REQUIRE_AUTH and
    TWOFA_ENFORCE: a deploy must never be able to strand the operator.

2026-08-06 ADMIN "VIEW AS EMPLOYEE" (impersonation, owner directive) — ONE NEW BRANCH, ENTERED ONLY
WHEN THE REQUEST CARRIES THE `x-impersonate` HEADER:
Every request WITHOUT that header takes exactly the code path it took before this change (the header
is probed with a single cheap scan of the raw header list, before anything else is built), so the
blast radius on normal traffic is nil. WITH the header, the request is handled by
`_handle_impersonated`, which:
  • verifies the server-minted HMAC grant AND binds it to the caller's own verified Supabase token
    (`app/core/impersonation.resolve_request`) — a hand-forged header gets 401, never a fallback to
    "act as the admin";
  • PINS the acting tenant: the grant's org_id overrides both the `org_id` query param AND the
    `x-active-org` header, and the SUPER-ADMIN no-rewrite bypass is deliberately NOT taken. So an
    impersonated session cannot wander to another tenant even when the actor is a super-admin;
  • refuses the privilege-escalation surface outright (`is_forbidden_while_impersonating`);
  • FAIL-CLOSED journals every MUTATING request to core.impersonation_action BEFORE the handler runs,
    so anything written while wearing someone else's face is attributable to the real human;
  • publishes the context that `core.router._uid_from_token` reads to swap the EFFECTIVE identity to
    the target, and that `require_target_reauth()` reads to gate clock-in / clock-out.
The 2FA gate is skipped inside an impersonated session by design: the marker belongs to the ACTOR's
login (already satisfied to obtain the grant), and the target's second factor is not the actor's to
present. Impersonation is authorized by an explicit, default-deny role permission plus a DB session
row, not by the target's 2FA.
"""
import os
import time
import asyncio
import contextvars
from urllib.parse import parse_qs, urlencode

from app.core import ttl_cache as _ttl_cache   # index §CORE-19 — THE bounded in-process TTL cache

# Exact full paths that are public (matched literally, no prefix semantics).
_PUBLIC_EXACT = frozenset({
    "/health",                            # Railway / uptime health probe (no auth by design)
    "/openapi.json",                      # OpenAPI schema backing the docs UIs (currently open)
    "/api/v1/core/auth-config",           # login-enforcement flag read by the login/layout BEFORE sign-in
    "/api/v1/core/signup",                # self-serve tenant signup (env-gated SIGNUPS_OPEN; anonymous)
    "/api/v1/core/signup-status",         # /signup page checks whether signups are open, pre-login
    "/api/v1/billing/public-pricing",     # PUBLIC price list + trial terms read by the marketing
                                          # site BEFORE any login exists (mig 908). METHOD-SCOPED to
                                          # GET below — every price-EDITING sibling under
                                          # /billing/pricing/* stays super-admin-gated and is not
                                          # matched here (exact path, no prefix semantics).
    "/api/v1/core/tenants/sync",          # dual-auth: NOTIFY_RUN_SECRET header OR super-admin; cron has no JWT
    "/api/v1/core/password-policy/public",  # PUBLIC: owner DEFAULT policy for pre-login strength hints
    "/api/v1/core/auth/forgot-password",  # PUBLIC self-serve reset request (anti-enumeration; anonymous)
    "/api/v1/core/auth/reset-password",   # PUBLIC self-serve reset completion (code-gated; anonymous)
    "/api/v1/core/auth/login-precheck",   # PUBLIC pre-login soft-lockout check (mig 859; anonymous)
    "/api/v1/core/auth/login-record",     # PUBLIC pre-login attempt ledger write (mig 859; anonymous)
    "/api/v1/vision/google/events",        # Google Cloud Pub/Sub PUSH of SDM camera events (mig 907).
                                          # EXACT path, METHOD-SCOPED to POST below. Google carries no
                                          # JWT of ours, so the tenant gate must not fire before the
                                          # handler — the handler self-verifies the OIDC token Pub/Sub
                                          # attaches and fails closed when VISION_PUBSUB_AUDIENCE or
                                          # VISION_PUBSUB_SA_EMAIL is unset. Tenancy is resolved from
                                          # OUR vision_camera table by device name, never from the body.
    "/api/v1/notify/email-webhook",       # Resend delivery webhook (§NOTIFY-02). EXACT path,
                                          # METHOD-SCOPED to POST below. Resend carries no JWT of
                                          # ours, so the auth requirement must not fire before the
                                          # handler, which self-verifies the `svix-signature` HMAC
                                          # and fails CLOSED when RESEND_WEBHOOK_SECRET is unset.
                                          # Same shape, same reasoning and the same method scoping
                                          # as the Meta entry below, so it cannot repeat the 2026-08-05
                                          # widening (a prefix, public for every method).
    "/api/v1/remediation/whatsapp-webhook",  # Meta webhook. EXACT path + METHOD-SCOPED below to
                                          # {GET, POST} only (2026-08-05: it was a PREFIX, so any future
                                          # sibling path under it would have been public too, and every
                                          # method was public). GET = the hub.challenge verification
                                          # handshake (self-gates on WHATSAPP_VERIFY_TOKEN, fail-closed
                                          # when unset); POST = Meta's inbound/status callback, whose ONLY
                                          # auth is the X-Hub-Signature-256 HMAC it self-verifies (now
                                          # fail-closed when WHATSAPP_APP_SECRET is unset). Meta carries no
                                          # JWT, so the auth requirement must not fire before the handler.
    "/api/v1/core/bootstrap",             # ONE-call login bootstrap (auth-config + my-tenants +
                                          # pending-connections + me). Same rationale as the
                                          # /api/v1/core/me prefix below: it SELF-GATES on the bearer
                                          # token inside the handler (401 without a valid one), and it
                                          # must be reachable BEFORE the 2FA marker exists so a
                                          # 2FA-required login can learn it needs the OTP step.
    "/api/v1/core/my-tenants",            # Post-login tenant PICKER source (GET-only, method-scoped
                                          # below). SELF-GATES on the bearer token (401 without a
                                          # valid one) and resolves purely from the token's auth_id,
                                          # so it works BEFORE an active tenant is chosen — the exact
                                          # rationale as /core/bootstrap above and the /core/me
                                          # prefix, and it returns ONLY the caller's own memberships
                                          # (the same payload /bootstrap already exposes). The native
                                          # app calls this endpoint directly (the web uses /bootstrap);
                                          # without the allowlist a multi-company login with no active
                                          # org yet gets a 409 tenant_choice_required HERE, so it can
                                          # never list its companies to pick one — the picker and the
                                          # in-app company switcher both go dark and every screen 409s.
})

# Public path PREFIXES, matched at a SEGMENT BOUNDARY only (path == p or path.startswith(p + "/")),
# so "/api/v1/core/me" allows "/api/v1/core/me" and "/api/v1/core/me/password-changed" but NOT a
# hypothetical "/api/v1/core/members" — no sloppy startswith over-matching.
_PUBLIC_PREFIXES = (
    "/docs",                              # Swagger UI + /docs/oauth2-redirect (currently open)
    "/redoc",                             # ReDoc UI (currently open)
    "/api/v1/core/me",                    # token-verified whoami + /me/password-changed (self-gate on token)
    "/api/v1/hr/public/onboarding",       # HR onboarding public token endpoints (the link token IS the auth)
    "/api/v1/pos/public/w9",              # A wholesale customer's RETURN LINK for their completed
                                           # Form W-9 (§POS-16): the one-use token IS the auth, it
                                           # reaches ONLY that one customer's upload slot, it expires,
                                           # and it is cleared the moment the document arrives. Any
                                           # unknown / expired / used token → the SAME 404 with the
                                           # same body, so a probe cannot tell them apart. The page it
                                           # serves names the asking company and nothing about the
                                           # customer's record.
    "/api/v1/notify/dl",                   # no-login report download: the HMAC token IS the auth; reaches
                                           # ONLY the one artifact it signs (uniform 404 on any bad token)
    "/api/v1/referral/redeem",             # PUBLIC QR redemption (mig 850): the HMAC capability token IS
                                           # the auth — it authorizes redeeming ONLY the one referral it
                                           # signs. Boundary-matched, so ONLY /api/v1/referral/redeem[/…]
                                           # is public; every other /referral/* route keeps full auth +
                                           # org_id rewrite. Any bad/expired/used token → uniform 404
                                           # (no enumeration oracle), exactly like /notify/dl above.
    "/api/v1/core/fix-pipeline",            # Auto-Fix Pipeline (mig 718): DUAL-AUTH, same shape as
                                           # /core/tenants/sync + the */run-due sweeps. The scheduled
                                           # triage routine carries NO JWT — it authenticates with the
                                           # least-privilege x-fix-pipeline-secret header — so the JWT
                                           # requirement must not fire before the handler runs. EVERY
                                           # route under this prefix self-gates in
                                           # core/fix_pipeline.py::_authorize (default DENY: valid
                                           # secret scoped to feed+registry, else a verified
                                           # SUPER-ADMIN JWT; anything else 401/403) and resolves its
                                           # own org, because allowlisting also skips the org_id
                                           # rewrite. Boundary-matched, so ONLY
                                           # /api/v1/core/fix-pipeline[/…] is affected — the
                                           # pre-existing /api/v1/core/fix-requests endpoints (mig 716
                                           # support pipeline) do NOT match and keep full middleware
                                           # protection.
    "/api/v1/vendor-api",                   # POS special-order VENDOR-FACING inbound API (mig 866):
                                           # DUAL-AUTH in the same sense as /vision/edge below. A
                                           # dropship vendor is NOT an org member and has NO login, so
                                           # the member-JWT requirement fired before the handler could
                                           # check the credential it DOES carry: its own opaque bearer
                                           # token, SHA-256'd and matched against the one active
                                           # `inbound_api` connector's `inbound_token_hash`. Measured
                                           # on production 2026-11-30 (access probe run 335): every
                                           # caller, token or not, got 401 "authentication required"
                                           # and `_connector_from_token` never ran — the whole inbound
                                           # integration was unreachable by the only audience it has.
                                           # `pos/vendor_api._connector_from_token` fails CLOSED on an
                                           # absent, unknown, inactive or unverifiable token, and it
                                           # resolves (org_id, vendor_key) from the CONNECTOR ROW, never
                                           # from the request — which is what makes allowlisting safe
                                           # here, since it also skips the org_id rewrite. METHOD-SCOPED
                                           # below to the two operations the router declares.
                                           # Boundary-matched, so ONLY /api/v1/vendor-api[/…] is
                                           # affected; the HQ-only connector ADMIN routes live under
                                           # /api/v1/pos/vendor-connectors and keep full auth.
    "/api/v1/vision/edge",                  # Vision edge analyzer (mig 900): DUAL-AUTH, same shape as
                                           # /core/fix-pipeline above. The analyzer is a machine on a
                                           # store network with NO login, so the JWT requirement would
                                           # fire before the handler could check the credential it DOES
                                           # carry: a per-agent HMAC-SHA256 over `timestamp.body` with a
                                           # bounded clock skew. EVERY route under this prefix
                                           # self-gates in vision/router.py::_authenticate_agent
                                           # (default DENY; unknown agent / disabled agent / bad
                                           # signature / stale timestamp all return an identical 401 so
                                           # a probe learns nothing) and resolves its own org FROM THE
                                           # AGENT RECORD, because allowlisting also skips the org_id
                                           # rewrite. Boundary-matched, so ONLY /api/v1/vision/edge[/…]
                                           # is affected — every other /vision/* route keeps full auth
                                           # + org_id rewrite.
)

# Self-authenticating background sweeps: EVERY route ending in "/run-due" is invoked by pg_cron with
# no JWT and verifies its own `x-notify-secret` header inside the handler. Allowlisting the suffix
# lets the cron reach the handler (which still 403s on a wrong/absent secret) and is robust to new
# sweeps added by other modules. The full current set is enumerated in the platform-core handoff.
# "/promote-due" is the one secret-gated cron entrypoint that predates the naming convention
# (/commcalc/sales/promote-due, the hourly feed→raw_sales promotion): its cron job got the
# middleware's 401 on every tick — never reaching the handler's own verify_notify_secret — from the
# day this enforcement shipped (found 2026-09-01 while auditing net._http_response).
_RUN_DUE_SUFFIX = "/run-due"
_PROMOTE_DUE_SUFFIX = "/promote-due"

# ── WHICH PATHS ARE SELF-AUTHENTICATING SWEEPS — DERIVED, NEVER GUESSED (security review 2026-10-28) ─
# The two suffixes above used to be tested against the REQUEST PATH. That reads the wrong thing: a path
# is not evidence of which ROUTE it reached. 315 routes in this app end in a path PARAMETER, so asking
# for one of them with the literal value `run-due` produced a path ending in "/run-due" and the
# allowlist fired — skipping BOTH the auth requirement and the org_id rewrite:
#
#     PUT  /api/v1/commcalc/config/run-due?org_id=<any tenant>      (no token at all)
#     POST /api/v1/commcalc/calculate/run-due?org_id=<any tenant>   (no token at all)
#
# `save_config` and most of the other 314 carry no permission gate of their own — they rely on this
# middleware — so that was an unauthenticated write into, and an unauthenticated recalculation of,
# any tenant's data.
#
# THE FACT ALREADY HAS A HOME: the app's own route table declares exactly which paths are sweeps. A
# LITERAL (parameter-free) template ending in one of the suffixes is a cron entrypoint; a
# parameterised template can never become one, whatever is typed into it. So this dereferences
# `path_redact.route_templates` — the same walk that module already uses to derive "which URL
# segments are secrets" — rather than keeping a second list that would drift the day a sweep is added.
#
# NEVER A LOCKOUT. An empty derivation means "the route table could not be read", not "there are no
# sweeps", so `_is_public` falls back to the old suffix test there — 37 cron jobs must not 401 because
# a FastAPI internal changed shape. Break-glass CRON_PATH_LITERAL_ONLY=0 restores the pre-fix
# behaviour exactly, with one env change and no code rollback (same posture as REQUIRE_AUTH).
# Locked by harness_public_allowlist_lock.py.
# The derivation is memoised for ONE app, not in a dict keyed by app. A process serves a single
# FastAPI app whose route table is fixed once the app is built, so a dict here would be a map that
# only ever holds one entry and can only ever grow — which is the shape the bounded-cache
# lock exists to retire. Two module-level slots say the same thing in O(1), with nothing to evict and
# no TTL to forget. `_FALLBACK_CRON_PATHS` keeps the most recent SUCCESSFUL derivation so a later
# failure to read the route table falls back to a real answer instead of an empty one; it is derived,
# never hardcoded.
#
# The one thing the dict did that this does not: hold answers for SEVERAL apps at once. If two app
# objects alternated, each call would recompute instead of hitting. That is a trade made on purpose
# — a process serves one app, and the test suites that build a second one do so once — and the cost
# of being wrong is a recomputation, where the cost of the dict being wrong was unbounded memory.
_CRON_PATHS_FOR_APP_ID = None        # id() of the app the memo below was derived from
_CRON_PATHS_MEMO = None              # that app's literal cron paths
_FALLBACK_CRON_PATHS = None          # most recent successful derivation, from any app


class _CronPaths(dict):
    """The derived cron declaration: `{path: frozenset(methods)}`.

    A Mapping, so `path in cron_paths` keeps answering the PATH question exactly as the frozenset it
    replaced did — `_is_public` is unchanged and no caller that only wants the paths has to learn a
    new shape. `_public_method_ok` reads the VALUES, which is the half that was missing (access probe
    run 328; see `_public_method_ok`). A path mapped to an EMPTY set means "the route table declared
    no methods for it", which is read as "no method fact" and leaves the historical
    method-agnostic behaviour — never as "no method is allowed", which would strand a cron job."""

    __slots__ = ()


# ── WHICH ROUTES ARE CRON ENTRYPOINTS — THE HANDLER'S OWN QUESTION (index §CORE-59) ─────────────
# THE DEFECT THIS CLOSES (access probe run 335, 2026-11-30). The derivation below used to ask whether
# the route's TEMPLATE ends in "/run-due" or "/promote-due". That is a question about the route's
# NAME, and a name is not the fact. `_PROMOTE_DUE_SUFFIX` exists in this file precisely because ONE
# secret-gated sweep was named otherwise and "got the middleware's 401 on every tick — never reaching
# the handler's own verify_notify_secret"; the repair was to add that sweep's spelling. On 2026-11-30
# the outside probe measured three more in exactly that state, each refused 401 by this middleware
# while its correctly-named sibling answered 403 from the handler:
#
#     POST /api/v1/closing/derive-due                             "pg_cron entrypoint"
#     POST /api/v1/crm/run-reminders                              "pg_cron via pg_net, every 15 min"
#     POST /api/v1/storeops/payroll/approvals/run-weekly-notice   "pg_cron entrypoint"
#
# THE FACT, AND ITS ONE HOME. A cron entrypoint is a route whose HANDLER ASKS FOR THE HOUSE RUN
# SECRET. It is declared in the route's own signature, it cannot be spelled wrong, and a sweep added
# tomorrow registers itself the moment it asks. This is the SAME move §CORE-50 made when it stopped
# reading the request path and started reading the route table — one step further in, to the thing
# that actually declares the fact.
#
# STRICTLY NARROWER THAN THE SUFFIX TEST, never wider: the smuggling class §CORE-48/50 closed stays
# closed twice over — a parameterised template is still excluded, AND `/commcalc/config/{period}` does
# not ask for the secret, so no value typed into a URL can make it a sweep. The obligation that makes
# this safe — a route that asks for the secret must VERIFY it through `core.run_secret` — is locked at
# build time by `harness_public_allowlist_lock.py` §H, which fails the build on a route that asks and
# does not verify.
_CRON_SECRET_PARAM = "x_notify_secret"


def declares_cron_secret(endpoint) -> bool:
    """Does this route ASK for the house run secret? The ONE home for "is this a cron entrypoint".

    Reads the endpoint's declared parameters — the header a JWT-less scheduler presents — by NAME and
    by FastAPI `alias`, so `x_notify_secret` and `Header(alias="X-Notify-Secret")` are one answer.

    AND THE OTHER SHAPE, or the class is not closed. A handler may take the whole `Request` and read
    `request.headers.get("x-notify-secret")` instead of declaring a parameter — `recovery.run_due`
    does, and a signature-only answer misses it, which is the same "one spelling of the fact" defect
    one level down. So the handler's own source is asked for the header by name as well. The only way
    that can be wrong is to include a route that MENTIONS the header without verifying it, and
    `harness_public_allowlist_lock.py` §H2 FAILS THE BUILD on exactly that — a wrong answer here
    breaks the build instead of quietly widening the public surface.

    Never raises: it runs while the route table is being derived on the first request, and the result
    is memoised with that derivation."""
    try:
        import inspect
        for name, prm in inspect.signature(endpoint).parameters.items():
            if str(name).lower().replace("-", "_") == _CRON_SECRET_PARAM:
                return True
            alias = getattr(prm.default, "alias", None)
            if alias and str(alias).lower().replace("-", "_") == _CRON_SECRET_PARAM:
                return True
        src = inspect.getsource(endpoint)
        return _CRON_SECRET_PARAM in str(src).lower().replace("-", "_")
    except Exception:
        return False


def _cron_literal_only() -> bool:
    return os.environ.get("CRON_PATH_LITERAL_ONLY", "1").lower() not in ("0", "false", "no", "off")


def cron_paths_for_app(app):
    """The LITERAL cron entrypoints this app declares, as a frozenset of full paths. Memoised.

    Empty frozenset when the route table cannot be read — `_is_public` reads that as "fall back",
    never as "there are no sweeps". Never raises (it runs on every request)."""
    global _FALLBACK_CRON_PATHS, _CRON_PATHS_FOR_APP_ID, _CRON_PATHS_MEMO
    try:
        if app is None:
            return _FALLBACK_CRON_PATHS or frozenset()
        key = id(app)
        hit = _CRON_PATHS_MEMO if key == _CRON_PATHS_FOR_APP_ID else None
        if hit is None:
            from app.core.path_redact import route_rows
            acc = {}
            for t, methods, endpoint in route_rows(app):
                if not (isinstance(t, str) and "{" not in t):
                    continue
                # The HANDLER's own declaration, not the template's spelling (§CORE-59). The suffix
                # test survives ONLY as a safety net for a route whose signature cannot be read at
                # all — never as the primary fact, and never a lockout for the 43 that can.
                if not (declares_cron_secret(endpoint)
                        or t.endswith(_RUN_DUE_SUFFIX) or t.endswith(_PROMOTE_DUE_SUFFIX)):
                    continue
                acc.setdefault(t, set()).update(m for m in (methods or ()) if m)
            hit = _CronPaths((t, frozenset(ms)) for t, ms in acc.items())
            _CRON_PATHS_FOR_APP_ID, _CRON_PATHS_MEMO = key, hit
            if hit:
                _FALLBACK_CRON_PATHS = hit
        return hit
    except Exception:
        return _FALLBACK_CRON_PATHS or frozenset()

# token -> (identity, expiry_epoch), positive results only. identity is the 4-tuple returned by
# _resolve_identity: (authenticated, super_admin, member_orgs, default_org). Caching the whole
# membership SET (not a single org) lets a login switch active tenants — a new x-active-org header on
# the SAME token — with no re-auth and no cache bust; the per-request header pick is pure/cheap.
#
# BOUNDED BY CONSTRUCTION (index §CORE-19, load test 2026-10-28). This was a bare dict: entries
# expired but were never deleted and there was no cap, so it grew for the life of the worker. The
# key is the TOKEN, which the auth service re-mints on every refresh, so the key space is not
# bounded by the number of users — 1,000 logins refreshing through a day is tens of thousands of
# dead entries per worker, held until the next deploy. `TTLCache` is the one home for that
# bookkeeping; the TTL and the semantics below are unchanged. `IDENTITY_CACHE_MAX` tunes the cap.
_TTL = 60.0
_cache = _ttl_cache.TTLCache(ttl=_TTL, cap=_ttl_cache.cap_from_env("IDENTITY_CACHE_MAX", 8192))

# Header by which the client declares which of its tenants it is acting as. Client-supplied and
# therefore UNTRUSTED — always verified against the login's membership set before it is honored.
_ACTIVE_ORG_HEADER = "x-active-org"

# ── Admin "view as employee" (2026-08-06) ───────────────────────────────────────────────────────
# The impersonation grant + the single-use "the employee just typed their password" marker. Both are
# server-minted and server-verified; see app/core/impersonation.py for the mechanism + threat model.
from app.core import impersonation as _imp                       # noqa: E402  (module-level, no cycle)

_IMPERSONATE_HEADER = _imp.IMPERSONATE_HEADER                     # "x-impersonate"
_REAUTH_HEADER = _imp.REAUTH_HEADER                               # "x-impersonate-reauth"


def _raw_header(scope, name: str) -> str:
    """Cheap single-key probe over the RAW ASGI header list. Used to answer "is this an impersonated
    request?" without building the full headers dict, so the 100% case (no header) stays byte-identical
    in cost as well as in behaviour."""
    want = name.encode()
    for k, v in (scope.get("headers") or ()):
        if k.lower() == want:
            try:
                return v.decode().strip()
            except Exception:
                return ""
    return ""


def _client_ip_from(scope, headers) -> str:
    """This request's client address. DEREFERENCES `app.core.client_ip` — the ONE home for the
    question (security review 2026-10-28). It used to read the LEFTMOST `X-Forwarded-For` entry,
    which is whatever the client typed, so the rate limiter, the IP block list and the access log's
    `ip` column were all attacker-controlled. See that module for the hop-count switch."""
    from app.core import client_ip as _cip
    return _cip.from_scope(scope, headers)


async def _reject_impersonation(send, reason: str):
    """A present-but-unusable impersonation grant. ALWAYS a rejection — there is deliberately no
    "carry on as the admin" outcome, because the UI would still be showing the impersonation banner
    while the session silently regained admin rights. `code` lets the client exit cleanly."""
    msg = {
        "not_actor": "This impersonation session does not belong to your login.",
        "ended": "That impersonation session has been ended.",
        "expired": "That impersonation session has expired.",
        "target_revoked": "That employee's access has been removed, so the session was ended.",
        "disabled": "Impersonation is turned off for this company.",
        "unavailable": ("Impersonation could not be verified right now because a backend service is "
                        "temporarily unavailable. Nothing was changed - please retry in a moment."),
    }.get(reason, "That impersonation session is no longer valid.")
    code = "impersonation_unavailable" if reason == "unavailable" else "impersonation_invalid"
    status = 503 if reason == "unavailable" else 401
    import json as _json
    body = _json.dumps({"detail": msg, "code": code}).encode()
    hdrs = [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]
    if status == 503:
        hdrs.append((b"retry-after", b"1"))
    await send({"type": "http.response.start", "status": status, "headers": hdrs})
    await send({"type": "http.response.body", "body": body})


async def _reject_impersonation_forbidden(send, path: str):
    body = (b'{"detail":"That action is not available while you are viewing the app as another '
            b'employee. Exit the impersonated session first.","code":"impersonation_forbidden"}')
    await send({"type": "http.response.start", "status": 403,
                "headers": [(b"content-type", b"application/json"),
                            (b"content-length", str(len(body)).encode())]})
    await send({"type": "http.response.body", "body": body})


async def _reject_unattributable(send):
    """The write journal could not be written. A change made while wearing someone else's face that
    we cannot attribute to the real human must NOT happen — refuse rather than lose the audit."""
    body = (b'{"detail":"This change was blocked because the impersonation audit record could not be '
            b'written. Nothing was changed - please retry, or exit the impersonated session.",'
            b'"code":"impersonation_audit_unavailable"}')
    await send({"type": "http.response.start", "status": 503,
                "headers": [(b"content-type", b"application/json"),
                            (b"retry-after", b"1"),
                            (b"content-length", str(len(body)).encode())]})
    await send({"type": "http.response.body", "body": body})


def _with_active_org(scope, org: str):
    """Return a scope whose `x-active-org` header is FORCED to `org` (the grant's tenant). The
    client-supplied value is dropped, not merged: while impersonating, the tenant is not the
    caller's to choose."""
    want = _ACTIVE_ORG_HEADER.encode()
    hdrs = [(k, v) for (k, v) in (scope.get("headers") or ()) if k.lower() != want]
    hdrs.append((want, str(org).encode()))
    return {**scope, "headers": hdrs}


def _enabled() -> bool:
    return os.environ.get("MULTI_TENANT_ENFORCE", "").lower() in ("1", "true", "yes")


def _require_auth() -> bool:
    """Kill switch. Default ON when unset; REQUIRE_AUTH=0/false/no/off reverts to old pass-through."""
    return os.environ.get("REQUIRE_AUTH", "1").lower() not in ("0", "false", "no", "off")


def _identity_503() -> bool:
    """Break-glass for the 2026-08-03 honesty change. Default ON when unset; IDENTITY_BACKEND_503=0
    restores the old swallow-and-return-[] behaviour byte-for-byte (see module docstring)."""
    return os.environ.get("IDENTITY_BACKEND_503", "1").lower() not in ("0", "false", "no", "off")


def _ambiguous_tenant_strict() -> bool:
    """Break-glass for the 2026-08-09 ambiguous-tenant fail-closed. Default ON when unset;
    AMBIGUOUS_TENANT_STRICT=0 restores the old behaviour in which a login belonging to SEVERAL tenants,
    sending no `x-active-org` and having no `is_default_org` row, was silently answered as whichever
    membership happened to be created FIRST. Same never-strand-the-operator posture as REQUIRE_AUTH /
    STRICT_MEMBERSHIP / IDENTITY_BACKEND_503."""
    return os.environ.get("AMBIGUOUS_TENANT_STRICT", "1").lower() not in ("0", "false", "no", "off")


def _strict_membership() -> bool:
    """Break-glass for the 2026-08-05 empty-membership fail-closed (H2). Default ON when unset;
    STRICT_MEMBERSHIP=0 restores the pre-2026-08-05 pass-through in which a verified login with NO
    app_users row skipped the org rewrite and the CLIENT-SUPPLIED org_id was honored. Same
    never-strand-the-operator posture as REQUIRE_AUTH / IDENTITY_BACKEND_503 / TWOFA_ENFORCE."""
    return os.environ.get("STRICT_MEMBERSHIP", "1").lower() not in ("0", "false", "no", "off")


class IdentityBackendUnavailable(Exception):
    """The MEMBERSHIP STORE could not be read — as distinct from the token being bad.

    Raised only after the bearer token has ALREADY verified, so it can never be confused with an
    authentication failure. The middleware turns it into a 503; it must never reach the app (the one
    call site catches it), and it never grants access: like the 401 path, no request carrying it ever
    reaches a handler, so this is strictly fail-closed."""

    def __init__(self, original: BaseException) -> None:
        self.original = original
        super().__init__(str(original))


# ── 2FA enforcement (auth-hardening 2026-07-17) — ADDITIVE, super-admin always bypassed ─────────────
# Break-glass: TWOFA_ENFORCE default ON, but per-tenant policy defaults OFF (NULL twofa_policy → mode
# 'off'), so a deploy locks NObody out. Set TWOFA_ENFORCE=0 to kill enforcement globally (a bad deploy
# can't strand the owner). A missing mig 711 column → the policy read errors → treated 'off' → no-op.
_TWOFA_TTL = 60.0
# org_id -> policy_dict. Keyed by tenant, so it was never the unbounded one — but it reads the same
# one home as its neighbours so there is a single eviction rule in this module, not three.
_twofa_cache = _ttl_cache.TTLCache(ttl=_TWOFA_TTL,
                                   cap=_ttl_cache.cap_from_env("TENANT_POLICY_CACHE_MAX", 1024))


def _twofa_enforce() -> bool:
    return os.environ.get("TWOFA_ENFORCE", "1").lower() not in ("0", "false", "no", "off")


def _tenant_2fa_policy(org: str) -> dict:
    """Best-effort cached read of a tenant's twofa_policy. {'mode':'off'} on any error / un-run mig 711
    (→ no enforcement). Normalized to a safe shape here (independent of the router's copy)."""
    now = time.time()
    hit = _twofa_cache.get(org)
    if hit is not None:
        return hit
    policy = {"mode": "off", "required_roles": []}
    try:
        from app.core.database import get_supabase
        rows = (get_supabase().schema("storeops").table("tenants").select("twofa_policy")
                .eq("org_id", org).limit(1).execute().data) or []
        raw = rows[0].get("twofa_policy") if rows else None
        if isinstance(raw, dict):
            m = str(raw.get("mode") or "off").lower()
            policy["mode"] = m if m in ("off", "optional", "required") else "off"
            rr = raw.get("required_roles")
            if isinstance(rr, list):
                policy["required_roles"] = [str(r) for r in rr if str(r).strip()]
    except Exception:
        policy = {"mode": "off", "required_roles": []}
    _twofa_cache.put(org, policy)
    return policy


# ── THE INDIVIDUAL CONTRIBUTOR'S REACH, ENFORCED BY THE SERVER (owner directive 2026-11-04) ──────
# Owner: *"Manan was able to go past it and also see the adjustment hours, this should not be allowed
# for any sales reps, fix the permissions accordingly."* Measured the same day: the ONLY thing keeping
# a rep off `/storeops/timeclock` (Hours Adjustment) was browser code — `lib/rbac.ts`, which admitted
# the whole `/storeops/**` subtree because the rep could see the `/storeops` menu row — and the API
# behind it asked nothing at all. A gate that lives in the browser is not a gate.
#
# So the API answers for itself, here, before any handler runs. TWO dereferences and no new rule:
#   WHO is confined  → `storeops.router.role_is_self_scoped` (§6j / §14w), the one answer the payout
#                      surfaces and `/me` already ask. A store manager is not an individual
#                      contributor, so a store manager is NOT confined.
#   WHAT they reach  → `app.core.rep_surface.api_allowed` (the one declaration `/me` also serves to
#                      the menu), DEFAULT DENY.
# A super-admin returns above this and is never confined. An impersonated session is handled by
# `_handle_impersonated` and is deliberately excused: an admin viewing the app AS a rep must see what
# that rep sees, and that path has its own refusal registry (`is_forbidden_while_impersonating`).
#
# BREAK-GLASS `REP_CONFINE=0`, the same never-strand-anyone posture as REQUIRE_AUTH / TWOFA_ENFORCE:
# this is the one change in this file that can refuse a request a tenant's staff make every day, and
# an operator must be able to lift it with one env change and no code rollback.
_REP_TTL = float(os.environ.get("REP_SCOPE_TTL", "60"))
_rep_cache = _ttl_cache.TTLCache(ttl=_REP_TTL,
                                 cap=_ttl_cache.cap_from_env("REP_SCOPE_CACHE_MAX", 1024))


def _rep_confine() -> bool:
    return os.environ.get("REP_CONFINE", "1").lower() not in ("0", "false", "no", "off")


def _is_individual_contributor(org: str, role) -> bool:
    """Cached `role_is_self_scoped(org, role)`. Any failure reads as NOT confined — an unreadable
    roles table must never start refusing requests that worked a second ago (the 2026-10-03 lesson:
    unreadable is its own state, and it is never the restrictive one on a hot path)."""
    key = (str(org or ""), str(role or ""))
    hit = _rep_cache.get(key)
    if hit is not None:
        return bool(hit[0])
    try:
        from app.modules.storeops.router import role_is_self_scoped
        out = bool(role_is_self_scoped(org, role))
    except Exception:
        out = False
    _rep_cache.put(key, (out,))
    return out


# THE ROLE'S OWN PERMISSIONS ROW, cached beside the self-scope answer and for the same reason: this
# runs on requests a tenant's staff make every day. Unreadable reads as "no switches", never as a
# refusal (★ NO LOCKOUT ★ — the 2026-10-03 lesson, again).
_rep_perms_cache = _ttl_cache.TTLCache(ttl=_REP_TTL,
                                       cap=_ttl_cache.cap_from_env("REP_SCOPE_CACHE_MAX", 1024))


def _role_switches(org: str, role) -> dict:
    key = (str(org or ""), str(role or ""))
    hit = _rep_perms_cache.get(key)
    if hit is not None:
        return hit[0]
    try:
        from app.modules.storeops.router import _role_permissions
        out = dict(_role_permissions(org, (role or "").strip()) or {})
    except Exception:
        out = {}
    _rep_perms_cache.put(key, (out,))
    return out


def _tenant_nav_hidden(org: str) -> list:
    """The pages this tenant's BUSINESS TYPE hides (`core.tenant_vertical.nav_hidden`, index §35),
    cached beside the role's switches. A business type that hides a page does not have that screen,
    so a confined employee's grant for it is not theirs either (§CORE-33.7). Unreadable reads as
    "hides nothing", never as a refusal (★ NO LOCKOUT ★)."""
    key = ("__vertical__", str(org or ""))
    hit = _rep_perms_cache.get(key)
    if hit is not None:
        return hit[0]
    try:
        from app.core.database import get_supabase
        from app.modules.core import verticals as _vert
        out = list(_vert.vertical_context(get_supabase(), org)["vertical"].get("nav_hidden") or [])
    except Exception:
        out = []
    _rep_perms_cache.put(key, (out,))
    return out


def _rep_surface_refusal(org: str, role, path: str, method: str, cron_paths=None):
    """The refusal sentence for a confined caller reaching a path their surface does not carry, else
    None. TWO ways it can be refused, and the second one is the admin's:
      • the declaration never granted it — default deny, `api_allowed`;
      • the declaration grants it but THIS ROLE has the screen switched off on the Roles screen, so
        the surface is not theirs and neither are its calls (§CORE-33.6). A switch can only
        subtract: it never opens a path the declaration refuses.

    ★ AND IT STANDS DOWN ON A PATH THE PLATFORM DECLARED PUBLIC ★ (found from outside 2026-12-05,
    access probe run 340, module `billing`; index §CORE-70). This gate asked the confined
    employee's OWN surface and nothing else, so a world-readable path was closed to the one person
    it was built for. Measured on production, signed in as a real NY LOGISTICS sales rep:

        GET /api/v1/billing/public-pricing   anon -> 200   rep -> 403 not_your_access
        GET /health                          anon -> 200   rep -> 403 not_your_access
        GET /api/v1/pos/public/w9/<token>    anon -> 404   rep -> 403 not_your_access

    85 declared-public operations, 17 of them GETs, including the emailed one-use links an employee
    opens while signed in — their own HR onboarding, their own W-9, any notification download.

    THE CLASS is the run-327 class exactly (`app/core/router_gate.py`): "is this path public" has
    ONE home, `public_surface_allows`, and a second independent gate did not dereference it. It is
    not a hole, and not a trade: a stranger already reads every one of these with no credential at
    all, so refusing the employee buys no protection and only takes a screen away — ★ NO LOCKOUT ★
    is a defect of the same weight as a leak. The stand-down is exactly as wide as the declaration:
    method scoping is honoured, prefixes match at a segment boundary, and the handler's own
    mechanism (a one-use token, a cron secret, a verified JWT) still decides the rest.

    `cron_paths` is the WHOLE question (§CORE-59): omitting it is not "no cron paths" but the
    middleware's name-suffix fail-safe, so the caller that has the app passes the app's own answer.
    """
    if not _rep_confine():
        return None
    if public_surface_allows(path, method, cron_paths=cron_paths):
        return None                       # declared public — this gate is not what may refuse it
    from app.core import rep_surface as _rs
    if _rs.api_allowed(path, method) and not _rs.api_switchable(path, method):
        return None                       # declared and un-switchable — the hot path, still no role read
    if not _is_individual_contributor(org, role):
        return None
    switches = _role_switches(org, role)
    hidden = _tenant_nav_hidden(org)
    if _rs.api_allowed(path, method, role_perms=switches, nav_hidden=hidden):
        return None
    return _rs.refusal(path, method, role_perms=switches, nav_hidden=hidden)


def _tenant_needs_2fa(org: str, role, twofa_enabled) -> bool:
    """Does THIS (org, user) require 2FA? Middleware enforces tenant-wide 'required' (optionally
    role-scoped). 'optional' is user-opt-in (twofa_enabled); 'off' → never."""
    policy = _tenant_2fa_policy(org)
    mode = policy.get("mode")
    if mode == "off":
        return False
    if mode == "required":
        rr = policy.get("required_roles") or []
        return (not rr) or ((role or "") in rr)
    return bool(twofa_enabled)   # optional → only the users who turned it on


def _twofa_marker_ok(token: str, uid: str, org: str) -> bool:
    """Verify the stateless x-2fa-token for this login/org. FAILS OPEN on a verifier import/error so a
    library glitch can never lock anyone out (the safe direction under 'never strand the owner')."""
    try:
        from app.modules.core.auth_security import twofa_token_valid_for, now_ts
        return twofa_token_valid_for(token, uid, org, now_ts())
    except Exception:
        return True


def _admin_2fa_enforce() -> bool:
    """Require a valid 2FA marker for SUPER-ADMIN requests (Security Controls Spec §1, item 10). Default
    OFF — behaviour-changing (a super-admin who hasn't enrolled 2FA would be prompted to), so an operator
    enables it deliberately after super-admins enroll. The 2FA enroll/verify endpoints live under the
    allowlisted /core/me prefix, so a super-admin can always reach them to obtain a marker. Because the
    marker EXPIRES (12h session / 30d device), this also TIME-BOXES the standing super-admin's elevated
    access — they must re-verify periodically. Break-glass ADMIN_2FA_ENFORCE=0."""
    return os.environ.get("ADMIN_2FA_ENFORCE", "").lower() in ("1", "true", "yes")


def _twofa_marker_uid_ok(token: str, uid: str) -> bool:
    """Valid 2FA marker for THIS login, any org — super-admins are cross-tenant, so the org the marker
    was minted for is not the point; 'did this human do 2FA recently' is. FAILS OPEN on verifier error."""
    try:
        from app.modules.core.auth_security import verify_2fa_token, now_ts
        p = verify_2fa_token(token, now_ts())
        return bool(p and p.get("a") == (uid or ""))
    except Exception:
        return True


async def _reject_2fa(send):
    body = b'{"detail":"two-factor authentication required","code":"2fa_required"}'
    await send({"type": "http.response.start", "status": 401,
                "headers": [(b"content-type", b"application/json"),
                            (b"content-length", str(len(body)).encode())]})
    await send({"type": "http.response.body", "body": body})


async def _reject_session(send, verdict: str):
    """Server-side session control (session_guard) ended this session. 401 so the client tears down
    and returns to login; distinct `code` lets the UI show "signed out for inactivity" vs "session
    expired" instead of a generic auth error."""
    if verdict == "absolute":
        detail, code = ("Your session has reached its maximum length. Please sign in again.",
                        "session_expired")
    else:
        detail, code = ("You were signed out due to inactivity. Please sign in again.",
                        "session_idle")
    import json as _json
    body = _json.dumps({"detail": detail, "code": code}).encode()
    await send({"type": "http.response.start", "status": 401,
                "headers": [(b"content-type", b"application/json"),
                            (b"content-length", str(len(body)).encode())]})
    await send({"type": "http.response.body", "body": body})


async def _session_guard_verdict(token, uid, org, role, scope, headers):
    """Return 'ok' unless SESSION_ENFORCE is on AND the session has timed out. Best-effort and
    fail-open: any error resolves to 'ok' so a logging fault can never strand a valid login. Impersonated
    requests never reach here (they take `_handle_impersonated`), so they are unaffected by design."""
    try:
        from app.core import session_guard as _sg
        if not _sg.enforce():
            return "ok"
        sid = _sg.session_id_from_token(token, fallback_uid=uid)
        return await asyncio.to_thread(
            _sg.touch, sid, auth_id=uid, org_id=org, role=role,
            ip=_client_ip_from(scope, headers))
    except Exception:
        return "ok"


def _is_public(path: str, cron_paths=None) -> bool:
    """Is this path on the public allowlist? PURE.

    `cron_paths` is the DERIVED set of literal cron entrypoints (see `cron_paths_for_app`). When it is
    non-empty the sweep allowlist is membership in that set, so a parameterised route can never be
    reached unauthenticated by typing a sweep's name into it. None/empty ⇒ the route table could not be
    read ⇒ fall back to the historical suffix test rather than stranding the cron jobs."""
    if path in _PUBLIC_EXACT:
        return True
    for p in _PUBLIC_PREFIXES:
        if path == p or path.startswith(p + "/"):
            return True
    if cron_paths and _cron_literal_only():
        return path in cron_paths
    return path.endswith(_RUN_DUE_SUFFIX) or path.endswith(_PROMOTE_DUE_SUFFIX)


# METHOD SCOPING for allowlisted paths. An entry here means "public for THESE methods only"; every other
# method on that same path falls through to the normal auth + org_id-rewrite path (and then the handler's
# own permission gate). A path NOT listed keeps today's method-agnostic behaviour.
#   · /api/v1/core/auth-config — GET is read by the login page BEFORE sign-in; the PUT that FLIPS the
#     global enforce-login flag must never be anonymous (2026-08-05 security hardening).
#   · /api/v1/remediation/whatsapp-webhook — Meta only ever calls GET (verify handshake) and POST
#     (inbound + delivery-status callback); nothing else on that path should skip authentication.
#   · /api/v1/billing/public-pricing — GET is the anonymous price list + trial terms the marketing
#     site renders pre-login. It is READ-ONLY by construction (the handler has no write path), and
#     scoping it here means any future method on that same path authenticates normally.
_PUBLIC_METHODS = {
    "/api/v1/core/auth-config": ("GET",),
    "/api/v1/core/my-tenants": ("GET",),   # read-only tenant list; only GET is public, any other
                                           # method on this path authenticates normally.
    "/api/v1/billing/public-pricing": ("GET",),
    # Pub/Sub only ever POSTs. Scoping it stops a future GET on the same path being public by
    # inheritance — the exact mistake the whatsapp entry below was widened by until 2026-08-05.
    "/api/v1/vision/google/events": ("POST",),
    "/api/v1/remediation/whatsapp-webhook": ("GET", "POST"),
    # Resend only ever POSTs its delivery events; no other method on this path is public.
    "/api/v1/notify/email-webhook": ("POST",),
    # The vendor pulls with GET and posts status back with POST, and the router declares nothing else.
    # Scoped so a future sibling method on either path is not public by inheritance.
    "/api/v1/vendor-api/orders": ("GET",),
    "/api/v1/vendor-api/orders/{order_id}/status": ("POST",),
}


def _public_method_ok(path: str, method: str, cron_paths=None) -> bool:
    """PURE. For an ALREADY-allowlisted path, is this HTTP method one of the public ones? True for any
    path with no method restriction (today's behaviour for everything not in _PUBLIC_METHODS).

    A CRON SWEEP IS SCOPED TO THE METHODS IT DECLARES — DERIVED, NEVER LISTED (access probe run 328,
    2026-11-24, index §CORE-50). The 2026-10-28 fix stopped a PARAMETERISED path being reached by
    typing "run-due" into it, and left the METHOD axis open: a literal sweep path was public for
    EVERY method, and FastAPI routes a different method on that same path to whatever parameterised
    route also matches it. Measured anonymously on production, no Authorization header at all:

        GET /api/v1/storeops/salary-advance/additional-payroll/run-due   -> 500
        (each of the other 38 sweep paths                                -> 405)

    The 405s are the middleware standing down and route matching refusing the method. The 500 is
    `GET /salary-advance/additional-payroll/{period}` — a payroll read with no permission gate of its
    own — actually running for a stranger with `period="run-due"`. Its static sibling is
    `PATCH /api/v1/commcalc/connectors/{cid}`, an unauthenticated WRITE handler reachable the same
    way. Neither leaked, only because the smuggled segment must be the literal string "run-due",
    which is no period and no uuid. That is an accident of the string, not a gate.

    The fact has a home: the route table declares which methods a sweep serves, so a sweep is public
    for those and no others. This is the same move _PUBLIC_METHODS makes by hand, whose own comment
    says it exists to stop "a future GET on the same path being public by inheritance".

    NEVER A LOCKOUT. No derivation, or a path with no declared methods, means "no method fact" and
    the historical behaviour stands — 37 cron jobs must not 401 because a route table could not be
    read."""
    allowed = _PUBLIC_METHODS.get(path)
    if allowed is None:
        allowed = (cron_paths or {}).get(path) if hasattr(cron_paths, "get") else None
    return True if not allowed else (method or "").upper() in allowed


# A declared-public path whose HANDLER verifies a caller identity of its own, so refusing an
# ANONYMOUS request is the correct answer there and not a lockout. Allowlisting these skips the
# middleware's JWT requirement and the org_id rewrite for a reason stated beside each entry above —
# a multi-tenant login with no active org must still be able to list its companies — but the handler
# then verifies the credential itself.
#
# THE TEST, stated once (sharpened 2026-11-26, access probe run 330). Ask what the INTENDED caller
# presents, and what the handler does with a request that presents nothing:
#   · it presents a CREDENTIAL OF ITS OWN (a JWT, a shared verify token, an HMAC signed under a
#     secret only it holds) → an empty request proves nothing, so 401/403 is the right answer and
#     the path belongs HERE;
#   · it presents a CAPABILITY it was HANDED (a one-use link token, an HMAC download token, a QR
#     capability) → the token travels IN THE URL, so an anonymous caller IS the intended caller, a
#     bad token is answered by the handler's own uniform 404, and a 401/403 there means a gate
#     refused before the handler ever read the token. That is the lockout
#     `security_probe.LOCKED_OUT` reports, and it is how `/api/v1/pos/public/w9/{token}` — the link
#     a wholesale customer is emailed to return their Form W-9 — was dead on production.
# Read by the outside probe (§CORE-42) and by the in-process companion control
# (tests/integration/test_public_path_reaches_its_handler.py) — never copied into either.
_PUBLIC_SELF_IDENTIFYING = (
    "/api/v1/core/me",                    # token-verified whoami
    "/api/v1/core/bootstrap",             # the caller's own memberships
    "/api/v1/core/my-tenants",            # the caller's own tenant list
    "/api/v1/core/fix-pipeline",          # DUAL-AUTH: least-privilege secret OR a super-admin JWT
    # Meta's webhook. GET is the verification handshake — it echoes hub.challenge only when
    # hub.verify_token equals WHATSAPP_VERIFY_TOKEN, and answers 403 "verification failed" to every
    # request that cannot show it, identically whether the token is absent or wrong. POST verifies
    # X-Hub-Signature-256 under WHATSAPP_APP_SECRET and fails CLOSED when the secret is unset.
    "/api/v1/remediation/whatsapp-webhook",
    # The vision edge analyzer. Verifies x-vision-agent + an HMAC over the raw body under the
    # agent's own enrolled secret, and makes every failure mode indistinguishable (401) on purpose
    # so a guessed agent_key learns nothing. org_id comes from the authenticated agent, never the
    # request. The whole /edge prefix — config, enroll, heartbeat, ingest, stream — is one door.
    "/api/v1/vision/edge",
    # The POS special-order vendor-facing inbound API (§CORE-59). The vendor's own opaque bearer
    # token IS the auth: `pos/vendor_api._connector_from_token` answers 401 to an absent, unknown,
    # inactive or unverifiable token — identically, so a guessed token learns nothing — and resolves
    # (org_id, vendor_key) from the matched CONNECTOR ROW, never from the request. So a 401 to an
    # anonymous caller here is the handler ANSWERING, not a lockout. Declared 2026-11-30 because the
    # integration test `test_public_path_reaches_its_handler` correctly refused the prefix without
    # it: declaring a path public is only half of saying what "public" means for it.
    "/api/v1/vendor-api",
)


def public_path_verifies_its_own_caller(path: str) -> bool:
    """PURE. Is this declared-public path one whose handler verifies a caller itself, so that a 401
    to an anonymous request is correct rather than a lockout? Boundary-matched, like the prefixes."""
    p = str(path or "")
    return any(p == q or p.startswith(q + "/") for q in _PUBLIC_SELF_IDENTIFYING)


def public_surface_allows(path: str, method: str, cron_paths=None) -> bool:
    """★ THE ONE HOME for "has the platform declared this path public for this method". PURE.

    `_is_public` answers the PATH and `_public_method_ok` the METHOD; asking only one of them is
    asking half the question. This function is the whole answer, and it is what the middleware's own
    dispatch branch asks — so a caller that dereferences it cannot drift from what the middleware
    actually does.

    WHY IT IS PUBLIC (2026-11-23, access probe run 327). A router-level `APIRouter(
    dependencies=[...])` auth gate runs BEFORE the endpoint body, for EVERY route the router mounts
    — including the ones declared public here. The POS router's gate had no way to ask this question
    and so asked for a signed-in member on `/api/v1/pos/public/w9/{token}`, the link a wholesale
    customer is emailed to return their Form W-9. Measured on production: every anonymous caller got
    `401 {"detail":"sign in to perform this action"}`, the token never read. A declaration nobody can
    dereference is not a declaration, and a lockout is a defect of the same weight as a leak.

    Every router-level auth gate therefore ASKS this (see `app/core/router_gate.stand_down`), and
    `harness_router_gate_dereference.py` fails the build if one stops asking or a second copy of the
    answer appears."""
    return (bool(_is_public(path, cron_paths=cron_paths))
            and bool(_public_method_ok(path, method, cron_paths=cron_paths)))


def _fetch_memberships(client, uid):
    """Every app_users row for this auth_id, earliest first. The rows carry role + twofa_enabled (used
    by the 2FA gate) when those columns exist. ANY SUBSET OF COLUMNS (index §4b.1, 2026-09-22): the
    rows are read WHOLE (`select("*")`) and the callers take the mig-706/711 columns when present —
    a missing twofa_enabled just means 2FA-off, exactly as before — so an un-run migration can never
    break identity resolution AND can never hide another migration's column (the former column-set
    ladder could: one absent older column dropped every newer one).

    2026-08-03 posture kept: a read that fails is a DB failure, not a schema one, and RAISES
    IdentityBackendUnavailable instead of returning `[]`. Returning `[]` there was read upstream as
    "verified user with no app_users row", which skips the org_id rewrite and honors the
    CLIENT-SUPPLIED org_id: a DB hiccup used to silently downgrade tenant isolation.
    IDENTITY_BACKEND_503=0 restores the old `[]` exactly."""
    try:
        tbl = client.schema("storeops").table("app_users")
    except Exception as exc:               # cannot even build the query → the client itself is dead
        if not _identity_503():
            return []
        raise IdentityBackendUnavailable(exc)
    try:
        return (tbl.select("*").eq("auth_id", uid).order("created_at").execute().data) or []
    except Exception as exc:
        if not _identity_503():
            return []                      # break-glass: pre-2026-08-03 behaviour, byte-for-byte
        raise IdentityBackendUnavailable(exc)


def _resolve_identity(token: str):
    """Verify the Supabase JWT and resolve the login's MEMBERSHIP set. Cached (positive only).

    Returns (authenticated, super_admin, member_orgs, default_org, org_info, uid):
      • org_info = {org_id: {"role","twofa_enabled"}} for the 2FA gate (additive; empty pre-migration).
      • uid = the auth account id (for verifying the 2FA marker binds to this login).
    The first four elements are UNCHANGED in meaning from before:
      (True,  True,  (...),      _,   …) — verified SUPER-ADMIN → NO rewrite, client org_id honored.
      (True,  False, (orgs...),  org, …) — verified normal user → rewrite org_id to the ACTIVE org.
      (True,  False, (),         None,…) — verified user with NO app_users row → no rewrite.
      (False, False, (),         None,…) — token missing/expired/unverifiable → caller must REJECT.

    RAISES `IdentityBackendUnavailable` (2026-08-03) when the token verified but the membership
    store could not be READ — the caller answers 503, never 401. It is never raised for a
    token problem, and never when there is no token at all (the caller skips this function).

    Blocking — call via to_thread. Negative results are NOT cached, so a transient Supabase hiccup
    never pins a good user out for the TTL, and an expired token re-checks on refresh. Nor is an
    IdentityBackendUnavailable cached: the next request re-tries, so recovery is automatic."""
    now = time.time()
    hit = _cache.get(token)
    if hit is not None:
        return hit
    # ── STEP 1 — TOKEN VERIFICATION. Missing / expired / forged / unverifiable, or the auth service
    # itself refusing: ALL of these are genuine authentication failures and return the SAME
    # unauthenticated tuple this function has always returned, so the caller emits the byte-identical
    # 401. This block is deliberately as broad as the old one — nothing about 401 behaviour moves.
    try:
        from app.core.database import get_supabase_admin
        resp = get_supabase_admin().auth.get_user(token)
        user = getattr(resp, "user", None) or resp
        uid = getattr(user, "id", None) or (user.get("id") if isinstance(user, dict) else None)
    except Exception:
        return (False, False, (), None, {}, None)   # verification error / bad token → unauthenticated
    if not uid:
        return (False, False, (), None, {}, None)   # token did not resolve → not authenticated
    # ── STEP 2 — MEMBERSHIP FETCH. The token is GOOD from here on, so a failure below is NOT an
    # authentication problem: it is the membership store being unreachable. Raise, don't lie.
    try:
        from app.core.database import get_supabase
        client = get_supabase()
    except Exception as exc:
        if not _identity_503():
            return (False, False, (), None, {}, None)
        raise IdentityBackendUnavailable(exc)
    rows = _fetch_memberships(client, uid)          # may raise IdentityBackendUnavailable
    # ── STEP 3 — pure assembly over `rows`. Cannot touch I/O; an unexpected shape here falls back to
    # the historical unauthenticated tuple rather than escaping as a 500.
    try:
        super_admin = any(r.get("super_admin") for r in rows)
        member_orgs = tuple(r.get("org_id") for r in rows if r.get("org_id"))
        # The tenant this login may act as WITHOUT being told which one — i.e. a tenant it has
        # actually declared, not one we inferred. Two sources qualify: an explicit `is_default_org`
        # row, or having exactly ONE membership (then there is nothing to infer).
        #
        # WHAT CHANGED 2026-08-09: this used to fall back to `member_orgs[0]` — the EARLIEST-CREATED
        # membership — for ANY number of memberships. Verified live that same day: no app_users row
        # anywhere has is_default_org set, so in practice every multi-tenant login silently acted as
        # "whichever company you joined first". A login belonging to three companies was served its
        # oldest (26 stores, 138k sales rows) while the human believed they were in a brand-new empty
        # one. Now >1 membership with nothing declared yields None, which the caller reads as
        # AMBIGUOUS and refuses — see `_tenant_is_ambiguous`.
        default_org = next((r.get("org_id") for r in rows if r.get("is_default_org")),
                           (member_orgs[0] if len(member_orgs) == 1 else None))
        org_info = {r.get("org_id"): {"role": r.get("role"), "twofa_enabled": bool(r.get("twofa_enabled"))}
                    for r in rows if r.get("org_id")}
    except Exception:
        return (False, False, (), None, {}, None)
    result = (True, super_admin, member_orgs, default_org, org_info, uid)
    _cache.put(token, result)
    return result


def _pick_active_org(member_orgs, default_org, requested):
    """Resolve the tenant this request acts as. `requested` is the UNTRUSTED x-active-org header:
    honored ONLY if it names a tenant the login belongs to; otherwise fall back to the default
    membership. Empty member set (unprovisioned) ⇒ None ⇒ no rewrite (client org honored)."""
    if requested and requested in member_orgs:
        return requested
    return default_org


# ── ACTING TENANT, PUBLISHED TO THE HANDLERS (2026-08-09 cross-tenant fix) ──────────────────────
# The middleware already resolves WHICH tenant a request acts as, but it only ever expressed that by
# rewriting the `org_id` QUERY PARAM. An endpoint that takes no org_id param therefore could not see
# the answer, and several token-gated endpoints re-derived the tenant themselves with
#
#     .table("app_users").select(...).eq("auth_id", uid).limit(1)
#
# — no ORDER BY, no tenant preference, and the org read OUT of whichever row came back. For the 4 of
# 96 logins that belong to more than one tenant that is a coin toss, and it leaked: a NON-super-admin
# member of three orgs, acting as one, was served another's full employee roster (and the same gate
# gates the decrypted SSN / bank reveal). These contextvars publish the already-validated answer so a
# handler never has to guess. Set once per request, on every authenticated path.
_ACTING_ORG: contextvars.ContextVar = contextvars.ContextVar("mp_acting_org", default=None)
_ACTING_SUPER_ADMIN: contextvars.ContextVar = contextvars.ContextVar("mp_acting_super_admin", default=False)
# The resolved human for THIS request ({uid, role, super_admin, email?}) — published for the access log.
_ACTING_ACTOR: contextvars.ContextVar = contextvars.ContextVar("mp_acting_actor", default=None)


def _set_actor(actor):
    _ACTING_ACTOR.set(actor or None)


def _get_actor():
    return _ACTING_ACTOR.get()


class TenantChoiceRequired(Exception):
    """The login belongs to several tenants and did not name a valid one — refuse, never guess.
    Mirrors `_tenant_is_ambiguous`, for handlers the middleware's own rejection cannot cover."""


def _set_acting(org, super_admin=False):
    _ACTING_ORG.set(org or None)
    _ACTING_SUPER_ADMIN.set(bool(super_admin))


# The ROUTE this request is for — (path, method). Published for gates that must vary by surface:
# `core.router._require_super_admin` consults `operator.endpoint_decision` with it (mig 984), which
# is how a SCOPED operator role can gate the pre-existing super-admin endpoints without editing
# every one of their call sites. Unset (None, "") ⇒ "unknown route" ⇒ those gates fall back to
# today's answer, so a code path that never runs this middleware is never narrowed by it.
_REQUEST_ROUTE: contextvars.ContextVar = contextvars.ContextVar("mp_request_route", default=None)


def _set_request_route(path, method=None):
    _REQUEST_ROUTE.set((str(path or ""), str(method or "").upper()))


def current_route():
    """(path, method) for THIS request, or (None, "") outside a request the middleware saw."""
    v = _REQUEST_ROUTE.get()
    return v if v else (None, "")


def acting_org():
    """The tenant THIS request acts as, as already validated by the middleware (None when unknown —
    an unauthenticated/public/enforcement-off request)."""
    return _ACTING_ORG.get()


def caller_app_user(uid: str, columns: str = "org_id,email,role,super_admin"):
    """The caller's storeops.app_users row FOR THE TENANT THIS REQUEST ACTS AS.

    Replaces the unsafe `.eq("auth_id", uid).limit(1)` shape everywhere the org came OUT of the row.
    Here the tenant is an INPUT — taken from the middleware's validated resolution — so a login that
    belongs to several tenants can only ever be handed the one it is actually acting as.

      • acting tenant known  → the row for (auth_id, that org). No row ⇒ None ⇒ the caller 403s,
        EXCEPT for a super-admin, whose cross-tenant administration is intentional
        (see the `super_admin` branch in the dispatcher): they get their own row with org_id pinned
        to the tenant they are administering.
      • acting tenant unknown (enforcement off / no token) → exactly one membership is unambiguous
        and is returned; several memberships raise TenantChoiceRequired rather than picking one.

    Returns a dict or None. Blocking (PostgREST) — call it from a sync handler, as all callers do."""
    from app.core.database import get_supabase
    tbl = get_supabase().schema("storeops").table("app_users")
    acting = _ACTING_ORG.get()
    if acting:
        rows = (tbl.select(columns).eq("auth_id", uid)
                .eq("org_id", acting).limit(1).execute().data) or []
        if rows:
            return rows[0]
        if not _ACTING_SUPER_ADMIN.get():
            return None
        own = (tbl.select(columns).eq("auth_id", uid)
               .order("org_id").limit(1).execute().data) or []
        if not own:
            return None
        row = dict(own[0])
        if "org_id" in row:
            row["org_id"] = acting      # a super-admin acts on the tenant they chose
        return row
    rows = (tbl.select(columns).eq("auth_id", uid).order("org_id").execute().data) or []
    if not rows:
        return None
    if len(rows) > 1:
        raise TenantChoiceRequired()
    return rows[0]


def caller_app_user_http(uid: str, columns: str = "org_id,email,role,super_admin"):
    """`caller_app_user` for FastAPI handlers: an ambiguous tenant becomes a 409 telling the caller
    to choose, never a silent guess. Returns the row, or None so the caller can 403 in its own words."""
    from fastapi import HTTPException
    try:
        return caller_app_user(uid, columns)
    except TenantChoiceRequired:
        raise HTTPException(409, "Your login belongs to more than one company. "
                                 "Choose which one you are working in, then try again.")


def _tenant_is_ambiguous(member_orgs, requested, default_org) -> bool:
    """PURE. Is the acting tenant a GUESS rather than a choice?

    True only when the login belongs to at least one tenant, did NOT name a valid one via
    `x-active-org`, and has no tenant it may act as without being told (`default_org` is None — see
    `_resolve_identity`, which yields None exactly when there are several memberships and none is
    flagged `is_default_org`).

    A SINGLE-membership login is never ambiguous: its one tenant is the only possible answer, so the
    92 of 96 logins that were single-membership when this shipped are completely untouched. A login
    with ZERO memberships is not this function's problem either — the fail-closed 401 for an
    unprovisioned account (H2, 2026-08-05) already ran above.

    A header naming a tenant the login does NOT belong to counts as ambiguous rather than being quietly
    downgraded to some other tenant. Answering a request for company X with company Y's data is the
    precise shape of the bug this exists to prevent.
    """
    if not member_orgs:
        return False
    if requested and requested in member_orgs:
        return False
    return default_org is None


# ── MANDATORY TENANT-ENTRY SESSIONS (mig 985) ───────────────────────────────────────────────────
# A super-admin has always been able to act as ANY tenant by naming it in `x-active-org` (the branch
# below honors it without rewriting). Migration 980 added an audited, time-boxed, banner'd way to do
# that and left the bare switcher working alongside it. With `require_entry_session` ON, the record
# becomes a PRECONDITION: a FOREIGN tenant needs an open entry session, and without one the request
# is refused rather than quietly served or silently redirected.
#
# NEVER a lockout. The decision (`operator.entry_requirement_decision`) returns "allowed" before any
# database work for: the switch being off (the default), a request naming no tenant, a tenant the
# login is ITSELF a member of (the escape hatch — your own company is yours even if the entry ledger
# is down), and the exempt prefixes (which include /core/operator, i.e. where an entry session is
# opened and where this requirement is switched back off). OPERATOR_ENTRY_ENFORCE=0 kills it outright
# with no database access at all.
_ENTRY_TTL = 30.0
# "policy" -> the operator policy row, and "s:<uid>:<org>" -> that caller's entry session. The
# session keys carry a uid, so this grew with every operator who ever reached a foreign tenant.
# Bounded through the one home; per-entry TTLs are passed to `put` exactly as before.
_entry_cache = _ttl_cache.TTLCache(ttl=_ENTRY_TTL,
                                   cap=_ttl_cache.cap_from_env("ENTRY_SESSION_CACHE_MAX", 4096))


def _entry_enforce() -> bool:
    return os.environ.get("OPERATOR_ENTRY_ENFORCE", "1").lower() not in ("0", "false", "no", "off")


def _entry_policy():
    """The operator policy row, cached. None on any error ⇒ POLICY_DEFAULTS ⇒ requirement OFF."""
    now = time.time()
    hit = _entry_cache.get("policy", _ttl_cache.MISS)
    if hit is not _ttl_cache.MISS:
        return hit[0]
    row = None
    try:
        from app.core.database import get_supabase_admin
        rows = (get_supabase_admin().schema("core").table("platform_operator_policy")
                .select("*").limit(1).execute().data) or []
        row = rows[0] if rows else None
    except Exception:
        row = None
    _entry_cache.put("policy", (row,))
    return row


def _entry_session_row(uid, org):
    """(row, lookup_failed) — the caller's most recent entry session for THIS org. Read only when a
    foreign tenant is genuinely being claimed, so the common path costs nothing."""
    key = "s:%s:%s" % (uid, org)
    now = time.time()
    hit = _entry_cache.get(key)
    if hit is not None:
        return hit
    out = (None, True)
    try:
        from app.core.database import get_supabase_admin
        rows = (get_supabase_admin().schema("core").table("operator_entry_session").select("*")
                .eq("actor_auth_id", uid).eq("org_id", org)
                .order("started_at", desc=True).limit(1).execute().data) or []
        out = ((rows[0] if rows else None), False)
    except Exception:
        out = (None, True)
    # Only a row that is actually OPEN is worth caching for long. A miss is cached for a couple of
    # seconds only, so an operator who has just opened (or just closed) a session is not made to wait
    # out a TTL — the answer to "may I be here" must track the ledger closely, in both directions.
    from app.modules.core import operator as _OP
    fresh = _ENTRY_TTL if (not out[1] and _OP.session_state(out[0]) == "active") else 2.0
    _entry_cache.put(key, out, ttl=fresh)
    return out


def _entry_verdict(uid, requested, member_orgs, path):
    """None ⇒ nothing to enforce (the caller keeps today's behaviour). Never raises."""
    try:
        if not _entry_enforce():
            return None
        from app.modules.core import operator as OP
        pol = OP.effective_policy(_entry_policy())
        if not pol["require_entry_session"]:
            return None
        # Cheap decision first: no target / own membership / exempt path never touch the database.
        d = OP.entry_requirement_decision(policy=pol, path=path, requested_org=requested,
                                          member_orgs=member_orgs, session=None,
                                          session_lookup_failed=False)
        if not d["required"]:
            return None
        row, failed = _entry_session_row(uid, d["org_id"])
        return OP.entry_requirement_decision(policy=pol, path=path, requested_org=requested,
                                             member_orgs=member_orgs, session=row,
                                             session_lookup_failed=failed)
    except Exception:
        return None          # the requirement can never be the reason the middleware breaks


_ENTRY_CODE = "operator_entry_session_required"


async def _reject_entry_session(send, verdict):
    """403 — the caller is a valid super-admin, and is being told to open an entry session first.

    Deliberately NOT a rewrite to some other tenant: serving a different company's data than the one
    the caller asked for is precisely the shape of the §19.15 cross-tenant incident. And deliberately
    not a 401: the session is fine and must not be torn down."""
    import json as _json
    body = _json.dumps({"detail": (verdict or {}).get("message") or "An entry session is required.",
                        "code": _ENTRY_CODE,
                        "org_id": (verdict or {}).get("org_id")}).encode()
    await send({"type": "http.response.start", "status": 403,
                "headers": [(b"content-type", b"application/json"),
                            (b"content-length", str(len(body)).encode())]})
    await send({"type": "http.response.body", "body": body})


async def _reject_tenant_choice(send):
    """The login belongs to several companies and has not said which one it is acting as.

    409, deliberately NOT 401: the session is perfectly valid and must not be torn down. The client
    keeps its token, shows the company picker it already has, and retries. `code` is what the client
    keys on; the prose is for whoever reads a log."""
    body = (b'{"detail":"This sign-in belongs to more than one company. Choose which company you are '
            b'working in, then try again.","code":"tenant_choice_required"}')
    await send({"type": "http.response.start", "status": 409,
                "headers": [(b"content-type", b"application/json"),
                            (b"content-length", str(len(body)).encode())]})
    await send({"type": "http.response.body", "body": body})


async def _reject_401(send):
    body = b'{"detail":"authentication required"}'
    await send({"type": "http.response.start", "status": 401,
                "headers": [(b"content-type", b"application/json"),
                            (b"content-length", str(len(body)).encode())]})
    await send({"type": "http.response.body", "body": body})


async def _reject_rep_surface(send, detail: str):
    """A confined employee reached a manager's API path. 403 with the declaration's own sentence,
    which names what they CAN use — the person reading it has done nothing wrong."""
    import json as _json
    body = _json.dumps({"detail": detail, "code": "not_your_access"}).encode()
    await send({"type": "http.response.start", "status": 403,
                "headers": [(b"content-type", b"application/json"),
                            (b"content-length", str(len(body)).encode())]})
    await send({"type": "http.response.body", "body": body})


async def _reject_503(send):
    """Identity could not be resolved because the MEMBERSHIP STORE is unreachable — the caller's
    token was fine. Distinct body + code so the UI (and a human reading a log) can tell an outage
    apart from a dead session; Retry-After mirrors db_resilience.DatabaseUnavailable."""
    body = (b'{"detail":"Your sign-in could not be verified right now because a backend service is '
            b'temporarily unavailable. Nothing was changed - please retry in a moment.",'
            b'"code":"identity_backend_unavailable"}')
    await send({"type": "http.response.start", "status": 503,
                "headers": [(b"content-type", b"application/json"),
                            (b"retry-after", b"1"),
                            (b"content-length", str(len(body)).encode())]})
    await send({"type": "http.response.body", "body": body})


# Platform org the middleware files its own outage rows under (super-admins see every org's failures;
# attributing them to the CALLER-DECLARED org_id would let an unauthenticated caller spam another
# tenant's Failure Logs page). Env-overridable rather than hard-pinned.
_PLATFORM_ORG_ID = os.environ.get("PLATFORM_ORG_ID", "00000000-0000-0000-0000-000000000001")
_OUTAGE_LOG_MIN_GAP = 60.0        # seconds; one row per minute, not one per request
_last_outage_log = [0.0]          # list = mutable module state without a `global`


def _log_identity_outage(path: str, exc: BaseException) -> None:
    """Best-effort core.failure_log row for a membership-store outage. THROTTLED: during an outage
    every in-flight request would otherwise try to write, hammering the very database that just
    failed. Follows the existing core write pattern (run_for_tenant._log_failure / router._masked_500)
    and is wrapped end-to-end in try/except — a missing mig 112, or the DB still being down, must
    never turn this into a second failure. Writes NOTHING else, ever."""
    now = time.time()
    if now - _last_outage_log[0] < _OUTAGE_LOG_MIN_GAP:
        return
    _last_outage_log[0] = now
    try:
        from app.core.database import get_supabase
        get_supabase().schema("core").table("failure_log").insert({
            "org_id": _PLATFORM_ORG_ID,
            "category": "system_error",
            "severity": "error",
            "source": "core/tenant_middleware:_resolve_identity",
            "message": ("Sign-in could not be verified: the membership store (storeops.app_users) "
                        "was unreachable. Callers received 503, not 401.")[:1000],
            "detail": {"path": str(path)[:300], "error": str(exc)[:1200],
                       "error_type": type(exc).__name__,
                       "throttle_seconds": _OUTAGE_LOG_MIN_GAP},
            "remediation": ("This is an infrastructure fault, not a bad password. Check the database / "
                            "PostgREST health and the connection pool; requests recover on their own "
                            "once it does. Set IDENTITY_BACKEND_503=0 only as a break-glass - it "
                            "restores the old behaviour, in which this fault silently stopped "
                            "enforcing tenant scoping."),
        }).execute()
    except Exception:
        pass    # the store that just failed is the store we are logging to - never raise from here


class TenantScopeMiddleware:
    """Pure ASGI middleware (reliable scope mutation). Forces org_id=<token's org> on the query
    string, and (when REQUIRE_AUTH is on) rejects unauthenticated hits to non-public routes."""
    def __init__(self, app):
        self.app = app

    async def _handle_impersonated(self, scope, receive, send, path, method, imp_raw):
        """The ONLY code path an `x-impersonate` request can take. Every exit is a rejection or a
        fully-pinned, fully-journalled call into the app — never a silent downgrade to admin rights."""
        headers = {k.decode().lower(): v.decode() for k, v in (scope.get("headers") or [])}
        auth = headers.get("authorization", "")
        token = auth.split(" ", 1)[1].strip() if auth.lower().startswith("bearer ") else ""
        # The grant is bound to the ACTOR's login, so a valid Supabase token is mandatory even on a
        # path that would otherwise be public.
        try:
            ok, _sa, _orgs, _def, _info, uid = (
                (await asyncio.to_thread(_resolve_identity, token)) if token
                else (False, False, (), None, {}, None))
        except IdentityBackendUnavailable as exc:
            await asyncio.to_thread(_log_identity_outage, path, exc)
            return await _reject_503(send)
        if not ok or not uid:
            return await _reject_401(send)
        ctx, reason = await asyncio.to_thread(
            _imp.resolve_request, imp_raw, uid, headers.get(_REAUTH_HEADER, ""))
        if not ctx:
            return await _reject_impersonation(send, reason)
        # Privilege-escalation surface: refused outright for a borrowed identity.
        if _imp.is_forbidden_while_impersonating(path, method):
            return await _reject_impersonation_forbidden(send, path)
        org = ctx["org_id"]
        # The grant pins the tenant; an impersonated request is never the actor's to redirect. The
        # ACTOR's own super-admin standing is carried through unchanged, so pinning the tenant here
        # cannot newly 403 an admin who was already allowed in — privilege reduction while
        # impersonating stays the job of `is_forbidden_while_impersonating`, above, not of this line.
        _set_acting(org, super_admin=bool(_sa))
        # PIN the tenant on BOTH channels. Note the deliberate omission: the super-admin
        # "no rewrite, client org_id is honored" bypass is NOT taken here.
        qs = parse_qs(scope.get("query_string", b"").decode(), keep_blank_values=True)
        qs["org_id"] = [org]
        scope = _with_active_org({**scope, "query_string": urlencode(qs, doseq=True).encode()}, org)
        # Attribution: pre-write the journal row for every MUTATING request, FAIL CLOSED.
        journal_id = None
        if _imp.should_journal(method):
            try:
                journal_id = await asyncio.to_thread(
                    _imp.log_event, kind="write", ctx=ctx, method=method, path=path,
                    query=scope.get("query_string", b"").decode()[:600],
                    ip=_client_ip_from(scope, headers),
                    user_agent=headers.get("user-agent", ""), fail_closed=True)
            except Exception:
                return await _reject_unattributable(send)
        status_holder = [0]

        async def _send(message):
            if message.get("type") == "http.response.start":
                status_holder[0] = int(message.get("status") or 0)
            await send(message)

        ctx_token = _imp.set_current(ctx)
        try:
            return await self.app(scope, receive, _send)
        finally:
            _imp.reset_current(ctx_token)
            if journal_id:
                try:
                    await asyncio.to_thread(_imp.finish_event, journal_id, status_holder[0])
                except Exception:
                    pass

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            return await self.app(scope, receive, send)
        # The ROUTE of this request, published before anything else can return early, so a handler's
        # own gate can ask "which surface am I?" without threading a Request through 66 call sites.
        # Set for EVERY http request including public/allowlisted ones; consumers treat an unset
        # value as "unknown route" and fall back to today's behaviour (see operator.endpoint_*).
        _set_request_route(scope.get("path", ""), scope.get("method"))
        if not _enabled():
            return await self.app(scope, receive, send)
        path = scope.get("path", "")
        method = (scope.get("method") or "GET").upper()
        # ── ADMIN "VIEW AS EMPLOYEE" ─────────────────────────────────────────────────────────────
        # Probed FIRST and with a single cheap raw-header scan: when the header is absent (every
        # request in normal operation) this is one comparison and the rest of this function runs
        # exactly as it did before. When it is present the request is handled entirely by
        # _handle_impersonated — including for allowlisted/public paths such as /core/me, which MUST
        # resolve as the target or the UI would render the admin's own profile behind the banner.
        _imp_raw = _raw_header(scope, _IMPERSONATE_HEADER)
        if _imp_raw:
            return await self._handle_impersonated(scope, receive, send, path, method, _imp_raw)
        if public_surface_allows(path, method,
                                 cron_paths=cron_paths_for_app(scope.get("app"))):
            # Allowlisting skips BOTH the auth requirement and the org_id rewrite, so a path that only
            # needs ONE public method must not hand every method away. `_PUBLIC_METHODS` scopes those:
            # /core/auth-config is public for GET only (the PUT flips the global enforce-login flag and
            # must never be anonymous), and the Meta webhook for GET+POST only. Any other method on a
            # scoped path falls through to the normal auth path + the handler's own gate.
            # (2026-08-05 security hardening.)
            return await self.app(scope, receive, send)
        headers = {k.decode().lower(): v.decode() for k, v in (scope.get("headers") or [])}
        auth = headers.get("authorization", "")
        token = auth.split(" ", 1)[1].strip() if auth.lower().startswith("bearer ") else ""
        try:
            ok, super_admin, member_orgs, default_org, org_info, uid = (
                (await asyncio.to_thread(_resolve_identity, token)) if token
                else (False, False, (), None, {}, None))
        except IdentityBackendUnavailable as exc:
            # The token verified; the membership store did not answer. Fail CLOSED with an honest
            # 503 (the request still never reaches a handler) instead of the old, silent 401.
            # NOTE: with no bearer token _resolve_identity is not called at all, so a tokenless
            # request can never take this branch - it still gets the byte-identical 401 below.
            await asyncio.to_thread(_log_identity_outage, path, exc)
            return await _reject_503(send)
        if not ok:
            # No valid identity. Kill switch OFF (REQUIRE_AUTH=0) ⇒ old pass-through (client org_id
            # honored). Kill switch ON (default) ⇒ reject — no request reaches a tenant's data
            # without proving which tenant it is.
            if _require_auth():
                return await _reject_401(send)
            return await self.app(scope, receive, send)
        # ── SESSION CONTROLS (Security Controls Spec §1) ─────────────────────────────────────────
        # Identity is valid from here. When SESSION_ENFORCE is on, apply the idle + absolute-lifetime
        # guard once, before any branch dispatches — so it covers super-admin, membership-less and
        # normal logins alike. Default OFF ⇒ this returns 'ok' with no DB work, zero behaviour change.
        _sess_role = "super_admin" if super_admin else (org_info.get(default_org) or {}).get("role")
        _sv = await _session_guard_verdict(token, uid, default_org, _sess_role, scope, headers)
        if _sv != "ok":
            return await _reject_session(send, _sv)
        if super_admin:
            # Super-admin ⇒ no rewrite; the client-supplied org_id is honored (cross-tenant admin).
            # Publish the tenant they declared so a token-gated handler administers THAT tenant
            # instead of silently falling back to whichever membership row sorted first.
            _sa_requested = (headers.get(_ACTIVE_ORG_HEADER, "") or "").strip() or None
            # MANDATORY TENANT-ENTRY SESSIONS (mig 985). Default OFF ⇒ `_entry_verdict` returns None
            # with no database work and the two lines below run exactly as they always have. When the
            # requirement is on, acting as a FOREIGN tenant needs an open, unexpired entry session;
            # the caller's OWN memberships, the operator console and the identity routes never do.
            _ev = await asyncio.to_thread(_entry_verdict, uid, _sa_requested, member_orgs, path)
            if _ev is not None and not _ev["allowed"]:
                return await _reject_entry_session(send, _ev)
            _set_acting(_sa_requested, super_admin=True)
            _set_actor({"uid": uid, "super_admin": True, "role": "super_admin"})
            # ADMIN 2FA (item 10): a standing super-admin no longer bypasses 2FA when the operator turns
            # this on. The marker's expiry time-boxes the elevated access. Enroll/verify are allowlisted,
            # so this never permanently strands an admin. Default OFF ⇒ unchanged bypass.
            if _admin_2fa_enforce() and not _twofa_marker_uid_ok(headers.get("x-2fa-token", ""), uid):
                return await _reject_2fa(send)
            return await self.app(scope, receive, send)
        if not member_orgs:
            # H2 (2026-08-05): the token VERIFIED but the login has NO tenant membership (no app_users
            # row). There is no org to rewrite to, so the OLD code fell through and honored the
            # CLIENT-SUPPLIED org_id — a verified-but-unprovisioned account could read/write any tenant
            # it named. Fail CLOSED (401). The pre-login / self-provisioning routes a fresh login needs
            # (/core/me, /core/bootstrap, /core/my-tenants, /core/signup, /core/connect-tenant callers
            # already hold a membership) are on the public allowlist and returned above, so this only
            # blocks membership-less access to PROTECTED tenant data. Break-glass: STRICT_MEMBERSHIP=0.
            if _strict_membership():
                return await _reject_401(send)
            _set_actor({"uid": uid})
            return await self.app(scope, receive, send)
        # Normal login: honor the caller's chosen tenant ONLY if it is one of their memberships,
        # else fall back to their default membership. Empty membership ⇒ no rewrite (unprovisioned).
        requested = (headers.get(_ACTIVE_ORG_HEADER, "") or "").strip()
        # AMBIGUOUS TENANT (2026-08-09): refuse to guess which company this request is for. Placed
        # before the 2FA gate and before the rewrite, so an ambiguous request never reaches a handler
        # and never has an org_id stamped on it. The login/bootstrap routes a fresh session needs are
        # on the public allowlist and returned far above, so the picker can always load.
        if _ambiguous_tenant_strict() and _tenant_is_ambiguous(member_orgs, requested, default_org):
            return await _reject_tenant_choice(send)
        org = _pick_active_org(member_orgs, default_org, requested)
        _set_acting(org, super_admin=False)
        _set_actor({"uid": uid, "role": (org_info.get(org) or {}).get("role")})
        # 2FA gate (auth-hardening) — ADDITIVE, super-admins already returned above. Enforced only when
        # the global break-glass TWOFA_ENFORCE is on (default) AND the active tenant requires 2FA for
        # this user AND a valid x-2fa-token is absent. The OTP start/verify endpoints live under the
        # allowlisted /api/v1/core/me prefix, so a user can always obtain + submit a code. Any error /
        # un-run mig 711 → _tenant_needs_2fa is False → no-op (never a lockout). TWOFA_ENFORCE=0 kills it.
        if org and _twofa_enforce():
            info = org_info.get(org) or {}
            if _tenant_needs_2fa(org, info.get("role"), info.get("twofa_enabled")):
                if not _twofa_marker_ok(headers.get("x-2fa-token", ""), uid, org):
                    return await _reject_2fa(send)
        if org:
            qs = parse_qs(scope.get("query_string", b"").decode(), keep_blank_values=True)
            qs["org_id"] = [org]   # override any client-supplied org_id with the resolved active tenant
            scope = {**scope, "query_string": urlencode(qs, doseq=True).encode()}
        return await self.app(scope, receive, send)


class RepSurfaceMiddleware:
    """THE INDIVIDUAL CONTRIBUTOR'S REACH, ENFORCED BY THE SERVER — its own middleware, ALWAYS ON.

    OWNER (2026-11-04): *"Manan was able to go past it and also see the adjustment hours, this should
    not be allowed for any sales reps, fix the permissions accordingly."*

    WHY IT IS NOT A BRANCH OF `TenantScopeMiddleware`. That middleware is gated behind
    `MULTI_TENANT_ENFORCE`, which is OFF unless an operator sets it (`docs/SECURITY_CONTROLS_SPEC.md`
    calls that out as its own P0). A permission fix that only takes effect when an unrelated flag is
    on is not a fix — it is the browser-only gate again, with an env variable in front of it. So this
    runs on every request regardless, resolves identity through the SAME cached `_resolve_identity`
    (a cache hit when the tenant middleware has already run), and refuses before any handler.

    TWO dereferences, no new rule:
      WHAT they reach → `app.core.rep_surface.api_allowed`, asked FIRST so a declared path costs one
                        pure prefix match and never a token verification or a role read.
      WHO is confined → `storeops.router.role_is_self_scoped` (§6j / §14w), via `_rep_surface_refusal`.

    THE ACTING TENANT IS THE LOGIN'S OWN MEMBERSHIP, never the `?org_id=` the caller passed — the
    caller controls that string, and asking it "is this role confined" would let them pick a tenant
    whose role of the same name is not. A super-admin and a membership-less login are not confined
    (the first administers every tenant; the second reaches no tenant's data to begin with). An
    impersonated session is excused for the same reason it is excused everywhere: the actor is
    looking AT an employee's app, and `is_forbidden_while_impersonating` is that path's own gate.

    FAIL OPEN ON ANYTHING UNEXPECTED. ★ NO LOCKOUT ★ (index §22): an unreadable roles table or an
    identity hiccup must never start refusing requests that worked a second ago. Break-glass
    `REP_CONFINE=0`.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            return await self.app(scope, receive, send)
        path, method = scope.get("path", ""), (scope.get("method") or "GET").upper()
        if not _rep_confine():
            return await self.app(scope, receive, send)
        from app.core import rep_surface as _rs
        if _rs.api_allowed(path, method) and not _rs.api_switchable(path, method):
            return await self.app(scope, receive, send)       # declared, un-switchable — no I/O at all
        if _raw_header(scope, _IMPERSONATE_HEADER):
            return await self.app(scope, receive, send)       # the impersonation path's own gate
        headers = {k.decode().lower(): v.decode() for k, v in (scope.get("headers") or [])}
        auth = headers.get("authorization", "")
        token = auth.split(" ", 1)[1].strip() if auth.lower().startswith("bearer ") else ""
        if not token:
            return await self.app(scope, receive, send)       # no identity to confine
        try:
            ok, super_admin, member_orgs, default_org, org_info, uid = await asyncio.to_thread(
                _resolve_identity, token)
        except Exception:
            return await self.app(scope, receive, send)       # unreadable is never the strict answer
        if not ok or super_admin or not member_orgs:
            return await self.app(scope, receive, send)
        requested = (headers.get(_ACTIVE_ORG_HEADER, "") or "").strip()
        org = _pick_active_org(member_orgs, default_org, requested)
        refusal = await asyncio.to_thread(_rep_surface_refusal, org,
                                          (org_info.get(org) or {}).get("role"), path, method,
                                          cron_paths_for_app(scope.get("app")))
        if refusal:
            return await _reject_rep_surface(send, refusal)
        return await self.app(scope, receive, send)
