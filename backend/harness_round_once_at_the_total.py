"""PROOF: ROUND ONCE, AT THE TOTAL — an accumulator that rounds is doing arithmetic.

OWNER RULING 2026-12-09, on a decision card, option A *"Round once, at the total"*, asked after the
last 2c between the Gross Profit report's expenses and the P&L's was traced to this and nothing else.
His reason, as recommended: the ledger's own sum IS the money, and rounding each part first
accumulates error. The consequence he was shown and accepted: a line's store rows may not add up to
the exact figure its total shows. Index §ACCOUNT-09.

THE MECHANISM, measured read-only on production (Cellfonz R Us, October 2026).
`rep_commissions.total_payout` carries sub-cent tails on 26 of 28 stores and sums to **9,829.7185**.
One ledger then yields three different figures depending on where the rounding happens:

    round(sum of the rows)                      9,829.72   <- the money
    sum of per-store ROUNDED cells              9,829.71
    what the statement published                9,829.70

`coa.add()` rounded TWICE on the way in — `round(amt, 2)` on each incoming row AND again on each
store cell — so 45 rows' worth of half-cent error reached the line. `engine._scoped` was already
right: it rounds ONCE, at the end. It was being handed cells that had already lost the cents.
`coa.accrue_detail` rounded the same way, so a drill-down could fail to add back to the line it
explains.

***ROUNDING IS A PRESENTATION STEP, AND A PRESENTATION STEP PERFORMED INSIDE AN ACCUMULATOR IS
ARITHMETIC.*** Reading and booking are therefore ONE PAIR OF FACTS and live in one place
(`pl_booking.book` / `engine._scoped`): anything that rounds on the way IN cannot be repaired by
rounding correctly on the way OUT.

WHAT THIS FILE HOLDS
  §M1  THE BOOKING HOME accumulates unrounded, and still canonicalises the store key.
  §M2  A SUB-CENT AMOUNT IS NOT A ZERO — the old `if not round(amt, 2)` threw real money away.
  §M3  THE READER rounds once, per scope, and company-wide money joins unrounded.
  §M4  THE DRILL-DOWN carries the same unrounded dollar, so it adds back to its line.
  §M5  NO SECOND ACCUMULATOR: `coa.add` dereferences the home and rounds nothing itself.
  §M6  NOTHING MOVES where the money is already in whole cents.
  §M7  NEGATIVE CONTROLS: re-enact the double rounding and watch the cent go.

DB-FREE BY CONSTRUCTION: both functions are pure. stdlib only.
"""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import _harness_dbfree                                                          # noqa: E402

P = F = 0


def check(label, ok, detail=""):
    global P, F
    if ok:
        P += 1
        print("  PASS  %s" % label)
    else:
        F += 1
        print("  FAIL  %s   %s" % (label, detail))


def section(t):
    print("\n" + t)
    print("-" * len(t))


class _Dead:
    def __getattr__(self, name):
        raise AssertionError("the booking home touched a database client (.%s)" % name)


_harness_dbfree.install(_Dead())

from app.modules.account import engine as eng                                   # noqa: E402
# THE BOOKING HOME IS NOT IN `engine`, and CI is why: a lazy import of `engine` from inside
# `coa.build_inputs` pulled `app.core.config` into every DB-free proof harness that imports `coa`,
# and `harness_ma_tx_pnl` died on `pydantic_settings`. The pair of facts is still one pair; the
# booking half lives one layer DOWN, where `coa` can reach it with nothing installed.
from app.modules.account import pl_booking as plb                                # noqa: E402
from app.modules.account.coa import accrue_detail                               # noqa: E402

# ── THE FIXTURE: four stores whose commission carries sub-cent tails, chosen because the two bases
# GENUINELY disagree by a cent. Most triples do not — which is why this class reads as "the reports
# agree most months" and then does not, and why §M0 asserts the premise instead of assuming it.
ROWS = [("S-1", 195.9727), ("S-2", 72.5889), ("S-3", 489.5938), ("S-4", 422.1943)]
EXACT = round(sum(v for _, v in ROWS), 2)                        # 1,180.35 — the money
SUM_OF_ROUNDED = round(sum(round(v, 2) for _, v in ROWS), 2)     # 1,180.34 — a cent lost
# The live shape: 45 commission rows over 28 stores, so one store arrives as several rows.
SPLIT = [("S-1", 97.9863), ("S-1", 97.9864), ("S-2", 72.5889),
         ("S-3", 489.5938), ("S-4", 422.1943)]

CELL_KEYS = ("by_store", "company_wide", "detail", "detail_by_store", "detail_company_wide")


def _blank():
    return {"by_store": {}, "company_wide": 0.0, "detail": {},
            "detail_by_store": {}, "detail_company_wide": {}}


# AN ABSENT HOME IS A VERDICT, NOT A TRACEBACK. Against a tree with no `book` (origin/main's own,
# before this ruling) every claim below must report FAIL and say which one failed — a traceback tells
# a reader the subject is broken without telling them that. So the home is probed once and the
# stand-in returns an EMPTY line, which is the value that fails every claim rather than passing any.
_BOOK = getattr(plb, "book", None)
_HAS_BOOK = callable(_BOOK)


def _booked(rows, resolve=None, label=None):
    line = _blank()
    if not _HAS_BOOK:
        return line
    for store, amt in rows:
        _BOOK(line, store, amt, detail_label=label, resolve_store=resolve,
              accrue_detail=accrue_detail)
    return line


COA_SRC = open(os.path.join(HERE, "app/modules/account/coa.py"), encoding="utf-8").read()
ENG_SRC = open(os.path.join(HERE, "app/modules/account/engine.py"), encoding="utf-8").read()
PLB_SRC = (open(os.path.join(HERE, "app/modules/account/pl_booking.py"), encoding="utf-8").read()
           if os.path.exists(os.path.join(HERE, "app/modules/account/pl_booking.py")) else "")

section("§M0  THE PREMISE — the two bases really do disagree on this fixture")
check("M0a the money and the sum-of-rounded differ by a cent, so every claim below has teeth",
      EXACT != SUM_OF_ROUNDED and abs(round(EXACT - SUM_OF_ROUNDED, 2)) == 0.01,
      (EXACT, SUM_OF_ROUNDED))

section("§M1  THE BOOKING HOME accumulates UNROUNDED")
check("M1-0 the booking home exists", _HAS_BOOK)
_L = _booked(ROWS)
check("M1a a cell keeps the sub-cent tail it was given",
      abs(_L["by_store"].get("S-1", 0.0) - 195.9727) < 1e-9, _L["by_store"].get("S-1"))
check("M1b so the consolidated total IS the money",
      eng._scoped(_L, None, False)[0] == EXACT, eng._scoped(_L, None, False)[0])
check("M1c …and not the cent-short figure the statement used to publish",
      eng._scoped(_L, None, False)[0] != SUM_OF_ROUNDED)
check("M1d SEVERAL ROWS FOR ONE STORE lose nothing between them — the live shape",
      eng._scoped(_booked(SPLIT), None, False)[0] == EXACT,
      eng._scoped(_booked(SPLIT), None, False)[0])
check("M1e the store key is still CANONICALISED on the way in (one store, one cell)",
      _booked([("s-1", 10.0), ("S-1", 5.0)], resolve=str.upper)["by_store"] == {"S-1": 15.0})
check("M1f money attributable to no store accumulates unrounded too",
      eng._scoped(_booked([(None, 0.1275), (None, 0.1275)]), None, True)[0] == 0.26,
      eng._scoped(_booked([(None, 0.1275), (None, 0.1275)]), None, True)[0])

section("§M2  A SUB-CENT AMOUNT IS NOT A ZERO")
# `if not round(amt, 2): return` discarded anything under half a cent — real money, and exactly what
# this ruling is about. The falsy test is now on the amount itself.
_sub = _booked([("S-1", 0.004), ("S-1", 0.004)])
check("M2a two third-of-a-cent rows are kept, not dropped",
      abs(_sub["by_store"].get("S-1", 0.0) - 0.008) < 1e-9, _sub["by_store"])
check("M2b a true zero still books nothing",
      _HAS_BOOK and _booked([("S-1", 0.0), ("S-2", None)])["by_store"] == {})
check("M2c …and an unparseable amount books nothing rather than raising",
      _HAS_BOOK and _booked([("S-1", "not money")])["by_store"] == {})

section("§M3  THE READER rounds ONCE, per scope")
check("M3a a single-store scope rounds that cell once",
      eng._scoped(_L, {"S-1"}, False)[0] == round(195.9727, 2))
check("M3b a two-store scope rounds their SUM once, not each part",
      eng._scoped(_L, {"S-1", "S-2"}, False)[0] == round(195.9727 + 72.5889, 2))
_parts = sum(eng._scoped(_L, {s}, False)[0] for s, _ in ROWS)
check("M3c THE ACCEPTED COST, stated so nobody 'fixes' it: the rows need not add to the total",
      _parts != eng._scoped(_L, None, False)[0] and abs(round(_parts - EXACT, 2)) <= 0.02,
      (_parts, EXACT))

section("§M4  THE DRILL-DOWN adds back to the line it explains")
_LD = _booked(ROWS, label="Commission")
_cm = _LD["detail"].get("Commission", 0.0)
check("M4a the roll-up detail carries the unrounded dollars",
      round(_cm, 2) == EXACT, _LD["detail"])
check("M4b …and equals the line's own consolidated figure TO THE CENT",
      _cm and round(_cm, 2) == eng._scoped(_LD, None, False)[0])
_sum_grains = (sum(v.get("Commission", 0.0) for v in _LD["detail_by_store"].values())
               + _LD["detail_company_wide"].get("Commission", 0.0))
check("M4c THE IDENTITY holds: Σ detail_by_store + detail_company_wide == detail",
      bool(_cm) and abs(_sum_grains - _cm) < 1e-9)
check("M4d a scope's detail is rounded once, where it is read",
      eng._scoped(_LD, {"S-1"}, False)[1] == {"Commission": round(195.9727, 2)})

section("§M5  NO SECOND ACCUMULATOR")
check("M5a `coa.add` DEREFERENCES the home",
      "_plb.book(" in COA_SRC)
check("M5b …and no longer rounds the incoming amount",
      not re.search(r"def add\(key, store, amt[^)]*\):\s*\n\s*amt = round\(", COA_SRC))
check("M5c …nor accumulates a store cell itself",
      not re.search(r'L\[key\]\["by_store"\]\[s\] = round\(', COA_SRC))
check("M5d …nor the company-wide cell",
      not re.search(r'L\[key\]\["company_wide"\] = round\(', COA_SRC))
check("M5e `accrue_detail` rounds no grain on the way in",
      not re.search(r'line\["detail"\]\[label\] = round\(', COA_SRC))
# The body of `book` alone — from its `def` to the next top-level `def`, or to the end of the file
# when it is the last one — with its docstring removed, because the docstring NAMES the rounding it
# exists to describe. A `.index()` here would RAISE the day `book` became the last function in its
# module, which is a traceback in place of a verdict; `book` IS the last one now.
if "def book(" in PLB_SRC:
    _bk = PLB_SRC[PLB_SRC.index("def book("):]
    _nxt = _bk.find("\ndef ", 1)
    _bk = _bk if _nxt < 0 else _bk[:_nxt]
    _bk_code = re.sub(r'"""(?:.|\n)*?"""', "", _bk, count=1)
else:
    _bk_code = "round("        # no home at all: the claim fails, it does not raise
check("M5f the home itself rounds nothing — `_scoped` does, where it reads",
      "round(" not in _bk_code, [l for l in _bk_code.split("\n") if "round(" in l])
check("M5g …and `_scoped` still rounds its answer",
      "return _round(amt)" in ENG_SRC)

section("§M6  NOTHING MOVES where the money is already in whole cents")
WHOLE = [("S-1", 100.25), ("S-2", 50.10), ("S-3", 0.05)]
_W = _booked(WHOLE, label="Rent")
check("M6a the consolidated total is unchanged",
      eng._scoped(_W, None, False)[0] == 150.40, eng._scoped(_W, None, False)[0])
check("M6b and the parts still add up to it exactly",
      sum(eng._scoped(_W, {s}, False)[0] for s, _ in WHOLE) == 150.40)
check("M6c an EMPTY line is 0.00, not an error",
      eng._scoped(_blank(), None, True)[0] == 0.0)
check("M6d a line dict gains no new keys — every consumer's shape is untouched",
      _HAS_BOOK and set(_W) == set(CELL_KEYS), sorted(_W))

section("§M7  NEGATIVE CONTROLS — re-enact the defect, and prove each claim can go red")
_old = {}
for _s, _a in ROWS:                 # the accumulator as it stood, in shape
    _a = round(_a, 2)
    _old[_s] = round(_old.get(_s, 0.0) + _a, 2)
check("M7a THE OLD ACCUMULATOR publishes the cent-short figure",
      round(sum(_old.values()), 2) == SUM_OF_ROUNDED, round(sum(_old.values()), 2))
check("M7b …so it disagreed with the money by exactly a cent",
      round(EXACT - round(sum(_old.values()), 2), 2) == 0.01)
_old_split = {}
for _s, _a in SPLIT:
    _a = round(_a, 2)
    _old_split[_s] = round(_old_split.get(_s, 0.0) + _a, 2)
# THE SHARPEST STATEMENT OF THE DEFECT, and it is not that the old rule was always a cent short.
# It is that the old rule's answer DEPENDED ON HOW THE ROWS HAPPENED TO ARRIVE: the same money,
# booked as four rows or as five, gave two different totals. A feed that splits one store's
# commission across two rows one month and not the next moved the published figure with no change in
# the money. The new rule gives one answer to both, which is why §M1d is worth its own check.
check("M7c SAME MONEY, TWO ANSWERS: the old rule's total depended on the row split",
      round(sum(_old.values()), 2) != round(sum(_old_split.values()), 2),
      (round(sum(_old.values()), 2), round(sum(_old_split.values()), 2)))
check("M7c2 …while the home gives ONE answer to both splittings",
      eng._scoped(_booked(ROWS), None, False)[0]
      == eng._scoped(_booked(SPLIT), None, False)[0] == EXACT)
check("M7d M2a CAN GO RED: rounding the amount first turns a third of a cent into nothing",
      round(0.004, 2) == 0.0)
check("M7e M4c CAN GO RED: rounding each grain breaks the identity it asserts",
      round(0.004, 2) + round(0.004, 2) != round(0.008, 2))

print("\n" + "=" * 78)
print("RESULT: %d passed, %d failed" % (P, F))
print("=" * 78)
sys.exit(1 if F else 0)
