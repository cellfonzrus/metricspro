"""THE ONE HOME for "does this store still accept NEW operational entry?" — index §CORE-94.

OWNER DIRECTIVE 2026-12-16: *close two stores, keep tracking their commission, without expenses or
schedule.*

Three different things follow from a store being closed, and before this module only two of them
worked:

  * **Commission keeps running.** A closed store keeps its IDENTITY (§ACCOUNT-04), so its sales stay
    keyable and every period it has data for reports exactly as before. Nothing here changes that,
    and nothing here may: hiding a closed store's money is how a report comes to lie about September.
  * **Scheduling stops.** `storeops/schedule_week_api` reads §CORE-45 and the store is not offered.
  * **Entry did NOT stop.** `GET /closing/stores` never looked at the active flag at all — it built
    its option list straight from `storeops.stores` — so a closed store was still offered on the
    Daily Closing form, and the write endpoints behind it asked nothing either.

THE CLASS: **"this store is closed" is one fact, and every surface that acts on it must ask the same
question.** §CORE-45 (`core/roster_visibility`) owns the PREDICATE — is this row active, with NULL
meaning active and the string `"false"` meaning not. This module owns what FOLLOWS from it for a
WRITE, and says it in one sentence the submitter can act on, exactly as
`closing/closing_source.refusal_message` does for a store whose closing comes from the feed. The
predicate is dereferenced here, never restated: `accepts_entry` IS `roster_visibility.is_active`.

TWO POSTURES THAT ARE EASY TO GET WRONG, stated once here so nobody re-derives them:

1. ★ **UNKNOWN IS NOT CLOSED.** ★ A store code the roster does not hold is a feed spelling, an alias
   or an onboarding twin — not a closure. Refusing it would turn this gate into an outage for every
   tenant whose vocabulary has ever split, which is all of them (§29.7, §COMMCALC-18). A code this
   module cannot find is permitted and left to the identity checks that exist for it.
2. ★ **UNREADABLE IS NOT CLOSED.** ★ An empty index — the roster read failed, the table is missing,
   the org has no rows — refuses NOTHING. The failure direction of a write gate must be the one that
   keeps the business running, because the alternative is a store that cannot file its cash and no
   reason on screen. The same posture the Gross Profit report took for the same fact in §ACCOUNT-04.

A caller asks ONE question — `refusal_for(store_code, open_index)` — and raises in its own idiom.
`backend/harness_store_open_for_entry.py` proves the rules; `harness_store_open_for_entry_lock.py`
FAILS THE BUILD if a write path stops asking, or if a second copy of the question appears.
"""

from __future__ import annotations

from typing import Any

from app.modules.core import roster_visibility as _rv

__all__ = ["accepts_entry", "open_index", "refusal_for", "refusal_message", "ROSTER_RELATION"]

#: The roster relation this question is answered from — the store MASTER, never the mapping row.
#: `commcalc.store_mapping.is_active` is a flag about a MAPPING ROW and live the two disagree
#: (§ACCOUNT-04 measured four closed stores carrying a stale mapping row still marked active), so
#: the roster answers and the mapping is not consulted.
ROSTER_RELATION = ("storeops", "stores")


def _code(v: Any) -> str:
    """A store code folded the way §CORE-33 folds one: trimmed, upper-cased. Case is NOT identity
    here — `coa._norm_store` only stripped, and a lower-cased 'b-1115' on a shift became a phantom
    store holding $289 (project note, store-code-case-phantom-store)."""
    return " ".join(str(v or "").split()).strip().upper()


def accepts_entry(store_row: Any) -> bool:
    """Does this roster row still accept new operational entry? **This is §CORE-45's answer**, not a
    second copy of it — NULL and a missing flag mean active, the string `"false"` does not."""
    return _rv.is_active(store_row or {})


def open_index(client, org_id: str) -> dict:
    """`{FOLDED STORE CODE: accepts_entry}` for one org, read ONCE per request.

    Returns `{}` on any failure — see posture 2 in the module docstring: an unreadable roster
    refuses nothing."""
    schema, table = ROSTER_RELATION
    try:
        rows = (client.schema(schema).table(table)
                .select("store_code,is_active").eq("org_id", org_id)
                .limit(5000).execute().data) or []
    except Exception:
        return {}
    out: dict = {}
    for r in rows:
        code = _code((r or {}).get("store_code"))
        if not code:
            continue
        # One live row anywhere makes the store open — the same rule §ACCOUNT-04 settled for
        # identity, so a tenant carrying a duplicate code is never closed by its stale twin.
        out[code] = out.get(code, False) or accepts_entry(r)
    return out


def refusal_message(store_code: Any) -> str:
    """The one sentence a refused submitter reads. Names the store, names the state, and names the
    way out — never a bare code and never a person (owner instruction 2026-12-09)."""
    code = _code(store_code)
    named = f"Store {code}" if code else "This store"
    return (f"{named} is closed, so it no longer takes new closings or expenses. Its commission and "
            "its past months are unaffected and still report in full. Reopen the store on the Stores "
            "screen if this entry belongs to it.")


def refusal_for(store_code: Any, open_index_: dict | None) -> str | None:
    """`None` when this store may be written to, else the sentence saying why not.

    Permits, deliberately: a blank code (identity is a different check, made elsewhere and first), a
    code the index does not hold (posture 1) and an empty index (posture 2)."""
    code = _code(store_code)
    if not code or not open_index_:
        return None
    if open_index_.get(code, True):
        return None
    return refusal_message(code)
