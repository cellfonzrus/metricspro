"""THE one home for "does this caller hold a DEFAULT-CLOSED data grant?" (index §CORE-83).

★ A REPORTING SCOPE IS NOT A PERMISSION ★ (owner directive 2026-12-14)

`perms.scope` answers WHOSE stores a role may report on. It was standing in for WHICH numbers a role
may read, so every company-wide role passed every default-closed grant in the product having never
been granted one — while each key's own help text in `frontend/src/lib/rbac.ts` already promised
"DEFAULT-CLOSED — admin-only until granted". The code did not keep the promise the screen made.

§CORE-80 fixed that for the four FINANCE keys on 2026-12-13 and stated the rule inside the finance
module. The owner then asked for the rest to be closed the same way. They could not be: the same
resolution existed as EIGHT private copies, one per module —

    account/report_gates.grant_allowed          crm/customer360._has_grant
    commcalc/device_history.device_commission_allowed
    commcalc/commission_statement.statement_held_allowed
    commcalc/imei_rebate_report.imei_rebates_allowed
    commcalc/ma_handset_cogs.ma_handset_cogs_allowed
    commcalc/device_cost_recon.device_cost_recon_allowed
    commcalc/whatif_gates.whatif_report_allowed        asset/invoice_due.invoice_due_allowed

— each with its own docstring promising the same thing and its own scope read doing the opposite.
Eight copies of one rule is the duplicate defect the index rules forbid, and it is exactly why
closing one key never closed the others. So the rule now has ONE home and every gate DEREFERENCES
it; `harness_scope_is_never_a_grant.py` fails the build if a ninth copy appears or a caller stops
asking.

WHAT PASSES, AND NOTHING ELSE:

    super_admin                                    -> allow
    role == 'admin' OR perms.modules.admin          -> allow
    key in perms.modules / perms.data[key] truthy   -> allow
    anything else, caller=None included             -> DENY

NOT A WIDENING. Nothing that was refused becomes allowed; the only movement is refusal. Two things
narrow beyond the scope read, both deliberate and both stated here rather than left to be
rediscovered:

  * A FALSE IS A NO. Six of the eight copies tested `key in (perms.get("modules") or [])`. On the
    dict the Roles UI writes, `in` asks only whether the key is PRESENT, so a role with the box
    explicitly UNTICKED (`{"imei_rebates": false}`) passed. Only `crm/customer360` read the value.
    An unticked box must mean no.
  * A GRANT IS NOT A SPELLING. The key is compared after `strip()`, so a stored " imei_rebates "
    grants the same thing the screen ticked and nothing else.

WHICH KEYS ARE DEFAULT-OPEN IS NOT THIS MODULE'S QUESTION. A caller names the key it is asking
about; three grants legitimately default-open for company-wide roles and say so in their own help
text, and those gates do not come here (see `SCOPE_OPENS_THESE_GRANTS` in `rbac.ts`). Settings areas
(`perms.settings.<area>`) are a different question again — a declared posture, not this defect — and
are untouched.

★ AN ADMINISTRATOR HAS ONE SPELLING, AND THE SCREEN CHOSE IT ★ — measured 2026-12-14. The gates
asked `role == 'admin'` while the Roles screen writes, and `rbac.ts`'s `isSuperAdmin` reads,
`perms.modules.admin`; `core/router` already accepts BOTH as its admin-only bar. Exactly one role in
production carries the ticked box without the name — Cellfonz R Us `executive`, one active login —
and for that person the browser said yes while the server said no, so the page rendered and then
answered 403 with no lock note. ★ NO LOCKOUT IS A DEFECT OF THE SAME WEIGHT AS A LEAK ★ (§CORE-48),
and a mirror that disagrees with its server is not a mirror. Both spellings are now one answer here.
This does NOT reopen the defect it closes: `modules.admin` is a box an administrator consciously
TICKED on the Roles screen, which is the whole difference from `scope`, a reporting span nobody
chose as a permission.

PURE: stdlib only, no I/O, no globals, no imports from `app`. Every caller resolves its own token
and may degrade however its own module has declared; this answers only the question it is handed.
"""

# Stated once, for every gate that dereferences `holds`. The finance module's own
# `SCOPE_IS_NEVER_A_GRANT` now reads this one, so the two cannot drift.
SCOPE_IS_NEVER_A_GRANT = True


def _granted_by(container, key):
    """True iff `container` grants `key`. Handles BOTH shapes a role's permissions can hold: a list
    (what the backend seeds write) and a dict (what the Roles UI writes), where a stored `false` is a
    refusal and not merely an absence."""
    if not container:
        return False
    if isinstance(container, dict):
        return bool(container.get(key))
    try:
        return key in container
    except TypeError:                       # not a container at all -> grants nothing
        return False


def is_administrator(caller):
    """Is this caller an administrator? ONE answer for the two spellings the product uses — see the
    docstring. PURE."""
    if not caller:
        return False
    if caller.get("super_admin"):
        return True
    if (caller.get("role") or "").strip().lower() == "admin":
        return True
    perms = caller.get("perms") or {}
    return bool(isinstance(perms, dict) and (perms.get("modules") or {})
                and _granted_by(perms.get("modules"), "admin"))


def holds(caller, key):
    """Does this already-resolved caller hold the default-closed data grant `key`? PURE.

    `caller` is core's caller dict (`super_admin`, `role`, `perms`), or None when the token could not
    be resolved -> False. `perms.scope` is NEVER read: see this module's docstring."""
    if not caller or not key:
        return False
    if is_administrator(caller):
        return True
    k = str(key).strip()
    if not k:
        return False
    perms = caller.get("perms") or {}
    if not isinstance(perms, dict):
        return False
    return _granted_by(perms.get("modules"), k) or _granted_by(perms.get("data"), k)


def holds_any(caller, keys):
    """True if the caller holds ANY of `keys` — for a surface fed by one endpoint but reachable from
    two gated reports, where holding either one is enough."""
    return any(holds(caller, k) for k in (keys or ()))
