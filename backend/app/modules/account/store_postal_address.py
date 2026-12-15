"""THE answer to "what postal address does this store have?" — index §STOREOPS-20.

WHY THIS FILE EXISTS. Owner report 2026-12-14: *"why is only 1 store shwoing google reviews 1115 and
not anytother in cellfonz rus"*. The Google Reviews sweep looked each store up on Google Places from
`storeops.stores.address` alone, and on the house org 27 of 29 roster rows carry no address — that
morning's sweep reported `2/29 store(s) · 27 error(s) — No place_id cached and no store address to
auto-resolve`. Every one of those 27 addresses was already DECLARED by the org, in
`commcalc.store_mapping.store_address`, which is the identity column every money path in the
platform already keys on (§64, §ACCOUNT-01).

THE CLASS: "what postal address does this store have" had two homes, and the surface that needed it
read the one that happens to be empty — so a store the platform can name, place and pay reported no
rating, which an operator reads as "this store has no reviews" rather than "we never asked". It is
not a per-tenant defect: another tenant pulled 19 of 20 stores the same morning only because
somebody once typed addresses onto its roster rows. Any store that arrived through the mapping
rather than through the StoreOps store form has the same silent hole.

ONE FACT, ONE HOME, DEREFERENCED — NEVER COPIED (owner directive 2026-09-20). This module holds no
map of its own:

  · the declared address is read through `store_identity.build_code_index` — THE
    `{store_code: store_address}` map since §ACCOUNT-01, whose `get` folds the code, so a feed's
    capitals find the declaration and two codes folding together with DIFFERENT addresses answer
    nothing rather than a winner;
  · "that box holds no location" is `store_identity_audit.is_placeholder_address` — THE rule since
    §64, so a mapping row whose address is only the store CODE answers nothing instead of sending
    `wireless store B-1800` to a geocoder, while an address the code was NAMED AFTER is kept.

NOTHING DECLARED MEANS NOTHING IDENTIFIED, AND THE SURFACE SAYS SO (owner directive 2026-10-30).
`postal_address` always returns a `source` (`'roster'` / `'declared'` / `None`) and, where there is
no answer, a `reason` an operator can act on. A caller must never substitute another store's or
another tenant's address, and zero surfaces here as "not asked", never as "nothing there".

RULE TWO: no tenant, carrier or store literal lives here. The answer is built from the ORG'S OWN
declared rows, which is why the cross-tenant proof (`harness_store_postal_address.py` §E) can hold
for every tenant without this file knowing one of them by name.

Locked by `harness_store_postal_address_lock.py`; proved by `harness_store_postal_address.py`.
Framework-free and DB-free apart from `address_index`, which is the single read that loads the
org's declarations once per sweep.
"""
from __future__ import annotations

from app.modules.account import store_identity as _sid              # THE code→address map (§ACCOUNT-01)
from app.modules.account import store_identity_audit as _sid_audit  # THE placeholder rule (§64)

__all__ = ["postal_address", "attach_addresses", "address_index", "ADDRESS_SOURCES"]

#: Where an answer came from. `None` is the fourth state and means "nobody has declared one".
ADDRESS_SOURCES = ("roster", "declared")

_NO_DECLARATION = ("No address on this store's roster row and none declared for its code in the "
                   "store mapping — add the address on the store, or set this store's Place ID by "
                   "hand.")
_PLACEHOLDER = ("The only address on file for this store is its own store code, which is not a "
                "location — add the street address on the store.")


def _clean(v) -> str:
    return " ".join(str(v or "").split())


def postal_address(store_row, code_index=None) -> dict:
    """THE postal address for one store: `{'store_code', 'address', 'source', 'reason'}`.

    `store_row` is a `storeops.stores` row (as every roster read already shapes it) and
    `code_index` the org's `store_identity.build_code_index`. The roster's own address wins — it is
    the store's own row, and a store that moved is corrected there first. Where it is blank, the
    org's DECLARED mapping address for the same code answers. Where neither holds a location,
    `address` is `None`, `source` is `None` and `reason` says which case it was.

    Never raises: a missing row, a missing index and a blank code are all "nothing declared".
    """
    row = store_row or {}
    code = _clean(row.get("store_code"))
    roster = _clean(row.get("address"))
    placeheld = False

    if roster:
        if not _sid_audit.is_placeholder_address(code, roster):
            return {"store_code": code, "address": roster, "source": "roster", "reason": None}
        placeheld = True

    declared = _clean(code_index.get(code)) if (code and code_index is not None) else ""
    if declared and not _sid_audit.is_placeholder_address(code, declared):
        return {"store_code": code, "address": declared, "source": "declared", "reason": None}
    if declared or placeheld:
        return {"store_code": code, "address": None, "source": None, "reason": _PLACEHOLDER}
    return {"store_code": code, "address": None, "source": None, "reason": _NO_DECLARATION}


def attach_addresses(store_rows, code_index=None) -> list:
    """The same answer for a whole roster, as NEW rows carrying `address` + `address_source` (+
    `address_reason` where there is no answer).

    This is the shape a sweep wants: one declaration read per org, then every store row already
    carrying the address its lookup will use, so no loop iteration can reach for the roster column
    on its own. The caller's rows are copied, never mutated — a sweep that re-reads its roster must
    see what the table holds.
    """
    out = []
    for r in (store_rows or []):
        ans = postal_address(r, code_index)
        new = dict(r or {})
        new["address"] = ans["address"]
        new["address_source"] = ans["source"]
        if ans["reason"]:
            new["address_reason"] = ans["reason"]
        out.append(new)
    return out


def address_index(client, org_id: str):
    """The org's declared `{store_code: store_address}` map — ONE read, through the one home.

    `client` is any supabase client (the schema is switched here, since the declarations live in
    `commcalc.store_mapping` while every caller of this module is scoped elsewhere). Degrades to an
    empty index rather than raising, per AGENT_CONTRACT §5 — an unreadable declaration is "nothing
    declared", which `postal_address` already reports as such.
    """
    rows = []
    try:
        rows = (client.schema("commcalc").table("store_mapping")
                .select("store_code,store_address").eq("org_id", org_id)
                .limit(5000).execute().data) or []
    except Exception:
        rows = []
    return _sid.build_code_index(rows)
