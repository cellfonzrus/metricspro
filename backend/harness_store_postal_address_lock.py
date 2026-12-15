"""LOCK: a store's postal address is asked of the one home — and the roster column cannot become
the answer again. Index §STOREOPS-20.

THE CLASS it holds (owner report 2026-12-14, "why is only 1 store shwoing google reviews 1115 and
not anytother in cellfonz rus"): the Google Places lookup read `storeops.stores.address` directly,
and on the house org 27 of 29 roster rows are blank while the org has ALWAYS declared each of those
addresses in `commcalc.store_mapping`. So 27 live stores reported no rating, which reads as "this
store has no reviews" rather than "we never asked".

THE DESIGN FIX: `app/modules/account/store_postal_address.py` is THE answer, dereferencing
`store_identity.build_code_index` (the code→address map, §ACCOUNT-01) and
`store_identity_audit.is_placeholder_address` (§64). This lock FAILS THE BUILD when

  A. the home stops dereferencing either of those (a third copy of the fold or the placeholder rule),
  B. a Places/geocode caller stops dereferencing the home — including one added tomorrow,
  C. a place-lookup path reads a roster address column on its own again,
  D. the home stops naming WHERE its answer came from (`source`), which is what lets a surface say
     "declared in the mapping" instead of implying the roster holds it.

§E is the NEGATIVE CONTROL: each rule is re-run against source text with the defect planted back in,
and the lock must go RED for every one of them. A lock that cannot go red is not a lock.

Reads CODE, never comments (`harnesslib.py_code_only`) — a guard a truthful comment can break is a
guard that gets deleted.

DB-free, pure stdlib.  Run:  cd backend && python3 harness_store_postal_address_lock.py
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import harnesslib                                                          # noqa: E402
# WHICH FILE IS THE ONE HOME is the module graph's ruling (index §50), never a literal here — so a
# home that moves cannot leave this lock pointing at a file that no longer holds the rule.
from app.modules.core.module_graph import home_under_app                   # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.join(HERE, "app")
HOME = "app/" + home_under_app("store_postal_address")
FAIL = 0


def check(name, cond, detail=None):
    global FAIL
    print(("  PASS  " if cond else "  FAIL  ") + name)
    if not cond:
        FAIL += 1
        if detail is not None:
            print("        got: %r" % (detail,))


def code(rel):
    with open(os.path.join(HERE, rel), encoding="utf-8") as fh:
        return harnesslib.py_code_only(fh.read())


def py_files():
    for root, _dirs, files in os.walk(APP):
        for f in sorted(files):
            if f.endswith(".py"):
                yield os.path.relpath(os.path.join(root, f), HERE)


# ── the rules, each a function of source text so §E can re-run them on a planted defect ───────────
def rule_home_dereferences(src):
    """A. the home reads the two existing one-homes rather than re-deriving either."""
    return ("build_code_index" in src
            and "is_placeholder_address" in src
            and "store_identity" in src)

def rule_home_names_its_source(src):
    """D. every answer says where it came from, and 'nothing declared' is a state of its own."""
    return '"source"' in src and '"reason"' in src and '"declared"' in src and '"roster"' in src

def rule_caller_dereferences(src):
    """B. a module that reaches Google Places must ask the home for the address."""
    return "store_postal_address" in src

def rule_no_private_roster_read(src):
    """C. a place-lookup module does not take the address off a roster row itself."""
    return not re.search(r"""store_row\s*\.\s*get\(\s*["']address["']""", src)


print("A. the home dereferences the one homes it is built on")
home_src = code(HOME)
check("A1 the declared address comes from store_identity.build_code_index (no second map)",
      rule_home_dereferences(home_src))
check("A2 'that box holds no location' is the §64 placeholder rule, not a local test",
      "is_placeholder_address" in home_src)
check("A3 the home builds its own {code: address} dict nowhere",
      not re.search(r"""for .*:\s*\n\s*\w+\[[^\]]*store_code[^\]]*\]\s*=""", home_src))

print("B. every Google Places / geocode caller asks the home — including one added tomorrow")
place_callers = []
for rel in py_files():
    src = code(rel)
    if rel.replace(os.sep, "/") == HOME:
        continue
    if ("places.googleapis.com" in src or "text_search_place(" in src
            or "resolve_place_for_store(" in src or "place_details(" in src):
        place_callers.append(rel)
check("B1 the place-lookup surface is the one this lock knows about",
      {r.replace(os.sep, "/") for r in place_callers}
      == {"app/modules/storeops/google_reviews.py", "app/modules/storeops/router.py"},
      place_callers)
for rel in place_callers:
    check("B2 %s dereferences the home" % rel.replace(os.sep, "/"),
          rule_caller_dereferences(code(rel)))

print("C. no place-lookup path reads a roster address column on its own")
for rel in place_callers:
    check("C1 %s does not take the address off the store row itself"
          % rel.replace(os.sep, "/"), rule_no_private_roster_read(code(rel)))
gr = code("app/modules/storeops/google_reviews.py")
check("C2 the sweep passes the home's answer to the search, not a column",
      "_spa.postal_address(" in gr and "address = _addr[" in gr, None)
check("C3 the org's declarations are read ONCE per sweep, not once per store",
      gr.count("_spa.address_index(") == 1
      and "code_index = _spa.address_index(" in gr, gr.count("_spa.address_index("))

print("D. the answer names where it came from")
check("D1 source / reason / both named sources are part of the answer",
      rule_home_names_its_source(home_src))
rt = code("app/modules/storeops/router.py")
check("D2 the setup listing hands the operator the source, not just the address",
      '"address_source"' in rt and '"address_reason"' in rt)

print("E. NEGATIVE CONTROL — every rule above goes RED on the defect it forbids")
broken = {
    "E1 home stops dereferencing the code→address map":
        (rule_home_dereferences, home_src.replace("build_code_index", "build_my_own_dict")),
    "E2 home stops naming its source":
        (rule_home_names_its_source, home_src.replace('"source"', '"src_removed"')),
    "E3 a Places caller stops dereferencing the home":
        (rule_caller_dereferences, gr.replace("store_postal_address", "nothing_at_all")),
    "E4 a place-lookup path reads the roster column again":
        (rule_no_private_roster_read, gr + '\naddress = store_row.get("address")\n'),
}
for name, (fn, planted) in broken.items():
    check(name, fn(planted) is False, fn(planted))
check("E5 …and each rule is TRUE on the real source (the control is not vacuous)",
      all((rule_home_dereferences(home_src), rule_home_names_its_source(home_src),
           rule_caller_dereferences(gr), rule_no_private_roster_read(gr))))

print("\n%s — %d check(s) failed" % ("LOCK HOLDS" if not FAIL else "LOCK BROKEN", FAIL))
sys.exit(1 if FAIL else 0)
