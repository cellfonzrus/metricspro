"""DEFAULT-CLOSED page-level DATA_GRANT gates for the finance module — THE one answer to "who may
read the books" (owner directives 2026-07-29 and 2026-12-13).

Started as two report surfaces (**Residual per Subscriber**, **Trends — all metrics**), neither of
which had any page-level permission gate. Extended 2026-12-13 (index §CORE-80) to the WHOLE module:
`FINANCE_STATEMENTS` gates the P&L, balance sheet, cash flow, overview, journal, chart of accounts,
reconciliations, royalty and the cost/profit centres, because 31 of the Account module's 35
endpoints asked only `require_org` — which checks that an org id is non-empty and authorizes
nobody.

SAME SHAPE AS THE EXISTING `device_commission` GRANT — deliberately not a new pattern. Mirrors
`commcalc/device_history.device_commission_allowed` + `commcalc/router._can_view_device_commission`:

    super_admin                                    -> allow
    role == 'admin'                                -> allow
    key in perms.modules   OR  perms.data[key]     -> allow
    else                                           -> DENY

★ `perms.scope` IS DELIBERATELY NOT READ ★ (owner directive 2026-12-13) — it was, and it was the
defect: a reporting SPAN was standing in for a PERMISSION. See SCOPE_IS_NEVER_A_GRANT below.

DEFAULT-CLOSED. Unlike `carrier_residual` — which is only enforced when a tenant sets
`residual_visibility='permissioned'`, i.e. effectively default-OPEN — these two keys restrict the
report until a role is EXPLICITLY granted one. Any resolution failure (missing/!bearer/invalid token,
core unavailable, DB hiccup) **degrades CLOSED**: this gate can only ever hide a report behind the lock
note, never leak one. That is the opposite of `_can_view_carrier_residual`'s open-on-error posture and
is intentional for a default-closed grant.

Caller resolution goes through CORE (`app.modules.core.router._uid_from_token` / `_resolve_caller`) —
IMPORTED, never edited (core/** is on the SHARED list, AGENT_CONTRACT §1).

Frontend mirror: `hasDataGrant(perms, '<key>')` from `frontend/src/lib/rbac.ts` (SHARED — READ, not
edited). The two rows for rbac.ts's `DATA_GRANTS` registry are filed under `## NEEDS CORE` in
`docs/handoffs/finance.md`. **The gate works before that registry edit lands** — it reads the role's own
`permissions` JSONB; the registry only makes the keys tickable in the Roles UI. Until then: admins pass,
everyone else gets the 403 / lock note (ship-safe, no half state).

NOT MONEY-TOUCHING: no chart of accounts, booking rule, COGS rate, recon formula or billing plan is read
or changed here, and no number moves. It only decides WHO MAY READ two already-computed reports.
"""
from app.core import data_grant as _dg   # THE home of the grant rule
from fastapi import HTTPException

# ── grant keys (must stay identical to the rbac.ts DATA_GRANTS keys filed under NEEDS CORE) ─────────
RESIDUAL_PER_SUB = "residual_per_sub"
ACCOUNT_TRENDS = "account_trends"
# Company valuation (roadmap Phase 5, 2026-09-02): the single most sensitive finance read — a
# dollar range on the whole business. Its OWN default-closed key (admins / scope-'all' pass as
# always); deliberately NOT bundled under account_trends, so a charts grantee does not silently
# see a company valuation.
COMPANY_VALUATION = "company_valuation"
# THE BOOKS (owner directive 2026-12-13): the P&L, balance sheet, cash flow, overview, journal,
# chart of accounts, reconciliations, royalty and cost/profit centres — every figure the Account
# module serves. Default-closed and ADMIN-ONLY until an admin ticks it on a role, which is the
# directive word for word: *"this is only limited to the admin right now for all companies"*.
# ONE key for the whole module deliberately: the owner asked for one answer to "who may see
# finance", and a taxonomy he did not ask for is a taxonomy nobody maintains.
FINANCE_STATEMENTS = "finance_statements"
# ★ THE SALARY DRILL-DOWN (owner directive 2026-12-16) ★ — *"only admin can drill down, the others do
# not even have the option to click so they feel they are missing out - it shoulud not give them a
# message that they are not allowed - gate them out as defualt but add option in roles to change"*.
#
# ITS OWN KEY, NOT `finance_statements`. Opening a salary figure names PEOPLE and what each of them
# earns — strictly more sensitive than the line it sits on, exactly as `company_valuation` is
# deliberately not bundled under `account_trends`. A store manager who may legitimately read their
# store's wages line must not thereby read their colleagues' pay.
#
# AND THE REFUSAL IS SILENT ON THE SCREEN. The client holds the same answer (rbac.ts
# `hasDataGrant`), and an ungranted reader is served a figure with NO drill affordance at all —
# nothing to click, no lock note, no "you are not allowed". The 403 below still exists because the
# browser is never trusted (security item 3): it is what a hand-made request gets, not what a person
# sees.
SALARY_DRILLDOWN = "salary_drilldown"

#: Who may CHANGE the replenishment-bracket declarations — the window rule and the band grid
#: (index §COMMCALC-147). Default-closed like every key here, so it is administrators only until an
#: admin grants it on a role, which is the owner's 2027-01-01 ask ("the grid could be customizable
#: with admin rights") expressed as a grant rather than as a page the browser happens to hide.
#:
#: It gates the WRITES only. Every one of the five bracket screens stays readable to whoever may see
#: commissions: a band threshold is something a manager has to be able to read to act on, and
#: gating the read would hide the target from the people chasing it.
MR_BRACKET_DECLARE = "mr_bracket_declare"

# Human labels used in the 403 message (the message always NAMES the permission the caller needs).
REPORT_LABELS = {
    RESIDUAL_PER_SUB: "Residual per Subscriber",
    ACCOUNT_TRENDS: "Trends (all metrics)",
    COMPANY_VALUATION: "Company valuation",
    FINANCE_STATEMENTS: "Finance (P&L, balance sheet, cash flow, journal, royalty)",
    SALARY_DRILLDOWN: "Salary drill-down (who makes up a labour figure)",
    MR_BRACKET_DECLARE: "Replenishment bracket rule and grid (changing it)",
}

# ★ A GATE ON A FIGURE IS NOT A GATE ON A PAGE ★ (the §58.9 doctrine, stated for the registry)
#
# Most keys here OPEN something: without one, the page is not served at all. `salary_drilldown` is
# different in kind — it gates a DRILL INSIDE a page the caller may already read, so holding it does
# not open the Accounts module and lacking it does not close it. The `/accounts` layout must gate on
# the page keys ALONE, or a reader granted only the drill-down would be handed the books.
#
# DERIVED, never hand-listed: a key added to REPORT_LABELS tomorrow is a PAGE key unless it is named
# here, which is the safe direction (a new key closes a page rather than silently opening one), and
# a size assertion over a derived set is what §CORE-10 forbids.
FIGURE_GRANTS = (SALARY_DRILLDOWN,)
FINANCE_PAGE_GRANTS = tuple(k for k in REPORT_LABELS if k not in FIGURE_GRANTS)

# ★ A REPORTING SCOPE IS NOT A PERMISSION ★ (owner directive 2026-12-13, measured defect)
#
# `grant_allowed` used to pass any caller whose role carried `perms.scope == 'all'`. That key is the
# REPORTING SPAN — *whose* stores a role may report on — and it was standing in for *which* numbers
# a role may read. Measured read-only across four tenants on 2026-12-13: 5 active non-admin logins
# (one `executive`, two `accountant`, two `market_manager`) passed every gate in this module having
# never been granted one, and each of those keys' own help text in `rbac.ts` already claimed
# "DEFAULT-CLOSED — admin-only until granted". The code did not keep the promise the screen made.
#
# EVERY KEY THIS MODULE GATES IS A FINANCE KEY, so the rule is stated once for the module rather
# than as a per-key exception list: scope is never a grant here, and a key added later inherits the
# rule instead of having to remember it. Roles that legitimately default-open for company-wide
# callers (`carrier_commission_view`, `closing_pick_any_employee`) are NOT gated here and are
# untouched — they live in their own modules' gates.
#
# NOT A WIDENING: nothing that was refused becomes allowed. The only movement is refusal.
# Reads the one home, so the module-level statement and the gate cannot disagree.
SCOPE_IS_NEVER_A_GRANT = _dg.SCOPE_IS_NEVER_A_GRANT


def grant_allowed(caller, key):
    """PURE over an already-resolved caller dict (no I/O, no globals) — the unit-testable core of the
    gate, exactly like `device_history.device_commission_allowed`:
        super_admin / role=='admin'                                      -> True
        `key` in perms.modules, or truthy perms.data[key]                -> True
        anything else (including caller=None)                            -> False
    `perms.modules` may be a list (backend seeds) or a dict (Roles UI writes) — `in` handles both."""
    # ★ SCOPE DELIBERATELY NOT READ ★ — see SCOPE_IS_NEVER_A_GRANT above. §CORE-80 stated the rule
    # here, for finance alone; the owner then asked for the product's other default-closed grants to
    # be closed the same way, and eight private copies of this resolution is why that was a change
    # and not a tick. The rule now has ONE home and this is its dereference (index §CORE-83).
    return _dg.holds(caller, key)


def any_grant_allowed(caller, keys):
    """True if the caller holds ANY of `keys`. Used where one endpoint feeds two gated reports (the
    residual-per-sub aggregate is charted by the Trends hub too, so `account_trends` must be able to
    read it — a Trends grantee already sees that series on their own page)."""
    return any(grant_allowed(caller, k) for k in (keys or ()))


def _resolve_caller_safe(authorization):
    """Resolve the bearer token to core's caller dict; None on ANY failure (→ deny). Imports core
    lazily so this module never participates in an import cycle and so an absent/renamed core symbol
    degrades closed instead of breaking finance at import time."""
    try:
        from app.modules.core.router import _uid_from_token, _resolve_caller
        from app.core.database import get_supabase
        uid = _uid_from_token(authorization)
        if not uid:
            return None
        return _resolve_caller(get_supabase(), uid)
    except Exception:
        return None


def can_view_report(authorization, keys):
    """Gate over the raw Authorization header. DEGRADES CLOSED on any error."""
    try:
        ks = (keys,) if isinstance(keys, str) else tuple(keys or ())
        return any_grant_allowed(_resolve_caller_safe(authorization), ks)
    except Exception:
        return False


def require_report_grant(authorization, keys, report=None):
    """Raise 403 (message NAMES the permission) unless the caller holds one of `keys`. Call it at the
    TOP of every endpoint that serves a gated report, right after `require_org`."""
    ks = (keys,) if isinstance(keys, str) else tuple(keys or ())
    if can_view_report(authorization, ks):
        return
    label = report or REPORT_LABELS.get(ks[0] if ks else "", "") or "This report"
    names = " or ".join("'%s'" % k for k in ks) or "the required"
    raise HTTPException(403, f"{label} is restricted — you need the {names} data permission on your "
                             f"role (admin-only by default). Ask an admin to grant it on your role.")


# ── the books: one call every finance read makes ─────────────────────────────────────────────────
def can_view_finance(authorization):
    """May this caller read the Account module's figures? DEGRADES CLOSED on any error."""
    return can_view_report(authorization, (FINANCE_STATEMENTS,))


def require_finance(authorization, what=None):
    """Raise 403 unless the caller holds `finance_statements`. THE one call every finance read makes,
    at the top of the endpoint, right after `require_org` — so "who may read the books" has one
    answer and a new finance endpoint cannot invent a second one."""
    return require_report_grant(authorization, FINANCE_STATEMENTS,
                                report=what or REPORT_LABELS[FINANCE_STATEMENTS])


def require_finance_dependency():
    """THE gate as a FastAPI ROUTER-LEVEL dependency, for a router whose every route is finance.

    Declared once on `APIRouter(..., dependencies=[...])`, it reaches every route under that router
    including ones added later — which is why the royalty / cost-centre router uses this shape
    rather than 21 copies of the same call. A router that also serves a cron entrypoint or a
    declared-public path must NOT use it (the dependency cannot be excused per route); those call
    `require_finance` in the endpoints that need it, as `account/router.py` does.
    """
    from fastapi import Header, Request

    def _finance_grant_required(request: Request, authorization: str = Header(default="")):
        # ★ IT STANDS DOWN ON A PATH THE PLATFORM DECLARED PUBLIC ★ (§CORE-48 / §CORE-70, the one
        # home `app/core/router_gate.stand_down`). A ROUTER-LEVEL dependency runs before every route
        # the router mounts, the declared-public ones included — which is exactly how 100% of the
        # W-9 return links went dead, refused by a gate that could not ask whether the path was
        # public. ★ NO LOCKOUT ★ is a defect of the same weight as a leak. The stand-down is as wide
        # as the declaration and no wider: method scoping is honoured, prefixes match at a segment
        # boundary, it fails CLOSED with no request, and the handler's own mechanism still decides.
        # Imported inside, to keep this module import-light for the stdlib-only proof harnesses.
        from app.core import router_gate

        if router_gate.stand_down(request):
            return
        require_finance(authorization)

    return _finance_grant_required



# ── the salary drill-down: who may open a labour figure and see the people in it ─────────────────
def can_view_salary_drilldown(authorization):
    """May this caller open a salary figure down to the people in it? DEGRADES CLOSED.

    THE ONE ANSWER for all three surfaces (the P&L, the Gross Profit report, the finance dashboard)
    and for the endpoint behind them, so a figure cannot be drillable on one screen and gated on
    another."""
    return can_view_report(authorization, (SALARY_DRILLDOWN,))


def require_salary_drilldown(authorization):
    """Raise 403 unless the caller holds `salary_drilldown`.

    DEREFERENCES `can_view_salary_drilldown`, so "may this caller drill a salary" has exactly ONE
    implementation and the endpoint's refusal cannot disagree with the page's affordance about the
    same person. The drill-down endpoint reaches this through the Account module's own one gate
    (`router.require_finance_access(..., keys=(SALARY_DRILLDOWN,))`), which lands on the same
    `can_view_report` -> `grant_allowed` -> `data_grant.holds` resolution; this named form is for a
    caller outside that module."""
    if can_view_salary_drilldown(authorization):
        return
    label = REPORT_LABELS[SALARY_DRILLDOWN]
    raise HTTPException(403, f"{label} is restricted — you need the '{SALARY_DRILLDOWN}' data "
                             f"permission on your role (admin-only by default). Ask an admin to "
                             f"grant it on your role.")
