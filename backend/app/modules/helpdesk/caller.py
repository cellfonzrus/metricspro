"""WHOSE ticket is this, and does this caller carry agent authority — ONE HOME (index §CORE-77).

FOUND BY THE DAILY ACCESS PROBE, run 346, 2026-12-11, module `helpdesk`. Every ticket-keyed handler
in this module asked the BROWSER both facts:

    def list_tickets(org_id=ORG_ID, agent: bool = False, requester: str = "", ...)
    def ticket_detail(tid, org_id=ORG_ID, agent: bool = False)

`agent` decided whether the `requester_email` bound was applied at all; `requester` decided whose
rows to bind to. The frontend computes the first in the browser
(`const isAgent = (permissions?.scope || 'all') !== 'self'`) and sends it in the query string, which
makes the browser the only thing asking — security-checklist item 3 inverted. The module's own
docstring conceded it and deferred the fix ("hardening to server-verified identity plugs into the
RBAC-enforcement work later"). This is that hardening.

★ THE CLASS is §CORE-72's, named four days earlier on the closing module: **a person-keyed read
learns whose person it is from the TOKEN, and "is this caller a manager" is a question for the
server, never a parameter the caller sends.** Helpdesk is the sibling that sweep did not reach.

★ THE BOUND AND THE FILTER ARE TWO FACTS, and keeping them apart is what stops this fix becoming a
lockout. The SERVER sets the bound (which rows exist for this caller at all); the CLIENT's `agent` /
`requester` / `view` words may only NARROW inside it. A caller's own word can shrink what they see
and can never widen it. Two separate answers come out of here for that reason:

  `authority`  — may this caller act on ANY ticket in the tenant? The server's answer alone. Asked
                 by the writes (PATCH / DELETE / comment / escalate / attach) and by every by-id
                 read, because a browser that forgets to send `agent=true` must not lock a manager
                 out of a colleague's ticket.
  `is_agent`   — should this response be SHAPED as the agent view (no requester bound on the list,
                 internal notes included)? `authority` AND the client's own word, so the employee
                 portal's `agent=false` keeps giving a manager the employee view of their own
                 tickets, exactly as it does today.

NOTHING IS RE-DERIVED HERE. Who the token is comes from `core.ai_gate.resolve_caller` (itself the
one definition, `core.router._uid_from_token` + `_resolve_caller` + the membership pick, so a login
reaching into a tenant it does not belong to resolves to nobody). Whether they are an individual
contributor comes from `storeops.router.role_is_self_scoped` — the §6j one home the nav, the payout
surfaces and the closing gate all ask, so helpdesk can never disagree with the menu about who is an
employee. Imported lazily, the same way `core/data_qa_api._caller_is_self` does it.

POSTURE, and it is the house's: a caller with NO `Authorization` header at all is an in-process
sweep, a cron or a harness, and gets `None` — UNRESTRICTED, its own words standing, exactly as
`schedule_emp_ids` returns None for those callers. A request that DOES carry a token and yet
resolves to nobody gets a BLANK email with no authority, which binds to no row: the list is empty
and every by-id read is a 404. Fail closed, with no new refusal vocabulary.
"""
from app.modules.core.auth_header import auth_str


def ticket_identity(caller, self_scoped, *, asked_agent=False):
    """PURE. The two answers above, from an already-resolved caller. DB-free and side-effect-free so
    `harness_helpdesk_ticket_identity.py` can prove the rule without a database.

    `caller` None means "nobody is holding this request" and returns None (unrestricted — see the
    posture note above). Anything else returns the identity dict; an unidentifiable caller yields a
    blank email, which matches no ticket."""
    if caller is None:
        return None
    email = str((caller or {}).get("email") or "").strip().lower()
    authority = not bool(self_scoped)
    return {"email": email, "authority": authority,
            "is_agent": bool(authority and asked_agent)}


def identity(client, authorization, org_id, *, asked_agent=False):
    """The I/O wrapper around `ticket_identity`: resolves the token, then asks the §6j one home
    whether that role is an individual contributor. Never raises — a resolver fault is treated as
    "a token we could not identify", which is the fail-closed branch, not the unrestricted one."""
    if not auth_str(authorization).strip():
        return None                      # no header at all: in-process / cron / harness
    caller = None
    try:
        from app.modules.core import ai_gate as _gate
        caller = _gate.resolve_caller(client, authorization, org_id)
    except Exception:                    # pragma: no cover - I/O guard
        caller = None
    if caller is None:
        # A token that names nobody in this org. NOT the unrestricted branch: a blank identity with
        # no authority, which binds to no row.
        return {"email": "", "authority": False, "is_agent": False}
    self_scoped = False
    try:
        from app.modules.storeops.router import role_is_self_scoped
        self_scoped = bool(role_is_self_scoped(org_id, (caller or {}).get("role")))
    except Exception:                    # pragma: no cover - I/O guard
        self_scoped = False
    return ticket_identity(caller, self_scoped, asked_agent=asked_agent)


def owns(ident, ticket):
    """Is this ticket the caller's OWN? PURE. A blank email owns nothing, so an unidentifiable
    token cannot reach a row by holding a blank `requester_email`."""
    if not ident:
        return False
    mine = str((ident or {}).get("email") or "").strip().lower()
    if not mine:
        return False
    theirs = str((ticket or {}).get("requester_email") or "").strip().lower()
    return bool(theirs) and theirs == mine


def may_reach(ident, ticket):
    """May this caller reach THIS ticket at all — the gate every by-id read and write asks.

    `None` (no token) is unrestricted, by the posture above. Otherwise it is the caller's own
    ticket, or they carry agent authority. Note this asks `authority`, NOT `is_agent`: a browser
    that omits `agent=true` must never take a manager's own screens away (★ NO LOCKOUT ★)."""
    if ident is None:
        return True
    return bool(ident.get("authority")) or owns(ident, ticket)


def requester_bound(ident, asked_requester=""):
    """The `requester_email` the LIST must be bound to, or "" for no bound.

    The server's answer first: a confined caller is bound to their own address whatever the browser
    sent — including when it sent nothing, which used to return [] and hide a rep's own tickets from
    them. An agent view has no bound; the client's `requester` is a filter applied elsewhere."""
    if ident is None:
        return str(asked_requester or "").strip()
    if ident.get("is_agent"):
        return ""
    return str(ident.get("email") or "")


def requester_stamp(ident, asked_email):
    """Whose name a NEW ticket is filed under. The mirror of `requester_bound`: a bound decides
    whose rows you may READ, this decides whose name you may WRITE.

    A confined caller files as themselves whatever the body said — the three `requester_*` fields
    were request-body values, so an employee could raise a ticket under a colleague's address and
    the tenant's notify list would be told it came from them. An agent may still file on somebody's
    behalf, which is what a manager taking a phone call does, and a tokenless in-process caller
    keeps its own word."""
    if ident is None:
        return str(asked_email or "").strip()
    if ident.get("authority"):
        return str(asked_email or "").strip()
    return str(ident.get("email") or "")
