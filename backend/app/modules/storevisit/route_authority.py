"""ONE HOME — does a storevisit route ASK WHO IS CALLING?

Index §CORE-55. Built 2026-11-28 by the daily security pass (§CORE-42), which probed `storevisit`.

WHAT THE PROBE MEASURED, and what it could not. A stranger is refused on every storevisit path:
`GET /visits`, `/visits/{id}`, `/visits/{id}/action`, `/visits/{id}/todos`, `/stores`, `/config`,
`/scheduled-rep`, `/visit-quota-config` and `/visit-priority-rules` all answer
`401 {"detail":"authentication required"}`, hand-verified against api.metricspro.tech, and the write
oracle (an unauthenticated read sent to a write-only path) is 401 rather than 405 on
`/visits/{id}/signoff`, `/submit` and `/action-plan`, so the gate fires BEFORE route matching.
`app.core.rep_surface.api_allowed` refuses a confined employee EVERY storevisit path, so the Manan
shape is declared closed here too.

THE DEFECT IS THE BLAST RADIUS, and it is an asymmetry INSIDE one module. `visit_plan_router.py`
(the DM plan surface) asks who is calling on all nine of its writes. `router.py` (the visit
lifecycle) asks on its four SETTINGS writes and on NONE of its seven visit writes — they take no
`authorization` parameter at all, so they cannot ask. A route that cannot ask has only the tenant as
a boundary: every signed-in person in that tenant is equal on it, whatever the UI draws. That is the
owner's own 2026-08-05 ruling (`harness_privesc_rbac_gates`: *"these endpoints self-gated on nothing
but the UI hiding the control"*) and §STOREOPS-07.65 and §STOREOPS-07.8, now a third time.

NOT MEASURED, said plainly: no signed-in persona exists in this environment, so NONE of the
signed-in reach was reproduced from outside. The asymmetry is a source reading plus the sibling
comparison; the stranger's refusal is a measurement.

THE GATE ALREADY EXISTED and this module introduces no new rule.
`require_not_individual_contributor` (storeops/router, owner directive 2026-11-20) is the house
answer to "this act is a manager's", it tests no role NAME so it holds for every tenant, and it
FAILS OPEN where it cannot identify the caller — so wiring it strands no in-process sweep and no
tenant with logins off. It is also exactly consistent with the declaration already in force:
`rep_surface` carves every storevisit path out for a confined employee, so gating on "not an
individual contributor" narrows the audience to the one the declaration already names. ★ NO
LOCKOUT ★ — a district manager is not a self-scoped role, so the people whose job this is keep the
screen.

WHAT IS *NOT* FIXED HERE, because it is the owner's ruling and not an agent's guess:
`POST /visits/{id}/signoff` takes the signer's name from the request BODY. The frontend types it
into a text box on the DM's own device — the rep signs on the DM's tablet — so "the server decides
who signed" would BREAK the real workflow rather than secure it. The sign-off is a captured
attestation, not an identity claim, and whether that is strong enough for the owner is his call.
Reported to the thread, deliberately not changed.
"""
from __future__ import annotations

import os

from app.core import route_authority as _ra

# ── the vocabulary of ASKING, for THIS module ─────────────────────────────────────────────────────
# Each name is a helper that resolves the CALLER and refuses somebody, and each already exists.
AUTHORITY_GATES = (
    "require_not_individual_contributor",   # storeops/router — THE gate for a manager act (2026-11-20)
    "_can_edit_visit_setting",   # storevisit — may this caller change the tenant's visit setup
    "_caller_perms",             # storevisit — resolves the caller to their permissions
    "_require_manager",          # storevisit/visit_plan_router — "a manager, not a plain rep"
    "scope_keyset",              # core/scope — the caller's store span, applied to rows
    "caller_scope",
)

# A scheduler entrypoint carries a SHARED SECRET instead of a user token. That is asking too — of a
# different principal — so it is gated, not ungated.
SECRET_GATES = ("verify_notify_secret", "x_notify_secret", "x_cron_secret")

# ── the reads not gated, each excused BY NAME with a reason ───────────────────────────────────────
# A ratchet, never a licence: this map may only SHRINK. A read is excused when it returns the
# tenant's own setup VOCABULARY — which every signed-in person in that tenant may legitimately see —
# rather than a named person's or another store's facts.
EXCUSED_READS = {
    "GET /config": "the tenant's own visit setup; its PUT sibling gates",
    "GET /checklist-items": "the tenant's checklist vocabulary; all three writes gate",
    "GET /stores": "the tenant's store list, same facts as the declared /storeops/stores",
    "GET /health": "a liveness word, no tenant rows",
    "GET /visit-quota-config": "one tenant-level quota policy row; its PUT sibling gates",
    "GET /visit-priority-rules": "the tenant's own priority vocabulary; its PUT/DELETE gate",
    "GET /visit-priority-options": "a static list of orderable column names",
    "GET /visit-plan/health": "a liveness word, no tenant rows",
    # The per-visit READS stay the owner's audience ruling, §CORE-55.2 — they are a DM's write-up of
    # a store, readable by any signed-in non-confined person in the tenant. Named, not hidden.
    "GET /visits": "a DM's own visit list, org-scoped; narrowing is the owner's ruling, §CORE-55.2",
    "GET /visits/{visit_id}": "same debt, §CORE-55.2",
    "GET /visits/{visit_id}/action": "same debt, §CORE-55.2",
    "GET /visits/{visit_id}/todos": "same debt, §CORE-55.2",
    "GET /scheduled-rep": "who was rostered at a store on a date; same debt, §CORE-55.2",
    # Said plainly rather than quietly: this one TAKES `authorization` and never reads it, so it
    # LOOKS gated and is not — which is worse than not taking it, because a reader stops asking.
    # It returns the tenant's own alert settings plus its notification recipient list (manager
    # names and channels, no store or person facts beyond that). Same owner ruling, §CORE-55.2.
    "GET /alerts/config": "the tenant's own alert setup + recipient list; takes authorization "
                          "and ignores it, named here so that is visible, §CORE-55.2",
}


def classify_routes() -> list[dict]:
    """Every storevisit route, with how (and whether) it asks who is calling."""
    return _ra.classify_routes(
        os.path.dirname(os.path.abspath(__file__)),
        gates=AUTHORITY_GATES,
        secret_gates=SECRET_GATES,
        skip_files=(os.path.basename(__file__),),
    )


def ungated_writes(rows=None) -> list[dict]:
    """Every WRITE route that asks nobody. This list must stay EMPTY."""
    return _ra.ungated_writes(rows if rows is not None else classify_routes())


def ungated_reads(rows=None) -> list[dict]:
    """Every READ route that asks nobody and is NOT excused by name above."""
    return _ra.ungated_reads(rows if rows is not None else classify_routes(), EXCUSED_READS)
