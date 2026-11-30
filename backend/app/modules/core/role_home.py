"""WHERE A VIEWER LANDS — one home for the question "what page does this login open on".

Owner 2026-11-30: *"landing page should be app.metricspro,tech and it is not showing the tiles , i
just unchesked a fe boxes but it does not show anything"*.

WHAT WAS WRONG. §CORE-56 made the tiled module landing (`/home`) the house default by changing
`rbac.homeFor`'s FALLBACK — and the fallback is dead code in production. A role's landing is stored
on its permissions row, and 34 of the 35 role rows live on 2026-11-30 carried one, every single one
of them a value the SETUP wrote rather than a value a human chose:

    /commcalc              16 rows (admin, market, company, executive, director, management)
    /commcalc/targets      13 rows
    /commcalc/targets/my    5 rows

So every viewer kept landing inside one module's report, the sidebar's new show/hide switches
saved correctly, and the page they control was one nobody ever reached. Two rows named a page
somebody really did pick — `/admin/support` (mig 715) and `/hr/people` — and those are choices.

THE CLASS. **A default that was COPIED INTO DATA is no longer a default** — it cannot be changed by
changing the default, and it is indistinguishable from a decision once it is sitting in a row. The
only thing that tells them apart is knowing which values the setup itself ever wrote, so that set is
DECLARED here, in one place, with the reason each one is on it.

Hence:
  * `landing(stored)` is the one answer. A retired seed value resolves to `DEFAULT`; anything else is
    honoured exactly as stored. It is dereferenced where the VIEWER's permissions are composed
    (`/core/me`), so the browser receives a landing that is already correct and `lib/rbac.ts` keeps
    no second copy of this list.
  * the seeds STOP COPYING the default into new rows (`_BASE_ROLES`, `_level_role_perms`): a role
    with no `home` key reads the house default, which is what makes the default changeable.
  * `database/migrations/1140_role_home_retire_seed_defaults.sql` clears the retired values from the
    rows that already hold them. The fix does NOT depend on it — `landing()` answers correctly over
    an un-migrated row — it only lets this retirement list shrink one day.

RULE TWO. Nothing here names a carrier, a tenant or a product: these are page addresses of this
platform's own modules.
"""
from __future__ import annotations

# The house landing: the tiled module page (§CORE-56). MUST equal `rbac.MODULE_LANDING` in
# frontend/src/lib/rbac.ts — harness_role_home_lock.py §A parses both and fails the build if they
# drift, because a viewer would then be sent to a page the client does not admit.
DEFAULT = "/home"

# EVERY value the setup itself ever wrote as a role's landing, with the writer that wrote it. A row
# holding one of these is holding a default, not a decision, so it resolves to DEFAULT.
#
# `/my` is deliberately NOT here: the rep landing (§CORE-33) is a design decision about individual
# contributors, and the server sends `rep_surface.landing` for exactly those viewers, which wins
# before this function is ever asked.
RETIRED_SEED_HOMES: frozenset[str] = frozenset({
    "/commcalc",             # migration 015 admin seed + _BASE_ROLES admin + _level_role_perms rank<=1
    "/commcalc/targets",     # migration 015 market/store seeds + _BASE_ROLES market + _level_role_perms rank<=4
    "/commcalc/targets/my",  # migration 015 rep seed + _level_role_perms rep
})


def landing(stored: object) -> str:
    """The page this role opens on, given whatever its permissions row stores under "home".

    Blank, missing, not a string, or one of the retired seed defaults → the house default. Anything
    else is returned stripped and untouched, because somebody chose it."""
    if not isinstance(stored, str):
        return DEFAULT
    home = stored.strip()
    if not home or home in RETIRED_SEED_HOMES:
        return DEFAULT
    return home


def resolved_perms(perms: object) -> dict:
    """A copy of one role's permissions with "home" resolved. The row itself is never mutated — the
    Roles screen still shows an admin what is actually stored, so "not set" reads as not set."""
    if not isinstance(perms, dict):
        return {"home": DEFAULT}
    return {**perms, "home": landing(perms.get("home"))}
