"""WHETHER AN UNSCHEDULED TAP OPENS A PUNCH OR IS HELD FOR A MANAGER — the one home. §STOREOPS-23.

OWNER REPORT 2026-12-30: *"vadim was tgrying to clock in ny logistics but he was not on schdule it
dit not come ot me for approval"*, and the owner's ruling the same evening: hold it and notify me.

MEASURED FIRST, read-only, against production. Nothing refused that rep and nobody was asked,
because the gate in front of a punch asked **"is this an allowed store?"** and a rep's OWN home store
is allowed whether or not they are on the schedule (`_allowed_clock_stores` = home ∪ scheduled ∪
floater). So the block-and-hold machinery of migration 915 — which does work, 41 held taps activated
on another tenant in December alone — can only ever fire for somebody standing in a store that is
not theirs. An unscheduled tap at one's own store asked nobody, in every tenant, since the day it
shipped.

THE CLASS, named rather than the instance (directive 2026-09-20): **"may this person open a punch
here today" is a POLICY QUESTION, and it was being answered by a SET BUILT FOR A PICKER.** The
allowed-store set exists to tell a kiosk which stores to offer; reading it as an authorization made
"you have a home store" mean "you need no schedule". The set is not wrong — the question asked of it
was. So the policy question gets its own answer, here, once, and both the gate and the kiosk's own
warning dereference it, so what a rep is warned about and what the server does cannot drift.

**CONFIG, NEVER CODE (RULE TWO).** Which question a tenant wants asked is a row,
`storeops.tenants.clock_in_schedule_policy` (migration 1181), with the HOUSE DEFAULT below — so
applying that migration moves nothing for anybody, and no tenant name appears in this file. A house
default is right here because this is a POLICY (a switch), not a vocabulary a tenant declares in its
own words: the 2026-10-30 ban on house defaults covers the latter.

**NO LOCKOUT.** A read that could not be made never costs a rep their punch: `allowed_stores=None`
and `scheduled_stores=None` both mean *we could not ask*, and both let the tap through. Under
`scheduled_only` an EMPTY scheduled set is a different thing — a real answer, "nothing is scheduled"
— and it is exactly the case the owner asked to hold. That asymmetry is the whole feature and is
asserted both ways by the lock.

PURE: no database, no clock, no HTTP, no tenant/carrier/store literal. The strings handed in must
already be the declared spelling folded by the ONE home for that fold (`router._norm_store`, over
`commcalc/flag_store_resolver`'s capture, §COMMCALC-70) — this module refuses an unfolded code rather
than folding it a second time, because a second fold is a future divergence.
"""
from typing import NamedTuple, Optional, Set

#: A tap is held only when the store is not one the kiosk may offer (home ∪ scheduled ∪ floater).
#: What every tenant did before migration 1181 and what every tenant still does until it declares
#: otherwise — so this file changes nobody's behaviour on the day it ships.
POLICY_ALLOWED_STORES = "allowed_stores"
#: A tap is held unless this person has a shift at THIS store TODAY — their own store included.
POLICY_SCHEDULED_ONLY = "scheduled_only"
#: The declared set. A word outside it is not a policy, and `policy_for_rows` will not obey one.
POLICIES = (POLICY_ALLOWED_STORES, POLICY_SCHEDULED_ONLY)
#: The house default (org 00000000-0000-0000-0000-000000000001's posture, and everyone's until
#: they declare otherwise). A POLICY, never a vocabulary — see the module docstring.
HOUSE_DEFAULT_POLICY = POLICY_ALLOWED_STORES

#: Why a tap is held. Two reasons, because they send a manager to two different screens.
HOLD_NOT_ALLOWED_STORE = "not_an_allowed_store"
HOLD_NOT_ON_SCHEDULE = "not_on_the_schedule"


class Verdict(NamedTuple):
    """The answer, carrying WHY — so no caller can show one without the other (the §14y posture)."""

    may_punch: bool
    #: One of the HOLD_* reasons, or None when the punch may open.
    hold_reason: Optional[str]
    #: The policy that produced this answer, echoed so a surface can say which question was asked.
    policy: str
    #: True when the read that would have answered could not be made, and the tap was let through
    #: for that reason alone. Never means "they were allowed".
    unknowable: bool


def _folded(store_code) -> str:
    """Refuse a code that has not been through the one home for the store-code fold.

    This is NOT a second fold: it never rewrites anything. A caller that has not folded its code
    would compare `'7710 '` against a folded set and hold an honest rep, so the refusal is the point.
    """
    code = str(store_code or "")
    if not code.strip():
        raise ValueError("clock_in_policy.decide needs a store code; the caller must not ask about nothing")
    if code != code.strip().upper():
        raise ValueError("clock_in_policy.decide needs the FOLDED store code (router._norm_store)")
    return code


def decide(*, policy: str, store_code: str, allowed_stores: Optional[Set[str]],
           scheduled_stores: Optional[Set[str]]) -> Verdict:
    """May this person open a punch at `store_code` today, and if not, why?

    Every argument is REQUIRED and none has a default: a caller that has not read the tenant's
    policy, or has not asked what the schedule says, must not be able to answer this question.

    `allowed_stores` / `scheduled_stores` are FOLDED code sets, or None meaning *the read could not
    be made*. See the module docstring for why an empty `scheduled_stores` is a real answer and an
    empty `allowed_stores` is not.
    """
    if policy not in POLICIES:
        raise ValueError(f"unknown clock-in policy {policy!r}; declared policies are {POLICIES}")
    code = _folded(store_code)
    if policy == POLICY_SCHEDULED_ONLY:
        if scheduled_stores is None:
            return Verdict(True, None, policy, True)
        if code in scheduled_stores:
            return Verdict(True, None, policy, False)
        return Verdict(False, HOLD_NOT_ON_SCHEDULE, policy, False)
    # POLICY_ALLOWED_STORES — today's posture, preserved exactly: an unknown or empty set is a
    # config/read gap and a rep is never trapped by one.
    if not allowed_stores:
        return Verdict(True, None, policy, True)
    if code in allowed_stores:
        return Verdict(True, None, policy, False)
    return Verdict(False, HOLD_NOT_ALLOWED_STORE, policy, False)


def held_stores(*, policy: str, store_codes, allowed_stores: Optional[Set[str]],
                scheduled_stores: Optional[Set[str]]):
    """Of the stores a kiosk is about to OFFER, which would be held — sorted, folded codes.

    The picker's warning and the server's gate are one answer: this delegates to `decide`, so a
    screen cannot promise a punch the route will hold, or warn about one it would open.
    """
    held = set()
    for raw in (store_codes or []):
        if not str(raw or "").strip():
            continue
        verdict = decide(policy=policy, store_code=_folded(raw), allowed_stores=allowed_stores,
                         scheduled_stores=scheduled_stores)
        if not verdict.may_punch:
            held.add(_folded(raw))
    return sorted(held)


def policy_for_rows(rows) -> str:
    """The policy a tenant has DECLARED, from the rows read off `storeops.tenants`.

    Pure, so the fall back to the house default is testable without a database. An absent row, an
    absent column and a word outside `POLICIES` all read as the house default: a junk value must not
    hold a rep out of their own clock, and a CHECK constraint on the column stops one being written.
    """
    for row in (rows or []):
        declared = str((row or {}).get("clock_in_schedule_policy") or "").strip().lower()
        if declared in POLICIES:
            return declared
    return HOUSE_DEFAULT_POLICY
