"""Core / RBAC router — role management + employee account provisioning.

Powers the Role Assignment module (migration 015). Roles live in storeops.roles with an
editable permissions JSONB; the logged-in identity lives in storeops.app_users (linked to a
Supabase Auth account). Everything is in the `storeops` schema because that schema is already
exposed to PostgREST (the supabase-py client talks to PostgREST, which only serves exposed
schemas — `core` is not exposed). Employees authenticate with email+password; this router
creates the auth accounts (service key) and assigns roles. The frontend never reads these
tables directly — it calls the token-verified /core/me — so the tables stay backend-only (RLS
with no anon policy; the service role bypasses RLS).
"""
import os
import re
import secrets
import time
import uuid
from datetime import datetime, timezone, timedelta

from typing import Any

from fastapi import APIRouter, HTTPException, Header, Request, BackgroundTasks
from app.core import acting_actor as _acting   # §CORE-79 one home
from app.core.database import get_supabase, get_supabase_admin
from app.core.config import settings
from app.core.schemas import StrictModel, LaxModel
from app.core.run_secret import verify_notify_secret
from app.modules.core.entitlements import (
    MODULE_CATALOG, ROLE_GATE_KEYS, load_module_catalog,
    sync_tenant, sync_all_tenants, needs_sync, SEED_VERSION,
    canonical_module_key,   # THE one alias home ('accounts' -> 'account'); §CORE-65 dereferences it
)
# Auth-hardening (2026-07-17): PURE password-policy / OTP / 2FA-marker helpers (unit-proven) + the
# delivery bridge that reuses notify's Resend/WhatsApp creds logic (no duplication).
from app.modules.core import auth_security as _sec
from app.modules.core.safe_href import is_safe_href
from app.modules.core import setup_fix as _setup_fix
from app.modules.core import workflow_index as _workflow_index
from app.modules.core import item_setup_flow as _item_setup   # §CORE-99 one home
from app.modules.core import auth_header as _auth_header   # the Header-default truthiness one home
from app.modules.core import role_home as _role_home   # THE answer to "where does this viewer land" (§CORE-56.10)
from app.modules.core import auth_notify as _anotify
# Canonical tenant-membership primitives — the ONE rule for "which tenant is this login acting as",
# shared so every module (e.g. storeops._caller_identity) resolves it identically (no drift).
from app.modules.core.membership import (
    list_memberships as _memberships,
    pick_membership as _pick_membership,
)
# Canonical ACCESS-SCOPE primitives (REPORTING span vs SCHEDULING reach + the ONE market
# universe that both the grant PICKER and the grant RESOLVER read). See app/core/scope.py.
from app.core import scope as _scope
# Admin "view as employee" (owner directive 2026-08-06). Imported for the EFFECTIVE-identity swap in
# `_uid_from_token` and the "am I impersonating?" checks. app/core/impersonation.py imports nothing
# from this module (only app.core.database, lazily), so there is no cycle.
from app.core import impersonation as _impersonation
# Free-trial primitives (mig 908). trial.py deliberately imports NOTHING from this module, so
# this is not a cycle — billing/pricing.py imports _require_super_admin from here, and both it
# and this file share trial.py as the single source of how a trial is stamped and read.
from app.modules.billing import trial as _trial
from app.modules.core import self_lockout as _self_lockout
from app.modules.core import operator as _operator   # the platform-authority rungs (§CORE-92)
# "What is this tenant called / what does a human pick it by" — the ONE home (index §POS-02).
from app.modules.core import tenant_identity as _tenant_identity
from app.modules.core import geo_retention as _geo_ret

router = APIRouter(prefix="/core", tags=["Core / RBAC"])
ORG_ID = "00000000-0000-0000-0000-000000000001"

# Sentinel distinguishing "caller did not prefetch the tenants row" from "prefetched and absent"
# (None), so the login hot path never re-queries a row bootstrap already looked up.
_TENANT_UNFETCHED = object()


def sb():
    return get_supabase()


# ── App config: the master "enforce login" switch ─────────────────────────────────────
def _rbac_enabled_flag() -> bool:
    """The master enforce-login switch (shared by /auth-config and /bootstrap — ONE source).
    False if migration 015 hasn't run yet (table missing) — never raises."""
    try:
        rows = sb().schema("storeops").table("app_config").select("rbac_enabled") \
            .eq("id", 1).limit(1).execute().data or []
        return bool(rows[0]["rbac_enabled"]) if rows else False
    except Exception:
        return False


@router.get("/auth-config")
def get_auth_config():
    """PUBLIC: tells the frontend whether to enforce login. Default false (app open) so the
    deploy never locks anyone out; the admin flips it on once everyone is provisioned.
    Returns false if migration 015 hasn't run yet (table missing)."""
    return {"rbac_enabled": _rbac_enabled_flag()}


class AuthConfigIn(LaxModel):
    rbac_enabled: bool = False


@router.put("/auth-config")
def set_auth_config(body: AuthConfigIn, org_id: str = ORG_ID, authorization: str = Header(default=""),
                    x_active_org: str = Header(default="")):
    """Flip login enforcement on/off (from the Roles admin). Once ON, every user must sign in.

    storeops.app_config is a GLOBAL singleton (CHECK id=1) — this master switch is platform-wide, not
    per-tenant (per-tenant enforcement is MULTI_TENANT_ENFORCE in the middleware). So a single tenant's
    admin must NOT be able to flip it for everyone: it is gated to super-admins (or the bootstrap
    house-org admin), exactly like the other platform-level operations."""
    _require_super_admin(authorization, x_active_org)
    enabled = bool(body.rbac_enabled)
    if enabled:
        # LOCKOUT GUARD (2026-08-14 incident): turning enforcement ON while no active account holds the
        # Admin role locks EVERYONE out — the "You're signed in, but no role has been assigned" self-
        # lockout. Refuse unless at least one active app_users row has role='admin', so someone can
        # always get back in to manage roles. (A super_admin flag alone is intentionally NOT sufficient:
        # a super_admin with an empty role still hits the frontend "no role" gate — exactly how it broke.)
        try:
            urows = (sb().schema("storeops").table("app_users").select("role,is_active").execute().data) or []
        except Exception:
            urows = []
        has_active_admin = any(u.get("is_active", True) is not False
                               and str(u.get("role") or "").strip().lower() == "admin" for u in urows)
        if not has_active_admin:
            raise HTTPException(400, "Can't turn on login enforcement: no active user has the Admin role, "
                                     "so everyone (including you) would be locked out. Assign the Admin role "
                                     "to at least one active account first, then enable enforcement.")
    sb().schema("storeops").table("app_config").upsert(
        {"id": 1, "org_id": org_id, "rbac_enabled": enabled,
         "updated_at": datetime.now(timezone.utc).isoformat()}, on_conflict="id").execute()
    return {"rbac_enabled": enabled}


# ── Portal reports: which reports are surfaced in the employee portal + to which roles (mig 052) ──
@router.get("/portal-reports")
def get_portal_reports(org_id: str = ORG_ID):
    """Per-report portal config keyed by href: {href: {enabled, roles[], label, category}}. The
    Reports hub merges this over the report catalog; the portal/employee surfaces read it to gate
    what each role sees. Empty {} if migration 052 hasn't run."""
    try:
        rows = sb().schema("storeops").table("portal_reports").select("*").eq("org_id", org_id).execute().data or []
    except Exception:
        return {"config": {}}
    return {"config": {r["href"]: {"enabled": bool(r.get("enabled", True)), "roles": r.get("roles") or [],
                                   "label": r.get("label"), "category": r.get("category")} for r in rows if r.get("href")}}


class SetPortalReportIn(LaxModel):
    href: Any = None
    enabled: Any = True
    roles: Any = None
    label: Any = None
    category: Any = None


@router.put("/portal-reports")
def set_portal_report(body: SetPortalReportIn, org_id: str = ORG_ID, authorization: str = Header(default=""),
                      x_active_org: str = Header(default="")):
    """Upsert one report's portal config. Body: {href, enabled, roles[], label?, category?}."""
    _require_setting(authorization, x_active_org, "security")
    href = (body.href or "").strip()
    if not href:
        raise HTTPException(400, "href required")
    # H6 (2026-08-05): this href is rendered as a <Link> on the employee portal + /employee.
    if not is_safe_href(href):
        raise HTTPException(400, "href must be a site path (e.g. /commcalc/reports) or an http(s) URL")
    row = {"org_id": org_id, "href": href,
           "enabled": bool(body.enabled),
           "roles": body.roles or [],
           "label": body.label, "category": body.category,
           "updated_at": datetime.now(timezone.utc).isoformat()}
    try:
        sb().schema("storeops").table("portal_reports").upsert(row, on_conflict="org_id,href").execute()
    except Exception as e:
        raise HTTPException(500, f"save failed — run migration 052 first: {e}")
    return {"ok": True, "href": href}


# ── Identity (token-verified "who am I") ───────────────────────────────────────────────
# token → (uid, expiry): POSITIVE results only, 60s TTL — mirrors tenant_middleware._cache (which
# serves only the middleware; this one serves this router + every importer, e.g. storeops'
# caller_scope, so the SAME token stops being network-re-verified several times per page load).
# Negative results are NOT cached, so a transient Supabase hiccup or an expired token never pins a
# user out for the TTL. Bounded: expired entries are evicted opportunistically on insert; if the cap
# is still exceeded the cache is cleared outright (cheap + safe — worst case one extra verification
# per live token). Do NOT cache failures here; do NOT touch tenant_middleware's own cache.
_uid_cache: dict = {}
_UID_TTL = 60.0
_UID_CACHE_MAX = 1024


def _uid_from_token(authorization: str):
    """The EFFECTIVE auth user id for this request — the identity every gate in the product resolves
    from (role, permissions, reporting span, tenant). None when the token is missing/invalid.

    NORMALLY this is exactly `_real_uid_from_token` (byte-identical behaviour, same 60s cache).

    ADMIN "VIEW AS EMPLOYEE" (2026-08-06): when tenant_middleware has verified a server-minted
    impersonation grant for THIS caller, the effective id becomes the TARGET employee's. That single
    swap is what makes the whole app render and behave as the employee — nothing else had to change
    in any module, and the session carries the TARGET's permissions ONLY, never a union with the
    admin's. `effective_uid` re-checks that the grant was minted for the id this very request's token
    just resolved to, so a context can never apply to the wrong caller.

    Code that needs the REAL human (the impersonation console, the audit trail) calls
    `_real_uid_from_token` instead — never this."""
    real = _real_uid_from_token(authorization)
    if not real:
        return real
    try:
        return _impersonation.effective_uid(real)
    except Exception:
        return real          # a fault in the swap must never break authentication


def _real_uid_from_token(authorization: str):
    """Validate the Supabase Auth JWT (server-side) and return its auth user id, or None.
    Verified results are cached 60s per token (positive only) — /me, /my-tenants, /bootstrap and
    storeops' caller_scope all verify the SAME token within one page load; without the cache each
    call paid a full network auth.get_user round trip.

    This is the PRE-SWAP resolver: it always answers "whose token is this?", never "whom are they
    acting as". See `_uid_from_token`."""
    if not isinstance(authorization, str):
        # A route handler called IN-PROCESS (notify's report builders, module-to-module reuse)
        # binds FastAPI's `Header(default="")` SENTINEL OBJECT here instead of a string, and
        # `.lower()` on it raised AttributeError — a 500 from deep inside auth for what is simply
        # "this call has no caller" (POST /notify/send, 2026-07-17). Treat it as no token: every
        # authorization site already fails closed on a None uid. Callers should still pass the real
        # header (the notify builders now do) — this only stops the class from 500-ing.
        return None
    if not authorization or not authorization.lower().startswith("bearer "):
        return None
    token = authorization.split(" ", 1)[1].strip()
    if not token:
        return None
    now = time.time()
    hit = _uid_cache.get(token)
    if hit and hit[1] > now:
        return hit[0]
    try:
        resp = get_supabase_admin().auth.get_user(token)
        user = getattr(resp, "user", None) or resp
        uid = getattr(user, "id", None) or (user.get("id") if isinstance(user, dict) else None)
    except Exception:
        return None
    if uid:
        if len(_uid_cache) >= _UID_CACHE_MAX:
            for k in [k for k, v in _uid_cache.items() if v[1] <= now]:
                _uid_cache.pop(k, None)
            if len(_uid_cache) >= _UID_CACHE_MAX:
                _uid_cache.clear()
        _uid_cache[token] = (uid, now + _UID_TTL)
    return uid


# ── Multi-tenant membership (platform-core-9) ──────────────────────────────────────────
# One Supabase login (auth_id) may hold an app_users row PER tenant it belongs to (mig 706). These
# `_memberships` (= list_memberships) and `_pick_membership` (= pick_membership) are imported from
# app.modules.core.membership at the top of this file — the single source of truth for the membership
# selection rule. They pick the membership row for the tenant the request is ACTING AS: the active
# tenant is declared by the client via the `x-active-org` header — UNTRUSTED, so it is honored ONLY
# when it names one of the login's memberships; otherwise the login's default membership is used. This
# mirrors the tenant-middleware rule exactly (single source of truth for "which tenant am I").


@router.get("/my-tenants")
def my_tenants(authorization: str = Header(default="")):
    """The tenants this ONE login belongs to (drives the post-login tenant picker + the top-bar
    switcher). Resolves purely from the token's auth_id, so it works BEFORE an active tenant is
    chosen. A single-membership login returns exactly one row ⇒ the frontend shows no picker."""
    uid = _uid_from_token(authorization)
    if not uid:
        raise HTTPException(401, "not authenticated")
    return _my_tenants_payload(sb(), uid)


def _my_tenants_payload(client, uid, rows=None, tmap=None, role_map=None):
    """Body of GET /my-tenants, shared with /bootstrap (ONE source — never duplicate this logic).
    `rows` lets a caller that already fetched the membership rows (bootstrap) share them; when None
    they are fetched here exactly as the endpoint always did. `tmap` ({org_id: tenants row}) and
    `role_map` ({(org_id, name): roles row}) likewise share bootstrap's batched fetches — when None
    each is fetched here per-row exactly as before."""
    if rows is None:
        rows = _memberships(client, uid)
    if not rows:
        return {"tenants": [], "count": 0}
    # tenant display names + per-membership role display (roles are per-org)
    orgs = [r.get("org_id") for r in rows if r.get("org_id")]
    if tmap is None:
        tmap = {}
        try:
            tens = (client.schema("storeops").table("tenants").select("org_id,name,slug")
                    .in_("org_id", orgs).execute().data) or []
            tmap = {t["org_id"]: t for t in tens}
        except Exception:
            pass
    default_org = next((r.get("org_id") for r in rows if r.get("is_default_org")), (orgs[0] if orgs else None))
    out = []
    for r in rows:
        o = r.get("org_id")
        if not o:
            continue
        t = tmap.get(o, {})
        rdisp = r.get("role")
        try:
            if r.get("role"):
                if role_map is not None:
                    rr0 = role_map.get((o, r["role"]))
                    if rr0:
                        rdisp = rr0.get("display_name") or r.get("role")
                else:
                    rr = (client.schema("storeops").table("roles").select("display_name")
                          .eq("org_id", o).eq("name", r["role"]).limit(1).execute().data) or []
                    if rr:
                        rdisp = rr[0].get("display_name") or r.get("role")
        except Exception:
            pass
        out.append({
            "org_id": o,
            # WHAT A HUMAN PICKS THIS COMPANY BY — dereferenced, never re-derived here (§POS-02).
            # This line used to read `t.get("name") or "Tenant"`: every unnamed company became the
            # same unchoosable word, and the mobile app, finding no usable name, fell through to
            # printing the org_id (owner's screenshot, 2026-10-30). The one home answers the name,
            # else the slug read back as words, and never a UUID.
            "name": _tenant_identity.picker_label_from(t, o),
            "slug": t.get("slug"),
            "role": r.get("role"),
            "role_display": rdisp,
            "is_default": (o == default_org),
            "super_admin": bool(r.get("super_admin")),
            "is_active": bool(r.get("is_active", True)),
        })
    return {"tenants": out, "count": len(out), "default_org": default_org,
            "super_admin": any(r.get("super_admin") for r in rows)}


@router.get("/me")
def whoami(background_tasks: BackgroundTasks, authorization: str = Header(default=""),
           x_active_org: str = Header(default=""), x_2fa_token: str = Header(default="")):
    """The logged-in user's profile + resolved role permissions FOR THE ACTIVE TENANT. Token-verified
    — the frontend sends the Supabase session access token as `Authorization: Bearer <token>` and, for
    a login that belongs to >1 tenant, the chosen tenant as `x-active-org`. The active tenant is
    membership-checked (an x-active-org the login doesn't belong to falls back to the default
    membership) so a single-tenant login is entirely unaffected."""
    uid = _uid_from_token(authorization)
    if not uid:
        raise HTTPException(401, "not authenticated")
    return _me_payload(sb(), uid, x_active_org, x_2fa_token, bg=background_tasks)


def _post_login_writes(user_row_id, org_id, seed_stale):
    """Fire-and-forget per-login writes: stamp last_login, then (when the tenant's stamped
    seed_version is behind the code's SEED_VERSION) run the self-provision sync. Runs as a
    BackgroundTask AFTER the response on the /me + /bootstrap hot path — neither write changes
    anything the response itself returns (sync_tenant touches tenant_modules + seeded default
    content, never the membership/roles/tenants fields already serialized). Order (stamp first,
    sync second) and best-effort semantics match the old inline code exactly; sync_tenant stays
    idempotent and stamps seed_version only on success, so a failed seed retries next login."""
    client = sb()
    try:
        client.schema("storeops").table("app_users").update(
            {"last_login": datetime.now(timezone.utc).isoformat()}).eq("id", user_row_id).execute()
    except Exception:
        pass
    if seed_stale:
        try:
            sync_tenant(client, org_id)
        except Exception:
            pass


def _me_payload(client, uid, x_active_org="", x_2fa_token="", rows=None,
                tenant_row=_TENANT_UNFETCHED, role_map=None, bg=None):
    """Body of GET /me, shared with /bootstrap (ONE source — never duplicate this logic). `rows`
    lets a caller that already fetched the membership rows (bootstrap) share them; `tenant_row`
    (the acting org's storeops.tenants row — pass None for fetched-and-absent) and `role_map`
    ({(org_id, name): roles row}) likewise share bootstrap's batched fetches. `bg`
    (BackgroundTasks) defers the fire-and-forget post-login writes to after the response; when
    None they run inline as before. Semantics are otherwise byte-identical to calling /me with
    the same headers."""
    if rows is None:
        rows = _memberships(client, uid)
    u = _pick_membership(rows, (x_active_org or "").strip() or None)
    if not u:
        return {"provisioned": False, "user": None, "permissions": {}}
    # `user.super_admin` is the LOGIN-level platform authority — the same two rungs the server's gate
    # reads (index §38.6), never the acting row's own flag. Copied, so the membership row is untouched.
    u = {**u, "super_admin": any(_platform_admin_rungs(rows, u, client))}
    org_id = u.get("org_id") or ORG_ID
    # ONE tenants-row fetch serves the tenant info, seed-version check and password/2FA policies
    # below (this same row was previously fetched up to 4x per request).
    t = tenant_row
    if t is _TENANT_UNFETCHED:
        try:
            t = _tenant_row(client, org_id)
        except Exception:
            t = None
    perms = {}
    if u.get("role"):
        rr_row = None
        if role_map is not None:
            rr_row = role_map.get((org_id, u["role"]))
        else:
            rr = client.schema("storeops").table("roles").select("display_name,permissions") \
                .eq("org_id", org_id).eq("name", u["role"]).limit(1).execute().data or []
            rr_row = rr[0] if rr else None
        if rr_row:
            perms = rr_row.get("permissions") or {}
            u["role_display"] = rr_row.get("display_name")
    # Post-login writes: best-effort last_login stamp + self-provision seed sync (how a NEW
    # feature auto-propagates to every existing tenant when SEED_VERSION bumps). Staleness is
    # decided off the already-fetched tenants row — mirroring needs_sync: no row (or no
    # seed_version column, pre-mig-076) => never stale.
    seed_stale = bool(t) and ("seed_version" in t) and (
        t["seed_version"] is None or t["seed_version"] < SEED_VERSION)
    # SKIPPED while impersonating: an admin looking at an employee's screen must not stamp that
    # employee's `last_login` (it would look like the person signed in) nor trigger their tenant's
    # seed sync. Both are pure side effects — omitting them changes nothing this response returns.
    if _impersonation.is_impersonating():
        pass
    elif bg is not None:
        bg.add_task(_post_login_writes, u["id"], org_id, seed_stale)
    else:
        _post_login_writes(u["id"], org_id, seed_stale)
    # Tenant pay-period + onboarding-setup status (mig 085) — powers the "finish setup" banner
    # (banner only, nothing blocked) and lets the schedule/payroll derive the tenant's work-week.
    tenant = None
    try:
        if t:
            tenant = {"org_id": t.get("org_id"), "name": t.get("name"),
                      "setup_complete": bool(t.get("setup_complete")),
                      "pay_period": _pp_settings(t),
                      # Free-trial state (mig 908) — powers the in-app countdown banner. None for a
                      # tenant carrying no plan stamp (every pre-908 row), which the client reads as
                      # "say nothing", so this is invisible until a trial actually exists.
                      "trial": _trial.trial_view(t)}
    except Exception:
        pass
    # Tenant VERTICAL (mig 1020, index §35) — what kind of business this is and what that hides: the
    # frontend nav gate (lib/rbac.ts verticalOK) reads hidden_modules / nav_hidden / uses_carriers from here
    # and spells no vertical itself. Best-effort: any failure leaves it off and the nav unchanged.
    if tenant is not None:
        try:
            from app.modules.core import verticals as _vert
            tenant["vertical"] = _vert.me_payload(client, org_id)
        except Exception:
            pass
    # Tenant carriers (mig 038) — drive carrier-scoped nav gating (a Boost tenant shouldn't see Total
    # pages, and vice-versa). Empty list = no carrier chosen yet → the frontend hides nothing.
    carriers = []
    try:
        cr = (client.schema("commcalc").table("carrier").select("name,code,is_default")
              .eq("org_id", org_id).execute().data) or []
        carriers = [{"name": c.get("name"), "code": c.get("code"), "is_default": c.get("is_default")}
                    for c in cr if c.get("name")]
    except Exception:
        pass
    # Auth-hardening: the tenant password policy (client-side strength hints) + the 2FA gate for the
    # active tenant/user. Best-effort — un-run migs degrade to code defaults / 2FA off (no lockout).
    pw_policy = _load_password_policy(client, org_id, t=t)
    tw_policy = _load_twofa_policy(client, org_id, t=t)
    tw_required = _twofa_required_for(tw_policy, u.get("role"), u.get("twofa_enabled"))
    tw_verified = bool(_sec.twofa_token_valid_for(x_2fa_token, uid, org_id, _sec.now_ts()))
    # item 10 — admin 2FA. When ADMIN_2FA_ENFORCE is on, a super-admin is REQUIRED to 2FA regardless of
    # tenant policy (the middleware enforces it with an any-org marker check). Tell the client so the
    # existing 2FA prompt fires instead of the super-admin hitting a silent 401 loop, and mirror the
    # any-org acceptance for `verified` so a marker minted in another tenant still counts.
    import os as _os2
    if u.get("super_admin") and _os2.environ.get("ADMIN_2FA_ENFORCE", "").lower() in ("1", "true", "yes"):
        tw_required = True
        if not tw_verified:
            try:
                _p = _sec.verify_2fa_token(x_2fa_token, _sec.now_ts())
                tw_verified = bool(_p and _p.get("a") == uid)
            except Exception:
                pass
    twofa = {"required": tw_required, "verified": tw_verified,
             "mode": tw_policy["mode"], "user_channels": u.get("twofa_channels") or ["email"]}
    # Admin "view as employee": the SERVER tells the client it is inside an impersonated session, so
    # the high-contrast banner is driven by verified server state rather than by anything the browser
    # stored. Absent/None for every normal request (~100% of traffic) — one extra read only while
    # impersonating. Best-effort: a failure here degrades to a banner without the name, never a 500.
    imp = None
    try:
        if _impersonation.is_impersonating():
            imp = _impersonation.session_brief(client, _impersonation.current().get("session_id"))
    except Exception:
        imp = {"active": True}
    # WHO THIS VIEWER IS TO A PAYOUT SURFACE (index §6j, §6m): the audience the server will serve them, whether they
    # hold THE carrier permission (`payout_audience.carrier_view_allowed` — the same function the server's refusal
    # asks, over the same role permissions) and the carrier pages refused to them — from THE registry
    # (`payout_audience.MANAGER_ONLY_SURFACES`) through THE self-scope answer (`storeops.role_is_self_scoped`), so
    # the nav hides exactly what the server refuses. Copied into a new dict (the roles row is untouched).
    # Best-effort: a failure leaves it off (nothing hidden; the server still refuses).
    try:
        from app.modules.commcalc import payout_audience as _pa
        from app.modules.storeops.router import role_is_self_scoped as _self_scoped
        _is_self = _self_scoped(org_id, u.get("role"))
        _carrier = _pa.carrier_view_allowed({"super_admin": u.get("super_admin"), "role": u.get("role"),
                                             "perms": perms}, caller_is_self=_is_self)
        perms = {**perms, "payout": _pa.viewer_payload(_is_self, _carrier)}
        # WHAT AN INDIVIDUAL CONTRIBUTOR MAY REACH, AND WHERE A STORE-LEVEL VIEWER LANDS (owner
        # 2026-11-04, index §CORE-33). The SAME `_is_self` answer computed just above — no second
        # read — through the ONE declaration `app.core.rep_surface`, which is also what the API
        # middleware refuses on. `lib/rbac.ts` holds no copy of this list; it reads this payload.
        from app.core import rep_surface as _rs
        from app.modules.storeops.router import _role_scope as _rscope
        # `perms` IS this role's permissions row (read at the top of this function), so the admin's
        # own per-function switches reach the payload with no second read: a tile, a page and the
        # API gate all subtract the same screens (§CORE-33.6). A grant here is a maximum — a switch
        # can only close a surface, never open one the declaration refuses.
        # AND THE TENANT'S BUSINESS TYPE (§CORE-33.7). `tenant["vertical"]` was resolved a few lines
        # above for the nav gate; the tiles read the SAME `nav_hidden` off it, so the landing page and
        # the sidebar hide exactly the same pages and neither needs a second read. A tenant with no
        # vertical payload (older row, failed read) subtracts nothing, which is today's behaviour.
        _nav_hidden = ((tenant or {}).get("vertical") or {}).get("nav_hidden") or []
        _rsv = _rs.viewer_payload(_is_self, _rscope(org_id, (u.get("role") or "").strip()),
                                  role_perms=perms, nav_hidden=_nav_hidden)
        if _rsv is not None:
            perms = {**perms, "rep_surface": _rsv}
    except Exception:
        pass
    # WHERE THIS VIEWER LANDS (owner 2026-11-30, index §CORE-56.10). THE one answer
    # `core/role_home.landing` — a landing the SETUP wrote is a default, not a decision, and resolves
    # to the tiled module page; one an admin really chose is served exactly as stored. Resolved HERE,
    # where the viewer's own permissions are composed, so `lib/rbac.ts` holds no copy of the retired
    # list and the roles row itself is untouched (the Roles screen still shows what is stored).
    perms = _role_home.resolved_perms(perms)
    return {"provisioned": True, "user": u, "permissions": perms,
            "active": bool(u.get("is_active", True)), "tenant": tenant, "carriers": carriers,
            "password_policy": pw_policy, "twofa": twofa,
            "default_cc": tw_policy.get("default_cc", _sec.DEFAULT_COUNTRY_CODE),
            "impersonation": imp}


@router.get("/bootstrap")
def bootstrap(background_tasks: BackgroundTasks, authorization: str = Header(default=""),
              x_active_org: str = Header(default=""), x_2fa_token: str = Header(default="")):
    """ONE post-sign-in call that replaces the frontend's sequential login waterfall (auth-config →
    my-tenants → pending-connections → me = 4 blocking round trips before first paint). Returns
    {rbac_enabled, tenants: <the /my-tenants payload>, pending: <the /pending-connections payload>,
    me: <the full /core/me payload or null>, active_org}. Token-verified exactly like /me (self-gates
    on Authorization; allowlisted in tenant_middleware with the same rationale as /core/me, incl.
    reachability BEFORE 2FA verification so the OTP flow can start). Every payload comes from the
    SAME shared helper as its original endpoint — the old endpoints stay fully intact and there is
    exactly one copy of each membership/fallback rule.

    Picker parity: when the login belongs to >1 tenant and x-active-org does not name one of them,
    `me` is null (the frontend shows the tenant picker, exactly mirroring today's flow — it never
    called /me in that state either). A single-membership or unprovisioned login always gets `me`
    resolved — x-active-org honored-iff-member, else default membership — byte-identical to /me."""
    uid = _uid_from_token(authorization)
    if not uid:
        raise HTTPException(401, "not authenticated")
    client = sb()
    rows = _memberships(client, uid)   # fetched ONCE; shared into both payload helpers below
    member_orgs = [r.get("org_id") for r in rows if r.get("org_id")]
    # Batched fetches shared into every payload helper (perf: the old path fetched the tenants row
    # up to 4x and the roles row twice per login). Superset .in_ queries keyed exactly afterwards;
    # on ANY failure the map stays None and each helper falls back to fetching for itself.
    tmap = None
    try:
        tens = (client.schema("storeops").table("tenants").select("*")
                .in_("org_id", member_orgs).execute().data) or []
        tmap = {tr["org_id"]: tr for tr in tens}
    except Exception:
        tmap = None
    role_map = None
    try:
        role_names = sorted({r["role"] for r in rows if r.get("role")})
        if member_orgs and role_names:
            rls = (client.schema("storeops").table("roles")
                   .select("org_id,name,display_name,permissions")
                   .in_("org_id", member_orgs).in_("name", role_names).execute().data) or []
            role_map = {(rl["org_id"], rl["name"]): rl for rl in rls}
        else:
            role_map = {}
    except Exception:
        role_map = None
    tenants = _my_tenants_payload(client, uid, rows=rows, tmap=tmap, role_map=role_map)
    pending = _pending_connections_payload(
        client, uid, email=next((r.get("email") for r in rows if r.get("email")), None))
    requested = (x_active_org or "").strip()
    if len(member_orgs) > 1 and requested not in member_orgs:
        me = None                      # >1 membership, no valid choice yet → frontend shows the picker
    else:
        acting = _pick_membership(rows, requested or None)
        trow = (tmap.get(acting.get("org_id") or ORG_ID)
                if (tmap is not None and acting) else _TENANT_UNFETCHED)
        me = _me_payload(client, uid, requested, x_2fa_token, rows=rows,
                         tenant_row=trow, role_map=role_map, bg=background_tasks)
    active_org = ((me.get("user") or {}).get("org_id")) if me else None
    return {"rbac_enabled": _rbac_enabled_flag(), "tenants": tenants, "pending": pending,
            "me": me, "active_org": active_org}


@router.post("/me/password-changed")
def password_changed(authorization: str = Header(default="")):
    """Clear the must_reset_password flag after the user sets a new password."""
    uid = _uid_from_token(authorization)
    if not uid:
        raise HTTPException(401, "not authenticated")
    sb().schema("storeops").table("app_users").update({"must_reset_password": False}) \
        .eq("auth_id", uid).execute()
    return {"ok": True}


# ── Tenants (SaaS logins) — super-admin onboarding ────────────────────────────────────
# A tenant = an org_id + metadata. Super-admins create tenants and provision each tenant's first
# admin login; that admin then manages their own company's users. ADDITIVE — single-tenant app
# is unaffected (org_id-from-session is a later phase). Backend is the guard (super_admin gate).
def _app_user_from_token(authorization: str, active_org: str = ""):
    """The caller's app_users row for the ACTIVE tenant (x-active-org). A single-membership login
    resolves to its one row regardless of active_org (today's behaviour)."""
    uid = _uid_from_token(authorization)
    if not uid:
        return None
    return _pick_membership(_memberships(sb(), uid), (active_org or "").strip() or None)


_authority_census: dict = {}
_AUTHORITY_TTL = 60.0


def _platform_authority_census(client):
    """HOW MANY logins already hold platform authority by a rung a screen can NAME (index §CORE-92).

        {"legacy": int|None, "registry": int|None}      None = could not be read

    THE ONE READ behind `house_bootstrap_decision`. An EMPTY table is a real 0; a read that RAISED is
    None, and the pure decision treats None as unknown and keeps the bootstrap rung (★ NO LOCKOUT ★).

    Cached for 60s because `/me` asks on every request. The cache can only ever be 60s STALE, never
    wrong in a direction that strands anybody: revoking the last holder restores the rung within the
    TTL, and seeding a new holder retires it within the TTL."""
    now = time.time()
    hit = _authority_census.get("v")
    if hit and (now - hit[0]) < _AUTHORITY_TTL:
        return hit[1]
    try:
        _rows = (client.schema("storeops").table("app_users").select("id,super_admin")
                 .eq("super_admin", True).execute().data) or []
        # The filter is sent AND the answer is re-checked here: a client that ignores its filter (an
        # in-memory double does) would otherwise report every login as a key holder and RETIRE the
        # rung for everybody — a lockout wearing the fix's name.
        legacy = sum(1 for r in _rows if r.get("super_admin"))
    except Exception:
        legacy = None
    try:
        rows = (client.schema("core").table("platform_operator")
                .select("auth_id,is_active,expires_at").execute().data) or []
        registry = sum(1 for r in rows if _operator.operator_row_active(r))
    except Exception:
        registry = None
    out = {"legacy": legacy, "registry": registry}
    _authority_census["v"] = (now, out)
    return out


_platform_authority_census.cache_clear = _authority_census.clear


def _platform_admin_rungs(rows, u, client):
    """(legacy, house) — THE two platform-authority rungs, read by `_require_super_admin` AND by `/me`
    (index §38.6). legacy = the super_admin flag on ANY membership (a login-level bypass, not a
    per-tenant grant); house = the acting membership is an admin of the house org (bootstrap). The
    client used to read `super_admin` off the ACTING row only, so a platform admin standing in a
    tenant whose row lacked the flag saw every platform page as "super-admin only" and the server
    disagreed — one fact, two answers. Now both ask this.

    ★ THE BOOTSTRAP RUNG RETIRES (§CORE-92, access probe 2026-12-15) ★ `house` used to be the SHAPE
    alone — org is the house org, role is admin — justified as *"so the very first operator is never
    locked out before the flag is seeded"*. Nothing asked whether it had since been seeded, so on
    production EIGHT house-org admins held every platform capability permanently and ONE of them
    appeared in any audit surface. The shape is still necessary; it is no longer sufficient. `client`
    is a REQUIRED argument because a caller that cannot ask the platform must not be able to answer
    for it."""
    legacy = any(r.get("super_admin") for r in (rows or []))
    house = False
    if bool(u and u.get("org_id") == ORG_ID and u.get("role") == "admin"):
        census = _platform_authority_census(client)
        house = bool(_operator.house_bootstrap_decision(
            legacy_flag_holders=census.get("legacy"),
            active_registry_operators=census.get("registry"))["live"])
    return legacy, house


def _require_super_admin(authorization: str, active_org: str = ""):
    """Super-admin = the super_admin flag on ANY of the login's memberships (super_admin is a
    login-level bypass, not a per-tenant grant), OR (bootstrap) a house-org admin — so the very
    first operator is never locked out before the flag is seeded.

    THE ONE GATE, with ONE optional layer on top (mig 984). `scoped_role_verdict` returns None —
    and this function then behaves EXACTLY as the four lines below always have — unless the platform
    has deliberately switched `enforce_scoped_roles` on. When it is on, authority is the operator
    registry's union decision (`operator.resolve_authority`) and the surface being called must be
    within the caller's SCOPED role. `owner`, a still-honored legacy flag and the house-admin
    bootstrap rung each carry every capability, so enforcement can only ever bite a role that was
    deliberately made narrower. See operator.py §SCOPED-ROLE ENFORCEMENT for the no-lockout argument.
    """
    uid = _uid_from_token(authorization)
    rows = _memberships(sb(), uid) if uid else []
    u = _pick_membership(rows, (active_org or "").strip() or None)
    legacy, house = _platform_admin_rungs(rows, u, sb())

    # ── THE CONSOLE'S OWN DOOR (§CORE-93, mig 1166) ─────────────────────────────────────────────
    # ★ WHY HERE AND NOT ON THE OPERATOR ROUTER ★ The door first gated `/api/v1/core/operator/*`
    # alone, and this PR's own security review found that platform authority is not confined there:
    # `POST /core/super-admins` MINTS A SUPER-ADMIN, and `/core/tenants`, the password-reset routes
    # and `/core/access-log` are gated by THIS function alone. A stolen bearer token — the very
    # threat a step-up door exists to stop — was refused at the console and could still escalate.
    # That is the §CORE-75 class: a control asking a smaller question than the thing it governs. So
    # the requirement is consulted where authority is RESOLVED, which is the one place every
    # super-admin surface already passes through.
    #
    # The PATH comes from `tenant_middleware.current_route()` — the contextvar introduced for mig
    # 984 for exactly this ("how a SCOPED operator role can gate the pre-existing super-admin
    # endpoints without editing every one of their call sites"). No second copy of that fact.
    #
    # ★ NO LOCKOUT ★ Three ways out, in order: the requirement is OFF by default, so this costs one
    # cached policy read and changes no answer; an EXEMPT path (the door, the session read, identity
    # and THE POLICY ENDPOINT THAT TURNS THIS OFF) is never narrowed; and an UNKNOWN path — an
    # in-process caller the middleware never saw, such as a report builder — falls back to today's
    # answer, the same posture the scoped-role layer above takes and for the same reason.
    if uid and (legacy or house):
        try:
            from app.core.tenant_middleware import current_route
            from app.modules.core.operator_api import console_session_verdict
            _cpath, _ = current_route()
        except Exception:
            _cpath, console_session_verdict = None, None
        if _cpath and console_session_verdict is not None:
            _cv = console_session_verdict(uid, _cpath)
            if _cv is not None and not _cv["allowed"]:
                raise HTTPException(403, _cv["message"])

    verdict = None
    if uid:
        try:
            from app.modules.core.operator_api import scoped_role_verdict
            verdict = scoped_role_verdict(uid, legacy_super_admin=legacy, house_admin=house)
        except Exception:
            verdict = None          # the layer can never be the reason a gate breaks
    if verdict is None:
        # ── UNCHANGED PATH — byte-identical to the gate before mig 984 ──────────────────────────
        if legacy:
            return u
        if house:
            return u
        raise HTTPException(403, "super-admin only")

    # ── ENFORCEMENT ON ──────────────────────────────────────────────────────────────────────────
    if not verdict["allowed"]:
        raise HTTPException(403, verdict["message"] or "super-admin only")
    if u:
        return u
    # A registry operator with no tenant membership at all (the fully separated persona the console
    # exists to create). They are authorized; they simply have no employment row to return, so the
    # shape callers expect is synthesized with NO org — an operator is not an employee of anyone.
    a = verdict.get("authority") or {}
    return {"auth_id": uid, "org_id": None, "email": None, "role": "operator",
            "super_admin": False, "operator_role": a.get("operator_role")}


@router.get("/access-log")
def access_log(authorization: str = Header(default=""), x_active_org: str = Header(default=""),
               date_from: str = "", date_to: str = "", actor: str = "", ip: str = "",
               anonymous_only: bool = False, group: str = "", limit: int = 500):
    """System access log (super-admin only). Raw rows, or a per-actor / per-IP summary (`group=actor|ip`)
    to spot a scraper — requests, distinct paths, first/last seen. Filter by date range / actor / IP /
    anonymous-only. Records who accessed the system with path, status, IP and GPS (mig 856)."""
    _require_super_admin(authorization, x_active_org)
    try:
        q = (get_supabase_admin().schema("core").table("access_log").select("*")
             .order("created_at", desc=True))
        if date_from:
            q = q.gte("created_at", date_from)
        if date_to:
            q = q.lte("created_at", date_to)
        if actor:
            q = q.eq("actor_auth_id", actor)
        if ip:
            q = q.eq("ip", ip)
        if anonymous_only:
            q = q.eq("anonymous", True)
        rows = (q.limit(min(int(limit or 500), 5000)).execute().data) or []
    except Exception as e:
        return {"rows": [], "ready": False, "error": f"{e} (is migration 856 applied?)"}
    if group in ("actor", "ip"):
        key = "actor_auth_id" if group == "actor" else "ip"
        agg = {}
        for r in rows:
            k = (str(r.get(key) or "").strip()) or ("(anonymous)" if group == "actor" else "(no-ip)")
            a = agg.get(k)
            if not a:
                a = agg[k] = {"key": k, "requests": 0, "_paths": set(), "anonymous": bool(r.get("anonymous")),
                              "first": r.get("created_at"), "last": r.get("created_at"),
                              "sample_ip": r.get("ip"), "sample_ua": r.get("user_agent"),
                              "gps_lat": r.get("gps_lat"), "gps_lng": r.get("gps_lng")}
            a["requests"] += 1
            if r.get("path"):
                a["_paths"].add(r["path"])
            ts = r.get("created_at")
            if ts:
                a["first"] = min(a["first"] or ts, ts)
                a["last"] = max(a["last"] or ts, ts)
        out = []
        for a in agg.values():
            a["distinct_paths"] = len(a.pop("_paths"))
            out.append(a)
        out.sort(key=lambda x: -x["requests"])
        return {"group": group, "rows": out, "scanned": len(rows)}
    return {"rows": rows, "count": len(rows)}


@router.post("/audit/prune/run-due")
def prune_audit_logs(x_notify_secret: str = Header(default=""),
                     access_days: int = 0, failure_days: int = 0):
    """Retention sweep for the audit logs (Security Controls Spec §3, P0). Deletes access_log rows
    older than `access_days` (default 365) and failure_log rows older than `failure_days` (default 180),
    keeping a 30-day floor. The impersonation log and crm_lookup_audit — the audit-of-record — are
    never touched. Secret-guarded like /notify/run-due, with a CONSTANT-TIME compare; pg_cron may also
    call the SQL function directly (mig 857). Path ends in /run-due so the tenant middleware allowlists
    it for the JWT-less scheduler."""
    # ONE HOME for the run secret (index §CORE-59): this handler kept its own constant-time compare
    # against the PRIMARY secret only, so a rotation through NOTIFY_RUN_SECRET_NEXT would have locked
    # this one sweep out while the other 42 kept working. `core.run_secret` is the house answer.
    if not verify_notify_secret(x_notify_secret):
        raise HTTPException(403, "forbidden")
    args = {"p_access_retain_days": int(access_days) if access_days else 365,
            "p_failure_retain_days": int(failure_days) if failure_days else 180}
    try:
        rows = (get_supabase_admin().schema("core").rpc("prune_audit_logs", args).execute().data) or []
        deleted = {r.get("table_name"): r.get("rows_deleted") for r in rows}
        return {"ok": True, "deleted": deleted}
    except Exception as e:
        # function absent (mig 857 un-run) or DB error → report, never 500 the scheduler
        return {"ok": False, "error": f"{e} (is migration 857 applied?)"}


@router.post("/location-fixes/prune/run-due")
def prune_location_fixes(x_notify_secret: str = Header(default=""), dry_run: bool = False):
    """Retention sweep for EVERY relation that stores where a person was (index §CORE-31).

    WHY IT EXISTS. Two tenant settings promised a retention window and nothing deleted anything:
    `punch_geo_retention_days` (mig 1112, found by that feature's security pass) and
    `checkin_geo_retention_days` (mig 986, declared on the control box as
    `marketing_checkin_gps_retention` = `unmonitored`, "no purge job runs"). One class, two
    instances, so this sweep is the mechanism — it reads
    `core/geo_retention.LOCATION_RELATIONS` and has no notion of any particular relation.

    WHAT IT CLEARS: the COORDINATES. What it KEEPS: the verdict and the distance — so honouring the
    promise never changes a flag, a report or an export, only the ability to re-derive one from a raw
    position. A row written before its relation's stamp column existed carries no commitment and is
    REPORTED (`no_retention_stamp` on the GET below), never purged on a guess.

    Secret-guarded with a CONSTANT-TIME compare, like `/core/audit/prune/run-due` and
    `/notify/run-due`, and the path ends in `/run-due` so the tenant middleware allowlists it for the
    JWT-less scheduler. Platform-wide by design: it is a scheduler job honouring every tenant's own
    declared window, not a tenant request. Degrades to `ok: false` with the migration named rather
    than 500ing the scheduler."""
    if not verify_notify_secret(x_notify_secret):
        raise HTTPException(403, "forbidden")

    def _client_for(entry):
        return get_supabase_admin().schema(entry["schema"])

    if dry_run:
        # Report what WOULD be cleared without writing — the first run on real data should be
        # readable before it is irreversible.
        out = []
        for entry in _geo_ret.LOCATION_RELATIONS:
            try:
                client = _client_for(entry)
                # The SAME narrowing the sweep does, through the one home: a capture kind whose
                # migration the owner has not applied yet is dropped and NAMED, so this preview
                # cannot 42703 on it and read as "the whole relation is broken".
                entry, _missing = _geo_ret.entry_as_stored(
                    entry, lambda: client.table(entry["table"]))
                rows = [] if not entry["captures"] else (
                    client.table(entry["table"])
                    .select(",".join(("id", entry["stamp"]) + _geo_ret.fix_columns_for(entry)))
                    .not_.is_(entry["stamp"], "null").limit(_geo_ret.PAGE).execute().data) or []
                out.append({**_geo_ret.retention_summary(rows, entry), "ok": True,
                            **({"schema_behind": list(_missing)} if _missing else {})})
            except Exception as e:                             # noqa: BLE001 — reported, never raised
                out.append({"relation": entry["relation"], "ok": False,
                            "error": f"{e} (is migration {entry['migration']} applied?)"})
        return {"ok": all(r.get("ok") for r in out), "dry_run": True, "relations": out}

    return _geo_ret.sweep_all(_client_for)


@router.get("/location-fixes/retention")
def location_fix_retention(authorization: str = Header(default=""), x_active_org: str = Header(default=""),
                           org_id: str = ORG_ID):
    """What this tenant is holding, what is due, and what carries no retention commitment at all.

    This is what makes the promise measurable rather than theoretical, and it is what the control box
    reads instead of the `unmonitored` declaration it carried before (index §23.7, §CORE-31). Returns
    counts only — never a coordinate, and never another tenant's rows."""
    _require_super_admin(authorization, x_active_org)
    out = []
    for entry in _geo_ret.LOCATION_RELATIONS:
        try:
            client = get_supabase_admin().schema(entry["schema"])
            # Narrowed through the one home, and PROBED ORG-SCOPED: asking whether a column exists
            # is still a read, so it carries this caller's org like every other read here.
            entry, _missing = _geo_ret.entry_as_stored(
                entry, lambda: client.table(entry["table"]), lambda q: q.eq("org_id", org_id))
            rows = [] if not entry["captures"] else (
                client.table(entry["table"])
                .select(",".join(("id", entry["stamp"]) + _geo_ret.fix_columns_for(entry)))
                .eq("org_id", org_id).limit(20000).execute().data) or []
            out.append({**_geo_ret.retention_summary(rows, entry), "ok": True,
                        **({"schema_behind": list(_missing)} if _missing else {})})
        except Exception as e:                                 # noqa: BLE001 — reported, never raised
            out.append({"relation": entry["relation"], "what": entry.get("what"), "ok": False,
                        "error": f"{e} (is migration {entry['migration']} applied?)"})
    return {"relations": out, "ok": all(r.get("ok") for r in out)}


# ── Incident-response containment tools (External Threat Defense Plan §1.1 / §4.2) ────────────────
@router.get("/ip-block")
def ip_block_list(authorization: str = Header(default=""), x_active_org: str = Header(default="")):
    """List blocked IPs (super-admin). Backs the IRP 'block malicious source IPs' step (mig 860)."""
    _require_super_admin(authorization, x_active_org)
    from app.core import ip_block
    try:
        return {"rows": ip_block.listing()}
    except Exception as e:
        return {"rows": [], "ready": False, "error": f"{e} (is migration 860 applied?)"}


class IpBlockIn(StrictModel):
    ip: str = ""
    reason: str = ""
    minutes: int | None = None


class IpUnblockIn(StrictModel):
    ip: str = ""


class SessionRevokeIn(StrictModel):
    auth_id: str = ""


@router.post("/ip-block")
def ip_block_add(body: IpBlockIn, authorization: str = Header(default=""), x_active_org: str = Header(default="")):
    """Block an IP now (super-admin). Optional `minutes` for a temporary block; omit for permanent.
    Takes effect within ~30s fleet-wide (immediately in the process that handled the request)."""
    caller = _require_super_admin(authorization, x_active_org)
    ip = (body.ip or "").strip()
    if not ip:
        raise HTTPException(400, "ip required")
    expires_at = None
    if body.minutes:
        from datetime import datetime, timezone, timedelta
        expires_at = (datetime.now(timezone.utc) + timedelta(minutes=int(body.minutes))).isoformat()
    from app.core import ip_block
    ip_block.add(ip, reason=(body.reason or ""),
                 created_by=(caller.get("email") or caller.get("auth_id") or ""), expires_at=expires_at)
    return {"ok": True}


@router.post("/ip-block/remove")
def ip_block_remove(body: IpUnblockIn, authorization: str = Header(default=""), x_active_org: str = Header(default="")):
    """Unblock an IP (super-admin)."""
    _require_super_admin(authorization, x_active_org)
    ip = (body.ip or "").strip()
    if not ip:
        raise HTTPException(400, "ip required")
    from app.core import ip_block
    ip_block.remove(ip)
    return {"ok": True}


@router.post("/sessions/revoke")
def sessions_revoke(body: SessionRevokeIn, authorization: str = Header(default=""), x_active_org: str = Header(default="")):
    """IRP session purge (super-admin): end all active sessions, or one user's (`auth_id`). ENFORCED
    when SESSION_ENFORCE is on — the response reports whether it's currently enforced."""
    _require_super_admin(authorization, x_active_org)
    from app.core import session_guard
    auth_id = (body.auth_id or "").strip() or None
    n = session_guard.revoke(auth_id)
    return {"ok": True, "revoked": n, "enforced": session_guard.enforce()}


# ── Export governance (Security Controls Spec §3/§4, item 7) ─────────────────────────────────────
class ExportEventIn(StrictModel):
    report: str = ""
    format: str = ""
    total_rows: int = 0
    sheets: list | None = None
    # WHICH FILTERS PRODUCED THIS FILE (index §CORE-85). The browser sends the active filters as
    # `[{label, values}]`, derived in ONE place from the same StandardFilterValue the shared filter
    # bar drives (`lib/standard-filters.describeStandardFilters`); the sentence is built HERE, by
    # `app/core/export_scope`, so the file's account of itself is server-derived like the rest of the
    # watermark. ABSENT (None) is a DIFFERENT fact from an empty list: absent means this surface does
    # not report its filters, empty means it does and none were active. Never collapse the two —
    # putting "everything" in an unwired surface's mouth is how the class hides.
    #
    # DELIBERATELY UNTYPED, AND AN INTEGRATION TEST IS WHY. Declared `list | None`, a scalar
    # ("everything", 7) made Pydantic refuse the whole REQUEST with 422 — and `governExport` catches a
    # failed audit call and returns {}, so the file would then have exported with NO WATERMARK AT ALL:
    # a malformed footer costing the reader the who and the when as well. AN EXPORT MUST NOT BE LOST,
    # NOR STRIPPED, OVER ITS OWN FOOTER. So the shape is validated in exactly ONE place —
    # `export_scope.normalize`, which degrades anything unusable to NOT DECLARED rather than to
    # "none" — and nothing here can refuse a request over it. The browser only ever sends a list or
    # nothing; this is about what a malformed one may COST, not about what we expect.
    scope: Any = None


@router.post("/export-event")
def export_event(body: ExportEventIn, authorization: str = Header(default=""), x_active_org: str = Header(default="")):
    """Record a user-initiated export (audit + volume cap + watermark). Any signed-in user. Returns a
    server-derived watermark to stamp on the file and whether the row count exceeds the cap
    (EXPORT_MAX_ROWS, default 50000; super-admins exempt). Best-effort audit — the export itself
    repackages data the caller already fetched through gated APIs, so a log fault never blocks it."""
    uid = _uid_from_token(authorization)
    if not uid:
        raise HTTPException(401, "not authenticated")
    import os
    from datetime import datetime, timezone
    client = sb()
    caller = _resolve_caller(client, uid, (x_active_org or "").strip() or None) or {}
    email = (_email_for_uid(client, uid) or "").strip().lower()
    org_id = caller.get("org_id") or (x_active_org or "").strip() or ORG_ID
    rows = int(body.total_rows or 0)
    cap = int(os.environ.get("EXPORT_MAX_ROWS", "50000") or 50000)
    over = bool(cap > 0 and rows > cap and not caller.get("super_admin"))
    ts = datetime.now(timezone.utc)
    who = email or caller.get("role") or "user"
    # WHO, WHEN, AND WHAT IT WAS NARROWED BY (§CORE-85). Two exports of one report a minute apart
    # disagreed by 462 activations because both were right and neither said which filters produced
    # it; the scope line is what makes two runs tellable apart, so it is part of the watermark rather
    # than something a reader has to reconstruct. ONE builder, in app/core/export_scope.
    from app.core import export_scope
    scope_rows = export_scope.normalize(body.scope)
    scope_text = export_scope.sentence(body.scope)
    watermark = f"Exported by {who} • {ts.strftime('%Y-%m-%d %H:%M UTC')} • {scope_text} • MetricsPro"
    try:
        _row = {
            "org_id": org_id, "actor_auth_id": uid, "actor_email": email or None,
            "actor_role": caller.get("role"), "report": str(body.report or "")[:200],
            "format": str(body.format or "")[:20], "total_rows": rows,
            "sheets": body.sheets or None, "over_cap": over, "blocked": over,
        }
        # The audited row keeps the WHOLE pick (the sentence abbreviates a long one), so the export
        # can be re-run from its own record. `scope` is None when the surface did not declare, which
        # is the state the register must be able to report on while surfaces are still being wired.
        _row["scope"] = scope_rows
        _row["scope_text"] = scope_text
        get_supabase_admin().schema("core").table("export_event").insert(_row).execute()
    except Exception:
        pass   # best-effort audit — mig 1164 adds the two columns; before it lands the insert raises
               # and is swallowed here exactly as every other audit fault already is. The WATERMARK
               # does not depend on the insert, so the stamped file is correct either way (§POS-01:
               # a feature whose DB support is unapplied DEGRADES rather than misreports).
    return {"ok": True, "watermark": watermark, "over_cap": over, "blocked": over, "max_rows": cap,
            "scope_text": scope_text}


@router.get("/export-event")
def export_event_list(authorization: str = Header(default=""), x_active_org: str = Header(default=""),
                      limit: int = 200):
    """Recent exports (super-admin) — who exported what report, how many rows, in what format."""
    _require_super_admin(authorization, x_active_org)
    try:
        return {"rows": (get_supabase_admin().schema("core").table("export_event").select("*")
                         .order("created_at", desc=True).limit(min(max(limit, 1), 2000)).execute().data) or []}
    except Exception as e:
        return {"rows": [], "ready": False, "error": f"{e} (is migration 862 applied?)"}


def _require_setting(authorization: str, active_org: str, area: str):
    """Server-side gate for a permission-controlled ADMIN operation. Resolves the caller from the
    verified JWT (never from a client-set body/header) and requires edit rights on `area` via the
    existing `_can_edit_setting` precedence (super_admin → explicit settings[area] grant/deny →
    full-scope admin). Returns the caller dict on success.

    Raises 401 when the request carries no valid token and 403 when the caller lacks the right. This
    is the SAME gate the account-security endpoints already use (e.g. POST /users/set-password gates on
    area 'security'); applying it to the role/user write paths closes the privilege-escalation holes
    where those endpoints self-gated on nothing but the UI hiding the control. `_can_edit_setting` is
    defined later in this module — resolved at call time, which is fine (this only runs per request)."""
    uid = _uid_from_token(authorization)
    if not uid:
        raise HTTPException(401, "not authenticated")
    caller = _resolve_caller(sb(), uid, active_org)
    if not _can_edit_setting(caller, area):
        raise HTTPException(403, f"not authorized to edit {area}")
    return caller


def _mods(**on):
    # ONE key universe (platform-core-3): canonical entitlement modules (MODULE_CATALOG) + role-gate
    # keys (admin). A module key present with False is equivalent to ABSENT for every RBAC consumer
    # (canSeeItem/canAccessPath do `!modules[m]`), so widening the base to the full catalog is
    # behavior-neutral — it only removes the drift between this seed list and the catalog.
    base = {k: False for k in (*MODULE_CATALOG.keys(), *ROLE_GATE_KEYS)}
    base.update(on)
    return base


# the role set seeded into every new tenant (mirror of migration 015 + helpdesk); the tenant admin
# edits them afterward on their own Roles & Access.
# The vertical-scoped modules (franchise_ops / supply_ordering / royalty, mig 1020) are granted here to the
# roles that run a store; the tenant's VERTICAL decides whether they exist at all (verticalOK / module_enabled),
# so for any other kind of business the grant is inert.
# `closing` (Daily Closing) is a store-operations feature: every tier that already gets `storeops`
# (admin / market / store manager) also gets `closing` so a NEW tenant's managers can run closings out
# of the box — the seed list stays in lockstep with MODULE_CATALOG. FORWARD-ONLY: this seeds roles at
# tenant CREATION; it never rewrites an existing tenant's role rows, so the house/Boost org is untouched
# (byte-identical). An existing tenant grants/revokes any module per role on /admin/roles.
_BASE_ROLES = [
    # NO "home" KEY, DELIBERATELY (owner 2026-11-30, §CORE-56.10): a seeded landing is a copy of the
    # house default inside a data row, and a copy cannot be changed by changing the default — that is
    # exactly why §CORE-56's new landing reached nobody. A role with no `home` reads
    # `core/role_home.DEFAULT`. `/my` below is NOT a default but the rep landing (§CORE-33), so it stays.
    ("admin", "Admin", {"modules": _mods(commissions=True, targets=True, asset=True, vip=True, storeops=True, closing=True, notify=True, helpdesk=True, hr=True, ai_assistant=True, admin=True, franchise_ops=True, supply_ordering=True, royalty=True), "scope": "all"}),
    ("market_manager", "Market Manager", {"modules": _mods(commissions=True, targets=True, asset=True, vip=True, storeops=True, closing=True, notify=True, helpdesk=True, hr=True, ai_assistant=True, franchise_ops=True, supply_ordering=True, royalty=True), "scope": "market"}),
    ("store_manager", "Store Manager", {"modules": _mods(commissions=True, targets=True, asset=True, storeops=True, closing=True, helpdesk=True, ai_assistant=True, franchise_ops=True, supply_ordering=True), "scope": "store", "home": "/my"}),
    ("sales_rep", "Sales Rep", {"modules": _mods(targets=True, helpdesk=True), "scope": "self", "home": "/my"}),
]


@router.get("/tenants")
def list_tenants(authorization: str = Header(default="")):
    _require_super_admin(authorization)
    client = sb()
    tens = client.schema("storeops").table("tenants").select("*").order("created_at").execute().data or []
    users = client.schema("storeops").table("app_users").select("org_id,auth_id").execute().data or []
    cnt: dict = {}
    for u in users:
        o = u.get("org_id")
        c = cnt.setdefault(o, {"users": 0, "logins": 0})
        c["users"] += 1
        if u.get("auth_id"):
            c["logins"] += 1
    for t in tens:
        t.update(cnt.get(t["org_id"], {"users": 0, "logins": 0}))
    return {"tenants": tens}


def _set_tenant_vertical(client, org_id, value):
    """Validate a vertical against the vocabulary (core/verticals — never a literal here) and write it.
    Returns (ok, message). A value not in the vocabulary is refused, never stored."""
    from app.modules.core import verticals as _vert
    vocab, ready = _vert.load_vocab(client)
    v = str(value or "").strip()
    if not _vert.valid_choice(v, vocab):
        return False, "unknown business type"
    if not ready:
        return False, "business types are not set up yet (migration 1020 pending)"
    try:
        client.schema("storeops").table("tenants").update({"vertical": v}).eq("org_id", org_id).execute()
    except Exception:
        return False, "business type could not be saved (migration 1020 pending)"
    return True, "saved"


def _refuse_taken_identity(client, name=None, slug=None, org_id=None):
    """Refuse a company whose NAME or SLUG another company already holds (§CORE-107, owner directive
    2026-12-22). Shared by create and rename so the two cannot disagree about what is taken.

    `org_id` is the row saving itself — a rename that keeps its own slug is not a collision. Both
    questions are asked of the ONE home, which also decides what "already holds it" means: a slug is
    held by a closed company too (it keys the agency lookup), a name is not (it only labels).

    A read that fails answers "nothing is taken" rather than raising: the one home degrades to an
    empty list, and a database that cannot be read must not be able to block a signup. The unique
    index of migration 1179 is the half of this that cannot be degraded.
    """
    rows = _tenant_identity.identity_rows(client)
    if slug and _tenant_identity.slug_taken_by(rows, slug, exclude_org=org_id):
        raise HTTPException(409, f"another company already uses the address '{slug}' — choose a different one")
    if name and _tenant_identity.name_taken_by(rows, name, exclude_org=org_id):
        raise HTTPException(409, f"another company is already called '{name}' — choose a different name")


def _provision_tenant(client, name, admin_email, admin_name=None, password=None, slug=None, must_reset=True,
                      package_key=None, vertical=None):
    """Create a tenant (org_id) + seed base roles + module entitlements + provision its first admin
    login. Shared by super-admin create-tenant AND self-serve signup. Returns the temp password only
    when one was auto-generated (super-admin flow), not when the caller chose it (signup)."""
    new_org = str(uuid.uuid4())
    # A SLUG IS AN IDENTITY (§CORE-107). It is derived in the one home rather than here, and it is
    # checked against every tenant that already exists — `commcalc/agency.lookup_sub_tenant`
    # resolves a company BY this string, so two companies answering to one slug is a link pointed at
    # whichever row came back first. The check refuses; it never silently uniquifies, because a
    # company that asked for a slug and quietly got another one cannot be found by the slug it
    # believes it has.
    slug = _tenant_identity.slug_from_name(slug) or _tenant_identity.slug_from_name(name)
    _refuse_taken_identity(client, name=name, slug=slug)
    tenant_row = {"org_id": new_org, "name": name, "slug": slug}
    # Free trial (mig 908): a BRAND-NEW company starts on the trial the operator configured (default
    # 30 days). Best-effort by design — start_trial_fields() returns {} when trials are switched off
    # OR when mig 908 has not been applied, and the insert then carries exactly the columns it did
    # before, so provisioning can never fail because of the trial. Existing tenants are untouched:
    # this only ever runs on an org_id being created right now.
    try:
        tenant_row.update(_trial.start_trial_fields(client))
    except Exception:
        pass
    # The plan the signer-up picked on the intake form (mig 908 gave tenants.package_key a home and
    # nothing had ever written to it). Recorded, NOT charged — the trial is card-free by design and
    # the marketing site promises exactly that, so this says which plan they intend to land on when
    # the trial ends. Same best-effort contract as the trial fields above: the pre-908 retry below
    # drops it rather than failing provisioning.
    if package_key:
        tenant_row["package_key"] = package_key
    try:
        client.schema("storeops").table("tenants").insert(tenant_row).execute()
    except Exception:
        # A pre-908 database rejects the trial columns — retry with the original three so an un-run
        # migration degrades to "no trial" instead of blocking signup entirely.
        client.schema("storeops").table("tenants").insert(
            {"org_id": new_org, "name": name, "slug": slug}).execute()
    # The kind of business (mig 1020) — written BEFORE sync_tenant so the first entitlement pass already
    # drops the modules that do not belong to it. Its own best-effort write: a pre-1020 database simply
    # leaves the tenant on the default vertical, and provisioning never fails because of it.
    if vertical:
        _set_tenant_vertical(client, new_org, vertical)
    client.schema("storeops").table("roles").insert(
        [{"org_id": new_org, "name": n, "display_name": d, "permissions": p} for (n, d, p) in _BASE_ROLES]).execute()
    # Entitlement + tenant-safe default content in one shot: enables modules per the (all-access
    # default) plan and seeds HR onboarding / store-visit checklist / default company / etc.
    # (carrier-neutral — the tenant adds its own carrier on Mapping → Carriers).
    try:
        sync_tenant(client, new_org)
    except Exception:
        pass  # entitlement engine (mig 053/076) may be absent in some envs — non-fatal
    pw = password or _gen_temp_pw()
    auth_id, created, err = _create_or_link_auth(get_supabase_admin(), admin_email, pw)
    client.schema("storeops").table("app_users").insert({
        "org_id": new_org, "auth_id": auth_id, "email": admin_email,
        "full_name": admin_name or f"{name} Admin", "role": "admin",
        "is_active": True, "must_reset_password": must_reset, "super_admin": False,
    }).execute()
    return {"org_id": new_org, "name": name, "admin_email": admin_email,
            "temp_password": (None if password else pw), "auth_created": created, "auth_error": err}


class CreateTenantIn(LaxModel):
    name: str = ""
    admin_email: str = ""
    admin_name: str = ""
    temp_password: str = ""
    slug: str = ""
    vertical: str = ""


@router.post("/tenants")
def create_tenant(body: CreateTenantIn, authorization: str = Header(default="")):
    """Super-admin: create a tenant + provision its first admin login (returns a temp password)."""
    _require_super_admin(authorization)
    name = (body.name or "").strip()
    admin_email = (body.admin_email or "").strip().lower()
    if not name or not admin_email:
        raise HTTPException(400, "name and admin_email required")
    return _provision_tenant(sb(), name, admin_email, (body.admin_name or None),
                             password=(body.temp_password or None), slug=(body.slug or None), must_reset=True,
                             vertical=(body.vertical or None))


# ─────────────────────────────────────────────
# PLATFORM SUPER-ADMINS — logins that bypass tenant isolation (cross-tenant operators).
# Audit + manage here instead of one-off SQL (mig 055 blanket-elevated house admins → drift).
# ─────────────────────────────────────────────

@router.get("/super-admins")
def list_super_admins(authorization: str = Header(default="")):
    """Super-admin: every login holding platform-wide (cross-tenant) access. These bypass tenant
    scoping (tenant_middleware honours super_admin), so this is the audit surface for who holds the keys."""
    _require_super_admin(authorization)
    client = sb()
    rows = (client.schema("storeops").table("app_users")
            .select("id,email,full_name,role,org_id,is_active,last_login")
            .eq("super_admin", True).order("email").execute().data) or []
    out = [{**r, "rungs": ["flag"]} for r in rows]
    # ★ A HOLDER NO SCREEN CAN NAME CANNOT BE REVOKED (§CORE-92) ★ This list read the `super_admin`
    # COLUMN and nothing else, so everybody riding the house-org bootstrap rung was invisible to the
    # one surface that exists to find them — 8 on production, 1 of them listed. While that rung is
    # live its riders hold every platform capability, so they belong here, named, with the rung they
    # are in by. When it has retired they hold nothing and the list is the flag holders alone.
    census = _platform_authority_census(client)
    boot = _operator.house_bootstrap_decision(legacy_flag_holders=census.get("legacy"),
                                              active_registry_operators=census.get("registry"))
    if boot["live"]:
        seen = {str(r.get("email") or "").strip().lower() for r in rows}
        try:
            riders = (client.schema("storeops").table("app_users")
                      .select("id,email,full_name,role,org_id,is_active,last_login")
                      .eq("org_id", ORG_ID).eq("role", "admin").order("email").execute().data) or []
        except Exception:
            riders = []
        for r in riders:
            if r.get("is_active") is False:
                continue
            # Re-checked for the same reason as the census: the filter is sent, and the answer is
            # verified, so a client that ignores it cannot put another tenant's admin on this list.
            if r.get("org_id") != ORG_ID or str(r.get("role") or "").lower() != "admin":
                continue
            if str(r.get("email") or "").strip().lower() in seen:
                continue
            out.append({**r, "rungs": ["house_bootstrap"]})
    return {"super_admins": out, "bootstrap": boot}


class CreateSuperAdminIn(LaxModel):
    email: str = ""
    temp_password: str = ""
    full_name: str = ""


@router.post("/super-admins")
def create_super_admin(body: CreateSuperAdminIn, authorization: str = Header(default="")):
    """Super-admin: mint OR elevate a PLATFORM super-admin. A brand-new email gets a Supabase Auth
    login created (house org = the platform home; super_admin bypasses tenant scoping regardless of
    org_id) and a temp password returned. An EXISTING login is simply flagged — its password is left
    untouched. Idempotent."""
    _require_super_admin(authorization)
    email = (body.email or "").strip().lower()
    if not email:
        raise HTTPException(400, "email required")
    client = sb()
    existing = (client.schema("storeops").table("app_users").select("*")
                .eq("org_id", ORG_ID).eq("email", email).limit(1).execute().data) or []
    # Existing, already-linked login → just elevate; never touch their credential.
    if existing and existing[0].get("auth_id"):
        client.schema("storeops").table("app_users").update(
            {"super_admin": True, "role": "admin", "is_active": True}
        ).eq("id", existing[0]["id"]).execute()
        return {"email": email, "elevated": True, "created": False, "temp_password": None}
    # New login (or an orphan row without an auth account) → create/link auth + stamp super_admin.
    chose_pw = bool((body.temp_password or "").strip())
    pw = (body.temp_password or "").strip() or _gen_temp_pw()
    auth_id, created, err = _create_or_link_auth(get_supabase_admin(), email, pw)
    if not auth_id:
        raise HTTPException(500, f"could not create login: {err}")
    fields = {"org_id": ORG_ID, "auth_id": auth_id, "email": email,
              "full_name": (body.full_name or "").strip() or None,
              "role": "admin", "is_active": True, "super_admin": True,
              "must_reset_password": not chose_pw}
    if existing:
        client.schema("storeops").table("app_users").update(fields).eq("id", existing[0]["id"]).execute()
    else:
        client.schema("storeops").table("app_users").insert(fields).execute()
    return {"email": email, "elevated": bool(existing), "created": created,
            "temp_password": (None if chose_pw else pw)}


@router.delete("/super-admins")
def revoke_super_admin(email: str = "", authorization: str = Header(default="")):
    """Super-admin: strip platform access from a login (demote to a normal tenant-scoped user). Does
    NOT delete the login. Refuses to remove the LAST super-admin so the platform can't be locked out."""
    _require_super_admin(authorization)
    email = (email or "").strip().lower()
    if not email:
        raise HTTPException(400, "email required")
    client = sb()
    supers = (client.schema("storeops").table("app_users").select("id,email")
              .eq("super_admin", True).execute().data) or []
    if len(supers) <= 1:
        raise HTTPException(400, "cannot remove the last platform super-admin")
    if not any((s.get("email") or "").lower() == email for s in supers):
        raise HTTPException(404, "no super-admin with that email")
    # §CORE-12: the last-super-admin refusal above protects the PLATFORM; this one protects the
    # CALLER. Stripping your own flag is legitimate (the operator-registry cutover) and stays
    # allowed wherever the role behind it still carries the authority — it is refused only in a
    # tenant where the flag was the only thing holding the door open.
    _caller_uid = _uid_from_token(authorization)
    _own = [r for r in _memberships(client, _caller_uid)
            if (r.get("email") or "").lower() == email]
    if _own:
        _refuse_self_lockout(client, authorization, [r.get("org_id") for r in _own],
                             row_changes={r["id"]: {"super_admin": False} for r in _own},
                             detail="removing your own platform super-admin flag")
    (client.schema("storeops").table("app_users").update({"super_admin": False})
     .eq("super_admin", True).eq("email", email).execute())
    return {"email": email, "revoked": True}


@router.get("/modules")
def list_modules():
    """PUBLIC: the canonical module registry (module_key → label). Single source of truth is
    core.module_catalog (mig 700), with an in-code fallback so an unrun migration is a no-op.
    Drives the billing plan editor's per-module picker and the tenant entitlement view."""
    cat = load_module_catalog(sb())
    return {"modules": [{"key": k, "label": v} for k, v in cat.items()]}


@router.post("/tenants/sync")
def sync_tenants_endpoint(authorization: str = Header(default=""), x_notify_secret: str = Header(default="")):
    """Reconcile EVERY tenant — module entitlement (all-access default) + tenant-safe default
    content — bringing tenants created before a feature shipped up to date. Auth: super-admin,
    OR the NOTIFY_RUN_SECRET header (so a post-deploy / cron backfill can run without a UI token)."""
    if not verify_notify_secret(x_notify_secret):
        _require_super_admin(authorization)
    return sync_all_tenants(sb())


@router.post("/tenants/{org_id}/sync")
def sync_one_tenant_endpoint(org_id: str, authorization: str = Header(default="")):
    """Super-admin: reconcile a SINGLE tenant's entitlement + default content."""
    _require_super_admin(authorization)
    return sync_tenant(sb(), org_id)


def _signups_open() -> bool:
    return os.environ.get("SIGNUPS_OPEN", "").lower() in ("1", "true", "yes")


@router.get("/signup-status")
def signup_status():
    """PUBLIC: whether self-serve signup is open (env SIGNUPS_OPEN). The /signup page reads this."""
    return {"open": _signups_open()}


class SignupIn(LaxModel):
    name: Any = None
    admin_email: Any = None
    password: Any = None
    admin_name: Any = None
    package_key: Any = None
    vertical: Any = None


@router.post("/signup")
def signup(body: SignupIn):
    """PUBLIC self-serve signup — GATED on env SIGNUPS_OPEN (default OFF). Creates a new company + its
    admin login with the chosen password. ⚠️ v1 auto-confirms the email — add real email verification
    + rate-limit/captcha before opening this to the public internet."""
    if not _signups_open():
        raise HTTPException(403, "signups are closed")
    name = (body.name or "").strip()
    admin_email = (body.admin_email or "").strip().lower()
    password = body.password or ""
    if not name or not admin_email:
        raise HTTPException(400, "company name and email are required")
    if "@" not in admin_email or "." not in admin_email.split("@")[-1]:
        raise HTTPException(400, "a valid email is required")
    # New company has no tenant row yet → enforce the owner DEFAULT policy on the chosen password.
    perr = _sec.password_errors(_sec.DEFAULT_PASSWORD_POLICY, password)
    if perr:
        raise HTTPException(400, " ".join(perr))
    client = sb()
    if client.schema("storeops").table("app_users").select("id").eq("email", admin_email).limit(1).execute().data:
        raise HTTPException(409, "an account with this email already exists")
    # A plan is OPTIONAL and never trusted from the client: it is accepted only when it is one the
    # operator actually published, read from the same table the public price list is served from.
    # Anything else is rejected rather than quietly stored, so tenants.package_key can only ever
    # hold a key that was on sale at the moment they signed up.
    package_key = (str(body.package_key).strip() if body.package_key else "") or None
    if package_key:
        from app.modules.billing.pricing import published_package_keys  # lazy: billing imports core
        if package_key not in published_package_keys(client):
            raise HTTPException(400, "that plan is not available")
    # The kind of business is optional and, like the plan, only accepted from the vocabulary.
    vertical = (str(body.vertical).strip() if body.vertical else "") or None
    if vertical:
        from app.modules.core import verticals as _vert
        if not _vert.valid_choice(vertical, _vert.load_vocab(client)[0]):
            raise HTTPException(400, "that business type is not available")
    res = _provision_tenant(client, name, admin_email, body.admin_name, password=password,
                            must_reset=False, package_key=package_key, vertical=vertical)
    return {"org_id": res["org_id"], "name": name, "admin_email": admin_email,
            "package_key": package_key,
            "message": "Company created — sign in with your email and password."}


class UpdateTenantIn(LaxModel):
    name: str = ""
    slug: str = ""
    is_active: bool = True


@router.patch("/tenants/{org_id}")
def update_tenant(org_id: str, body: UpdateTenantIn, authorization: str = Header(default="")):
    """Super-admin: rename a company, change the address it is found by, or close/reopen it.

    RENAMING IS NOT RE-IDENTIFYING (§CORE-107, owner directive 2026-12-22, which renamed the house
    tenant so a DIFFERENT company could later take its old name). The `name` is a label: §CORE-26
    makes it what a human picks the company by, and nothing in the platform keys on it. The `slug`
    is an identity — `commcalc/agency.lookup_sub_tenant` resolves a company by it — so it is left
    exactly as it was unless the caller asks for it by name, and it is never re-derived from a new
    name behind the caller's back. Either one, changed, is refused when another company holds it.
    """
    _require_super_admin(authorization)
    upd = {}
    # model_fields_set preserves the original "was this key provided?" semantics (a PATCH updates only
    # the keys actually sent, not every model field).
    sent = body.model_fields_set
    name = (body.name or "").strip() if "name" in sent else None
    slug = _tenant_identity.slug_from_name(body.slug) if "slug" in sent else None
    if "slug" in sent and not slug:
        raise HTTPException(400, "an address cannot be blank — it is what this company is found by")
    _refuse_taken_identity(sb(), name=name, slug=slug, org_id=org_id)
    if "name" in sent:
        upd["name"] = body.name
    if slug:
        upd["slug"] = slug
    if "is_active" in sent:
        upd["is_active"] = bool(body.is_active)
    if not upd:
        raise HTTPException(400, "nothing to update")
    sb().schema("storeops").table("tenants").update(upd).eq("org_id", org_id).execute()
    return {"ok": True, "slug": upd.get("slug")}


# ── Per-tenant pay period / work-week (migration 085) ────────────────────────────────────────
# DOW convention throughout: 0=Mon .. 6=Sun (matches Python date.weekday()).
_PP_FIELDS = ("work_week_start_dow", "pay_period_type", "payday_dow", "payday_weeks_after",
              "biweekly_anchor", "timezone")
_PP_DEFAULTS = {"work_week_start_dow": 0, "pay_period_type": "weekly", "payday_dow": 4,
                "payday_weeks_after": 1, "biweekly_anchor": None, "timezone": None}


def _pp_settings(t: dict) -> dict:
    """Normalize a tenants row into pay-period settings with safe defaults (Monday week today)."""
    def _int(v, d):
        try:
            return int(v)
        except (TypeError, ValueError):
            return d
    return {
        "work_week_start_dow": _int(t.get("work_week_start_dow"), 0) % 7,
        "pay_period_type": (t.get("pay_period_type") or "weekly"),
        "payday_dow": _int(t.get("payday_dow"), 4) % 7,
        "payday_weeks_after": max(1, _int(t.get("payday_weeks_after"), 1)),
        "biweekly_anchor": t.get("biweekly_anchor"),
        "timezone": t.get("timezone"),
        "setup_complete": bool(t.get("setup_complete")),
    }


def pay_period_for(s: dict, ref):
    """The pay period CONTAINING date `ref` (a datetime.date): {start, end, payday} as ISO strings.
    period = length days starting on the most recent work_week_start_dow on/before ref; payday =
    the first payday_dow on/after the period end, advanced by (payday_weeks_after-1) weeks."""
    from datetime import date as _d
    length = 14 if (s.get("pay_period_type") == "biweekly") else 7
    delta = (ref.weekday() - s["work_week_start_dow"]) % 7
    start = ref - timedelta(days=delta)
    if length == 14 and s.get("biweekly_anchor"):
        try:
            a = _d.fromisoformat(str(s["biweekly_anchor"])[:10])
            off = (start - a).days % 14
            if off:
                start = start - timedelta(days=off)
        except Exception:
            pass
    end = start + timedelta(days=length - 1)
    pd_delta = (s["payday_dow"] - end.weekday()) % 7
    payday = end + timedelta(days=pd_delta) + timedelta(weeks=max(0, s["payday_weeks_after"] - 1))
    return {"start": start.isoformat(), "end": end.isoformat(), "payday": payday.isoformat()}


def _next_periods(s: dict, n: int = 4):
    """The current + next n-1 pay periods, for the settings UI to show a worked example."""
    from datetime import date as _d
    today = _d.fromisoformat(datetime.now(timezone.utc).astimezone().date().isoformat())
    out, cur = [], pay_period_for(s, today)
    out.append(cur)
    length = 14 if (s.get("pay_period_type") == "biweekly") else 7
    for _ in range(max(0, n - 1)):
        nxt_start = _d.fromisoformat(cur["end"]) + timedelta(days=1)
        cur = pay_period_for(s, nxt_start)
        out.append(cur)
    return out


def _tenant_row(client, org_id):
    r = (client.schema("storeops").table("tenants").select("*").eq("org_id", org_id)
         .limit(1).execute().data) or []
    return r[0] if r else None


# ══════════════════════════════════════════════════════════════════════════════════════════════════
# AUTH HARDENING (2026-07-17) — password policy · self-serve reset · admin-set passwords · OTP · 2FA.
# Every password-setting path routes through validate_password(); temp passwords come from the
# owner-default-satisfying generator; OTP lifecycle uses the PURE decisions in auth_security.
# ══════════════════════════════════════════════════════════════════════════════════════════════════

def _load_password_policy(client, org_id, t=_TENANT_UNFETCHED):
    """The tenant's effective password policy (override merged over owner defaults, all bounds clamped).
    Best-effort: any read error / un-run mig 709 → the code defaults (so enforcement is never lost).
    `t` lets the login hot path pass its already-fetched tenants row (None = known absent)."""
    raw = None
    try:
        if t is _TENANT_UNFETCHED:
            t = _tenant_row(client, org_id)
        raw = (t or {}).get("password_policy")
    except Exception:
        raw = None
    return _sec.normalize_policy(raw)


def validate_password(client, org_id, pw):
    """Enforce the tenant policy on ONE candidate password. Raises HTTPException(400) with a helpful,
    combined reason (this is used on password-SET surfaces where a helpful message is correct — the
    caller already proved control of the account). The HARD 128-cap is enforced first inside
    password_errors regardless of tenant config."""
    errs = _sec.password_errors(_load_password_policy(client, org_id), pw or "")
    if errs:
        raise HTTPException(400, " ".join(errs))


def _gen_temp_pw(client=None, org_id=None):
    """A random temp password guaranteed to satisfy the owner DEFAULT policy (>=8, all four classes),
    and the tenant policy too when org_id is given. Replaces the old 'Mp'+token_urlsafe generator that
    could omit a digit/upper/special."""
    policy = _load_password_policy(client, org_id) if (client is not None and org_id) else None
    return _sec.gen_temp_password(policy)


# ── OTP store (best-effort; degrades to 503-style when mig 710 is un-run) ─────────────────────────
class OtpUnavailable(Exception):
    """core.auth_otp is unreachable (mig 710 un-run). Surfaced as a generic 503, never a stack trace."""


def _masked_500(client, org_id, source, exc):
    """Log the real internal error to core.failure_log under a short reference id and return a GENERIC
    HTTPException carrying only that id (directive item 5b — no SQL / provider / migration string
    ever reaches the client). Caller does: `raise _masked_500(...)`.

    ★ §CORE-110 ★ THE SIBLING OF `main.HardeningMiddleware`, and it must answer the same question.
    When the control in FRONT of the data API refused the request, this is not a crash of ours: the
    status, the sentence and the Failure Logs category come from the one home
    `app.core.upstream_refusal`, never from a second copy of the test. Found by access-probe run 362
    (2026-12-27); the global masker was wired in the same change, because one of two maskers fixed is
    the same defect wearing a hat."""
    from app.core import upstream_refusal as _ur
    verdict = _ur.classify(exc)
    ref = secrets.token_hex(4)
    try:
        client.schema("core").table("failure_log").insert({
            "org_id": org_id or ORG_ID,
            "category": (verdict or {}).get("category") or "system_error",
            "severity": (verdict or {}).get("severity") or "error",
            "source": str(source)[:200],
            "message": ((f"Refused upstream [{ref}] at {source}" if verdict
                         else f"Auth error [{ref}] at {source}")[:1000]),
            "detail": {"ref": ref, "error": str(exc)[:1200],
                       "upstream_status": (verdict or {}).get("upstream_status")},
            "remediation": ("The request was REFUSED by the control in front of the data service; the "
                            "platform itself did not fail (index §CORE-110)."
                            if verdict else
                            "Search the failure log for this reference id to see the internal detail."),
        }).execute()
    except Exception:
        pass
    if verdict:
        return HTTPException(verdict["status"], f"{verdict['detail']} Reference: {ref}")
    return HTTPException(500, f"A system error occurred. Reference: {ref}")


OTP_TTL_MIN = 10
OTP_MAX_ATTEMPTS = 5
OTP_RATE_MAX = 5          # max codes issued per email+purpose per window
OTP_RATE_WINDOW_MIN = 15


def _client_ip(request):
    """DEREFERENCES `app.core.client_ip` (the ONE home; security review 2026-10-28). Returns None
    rather than "" when nothing is known, because the callers here write it straight into a nullable
    `ip` column."""
    from app.core import client_ip as _cip
    return _cip.from_request(request) or None


def _issue_otp(client, *, email, purpose, channel, org_id=None, auth_id=None, dest=None, ip=None):
    """Create + persist a hashed OTP for (email, purpose). Returns the plaintext code (to send) or
    raises OtpUnavailable (mig un-run) / HTTPException(429) (rate-limited). PURE decisions delegated to
    auth_security so they're unit-proven."""
    email = (email or "").strip().lower()
    now = datetime.now(timezone.utc)
    try:
        since = (now - timedelta(minutes=OTP_RATE_WINDOW_MIN)).isoformat()
        recent = (client.schema("core").table("auth_otp").select("id")
                  .eq("email", email).eq("purpose", purpose).gte("created_at", since)
                  .execute().data) or []
    except Exception:
        raise OtpUnavailable()
    if _sec.otp_rate_limited(len(recent), OTP_RATE_MAX):
        raise HTTPException(429, "Too many codes requested — please wait a few minutes and try again.")
    code = _sec.gen_otp()
    row = {
        "org_id": org_id, "email": email, "auth_id": auth_id, "purpose": purpose,
        "channel": channel, "code_hash": _sec.hash_otp(code, email), "dest": dest,
        "attempts": 0, "max_attempts": OTP_MAX_ATTEMPTS,
        "expires_at": (now + timedelta(minutes=OTP_TTL_MIN)).isoformat(),
        "request_ip": ip,
    }
    try:
        client.schema("core").table("auth_otp").insert(row).execute()
    except Exception:
        raise OtpUnavailable()
    return code


def _verify_otp(client, *, email, purpose, code):
    """Verify a submitted code against the newest live OTP for (email, purpose). Returns (ok, reason).
    Increments attempts on a mismatch; consumes the row on success. Best-effort; a store error →
    (False,'unavailable')."""
    email = (email or "").strip().lower()
    now_ts = _sec.now_ts()
    try:
        rows = (client.schema("core").table("auth_otp").select("*")
                .eq("email", email).eq("purpose", purpose).is_("consumed_at", "null")
                .order("created_at", desc=True).limit(1).execute().data) or []
    except Exception:
        return (False, "unavailable")
    if not rows:
        return (False, "missing")
    row = rows[0]
    ok, reason = _sec.otp_verify_decision(row, code, email, now_ts, max_attempts=OTP_MAX_ATTEMPTS)
    try:
        if ok:
            client.schema("core").table("auth_otp").update(
                {"consumed_at": datetime.now(timezone.utc).isoformat()}).eq("id", row["id"]).execute()
        elif reason == "mismatch":
            client.schema("core").table("auth_otp").update(
                {"attempts": int(row.get("attempts") or 0) + 1}).eq("id", row["id"]).execute()
    except Exception:
        pass
    return (ok, reason)


# ── Per-setting edit permissions ─────────────────────────────────────────────────────────────
# Every editable settings area is registered here so a tenant admin can grant/deny editing of each
# one PER ROLE (permissions.settings[<key>] = true/false), on top of the role's data scope. Add a
# row here + gate the area's write endpoint with _can_edit_setting(caller, key) to make a new setting
# permission-controlled.
SETTING_AREAS = [
    {"key": "pay_period",        "label": "Pay Period & Work-Week"},
    {"key": "carriers",          "label": "Carrier Selection"},
    {"key": "commission_rates",  "label": "Boost Commission Rates"},
    {"key": "commission_plans",  "label": "Commission Plans & Payout Schedules"},
    {"key": "commission_promote", "label": "Expected → Earned promote (multi-month commission)"},
    {"key": "targets",           "label": "Target Settings"},
    {"key": "closing",           "label": "Daily Closing / Tender Fields"},
    {"key": "kpi",               "label": "KPI Metrics"},
    {"key": "performance_review", "label": "Performance Review / Productivity config"},
    {"key": "notify_policy",     "label": "Notify (report-delivery policy · download-link expiry)"},
    {"key": "classification",    "label": "Sales Classification settings (accessory / box / bill-payment / set-up-fee / contract-type map)"},
    {"key": "agency",            "label": "Agency (Master/Sub-Agent) — transfer confirm & config"},
    {"key": "asset_purchase_orders", "label": "Purchase Orders (vendors · aging threshold)"},
    # Registered 2026-09-25 with Supply Ordering (index §36): placing / confirming an order at a supply vendor
    # spends money, so supply/router._require_buyer gates it on this area — full-scope admin by default,
    # grantable per role here. business_type gates PUT /core/tenant-vertical (index §35).
    {"key": "supply_ordering",   "label": "Supply Ordering (place / confirm orders at supply vendors)"},
    {"key": "business_type",     "label": "Business Type (what kind of business this company is)"},
    {"key": "expenses",          "label": "Store Expenses"},
    {"key": "labels",            "label": "Display Labels"},
    {"key": "menu",              "label": "Menu Layout"},
    {"key": "failures",          "label": "Failure Logs (clock-in sensitivity, logged categories)"},
    {"key": "security",          "label": "Security (password policy · 2FA · admin-set passwords)"},
    {"key": "support_config",    "label": "Tech Support (SLA policy · canned responses · help docs)"},
    {"key": "import_health",     "label": "Import Health (feed schedules · expected cadence · snooze)"},
    # Registered 2026-08-12 with the CRM module (mig 800). Gates crm/router.py `_can_edit_settings`:
    # the pipeline + stages + dispositions + follow-up cadences + routing rules. Listing it here is
    # what makes it grantable per-role in the Roles UI instead of company-wide-or-nothing.
    {"key": "crm",               "label": "CRM (pipeline · stages · dispositions · follow-up cadences · lead routing)"},
    # Registered 2026-08-05 (owner hit "you don't have permission to save" on Reviews Setup).
    # storeops._require_google_reviews_admin has always gated on this key; until it was listed here it
    # could not be granted per-role in the Roles UI, so only a super-admin could save the API key.
    {"key": "google_reviews",    "label": "Google Reviews (API key · rating targets · store place matching · sweep schedule)"},
    # Registered 2026-08-06 with admin "view as employee". NOTE: this area gates the POLICY + the
    # AUDIT LOG (session length, unlock window, on/off). It does NOT grant the ability to impersonate
    # — that is the separate, DEFAULT-DENY `permissions.impersonate` flag, which has no super-admin or
    # scope-'all' bypass and is not seeded onto any role.
    {"key": "impersonation",     "label": "Sign in as an employee — policy & audit log (NOT the permission itself)"},
    # Registered 2026-08-09 with the POS onboarding wizard (mig 733). Gates the SETUP actions —
    # skipping a step, and running an import-from-existing that writes to the pos.* tables. READING
    # the wizard is open to any member on purpose: a rep who lands on POS before it is configured
    # should be told why, not shown a 403.
    {"key": "pos_onboarding",    "label": "POS onboarding (setup wizard steps · import-from-existing)"},
    # Registered 2026-09-01 with the dashboard-builder D1 security retrofit. Gates the menu/dashboard
    # DESIGNER writes in commcalc: POST /nav-labels, POST /nav-layout (both shipped UNGATED — any
    # authenticated tenant user could rewrite their org's menu) and the new PUT /tile-layout
    # (per-module tiled-dashboard designer; own-tenant target — house/foreign targets are super-admin
    # only via tile_layout.tile_write_gate). NOTE: distinct from the pre-existing 'menu' area above,
    # which no backend endpoint ever gated on (display grouping only in the Roles UI).
    {"key": "menu_layout",       "label": "Menu & dashboard layout designer"},
]


def _resolve_caller(client, uid, active_org=None):
    """Resolve the signed-in user to {org_id, role, super_admin, perms} FOR THE ACTIVE TENANT.
    `active_org` is the (untrusted) x-active-org header — it selects which membership row when the
    login belongs to >1 tenant, and is honored only if it names one of the memberships. A
    single-membership login resolves to its one row regardless (today's behaviour). perms is the
    role's permissions JSONB (scope / modules / settings / ...). None if the login has no tenant.

    `super_admin` is a LOGIN-LEVEL key, NOT a per-tenant grant: true when the flag is set on ANY of
    the login's memberships. That is the SAME rule as `_require_super_admin` (this module, ~line 448)
    and `app.core.tenant_middleware._resolve_identity` (which bypasses the org rewrite on
    `any(r.get("super_admin") ...)`). Reading it off the single ACTING row was a DRIFT, fixed
    2026-08-06: a genuine super-admin whose flag sits on a different membership row than the acting
    one — the ordinary case, since the flag is stamped on the house-org row while the operator acts
    as (or defaults to) another tenant — was denied by every `_can_edit_setting` consumer. Live
    symptom: the owner, signed in as super-admin, got the read-only "ask an administrator" banner on
    the Google Reviews settings page. org_id / role / perms KEEP acting-row semantics, untouched: the
    membership list is resolved once and the acting row still decides which tenant this request is
    for. A login with no super_admin flag anywhere is byte-identical to before."""
    rows = _memberships(client, uid)
    u = _pick_membership(rows, (active_org or "").strip() or None)
    if not u:
        return None
    org_id = u.get("org_id") or ORG_ID
    perms = {}
    if u.get("role"):
        rr = (client.schema("storeops").table("roles").select("permissions")
              .eq("org_id", org_id).eq("name", u["role"]).limit(1).execute().data) or []
        if rr:
            perms = rr[0].get("permissions") or {}
    return {"org_id": org_id, "role": u.get("role"),
            "super_admin": any(r.get("super_admin") for r in rows), "perms": perms}


# THE authority answer lives in `core/self_lockout.py` (index §CORE-12) and is DEREFERENCED here, not
# copied: the self-lockout guard below has to ask the very same question this gate asks, or a refusal
# would protect a door other than the one the write opens. Behaviour is byte-identical to the
# definition that lived here (it moved unchanged); every caller in this module keeps the old name.
_can_edit_setting = _self_lockout.can_edit_setting


def _role_perms_map(client, org_id):
    """{role name -> permissions dict} for one tenant — the second half of what the lockout guard
    needs (the first is the caller's own membership rows). Best-effort: an unreadable roles table
    yields {}, which makes the guard's before-answer False and therefore refuses nothing."""
    try:
        rows = (client.schema("storeops").table("roles").select("name,permissions")
                .eq("org_id", org_id).execute().data) or []
    except Exception:
        return {}
    return {r.get("name"): (r.get("permissions") or {}) for r in rows if r.get("name")}


def _refuse_self_lockout(client, authorization, orgs, *, row_changes=None, row_deletes=None,
                         role_change=None, detail="", raising=True):
    """THE guard every role/membership/permission write in this module calls before writing
    (index §CORE-12). Returns the refusal message, or None when the write is fine; raises 400 with
    it when `raising` (the bulk path wants the string for its own per-row error list).

    `orgs` are the tenants whose authority the write could move; `row_changes` is {app_users row id
    -> changed fields} and `role_change` is (role name, new permissions). A write that names none of
    the caller's own rows, or a role the caller does not hold, leaves before == after and is never
    refused — so this can only ever bite the author of the change."""
    uid = _uid_from_token(authorization)
    if not uid:
        return None
    rows = _memberships(client, uid)
    if not rows:
        return None
    for org_id in orgs:
        if not any(r.get("org_id") == org_id for r in rows):
            continue   # the caller holds nothing in this tenant; there is no authority of theirs to lose
        perms = _role_perms_map(client, org_id)
        rows_after = rows
        for rid, changes in (row_changes or {}).items():
            rows_after = _self_lockout.rows_with_change(rows_after, row_id=rid, changes=changes)
        for rid in (row_deletes or []):
            rows_after = _self_lockout.rows_without(rows_after, row_id=rid)
        perms_after = perms
        if role_change:
            perms_after = {**perms, role_change[0]: (role_change[1] or {})}
        reason = _self_lockout.lockout_reason(
            rows_before=rows, rows_after=rows_after, org_id=org_id,
            perms_before=perms, perms_after=perms_after, detail=detail)
        if reason:
            if raising:
                raise HTTPException(400, reason)
            return reason
    return None


@router.get("/setting-areas")
def list_setting_areas(authorization: str = Header(default=""), x_active_org: str = Header(default="")):
    """The registry of permission-controlled settings areas (drives the Roles UI toggles). Also returns
    which areas the CALLER can edit, so pages can gate their own edit affordances if they prefer."""
    uid = _uid_from_token(authorization)
    caller = _resolve_caller(sb(), uid, x_active_org) if uid else None
    return {"areas": SETTING_AREAS,
            "can_edit": {a["key"]: _can_edit_setting(caller, a["key"]) for a in SETTING_AREAS}}


# ── "It isn't set up — here is how to fix it" (owner directive 2026-11-09, index §CORE-39) ───
#
# Owner: *"to fix any such problem going forward shpow it on the screen hpow the user can fix teh
# problem so it is taken care of right away and if it is not under tehoer role permissionsm, have
# them send a link ot thier manager from the chat menu so it can be fixed"*.
#
# The remedy itself is NOT written here: it lives once in `core/setup_fix.py`, which every surface
# reads. What belongs here is the only part that needs the live request — WHO MAY, answered by the
# same `_can_edit_setting` the write endpoint refuses on, and WHO TO ASK, derived from this tenant's
# own roles and people. Nothing in this block decides a remedy, and nothing in `setup_fix` decides a
# permission.
#
# ORG SCOPE: every read is `.eq("org_id", caller_org)` where `caller_org` is the ACTING MEMBERSHIP's
# org, never the request's own `org_id` parameter. A recipient from another tenant is therefore not
# filtered out — it is never fetched.
def _fix_members(client, org_id):
    """This tenant's sign-in-able people as [{employee_id, name, role}] — the only set a chat message
    can reach. Degrades to [] (→ "ask support"), never raises: a gap is a warning, and a warning that
    500s is worse than the gap."""
    try:
        rows = (client.schema("storeops").table("app_users")
                .select("employee_id,role,full_name,is_active")
                .eq("org_id", org_id).limit(500).execute().data) or []
    except Exception:
        return []
    # A LOGIN EMAIL IS NOT A NAME (security review 2026-11-09). `app_users.full_name` is nullable, so
    # falling back to `email` would put an administrator's login address into display copy — "Ask
    # admin@… to fix this" — and into a chat message. The roster's own `name` is the name a person is
    # known by here; a person with neither is shown their employee id, which names no address.
    roster = {}
    try:
        for e in ((client.schema("storeops").table("employees").select("employee_id,name")
                   .eq("org_id", org_id).limit(1000).execute().data) or []):
            key = str((e or {}).get("employee_id") or "").strip()
            if key and (e.get("name") or "").strip():
                roster[key] = e["name"].strip()
    except Exception:
        roster = {}
    out = []
    for r in rows:
        eid = str((r or {}).get("employee_id") or "").strip()
        if not eid or r.get("is_active") is False:
            continue
        out.append({"employee_id": eid, "role": r.get("role"),
                    "name": ((r.get("full_name") or "").strip() or roster.get(eid) or eid)})
    return out


def _fix_manager_ids(client, org_id, employee_id):
    """The managers above this person's own store in the company structure, NEAREST FIRST.

    Returns [] whenever the structure does not place them — which is most stores in this estate today
    (project memory `org-tree-dm-coverage-gap`). That is why "my manager" is an ORDERING of the people
    who can close the gap and never the whole answer: a tenant with no org chart still gets somebody
    who can actually fix it, rather than nobody."""
    if not employee_id:
        return []
    try:
        emp = (client.schema("storeops").table("employees").select("home_store")
               .eq("org_id", org_id).eq("employee_id", employee_id).limit(1).execute().data) or []
        store_code = (emp[0].get("home_store") if emp else None)
        if not store_code:
            return []
        st = (client.schema("storeops").table("stores").select("org_unit_id")
              .eq("org_id", org_id).eq("store_code", store_code).limit(1).execute().data) or []
        unit = (st[0].get("org_unit_id") if st else None)
        if not unit:
            return []
        units = {u["id"]: u for u in ((client.schema("storeops").table("org_units")
                                       .select("id,parent_id").eq("org_id", org_id)
                                       .execute().data) or []) if u.get("id")}
        mgr_by = {}
        for m in ((client.schema("storeops").table("org_managers").select("unit_id,employee_id")
                   .eq("org_id", org_id).execute().data) or []):
            mgr_by.setdefault(m.get("unit_id"), []).append(m.get("employee_id"))
        out, seen, cur = [], set(), unit
        while cur and cur not in seen:
            seen.add(cur)
            for eid in mgr_by.get(cur, []):
                if eid and eid != employee_id and eid not in out:
                    out.append(eid)
            cur = (units.get(cur) or {}).get("parent_id")
        return out
    except Exception:
        return []


def _fix_guide_payload(client, caller, key, origin, asker_row=None):
    """One gap's guide for this caller. `caller` may be None (no token) — then nobody may fix
    anything and the steps are served alone.

    `asker_row` is the caller's OWN acting membership row, so the asker is identified by their login
    and not by their role's name: several people share a role, and "who asked" must be a person."""
    entry = _setup_fix.fix(key)
    if entry is None:
        return None
    area = _setup_fix.gate_area(entry)
    can_fix = bool(area) and bool(_can_edit_setting(caller, area))
    fixers, asker_name = [], None
    if caller and area and not can_fix:
        org = caller.get("org_id") or ORG_ID
        row = asker_row or {}
        asker_eid = str(row.get("employee_id") or "").strip() or None
        # Never the login email — see `_fix_members`. The asker's own name is resolved the same way
        # every recipient's is, so one person is not named two ways in one message.
        asker_name = (row.get("full_name") or "").strip() or None
        try:
            roles = _setup_fix.fixer_roles(_role_perms_map(client, org), area)
        except Exception:
            roles = []
        if roles:
            members = _fix_members(client, org)
            if not asker_name and asker_eid:
                asker_name = next((m["name"] for m in members if m["employee_id"] == asker_eid), None)
            fixers = _setup_fix.ask_recipients(
                roles, members,
                manager_ids=_fix_manager_ids(client, org, asker_eid), asker_id=asker_eid)
    return _setup_fix.guide(key, can_fix=can_fix, fixers=fixers,
                            asker_name=asker_name, origin=origin)


@router.get("/fix-guide")
def fix_guide(key: str = "", origin: str = "", org_id: str = ORG_ID,
              authorization: str = Header(default=""), x_active_org: str = Header(default="")):
    """How to close a setup gap, for THIS caller: the steps, the page when their role permits it, and
    the people to ask (with the message to send them) when it does not.

    With no `key`, the index: every declared gap and whether this caller may close it, so a page that
    shows several warnings asks once."""
    client = sb()
    uid = _uid_from_token(authorization)
    caller, asker_row = None, None
    try:
        if uid:
            caller = _resolve_caller(client, uid, x_active_org)
            asker_row = _pick_membership(_memberships(client, uid), (x_active_org or "").strip() or None)
    except Exception:
        caller, asker_row = caller, None
    k = (key or "").strip()
    if not k:
        return {"keys": list(_setup_fix.FIX_KEYS),
                "can_fix": {fk: bool(_setup_fix.gate_area(_setup_fix.fix(fk)))
                            and bool(_can_edit_setting(caller, _setup_fix.gate_area(_setup_fix.fix(fk))))
                            for fk in _setup_fix.FIX_KEYS}}
    out = _fix_guide_payload(client, caller, k, origin, asker_row)
    if out is None:
        raise HTTPException(404, "There is no setup guide for that yet.")
    return out


# ── "You just added this — here is what it still needs" (owner 2026-12-17, index §CORE-99) ────────
#
# Owner: *"all new addtions should have a work flow assigned to ... where ever we have any new item to
# be introduced the next logical step should be wired into it and a flow chart shown to tell the user
# what steps are required to complete the set up of that feature or kpi or import or employee or
# store etc"*.
#
# THE REGISTRY IS `core/item_setup_flow` and holds every word a person reads. This endpoint holds NO
# step, no sentence and no table name of its own: it reads exactly the relations that registry names
# for the kind asked about, org-scoped, and hands the facts back to it. So a kind added to the
# registry needs no edit here, and an edit here can never invent a step.
#
# WHAT THE REQUEST MAY CHOOSE is a kind key and an item id — never a table, a column or an org. The
# tenant comes from the CALLER'S OWN membership, so an item id belonging to another tenant is simply
# not found (the IDOR posture: a 404 that is the truth, not a refusal that confirms the row exists).
@router.get("/item-setup")
def item_setup(kind: str = "", item_id: str = "", org_id: str = "",
               authorization: str = Header(default=""), x_active_org: str = Header(default="")):
    """What a newly created item of `kind` still needs, as a chart of steps with each one's status.

    With no `kind`, the registry itself: every kind and the screens that add it. That carries no
    tenant data at all, but still needs a signed-in caller — an anonymous reader learning the shape
    of the product's setup is not a leak worth having for nothing.
    """
    uid = _uid_from_token(_auth_header.auth_str(authorization))
    if not uid:
        raise HTTPException(401, "Sign in to see what this still needs.")
    client = sb()
    caller = _resolve_caller(client, uid, x_active_org)
    if not caller:
        raise HTTPException(403, "This login does not belong to a company yet.")
    # The acting tenant, from the membership this request resolved to. A super admin may ask about
    # another tenant explicitly; nobody else's `org_id` is honoured, whatever the query string says.
    org = caller.get("org_id") or ORG_ID
    want_org = (org_id or "").strip()
    if want_org and want_org != org:
        if not caller.get("super_admin"):
            raise HTTPException(403, "You can only see setup for your own company.")
        org = want_org

    want = (kind or "").strip()
    if not want:
        return {"kinds": [{"kind": k, "title": _item_setup.kind(k)["title"],
                           "subject": _item_setup.kind(k)["subject"],
                           "workflow": _item_setup.kind(k).get("workflow") or "",
                           "added_at": list(_item_setup.kind(k).get("added_at") or ())}
                          for k in _item_setup.kinds()]}
    k = _item_setup.kind(want)
    if not k:
        raise HTTPException(404, "There is no setup flow registered for that yet.")
    iid = (item_id or "").strip()
    if not iid:
        raise HTTPException(400, "item_id is required — this answers for one item, not for a kind.")

    # 1 · the item's own row, reading ONLY the columns its declared steps need.
    item, label = None, iid
    spec = _item_setup.own_row_spec(want)
    if spec:
        try:
            rows = (client.schema(spec["schema"]).table(spec["table"])
                    .select(",".join(spec["fields"])).eq("org_id", org)
                    .eq(spec["id_field"], iid).limit(1).execute().data) or []
        except Exception as e:
            raise HTTPException(503, f"could not read this {k['title'].lower()} — {str(e)[:120]}")
        if not rows:
            raise HTTPException(404, f"No {k['title'].lower()} of yours has that id.")
        item = rows[0]
        label = str(item.get(spec["label_field"]) or iid).strip() or iid

    # 2 · one count per related step. A count that could not be taken stays None, and the registry
    #     renders None as an OPEN step — never as a finished one (see its header).
    counts = {}
    # Over the registry's MODULE-LEVEL constant, not over anything a tenant holds: the number of
    # reads is bounded by the steps declared in code, at most a handful, for a company with one store
    # and for a company with a thousand alike.
    for c in _item_setup.COUNT_SPECS:
        if c["kind"] != want:
            continue
        val = _item_setup.link_value_for(want, c, item=item, item_id=iid)
        if not val:
            counts[c["step"]] = None
            continue
        try:
            counts[c["step"]] = int((client.schema(c["schema"]).table(c["table"])
                                     .select("id", count="exact").eq("org_id", org)
                                     .eq(c["link"], val).limit(1).execute().count) or 0)
        except Exception:
            counts[c["step"]] = None

    out = _item_setup.plan(want, item_id=iid, item_label=label, item=item, counts=counts)
    if out is None:
        raise HTTPException(404, "There is no setup flow registered for that yet.")
    return out


# ── Failure Logs ─────────────────────────────────────────────────────────────────────────────
# A system log of failures the app hits (e.g. a valid rep rejected by kiosk face-match) WITH a
# how-to-fix note, so admins can diagnose recurring issues. Admin-only by default; grant the /failures
# page to any role to share it (RBAC). Writes are best-effort and never raise to the caller.
FAILURE_TYPES = {
    "face_mismatch": {
        "label": "Clock-in face didn't match",
        "severity": "warning",
        "remediation": ("The rep's enrolled face may be out of date (new glasses/beard, poor lighting, or a "
                        "low-quality enrollment). Fixes: (1) have the rep tap 'Re-register my face' on the "
                        "kiosk in good, even light; (2) if it's happening to many reps, raise 'Clock-in Face "
                        "Sensitivity' on the Failure Logs page toward 0.65 (looser); (3) a manager can approve "
                        "the punch right away via the kiosk manager override."),
    },
    "clock_in_location": {
        "label": "Clock-in blocked by location/schedule",
        "severity": "info",
        "remediation": ("The rep isn't at their home / scheduled / floater store. Add the shift, mark them a "
                        "floater for that store, or a manager can approve the punch via override."),
    },
    "upload_rejected": {
        "label": "Data upload rejected",
        "severity": "error",
        "remediation": ("A file failed ingest (wrong layout / missing columns / price-guard). Confirm the file "
                        "has the required columns and re-upload; for the daily sales feed the report must carry "
                        "Ext Price + GP."),
    },
    "sweep_error": {
        "label": "Email/portal import error",
        "severity": "error",
        "remediation": ("An automated import run failed. Check /commcalc/email-imports last_status + Test "
                        "connection; verify the mailbox credentials and the filename patterns."),
    },
    # Raised by core.run_for_tenant (the shared background-job guard):
    "tenant_guard": {
        "label": "Background job refused — bad/inactive tenant",
        "severity": "error",
        "remediation": ("A background job fired for an org_id that has no tenant row, or a deactivated one. "
                        "Confirm the connector / subscription / plan is filed under a REAL, active tenant at "
                        "/admin/tenants (this is the tenant-misfiling guard) — or remove the stale row."),
    },
    "money_write_refused": {
        "label": "Org-wide money write blocked (anomaly guard)",
        "severity": "error",
        "remediation": ("A background job tried to replace a whole tenant's money rows with an anomalous total "
                        "(all-$0, or a near-total wipe of an existing balance) — the 2026-07-13 $0-incident "
                        "shape. The tenant's data was LEFT AS-IS. A $0 result is almost always missing input "
                        "(no plan assignment / empty source file), not a real zero — fix the input then re-run. "
                        "If the write is legitimately zero, ask support to adjust the company's money-guard setting."),
    },
    "other": {"label": "Other", "severity": "warning",
              "remediation": "Review the detail and resolve manually."},
}

# ── Plain-English failure registry (config-as-data, mig 716) ──────────────────────────────────
# Owner directive 2026-07-23: error codes mean nothing to an admin. Every failure KIND emitted in the
# codebase gets a layman "what this means" + "how to fix it" + "escalate when" + a code-area hint. This
# in-code dict is the FALLBACK; the EDITABLE source of truth is core.failure_kind_doc (seeded IDENTICALLY
# by mig 716 — keep the text in sync — and edited from the support docs editor). An unknown/unseeded kind
# degrades to a graceful "Unrecognized error — escalate to tech support" (owner item 3). Every kind here
# corresponds to a real failure_log.category emitted somewhere: face_mismatch/clock_in_location (storeops
# kiosk), upload_rejected (commcalc parsers), sweep_error/tenant_guard/money_write_refused (run_for_tenant),
# system_error (main.py hardening + core _masked_500), asset_upload_degraded_mode (asset upload), other.
FAILURE_KIND_META = {
    "face_mismatch": {
        "label": "Clock-in face did not match", "module": "storeops", "severity": "warning",
        "layman_meaning": ("A rep tried to clock in at the kiosk, but the live camera face did not match "
                           "the face saved on their profile closely enough, so the punch was refused."),
        "layman_fix": ("Ask the rep to tap \"Re-register my face\" at the kiosk in good, even light. If it "
                       "keeps happening to many reps, raise the Clock-in Face Sensitivity on the Failure "
                       "Logs page toward 0.65 (looser). A manager can approve the punch right away with a "
                       "kiosk override."),
        "escalate_when": "The same rep keeps getting rejected right after a fresh re-registration in good lighting.",
        "code_hint": "frontend portal kiosk clock-in + storeops face enrollment; threshold = storeops.tenants.face_match_threshold",
    },
    "clock_in_location": {
        "label": "Clock-in blocked by location or schedule", "module": "storeops", "severity": "info",
        "layman_meaning": ("A rep tried to clock in at a store that is not their home store, is not on their "
                           "schedule, and where they are not marked a floater, so the system blocked it."),
        "layman_fix": ("Add the shift for that store, mark the rep a floater for it, or have a manager "
                       "approve the punch with an override."),
        "escalate_when": "The rep is correctly scheduled or a floater for that store but is still blocked.",
        "code_hint": "storeops time-clock home/scheduled/floater gate + manager override",
    },
    "upload_rejected": {
        "label": "Data upload rejected", "module": "commissions", "severity": "error",
        "layman_meaning": ("A file that was uploaded could not be read because it had the wrong layout or "
                           "was missing required columns, so nothing was imported."),
        "layman_fix": ("Confirm the file has all required columns and re-upload. For the daily sales feed "
                       "the report must include Ext Price and GP; for commissions use the full 78-column "
                       "Sales Transaction Details export."),
        "escalate_when": "The file clearly has the required columns but is still rejected.",
        "code_hint": "commcalc upload parsers (sales / commissions); daily feed must carry Ext Price + GP",
    },
    "sweep_error": {
        "label": "Automated import or job failed", "module": "admin", "severity": "error",
        "layman_meaning": ("A scheduled background job (an email or portal import, or a nightly sweep) hit "
                           "an error and could not finish. Existing data was left as-is."),
        "layman_fix": ("Check the connection at Data Imports (last status + Test connection) and confirm the "
                       "mailbox or portal credentials and the file-name patterns. The sweep retries on its "
                       "next run once the cause is fixed."),
        "escalate_when": "Credentials and settings are confirmed correct but the job keeps failing.",
        "code_hint": "core.run_for_tenant guarded jobs; commcalc email-imports connectors",
    },
    "tenant_guard": {
        "label": "Background job refused — bad or inactive company", "module": "admin", "severity": "error",
        "layman_meaning": ("A background job fired for a company (tenant) that has no record, or one that is "
                           "switched off, so it was refused to avoid writing data to the wrong place."),
        "layman_fix": ("Make sure the connector, subscription, or plan is filed under a real, active company "
                       "at Companies (Tenants). Reactivate the company if it was switched off by mistake, or "
                       "remove the stale setup."),
        "escalate_when": "The company exists and is active but its jobs are still refused.",
        "code_hint": "core.run_for_tenant tenant-misfiling guard; storeops.tenants.is_active",
    },
    "money_write_refused": {
        "label": "Money update blocked (safety guard)", "module": "admin", "severity": "error",
        "layman_meaning": ("A background job tried to replace a whole company worth of money figures with "
                           "numbers that looked wrong (all zero, or wiping out an existing balance), so the "
                           "safety guard blocked it and left the data unchanged."),
        "layman_fix": ("A zero result is almost always missing input (no plan assigned, or an empty source "
                       "file), not a real zero — fix the input, then re-run. If the zero is genuinely "
                       "correct, adjust the money guard for that company."),
        "escalate_when": "The input is confirmed correct and the write is legitimately zero but keeps getting blocked.",
        "code_hint": "core.run_for_tenant money guard; storeops.tenants.money_guard_config",
    },
    "system_error": {
        "label": "Unexpected system error", "module": "admin", "severity": "error",
        "layman_meaning": ("Something in the app crashed unexpectedly. The user saw a generic message with a "
                           "reference code; the full technical detail is saved here under that code."),
        "layman_fix": ("Note the reference code shown to the user and open the matching entry here to read "
                       "the detail. This usually needs a developer or tech support to fix the underlying "
                       "cause."),
        "escalate_when": "Always escalate a repeating system error to tech support, with the reference code.",
        "code_hint": "app.main HardeningMiddleware + core _masked_500; search failure_log detail by ref",
    },
    "asset_upload_degraded_mode": {
        "label": "Asset upload used the older (non-atomic) path", "module": "asset", "severity": "warning",
        "layman_meaning": ("An asset ledger upload worked, but used an older import method because a database "
                           "upgrade has not been applied. If an upload were interrupted midway it could leave "
                           "a partial ledger."),
        "layman_fix": ("The safer atomic upload is not switched on for this company yet — contact support to "
                       "enable it. Until then, uploads still work but are not interruption-safe."),
        "escalate_when": "The atomic upload has been switched on but this warning still appears on every upload.",
        "code_hint": "asset/router _stage_and_swap_ledger (the staging-swap RPC)",
    },
    "other": {
        "label": "Other", "module": "admin", "severity": "warning",
        "layman_meaning": "A failure that does not fit a known category. The details describe what happened.",
        "layman_fix": "Review the detail on the entry and resolve it manually. If it is unclear, escalate to tech support.",
        "escalate_when": "The cause is unclear from the detail.",
        "code_hint": "generic fallback category",
    },
}

_KIND_DOC_FIELDS = ("label", "module", "severity", "layman_meaning", "layman_fix", "escalate_when", "code_hint")


def _kind_fallback(kind):
    """The plain-English meta for `kind` from the in-code registry, or a graceful UNRECOGNISED fallback
    (owner item 3: unknown code → "escalate to tech support"). Pure."""
    m = FAILURE_KIND_META.get(kind)
    if m:
        return {"kind": kind, "known": True, "source": "code", **m}
    return {
        "kind": kind, "known": False, "source": "fallback",
        "label": (str(kind or "unknown").replace("_", " ").strip().title() or "Unrecognized error"),
        "module": "admin", "severity": "warning",
        "layman_meaning": ("This error code is not in the plain-English registry yet, so there is no guided "
                           "explanation for it."),
        "layman_fix": ("Escalate to tech support — they can add a plain-English entry for this code and advise "
                       "a fix."),
        "escalate_when": "Right away — this is an unrecognized error.",
        "code_hint": "",
    }


def _merge_kind_docs(db_rows):
    """Merge the EDITABLE DB registry (core.failure_kind_doc, HOUSE rows) OVER the in-code fallback. Returns
    {kind: meta} for every kind known to EITHER source (a DB row wins field-by-field where non-null). Pure —
    unit-proven in the harness."""
    out = {}
    for k, m in FAILURE_KIND_META.items():
        out[k] = {"kind": k, "known": True, "source": "code", **m}
    for r in (db_rows or []):
        k = (r.get("kind") or "").strip()
        if not k:
            continue
        base = out.get(k) or {"kind": k, "known": True}
        overlay = {f: r[f] for f in _KIND_DOC_FIELDS if r.get(f) is not None}
        out[k] = {**base, **overlay, "kind": k, "source": "db", "known": True}
    return out


def _build_failure_groups(rows, kind_meta):
    """PURE. Group failure rows by KIND (the natural 'similar-nature' key; the module is a property of the
    kind). Each group carries count / unreviewed_count / reviewed_count / latest_at / max severity / sample
    ids / affected_orgs + the plain-English doc + an `all_reviewed` flag (drives collapsed-by-default
    rendering: a fully-reviewed group is collapsed). Sorted most-unreviewed first, then most recent."""
    sev_rank = {"error": 3, "warning": 2, "info": 1}
    groups = {}
    for r in (rows or []):
        kind = r.get("category") or "other"
        g = groups.get(kind)
        if g is None:
            meta = (kind_meta or {}).get(kind) or _kind_fallback(kind)
            g = groups[kind] = {
                "kind": kind, "label": meta.get("label") or kind,
                "module": meta.get("module") or "admin", "known": bool(meta.get("known", True)),
                "doc": {"layman_meaning": meta.get("layman_meaning"), "layman_fix": meta.get("layman_fix"),
                        "escalate_when": meta.get("escalate_when"), "code_hint": meta.get("code_hint")},
                "count": 0, "unreviewed_count": 0, "reviewed_count": 0,
                "latest_at": None, "severity": "info", "sample_ids": [], "_orgs": {},
            }
        g["count"] += 1
        if r.get("reviewed"):
            g["reviewed_count"] += 1
        else:
            g["unreviewed_count"] += 1
        ca = r.get("created_at")
        if ca and (g["latest_at"] is None or str(ca) > str(g["latest_at"])):
            g["latest_at"] = ca
        if sev_rank.get(r.get("severity"), 0) > sev_rank.get(g["severity"], 0):
            g["severity"] = r.get("severity") or g["severity"]
        if r.get("id"):
            g["sample_ids"].append(r["id"])
        oid = r.get("org_id")
        if oid:
            g["_orgs"][oid] = g["_orgs"].get(oid, 0) + 1
    out = []
    for g in groups.values():
        g["all_reviewed"] = g["count"] > 0 and g["unreviewed_count"] == 0
        g["sample_ids"] = g["sample_ids"][:500]
        g["affected_orgs"] = [{"org_id": o, "count": c} for o, c in g.pop("_orgs").items()]
        out.append(g)
    out.sort(key=lambda x: (x["unreviewed_count"], str(x["latest_at"] or "")), reverse=True)
    return out


# ── Fix-request pipeline (mig 716) — pure decisions ───────────────────────────────────────────
FIX_STATUSES = ("new", "pending_approval", "approved", "in_progress", "resolved", "rejected")
FIX_APPROVAL_TARGETS = ("approved", "rejected")   # the approval gate — super_admin ONLY


def fix_status_change(current, target, is_super_admin):
    """PURE decision for a support_fix_request status transition. Returns (ok, reason). Only a super_admin
    may set 'approved' or 'rejected' (the approval gate); any support agent may move a request through the
    working states (new/pending_approval/in_progress/resolved). Unknown target → rejected. Unit-proven."""
    t = str(target or "").strip().lower()
    if t not in FIX_STATUSES:
        return (False, "invalid status")
    if t in FIX_APPROVAL_TARGETS and not is_super_admin:
        return (False, "only a super-admin can approve or reject a fix request")
    return (True, "")


# Statuses a NON-super-admin caller may set at CREATION time. Approval states are gated to super_admins
# here too (mirroring fix_status_change) so a house support agent can't POST status='approved' straight
# into the automation queue and bypass the transition-side approval gate.
FIX_SAFE_INITIAL_STATUSES = ("new", "pending_approval")


def _new_fix_request_row(body, *, org_id, created_by, sample_ids, affected_orgs, failure_count,
                         status="pending_approval", is_super_admin=False):
    """Build a support_fix_request insert row (shared by the tenant /core and house /support create paths).

    APPROVAL GATE AT CREATION: only a super_admin may create a request already in an approval state
    ('approved'/'rejected'). For every other caller the initial status is clamped to a safe pre-approval
    state (FIX_SAFE_INITIAL_STATUSES) — default-DENY — so the transition-side super_admin gate can't be
    bypassed by POSTing status='approved' at creation. A super_admin who does create an approval-state row
    is stamped approved_by/approved_at for audit parity with the /status transition path."""
    now = datetime.now(timezone.utc).isoformat()
    req = str(status or "").strip().lower()
    if req not in FIX_STATUSES:
        req = "pending_approval"
    if not is_super_admin and req not in FIX_SAFE_INITIAL_STATUSES:
        req = "pending_approval"                    # non-super may never enter an approval (or other non-safe) state
    row = {
        "org_id": org_id, "kind": (body.get("kind") or None), "module": (body.get("module") or None),
        "title": (str(body.get("title") or body.get("kind") or "Fix request"))[:300],
        "summary": (body.get("summary") or None), "proposed_action": (body.get("proposed_action") or None),
        "code_hint": (body.get("code_hint") or None),
        "sample_failure_ids": list(sample_ids or []), "affected_orgs": list(affected_orgs or []),
        "failure_count": int(failure_count or 0),
        "status": req,
        "created_by": created_by, "created_at": now, "updated_at": now,
    }
    if req in FIX_APPROVAL_TARGETS:                  # only reachable for a super_admin — stamp the audit trail
        row["approved_by"] = created_by
        row["approved_at"] = now
    return row


def _fetch_failures(client, *, org_id=None, reviewed="", category=None, ids=None,
                    date_from=None, date_to=None, limit=1000):
    """Fetch core.failure_log rows with GRACEFUL degradation if the mig-716 `reviewed` column is absent
    (retries without the reviewed filter and filters in Python). org_id=None → CROSS-TENANT (the caller MUST
    be house-gated — used only by the support console). Shared by /core and /support."""
    def build(with_reviewed):
        q = client.schema("core").table("failure_log").select("*")
        if org_id:
            q = q.eq("org_id", org_id)
        if category:
            q = q.eq("category", category)
        if ids:
            q = q.in_("id", list(ids))
        if date_from:
            q = q.gte("created_at", date_from)
        if date_to:
            q = q.lte("created_at", date_to)
        if with_reviewed and reviewed in ("true", "false"):
            q = q.eq("reviewed", reviewed == "true")
        return q.order("created_at", desc=True).limit(min(max(int(limit or 1), 1), 3000))
    try:
        return build(True).execute().data or []
    except Exception:
        rows = build(False).execute().data or []   # mig 716 un-run → no `reviewed` column; filter in Python
        if reviewed in ("true", "false"):
            want = (reviewed == "true")
            rows = [r for r in rows if bool(r.get("reviewed", False)) == want]
        return rows


def _house_kind_docs(client):
    """The HOUSE (global) failure_kind_doc rows, best-effort (mig un-run → [])."""
    try:
        return (client.schema("core").table("failure_kind_doc").select("*")
                .eq("org_id", ORG_ID).execute().data) or []
    except Exception:
        return []


def _can_view_failures(caller):
    """Admin-only by default. A role can be GRANTED the module via the /failures page override (RBAC)."""
    if not caller:
        return False
    if caller.get("super_admin"):
        return True
    perms = caller.get("perms") or {}
    pg = (perms.get("pages") or {}).get("/failures")
    if pg is not None:
        return bool(pg)
    return perms.get("scope") == "all" or (caller.get("role") or "").lower() == "admin"


@router.get("/failure-types")
def failure_types(authorization: str = Header(default="")):
    """The registry of known failure categories + default remediation (drives filters / UI)."""
    return {"types": [{"key": k, "label": v["label"], "severity": v["severity"],
                       "remediation": v["remediation"]} for k, v in FAILURE_TYPES.items()]}


class RecordFailureIn(LaxModel):
    org_id: Any = None
    category: Any = None
    severity: Any = None
    source: Any = None
    employee_id: Any = None
    employee_name: Any = None
    store_code: Any = None
    message: Any = None
    detail: Any = None
    remediation: Any = None


@router.post("/failures")
def record_failure(body: RecordFailureIn, authorization: str = Header(default=""), x_active_org: str = Header(default="")):
    """Record a failure (best-effort — never raises). Any authed surface may call it; org comes from the
    caller (falls back to body/house org for system callers). Remediation is auto-filled by category, and a
    category the tenant has DISABLED is silently skipped (configurable)."""
    uid = _uid_from_token(authorization)
    client = sb()
    caller = _resolve_caller(client, uid, x_active_org) if uid else None
    org_id = (caller["org_id"] if caller else None) or body.org_id or ORG_ID
    category = (body.category or "other").strip().lower()
    try:
        t = _tenant_row(client, org_id) or {}
        disabled = [str(d).strip().lower() for d in (t.get("failure_log_disabled_categories") or [])]
    except Exception:
        disabled = []
    if category in disabled:
        return {"ok": True, "logged": False, "reason": "category disabled"}
    meta = FAILURE_TYPES.get(category, FAILURE_TYPES["other"])
    row = {
        "org_id": org_id, "category": category,
        "severity": (body.severity or meta["severity"]),
        "source": (body.source or "")[:200] or None,
        "employee_id": body.employee_id,
        "employee_name": (body.employee_name or "")[:200] or None,
        "store_code": (body.store_code or "")[:80] or None,
        "message": (body.message or meta["label"])[:1000],
        "detail": body.detail,
        "remediation": body.remediation or meta["remediation"],
    }
    try:
        r = client.schema("core").table("failure_log").insert(row).execute()
        return {"ok": True, "logged": True, "id": (r.data[0]["id"] if r.data else None)}
    except Exception as e:
        return {"ok": False, "logged": False, "error": str(e)}


@router.get("/failures")
def list_failures(authorization: str = Header(default=""), x_active_org: str = Header(default=""),
                        status: str = "", category: str = "", reviewed: str = "", limit: int = 300):
    """Flat list (drives the export + detail table). `reviewed` = '' (all) | 'false' (unreviewed — the
    default triage view) | 'true'. Degrades gracefully if mig 716's `reviewed` column is un-run."""
    uid = _uid_from_token(authorization)
    if not uid:
        raise HTTPException(401, "not authenticated")
    client = sb()
    caller = _resolve_caller(client, uid, x_active_org)
    if not _can_view_failures(caller):
        raise HTTPException(403, "Failure Logs are admin-only. Grant the /failures page to a role to share it.")
    try:
        rows = _fetch_failures(client, org_id=caller["org_id"], reviewed=reviewed,
                               category=(category or None), limit=min(max(limit, 1), 1000))
    except Exception as e:
        raise HTTPException(500, f"failure_log unavailable (run migration 112?): {e}")
    if status:
        rows = [r for r in rows if r.get("status") == status]
    open_n = sum(1 for r in rows if r.get("status") == "open")
    unreviewed_n = sum(1 for r in rows if not r.get("reviewed"))
    return {"failures": rows, "open_count": open_n, "unreviewed_count": unreviewed_n,
            "can_configure": _can_edit_setting(caller, "failures")}


class UpdateFailureIn(LaxModel):
    status: Any = None
    resolved_note: Any = None


@router.patch("/failures/{fid}")
def update_failure(fid: str, body: UpdateFailureIn, authorization: str = Header(default=""), x_active_org: str = Header(default="")):
    uid = _uid_from_token(authorization)
    if not uid:
        raise HTTPException(401, "not authenticated")
    client = sb()
    caller = _resolve_caller(client, uid, x_active_org)
    if not _can_view_failures(caller):
        raise HTTPException(403, "admin only")
    patch = {}
    if "status" in body.model_fields_set:
        patch["status"] = (body.status or "open").strip().lower()
        patch["resolved_at"] = datetime.now(timezone.utc).isoformat() if patch["status"] != "open" else None
        patch["resolved_by"] = (caller.get("role") or "admin")
    if "resolved_note" in body.model_fields_set:
        patch["resolved_note"] = body.resolved_note
    if not patch:
        raise HTTPException(400, "nothing to update")
    client.schema("core").table("failure_log").update(patch).eq("org_id", caller["org_id"]).eq("id", fid).execute()
    return {"ok": True, "id": fid}


@router.get("/failures/config")
def get_failures_config(authorization: str = Header(default=""), x_active_org: str = Header(default="")):
    uid = _uid_from_token(authorization)
    if not uid:
        raise HTTPException(401, "not authenticated")
    client = sb()
    caller = _resolve_caller(client, uid, x_active_org)
    if not _can_view_failures(caller):
        raise HTTPException(403, "admin only")
    t = _tenant_row(client, caller["org_id"]) or {}
    thr = t.get("face_match_threshold")
    return {
        "face_match_threshold": float(thr) if thr is not None else 0.60,
        "disabled_categories": t.get("failure_log_disabled_categories") or [],
        "types": [{"key": k, "label": v["label"]} for k, v in FAILURE_TYPES.items()],
        "can_configure": _can_edit_setting(caller, "failures"),
    }


class PutFailuresConfigIn(LaxModel):
    face_match_threshold: Any = None
    disabled_categories: Any = None


@router.put("/failures/config")
def put_failures_config(body: PutFailuresConfigIn, authorization: str = Header(default=""), x_active_org: str = Header(default="")):
    uid = _uid_from_token(authorization)
    if not uid:
        raise HTTPException(401, "not authenticated")
    client = sb()
    caller = _resolve_caller(client, uid, x_active_org)
    if not _can_edit_setting(caller, "failures"):
        raise HTTPException(403, "you don't have permission to configure Failure Logs")
    patch = {}
    if "face_match_threshold" in body.model_fields_set:
        try:
            v = float(body.face_match_threshold)
        except (TypeError, ValueError):
            raise HTTPException(400, "face_match_threshold must be a number")
        patch["face_match_threshold"] = max(0.45, min(0.72, v))  # clamp to a safe band
    if "disabled_categories" in body.model_fields_set:
        dc = body.disabled_categories or []
        patch["failure_log_disabled_categories"] = [str(x).strip().lower() for x in dc if str(x).strip()]
    if not patch:
        raise HTTPException(400, "nothing to update")
    client.schema("storeops").table("tenants").update(patch).eq("org_id", caller["org_id"]).execute()
    return {"ok": True, **patch}


# ── Failure TRIAGE (mig 716): plain-English registry · grouped view · bulk-review · fix requests ──
@router.get("/failure-kind-docs")
def failure_kind_docs(authorization: str = Header(default=""), x_active_org: str = Header(default="")):
    """The MERGED plain-English how-to-fix registry (editable DB rows over the in-code fallback). Readable
    by any signed-in user (the /failures + support pages render "what this means" + "how to fix it" from
    it). `can_edit` is true only for house support staff (they edit the GLOBAL registry)."""
    client = sb()
    rows = [r for r in _house_kind_docs(client) if r.get("is_active", True)]
    merged = _merge_kind_docs(rows)
    return {"kinds": list(merged.values()), "can_edit": _support_gate(authorization, x_active_org)}


class UpsertFailureKindDocIn(LaxModel):
    kind: Any = None
    updated_by: Any = None
    label: Any = None
    module: Any = None
    severity: Any = None
    layman_meaning: Any = None
    layman_fix: Any = None
    escalate_when: Any = None
    code_hint: Any = None
    is_active: Any = None


@router.post("/failure-kind-docs")
def upsert_failure_kind_doc(body: UpsertFailureKindDocIn, authorization: str = Header(default=""),
                                  x_active_org: str = Header(default="")):
    """Create/update one plain-English kind doc in the HOUSE global registry. Support-gated (the SAME gate
    as the support docs editor). Keyed by (org_id, kind)."""
    if not _support_gate(authorization, x_active_org):
        raise HTTPException(403, "Editing the plain-English error registry is restricted to house support staff.")
    kind = (body.kind or "").strip().lower()
    if not kind:
        raise HTTPException(422, "kind is required")
    # §CORE-79: the SERVER's answer first; the claim is passed only to be ignored
    row = {"org_id": ORG_ID, "kind": kind,
           "updated_by": _acting.audited_actor(claimed=body.updated_by,
                                               authorization=authorization),
           "updated_at": datetime.now(timezone.utc).isoformat()}
    for f in (*_KIND_DOC_FIELDS, "is_active"):
        if f in body.model_fields_set:
            row[f] = getattr(body, f)
    try:
        sb().schema("core").table("failure_kind_doc").upsert(row, on_conflict="org_id,kind").execute()
    except Exception as e:
        raise HTTPException(500, f"save failed — run migration 716 first: {e}")
    return {"ok": True, "kind": kind}


@router.get("/failures/grouped")
def failures_grouped(authorization: str = Header(default=""), x_active_org: str = Header(default=""),
                           reviewed: str = "false", category: str = "", limit: int = 1500):
    """Grouped TRIAGE view for THIS tenant (admin-gated, org-scoped). Groups similar failures by kind with
    count / latest / unreviewed_count + the plain-English doc, so the UI renders collapsible groups and
    clears a whole group at once. `reviewed` defaults to 'false' (the unreviewed queue)."""
    uid = _uid_from_token(authorization)
    if not uid:
        raise HTTPException(401, "not authenticated")
    client = sb()
    caller = _resolve_caller(client, uid, x_active_org)
    if not _can_view_failures(caller):
        raise HTTPException(403, "Failure Logs are admin-only. Grant the /failures page to a role to share it.")
    try:
        rows = _fetch_failures(client, org_id=caller["org_id"], reviewed=reviewed,
                               category=(category or None), limit=limit)
    except Exception as e:
        raise HTTPException(500, f"failure_log unavailable (run migration 112/716?): {e}")
    kind_meta = _merge_kind_docs(_house_kind_docs(client))
    groups = _build_failure_groups(rows, kind_meta)
    return {"groups": groups, "total": len(rows),
            "unreviewed_total": sum(g["unreviewed_count"] for g in groups),
            "can_configure": _can_edit_setting(caller, "failures")}


class FailuresBulkReviewIn(LaxModel):
    ids: Any = None
    reviewed: Any = True


@router.post("/failures/bulk-review")
def failures_bulk_review(body: FailuresBulkReviewIn, authorization: str = Header(default=""),
                               x_active_org: str = Header(default="")):
    """The CLEAR action: mark selected failure rows reviewed (or un-reviewed) — keeps the rows for the audit
    trail, org-scoped to the caller's tenant. body: {ids:[...], reviewed:true|false}."""
    uid = _uid_from_token(authorization)
    if not uid:
        raise HTTPException(401, "not authenticated")
    client = sb()
    caller = _resolve_caller(client, uid, x_active_org)
    if not _can_view_failures(caller):
        raise HTTPException(403, "Failure Logs are admin-only.")
    ids = [str(i) for i in (body.ids or []) if i]
    if not ids:
        raise HTTPException(422, "ids[] required")
    reviewed = bool(body.reviewed)
    patch = {"reviewed": reviewed,
             "reviewed_by": ((caller.get("role") or "admin") if reviewed else None),
             "reviewed_at": (datetime.now(timezone.utc).isoformat() if reviewed else None)}
    try:
        (client.schema("core").table("failure_log").update(patch)
         .eq("org_id", caller["org_id"]).in_("id", ids).execute())
    except Exception as e:
        raise HTTPException(500, f"could not update (run migration 716?): {e}")
    return {"ok": True, "reviewed": reviewed, "count": len(ids)}


@router.post("/fix-requests")
def create_fix_request(body: dict, authorization: str = Header(default=""),
                             x_active_org: str = Header(default="")):
    """Club a group of similar failures (from /failures) into ONE fix request for THIS tenant. Admin-gated,
    org-scoped. Enters the pipeline at 'pending_approval' → a super-admin approves it in the support console.
    Does NOT touch any failure row (the club is a reference by id) and NEVER edits code or data."""
    uid = _uid_from_token(authorization)
    if not uid:
        raise HTTPException(401, "not authenticated")
    client = sb()
    caller = _resolve_caller(client, uid, x_active_org)
    if not _can_view_failures(caller):
        raise HTTPException(403, "Failure Logs are admin-only.")
    org_id = caller["org_id"]
    ids = [str(i) for i in (body.get("sample_failure_ids") or []) if i]
    row = _new_fix_request_row(body, org_id=org_id, created_by=(caller.get("role") or "admin"),
                               sample_ids=ids, affected_orgs=[{"org_id": org_id, "count": len(ids)}],
                               failure_count=int(body.get("failure_count") or len(ids)))
    try:
        r = client.schema("storeops").table("support_fix_request").insert(row).execute()
        return {"ok": True, "id": (r.data[0]["id"] if r.data else None), "status": row["status"]}
    except Exception as e:
        raise HTTPException(500, f"could not create fix request (run migration 716?): {e}")


@router.get("/fix-requests")
def list_fix_requests(authorization: str = Header(default=""), x_active_org: str = Header(default=""),
                            status: str = ""):
    """This tenant's fix requests (admin-gated, org-scoped)."""
    uid = _uid_from_token(authorization)
    if not uid:
        raise HTTPException(401, "not authenticated")
    client = sb()
    caller = _resolve_caller(client, uid, x_active_org)
    if not _can_view_failures(caller):
        raise HTTPException(403, "Failure Logs are admin-only.")
    q = client.schema("storeops").table("support_fix_request").select("*").eq("org_id", caller["org_id"])
    if status:
        q = q.eq("status", status)
    try:
        rows = q.order("created_at", desc=True).limit(500).execute().data or []
    except Exception:
        rows = []
    return {"fix_requests": rows, "statuses": list(FIX_STATUSES)}


class TenantVerticalIn(LaxModel):
    vertical: str = ""
    org_id: str = ""


@router.get("/tenant-vertical")
def get_tenant_vertical(authorization: str = Header(default=""), x_active_org: str = Header(default="")):
    """The signed-in tenant's business type (mig 1020, index §35) + the choices. Any signed-in user may read."""
    uid = _uid_from_token(authorization)
    if not uid:
        raise HTTPException(401, "not authenticated")
    client = sb()
    caller = _resolve_caller(client, uid, x_active_org)
    if not caller:
        raise HTTPException(403, "no tenant for this login")
    from app.modules.core import verticals as _vert
    return _vert.me_payload(client, caller["org_id"])


@router.put("/tenant-vertical")
def put_tenant_vertical(body: TenantVerticalIn, authorization: str = Header(default=""),
                        x_active_org: str = Header(default="")):
    """The tenant ADMIN declares the kind of business (the onboarding wizard's first question). Super-admins
    may pass org_id. Re-syncs the tenant's module entitlements so the change takes effect on next load."""
    uid = _uid_from_token(authorization)
    if not uid:
        raise HTTPException(401, "not authenticated")
    client = sb()
    caller = _resolve_caller(client, uid, x_active_org)
    if not caller:
        raise HTTPException(403, "no tenant for this login")
    org_id = (body.org_id if caller["super_admin"] else None) or caller["org_id"] or ORG_ID
    if not _can_edit_setting(caller, "business_type"):
        raise HTTPException(403, "you don't have permission to change the business type")
    ok, msg = _set_tenant_vertical(client, org_id, body.vertical)
    if not ok:
        raise HTTPException(400, msg)
    try:
        sync_tenant(client, org_id)
    except Exception:
        pass
    from app.modules.core import verticals as _vert
    return {"ok": True, "vertical": _vert.me_payload(client, org_id)}


# ── BUSINESS TYPES EDITOR (super-admin; owner 2026-09-25 "no hard coded — all should be programmable platform
#    based", index §35). The vertical vocabulary and each module's vertical scope are platform DATA edited here;
#    the mig-1020 seed is only the starting rows. Tenant-level exceptions stay on the existing cap overrides.
class VerticalIn(LaxModel):
    key: str = ""
    label: str = ""
    uses_carriers: Any = None
    nav_hidden: Any = None
    closing_hidden: Any = None
    sort_order: Any = None
    is_active: Any = None
    is_default: Any = None


class ModuleVerticalIn(LaxModel):
    vertical: str = ""
    include: bool = True


class ModuleCarrierIn(LaxModel):
    carrier: str = ""
    include: bool = True


class CarrierSurfaceIn(LaxModel):
    label: str = ""
    nav_hidden: Any = None
    is_active: Any = None
    sort_order: Any = None


def _vertical_body(body: VerticalIn):
    return {k: getattr(body, k) for k in body.model_fields_set}


@router.get("/verticals/admin")
def verticals_admin(authorization: str = Header(default=""), x_active_org: str = Header(default="")):
    """The Business Types editor payload: every vertical (with how many tenants use it), the closing-form inputs
    it may hide, and each module's vertical scope."""
    _require_super_admin(authorization, x_active_org)
    from app.modules.core import verticals as _vert
    return _vert.admin_payload(sb())


def _vertical_write(client, fn):
    try:
        return fn()
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(400, f"Could not save — is migration 1020 applied? [{str(e)[:200]}]")


@router.post("/verticals")
def create_vertical(body: VerticalIn, authorization: str = Header(default=""), x_active_org: str = Header(default="")):
    """Create a business type. It starts hiding nothing and owning no module; the editor then configures it."""
    _require_super_admin(authorization, x_active_org)
    from app.modules.core import verticals as _vert
    client = sb()
    vocab, ready = _vert.load_vocab(client)
    if not ready:
        raise HTTPException(400, "Business types are not set up on this database yet — apply migration 1020.")
    known = [c["key"] for c in _vert.closing_sections()]
    row, errs = _vert.validate_vertical(_vertical_body(body), known, {r["key"] for r in vocab}, creating=True)
    if errs:
        raise HTTPException(400, "; ".join(errs))
    row.setdefault("uses_carriers", True)
    row.setdefault("sort_order", 100)
    _vertical_write(client, lambda: client.schema("core").table("tenant_vertical").insert(row).execute())
    return {"ok": True, "vertical": row}


@router.put("/verticals/{key}")
def update_vertical(key: str, body: VerticalIn, authorization: str = Header(default=""), x_active_org: str = Header(default="")):
    """Edit one business type: label, uses_carriers, hidden pages, hidden closing inputs, order, active, default.
    Making one the default un-defaults the previous one (exactly one default — the value an unset tenant reads)."""
    _require_super_admin(authorization, x_active_org)
    from app.modules.core import verticals as _vert
    client = sb()
    vocab, ready = _vert.load_vocab(client)
    if not ready:
        raise HTTPException(400, "Business types are not set up on this database yet — apply migration 1020.")
    if key not in {r["key"] for r in vocab}:
        raise HTTPException(404, "unknown business type")
    data = _vertical_body(body)
    known = [c["key"] for c in _vert.closing_sections()]
    row, errs = _vert.validate_vertical(data, known)
    if errs:
        raise HTTPException(400, "; ".join(errs))
    make_default = data.get("is_default") is True
    if row.get("is_active") is False:
        cur_default = _vert.default_vertical(vocab)
        if (cur_default and cur_default["key"] == key) or make_default:
            raise HTTPException(400, "The default business type cannot be deactivated — make another one the default first.")
        try:
            used = (client.schema("storeops").table("tenants").select("org_id").eq("vertical", key)
                    .limit(1).execute().data) or []
        except Exception:
            used = []
        if used:
            raise HTTPException(400, "Companies still use this business type — move them to another type first.")
    def _go():
        if make_default:
            client.schema("core").table("tenant_vertical").update({"is_default": False}).neq("key", key).execute()
            row["is_default"] = True
        if row:
            client.schema("core").table("tenant_vertical").update(row).eq("key", key).execute()
    _vertical_write(client, _go)
    return {"ok": True, "key": key, "saved": row}


@router.put("/module-verticals/{module_key}")
def set_module_vertical(module_key: str, body: ModuleVerticalIn, authorization: str = Header(default=""),
                        x_active_org: str = Header(default="")):
    """Include / exclude one module for one business type (core.module_catalog.applies_to_vertical). Re-syncs
    every tenant of that business type so the module switches on/off for them on their next load.

    THE KEY IS CANONICALISED through the ONE alias home (`entitlements.canonical_module_key`, which mirrors
    core.module_alias, mig 700). The frontend nav and the Roles screen gate on `accounts` while the registry
    row is `account`, so before this the nav spelling of a 15-page module 404'd here as "unknown module" and
    that module could not be scoped to a business type at all. A second alias map is not written: this asks
    the one that already exists (§CORE-65)."""
    _require_super_admin(authorization, x_active_org)
    from app.modules.core import verticals as _vert
    module_key = canonical_module_key(module_key)
    client = sb()
    vocab, ready = _vert.load_vocab(client)
    keys = [r["key"] for r in vocab]
    if not ready:
        raise HTTPException(400, "Business types are not set up on this database yet — apply migration 1020.")
    if body.vertical not in keys:
        raise HTTPException(400, "unknown business type")
    scopes = _vert.load_module_scopes(client)
    try:
        exists = (client.schema("core").table("module_catalog").select("key").eq("key", module_key)
                  .limit(1).execute().data) or []
    except Exception:
        exists = []
    if not exists:
        raise HTTPException(404, "unknown module")
    new_scope = _vert.next_module_scope(scopes.get(module_key), body.vertical, body.include, keys)
    _vertical_write(client, lambda: client.schema("core").table("module_catalog")
                    .update({"applies_to_vertical": new_scope}).eq("key", module_key).execute())
    default = _vert.default_vertical(vocab)
    resynced = 0
    try:
        q = client.schema("storeops").table("tenants").select("org_id,vertical")
        for t in (q.execute().data or []):
            if (t.get("vertical") or (default or {}).get("key")) == body.vertical:
                try:
                    sync_tenant(client, t["org_id"])
                    resynced += 1
                except Exception:
                    pass
    except Exception:
        pass
    return {"ok": True, "module": module_key, "applies_to_vertical": new_scope, "tenants_resynced": resynced}


def _declared_carrier_keys(client):
    """The canonical carrier codes ANY company declares — the vocabulary a carrier scope may name
    (§CORE-69). There is no carrier vocabulary table: a carrier is legitimate because a company
    declared it, which is what the owner's *"whatever the user adds"* asks for. The squash has ONE
    home (`report_labels.normalize_carrier_code`), asked here rather than copied."""
    try:
        from app.modules.commcalc.report_labels import normalize_carrier_code
        rows = (client.schema("commcalc").table("carrier").select("code,name").execute().data) or []
    except Exception:
        return set()
    out = set()
    for r in rows:
        key = normalize_carrier_code((r or {}).get("code") or (r or {}).get("name"))
        if key:
            out.add(key)
    return out


@router.put("/module-carriers/{module_key}")
def set_module_carrier(module_key: str, body: ModuleCarrierIn, authorization: str = Header(default=""),
                       x_active_org: str = Header(default="")):
    """Include / exclude one module for one CARRIER (core.module_catalog.applies_to_carrier, mig 1145).

    The carrier twin of `set_module_vertical`, and deliberately its mirror: the SAME alias home
    canonicalises the module key, the SAME arithmetic decides the next scope (`next_module_scope` — an
    empty scope is every carrier, excluding one from it lists the others, and a scope that comes to
    cover every carrier collapses back), and the two axes subtract independently in `hidden_modules`.
    A carrier no company declares is refused: the vocabulary is what the companies declared (§CORE-69).
    """
    _require_super_admin(authorization, x_active_org)
    from app.modules.core import verticals as _vert
    module_key = canonical_module_key(module_key)
    client = sb()
    carrier = str(body.carrier or "").strip()
    known = _declared_carrier_keys(client)
    if carrier not in known:
        raise HTTPException(400, "unknown carrier — a carrier becomes assignable once a company declares it")
    try:
        exists = (client.schema("core").table("module_catalog").select("key").eq("key", module_key)
                  .limit(1).execute().data) or []
    except Exception:
        exists = []
    if not exists:
        raise HTTPException(404, "unknown module")
    scopes = _vert.load_module_carrier_scopes(client)
    new_scope = _vert.next_module_scope(scopes.get(module_key), carrier, body.include, sorted(known))
    _vertical_write(client, lambda: client.schema("core").table("module_catalog")
                    .update({"applies_to_carrier": new_scope}).eq("key", module_key).execute())
    return {"ok": True, "module": module_key, "carrier": carrier, "applies_to_carrier": new_scope}


@router.put("/carrier-surfaces/{key}")
def set_carrier_surface(key: str, body: CarrierSurfaceIn, authorization: str = Header(default=""),
                        x_active_org: str = Header(default="")):
    """The pages one CARRIER does not see (core.carrier_surface, mig 1145) — the carrier twin of
    `PUT /verticals/{key}`'s nav_hidden, validated by the SAME one validator so the two writers cannot
    accept different shapes. Upserts, because a carrier may be configured before the first company
    runs it; a malformed page address is refused rather than silently dropped."""
    _require_super_admin(authorization, x_active_org)
    from app.modules.core import verticals as _vert
    client = sb()
    carrier = str(key or "").strip()
    if carrier not in _declared_carrier_keys(client):
        raise HTTPException(400, "unknown carrier — a carrier becomes assignable once a company declares it")
    row, errs = _vert.validate_carrier_surface({k: getattr(body, k) for k in body.model_fields_set})
    if errs:
        raise HTTPException(400, "; ".join(errs))
    if not row:
        raise HTTPException(400, "nothing to update")
    def _go():
        have = (client.schema("core").table("carrier_surface").select("key").eq("key", carrier)
                .limit(1).execute().data) or []
        if have:
            client.schema("core").table("carrier_surface").update(row).eq("key", carrier).execute()
        else:
            client.schema("core").table("carrier_surface").insert({**row, "key": carrier}).execute()
    _vertical_write(client, _go)
    return {"ok": True, "carrier": carrier, "saved": row}


@router.get("/tenant-settings")
def get_tenant_settings(authorization: str = Header(default=""), x_active_org: str = Header(default="")):
    """The signed-in user's OWN tenant pay-period settings + a worked example of upcoming periods.
    Any signed-in user may read; only an admin may write (PUT)."""
    uid = _uid_from_token(authorization)
    if not uid:
        raise HTTPException(401, "not authenticated")
    client = sb()
    caller = _resolve_caller(client, uid, x_active_org)
    if not caller:
        raise HTTPException(403, "no tenant for this login")
    org_id = caller["org_id"]
    t = _tenant_row(client, org_id) or {}
    s = _pp_settings(t)
    return {"org_id": org_id, "name": t.get("name"), "settings": s,
            "setup_complete": bool(t.get("setup_complete")),
            "can_edit": _can_edit_setting(caller, "pay_period"),
            "preview": _next_periods(s)}


class PutTenantSettingsIn(LaxModel):
    org_id: Any = None
    work_week_start_dow: Any = None
    pay_period_type: Any = None
    payday_dow: Any = None
    payday_weeks_after: Any = None
    biweekly_anchor: Any = None
    timezone: Any = None


@router.put("/tenant-settings")
def put_tenant_settings(body: PutTenantSettingsIn, authorization: str = Header(default=""), x_active_org: str = Header(default="")):
    """The tenant ADMIN defines/updates the pay period (captured at onboarding). Saving a complete,
    valid definition marks the tenant setup_complete (clears the setup banner). Super-admins may pass
    org_id to set it for any tenant; otherwise it targets the caller's own tenant."""
    uid = _uid_from_token(authorization)
    if not uid:
        raise HTTPException(401, "not authenticated")
    client = sb()
    caller = _resolve_caller(client, uid, x_active_org)
    if not caller:
        raise HTTPException(403, "no tenant for this login")
    org_id = (body.org_id if caller["super_admin"] else None) or caller["org_id"] or ORG_ID
    if not _can_edit_setting(caller, "pay_period"):
        raise HTTPException(403, "you don't have permission to edit pay-period settings")
    upd = {}
    for k in _PP_FIELDS:
        if k in body.model_fields_set:
            v = getattr(body, k)
            if k in ("work_week_start_dow", "payday_dow", "payday_weeks_after"):
                try:
                    v = int(v)
                except (TypeError, ValueError):
                    raise HTTPException(400, f"{k} must be a number")
            if k == "biweekly_anchor" and not (v or "").strip():
                v = None
            if k == "timezone":
                # The tenant's default business time zone (propagates to the time clock, POS day/month
                # boundaries, and every business-local calculation). Must be a real IANA zone, so a
                # typo can't silently fall back to the house default. Empty clears it to the default.
                v = (str(v).strip() if v is not None else "")
                if v:
                    try:
                        from zoneinfo import ZoneInfo
                        ZoneInfo(v)
                    except Exception:
                        raise HTTPException(400, f"'{v}' is not a valid time zone (use an IANA name like America/Chicago)")
                else:
                    v = None
            upd[k] = v
    if not upd:
        raise HTTPException(400, "nothing to update")
    # A weekly/biweekly type + a start dow is enough to be 'complete'.
    merged = _pp_settings({**(_tenant_row(client, org_id) or {}), **upd})
    if merged["pay_period_type"] in ("weekly", "biweekly"):
        upd["setup_complete"] = True
        upd["setup_completed_at"] = datetime.now(timezone.utc).isoformat()
    client.schema("storeops").table("tenants").update(upd).eq("org_id", org_id).execute()
    return {"ok": True, "settings": merged, "preview": _next_periods(merged)}


# ── Roles ────────────────────────────────────────────────────────────────────────────
def _level_role_perms(rank: int) -> dict:
    """Starting permissions for an org-level-derived role, scaled by org depth. The admin then
    tunes them on the Role Permissions tab. RBAC is gated OFF until enforce-login is on, so these
    grant nothing until the admin both assigns the role AND turns enforcement on."""
    def M(**on):
        # Same ONE key universe as _mods (platform-core-3): canonical modules + role-gate keys. A key
        # present with False ≡ absent for every RBAC consumer, so this is behavior-neutral.
        base = {k: False for k in (*MODULE_CATALOG.keys(), *ROLE_GATE_KEYS)}
        base.update(on)
        return base
    def R(on):  # per-area REPORT access (separate from the operational module)
        return {k: on for k in ("commissions", "asset", "vip", "accounts", "storeops", "closing")}
    # `closing` (Daily Closing) rides with `storeops` for every store-operations tier — same rationale as
    # _BASE_ROLES. FORWARD-ONLY (INSERT of a level-derived role); never rewrites an existing role row.
    if rank <= 1:    # Executive / Director — company-wide leadership: full reports + HR
        return {"modules": M(commissions=True, targets=True, asset=True, vip=True, storeops=True, closing=True, hr=True, notify=True),
                "reports": R(True), "scope": "all"}
    if rank <= 3:    # Regional / District manager — market scope: operational only, NO reports by default
        return {"modules": M(commissions=True, targets=True, asset=True, storeops=True, closing=True, notify=True),
                "reports": R(False), "scope": "market"}
    if rank == 4:    # Store manager — store scope: NO reports by default
        return {"modules": M(commissions=True, targets=True, asset=True, storeops=True, closing=True),
                "reports": R(False), "scope": "store"}
    # No "home": see _BASE_ROLES above — the landing is read from core/role_home, never copied here.
    return {"modules": M(targets=True), "reports": R(False), "scope": "self"}  # rep


def _ensure_roles_for_levels(client, org_id: str) -> None:
    """Make every org-chart level (Executive, Director, Regional/District Manager, …) an
    assignable, editable access role so it shows up in the Roles & Access dropdown. Idempotent:
    only INSERTS a role for a level that has no matching role name yet — never updates/clobbers an
    existing (possibly admin-edited) role. Levels that already match a seeded role (e.g. a level
    named to collide with 'store_manager') are left alone."""
    levels = (client.schema("storeops").table("org_levels")
              .select("name,rank").eq("org_id", org_id).execute().data or [])
    if not levels:
        return
    existing = {r["name"] for r in (client.schema("storeops").table("roles")
                .select("name").eq("org_id", org_id).execute().data or [])}
    new_rows, seen = [], set()
    for lv in levels:
        nm = re.sub(r"[^a-z0-9]+", "_", (lv.get("name") or "").lower()).strip("_")
        if not nm or nm in existing or nm in seen:
            continue
        seen.add(nm)
        new_rows.append({"org_id": org_id, "name": nm, "display_name": lv.get("name"),
                         "permissions": _level_role_perms(lv.get("rank") or 0)})
    if new_rows:
        client.schema("storeops").table("roles").insert(new_rows).execute()


@router.get("/roles")
def list_roles(org_id: str = ORG_ID):
    client = sb()
    try:
        _ensure_roles_for_levels(client, org_id)   # org-chart levels become assignable roles
    except Exception:
        pass  # never block the roles list if the level→role sync fails
    rows = client.schema("storeops").table("roles").select("*").eq("org_id", org_id) \
        .order("id").execute().data or []
    return {"roles": rows}


class CreateRoleIn(LaxModel):
    name: Any = None
    display_name: Any = None
    permissions: Any = None


@router.post("/roles")
def create_role(body: CreateRoleIn, org_id: str = ORG_ID, authorization: str = Header(default=""),
                x_active_org: str = Header(default="")):
    _require_setting(authorization, x_active_org, "security")
    name = (body.name or "").strip().lower().replace(" ", "_")
    if not name:
        raise HTTPException(400, "name required")
    row = {"org_id": org_id, "name": name,
           "display_name": body.display_name or name.replace("_", " ").title(),
           "permissions": body.permissions or {}}
    # §CORE-12: this is an UPSERT on (org_id, name), so posting an existing role's name rewrites its
    # permissions — the same door as PUT /roles/{id}, and therefore the same guard.
    _refuse_self_lockout(sb(), authorization, [org_id],
                         role_change=(name, row["permissions"]), detail="role %s" % name)
    res = sb().schema("storeops").table("roles").upsert(row, on_conflict="org_id,name").execute()
    return (res.data or [{}])[0]


class UpdateRoleIn(LaxModel):
    display_name: Any = None
    permissions: Any = None


@router.put("/roles/{role_id}")
def update_role(role_id: int, body: UpdateRoleIn, org_id: str = ORG_ID, authorization: str = Header(default=""),
                x_active_org: str = Header(default="")):
    _require_setting(authorization, x_active_org, "security")
    upd = {}
    if "display_name" in body.model_fields_set:
        upd["display_name"] = body.display_name
    if "permissions" in body.model_fields_set:
        upd["permissions"] = body.permissions
    if not upd:
        raise HTTPException(400, "nothing to update")
    # §CORE-12: editing a role's PERMISSIONS is the other way to shut your own door — the caller may
    # hold this very role. Same question, same home; a role the caller does not hold is untouched.
    if "permissions" in upd:
        _cur_role = (sb().schema("storeops").table("roles").select("name")
                     .eq("id", role_id).eq("org_id", org_id).limit(1).execute().data) or []
        if _cur_role:
            _refuse_self_lockout(sb(), authorization, [org_id],
                                 role_change=(_cur_role[0].get("name"), upd["permissions"]),
                                 detail="role %s" % _cur_role[0].get("name"))
    # role_id is a GLOBAL primary key (BIGSERIAL, enumerable 1,2,3…). WITHOUT an org filter the old
    # handler let a caller rewrite ANOTHER TENANT's role permissions by guessing an integer id —
    # cross-tenant privilege escalation. org_id is the tenant-middleware-rewritten query param (a
    # normal admin cannot forge it; a super-admin's chosen org_id is honored for legitimate
    # cross-tenant admin), so scoping the UPDATE to it is correct for every caller.
    res = (sb().schema("storeops").table("roles").update(upd)
           .eq("id", role_id).eq("org_id", org_id).execute())
    if not res.data:
        raise HTTPException(404, "role not found")
    return res.data[0]


@router.delete("/roles/{role_id}")
def delete_role(role_id: int, org_id: str = ORG_ID, authorization: str = Header(default=""),
                x_active_org: str = Header(default="")):
    """Delete a custom role. Refuses to delete 'admin' (lock-out guard) and blocks deletion while any
    user is still assigned it (reassign them first) so nobody is silently orphaned."""
    _require_setting(authorization, x_active_org, "security")
    client = sb()
    rows = (client.schema("storeops").table("roles").select("id,name")
            .eq("org_id", org_id).eq("id", role_id).limit(1).execute().data) or []
    if not rows:
        raise HTTPException(404, "role not found")
    name = rows[0].get("name")
    if name == "admin":
        raise HTTPException(400, "The admin role can't be deleted.")
    try:
        used = (client.schema("storeops").table("app_users").select("id")
                .eq("org_id", org_id).eq("role", name).limit(1).execute().data) or []
    except Exception:
        used = []
    if used:
        raise HTTPException(400, f"'{name}' is still assigned to at least one user — reassign them first.")
    client.schema("storeops").table("roles").delete().eq("org_id", org_id).eq("id", role_id).execute()
    return {"ok": True, "deleted": name}


# ── Users (app accounts) + provisioning ────────────────────────────────────────────────
@router.get("/users")
def list_users(org_id: str = ORG_ID):
    """All app users (core.users) with their role + login state. Degrades to [] if migration
    015 hasn't run (so the admin page doesn't hard-error out of order)."""
    try:
        rows = sb().schema("storeops").table("app_users").select("*") \
            .eq("org_id", org_id).order("full_name").execute().data or []
    except Exception:
        return {"users": [], "ready": False}
    for r in rows:
        r["has_login"] = bool(r.get("auth_id"))
    return {"users": rows, "ready": True}


from app.modules.core import app_user_identity as _app_user_identity


def _ensure_employee(client, org_id, email, full_name=None, store_code=None, emp_emails=None):
    """Make sure a storeops.employees row exists for a person added via Roles, so they propagate to
    the Employee list and become editable there, and answer WHICH person they are.

    -> (created, employee_id). `created` is True only when a new roster row was inserted (callers
    count it); `employee_id` is the person's business id either way, "" when it cannot be resolved.

    THE LINK IS PART OF THE ANSWER (owner report 2026-10-14, index §CORE-07). A login is tied to its
    person by `app_users.employee_id`, and with that column NULL the login is NOBODY:
    `core/scope.py::visible_people_keyset` returns `set(me)` with `me` empty for a
    people_visibility-'self' role, so the rep opens Schedule and sees an empty week, and
    `closing/router.py::_closer_gate` refuses their closing with `closer_no_name`. Two of the three
    create paths used to omit it (the Roles grid passed it, the add-a-person form and the spreadsheet
    upload did not), so the id is resolved HERE — the one helper both write paths already call to put
    the person on the roster — rather than at each call site. Measured live the same day: the one
    Vzone rep login carries no employee_id and is exactly this instance.
    """
    email = (email or "").strip().lower()
    if not email:
        return False, ""
    if emp_emails is None:
        existing = client.schema("storeops").table("employees").select("email") \
            .eq("org_id", org_id).execute().data or []
        emp_emails = {(e.get("email") or "").lower() for e in existing if e.get("email")}
    if email in emp_emails:
        # Already on the roster: resolve (and mint, if that row never got one) their business id, so a
        # login assigned to an EXISTING employee is linked just as firmly as a newly created one.
        return False, _employee_id_for_email(client, org_id, email)
    try:
        r = client.schema("storeops").table("employees").insert({
            "org_id": org_id, "name": (full_name or email), "email": email,
            "home_store": store_code or None, "is_active": True,
        }).execute()
        emp_emails.add(email)
    except Exception:
        return False, ""
    # THE ONE MINT (§19.45): a person added here used to get NO business employee_id — every other
    # create path minted E<pk>, this one did not, and such a person's first payroll change-log row was
    # written with employee_id NULL (Vzone id 237, 2026-10-02). Lazy import: core keeps no import-time
    # dependency on storeops; a failure leaves the row unminted (the change-log helper mints on use).
    eid = ""
    try:
        from app.modules.storeops.router import _ensure_employee_id
        for rec in (getattr(r, "data", None) or []):
            eid = str(_ensure_employee_id(rec).get("employee_id") or "").strip() or eid
    except Exception:
        pass
    return True, eid


def _employee_id_for_email(client, org_id, email) -> str:
    """The business employee_id of this org's employee with this email, minting one through THE ONE
    MINT when the stored row never got one. "" when no such person, or on any read failure — never
    guesses an id. Org-scoped (a cross-tenant match would link a login to a stranger)."""
    email = (email or "").strip().lower()
    if not email:
        return ""
    try:
        rows = client.schema("storeops").table("employees").select("id,org_id,employee_id") \
            .eq("org_id", org_id).eq("email", email).limit(1).execute().data or []
    except Exception:
        return ""
    if not rows:
        return ""
    eid = str(rows[0].get("employee_id") or "").strip()
    if eid:
        return eid
    try:
        from app.modules.storeops.router import _ensure_employee_id
        return str(_ensure_employee_id(rows[0]).get("employee_id") or "").strip()
    except Exception:
        return ""


def _pay_visible(authorization: str, org_id: str) -> bool:
    """THE platform pay gate (storeops.pay_visibility.can_see_pay, mig 434) — one call, lazily
    imported so core keeps no import-time dependency on the storeops package and so a fault there
    degrades CLOSED (no pay) instead of 500-ing an unrelated roster read. Never a second truth
    table: this wrapper decides nothing, it only routes to the module that does."""
    try:
        from app.modules.storeops import pay_visibility as _pv
        return bool(_pv.can_see_pay(authorization or "", org_id, client=sb()))
    except Exception:
        return False


@router.get("/employees")
def list_employees(org_id: str = ORG_ID, authorization: str = Header(default="")):
    """The storeops.employees roster + whether each already has an app login + assigned role.
    Drives the assignment grid (assign a role, then create logins).

    PAY VISIBILITY (mig 434, owner directive 2026-09-10 — "the dm should not be able to see the
    salaries of any employees"): the grid's 'Pay $/hr' column selects employees.pay_rate for every
    person, and this endpoint had no caller gate at all. The one platform gate
    (storeops.pay_visibility.can_see_pay — per-org config, fail-closed) is applied to the payload
    before it leaves, so the column (and the page's export of it) is EMPTY, not merely hidden, for a
    caller who may not see pay. `/hr/employees` delegates here and threads its own header through."""
    client = sb()
    emps = client.schema("storeops").table("employees").select(
        "id,employee_id,name,home_store,role,pay_rate,email,phone,is_active") \
        .eq("org_id", org_id).order("name").execute().data or []
    try:
        users = client.schema("storeops").table("app_users").select("*").eq("org_id", org_id) \
            .execute().data or []
    except Exception:
        users = []   # migration 015 not run yet → no assignments to merge

    # Backfill: any app_user with no matching employee gets a roster row, so manually-added
    # Roles users show up in the Employee list and are editable (not stuck as synthetic rows).
    emp_emails = {(e.get("email") or "").lower() for e in emps if e.get("email")}
    emp_eids = {e.get("employee_id") for e in emps if e.get("employee_id")}
    created = 0
    for u in users:
        ue = (u.get("email") or "").lower()
        if not ue or ue in emp_emails:
            continue
        if u.get("employee_id") and u.get("employee_id") in emp_eids:
            continue
        _made, _eid = _ensure_employee(client, org_id, ue, u.get("full_name"),
                                        u.get("store_code"), emp_emails)
        if _made:
            created += 1
    if created:
        emps = client.schema("storeops").table("employees").select(
            "id,employee_id,name,home_store,role,pay_rate,email,phone,is_active") \
            .eq("org_id", org_id).order("name").execute().data or []
    by_email = {(u.get("email") or "").lower(): u for u in users if u.get("email")}
    by_emp = {u.get("employee_id"): u for u in users if u.get("employee_id")}
    # Pending account-link invites for THIS tenant (the admin's own data — no cross-tenant read). Used
    # to show a UNIFORM "invited" state (platform-core-11): a pending invite and a freshly-created
    # login that hasn't signed in yet both render "invited" until the user completes access, so the
    # roster never reveals whether an email already exists in another tenant (anti-enumeration).
    pending_emails = set()
    try:
        pinv = (client.schema("core").table("account_link_invite").select("email")
                .eq("org_id", org_id).eq("status", "pending").execute().data) or []
        pending_emails = {(r.get("email") or "").lower() for r in pinv if r.get("email")}
    except Exception:
        pending_emails = set()

    def _login_state(u, email):
        """Uniform status: 'active' once the person has actually signed in for this tenant; else
        'invited' if a login was created OR an invite is pending; else '' (no login/invite)."""
        auth = bool((u or {}).get("auth_id"))
        active = auth and bool((u or {}).get("last_login"))
        invited = auth or ((email or "").lower() in pending_emails)
        return {"has_login": auth, "login_active": active,
                "login_status": ("active" if active else ("invited" if invited else ""))}

    out = []
    matched = set()
    for e in emps:
        u = by_emp.get(e.get("employee_id")) or by_email.get((e.get("email") or "").lower())
        if u:
            matched.add(u.get("id"))
        out.append({
            **e,
            "app_role": (u or {}).get("role"),
            **_login_state(u, e.get("email")),
            "app_market": (u or {}).get("market"),
            "app_store": (u or {}).get("store_code"),
            "app_store_codes": (u or {}).get("store_codes"),   # floaters: full store set
            "widget_overrides": (u or {}).get("widget_overrides"),
        })
    # Surface app_users that have no matching employee (manually added via "Add a person")
    # so they stay visible/manageable. Negative synthetic ids never collide with employee ids.
    syn = 0
    for u in users:
        if u.get("id") in matched:
            continue
        syn += 1
        out.append({
            "id": -syn,
            "employee_id": u.get("employee_id"),
            "name": u.get("full_name") or u.get("email"),
            "home_store": None, "role": None, "phone": None, "pay_rate": None,
            "email": u.get("email"),
            "is_active": u.get("is_active", True),
            "app_role": u.get("role"),
            **_login_state(u, u.get("email")),
            "app_market": u.get("market"),
            "app_store": u.get("store_code"),
            "app_store_codes": u.get("store_codes"),   # floaters: full store set
            "widget_overrides": u.get("widget_overrides"),
            "manual": True,
        })
    if not _pay_visible(authorization, org_id):
        from app.modules.storeops import pay_visibility as _pv
        _pv.strip_pay(out)
    return {"employees": out, "with_email": sum(1 for e in emps if (e.get("email") or "").strip())}


@router.get("/filter-options")
def filter_options(org_id: str = ORG_ID, include_inactive: bool = False,
                   authorization: str = Header(default="")):
    """Org-scoped option source for the shared StandardFilterBar (RULE FIVE §3d): the tenant's stores
    (+their markets), distinct markets, and the rep/employee roster (union of the storeops roster and any
    app_users). PICK-DON'T-TYPE source — every value is a real org row, so a filter can never reference
    data outside the tenant. Each source is best-effort (a missing table/migration → that list is just
    empty; the endpoint never 500s). NOT heavy: stores/employees/store_mapping are small config tables.
    Reps are 'First Last' with an email sublabel for same-name disambiguation (§3b).

    ACTIVE-ONLY BY DEFAULT (owner directive 2026-11-14, index §CORE-45). This endpoint SELECTED the
    active flag for employees and then ignored it, and never filtered stores at all — so because it
    is the option source behind the shared StandardFilterBar, almost every report offered closed
    stores and terminated people as things to filter by. `include_inactive=1` is what the bar's
    "Show inactive" checkbox asks for; the rule itself is NOT re-derived here — it is
    `core.roster_visibility`, the one home shared with every other reader and with the frontend.

    MANAGERS (owner directive 2026-12-14, index §CORE-86). `managers` is the option source for the
    shared bar's generalized Manager control — ONE control for DM / market manager / regional
    manager, because those are one question asked at three rungs of one tree, and a control per
    title would be per-tenant code by another name (RULE TWO). Each entry carries the stores and the
    people under that manager, BOUNDED by `scope_keyset` to what this caller may already read, so a
    pick can only ever NARROW: the browser is never handed a key it may not use, and a manager whose
    coverage falls entirely outside the bound is not offered at all. Coverage is the explicit
    assignment (`storeops.org_managers`), never `employees.org_unit_id` — a placement is not a
    statement of responsibility. The fold is `core.manager_filter`, copied nowhere. `note` names the
    setup step when a tenant has assigned nobody, so a surface can say so rather than render an
    empty dropdown, and `unreached_stores` reports the stores no assignment reaches (live on
    2026-12-14 the house org’s nine Pennsylvania stores) rather than leaving a reader to wonder why
    every manager together still does not account for the company."""
    from app.modules.core import roster_visibility as _rv
    client = sb()
    stores: dict[str, str | None] = {}   # store display key → market
    markets: set[str] = set()
    # SPELLINGS OF A STORE THAT IS NOT ACTIVE. Collected separately because a store reaches this
    # endpoint through TWO vocabularies (`storeops.stores` and `commcalc.store_mapping`, folded into
    # one option per physical store below) and only the first carries the flag: filtering just that
    # read would let the mapping row re-add the very store the roster had excluded. A spelling that
    # is active under ANY row wins — the flag lives on the store, not on the spelling.
    inactive_keys: set[str] = set()
    active_keys: set[str] = set()
    inactive_rows: list[set[str]] = []      # one entry per inactive STORE, for an honest count

    def _fold(v):
        return (v or "").strip().lower()

    def _add_store(key, market):
        key = (key or "").strip()
        if not key:
            return
        market = (market or "").strip() or None
        if market:
            markets.add(market)
        # keep the first non-null market seen for a store
        if key not in stores or (stores[key] is None and market):
            stores[key] = market

    # 1) storeops.stores — the canonical tenant store list (address is the report store key; carries market)
    try:
        for r in (client.schema("storeops").table("stores")
                  .select("store_code,address,market,is_active").eq("org_id", org_id)
                  .limit(5000).execute().data or []):
            spellings = [s for s in (r.get("address"), r.get("store_code")) if (s or "").strip()]
            if _rv.is_active(r):
                active_keys.update(_fold(s) for s in spellings)
            else:
                folded = {_fold(s) for s in spellings}
                inactive_keys |= folded
                inactive_rows.append(folded)
                if not include_inactive:
                    continue
            _add_store(r.get("address") or r.get("store_code"), r.get("market"))
    except Exception:
        pass
    # 2) commcalc.store_mapping — market map / any stores not in storeops.stores (best-effort)
    try:
        for r in (client.schema("commcalc").table("store_mapping")
                  .select("store_address,market").eq("org_id", org_id)
                  .limit(5000).execute().data or []):
            _add_store(r.get("store_address"), r.get("market"))
    except Exception:
        pass

    # 3) reps/employees — the org roster (storeops.employees) ∪ app_users; 'First Last' + email sublabel.
    reps: dict[str, str] = {}   # name → email (first non-empty wins)
    # WHOSE PERSON EACH OPTION IS (§CORE-103). The rep list is narrowed to the people this caller may
    # read, and a NAME cannot be placed against a people bound — that bound is a set of employee_ids.
    # So each option keeps the employee_id its row carried; an option no row could place is not shown
    # to be inside the bound and is therefore not offered to a bounded caller (it is still offered,
    # unchanged, to an unbounded one). Reported in `unplaceable_people` rather than dropped silently.
    rep_eids: dict[str, str] = {}
    try:
        for e in (client.schema("storeops").table("employees")
                  .select("name,email,employee_id,is_active").eq("org_id", org_id)
                  .limit(10000).execute().data or []):
            if not include_inactive and not _rv.is_active(e):
                continue        # a terminated person is not something to filter a report by
            nm = (e.get("name") or "").strip()
            if nm and nm not in reps:
                reps[nm] = (e.get("email") or "").strip()
            if nm and (e.get("employee_id") or "").strip():
                rep_eids.setdefault(nm, str(e["employee_id"]).strip())
    except Exception:
        pass
    try:
        for u in (client.schema("storeops").table("app_users")
                  .select("full_name,email,employee_id,is_active").eq("org_id", org_id)
                  .limit(10000).execute().data or []):
            if not include_inactive and not _rv.is_active(u):
                continue        # a disabled login is not a rep either
            nm = (u.get("full_name") or "").strip()
            if nm and nm not in reps:
                reps[nm] = (u.get("email") or "").strip()
            if nm and (u.get("employee_id") or "").strip():
                rep_eids.setdefault(nm, str(u["employee_id"]).strip())
    except Exception:
        pass

    # Any store key still market-less after the two-source fold resolves through THE canonical union
    # resolver (core.scope; 2026-09-03 "1115 Liberty Ave"/LI class) — e.g. an address spelling whose
    # market rides only on the OTHER vocabulary's row for the same store. Folded markets are kept.
    try:
        from app.core import scope as _cscope
        _fo_resolve, _ = _cscope.store_market_resolver(client, org_id)
        for k in list(stores):
            if not stores[k]:
                mk = _fo_resolve(k)
                if mk:
                    stores[k] = mk
                    markets.add(mk)
    except Exception as e:
        print(f"WARN core filter_options canonical overlay failed: {e}")
    # §13c enumeration doctrine (owner 2026-09-04, B-1115/LI class): the markets list is explicitly
    # the canonical vocabulary ∪ this fold's stamps. The two-source fold above already unions the
    # same vocabularies, so this is normally byte-identical — it exists so the invariant "every
    # market dropdown is a superset of core.scope.canonical_markets" holds by construction here
    # rather than by coincidence, and canonical spellings win any case drift.
    try:
        from app.core.scope import org_market_options as _omo
        market_list = _omo(client, org_id, markets)
    except Exception as e:
        print(f"WARN core filter_options canonical vocabulary union failed: {e}")
        market_list = sorted(markets)
    # ONE OPTION PER PHYSICAL STORE (owner 2026-10-02, after the B-2778 → B-1598 merge: "if they
    # are merged it will show only one"). The two-source fold above unions RAW SPELLINGS, so a
    # roster row with no address contributed its bare CODE while the mapping row contributed the
    # ADDRESS of the SAME store — measured live that day: 58 options for 31 stores, 27 offered
    # twice. Which spellings are one store has ONE home (`build_market_index.code_groups`, whose
    # own comment says a resolver treating them as two "makes a picker offer the same store
    # twice"); `GET /core/markets` already dereferences it for the GRANT picker and this endpoint
    # did not. It does now, through the canonical composer — the store twin of org_market_options.
    # The fold is DISPLAY-only and additive: a spelling the index cannot bind survives verbatim as
    # its own option, so nothing becomes unselectable.
    try:
        from app.core import scope as _cscope
        store_list = [{"store": o["store"], "market": o["market"] or stores.get(o["store"]),
                       "also_known_as": o["also_known_as"]}
                      for o in _cscope.org_store_options(client, org_id, present=list(stores))]
    except Exception as e:                      # options never blank a working page
        print(f"WARN core filter_options canonical store fold failed: {e}")
        store_list = sorted(({"store": k, "market": v} for k, v in stores.items()),
                            key=lambda x: x["store"])
    # THE FOLD CAN RE-ADD WHAT THE ROSTER EXCLUDED. `org_store_options` composes one option per
    # physical store across both vocabularies, so an inactive store whose OTHER spelling rides on a
    # mapping row would reappear here having been correctly skipped above. A spelling active under
    # any row is kept (`active_keys`); one known only as inactive is dropped.
    if not include_inactive and inactive_keys:
        store_list = [o for o in store_list
                      if _fold(o.get("store")) in active_keys
                      or _fold(o.get("store")) not in inactive_keys]
    rep_list = [
        ({"id": nm, "label": nm, "sublabel": em, "employee_id": rep_eids.get(nm, "")}
         if em else {"id": nm, "label": nm, "employee_id": rep_eids.get(nm, "")})
        for nm, em in sorted(reps.items(), key=lambda kv: kv[0].lower())
    ]
    # ── EVERY LIST IS BOUNDED, NOT JUST THE MANAGERS (owner report 2026-12-19, index §CORE-103) ───
    # `scope_keyset` is the one home for "which stores did the SERVER decide this caller may read"
    # (None = unbounded, e.g. an administrator; an EMPTY set is exhaustive and means nothing — never
    # read for truthiness, see [[bound-and-filter-are-two-facts]]). It was resolved HERE and handed
    # to the `managers` list ALONE when that control shipped (§CORE-86), while `stores`, `markets`
    # and `reps` — the three controls every adopter of the shared bar has always rendered — stayed
    # org-wide. Measured on production 2026-12-19 as two self-scoped Boost reps: their report rows
    # were correctly narrowed to 5 and 1 store while the store picker beside those rows offered all
    # 29 house stores and all 4 markets, which is what the owner read as "they were able to see all
    # stores". The narrowing is NOT re-derived here — `core.offerable_options` dereferences
    # `manager_filter.narrow_to_bound`, the same intersection the manager entries already use.
    #
    # Best effort, like every other source here: a bound that cannot be resolved leaves the lists as
    # the tenant's, which is exactly today's behaviour, and the managers control is simply not
    # offered. It never 500s a page.
    managers: dict = {"managers": [], "unreached_stores": [], "note": ""}
    bound = None
    people_bound = None
    try:
        from app.modules.storeops.router import scope_keyset as _scope_keyset
        from app.modules.storeops.router import schedule_emp_ids as _schedule_emp_ids
        from app.core import manager_filter as _mf
        from app.core import offerable_options as _oo
        bound = _scope_keyset(authorization, org_id)
        managers = _mf.manager_coverage(client, org_id, bound_store_keys=bound)
        # WHICH PEOPLE, from the one wiring point for that question — never a second derivation off
        # the store bound, because "whose stores reach me" and "whose rows are mine" are two facts
        # and a self-scoped rep's answers differ (every store they worked; themselves alone).
        people_bound = _schedule_emp_ids(authorization, org_id)
        store_list = _oo.offerable_store_options(store_list, bound)
        market_list = _oo.offerable_market_options(market_list, store_list, bound)
        rep_list = _oo.offerable_person_options(
            rep_list, None if people_bound is None else
            {nm for nm, eid in rep_eids.items() if eid in people_bound})
    except Exception as e:                      # pragma: no cover - options never blank a page
        print(f"WARN core filter_options bounded option lists failed: {e}")
    return {"stores": store_list, "markets": market_list, "reps": rep_list,
            "managers": managers["managers"],
            "managers_note": managers["note"],
            "unreached_stores": managers["unreached_stores"],
            # What the default left out, so a surface can say so rather than shrinking silently.
            # One per STORE, not per spelling: a store reaches here under both its code and its
            # address, and "2 inactive hidden" for one closed store is a lie of its own.
            "inactive_hidden": 0 if include_inactive else
            sum(1 for ks in inactive_rows if not (ks & active_keys)),
            # WHAT THE BOUND DID, said plainly, so a surface can tell "you may see one store" from
            # "the option source broke" — the pair [[bound-and-filter-are-two-facts]] keeps apart.
            "scope": {"restricted": bound is not None,
                      "people_restricted": people_bound is not None,
                      # A person no roster row could place against an employee_id. Offered to an
                      # unbounded caller, not offered to a bounded one, and COUNTED either way
                      # rather than disappearing without a word (owner directive 2026-10-30).
                      "unplaceable_people": sum(1 for nm in reps if not rep_eids.get(nm))}}


# ── Grant universe + scope diagnostic (2026-08-03 reporting-vs-scheduling scope split) ───────────
# WHY these live in core and not in a module: they are the option source for a GRANT, and a grant is
# an identity/RBAC concept. The /admin/roles market+store pickers used to source from
# GET /storeops/stores, which is (a) itself SPAN-SCOPED — so the person handing out grants could only
# offer the markets they personally cover — and (b) sourced from storeops.stores.market ALONE, while
# the tenant's real market vocabulary is the UNION of storeops.stores.market and
# commcalc.store_mapping.market. Result reported by the owner on 2026-08-03: "the option to select PA
# from the roles and config is not there" — PA existed only in commcalc.store_mapping.
# app/core/scope.market_index() is the ONE canonical union, and it is the SAME function that RESOLVES
# a market grant to its member stores, so the picker can never offer a market the resolver cannot bind.
@router.get("/markets")
def grant_universe(org_id: str = ORG_ID):
    """Canonical org-scoped GRANT universe for the roles/config market + store pickers (RULE THREE:
    pick-don't-type). Deliberately NOT span-scoped — you cannot delegate a market you are forbidden
    to see, and an admin assigning a DM to 3 markets must be able to see all of the tenant's markets.
    Org isolation (the real boundary) is enforced by tenant_middleware rewriting org_id.

    Returns {"markets": [canonical names], "stores": [{store_code, address, market}],
             "store_groups": {CODE: [every code naming the same physical store]}}. Best-effort
    per source — a missing table degrades that half to empty, never a 500.

    `store_groups` is ADDITIVE (ruling #5). A tenant can carry two code vocabularies for one store —
    live Luxelink: `Diversey` (storeops.stores) and `LUX-CHI-DIVERSEY` (commcalc.store_mapping), the
    same address — and 19 of that tenant's 39 store options are such duplicates. A picker that offers
    one store twice is a pick-don't-type failure of its own: whichever spelling the operator happens
    to click decides which rows the grant binds. The picker collapses a group to ONE option using
    this map; `stores` itself is unchanged, so every existing consumer is byte-identical."""
    idx = _scope.market_index(sb(), org_id)
    groups = {}
    for code, grp in (idx.get("code_groups") or {}).items():
        if len(grp) > 1:
            groups[code] = sorted(grp)
    return {"markets": idx.get("markets") or [], "stores": idx.get("stores") or [],
            "store_groups": groups, "roster_codes": sorted(idx.get("roster_codes") or set())}


@router.get("/scope-preview")
def scope_preview(role: str = "", email: str = "", org_id: str = ORG_ID,
                        authorization: str = Header(default=""), x_active_org: str = Header(default="")):
    """DIAGNOSTIC: show what a role and/or a specific login actually resolves to, split into the two
    independent questions. Read-only; changes nothing.

      reporting.stores  — whose NUMBERS they may see (the store grant, market grants RESOLVED)
      scheduling.reach  — whom they may put on a shift ('org' = any employee in the tenant)

    This is the surface that answers "I gave the DM 3 markets, why do they see everything?" without
    anyone having to log in as them. Un-granted markets are listed under `unresolved_markets` — that
    is the tell for a market spelled one way on the app_user and another way on the stores.

    GATED: it reports another person's grants, so it is admin-only (super_admin, the 'admin' role, or
    any full-scope role) — the same bar as the /admin/roles page it is built for. Unlike
    /core/markets (a grant OPTION list) this is a grant DISCLOSURE, so it never runs anonymously."""
    client = sb()
    uid = _uid_from_token(authorization)
    caller = _resolve_caller(client, uid, x_active_org) if uid else None
    if not caller:
        raise HTTPException(401, "not authenticated")
    _cp = caller.get("perms") or {}
    if not (caller.get("super_admin") or _cp.get("scope") == "all"
            or (_cp.get("modules") or {}).get("admin")
            or (caller.get("role") or "").lower() == "admin"):
        raise HTTPException(403, "admin only")
    role = (role or "").strip()
    email = (email or "").strip().lower()
    perms, app_user = {}, None
    if email:
        rows = (client.schema("storeops").table("app_users")
                .select("email,full_name,role,employee_id,market,store_code,store_codes")
                .eq("org_id", org_id).eq("email", email).limit(1).execute().data) or []
        app_user = rows[0] if rows else None
        if app_user and not role:
            role = (app_user.get("role") or "").strip()
    if role:
        rr = (client.schema("storeops").table("roles").select("permissions")
              .eq("org_id", org_id).eq("name", role).limit(1).execute().data) or []
        if rr:
            perms = rr[0].get("permissions") or {}
    scope = (perms.get("scope") or "all")
    unit_codes = []
    eid = ((app_user or {}).get("employee_id") or "").strip()
    if eid:
        try:
            unit_codes = sorted({(r.get("store_code") or "").strip() for r in
                                 (client.rpc("org_span_for_manager",
                                             {"p_org_id": org_id, "p_employee_id": eid}).execute().data or [])
                                 if (r.get("store_code") or "").strip()})
        except Exception:
            unit_codes = []
    idx = _scope.market_index(client, org_id)
    granted = [m.strip() for m in str((app_user or {}).get("market") or "").split(",") if m.strip()]
    unresolved = [m for m in granted if not (idx.get("by_market") or {}).get(m.lower())]
    # This page's whole purpose is to answer "what will this login ACTUALLY see", so it may not
    # compute that itself — it DEREFERENCES the one home the reports read (owner 2026-10-05, index
    # §14x). A diagnostic that re-derives the span is worse than no diagnostic: it would keep
    # printing the pin answer after the gate moved to evidence, and an admin would trust it.
    if scope == "all":
        reporting = {"unrestricted": True, "stores": [], "why": "role scope = all stores (company-wide)"}
    else:
        _vp = dict(perms or {})
        _vp["scope"] = scope
        codes, why = _scope.visible_store_codes(
            client, org_id, role_perms=_vp, app_user=app_user, org_unit_codes=unit_codes)
        if codes is None:
            reporting = {"unrestricted": True, "stores": [], "why": why}
        else:
            reporting = {"unrestricted": False, "stores": sorted(codes),
                         "why": f"role scope = {scope} · {why}"}
    # ── GRANT SEPARATION (ruling #6) + OWN STORE (ruling #7) ────────────────────────────────────
    # ADDITIVE fields. `grants` answers "which half of this person's grant produced which stores",
    # so an administrator can see — without logging in as anyone — that a store-scoped manager is
    # actually spanning their whole market, and can then remove ONE half without disturbing the
    # other. `own_store` answers "what does this rep's own-store scope resolve to", which is the
    # only honest way to check ruling #7 from the admin side.
    brk = _scope.login_grant_breakdown(client, org_id, app_user)
    own_store, own_note = [], ""
    if scope == "self":
        # Was the PIN (`self_store_codes` + the roster `home_store`). The owner's 2026-10-05
        # directive says a pin is not an answer to "whose performance may I see", so this reads the
        # same `reporting` answer resolved above rather than keeping a second, staler basis of its
        # own. Kept as a field because the roles page labels it for the self tier specifically.
        own_store = list(reporting.get("stores") or [])
        own_note = reporting.get("why") or ""
    # The employee PICKER bound for this login — resolved by the same helper the picker endpoint
    # uses, so this page can answer "why is my dropdown empty / why can I see 25 people".
    _roster = _scope.roster_keyset(
        client, org_id, role_perms=perms, app_user=app_user,
        employee_home_store=(_scope.employee_home_store(client, org_id, eid) if eid else ""),
        org_unit_codes=unit_codes)
    grants = {
        "market": {"granted": brk["market"]["granted"],
                   "codes": sorted(brk["market"]["codes"]),
                   "unresolved": brk["market"]["unresolved"],
                   "per_market": {m: sorted(c) for m, c in brk["market"]["resolved"].items()}},
        "store": {"granted": brk["store"]["granted"],
                  "codes": sorted(brk["store"]["codes"]),
                  "unresolved": brk["store"]["unresolved"]},
        "market_widens_beyond_store_scope": bool(
            scope in ("store", "self") and brk["market"]["codes"]),
        "own_store": own_store, "own_store_why": own_note,
    }
    return {
        "role": role or None, "email": email or None, "scope": scope,
        "granted_markets": granted, "unresolved_markets": unresolved,
        "org_unit_stores": unit_codes,
        "pinned_stores": sorted({c for c in ([(app_user or {}).get("store_code")] +
                                             list((app_user or {}).get("store_codes") or []))
                                 if c and str(c).strip()}),
        "grants": grants,
        "reporting": reporting,
        "scheduling": {"reach": _scope.scheduling_reach(perms),
                       "roster_span_exempt": _scope.roster_span_exempt(perms),
                       "roster_reach": _scope.roster_reach(perms),
                       # The resolved picker bound, so a "nobody in my dropdown" report is
                       # answerable from this page instead of by reading the span by hand. Mirrors
                       # exactly what GET /storeops/employees?all_company=true will do for this
                       # login — including the degrade-to-full-roster case, which names itself.
                       "roster_stores": (lambda kw: ("(everyone)" if kw[0] is None
                                                     else sorted(kw[0])))(_roster),
                       "roster_why": _roster[1],
                       "why": ("'org' — may pick ANY employee in the tenant when scheduling "
                               "(reporting stays limited to the stores above)"
                               if _scope.roster_span_exempt(perms)
                               else "'span' — roster limited to the reporting stores above")},
        "org_markets": idx.get("markets") or [],
    }


# ── GRANT WRITE BOUNDARY (owner ruling #5, 2026-08-08) ──────────────────────────────────────────
# "clean the bad vlaues and make it drop down with option to select many instead of free text".
#
# The picker is the UX half; THIS is the half that makes it stick. A grant value is a permission, and
# the UI is not the boundary — a stale tab, an employee-sheet upload or a curl can post anything, and
# whatever it posts becomes somebody's access. Every store/market value written to
# `storeops.app_users` now resolves against the tenant's REAL roster (code, Store-Matching synonym or
# address, in that order) and is stored in its canonical spelling. A value that names no real store
# is REJECTED with the closest real options, never silently kept — that is exactly how
# `3738 26th Street`, `3248 Lawarance`, `3560 Norstand Ave`, `B - 2612` and `Floating` got in.
def _normalize_grant_write(client, org_id: str, body: dict, *, strict: bool = True) -> dict:
    """-> {"market", "store_code", "store_codes", "rejected"[]}. `strict` raises 400 on a rejected
    value (interactive path); the bulk path collects the error per row instead."""
    norm = _scope.normalize_grants(
        client, org_id,
        market=body.get("market") if "market" in body else None,
        store_code=body.get("store_code") if "store_code" in body else None,
        store_codes=body.get("store_codes") if "store_codes" in body else None)
    if strict and norm["rejected"]:
        opts = _scope.market_index(client, org_id)
        bad = norm["rejected"][0]
        if bad["kind"] == "market":
            near = ", ".join((opts.get("markets") or [])[:8]) or "none configured"
            raise HTTPException(400, f"{bad['value']!r} is not one of this company's markets. "
                                     f"Pick from: {near}")
        near = ", ".join(sorted({str(s.get("store_code")) for s in (opts.get("stores") or [])
                                 if s.get("store_code")})[:8]) or "none configured"
        raise HTTPException(400, f"{bad['value']!r} is not one of this company's stores. "
                                 f"Pick a store from the list (e.g. {near}).")
    return norm


@router.post("/users/assign")
def assign_role(body: dict, org_id: str = ORG_ID, authorization: str = Header(default=""),
                      x_active_org: str = Header(default="")):
    """Upsert a core.users row (assign role + scope). Keyed on (org_id, email). Does NOT create
    the auth login — call /users/create-login (or bulk-provision) for that.

    Store/market grants are normalised + validated here (ruling #5) — see _normalize_grant_write."""
    _require_setting(authorization, x_active_org, "security")
    email = (body.get("email") or "").strip().lower()
    if not email:
        raise HTTPException(400, "email required")
    role = (body.get("role") or "").strip()
    client = sb()
    cur = client.schema("storeops").table("app_users").select("*").eq("org_id", org_id) \
        .eq("email", email).limit(1).execute().data or []
    grant = _normalize_grant_write(client, org_id, body)
    full_name = body.get("full_name") or (cur[0].get("full_name") if cur else None)
    # Propagate to the Employee roster so the person is editable in the Employee list too — BEFORE the
    # login row is written, because it is also what answers "which person is this" (§CORE-07). The
    # Roles grid sends `employee_id`; the add-a-person form does not, and a login with none is nobody
    # (empty Schedule, `closer_no_name` on a closing), so the helper's answer fills it in.
    _made, linked_eid = _ensure_employee(client, org_id, email, full_name, grant["store_code"])
    row = {
        "org_id": org_id, "email": email,
        "full_name": full_name,
        "role": role or (cur[0].get("role") if cur else "sales_rep"),
        "market": grant["market"],
        "store_code": grant["store_code"],
        "store_codes": grant["store_codes"],
        "employee_id": _app_user_identity.link_employee_id(
            request_id=body.get("employee_id"),
            stored_id=(cur[0].get("employee_id") if cur else None),
            roster_id=linked_eid),
        "is_active": body.get("is_active", True if not cur else cur[0].get("is_active")),
    }
    if cur:
        # §CORE-12: this row may be the CALLER'S OWN. A write that leaves its author unable to make
        # the same write again is a one-way door (the Vzone instance, owner 2026-10-16) — refused.
        _refuse_self_lockout(client, authorization, [org_id],
                             row_changes={cur[0]["id"]: {"role": row["role"],
                                                         "is_active": row["is_active"]}},
                             detail="role %s" % (row["role"] or "none"))
        res = client.schema("storeops").table("app_users").update(row).eq("id", cur[0]["id"]).execute()
    else:
        res = client.schema("storeops").table("app_users").insert(row).execute()
    return (res.data or [{}])[0]


class BulkAssignIn(LaxModel):
    users: Any = None


@router.post("/users/bulk-assign")
def bulk_assign(body: BulkAssignIn, org_id: str = ORG_ID, authorization: str = Header(default=""),
                x_active_org: str = Header(default="")):
    """Bulk upsert app_users (assign roles) from a list — powers the employee-sheet upload and
    the multi-add form. Body: {users:[{email, full_name, role, market, store_code}]}. Does NOT
    create logins (call /users/bulk-provision or per-row create-login after). Role names are
    validated against storeops.roles; bad rows are reported, the rest still apply."""
    _require_setting(authorization, x_active_org, "security")
    users = body.users
    if not isinstance(users, list) or not users:
        raise HTTPException(400, "users[] required")
    client = sb()
    valid = {r["name"] for r in (client.schema("storeops").table("roles")
             .select("name").eq("org_id", org_id).execute().data or [])}
    _existing_emp = client.schema("storeops").table("employees").select("email") \
        .eq("org_id", org_id).execute().data or []
    emp_emails = {(e.get("email") or "").lower() for e in _existing_emp if e.get("email")}
    assigned, errors = 0, []
    for i, u in enumerate(users):
        email = (u.get("email") or "").strip().lower()
        role = (u.get("role") or "").strip()
        if not email or "@" not in email:
            errors.append({"row": i + 1, "email": email, "error": "missing/invalid email"})
            continue
        if role and role not in valid:
            errors.append({"row": i + 1, "email": email, "error": f"unknown role '{role}'"})
            continue
        # Same grant boundary as the interactive path (ruling #5). NON-strict: an unresolvable
        # store/market fails ITS OWN row with a readable reason and the rest of the sheet still
        # applies — a spreadsheet upload is exactly how a hand-typed store name used to become a
        # permission for the whole roster at once.
        grant = _normalize_grant_write(client, org_id, u, strict=False)
        if grant["rejected"]:
            bad = "; ".join(f"{r['kind']} {r['value']!r} is not in this company's roster"
                            for r in grant["rejected"][:3])
            errors.append({"row": i + 1, "email": email, "error": bad})
            continue
        row = {
            "org_id": org_id, "email": email,
            "full_name": (u.get("full_name") or None),
            "role": role or "sales_rep",
            "market": grant["market"],
            "store_code": grant["store_code"],
            "is_active": True,
        }
        try:
            cur = client.schema("storeops").table("app_users").select("id,employee_id") \
                .eq("org_id", org_id).eq("email", email).limit(1).execute().data or []
            # Same link as /users/assign (§CORE-07): a spreadsheet carries no employee_id, and without
            # one every uploaded rep gets an empty Schedule. Resolved before the write, from the one
            # helper that already puts them on the roster.
            _made, linked_eid = _ensure_employee(client, org_id, email, row["full_name"],
                                                 row["store_code"], emp_emails)
            row["employee_id"] = _app_user_identity.link_employee_id(
                request_id=u.get("employee_id"),
                stored_id=(cur[0].get("employee_id") if cur else None),
                roster_id=linked_eid)
            # §CORE-12, the same door as the interactive path: a spreadsheet naming the uploader's
            # own row demotes them just as thoroughly. NON-raising — the row fails, the sheet applies.
            if cur:
                _locked = _refuse_self_lockout(
                    client, authorization, [org_id],
                    row_changes={cur[0]["id"]: {"role": row["role"], "is_active": row["is_active"]}},
                    detail="role %s" % (row["role"] or "none"), raising=False)
                if _locked:
                    errors.append({"row": i + 1, "email": email, "error": _locked})
                    continue
                client.schema("storeops").table("app_users").update(row).eq("id", cur[0]["id"]).execute()
            else:
                client.schema("storeops").table("app_users").insert(row).execute()
            assigned += 1
        except Exception as e:
            errors.append({"row": i + 1, "email": email, "error": str(e)})
    return {"assigned": assigned, "errors": errors, "total": len(users)}


def _find_auth_user_by_email(admin, email):
    """Look up an existing Supabase Auth user id by email. PAGINATES — GoTrue's list_users() returns
    only ONE page (~50 users), so an unpaginated scan missed anyone beyond page 1 once the org had
    >50 logins, breaking relink/reset/provision with 'already registered'. Robust to server per_page
    caps: it treats a short page (fewer rows than page 1) as the last page."""
    email = (email or "").strip().lower()
    if not email:
        return None

    def _match(users):
        for u in users:
            ue = getattr(u, "email", None) or (u.get("email") if isinstance(u, dict) else None)
            if ue and ue.lower() == email:
                return getattr(u, "id", None) or (u.get("id") if isinstance(u, dict) else None)
        return None

    try:
        page, size = 1, None
        while page <= 200:                       # up to 200 pages of headroom
            resp = admin.auth.admin.list_users(page=page, per_page=1000)
            users = resp if isinstance(resp, list) else (getattr(resp, "users", None) or [])
            if not users:
                break
            hit = _match(users)
            if hit:
                return hit
            if size is None:
                size = len(users)                # server's effective page size (may cap below 1000)
            if len(users) < size:                # short page ⇒ last page
                break
            page += 1
        return None
    except TypeError:
        # older client without page/per_page kwargs → single page only (pre-existing behavior)
        try:
            resp = admin.auth.admin.list_users()
            users = resp if isinstance(resp, list) else (getattr(resp, "users", None) or [])
            return _match(users)
        except Exception:
            return None
    except Exception:
        return None


def _create_or_link_auth(admin, email, temp_pw):
    """Create a Supabase Auth account (email confirmed) for `email`, or link the existing one.
    Returns (auth_id, created_bool, error_or_None)."""
    try:
        resp = admin.auth.admin.create_user({
            "email": email, "password": temp_pw, "email_confirm": True,
        })
        user = getattr(resp, "user", None) or resp
        auth_id = getattr(user, "id", None) or (user.get("id") if isinstance(user, dict) else None)
        if auth_id:
            return auth_id, True, None
        return None, False, "no id returned"
    except Exception as e:
        # already registered → find it and (re)set the temp password
        existing = _find_auth_user_by_email(admin, email)
        if existing:
            try:
                admin.auth.admin.update_user_by_id(existing, {"password": temp_pw})
            except Exception:
                pass
            return existing, False, None
        return None, False, str(e)[:200]


def _alias_email(email: str, slug: str, n: int = 0) -> str:
    """A tenant-distinct login alias via plus-addressing: local+slug@domain (reaches the same inbox,
    but is a SEPARATE login/auth account). n>0 disambiguates a collision."""
    local, _, domain = (email or "").partition("@")
    tag = re.sub(r"[^a-z0-9]+", "", (slug or "t").lower())[:20] or "t"
    return f"{local}+{tag if n == 0 else f'{tag}{n}'}@{domain}"


# ── Consent-based account linking (platform-core-11) ──────────────────────────────────────────────
# When an admin provisions an email that ALREADY has a MetricsPro login in another tenant we must NOT
# (a) create a second login, (b) mint a mig-088 alias, or (c) silently bind a shared membership (the
# wave-4 default). Instead we enter a PENDING-CONNECTION state and the create-login response is made
# BYTE-IDENTICAL to a brand-new email (anti-enumeration). The user resolves it themselves on next
# sign-in: CONNECT the tenant onto their existing login (mig 706 shared membership → the switcher
# applies) or DISABLE the old login and take a fresh one. Fresh emails keep today's direct-create path.
class PendingConnectionRequired(Exception):
    """Raised inside _provision_login when the email already has a MetricsPro login in ANOTHER tenant
    and separate_login was not requested. create_login catches it and records a pending invite
    instead of minting/binding anything — zero side effects on the existing account."""


def _email_login_state(client, email, org_id):
    """Read-only (NO side effects): does this email already have a bound login here / elsewhere?
    Returns (member_here, member_elsewhere). DB-first (indexed email lookup) → constant-ish time
    regardless of existence, so it is not a timing oracle, and — unlike _create_or_link_auth — it
    never touches the Supabase auth account (which would reset the existing user's password)."""
    email = (email or "").strip().lower()
    if not email:
        return (False, False)
    rows = (client.schema("storeops").table("app_users").select("org_id,auth_id")
            .eq("email", email).execute().data) or []
    member_here = any(r.get("auth_id") and r.get("org_id") == org_id for r in rows)
    member_elsewhere = any(r.get("auth_id") and r.get("org_id") != org_id for r in rows)
    return (member_here, member_elsewhere)


def _provision_decision(*, member_here, member_elsewhere, separate_login):
    """PURE decision for what create-login should do (unit-proven in prove_account_linking.py):
      'reset'   — email already has a login in THIS tenant → just (re)set its password.
      'fresh'   — email has no login anywhere → mint a new account + bind (today's direct path).
      'alias'   — email has a login elsewhere AND separate_login=True → mint a mig-088 tenant alias.
      'pending' — email has a login elsewhere, default → record a consent invite, mint/bind NOTHING.
    The enumeration-sensitive pair is fresh vs pending (both separate_login=False, differing only by
    member_elsewhere): create_login returns a byte-identical response shape for both."""
    if member_here:
        return "reset"
    if not member_elsewhere:
        return "fresh"
    if separate_login:
        return "alias"
    return "pending"


def _mint_tenant_alias(client, admin, cur_row, org_id, email, temp_pw):
    """Mint a distinct tenant-aliased login (local+slug@domain) and bind it to cur_row — the mig-088
    isolated per-tenant credential. The explicit escape hatch (separate_login=True) AND the fresh
    login the DISABLE flow hands out. Returns (alias_email, auth_id, created, aliased=True, shared=False)."""
    ten = (client.schema("storeops").table("tenants").select("slug,name").eq("org_id", org_id)
           .limit(1).execute().data) or [{}]
    slug = (ten[0].get("slug") or ten[0].get("name") or "t")
    for n in range(0, 25):
        alias = _alias_email(email, slug, n)
        a_id, a_created, a_err = _create_or_link_auth(admin, alias, temp_pw)
        if not a_id:
            continue
        other = (client.schema("storeops").table("app_users").select("id").eq("auth_id", a_id)
                 .neq("org_id", org_id).limit(1).execute().data) or []
        if other:
            continue  # alias already belongs to yet another org — try the next suffix
        client.schema("storeops").table("app_users").update(
            {"email": alias, "auth_id": a_id, "must_reset_password": True}).eq("id", cur_row["id"]).execute()
        return alias, a_id, a_created, True, False
    raise HTTPException(409, "could not mint a distinct login for this tenant — try a different email")


def _provision_login(client, admin, cur_row, org_id, email, temp_pw, separate_login=False):
    """Bind an auth login to this tenant's app_users row. Returns
    (login_email, auth_id, created, aliased, shared).

    Consent-based (platform-core-11): if the email already has a login in a DIFFERENT tenant and
    separate_login is not set, raise PendingConnectionRequired — create_login records a consent
    invite; the user CONNECTs or DISABLEs on their own next sign-in. NO second login, NO alias, NO
    silent shared bind (the rejected wave-4 default). separate_login=True keeps the mig-088 alias
    escape hatch (isolated per-tenant credential). Fresh emails keep today's direct-create path."""
    email = (email or "").strip().lower()
    member_here, member_elsewhere = _email_login_state(client, email, org_id)
    decision = _provision_decision(member_here=member_here, member_elsewhere=member_elsewhere,
                                   separate_login=separate_login)
    if decision == "pending":
        raise PendingConnectionRequired()
    if decision in ("fresh", "reset"):
        # fresh → create_user mints a new account; reset → _create_or_link_auth finds the existing
        # IN-TENANT account and resets its password (the "Reset pw" button). Both bind cur_row.
        auth_id, created, err = _create_or_link_auth(admin, email, temp_pw)
        if not auth_id:
            raise HTTPException(500, f"could not create login: {err}")
        client.schema("storeops").table("app_users").update(
            {"auth_id": auth_id, "must_reset_password": True}).eq("id", cur_row["id"]).execute()
        return email, auth_id, created, False, False
    # decision == "alias": explicit separate_login escape hatch.
    return _mint_tenant_alias(client, admin, cur_row, org_id, email, temp_pw)


def _login_ready_response(email, access_code):
    """The UNIFORM create-login response. Fresh, reset AND pending all return this identical shape and
    message, so the admin cannot tell whether the email already exists in another tenant (the access
    code is a new temp password for fresh/reset, a connect token for pending — indistinguishable).
    `temp_password` is kept = access_code for back-compat with the existing Roles & Access UI."""
    return {"email": email, "access_code": access_code, "temp_password": access_code,
            "status": "login_ready", "aliased": False, "shared": False,
            "note": ("Access has been set up for this person — hand them the access code. When they "
                     "sign in: if they're new to MetricsPro they'll use it to set their password; if "
                     "they already use MetricsPro, they sign in with their existing password and "
                     "confirm connecting this company. The code confirms it's really them.")}


def _audit_auth_event(client, event, *, email=None, auth_id=None, org_id=None, actor=None, detail=None):
    """Best-effort identity-level audit into core.auth_event. NEVER raises (mig 707 may be un-run)."""
    try:
        client.schema("core").table("auth_event").insert({
            "event": event, "email": ((email or "").strip().lower() or None),
            "auth_id": auth_id, "org_id": org_id, "actor": actor, "detail": detail,
        }).execute()
    except Exception:
        pass


def _create_pending_invite(client, org_id, email, invited_by=None, role=None):
    """Record (or refresh) a pending account-link invite for (email, this tenant). Returns the connect
    token (the access code). Refreshes any prior pending invite so the newest code wins. Raises 500
    only if the invite table is unavailable (mig 707 un-run) — so create-login degrades LOUDLY there
    rather than silently binding a shared membership (the rejected behaviour)."""
    email = (email or "").strip().lower()
    code = "Cx" + secrets.token_urlsafe(9)
    now = datetime.now(timezone.utc)
    row = {"org_id": org_id, "email": email, "connect_token": code,
           "invited_by": (invited_by or None), "role": role, "status": "pending",
           "created_at": now.isoformat(), "expires_at": (now + timedelta(days=30)).isoformat()}
    try:
        client.schema("core").table("account_link_invite").update({"status": "revoked"}) \
            .eq("org_id", org_id).eq("email", email).eq("status", "pending").execute()
        client.schema("core").table("account_link_invite").insert(row).execute()
    except Exception as e:
        # Loud degrade, but MASKED: the client gets a generic ref (item 5b); the real cause (e.g. mig 707
        # un-run) lands in failure_log so an admin can diagnose without exposing internals.
        raise _masked_500(client, org_id, "core.create_pending_invite (mig 707?)", e)
    _audit_auth_event(client, "invite_created", email=email, org_id=org_id,
                      actor=(f"admin:{invited_by}" if invited_by else "admin"), detail={"role": role})
    return code


def _find_pending_invite(client, email, org_id, code=None):
    """The live (pending, unexpired) invite for (email, org), optionally requiring a matching code."""
    email = (email or "").strip().lower()
    try:
        rows = (client.schema("core").table("account_link_invite").select("*")
                .eq("email", email).eq("org_id", org_id).eq("status", "pending").execute().data) or []
    except Exception:
        return None
    now = datetime.now(timezone.utc)
    for r in rows:
        exp = r.get("expires_at")
        try:
            if exp and datetime.fromisoformat(str(exp).replace("Z", "+00:00")) < now:
                continue
        except Exception:
            pass
        if code is not None and (r.get("connect_token") or "") != code:
            continue
        return r
    return None


def _resolve_invite(client, inv, status, auth_id):
    try:
        client.schema("core").table("account_link_invite").update(
            {"status": status, "resolved_auth_id": auth_id,
             "resolved_at": datetime.now(timezone.utc).isoformat()}).eq("id", inv["id"]).execute()
    except Exception:
        pass


def _email_for_uid(client, uid):
    """The authenticated login's own email — from its app_users row, else the Supabase auth account."""
    rows = (client.schema("storeops").table("app_users").select("email")
            .eq("auth_id", uid).order("email").limit(1).execute().data) or []
    if rows and rows[0].get("email"):
        return (rows[0]["email"] or "").strip().lower()
    try:
        resp = get_supabase_admin().auth.admin.get_user_by_id(uid)
        user = getattr(resp, "user", None) or resp
        em = getattr(user, "email", None) or (user.get("email") if isinstance(user, dict) else None)
        return (em or "").strip().lower() or None
    except Exception:
        return None


def _set_auth_ban(admin, auth_id, banned):
    """Ban (disable) or un-ban a Supabase Auth account. DISABLE semantics: a banned account's token
    stops verifying, so the tenant middleware rejects it (its _resolve_identity fails → 401) —
    enforcement at the auth boundary the middleware already runs, so NO tenant_middleware.py change is
    needed. Returns True on success. ban_duration '876000h' ≈ 100y (indefinite); 'none' un-bans."""
    try:
        admin.auth.admin.update_user_by_id(auth_id, {"ban_duration": ("876000h" if banned else "none")})
        return True
    except Exception:
        return False


async def _deliver_access_code(client, org_id, email, code, *, record_on_invite=False):
    """EMAIL the access/invite code to the invitee via the notify Resend path (item 1a). NEVER raises —
    a send failure degrades to a visible {'delivery_status':'failed'} state, so create-login/invite
    creation still succeeds. When record_on_invite, persists the outcome + resend accounting onto the
    pending invite row (mig 712 columns; best-effort)."""
    tname = None
    try:
        t = _tenant_row(client, org_id) or {}
        tname = t.get("name")
    except Exception:
        tname = None
    ok, channel, err = await _anotify.send_invite_email(email, code, tname or "MetricsPro", org_id=org_id)
    status = "sent" if ok else "failed"
    if record_on_invite:
        try:
            client.schema("core").table("account_link_invite").update({
                "delivery_channel": channel, "delivery_status": status,
                "delivery_error": err, "delivered_at": (datetime.now(timezone.utc).isoformat() if ok else None),
                "last_sent_at": datetime.now(timezone.utc).isoformat(),
            }).eq("org_id", org_id).eq("email", email).eq("status", "pending").execute()
        except Exception:
            pass  # mig 712 un-run → outcome still returned in the response + audited below
    _audit_auth_event(client, ("invite_sent" if ok else "invite_send_failed"),
                      email=email, org_id=org_id, actor="system",
                      detail={"channel": channel, "status": status, "error": err})
    return {"delivery_status": status, "delivery_channel": channel, "delivery_error": err}


@router.post("/users/create-login")
async def create_login(body: dict, org_id: str = ORG_ID, authorization: str = Header(default=""),
                       x_active_org: str = Header(default="")):
    """Create (or relink) the Supabase Auth account for ONE assigned user and store auth_id. Returns
    an ACCESS CODE to hand out (user resets on first login). Consent-based (platform-core-11): if the
    email ALREADY has a MetricsPro login in another tenant, NO second login / alias / shared bind is
    minted — a pending account-link invite is recorded and the response is BYTE-IDENTICAL to a
    brand-new email (the admin can't learn the email exists elsewhere). The user then CONNECTs or
    DISABLEs on their own next sign-in. Pass {separate_login:true} to force a distinct tenant-aliased
    login (the isolated-per-tenant escape hatch, e.g. kiosk clock-punching reps)."""
    _require_setting(authorization, x_active_org, "security")
    email = (body.get("email") or "").strip().lower()
    if not email:
        raise HTTPException(400, "email required")
    client = sb()
    cur = client.schema("storeops").table("app_users").select("*").eq("org_id", org_id) \
        .eq("email", email).limit(1).execute().data or []
    if not cur:
        raise HTTPException(400, "assign a role to this email first (/users/assign)")
    admin = get_supabase_admin()
    chosen_pw = (body.get("temp_password") or "").strip()
    if chosen_pw:
        validate_password(client, org_id, chosen_pw)   # an admin-chosen temp pw must pass tenant policy
    temp_pw = chosen_pw or _gen_temp_pw(client, org_id)
    separate_login = bool(body.get("separate_login"))
    try:
        login_email, auth_id, created, aliased, shared = _provision_login(
            client, admin, cur[0], org_id, email, temp_pw, separate_login=separate_login)
    except PendingConnectionRequired:
        # Email already has a login elsewhere → record a consent invite; the access code IS the
        # connect token. Same shape/note as the fresh path below ⇒ no enumeration signal.
        code = _create_pending_invite(client, org_id, email, invited_by=body.get("invited_by"),
                                      role=cur[0].get("role"))
        delivery = await _deliver_access_code(client, org_id, email, code, record_on_invite=True)
        return {**_login_ready_response(email, code), **delivery}
    if aliased:
        # Reached ONLY via explicit {separate_login:true}, so it carries no enumeration signal — the
        # admin already asked for a separate login. Uniform shape + an honest alias note. (Alias reaches
        # the same inbox, so we email the code to the base address.)
        delivery = await _deliver_access_code(client, org_id, email, temp_pw)
        return {**_login_ready_response(login_email, temp_pw), "aliased": True, **delivery,
                "note": (f"A separate, isolated login “{login_email}” was created for this tenant "
                         f"(it reaches the same inbox). Hand out the access code below.")}
    delivery = await _deliver_access_code(client, org_id, email, temp_pw)
    return {**_login_ready_response(email, temp_pw), **delivery}


# ── Account linking — the user resolves a pending invite on their own next sign-in ────────────────
@router.get("/pending-connections")
def pending_connections(authorization: str = Header(default="")):
    """Pending account-link invites addressed to the AUTHENTICATED caller's OWN email. Returns ONLY
    the inviting tenant's name per invite (zero cross-tenant disclosure — never the caller's other
    tenants, never who else an email belongs to). Empty for everyone without an invite, so the vast
    majority of logins never see this. Drives the post-login connect/disable prompt."""
    uid = _uid_from_token(authorization)
    if not uid:
        raise HTTPException(401, "not authenticated")
    return _pending_connections_payload(sb(), uid)


def _pending_connections_payload(client, uid, email=None):
    """Body of GET /pending-connections, shared with /bootstrap (ONE source — never duplicate).
    `email` lets bootstrap pass the login's email straight off its already-fetched membership rows
    (normalized identically to _email_for_uid); when absent the lookup runs exactly as before."""
    email = (email or "").strip().lower() or _email_for_uid(client, uid)
    if not email:
        return {"pending": []}
    try:
        rows = (client.schema("core").table("account_link_invite").select("*")
                .eq("email", email).eq("status", "pending").execute().data) or []
    except Exception:
        return {"pending": []}   # mig 707 un-run → no invites surfaced
    now = datetime.now(timezone.utc)
    out = []
    for r in rows:
        exp = r.get("expires_at")
        try:
            if exp and datetime.fromisoformat(str(exp).replace("Z", "+00:00")) < now:
                continue
        except Exception:
            pass
        org = r.get("org_id")
        tname = "a company"
        try:
            t = _tenant_row(client, org)
            if t and t.get("name"):
                tname = t["name"]
        except Exception:
            pass
        out.append({"org_id": org, "tenant_name": tname, "invited_at": r.get("created_at")})
    return {"pending": out}


class ConnectTenantIn(LaxModel):
    org_id: Any = None
    code: Any = None
    connect_token: Any = None


@router.post("/connect-tenant")
# PLAIN `def`, NOT `async def` (nav-perf discipline). This handler awaits nothing and its body is
# blocking Supabase I/O; declared `async` it ran on the single uvicorn event loop and stalled every
# other in-flight request for its full duration — the shape harness_nav_perf.py exists to prevent.
# FastAPI dispatches a plain `def` handler to a worker thread instead. Added after the original sweep,
# so it was missed by it; pinned now by harness_nav_perf.py B2.
def connect_tenant(body: ConnectTenantIn, authorization: str = Header(default="")):
    """The authenticated user ACCEPTS a pending invite: attach the inviting tenant as a membership on
    their EXISTING login (mig 706 shared model → the top-bar tenant switcher then applies). Requires
    the access code the admin gave them (consent). Idempotent. org_id comes from the BODY (the invite
    target), NOT a query param — the tenant middleware rewrites a query-param org_id to the caller's
    default tenant, which would clobber the target; the body value is validated against the invite."""
    uid = _uid_from_token(authorization)
    if not uid:
        raise HTTPException(401, "not authenticated")
    target_org = (body.org_id or "").strip()
    code = (body.code or body.connect_token or "").strip()
    if not target_org or not code:
        raise HTTPException(400, "org_id and access code required")
    client = sb()
    email = _email_for_uid(client, uid)
    if not email:
        raise HTTPException(400, "no email on this login")
    inv = _find_pending_invite(client, email, target_org, code)
    if not inv:
        raise HTTPException(403, "that access code doesn't match a pending invitation for your account")
    existing = (client.schema("storeops").table("app_users").select("id,auth_id")
                .eq("org_id", target_org).eq("email", email).limit(1).execute().data) or []
    if not existing:
        raise HTTPException(409, "the invitation's account is no longer set up — ask the admin to re-add you")
    row = existing[0]
    if row.get("auth_id") == uid:
        _resolve_invite(client, inv, "accepted", uid)   # idempotent: already connected
        return {"ok": True, "connected": True, "already": True, "org_id": target_org}
    if row.get("auth_id"):
        raise HTTPException(409, "this tenant already has a login for that email")
    try:
        client.schema("storeops").table("app_users").update(
            {"auth_id": uid, "must_reset_password": False}).eq("id", row["id"]).execute()
    except Exception as e:
        raise _masked_500(client, target_org, "core.connect_tenant (mig 706?)", e)
    _resolve_invite(client, inv, "accepted", uid)
    _audit_auth_event(client, "connect", email=email, auth_id=uid, org_id=target_org, actor=f"self:{email}")
    return {"ok": True, "connected": True, "org_id": target_org}


@router.post("/disable-and-switch")
def disable_and_switch(body: ConnectTenantIn, authorization: str = Header(default="")):
    """The authenticated user chooses to DISABLE their existing/old login and take a FRESH, isolated
    login for the inviting tenant instead (the stale-old-account case). Requires the access code.
    Mints the new tenant-aliased login FIRST, then bans the old auth account (Supabase ban → its token
    stops verifying, enforced at the auth boundary the middleware already runs) + marks its app_users
    rows inactive. The disabled login can be reinstated ONLY by a super-admin (policy text returned)."""
    uid = _uid_from_token(authorization)
    if not uid:
        raise HTTPException(401, "not authenticated")
    target_org = (body.org_id or "").strip()
    code = (body.code or body.connect_token or "").strip()
    if not target_org or not code:
        raise HTTPException(400, "org_id and access code required")
    client = sb()
    admin = get_supabase_admin()
    email = _email_for_uid(client, uid)
    if not email:
        raise HTTPException(400, "no email on this login")
    inv = _find_pending_invite(client, email, target_org, code)
    if not inv:
        raise HTTPException(403, "that access code doesn't match a pending invitation for your account")
    target_row = (client.schema("storeops").table("app_users").select("*")
                  .eq("org_id", target_org).eq("email", email).limit(1).execute().data) or []
    if not target_row:
        raise HTTPException(409, "the invitation's account is no longer set up — ask the admin to re-add you")
    # 1) mint the fresh isolated login for the inviting tenant FIRST (email X is held by the old acct
    #    → a tenant alias). If this fails we abort BEFORE disabling anything.
    new_pw = _gen_temp_pw()
    new_email, new_auth, created, aliased, shared = _mint_tenant_alias(
        client, admin, target_row[0], target_org, email, new_pw)
    # 2) disable the OLD login everywhere it is bound.
    _set_auth_ban(admin, uid, True)
    try:
        client.schema("storeops").table("app_users").update({"is_active": False}) \
            .eq("auth_id", uid).execute()
    except Exception:
        pass
    _resolve_invite(client, inv, "disabled_switch", new_auth)
    _audit_auth_event(client, "disable_switch", email=email, auth_id=uid, org_id=target_org,
                      actor=f"self:{email}", detail={"new_login": new_email, "new_auth_id": new_auth})
    return {"ok": True, "disabled": True, "new_login_email": new_email,
            "access_code": new_pw, "temp_password": new_pw,
            "policy": ("Your previous login has been disabled. For security, only a MetricsPro "
                       "super-admin can reinstate it — email support@metricspro.tech or open a "
                       "helpdesk ticket. Sign in with your new login and the access code above.")}


class ReinstateLoginIn(LaxModel):
    email: Any = None
    auth_id: Any = None


@router.post("/reinstate-login")
def reinstate_login(body: ReinstateLoginIn, authorization: str = Header(default="")):
    """Super-admin ONLY: reinstate a login disabled via disable-and-switch (un-ban the auth account +
    re-activate its app_users rows). This is the sole reinstatement path — no tenant-admin or
    self-service (policy). Identify the login by {email} (its real email) or {auth_id}."""
    caller = _require_super_admin(authorization)
    email = (body.email or "").strip().lower()
    auth_id = (body.auth_id or "").strip()
    client = sb()
    admin = get_supabase_admin()
    if not auth_id:
        if not email:
            raise HTTPException(400, "email or auth_id required")
        rows = (client.schema("storeops").table("app_users").select("auth_id")
                .eq("email", email).limit(1).execute().data) or []
        auth_id = (rows[0].get("auth_id") if rows else None) or _find_auth_user_by_email(admin, email)
    if not auth_id:
        raise HTTPException(404, "no login found for that email")
    unbanned = _set_auth_ban(admin, auth_id, False)
    try:
        client.schema("storeops").table("app_users").update({"is_active": True}) \
            .eq("auth_id", auth_id).execute()
    except Exception:
        pass
    _audit_auth_event(client, "reinstate", email=(email or None), auth_id=auth_id,
                      actor=f"super_admin:{(caller or {}).get('email') or ''}")
    return {"ok": True, "reinstated": True, "auth_id": auth_id, "unbanned": unbanned}


# ══════════════════════════════════════════════════════════════════════════════════════════════════
# AUTH HARDENING — endpoints (password policy · self-serve reset · admin-set pw · invite resend/reveal
# · two-factor). Every OTP/2FA event audits via _audit_auth_event; failures degrade to generic states.
# ══════════════════════════════════════════════════════════════════════════════════════════════════

# ── Password policy (RULE TWO: config + admin UI) ──────────────────────────────────────────────────
@router.get("/password-policy/public")
def password_policy_public():
    """PUBLIC: the owner DEFAULT password policy — drives client-side strength hints on UNAUTHENTICATED
    screens (signup / self-serve reset). The tenant's REAL policy (server-enforced) rides on /core/me;
    exposing only the default here avoids any per-email enumeration."""
    return {"policy": dict(_sec.DEFAULT_PASSWORD_POLICY), "hard_max": _sec.HARD_MAX_PASSWORD,
            "special_chars": _sec.SPECIAL_CHARS}


def _normalize_twofa_policy(raw):
    # `default_cc` (OWNER 2026-07-17) is an ADDITIVE key on the existing twofa_policy JSONB (no migration):
    # the tenant's default phone country code, applied to bare 10-digit phone entries. '+1' when
    # absent/invalid. It rides in this dict purely because twofa_policy already exists per-tenant.
    p = {"mode": "off", "channels": ["email"], "required_roles": [],
         "default_cc": _sec.DEFAULT_COUNTRY_CODE}
    if isinstance(raw, dict):
        m = str(raw.get("mode") or "off").lower()
        p["mode"] = m if m in ("off", "optional", "required") else "off"
        ch = raw.get("channels")
        if isinstance(ch, list):
            p["channels"] = [c for c in ch if c in ("email", "whatsapp", "sms")] or ["email"]
        rr = raw.get("required_roles")
        if isinstance(rr, list):
            p["required_roles"] = [str(r) for r in rr if str(r).strip()]
        if "default_cc" in raw:
            p["default_cc"] = _sec.normalize_cc(raw.get("default_cc"))
    return p


def _load_twofa_policy(client, org_id, t=_TENANT_UNFETCHED):
    """`t` lets the login hot path pass its already-fetched tenants row (None = known absent)."""
    try:
        if t is _TENANT_UNFETCHED:
            t = _tenant_row(client, org_id)
        return _normalize_twofa_policy((t or {}).get("twofa_policy"))
    except Exception:
        return _normalize_twofa_policy(None)


def _load_default_cc(client, org_id):
    """The tenant's default phone country code ('+1' fallback). Reads twofa_policy.default_cc (additive
    JSON key). Best-effort — un-run/absent config degrades to '+1'. Never raises."""
    try:
        return _sec.normalize_cc(_load_twofa_policy(client, org_id).get("default_cc"))
    except Exception:
        return _sec.DEFAULT_COUNTRY_CODE


def _twofa_required_for(policy, role, user_opted_in):
    """Does THIS user need 2FA? off→never; required→yes (all, or only required_roles); optional→only if
    the user opted in (twofa_enabled)."""
    mode = policy.get("mode")
    if mode == "off":
        return False
    if mode == "required":
        rr = policy.get("required_roles") or []
        return (not rr) or ((role or "") in rr)
    return bool(user_opted_in)   # optional


def _enforce_self_2fa(client, org_id, uid, role, twofa_enabled, x_2fa_token):
    """Guard the sensitive SELF-service 2FA endpoints (/me/2fa/settings, /me/phone, /me/phone/verify)
    that live UNDER the marker-exempt /core/me prefix, so the middleware 2FA gate never runs on them.
    When 2FA is CURRENTLY required for this user (mode 'required', or 'optional' with them opted-in), a
    valid x-2fa-token is required — else a password-only attacker could disable 2FA or swap in their own
    phone (channel bypass). BOOTSTRAP-SAFE: a user not yet required (optional-not-opted-in / policy off)
    passes through, and the email start/verify path — which mints the FIRST marker — never calls this."""
    policy = _load_twofa_policy(client, org_id)
    if _twofa_required_for(policy, role, twofa_enabled):
        if not _sec.twofa_token_valid_for(x_2fa_token, uid, org_id, _sec.now_ts()):
            raise HTTPException(401, detail={"message": "Two-factor verification required.", "code": "2fa_required"})


@router.get("/security-settings")
def get_security_settings(authorization: str = Header(default=""), x_active_org: str = Header(default="")):
    """The tenant's password + 2FA policy (admin Security Settings UI). Any signed-in user may READ (so
    pages can show the policy); only a 'security'-setting editor may WRITE."""
    uid = _uid_from_token(authorization)
    if not uid:
        raise HTTPException(401, "not authenticated")
    client = sb()
    caller = _resolve_caller(client, uid, x_active_org)
    if not caller:
        raise HTTPException(403, "no tenant for this login")
    org_id = caller["org_id"]
    return {"org_id": org_id,
            "password_policy": _load_password_policy(client, org_id),
            "default_password_policy": dict(_sec.DEFAULT_PASSWORD_POLICY),
            "hard_max": _sec.HARD_MAX_PASSWORD,
            "twofa_policy": _load_twofa_policy(client, org_id),
            "channels_status": _anotify.channels_status(),
            "can_edit": _can_edit_setting(caller, "security")}


class PutSecuritySettingsIn(LaxModel):
    password_policy: Any = None
    twofa_policy: Any = None


@router.put("/security-settings")
def put_security_settings(body: PutSecuritySettingsIn, authorization: str = Header(default=""), x_active_org: str = Header(default="")):
    """Update the tenant password policy and/or 2FA policy. Gated on the 'security' setting permission.
    Values are normalized + clamped (max_length <= 128 hard cap) before persisting."""
    uid = _uid_from_token(authorization)
    if not uid:
        raise HTTPException(401, "not authenticated")
    client = sb()
    caller = _resolve_caller(client, uid, x_active_org)
    if not _can_edit_setting(caller, "security"):
        raise HTTPException(403, "you don't have permission to edit Security settings")
    org_id = caller["org_id"]
    upd = {}
    if "password_policy" in body.model_fields_set:
        upd["password_policy"] = _sec.normalize_policy(body.password_policy)
    if "twofa_policy" in body.model_fields_set:
        upd["twofa_policy"] = _normalize_twofa_policy(body.twofa_policy)
    if not upd:
        raise HTTPException(400, "nothing to update")
    try:
        client.schema("storeops").table("tenants").update(upd).eq("org_id", org_id).execute()
    except Exception:
        raise HTTPException(500, "Could not save — the Security settings migration (709/711) may not be applied yet.")
    _audit_auth_event(client, "security_settings_updated", org_id=org_id,
                      actor=f"admin:{caller.get('role')}", detail={"keys": list(upd.keys())})
    return {"ok": True, **upd}


# ── Authenticated self password change (reroutes the client-side supabase-js set → policy enforced) ──
class SetPasswordIn(LaxModel):
    new_password: str = ""
    password: str = ""


@router.post("/me/set-password")
def set_own_password(body: SetPasswordIn, authorization: str = Header(default=""), x_active_org: str = Header(default="")):
    """The signed-in user sets their OWN password (must-reset first-login screen + normal change). Routed
    through the backend so the tenant password policy CANNOT be bypassed client-side (the old screen
    called supabase.auth.updateUser directly). Validates → sets via the admin API → clears must_reset."""
    uid = _uid_from_token(authorization)
    if not uid:
        raise HTTPException(401, "not authenticated")
    client = sb()
    caller = _resolve_caller(client, uid, x_active_org)
    org_id = (caller or {}).get("org_id") or ORG_ID
    pw = body.new_password or body.password or ""
    validate_password(client, org_id, pw)
    try:
        get_supabase_admin().auth.admin.update_user_by_id(uid, {"password": pw})
    except Exception:
        raise HTTPException(400, "Could not update the password. Please try again.")
    try:
        client.schema("storeops").table("app_users").update(
            {"must_reset_password": False}).eq("auth_id", uid).execute()
    except Exception:
        pass
    _audit_auth_event(client, "password_set", auth_id=uid, org_id=org_id, actor="self")
    return {"ok": True}


# ── Self-serve password reset (PUBLIC — allowlisted in tenant_middleware) ────────────────────────────
def _otp_store_ok(client):
    """A harmless probe: is core.auth_otp reachable? Used to return a UNIFORM 503 (independent of whether
    an account exists) when mig 710 is un-run — so the un-run state is not an enumeration oracle."""
    try:
        client.schema("core").table("auth_otp").select("id").limit(1).execute()
        return True
    except Exception:
        return False


_RESET_GENERIC = {"ok": True, "message": "If this email has an account, a reset code has been sent."}
_UNAVAIL = {"ok": False, "message": "Password reset is temporarily unavailable. Please try again shortly."}


class ForgotPasswordIn(LaxModel):
    email: str = ""


class ResetPasswordIn(LaxModel):
    email: str = ""
    code: str = ""
    new_password: str = ""
    password: str = ""            # legacy alias accepted by the handler


@router.post("/auth/forgot-password")
def forgot_password(body: ForgotPasswordIn, request: Request, background: BackgroundTasks):
    """PUBLIC: request a reset code. ANTI-ENUMERATION — the response is ALWAYS the same generic message
    (and same code path/timing) whether or not the account exists; existence, tenant membership and
    disabled status are NEVER revealed. Sends over email (+ verified WhatsApp phone if on file). The
    email send is dispatched AFTER the response (BackgroundTasks) so the network round-trip isn't an
    inline timing delta for existing accounts."""
    email = (body.email or "").strip().lower()
    client = sb()
    if not _otp_store_ok(client):
        return _UNAVAIL   # uniform for ALL emails (global infra state, not per-email) → no oracle
    if not email or "@" not in email:
        return _RESET_GENERIC
    # equalize work regardless of existence (a constant hash op either way)
    _ = _sec.hash_otp("000000", email)
    try:
        rows = (client.schema("storeops").table("app_users")
                .select("org_id,auth_id,phone,phone_verified").eq("email", email).execute().data) or []
    except Exception:
        rows = []
    live = [r for r in rows if r.get("auth_id")]
    if not live:
        return _RESET_GENERIC   # no account → say the same thing, send nothing
    org_id = live[0].get("org_id")
    phone = next((r.get("phone") for r in live if r.get("phone_verified") and r.get("phone")), None)
    channels = ["email"] + (["whatsapp"] if phone else [])
    try:
        code = _issue_otp(client, email=email, purpose="reset", channel="email", org_id=org_id,
                          dest=_sec.mask_email(email), ip=_client_ip(request))
    except OtpUnavailable:
        return _UNAVAIL
    except HTTPException as he:
        if he.status_code == 429:
            return _RESET_GENERIC   # rate-limited → still generic (never reveal via a 429)
        raise
    # Dispatch the actual send AFTER the response returns → equalizes the inline timing between an
    # existing account (which sends) and a non-existent one (which returns early). A residual, smaller
    # delta remains from the in-request OTP insert; acceptable (documented in the handoff).
    background.add_task(_anotify.send_reset_otp, email, code, channels, phone or "")
    _audit_auth_event(client, "reset_requested", email=email, org_id=org_id, actor="self")
    return _RESET_GENERIC


class LoginPrecheckIn(StrictModel):
    email: str = ""


class LoginRecordIn(StrictModel):
    email: str = ""
    success: bool = False


@router.post("/auth/login-precheck")
def login_precheck(body: LoginPrecheckIn, request: Request):
    """PUBLIC (pre-login): is this email under a soft lockout from repeated failures? The login page
    calls this BEFORE attempting Supabase sign-in. Returns {locked, retry_after, failures}. Never
    reveals whether the account exists — a lock only ever reflects recorded attempts. Fail-open.
    (Login itself goes browser → Supabase directly; this is defense-in-depth + visibility, mig 859.)"""
    email = (body.email or "").strip().lower()
    if not email:
        return {"locked": False}
    from app.core import login_guard
    return login_guard.check(email)


@router.post("/auth/login-record")
def login_record(body: LoginRecordIn, request: Request):
    """PUBLIC (pre-login): record a login attempt {email, success} in the ledger so failed logins are
    visible and the soft lockout can trip. Best-effort; always returns {ok:true}."""
    email = (body.email or "").strip().lower()
    from app.core import login_guard
    login_guard.record(email, _client_ip(request), bool(body.success),
                        request.headers.get("user-agent", ""))
    return {"ok": True}


@router.post("/auth/reset-password")
def reset_password_otp(body: ResetPasswordIn):
    """PUBLIC: complete a reset with {email, code, new_password}. Uniform 'Invalid or expired code.' for
    every failure mode (missing/expired/attempts/wrong) so nothing is revealed. The new password is
    validated against the tenant policy ONLY AFTER a valid code is proven (so policy detail is never a
    pre-code oracle), and the code is consumed ONLY once the password also passes (good UX on a weak pw)."""
    email = (body.email or "").strip().lower()
    code = (body.code or "").strip()
    new_pw = body.new_password or body.password or ""
    if not email or not code or not new_pw:
        raise HTTPException(400, "email, code and a new password are required")
    client = sb()
    if not _otp_store_ok(client):
        raise HTTPException(503, "Password reset is temporarily unavailable. Please try again shortly.")
    # newest live reset OTP for this email
    try:
        otp_rows = (client.schema("core").table("auth_otp").select("*")
                    .eq("email", email).eq("purpose", "reset").is_("consumed_at", "null")
                    .order("created_at", desc=True).limit(1).execute().data) or []
    except Exception:
        raise HTTPException(503, "Password reset is temporarily unavailable. Please try again shortly.")
    row = otp_rows[0] if otp_rows else None
    ok, reason = _sec.otp_verify_decision(row, code, email, _sec.now_ts(), max_attempts=OTP_MAX_ATTEMPTS)
    if not ok:
        if reason == "mismatch" and row:
            try:
                client.schema("core").table("auth_otp").update(
                    {"attempts": int(row.get("attempts") or 0) + 1}).eq("id", row["id"]).execute()
            except Exception:
                pass
        raise HTTPException(400, "Invalid or expired code.")
    # valid code proven → now find the account + enforce the tenant policy on the new password.
    try:
        au = (client.schema("storeops").table("app_users").select("org_id,auth_id")
              .eq("email", email).execute().data) or []
    except Exception:
        au = []
    live = [r for r in au if r.get("auth_id")]
    if not live:
        raise HTTPException(400, "Invalid or expired code.")
    org_id = live[0].get("org_id")
    auth_id = live[0].get("auth_id")
    validate_password(client, org_id, new_pw)   # a policy error here does NOT consume the code (retry-friendly)
    try:
        get_supabase_admin().auth.admin.update_user_by_id(auth_id, {"password": new_pw})
    except Exception:
        raise HTTPException(400, "Could not update the password. Please try again.")
    # consume the code + clear the reset flag
    try:
        client.schema("core").table("auth_otp").update(
            {"consumed_at": datetime.now(timezone.utc).isoformat()}).eq("id", row["id"]).execute()
    except Exception:
        pass
    try:
        client.schema("storeops").table("app_users").update(
            {"must_reset_password": False}).eq("email", email).execute()
    except Exception:
        pass
    _audit_auth_event(client, "password_reset", email=email, auth_id=auth_id, org_id=org_id, actor="self")
    return {"ok": True, "message": "Your password has been updated. You can now sign in."}


# ── Invite RESEND + code REVEAL + admin-assigned password ────────────────────────────────────────────
def _resend_rate_ok(client, email):
    """Server-side resend throttle: <=5 invite sends per email per hour. Best-effort (unavailable → allow
    rather than block the admin)."""
    try:
        since = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
        rows = (client.schema("core").table("auth_event").select("id")
                .eq("email", (email or "").strip().lower())
                .in_("event", ["invite_sent", "invite_send_failed"])
                .gte("created_at", since).execute().data) or []
        return len(rows) < 5
    except Exception:
        return True


class ResendInviteIn(LaxModel):
    email: Any = None


@router.post("/users/resend-invite")
async def resend_invite(body: ResendInviteIn, org_id: str = ORG_ID, authorization: str = Header(default=""),
                        x_active_org: str = Header(default="")):
    """Admin: RESEND the access/invite code for an assigned email in THIS tenant (newest-wins). Refreshes
    a pending account-link invite (new code + expiry) OR re-issues a temp password for a fresh/reset
    login, then re-emails it. Rate-limited (5/hr per email). Anti-enumeration: uniform response shape."""
    uid = _uid_from_token(authorization)
    caller = _resolve_caller(sb(), uid, x_active_org) if uid else None
    if not caller or not (caller.get("super_admin") or (caller.get("role") or "").lower() == "admin"
                          or _can_edit_setting(caller, "security")):
        raise HTTPException(403, "admin only")
    email = (body.email or "").strip().lower()
    if not email:
        raise HTTPException(400, "email required")
    client = sb()
    if not _resend_rate_ok(client, email):
        raise HTTPException(429, "Too many resends for this email in the last hour — please wait.")
    cur = (client.schema("storeops").table("app_users").select("*").eq("org_id", org_id)
           .eq("email", email).limit(1).execute().data) or []
    if not cur:
        raise HTTPException(400, "assign a role to this email first")
    # Footgun guard: a resend that falls into the in-tenant 'reset' path RESETS an active login's
    # password. Refuse when the login is already ACTIVE (bound + has signed in — the SAME logic the
    # roster uses for login_status='active') UNLESS a pending cross-tenant invite exists (the legit
    # resend target). Invited-but-never-signed-in logins (auth_id set, no last_login) still resend.
    pending = _find_pending_invite(client, email, org_id)
    if not pending and cur[0].get("auth_id") and cur[0].get("last_login"):
        raise HTTPException(400, "This login is already active — use Reset pw or Set password to change their credentials.")
    admin = get_supabase_admin()
    temp_pw = _gen_temp_pw(client, org_id)
    try:
        login_email, auth_id, created, aliased, shared = _provision_login(
            client, admin, cur[0], org_id, email, temp_pw)
        code = temp_pw
        record_on_invite = False
    except PendingConnectionRequired:
        code = _create_pending_invite(client, org_id, email,
                                      invited_by=(caller.get("role") or "admin"), role=cur[0].get("role"))
        record_on_invite = True
    # bump resend accounting on the invite row (best-effort: read-then-increment)
    if record_on_invite:
        try:
            existing = (client.schema("core").table("account_link_invite").select("id,resent_count")
                        .eq("org_id", org_id).eq("email", email).eq("status", "pending").limit(1)
                        .execute().data) or []
            if existing:
                client.schema("core").table("account_link_invite").update(
                    {"resent_count": int(existing[0].get("resent_count") or 0) + 1}).eq("id", existing[0]["id"]).execute()
        except Exception:
            pass
    delivery = await _deliver_access_code(client, org_id, email, code, record_on_invite=record_on_invite)
    _audit_auth_event(client, "invite_resent", email=email, org_id=org_id, actor=f"admin:{caller.get('role')}")
    return {"ok": True, "email": email, "access_code": code, "temp_password": code, **delivery}


class RevealCodeIn(LaxModel):
    email: Any = None


@router.post("/users/reveal-code")
def reveal_code(body: RevealCodeIn, org_id: str = ORG_ID, authorization: str = Header(default=""),
                      x_active_org: str = Header(default="")):
    """Reveal the CURRENT active invite/access code for troubleshooting hand-off. Allowed for a
    super-admin OR the tenant's own admin (their own tenant's data — doctrine-compatible; NEVER exposes
    which OTHER tenants an email belongs to). AUDITED (who revealed which invite, when). A fresh
    temp-password login stores no code (passwords aren't retained) → returns code_available:false with a
    hint to use Resend."""
    uid = _uid_from_token(authorization)
    caller = _resolve_caller(sb(), uid, x_active_org) if uid else None
    if not caller or not (caller.get("super_admin") or (caller.get("role") or "").lower() == "admin"
                          or _can_edit_setting(caller, "security")):
        raise HTTPException(403, "admin only")
    email = (body.email or "").strip().lower()
    if not email:
        raise HTTPException(400, "email required")
    client = sb()
    inv = _find_pending_invite(client, email, org_id)   # scoped to THIS tenant only (no cross-tenant peek)
    _audit_auth_event(client, "code_revealed", email=email, org_id=org_id,
                      actor=f"admin:{caller.get('role')}", detail={"found": bool(inv)})
    if not inv:
        return {"email": email, "code_available": False,
                "hint": "No stored access code for this login (temp passwords aren't retained). Use Resend to issue a new code."}
    return {"email": email, "code_available": True, "access_code": inv.get("connect_token"),
            "status": inv.get("status"), "expires_at": inv.get("expires_at"),
            "created_at": inv.get("created_at"), "last_sent_at": inv.get("last_sent_at"),
            "delivery_status": inv.get("delivery_status"), "delivery_error": inv.get("delivery_error"),
            "resent_count": inv.get("resent_count") or 0}


class AdminSetPasswordIn(LaxModel):
    email: Any = None
    password: Any = None
    require_change: Any = True


@router.post("/users/set-password")
async def admin_set_password(body: AdminSetPasswordIn, org_id: str = ORG_ID, authorization: str = Header(default=""),
                             x_active_org: str = Header(default="")):
    """Admin: set a SPECIFIC password for an employee in THIS tenant (generalizes create-login / Reset
    pw — one path, not a fork). Gated on the 'security' setting permission. The password must pass the
    tenant policy (server-enforced). Sets must_reset_password=True by default (toggle require_change).
    For an email that already logs in elsewhere, we CANNOT set their password (consent) → records an
    invite with the same uniform response (anti-enumeration)."""
    uid = _uid_from_token(authorization)
    caller = _resolve_caller(sb(), uid, x_active_org) if uid else None
    if not _can_edit_setting(caller, "security"):
        raise HTTPException(403, "you don't have permission to set passwords (Security setting)")
    email = (body.email or "").strip().lower()
    pw = body.password or ""
    require_change = bool(body.require_change)
    if not email:
        raise HTTPException(400, "email required")
    client = sb()
    validate_password(client, org_id, pw)
    cur = (client.schema("storeops").table("app_users").select("*").eq("org_id", org_id)
           .eq("email", email).limit(1).execute().data) or []
    if not cur:
        raise HTTPException(400, "assign a role to this email first (Roles & Access)")
    admin = get_supabase_admin()
    try:
        login_email, auth_id, created, aliased, shared = _provision_login(
            client, admin, cur[0], org_id, email, pw)
    except PendingConnectionRequired:
        code = _create_pending_invite(client, org_id, email,
                                      invited_by=(caller.get("role") or "admin"), role=cur[0].get("role"))
        delivery = await _deliver_access_code(client, org_id, email, code, record_on_invite=True)
        return {"ok": True, "email": email, "invited": True, **delivery,
                "note": "This person already uses MetricsPro — they were invited to connect this company (their password can't be set for them)."}
    try:
        client.schema("storeops").table("app_users").update(
            {"must_reset_password": require_change}).eq("id", cur[0]["id"]).execute()
    except Exception:
        pass
    _audit_auth_event(client, "password_admin_set", email=email, auth_id=auth_id, org_id=org_id,
                      actor=f"admin:{caller.get('role')}", detail={"require_change": require_change})
    return {"ok": True, "email": email, "require_change": require_change}


# ── Two-factor authentication ─────────────────────────────────────────────────────────────────────────
@router.get("/me/2fa")
def get_2fa_status(authorization: str = Header(default=""), x_active_org: str = Header(default=""),
                         x_2fa_token: str = Header(default="")):
    """The signed-in user's 2FA status for the active tenant: whether it's required, whether THIS session
    is already verified (a valid x-2fa-token), the tenant's allowed channels, the user's phone state."""
    uid = _uid_from_token(authorization)
    if not uid:
        raise HTTPException(401, "not authenticated")
    client = sb()
    u = _pick_membership(_memberships(client, uid), (x_active_org or "").strip() or None)
    if not u:
        return {"required": False, "verified": True}
    org_id = u.get("org_id") or ORG_ID
    policy = _load_twofa_policy(client, org_id)
    required = _twofa_required_for(policy, u.get("role"), u.get("twofa_enabled"))
    verified = _sec.twofa_token_valid_for(x_2fa_token, uid, org_id, _sec.now_ts())
    return {"required": required, "verified": bool(verified), "mode": policy["mode"],
            "tenant_channels": policy["channels"],
            "user_channels": u.get("twofa_channels") or ["email"],
            "phone_on_file": bool(u.get("phone")), "phone_masked": _sec.mask_phone(u.get("phone") or ""),
            "phone_verified": bool(u.get("phone_verified")),
            "channels_status": _anotify.channels_status()}


class Start2FAIn(LaxModel):
    channel: str = ""


class Verify2FAIn(LaxModel):
    code: str = ""
    remember: bool = False
    device_id: str = ""
    label: str = ""


class Set2FASettingsIn(LaxModel):
    enabled: bool = False
    channels: list = []


@router.post("/me/2fa/start")
async def start_2fa(body: Start2FAIn, request: Request, authorization: str = Header(default=""),
                    x_active_org: str = Header(default="")):
    """Issue a 2FA OTP over the chosen channel (email always available; whatsapp only if a verified phone
    is on file). Best-effort delivery; the code row exists regardless so a channel hiccup isn't fatal."""
    uid = _uid_from_token(authorization)
    if not uid:
        raise HTTPException(401, "not authenticated")
    client = sb()
    u = _pick_membership(_memberships(client, uid), (x_active_org or "").strip() or None)
    if not u:
        raise HTTPException(403, "no tenant for this login")
    org_id = u.get("org_id") or ORG_ID
    email = (u.get("email") or _email_for_uid(client, uid) or "").strip().lower()
    policy = _load_twofa_policy(client, org_id)
    want = (body.channel or "").strip().lower()
    channel = want if want in policy["channels"] else policy["channels"][0]
    if channel == "whatsapp" and not (u.get("phone_verified") and u.get("phone")):
        channel = "email"   # no verified phone → fall back to email
    phone = u.get("phone") if channel == "whatsapp" else ""
    dest = _sec.mask_phone(phone or "") if channel == "whatsapp" else _sec.mask_email(email)
    try:
        code = _issue_otp(client, email=email, purpose="2fa", channel=channel, org_id=org_id,
                          auth_id=uid, dest=dest, ip=_client_ip(request))
    except OtpUnavailable:
        raise HTTPException(503, "Two-factor is temporarily unavailable. Please try again shortly.")
    ok, ch, err = await _anotify.send_2fa_otp(email, code, channel, phone=phone or "")
    _audit_auth_event(client, "2fa_sent", email=email, auth_id=uid, org_id=org_id,
                      actor="self", detail={"channel": ch, "ok": ok})
    return {"sent": bool(ok), "channel": ch, "masked_dest": dest,
            "message": (f"A code was sent to {dest}." if ok else
                        "We couldn't send a code on that channel — try another channel.")}


@router.post("/me/2fa/verify")
def verify_2fa(body: Verify2FAIn, authorization: str = Header(default=""), x_active_org: str = Header(default="")):
    """Verify a 2FA code and mint a signed 'verified session' marker (x-2fa-token) the client sends on
    every request. 'remember' → a 30-day device marker; otherwise a 12-hour session marker. Uniform
    'Invalid or expired code.' on any failure."""
    uid = _uid_from_token(authorization)
    if not uid:
        raise HTTPException(401, "not authenticated")
    client = sb()
    u = _pick_membership(_memberships(client, uid), (x_active_org or "").strip() or None)
    if not u:
        raise HTTPException(403, "no tenant for this login")
    org_id = u.get("org_id") or ORG_ID
    email = (u.get("email") or _email_for_uid(client, uid) or "").strip().lower()
    code = (body.code or "").strip()
    ok, reason = _verify_otp(client, email=email, purpose="2fa", code=code)
    if not ok:
        if reason == "unavailable":
            raise HTTPException(503, "Two-factor is temporarily unavailable. Please try again shortly.")
        raise HTTPException(400, "Invalid or expired code.")
    remember = bool(body.remember)
    device = (body.device_id or "").strip() or secrets.token_urlsafe(9)
    ttl = (30 * 86400) if remember else (12 * 3600)
    exp = _sec.now_ts() + ttl
    token = _sec.mint_2fa_token(uid, org_id, device, exp)
    try:
        client.schema("core").table("twofa_device").insert({
            "auth_id": uid, "org_id": org_id, "device_id": device,
            "label": (body.label or None),
            "expires_at": datetime.fromtimestamp(exp, tz=timezone.utc).isoformat()}).execute()
    except Exception:
        pass  # mig 711 un-run → the stateless marker still works; the device audit row is best-effort
    _audit_auth_event(client, "2fa_verified", email=email, auth_id=uid, org_id=org_id,
                      actor="self", detail={"remember": remember})
    return {"ok": True, "token": token, "device_id": device, "remember": remember,
            "expires_at": datetime.fromtimestamp(exp, tz=timezone.utc).isoformat()}


@router.post("/me/2fa/settings")
def set_2fa_settings(body: Set2FASettingsIn, authorization: str = Header(default=""), x_active_org: str = Header(default=""),
                          x_2fa_token: str = Header(default="")):
    """The user turns 2FA on/off for themselves (matters under the 'optional' tenant mode) and picks
    channels. Cannot turn OFF when the tenant policy is 'required'. When 2FA is currently required for
    this user, a valid 2FA marker is required to change these settings (prevents a password-only
    attacker from disabling it)."""
    uid = _uid_from_token(authorization)
    if not uid:
        raise HTTPException(401, "not authenticated")
    client = sb()
    u = _pick_membership(_memberships(client, uid), (x_active_org or "").strip() or None)
    if not u:
        raise HTTPException(403, "no tenant for this login")
    org_id = u.get("org_id") or ORG_ID
    _enforce_self_2fa(client, org_id, uid, u.get("role"), u.get("twofa_enabled"), x_2fa_token)
    policy = _load_twofa_policy(client, org_id)
    enabled = bool(body.enabled)
    if policy["mode"] == "required":
        enabled = True   # can't self-disable a required policy
    channels = [c for c in (body.channels or []) if c in ("email", "whatsapp")] or ["email"]
    try:
        client.schema("storeops").table("app_users").update(
            {"twofa_enabled": enabled, "twofa_channels": channels}).eq("id", u["id"]).execute()
    except Exception:
        raise HTTPException(500, "Could not save — the 2FA migration (711) may not be applied yet.")
    _audit_auth_event(client, "2fa_settings", auth_id=uid, org_id=org_id, actor="self",
                      detail={"enabled": enabled, "channels": channels})
    return {"ok": True, "enabled": enabled, "channels": channels}


class SetPhoneIn(LaxModel):
    phone: Any = None


@router.post("/me/phone")
async def set_phone(body: SetPhoneIn, request: Request, authorization: str = Header(default=""),
                    x_active_org: str = Header(default=""), x_2fa_token: str = Header(default="")):
    """Set/replace the user's phone (unverified) and send a WhatsApp verification code. The phone becomes
    a usable 2FA channel only AFTER it's verified. When 2FA is currently required for this user, a valid
    2FA marker is required — else a password-only attacker could swap in their own number and receive the
    2FA codes (channel bypass)."""
    uid = _uid_from_token(authorization)
    if not uid:
        raise HTTPException(401, "not authenticated")
    client = sb()
    u = _pick_membership(_memberships(client, uid), (x_active_org or "").strip() or None)
    if not u:
        raise HTTPException(403, "no tenant for this login")
    org_id = u.get("org_id") or ORG_ID
    _enforce_self_2fa(client, org_id, uid, u.get("role"), u.get("twofa_enabled"), x_2fa_token)
    email = (u.get("email") or _email_for_uid(client, uid) or "").strip().lower()
    # Auto-correct the country code: a bare 10-digit → tenant default_cc (+1) + digits; an already-CC'd
    # or international number is kept verbatim. Un-normalizable → clear 400 (never silently mangled).
    phone, perr = _sec.normalize_phone(body.phone or "", _load_default_cc(client, org_id))
    if perr or not phone:
        raise HTTPException(400, perr or "Enter a valid phone number (with country code).")
    try:
        client.schema("storeops").table("app_users").update(
            {"phone": phone, "phone_verified": False}).eq("id", u["id"]).execute()
    except Exception:
        raise HTTPException(500, "Could not save the phone — the 2FA migration (711) may not be applied yet.")
    try:
        code = _issue_otp(client, email=email, purpose="phone_verify", channel="whatsapp", org_id=org_id,
                          auth_id=uid, dest=_sec.mask_phone(phone), ip=_client_ip(request))
    except OtpUnavailable:
        raise HTTPException(503, "Phone verification is temporarily unavailable. Please try again shortly.")
    ok, ch, err = await _anotify.send_phone_verify_otp(phone, code)
    _audit_auth_event(client, "phone_verify_sent", auth_id=uid, org_id=org_id, actor="self",
                      detail={"ok": ok})
    return {"sent": bool(ok), "channel": "whatsapp", "masked": _sec.mask_phone(phone),
            "message": ("A verification code was sent by WhatsApp." if ok else
                        "We couldn't send a WhatsApp code — check the number or try email 2FA instead.")}


class VerifyPhoneIn(LaxModel):
    code: Any = None


@router.post("/me/phone/verify")
def verify_phone(body: VerifyPhoneIn, authorization: str = Header(default=""), x_active_org: str = Header(default=""),
                       x_2fa_token: str = Header(default="")):
    """Verify the phone with the WhatsApp code → mark it verified + enable WhatsApp as a 2FA channel. When
    2FA is currently required for this user, a valid 2FA marker is required (same channel-bypass guard as
    /me/phone: a marker-less caller must not be able to promote an attacker-controlled number)."""
    uid = _uid_from_token(authorization)
    if not uid:
        raise HTTPException(401, "not authenticated")
    client = sb()
    u = _pick_membership(_memberships(client, uid), (x_active_org or "").strip() or None)
    if not u:
        raise HTTPException(403, "no tenant for this login")
    org_id = u.get("org_id") or ORG_ID
    _enforce_self_2fa(client, org_id, uid, u.get("role"), u.get("twofa_enabled"), x_2fa_token)
    email = (u.get("email") or _email_for_uid(client, uid) or "").strip().lower()
    ok, reason = _verify_otp(client, email=email, purpose="phone_verify", code=(body.code or "").strip())
    if not ok:
        if reason == "unavailable":
            raise HTTPException(503, "Phone verification is temporarily unavailable. Please try again shortly.")
        raise HTTPException(400, "Invalid or expired code.")
    chans = [c for c in (u.get("twofa_channels") or ["email"]) if c in ("email", "whatsapp")]
    if "whatsapp" not in chans:
        chans.append("whatsapp")
    try:
        client.schema("storeops").table("app_users").update(
            {"phone_verified": True, "twofa_channels": chans}).eq("id", u["id"]).execute()
    except Exception:
        pass
    _audit_auth_event(client, "phone_verified", auth_id=uid, org_id=org_id, actor="self")
    return {"ok": True, "verified": True}


class ResetPasswordIn(LaxModel):
    email: Any = None
    temp_password: Any = None


@router.post("/users/reset-password")
def reset_password(body: ResetPasswordIn, authorization: str = Header(default="")):
    """Super-admin: reset ANY user's password by email, ACROSS ALL TENANTS (not org-scoped, unlike
    /users/create-login). Uses the admin SDK to (re)set the Supabase Auth password and forces a change
    on next login wherever the email has an app_users row. Returns the temp password to hand out. Pass
    {email, temp_password?} — temp_password optional (auto-generated if omitted)."""
    _require_super_admin(authorization)
    email = (body.email or "").strip().lower()
    if not email:
        raise HTTPException(400, "email required")
    admin = get_supabase_admin()
    existing = _find_auth_user_by_email(admin, email)
    if not existing:
        raise HTTPException(404, f"no auth account exists for {email} — create their login first (Roles & Access).")
    chosen = (body.temp_password or "").strip()
    if chosen:
        # Cross-tenant reset (no single org) → enforce the owner DEFAULT policy on an admin-chosen pw.
        perr = _sec.password_errors(_sec.DEFAULT_PASSWORD_POLICY, chosen)
        if perr:
            raise HTTPException(400, " ".join(perr))
    temp_pw = chosen or _gen_temp_pw()
    try:
        admin.auth.admin.update_user_by_id(existing, {"password": temp_pw})
    except Exception as e:
        raise _masked_500(sb(), ORG_ID, "core.reset_password.update_auth", e)
    # Force a reset-on-next-login flag wherever this email is provisioned (any org).
    try:
        sb().schema("storeops").table("app_users").update(
            {"must_reset_password": True}).eq("email", email).execute()
    except Exception:
        pass
    return {"ok": True, "email": email, "temp_password": temp_pw, "auth_id": existing}


class ResetTenantAdminPasswordIn(LaxModel):
    email: Any = None
    temp_password: Any = None


@router.post("/tenants/{org_id}/reset-admin-password")
def reset_tenant_admin_password(org_id: str, body: ResetTenantAdminPasswordIn = None, authorization: str = Header(default="")):
    """Super-admin: reset a TENANT's admin login password (on request from that tenant's admin who
    is locked out). Finds the tenant's admin app_users row(s) that have a provisioned login — the
    common case is exactly one, which is reset directly. If a tenant has MORE than one admin login,
    returns {needs_email, admins:[…]} so the caller re-submits with {email} to pick which. Sets a
    temp password + forces a change on next login. Returns the temp password to hand back. Body is
    optional: {email? (disambiguate), temp_password? (auto-generated if omitted)}."""
    _require_super_admin(authorization)
    body = body or ResetTenantAdminPasswordIn()
    client = sb()
    ten = (client.schema("storeops").table("tenants").select("org_id")
           .eq("org_id", org_id).limit(1).execute().data) or []
    if not ten:
        raise HTTPException(404, "no such tenant")
    admins = (client.schema("storeops").table("app_users").select("*")
              .eq("org_id", org_id).eq("role", "admin").execute().data) or []
    logins = [a for a in admins if a.get("auth_id") and a.get("email")]
    if not logins:
        raise HTTPException(404, "this tenant has no admin login yet — create the tenant admin first (＋ Add a company, or Roles & Access).")
    email = (body.email or "").strip().lower()
    if email:
        target = next((a for a in logins if (a.get("email") or "").lower() == email), None)
        if not target:
            raise HTTPException(404, f"{email} is not an admin login for this tenant")
    elif len(logins) == 1:
        target = logins[0]
    else:
        # more than one admin login — let the caller choose which to reset
        return {"ok": False, "needs_email": True, "tenant": ten[0].get("name"), "org_id": org_id,
                "admins": [{"email": a.get("email"), "full_name": a.get("full_name")} for a in logins]}
    target_email = (target.get("email") or "").strip().lower()
    admin = get_supabase_admin()
    existing = _find_auth_user_by_email(admin, target_email)
    if not existing:
        raise HTTPException(404, f"no auth account exists for {target_email} — create their login first (Roles & Access).")
    chosen = (body.temp_password or "").strip()
    if chosen:
        validate_password(client, org_id, chosen)   # tenant policy for this tenant's admin pw
    temp_pw = chosen or _gen_temp_pw(client, org_id)
    try:
        admin.auth.admin.update_user_by_id(existing, {"password": temp_pw})
    except Exception as e:
        raise _masked_500(sb(), ORG_ID, "core.reset_password.update_auth", e)
    # force reset-on-next-login for THIS tenant's admin row (scoped to org + email)
    try:
        client.schema("storeops").table("app_users").update({"must_reset_password": True}) \
            .eq("org_id", org_id).eq("email", target_email).execute()
    except Exception:
        pass
    return {"ok": True, "tenant": ten[0].get("name"), "org_id": org_id,
            "email": target_email, "temp_password": temp_pw, "auth_id": existing}


class BulkProvisionIn(LaxModel):
    emails: Any = None


@router.post("/users/bulk-provision")
def bulk_provision(body: BulkProvisionIn, org_id: str = ORG_ID, authorization: str = Header(default=""),
                   x_active_org: str = Header(default="")):
    """Create logins for every assigned core.users row that has an email and no auth_id yet
    (optionally limited to body['emails']). Returns the per-user temp passwords to distribute."""
    _require_setting(authorization, x_active_org, "security")
    client = sb()
    rows = client.schema("storeops").table("app_users").select("*").eq("org_id", org_id) \
        .execute().data or []
    want = set((e or "").lower() for e in (body.emails or []))
    admin = get_supabase_admin()
    created, skipped, results = 0, 0, []
    for u in rows:
        email = (u.get("email") or "").strip().lower()
        if not email or u.get("auth_id"):
            skipped += 1
            continue
        if want and email not in want:
            continue
        temp_pw = _gen_temp_pw(client, org_id)
        auth_id, was_new, err = _create_or_link_auth(admin, email, temp_pw)
        if not auth_id:
            results.append({"email": email, "ok": False, "error": err})
            continue
        client.schema("storeops").table("app_users").update(
            {"auth_id": auth_id, "must_reset_password": True}).eq("id", u["id"]).execute()
        created += 1
        results.append({"email": email, "ok": True, "temp_password": temp_pw,
                        "name": u.get("full_name"), "role": u.get("role")})
    return {"created": created, "skipped": skipped, "results": results}


class DeleteUserIn(LaxModel):
    email: Any = None


@router.post("/users/delete")
def delete_user(body: DeleteUserIn, org_id: str = ORG_ID, authorization: str = Header(default=""),
                x_active_org: str = Header(default="")):
    """Hard-delete an app user: remove the storeops.app_users row AND its Supabase Auth account."""
    _require_setting(authorization, x_active_org, "security")
    email = (body.email or "").strip().lower()
    if not email:
        raise HTTPException(400, "email required")
    client = sb()
    rows = client.schema("storeops").table("app_users").select("auth_id") \
        .eq("org_id", org_id).eq("email", email).limit(1).execute().data or []
    auth_id = rows[0].get("auth_id") if rows else None
    client.schema("storeops").table("app_users").delete() \
        .eq("org_id", org_id).eq("email", email).execute()
    auth_deleted = False
    if auth_id:
        try:
            get_supabase_admin().auth.admin.delete_user(auth_id)
            auth_deleted = True
        except Exception:
            pass
    return {"deleted": bool(rows), "auth_deleted": auth_deleted}


class DeactivateUserIn(LaxModel):
    email: Any = None
    is_active: Any = False


@router.post("/users/deactivate")
def deactivate_user(body: DeactivateUserIn, org_id: str = ORG_ID, authorization: str = Header(default=""),
                    x_active_org: str = Header(default="")):
    """Soft-disable an app user (keeps the auth account; flip is_active)."""
    _require_setting(authorization, x_active_org, "security")
    email = (body.email or "").strip().lower()
    if not email:
        raise HTTPException(400, "email required")
    client = sb()
    # §CORE-12: a login switched off cannot sign in to put itself back on — the same one-way door as
    # a demotion, so it is the same guard (acting_caller supplies no role for an inactive row).
    _target = (client.schema("storeops").table("app_users").select("id")
               .eq("org_id", org_id).eq("email", email).execute().data) or []
    if not bool(body.is_active) and _target:
        _refuse_self_lockout(client, authorization, [org_id],
                             row_changes={r["id"]: {"is_active": False} for r in _target},
                             detail="deactivating %s" % email)
    res = client.schema("storeops").table("app_users").update(
        {"is_active": bool(body.is_active)}) \
        .eq("org_id", org_id).eq("email", email).execute()
    return {"updated": len(res.data or [])}


def purge_app_user(org_id, *, email=None, employee_id=None, hard=True, authorization=None):
    """Remove (or deactivate) the login(s) for a person, matched by email AND/OR employee_id.

    Called by employee delete/deactivate from BOTH the StoreOps roster and the Roles & Access
    page, so removing an employee is reflected everywhere instead of leaving the app_users row +
    Supabase Auth account dangling as a "ghost" manual user in Roles (the reported delete-sync bug).
      hard=True  → delete the app_users row(s) + the Supabase Auth account(s).
      hard=False → flip is_active=False (keeps the auth account but blocks access).
    No-op (matched:0) if no email/employee_id or nothing matches."""
    email = (email or "").strip().lower()
    employee_id = (str(employee_id).strip() or None) if employee_id is not None else None
    if not email and not employee_id:
        return {"matched": 0}
    client = get_supabase()
    tbl = lambda: client.schema("storeops").table("app_users")
    found = {}
    try:
        if email:
            for r in (tbl().select("id,auth_id,email,employee_id")
                      .eq("org_id", org_id).eq("email", email).execute().data or []):
                found[r["id"]] = r
        if employee_id:
            for r in (tbl().select("id,auth_id,email,employee_id")
                      .eq("org_id", org_id).eq("employee_id", employee_id).execute().data or []):
                found[r["id"]] = r
    except Exception:
        return {"matched": 0}
    rows = list(found.values())
    if not rows:
        return {"matched": 0}
    # §CORE-12: removing a LOGIN is the bluntest form of the same one-way door — the row that
    # carried the caller's own administrator access is simply gone. Guarded here, in the one home
    # for "remove a login", so every caller that hands over its token is covered at once; a caller
    # that passes none (a cron, a backfill) is unchanged.
    if authorization:
        _refuse_self_lockout(
            client, authorization, [org_id],
            row_changes=({r["id"]: {"is_active": False} for r in rows} if not hard else None),
            row_deletes=([r["id"] for r in rows] if hard else None),
            detail=("deleting" if hard else "deactivating") + " this login")
    if not hard:
        for r in rows:
            tbl().update({"is_active": False}).eq("id", r["id"]).execute()
        return {"matched": len(rows), "deactivated": len(rows)}
    ids = [r["id"] for r in rows]
    tbl().delete().in_("id", ids).execute()
    admin, auth_deleted = None, 0
    for r in rows:
        if r.get("auth_id"):
            try:
                if admin is None:
                    admin = get_supabase_admin()
                admin.auth.admin.delete_user(r["auth_id"])
                auth_deleted += 1
            except Exception:
                pass
    return {"matched": len(rows), "deleted": len(ids), "auth_deleted": auth_deleted}


class PurgeEmployeeIn(LaxModel):
    mode: Any = None
    employee_pk: Any = None
    id: Any = None
    email: Any = None
    employee_id: Any = None


@router.post("/employees/purge")
def purge_employee(body: PurgeEmployeeIn, org_id: str = ORG_ID, authorization: str = Header(default=""),
                   x_active_org: str = Header(default="")):
    """Delete or deactivate a person from BOTH the StoreOps roster and the Roles module in one
    call (the Roles & Access remove action). Identify by employee_pk (storeops.employees.id) for
    a real employee, or by email/employee_id for a manually-added Roles user (which has no
    employees row). mode='delete' hard-removes the employees row + login + Supabase Auth account;
    mode='deactivate' flips both is_active=False and revokes access (keeps the auth account)."""
    _require_setting(authorization, x_active_org, "security")
    mode = (body.mode or "delete").strip().lower()
    hard = mode != "deactivate"
    emp_pk = body.employee_pk if "employee_pk" in body.model_fields_set else body.id
    email = (body.email or "").strip().lower()
    employee_id = body.employee_id
    client = sb()
    name = None
    # Synthetic negative ids are Roles-only manual users (no employees row) — skip the roster op.
    synthetic = False
    try:
        synthetic = int(str(emp_pk)) < 0
    except (TypeError, ValueError):
        synthetic = False
    if emp_pk not in (None, "") and not synthetic:
        rows = client.schema("storeops").table("employees").select("id,name,email,employee_id") \
            .eq("org_id", org_id).eq("id", str(emp_pk)).limit(1).execute().data or []
        if rows:
            name = rows[0].get("name")
            email = email or (rows[0].get("email") or "").lower()
            employee_id = employee_id or rows[0].get("employee_id")
            if hard:
                client.schema("storeops").table("employees").delete().eq("id", str(emp_pk)).execute()
            else:
                client.schema("storeops").table("employees").update({"is_active": False}) \
                    .eq("id", str(emp_pk)).execute()
    login = purge_app_user(org_id, email=email, employee_id=employee_id, hard=hard,
                           authorization=authorization)
    return {"ok": True, "mode": mode, "name": name, "login": login}


# ── Employee Dashboard (role-gated widgets) ───────────────────────────────────
# The dashboard's own widgets. `device_history` was REMOVED 2026-11-27 (owner: *"device history look
# up is not rwequired ont eh portal but the bar code resue is"*): the lookup it switched on asks
# `GET /commcalc/device-history`, a route `core/rep_surface` does not grant a confined employee, so on
# the kiosk it was a search box that answers 403. A toggle for a widget that no longer renders would
# be worse than no toggle, so the key goes with it; the screen keeps its one home at
# `/commcalc/device-history` for the roles whose nav allows it. Index §CORE-33.4.
# `trade_in_returns` added 2026-12-07 (owner: *"update the employee dashboard with the required
# phones they need to send back as per teh due date or teh fololwig friday if tehre is no due
# date"*). Index §COMMCALC-105. It is a widget like any other, so an admin can switch it off per
# role — but it is ON by default, because a device nobody is reminded about is a chargeback.
EMP_WIDGETS = ["schedule", "timeoff", "hours", "commission", "targets",
               "report_card", "commission_tracking", "flags", "chargebacks", "phone_priority",
               "trade_in_returns"]


def _emp_period(period):
    import calendar as _cal
    if period:
        return period
    n = datetime.now(timezone.utc)
    return f"{_cal.month_name[n.month]} {n.year}"


def _emp_period_variants(period):
    """Both spellings of a month-period ('July 2026' and '2026-07') so the dashboard's exact-match
    queries hit the data no matter which way it was stored (the recurring period-spelling gotcha) —
    important now the dashboard has a month picker."""
    import calendar as _cal
    p = str(period or "").strip()
    out = {p}
    try:
        names = {m.lower(): i for i, m in enumerate(_cal.month_name) if m}
        if len(p) >= 7 and p[:4].isdigit() and p[4] == "-" and p[5:7].isdigit():
            mo, yr = int(p[5:7]), int(p[:4])
        else:
            parts = p.split()
            mo, yr = names[parts[0].lower()], int(parts[1])
        out.add(f"{_cal.month_name[mo]} {yr}")
        out.add(f"{yr}-{mo:02d}")
    except Exception:
        pass
    return [x for x in out if x]


@router.get("/employee-widgets")
def employee_widgets_keys():
    """The canonical widget list (for the roles manager toggles)."""
    return {"widgets": EMP_WIDGETS}


def _enforce_dashboard_access(authorization: str, org_id: str, employee_id: str) -> None:
    """Access control for GET /employee-dashboard (the bundle carries commission $, pay rate, KPIs
    and chargebacks — a rep's private compensation).

    Before this gate the endpoint trusted the `employee_id` QUERY PARAM: any signed-in rep could pull
    a colleague's — or any store's — pay/commission by editing the id (the web picker restricted the
    dropdown, but the server did not). This is the IDOR fix (matches how /storeops/timeclock/* derive
    identity from the token, not the body).

    The rule reuses the SAME visibility logic as the employee picker (/storeops/employees/visible), so
    what the server allows exactly matches what the dropdown offers:
      • your OWN employee_id → always allowed;
      • role scope 'all' (admin) or an unidentifiable caller (RBAC master switch off / open-app mode)
        → allowed, i.e. behaviour is UNCHANGED for admins and for tenants not yet enforcing RBAC;
      • a store/market/DM manager → allowed only for employees inside their span;
      • anyone else asking for someone else → 403.
    """
    from app.core.dashboard_access import dashboard_access_allowed
    from app.modules.storeops.router import _caller_app_user, _role_permissions, employees_visible

    # Authenticated? (unauth requests in an enforcing tenant are already rejected by the tenant
    # middleware before this handler; an unauth request here means open-app mode → unchanged behaviour)
    authenticated = bool(_uid_from_token(authorization))
    au = _caller_app_user(authorization, org_id) if authenticated else {}
    own_eid = str((au or {}).get("employee_id") or "").strip()
    role = str((au or {}).get("role") or "").strip()

    # EXPLICIT scope only — do NOT use the picker's default-to-"all". A blank/missing/scope-less role
    # yields None here, so such a caller is confined to their own dashboard.
    explicit_scope = None
    roster_ids: set[str] = set()
    if authenticated:
        try:
            explicit_scope = (_role_permissions(org_id, role) or {}).get("scope")
        except Exception:
            explicit_scope = None
        # Only a positively-scoped manager consults the span roster (reuses the picker's span logic,
        # incl. store-address aliasing) — never the default-"all" path.
        if isinstance(explicit_scope, str) and explicit_scope.strip().lower() in (
            "store", "market", "region", "dm", "area"):
            try:
                vis = employees_visible(authorization, org_id)
                roster_ids = {str(e.get("employee_id")).strip()
                              for e in (vis.get("employees") or []) if e.get("employee_id")}
            except Exception:
                roster_ids = set()

    if not dashboard_access_allowed(authenticated=authenticated, own_employee_id=own_eid,
                                    target_employee_id=employee_id, explicit_scope=explicit_scope,
                                    visible_roster_ids=roster_ids):
        raise HTTPException(403, "You can only view your own dashboard.")


# Flag types that are a MANAGEMENT signal about our own feeds rather than anything the rep did, and so
# are withheld from the employee dashboard (owner directive 2026-09-10). Withheld from that ONE audience
# — never deleted, never uncounted anywhere else.
REP_HIDDEN_FLAG_TYPES = ("sales_leak",)


@router.get("/employee-dashboard")
def employee_dashboard(employee_id: str = "", period: str = "",
                       authorization: str = Header(default=""), org_id: str = ORG_ID):
    """One bundle for an employee's self-service dashboard, plus the effective widget
    visibility (role employee_widgets). Sections compute regardless; the frontend hides
    disabled widgets. employee_id identifies the rep; access is enforced server-side from the auth
    token (see _enforce_dashboard_access) — a rep can only read their own bundle, managers their span,
    admins everyone."""
    from datetime import date as _date, timedelta as _td
    if not employee_id:
        raise HTTPException(400, "employee_id required")
    _enforce_dashboard_access(authorization, org_id, employee_id)
    client = sb()
    emp = (client.schema("storeops").table("employees").select("*")
           .eq("org_id", org_id).eq("employee_id", employee_id).limit(1).execute().data or [])
    if emp:
        emp = emp[0]
    else:
        # Managers (and some leaders) exist only as app_users, with no storeops.employees row.
        # Fall back to their app_user so the portal still renders the dashboard widgets (and
        # clock-in) instead of a dead spinner; sales-derived sections just come back empty.
        au = (client.schema("storeops").table("app_users").select("full_name,store_code,employee_id")
              .eq("org_id", org_id).eq("employee_id", employee_id).limit(1).execute().data or [])
        if not au:
            raise HTTPException(404, "employee not found")
        a = au[0]
        emp = {"employee_id": employee_id, "name": a.get("full_name") or "",
               "home_store": a.get("store_code") or "", "epay_salesperson": "", "pay_rate": 0}
    name = (emp.get("name") or "").strip()
    eslp = (emp.get("epay_salesperson") or "").strip()
    period = _emp_period(period)
    pvar = _emp_period_variants(period)

    # Robust name match: the employee is "Ali" but the sales/commission data uses the full
    # "ali, mohammad khalid". Match on normalized words, not exact string — otherwise the dashboard
    # shows "No commission" while the Rep Commission Report has real numbers (the reported bug).
    import re as _re

    def _norm(s):
        return _re.sub(r"[^a-z0-9]+", " ", str(s or "").lower()).strip()
    _emp_norms = {_norm(x) for x in (name, eslp) if _norm(x)}
    _emp_tokens = set()
    for n in _emp_norms:
        _emp_tokens.update(n.split())

    def _is_me(rec, *fields):
        for f in fields:
            rn = _norm(rec.get(f))
            if not rn:
                continue
            if rn in _emp_norms:                     # exact (normalized)
                return True
            rtok = set(rn.split())
            for en in _emp_norms:                    # full-name subset either direction
                ent = set(en.split())
                if ent and (ent <= rtok or rtok <= ent):
                    return True
            if len(_emp_tokens) == 1 and next(iter(_emp_tokens)) in rtok:  # single-name rep as a word
                return True
        return False

    # Effective widgets = role default (all-on if no role), then this employee's
    # per-person overrides applied on top (#1b).
    #
    # GUARDED (2026-07-30): this block is COSMETIC — it only decides which widgets the portal draws,
    # and every section below is computed and returned regardless (see this endpoint's docstring), so
    # the fallback exposes nothing the same response does not already carry. Un-guarded, a hiccup on
    # either of these two small reads took the rep's entire dashboard down with a 500 (the failure_log
    # RuntimeError frame at this line). Same shape as the phone_priority guard below; success-path
    # behaviour is byte-identical, and the fallback is the documented "no role ⇒ all widgets on".
    widgets = {k: True for k in EMP_WIDGETS}
    role_name = None
    try:
        au = (client.schema("storeops").table("app_users").select("role,widget_overrides")
              .eq("org_id", org_id).eq("employee_id", employee_id).limit(1).execute().data or [])
        role_name = au[0].get("role") if au else None
        if role_name:
            rr = (client.schema("storeops").table("roles").select("permissions")
                  .eq("org_id", org_id).eq("name", role_name).limit(1).execute().data or [])
            ew = (rr[0].get("permissions") or {}).get("employee_widgets") if rr else None
            if isinstance(ew, dict):
                widgets = {k: bool(ew.get(k, True)) for k in EMP_WIDGETS}
        ovr = au[0].get("widget_overrides") if au else None
        if isinstance(ovr, dict):
            for k, v in ovr.items():
                if k in widgets:
                    widgets[k] = bool(v)
    except Exception:
        widgets = {k: True for k in EMP_WIDGETS}   # partial application ⇒ reset to the plain default

    out = {
        "employee": {"employee_id": employee_id, "name": name, "store": emp.get("home_store"),
                     "epay_salesperson": eslp, "role": role_name, "pay_rate": float(emp.get("pay_rate") or 0)},
        "period": period, "widgets": widgets,
    }

    # Priority-sell list (module 095): devices at this rep's store in the final pct% of their pay
    # window. Guarded + lazy-imported so it never breaks the dashboard if the ledger isn't built yet.
    try:
        from app.modules.payables.engine import priority_for_store
        out["phone_priority"] = priority_for_store(client, org_id, emp.get("home_store"))
    except Exception:
        out["phone_priority"] = []

    # ── THE PHONES THIS REP MUST SEND BACK (owner ask 2026-12-07, index §COMMCALC-105) ───────────
    # THE SAME READER THE MANAGER'S REPORT USES — `trade_in_return_board.outstanding`, bounded to
    # this employee's own store. A second query here is exactly how a rep's list and a DM's report
    # come to disagree about what is outstanding, which is the duplicate defect the index forbids;
    # the deadline rule ("the due date, or the following Friday") is not re-derived either, because
    # that one home travels inside the reader.
    #
    # BOUNDED BY THE HOME STORE, AS A SET AND NEVER AS None. `None` means unrestricted in that
    # reader's contract, so an employee whose store cannot be resolved must be handed an EMPTY set —
    # which serves nothing — rather than a falsy value that would read as "no filter" and show this
    # rep every store's devices. The empty answer carries `bounded: True`, so the widget can say
    # "your store is not set up" instead of "nothing to send back".
    #
    # TODAY IS THE TENANT'S (§COMMCALC-53): at 8pm Eastern the server's date is already tomorrow,
    # which would print tomorrow's deadlines as overdue on a rep's own screen.
    # Guarded for the same reason as the block above: a dashboard may not 500 because one feed's
    # migration has not been applied yet.
    try:
        from app.modules.commcalc import trade_in_return_board as _tirb
        from app.modules.commcalc import trade_in_return_feed as _tirf
        from app.modules.notify import report_filters as _rf_tz
        from app.core import scope as _tir_scope
        from app.modules.storeops import router as _tir_so
        # THE BOUND IS THE EVIDENCE ANSWER, not a pin. The first cut of this block read
        # `emp["home_store"]`, and the security pass named it for what it was: a SECOND answer to
        # "which stores may this login see", when the report beside it asks `core.scope`. Owner
        # directive 2026-10-05 / §14x is explicit that a home store is not a visibility basis, and
        # the two failure modes are not symmetric — a rep borrowed to another store never sees the
        # devices they took in THERE (fails narrow, annoying), but a rep still pinned to a store they
        # have left keeps seeing that store's list (fails WIDE, which is the one that matters).
        # `worked_store_codes` is the one home for this question and returns a SET, never None.
        _codes = _tir_scope.worked_store_codes(client, org_id, employee_id)
        _keys = _tir_scope.widen_codes_to_keys(client, org_id, _codes) if _codes else set()
        out["trade_in_returns"] = _tirb.outstanding(
            client, org_id,
            # A SET AND NEVER None. `None` means unrestricted in that reader's contract, so a person
            # with no evidence anywhere must be handed an EMPTY set — which serves nothing — rather
            # than a falsy value that would read as "no filter" and show them every store's devices.
            store_keys={k for k in (_tirf.norm(k) for k in _keys) if k},
            today=_rf_tz.business_today().isoformat())
        # WHAT THE WIDGET DRAWS IS WHAT THE PAYLOAD CARRIES. The reader returns the colleague who
        # took each device in and the credit it was worth; the card renders neither, and a widget a
        # tenant switches off still ships its rows (the platform posture for all 11). So the rep's
        # copy is narrowed to the fields their own card uses — a device, its deadline, and where the
        # deadline came from. The report screen, which managers open, keeps the full row.
        _keep = ("reference", "imei", "device_label", "store_code", "store_label", "trade_date",
                 "due_effective", "due_basis", "due_declared", "due_state", "days_left", "status")
        _tir = out["trade_in_returns"]
        if isinstance(_tir, dict) and isinstance(_tir.get("rows"), list):
            _tir["rows"] = [{k: r.get(k) for k in _keep if k in r} for r in _tir["rows"]]
    except Exception as _e:
        print(f"WARN employee-dashboard trade_in_returns failed: {_e}")
        out["trade_in_returns"] = {"rows": [], "available": False, "bounded": True,
                                   "unavailable_reason": "this list could not be read just now, so "
                                                         "it is not a measurement"}

    # Commission (selected period) + tracking (all periods). period-variant match so the picked month
    # hits the data whether it's stored 'July 2026' or '2026-07'.
    comm = client.schema("commcalc").table("rep_commissions").select("*").eq("org_id", org_id).in_("period", pvar).execute().data or []
    myc = next((c for c in comm if _is_me(c, "storeops_name", "epay_salesperson")), None)
    # THE EMPLOYEE's bundle (index §6i): their commission row through the ONE employee allow-list
    # (commcalc/payout_audience) — the carrier-paid dealer figures never reach it, whoever opens the bundle.
    from app.modules.commcalc import payout_audience as _pa
    out["commission"] = _pa.employee_rep_row(myc) if myc else myc
    allc = (client.schema("commcalc").table("rep_commissions")
            .select("period,period_year,period_month,total_payout,tier,kpis_met,total_kpis,storeops_name,epay_salesperson")
            .eq("org_id", org_id).execute().data or [])
    track = [c for c in allc if _is_me(c, "storeops_name", "epay_salesperson")]
    track.sort(key=lambda r: (r.get("period_year") or 0, r.get("period_month") or 0))
    out["commission_tracking"] = track
    # IS THIS PERSON ASSESSED ON KPIs AT ALL (owner ruling 2026-12-05, index §COMMCALC-100)? The
    # declaration is on their own roster record, which this handler already read whole, so there is
    # no name to bridge and nothing to re-derive — just the one home's rule. For a person who is not
    # assessed, the KPI scorecard is withheld as `None` (this codebase's word for "no measurement",
    # never a fabricated 0) on their own screen and on every month of their tracking, and the flag
    # tells the page to say so. PAY IS UNTOUCHED: tier, payout and every money figure stay exactly as
    # the engine wrote them, which is what the owner chose.
    from app.modules.commcalc import kpi_assessment as _kas
    _kpi_assessed = not _kas.declares_exempt(emp)
    out["kpi_assessed"] = _kpi_assessed
    if not _kpi_assessed:
        for _row in ([out.get("commission")] if isinstance(out.get("commission"), dict) else []) + track:
            for _k in ("kpis_met", "total_kpis", "kpi_values"):
                if _k in _row:
                    _row[_k] = None
        out["kpi_assessment_note"] = "Not assessed on KPIs."
    # The rep name used by the sales/commission data (e.g. 'ali, mohammad khalid'), so the coaching +
    # target-calendar calls (which match rep names exactly) scope to the right person, not the short
    # employee name. Prefer the selected month's row, else the most recent month the rep has.
    _src = myc or (track[-1] if track else None)
    rep_full = ((_src.get("storeops_name") or _src.get("epay_salesperson")) if _src else "") or ""
    out["employee"]["rep_name"] = rep_full.strip() or eslp or name

    # Flags + chargebacks attributed to this rep.
    #
    # SALES LEAK IS NOT A REP FLAG (owner directive 2026-09-10: "sales leak should not be in employee
    # dashbaord, it shoudl be in management overview under all flags tile"). `sales_leak` is written by
    # commcalc/sales_recon.sync_recon_flags for a sale that is in the DAILY B2B feed but MISSING from
    # the monthly statement — i.e. money the carrier has not paid us yet. It is stamped with the rep who
    # made the sale because that is how the row is identified, NOT because the rep did anything wrong,
    # and there is nothing they can do about it. Shown on their dashboard it reads as a red mark against
    # them for a reconciliation gap between two of OUR feeds.
    #
    # Withheld from the REP's bundle only. The flag itself is untouched — it still exists, still counts,
    # and management still sees it whole on /commcalc/flags and the Management Overview All Flags tile.
    # This hides it from the one audience it maligns, it does not suppress a finding.
    fl = client.schema("commcalc").table("flags").select("*").eq("org_id", org_id).in_("period", pvar).execute().data or []
    myf = [f for f in fl if _is_me(f, "epay_salesperson")
           and str(f.get("flag_type") or "").strip().lower() not in REP_HIDDEN_FLAG_TYPES]
    # THE READ-SIDE DEREFERENCE (§COMMCALC-131) — the rep's widget printed the raw stored
    # `flag_type` with its underscores swapped for spaces, so a label renamed in the registry never
    # reached this screen. `flag_registry.decorate` is the one home for a finding's words.
    from app.modules.commcalc import flag_registry as _reg
    out["flags"] = _reg.decorate(myf)
    cbs = client.schema("commcalc").table("chargeback_items").select("*").eq("org_id", org_id).in_("period", pvar).execute().data or []
    mycb = [c for c in cbs if _is_me(c, "epay_salesperson")]
    out["chargebacks"] = mycb

    # Schedule (upcoming 7 days) + hours (for the SELECTED month) from storeops.shifts.
    today = _date.today()
    out["schedule"] = (client.schema("storeops").table("shifts").select("*")
                       .eq("org_id", org_id).eq("is_deleted", False).eq("employee_id", employee_id)
                       .gte("shift_date", today.isoformat())
                       .lte("shift_date", (today + _td(days=7)).isoformat())
                       .order("shift_date").execute().data or [])
    # ── "HOURS WORKED" IS WHAT A CLOCK MEASURED (owner the owner 2026-11-27, index §14y) ───────────
    #
    # Owner, verbatim: *"it shows hours worked as the same as the hours scheduled, it should show the
    # atual hours worked"*, then *"fix the card now across the paltform"*.
    #
    # WHAT WAS HERE: `ah = sum(actual_hours or scheduled_hours)` over `storeops.shifts` alone, with
    # `storeops.timelog` never queried. `shifts.actual_hours` carries a figure on 7 of 7,740 live
    # rows (§14y), so `actual == scheduled` on essentially every row for every tenant — the equality
    # he reported was arithmetically guaranteed, not a coincidence of one month. It was the LAST live
    # single-line spelling of the defect §14y fixed in six modules and §14y.1 in four more, and it
    # survived because a DISPLAY surface was treated as exempt from the pay path's discipline. It is
    # the one surface a REP reads about their own pay, so it was the worst place to be exempt.
    #
    # THE WIRING IS THE §14y.1 ONE, not a new one: `payroll_evidence.period_evidence` (THE one punch
    # read) → `paid_hours_rows` (one row per shift row, each carrying its share of its DAY's paid
    # hours, in the same order as `shifts`). This endpoint iterates SHIFTS ONLY, which is exactly the
    # shape those two exist for — ★ a bare `cell` would NOT do, because `resolve_shift_row(…, cell)`
    # returns 0.0 for every day a punch measured (the punch's hours are counted off the punch row at
    # the store the person stood in), so a shifts-only caller handed a cell books zero. See §14y.1's
    # ★ note; four pay paths shipped that bug and booked $374,733.02 as $0.00.
    #
    # THE FOLD IS `storeops/hours_worked_card`, shared with nothing yet but holding the three
    # questions apart: `actual_hours` (what a clock measured), `unmeasured_hours` (scheduled hours
    # nothing measured) and `paid_hours` (what payroll owes on its declared basis). They are never
    # summed. A refused period publishes NO figure and carries the refusal.
    from app.modules.storeops import hours_worked_card as _hwc
    from app.modules.storeops import payroll_evidence as _payevid

    # THE WINDOW IS THE ORG'S PAY PERIOD, not the calendar month (charter rule 2 — one period
    # resolver for the schedule, hours approval, payroll, tax and expenses). The card used to say
    # "this month" while payroll ran on the pay cycle, so a rep's own figure could not reconcile
    # with their payroll row even with the hours right.
    try:
        from app.modules.storeops.payroll_approval import _pay_settings as _pay_cycle
        _cycle = _pay_cycle(org_id)
    except Exception:
        _cycle = None      # unreadable cycle ⇒ the calendar month, and the label says so
    _win = _hwc.window_for(period, today, _cycle)
    # ★ SCHEMA-SCOPED ONCE ★ — `payroll_evidence` and `payroll_hours_basis` reach their tables as
    # `client.table(...)`, i.e. they expect a client ALREADY scoped to `storeops` (that is what
    # `storeops.router.sb()` hands them). This endpoint's `client` is unscoped and schema-qualifies
    # at each call site, so handing it over raw would have read `public.timelog` — a table that does
    # not exist — and the one read would have REPORTED a blocker and refused every period. Scoped
    # here, once, for the shifts read and the evidence read together.
    _so = client.schema("storeops")
    msh = (_so.table("shifts")
           .select("id,employee_id,store_code,shift_date,scheduled_hours,actual_hours,"
                   "start_time,end_time,is_deleted")
           .eq("org_id", org_id).eq("is_deleted", False).eq("employee_id", employee_id)
           .gte("shift_date", _win["start"]).lte("shift_date", _win["end"]).execute().data or [])
    rate = float(emp.get("pay_rate") or 0)
    sh = sum(float(s.get("scheduled_hours") or 0) for s in msh)
    # `day_after` turns this INCLUSIVE end into the half-open boundary the one read uses, so the
    # card and payroll cannot read the last day of a period differently.
    #
    # ★ THE EVIDENCE IS READ ORG-WIDE, NOT NARROWED TO THIS REP ★ — deliberately, though a narrowed
    # read would be cheaper and `read_pay_evidence` offers `employee_ids`. `coverage`/`interlock` ask
    # whether THE ORG's measured share clears the org's own `min_punch_coverage_pct`; narrowed to one
    # person it would answer a different question, and a fully-clocked rep in a 49%-measured tenant
    # would get a published card while payroll refused the same period. One question, one answer.
    # The window is now a pay period rather than a month, so this read is smaller than the old one.
    _res = _payevid.period_evidence(_so, org_id, _win["start"],
                                    _payevid.day_after(_win["end"]), msh,
                                    employee_rows=[emp])
    _paid = _payevid.paid_hours_rows(_res, msh, emp_by_id={employee_id: emp})
    _card = _hwc.card(
        [{"hours": r.get("hours"), "basis": r.get("basis"),
          "scheduled": float((r.get("shift") or {}).get("scheduled_hours") or 0)}
         for r in _paid],
        refusal=_payevid.refusal(_res), coverage_note=_payevid.coverage_sentence(_res))
    out["hours"] = {
        "scheduled_hours": round(sh, 1), "pay_rate": rate,
        "scheduled_pay": round(sh * rate, 2),
        "window_start": _win["start"], "window_end": _win["end"],
        "window_label": _win["label"], "window_basis": _win["basis"],
        **{k: v for k, v in _card.items() if k != "scheduled_hours"},
    }
    # `actual_pay` IS PUBLISHED FROM `paid_hours`, NEVER FROM `actual_hours` — the rep is owed what
    # their org's declared basis pays, which on a `schedule_fallback` org legitimately includes
    # scheduled hours. Deriving it from measured hours alone would under-state a real obligation.
    # It is ABSENT (never 0.00) when the period is refused: absence is the signal the card already
    # reads for a hidden pay key, and `$0.00` would say "this person earns nothing".
    if _hwc.pay_is_publishable(_card):
        out["hours"]["actual_pay"] = round(_card["paid_hours"] * rate, 2)

    # Report card = full performance summary.
    out["report_card"] = {
        "tier": (myc or {}).get("tier"),
        "kpis_met": (myc or {}).get("kpis_met"),
        "total_kpis": (myc or {}).get("total_kpis"),
        "kpi_values": (myc or {}).get("kpi_values") or {},
        "commission_earned": (myc or {}).get("final_payout") if myc and myc.get("final_payout") is not None else (myc or {}).get("total_payout"),
        "flags_count": len(myf),
        "chargebacks_count": len(mycb),
        "chargebacks_total": round(sum(float(c.get("amount") or 0) for c in mycb), 2),
    }
    out["targets"] = {"acc_target": (myc or {}).get("acc_target"), "acc_comm": (myc or {}).get("acc_comm")}
    # PAY VISIBILITY (mig 434, owner directive 2026-09-10). _enforce_dashboard_access lets a manager
    # open ANY employee inside their span, and this bundle carries that person's pay_rate plus their
    # scheduled/actual pay — so a DM could read a colleague's pay one employee_id at a time. Gated
    # here on SOMEONE ELSE'S bundle only.
    #
    # SELF-PAY IS DELIBERATELY LEFT ALONE (flagged for the owner, 2026-09-10): a person opening their
    # OWN dashboard still sees their own rate and pay. "A DM may not see employees' salaries" is not
    # the same directive as "a DM may not see their own paycheck", and quietly blanking someone's own
    # pay stub is a separate decision for the owner to make, not one to smuggle in here.
    own_eid = ""
    try:
        from app.modules.storeops.router import _caller_app_user
        own_eid = str((_caller_app_user(authorization, org_id) or {}).get("employee_id") or "").strip()
    except Exception:
        own_eid = ""
    is_self = bool(own_eid) and own_eid == str(employee_id or "").strip()
    if not is_self and not _pay_visible(authorization, org_id):
        from app.modules.storeops import pay_visibility as _pv
        _pv.strip_pay(out.get("employee"))
        _pv.strip_pay(out.get("hours"))   # PAY_FIELDS covers pay_rate/scheduled_pay/actual_pay
    return out


class SetEmployeeWidgetOverridesIn(LaxModel):
    employee_id: Any = None
    email: Any = None
    widget_overrides: Any = None


@router.put("/employee-widgets")
def set_employee_widget_overrides(body: SetEmployeeWidgetOverridesIn, org_id: str = ORG_ID, authorization: str = Header(default=""),
                                  x_active_org: str = Header(default="")):
    """Per-employee Employee-Dashboard widget overrides (#1b). Body:
    {employee_id?, email?, widget_overrides: {widget_key: bool} | null}. Writes onto the
    person's storeops.app_users row (so they must be assigned a role first). null/{} = clear
    (inherit the role default). Unknown widget keys are dropped."""
    _require_setting(authorization, x_active_org, "security")
    eid = (body.employee_id or "").strip()
    email = (body.email or "").strip().lower()
    if not eid and not email:
        raise HTTPException(400, "employee_id or email required")
    raw = body.widget_overrides
    if raw in (None, {}):
        ovr = None
    elif isinstance(raw, dict):
        ovr = {k: bool(v) for k, v in raw.items() if k in EMP_WIDGETS}
        ovr = ovr or None
    else:
        raise HTTPException(400, "widget_overrides must be an object or null")
    client = sb()
    q = client.schema("storeops").table("app_users").select("id").eq("org_id", org_id)
    q = q.eq("employee_id", eid) if eid else q.eq("email", email)
    rows = q.limit(1).execute().data or []
    if not rows:
        raise HTTPException(404, "no app login for this person — assign a role first")
    client.schema("storeops").table("app_users").update({"widget_overrides": ovr}) \
        .eq("id", rows[0]["id"]).execute()
    return {"ok": True, "employee_id": eid or None, "email": email or None, "widget_overrides": ovr}



# ═══════════════════════════════════════════════════════════════════════════════════════════════
# SUPPORT DOCS (mig 715) — per-page help registry with TWO views: a trimmed user-facing `user_md`
# (the "?" panel, readable by any signed-in user) and the full `support_md` playbook (support staff
# only). Docs live in `core.support_doc` (core schema, exposed). Resolution: page_key/pathname →
# longest-prefix matching PUBLISHED doc; a TENANT-org override beats the HOUSE (global) row at equal
# specificity. Author/list/import/delete are gated by the SAME cross-tenant support gate as the console
# (lazy-imported from the helpdesk router — one gate implementation, no duplication, no import cycle).
# ═══════════════════════════════════════════════════════════════════════════════════════════════
def _support_gate(authorization, x_active_org=""):
    """True if the caller may see full support content / edit docs. Delegates to the single support
    gate defined in the helpdesk router (super_admin OR house-org membership w/ modules.support)."""
    try:
        from app.modules.helpdesk.router import _support_ctx
        return _support_ctx(authorization or "", x_active_org or "") is not None
    except Exception:
        return False


def _resolve_support_doc(docs, path, tenant_org, house_org=ORG_ID):
    """PURE longest-prefix resolver (unit-proven). From `docs` (published rows for the tenant ∪ house),
    return the row whose page_key is the longest boundary-prefix of `path`; a tenant-org row beats the
    house row at EQUAL page_key length. Returns None when nothing matches."""
    p = (str(path or "").split("?")[0].split("#")[0]).rstrip("/") or "/"
    best, best_rank = None, (-1, -1)
    for d in (docs or []):
        if not d.get("is_published", True):
            continue
        pk = (str(d.get("page_key") or "").rstrip("/")) or "/"
        matched = (p == pk) or (pk != "/" and p.startswith(pk + "/")) or (pk == "/")
        if not matched:
            continue
        is_tenant = 1 if (d.get("org_id") == tenant_org and tenant_org != house_org) else 0
        rank = (len(pk), is_tenant)
        if rank > best_rank:
            best_rank, best = rank, d
    return best


_DOC_FIELDS = ("page_key", "title", "module", "user_md", "support_md", "common_issues",
               "permissions_needed", "related_settings", "is_published")


@router.get("/support-doc/resolve")
def support_doc_resolve(path: str = "", authorization: str = Header(default=""),
                              x_active_org: str = Header(default="")):
    """Resolve the help doc for a pathname (the "?" panel calls this for the CURRENT page). Returns the
    trimmed `user_md` view for a normal user; the FULL row when the caller passes the support gate.
    FAIL-SILENT: any error → {found: false} so the panel never breaks a page. The caller's tenant (for a
    tenant override) is derived from the token; unauthenticated → house docs only."""
    client = sb()
    tenant_org = ORG_ID
    try:
        uid = _uid_from_token(authorization)
        if uid:
            caller = _resolve_caller(client, uid, x_active_org)
            if caller and caller.get("org_id"):
                tenant_org = caller["org_id"]
    except Exception:
        tenant_org = ORG_ID
    orgs = list({tenant_org, ORG_ID})
    try:
        docs = (client.schema("core").table("support_doc").select("*")
                .in_("org_id", orgs).eq("is_published", True).execute().data) or []
    except Exception:
        return {"found": False, "path": path}
    doc = _resolve_support_doc(docs, path, tenant_org)
    if not doc:
        return {"found": False, "path": path}
    if _support_gate(authorization, x_active_org):
        return {"found": True, "path": path, "doc": doc, "full": True}
    # Trimmed user-facing view only.
    return {"found": True, "path": path, "full": False,
            "doc": {"page_key": doc.get("page_key"), "title": doc.get("title"),
                    "module": doc.get("module"), "user_md": doc.get("user_md")}}


@router.get("/support-docs")
def support_docs_list(authorization: str = Header(default=""), x_active_org: str = Header(default=""),
                            org: str = ""):
    """List help docs for the coverage/editor view (support-gated). Defaults to HOUSE (global) docs; pass
    ?org=<tenant> to view a tenant's overrides."""
    if not _support_gate(authorization, x_active_org):
        raise HTTPException(403, "The support docs editor is restricted to house support staff.")
    target = (org or "").strip() or ORG_ID
    try:
        docs = (sb().schema("core").table("support_doc").select("*")
                .eq("org_id", target).order("page_key").execute().data) or []
    except Exception as e:
        raise HTTPException(500, f"support_doc unavailable (run migration 715?): {e}")
    return {"docs": docs, "org_id": target}


def _clean_doc(body: dict) -> dict:
    return {k: body[k] for k in _DOC_FIELDS if k in body}


@router.post("/support-docs")
def support_docs_upsert(body: dict, authorization: str = Header(default=""),
                              x_active_org: str = Header(default="")):
    """Create/update one help doc (support-gated). Keyed by (org_id, page_key); defaults to the HOUSE
    (global) org unless an explicit org_id is supplied (a per-tenant override)."""
    if not _support_gate(authorization, x_active_org):
        raise HTTPException(403, "Editing help docs is restricted to house support staff.")
    page_key = (body.get("page_key") or "").strip()
    if not page_key:
        raise HTTPException(422, "page_key is required")
    org_id = (body.get("org_id") or "").strip() or ORG_ID
    row = {**_clean_doc(body), "page_key": page_key, "org_id": org_id,
           "updated_by": _acting.audited_actor_label(claimed=body.get("updated_by")),
           "updated_at": datetime.now(timezone.utc).isoformat()}
    try:
        sb().schema("core").table("support_doc").upsert(row, on_conflict="org_id,page_key").execute()
    except Exception as e:
        raise HTTPException(500, f"save failed — run migration 715 first: {e}")
    return {"ok": True, "org_id": org_id, "page_key": page_key}


@router.delete("/support-docs/{did}")
def support_docs_delete(did: str, authorization: str = Header(default=""),
                              x_active_org: str = Header(default="")):
    if not _support_gate(authorization, x_active_org):
        raise HTTPException(403, "Editing help docs is restricted to house support staff.")
    sb().schema("core").table("support_doc").delete().eq("id", did).execute()
    return {"deleted": True}


@router.post("/support-docs/import")
def support_docs_import(body: dict, authorization: str = Header(default=""),
                              x_active_org: str = Header(default="")):
    """Bulk-import a domain content pack (support-gated). Contract:
        {"domain": str, "pages": [{"page_key","title","module","user_md","support_md",
          "common_issues":[{"symptom","diagnosis","fix","escalate_when"}],
          "permissions_needed","related_settings"}]}
    Upserts each page as a HOUSE (global) doc keyed by page_key. This is how the six domain packs land."""
    if not _support_gate(authorization, x_active_org):
        raise HTTPException(403, "Importing help docs is restricted to house support staff.")
    org_id = (body.get("org_id") or "").strip() or ORG_ID
    pages = body.get("pages") or []
    if not isinstance(pages, list) or not pages:
        raise HTTPException(422, "pages[] required")
    now = datetime.now(timezone.utc).isoformat()
    rows, skipped = [], 0
    for p in pages:
        if not isinstance(p, dict):
            skipped += 1
            continue
        pk = (p.get("page_key") or "").strip()
        if not pk:
            skipped += 1
            continue
        rows.append({**_clean_doc(p), "page_key": pk, "org_id": org_id,
                     "is_published": bool(p.get("is_published", True)),
                     "updated_by": f"import:{(body.get('domain') or 'pack')}"[:200], "updated_at": now})
    if not rows:
        raise HTTPException(422, "no valid pages (each needs a page_key)")
    try:
        sb().schema("core").table("support_doc").upsert(rows, on_conflict="org_id,page_key").execute()
    except Exception as e:
        raise HTTPException(500, f"import failed — run migration 715 first: {e}")
    return {"ok": True, "imported": len(rows), "skipped": skipped, "domain": body.get("domain")}


@router.post("/support-docs/seed-bundled")
def support_docs_seed_bundled(authorization: str = Header(default=""), x_active_org: str = Header(default="")):
    """Re-run the BUNDLED help-doc seed (app/data/support_docs_seed.json) into the HOUSE org on demand
    (support-gated). This is the same never-clobber load that runs automatically on the house org's
    sync_tenant pass — a human-edited row (updated_by not NULL/'seed') is never overwritten. Zero manual
    steps are needed after mig 715 + deploy; this endpoint just lets support re-seed after editing the
    bundle. Returns {inserted, updated, skipped, ok}."""
    if not _support_gate(authorization, x_active_org):
        raise HTTPException(403, "Seeding help docs is restricted to house support staff.")
    from app.modules.core.support_seed import seed_support_docs
    return seed_support_docs(sb(), ORG_ID)


# ── Import health + admin attention (mig 717, owner directive 2026-07-25) ────────────────────────
# Universal import-freshness registry + the consolidated admin-attention feed behind the login popup.
# Mounted ONTO this router rather than in main.py so the SHARED-file footprint of the feature is ZERO:
# main.py already does app.include_router(core_router, prefix="/api/v1"), and import_health.router
# carries no prefix of its own, so its paths resolve to /api/v1/core/import-feeds, /api/v1/core/attention.
# The sub-module imports core.router only LAZILY (inside functions), so there is no import cycle.
from app.modules.core import import_health as _import_health   # noqa: E402  (bottom-of-file mount)

router.include_router(_import_health.router)

# ── Auto-Fix Pipeline, Phase 1 (mig 718, owner-approved in chat 2026-07-30) ──────────────────────
# The fix-request registry + cost accounting behind /admin/fix-requests. Mounted ONTO this router (same
# rationale as import_health above): main.py needs no change, and the sub-router's own "/fix-pipeline"
# prefix resolves its paths to /api/v1/core/fix-pipeline/*. It imports core.router only LAZILY (inside
# functions), so there is no import cycle. NOTE: these paths are middleware-allowlisted (the agent door
# carries no JWT), so EVERY route in that module self-gates via its own _authorize() — see the module
# docstring and harness_fix_pipeline.py's route-coverage proof.
# ── The company notification inbox (mig 1129, owner directive 2026-11-24) ────────────────────────
# "Stop sending daily messages about data not uploading … create [one] for each compay in their
# notifications inbox and overwrite if it is the same message everyday". Mounted ONTO this router
# (same rationale as import_health above), so its paths resolve to /api/v1/core/notifications*. It
# reuses import_health's gate and org clamp rather than growing a second one. Index §CORE-49.
from app.modules.core import notification_inbox_api as _notification_inbox   # noqa: E402

router.include_router(_notification_inbox.router)

from app.modules.core import fix_pipeline as _fix_pipeline   # noqa: E402  (bottom-of-file mount)

router.include_router(_fix_pipeline.router)

# ── Training Center — guided walk-throughs (mig 720, owner directive 2026-08-04) ──────────────────
# Tours-as-data + the Phase-2 recording-script export behind /training and /admin/training. Mounted
# ONTO this router (same rationale as import_health / fix_pipeline above): main.py needs no change, and
# the sub-router's own "/training" prefix resolves its paths to /api/v1/core/training/*. It imports
# core.router only LAZILY (inside functions), so there is no import cycle. NOT middleware-allowlisted:
# every route carries full tenant-middleware protection like the rest of /core.
from app.modules.core import training as _training   # noqa: E402  (bottom-of-file mount)

router.include_router(_training.router)

# ── What's New — new features + improvements for ADMIN STAFF (mig 721, owner directive 2026-08-04) ──
# The other two panes beside the login WARNINGS. Mounted onto this router for the same reason as the
# three above: main.py (SHARED) needs no change, and the sub-router's "/whats-new" prefix resolves to
# /api/v1/core/whats-new*. Lazy imports only, so there is no import cycle. NOT allowlisted in the
# middleware: /whats-new/ingest self-gates (secret OR super-admin) and today is reachable by a
# super-admin JWT only — the tokenless secret path needs the one-line allowlist filed for the operator.
from app.modules.core import whats_new as _whats_new   # noqa: E402  (bottom-of-file mount)

router.include_router(_whats_new.router)

# ── Admin "view as employee" (mig 730, owner directive 2026-08-06) ───────────────────────────────
# start / stop / re-auth / audit / policy behind the Roles & Access card. Mounted ONTO this router for
# the same reason as the four above: main.py (SHARED) needs no change and the sub-router's own
# "/impersonation" prefix resolves its paths to /api/v1/core/impersonation/*. It imports core.router
# only LAZILY (inside functions), so there is no import cycle. NOT middleware-allowlisted — and in
# fact the OPPOSITE: tenant_middleware REFUSES every method under this prefix for a request that
# carries an impersonation grant, so a borrowed identity can neither nest nor manage a session.
from app.modules.core import impersonation_api as _impersonation_api   # noqa: E402  (bottom-of-file mount)

router.include_router(_impersonation_api.router)

# Platform-core's OWN attention providers (tenant provisioning + system-error backlog). Imported purely
# for the @register_provider side effect — no routes, no gate, no aggregation change. Each of notify /
# helpdesk registers its own providers from its own module file the same way (see their routers' tails).
from app.modules.core import platform_attention as _platform_attention   # noqa: E402,F401

# ── Module onboarding wizard (mig 733, owner directive 2026-08-09) ────────────────────────────────
# "As soon as the user clicks on the POS button they should be tasked with completing the pending
# onboarding tasks." Config-driven task registry + downloadable templates + import-from-what-
# MetricsPro-already-knows. Mounted ONTO this router for the same reason as the five above: main.py
# (SHARED) needs no change, and the sub-router's own "/onboarding" prefix resolves its paths to
# /api/v1/core/onboarding/*. It imports core.router only LAZILY (inside functions), so no cycle.
from app.modules.core import onboarding as _onboarding   # noqa: E402  (bottom-of-file mount)

router.include_router(_onboarding.router)


# ── THE INDEX OF WORKFLOWS (owner 2026-11-28, index §CORE-54) ───────────────────────────────────
# "first i would put all workflows in one endex so getting to them becomes easy then if a change is
# needed we know where to look for the rest of the workflows rather than do one anot address the
# others."
#
# ONE read serves BOTH jobs the owner asked for: a list of every workflow (so they are easy to get
# to) and, for a screen a workflow sent somebody to, the step either side of it (so leaving a step
# is not a dead end). Both come from `core/workflow_index`, which reads each flow's own declaration
# of its steps — see that module's header for why this is not a copy and why it needs no tenant
# declarations.
#
# NO TENANT DATA CROSSES THIS ROUTE. It returns the product's own structure: workflow titles, step
# titles and screen addresses, identical for every tenant. It is still behind the ordinary gate
# (the middleware refuses an unauthenticated caller like any other path), because a map of the
# platform's internals is not something to hand a stranger.
@router.get("/workflows")
def get_workflows(wf: str = "", wfstep: str = ""):
    """Every guided workflow, and — when `wf`/`wfstep` name one — where that step sits.

    `located` is null for an unknown or stale pair rather than a guess, so a screen opened with a
    hand-typed link renders no navigation instead of a confident wrong one.
    """
    return {"workflows": _workflow_index.catalog(),
            "params": {"workflow": _workflow_index.PARAM_WORKFLOW,
                       "step": _workflow_index.PARAM_STEP},
            "located": _workflow_index.locate(wf, wfstep)}


# ── A PERSON'S OWN UI PREFERENCE (owner 2026-11-29, index §CORE-56, mig 1139) ───────────────────
# *"a checkbox against each module on the left will either display that tile or hide that tile to
# reduce clutter and make the left module bar collapsible"*. The checkbox has to be remembered, per
# PERSON, so these two routes are its store.
#
# THE SECURITY PROPERTY, STATED ONCE. The row these routes touch is keyed on (org, user, key), and
# BOTH of those ids come from the request's OWN token — `_uid_from_token` for the person and
# `_resolve_caller`'s acting membership for the tenant. There is no parameter here that names a user
# or an org, so no shape of this API can read or write somebody else's preference, and a login that
# belongs to two companies keeps a separate choice in each. The declared `key` is checked against
# `user_ui_pref.ALLOWED_KEYS` so this cannot become a free-form per-user blob store (and `pref_key`
# carries a CHECK constraint in mig 1139 saying the same thing a second time, at the table).
#
# NO ROLE GATE, DELIBERATELY. This decides only which of the tiles a person can ALREADY open their
# own landing page draws, and whether their own menu starts pinned. It reveals nothing, grants
# nothing and is refusable to nobody — the same posture as `/account/password`. What a tile may
# contain is decided elsewhere, by the gate every tiled surface shares (`lib/hub-gate`).
from app.modules.core import user_ui_pref as _ui_pref   # noqa: E402


class UiPrefIn(LaxModel):
    key: str = ""
    value: Any = None


def _ui_pref_who(authorization: str, active_org: str):
    """The caller, resolved from their OWN token: (org_id, user_id). 401 with no valid token, 503
    when the membership store cannot answer (an honest "can't tell", never a silent yes), 403 for a
    token with no tenant."""
    uid = _uid_from_token(authorization)
    if not uid:
        raise HTTPException(401, "Sign in to save how your app looks.")
    try:
        caller = _resolve_caller(get_supabase(), uid, active_org)
    except Exception:
        raise HTTPException(503, "Your account is temporarily unavailable — try again in a moment.")
    if not caller or not caller.get("org_id"):
        raise HTTPException(403, "Your login is not a member of a company yet.")
    return caller["org_id"], uid


@router.get("/ui-pref")
def get_ui_pref(key: str = "landing", authorization: str = Header(default=""),
                x_active_org: str = Header(default="")):
    """THIS person's own stored UI preference for `key`, normalized.

    `stored` is False when nothing was read — no row yet, or migration 1139 not applied — and
    `value` is then the declared default, which is today's behaviour exactly (every module tile
    shown, the left module bar pinned open). A surface can therefore say "not saved yet" rather
    than imply a choice that was never made."""
    if not _ui_pref.is_allowed_key(key):
        raise HTTPException(400, "Unknown preference '%s'." % key)
    org_id, uid = _ui_pref_who(authorization, x_active_org)
    out = _ui_pref.read_pref(get_supabase(), org_id, uid, key)
    return {"key": key.strip(), "value": out["value"], "stored": out["stored"]}


@router.put("/ui-pref")
def put_ui_pref(body: UiPrefIn, authorization: str = Header(default=""),
                x_active_org: str = Header(default="")):
    """Save THIS person's own UI preference. The value is normalized before it is stored, so a row
    can hold neither an undeclared field nor an unbounded list.

    A write that did not happen is REPORTED, never reported as a success (§19.41). NOTHING about WHY
    is interpolated into the sentence, deliberately: the commonest cause is this platform's own
    `relation … does not exist` before migration 1139 is applied, and a database's error text in
    customer-facing copy is §19.36 / §19.38's defect — `app/core/setup_notice.py` is the boundary
    that already decides who may read it, and it would rewrite this whole sentence if one appeared,
    taking the half that tells the person what to expect with it. The real text reaches the log and
    the platform super admin through that boundary."""
    key = (body.key or "").strip()
    if not _ui_pref.is_allowed_key(key):
        raise HTTPException(400, "Unknown preference '%s'." % (key or ""))
    org_id, uid = _ui_pref_who(authorization, x_active_org)
    # VIEWING AS AN EMPLOYEE DOES NOT REWRITE THEIR SETTINGS (security pass on this PR).
    # `_uid_from_token` resolves to the TARGET employee while an admin is impersonating — that is the
    # one swap that makes the whole app render as them, and it is right for the READ above: an admin
    # checking what a rep sees should see the rep's own landing. It is wrong for the WRITE. An admin
    # who collapses the menu or unticks a module while viewing as somebody would silently change that
    # person's own saved choices, and the person would have no idea why their app moved. Refused, with
    # the same 503 the unapplied-migration path returns — the client already handles that by keeping
    # the change for this visit and saying it is not being kept, which is exactly the right behaviour
    # here. `_real_uid_from_token` is deliberately NOT used to write the admin's own row instead: the
    # session is rendering as the employee, so a pin saved against the admin's id would apply to a
    # surface they are not looking at.
    if _impersonation.is_impersonating():
        raise HTTPException(503, "You are viewing as another person, so this choice is not saved to "
                                 "their account — it applies on this screen for now.")
    try:
        value = _ui_pref.write_pref(get_supabase(), org_id, uid, key, body.value)
    except Exception:
        raise HTTPException(503, "Your choice could not be saved just now — it applies on this "
                                 "screen for now.")
    return {"key": key, "value": value, "stored": True}


# ── Platform Operator Console (migs 980/981, owner directive 2026-09-05) ─────────────────────────
# "Need to separate the super admin access … from Cellfonz r us tenant, make a separate view for the
# super admin but the option for the super admin to log in to any tenant from it".
#
# Mounted ONTO this router for the same reason as the six above: main.py (SHARED) needs no change and
# the sub-router's own "/operator" prefix resolves its paths to /api/v1/core/operator/*. It imports
# core.router only LAZILY (inside functions), so there is no cycle.
#
# IT ADDS NO SECOND GATE. `operator_api._authority` CALLS `_require_super_admin` (above, line ~553)
# and then unions the `core.platform_operator` registry on top; the union can only ever be a superset
# of today's answer, which is the no-lockout property `harness_operator_console.py` §A proves. With
# migrations 980/981 un-run every table read fails soft to None and the console resolves to exactly
# today's all-capability super-admin.
#
# `public_router` carries the TWO endpoints a non-operator may call — the tenant-facing platform
# status banner and a tenant admin's "who from the platform was in my company" — mounted WITHOUT the
# /operator prefix so they read as /api/v1/core/platform-notice and /api/v1/core/tenant-operator-access.
from app.modules.core import operator_api as _operator_api   # noqa: E402  (bottom-of-file mount)

router.include_router(_operator_api.router)
router.include_router(_operator_api.public_router)


# ── SUPER-ADMIN TENANT GATES (owner 2026-11-10, index §CORE-37) ─────────────────────────────────
# "have an agent asses and create a dashboard for the super admin whereby these things can be gated
# out for the respective tenants right from the get go".
#
# Mounted here for the same reason as the sub-routers above: main.py (SHARED) needs no change and the
# sub-router's own "/tenant-gates" prefix resolves to /api/v1/core/tenant-gates/*. It imports
# core.router only LAZILY (inside `_gate`), so there is no cycle.
#
# IT ADDS NO SECOND GATE: every endpoint calls `_require_super_admin` above. It also takes an
# explicit `org` rather than the middleware-rewritten `org_id`, because it is cross-tenant BY DESIGN
# and a tenant admin switching their active org must not be able to reach another tenant's gates.
from app.modules.core import tenant_gates_api as _tenant_gates_api   # noqa: E402

router.include_router(_tenant_gates_api.router)


# ── In-app DATA assistant (index §52) ───────────────────────────────────────────────────────────
# Mounted at the bottom like the other core sub-APIs. The assistant answers questions about THIS
# tenant's own data by running the platform's own reports as the signed-in user — the semantic layer
# it may see is `core/data_qa_registry`, the arithmetic is `core/data_qa_compute`, and the spend is
# authorized by the shared AI guard on purpose `data_qa` (mig 1055).
from app.modules.core import data_qa_api as _data_qa_api   # noqa: E402  (bottom-of-file mount)

router.include_router(_data_qa_api.router)
