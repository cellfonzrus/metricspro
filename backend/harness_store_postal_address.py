"""Proof harness — A STORE'S POSTAL ADDRESS IS ONE FACT, AND THE ROSTER IS NOT ITS ONLY HOME.

Owner report 2026-12-14: *"why is only 1 store shwoing google reviews 1115 and not anytother in
cellfonz rus"*.

THE INSTANCE, measured live on production 2026-12-14 before a line was changed. The Google Reviews
sweep looks each store up on Google Places from `storeops.stores.address`, and on the house org 27
of 29 roster rows carry NO address at all. That day's 11:00Z sweep said so in its own words:
`OK — 2/29 store(s) · 27 error(s) — No place_id cached and no store address to auto-resolve`. The
two that worked, worked for two unrelated reasons — one roster row happens to carry an address, and
one other store had a Place ID pinned by hand. Every one of those 27 addresses WAS already declared
by the org, in `commcalc.store_mapping.store_address` (B-103 = 103 Fulton Ave, B-509 = 509 Nostrand
Ave, …), which is the identity column every money path in the platform already keys on.

THE CLASS, stated once so nobody re-derives it.

    **"What postal address does this store have?" had two homes, and the surface that needed it
      read the one that happens to be empty — so a store the platform can name, place and pay
      reported no rating, which reads as "this store has no reviews" rather than "we never
      asked".**

It is not a Google defect, not a per-tenant defect and not a store-code fold: LuxeLink pulled 19 of
20 stores the same morning, purely because somebody once typed addresses onto its roster rows. Any
tenant whose stores arrived through the mapping rather than through the StoreOps store form has the
same silent hole, and so does any store added that way tomorrow.

THE DESIGN FIX, for every caller and not for the tenant that surfaced it:

  · `account/store_postal_address.postal_address` is THE answer to "what address do we look this
    store up at" — the roster's own address when it has one, else the org's DECLARED mapping
    address for that code, and it NAMES which (`source`), so a surface can tell an operator where
    the address came from instead of implying the roster holds it;
  · it dereferences `store_identity.build_code_index` for the declared address (the §ACCOUNT-01 one
    home, which folds the code) — there is no second `{store_code: store_address}` map;
  · it dereferences `store_identity_audit.is_placeholder_address` for "that box holds no location"
    (the §64 one home), so a mapping row whose address is just the store CODE answers NOTHING
    rather than sending `wireless store B-1800` to Google;
  · NOTHING DECLARED MEANS NOTHING IDENTIFIED and the surface says so (owner directive
    2026-10-30): `source` is `None` and the reason is a sentence an operator can act on, never a
    silent fall back to another store's or another tenant's address.

Locked by `harness_store_postal_address_lock.py`: the sweep, the resolve-place door and the setup
listing ceasing to dereference the home — or a second roster-else-mapping fallback appearing
anywhere in `backend/app` — FAILS THE BUILD. Index §STOREOPS-20.

CROSS-TENANT (owner directive 2026-10-30, every feature is for every tenant): the answer is built
from the ORG'S OWN declared rows only; §E proves each tenant's real store shapes resolve to that
tenant's own address while one tenant's declaration reaches nothing of another's.

DB-free, pure stdlib.  Run:  cd backend && python3 harness_store_postal_address.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app.modules.account import store_identity as sid                      # noqa: E402
from app.modules.account import store_postal_address as spa                # noqa: E402

FAIL = 0


def check(name, cond, detail=None):
    global FAIL
    print(("  PASS  " if cond else "  FAIL  ") + name)
    if not cond:
        FAIL += 1
        if detail is not None:
            print("        got: %r" % (detail,))


# ── THE LIVE HOUSE-ORG SHAPE (read 2026-12-14) ───────────────────────────────────────────────────
# Roster rows exactly as `storeops.stores` holds them: one address, twenty-seven blanks.
HOUSE_ROSTER = [
    {"store_code": "B-1115", "address": "1115 Liberty Ave", "is_active": True},
    {"store_code": "B-103", "address": None, "is_active": True},
    {"store_code": "B-509", "address": "", "is_active": True},
    {"store_code": "B-2612", "address": "   ", "is_active": True},
]
# What the org has ALWAYS declared for those same stores, in `commcalc.store_mapping`.
HOUSE_MAPPING = [
    {"store_code": "B-1115", "store_address": "1115 Liberty Ave"},
    {"store_code": "B-103", "store_address": "103 Fulton Ave"},
    {"store_code": "B-509", "store_address": "509 Nostrand Ave"},
    {"store_code": "B-2612", "store_address": "2612 Pitkin Ave"},
]

print("A. the roster's own address is the answer when it has one")
idx = sid.build_code_index(HOUSE_MAPPING)
a = spa.postal_address({"store_code": "B-1115", "address": "1115 Liberty Ave"}, idx)
check("A1 the one store that worked still answers from its own roster row",
      a["address"] == "1115 Liberty Ave" and a["source"] == "roster", a)
check("A2 the roster wins even when the declaration disagrees — it is the store's own row",
      spa.postal_address({"store_code": "B-103", "address": "9 Newly Moved St"}, idx)["address"]
      == "9 Newly Moved St")
check("A3 whitespace around a real roster address is not an address of its own",
      spa.postal_address({"store_code": "B-1115", "address": "  1115 Liberty Ave  "},
                         idx)["address"] == "1115 Liberty Ave")

print("B. a blank roster address dereferences the org's OWN declaration — the 27")
for code, addr in (("B-103", "103 Fulton Ave"), ("B-509", "509 Nostrand Ave"),
                   ("B-2612", "2612 Pitkin Ave")):
    row = [r for r in HOUSE_ROSTER if r["store_code"] == code][0]
    got = spa.postal_address(row, idx)
    check("B1 %-7s (roster %r) -> %s" % (code, row.get("address"), addr),
          got["address"] == addr and got["source"] == "declared", got)
check("B2 a store the org declares nothing for answers NOTHING, never a neighbour's address",
      spa.postal_address({"store_code": "B-NOPE", "address": None}, idx)["address"] is None)
check("B3 …and it says why, in a sentence an operator can act on",
      "declared" in (spa.postal_address({"store_code": "B-NOPE"}, idx).get("reason") or "").lower()
      and spa.postal_address({"store_code": "B-NOPE"}, idx)["source"] is None)
check("B4 no index at all is 'nothing declared', not a crash",
      spa.postal_address({"store_code": "B-103"}, None)["address"] is None
      and spa.postal_address({"store_code": "B-1115", "address": "1115 Liberty Ave"},
                             None)["address"] == "1115 Liberty Ave")
check("B5 a missing / empty store row answers nothing rather than raising",
      spa.postal_address(None, idx)["address"] is None
      and spa.postal_address({}, idx)["address"] is None)

print("C. the declared address is read through the ONE code→address home (no second map)")
check("C1 the code fold comes with it — a feed's CAPITALS still find the declaration",
      spa.postal_address({"store_code": "b-103"}, idx)["address"] == "103 Fulton Ave")
check("C2 the index the home builds IS what is dereferenced",
      spa.postal_address({"store_code": "B-509"}, idx)["address"] == idx.get("B-509"))
amb = sid.build_code_index([{"store_code": "Grand", "store_address": "3966 W Grand Ave"},
                            {"store_code": "GRAND", "store_address": "99 Other Ave"}])
check("C3 an AMBIGUOUS fold answers nothing here too \u2014 two stores are not merged on a capital",
      spa.postal_address({"store_code": "grand"}, amb)["address"] is None,
      spa.postal_address({"store_code": "grand"}, amb))
check("C4 \u2026while each EXACT stored spelling still answers, as the one home has always done",
      spa.postal_address({"store_code": "Grand"}, amb)["address"] == "3966 W Grand Ave"
      and spa.postal_address({"store_code": "GRAND"}, amb)["address"] == "99 Other Ave")

print("D. a box holding the store CODE is not a location")
ph = sid.build_code_index([{"store_code": "B-1800", "store_address": "B-1800"},
                           {"store_code": "B-2778", "store_address": "b1800"}])
check("D1 the declared 'address' B-1800 for store B-1800 is refused (§64 placeholder rule)",
      spa.postal_address({"store_code": "B-1800"}, ph)["address"] is None,
      spa.postal_address({"store_code": "B-1800"}, ph))
check("D2 …and the refusal is named, not silent",
      (spa.postal_address({"store_code": "B-1800"}, ph).get("reason") or "") != "")
check("D3 a roster address that is just the code is refused the same way",
      spa.postal_address({"store_code": "B-418", "address": "B-418"}, idx)["address"] is None)
check("D4 an address the code was NAMED AFTER is kept (the 1800GreatNeckRd shape)",
      spa.postal_address({"store_code": "1800GreatNeckRd", "address": "1800 Great Neck Rd"},
                         idx)["address"] == "1800 Great Neck Rd")

print("E. every tenant, each measured against its OWN declarations (owner 2026-12-10/10-30)")
# Each tenant's real shape, read live 2026-12-14: the house org declares in the mapping only,
# LuxeLink carries roster addresses, and the two single-store tenants carry neither spelling twice.
TENANTS = {
    "house": ([{"store_code": "B-509", "address": None}],
              [{"store_code": "B-509", "store_address": "509 Nostrand Ave"}],
              "509 Nostrand Ave", "declared"),
    "luxelink": ([{"store_code": "Nostrand", "address": "3560 Nostrand Ave"}],
                 [{"store_code": "Nostrand", "store_address": "3560 Nostrand Ave"}],
                 "3560 Nostrand Ave", "roster"),
    "nylog": ([{"store_code": "NYL-1", "address": None}],
              [{"store_code": "NYL-1", "store_address": "1 Logistics Way"}],
              "1 Logistics Way", "declared"),
}
for name, (roster, mapping, expect, src) in TENANTS.items():
    tidx = sid.build_code_index(mapping)
    got = spa.postal_address(roster[0], tidx)
    check("E1 %-8s answers from its own data -> %s (%s)" % (name, expect, src),
          got["address"] == expect and got["source"] == src, got)
    for other, (orost, omap, _oe, _os) in TENANTS.items():
        if other == name:
            continue
        check("E2 %-8s cannot reach %s's store" % (name, other),
              spa.postal_address(orost[0], tidx)["address"] in (orost[0].get("address"), None),
              spa.postal_address(orost[0], tidx))

print("F. the sweep asks the home, and a store with no address is REPORTED not dropped")
import harnesslib                                                          # noqa: E402
_here = os.path.dirname(os.path.abspath(__file__))
_spa_code = harnesslib.py_code_only(
    open(os.path.join(_here, "app/modules/account/store_postal_address.py"),
         encoding="utf-8").read()).lower()
check("F1 the home holds NO tenant, carrier, store or product name in CODE (RULE TWO)",
      all(w not in _spa_code for w in ("luxelink", "cellfonz", "vzone", "boost", "nostrand",
                                       "fulton", "pitkin")),
      [w for w in ("luxelink", "cellfonz", "vzone", "boost", "nostrand", "fulton", "pitkin")
       if w in _spa_code])
check("F2 the home builds no map of its own — it dereferences build_code_index",
      "build_code_index" in _spa_code and "store_address" in _spa_code)
rows = spa.attach_addresses(
    [{"store_code": "B-103", "address": None}, {"store_code": "B-1115", "address": "1115 Liberty Ave"},
     {"store_code": "B-NOPE", "address": None}], idx)
check("F3 attach_addresses fills the sweep's own rows, one lookup per org",
      [r.get("address") for r in rows] == ["103 Fulton Ave", "1115 Liberty Ave", None], rows)
check("F4 …and stamps where each came from, so the sweep can say so",
      [r.get("address_source") for r in rows] == ["declared", "roster", None], rows)
_orig = [{"store_code": "B-103", "address": None}]
_new = spa.attach_addresses(_orig, idx)
check("F5 the caller's own rows are not mutated under it (a sweep re-reads its roster)",
      _orig[0]["address"] is None and _new[0]["address"] == "103 Fulton Ave"
      and "address_source" not in _orig[0], _orig)
check("F6 a store with no answer carries the REASON on the row, so the sweep can report it",
      (rows[2].get("address_reason") or "") != "" and rows[0].get("address_reason") is None,
      rows[2])

print("\n%s — %d check(s) failed" % ("FAIL" if FAIL else "ALL PROOFS HOLD", FAIL))
sys.exit(1 if FAIL else 0)
