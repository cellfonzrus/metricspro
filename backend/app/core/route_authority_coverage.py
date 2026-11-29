"""ONE HOME — which modules the route-authority sweep covers, and what debt each one still carries.

Index §CORE-57. A DECLARATION: no AST, no database, no logic. `harness_route_authority_platform.py`
reads it and `app.core.route_authority.sweep_platform()` supplies the measurement.

WHY A LEDGER AND NOT A CLEAN BILL. On 2026-11-29 the daily security pass (§CORE-42) measured every
module's routes for the first time and found **386 write routes that take no `authorization`
parameter and carry no `Depends(...)` gate** — they cannot ask who is calling. Three modules had
been found one at a time on three consecutive days (`storeops` §STOREOPS-07.8, `storevisit`
§CORE-55, `supply` §CORE-57.1), each time by the rotation stumbling onto it, because the control was
opt-in per module. Gating 386 routes in one change would be a worse defect than the one it cures:
★ NO LOCKOUT ★ is of equal weight, and a gate guessed for a route whose audience nobody has thought
about takes a screen away from the people whose job it is.

So the debt is DECLARED instead of discovered: every routed module is either swept by its own
`route_authority.py` (gate vocabulary + named excuses, read by its own lock) or pinned here with a
reason and a number. The number is a RATCHET — the lock fails if a module's count RISES, so a new
blind write cannot be added quietly, and fails if a count sits well under its pin, so a debt paid
down must be re-pinned rather than left as slack.

WHAT A PIN IS NOT. It is not a judgement that the routes are safe. Authentication still applies
(the tenant middleware refuses a stranger before route matching), `rep_surface` still confines an
individual contributor, and `require_module` still checks the tenant's entitlement. A pinned route
is one where **every signed-in person in the tenant is equal, whatever the UI shows them** — the
shape the owner ruled on for core's RBAC endpoints on 2026-08-05.

HOW TO PAY ONE DOWN (the intended use of this file): give the module its own `route_authority.py`
declaring its OWN gate vocabulary (never another module's — owner directive 2026-10-30) and its
named excuses, gate or excuse every route, add its lock to `security.yml`, and DELETE its row here.
`storeops`, `storevisit` and `supply` are the worked examples.
"""
from __future__ import annotations

# How far under its pin a module may sit before the lock asks for the pin to be lowered. Small on
# purpose: the ratchet stops biting the moment the slack is wide enough to hide a new instance.
PIN_SLACK = 2

# The whole platform's ceiling, so that splitting a module cannot launder its debt into two rows
# that each look modest. Measured 2026-11-29: 386; the vendor-portal write this change gates takes the count to 385
# and storeops' 8 + storevisit's 2 are pinned by their own locks.
PLATFORM_CEILING = 385

# ── the modules swept by their OWN declaration ────────────────────────────────────────────────────
# Declared here rather than counted from the files, so that the lock can compare the modules it FOUND
# against a declared set BOTH WAYS (index §CORE-10, owner directive 2026-10-14). A module that leaves
# this set NAMES ITSELF instead of quietly shrinking the subjects, and a module that arrives has to be
# declared by a person. Each name must really ship `app/modules/<name>/route_authority.py`, which the
# lock also checks, so this tuple cannot drift from the tree.
SWEPT_BY_OWN_DECLARATION: tuple[str, ...] = ("storeops", "storevisit", "supply")

# ── the ledger: module → the debt it carries and why it is not closed in this change ──────────────
# `writes_cannot_ask` is the count measured on 2026-11-29. It may only go DOWN.
BOOTSTRAP: dict[str, dict] = {
    "account": {
        "writes_cannot_ask": 23,
        "why": "statement/close writes; their audience is the finance owner's call (finance-agent "
               "owns this module per the 2026-09-02 directive), so the gate is not mine to guess",
    },
    "approvals": {
        "writes_cannot_ask": 0,
        "why": "already clean — pinned at zero so a new blind write here fails the build",
    },
    "asset": {
        "writes_cannot_ask": 18,
        "why": "purchase-order and inventory writes; _require_po_admin already exists and is the "
               "likely gate for most, but it degrades open on an unresolved caller and that choice "
               "is the owner's to confirm before it is spread",
    },
    "billing": {
        "writes_cannot_ask": 0,
        "why": "already clean — pinned at zero",
    },
    "chat": {
        "writes_cannot_ask": 0,
        "why": "already clean — pinned at zero",
    },
    "closing": {
        "writes_cannot_ask": 27,
        "why": "daily-closing writes are made BY the rep on the shop floor, so the audience is wide "
               "by design and narrowing it wrongly is a lockout; needs the closing surface's own "
               "declaration of who submits versus who corrects",
    },
    "commcalc": {
        "writes_cannot_ask": 180,
        "why": "the largest module and the one holding the vendor/carrier portal logins; the single "
               "biggest piece of this debt and the next one to pay down, module by surface — "
               "POST /data-sources/{sid}/live-login/start is the sibling of the supply route this "
               "change gates (§CORE-57.1) and is named here so nobody re-derives it",
    },
    "core": {
        "writes_cannot_ask": 8,
        "why": "the RBAC writes themselves were gated on 2026-08-05 (harness_privesc_rbac_gates); "
               "what remains is setup/utility, to be swept with core's own vocabulary",
    },
    "crm": {"writes_cannot_ask": 3, "why": "lead writes; audience not yet declared"},
    "helpdesk": {
        "writes_cannot_ask": 25,
        "why": "ticket writes are deliberately rep-reachable (a rep raises a ticket); which of them "
               "are the agent's and which the requester's needs the module's own declaration",
    },
    "hr": {
        "writes_cannot_ask": 34,
        "why": "person-keyed writes — the §STOREOPS-07.65 shape, and the highest-severity row here "
               "after commcalc; routes to the payroll-workforce-agent (2026-09-01 directive), so it "
               "is reported rather than guessed at by this pass",
    },
    "marketing": {"writes_cannot_ask": 0, "why": "already clean — pinned at zero"},
    "notify": {
        "writes_cannot_ask": 11,
        "why": "several are scheduler entrypoints carrying a shared secret rather than a user token "
               "(gated, of a different principal); telling those apart needs notify's own "
               "SECRET_GATES vocabulary",
    },
    "payables": {"writes_cannot_ask": 7, "why": "payment writes; finance-owned, same reason as account"},
    "pos": {"writes_cannot_ask": 19, "why": "till and transaction writes made by the rep on the floor"},
    "recovery": {"writes_cannot_ask": 6, "why": "recovery-case writes; audience not yet declared"},
    "referral": {"writes_cannot_ask": 1, "why": "one write; swept with referral's own vocabulary"},
    "remediation": {"writes_cannot_ask": 3, "why": "remediation writes; audience not yet declared"},
    "vision": {"writes_cannot_ask": 7, "why": "image-intake writes; audience not yet declared"},
}
