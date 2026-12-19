"""THE one answer to "may this caller FILE a record against THIS store" (index §CORE-104).

WHY THIS FILE EXISTS
────────────────────
The daily access probe (index §CORE-42) probed `referral` on 2026-12-19. The module's door was
sound — a stranger 401 and both confined reps 403 `not_your_access` on all six reads, and 33
malformed record ids all answered the same honest 404. Then it asked who among a tenant's
signed-in staff reaches these surfaces, and what they can do there.

`referral.router._referral_in_span` is a proper one home for "which referral may this caller
TOUCH": it resolves `storeops.scope_keyset` and refuses a referral whose store sits outside the
caller's span. `create_referral`, three lines away, wrote::

    "store_code": body.store_code or (caller or {}).get("store_code"),

**THE CLASS, named rather than the instance: a span is ASKED of the read and TAKEN FROM THE
REQUEST on the write.** A store-scoped manager refused `GET /referral/referrals/{id}` for store B
could still CREATE a referral stamped `store_code: B` — a commission payable, an approval routed
to store B's manager's inbox, a row in store B's funnel — and then could not see what they had
filed, because the read bound correctly hid it from them. The door is locked and the mail slot is
not. Same shape as §COMMCALC-103.4 (*a caller's PICK standing in for the server's BOUND*) and
§POS-21 (*a bound wired into the list and not into the record*), one step earlier: here the bound
is wired into every read and into almost no write.

**THE SIBLINGS, swept from the AST of the whole module tree before anything was fixed: 26 write
routes across 11 modules let the request name the store on the row they create, and exactly one
(`POST /pos/special-orders`) asked whether that store was the caller's.** Eight carry no role gate
at all. `harness_filing_span.py` holds the measured inventory and RATCHETS it: a module nobody has
looked at reds the build, and a count may only go down.

WHAT THIS FILE IS NOT
─────────────────────
`app/modules/pos/store_bound.py` (§POS-21) answers the READ — *may this caller SEE this record* —
and this file does not restate it. The two questions differ in the one place that matters, which
is why a second verdict is right here rather than a second copy:

  • A READ of a store-less record asks whether it is VISIBLE, and POS answers "yes" because 4,603
    of 4,605 sales carry no store.
  • A WRITE of a store-less record asks what store it SHOULD CARRY, and the honest answers are the
    caller's own or none at all — a question the read never has to ask.

The comparison itself is **not respelled**: `in_keyset` is dereferenced from `app.core.scope`, the
platform's canonical predicate (which is why a keyset holding a store's ADDRESS as well as its
code still matches), and the normalisation is `store_bound.store_of`, so a store spelled one way
on the read cannot be spelled another on the write.

★ NO LOCKOUT ★ IS EQUAL WEIGHT, AND THESE ARE THE PROOFS, NOT ASSERTIONS
  • An UNRESTRICTED caller (`keyset is None`) is untouched and keeps whatever store it named.
  • A bounded caller keeps every store it can already SEE — this can only refuse what the reads
    already refuse.
  • An OMITTED store still falls back to the caller's own, which is exactly what
    `body.store_code or caller.store_code` did, so no existing form stops working.

WHY `unnamed` CANNOT DEFAULT. What an UNPLACEABLE write means is a policy, and a house default here
would be one module's habit standing in for a ruling nobody made. A tenant-wide tax code legitimately
belongs to no store (`UNNAMED_ALLOW`); a DM's store visit is meaningless without one
(`UNNAMED_REQUIRE`). A caller that has not stated which it means does not get an answer. Filling in
the caller's OWN store is NOT part of that policy — it happens either way, because that is precisely
what `body.store_code or caller.store_code` did at every site this change touches.

WHY `own_store` IS A REQUIRED ARGUMENT. It is the SERVER's answer about the caller — resolved from
the token, never read from the body. Making it required is what stops a caller resolving it to the
request again and rebuilding the defect inside the fix (§CORE-81's lesson: ask the COLUMN, not the
field name; here, ask the SERVER, not the form).

DB-FREE AND IMPORT-LIGHT ON PURPOSE. `filing_verdict` decides and never reads; the single thin
raiser below is the ONLY place in the platform that turns this verdict into a 403, so two screens
cannot word one refusal differently. `harness_filing_span.py` fails the build if a second raiser or
a second comparison appears, or if a wired caller stops asking.
"""
from app.core.scope import in_keyset
from app.modules.pos.store_bound import REFUSAL, store_of

# ── the stated policy for a write the server cannot place (never a default — see the header) ────
# The caller's OWN store is filled in under BOTH policies: that is not a policy, it is what every
# call site already did (`body.store_code or caller.store_code`). The policy decides only what an
# UNPLACEABLE write means — nothing asked for, and no own store to fall back on.
UNNAMED_ALLOW = "allow"      # the row may legitimately belong to no store (today's behaviour)
UNNAMED_REQUIRE = "require"  # this record must name a store; refuse rather than file it storeless
UNNAMED_POLICIES = (UNNAMED_ALLOW, UNNAMED_REQUIRE)

# ── the basis of an answer, so a screen can say WHY and a test can assert the rung ──────────────
BASIS_UNRESTRICTED = "unrestricted"   # the caller has no store bound at all
BASIS_IN_SPAN = "in_span"             # the store asked for is inside the caller's span
BASIS_OWN_STORE = "own_store"         # nothing was asked; the caller's own store was filled in
BASIS_UNNAMED = "unnamed"             # nothing was asked and UNNAMED_ALLOW let the row have none
BASIS_OUTSIDE = "outside_span"        # ★ the hole ★ — a store the caller may not see
BASIS_UNPLACEABLE = "unplaceable"     # UNNAMED_OWN, and the server cannot place the caller either

# ONE refusal, DEREFERENCED and not respelled. §POS-21 already owns the sentence for the READ, and it
# names NO store, because echoing the code back confirms to the asker that the store exists. A manager
# refused a store must read ONE sentence whether they were reading or filing, so this re-exports that
# one rather than writing a twin. (The sentence itself is deliberately not quoted anywhere in this
# file — `harness_filing_span.py` §C2b fails the build if it is.)
# `REFUSAL` is the name imported above. It is re-exported here deliberately so a caller asks ONE
# module, and `harness_filing_span.py` §C fails the build if this file ever spells the sentence
# itself instead of dereferencing it.
UNPLACEABLE_REFUSAL = ("this record must name a store, and we could not work out which store you "
                       "work from — pick one you have access to")


def _check_policy(unnamed):
    if unnamed not in UNNAMED_POLICIES:
        raise ValueError(
            f"unnamed must be one of {UNNAMED_POLICIES!r}, not {unnamed!r} — what a record with no "
            "store means is a policy, and a caller that has not stated it must not get an answer")


def filing_verdict(keyset, asked_store, *, own_store, unnamed) -> dict:
    """May this caller file a record naming `asked_store`? `{allowed, basis, store, refusal}`.

    `store` is the store the record SHOULD carry — the resolved answer, never the raw request — so a
    caller writes `verdict["store"]` into the row and cannot accidentally write back what was asked.

    `keyset` is `scope_keyset`'s answer: **None means unrestricted**, a set means bounded, and the
    EMPTY set means deny-all (scope 'self'). That sentinel is why neither policy argument can
    default: an empty bound and "no bound at all" are different facts wearing one shape.
    """
    _check_policy(unnamed)
    asked = store_of({"store_code": asked_store})
    own = store_of({"store_code": own_store})

    if not asked:
        if own:
            # The caller's own store is the SERVER's answer about them, so it is filled in under
            # either policy. A bounded caller whose own store somehow sits outside their own span is
            # a broken roster row, not an attack, and refusing it would be the lockout.
            return {"allowed": True, "basis": BASIS_OWN_STORE, "store": own, "refusal": ""}
        if unnamed == UNNAMED_ALLOW:
            return {"allowed": True, "basis": BASIS_UNNAMED, "store": "", "refusal": ""}
        return {"allowed": False, "basis": BASIS_UNPLACEABLE, "store": "",
                "refusal": UNPLACEABLE_REFUSAL}

    if keyset is None:
        return {"allowed": True, "basis": BASIS_UNRESTRICTED, "store": asked, "refusal": ""}
    if in_keyset(keyset, asked):
        return {"allowed": True, "basis": BASIS_IN_SPAN, "store": asked, "refusal": ""}
    return {"allowed": False, "basis": BASIS_OUTSIDE, "store": asked, "refusal": REFUSAL}


def may_file(keyset, asked_store, *, own_store, unnamed) -> bool:
    """`filing_verdict(...)['allowed']`, for a caller that needs only the yes or no."""
    return bool(filing_verdict(keyset, asked_store, own_store=own_store, unnamed=unnamed)["allowed"])


def require_filing_store(keyset, asked_store, *, own_store, unnamed) -> str:
    """★ THE ONE RAISER ★ — the resolved store, or a 403 carrying this file's one refusal.

    Every wired write route calls exactly this and writes the string it returns. A second raiser,
    anywhere, is what `harness_filing_span.py` fails the build over: the refusal a manager reads
    must be one sentence, and the store a row carries must be one function's answer.
    """
    from fastapi import HTTPException
    v = filing_verdict(keyset, asked_store, own_store=own_store, unnamed=unnamed)
    if not v["allowed"]:
        raise HTTPException(403, v["refusal"])
    return v["store"]
