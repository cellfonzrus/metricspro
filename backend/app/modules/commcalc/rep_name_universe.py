"""A REP PICK NAMES ONE PERSON, HOWEVER THIS REPORT'S FEED SPELLS THEM — and when no row names them
at all, that is an ANSWER and not an empty report. PURE: this module declares sources and folds
names; every database read belongs to its callers.

OWNER REPORT 2026-12-20 (index §COMMCALC-137): *"wht cant we see rosa amata accesspry sales in
luxelinlk"*.

MEASURED FIRST, read-only, against production, and the measurement is the whole design. The roster
spells her **Rosa Mata** (E302, LuxeLink, added 2026-12-07, home store Lefferts) and BOTH sales feeds
carry zero rows under any spelling containing "rosa" or "mata", in every month — her POS salesperson
identity does not exist, so whatever she rang went out under a colleague's login. That is a DATA
state and is reported, never papered over. But measuring it found the mechanism underneath:

★ **EVERY REP FILTER COMPARED THE PICK LETTER-FOR-LETTER.** ★ The options come from the ROSTER
(`GET /core/filter-options` reads `storeops.employees`) and the rows carry whatever the till wrote.
Live, December 2026: of LuxeLink's 49 active roster names **NOT ONE** equals a feed spelling, and of
the house org's 54, **nine** do. So an administrator filtering the accessory report — or any of the
thirty-one rep-filtered reports — by a real, productive rep got an EMPTY REPORT under that person's
own name, for 26 of LuxeLink's 26 reachable reps and 13 of the house's 22. An empty report under a
person's name reads as "they sold nothing".

**THIS IS THE §CORE-87 CLASS, asked about a person instead of a store.** There the pick was compared
letter-for-letter while the feed spelled the same store its own way, and the fix was to resolve the
pick through the one home that already knew the store's other spellings. The same sentence, the same
shape, and the same one-home rule: the resolution here is `core.person_identity.people`, which unions
a DECLARED link (`name_map` / `rep_aliases`, walked as a chain so a cycle in one person's own
declarations does not read as two people) with an order-free spelling match. No second fold of a rep
name is written here, and none may be.

**WHY `people` AND NOT `declared_identities`.** `person_identity` separates them on purpose: the fold
discards word ORDER ("Mark Kellie" / "Kellie Mark"), which is acceptable for a COUNT or a JOIN and is
one employee reading another's pay if used as an AUTHORIZATION equality. A report filter is a join —
WHICH ROWS, after the caller's bound has already decided WHICH ROWS THEY MAY SEE (§CORE-103,
§COMMCALC-121). The bound is never widened here: `spellings_of` only ever narrows a list of names the
caller was already allowed to read, so this cannot reach another person's or another tenant's rows.

★ **AND THE REMEDY SCREEN COULD NOT EXPRESS THE REMEDY.** ★ `REP_UNMATCHED_HINT` sends its reader to
**Merge duplicate reps**, and `GET /commcalc/rep-aliases` built that screen's name universe from two
HAND-LISTED reads — `storeops.shifts` and the carrier advocate report — never the sales feed the
reports key on. Measured live: LuxeLink's advocate report holds ZERO names, so the screen offered 64
schedule spellings and NOT ONE of the nine POS spellings that needed merging. A reader could see the
notice, follow it, and find nothing to fix. That is why "which stored vocabularies name a rep" is ONE
FACT WITH ONE HOME here, DEREFERENCED by the screen rather than copied into it.

**WHAT THIS MODULE DOES NOT CLAIM.** It cannot tell a misspelling from a quiet month and does not
try. §CORE-103 measured that trap (19 of 36 house self logins match no December feed name, but only 7
have any plausible near-spelling at all) and worded its notice to state the fact without asserting the
cause; `unmatched_note` keeps that discipline. A near-match that WOULD identify a real misspelling is
a guess, and a name key built for a join is not an identity (§CORE-33.5a).

**NOTHING SEEN MEANS NOTHING IDENTIFIED** (owner directive 2026-10-30). With no names at all there is
no verdict: `requested_is_unnamed` is False and `unnamed_by_feed` is empty, because an empty
vocabulary cannot convict a name. Unmeasurable is not a fit of zero (§COMMCALC-115).
"""
from __future__ import annotations

from typing import NamedTuple

from app.modules.commcalc import data_lineage_registry as _dlr
from app.modules.core import person_identity as _pi


class RepNameSource(NamedTuple):
    """One stored vocabulary that NAMES A REP: where it lives, the column carrying the name, and what
    a human calls it. `table` is dereferenced from `data_lineage_registry` wherever that registry owns
    the feed, so this module holds no second answer to "which table is the live sales feed"
    (§COMMCALC-03).

    `date_column` is the row's own date, and it is REQUIRED because a bounded read of a vocabulary
    must be bounded on something a human can state. A reader of these names takes the most RECENT
    rows it can afford and says how far back it got: the two hand-listed reads this replaced took
    `.limit(50000)` with NO ORDER AT ALL, and the house org's sales feeds hold 159,073 and 155,677
    rows, so which 50,000 names a screen showed was arbitrary and silently so — the same unordered
    paging that served a third of a feed twice and a third never (`core.feed_read`)."""
    schema: str
    table: str
    column: str
    label: str
    date_column: str


#: EVERY vocabulary a per-rep report may key its rows on. A screen offering spellings to merge offers
#: THESE; a reader asking "could anything name this person" asks THIS list. A new feed that carries a
#: rep name is registered here and nowhere else.
REP_NAME_SOURCES: tuple[RepNameSource, ...] = (
    RepNameSource("commcalc", _dlr.LIVE_SALES_FEED, "salesperson", "the live sales feed",
                  "trans_date"),
    RepNameSource("commcalc", _dlr.MONTHLY_SALES, "salesperson", "the monthly sales archive",
                  "trans_date"),
    RepNameSource("commcalc", _dlr.DLAR_REP, "rep_name", "the carrier advocate report", "created_at"),
    RepNameSource("commcalc", _dlr.DAILY_CLOSING, "employee_name", "the daily closing", "close_date"),
    RepNameSource("storeops", "shifts", "employee_name", "the schedule", "shift_date"),
)

#: The sources a SALES or ACCESSORY figure is keyed on. A report about money sold asks only these: a
#: person named on a schedule has not thereby sold anything, and counting them as "named" would make
#: this verdict unable to answer the owner's own question.
SALES_NAME_SOURCES: tuple[RepNameSource, ...] = tuple(
    s for s in REP_NAME_SOURCES if s.table in (_dlr.LIVE_SALES_FEED, _dlr.MONTHLY_SALES))

#: The row fields those vocabularies land in once a report has read them.
ROW_NAME_FIELDS: tuple[str, ...] = ("salesperson", "rep", "rep_name", "employee_name")


def person_groups(names, links=None) -> dict:
    """{<name UPPER>: <person id>} for a bag of spellings — delegated WHOLE to
    `person_identity.people`, so there is no second answer in this codebase to "are these two
    spellings one person". PURE."""
    return _pi.people(names, links)


def spellings_of(requested, seen_names, links=None) -> tuple:
    """The spellings in `seen_names` that are the SAME PERSON as `requested`, in the order given.
    PURE.

    ★ THE PICK AND ITS RESOLUTION ARE TWO FACTS (§CORE-87) ★ — this returns the feed's own spellings
    and never re-spells the pick, so a control still renders what the reader ticked and an export's
    scope footer still prints it. An empty result does not mean "widen": it means no row names this
    person, which is what `requested_is_unnamed` reports."""
    name = str(requested or "").strip()
    seen = [str(n).strip() for n in (seen_names or ()) if str(n or "").strip()]
    if not name or not seen:
        return ()
    groups = person_groups(seen + [name], links)
    mine = groups.get(name.upper())
    if mine is None:
        return ()
    return tuple(n for n in seen if groups.get(n.upper()) == mine)


def rows_for(rows, requested, seen_names=None, links=None, fields=ROW_NAME_FIELDS) -> list:
    """`rows` narrowed to the person a reader filtered by, however those rows spell them. PURE.

    A blank `requested` returns the SAME LIST OBJECT, so a report that was not filtered cannot shift.
    `seen_names` defaults to the spellings the rows themselves carry — the only vocabulary that can
    decide this report — so a caller cannot accidentally resolve a pick against another report's
    names."""
    if not str(requested or "").strip():
        return rows
    rows = list(rows or [])
    if seen_names is None:
        seen_names = names_in(rows, fields=fields)
    keep = {s.upper() for s in spellings_of(requested, seen_names, links)}
    if not keep:
        return []
    out = []
    for r in rows:
        for f in fields:
            v = str((r or {}).get(f) or "").strip().upper()
            if v and v in keep:
                out.append(r)
                break
    return out


def names_in(rows, fields=ROW_NAME_FIELDS) -> tuple:
    """Every distinct rep spelling a bag of rows carries, first occurrence order. PURE."""
    seen, out = set(), []
    for r in (rows or ()):
        for f in fields:
            v = str((r or {}).get(f) or "").strip()
            if v and v.upper() not in seen:
                seen.add(v.upper())
                out.append(v)
    return tuple(out)


def unnamed_by_feed(roster_names, seen_names, links=None) -> tuple:
    """The roster spellings that NO seen spelling is the same person as, in the order given. PURE.

    This is the OTHER HALF of the merge screen: it has always been able to show the spellings a feed
    carries, and never the people on the roster that no feed names. An empty `seen_names` returns
    nothing at all — an empty vocabulary cannot convict a name."""
    roster = [str(n).strip() for n in (roster_names or ()) if str(n or "").strip()]
    seen = [str(n).strip() for n in (seen_names or ()) if str(n or "").strip()]
    if not roster or not seen:
        return ()
    groups = person_groups(seen + roster, links)
    seen_ids = {groups.get(n.upper()) for n in seen}
    return tuple(n for n in roster if groups.get(n.upper()) not in seen_ids)


def requested_is_unnamed(requested, seen_names, links=None) -> bool:
    """Whether the rep a reader FILTERED BY is named by none of the spellings their own rows carried.
    The administrator-facing sibling of `payout_audience.mine_names`'s `unmatched_self`, which is the
    same state asked from the rep's own seat. PURE.

    False when no rep was requested (no question was asked) and False when nothing was seen (nothing
    identified is not a verdict) — exactly `mine_names`' two abstentions."""
    name = str(requested or "").strip()
    seen = [str(n).strip() for n in (seen_names or ()) if str(n or "").strip()]
    if not name or not seen:
        return False
    return not spellings_of(name, seen, links)


#: ONE WORDING for the administrator's side, as `REP_UNMATCHED_HINT` is the one wording for the rep's
#: own. It STATES THE FACT AND DOES NOT ASSERT THE CAUSE: the server cannot tell a misspelling from a
#: quiet month, and telling a reader a name is misspelled when the person simply had no sales sends
#: them to the wrong screen and teaches them to ignore the notice.
UNMATCHED_NOTE = ("No row in this report's data is filed under **{name}**, so these figures are empty "
                  "for a reason the report cannot settle on its own: either nothing was sold under "
                  "that name, or the till spells this person differently. Check the spelling in "
                  "**Merge duplicate reps**.")


def unmatched_note(requested) -> str:
    """The sentence a surface shows when `requested_is_unnamed` is True. PURE."""
    return UNMATCHED_NOTE.format(name=str(requested or "").strip())


def scope_note(requested, seen_names, links=None) -> dict:
    """The one shape every adopting report publishes, so a page branches on a FACT rather than
    parsing a sentence (§CORE-103's `scope.rep_unmatched`). PURE.

    `matched_as` names the feed's own spellings the pick resolved to, which is what makes a figure
    auditable: a reader who ticked "Diana Antunez" and reads rows filed under "Antunez, Diana" can
    see why."""
    name = str(requested or "").strip()
    matched = spellings_of(name, seen_names, links) if name else ()
    unnamed = requested_is_unnamed(name, seen_names, links)
    return {"rep": name or None,
            "matched_as": list(matched),
            "rep_unmatched": unnamed,
            "note": unmatched_note(name) if unnamed else None}
