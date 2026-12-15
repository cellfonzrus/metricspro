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
reason and a number. The numbers are a RATCHET — the lock fails if a module's count RISES, so a new
blind route cannot be added quietly, and fails if a count sits well under its pin, so a debt paid
down must be re-pinned rather than left as slack.

BOTH DIRECTIONS ARE COUNTED, from 2026-12-03 (§COMMCALC-96). The ledger pinned writes only until a
surface turned up that had gated every SAVE and left every GET beside it open — 222 of commcalc's
blind routes were reads, and none of them moved a number this file watched. `reads_cannot_ask` is
pinned per module beside `writes_cannot_ask`, with `PLATFORM_READ_CEILING` as the platform's own.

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
# that each look modest. Measured 2026-11-29: 386; the vendor-portal write of §CORE-57.1 took it to
# 385, and the 47 commcalc import routes gated on 2026-12-03 (§COMMCALC-96) take it to 358.
# storeops' 8 + storevisit's 2 are pinned by their own locks.
PLATFORM_CEILING = 358

# ── and the same ratchet for READS, added 2026-12-03 ──────────────────────────────────────────────
# ★ WHY A READ LEDGER AT ALL, and it is the §COMMCALC-96 lesson, not a tidy-up. ★ This file pinned
# `writes_cannot_ask` and nothing else, on the reading that a blind WRITE is the dangerous one. Then
# the owner's "Fix it" of 2026-12-03 landed on exactly the opposite shape: commcalc's six sweep
# config screens GATED EVERY SAVE and left every GET beside it open, so any signed-in member of the
# tenant could read back the mailbox address, the IMAP and FTP hosts, the portal URL, the filename
# routing rules — and a screenshot of a browser already signed in at the carrier. Not one of those
# reads moved a number this ledger watched. A ratchet that counts only writes cannot see a surface
# whose writes were the half somebody remembered.
#
# 470 blind reads were measured platform-wide on 2026-12-03 (222 of them in commcalc). They are
# pinned, not fixed, for the reason the write pins were: a read gate guessed for an audience nobody
# has ruled on takes a screen away from the people whose job it is, and ★ NO LOCKOUT ★ is of equal
# weight. What the pin buys is that a NEW blind read cannot be added quietly, and that paying one
# down must be re-pinned rather than left as slack.
PLATFORM_READ_CEILING = 470

# ── the modules swept by their OWN declaration ────────────────────────────────────────────────────
# Declared here rather than counted from the files, so that the lock can compare the modules it FOUND
# against a declared set BOTH WAYS (index §CORE-10, owner directive 2026-10-14). A module that leaves
# this set NAMES ITSELF instead of quietly shrinking the subjects, and a module that arrives has to be
# declared by a person. Each name must really ship `app/modules/<name>/route_authority.py`, which the
# lock also checks, so this tuple cannot drift from the tree.
SWEPT_BY_OWN_DECLARATION: tuple[str, ...] = ("storeops", "storevisit", "supply")

# ── a reason that NAMES another module, and is not borrowing its excuse (§CORE-88) ────────────────
# ★ WHY THIS INVENTORY EXISTS AND WHY IT IS SMALL. ★ `route_authority.stale_deferrals` reports any
# `why` that names another pinned module in PROSE, because that is how a borrowed excuse hides: the
# `payables` row below leaned on `account`'s reason for sixteen days and went on reading as a reason
# after `account`'s was retired. A sentence cannot go red. So a citation is either STRUCTURAL —
# `defers_to`, carrying the cited module's debt as it stood, which the lock re-checks every build —
# or it is declared here with the reason it is NOT a deferral.
#
# Reasoned, per row, the way §CORE-81's `BY_MEANS` and `OBSERVED_PARTY` are: an inventory without a
# reason per entry is an exemption nobody reviewed. Each entry is also proved NON-STALE — the lock
# reports an entry whose prose no longer makes the citation, so this map cannot outlive the sentence
# it excuses and quietly widen.
#
# A citation of a module swept by its OWN declaration (`SWEPT_BY_OWN_DECLARATION`) is not reported
# and needs no entry: such a module carries no pin here, so there is no debt that can move beneath
# the sentence. Its own lock is what holds it.
REASON_REFERENCES: dict[str, dict[str, str]] = {
    "account": {
        "notify": "names the notify SECRET — the credential its cron entrypoint is gated on, not "
                  "notify's pinned debt. Nothing about this row changes when notify's count moves.",
    },
    "hr": {
        "commcalc": "a SEVERITY COMPARISON ('the highest-severity row here after commcalc'), not a "
                    "borrowed reason: hr's own reason is the person-keyed write shape and the "
                    "2026-09-01 routing directive, which stand whatever commcalc's count does.",
    },
    "payables": {
        "account": "names the 2026-12-13 finance RULING as the thing the owner must extend or "
                   "decline for this module — the open question itself, which is this row's own "
                   "reason. It is deliberately NOT a deferral any more; that is what §CORE-88 is.",
    },
}

# ── the ledger: module → the debt it carries and why it is not closed in this change ──────────────
# `writes_cannot_ask` is the count measured on 2026-11-29. It may only go DOWN.
BOOTSTRAP: dict[str, dict] = {
    "account": {
        # ★ RE-PINNED DOWN 2026-12-13, because the owner ruled ★ (§CORE-80). This pin's `why` said
        # the audience was "not mine to guess" — and the OWNER DIRECTIVE of 2026-12-13 guessed
        # nothing: *"The access to finance should be limited to the people who are allowed for the
        # role access. Nobody else can see that. Also, this is only limited to the admin right now
        # for all companies."* So the debt was paid rather than carried: every route of this module
        # now asks `account/router.require_finance_access`, the royalty router asks the same gate on
        # its APIRouter, and `finance_statements` is tickable per role. Writes 23 -> 13, reads
        # 28 -> 10. A ratchet that reports an IMPROVEMENT is re-pinned, never left as slack.
        "writes_cannot_ask": 13,
        "reads_cannot_ask": 10,
        "why": "the remainder are the cron entrypoint (gated on the notify secret, no role to ask) "
               "and routes this sweep cannot see the gate of, because it is declared on the "
               "APIRouter rather than in the body; who may read finance is ruled and enforced "
               "(index §CORE-80, harness_finance_read_needs_a_grant.py)",
    },
    "approvals": {
        "writes_cannot_ask": 0,
        "reads_cannot_ask": 0,
        "why": "already clean — pinned at zero so a new blind write here fails the build",
    },
    "asset": {
        "writes_cannot_ask": 18,
        "reads_cannot_ask": 28,
        "why": "purchase-order and inventory writes; _require_po_admin already exists and is the "
               "likely gate for most, but it degrades open on an unresolved caller and that choice "
               "is the owner's to confirm before it is spread",
    },
    "billing": {
        "writes_cannot_ask": 0,
        "reads_cannot_ask": 1,
        "why": "already clean — pinned at zero",
    },
    "chat": {
        "writes_cannot_ask": 0,
        "reads_cannot_ask": 0,
        "why": "already clean — pinned at zero",
    },
    "closing": {
        "writes_cannot_ask": 27,
        "reads_cannot_ask": 25,
        "why": "daily-closing writes are made BY the rep on the shop floor, so the audience is wide "
               "by design and narrowing it wrongly is a lockout; needs the closing surface's own "
               "declaration of who submits versus who corrects",
    },
    "commcalc": {
        # 153 → 150 on 2026-12-11. Measured 151 on main and 150 with this change, so the pin was
        # already stale high by 2 (inside PIN_SLACK) and gating one more write pushed it past the
        # slack — which is the ratchet doing its job, not an obstacle. The one paid down here is
        # POST /kpi-actuals (§COMMCALC-119.8): a hand-entered KPI figure stopped being report-only
        # the day the eighth KPI became payable and the qualification gate started reading a
        # rep-scope row, so the write now asks `_require_commission_admin`.
        "writes_cannot_ask": 150,
        "reads_cannot_ask": 222,
        "why": "the largest module and the one holding the vendor/carrier portal logins; the single "
               "biggest piece of this debt and the next one to pay down, module by surface — "
               "POST /data-sources/{sid}/live-login/start is the sibling of the supply route this "
               "change gates (§CORE-57.1) and is named here so nobody re-derives it",
    },
    "core": {
        "writes_cannot_ask": 8,
        "reads_cannot_ask": 18,
        "why": "the RBAC writes themselves were gated on 2026-08-05 (harness_privesc_rbac_gates); "
               "what remains is setup/utility, to be swept with core's own vocabulary",
    },
    "crm": {"writes_cannot_ask": 3, "reads_cannot_ask": 1, "why": "lead writes; audience not yet declared"},
    "helpdesk": {
        "writes_cannot_ask": 19,
        "reads_cannot_ask": 10,
        "why": "PAID DOWN 2026-12-11 (§CORE-78, access probe run 346): the module's declaration now "
               "exists — `helpdesk/caller.py` answers whose ticket this is and whether the caller "
               "carries agent authority — and all NINE ticket-keyed routes dereference it, which is "
               "the 25/13 -> 19/10 here. What remains is the per-org CONFIG surface (categories, "
               "priorities, statuses, teams, custom fields, SLA) and the support console, which "
               "`rep_surface` refuses at the door with `not_your_access`: an admin-only vocabulary, "
               "not a person-keyed row, so it needs the module's own admin declaration rather than "
               "this one",
    },
    "hr": {
        "writes_cannot_ask": 34,
        "reads_cannot_ask": 17,
        "why": "person-keyed writes — the §STOREOPS-07.65 shape, and the highest-severity row here "
               "after commcalc; routes to the payroll-workforce-agent (2026-09-01 directive), so it "
               "is reported rather than guessed at by this pass",
    },
    "marketing": {"writes_cannot_ask": 0, "reads_cannot_ask": 10, "why": "already clean — pinned at zero"},
    "notify": {
        "writes_cannot_ask": 11,
        "reads_cannot_ask": 8,
        "why": "several are scheduler entrypoints carrying a shared secret rather than a user token "
               "(gated, of a different principal); telling those apart needs notify's own "
               "SECRET_GATES vocabulary",
    },
    "payables": {
        # ★ THIS ROW IS WHY §CORE-88 EXISTS. ★ Until 2026-12-15 its whole reason was *"payment
        # writes; finance-owned, same reason as account"* — a reason BORROWED, not stated. On
        # 2026-12-13 the owner ruled on that very audience, `account` paid its debt down and was
        # re-pinned 23/28 -> 13/10 (§CORE-80), and nothing brought this row back in front of a
        # person, because prose cannot go red. The borrowed reason outlived the reason it borrowed,
        # inside a security control. It now states a reason of its OWN, and `stale_deferrals` makes
        # any future borrowing structural and checkable.
        #
        # MEASURED on production 2026-12-15 by access-probe run 350, and the numbers below are the
        # sweep's, not a count by hand: all 21 operations of this module, 14 reads and 7 writes,
        # take no `authorization` parameter and carry no `Depends(...)` gate, and the module ships
        # no gate vocabulary at all — `require_`, `Header(` and `authorization` do not occur in any
        # of its 16 files. It is mounted as a bare `APIRouter()`. So unlike `account`, there was no
        # `require_org` here for §CORE-80's sweep to upgrade, which is precisely why it survived
        # that change: the sweep replaced a gate that authorized nobody, and this module had none.
        # Measured the same day: a stranger gets 401 on all 14 reads and a confined employee gets
        # 403 `not_your_access` on all 14, so the exposed population is the tenant's signed-in
        # NON-confined logins — the same population §CORE-80's docstring measured at 24 active
        # non-admin logins across four tenants for the books.
        #
        # NOT PAID DOWN HERE, and that is deliberate: who may read vendor payables, the cash
        # calendar and the owed-by-date money is a POLICY question the owner's 2026-12-13 ruling
        # settled for *finance*, and whether this module is inside that word is his call, not this
        # pass's. ★ NO LOCKOUT ★ is of equal weight — the Priority and cash-calendar screens are
        # used on the floor, and gating them to `finance_statements` on a guess takes a screen away
        # from the people whose job it is. Surfaced to the owner 2026-12-15.
        "writes_cannot_ask": 7,
        "reads_cannot_ask": 14,
        "why": "vendor-payables and expected-receipt money, with NO gate vocabulary of its own: all "
               "21 operations are blind and the module never asks who is calling, so every "
               "signed-in non-confined login of the tenant is equal here. The audience is a policy "
               "question in front of the owner (2026-12-15) — the `account` ruling of 2026-12-13 "
               "settled it for the books, and whether this module is inside that word is his to "
               "say; guessing it is a lockout. Reported, pinned, not guessed at.",
    },
    "pos": {"writes_cannot_ask": 19, "reads_cannot_ask": 39, "why": "till and transaction writes made by the rep on the floor"},
    "recovery": {"writes_cannot_ask": 6, "reads_cannot_ask": 5, "why": "recovery-case writes; audience not yet declared"},
    "referral": {"writes_cannot_ask": 1, "reads_cannot_ask": 1, "why": "one write; swept with referral's own vocabulary"},
    "remediation": {"writes_cannot_ask": 3, "reads_cannot_ask": 4, "why": "remediation writes; audience not yet declared"},
    "vision": {"writes_cannot_ask": 7, "reads_cannot_ask": 1, "why": "image-intake writes; audience not yet declared"},
}
