"""Canonical ACCESS-SCOPE primitives — REPORTING span vs SCHEDULING reach.

WHY THIS FILE EXISTS
────────────────────
Until now the platform had exactly ONE notion of "which stores does this person cover", resolved
by `app.modules.storeops.router.scope_keyset()` — a module-tree function that four other modules
(commcalc, hr, closing, storeops itself) import across the ownership boundary. That single set was
used for BOTH questions at once:

  Q1 (REPORTING)  "whose NUMBERS may this person see?"      → must be NARROW (their stores)
  Q2 (SCHEDULING) "whom may this person put on a shift?"    → must be WIDE  (employees move around)

Because one set answered both, an operator who wanted a District Manager to be able to schedule a
borrowed rep had to grant that DM **every store** — which silently also widened their REPORTING
access to every store. That is the exact complaint filed 2026-08-03:

    "the DM should be able to pick any employee while scheduling but should have only access to
     his stores for reporting — right now I have to give access to all stores because employees
     move around"

This module makes the two questions SEPARATELY answerable, and makes the reporting answer actually
bind (see MARKET GRANTS below). It is deliberately I/O-thin and side-effect free so it can be unit
proven without a database (see `backend/harness_core_scope.py`).

THE SPLIT (least-invasive shape — no migration, no re-granting)
───────────────────────────────────────────────────────────────
* **Existing grants stay exactly what they are: the REPORTING span.** `storeops.app_users.market`
  / `.store_code` / `.store_codes` + the org-unit subtree a manager owns. Nothing to re-enter.
* **Scheduling reach becomes an explicit, named, CONFIGURABLE role property** —
  `roles.permissions.scheduling_reach` ∈ {'org', 'span'} — instead of an unnamed side effect of
  how wide someone's store grant happens to be.
    - `'org'`  (DEFAULT) = the roster/employee-picker endpoints are span-EXEMPT: the role may pick
                any employee in the tenant when scheduling. This is *already* today's live
                behaviour (`GET /storeops/employees?all_company=true` is unconditionally org-wide
                and every scheduling surface calls it that way), so defaulting to 'org' keeps every
                existing tenant byte-identical. What changes is that it is now DECLARED and
                revocable rather than accidental.
    - `'span'` = lock the roster to the reporting span too (tenants that want the old coupling).
  RULE TWO compliance: a tenant-tunable knob in the role config, not a constant.
* A **reporting** read must NEVER consult `scheduling_reach`, and a **scheduling roster** read must
  never consult the reporting keyset. Call sites say which question they are asking by which
  helper they call — `reporting_span_codes()` vs `roster_span_exempt()`.

MARKET GRANTS MUST ACTUALLY BIND (the second half of the fix)
─────────────────────────────────────────────────────────────
Granting "3 markets" only constrains anything if a market resolves to its member stores. The old
resolver (`storeops._market_store_codes`) matched ONLY `storeops.stores.market`. But this codebase
carries TWO market vocabularies — `storeops.stores.market` and `commcalc.store_mapping.market` —
and they are known to diverge (a store created outside the StoreOps Admin editor lands in
`store_mapping` with a market and in `storeops.stores` with `market = NULL`, or is absent from one
side entirely). Consequence: a market that exists only in `store_mapping` resolved to the EMPTY
set, so the grant constrained nothing usable and the operator fell back to granting all stores.
`GET /storeops/markets` already unions both vocabularies for the *picker*, so the picker could
offer a market the *resolver* could not bind — the worst possible combination.

`market_index()` below is the ONE canonical union (same sourcing + case-insensitive canonicalisation
rules as `_collect_markets`), and it returns the member store CODES and ADDRESSES per market, so a
market grant resolves to a real, enforceable keyset.

EMPLOYEES MOVE AROUND (the reason the coupling hurt)
────────────────────────────────────────────────────
`reporting_employee_ids()` resolves "which employees are inside this reporting span" by home store
UNION *where they actually worked* (shifts / time logs at a store inside the span). Resolving by
home store alone is what made a borrowed rep invisible to the DM whose store they covered — the
other half of why the operator over-granted.

STORE SYNONYMS MUST BIND TOO (2026-08-07)
─────────────────────────────────────────
A third vocabulary exists: `commcalc.store_aliases` — the explicit "this POS/sales-file spelling IS
this store" map that the Store-Matching UI writes and that every ATTRIBUTION path already honours.
The SPAN path did not, so a scoped manager silently lost every sales row whose store string was a
synonym rather than the canonical address. `widen_codes_to_keys()` now folds a store's synonyms into
its keyset — see the full argument (and the proof it cannot widen out of span) in that function.

A STORE HAS MORE THAN ONE ADDRESS SPELLING (2026-08-07)
──────────────────────────────────────────────────────
The two vocabularies do not just disagree about MARKETS — they disagree about ADDRESSES. The same
store_code can carry `storeops.stores.address = "4801 Armitage Chicago"` and
`commcalc.store_mapping.store_address = "4801 W Armitage Ave"`. `build_market_index` folds a store
into ONE row keeping the FIRST non-empty value per field, and `storeops.stores` is read first — so
the store_mapping spelling was silently DISCARDED from `stores[…]["address"]`, and therefore never
reached a span keyset. Sales rows carrying that spelling were invisible to the very manager who owns
the store. `by_market[…]["keys"]` already accumulated BOTH spellings; only the `stores` list was
lossy, and `widen_codes_to_keys` walks the `stores` list.

`alias_keys`-style sibling map `addr_keys` fixes it WITHOUT changing the shape of `stores` (which is
returned verbatim by `GET /core/markets` and feeds the roles/config grant picker). See
`widen_codes_to_keys` for the proof that this cannot widen to a store outside the span.

THE GRANT MODEL (owner rulings #5 / #6 / #7, 2026-08-08)
───────────────────────────────────────────────────────
Three rulings that are ONE change, because they are three faces of the same object — "what does a
person's grant actually name?".

  #5  "clean the bad vlaues and make it drop down with option to select many instead of free text"
      A grant value is a REFERENCE to an existing entity, so it is picked, never typed (RULE THREE)
      — and the highest-stakes possible place to break that rule, because the value is a PERMISSION.
      `resolve_store_grant()` / `resolve_market_grant()` are the canonical resolvers: they take any
      spelling a human or an old free-text box could have produced and return the ONE real store /
      market it names, or None. `None` is an answer, not a fallback — an unresolvable permission
      value is never silently kept as itself at a WRITE boundary.

  #6  "if it is slected then it is granted of not then separate them and let the managers assign it
      as required"
      A market on a manager's record IS a market grant. The defect is that the market half and the
      store half were fused into one undifferentiated set, so nobody — not the admin UI, not the
      operator, not this module — could say WHICH grant produced WHICH store. `login_grant_breakdown()`
      answers per-kind; `login_grant_codes()` still returns the identical union, so NOTHING is
      narrowed here. Narrowing a live person is the owner's call through the UI.

  #7  "they shoudl see their own store"
      `reporting_span_codes()` returns the EMPTY set for scope 'self', and an empty keyset means
      deny-all at ~54 `in_keyset()` call sites — a rep's own store included. `self_store_codes()`
      resolves the rep's OWN store instead. It is deliberately **opt-in** (`self_own_store=True`):
      flipping it on globally would hand every rep their store's PAYROLL, HOURS and colleagues'
      COMMISSION on the ~54 employee-keyed surfaces that share this primitive. `self_employee_ids()`
      is the paired guard — a self caller resolves to exactly ONE employee id, their own — and a
      surface that mixes store-level rows with per-employee pay MUST apply both.

MULTI-TENANT: every read here is `.eq("org_id", org_id)`. Nothing in this module writes.
"""

from __future__ import annotations

import re
import time
from collections import Counter

# ── Scheduling reach ────────────────────────────────────────────────────────────────────────────
REACH_ORG = "org"      # roster/picker spans the whole tenant (DEFAULT = today's live behaviour)
REACH_SPAN = "span"    # roster/picker is limited to the caller's reporting span
SCHEDULING_REACHES = (REACH_ORG, REACH_SPAN)
DEFAULT_SCHEDULING_REACH = REACH_ORG


def scheduling_reach(role_perms) -> str:
    """The role's SCHEDULING reach ('org' | 'span'). Unknown/absent/garbage → 'org', which is
    byte-identical to the behaviour every tenant has today. Never raises."""
    try:
        v = str((role_perms or {}).get("scheduling_reach") or "").strip().lower()
    except Exception:
        return DEFAULT_SCHEDULING_REACH
    return v if v in SCHEDULING_REACHES else DEFAULT_SCHEDULING_REACH


def roster_span_exempt(role_perms) -> bool:
    """True when a SCHEDULING roster / employee-picker read must ignore the reporting span.

    Call this — never `reporting_span_codes()` — from an employee-picker endpoint. It is the marker
    that says out loud "this read is a scheduling reach question, not a reporting question"."""
    return scheduling_reach(role_perms) == REACH_ORG


# ── ROSTER REACH — "who may this login pick a name from?" (owner ruling, 2026-09-13) ─────────────
#
# THE OUTAGE THIS EXISTS TO PREVENT. On 2026-09-12 the house org's `sales_rep` and `store_manager`
# roles were moved from `scheduling_reach = 'org'` to `'span'`. That is a legitimate, wanted change
# — a rep should see their own store's register, not all 52 people in the tenant. But the span it
# fell through to was the REPORTING span (`storeops.caller_scope`), and that span is resolved from
# `storeops.app_users` ALONE. Four active reps have no store pinned on their LOGIN:
#
#     ennio.rodas@gmail.com     E253   store_code=NULL  store_codes=NULL   employees.home_store=B-117
#     l2127martinez@gmail.com   E170   store_code=NULL  store_codes=[]     employees.home_store=B-1800
#     "akberawais@icloud.com"   E252   store_code=NULL  store_codes=NULL   employees.home_store=B-418
#     junooshaik1@gmail.com     E242   store_code=NULL  store_codes=NULL   employees.home_store=B-4712
#
# Every one of them HAS a real home store on the roster. The reporting span never reads it, so their
# span resolved EMPTY, and an empty span is a deny-all: the closing sheet's employee dropdown came
# back with zero names and those stores could not close the night's business. An employee PICKER is
# not a security boundary (pay is already stripped by `payvisibility` before scoping runs) — but an
# empty one stops money being counted, which is strictly worse than showing a name too many.
#
# The second half of the same defect points the other way. `caller_scope` unions MARKET grants into
# a scope-'store' span, and 53 of 65 active reps carry a market on their login, so a rep at one
# Chicago store was being offered 25 colleagues across 13 stores. `self_store_codes` already refuses
# to read market grants for exactly this reason; the roster now goes through it.
#
# The matrix below is the owner's, verbatim: "all sales reps shoudl eb able to submit the sales for
# the store they worked in ... the store manager whocul dbe able to see all employee in thier store
# s, the dm shoudl see eveyrbody int hier market and the market manager and above shoudl be abale to
# see all".

ROSTER_ALL = "all"                 # no filtering — the whole tenant's roster
ROSTER_OWN_STORE = "own_store"     # the store(s) this person actually works at
ROSTER_SPAN = "span"               # the market(s)/unit(s) this person manages


# ── "MARKET MANAGER OR ABOVE", AS A SCOPE TIER — ONE HOME (2026-10-09, index §62) ────────────────
#
# This fact had THREE copies before this comment: `closing/closer_pick.PICK_ANY_SCOPES` ("DM and
# above as scope tiers — the same tiers core.scope.roster_reach treats as market-or-wider", which is
# an admission that the tuple belongs here), `notify/report_registry`'s `role_scopes`, and
# `roster_reach` below. A fourth was about to be written for the month-focus declaration, so the fact
# moved here instead and the callers were wired to it (CLAUDE.md: "writing the registry without
# wiring the callers to it is not a fix at all").
#
# NOT a synonym for `roster_reach(...) != ROSTER_OWN_STORE`. `roster_reach` answers a DIFFERENT
# question — whom may this person SEE on a roster — and it returns ROSTER_ALL for any role that has
# not opted into `scheduling_reach = 'span'`, scope 'store' included. Asking it "is this person a
# market manager or above" therefore answers yes for a sales rep. That mistake was made and caught by
# `harness_month_focus.py` §H3 on 2026-10-09; this function exists so it cannot be made again.
MARKET_OR_WIDER_SCOPES = ("market", "region", "regional", "all")


def is_market_or_wider(role_perms, *, default="all") -> bool:
    """Is this role's REPORTING scope a market, a region or the whole company? PURE; never raises.

    `default` is what a role with no scope recorded is treated as, and it is the CALLER'S decision
    because the two live conventions differ: a closing may be submitted for somebody else by a role
    whose scope is unset (it is read as company-wide), while a surface that is deliberately narrow
    would pass `default=""` and get False.
    """
    try:
        scope = str((role_perms or {}).get("scope") or default).strip().lower()
    except Exception:
        return False
    return scope in MARKET_OR_WIDER_SCOPES


# ── A BOUND AND A FILTER ARE TWO DIFFERENT FACTS ─────────────────────────────────────────────────
#
# THE CLASS, named once so nobody re-derives it. Two separate things decide which markets a report
# may print:
#
#   the BOUND   what the SERVER decided this caller is allowed to see (their assignment)
#   the PICK    what the CALLER asked to look at (a filter on the screen, or a typed URL)
#
# They are not interchangeable, and a route that collapses them into one argument lets the pick
# stand in for the bound. That is exactly what shipped on `GET /commcalc/month-review` in PR #832:
#
#     eff_markets = markets or (",".join(sorted(covered)) if covered else "")
#
# — the caller's own `markets=` REPLACED their assignment, so a manager bounded to one market typed
# another market's name into the URL and was served it, in JSON and inside the PDF. Found by the
# security pass 2026-12-07. The Weekly Performance Review had the intersection right but kept it
# INLINE, so there was no one home to dereference and the second report copied the gate without it.
#
# THE SECOND HALF OF THE TRAP, and the reason this returns a flag rather than just a set: an EMPTY
# market set is FALSY. A caller that writes `if markets:` reads "you may see nothing" as "no filter
# was asked for" and serves everything — the leak the fix was supposed to close, restored by the
# truthiness of `set()`. So the answer is a PAIR, and the only way to learn "no filter at all" is to
# read the second element. An empty set with `unbounded=False` means NOTHING IS VISIBLE, and callers
# must honour it by producing an empty report rather than a whole one.
#
# Comparison is case- and space-insensitive, because the two market vocabularies this file unions
# (`storeops.stores.market` and `commcalc.store_mapping.market`) are known to differ in spelling and
# a bound that fails to bind on capitalisation is not a bound. The LABELS returned are the BOUND's
# own spelling whenever there is a bound, because that is the spelling the server asserted.


def _market_labels(value):
    """A market argument as a list of labels, or None when nothing was given. Pure.

    Accepts the two shapes the call sites hold: a comma-separated string (a query parameter) and any
    iterable of labels (a gate's return). `None` means "not given" and is NOT the same as an empty
    string or an empty list, which mean "given, and it names no market"."""
    if value is None:
        return None
    if isinstance(value, str):
        parts = [x.strip() for x in value.split(",") if x.strip()]
        return parts
    try:
        return [str(x).strip() for x in value if str(x or "").strip()]
    except TypeError:
        return [str(value).strip()] if str(value or "").strip() else []


def _market_cmp(label) -> str:
    """The key two market labels are compared ON. Pure; never raises."""
    return " ".join(str(label or "").strip().lower().split())


def bounded_markets(bound, asked):
    """THE ONE HOME for "which markets may this request actually read".

    Returns `(markets, unbounded)`:

      * `markets`   a frozenset of market LABELS. When there is a bound these are the bound's own
                    spelling, because that is what the server asserted.
      * `unbounded` True ONLY when there is neither a bound nor a pick, i.e. no market filter at
                    all. When it is False the set is exhaustive, EMPTY INCLUDED — an empty set means
                    the request may read no market and the report must come back empty.

    `bound` is the server's decision (None = unbounded, e.g. an administrator). `asked` is the
    caller's filter (None or blank = did not ask). The pick can only NARROW the bound; a market the
    caller is not bounded to is dropped, never served, and asking for one they do not hold leaves
    the intersection empty rather than falling back to the bound.

    PURE: no I/O, no exceptions. Proven in `backend/harness_core_scope.py` §M.
    """
    b = _market_labels(bound)
    a = _market_labels(asked)
    if b is None and a is None:
        return frozenset(), True
    if b is None:
        if not a:
            return frozenset(), True            # asked for nothing, and nothing bounds them
        return frozenset(a), False
    if a is None or not a:
        return frozenset(b), False              # the bound alone, even when it is empty
    wanted = {_market_cmp(x) for x in a}
    return frozenset(x for x in b if _market_cmp(x) in wanted), False


def bounded_markets_csv(bound, asked) -> str:
    """`bounded_markets` as the comma-separated string the query parameters speak. Pure.

    NOT a substitute for the pair: a blank string here is ambiguous in exactly the way the pair
    exists to stop being, so use it only to ECHO the effective scope back to a caller (a label, a
    `params` block), never to decide a filter."""
    markets, _unbounded = bounded_markets(bound, asked)
    return ",".join(sorted(markets))


def roster_reach(role_perms) -> str:
    """Which of the three roster reaches a role gets. Pure; never raises.

    `scheduling_reach = 'org'` (the DEFAULT, and what every role that has not opted in still gets)
    stays ROSTER_ALL, so this is byte-identical to today's behaviour for those roles. Only a role
    that has explicitly opted into 'span' is narrowed, and then by its `scope`:

        scope 'all'              -> ROSTER_ALL        market manager and above see everybody
        scope 'market'/'region'  -> ROSTER_SPAN       a DM sees everybody in their market
        scope 'store'/'self'     -> ROSTER_OWN_STORE  a rep/store manager sees their own store(s)
    """
    if roster_span_exempt(role_perms):
        return ROSTER_ALL
    try:
        scope = str((role_perms or {}).get("scope") or "").strip().lower()
    except Exception:
        return ROSTER_ALL
    if scope in ("store", "self"):
        return ROSTER_OWN_STORE
    if scope in ("market", "region", "regional"):
        return ROSTER_SPAN
    return ROSTER_ALL                                   # 'all', blank, or anything unrecognised


def roster_keyset(client, org_id: str, *, role_perms, app_user, employee_home_store=None,
                  org_unit_codes=None):
    """-> (keyset, why). `keyset is None` means UNRESTRICTED (show the whole roster).

    NEVER RETURNS AN EMPTY SET. That is the whole point: for a reporting read an unresolved scope
    must fail closed (`_rbac_scope_failclosed`), because the cost of guessing wrong is somebody's
    pay on somebody else's screen. For a NAME PICKER the cost of guessing wrong is a store that
    cannot close. So a reach that resolves to nothing degrades to unrestricted and SAYS SO in
    `why` — the misconfiguration is surfaced (GET /core/grant-universe reports it per login), not
    silently turned into a lockout. Callers that need a deny-all keyset want `self_scope_keyset`.
    """
    reach = roster_reach(role_perms)
    if reach == ROSTER_ALL:
        return None, "role reach 'org' — may pick any employee in the tenant"
    if reach == ROSTER_OWN_STORE:
        codes = self_store_codes(client, org_id, app_user,
                                 employee_home_store=employee_home_store)
        why = "own store(s) only — market grants are deliberately not read for a store/self scope"
    else:
        codes = set(org_unit_codes or []) | login_grant_codes(client, org_id, app_user)
        why = "the market(s)/org-unit(s) this login manages"
    codes = {c for c in codes if c}
    if not codes:
        return None, ("NO RESOLVABLE STORE for this login — no store_code/store_codes pin and no "
                      "employees.home_store. Showing the full roster so the store can still close; "
                      "pin this person's store on their login or their employee record to narrow it")
    return widen_codes_to_keys(client, org_id, codes), why


def roster_visible(rows, keyset, *, my_employee_id="", store_field="home_store",
                   employee_field="employee_id"):
    """Filter a roster to what `keyset` allows, with the two exemptions a picker must always make.

    1. THE CALLER THEMSELVES, always. The owner's requirement is "thier anme should default" — a
       default the picker does not contain is not a default. `/employees/visible` has carried this
       exemption since it was written; it now applies to every roster read.
    2. AN EMPLOYEE WITH NO `home_store`, always. A blank home store is NOT "works at no store", it
       is NOT MEASURED — 8 of the 52 active people in the house org are in this state. Dropping
       them makes a real colleague silently unpickable and indistinguishable from one who does not
       exist; that is the silent-zero pattern the house forbids. They stay visible, and the count
       is reported so the data gets fixed rather than papered over.
    """
    if keyset is None:
        return list(rows)
    me = _norm(my_employee_id)
    out = []
    for r in rows:
        store = _norm(r.get(store_field))
        if not store:                                            # unassigned -> not measured
            out.append(r)
        elif store.upper() in keyset:
            out.append(r)
        elif me and _norm(r.get(employee_field)) == me:          # always keep the caller
            out.append(r)
    return out


# ── Canonical market universe ───────────────────────────────────────────────────────────────────
# Small config tables (stores ~10²), but these are read on every scoped request, so a short TTL
# cache keyed on ORG_ID (never on the client object — `get_supabase()` is a process-wide singleton,
# see [[get-supabase-new-client-per-call]]) keeps the resolver cheap. TTL is deliberately tiny so a
# newly-created store/market shows up within seconds.
_MARKET_TTL_S = 30.0
_market_cache: dict[str, tuple[float, dict]] = {}


def _norm(v) -> str:
    return str(v or "").strip()


def _up(v) -> str:
    return _norm(v).upper()


# A market LABEL is a short human place-name ("LI", "NYC", "PA", "North") — it can never legitimately
# contain an HTML/angle-bracket fragment. Junk like "<li>" (a literal list-tag) reached
# commcalc.store_mapping.market once via the free-text "➕ New market" box / bulk-import market column,
# which store the submitted string VERBATIM when it matches no existing market (see
# storeops._canonicalize_market and commcalc._canonical_market) — nothing on either write path rejected
# markup, so once saved it became a permanent selectable option in every market dropdown (migration
# 740 documents the resulting `<li>` on store `<2022>`). This strips any `<...>` tag fragments (and any
# stray angle brackets) BEFORE a value is stored, so that class of junk can never be persisted as a
# market again. Real market names are untouched (they contain no angle brackets); a value that is
# ENTIRELY markup collapses to "" = explicitly unassigned, which every caller already handles.
_MARKET_MARKUP_RE = re.compile(r"<[^>]*>")


def sanitize_market_label(value) -> str:
    """Drop HTML/angle-bracket junk from a market label before it is stored. Trims, removes any
    `<...>` tag fragments and any leftover stray `<`/`>`, and collapses inner whitespace. Returns ""
    when nothing legitimate remains (an all-markup value like "<li>"). Idempotent; never raises."""
    s = _MARKET_MARKUP_RE.sub(" ", str(value or ""))
    s = s.replace("<", " ").replace(">", " ")
    return " ".join(s.split())


_SQUASH_RE = re.compile(r"[^A-Z0-9]")


def _squash(v) -> str:
    """Comparison form for a GRANT VALUE: upper-cased, every non-alphanumeric character dropped.

    Deliberately narrow. It exists so `"B - 2612"` (a live house value) compares equal to the real
    store code `"B-2612"`, and `"ave u"` to `"Ave U"` — i.e. so PUNCTUATION AND CASE DRIFT in a
    hand-typed permission value cannot make it name a different store than the operator meant. It is
    NOT fuzzy matching: nothing here does prefix, edit-distance or token-overlap resolution, because
    a permission value must never be GUESSED at runtime. (The one-time cleanup of the historic
    free-text values used stronger, human-reviewed rules — see migration 740 — precisely because
    those decisions were reviewed by a person and are not safe as code.)

    Collision safety is a property of the tenant's roster, not of this function, so every caller
    that resolves through `_squash` treats a squash that lands on more than ONE physical store as
    UNRESOLVED (see `resolve_store_grant`)."""
    # ACCENT-FOLDED FIRST, through the ONE accent fold (`account.store_identity.fold_accents`,
    # 2026-10-10): `_SQUASH_RE` keeps `í` because it is a word character, so an accented grant value
    # compared unequal to its own plain-ASCII twin. ASCII input is byte-identical.
    from app.modules.account.store_identity import fold_accents as _fold_accents
    return _SQUASH_RE.sub("", _fold_accents(v).upper())


def build_market_index(store_rows, mapping_rows, alias_rows=None) -> dict:
    """PURE: fold the two market vocabularies into one index. Kept separate from I/O so it is unit
    provable.

    `store_rows`   — storeops.stores rows: store_code / address / market
    `mapping_rows` — commcalc.store_mapping rows: store_code / store_address / market
    `alias_rows`   — commcalc.store_aliases rows: alias / store_code  (OPTIONAL; None/[] reproduces
                     the pre-2026-08-07 index byte-for-byte apart from an empty "alias_keys")

    Returns {"markets": [canonical names, sorted case-insensitively],
             "by_market": {market_lower: {"market": canonical,
                                          "codes": {UPPER store_code, …},
                                          "keys":  {UPPER store_code + UPPER address, …}}},
             "stores": [{"store_code", "address", "market"} …],
             "alias_keys": {UPPER store_code: {UPPER alias, …}},
             "addr_keys": {UPPER store_code: {UPPER address, …}}}

    Canonical casing = the most-common spelling seen (ties → alphabetically first), matching
    `storeops._collect_markets` exactly so the picker and the resolver can never disagree.

    ALIASES ARE NOT STORES. `alias_rows` is folded into `alias_keys` ONLY — deliberately never
    through `add()`. An alias must never invent a store, join a market, appear in `stores` (which
    feeds the `/core/markets` grant picker), or change a market's canonical spelling. It is a pure
    ROW-MATCHING synonym for a store_code that already exists, and nothing else.

    `stores` is UNCHANGED — still exactly one row per store with ONE display `address` (first
    non-empty wins), because it is returned verbatim by `GET /core/markets` to the roles/config
    grant picker and used as a display address by `storeops._dm_target_rows`. BOTH `alias_keys`
    and `addr_keys` are SIBLING maps used for matching only. Nothing that reads `stores`,
    `markets` or `by_market` changes shape or content."""
    variants: dict[str, Counter] = {}
    by_market: dict[str, dict] = {}
    stores: dict[str, dict] = {}   # UPPER store_code (or UPPER address when codeless) → row
    addr_keys: dict[str, set] = {}  # UPPER store_code → EVERY UPPER address spelling seen for it

    def add(code, address, market):
        code, address, market = _norm(code), _norm(address), _norm(market)
        # EVERY spelling, not just the one that wins the `stores` merge. Requires a real code:
        # the keyset is looked up BY CODE, so a codeless row can never be reached anyway.
        if code and address:
            addr_keys.setdefault(_up(code), set()).add(_up(address))
        skey = _up(code) or _up(address)
        if skey:
            cur = stores.get(skey)
            if cur is None:
                stores[skey] = {"store_code": code, "address": address, "market": market or None}
            else:
                # First non-empty value wins per field, so a mapping row can fill a gap in the
                # storeops row (and vice-versa) without ever overwriting a real value.
                if not cur.get("store_code") and code:
                    cur["store_code"] = code
                if not cur.get("address") and address:
                    cur["address"] = address
                if not cur.get("market") and market:
                    cur["market"] = market
        if not market:
            return
        variants.setdefault(market.lower(), Counter())[market] += 1
        b = by_market.setdefault(market.lower(), {"market": market, "codes": set(), "keys": set()})
        if code:
            b["codes"].add(_up(code))
            b["keys"].add(_up(code))
        if address:
            b["keys"].add(_up(address))

    for r in (store_rows or []):
        add(r.get("store_code"), r.get("address"), r.get("market"))
    for r in (mapping_rows or []):
        add(r.get("store_code"), r.get("store_address") or r.get("address"), r.get("market"))

    # store_code -> its sales/POS synonyms. commcalc.store_aliases is UNIQUE on
    # (org_id, LOWER(TRIM(alias))), so one alias string can belong to AT MOST ONE store_code — two
    # stores can never both claim the same synonym, which is what makes it safe to fold a synonym
    # into a span (see widen_codes_to_keys).
    alias_keys: dict[str, set] = {}
    for r in (alias_rows or []):
        code, alias = _up(r.get("store_code")), _up(r.get("alias"))
        if code and alias:
            alias_keys.setdefault(code, set()).add(alias)

    for lk, counts in variants.items():
        by_market[lk]["market"] = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]
    markets = sorted((b["market"] for b in by_market.values()), key=lambda s: s.lower())
    store_list = sorted(stores.values(), key=lambda s: (s.get("store_code") or s.get("address") or ""))

    # ── GRANT RESOLUTION SIBLINGS (2026-08-08, ruling #5) ───────────────────────────────────────
    # THREE new TOP-LEVEL keys. `markets`, `by_market`, `stores`, `alias_keys` and `addr_keys` are
    # untouched in shape and content — `GET /core/markets` returns only `markets` + `stores`, so the
    # grant picker's payload is byte-identical and every existing reader is unaffected.
    #
    #   roster_codes — UPPER codes that came from the OPERATIONAL roster (storeops.stores). This is
    #                  the vocabulary shifts / timelog / employees.home_store actually speak, so it
    #                  is the one a normalised grant should land in.
    #   key_index    — SQUASHED spelling (code | address | alias) -> {UPPER codes that own it}. The
    #                  single lookup behind resolve_store_grant.
    #   code_groups  — UPPER code -> {every UPPER code naming the SAME PHYSICAL STORE}. A tenant can
    #                  carry two code vocabularies for one store (live Luxelink: `Diversey` in
    #                  storeops.stores and `LUX-CHI-DIVERSEY` in commcalc.store_mapping, same
    #                  address) — 19 of that tenant's 39 mapping rows are such duplicates. Two codes
    #                  sharing an address are ONE store, and a resolver that treats them as two makes
    #                  a picker offer the same store twice (pick the wrong one and the grant binds
    #                  only half the data).
    roster_codes = {_up(r.get("store_code")) for r in (store_rows or []) if _norm(r.get("store_code"))}
    by_addr: dict[str, set] = {}
    for code, addrs in addr_keys.items():
        for a in addrs:
            sq = _squash(a)
            if sq:
                by_addr.setdefault(sq, set()).add(code)
    code_groups: dict[str, set] = {}
    for codes in by_addr.values():
        merged = set(codes)
        for c in codes:
            merged |= code_groups.get(c, set())
        for c in merged:
            code_groups[c] = merged
    for c in (_up(s.get("store_code")) for s in store_list if _norm(s.get("store_code"))):
        code_groups.setdefault(c, {c})
    key_index: dict[str, set] = {}
    for c in code_groups:
        key_index.setdefault(_squash(c), set()).add(c)
    for sq, codes in by_addr.items():
        key_index.setdefault(sq, set()).update(codes)
    for code, aliases in alias_keys.items():
        for a in aliases:
            sq = _squash(a)
            if sq:
                key_index.setdefault(sq, set()).add(code)
    return {"markets": markets, "by_market": by_market, "stores": store_list,
            "alias_keys": alias_keys, "addr_keys": addr_keys,
            "roster_codes": roster_codes, "key_index": key_index, "code_groups": code_groups}


def market_index(client, org_id: str, *, fresh: bool = False) -> dict:
    """The org's canonical market universe (see build_market_index). Each source is best-effort —
    a read failure on one vocabulary never blanks the other, and a missing table degrades to an
    empty side rather than a 500 (contract §5)."""
    now = time.time()
    if not fresh:
        hit = _market_cache.get(org_id)
        if hit and (now - hit[0]) < _MARKET_TTL_S:
            return hit[1]
    store_rows, mapping_rows, alias_rows = [], [], []
    try:
        store_rows = (client.schema("storeops").table("stores")
                      .select("store_code,address,market").eq("org_id", org_id)
                      .limit(5000).execute().data) or []
    except Exception as e:                                          # pragma: no cover - I/O guard
        print(f"WARN core.scope market_index storeops.stores read failed: {e}")
    try:
        mapping_rows = (client.schema("commcalc").table("store_mapping")
                        .select("store_code,store_address,market").eq("org_id", org_id)
                        .limit(5000).execute().data) or []
    except Exception as e:                                          # pragma: no cover - I/O guard
        print(f"WARN core.scope market_index commcalc.store_mapping read failed: {e}")
    try:
        # Store SYNONYMS (the Store-Matching UI's explicit map). Folded in here — same cache, same
        # TTL, same org key — rather than as a per-request scan, because widen_codes_to_keys() runs
        # on EVERY scoped request. A missing/unreadable table degrades to no aliases, which is
        # exactly the pre-2026-08-07 behaviour. Truncation at the limit can only DROP a synonym
        # (narrow), never invent one, so the failure direction is fail-safe.
        alias_rows = (client.schema("commcalc").table("store_aliases")
                      .select("alias,store_code").eq("org_id", org_id)
                      .limit(20000).execute().data) or []
    except Exception as e:                                          # pragma: no cover - I/O guard
        print(f"WARN core.scope market_index commcalc.store_aliases read failed: {e}")
    idx = build_market_index(store_rows, mapping_rows, alias_rows)
    _market_cache[org_id] = (now, idx)
    return idx


def canonical_markets(client, org_id: str) -> list:
    """Every market the org actually has, from BOTH vocabularies — the pick-don't-type option
    source (RULE THREE) that is guaranteed to match what `market_store_codes()` can bind."""
    return list(market_index(client, org_id).get("markets") or [])


# ── CANONICAL MARKET ENUMERATION — the ONE option-list composition (owner directive 2026-09-04:
# "B-1115 is under super nova and LI market under Cellfonz R us, that has been missing from a lot
# of reports when market is chosen, this needs to be fixed as a design not a band aid as this could
# happen to a new store also").
#
# `canonical_markets` above IS the org's market VOCABULARY (the same union index the resolver and
# the grant machinery bind — a dropdown built from it can never offer a dead filter, and a filter
# built from it can never miss an offered market). What kept breaking was the OPTION LISTS: each
# report enumerated markets from its own source — the rows it happened to load, one vocabulary
# table, a module-local ledger aggregate — so a market recorded on only ONE side (B-1115/LI's exact
# shape: storeops.stores.market only, no store_mapping row, no aliases) appeared in some dropdowns
# and silently vanished from others. The design rule, mirroring §13a resolution:
#
#     EVERY market dropdown/enumeration = the canonical vocabulary UNION whatever market spellings
#     the surface's own rows actually carry (so an orphan stamp is still selectable), composed by
#     merge_market_options / org_market_options below. Sentinels ("(no market)") are appended by
#     the caller AFTER composing. A new market typed on a new store is in the vocabulary the moment
#     the row exists, so it appears in every converged dropdown with zero extra setup.
#
# ENFORCED BY CI: backend/harness_market_enumeration_guard.py pins every market-enumeration site;
# truth table for the B-1115/LI shape: backend/harness_market_vocabulary_truth.py.
def merge_market_options(canonical, present=()) -> list:
    """PURE: THE market option-list composition — canonical vocabulary ∪ markets present in the
    surface's data. Case/whitespace-insensitive dedupe with the CANONICAL spelling winning (so a
    dropdown can never offer both "LI" and "li"); a present-only spelling (a stamp the vocabulary
    does not know) is kept verbatim rather than dropped — it labels real rows. Blanks are never
    options. Sorted case-insensitively. Never raises."""
    out: dict[str, str] = {}
    for m in (canonical or []):
        s = _norm(m)
        if s:
            out.setdefault(" ".join(s.split()).casefold(), s)
    for m in (present or []):
        s = _norm(m)
        if s:
            out.setdefault(" ".join(s.split()).casefold(), s)
    return sorted(out.values(), key=lambda s: (s.casefold(), s))


def org_market_options(client, org_id: str, present=()) -> list:
    """I/O twin of `merge_market_options` off the cached canonical index: the option list every
    market dropdown must serve — the org's full vocabulary plus this surface's own stamps. Degrades
    to the present-list alone if the index is unreadable (options never blank a working page)."""
    try:
        canon = canonical_markets(client, org_id)
    except Exception as e:                                          # pragma: no cover - I/O guard
        print(f"WARN core.scope org_market_options canonical read failed: {e}")
        canon = []
    return merge_market_options(canon, present)


# ── CANONICAL STORE ENUMERATION — the ONE store option-list composition ─────────────────────────
# (owner 2026-10-02, after the B-2778 → B-1598 merge: "if they are merged it will show only one
# data as the store got replaced by the other" — the money merged, the PICKER did not.)
#
# `build_market_index` already records WHICH SPELLINGS ARE ONE STORE, and says so in its own
# comment: "Two codes sharing an address are ONE store, and a resolver that treats them as two
# makes a picker offer the same store twice." That fact has ONE home — `code_groups` — and the
# option lists were not dereferencing it. Measured live on the house org the day this was written:
# 58 options for 31 real stores, 27 of them offered twice, because a roster row with no address
# contributed its bare CODE while the mapping row contributed the ADDRESS of the same store.
#
# Same design rule as the market twin directly above, and the same reason:
#
#     EVERY store dropdown/enumeration = ONE option per PHYSICAL STORE (`code_groups`), labelled
#     with its best known spelling, UNION whatever store spellings the surface's own rows carry
#     that the index cannot bind (so an orphan row is still selectable, never silently dropped).
#
# This is a DISPLAY fold only. No row is rewritten, no resolution changes, and nothing here decides
# what a filter MATCHES — `build_store_matcher` / `store_resolver` keep that job and already accept
# every spelling, which is exactly why collapsing the duplicates is safe.
def build_store_options(idx, present=()) -> list:
    """PURE: THE store option-list composition — one option per physical store from the canonical
    union index, plus any spelling present in the surface's own rows that the index cannot bind.

    Returns [{"store": display, "market": canonical market or None, "also_known_as": [other
    spellings, sorted]} …] sorted case-insensitively by `store`, one entry per store.

    DISPLAY PICK, deterministic and documented rather than guessed: among every spelling the
    group's rows carry, a STREET ADDRESS (one starting with a digit) beats a bare store code,
    because a code is what a picker shows when nobody ever recorded the address; among equals the
    alphabetically-first spelling wins so the label never flickers between reads. Every spelling
    NOT chosen is returned in `also_known_as`, so a fold is always visible and never silent.

    A `present` spelling the index CAN bind adds nothing (it is already that store's option). One
    it cannot bind becomes its own option, kept verbatim — an unmapped store is still a real row
    worth filtering on. Blanks are never options. Never raises."""
    idx = idx or {}
    groups = idx.get("code_groups") or {}
    code_market = build_market_by_code(idx)
    rows_by_code: dict = {}
    codeless: list = []
    for srow in (idx.get("stores") or []):
        c = _up(srow.get("store_code"))
        if c:
            rows_by_code[c] = srow
        elif _norm(srow.get("address")):
            codeless.append(srow)

    def _pick(spellings):
        # street address first (a bare code is the fallback label, never the preferred one)
        return sorted(spellings, key=lambda v: (not v[:1].isdigit(), v.casefold(), v))[0]

    out: dict = {}          # casefolded display -> option
    seen_keys: set = set()  # every squashed spelling already covered by an option

    def _emit(spellings, market):
        spellings = sorted({_norm(v) for v in spellings if _norm(v)}, key=lambda s: (s.casefold(), s))
        if not spellings:
            return
        display = _pick(spellings)
        for v in spellings:
            seen_keys.add(_squash(v))
        cur = out.get(display.casefold())
        if cur is None:
            out[display.casefold()] = {"store": display, "market": market or None,
                                       "also_known_as": [v for v in spellings if v != display]}
        else:                                   # two groups landing on one label: keep the union
            if not cur.get("market") and market:
                cur["market"] = market
            cur["also_known_as"] = sorted(
                {*cur["also_known_as"], *(v for v in spellings if v != display)},
                key=lambda s: (s.casefold(), s))

    done: set = set()
    for code in sorted(groups):
        if code in done:
            continue
        group = {c for c in (groups.get(code) or {code})}
        done |= group
        spellings, markets = set(), set()
        for c in sorted(group):
            srow = rows_by_code.get(c) or {}
            spellings.add(_norm(srow.get("store_code")) or c)
            if _norm(srow.get("address")):
                spellings.add(_norm(srow.get("address")))
            if code_market.get(c):
                markets.add(code_market[c])
        _emit(spellings, next(iter(markets)) if len(markets) == 1 else None)
    for srow in codeless:
        _emit({_norm(srow.get("address"))}, _norm(srow.get("market")) or None)

    key_index = idx.get("key_index") or {}
    for v in (present or []):
        v = _norm(v)
        sq = _squash(v)
        if not v or not sq or sq in seen_keys or sq in key_index:
            continue
        seen_keys.add(sq)
        _emit({v}, None)
    return sorted(out.values(), key=lambda o: (o["store"].casefold(), o["store"]))


def fold_store_spellings(idx, spellings) -> list:
    """PURE: collapse a CALLER'S OWN ordered list of store spellings to one per physical store,
    keeping the FIRST spelling given for each — so a surface with a measured reason to prefer its
    own vocabulary (payables prefers `commcalc.store_mapping.store_address`, which is what its rows
    actually carry) dereferences the SAME `code_groups` fact without having its labels changed.

    `build_store_options` ENUMERATES the org's stores from the index; this DEDUPES a list the
    caller already built. Both read which spellings are one store from the one home, neither
    re-derives it. A spelling the index cannot bind is never dropped — it keeps its own slot.
    Order is preserved. Blanks are dropped. Never raises."""
    idx = idx or {}
    key_index = idx.get("key_index") or {}
    groups = idx.get("code_groups") or {}
    out, seen = [], set()
    for raw in (spellings or []):
        v = _norm(raw)
        sq = _squash(v)
        if not v or not sq:
            continue
        codes = key_index.get(sq) or set()
        group = frozenset(sorted({c for code in codes for c in (groups.get(code) or {code})})) or sq
        if group in seen:
            continue
        seen.add(group)
        out.append(v)
    return out


def org_store_options(client, org_id: str, present=()) -> list:
    """I/O twin of `build_store_options` off the cached canonical index: the option list every
    store dropdown must serve. Degrades to the present spellings alone if the index is unreadable
    (options never blank a working page)."""
    try:
        idx = market_index(client, org_id)
    except Exception as e:                                          # pragma: no cover - I/O guard
        print(f"WARN core.scope org_store_options index read failed: {e}")
        idx = {}
    return build_store_options(idx, present)


def market_store_codes(client, org_id: str, market) -> set:
    """store_codes in a market (case-insensitive market match), from the canonical union.

    Replaces `storeops._market_store_codes`, which read only `storeops.stores.market` and therefore
    returned the EMPTY set for any market that lives (or is only spelled) in commcalc.store_mapping."""
    lk = _norm(market).lower()
    if not lk:
        return set()
    b = (market_index(client, org_id).get("by_market") or {}).get(lk)
    return set(b["codes"]) if b else set()


def _orphan_stores_visible() -> bool:
    """Fail-safe switch for the market-orphan fix. Default ON — a market-scoped login sees the org's
    market-less stores (owner ruling, 2026-08). MARKET_ORPHAN_STORES_VISIBLE=0 restores the old
    behaviour (orphans hidden) via one env change, same reversible posture as the other scope knobs."""
    import os
    return os.environ.get("MARKET_ORPHAN_STORES_VISIBLE", "1").strip().lower() not in ("0", "false", "no", "off")


def orphan_codes_from_index(idx) -> set:
    """PURE: UPPER store_codes that belong to NO market in EITHER vocabulary — the market-less
    'orphan' stores. `stores[…]["market"]` is the folded 'first non-empty market wins' across
    storeops.stores + commcalc.store_mapping, so a falsy value here means unassigned on BOTH sides.
    Codeless rows are skipped (a span is keyed by code)."""
    return {_up(s.get("store_code")) for s in ((idx or {}).get("stores") or [])
            if _norm(s.get("store_code")) and not _norm(s.get("market"))}


def orphan_store_codes(client, org_id: str) -> set:
    """The org's market-less store codes (see orphan_codes_from_index), off the cached market index."""
    return orphan_codes_from_index(market_index(client, org_id))


def market_store_keys(client, org_id: str, market) -> set:
    """Like `market_store_codes` but ALSO the store addresses — rows across this codebase key their
    store column on either a code or an address, which is exactly why `scope_keyset` widens codes
    into keys before matching.

    NOTE: this helper has no production caller today (the span path is `widen_codes_to_keys`) and is
    deliberately left SYNONYM-FREE — a market is a property of a store, not of a POS spelling. Any
    future caller that needs to match sales-file store strings must use `widen_codes_to_keys`."""
    lk = _norm(market).lower()
    if not lk:
        return set()
    b = (market_index(client, org_id).get("by_market") or {}).get(lk)
    return set(b["keys"]) if b else set()


def invalidate_market_index(org_id: str = None) -> None:
    """Drop the cached universe (call after a store/market write so the picker is instantly current)."""
    if org_id is None:
        _market_cache.clear()
    else:
        _market_cache.pop(org_id, None)


# ── STORE → MARKET RESOLUTION — the ONE canonical answer to "which market is this store in?" ─────
# (owner directive 2026-09-03: "1115 Liberty Ave … assigned LI … does not show up under any filter
# in the rep incentive report but shows in the daily target report … fix once for all").
#
# Before this, the codebase carried AT LEAST NINE sibling store→market resolvers: seven copies of a
# commcalc.store_mapping-ONLY lookup (`_store_market_resolver`, the Sales-Report / Exec-MTD inline
# copies, `_market_for_fn`, `_prod_store_maps`, `_cr_market_resolver`, `_accrual_market_map`) and a
# family of storeops.stores-ONLY joins (Daily Targets roster, coaching, closing rollup/summary/
# envelope, payroll approvals, store visits …). The two vocabularies are KNOWN to diverge (see the
# module header): live Cellfonz store B-1115 "1115 Liberty Ave" carries market "LI" in
# storeops.stores and has NO store_mapping row at all — so it filtered fine on every
# storeops-sourced report (Daily Targets) and vanished from every store_mapping-sourced one
# (Rep Incentive). The mirror-image failure (market only in store_mapping) hits the other family.
#
# `build_store_market_lookup` below is the ONE resolver, over the SAME canonical union index the
# span/grant machinery binds (`build_market_index`: storeops.stores ∪ commcalc.store_mapping ∪
# commcalc.store_aliases). Every report that stamps or filters rows by market must resolve through
# it (or through `market_by_code` for code-keyed rows). `harness_market_resolution_guard.py` pins
# the call-site inventory so a new sibling resolver fails CI.

def build_market_by_code(idx) -> dict:
    """PURE: {UPPER store_code -> canonical market name} from the union index.

    The market is the FOLDED per-store value (`stores[…]["market"]`: first non-empty across
    storeops.stores → commcalc.store_mapping — the same fold `orphan_codes_from_index` and the
    grant picker trust). A code with no market of its own inherits the market of its physical
    store group (`code_groups`) when that group agrees on exactly ONE market — the Luxelink
    two-codes-one-store shape — and stays '' when the group disagrees (fail closed, never guess)."""
    stores = (idx or {}).get("stores") or []
    groups = (idx or {}).get("code_groups") or {}
    own = {}
    for s in stores:
        c = _up(s.get("store_code"))
        if c:
            own[c] = _norm(s.get("market"))
    out = dict(own)
    for c, mk in own.items():
        if mk:
            continue
        group_mks = {own.get(g) for g in (groups.get(c) or ()) if own.get(g)}
        if len(group_mks) == 1:
            out[c] = next(iter(group_mks))
    return out


def build_store_market_lookup(idx) -> tuple:
    """PURE: `(resolve, markets)` — resolve(raw store string) -> canonical market name, or ''.

    THE canonical store→market resolver (see the section comment above). Accepts, in order:
      1. any KEY spelling of a store — its store_code, ANY address spelling from EITHER vocabulary,
         or a commcalc.store_aliases POS synonym — matched case/punctuation-insensitively via the
         index's `key_index` (the same `_squash` identity `resolve_store_grant` uses);
      2. a codeless store's address (storeops/mapping rows with no store_code — matched against the
         folded `stores` list);
      3. the LEADING STREET NUMBER of the string, when exactly ONE market owns that number across
         every known address spelling (the legacy `_store_market_resolver` tolerance — but
         fail-closed: the old first-row-wins tiebreak on a duplicated number is replaced by ''
         on ambiguity, matching statement_filter.build_store_matcher).
    A spelling that matches stores in MORE THAN ONE market resolves to '' (fail closed), never to
    an arbitrary winner. `markets` is the canonical union list (idx['markets']) — the SAME options
    the resolver can actually bind, so a picker built from it can never offer a dead filter.

    Per-org data only ever enters through `idx` (RULE TWO: no tenant branches here)."""
    idx = idx or {}
    code_market = build_market_by_code(idx)
    key_market: dict = {}          # squashed key -> market ('' = known-ambiguous, fail closed)

    def _learn(sq, mk):
        if not sq:
            return
        cur = key_market.get(sq)
        if cur is None:
            key_market[sq] = mk
        elif cur and mk and cur.lower() != mk.lower():
            key_market[sq] = ""    # two markets claim this spelling — never guess
        elif not cur and mk:
            key_market[sq] = mk

    for sq, codes in (idx.get("key_index") or {}).items():
        mks = {code_market.get(c) for c in codes if code_market.get(c)}
        _learn(sq, next(iter(mks)) if len(mks) == 1 else ("" if len(mks) > 1 else ""))
    for s in (idx.get("stores") or []):           # codeless rows never reach key_index
        if not _norm(s.get("store_code")) and _norm(s.get("address")) and _norm(s.get("market")):
            _learn(_squash(s.get("address")), _norm(s.get("market")))

    num_market: dict = {}          # leading street number -> market ('' = ambiguous)
    def _learn_num(addr, mk):
        m = re.match(r"\s*(\d+)", str(addr or ""))
        if m and mk:
            n = m.group(1)
            cur = num_market.get(n)
            if cur is None:
                num_market[n] = mk
            elif cur and cur.lower() != mk.lower():
                num_market[n] = ""
    for code, addrs in (idx.get("addr_keys") or {}).items():
        for a in (addrs or ()):
            _learn_num(a, code_market.get(code))
    for s in (idx.get("stores") or []):
        if not _norm(s.get("store_code")):
            _learn_num(s.get("address"), _norm(s.get("market")))

    def resolve(store) -> str:
        sq = _squash(store)
        if not sq:
            return ""
        hit = key_market.get(sq)
        if hit is not None:
            return hit            # '' here means known-but-ambiguous: fail closed, no number fallback
        m = re.match(r"\s*(\d+)", str(store or ""))
        return num_market.get(m.group(1), "") if m else ""

    return resolve, list(idx.get("markets") or [])


def store_market_resolver(client, org_id: str):
    """(resolve, markets) over the org's cached canonical union index — the I/O twin of
    `build_store_market_lookup`. Every store/market-filtering report resolves through this
    (or `market_by_code`); never through a single vocabulary."""
    return build_store_market_lookup(market_index(client, org_id))


def market_by_code(client, org_id: str) -> dict:
    """{UPPER store_code -> canonical market} off the cached union index — for surfaces whose rows
    already carry a store_code (closing, payroll approvals, accrual boards …)."""
    return build_market_by_code(market_index(client, org_id))


# ── GRANT RESOLUTION — a permission value names a REAL entity or it names nothing (ruling #5) ────
# `RESOLVED` / `AMBIGUOUS` / `UNKNOWN` / `EMPTY` are the four honest answers. Every caller must
# handle AMBIGUOUS and UNKNOWN explicitly; neither may be silently coerced into "keep what was
# typed", which is exactly how `3738 26th Street`, `3248 Lawarance`, `3560 Norstand Ave`,
# `B - 2612` and `Floating` became live permission values.
GRANT_EMPTY = "empty"
GRANT_RESOLVED = "resolved"
GRANT_AMBIGUOUS = "ambiguous"
GRANT_UNKNOWN = "unknown"


def resolve_store_grant(client, org_id: str, value) -> tuple:
    """Resolve ANY spelling of a store into the ONE real store it names.

    Returns `(code|None, status, detail)` where status is one of the GRANT_* constants and `code`
    is the tenant's OPERATIONAL store code (storeops.stores vocabulary preferred, because that is
    what shifts / timelog / employees.home_store speak).

    Accepts, in this order and NOTHING else:
      1. the store CODE itself (case- and punctuation-insensitive: `"b-418"`, `"B - 2612"`),
      2. a POS/sales SYNONYM from `commcalc.store_aliases` (the Store-Matching UI's own map),
      3. an ADDRESS spelling from EITHER vocabulary (`storeops.stores.address` or
         `commcalc.store_mapping.store_address`).

    There is NO prefix, no edit-distance and no token-overlap rule here, on purpose: this function
    decides who may read a store's numbers, so it may never GUESS. `"3738 26th Street"` returns
    (None, UNKNOWN, …) even though a human can see it was meant to be `3735 26th` — that judgement
    belongs to the owner in the UI, not to a matcher at runtime.

    AMBIGUOUS is returned when a spelling names more than one PHYSICAL store. Two codes that share
    an address are the same store (`code_groups`), so a tenant carrying two code vocabularies for
    one store resolves cleanly rather than being rejected."""
    v = _norm(value)
    if not v:
        return None, GRANT_EMPTY, ""
    idx = market_index(client, org_id)
    hits = (idx.get("key_index") or {}).get(_squash(v)) or set()
    if not hits:
        return None, GRANT_UNKNOWN, f"{v!r} is not a store code, synonym or address in this org"
    groups = idx.get("code_groups") or {}
    physical = set()
    for c in hits:
        physical |= (groups.get(c) or {c})
    for c in hits:
        if not (groups.get(c) or {c}) >= hits:
            return None, GRANT_AMBIGUOUS, f"{v!r} names more than one store: {sorted(hits)}"
    roster = idx.get("roster_codes") or set()
    display = {_up(s.get("store_code")): _norm(s.get("store_code"))
               for s in (idx.get("stores") or []) if _norm(s.get("store_code"))}
    preferred = sorted(physical & roster) or sorted(physical)
    code = display.get(preferred[0], preferred[0])
    return code, GRANT_RESOLVED, f"{v!r} -> {code!r}"


def resolve_market_grant(client, org_id: str, value) -> tuple:
    """Resolve a market grant against the canonical market union (the SAME vocabulary
    `market_store_codes` binds, so the picker can never offer what the resolver cannot bind).

    Returns `(canonical|None, status, detail)`. A market that exists but currently contains NO
    store still RESOLVES — it is a real market that happens to be empty, which is a roster problem,
    not a bad permission value. A spelling that is in neither vocabulary is UNKNOWN (live: the `15`
    fragment in one house user's `market = "15, NYC, LI"`)."""
    v = _norm(value)
    if not v:
        return None, GRANT_EMPTY, ""
    b = (market_index(client, org_id).get("by_market") or {}).get(v.lower())
    if not b:
        return None, GRANT_UNKNOWN, f"{v!r} is not a market in this org"
    return b["market"], GRANT_RESOLVED, f"{v!r} -> {b['market']!r}"


def normalize_grants(client, org_id: str, *, market=None, store_code=None, store_codes=None) -> dict:
    """Normalise a WRITE of a person's grants (the `/core/users/assign` boundary).

    Returns
      {"market": "NYC, LI" | None,        canonical spellings, order preserved, de-duplicated
       "store_code": "B-418" | None,      the PRIMARY pin (first of store_codes)
       "store_codes": ["B-418", …],
       "rejected": [{"kind": "store"|"market", "value": …, "status": …, "detail": …}, …]}

    RULE THREE at the SERVER, not just in the picker. The admin UI can only offer real stores and
    real markets, but the UI is not the boundary — a stale tab, a bulk sheet upload or a curl can
    still post anything, and the values it posts become permissions. Anything that does not resolve
    is REJECTED and reported back; nothing unresolvable is ever written.

    `market=None` / `store_codes=None` mean "not supplied, leave alone" and are passed straight
    through, so a caller that only edits one half never clears the other."""
    out = {"market": market, "store_code": store_code, "store_codes": store_codes, "rejected": []}
    if market is not None:
        canon, seen = [], set()
        for part in str(market or "").split(","):
            p = _norm(part)
            if not p:
                continue
            c, status, detail = resolve_market_grant(client, org_id, p)
            if c is None:
                out["rejected"].append({"kind": "market", "value": p, "status": status, "detail": detail})
                continue
            if c.lower() not in seen:
                seen.add(c.lower())
                canon.append(c)
        out["market"] = ", ".join(canon) if canon else None
    if store_codes is not None or store_code is not None:
        raw = list(store_codes) if store_codes is not None else []
        if store_code is not None and _norm(store_code) and not raw:
            raw = [store_code]
        canon, seen = [], set()
        for sc in raw:
            c, status, detail = resolve_store_grant(client, org_id, sc)
            if c is None:
                out["rejected"].append({"kind": "store", "value": _norm(sc), "status": status,
                                        "detail": detail})
                continue
            if c.upper() not in seen:
                seen.add(c.upper())
                canon.append(c)
        if store_codes is not None:
            out["store_codes"] = canon
        # The PRIMARY pin stays the first of the set, so "one store" and "several stores" are the
        # same shape and `store_code` can never disagree with `store_codes` again.
        out["store_code"] = canon[0] if canon else None
    return out


# ── REPORTING span ──────────────────────────────────────────────────────────────────────────────
GRANT_KIND_MARKET = "market"
GRANT_KIND_STORE = "store"
GRANT_KINDS = (GRANT_KIND_MARKET, GRANT_KIND_STORE)


def login_grant_breakdown(client, org_id: str, app_user) -> dict:
    """The SAME grants `login_grant_codes` returns, but ATTRIBUTED to the grant that produced them
    (owner ruling #6, 2026-08-08).

    Returns
      {"market":  {"granted": ["Chicago", …],       what is written on the record
                   "resolved": {"Chicago": {codes}} what each market actually binds
                   "unresolved": ["15"],            markets that bind NOTHING (grant a no-op)
                   "codes": {…}},                   the market half of the span
       "store":   {"granted": ["Diversey", …], "codes": {…},
                   "unresolved": ["Floating"]},     store values that name no real store
       "codes": {…}}                                the UNION — identical to login_grant_codes()

    WHY THIS EXISTS. Store scope and market scope were fused: one undifferentiated set came out and
    nothing could say which half produced which store. Live consequence — all 13 Luxelink
    `store_manager` logins (a scope-'store' role) also carry `market = Chicago` or `NY`, so each one
    silently spans their whole market. The owner's ruling is that the market IS a grant (it was
    selected, so it is granted) and that the two must be **separately assignable**, so that removing
    one does not disturb the other and an administrator can SEE which one is doing the widening.

    THIS FUNCTION NARROWS NOBODY. `codes` is the same union as before, byte for byte. Deciding that
    a particular manager should no longer hold their market is the owner's call, made in the UI."""
    # Built explicitly, NOT from a shared template: a shallow copy would alias the `granted` /
    # `unresolved` lists between the two kinds and re-weld the very halves this function separates.
    out = {
        GRANT_KIND_MARKET: {"granted": [], "resolved": {}, "unresolved": [], "codes": set()},
        GRANT_KIND_STORE: {"granted": [], "resolved": {}, "unresolved": [], "codes": set()},
        "codes": set(),
    }
    if not app_user:
        return out
    for mkt in _norm(app_user.get("market")).split(","):
        m = _norm(mkt)
        if not m:
            continue
        out[GRANT_KIND_MARKET]["granted"].append(m)
        codes = market_store_codes(client, org_id, m)
        out[GRANT_KIND_MARKET]["resolved"][m] = codes
        if codes:
            out[GRANT_KIND_MARKET]["codes"] |= codes
        else:
            out[GRANT_KIND_MARKET]["unresolved"].append(m)
    # Market-less (orphan) stores — owner "fix by design" (2026-08): a store assigned to NO market in
    # EITHER vocabulary is in no market's keyset, so a market-scoped login never saw it (live: Lefferts
    # in Luxelink + 2 on the cellfonzrus side, all reported missing). By design a market-scoped manager
    # should still see an unassigned store in their own org — an orphan is a data gap, not a deliberate
    # exclusion. Fold the org's orphans into a login that holds AT LEAST ONE market grant; store-only
    # and self logins hold none and are untouched. Same-tenant only (market_index is org-scoped), so
    # this cannot leak across companies. Reversible via MARKET_ORPHAN_STORES_VISIBLE=0.
    if out[GRANT_KIND_MARKET]["granted"] and _orphan_stores_visible():
        orphans = orphan_store_codes(client, org_id)
        out[GRANT_KIND_MARKET]["orphans"] = sorted(orphans)
        out[GRANT_KIND_MARKET]["codes"] |= orphans
    pinned = []
    if app_user.get("store_code"):
        pinned.append(_norm(app_user["store_code"]))
    for sc in (app_user.get("store_codes") or []):
        if _norm(sc) and _norm(sc) not in pinned:
            pinned.append(_norm(sc))
    for p in pinned:
        out[GRANT_KIND_STORE]["granted"].append(p)
        # The RAW value is always kept — this must not narrow a live span even by one row. The
        # RESOLVED code is added alongside it when the value names a real store in a non-canonical
        # spelling, which widens the keyset to that SAME store's other spellings (widen_codes_to_keys
        # is code-anchored, so a raw address matches only itself). Live: 34 grants on 33 of the 98
        # active logins hold an address/synonym rather than the code.
        out[GRANT_KIND_STORE]["codes"].add(p)
        code, status, _detail = resolve_store_grant(client, org_id, p)
        if code:
            out[GRANT_KIND_STORE]["codes"].add(code)
        elif status in (GRANT_UNKNOWN, GRANT_AMBIGUOUS):
            out[GRANT_KIND_STORE]["unresolved"].append(p)
    out["codes"] = {c for c in (out[GRANT_KIND_MARKET]["codes"] | out[GRANT_KIND_STORE]["codes"]) if c}
    return out


def login_grant_codes(client, org_id: str, app_user) -> set:
    """store_codes implied by an app_user's REPORTING grants: their market(s) + pinned store(s).
    Org-tree independent, so a market/store manager scopes correctly before the org units are wired.

    Drop-in replacement for `storeops._login_extra_codes` — same inputs, same output type, same
    comma-splitting of the `market` column — but the market half now resolves through the canonical
    union, and it costs ONE table read total instead of one per market.

    2026-08-08: delegates to `login_grant_breakdown` (the attributed form). The returned SET is the
    same union it always was, PLUS — for a pinned store written in a non-canonical spelling — that
    store's own canonical code. That addition can only ever name the SAME PHYSICAL STORE the grant
    already named (`resolve_store_grant` refuses anything ambiguous), and it is what makes a grant
    of `"4640 Diversey Chicago"` match rows keyed on `Diversey` / `4640-A W Diversey Ave` instead of
    only the one spelling that happened to be typed. It never removes a code."""
    return login_grant_breakdown(client, org_id, app_user)["codes"]


def reporting_span_codes(client, org_id: str, app_user, role_scope: str, org_unit_codes=None,
                         *, self_own_store: bool = False, employee_home_store=None) -> set:
    """The store_codes whose NUMBERS this login may see.

    `role_scope`      — roles.permissions.scope ('all' | 'market' | 'store' | 'self').
    `org_unit_codes`  — codes from the org-unit subtree(s) the caller manages (pass the result of the
                        `org_span_for_manager` RPC; kept as a parameter so this function stays I/O-
                        thin and unit-provable).
    `self_own_store`  — OPT-IN (default False = byte-identical to every previous caller). When True a
                        scope-'self' caller resolves to their OWN store instead of the empty set —
                        owner ruling #7, "they shoudl see their own store". See `self_store_codes`
                        for why this is opt-in per surface and never a global flip.
    `employee_home_store` — the caller's `storeops.employees.home_store`, when the call site already
                        has it; used only for the 'self' resolution.

    Mirrors `storeops.caller_scope`, including the rule that a 'self' rep gets no login-grant
    widening (their market grants are NEVER consulted). 'all' is handled by the CALLER (it means
    UNRESTRICTED / None, not "every code")."""
    span: set = set(org_unit_codes or [])
    if _norm(role_scope).lower() != "self":
        span |= login_grant_codes(client, org_id, app_user)
    elif self_own_store:
        span |= self_store_codes(client, org_id, app_user, employee_home_store=employee_home_store)
    return {c for c in span if c}


# ── SELF scope — "they shoudl see their own store" (owner ruling #7, 2026-08-08) ─────────────────
def self_store_codes(client, org_id: str, app_user, *, employee_home_store=None) -> set:
    """The store(s) a SELF-scoped person actually works at.

    Sources, all of them "where this person is", NONE of them "what area they cover":
      • `app_users.store_code`  — the primary pin,
      • `app_users.store_codes` — the rest of the pins (a floater legitimately covers several; the
        multi-select picker of ruling #5 exists for exactly this),
      • `employees.home_store`  — the roster's answer, so a rep whose login was created without a
        store pin still resolves (live: 8 of the 65 active reps across both tenants).
    Each value goes through `resolve_store_grant`, and BOTH the raw value and the resolved code are
    returned, so a legacy free-text spelling still matches its own rows.

    **MARKET GRANTS ARE NEVER CONSULTED HERE.** 53 of the 65 active reps carry a market on their
    record (a rep at one Chicago store carries `market = Chicago`, which binds 14 stores). Under
    ruling #6 that market is a real grant — but it is a grant for a scope that can USE a market, and
    "their own store" is not it. Reading the market here would turn one ruling into a 14× widening
    of another.

    WHY THIS IS OPT-IN AND NOT A GLOBAL FLIP. The empty 'self' keyset is currently load-bearing:
    ~54 `in_keyset()` call sites share it, and a good number of them are employee-keyed — payroll,
    hours, time-off, other people's commission. Making 'self' resolve globally would hand every rep
    their colleagues' pay, which is precisely what the ruling's guardrail forbids. A surface adopts
    this deliberately, and any surface that mixes store-level rows with per-employee pay must ALSO
    pin the employee dimension with `self_employee_ids()`."""
    codes: set = set()
    if not app_user and not _norm(employee_home_store):
        return codes
    raw = []
    if (app_user or {}).get("store_code"):
        raw.append(_norm(app_user["store_code"]))
    for sc in ((app_user or {}).get("store_codes") or []):
        if _norm(sc):
            raw.append(_norm(sc))
    if _norm(employee_home_store):
        raw.append(_norm(employee_home_store))
    for v in raw:
        codes.add(v)
        code, _status, _detail = resolve_store_grant(client, org_id, v)
        if code:
            codes.add(code)
    return {c for c in codes if c}


def self_scope_keyset(client, org_id: str, app_user, *, employee_home_store=None) -> set:
    """`self_store_codes` widened to matchable keys (codes + every address spelling + synonyms).

    Returns a SET — possibly EMPTY, never None. Empty means "this rep has no resolvable store", and
    it must stay a deny-all: `None` is the unrestricted sentinel and handing it back for a rep with
    a blank store pin would open the whole tenant. (`commcalc._caller_self_keyset` returns
    `(True, None)` in that case today — see the cross-module note in the handoff.)"""
    return widen_codes_to_keys(client, org_id,
                               self_store_codes(client, org_id, app_user,
                                                employee_home_store=employee_home_store))


def self_employee_ids(app_user) -> set:
    """The employee dimension for a SELF-scoped caller: EXACTLY their own employee_id.

    The guard that makes ruling #7 safe. "Sees their own store" means the store's OWN numbers — it
    does not mean the store's people. Any surface that widens a rep to store level and also carries
    a per-employee pay/commission/PII column filters that column with THIS set, so the rep sees
    their own row and nobody else's. Never derived from the keyset: deriving it would return every
    employee at the store, which is the payroll leak this exists to prevent. Empty set = deny-all
    (an unidentifiable caller gets nothing), never None."""
    eid = _norm((app_user or {}).get("employee_id"))
    return {eid} if eid else set()


def employee_home_store(client, org_id: str, employee_id) -> str:
    """`storeops.employees.home_store` for an employee_id, or "" — best-effort, never raises
    (contract §5: a missing table/column degrades, it does not 500 an unrelated page)."""
    eid = _norm(employee_id)
    if not eid:
        return ""
    try:
        rows = (client.schema("storeops").table("employees").select("home_store")
                .eq("org_id", org_id).eq("employee_id", eid).limit(1).execute().data) or []
        return _norm(rows[0].get("home_store")) if rows else ""
    except Exception as e:                                              # pragma: no cover - I/O guard
        print(f"WARN core.scope employee_home_store read failed: {e}")
        return ""


def widen_codes_to_keys(client, org_id: str, codes) -> set:
    """UPPER store_codes + their addresses + their SALES-FILE SYNONYMS, so a row whose store column
    holds ANY of the three forms matches. Same contract as `storeops.scope_keyset`'s widening step,
    but served off the cached index (no extra scan per request).

    THE SYNONYM HOLE (fixed 2026-08-07 — owner-reported, class-wide)
    ────────────────────────────────────────────────────────────────
    ~60 `in_keyset(...)` call sites across commcalc/closing/storeops/hr match a row's store STRING,
    and for sales-derived rows that string is whatever the POS/B2B export wrote — which is NOT
    always the store's canonical address. The house's B2B export writes "3 Palisade Ave Yonkers"
    where storeops/store_mapping/asset all say "3 Palisade Ave" (store_code B-3PL). The org already
    records exactly that fact in `commcalc.store_aliases` (the Store-Matching UI), and every
    ATTRIBUTION path already honours it (`_store_code_resolver`, `daily_sales_actuals`,
    `coa.store_resolver`). Only this SPAN path did not — so a DM whose span contains B-3PL had a
    keyset of {"B-3PL", "3 PALISADE AVE"} and every one of that store's sales rows was silently
    dropped from her report, while a super-admin (keyset None) saw them fine. Symptom: DM "Rana"
    could not see 3 Palisade on the Sales Report under market NYC; "2778 Ephraim Ave" (-> B-1598,
    PA) was loaded with the identical bug for any PA-scoped manager.

    SCOPING NOW FOLLOWS ATTRIBUTION: if the org says string S IS store C, and C is in the span,
    then S's rows are in the span. That is the invariant this restores.

    WHY THIS CANNOT WIDEN TO AN OUT-OF-SPAN STORE
    ─────────────────────────────────────────────
    * A synonym is admitted ONLY when its `store_code` is in `span_codes` — the caller's own code
      set, frozen BEFORE any widening, so a synonym can never be reached transitively through an
      address or through another synonym. No fixpoint, one pass, one hop.
    * `store_aliases` is UNIQUE on (org_id, LOWER(TRIM(alias))): a given synonym maps to at most
      ONE store_code, so admitting it can never simultaneously admit another store's synonym.
    * The read is `.eq("org_id", org_id)` on the middleware-rewritten org, so a synonym from
      another tenant is unreachable by construction.
    * `codes` is empty -> we return immediately, unchanged: this never turns an empty (deny-all)
      keyset into a non-empty one, and it never turns any keyset into None (unrestricted).
    * No aliases (or an unreadable table) -> `alias_keys` is empty -> byte-identical to before.
UPPER store_codes + **every** address spelling recorded for them, so a row whose store column
    holds ANY known form matches. Same contract as `storeops.scope_keyset`'s widening step, but
    served off the cached index (no extra scan per request).

    THE DISCARDED-SPELLING HOLE (fixed 2026-08-07)
    ──────────────────────────────────────────────
    `stores[…]["address"]` keeps only the FIRST non-empty address per code and `storeops.stores` is
    read before `commcalc.store_mapping`, so when the two diverge the store_mapping spelling was
    thrown away before the keyset was ever built. Live Luxelink: **18 of the 20 store_codes present
    in BOTH vocabularies diverge** (code `Armitage` → storeops "4801 Armitage Chicago" vs
    store_mapping "4801 W Armitage Ave"; `Cicero` → "2317 Cicero Cicero" vs "2317 S Cicero Ave STE
    A"; `QV` → "21880 Hempstead Ave" vs "218-80 Hempstead Avenue"). The POS/B2B sales rows carry the
    store_mapping spelling, so a scope-'market' Luxelink manager silently lost them — 680 of the 710
    rows (95.8%) on their live July-2026 Sales Report. Only `Utica` (both spellings identical) was
    unaffected. Super-admins never saw it because `ks is None` short-circuits the filter.

    This is the GENERAL case; `commcalc.store_aliases` (the separate `scope-alias-span` branch) is
    the SPECIAL case where the sales spelling is in NEITHER stores table (house's "3 Palisade Ave
    Yonkers"). Neither branch subsumes the other.

    WHY THIS CANNOT WIDEN TO AN OUT-OF-SPAN STORE
    ─────────────────────────────────────────────
    * An address is admitted ONLY under a `store_code` that is in `span_codes` — the caller's own
      code set, frozen BEFORE any widening — so it is one hop from a code the caller already holds.
      No transitive reach: an address never becomes a lookup key for another address.
    * `addr_keys` is built ONLY from rows that carry a non-empty `store_code`, and the address is
      filed under THAT row's own code. A spelling can therefore never migrate to a different store.
      (Two stores that genuinely share an address string both get it — that is the source data
      asserting they are the same address, and it is already true of `by_market[…]["keys"]`.)
    * Both source reads are `.eq("org_id", org_id)` on the middleware-rewritten org, so a spelling
      from another tenant is unreachable by construction.
    * `codes` empty → returns immediately, unchanged: a deny-all keyset never becomes non-empty, and
      the result is never `None` (`ks is None` alone still means unrestricted, so super-admin /
      scope-'all' / rbac-off never execute this at all).
    * Single-vocabulary tenant, or two vocabularies that AGREE → `addr_keys[code]` is exactly the
      one address the old code already added → byte-identical keyset.
    * The original `stores` loop below is left EXACTLY as it was, so the result is a provable
      SUPERSET of today's — this can only reveal rows that were wrongly hidden, never hide one."""
    keys = {_up(c) for c in (codes or []) if _norm(c)}
    if not keys:
        return keys
    span_codes = frozenset(keys)     # FROZEN pre-widening: address hops are anchored on CODES only
    idx = market_index(client, org_id)
    for s in (idx.get("stores") or []):
        sc = _up(s.get("store_code"))
        if sc and sc in keys:
            ad = _up(s.get("address"))
            if ad:
                keys.add(ad)
    for code, addrs in (idx.get("addr_keys") or {}).items():
        if code in span_codes:
            keys |= addrs
    for code, aliases in (idx.get("alias_keys") or {}).items():
        if code in span_codes:
            keys |= aliases
    return keys


def in_keyset(keyset, *vals) -> bool:
    """True when unrestricted (keyset None) or any of vals matches an allowed store key.
    Byte-identical to `storeops.in_keyset` — re-exported here so a module can depend on core alone."""
    if keyset is None:
        return True
    return any(_up(v) in keyset for v in vals)


# ── WHERE WAS THIS PERSON? — the one EVIDENCE registry (owner directive 2026-10-05) ──────────────
#
# THE INSTANCE. *"the store pin is not desired, the employee shoudl have teh visibility in the store
# they have been schduled and actually worked and only their numbers, the concept of home store does
# not apply for vistibility into the performance of the store"*
#
# THE CLASS. "Which store is this person at?" was answered from DECLARED SETUP — `app_users.store_code`,
# `app_users.store_codes`, `employees.home_store`. A pin is what somebody typed on a form once; it is
# not a record of where the person was, and it drifts the moment anybody moves. Measured 2026-10-05
# across both live tenants: the 71 logins whose role declares `people_visibility = 'self'` carry 84
# pinned stores between them and were actually scheduled or clocked in at 354 — 64 of them have
# evidence at a store no pin names, and 7 are pinned to a store they have never once worked.
#
# So a reporting span is resolved from EVIDENCE, and the evidence is of exactly two kinds: the roster
# said be there (a shift), or the clock says they were there (a punch).
#
# ONE FACT, ONE HOME. Two questions read those same two tables from opposite ends:
#   "which PEOPLE were at these stores?"  -> reporting_employee_ids  (store keyset -> employee_ids)
#   "which STORES was this person at?"    -> worked_store_codes      (employee_id  -> store codes)
# Before this directive only the first existed, and it carried the table/column/soft-delete knowledge
# inline. Both now dereference ONE registry, so a third kind of evidence — or a column rename, or a
# second soft-delete flag — lands in both or in neither. A private copy of this tuple in either
# function is the divergence the house rules forbid, and the lock harness fails the build on one.
WORKED_AT_SOURCES = (
    # table,     store column,  date column,   rows to keep
    ("shifts",  "store_code",  "shift_date",  {"is_deleted": False}),  # the roster said be there
    ("timelog", "store_code",  "work_date",   {}),                     # the clock says they were
)


def _worked_at_query(client, org_id: str, table: str, store_col: str, date_col: str,
                     keep: dict, *, since=None, until=None):
    """The ONE way either direction reads an evidence table: same columns, same soft-delete filter,
    same date window. `since`/`until` bound the scan — unbounded, this is a full-history read."""
    q = (client.schema("storeops").table(table)
         .select(f"employee_id,{store_col},{date_col}").eq("org_id", org_id))
    for col, val in (keep or {}).items():
        q = q.eq(col, val)
    if since:
        q = q.gte(date_col, since)
    if until:
        q = q.lte(date_col, until)
    return q


def worked_store_codes(client, org_id: str, employee_id, *, since=None, until=None) -> set:
    """The store(s) this person was SCHEDULED at or ACTUALLY WORKED at — the evidence answer to
    "which stores may they see", replacing the pin answer `self_store_codes` gave.

    Returns a SET, possibly EMPTY, **never None**: empty means "no evidence this person was anywhere",
    and it must stay a deny-all, because `None` is the unrestricted sentinel everywhere in this module
    and handing it back for a rep with no shifts would open the whole tenant. Live, 7 of the 71
    self-visibility logins have neither a shift nor a punch anywhere; they see nothing on a
    store-keyed report, and that is reported as a setup gap rather than papered over with a grant.

    Both the raw stored value and its resolved canonical code are returned, so a legacy free-text
    spelling ('Nostrand') still matches its own rows alongside the code it resolves to.

    Best-effort per source: a missing table or column degrades that half to empty, never a 500."""
    eid = _norm(employee_id)
    if not eid:
        return set()
    raw: set = set()
    for table, store_col, date_col, keep in WORKED_AT_SOURCES:
        try:
            q = _worked_at_query(client, org_id, table, store_col, date_col, keep,
                                 since=since, until=until)
            for r in (q.eq("employee_id", eid).limit(50000).execute().data or []):
                if _norm(r.get(store_col)):
                    raw.add(_norm(r[store_col]))
        except Exception as e:                                      # pragma: no cover - I/O guard
            print(f"WARN core.scope worked_store_codes {table} read failed: {e}")
    codes: set = set()
    for v in raw:
        codes.add(v)
        code, _status, _detail = resolve_store_grant(client, org_id, v)
        if code:
            codes.add(code)
    return {c for c in codes if c}


def reporting_employee_ids(client, org_id: str, keyset, *, since=None, until=None) -> set:
    """employee_ids visible inside a REPORTING keyset — by HOME STORE **union WHERE THEY ACTUALLY
    WORKED** (a shift or a time-log at a store inside the span).

    `keyset` None ⇒ returns None (unrestricted).

    WHY the union: resolving by home_store alone hides a borrowed rep from the manager of the store
    they actually covered. "Employees move around" was cited by the owner as the reason they had to
    grant a DM every store; a home-store-only rule makes the narrow grant unusable and pushes the
    operator straight back to over-granting. The worked-at half is bounded by the caller's date
    window so this never turns into a full-history scan.

    Each source is best-effort: a missing table/column degrades that half to empty, never a 500."""
    if keyset is None:
        return None
    ids: set = set()
    try:
        for e in (client.schema("storeops").table("employees")
                  .select("employee_id,home_store").eq("org_id", org_id)
                  .limit(20000).execute().data) or []:
            if e.get("employee_id") and in_keyset(keyset, e.get("home_store")):
                ids.add(str(e["employee_id"]))
    except Exception as e:                                          # pragma: no cover - I/O guard
        print(f"WARN core.scope reporting_employee_ids employees read failed: {e}")
    # The worked-at half DEREFERENCES the evidence registry — it does not carry its own copy of
    # which tables, which columns or which soft-delete flag record a person being somewhere. The
    # other direction (`worked_store_codes`) reads the same registry, so neither can drift.
    for table, store_col, date_col, keep in WORKED_AT_SOURCES:
        try:
            q = _worked_at_query(client, org_id, table, store_col, date_col, keep,
                                 since=since, until=until)
            for r in (q.limit(50000).execute().data or []):
                if r.get("employee_id") and in_keyset(keyset, r.get(store_col)):
                    ids.add(str(r["employee_id"]))
        except Exception as e:                                      # pragma: no cover - I/O guard
            print(f"WARN core.scope reporting_employee_ids {table} read failed: {e}")
    return ids


# ── PEOPLE VISIBILITY — "whose PERSON-KEYED ROWS may this login READ?" (owner 2026-10-05) ────────
#
# THE INSTANCE. *"currently employees can see the schdule of the whoel company, i saw when i used
# rana to clok in as him, it should only show the reps wown schdule and the managers his own schdule
# and if any employee works under him"*
#
# THE CLASS. Every schedule read in this platform answered "which STORES may I see" and NEVER "which
# PEOPLE may I see". `storeops.router.scope_keyset` is a store keyset, and `scope_emp_ids` only
# re-expresses that same store keyset in employee_ids — so a login that resolves a store resolves
# EVERY person who worked at it. Two independent widenings then made that the whole company:
#   1. The house `sales_rep` role carries `scope = 'store'`, not `'self'` — so a rep was never
#      self-narrowed at all; and
#   2. `caller_scope` unions MARKET grants into a scope-'store' span, and 28 of 37 house rep logins
#      carry a market (5 of them carry THREE: "NYC, NJ, LI" — which is the entire company).
# `self_store_codes` already refuses to read market grants for exactly this reason, and
# `roster_keyset` already applies that refusal to the NAME PICKER. The schedule READ never got it.
#
# This is therefore Q3 of the same split this module opened with, and it lives here beside Q1/Q2
# rather than as a fourth private copy of "how wide is this person":
#   Q1 REPORTING   "whose STORES' numbers may I see?"    -> reporting_span_codes / scope_keyset
#   Q2 ROSTER      "whom may I PUT on a shift?"          -> roster_reach / roster_keyset  (WIDE)
#   Q3 PEOPLE      "whose PERSON-KEYED rows may I READ?" -> people_visibility / visible_people_keyset
#
# Q3 GOVERNS EVERY ROW THAT NAMES A PERSON, not only shifts: the schedule and its recurring
# templates, time off, shift swaps, the punch list, and the per-rep rows of a report (flags; the
# commission / coaching surfaces already asked this question through `payout_audience` and now read
# this declaration instead of `scope == 'self'` alone). ONE declaration, every person-keyed surface
# — the owner extended the ask to the sales report and flags within the hour of filing the schedule
# one, which is why this is not called `schedule_visibility`.
# Q2 and Q3 point OPPOSITE ways on purpose: a store manager must be able to pick a borrowed rep they
# cannot otherwise see, and a rep must be able to see their own shifts without seeing the register
# they are picked from. One set can never answer both.
#
# DECLARED, NOT INFERRED (RULE TWO). `roles.permissions.people_visibility` ∈ {'self','span','all'}.
# `scope` alone cannot answer this: in the house org `sales_rep` AND `store_manager` are BOTH
# `scope = 'store'`, so the schema genuinely cannot tell a rep from their manager. The derivation
# below is only the fallback for a role that has not declared itself, and it FAILS NARROW for the one
# scope that is ambiguous — matching `storeops._rbac_scope_failclosed`, whose unresolved-role default
# is likewise 'self'. Migration 1058 declares all live roles explicitly so nothing rides the default.
PEOPLE_SELF = "self"      # own shifts only
PEOPLE_SPAN = "span"      # own shifts + everyone who works under this login
PEOPLE_ALL = "all"        # the whole tenant's schedule
PEOPLE_VISIBILITIES = (PEOPLE_SELF, PEOPLE_SPAN, PEOPLE_ALL)


def people_visibility(role_perms) -> str:
    """Which of the three schedule visibilities a role gets. Pure; never raises.

    An explicit `people_visibility` always wins. With none declared, derive from `scope`:

        'all' / 'company'          -> PEOPLE_ALL   an admin/executive sees the whole schedule
        'market' / 'region(al)'    -> PEOPLE_SPAN  a DM sees their market's people
        'store' / 'self' / unknown -> PEOPLE_SELF  fail NARROW: the ambiguous case is a rep

    A store manager therefore needs the declaration (migration 1058 carries it). That asymmetry is
    deliberate: being shown too little of a schedule is a support ticket, being shown everybody's is
    the defect this exists to close."""
    try:
        perms = role_perms if isinstance(role_perms, dict) else {}
        v = str(perms.get("people_visibility") or "").strip().lower()
        if v in PEOPLE_VISIBILITIES:
            return v
        scope = str(perms.get("scope") or "").strip().lower()
    except Exception:                                               # pragma: no cover - purity guard
        return PEOPLE_SELF
    if scope in ("all", "company"):
        return PEOPLE_ALL
    if scope in ("market", "region", "regional"):
        return PEOPLE_SPAN
    return PEOPLE_SELF


def visible_people_keyset(client, org_id: str, *, role_perms, app_user, employee_home_store=None,
                           org_unit_codes=None, since=None, until=None):
    """-> (employee_ids, why). `employee_ids is None` means UNRESTRICTED (the whole tenant).

    NEVER DEGRADES TO UNRESTRICTED. The opposite of `roster_keyset`: an unresolvable span here means
    the caller sees THEMSELVES, because the cost of guessing wide is a rep reading the company's
    schedule (and, through `/timeclock/list`, its attendance). The empty set is a real answer too —
    a login with no employee_id on it is nobody and is shown nothing.

    'WORKS UNDER ME' RESOLVES FROM STORE ASSIGNMENT, NOT THE ORG TREE. `reporting_employee_ids` reads
    `employees.home_store` UNION "actually worked a shift/punch there", bounded by the caller's own
    date window. The org tree is unioned in where it exists but cannot be the primary source: it
    resolves a manager for only 6 of 29 house stores and 0 of 20 Luxelink stores (measured
    2026-10-04), so a tree-first rule would show most managers nobody at all.

    MARKET GRANTS BIND ONLY FOR A SCOPE THAT CAN USE A MARKET — the same line `self_store_codes` and
    `roster_keyset` already draw. A DM (`scope = 'market'`) gets their market; a store-scoped manager
    gets their own store(s) plus any org unit they actually manage, and their market pin is ignored.

    `employee_home_store` IS ACCEPTED AND DELIBERATELY NOT READ (owner 2026-10-05: *"the concept of
    home store does not apply for vistibility into the performance of the store"*). It stays in the
    signature because ~a dozen call sites pass it and silently dropping the keyword would be a
    TypeError at request time; the store dimension now comes from `visible_store_codes`, which reads
    evidence. Do not re-wire it: the lock harness fails the build if this function reads it again.
    """
    vis = people_visibility(role_perms)
    me = self_employee_ids(app_user)
    if vis == PEOPLE_ALL:
        return None, "role people_visibility 'all' — the whole tenant's schedule"
    if vis == PEOPLE_SELF:
        return set(me), ("own shifts only" if me else
                         "own shifts only — and this login carries NO employee_id, so nothing "
                         "resolves: link it to an employee record")
    # The SPAN tier's store dimension is NOT re-derived here — it dereferences `visible_store_codes`,
    # the one home for "whose stores reach this login" (owner 2026-10-05). Before that it carried its
    # own `self_store_codes` call, which is exactly the second copy that drifts: when the span was
    # re-based on evidence, a private copy here would have left a manager's PEOPLE list on the pins
    # while their REPORT moved to worked-at, and the two answers would disagree about the same person.
    codes, why = visible_store_codes(client, org_id, role_perms=role_perms, app_user=app_user,
                                     org_unit_codes=org_unit_codes, since=since, until=until)
    if codes is None:                                               # pragma: no cover - ALL returns above
        return None, why
    if not codes:
        return set(me), ("NO RESOLVABLE STORE for this login — showing own shifts only; pin this "
                         "person's store on their login or their employee record")
    ids = reporting_employee_ids(client, org_id,
                                 widen_codes_to_keys(client, org_id, codes),
                                 since=since, until=until) or set()
    return {str(i) for i in ids} | set(me), why


# ── Q1, RE-BASED ON EVIDENCE — "whose STORES' numbers may this login see?" (owner 2026-10-05) ────
#
# THE INSTANCE. *"the store pin is not desired, the employee shoudl have teh visibility in the store
# they have been schduled and actually worked and only their numbers, the concept of home store does
# not apply for vistibility into the performance of the store"*
#
# THE CLASS, stated so nobody re-derives it. A pin (`app_users.store_code` / `store_codes`) and a
# roster field (`employees.home_store`) are SETUP: what somebody typed on a form, once. They were
# being used as the answer to a question about the present — where is this person, therefore whose
# numbers are theirs to read. The two drift the moment anybody is moved, and measured live they have:
# 64 of 71 self-visibility logins have evidence at a store no pin names, and 7 are pinned to a store
# they have never worked. So the span is resolved from EVIDENCE (`worked_store_codes`), and the pin
# survives only where it means something other than "where this person is".
#
# TWO DIMENSIONS, ONE DECLARATION. The same `people_visibility` fact now answers both halves, which
# is the only reason the second half of the owner's sentence ("and only their numbers") lands:
#   visible_store_codes   -> WHICH STORES' rows reach me at all        (this function)
#   visible_people_keyset -> WHOSE rows among them are mine to read    (above)
# An individual contributor gets a WIDER store list under this ruling than under the pins — live, 84
# pinned stores become 354 worked, because reps are moved around constantly. That is only safe
# because the person filter runs on the same declaration: they see more stores and, at every one of
# them, only their own numbers. Shipping either half alone is a regression, and the lock harness
# fails the build if a store-keyed per-rep report takes one without the other.
#
# WHY A MANAGER KEEPS THEIR PIN. For a people_visibility-'span' role the pin is not "where this
# person is", it is "the store this person RUNS" — a different fact, and the only record of it when
# the org tree is unwired (it resolves a manager for 6 of 29 house stores and 0 of 20 Luxelink).
# Measured 2026-10-05: 4 of the 17 span-tier logins (two store managers, two DMs) have never once
# been scheduled at a store they manage, so evidence alone would take the store they run away from
# them. They get assigned-or-worked; an individual contributor gets worked, full stop. That split is
# keyed off the DECLARED tier, never off a role name — RULE TWO.
def visible_store_codes(client, org_id: str, *, role_perms, app_user, org_unit_codes=None,
                        employee_id=None, since=None, until=None):
    """(codes, why) — the store_codes whose rows may reach this login at all.

    `None` codes means UNRESTRICTED (the 'all' tier). Otherwise a SET, possibly EMPTY, and empty is a
    deny-all: a login with no evidence and no grant sees no store's rows rather than every store's.

    `since`/`until` bound the evidence scan to the window being reported, so "which stores can I see
    for September" is "where I was in September" — and so this never becomes a full-history read.

    Never raises: every source degrades to empty rather than to unrestricted."""
    vis = people_visibility(role_perms)
    if vis == PEOPLE_ALL:
        return None, "role people_visibility 'all' — every store"
    eid = _norm(employee_id) or _norm((app_user or {}).get("employee_id"))
    worked = worked_store_codes(client, org_id, eid, since=since, until=until)
    if vis == PEOPLE_SELF:
        # EVIDENCE ONLY. No pin, no home_store, no market — the owner's directive in one line.
        codes = {c for c in worked if c}
        if codes:
            return codes, "the store(s) this person was scheduled at or clocked in at"
        return set(), ("NO shift and NO punch anywhere for this login, so no store's rows resolve — "
                       "schedule them, or link the login to the right employee record")
    try:
        scope = str((role_perms or {}).get("scope") or "").strip().lower()
    except Exception:                                               # pragma: no cover - purity guard
        scope = ""
    if scope in ("market", "region", "regional"):
        granted = login_grant_codes(client, org_id, app_user)
        why = "the market(s) / org-unit(s) this login manages, plus anywhere they worked"
    else:
        # A market pin still never widens a store-scoped role (owner 2026-10-05, the earlier half of
        # this ruling): `self_store_codes` is read for the PINS only, with `employee_home_store=None`
        # so the roster field cannot grant a store to a login that resolves none.
        granted = self_store_codes(client, org_id, app_user, employee_home_store=None)
        why = ("the store(s) this login is assigned to or worked at, plus any org unit they manage — "
               "a market pin is NOT read for a store-scoped role")
    codes = {c for c in (set(org_unit_codes or []) | granted | worked) if c}
    if not codes:
        return set(), ("NO resolvable store for this login — assign their store on the login or "
                       "schedule them somewhere")
    return codes, why
