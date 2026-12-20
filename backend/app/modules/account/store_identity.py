"""THE one home for "which store is this string?" — PURE, DB-free.

THE CLASS (owner directive 2026-10-09, verbatim: *"chase trhew street number matching"*).
**A leading address token is not a store identity.** Every money source spells a store in its own
hand — the carrier's payment detail writes `116-36 Springfield Blvd Cambria Heights, NY 11411`, the
roster writes `11636 Springfield Blvd`, the POS writes `2778 Ephraim Ave`, the relocation lives on
in an alias — and for years each report compared the FIRST SPACE-SEPARATED TOKEN of those strings.
That token is not an identity: it drops money whose token no store row happens to lead with
(measured live, house org, Jul–Oct 2026: `116-36` every month, `2778` once the POS feed stopped
spelling it that way), it cannot tell `116-36` from `11636`, and when two store rows share a token
it picks the last one the loop happened to see — which is how a store's residual went to the row
with no Salesforce door on it.

So identity is resolved ONCE, here, against the spellings the org has actually DECLARED (its
`store_mapping` addresses, its `store_aliases`, its store codes), and a string nothing can place
resolves to itself rather than to a guess. `account.coa.store_resolver` is the I/O wrapper that
reads those two tables and returns `build_store_resolver`'s function; every caller takes the
callable and never re-derives the chain. No carrier, tenant, store or product name appears in this
file (RULE TWO) — every spelling it matches comes from the org's own config rows.

Enforced by `backend/harness_store_identity_lock.py`: a caller that stops dereferencing this home,
or a second leading-token join appearing anywhere in the backend, FAILS THE BUILD.
"""

#: "IS THIS STILL ACTIVE" HAS ONE HOME (§CORE-45) and this module READS it rather than carrying its
#: own `is_active is False` test — a second copy of that predicate is how the two halves of the same
#: question disagreed before. NULL means ACTIVE and the string `'false'` is not active; both traps
#: are stated once, there.
from app.modules.core import roster_visibility as _rv

__all__ = [
    "fold_accents", "squash_key", "lead_num_key", "code_key", "build_code_index",
    "CodeAddressMap", "build_store_resolver", "store_key",
    "store_identity_index", "ambiguous_identities",
    "shared_identity_pairs", "may_be_one_store",
    "STREET_TYPES", "street_key", "split_identities",
]


def _norm(v):
    return (str(v or "").strip()) or None


def fold_accents(v):
    """THE ONE accent fold. `'Martínez' -> 'Martinez'`, `'café' -> 'cafe'`, ASCII unchanged.

    WHY IT IS ITS OWN FUNCTION (measured defect 2026-10-10). Every identity fold in this codebase —
    this module's `squash_key`, `core.scope._squash`, `coa._squash_key`, `balance_sheet._squash`,
    `store_identity_audit._squash` — is spelled `"".join(ch for ch in s.upper() if ch.isalnum())`,
    and **`str.isalnum()` is TRUE for `'í'`**. So an accented spelling survives every one of those
    folds and compares unequal to its own unaccented twin: the B2B clock report spells a live
    employee `Martínez, LESLIEE` where the roster has `Leslie Martinez`, and the row matched nothing
    at all. It is exactly the class of the `b-1115` phantom store that case drift produced — a fold
    that does not fold.

    FIXED HERE, FOR EVERY CALLER, not at the one call site that surfaced it: the five folds above
    dereference this function, so an accented spelling can never again be a different identity from
    the same word typed plainly. ASCII input is byte-identical, so no existing match changes — the
    fold only ever gains matches it should always have had.

    NFKD decomposes a precomposed letter into base + combining mark; the marks (Unicode category
    `Mn`) are then dropped. Anything NFKD cannot decompose is left alone rather than guessed at.
    """
    import unicodedata
    return "".join(ch for ch in unicodedata.normalize("NFKD", str(v or ""))
                   if not unicodedata.combining(ch))


def squash_key(v):
    """UPPER alphanumeric-only spelling key — `'4640-A W Diversey Ave' == '4640a  w diversey ave'`,
    and `'Martínez' == 'Martinez'` (see `fold_accents`).
    The same folding idea as `core.scope._squash` and `coa._squash_key`, which dereference the same
    accent fold."""
    return "".join(ch for ch in fold_accents(v).upper() if ch.isalnum())


def lead_num_key(v):
    """The leading street number, digits only, so `'116-36 Springfield Blvd'` and
    `'11636 Springfield Blvd'` share a key. None when the lead token is not numeric (a store CODE
    like `'B-1800'`, or a name) — those only ever match exactly, never by number.

    This is NOT an identity. It is the LAST and weakest step of the chain below, it fires only when
    exactly one declared spelling claims the number, and it exists only because carriers print a
    street number the roster spells differently."""
    s = str(v or "").strip()
    tok = s.split(" ")[0] if s else ""
    if not tok or not tok[:1].isdigit():
        return None
    return "".join(ch for ch in tok if ch.isdigit()) or None


def code_key(v):
    """THE ONE fold for a DECLARED STORE CODE: whitespace collapsed, accents folded, upper-cased.

    WHY IT IS ITS OWN FUNCTION (measured defect 2026-11-11, owner report *"Luxelink is not pulling
    the employee salaries in for all stores for the p&l for the month of October"*). Eighteen of
    LuxeLink's October shift rows carry their store code in CAPITALS — `GRAND`, `DIVERSEY`,
    `CICERO`, `LAWRENCE` — where `store_mapping` declares `Grand`, `Diversey`, `Cicero`,
    `lawrence`. `build_store_resolver` below has always folded a code (`code.upper()`) and so
    matched them; the CODE→ADDRESS MAP that the P&L's wage path was handed had its own copy of the
    question, keyed on the code exactly as typed, and matched none of them. The statement therefore
    decided payroll AUTHORITY in one key space and BOOKED money in another, and the whole October
    salary line was the $1,928.85 that fell through the gap onto four stores that exist nowhere.

    So the fold is named, once, and both the resolver and the map dereference it — a capital letter
    cannot make two key spaces again. It is a property of the ORG'S OWN declared rows and holds no
    tenant, carrier, store or product word (RULE TWO), which is why it is house-wide rather than
    per-org vocabulary.

    `None` for a blank input — never an empty key, which would make every unlabelled row one store.
    """
    s = " ".join(fold_accents(str(v or "")).split())
    return s.upper() or None


class CodeAddressMap(dict):
    """THE code→address map: a `dict` whose `get` / `in` / `[]` fold the key through `code_key`.

    A DICT SUBCLASS DELIBERATELY, and this is the whole reason the fix is one edit rather than
    twelve. The map is passed by value into `coa.wages_by_store`, `labour_coverage`,
    `overhead_allocation` and read in `coa.build_inputs` as `code2addr.get(code, code)` at many
    sites. Returning a mapping that answers the folded question means EVERY one of those callers
    gains the fix without an edit of its own — and a caller added tomorrow cannot reintroduce the
    defect by writing the same innocent `.get`. The keys remain the org's OWN stored spellings, so
    `.keys()` / `.items()` / `.values()` / iteration / `len` are unchanged for a reader that prints
    a code or lists the org's stores (`royalty_router`).

    AMBIGUITY RESOLVES TO NOTHING, never to a winner — the same rule the resolver's squash and
    street-number steps already apply. Two declared codes folding to one key with DIFFERENT
    addresses are not a merge the platform may make on a capital letter; each still resolves under
    its own exact spelling, and the fold answers neither.
    """

    def __init__(self, pairs=()):
        super().__init__(pairs)
        folded = {}
        for code, addr in self.items():
            k = code_key(code)
            if k and addr:
                folded.setdefault(k, set()).add(addr)
        #: folded code -> address, only where exactly one declared address claims the fold
        self._folded = {k: next(iter(v)) for k, v in folded.items() if len(v) == 1}

    def get(self, code, default=None):
        if dict.__contains__(self, code):
            return dict.__getitem__(self, code)
        k = code_key(code)
        return self._folded.get(k, default) if k else default

    def __contains__(self, code):
        if dict.__contains__(self, code):
            return True
        k = code_key(code)
        return bool(k) and k in self._folded

    def __getitem__(self, code):
        if dict.__contains__(self, code):
            return dict.__getitem__(self, code)
        k = code_key(code)
        if k and k in self._folded:
            return self._folded[k]
        raise KeyError(code)


def build_code_index(mapping_rows):
    """PURE: `store_mapping` rows → the `CodeAddressMap` for "which store is this CODE?".

    THE one home for that map. A row with no code or no address contributes nothing; the first
    stored spelling of a repeated code wins, exactly as the dict comprehension it replaces did.
    """
    out = CodeAddressMap()
    for r in (mapping_rows or []):
        c, a = _norm((r or {}).get("store_code")), _norm((r or {}).get("store_address"))
        if c and a and c not in dict.keys(out):
            dict.__setitem__(out, c, a)
    return CodeAddressMap(dict(out))


def build_store_resolver(mapping_rows, alias_rows=None):
    """PURE twin of `coa.store_resolver`: (store_mapping rows, store_aliases rows) -> resolve(raw).

    `resolve(raw)` returns the org's CANONICAL store address — the `store_mapping.store_address`
    spelling — for any string a feed carries, or the cleaned raw string when nothing can place it
    (never None for a non-empty input, never a guess). The chain, strongest first:

      1. exact `store_mapping.store_address` (case-insensitive)
      2. exact `store_aliases.alias` (case-insensitive)             — what the Store-Matching screen writes
      3. the raw string IS a `store_mapping.store_code`
      4. SQUASHED address spelling (case / punctuation / spacing)   [added 2026-10-09]
      5. SQUASHED alias spelling                                    [added 2026-10-09]
      6. UNAMBIGUOUS leading street number of a declared ADDRESS
      7. UNAMBIGUOUS leading street number of a declared ALIAS      [added 2026-10-09]
      8. nothing → the cleaned raw string

    Steps 4–7 fire ONLY when a single canonical address claims the key; two different stores
    claiming one key resolves to NOTHING rather than to an arbitrary winner (street numbers are not
    unique — `'3 Palisade Ave'` and a hypothetical `'3 Broadway'` both lead with `3`). Steps 1–3 and
    6 are the historical chain and are byte-identical. Steps 4, 5 and 7 are strictly ADDITIVE: they
    can only fire where the chain previously fell through to the raw string, because every earlier
    step still wins — 4/5 are a tighter match than 6/7, and 6 keeps precedence over 7.

    A code-keyed step never merges two stores: it lands on an address `store_mapping` already holds,
    so this can only collapse SPELLINGS of a known store, never invent a merge."""
    addr_by_addr = {}
    num_addrs, squash_addrs = {}, {}
    # THE CODE STEP, DEREFERENCED (2026-11-11). This was a local `addr_by_code[code.upper()] = addr`
    # — a SECOND copy of `build_code_index`'s question, and a last-wins one, so a folded collision
    # silently picked whichever row the loop saw last. It now reads the one home's own index, which
    # refuses an ambiguous fold instead of choosing. Every code that resolved before resolves to the
    # same address; the only behaviour that changes is a collision between two DIFFERENT addresses,
    # which now resolves to nothing under the fold (each still resolves under its exact spelling).
    addr_by_code = build_code_index(mapping_rows)
    for r in (mapping_rows or []):
        addr = _norm((r or {}).get("store_address"))
        code = _norm((r or {}).get("store_code"))
        if addr:
            addr_by_addr[addr.lower()] = addr
            nk = lead_num_key(addr)
            if nk:
                num_addrs.setdefault(nk, set()).add(addr)
            sk = squash_key(addr)
            if sk:
                squash_addrs.setdefault(sk, set()).add(addr)

    alias_addr, alias_nums, alias_squash = {}, {}, {}
    for r in (alias_rows or []):
        al, code = _norm((r or {}).get("alias")), _norm((r or {}).get("store_code"))
        if not (al and code):
            continue
        target = addr_by_code.get(code)        # folded by the one home (code_key)
        if not target:
            continue                      # an alias for a code with no address resolves nothing
        alias_addr[al.lower()] = target
        nk = lead_num_key(al)
        if nk:
            alias_nums.setdefault(nk, set()).add(target)
        sk = squash_key(al)
        if sk:
            alias_squash.setdefault(sk, set()).add(target)

    def _unambiguous(d):
        return {k: next(iter(v)) for k, v in d.items() if len(v) == 1}

    addr_by_num = _unambiguous(num_addrs)
    addr_by_squash = _unambiguous(squash_addrs)
    alias_by_num = _unambiguous(alias_nums)
    alias_by_squash = _unambiguous(alias_squash)

    def resolve(raw):
        s = _norm(raw)
        if not s:
            return None
        low = s.lower()
        if low in addr_by_addr:
            return addr_by_addr[low]
        if low in alias_addr:
            return alias_addr[low]
        if s in addr_by_code:
            return addr_by_code[s]             # the one home's fold: case / accents / spacing
        sk = squash_key(s)
        if sk and sk in addr_by_squash:
            return addr_by_squash[sk]
        if sk and sk in alias_by_squash:
            return alias_by_squash[sk]
        nk = lead_num_key(s)
        if nk and nk in addr_by_num:
            return addr_by_num[nk]
        if nk and nk in alias_by_num:
            return alias_by_num[nk]
        return s

    return resolve


def store_key(resolve, raw) -> str:
    """THE key a row is grouped and joined on: the canonical store spelling, never the raw string
    and never a token of it. `resolve` is the callable `build_store_resolver` / `coa.store_resolver`
    returns, handed in because this module does no I/O.

    `resolve` None, or a string the resolver cannot place, falls back to the stripped raw value — so
    an unknown store still groups with itself and never with another, and the money stays visible on
    a row of its own instead of being dropped."""
    raw_s = str(raw or "").strip()
    if not raw_s:
        return ""
    if resolve is None:
        return raw_s
    try:
        return str(resolve(raw_s) or raw_s).strip() or raw_s
    except Exception:
        return raw_s


def pick_keys(resolve, picks) -> list:
    """THE canonical keys a READER'S STORE PICKS name — the other half of `store_key`, and the one
    home for "does this pick select this row".

    A report's rows are keyed on canonical store identity (`store_key`); a picker offers whichever
    spelling the ROSTER holds, and a reader may also paste a carrier code. Comparing the two
    letter-for-letter answers NOTHING on a report whose feed spells the store its own way, and an
    empty report under a store's own name reads as "this store earned nothing" — the §CORE-87 class,
    in the server half where a browser-side fold cannot reach it.

    Resolving each pick through the SAME resolver that keyed the rows puts both sides in one key
    space, so a pick in any declared spelling selects. A pick the resolver cannot place keeps its own
    text (that is `store_key`'s own posture): nothing a report can show becomes unselectable, and a
    pick that binds no identity narrows to nothing rather than widening to the company — the caller
    reports that, it is not papered over here.

    PURE: order-preserving, deduped, blanks dropped. `resolve` None = the picks themselves."""
    out = []
    for p in picks or []:
        k = store_key(resolve, p)
        if k and k not in out:
            out.append(k)
    return out


def picks_bound(resolve, picks, index=None, codes=None) -> dict:
    """PURE: which of `picks` bound a store this org can name, and which bound NOTHING.

    `index` is a `store_identity_index` (canonical address -> identity); `codes` the store CODES it
    offers. A pick that binds neither is REPORTED (`unbound`), because "nothing declared means
    nothing identified and the surface says so" — a store filter that silently selects no rows is
    indistinguishable from a store that earned nothing."""
    keys = pick_keys(resolve, picks)
    known = set(index or ())
    known_codes = {str(c or "").strip() for c in (codes or ()) if str(c or "").strip()}
    bound = [k for k in keys if k in known or k in known_codes]
    return {"keys": keys, "bound": bound,
            "unbound": [k for k in keys if k not in known and k not in known_codes]}


def parse_picks(resolve, raw, index=None, codes=None) -> dict:
    """PURE: a store-filter parameter -> the canonical keys it names, with the evidence.

    WHY A PARSE RULE IS NEEDED AT ALL. The wire format for a multi-store pick is a COMMA-SEPARATED
    list, and a postal address contains commas: the live house roster spells one store
    "1 S 60th St, Philadelphia, PA 19139" — the ONLY spelling its picker offers — and splitting that
    on commas yields three fragments, none of which is a store. A report that answered anything at
    all for such a pick answered by accident, on whichever fragment happened to resolve.

    THE RULE: BOTH readings are taken and the one that identifies MORE of this org's OWN stores
    wins; the whole value wins a tie. Deterministic, and it cannot widen a selection — neither
    reading can yield anything but stores this org has declared, so the winner is only ever the
    reading that names more of them.

    WHY "whichever binds the most" AND NOT "the whole value first" (measured 2026-12-20, found by
    the carrier-vs-pay endpoint test, §COMMCALC-138b). The first rule here was *whole value first,
    list only when the whole value binds nothing*, on the reasoning that the list reading can never
    then WIDEN a selection. True — and it can NARROW one. A resolver places a string by its leading
    street number among other things, so the two-store pick "1 S 60th street,103 Fulton Ave" bound
    as ONE store (the 60th St row, on the leading "1") and the second store was dropped in silence,
    on every caller of this home: a reader who ticked two stores was shown one store's money under
    both their names. The list reading identifies two stores there and therefore wins, while the
    single comma-ful address — whose fragments "Philadelphia" and "PA 19139" are no store at all —
    still binds whole. Narrowing a pick is the same class of wrong as widening it; both are now
    impossible, because the losing reading cannot bind more.

    Returns `{'keys', 'bound', 'unbound', 'basis'}`, where `basis` says which reading was used, so a
    surface can show it rather than leaving a reader to guess why a pick matched nothing."""
    text = str(raw or "").strip()
    if not text:
        return {"keys": [], "bound": [], "unbound": [], "basis": "no_pick"}
    whole = picks_bound(resolve, [text], index=index, codes=codes)
    parts = [p.strip() for p in text.split(",") if p.strip()]
    if len(parts) <= 1:
        return {**whole, "basis": "whole_value"}
    listed = picks_bound(resolve, parts, index=index, codes=codes)
    if len(listed["bound"]) > len(whole["bound"]):
        return {**listed, "basis": "comma_separated"}
    if whole["bound"]:
        return {**whole, "basis": "whole_value"}
    # Neither reading bound a thing. The LIST's evidence is the more useful report of what was
    # unbound (one fragment per line beats one unplaceable blob), and it selects exactly as little.
    return {**listed, "basis": "comma_separated"}


def store_identity_index(mapping_rows, resolve=None, include_inactive=True) -> dict:
    """PURE: `store_mapping` rows -> {CANONICAL store_address: identity}, where identity is
    `{'store': …, 'store_code', 'market', 'salesforce_id', 'codes': [...], 'ambiguous': bool}`.

    WHY THIS EXISTS, measured live (house org, 2026-10-09): THREE canonical addresses are claimed by
    TWO `store_mapping` rows each — a relocation, a re-code and a rogue code — and in exactly one of
    each pair the `salesforce_id` (the carrier's door, which the residual feed joins on) is NULL. A
    `{token: row}` loop keeps whichever row it saw LAST, so a coin-flip decided whether that store's
    residual could be joined at all. §13d's `store_identity_audit` reports those pairs for the owner
    to merge; until a merge happens this index must still answer deterministically, so:

      • the identity is folded field-by-field, first NON-EMPTY wins;
      • the rows are ordered so a row carrying a `salesforce_id` is considered first (the row the
        CARRIER knows is the live store), then by `store_code` — total and reproducible, never
        insertion order;
      • every claiming code is kept in `codes` and `ambiguous` is True, so the collision is
        REPORTED rather than silently resolved.

    IDENTITY IS NOT VISIBILITY (owner ruling 2026-11-14 / §CORE-45, applied here 2026-11-16).
    This index used to SKIP an explicitly inactive row, and that is the one thing it must not do: a
    CLOSED store then has no identity at all, so a reader keying money by store code cannot place
    the labour, sales or expenses it had while it was open — the dollars do not move to another
    store, they simply vanish from the report. Live: LuxeLink closed `902 Ave U` ("902 is closed for
    good, it set to inactive", owner 2026-11-16) and its 9 October shifts, $6,352.09 of measured
    labour, became unkeyable on the Gross Profit report (§ACCOUNT-03.6).
    `core/roster_visibility` already states the rule this index was quietly contradicting: *"A
    report that quietly drops a closed store's September money is a report that lies about
    September"*. So every row is indexed, each identity carries `is_active`, and a caller that
    wants a LIST rather than a lookup narrows it with `include_inactive=False` — which dereferences
    `roster_visibility.is_active` instead of spelling the predicate a second time here.

    `resolve` None keeps the raw mapping spelling as the key."""
    rows = []
    for r in (mapping_rows or []):
        if not include_inactive and not _rv.is_active(r or {}):
            continue
        addr = _norm((r or {}).get("store_address"))
        if not addr:
            continue
        rows.append(r)
    #: A LIVE row is considered before a closed one, so where a closed and a live mapping row claim
    #: one store the identity a reader gets is the live store's — then the carrier's own door
    #: (`salesforce_id`), then the code, so the order stays total and reproducible.
    rows.sort(key=lambda r: (0 if _rv.is_active(r) else 1,
                             0 if _norm(r.get("salesforce_id")) else 1,
                             str(r.get("store_code") or "")))
    out: dict = {}
    for r in rows:
        key = store_key(resolve, r.get("store_address"))
        if not key:
            continue
        ent = out.setdefault(key, {"store": key, "store_code": "", "market": "",
                                   "salesforce_id": "", "codes": [], "ambiguous": False,
                                   #: False only when EVERY row claiming this store says so, so a
                                   #: store with one live row anywhere is live. The flag is here to
                                   #: be READ (a list may hide the store, and say it did) — never to
                                   #: decide whether its money counts.
                                   "is_active": False})
        if _rv.is_active(r or {}):
            ent["is_active"] = True
        for field in ("store_code", "market", "salesforce_id"):
            if not ent[field]:
                ent[field] = str(r.get(field) or "").strip()
        code = str(r.get("store_code") or "").strip()
        if code and code not in ent["codes"]:
            ent["codes"].append(code)
    for ent in out.values():
        ent["ambiguous"] = len(ent["codes"]) > 1
    return out


def ambiguous_identities(index) -> list:
    """PURE: the §13d evidence rows out of `store_identity_index` — one physical store spelled by
    two codes, named so a report can say so instead of hiding the pick it made."""
    return [{"store": k, "store_code": v.get("store_code"), "codes": list(v.get("codes") or [])}
            for k, v in sorted((index or {}).items()) if v.get("ambiguous")]


# ── COULD THESE TWO ADDRESSES BE ONE PHYSICAL STORE? (owner question 2026-10-10) ─────────────────
# THE CLASS, and the defect that named it. A per-device report (§65) withheld "the carrier paid a
# DIFFERENT store" whenever EITHER address was an `ambiguous_identities` row, reasoning that two
# records might be one store and a transfer between them would be fictional. That tested the wrong
# fact. An ambiguous identity is ONE canonical address claimed by TWO codes, and `build_store_resolver`
# step 3 places BOTH codes on that same address — so a payment under either code is already counted
# at that store and can never reach a "different store" branch. The guard could not fire for its own
# stated reason; what it actually caught was pairs of two plainly different addresses, so every one of
# its withholdings was false (measured live, house org, September 2026: 23 devices, $6,164.95 of
# payments and $9,769.77 of cost withheld from a verdict the evidence supported).
#
# The fact a caller actually needs is the RELOCATION shape: one store KNOWN BY ONE NAME at two
# different canonical addresses. That is what makes two addresses one store, and it is detectable
# from the same rows — a `store_code` or a `salesforce_id` (the carrier's own door) claimed at two
# addresses. Measured live the same day: ZERO of either across the house org's 34 records, which is
# why those 23 devices are real transfers.
#
# It lives HERE, with the rest of identity, so no caller re-derives "same store" its own way, and it
# is a PAIR relation rather than a per-address flag precisely because the question is about two
# addresses and nothing about one address can answer it.
def shared_identity_pairs(mapping_rows, resolve=None) -> set:
    """PURE: the set of `frozenset({address_a, address_b})` pairs of CANONICAL addresses that MAY be
    one physical store, because one `store_code` or one `salesforce_id` claims both.

    Empty when every name belongs to exactly one address — the normal, healthy state, in which no
    caller has any reason to withhold a cross-address finding.

    THIS ONE STILL NARROWS TO LIVE ROWS, and `store_identity_index` deliberately no longer does
    (2026-11-16). The two answer different questions. The index is a LOOKUP — money spelled with a
    closed store's code must still land on that store — while this is a WITHHOLDING rule: a caller
    reading it suppresses a real cross-address finding about real dollars. A closed row at an old
    address is exactly the relocation shape this looks for, so indexing closed rows here would start
    suppressing findings that are today reported, which is a money-visible change and is measured on
    its own rather than carried in on the back of an identity fix. The predicate itself is READ from
    the one home (§CORE-45) rather than spelled a second time, so `'false'` and NULL cannot be read
    one way here and another way there."""
    by_name: dict = {}
    for r in (mapping_rows or []):
        if not _rv.is_active(r or {}):
            continue
        key = store_key(resolve, (r or {}).get("store_address"))
        if not key:
            continue
        for field in ("store_code", "salesforce_id"):
            name = str((r or {}).get(field) or "").strip()
            if name:
                by_name.setdefault((field, name.upper()), set()).add(key)
    pairs = set()
    for addrs in by_name.values():
        ordered = sorted(addrs)
        for i, a in enumerate(ordered):
            for b in ordered[i + 1:]:
                pairs.add(frozenset((a, b)))
    return pairs


def may_be_one_store(a, b, pairs) -> bool:
    """PURE: is the pair (a, b) one of `shared_identity_pairs`? False for an empty pair set, for a
    missing side, and for a key compared with itself — a caller asking about one address is not
    asking this question at all."""
    ka, kb = _norm(a), _norm(b)
    if not ka or not kb or ka == kb:
        return False
    return frozenset((ka, kb)) in (pairs or set())


# ── WHEN THE CONFIG ITSELF SAYS ONE STORE IS TWO (owner ask 2026-12-07: "fix the duplicate row
# ── issue") ──────────────────────────────────────────────────────────────────────────────────────
#
# THE THIRD QUESTION, and the reason the two above could not catch it. This module already answers:
#
#   `ambiguous_identities`    ONE canonical address claimed by TWO codes.  HARMLESS: step 3 of the
#                             chain places both codes on that one address, so the money meets.
#   `shared_identity_pairs`   ONE NAME (a store_code or a salesforce_id) at TWO addresses. The
#                             RELOCATION shape.
#
# Neither sees a store whose two `store_mapping` rows carry DIFFERENT codes AND different spellings
# of the same address. There is no shared name, so `shared_identity_pairs` is empty; each address
# has one code, so nothing is `ambiguous`. Both detectors report health while the store is split in
# two — which is how LuxeLink's 957 Pennsylvania Ave/Avenue and 902 Ave/Avenue U went four months
# unreported, splitting that store across every report that joins the sale feed to the books.
#
# WHY `build_store_resolver` CANNOT FIX IT BY ITSELF, and should not try. Its first step is EXACT
# address, so a spelling that is itself a row is authoritative for itself; and steps 4–7 refuse an
# ambiguous fold rather than pick a winner, which is right — a street number shared by two
# addresses may be two real stores (`'3 Palisade Ave'` / `'3 Broadway'`). A resolver that reads a
# table can be no more correct than the table, and guessing which of two declared spellings a
# tenant meant would move money on a coin-flip. So the chain's answer stays as it is and this
# function makes the contradiction READABLE instead. That refusal, computed and then discarded by
# `_unambiguous`, is exactly the evidence of the defect, and for four months nobody was told.
#
# THE REPAIR IS A CONFIG ROW, never code: give the two rows one `store_address` and keep both
# `store_code`s, which the code step already folds onto it (17 of LuxeLink's 19 duplicate pairs are
# already that healthy shape). Nothing is deleted, so no money is orphaned.
#
# `STREET_TYPES` IS POSTAL ORTHOGRAPHY, NOT A TENANT'S VOCABULARY, which is why it is a constant
# here and not a per-org declaration: "Avenue" and "Ave" are the same English word however a tenant
# trades, exactly like `fold_accents`. The owner rule that bans a house default is about a tenant's
# OWN words (its departments, its carriers, its categories); it does not make address abbreviation
# a per-tenant fact. Nothing here reads a tenant's declarations at all.
STREET_TYPES = {
    "AVENUE": "AVE", "AVE": "AVE", "STREET": "ST", "ST": "ST",
    "BOULEVARD": "BLVD", "BLVD": "BLVD", "ROAD": "RD", "RD": "RD",
    "DRIVE": "DR", "DR": "DR", "PLACE": "PL", "PL": "PL",
    "COURT": "CT", "CT": "CT", "LANE": "LN", "LN": "LN",
    "TERRACE": "TER", "TER": "TER", "HIGHWAY": "HWY", "HWY": "HWY",
    "PARKWAY": "PKWY", "PKWY": "PKWY", "TURNPIKE": "TPKE", "TPKE": "TPKE",
    "CIRCLE": "CIR", "CIR": "CIR", "SQUARE": "SQ", "SQ": "SQ",
    "SUITE": "STE", "STE": "STE",
    "NORTH": "N", "SOUTH": "S", "EAST": "E", "WEST": "W",
}


def street_key(v):
    """PURE: `squash_key`'s idea, plus the postal street-type fold, so `'957 Pennsylvania Ave'` and
    `'957 Pennsylvania Avenue'` share a key. Never raises; "" for an empty input.

    DELIBERATELY NOT A STEP OF THE RESOLVER CHAIN. This is a DETECTION key — it answers "do these
    two declared spellings look like one store", and a caller uses it to REPORT, never to place
    money. Two addresses sharing it still resolve to themselves, because which spelling a tenant
    meant is the tenant's answer to give, not this module's to guess.

    Tokens are folded one by one rather than by substring, so `'Stratford'` does not become
    `'STford'` and `'Northgate'` does not become `'Ngate'` — the substring bug this codebase has
    already met once in `control_purpose`, which matched its vocabulary inside longer words."""
    folded = fold_accents(v)
    toks = [t for t in "".join(ch if ch.isalnum() else " " for ch in folded).upper().split() if t]
    return " ".join(STREET_TYPES.get(t, t) for t in toks)


def split_identities(mapping_rows, resolve=None) -> list:
    """PURE: the stores this tenant's own `store_mapping` has SPLIT IN TWO — one `street_key`
    claimed by more than one canonical address.

    Returns `[{'street_key': …, 'addresses': [canonical, …], 'codes': [code, …]}, …]`, sorted, and
    EMPTY for a healthy tenant. Every entry is a contradiction in the config, not a finding about
    money: it says two rows describe one store and the reports therefore cannot add them up.

    `resolve` is `build_store_resolver`'s callable, handed in because this module does no I/O; with
    None each address stands for itself, which is the right degradation (it can only report MORE
    pairs, never fewer, so a missing resolver cannot hide a split).

    STRICTLY NARROWER THAN A STREET NUMBER, on purpose. `lead_num_key` would group `'3 Palisade
    Ave'` with `'3 Broadway'` and report two real stores as one; the street NAME must match too.
    Measured against all four live tenants on 2026-12-07: two entries, both real, zero false
    positives, and the 17 LuxeLink pairs that already share one address are correctly silent.

    INACTIVE ROWS ARE INCLUDED, like `store_identity_index` and unlike `shared_identity_pairs`.
    A closed store's history still has to add up, and 902 Avenue U — closed 29 October 2026 — is
    one of the two live cases: narrowing to active rows would have hidden half the finding."""
    by_key: dict = {}
    for r in (mapping_rows or []):
        addr = _norm((r or {}).get("store_address"))
        if not addr:
            continue
        sk = street_key(addr)
        if not sk:
            continue
        ent = by_key.setdefault(sk, {"addresses": set(), "codes": set()})
        ent["addresses"].add(store_key(resolve, addr))
        code = _norm((r or {}).get("store_code"))
        if code:
            ent["codes"].add(code)
    return [{"street_key": sk, "addresses": sorted(v["addresses"]), "codes": sorted(v["codes"])}
            for sk, v in sorted(by_key.items()) if len(v["addresses"]) > 1]
