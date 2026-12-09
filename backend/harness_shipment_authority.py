#!/usr/bin/env python3
"""PROOF — when the carrier's bill and the till disagree about a day's shipments, which one pays.

THE ORACLE IS THE OWNER'S OWN RULING (the owner, 2026-12-07). Asked which side wins when the weekly
carrier invoice and the till disagree about a day's shipment count, he answered: *"invocie wins"*.
It is what books and what pays.

THE HALF THAT MATTERS IS THE NEGATIVE HALF, and it is why this file is mostly controls. "The invoice
wins" taken literally would, on the one day of live data measured when the ruling was given, pay
NOTHING: the invoice side held zero lines while the till had rung eighteen shipments, because no
invoice had arrived yet. So the authority must tell apart three zeros that look identical:

    the invoice billed NONE of this service on a day it DID cover        -> a real zero, it wins
    no invoice has landed for this day at all                            -> an absence, the till stands
    this carrier does not bill this service at all                       -> not its question, the till stands

A check that only proved "the lower number wins" would pass a build that zeroed every rep's shipment
pay for every day before the first invoice arrived.

  §A  the vocabulary, the default, and a spelling nobody knows
  §B  the three absences above never reduce a count
  §C  the ruling itself: a billed count that is lower wins, and a higher one too
  §D  the per-rep split: proportional, largest remainder, never invented
  §E  the sentence a surface must show beside an adjusted figure
  §F  ONE home — nothing else decides this, and the module reads no clock and no database
  §G  negative controls + RULE TWO
"""
import sys, os, inspect
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__))))

from app.modules.commcalc import shipment_authority as sa

P = F = 0
def ok(cond, label, extra=""):
    global P, F
    if cond:
        P += 1
        print(f"  PASS  {label}")
    else:
        F += 1
        print(f"  FAIL  {label}  {extra}")
def eq(a, b, label):
    ok(a == b, label, f"got {a!r}, wanted {b!r}")

print("\n§A  the vocabulary, the default, and a spelling nobody knows")
eq(sa.resolve(None), sa.AUTHORITY_TILL, "A1: nothing declared reads as the till — today's behaviour")
eq(sa.resolve(""), sa.AUTHORITY_TILL, "A2: blank too")
eq(sa.resolve("  INVOICE "), sa.AUTHORITY_INVOICE, "A3: the ruling's own value, trimmed and folded")
try:
    sa.resolve("carrier")
    ok(False, "A4: an unknown authority is REFUSED, never guessed")
except ValueError:
    ok(True, "A4: an unknown authority is REFUSED, never guessed")
ok(sa.AUTHORITY_DEFAULT == sa.AUTHORITY_TILL, "A5: the default is the till, so an unanswered question moves nobody")
ok(set(sa.AUTHORITIES) == {sa.AUTHORITY_TILL, sa.AUTHORITY_INVOICE}, "A6: two authorities, named")
ok(all(sa.AUTHORITY_LABELS.get(a) for a in sa.AUTHORITIES), "A7: each one has a label a person can read")
ok(sa.invoice_wins(sa.AUTHORITY_INVOICE) and not sa.invoice_wins(None),
   "A8: invoice_wins is the only predicate, and silence is not it")

print("\n§B  the three absences — none of them may reduce a count")
a = sa.payable_count(sa.AUTHORITY_INVOICE, till_count=18, billed_count=0, invoice_landed=False)
eq(a["count"], 18, "B1: NO INVOICE HAS LANDED for the day — the till's 18 stands, it is not zeroed")
eq(a["reason"], sa.REASON_NO_INVOICE_YET, "B2: ...and the reason says the bill has not arrived")
eq(a["adjustment"], 0, "B3: ...and nothing was adjusted")
b = sa.payable_count(sa.AUTHORITY_INVOICE, till_count=7, billed_count=0, invoice_landed=True,
                     carrier_bills=False)
eq(b["count"], 7, "B4: the carrier does not BILL this service — the till's 7 stands")
eq(b["reason"], sa.REASON_NOT_BILLED, "B5: ...and the reason says so, not 'billed fewer'")
c = sa.payable_count(sa.AUTHORITY_TILL, till_count=7, billed_count=2, invoice_landed=True)
eq(c["count"], 7, "B6: the org has NOT declared the invoice — the till answers, even disagreeing")
eq(c["reason"], sa.REASON_TILL_IS_AUTHORITY, "B7: ...and the reason names the declaration, not the data")
d = sa.payable_count(sa.AUTHORITY_INVOICE, till_count=5, billed_count=0, invoice_landed=True)
eq(d["count"], 0, "B8: the invoice DID cover the day and billed none — THAT zero wins")
eq(d["reason"], sa.REASON_INVOICE_LOWER, "B9: ...and it is an adjustment, not an absence")
eq(d["adjustment"], -5, "B10: ...worth five shipments")

print("\n§C  the ruling: the invoice's count is the count")
e = sa.payable_count(sa.AUTHORITY_INVOICE, till_count=7, billed_count=5, invoice_landed=True)
eq(e["count"], 5, "C1: billed fewer than rung — the invoice wins and pay falls")
eq(e["adjustment"], -2, "C2: ...by two")
f = sa.payable_count(sa.AUTHORITY_INVOICE, till_count=5, billed_count=7, invoice_landed=True)
eq(f["count"], 7, "C3: billed MORE than rung — the invoice still wins, which is the ruling taken whole")
eq(f["reason"], sa.REASON_INVOICE_HIGHER, "C4: ...and it is reasoned differently, because it RAISES pay")
g = sa.payable_count(sa.AUTHORITY_INVOICE, till_count=6, billed_count=6, invoice_landed=True)
eq(g["reason"], sa.REASON_AGREE, "C5: agreement is its own reason — not an adjustment of zero")
eq(g["adjustment"], 0, "C6: ...and moves nothing")
ok(all(isinstance(x["count"], int) for x in (a, b, c, d, e, f, g)),
   "C7: every payable count is a whole number of shipments")
ok(all(x["count"] >= 0 for x in (a, b, c, d, e, f, g)), "C8: ...and never negative")

print("\n§D  the per-rep split — proportional, largest remainder, never invented")
split = sa.apportion(5, {"Rana": 4, "Imran": 3})
eq(sum(split.values()), 5, "D1: the split sums to the payable count exactly")
ok(all(isinstance(v, int) for v in split.values()), "D2: ...in whole shipments")
eq(split, {"Rana": 3, "Imran": 2}, "D3: 5 over 4:3 is 3 and 2 — the larger share takes the remainder")
eq(sa.apportion(7, {"Rana": 4, "Imran": 3}), {"Rana": 4, "Imran": 3},
   "D4: an unchanged count returns each rep's own figure untouched")
eq(sa.apportion(0, {"Rana": 4, "Imran": 3}), {"Rana": 0, "Imran": 0},
   "D5: a zeroed day zeroes every rep, and names them all rather than dropping them")
eq(sa.apportion(5, {}), {}, "D6: the till names NO rep — nothing is invented for anybody")
eq(sa.apportion(9, {"Rana": 4, "Imran": 3}), {"Rana": 5, "Imran": 4},
   "D7: a RAISED count is spread the same way, so one rep is not handed the whole increase")
eq(sum(sa.apportion(10, {"A": 1, "B": 1, "C": 1}).values()), 10,
   "D8: an indivisible split still sums exactly — no shipment is lost to rounding")
eq(sa.apportion(2, {"A": 1, "B": 1, "C": 1}), {"A": 1, "B": 1, "C": 0},
   "D9: ...and the tie is broken on the rep's own name, so the answer is stable, not arbitrary")

print("\n§E  the sentence beside the figure")
for case in (a, b, c, d, e, f, g):
    ok(len(case.get("note") or "") > 40, "E1: every verdict carries a sentence a person can act on")
ok("has not" in a["note"] or "not arrived" in a["note"] or "no carrier invoice" in a["note"].lower(),
   "E2: the no-invoice-yet sentence says the bill has not arrived — not that the store shipped nothing")
ok("18" in a["note"], "E3: ...and quotes the till's own figure, which is the one standing")
ok("5" in e["note"] and "7" in e["note"], "E4: an adjusted sentence quotes BOTH sides")
ok(sa.authority_sentence(sa.AUTHORITY_TILL), "E5: the standing declaration has a sentence of its own")
ok(sa.authority_sentence(sa.AUTHORITY_INVOICE) != sa.authority_sentence(sa.AUTHORITY_TILL),
   "E6: ...and the two do not read the same")

print("\n§F  ONE home")
_SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                    "app", "modules", "commcalc", "shipment_authority.py")
_raw = open(_SRC, encoding="utf-8").read()
ok("supabase" not in _raw and ".execute()" not in _raw and ".table(" not in _raw,
   "F1: the home reads no database — it is a policy, applied wherever the money is")
ok("date.today" not in _raw and "datetime.now" not in _raw and "utcnow" not in _raw,
   "F2: ...and no clock, so the same inputs always give the same pay")
ok("invoice_landed" in inspect.signature(sa.payable_count).parameters,
   "F3: whether an invoice LANDED is an input the caller must supply, never guessed from a zero")
ok("carrier_bills" in inspect.signature(sa.payable_count).parameters,
   "F4: ...and so is whether this carrier bills the service at all")
_p = inspect.signature(sa.payable_count).parameters
ok(all(_p[k].kind == _p[k].KEYWORD_ONLY for k in ("till_count", "billed_count", "invoice_landed")),
   "F5: the counts are keyword-only, so the two sides can never be passed the wrong way round")
ok(_p["carrier_bills"].default is True,
   "F6: a service defaults to BILLABLE, so a caller that forgot cannot silently excuse a gap")
ok(_p["invoice_landed"].default is inspect.Parameter.empty,
   "F7: ...but whether an invoice landed has NO default, because every default here would be a lie")

print("\n§G  negative controls + RULE TWO")
try:
    sa.payable_count("invoice", till_count=1, billed_count=1)
    ok(False, "G1: control — omitting invoice_landed must RAISE, not assume")
except TypeError:
    ok(True, "G1: control — omitting invoice_landed must RAISE, not assume")
ok(sa.payable_count(sa.AUTHORITY_INVOICE, till_count=0, billed_count=4, invoice_landed=True)["count"] == 4,
   "G2: control — the till rang nothing and the carrier billed four: the invoice still answers")
ok(sa.payable_count(sa.AUTHORITY_TILL, till_count=0, billed_count=4, invoice_landed=True)["count"] == 0,
   "G3: control — under the till's authority that same day pays nobody, so the switch is real")
_code = "\n".join(l for l in _raw.splitlines() if not l.strip().startswith("#"))
_code = _code.split('"""')
_code = "".join(_code[i] for i in range(0, len(_code), 2))
for _w in ("ups", "logistics", "boost", "7710", "ground_residential", "next_day"):
    ok(_w not in _code.lower(), f"G4.{_w}: RULE TWO — no tenant, carrier or service is named in the CODE")
ok(sa.REASON_NO_INVOICE_YET != sa.REASON_INVOICE_LOWER,
   "G5: control — 'no bill yet' and 'billed fewer' are DIFFERENT reasons, which is the whole design")
ok(len({sa.REASON_TILL_IS_AUTHORITY, sa.REASON_NO_INVOICE_YET, sa.REASON_NOT_BILLED,
        sa.REASON_AGREE, sa.REASON_INVOICE_LOWER, sa.REASON_INVOICE_HIGHER}) == 6,
   "G6: six distinct reasons, so no two situations are reported as one")


print("\n\u00a7H  ruling on a reconciliation's own rows")
_rows = [
    {"day": "2026-11-29", "metric_key": "next_day", "sold_count": 7, "billed_count": 5},
    {"day": "2026-11-29", "metric_key": "two_day", "sold_count": 3, "billed_count": 3},
    {"day": "2026-12-01", "metric_key": "next_day", "sold_count": 18, "billed_count": 0},
]
_cov = sa.days_a_bill_covers([{"charge_date": "2026-11-29"}, {"charge_date": "2026-11-29T00:00:00"},
                              {"charge_date": ""}, {}])
eq(_cov, {"2026-11-29"}, "H1: the days a bill covers are the days its own lines name, deduplicated")
_BILLS = {"next_day", "two_day"}
_out, _sum = sa.rule_on_rows(_rows, sa.AUTHORITY_INVOICE, covered_days=_cov, billable=_BILLS)
eq([r["payable_count"] for r in _out], [5, 3, 18],
   "H2: the covered day is ruled on; the UNCOVERED day's 18 stands rather than being zeroed")
eq([r["payable_reason"] for r in _out],
   [sa.REASON_INVOICE_LOWER, sa.REASON_AGREE, sa.REASON_NO_INVOICE_YET],
   "H3: ...and each row says which of the three it was")
eq(_sum["rows_adjusted"], 1, "H4: one row moved")
eq(_sum["shipments_withheld"], 2, "H5: ...costing two shipments")
eq(_sum["shipments_added"], 0, "H6: ...and adding none")
eq(_sum["payable_count"], 26, "H7: the payable total is the sum of the rows, not re-derived")
ok(all("sold_count" in r and "billed_count" in r for r in _out),
   "H8: both original counts SURVIVE on every row, so nothing is replaced in silence")
ok(_rows[0].get("payable_count") is None,
   "H9: control - the caller's own rows are not mutated; the decorated rows are new dicts")
_out2, _sum2 = sa.rule_on_rows(_rows, None, covered_days=_cov, billable=_BILLS)
eq([r["payable_count"] for r in _out2], [7, 3, 18],
   "H10: control - with NOTHING declared every row pays the till's own figure, so the switch is real")
eq(_sum2["rows_adjusted"], 0, "H11: ...and nothing is reported as adjusted")
eq(sa.rule_on_rows([], sa.AUTHORITY_INVOICE, covered_days=set(), billable=_BILLS)[1]["payable_count"], 0,
   "H12: an empty reconciliation rules on nothing and says zero without raising")
_out3, _sum3 = sa.rule_on_rows(_rows, sa.AUTHORITY_INVOICE, covered_days=_cov, billable=set())
eq([r["payable_count"] for r in _out3], [7, 3, 18],
   "H12b: an EMPTY billable set is UNKNOWN, not 'nothing is billable' — the first bill to land must "
   "not zero every service a tenant counts because no line_map was declared yet")
eq([r["payable_reason"] for r in _out3][0], sa.REASON_NOT_BILLED,
   "H12c: ...and the reason says so rather than claiming the bill was short")
ok("period" in sa.days_a_bill_covers.__doc__ and "conservative" in sa.days_a_bill_covers.__doc__.lower(),
   "H13: the derivation STATES its own limit, because a day the bill covered but billed nothing on "
   "reads here as uncovered")


print("\n\u00a7I  ruling on one store-day: the store's figure and each rep's")
_DEC = {"next_day": {"units": 7, "amount": 140.0, "label": "Next day"},
        "printing": {"units": 10, "amount": 55.0, "label": "Printing"}}
_EMP = {"Rana": {"next_day": {"units": 4, "amount": 80.0}},
        "Imran": {"next_day": {"units": 3, "amount": 60.0}}}
_BILLABLE = {"next_day"}
_d, _e, _t = sa.rule_on_day(_DEC, _EMP, sa.AUTHORITY_INVOICE, billed_counts={"next_day": 5},
                            invoice_landed=True, billable=_BILLABLE)
eq(_d["next_day"]["units"], 5, "I1: the store's shipment count becomes the bill's 5")
eq(_d["printing"]["units"], 10, "I2: a service the carrier does NOT bill is untouched at 10")
eq(_d["next_day"]["amount"], 140.0,
   "I3: the MONEY does not move - the bill says how many packages, not what the store charged")
eq({w: s["next_day"]["units"] for w, s in _e.items()}, {"Rana": 3, "Imran": 2},
   "I4: the 5 is spread over the reps the TILL named, in proportion to what each rang")
eq(_e["Rana"]["next_day"]["amount"], 80.0, "I5: ...and their money is likewise untouched")
eq(_t["shipment_authority_withheld"], 2, "I6: the trail says what it cost")
eq(_t["shipment_authority_rows_adjusted"], 1, "I7: ...on one metric")
eq(_DEC["next_day"]["units"], 7, "I8: control - the caller's own declared map is NOT mutated")
eq(_EMP["Rana"]["next_day"]["units"], 4, "I9: control - nor the caller's per-employee map")
_d2, _e2, _t2 = sa.rule_on_day(_DEC, _EMP, sa.AUTHORITY_INVOICE, billed_counts={},
                               invoice_landed=False, billable=_BILLABLE)
eq(_d2["next_day"]["units"], 7,
   "I10: NO bill covers the day - the till's 7 stands, which is the whole point of the design")
eq(_t2["shipment_authority_rows_adjusted"], 0, "I11: ...and nothing is reported as adjusted")
_d3, _e3, _t3 = sa.rule_on_day(_DEC, _EMP, sa.AUTHORITY_INVOICE, billed_counts={"next_day": 5},
                               invoice_landed=True, billable=set())
eq(_d3["next_day"]["units"], 7,
   "I12: an EMPTY billable set is 'unknown', not 'nothing is billable' - nothing is touched")
_d4, _e4, _t4 = sa.rule_on_day(_DEC, _EMP, None, billed_counts={"next_day": 5},
                               invoice_landed=True, billable=_BILLABLE)
eq(_d4["next_day"]["units"], 7, "I13: control - with nothing declared the till answers, unchanged")
_d5, _e5, _t5 = sa.rule_on_day(_DEC, {}, sa.AUTHORITY_INVOICE, billed_counts={"next_day": 5},
                               invoice_landed=True, billable=_BILLABLE)
eq(_d5["next_day"]["units"], 5,
   "I14: the till named NO rep - the store's figure still follows the bill")
eq(_e5, {}, "I15: ...and no rep is invented to carry it")
_d6, _e6, _t6 = sa.rule_on_day(_DEC, _EMP, sa.AUTHORITY_INVOICE, billed_counts={"next_day": 9},
                               invoice_landed=True, billable=_BILLABLE)
eq({w: s["next_day"]["units"] for w, s in _e6.items()}, {"Rana": 5, "Imran": 4},
   "I16: a RAISED count is spread the same way, so no one rep is handed the whole increase")
eq(_t6["shipment_authority_added"], 2, "I17: ...and the trail says pay ROSE, separately from falling")
ok(len(_t["shipment_authority_note"]) > 60, "I18: the day carries a sentence a person can act on")
ok(any(m["metric_key"] == "next_day" for m in _t["shipment_authority_metrics"]),
   "I19: the trail names each metric it ruled on, so the figure is auditable")
ok(all(k.startswith("shipment_authority") for k in _t),
   "I20: EVERY trail key is prefixed, so merging it into a payout response cannot replace that "
   "response's own `metrics` — which is the collision this caught")

print(f"\n{'='*70}\n  {P} passed / {F} failed\n{'='*70}")
sys.exit(1 if F else 0)
