"""PROOF — what the carrier paid for a product, beside what we sold of it (index §COMMCALC-133).

DB-FREE. Exercises the REAL rules in `commcalc/product_pay_vs_event.py` over fixtures that mirror the
LIVE feed shape measured on 2026-12-16, including the two defects that shape carries.

  A  the declaration decides everything, and an org that declared nothing is TOLD so
  B  the money is summed through the platform's one sign home, and PAID means paid
  C  ★ NO column name, no carrier word and no sign multiplication lives in this module
  D  the ladder comes out as its own months, because that is where the multi-month money is
  E  ★ a sale line that carries money is REPORTED and never netted into what the carrier paid
  F  period grain, and nothing that could be read as a per-line settlement
  G  a PROPOSED mapping classifies nothing
  Z  negative controls — every check above can go red

Run: `python3.11 backend/harness_product_pay_vs_event.py`
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app.modules.commcalc import product_pay_vs_event as pv      # noqa: E402
from app.modules.commcalc import commission_ledger as ledger     # noqa: E402

FAIL = []
HERE = os.path.dirname(os.path.abspath(__file__))
SRC = open(os.path.join(HERE, "app", "modules", "commcalc", "product_pay_vs_event.py"),
           encoding="utf-8").read()


def check(name, cond, detail=""):
    if cond:
        print(f"  ok   {name}")
    else:
        print(f"  FAIL {name} {detail}")
        FAIL.append(name)


# The fixture is one TENANT'S OWN declaration, spelled as that tenant spells it — a fixture is data
# about a feed, not a vocabulary this module may hold (CLAUDE.md, the four non-attributions rule's
# sibling: fixture data is data).
PK = "upgrade"
CLASSES = [
    {"class_key": "upgrade_event", "label": "Upgrades sold", "product_key": PK,
     "component_role": "event", "sort_order": 10},
    {"class_key": "upgrade_commission", "label": "Upgrade commission", "product_key": PK,
     "component_role": "payment", "sort_order": 20},
    {"class_key": "upgrade_fee", "label": "Processing fee", "product_key": PK,
     "component_role": "payment", "sort_order": 30},
    {"class_key": "upgrade_ladder", "label": "Financing ladder", "product_key": PK,
     "component_role": "payment", "sort_order": 40},
    # Declared for ANOTHER product — must never be read by an upgrade run.
    {"class_key": "activation_commission", "label": "Activation commission", "product_key": "phone",
     "component_role": "payment", "sort_order": 50},
    # Declared with no product and no role at all — the shape every pre-existing row has.
    {"class_key": "commission", "label": "Commission", "sort_order": 60},
]
MAPS = [
    {"product_name": "A Device Upgrade", "product_class": "upgrade_event", "status": "confirmed"},
    {"product_name": "An Upgrade Commission", "product_class": "upgrade_commission",
     "status": "confirmed"},
    {"product_name": "An Upgrade Processing Fee", "product_class": "upgrade_fee",
     "status": "confirmed"},
    {"product_name": "A Ladder SPF Month 1", "product_class": "upgrade_ladder",
     "status": "confirmed", "ladder_month": 1},
    {"product_name": "A Ladder SPF Month 2", "product_class": "upgrade_ladder",
     "status": "confirmed", "ladder_month": 2},
    {"product_name": "A Ladder SPF", "product_class": "upgrade_ladder", "status": "confirmed"},
    {"product_name": "Another Product Commission", "product_class": "activation_commission",
     "status": "confirmed"},
    {"product_name": "An Unconfirmed Upgrade Line", "product_class": "upgrade_commission",
     "status": "proposed"},
    {"product_name": "A Line Nobody Classified", "product_class": "", "status": "confirmed"},
]
F = {"name_field": "product_name", "amount_field": "retail_cost", "period_field": "period"}


def row(name, amount, period="2026-05"):
    return {"product_name": name, "retail_cost": amount, "period": period}


ROWS = [
    row("A Device Upgrade", 0.0), row("A Device Upgrade", 0.0), row("A Device Upgrade", 0.0),
    row("A Device Upgrade", 13.0),                     # the live defect: money on a SALE line
    row("An Upgrade Commission", -25.0), row("An Upgrade Commission", -25.0),
    row("An Upgrade Processing Fee", -25.0),
    row("A Ladder SPF Month 1", -31.12), row("A Ladder SPF Month 2", -15.85),
    row("A Ladder SPF", -21.25),
    row("Another Product Commission", -99.0),          # another product — must not be counted
    row("A Line Nobody Classified", -77.0),            # undeclared — must not be counted
    row("An Unconfirmed Upgrade Line", -55.0),         # proposed — must not be counted
    row("A Device Upgrade", 0.0, "2026-06"), row("An Upgrade Commission", -25.0, "2026-06"),
]

print("A. THE DECLARATION DECIDES EVERYTHING")
V = pv.declared_vocabulary(CLASSES, MAPS, product_key=PK)
check("only the classes declared for THIS product are read", V["declared_classes"] == 4,
      V["declared_classes"])
check("the sale lines and the payment lines are separate", len(V["events"]) == 1
      and len(V["payments"]) == 5, (V["events"], V["payments"]))
check("another product's declaration never leaks in",
      "Another Product Commission" not in V["payments"], V["payments"])
check("a class with no product and no role declares nothing and is simply not read",
      all(e["class_key"] != "commission" for e in V["payments"].values()))
try:
    pv.declared_vocabulary(CLASSES, MAPS, product_key="")
    check("product_key is REQUIRED, with no house default behind it", False)
except ValueError as e:
    check("product_key is REQUIRED, with no house default behind it", "required" in str(e))
try:
    pv.build(ROWS, None, **F)
    check("the vocabulary is a REQUIRED argument", False)
except ValueError as e:
    check("the vocabulary is a REQUIRED argument", "required" in str(e))
EMPTY = pv.declared_vocabulary([], [], product_key=PK)
R0 = pv.build(ROWS, EMPTY, **F)
check("an org that declared nothing gets NO periods...", R0["periods"] == [])
check("...and is told so in words, never a zero",
      R0["answers"] is False and R0["notice"] == pv.NOTHING_DECLARED)
check("...and the words do not read as 'the carrier paid nothing'",
      "NOT the same as the carrier paying nothing" in pv.NOTHING_DECLARED)
HALF = pv.declared_vocabulary(
    [c for c in CLASSES if c.get("component_role") != "event"], MAPS, product_key=PK)
check("half a declaration is named as half an answer", HALF["notice"] == pv.HALF_DECLARED)

print("\nB. THE MONEY, THROUGH THE ONE SIGN HOME")
R = pv.build(ROWS, V, **F)
may = next(p for p in R["periods"] if p["period"] == "2026-05")
check("a feed whose payouts are negative reads as money EARNED",
      may["paid_total"] == 143.22, may["paid_total"])
check("the figure is exactly what the one home returns",
      may["paid_total"] == round(sum(
          ledger.signed_amount(r["retail_cost"], ledger.DEFAULT_CONVENTION)
          for r in ROWS if r["period"] == "2026-05"
          and r["product_name"] in V["payments"]), 2))
other = pv.build(ROWS, V, convention={"payout_sign": 1, "reversal_handling": "signed"}, **F)
check("a tenant that declares the other convention gets the other sign",
      other["periods"][0]["paid_total"] == -143.22, other["periods"][0]["paid_total"])
check("an undeclared product name is never counted",
      may["paid_total"] != 143.22 + 77.0)

print("\nC. ★ NO COLUMN NAME, NO CARRIER WORD, NO SIGN MULTIPLICATION IN THIS MODULE")
# THE FEED's columns are ARGUMENTS and may never be spelled here. The DECLARATION TABLE's own
# columns (product_name, product_class, ladder_month, component_role) ARE read by name — reading a
# declaration's own key is what a dereference IS, and the alternative is a second copy of it.
for needle in ("retail_cost", "merchant_discount", "merchant_invoice", "raw_ma_daily_tx",
               "tx_date", "account_name", "order_type"):
    check(f"no FEED column literal: {needle!r}", needle not in SRC)
check("the declaration's own keys ARE dereferenced by name",
      all(k in SRC for k in ("product_class", "component_role", "ladder_month")))
check("no sign multiplication of its own", "* -1" not in SRC and "-1 *" not in SRC
      and "payout_sign]" not in SRC)
check("the sign comes from the one home", "signed_amount" in SRC)
check("no carrier, product or tenant word", not any(
    w in SRC for w in ("Total Wireless", "TW EDGE", "Boost", "VidaPay", "LuxeLink", "Edge Upgrade")))

print("\nD. THE LADDER IS ITS OWN MONTHS")
check("the declared ladder months are published", V["ladder_months"] == [1, 2], V["ladder_months"])
check("each ladder month is its own figure",
      [l["month"] for l in may["ladder"]] == [1, 2], may["ladder"])
check("the ladder months carry their own money",
      [l["amount"] for l in may["ladder"]] == [31.12, 15.85], may["ladder"])
check("a ladder family line with NO declared month is a reported gap, not an invented month",
      R["totals"]["ladder_gap_amount"] == 21.25 and R["totals"]["ladder_gap_rows"] == 1,
      R["totals"])
check("a family that is not a ladder at all raises no gap",
      V["ladder_families"] == ["upgrade_ladder"], V["ladder_families"])
check("the families are the tenant's own classes, in its own order",
      [f["family"] for f in R["families"]]
      == ["upgrade_commission", "upgrade_fee", "upgrade_ladder"], R["families"])

print("\nE. ★ MONEY ON A SALE LINE IS REPORTED, NEVER NETTED")
check("a sale line's own money is counted separately", may["event_charges"] == -13.0,
      may["event_charges"])
check("...and is NOT in what the carrier paid", may["paid_total"] == 143.22)
check("...and the sale is still counted as a sale", may["events"] == 4, may["events"])
note = pv.event_charge_note(R["totals"])
check("...and the condition is stated in words", "is NOT counted as what the carrier paid" in note,
      note)
check("...with no words when it does not happen",
      pv.event_charge_note({"event_charge_rows": 0}) == "")

print("\nF. PERIOD GRAIN, AND NOTHING THAT LOOKS LIKE A SETTLEMENT")
check("one row per period", [p["period"] for p in R["periods"]] == ["2026-05", "2026-06"])
check("no per-line key reaches the output", not any(
    k in R["periods"][0] for k in ("order_number", "mdn", "imei", "line_key")),
      sorted(R["periods"][0]))
check("the grain is stated on the surface, in a manager's words",
      "never as a per-sale settlement" in R["grain_note"])
# A FEED THAT SPELLS A MONTH IN WORDS IS ORDERED BY THE ONE HOME, PASSED IN. A plain string sort puts
# April after August, and a second month-name table in this module is the copied fact this house bans.
from app.modules.commcalc import device_history as _dh   # noqa: E402
_worded = [row("A Device Upgrade", 0.0, "August 2026"), row("A Device Upgrade", 0.0, "April 2026")]
check("a worded month sorts chronologically when the one home is handed in",
      [p["period"] for p in pv.build(_worded, V, period_key=_dh.period_sort_key, **F)["periods"]]
      == ["April 2026", "August 2026"])
import re as _re  # noqa: E402
_body = _re.sub(r'(?s)""".*?"""', "", SRC)   # code only: docstrings are prose, not a table
check("...and this module keeps no month-name table of its own",
      not any(m in _body for m in ("January", "April", "August", "_MONTHS", "strftime")))
check("paid-per-sale is None when nothing was sold, never 0.00",
      pv.build([row("An Upgrade Commission", -25.0)], V, **F)["periods"][0]["paid_per_event"] is None)

print("\nG. A PROPOSAL CLASSIFIES NOTHING")
check("a proposed mapping is not read", V["proposed_names"] == 1, V["proposed_names"])
LOOSE = pv.declared_vocabulary(CLASSES, MAPS, product_key=PK, confirmed_only=False)
check("...unless the caller explicitly asks for proposals",
      "An Unconfirmed Upgrade Line" in LOOSE["payments"])

print("\nZ. CONTROL — the checks above can go RED")
check("negative control: a changed declaration changes the answer",
      pv.build(ROWS, pv.declared_vocabulary(
          [c for c in CLASSES if c["class_key"] != "upgrade_ladder"], MAPS,
          product_key=PK), **F)["periods"][0]["paid_total"] == 75.0)
check("negative control: matching is EXACT, so a near-miss name is not counted",
      pv.build([row("an upgrade commission", -25.0)], V, **F)["periods"] == [])
check("negative control: the empty vocabulary really does suppress", R0["totals"]["events"] == 0)

print(f"\n{'FAILED: ' + ', '.join(FAIL) if FAIL else 'ALL CHECKS PASSED'}")
sys.exit(1 if FAIL else 0)
