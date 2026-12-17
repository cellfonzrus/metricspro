"""THE one answer to "may this caller see THIS store's POS record" (index §POS-21).

WHY THIS FILE EXISTS
────────────────────
POS already had the rule. `router._caller_store_keyset` resolves the caller's reporting span
(`storeops.scope_keyset`, failing CLOSED) and `router._span_filter` drops the rows outside it. The
rule was wired into the COLLECTION reads and not into their by-id siblings:

    GET /pos/sales          → span applied
    GET /pos/sales/{id}     → no span, and no `authorization` parameter at all

and the same on the activation, the printed receipt, the register session, the cash in the drawer,
the imported receipt, the transfer and the purchase order. The access probe of **2026-12-17**
(index §CORE-42) measured the module's door — a stranger 401 and a confined rep 403
`not_your_access` on all 51 POS reads — and then asked who among a tenant's signed-in staff reaches
them. The router-level gate is `_require_pos_access` → `_require_member`: ANY signed-in member of
the org. So the store boundary is decided endpoint by endpoint, and half the endpoints did not
decide it.

**THE CLASS, named rather than the instance: a collection read applies the caller's bound and its
by-id sibling answers from the id alone.** A bound wired into the list and not into the record is
not a bound, it is a default sort order. Same shape as §COMMCALC-103.4 (a caller's PICK standing in
for the server's BOUND) one level down: here there is no pick at all, only an id.

ONE FACT, ONE HOME, DEREFERENCED. `router._span_filter` is now a thin delegate of `rows_in_span`
below, so the list and the record cannot answer differently. The store-key comparison itself is NOT
respelled here — it is `app.core.scope.in_keyset`, the platform's canonical predicate, which is why
a keyset holding a store's ADDRESS as well as its code still matches.

★ NO LOCKOUT ★ IS EQUAL WEIGHT, AND IT IS WHY `null_store` IS A REQUIRED ARGUMENT.
A POS record with NO store recorded is the live majority, not an edge case: `pos.checkout` writes
NULL whenever the caller omits it, which is how 4,603 of the 4,605 sales measured in §POS-17 came to
exist. Refusing those to every store-scoped cashier would take receipt printing away from the people
whose job it is — a lockout, which is a defect of the same weight as a leak. Deciding it here, for
everybody, would be a house default standing in for a POLICY the owner has not set, so every caller
must STATE which it means and the answer SAYS which rung it used. The record reads ship
`NULL_ALLOW` — today's behaviour exactly, so nothing a cashier can do today stops working — while a
record NAMING a store outside the span is refused, which is the measured hole. The collection reads
keep `NULL_REFUSE`, which is what `_span_filter` has always done. That asymmetry is deliberate and
stated rather than hidden, and the choice is the owner's to change in one place.

DB-FREE AND HTTP-FREE ON PURPOSE. This file decides; it never reads and never raises an
`HTTPException`. The router holds exactly one thin raiser (`_require_record_store`) that turns a
refusing verdict into a 403 carrying `REFUSAL`, and `harness_pos_store_bound.py` fails the build if
a second one appears or if a record read stops asking.
"""
from app.core.scope import in_keyset

# ── the stated NULL-store policy (never a default — see the header) ──────────────────────────────
NULL_ALLOW = "allow"      # a record with no store is visible; the writer, not the role, decided
NULL_REFUSE = "refuse"    # a record with no store is outside every bounded caller's span
NULL_POLICIES = (NULL_ALLOW, NULL_REFUSE)

# ── the basis of an answer, so a screen can say WHY and a test can assert the rung ───────────────
BASIS_UNRESTRICTED = "unrestricted"   # the caller has no store bound at all
BASIS_IN_SPAN = "in_span"             # the record's store is inside the caller's span
BASIS_NO_STORE = "no_store"           # the record names no store; NULL_ALLOW let it through
BASIS_OUTSIDE = "outside_span"        # the record names a store the caller may not see

# ONE refusal, written once, so two screens cannot word it differently. POS already spelled this
# exact sentence in seven places, and this IS that sentence, so no screen's wording changes when
# the inline checks are folded in here. It names NO store, because echoing the code back
# confirms to the asker that the record exists.
REFUSAL = "that store is outside your reporting span"


def store_of(row, field="store_code") -> str:
    """The store a record names, normalised the way a keyset is. '' when it names none."""
    return str(((row or {}).get(field) or "")).strip()


def _check_policy(null_store):
    if null_store not in NULL_POLICIES:
        raise ValueError(
            f"null_store must be one of {NULL_POLICIES!r}, not {null_store!r} — what a record with "
            "no store means is a policy, and a caller that has not stated it must not get an answer")


def record_verdict(keyset, row, field="store_code", *, null_store) -> dict:
    """May this caller read THIS record? `{allowed, basis, store, refusal}`.

    `keyset` is `scope_keyset`'s answer: **None means unrestricted**, a set means bounded. That
    sentinel is why `null_store` cannot default — an empty bound and "no bound at all" are different
    facts wearing one shape, the §COMMCALC-103.4 trap.
    """
    _check_policy(null_store)
    store = store_of(row, field)
    if keyset is None:
        return {"allowed": True, "basis": BASIS_UNRESTRICTED, "store": store, "refusal": ""}
    if not store:
        if null_store == NULL_ALLOW:
            return {"allowed": True, "basis": BASIS_NO_STORE, "store": "", "refusal": ""}
        return {"allowed": False, "basis": BASIS_OUTSIDE, "store": "", "refusal": REFUSAL}
    if in_keyset(keyset, store):
        return {"allowed": True, "basis": BASIS_IN_SPAN, "store": store, "refusal": ""}
    return {"allowed": False, "basis": BASIS_OUTSIDE, "store": store, "refusal": REFUSAL}


def allows(keyset, row, field="store_code", *, null_store) -> bool:
    """`record_verdict(...)['allowed']`, for a caller that needs only the yes or no."""
    return bool(record_verdict(keyset, row, field, null_store=null_store)["allowed"])


def rows_in_span(rows, keyset, field="store_code", *, null_store) -> list:
    """The collection form of the SAME answer, applied row by row.

    `router._span_filter` delegates here, so a row kept by a list read and a record allowed by a
    by-id read are decided by one function. An unrestricted caller gets the rows unchanged."""
    _check_policy(null_store)
    if keyset is None:
        return rows
    return [r for r in rows if allows(keyset, r, field, null_store=null_store)]


def record_verdict_any(keyset, row, fields, *, null_store) -> dict:
    """A record that names SEVERAL stores — a store-to-store transfer names both ends — is visible to
    a caller who holds ANY of them. Deliberately not spelled at the caller: "which of these columns
    is the store" is the same question this file answers, and a second spelling of it is how the list
    and the record came to disagree in the first place.

    Refuses when the record names NO store in any field, under the stated policy. The returned
    `store` is the end that ALLOWED it, or the first one named when it refuses."""
    _check_policy(null_store)
    named = [store_of(row, f) for f in fields]
    named = [n for n in named if n]
    if not named:
        return record_verdict(keyset, {}, "store_code", null_store=null_store)
    for store in named:
        v = record_verdict(keyset, {"store_code": store}, "store_code", null_store=null_store)
        if v["allowed"]:
            return v
    return {"allowed": False, "basis": BASIS_OUTSIDE, "store": named[0], "refusal": REFUSAL}


def rows_in_span_any(rows, keyset, fields, *, null_store) -> list:
    """The collection form of `record_verdict_any` — a transfer list and ONE transfer decided by one
    function. `list_transfers` spelled this inline ("a transfer is visible when EITHER endpoint store
    is in the caller's span") while `get_transfer` asked nothing: a correct answer written at a caller
    is not a one home, it is the next divergence waiting (§COMMCALC-103.4)."""
    _check_policy(null_store)
    if keyset is None:
        return rows
    return [r for r in rows
            if record_verdict_any(keyset, r, fields, null_store=null_store)["allowed"]]
