"""§CORE-108 — THE ONE HOME for "may this caller see WHERE a person physically was".

WHY THIS EXISTS. Keeping a recorded position and DISCLOSING one are two halves of the same promise,
and until 2026-12-22 only the first half had a mechanism. `core/geo_retention.LOCATION_RELATIONS`
(§CORE-31) is the registry of every relation in the platform that stores a fix, swept platform-wide
and locked so that a relation nobody registered fails the build. The disclosure half was a redactor
with ONE caller: `store_geofence.strip_fix_columns`, dereferenced by `storevisit/router.
_location_visible` alone — whose own docstring said the question was *"answered here, once, for both
reads"*, and the index asserted the coordinates were *"stripped from any non-manager read"*.

MEASURED ON PRODUCTION 2026-12-22 by the access probe's blast-radius sweep (§CORE-42, run 357,
rotation module `storevisit`, whose own door measured sound):

  · `GET /storeops/timeclock/list` answered 384 KB of punch rows carrying non-null `gps_lat`,
    `gps_lng`, `gps_accuracy_m` and their three clock-out twins. It asks WHOSE punches
    (`schedule_emp_ids`, which returns None = UNRESTRICTED on an unreadable identity, by §22's
    deliberate fail-open) and it never asked whether this caller may see a position at all.
  · `GET /marketing/events/{event_id}` returns `core.marketing_event_checkin` rows whole,
    `check_in_lat` / `check_in_lng` / `check_in_accuracy` included — and takes no `authorization`
    parameter, so it CANNOT ask. Its own screen renders only the verdict, the distance and the
    retention date, so the coordinates were published to nobody's benefit.

THE CLASS, not the instance (owner directive 2026-09-20): a fact every caller needs — *which columns
hold a position, and who may be shown one* — lives in ONE registry and callers READ it. The columns
are NOT spelled here: they are dereferenced per relation from the retention registry, which
dereferences `store_geofence.PUNCH_COLUMNS` in its turn, so a renamed column cannot leave a redactor
behind blanking nothing and a relation added to the registry is covered here the same day.

WHAT A REDACTED READ KEEPS is exactly what a PURGE keeps — the verdict and the distance (§CORE-31).
One posture, not two: a redacted row and a purged row look the same to every surface, so no flag,
report or export can tell them apart, and honouring the promise costs the business nothing it
reviews.

★ POSITIVE IDENTIFICATION, NEVER THE ABSENCE OF A REFUSAL ★ `caller_may_see_fixes` answers False for
a caller it cannot identify, for a token this org has no `app_users` row for, and for a manager of
ANOTHER org. That is inverted relative to the write gates around it, which fail OPEN on an
unreadable identity (★ NO LOCKOUT ★, §22) — right for a write, wrong for personal data. The
redaction is therefore strongest exactly where identity is weakest, which is where this class of
leak lives (§CORE-72: identity comes from the token, never from the request).

★ NO LOCKOUT ★ A manager still sees every coordinate their span already reached, and a person always
reads back their OWN position (§23.5's transparency promise, the promise `GET /marketing/my-checkins`
was built on) — `own_employee_ids` is how a caller says so, and it must be STATED.

Callers ask; nobody re-implements the redaction. `harness_location_disclosure_lock.py` fails the
build if a reader of a registered relation stops dereferencing this module, if a second copy of the
column list appears, or if a module nobody has looked at starts publishing rows.
"""
from app.modules.core import geo_retention as _gr
from app.modules.core import store_geofence as _sgeo

#: Entry points the lock pins as this module's whole public surface.
ONE_HOME_ENTRY_POINTS = ("fix_columns", "visible_rows", "caller_may_see_fixes",
                         "caller_own_employee_ids", "visible_rows_for_caller")


#: The same registry, reachable by the table name a reader spells in its own query.
_BY_TABLE = {e["table"]: e for e in _gr.LOCATION_RELATIONS}


def _entry(relation):
    """The registry entry for a relation, or a LookupError naming it.

    Takes either the qualified relation (`storeops.timelog`) or the PostgREST table name a reader
    already spells in its own query (`timelog`) — which schema it lives in is `relation_home`'s fact
    and not a reader's to repeat (§CORE-30).

    An unregistered relation RAISES rather than being published: a relation that stores a position
    and is not in the registry is already a build failure (§CORE-31's lock), and guessing here would
    turn that build failure into a silent disclosure.
    """
    key = str(relation or "")
    entry = _gr.RELATIONS_BY_NAME.get(key) or _BY_TABLE.get(key)
    if entry is None:
        raise LookupError(
            "%r stores no registered position — register it in geo_retention.LOCATION_RELATIONS "
            "before a read publishes it" % (relation,))
    return entry


def fix_columns(relation):
    """Every coordinate column this relation stores — READ from the retention registry."""
    return _gr.fix_columns_for(_entry(relation))


def visible_rows(relation, rows, *, may_see_all, own_employee_ids, employee_field):
    """`rows` as this caller may read them: a copy, with the COORDINATES blanked where they may not.

    Pure and total. Every argument is keyword-only and has NO default, because a disclosure decision
    nobody made is not a decision — a caller that has not asked who is calling must not be able to
    answer (owner directive 2026-10-30, applied to a policy rather than a vocabulary).

    `employee_field` names the column that says WHOSE position a row records, or `None` when the
    relation carries none (`storeops.store_visits` records the visiting manager by email and name,
    not by employee id). Stated as absent, never guessed at.
    """
    fix_columns(relation)      # a relation nobody registered is refused, never published
    if may_see_all:
        return list(rows or [])
    mine = {str(e) for e in (own_employee_ids or ()) if str(e or "").strip()}
    out = []
    for row in (rows or []):
        r = dict(row or {})
        if employee_field and mine and str(r.get(employee_field) or "") in mine:
            out.append(r)                 # their own position — always readable back (§23.5)
            continue
        # THE BLANKING ITSELF IS NOT REIMPLEMENTED HERE. `strip_fix_columns` is the one home for
        # "a copy of this row with the coordinates gone, the verdict untouched", and it reads the
        # column names from `PUNCH_COLUMNS` — the same place the registry above reads them. A
        # second clearing loop here would be the duplicate this whole change exists to remove.
        out.append(_sgeo.strip_fix_columns(r))
    return out


def caller_may_see_fixes(authorization, org_id):
    """Is this caller positively identified as a manager of THIS org? Fail-closed on every doubt.

    The two facts are dereferenced, never re-spelled: `_caller_app_user` for *who is calling* and
    `role_is_self_scoped` for *who is an individual contributor* (§6j). Moved here from
    `storevisit/router._caller_is_manager_of`, which is now its delegate.

    ★ A PREDICATE MAY ONLY READ WHAT ITS IDENTITY QUERY SELECTS ★ (OWNER DIRECTIVE 2026-12-22,
    measured against the deploy). The predicate this was lifted from compared `au["org_id"]`, and
    `_caller_app_user` selected `role,employee_id,market,store_code,store_codes` and NOTHING ELSE —
    so the comparison answered "another tenant's membership" for EVERY caller and the redaction
    refused everyone. Invisible in storevisit, where no production visit carries a fix; wired to the
    punch list, which does, it blanked a manager's own map link — ★ A LOCKOUT ★ (§22), a defect of
    equal weight to the leak. The cure was to make the row CARRY the org it was read for rather than
    to stop asking: `_caller_app_user` now selects `org_id`, so the comparison below reads a column
    that is really there, and §CORE-72's property (a manager of another org asking for this org's
    id gets the verdict, never the coordinates) is kept, not traded away. §C5 of the lock proves the
    subset relation from both their trees, so the key can never go unselected again.
    """
    try:
        from app.modules.core.auth_header import auth_str
        from app.modules.storeops.router import _caller_app_user, role_is_self_scoped
        au = _caller_app_user(auth_str(authorization), org_id) or {}
        if not au:
            return False
        # §CORE-72 — identity comes from the TOKEN, never from the request. The read above is
        # already org-bound (`.eq("org_id", org_id)`), and since §CORE-108.6 it SELECTS the column
        # too, so this comparison reads a key that is really on the row. A hand-built row naming
        # another org (a double, or a future caller that shapes its own) is refused here.
        if str(au.get("org_id") or "") != str(org_id or ""):
            return False
        return not role_is_self_scoped(org_id, (au.get("role") or "").strip())
    except Exception:
        return False


def caller_own_employee_ids(authorization, org_id):
    """The employee ids this caller IS, so they can read their own position back (§23.5).

    HONEST LIMIT, stated rather than papered over: this is the `app_users` row's own
    `employee_id` plus the id FORMS `storeops` already reconciles (a Schedule shift stores the
    numeric `employees.id` where a punch stores the business id). It never widens past the caller's
    own person, so the worst case is a person not recognising their own row — a blanked coordinate,
    never somebody else's.
    """
    try:
        from app.modules.core.auth_header import auth_str
        from app.modules.storeops.router import _caller_app_user, _widen_emp_id_forms
        au = _caller_app_user(auth_str(authorization), org_id) or {}
        eid = str(au.get("employee_id") or "").strip()
        if not eid:
            return frozenset()
        return frozenset(_widen_emp_id_forms(org_id, {eid}) or {eid})
    except Exception:
        return frozenset()


def visible_rows_for_caller(relation, rows, *, authorization, org_id, employee_field):
    """THE call a route makes: rows as this signed-in caller may read them.

    One dereference point, so a reader cannot ask half the question — the manager test and the
    own-row exception are resolved together, from the token, here.
    """
    return visible_rows(
        relation, rows,
        may_see_all=caller_may_see_fixes(authorization, org_id),
        own_employee_ids=(caller_own_employee_ids(authorization, org_id)
                          if employee_field else frozenset()),
        employee_field=employee_field)
