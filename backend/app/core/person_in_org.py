"""§CORE-106 — THE ONE HOME for "does this organisation hold the person this request names".

WHY THIS EXISTS. Measured on production 2026-12-21 by the access-probe blast-radius sweep (§CORE-42,
run 356, rotation module `storeops`). Thirty-six GET operations across eight modules take an
employee id from the request. Sent as a tenant admin with `employee_id=NOPE-123` — a well-formed id
the organisation does not hold — `GET /storeops/payroll/actual-hours-detail` answered **200**:

    {"employee_id":"NOPE-123","name":"NOPE-123","pay_rate":0.0,"days":[],
     "total_actual_hours":0,"total_scheduled_hours":0, ...}

The typed id was printed back as the PERSON'S NAME, with a zero beside it and nothing saying the
record had not been found. `GET /storeops/payroll-settings/NOPE-123` answered the same shape of
invention — a complete withholding record (`filing_status "Single"`, `state "NY"`) for somebody who
does not exist, byte-identical to a real employee's.

THE CLASS, named rather than the instance (owner directive 2026-09-20): *a surface that SPEAKS ABOUT
a person must establish whom it is speaking about, and say so when it cannot.* Zero hours is a
plausible-looking answer, which is why this class hides — it is the owner's own 2026-10-30 rule one
subject over: **nothing identified means the surface says so, never a silent fall back**. The
drill-down is the screen a manager opens to adjudicate a disputed hours claim; answering it about
nobody, under a name the manager themselves typed, is worse than refusing.

★ THE RIGHT POSTURE WAS ALREADY ON THE PLATFORM, THREE TIMES, PRIVATELY. ★
  • `clockin_evidence.clock_in_check` sets `resolved: False` and prepends a plain-language limit.
  • `employee_setup_api.employee_setup_one` raises `404 "No employee with that ID in this
    organisation."`
  • `router.google_reviews_employee` raises `404 "Unknown employee."`, and the salary-advance WRITE
    raises `400 "Unknown employee_id — pick an existing employee (no free-text ids)."` under the
    house's own RULE THREE, *pick-don't-type*.
Four spellings of one fact, and the two payroll READS beside them ask nothing. A fact every caller
needs with no home is the divergence CLAUDE.md forbids, and it is why wiring the next surface meant
writing the answer again.

WHAT THIS MODULE WILL NOT DO. It never invents a name. `identify` returns `name: None` when the
roster holds nobody, and takes NO fallback argument — a fallback is how the typed id became a name
in the first place, so the shape of the fix removes the parameter rather than defaulting it.

WHAT IT DELIBERATELY LEAVES ALONE. A read that merely FILTERS rows by a person (`/closing/pickups`,
`/pos/reports/*`, `/storeops/time-off`) may honestly answer an empty list: nothing there claims to
describe the person, so there is nothing to be wrong about. The distinction is stated in
`harness_person_in_org.py`'s inventory, per route, so a surface cannot drift across it in silence.

PURE and stdlib-only: no I/O, no database, no `app.modules` import. Callers already hold the roster
rows they read; this module decides what those rows mean. Proven DB-free by
`backend/harness_person_in_org.py`.
"""

#: The roster field each caller's rows carry. Declared, so a caller reading a differently-named
#: column asks for it rather than silently matching nothing.
DEFAULT_ID_FIELD = "employee_id"
DEFAULT_NAME_FIELD = "name"


def _text(value) -> str:
    """The comparable spelling of an id. Stripped, never case-folded: store and employee codes are
    compared without case-folding everywhere else here, and a second convention in one place is how
    'b-1115' became a phantom store."""
    return "" if value is None else str(value).strip()


def holds(rows, typed_id, *, id_field: str = DEFAULT_ID_FIELD) -> bool:
    """True when `rows` — the roster rows the caller read — really contain the id the request named.

    Total and silent by construction: ANY input, of any type, answers True or False and nothing
    raises, because a predicate that throws while deciding whether to refuse is the defect this
    module closes. Rows carrying no `id_field` at all are not evidence of the person, so they do not
    count: a caller that selected the wrong column gets False and finds out, rather than passing
    vacuously.
    """
    key = _text(typed_id)
    if not key:
        return False
    try:
        for row in rows or ():
            if isinstance(row, dict) and _text(row.get(id_field)) == key:
                return True
    except Exception:
        return False
    return False


def identify(rows, typed_id, *, id_field: str = DEFAULT_ID_FIELD,
             name_field: str = DEFAULT_NAME_FIELD) -> dict:
    """Who this request is about, as far as the organisation's own roster can say.

    Returns `{"resolved": bool, "employee_id": <the typed id, stripped>, "name": str | None}`.
    `name` is the ROSTER'S name or None — **never** the typed id, and there is no argument that can
    make it the typed id. A surface may render None however suits it; what it may not do is present
    what the caller typed as though the platform had recognised it.
    """
    key = _text(typed_id)
    out = {"resolved": False, "employee_id": key, "name": None}
    if not key:
        return out
    try:
        for row in rows or ():
            if isinstance(row, dict) and _text(row.get(id_field)) == key:
                out["resolved"] = True
                name = _text(row.get(name_field))
                out["name"] = name or None
                return out
    except Exception:
        return {"resolved": False, "employee_id": key, "name": None}
    return out


def refuse_if_unidentified(rows, typed_id, detail, *, status: int = 404,
                           id_field: str = DEFAULT_ID_FIELD,
                           name_field: str = DEFAULT_NAME_FIELD) -> dict:
    """THE one raiser, for a surface whose answer is MEANINGLESS without the person.

    `detail` is the ROUTE'S OWN wording and `status` the route's own status, for the same reason
    `stored_id.refuse_if_unstorable` requires them (§CORE-105): the refusal must read exactly like
    the refusal that route already gives an unknown id, or the message becomes an existence oracle
    and the fix hands an attacker a discriminator it did not have before. Neither may default to a
    house sentence.

    Raises `HTTPException(status, detail)` when the roster holds nobody of that id; otherwise
    returns `identify(...)`, so the caller reads the person it just proved exists rather than
    asking twice.
    """
    found = identify(rows, typed_id, id_field=id_field, name_field=name_field)
    if not found["resolved"]:
        from fastapi import HTTPException   # local: the predicates above must stay import-free
        raise HTTPException(status, detail)
    return found
