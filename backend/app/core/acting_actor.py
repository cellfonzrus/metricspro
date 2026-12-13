"""WHO DID THIS — the ONE home for the human stamped on an audited row.

Found by the adversarial access probe (§CORE-42) on 2026-12-12, module `hr`: every HR read refused
correctly, so the next question was what those surfaces RECORD. "Who did this" had three answers and
none of them was reliably the human who acted:

  1. `hr/router._log_event` recorded whatever its caller handed it, and the caller handed it a field
     THE BROWSER COMPUTED (`actor: user?.full_name || user?.email || 'HR'`). The HR onboarding
     history — documents verified, a COMPLIANCE BLOCK OVERRIDDEN, a signed form deleted — was
     attacker-typed text, printed back on the screen as "by {e.actor}".
  2. `commcalc/router._caller_uid`, §19.34's declared one home, resolved the EFFECTIVE uid — which
     under admin "view as employee" is the IMPERSONATED EMPLOYEE. `core/router._uid_from_token`'s own
     docstring already said the audit trail must use `_real_uid_from_token`: the rule was declared
     and the one home did not follow it.
  3. `core/onboarding._actor` was a third private resolution of the same question.

THE CLASS: the actor on an audited row is taken from the REQUEST, or from the impersonation-swapped
identity, while `tenant_middleware._set_actor` has already resolved and published the real login on
every authenticated path. This module is that published fact, read once, so no caller re-answers it.

THE RULES, in order:
  · THE CLAIM IS NEVER THE RECORD. A value that came from the request — body field, query param,
    form field — cannot name the actor. `audited_actor(claimed=...)` accepts it only to ignore it,
    so a call site can SAY where the value came from and a reader can see it carries no weight.
  · THE REAL HUMAN, NOT THE IMPERSONATED ONE. `caller_uid` reads the middleware's published uid,
    which is the verified login before any impersonation swap, and falls back to
    `_real_uid_from_token` — never `_uid_from_token`.
  · A UID OR NONE, NEVER A SENTINEL (§19.34). Anything that is not a canonical UUID is None; the
    database's own "unknown" is NULL and a reader shows "system" for it
    (`frontend/src/lib/actor.ts::actorLabel`). Display of a resolved uid goes through the existing
    one home `app/core/actors.py` — this module answers WHO, never what it looks like.
  · A SERVER LABEL is the only non-uid value that may be recorded, and only when no human resolves
    at all (the public onboarding token portal, cron, automation, RBAC off). It is chosen by the
    ROUTE, in code, never by the caller.
  · NEVER RAISES. An audit stamp must not be able to fail an operation.

Locked by `backend/harness_audit_actor_one_home.py` (§CORE-79).
"""
import uuid as _uuid


def _canonical(v):
    """A canonical actor UUID string, or None. §19.34: never a sentinel, never a non-UUID."""
    try:
        return str(_uuid.UUID(str(v or "").strip()))
    except (ValueError, TypeError, AttributeError):
        return None


def _published_uid():
    """The real login this request was verified as, as the middleware published it."""
    try:
        from app.core import tenant_middleware as _tm
        return (_tm._get_actor() or {}).get("uid")
    except Exception:
        return None


def caller_uid(authorization=""):
    """THE REAL HUMAN acting on this request, as a canonical UUID string, or None.

    Prefers the already-validated identity the middleware published for this request; falls back to
    re-verifying the header for an in-process caller that never ran the middleware. Impersonation
    cannot change the answer: both sources are the REAL login.
    """
    uid = _canonical(_published_uid())
    if uid:
        return uid
    try:
        from app.modules.core.router import _real_uid_from_token
        return _canonical(_real_uid_from_token(authorization))
    except Exception:
        return None


def audited_actor(server_label="", claimed="", authorization=""):
    """WHAT GOES IN THE ACTOR COLUMN of an audited row.

    The resolved real human when there is one; otherwise the ROUTE's own `server_label` (a word the
    code chose, such as "employee" or "system") or None. `claimed` is whatever arrived in the
    request and is ALWAYS ignored — it is a parameter so that a call site can name the value it used
    to trust and a reviewer can see that it no longer counts.
    """
    uid = caller_uid(authorization)
    if uid:
        return uid
    label = str(server_label or "").strip()
    return label or None


def audited_actor_label(server_label="", claimed="", authorization=""):
    """THE SAME ANSWER, IN THE SHAPE A SCREEN PRINTS RAW (index §CORE-81).

    `audited_actor` returns a UUID, which is right for a column whose read path renders through
    `core.actors.label_rows`. Most of this platform's "who did this" columns are not read that way —
    `daily_closing.expense_approved_by`, `remediation_request.requested_by`, `ticket_comments.author`
    are printed straight onto a screen. Converting those to uuids would answer the security question
    and take the name off the page, which is the ★ NO LOCKOUT ★ defect of equal weight.

    So this is the readable shape of the SAME published fact: the real login's email, else its
    employee id, else its full name, else — only when no human resolves at all — the route's own
    `server_label`. It is NOT a second answer to "who acted": both shapes read `caller_uid`, the
    middleware's verified real login, and neither can be handed the caller's claim. A call site picks
    by what its column displays, never by what it would like recorded.

    `claimed` is accepted only to be ignored, exactly as in `audited_actor`, so a reader can see what
    the call site used to trust. NEVER RAISES.
    """
    uid = caller_uid(authorization)
    if not uid:
        return str(server_label or "").strip() or None
    try:
        from app.core.tenant_middleware import caller_app_user
        row = caller_app_user(uid, "email,employee_id,full_name") or {}
    except Exception:
        # An ambiguous tenant raises TenantChoiceRequired, and PostgREST can be down. A stamp must
        # never fail the operation it describes: fall back to the uid, which is honest if ugly.
        row = {}
    for key in ("email", "employee_id", "full_name"):
        val = str(row.get(key) or "").strip()
        if val:
            return val[:200]
    return uid
