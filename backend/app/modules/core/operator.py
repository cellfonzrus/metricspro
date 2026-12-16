"""PLATFORM OPERATOR CONSOLE — the PURE decision layer (stdlib only, no I/O, no fastapi).

OWNER DIRECTIVE 2026-09-05:
    "Need to separate the super admin access of the owner's own account from Cellfonz r us tenant,
     make a separate view for the super admin but the option for the super admin to log in to any
     tenant from it is list of tenants dashboard an option to log in from there, Tennat billing
     dashboard will be another module on the super admin side, what other industry wide super admin
     controls are missing yet very import do a thorough research and add those also."

WHAT WAS ALREADY THERE (duplicate check, CLAUDE.md build gate — searched the index for
super-admin / tenant / impersonat / switch / audit before writing a line):

| Existing mechanism | Where | What this module does with it |
|---|---|---|
| `core.router._require_super_admin` — THE one super-admin gate | `core/router.py:553` | EXTENDED, never duplicated. `resolve_authority` is the pure decision it delegates to; the union it computes can only ever be a SUPERSET of today's answer (see NO-LOCKOUT below). |
| `GET /core/tenants` (the tenant list + per-tenant user/login counts) | `core/router.py:807` | REUSED VERBATIM as the console's tenant directory. No second tenant list is built. |
| the cross-tenant switcher (`x-active-org` + the middleware's super-admin no-rewrite bypass) | `frontend/src/lib/client.ts`, `core/tenant_middleware.py:928` | REUSED as the ENTRY MECHANISM. `entry_decision` wraps it with the reason / time-box / audit / banner it never had. Nothing new can reach a tenant that the switcher could not already reach. |
| `core.impersonation` "view as employee" (mig 730) | `app/core/impersonation.py` | UNTOUCHED and deliberately NOT extended. Entering a tenant and wearing an employee's face are different acts; see NOT AN ESCALATION below. |
| `core.access_log` (per-request who/path/status/IP) | `app/core/access_log.py` | Stays the per-request trail. The operator log here records INTENT (entered tenant X for reason Y until Z), which no per-request log can express. |
| `core.control_box` LAMPS / `redact` | `core/control_box.py` | IMPORTED, not re-implemented — the console's health surface and secret masking are the board's. |
| `app_users.super_admin` "cannot remove the LAST super-admin" refusal | `core/router.py:944` | The SAME safety idea, applied to the policy flip (`policy_change_decision`). |

THE SEPARATION MODEL — "operator" is an IDENTITY, not a membership flag
──────────────────────────────────────────────────────────────────────
Today platform authority is `storeops.app_users.super_admin`: a boolean on a row that also says
"this login is an employee of tenant T". The owner's platform power is therefore literally a column
on their CellfonzRUs employment record. That is the coupling to break.

The separated model is a row in `core.platform_operator`, keyed by AUTH ID and belonging to NO org.
It carries a SCOPED operator role (`owner` / `support` / `billing` / `engineering` / `readonly`) with
a capability set, and an optional `expires_at` (just-in-time, time-boxed elevation).

`resolve_authority` computes authority from BOTH sources and takes the UNION:

      authority = (legacy membership flag, when policy still honors it)  ∪  (registry row, when active)

so a login that is authorized today is authorized after every migration, and a login that is in the
registry is authorized even if the legacy flag is later cleared.

★ NO-LOCKOUT — the single most important property in this file ★
────────────────────────────────────────────────────────────────
This is the owner's own account on a live platform. Every one of these states MUST authorize the
existing super-admin, and `harness_operator_console.py` §A proves each one:

  1. PRE-MIGRATION       — `core.platform_operator` does not exist. The I/O layer catches, passes
                           `operator_row=None, policy=None`. Legacy honored (it is the DEFAULT) ⇒ IN.
  2. HALF-APPLIED        — table exists, EMPTY, no policy row. Same as (1) ⇒ IN.
  3. APPLIED + SEEDED    — the migration seeds one `owner` row per existing `app_users.super_admin`
                           (derived from DATA, never from a literal email — RULE TWO) ⇒ IN twice over.
  4. POLICY ROW GARBAGE  — unparseable / partial policy ⇒ every key falls back to its DEFAULT, and
                           the default honors legacy ⇒ IN.
  5. REGISTRY ROW EXPIRED/INACTIVE, legacy still on ⇒ IN via legacy.
  6. AFTER THE CUTOVER   — `legacy_membership_flag_honored=false` ⇒ IN via the seeded registry row.

  And the cutover itself cannot be the thing that locks anyone out: `policy_change_decision`
  REFUSES to stop honoring the legacy flag while ZERO active registry operators exist — the exact
  discipline `revoke_super_admin` already applies to the last super-admin. The flip is an explicit,
  reversible row UPDATE the owner performs; it is COMMENTED OUT in migration 980 and is never a
  consequence of deploying code.

CAPABILITIES ARE NEVER NARROWED BY THIS SHIPPING
────────────────────────────────────────────────
A login authorized ONLY by the legacy flag gets `ALL_CAPABILITIES` — byte-identical to the
all-powerful super-admin it is today. Scoping only ever applies to a login that has a registry row,
and the union with legacy means the registry can only ADD. Therefore no existing endpoint's answer
changes on the day this ships. ENFORCING scoped roles for existing surfaces (i.e. making `support`
genuinely unable to touch billing) is an authorization-semantics change and is PROPOSED, not shipped:
only the NEW console endpoints — which have no legacy behaviour to preserve — gate on capabilities.

TENANT ENTRY IS NOT AN ESCALATION
─────────────────────────────────
`entry_decision` returns permission to do exactly what the switcher already does: set the acting org.
It grants nothing else. Specifically it does NOT grant, and must never be read as granting, the
DEFAULT-DENY `impersonate` permission (`core/impersonation_api.py` — not implied by `scope:'all'`,
not by the `admin` module, and NOT by super-admin; there is no bypass). `ENTRY_GRANTS` is the
explicit, asserted list of what an entry session confers, and the harness fails if `impersonate`
ever appears in it. Entering LuxeLink as an operator lets you SEE LuxeLink as yourself, attributed to
your own identity in every log; it does not let you become one of their employees.

TAMPER-EVIDENT AUDIT
────────────────────
`core.operator_action` is append-only AND hash-chained: each row's `hash` covers its own canonical
payload plus the previous row's hash, so deleting or editing any row breaks the chain from that point
forward and `verify_chain` reports exactly where. This is what "immutable, tamper-evident admin-action
audit" means in practice on a database the operator also administers — it cannot PREVENT a service-role
edit, but it makes one undeniable. The migration additionally revokes UPDATE/DELETE.

Every helper here is PURE: same inputs ⇒ same outputs, no clock unless passed, no client, no raise on
malformed input (a bad shape degrades to the fail-CLOSED answer, never to an authorizing one).
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone

# `redact` and the lamp ladder are the control box's; importing keeps ONE definition of each
# (CLAUDE.md duplicate gate). control_box.py is pure stdlib too, so this stays harness-importable.
from app.modules.core.control_box import redact, worst_lamp  # noqa: F401  (re-exported for the API layer)

# ── Capabilities ────────────────────────────────────────────────────────────────────────────────
# One flat, stable vocabulary. A capability names a CONSOLE ABILITY, never a tenant or a person
# (RULE TWO). Adding one here and to a role below is the whole change; no branch anywhere says
# "if cellfonz" or "if <a person>".
CAP_TENANT_READ = "tenant.read"           # see the tenant directory
CAP_TENANT_ENTER = "tenant.enter"         # open an audited entry session into a tenant
CAP_TENANT_LIFECYCLE = "tenant.lifecycle"  # provision / suspend / offboard (PROPOSED surfaces)
CAP_BILLING_READ = "billing.read"
CAP_BILLING_WRITE = "billing.write"
CAP_OPERATOR_READ = "operator.read"       # see the operator roster
CAP_OPERATOR_WRITE = "operator.write"     # grant / revoke operator identities
CAP_AUDIT_READ = "audit.read"
CAP_NOTICE_WRITE = "notice.write"         # publish a platform status notice
CAP_CONTROL_BOX = "control_box.read"
CAP_SECURITY = "security.write"           # IP blocks, session revocation, MFA policy
CAP_POLICY_WRITE = "policy.write"         # change the operator policy itself (incl. the cutover)
CAP_PLATFORM_REPAIR = "platform.repair"   # run a system check / drive the fix pipeline (mig 984)

ALL_CAPABILITIES = frozenset({
    CAP_TENANT_READ, CAP_TENANT_ENTER, CAP_TENANT_LIFECYCLE, CAP_BILLING_READ, CAP_BILLING_WRITE,
    CAP_OPERATOR_READ, CAP_OPERATOR_WRITE, CAP_AUDIT_READ, CAP_NOTICE_WRITE, CAP_CONTROL_BOX,
    CAP_SECURITY, CAP_POLICY_WRITE, CAP_PLATFORM_REPAIR,
})

# ── Scoped operator roles (industry standard: support ≠ billing ≠ engineering ≠ owner) ───────────
# `owner` is deliberately ALL_CAPABILITIES so that seeding today's super-admins as `owner` is a
# perfect no-op on their authority. The narrower roles exist so the owner can hire without handing
# out the keys to the platform.
OPERATOR_ROLES = {
    "owner": ALL_CAPABILITIES,
    "support": frozenset({CAP_TENANT_READ, CAP_TENANT_ENTER, CAP_AUDIT_READ, CAP_CONTROL_BOX}),
    "billing": frozenset({CAP_TENANT_READ, CAP_BILLING_READ, CAP_BILLING_WRITE, CAP_AUDIT_READ}),
    "engineering": frozenset({CAP_TENANT_READ, CAP_CONTROL_BOX, CAP_AUDIT_READ, CAP_NOTICE_WRITE,
                              CAP_PLATFORM_REPAIR}),
    "readonly": frozenset({CAP_TENANT_READ, CAP_AUDIT_READ, CAP_CONTROL_BOX}),
}
DEFAULT_OPERATOR_ROLE = "owner"

# What an entry session confers. ASSERTED by the harness — `impersonate` must never appear here.
ENTRY_GRANTS = ("acting_org",)

# ── Policy (RULE TWO: config with house defaults; an absent/garbage row behaves as TODAY) ────────
POLICY_DEFAULTS = {
    # THE CUTOVER SWITCH. True (default) = `app_users.super_admin` still grants platform authority,
    # exactly as it does today. The owner flips it to False, explicitly and reversibly, once the
    # registry is populated — and `policy_change_decision` refuses the flip if it would leave nobody.
    "legacy_membership_flag_honored": True,
    # False (default) = the cross-tenant switcher keeps working untouched. True = a super-admin must
    # open an entry session before acting as another tenant. ACCESS-CUTTING ⇒ default OFF.
    "require_entry_session": False,
    # THE SCOPE SWITCH (mig 984). False (default) = every pre-existing super-admin endpoint answers
    # exactly as it does today and a scoped role is a LABEL. True = `_require_super_admin` also asks
    # `endpoint_decision`, so a `support` operator stops being all-powerful outside the console.
    # ACCESS-CUTTING ⇒ default OFF, seeded COMMENTED OUT, reversible from the same control.
    "enforce_scoped_roles": False,
    # ★ THE CONSOLE'S OWN DOOR (§CORE-93, owner directive 2026-12-16) ★ False (default) = being
    # signed into the tenant application opens the console, exactly as it does today. True = an
    # operator must sign in AT THE CONSOLE'S OWN DOOR before any operator surface answers them.
    # ACCESS-CUTTING ⇒ default OFF, seeded COMMENTED OUT, reversible from the same control — and
    # the door, the session read and THE SWITCH ITSELF are exempt, so no state locks the owner out.
    "require_console_session": False,
    # How long one console sign-in lasts. Clamped into [CONSOLE_MIN_MINUTES, CONSOLE_MAX_MINUTES]:
    # a console session is never unbounded, whatever a policy row or a caller asks for.
    "console_session_minutes": 60,
    # Rate limiting (security checklist item 4) decided HERE rather than in the route, so every
    # caller of the door inherits it and a second door cannot be built without one.
    "console_max_attempts": 5,
    "console_attempt_window_minutes": 15,
    "entry_reason_required": True,
    "entry_min_minutes": 5,
    "entry_max_minutes": 60,
    "entry_default_minutes": 30,
    # Anomaly thresholds (config, not constants in a branch).
    "anomaly_burst_actions": 25,      # actions by one operator …
    "anomaly_burst_minutes": 10,      # … inside this window
    "anomaly_fanout_tenants": 5,      # distinct tenants entered in a rolling day
    "anomaly_denied_streak": 5,       # consecutive refused attempts
}
_BOOL_KEYS = ("legacy_membership_flag_honored", "require_entry_session", "entry_reason_required",
              "enforce_scoped_roles", "require_console_session")

#: Bounds on the console session length. These bound the CONFIG (a policy row cannot declare a
#: 10,000-minute console session), which is why they are constants rather than policy themselves.
CONSOLE_MIN_MINUTES = 5
CONSOLE_MAX_MINUTES = 720


def effective_policy(row):
    """POLICY_DEFAULTS overlaid by a stored row. NEVER raises: a None row, a non-dict, an unknown key,
    or a value of the wrong type falls back to the DEFAULT for that key.

    This is the first half of the no-lockout proof — a database that has never heard of this feature
    produces exactly `POLICY_DEFAULTS`, and `POLICY_DEFAULTS` describes today's behaviour."""
    out = dict(POLICY_DEFAULTS)
    if not isinstance(row, dict):
        return out
    for k, default in POLICY_DEFAULTS.items():
        if k not in row or row[k] is None:
            continue
        v = row[k]
        if k in _BOOL_KEYS:
            if isinstance(v, bool):
                out[k] = v
            elif isinstance(v, str) and v.strip().lower() in ("true", "false", "1", "0", "yes", "no"):
                out[k] = v.strip().lower() in ("true", "1", "yes")
            # anything else → keep the default
        else:
            try:
                n = int(v)
            except (TypeError, ValueError):
                continue
            if n > 0:
                out[k] = n
    # A nonsensical window can never invert: clamp max ≥ min, default inside the band.
    if out["entry_max_minutes"] < out["entry_min_minutes"]:
        out["entry_max_minutes"] = out["entry_min_minutes"]
    out["entry_default_minutes"] = _clamp(out["entry_default_minutes"],
                                          out["entry_min_minutes"], out["entry_max_minutes"])
    # A console session is never unbounded and never absurd, whatever the row says.
    out["console_session_minutes"] = _clamp(out["console_session_minutes"],
                                            CONSOLE_MIN_MINUTES, CONSOLE_MAX_MINUTES)
    return out


def _clamp(n, lo, hi):
    try:
        n = int(n)
    except (TypeError, ValueError):
        n = lo
    return max(lo, min(hi, n))


# ── Time helpers (pure; `now` is always injectable so the harness owns the clock) ────────────────
def _now(now=None):
    if now is None:
        return datetime.now(timezone.utc)
    if isinstance(now, datetime):
        return now if now.tzinfo else now.replace(tzinfo=timezone.utc)
    if isinstance(now, (int, float)):
        return datetime.fromtimestamp(float(now), timezone.utc)
    return _parse_ts(now) or datetime.now(timezone.utc)


def _parse_ts(v):
    """Lenient ISO-8601 → aware datetime. Returns None on anything unparseable (never raises)."""
    if v is None:
        return None
    if isinstance(v, datetime):
        return v if v.tzinfo else v.replace(tzinfo=timezone.utc)
    s = str(v).strip()
    if not s:
        return None
    s = s.replace("Z", "+00:00")
    # Postgres microseconds can exceed 6 digits through some drivers; trim so fromisoformat copes.
    s = re.sub(r"(\.\d{6})\d+", r"\1", s)
    try:
        d = datetime.fromisoformat(s)
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _iso(d):
    return d.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


_UUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")


def is_org_id(v) -> bool:
    """A tenant id must LOOK like a uuid. Caller-supplied org ids reach queries, so this is the
    'pick, don't type' backstop — never a tenant NAME test (RULE TWO: no tenant literals)."""
    return bool(_UUID_RE.match(str(v or "").strip()))


# ── Registry row validity ───────────────────────────────────────────────────────────────────────
def operator_row_active(row, now=None) -> bool:
    """Is a `core.platform_operator` row currently conferring authority? FAIL-CLOSED: a non-dict, a
    missing auth_id, `is_active` false, or an `expires_at` in the past ⇒ False. An ABSENT expires_at
    means 'no expiry' (a standing operator), which is how the seeded owner rows are written."""
    if not isinstance(row, dict):
        return False
    if not str(row.get("auth_id") or "").strip():
        return False
    if row.get("is_active") is False:
        return False
    exp = _parse_ts(row.get("expires_at"))
    if exp is not None and exp <= _now(now):
        return False
    return True


# ── ★ THE BOOTSTRAP RUNG IS FOR WHEN THERE IS NOBODY ELSE (index §CORE-92) ★ ────────────────────
def house_bootstrap_decision(*, legacy_flag_holders, active_registry_operators):
    """Is the house-org-admin bootstrap rung LIVE? PURE — reads nothing, never raises.

        {"live": bool, "why": str}

    `_require_super_admin` has carried this rung since before the registry existed, justified by an
    ABSENCE: *"a house-org admin, so the very first operator is never locked out before the flag is
    seeded."* Nothing asked whether the flag had since been seeded, so the rung never retired and
    EVERY admin of the house org held every platform capability permanently — measured on production
    2026-12-15: 8 such admins, of whom 1 appeared in any audit surface. A rung justified by an
    absence has to be conditional on that absence, or it is not a bootstrap, it is a grant.

    ★ NO LOCKOUT — THE DIRECTION THIS FAILS IN IS THE WHOLE DESIGN ★ Stranding the owner outside
    their own platform is a defect of equal weight to the one this fixes, so a count this function
    cannot BELIEVE (None, a string, a float, a negative) is UNKNOWN and keeps the rung. Only a
    census it can read, showing somebody else is already in by a rung a screen can NAME, retires it.

    Both counts are REQUIRED keywords: a caller that has not asked the platform must not be able to
    answer for it (owner directive 2026-10-30).
    """
    def _count(v):
        # bool is an int subclass and True would read as 1 — a flag is not a census.
        if isinstance(v, bool) or not isinstance(v, int) or v < 0:
            return None
        return v

    legacy, registry = _count(legacy_flag_holders), _count(active_registry_operators)
    if legacy is None or registry is None:
        return {"live": True,
                "why": ("could not read how many logins already hold platform authority — keeping "
                        "the bootstrap rung so nobody is locked out of their own platform")}
    held = legacy + registry
    if held > 0:
        return {"live": False,
                "why": (f"{held} login(s) already hold platform authority "
                        f"({legacy} by the super-admin flag, {registry} by an active operator "
                        f"record), so the bootstrap rung has done its job")}
    return {"live": True,
            "why": ("no login holds platform authority by any named rung, so the bootstrap rung is "
                    "the only way in")}


def role_capabilities(role, overrides=None):
    """Capabilities for a scoped role, plus optional per-row grants/denies.

    `overrides` is a {capability: bool} map on the row — a grant adds, a deny removes, and a deny
    always wins (the `_can_edit_setting` precedence this codebase already uses for settings areas).
    An UNKNOWN role yields the EMPTY set, not a default-allow: a typo in the registry must not
    manufacture authority."""
    caps = set(OPERATOR_ROLES.get(str(role or "").strip().lower(), frozenset()))
    if isinstance(overrides, dict):
        for cap, want in overrides.items():
            if cap not in ALL_CAPABILITIES:
                continue          # unknown capability name: ignored, never invented
            if want is True:
                caps.add(cap)
            elif want is False:
                caps.discard(cap)
    return frozenset(caps)


# ── THE AUTHORITY DECISION (what `_require_super_admin` delegates to) ────────────────────────────
def resolve_authority(*, legacy_super_admin=False, operator_row=None, policy=None,
                      house_admin=False, now=None):
    """THE union decision. Returns a dict — never raises, never partially answers.

        {"is_operator": bool,
         "sources": ("legacy"|"registry"|"house_bootstrap", …),   # why they are in
         "operator_role": str|None,
         "capabilities": frozenset,
         "legacy_honored": bool,
         "denied_reason": str|None}

    PRECEDENCE — union, not override. Both sources are evaluated and the capability sets are UNIONed.
    That single choice is what makes this additive: shipping the registry can only ever ADD authority
    to a login that has it today, never subtract. `legacy_super_admin` alone ⇒ ALL_CAPABILITIES,
    i.e. byte-identical to the super-admin this platform has right now.

    `house_admin` is the EXISTING bootstrap rung from `_require_super_admin` ("a house-org admin, so
    the very first operator is never locked out before the flag is seeded"). It is carried through
    unchanged and is NOT gated on the policy — it is the floor under the floor.
    """
    pol = effective_policy(policy)
    honored = bool(pol["legacy_membership_flag_honored"])
    sources, caps, role = [], set(), None

    if legacy_super_admin and honored:
        sources.append("legacy")
        caps |= set(ALL_CAPABILITIES)      # unchanged authority — no narrowing on ship day

    if operator_row_active(operator_row, now=now):
        sources.append("registry")
        role = str((operator_row or {}).get("operator_role") or DEFAULT_OPERATOR_ROLE).strip().lower()
        caps |= set(role_capabilities(role, (operator_row or {}).get("capabilities")))

    if house_admin:
        # The pre-existing bootstrap. Kept whole so a database with no super_admin flag set anywhere
        # (a fresh env, a restored backup mid-seed) still has a way in, exactly as today.
        sources.append("house_bootstrap")
        caps |= set(ALL_CAPABILITIES)

    if not sources:
        why = ("the platform no longer honors the tenant super-admin flag and this login has no "
               "platform-operator record") if (legacy_super_admin and not honored) else \
              "not a platform operator"
        return {"is_operator": False, "sources": (), "operator_role": None,
                "capabilities": frozenset(), "legacy_honored": honored, "denied_reason": why}

    return {"is_operator": True, "sources": tuple(sources), "operator_role": role,
            "capabilities": frozenset(caps), "legacy_honored": honored, "denied_reason": None}


def has_capability(authority, capability) -> bool:
    """FAIL-CLOSED capability test. A non-dict authority, a missing/false `is_operator`, or an
    unrecognised capability name ⇒ False. There is no super-admin bypass BELOW this function: the
    bypass is expressed ABOVE it, by legacy authority carrying ALL_CAPABILITIES."""
    if not isinstance(authority, dict) or not authority.get("is_operator"):
        return False
    if capability not in ALL_CAPABILITIES:
        return False
    return capability in (authority.get("capabilities") or frozenset())


def policy_change_decision(*, current_policy, requested, active_registry_operators,
                           active_rows=None, now=None):
    """May this policy change be applied? PURE. The ONE refusal that matters:

        turning OFF `legacy_membership_flag_honored` while ZERO active registry operators exist
        would remove every operator's authority at once — the lockout the owner explicitly ruled out.

    This mirrors `revoke_super_admin`'s existing "cannot remove the last platform super-admin".
    `active_registry_operators` is the COUNT of rows for which `operator_row_active` is true, computed
    by the caller against the database; passing 0 (or a garbage value) is always the safe direction."""
    cur = effective_policy(current_policy)
    req = effective_policy({**cur, **(requested if isinstance(requested, dict) else {})})
    try:
        n = int(active_registry_operators)
    except (TypeError, ValueError):
        n = 0
    turning_off = cur["legacy_membership_flag_honored"] and not req["legacy_membership_flag_honored"]
    if turning_off and n < 1:
        return {"allowed": False, "policy": cur, "code": "would_lock_out",
                "message": ("Refused: no active platform-operator record exists yet, so switching off "
                            "the legacy tenant super-admin flag would lock every operator out. Add at "
                            "least one operator on the Operators page first — then flip this.")}

    # ── mig 984: the two ACCESS-CUTTING switches get the same discipline ─────────────────────────
    # Each may only be turned ON while somebody would still be able to turn it back OFF (or to do
    # the thing it gates at all). `active_rows` is the registry, so the answer comes from data;
    # when it is not supplied the caller's plain count is used as the proxy and the refusal is the
    # conservative direction either way.
    honored_after = bool(req["legacy_membership_flag_honored"])
    if active_rows is None:
        policy_holders = entry_holders = n
    else:
        policy_holders = capability_holders(active_rows, CAP_POLICY_WRITE, now=now)
        entry_holders = capability_holders(active_rows, CAP_TENANT_ENTER, now=now)

    if (not cur["enforce_scoped_roles"]) and req["enforce_scoped_roles"] \
            and not honored_after and policy_holders < 1:
        return {"allowed": False, "policy": cur, "code": "would_lock_out_policy",
                "message": ("Refused: with the legacy super-admin flag no longer honored, no active "
                            "platform operator holds 'policy.write' — switching enforcement on would "
                            "leave nobody able to switch it back off. Give an operator the `owner` "
                            "role first.")}
    if (not cur["require_entry_session"]) and req["require_entry_session"] \
            and not honored_after and entry_holders < 1:
        return {"allowed": False, "policy": cur, "code": "would_block_entry",
                "message": ("Refused: no active platform operator holds 'tenant.enter', so requiring "
                            "an entry session would mean nobody could ever enter a tenant. (Your own "
                            "home tenant is never affected either way.)")}

    if turning_off and n == 1:
        # Allowed, but say it out loud: one row is now the only thing standing between the owner and
        # a support call. The API surfaces this verbatim.
        return {"allowed": True, "policy": req, "code": "single_point_of_failure",
                "message": ("Applied. NOTE: exactly ONE active platform operator remains. If that "
                            "record is deactivated or expires, nobody can administer the platform. "
                            "Add a second operator before relying on this.")}
    if (not cur["enforce_scoped_roles"]) and req["enforce_scoped_roles"] \
            and not honored_after and policy_holders == 1:
        return {"allowed": True, "policy": req, "code": "single_point_of_failure",
                "message": ("Applied. NOTE: exactly ONE active operator holds 'policy.write'. If that "
                            "record expires or is deactivated, enforcement can no longer be switched "
                            "off from the console — keep the migration 984 rollback SQL to hand.")}
    return {"allowed": True, "policy": req, "code": "ok", "message": ""}


# ── TENANT ENTRY — the audited wrapper around the switcher the platform already has ──────────────
def entry_decision(*, authority, target_org_id, reason, minutes=None, policy=None,
                   known_org_ids=None, now=None):
    """May this operator open an entry session into `target_org_id`, and until when? PURE.

    Returns {"allowed", "code", "message", "minutes", "expires_at", "grants", "reason"}.

    WHAT THIS IS NOT. It is not a new door into a tenant — a platform super-admin can already act as
    any tenant through the cross-tenant switcher, with no record kept. This decision produces the
    RECORD, the EXPIRY and the BANNER that act has never had. Its `grants` is `ENTRY_GRANTS`, which
    is exactly `("acting_org",)`: the same acting-tenant switch, nothing more. It never confers the
    default-deny `impersonate` permission, and the harness fails if it ever does.

    Fail-closed on every axis: no capability, a target that is not a uuid, a target not in the
    caller's known tenant set, a missing reason when the policy requires one, or a non-positive
    duration all refuse."""
    pol = effective_policy(policy)
    grants = tuple(ENTRY_GRANTS)
    reason_s = str(reason or "").strip()
    org = str(target_org_id or "").strip()

    def no(code, msg):
        return {"allowed": False, "code": code, "message": msg, "minutes": 0,
                "expires_at": None, "grants": (), "reason": reason_s}

    if not has_capability(authority, CAP_TENANT_ENTER):
        return no("forbidden", "Your operator role cannot enter tenants.")
    if not is_org_id(org):
        return no("bad_target", "Pick a company from the directory.")
    if known_org_ids is not None and org not in set(known_org_ids):
        # `known_org_ids` is the list the caller just read from storeops.tenants — so a typed or
        # stale org id can never open a session against a tenant that does not exist.
        return no("unknown_target", "That company is not in the tenant directory.")
    if pol["entry_reason_required"] and len(reason_s) < 6:
        return no("reason_required",
                  "Give a short reason (it is written to the tenant-entry log and shown to you "
                  "while the session is open).")

    mins = _clamp(pol["entry_default_minutes"] if minutes in (None, "", 0) else minutes,
                  pol["entry_min_minutes"], pol["entry_max_minutes"])
    exp = _now(now) + _minutes(mins)
    return {"allowed": True, "code": "ok", "message": "", "minutes": mins,
            "expires_at": _iso(exp), "grants": grants, "reason": reason_s[:500]}


def _minutes(n):
    from datetime import timedelta
    return timedelta(minutes=int(n))


def session_state(session, now=None):
    """'active' | 'ended' | 'expired' | 'none' for an entry-session row. PURE, fail-closed: an
    unparseable expiry is treated as EXPIRED, never as active (an unreadable time-box is no time-box)."""
    if not isinstance(session, dict) or not session:
        return "none"
    if session.get("ended_at"):
        return "ended"
    exp = _parse_ts(session.get("expires_at"))
    if exp is None or exp <= _now(now):
        return "expired"
    return "active"


def banner_payload(session, tenant_name=None, now=None):
    """What the persistent in-tenant banner shows, or None when no session is active.

    VISIBILITY IS A SAFETY PROPERTY, not decoration: the impersonation banner exists for the same
    reason. Carries the operator's OWN email — an operator inside a tenant is never anonymised
    behind that tenant."""
    if session_state(session, now=now) != "active":
        return None
    exp = _parse_ts(session.get("expires_at"))
    remaining = max(0, int((exp - _now(now)).total_seconds())) if exp else 0
    return {
        "session_id": session.get("id"),
        "org_id": session.get("org_id"),
        "tenant_name": tenant_name or session.get("tenant_name") or "",
        "actor_email": session.get("actor_email") or "",
        "reason": redact(session.get("reason") or ""),
        "expires_at": session.get("expires_at"),
        "seconds_remaining": remaining,
        "grants": list(ENTRY_GRANTS),
        # Said explicitly in the UI so nobody mistakes an entry session for "view as employee".
        "note": ("You are viewing this company as yourself, as a platform operator. Every action is "
                 "logged under your own account. This is not 'view as employee'."),
    }


# ── TAMPER-EVIDENT AUDIT CHAIN ──────────────────────────────────────────────────────────────────
GENESIS_HASH = "0" * 64

# Fields covered by the hash. Anything outside this tuple (e.g. a display-only join) can be added to
# a row without invalidating history; anything inside it is sealed.
_CHAIN_FIELDS = ("seq", "actor_auth_id", "actor_email", "action", "target_org_id", "target_ref",
                 "detail", "created_at")


def _canonical(payload):
    """Deterministic bytes for hashing: sorted keys, no whitespace, stable separators. Values that
    do not survive JSON are stringified rather than dropped, so nothing silently escapes the seal."""
    d = {k: payload.get(k) for k in _CHAIN_FIELDS}
    return json.dumps(d, sort_keys=True, separators=(",", ":"), default=str, ensure_ascii=False).encode("utf-8")


def chain_hash(prev_hash, payload):
    """sha256(prev_hash ‖ canonical(payload)) — the link. PURE."""
    h = hashlib.sha256()
    h.update(str(prev_hash or GENESIS_HASH).encode("ascii", "ignore"))
    h.update(b"\x1f")
    h.update(_canonical(payload if isinstance(payload, dict) else {}))
    return h.hexdigest()


def audit_row(*, seq, actor_auth_id, actor_email, action, target_org_id=None, target_ref=None,
              detail=None, prev_hash=None, now=None):
    """Build one sealed operator-action row. The operator's OWN identity is mandatory and is never
    replaced by the tenant's — that is the audit requirement in the owner's directive.

    `detail` is passed through `redact` field-by-field so a reason or an error string that happens to
    contain a token never lands in the permanent log."""
    payload = {
        "seq": int(seq),
        "actor_auth_id": str(actor_auth_id or ""),
        "actor_email": str(actor_email or ""),
        "action": str(action or "")[:80],
        "target_org_id": (str(target_org_id) if target_org_id else None),
        "target_ref": (redact(target_ref)[:200] if target_ref else None),
        "detail": _redact_detail(detail),
        "created_at": _iso(_now(now)),
    }
    payload["prev_hash"] = str(prev_hash or GENESIS_HASH)
    payload["hash"] = chain_hash(payload["prev_hash"], payload)
    return payload


def _redact_detail(detail):
    if not isinstance(detail, dict):
        return {} if detail is None else {"value": redact(detail)[:500]}
    return {str(k)[:60]: (redact(v)[:500] if isinstance(v, str) else v) for k, v in detail.items()}


def verify_chain(rows):
    """Walk the chain oldest-first. Returns {"ok", "length", "broken_at", "reason"}.

    `broken_at` is the `seq` of the FIRST row whose stored hash does not match a recomputation over
    its own sealed fields and its predecessor's hash — i.e. the first row that was edited, or the
    first row after one that was deleted. An empty log is `ok` with length 0: nothing to contradict."""
    rows = sorted([r for r in (rows or []) if isinstance(r, dict)],
                  key=lambda r: _seq(r))
    prev = GENESIS_HASH
    for i, r in enumerate(rows):
        if i and _seq(r) == _seq(rows[i - 1]):
            return {"ok": False, "length": len(rows), "broken_at": _seq(r), "reason": "duplicate_seq"}
        if str(r.get("prev_hash") or GENESIS_HASH) != prev:
            return {"ok": False, "length": len(rows), "broken_at": _seq(r), "reason": "prev_hash_mismatch"}
        if chain_hash(prev, r) != str(r.get("hash") or ""):
            return {"ok": False, "length": len(rows), "broken_at": _seq(r), "reason": "hash_mismatch"}
        prev = str(r.get("hash"))
    return {"ok": True, "length": len(rows), "broken_at": None, "reason": ""}


def _seq(r):
    try:
        return int(r.get("seq") or 0)
    except (TypeError, ValueError):
        return 0


# ── ANOMALY DETECTION over the operator's own trail ──────────────────────────────────────────────
def anomalies(rows, policy=None, now=None):
    """Findings over `core.operator_action` rows. PURE, read-only, thresholds from POLICY.

    Deliberately boring and explainable — three shapes an operator abusing (or losing) their account
    actually makes, each stated with the evidence that triggered it:
      · BURST     — many actions from one operator in a short window (a script, or a stolen session);
      · FAN-OUT   — one operator entering an unusual number of DISTINCT tenants in a rolling day;
      · DENIALS   — a run of refused attempts (probing for what they can reach).
    No machine learning, no baseline it could silently mis-learn. Never raises; a malformed row is
    skipped rather than failing the whole scan."""
    pol = effective_policy(policy)
    now_d = _now(now)
    by_actor = {}
    for r in rows or []:
        if not isinstance(r, dict):
            continue
        ts = _parse_ts(r.get("created_at"))
        if ts is None:
            continue
        a = by_actor.setdefault(str(r.get("actor_auth_id") or r.get("actor_email") or "?"),
                                {"email": r.get("actor_email") or "", "rows": []})
        a["rows"].append((ts, r))
    out = []
    for actor, blob in by_actor.items():
        rs = sorted(blob["rows"], key=lambda t: t[0])
        # BURST — sliding window, no sampling.
        w = pol["anomaly_burst_minutes"] * 60
        n = pol["anomaly_burst_actions"]
        lo = 0
        for hi in range(len(rs)):
            while (rs[hi][0] - rs[lo][0]).total_seconds() > w:
                lo += 1
            if hi - lo + 1 >= n:
                out.append({"kind": "burst", "actor_auth_id": actor, "actor_email": blob["email"],
                            "count": hi - lo + 1, "window_minutes": pol["anomaly_burst_minutes"],
                            "from": _iso(rs[lo][0]), "to": _iso(rs[hi][0]), "severity": "amber",
                            "message": "%d operator actions in %d minutes." % (
                                hi - lo + 1, pol["anomaly_burst_minutes"])})
                break
        # FAN-OUT — distinct tenants ENTERED in the last 24h.
        day = [r for (ts, r) in rs
               if (now_d - ts).total_seconds() <= 86400 and str(r.get("action") or "") == "tenant.enter"]
        orgs = {str(r.get("target_org_id")) for r in day if r.get("target_org_id")}
        if len(orgs) >= pol["anomaly_fanout_tenants"]:
            out.append({"kind": "tenant_fanout", "actor_auth_id": actor, "actor_email": blob["email"],
                        "count": len(orgs), "severity": "amber",
                        "message": "Entered %d different companies in 24 hours." % len(orgs)})
        # DENIALS — a trailing run of refusals.
        streak = 0
        for (_ts, r) in reversed(rs):
            if str(r.get("action") or "").endswith(".denied"):
                streak += 1
            else:
                break
        if streak >= pol["anomaly_denied_streak"]:
            out.append({"kind": "denied_streak", "actor_auth_id": actor, "actor_email": blob["email"],
                        "count": streak, "severity": "red",
                        "message": "%d refused operator actions in a row." % streak})
    out.sort(key=lambda f: (0 if f["severity"] == "red" else 1, -f.get("count", 0)))
    return out


# ── PLATFORM STATUS NOTICE (the operator → every tenant broadcast) ───────────────────────────────
NOTICE_SEVERITIES = ("info", "maintenance", "degraded", "outage")


def notice_visible(notice, org_id=None, now=None):
    """Is this platform notice live for `org_id` right now? PURE, fail-CLOSED on shape.

    Audience is either every tenant (`org_ids` empty/absent) or an explicit list. A notice with no
    `starts_at` is live immediately; with no `ends_at` it stays up until withdrawn. An unparseable
    window hides the notice rather than pinning it up forever."""
    if not isinstance(notice, dict) or notice.get("is_active") is False:
        return False
    # A notice with nothing to say is not a notice. `title` is NOT NULL in the table, so this only
    # ever fires on a malformed/partial object — and the fail-CLOSED answer is to show nothing
    # rather than to pin a blank banner across every tenant's screen.
    if not str(notice.get("title") or "").strip():
        return False
    n = _now(now)
    s = notice.get("starts_at")
    if s not in (None, ""):
        sd = _parse_ts(s)
        if sd is None or sd > n:
            return False
    e = notice.get("ends_at")
    if e not in (None, ""):
        ed = _parse_ts(e)
        if ed is None or ed <= n:
            return False
    orgs = notice.get("org_ids") or []
    if orgs:
        return str(org_id or "") in {str(o) for o in orgs}
    return True


def notice_lamp(notices, org_id=None, now=None):
    """The single worst lamp across the live notices, on the CONTROL BOX's ladder (imported, not
    re-invented). `info` is green-with-a-message, `maintenance` amber, `degraded` amber, `outage` red."""
    m = {"info": "green", "maintenance": "amber", "degraded": "amber", "outage": "red"}
    live = [n for n in (notices or []) if notice_visible(n, org_id=org_id, now=now)]
    return worst_lamp(*[m.get(str(n.get("severity") or "info"), "amber") for n in live]) if live else "green"


# ── BACKUP / RESTORE-DRILL ATTESTATION (the control box's declared UNMONITORED gap) ──────────────
# §20 of the index: "KNOWN, DECLARED GAPS … Supabase backup/restore drills … none is observable from
# the backend today." It is not observable — but it IS attestable: a human performs the drill and
# records the outcome, and staleness of that record is then a perfectly ordinary heartbeat. The
# control box needs NO code change to consume this: a `core.system_check` ROW of kind `heartbeat`
# pointed at `core.restore_drill.verified_at` turns the grey lamp into a real one (mig 981, and the
# row is COMMENTED OUT there because switching it on makes the board honestly RED until the owner
# records their first drill).
DRILL_OUTCOMES = ("passed", "failed", "partial")


def drill_record_valid(rec):
    """Is a submitted drill attestation well-formed enough to be evidence? An attestation that does
    not say WHAT was restored and whether it worked is not evidence, and is refused rather than
    stored — a bogus green is the one thing §20's honesty rules forbid."""
    if not isinstance(rec, dict):
        return False, "not a record"
    if str(rec.get("outcome") or "").strip().lower() not in DRILL_OUTCOMES:
        return False, "outcome must be one of: %s" % ", ".join(DRILL_OUTCOMES)
    if len(str(rec.get("scope") or "").strip()) < 3:
        return False, "say what was restored (e.g. 'full cluster to staging')"
    if _parse_ts(rec.get("performed_at")) is None:
        return False, "performed_at must be a timestamp"
    return True, ""


def drill_lamp(latest, cadence_days=90, grace_days=30, now=None):
    """Lamp for the most recent restore drill. PURE, and honest in the §20 sense: never GREEN without
    a passing, in-cadence drill, and RED (not amber) when none has ever been recorded — a backup that
    has never been restored is an untested backup."""
    if not isinstance(latest, dict) or not latest:
        return "red", "no restore drill has ever been recorded"
    outcome = str(latest.get("outcome") or "").strip().lower()
    ts = _parse_ts(latest.get("verified_at") or latest.get("performed_at"))
    if ts is None:
        return "unknown", "the recorded drill has no usable timestamp"
    age_days = (_now(now) - ts).total_seconds() / 86400.0
    if age_days < 0:
        return "unknown", "the recorded drill is dated in the future"
    if outcome == "failed":
        return "red", "the last restore drill FAILED (%.0f days ago)" % age_days
    if age_days > cadence_days + grace_days:
        return "red", "the last restore drill was %.0f days ago" % age_days
    if outcome == "partial" or age_days > cadence_days:
        return "amber", "the last restore drill was %.0f days ago (%s)" % (age_days, outcome or "?")
    return "green", "restore drill %s %.0f days ago" % (outcome, age_days)


# ── CONSOLE NAV — derived from capabilities, so it can never advertise what you cannot do ────────
CONSOLE_SECTIONS = (
    # (href, label, icon, capability, description)
    ("/operator", "Console Home", "🛰️", None,
     "Platform health, the operator trail and anything that needs you."),
    ("/operator/tenants", "Companies", "🏢", CAP_TENANT_READ,
     "Every tenant on the platform — and the way in to any of them."),
    ("/operator/billing", "Tenant Billing", "💳", CAP_BILLING_READ,
     "Plans, invoices, usage and margin, per tenant."),
    ("/operator/operators", "Operators", "🛡️", CAP_OPERATOR_READ,
     "Who holds platform authority, with what scope, until when."),
    ("/operator/audit", "Operator Trail", "🧾", CAP_AUDIT_READ,
     "Every operator action, hash-chained and verifiable."),
    ("/operator/notices", "Status Notices", "📣", CAP_NOTICE_WRITE,
     "Broadcast maintenance or an incident to tenants."),
    # ── THE SCREENS THAT CAME OUT OF THE COMPANY APPLICATION (OWNER DIRECTIVE 2026-12-16) ───────
    # *"console should liv e out side teh main platform"*. These eleven were marked `platformOnly`
    # in §38, which HID them from every tenant admin and still rendered them inside the company
    # application for the one person holding platform authority. They now live in the console's own
    # route group, and ★ NO LOCKOUT ★ rests on this list: a screen taken out of the company sidebar
    # and not offered here is a screen nobody can reach.
    #
    # Their URLs are DELIBERATELY UNCHANGED. A Next.js route group is not part of the address, so
    # moving the page from `(platform)/admin/x` to `(operator)/admin/x` swaps the chrome around it
    # and keeps every existing link and bookmark working. Renaming them to `/operator/...` would
    # read more tidily and break all of them.
    ("/admin/tenants", "Companies (Tenants)", "🏢", CAP_TENANT_READ,
     "The platform-wide company register — create, suspend and configure a tenant."),
    ("/admin/business-types", "Business Types", "🧭", CAP_TENANT_LIFECYCLE,
     "The verticals a company can be, and what each one is offered."),
    ("/admin/tenant-gates", "Tenant Gates", "🚪", CAP_TENANT_LIFECYCLE,
     "Per-company gates: which modules, pages, reports and uploads each one holds."),
    ("/admin/carrier-documents", "Carrier Documents", "📄", CAP_TENANT_LIFECYCLE,
     "Which files each kind of carrier owes, platform-wide."),
    ("/admin/tenant-readiness", "Onboarding & Integrations", "🧩", CAP_TENANT_READ,
     "Per company: the files it still owes and the integrations it will have."),
    ("/admin/billing", "Billing (Tenants)", "💳", CAP_BILLING_READ,
     "Plans and invoices, per tenant."),
    ("/admin/pricing", "Pricing & Free Trial", "🏷️", CAP_BILLING_WRITE,
     "What the platform charges, and the trial it offers."),
    ("/admin/billing-usage", "Billing Usage & Pricing", "📊", CAP_BILLING_READ,
     "Metered usage against price, per tenant."),
    ("/admin/access-log", "Access Log", "🧭", CAP_AUDIT_READ,
     "Every request the platform served, with the credential redacted (§22)."),
    ("/admin/control-box", "System Control Box", "🛎️", CAP_CONTROL_BOX,
     "The platform red/green board (§20)."),
    ("/admin/fix-requests", "Auto-Fix Pipeline", "🛠️", CAP_PLATFORM_REPAIR,
     "System checks and the repairs they propose."),
)


def console_surface(authority):
    """★ ONE WALK OF `CONSOLE_SECTIONS`, answering BOTH halves of the question ★

    `offered` is the console nav for this operator (a section with `capability=None` always shows;
    every other is filtered by `has_capability`). `withheld` is the hrefs of the console's own
    screens that this operator's capabilities do NOT open.

    THE TWO ARE ONE DERIVATION ON PURPOSE. A nav list and a "may I open this address" list computed
    separately are two answers to one question, which is the duplicate defect the house rules forbid
    — and the direction it fails in is the dangerous one: a screen withheld from the nav but not from
    the address is a screen an operator reaches by typing. Offered and withheld PARTITION
    `CONSOLE_SECTIONS` by construction here, so neither can drift from the other.

    Nav and path refusal are both CONVENIENCE: every endpoint gates independently, server-side,
    through `core.router._require_super_admin` and (when the owner enforces scoped roles)
    `endpoint_decision`. This exists so a narrow-role operator is not shown a screen that will 403
    on them, and is not left looking at an empty frame when they type its address."""
    offered, withheld = [], []
    for href, label, icon, cap, desc in CONSOLE_SECTIONS:
        if cap is None or has_capability(authority, cap):
            offered.append({"href": href, "label": label, "icon": icon, "capability": cap,
                            "description": desc})
        else:
            withheld.append(href)
    return {"offered": offered, "withheld": withheld}


def console_sections(authority):
    """The console nav for this operator — `console_surface`'s offered half, never a second walk."""
    return console_surface(authority)["offered"]


def console_sections_withheld(authority):
    """The console screens this operator's capabilities do not open — the same one walk."""
    return console_surface(authority)["withheld"]


# ══════════════════════════════════════════════════════════════════════════════════════════════
# SCOPED-ROLE ENFORCEMENT ON THE **EXISTING** SUPER-ADMIN ENDPOINTS  (mig 984)
# ══════════════════════════════════════════════════════════════════════════════════════════════
# Proposal #1 from the mig 980/981 write-up, now built. Until this, a scoped role was a LABEL: only
# the new console endpoints gated on capabilities, so a `support` operator remained all-powerful on
# every pre-existing super-admin surface. This section makes the scope actually gate.
#
# DUPLICATE CHECK (CLAUDE.md build gate). Nothing new is derived here:
#   · the GATE is still `core.router._require_super_admin` — the ONE gate. `endpoint_decision` is a
#     LAYER it consults; there is no second door and no second definition of "super-admin";
#   · the AUTHORITY is still `resolve_authority` — the same union of legacy flag + registry row;
#   · the CAPABILITY vocabulary is the one above — no parallel permission names are invented;
#   · the ROUTE-PREFIX → thing map reuses the shape `billing/module_usage.module_for_path` already
#     uses for `core.module_route_map` (mig 974): a code DEFAULT overridden per platform by config
#     rows, longest prefix wins, and an UNMAPPED prefix is never guessed onto a neighbour;
#   · the "refuse a change that would leave nobody" discipline is `policy_change_decision`'s, which is
#     itself `revoke_super_admin`'s.
#
# ★ WHY THIS CANNOT LOCK THE OWNER OUT ★
#   1. OFF BY DEFAULT. `enforce_scoped_roles` is False in POLICY_DEFAULTS, is seeded COMMENTED OUT,
#      and `endpoint_decision` returns ALLOWED before reading anything else when it is off. Deploying
#      this code changes who can do what by exactly nothing.
#   2. FULL REACH IS PRESERVED FOR THE ROLES THAT MATTER. `owner` is ALL_CAPABILITIES by definition;
#      a legacy super-admin (while the flag is honored) and the house-admin bootstrap rung each carry
#      ALL_CAPABILITIES through `resolve_authority`. Enforcement can therefore only ever bite an
#      operator whose role is DELIBERATELY narrower than owner.
#   3. UNMAPPED IS UNGATED. A path no entry claims yields capability None ⇒ allowed. Narrowing is
#      only ever explicit; a route added tomorrow does not silently become unreachable.
#   4. THE ESCAPE HATCHES ARE STRUCTURAL. `ENFORCEMENT_EXEMPT_PREFIXES` can never be gated — the
#      operator console (where enforcement is turned back OFF), the identity/bootstrap routes a
#      session needs, and impersonation (whose own default-deny gate must stay the only one).
#   5. TURNING IT ON IS REFUSED AT ZERO. `policy_change_decision` will not enable enforcement if no
#      one would still hold `policy.write` to turn it off again, and says so out loud at exactly one.

# Route prefix → the capability that surface requires. FULL ASGI paths (`/api/v1/...`).
# `method` is an HTTP verb or "*"; a verb-specific entry outranks "*" at the same prefix, and a
# longer prefix outranks a shorter one. RULE TWO: these name ROUTES and CAPABILITIES — never a
# tenant, a person, a carrier or an org id. Rows in `core.operator_route_capability` (mig 984)
# override or extend this per platform without a deploy.
ROUTE_CAPABILITIES = (
    # ── platform security controls ──────────────────────────────────────────────────────────────
    ("PUT", "/api/v1/core/auth-config", CAP_SECURITY),
    ("*", "/api/v1/core/ip-block", CAP_SECURITY),
    ("*", "/api/v1/core/sessions/revoke", CAP_SECURITY),
    ("*", "/api/v1/core/reinstate-login", CAP_SECURITY),
    ("*", "/api/v1/core/users/reset-password", CAP_SECURITY),
    # ── the platform's own audit reads ──────────────────────────────────────────────────────────
    ("*", "/api/v1/core/access-log", CAP_AUDIT_READ),
    ("*", "/api/v1/core/export-event", CAP_AUDIT_READ),
    # ── tenants: reading the directory is not the same act as changing a tenant ─────────────────
    ("GET", "/api/v1/core/tenants", CAP_TENANT_READ),
    ("*", "/api/v1/core/tenants", CAP_TENANT_LIFECYCLE),
    # ── who holds platform authority ────────────────────────────────────────────────────────────
    ("GET", "/api/v1/core/super-admins", CAP_OPERATOR_READ),
    ("*", "/api/v1/core/super-admins", CAP_OPERATOR_WRITE),
    # ── the control box (§20): looking is a read, running one is a repair ───────────────────────
    ("GET", "/api/v1/core/control-box", CAP_CONTROL_BOX),
    ("*", "/api/v1/core/control-box", CAP_PLATFORM_REPAIR),
    # ── the fix pipeline: engineering repair, not a billing or support act ──────────────────────
    ("GET", "/api/v1/fix-pipeline", CAP_CONTROL_BOX),
    ("*", "/api/v1/fix-pipeline", CAP_PLATFORM_REPAIR),
    # ── tenant billing (§21 + the plans/invoices/pricing surfaces) ──────────────────────────────
    ("GET", "/api/v1/billing", CAP_BILLING_READ),
    ("*", "/api/v1/billing", CAP_BILLING_WRITE),
)

# Prefixes enforcement MUST NEVER gate, whatever the map or the config says. This tuple is the
# escape hatch that makes turning enforcement on a reversible act rather than a one-way door.
ENFORCEMENT_EXEMPT_PREFIXES = (
    # THE WAY BACK OUT. The console gates itself on capabilities already (`operator_api._need`), and
    # `POST /core/operator/policy` is where enforcement is switched off again. Gating it here could
    # make enforcement self-sealing.
    "/api/v1/core/operator",
    # Identity / session bootstrap: a login must always be able to learn who it is and what tenants
    # it may act as, or no console can render at all.
    "/api/v1/core/me",
    "/api/v1/core/my-tenants",
    "/api/v1/core/bootstrap",
    # IMPERSONATION IS NOT AN OPERATOR CAPABILITY AND MUST NEVER BECOME ONE. `impersonate` is
    # default-deny under its own gate (mig 730) — not implied by scope:'all', not by the `admin`
    # module, and NOT by super-admin. Mapping this prefix to any capability here would create a
    # second, weaker way to reason about it, so the prefix is exempt and the harness asserts it.
    "/api/v1/impersonation",
)


def _norm_method(m):
    m = str(m or "").strip().upper()
    return m if m else "*"


def _norm_path(p):
    p = str(p or "").strip()
    if not p.startswith("/"):
        return ""
    return p.split("?", 1)[0].rstrip("/") or "/"


def _prefix_hit(path, prefix):
    """True when `path` is `prefix` itself or a child of it. Segment-aware, so `/api/v1/billing`
    never matches `/api/v1/billing-export`."""
    if not path or not prefix:
        return False
    return path == prefix or path.startswith(prefix.rstrip("/") + "/")


def is_enforcement_exempt(path) -> bool:
    """Is this path structurally outside enforcement? FAIL-OPEN by design (see escape hatch #4)."""
    p = _norm_path(path)
    return any(_prefix_hit(p, x) for x in ENFORCEMENT_EXEMPT_PREFIXES)


def endpoint_capability(path, method="*", route_map=None):
    """Which capability does this route require? PURE.

    Returns None for an exempt prefix and for an UNMAPPED path — and None means NOT GATED. Guessing a
    capability for an unrecognised route is how a narrowing change locks someone out of a surface
    nobody remembered; `module_usage.classify` makes the same call ("unmapped is SHOWN, never
    guessed"). `route_map` is a list/tuple of (method, prefix, capability) config rows which is
    appended AFTER the house defaults, so a later row of equal specificity wins."""
    p = _norm_path(path)
    if not p or is_enforcement_exempt(p):
        return None
    m = _norm_method(method)
    entries = list(ROUTE_CAPABILITIES)
    for row in (route_map or ()):
        try:
            if isinstance(row, dict):
                entries.append((row.get("method"), row.get("route_prefix") or row.get("prefix"),
                                row.get("capability")))
            else:
                entries.append((row[0], row[1], row[2]))
        except Exception:
            continue          # a malformed config row is IGNORED, never a source of authority
    best = None
    for i, (em, ep, cap) in enumerate(entries):
        ep = _norm_path(ep)
        if not ep or cap not in ALL_CAPABILITIES:
            continue
        em = _norm_method(em)
        if em != "*" and em != m:
            continue
        if not _prefix_hit(p, ep):
            continue
        # rank: longer prefix wins; at equal length a verb-specific entry wins; then later config row.
        rank = (len(ep), 1 if em != "*" else 0, i)
        if best is None or rank > best[0]:
            best = (rank, cap)
    return best[1] if best else None


def endpoint_decision(*, path, method="*", legacy_super_admin=False, operator_row=None,
                      policy=None, house_admin=False, route_map=None, now=None):
    """MAY this caller reach this pre-existing super-admin endpoint? PURE. Never raises.

    Returns {"enforced", "allowed", "code", "message", "capability", "authority"}.

    `enforced` False means the answer is TODAY's answer and this function contributed nothing — the
    first branch below is the byte-identical guarantee, and the harness asserts that with enforcement
    off NO input combination can produce allowed=False.
    """
    pol = effective_policy(policy)
    auth = resolve_authority(legacy_super_admin=legacy_super_admin, operator_row=operator_row,
                             policy=pol, house_admin=house_admin, now=now)
    if not pol["enforce_scoped_roles"]:
        # OFF. `_require_super_admin` keeps its own verdict; nothing here can deny.
        return {"enforced": False, "allowed": True, "code": "not_enforced", "message": "",
                "capability": None, "authority": auth}
    if not auth["is_operator"]:
        return {"enforced": True, "allowed": False, "code": "not_operator",
                "message": auth["denied_reason"] or "super-admin only",
                "capability": None, "authority": auth}
    cap = endpoint_capability(path, method, route_map=route_map)
    if cap is None:
        return {"enforced": True, "allowed": True, "code": "unmapped", "message": "",
                "capability": None, "authority": auth}
    if has_capability(auth, cap):
        return {"enforced": True, "allowed": True, "code": "ok", "message": "",
                "capability": cap, "authority": auth}
    return {"enforced": True, "allowed": False, "code": "missing_capability",
            "message": ("Your platform-operator role (%s) does not include '%s'."
                        % (auth["operator_role"] or "unscoped", cap)),
            "capability": cap, "authority": auth}


def capability_holders(rows, capability, *, policy=None, now=None):
    """How many ACTIVE registry rows would still hold `capability`. PURE; a malformed row counts as
    zero, never as one. Used by the refusals below so 'would this leave nobody?' is answered from
    data instead of from optimism."""
    n = 0
    for r in (rows or ()):
        if not operator_row_active(r, now=now):
            continue
        caps = role_capabilities((r or {}).get("operator_role"), (r or {}).get("capabilities"))
        if capability in caps:
            n += 1
    return n


def enforcement_preview(rows, *, policy=None, now=None):
    """WHAT WOULD CHANGE if enforcement were turned on right now — the owner-preview payload.

    For every active registry row: the capabilities it keeps, and the mapped route prefixes it would
    LOSE. Plus the two counts the refusals key on. PURE, so the console and the harness see the same
    answer."""
    pol = effective_policy(policy)
    surfaces = sorted({(m, p, c) for m, p, c in ROUTE_CAPABILITIES}, key=lambda t: (t[1], t[0]))
    out = []
    for r in (rows or ()):
        if not isinstance(r, dict):
            continue
        active = operator_row_active(r, now=now)
        caps = role_capabilities(r.get("operator_role"), r.get("capabilities")) if active else frozenset()
        lost = sorted({p for m, p, c in surfaces if c not in caps})
        kept = sorted({p for m, p, c in surfaces if c in caps})
        out.append({"auth_id": r.get("auth_id"), "email": r.get("email"),
                    "operator_role": r.get("operator_role"), "active": active,
                    "capabilities": sorted(caps), "would_lose": lost, "would_keep": kept,
                    "full_reach": caps == ALL_CAPABILITIES})
    return {
        "enforced": bool(pol["enforce_scoped_roles"]),
        "legacy_honored": bool(pol["legacy_membership_flag_honored"]),
        "operators": out,
        "policy_write_holders": capability_holders(rows, CAP_POLICY_WRITE, now=now),
        "tenant_enter_holders": capability_holders(rows, CAP_TENANT_ENTER, now=now),
        "full_reach_operators": sum(1 for o in out if o["full_reach"]),
        "mapped_surfaces": [{"method": m, "prefix": p, "capability": c} for m, p, c in surfaces],
        "exempt_prefixes": list(ENFORCEMENT_EXEMPT_PREFIXES),
    }


# ══════════════════════════════════════════════════════════════════════════════════════════════
# MANDATORY TENANT-ENTRY SESSIONS  (mig 985)
# ══════════════════════════════════════════════════════════════════════════════════════════════
# Proposal #2 from the mig 980/981 write-up, now built. 980 added an AUDITED, time-boxed, banner'd
# way into a tenant and left it ALONGSIDE the pre-existing switcher — its declared limit #1: "Entry
# sessions are RECORDED, not yet REQUIRED. `require_entry_session` defaults FALSE and is not wired
# into tenant_middleware, so the bare switcher still works exactly as before."
#
# This makes the record REQUIRED, so cross-tenant access cannot happen without the audit trail.
#
# DUPLICATE CHECK (CLAUDE.md build gate). Nothing new is derived:
#   · the MECHANISM is still the cross-tenant switcher (`x-active-org` honored for a super-admin
#     without a rewrite, `tenant_middleware`). This adds a PRECONDITION to it, not a second door;
#   · the SESSION is `core.operator_entry_session` from 980 and `session_state` reads it — there is
#     no second notion of "is an entry session open";
#   · the SWITCH is `require_entry_session`, the policy key 980 already shipped (and left FALSE);
#   · the exemption shape is `ENFORCEMENT_EXEMPT_PREFIXES`' — same idea, a separate list because the
#     two enforcements answer different questions and must be readable independently.
#
# ★ WHY THIS CANNOT STRAND THE OWNER ★
#   1. OFF BY DEFAULT, seeded COMMENTED OUT, and the first branch returns "not required".
#   2. YOUR OWN HOME TENANT IS NEVER GATED. A requested org that is one of the login's OWN
#      memberships needs no entry session, ever — including when the entry ledger is unreadable.
#      That is A's escape hatch preserved: if the entry mechanism itself is broken, the owner still
#      reaches the tenant they are a member of.
#   3. THE WAY TO OPEN A SESSION IS EXEMPT. `/core/operator/*` (enter, exit, policy) and the
#      identity/bootstrap/tenant-directory reads can never be blocked by this, so the requirement can
#      always be satisfied — or switched back off — from inside it.
#   4. NO TARGET, NO GATE. A request that names no `x-active-org` claims no other tenant and is
#      untouched; a super-admin acting as themselves never sees this.
#   5. IT IS A REFUSAL, NEVER A SILENT REWRITE. Quietly serving a different tenant's data than the
#      caller asked for is how cross-tenant leaks happen (§19.15). This says no, out loud, with a
#      code the client can act on.
ENTRY_EXEMPT_PREFIXES = (
    "/api/v1/core/operator",     # open/close an entry session; and turn this requirement back off
    "/api/v1/core/me",
    "/api/v1/core/my-tenants",
    "/api/v1/core/bootstrap",
    "/api/v1/core/tenants",      # the directory a tenant is CHOSEN from
    "/api/v1/core/platform-notice",
)

# What the middleware is told to do when the requirement is not met. A refusal, never a rewrite.
ENTRY_REFUSAL_CODE = "operator_entry_session_required"


def is_entry_exempt(path) -> bool:
    p = _norm_path(path)
    return any(_prefix_hit(p, x) for x in ENTRY_EXEMPT_PREFIXES)


def entry_requirement_decision(*, policy=None, path=None, requested_org=None, member_orgs=(),
                               session=None, session_lookup_failed=False, now=None):
    """MAY this super-admin request act as `requested_org` without an open entry session? PURE.

    Returns {"required", "allowed", "code", "message", "org_id"}. `required` False means this
    function contributed nothing and the middleware behaves exactly as it did before mig 985.

    `session` is the caller's most recent `core.operator_entry_session` row for that org (or None);
    `session_lookup_failed` says the ledger could not be read at all, which is refused for a FOREIGN
    tenant and irrelevant for the caller's own."""
    pol = effective_policy(policy)
    org = str(requested_org or "").strip()
    mine = {str(o).strip() for o in (member_orgs or ()) if str(o or "").strip()}

    def ok(code):
        return {"required": False, "allowed": True, "code": code, "message": "", "org_id": org}

    if not pol["require_entry_session"]:
        return ok("not_required")
    if not org:
        # No cross-tenant claim at all — the caller is acting as themselves.
        return ok("no_target")
    if org in mine:
        # ★ THE ESCAPE HATCH ★ Your own company is yours whether or not the entry ledger works.
        return ok("home_tenant")
    if is_entry_exempt(path):
        return ok("exempt")
    if session_lookup_failed:
        return {"required": True, "allowed": False, "code": "entry_ledger_unreadable",
                "message": ("The tenant-entry log could not be read, so entering another company "
                            "cannot be recorded — and an unrecorded entry is exactly what this "
                            "setting exists to prevent. Your own company is unaffected."),
                "org_id": org}
    state = session_state(session, now=now)
    if state == "active" and str((session or {}).get("org_id") or "").strip() == org:
        return {"required": True, "allowed": True, "code": "ok", "message": "", "org_id": org}
    why = {"expired": "Your entry session for that company has expired.",
           "ended": "You have left that company's session.",
           "none": "You do not have an open entry session for that company."}.get(
        state, "You do not have an open entry session for that company.")
    return {"required": True, "allowed": False, "code": "entry_session_required",
            "message": (why + " Open one from the operator console (Companies → Enter): it records "
                        "who entered, why, and for how long."),
            "org_id": org}


# ── THE CONSOLE'S OWN DOOR ───────────────────────────────────────────────────────────────────────
# OWNER DIRECTIVE 2026-12-16: "may be be built a super admin dashboard with its own login rather than
# a part of main functioning platform and a link from there to log in to whichever tenant is
# required".
#
# WHAT WAS ALREADY THERE (duplicate check, CLAUDE.md build gate — the index was searched for
# super-admin / console / login / session / step-up / re-auth before a line was written):
#
#   · THE CONSOLE ITSELF (§22, owner directive 2026-09-05) already replaces the tenant chrome and
#     already carries the audited way INTO a tenant. It is EXTENDED here, never duplicated: no second
#     console, no second tenant list, no second audit chain.
#   · `entry_requirement_decision` answers the sibling question — may this operator act as ANOTHER
#     COMPANY without a record. This one answers may they open THE CONSOLE AT ALL. Same shape, same
#     vocabulary, same fail-closed posture, deliberately: a reader who knows one knows the other.
#   · `session_state` is REUSED verbatim for a console session rather than re-deriving "is this row
#     live" a second time. One fact, one home — an unparseable expiry is EXPIRED in both.
#   · `audit_row` / the hash chain records the sign-in. No second ledger.
#
# NOTHING HERE VERIFIES A CREDENTIAL. Proving the human re-typed their password is I/O and belongs to
# the route; this layer decides WHO MAY ask, FOR HOW LONG and HOW OFTEN. A password therefore never
# reaches these functions and never appears in what they return.

#: Paths that are NEVER gated by a console session. ★ THIS TUPLE IS THE NO-LOCKOUT PROOF ★ — it holds
#: the door itself, the read that asks whether a session is open, the shell's identity bootstrap and,
#: above all, THE POLICY ENDPOINT: the switch that turns this requirement off must be reachable in
#: every state, or turning it on becomes irreversible.
CONSOLE_EXEMPT_PREFIXES = (
    "/api/v1/core/operator/console",   # the door, and the read that asks whether it is open
    "/api/v1/core/operator/policy",    # ★ THE KILL SWITCH ★
    "/api/v1/core/operator/me",        # the shell asks the server who it is talking to
    "/api/v1/core/me",                 # identity bootstrap, shared with the tenant application
    "/api/v1/core/auth",               # signing in and out can never require being signed in
)

#: What the console answers while the requirement is on and no session is open. A refusal, never a
#: silent half-rendered console.
CONSOLE_REFUSAL_CODE = "operator_console_session_required"


def is_console_exempt(path) -> bool:
    """Is `path` outside the console-session requirement? PURE."""
    p = _norm_path(path)
    return any(_prefix_hit(p, x) for x in CONSOLE_EXEMPT_PREFIXES)


def console_requirement_decision(*, policy=None, session=None, session_lookup_failed=False,
                                 path=None, now=None):
    """MAY this operator request be served without an open CONSOLE session? PURE.

    Returns {"required", "allowed", "code", "message"}. `required` False means this function
    contributed nothing and every surface behaves exactly as it did before §CORE-93 — which is the
    default, and is the first half of the no-lockout proof.

    `session` is the caller's most recent `core.operator_console_session` row (or None);
    `session_lookup_failed` says the ledger could not be read at all, which is REFUSED rather than
    waved through: an unrecorded console sign-in is precisely what this setting exists to prevent.
    """
    pol = effective_policy(policy)

    def ok(code):
        return {"required": False, "allowed": True, "code": code, "message": ""}

    if not pol["require_console_session"]:
        return ok("not_required")
    if is_console_exempt(path):
        return ok("exempt")
    if session_lookup_failed:
        return {"required": True, "allowed": False, "code": "console_ledger_unreadable",
                "message": ("The console sign-in log could not be read, so opening the operator "
                            "console cannot be recorded — and an unrecorded sign-in is exactly what "
                            "this setting exists to prevent. The tenant application is unaffected.")}
    state = session_state(session, now=now)
    if state == "active":
        return {"required": True, "allowed": True, "code": "ok", "message": ""}
    # Each state gets its OWN sentence: one sentence covering states with different remedies is the
    # §COMMCALC-74 defect, and "expired" and "never signed in" ask the person for different things.
    refusal = {
        "expired": ("console_session_expired",
                    "Your console sign-in has expired. Sign in at the console door again to continue."),
        "ended":   ("console_session_ended",
                    "You signed out of the operator console. Sign in at the console door to return."),
        "none":    ("console_session_required",
                    "The operator console has a sign-in of its own. Being signed into the company "
                    "application does not open it — sign in at the console door."),
    }
    code, message = refusal.get(state, refusal["none"])
    return {"required": True, "allowed": False, "code": code, "message": message}


def console_signin_decision(*, authority=None, recent_failures=0, minutes=None, policy=None,
                            now=None):
    """MAY this identity open a console session, and for how long? PURE.

    Returns {"allowed", "code", "message", "minutes", "expires_at"}. The caller has already proved
    the human re-typed their credential; this decides whether that human is an operator at all, that
    they have not been hammering the door, and the time box.
    """
    pol = effective_policy(policy)
    minutes_out = _clamp(pol["console_session_minutes"], CONSOLE_MIN_MINUTES, CONSOLE_MAX_MINUTES)
    # A length that was ASKED FOR is clamped into the band; a length that is absent, unparseable or
    # non-positive is NOT an ask, and nothing asked falls back to the declared policy rather than
    # silently to the floor (`_clamp` alone would answer 5, which reads like a decision nobody made).
    if minutes is not None:
        try:
            asked = int(minutes)
        except (TypeError, ValueError):
            asked = 0
        if asked > 0:
            minutes_out = _clamp(asked, CONSOLE_MIN_MINUTES, CONSOLE_MAX_MINUTES)

    def refuse(code, message):
        return {"allowed": False, "code": code, "message": message, "minutes": minutes_out,
                "expires_at": None}

    if not isinstance(authority, dict) or not authority.get("is_operator"):
        # Said plainly rather than as a bare 403: a tenant admin who reaches this door has not done
        # anything wrong, and a console that dead-ends them is a support ticket.
        return refuse("not_an_operator",
                      "This console is for people who operate the platform itself, not for "
                      "administering a company inside it.")
    try:
        failures = int(recent_failures or 0)
    except (TypeError, ValueError):
        failures = 0
    ceiling = _clamp(pol["console_max_attempts"], 1, 50)
    if failures >= ceiling:
        return refuse("too_many_attempts",
                      "Too many sign-in attempts at the console door. Wait "
                      f"{pol['console_attempt_window_minutes']} minutes and try again.")
    return {"allowed": True, "code": "ok", "message": "", "minutes": minutes_out,
            "expires_at": (_now(now) + _minutes(minutes_out)).isoformat()}


#: How recently the human must have authenticated for the console door to open, and the bound on that
#: window. A door whose freshness window is a whole day is not a door, so the window is CLAMPED here
#: rather than trusted from a caller.
CONSOLE_PROOF_SECONDS = 300
CONSOLE_PROOF_MAX_SECONDS = 900

#: Authentication methods that count as a human having proved themselves. A method this platform has
#: never heard of is NOT refused outright — it is the identity provider's vocabulary, not ours
#: (RULE TWO) — but a claim that names no method at all is, because that is the absence of an answer.
_ANONYMOUS_METHODS = ("anonymous",)


def console_proof_decision(*, claims=None, now=None, max_age_seconds=None):
    """Did the human behind this token authenticate JUST NOW? PURE.

    Returns {"proved", "code", "message", "method", "age_seconds"}.

    ★ WHY A CLAIM AND NOT A PASSWORD ★ The browser re-authenticates with the identity provider
    directly, so the credential never reaches this application at all — there is nothing here to log,
    leak or store. The provider's token then carries the proof, and the caller reads it from a token
    whose signature the provider itself has just validated (`router._real_uid_from_token`). Decoding
    claims out of an UNVERIFIED token would prove nothing; that ordering is the whole security of this
    function and is asserted by the lock.

    ★ WHY `amr` AND NOT `iat` ★ A rotated refresh token mints a brand-new `iat` without anybody
    typing anything, so freshness of the TOKEN is not freshness of the HUMAN. `amr` ("authentication
    methods reference") names the method and the moment of the authentication act and survives a
    refresh unchanged — it is the only claim here that answers the question actually being asked.

    FAIL-CLOSED. A token that cannot say when its human last authenticated is refused, never given
    the benefit of the doubt: nothing declared means nothing identified.
    """
    window = _clamp(max_age_seconds if max_age_seconds is not None else CONSOLE_PROOF_SECONDS,
                    1, CONSOLE_PROOF_MAX_SECONDS)

    def refuse(code, message, method=None, age=None):
        return {"proved": False, "code": code, "message": message, "method": method,
                "age_seconds": age}

    if not isinstance(claims, dict):
        return refuse("no_authentication_claim", _PROOF_ABSENT)
    amr = claims.get("amr")
    if not isinstance(amr, (list, tuple)) or not amr:
        return refuse("no_authentication_claim", _PROOF_ABSENT)

    # The most recent named authentication act in the claim.
    best = None
    for item in amr:
        if not isinstance(item, dict):
            continue
        method = str(item.get("method") or "").strip().lower()
        ts = item.get("timestamp")
        if not method or method in _ANONYMOUS_METHODS:
            continue
        try:
            ts = int(ts)
        except (TypeError, ValueError):
            continue
        if best is None or ts > best[1]:
            best = (method, ts)
    if best is None:
        return refuse("no_authentication_claim", _PROOF_ABSENT)

    method, ts = best
    from datetime import datetime, timezone
    age = int((_now(now) - datetime.fromtimestamp(ts, tz=timezone.utc)).total_seconds())
    if age < 0:
        # A timestamp in the future is clock skew or a forged claim. Either way it is not proof.
        return refuse("stale_authentication", _PROOF_STALE, method=method, age=age)
    if age > window:
        return refuse("stale_authentication", _PROOF_STALE, method=method, age=age)
    return {"proved": True, "code": "ok", "message": "", "method": method, "age_seconds": age}


_PROOF_ABSENT = ("Your sign-in could not be confirmed, so the console door stayed shut. Sign out and "
                 "sign in again, then open the console.")
_PROOF_STALE = ("The operator console needs you to sign in again, right now — being signed into the "
                "company application is not enough to open it.")
