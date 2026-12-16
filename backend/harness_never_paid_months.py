"""PROOF — the months the carrier never paid, month 2 to month 7 (index §COMMCALC-133).

DB-FREE. Exercises the REAL rules in `commcalc/never_paid_months.py`.

  A  a month the feed has not reached is NOT a missing month
  B  the window is CONFIG, per org, and a nonsense window cannot silence the report
  C  ★ a claim is NEVER priced 0.00, and an unpriced claim sorts LAST
  D  the check-off: nobody has looked is not a negative answer
  E  ★ "the customer never paid" produces NO claim, with the reason recorded
  F  the owner's own first question — the two lists are disjoint, MEASURED not asserted
  G  the summary can never be read as "nothing is owed"
  H  ★ no rate, no carrier word and no month literal lives in this module
  Z  negative controls

Run: `python3.11 backend/harness_never_paid_months.py`
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app.modules.commcalc import never_paid_months as np         # noqa: E402
from app.modules.commcalc import residual_gap as rg              # noqa: E402

FAIL = []
HERE = os.path.dirname(os.path.abspath(__file__))
SRC = open(os.path.join(HERE, "app", "modules", "commcalc", "never_paid_months.py"),
           encoding="utf-8").read()


def check(name, cond, detail=""):
    if cond:
        print(f"  ok   {name}")
    else:
        print(f"  FAIL {name} {detail}")
        FAIL.append(name)


def line(**kw):
    """The SAME evidence record `residual_gap` decides its verdicts from — one shape, one home."""
    base = {"mdn": "5550001", "imei": "IMEI1", "subscriber_id": "SUB1", "customer_plan": "PLAN",
            "store_address": "A store", "store_code": "S1", "rep": "A rep",
            "residual_months": [], "residual_paid": 0.0, "end_dated": False, "status": "",
            "first_seen": 202601, "last_seen": 202612, "feed_latest": 202612,
            "activation": {"period": 202601, "amount": 25.0}}
    base.update(kw)
    return base


print("A. A MONTH THE FEED HAS NOT REACHED IS NOT A MISSING MONTH")
l = np.months_of_life(line())
check("six months of life are asked about", [m["month_of_life"] for m in l["months"]]
      == [2, 3, 4, 5, 6, 7], l["months"])
check("month of life 2 is the month AFTER the first month", l["months"][0]["period"] == 202602,
      l["months"][0])
check("a feed that reached every month reports them all missing", l["missing_count"] == 6, l)
young = np.months_of_life(line(first_seen=202610, feed_latest=202612))
check("a line activated three months ago has only the reached months missing",
      young["missing_count"] == 2 and young["not_yet_due_count"] == 4, young)
check("a not-yet-due month is NEVER folded into the missing count",
      young["months"][2]["state"] == np.NOT_YET_DUE, young["months"][2])
paid = np.months_of_life(line(residual_months=[202602, 202603]))
check("a month the carrier PAID is paid", paid["paid_count"] == 2 and paid["missing_count"] == 4,
      paid)
check("a line with no start at all claims nothing",
      np.months_of_life(line(first_seen=None, activation={}))["missing_count"] == 0)

print("\nB. THE WINDOW IS CONFIG, PER ORG")
check("the house policy is the owner's own range", np.ladder_window() == (2, 7))
check("a tenant can declare another", np.ladder_window({"month_from": 2, "month_to": 13}) == (2, 13))
check("a reversed window falls back rather than answering for no months",
      np.ladder_window({"month_from": 9, "month_to": 2}) == (2, 7))
check("a typo cannot silence the report",
      np.ladder_window({"month_to": "seven"}) == (2, 7))
wide = np.months_of_life(line(), params={"month_from": 2, "month_to": 3})
check("the declared window is the window measured", len(wide["months"]) == 2, wide)

print("\nC. ★ A CLAIM IS NEVER PRICED 0.00")
flat = np.price_claim(l, resolve=lambda n, p: 7.5)
check("every declared month is priced", flat["amount"] == 45.0 and flat["fully_priced"], flat)
none = np.price_claim(l, resolve=lambda n, p: None)
check("nothing declared -> None, NEVER 0.00", none["amount"] is None, none)
check("...and the reason is in words", none["note"] == np.NOT_PRICED)
check("...and the words say an undeclared rate is not a zero",
      "is not a rate of zero" in np.NOT_PRICED)
part = np.price_claim(l, resolve=lambda n, p: 10.0 if n < 5 else None)
check("a partly declared ladder is priced as far as it is declared",
      part["amount"] == 30.0 and part["unpriced_months"] == [5, 6, 7], part)
check("...and is not called fully priced", part["fully_priced"] is False)
check("a resolver that raises is an absence, not a 500",
      np.price_claim(l, resolve=lambda n, p: 1 / 0)["amount"] is None)

print("\nD. THE CHECK-OFF — NOBODY HAS LOOKED IS NOT A NEGATIVE ANSWER")
v = np.verification_of(None)
check("an absent row reads as unchecked", v["checked"] is False)
check("...with both questions UNKNOWN, not 'no'",
      v["customer_paid"] == np.ANSWER_UNKNOWN and v["qualifies"] == np.ANSWER_UNKNOWN, v)
check("an unrecognised stored answer reads as unknown, never as yes",
      np.verification_of({"qualifies": "probably"})["qualifies"] == np.ANSWER_UNKNOWN)
check("the actor is carried exactly as stored",
      np.verification_of({"checked_by": "uid-1"})["checked_by"] == "uid-1")

print("\nE. ★ A CHECKED LINE THAT DOES NOT QUALIFY IS NOT A CLAIM")
due, why = np.claim_is_due(np.verification_of({"checked": True, "qualifies": "yes"}))
check("checked and qualifying -> claim", due is True and "we qualify" in why, why)
due, why = np.claim_is_due(np.verification_of(
    {"checked": True, "qualifies": "no", "note": "never activated"}))
check("checked and NOT qualifying -> no claim, with the reason", due is False
      and "do not qualify" in why, why)
due, why = np.claim_is_due(np.verification_of(
    {"checked": True, "customer_paid": "no", "qualifies": "unknown"}))
check("the customer never paid -> the carrier owes nothing, and the sentence says so",
      due is False and "did not make the payments" in why, why)
due, why = np.claim_is_due(np.verification_of({"checked": False, "qualifies": "yes"}))
check("a qualification nobody recorded a CHECK for is not a claim", due is False, why)
due, why = np.claim_is_due(np.verification_of({"checked": True}))
check("checked with neither question answered is not a claim either", due is False, why)

print("\nF. THE OWNER'S OWN FIRST QUESTION, MEASURED")
o = np.overlap(["1", "2", "3"], ["4", "5"])
check("disjoint lists are reported disjoint", o["both_count"] == 0 and o["disjoint"] is True, o)
check("...and the sentence says the measurement is made every run",
      "measured on every run" in np.OVERLAP_NOTE)
o2 = np.overlap(["1", "2"], ["2", "3"])
check("an overlap would be COUNTED and NAMED, not assumed away",
      o2["both_count"] == 1 and o2["both"] == ["2"] and o2["disjoint"] is False, o2)
# The structural reason behind the sentence, proved against the real detector rather than asserted.
ev = line(residual_months=[202602], feed_latest=202612)
f, _ = rg.assess([ev], params={"min_months_after": 1})
check("the detector itself can never put one line in both lists",
      len({x["flag_type"] for x in f}) == len(f) == 1, f)

print("\nG. THE SUMMARY CANNOT BE READ AS 'NOTHING IS OWED'")
rows = np.build([line(), line(mdn="5550002", first_seen=202610)],
                verifications={"5550001": {"checked": True, "qualifies": "yes"}},
                resolve=lambda n, p: 7.5)
s = np.summarize(rows)
check("a checked, qualifying line is priced", s["priced_count"] == 1 and s["claim_amount"] == 45.0,
      s)
check("an unchecked line is counted as unchecked, not as nothing owed",
      s["unchecked_count"] == 1 and s["claim_due_count"] == 1, s)
check("★ an unpriced claim sorts LAST, never as a zero",
      rows[0]["claim"]["amount"] == 45.0 and rows[-1]["claim"]["amount"] is None, rows)
check("the not-yet-due months are counted on their own", s["not_yet_due_count"] == 4, s)
check("a report with nothing priced carries the sentence",
      np.summarize(np.build([line()], resolve=None))["not_priced_note"] == np.NOT_PRICED)
check("a line with no missing month is not a row at all",
      np.build([line(residual_months=[202602, 202603, 202604, 202605, 202606, 202607])]) == [])
check("every pertinent detail the owner asked for travels with the row",
      all(k in rows[0] for k in ("mdn", "imei", "subscriber_id", "customer_plan", "store_address",
                                 "store_code", "rep", "activation_period")), sorted(rows[0]))

print("\nH. ★ NO RATE, NO CARRIER WORD, NO MONTH LITERAL IN THIS MODULE")
check("no rate value is spelled here", not any(t in SRC for t in ("25.0", "$25", "7.5", "rate =")))
check("the module imports NOTHING, so the rate home can only arrive as an argument",
      "\nfrom app" not in SRC and "\nimport app" not in SRC and "resolve=resolve" in SRC)
check("no table of this platform is read here", not any(
    t in SRC.split("PURE, stdlib only.")[1] for t in ("client.", ".table(", ".execute()")))
check("no carrier, tenant or product word", not any(
    w in SRC for w in ("Total Wireless", "TW EDGE", "Boost", "LuxeLink", "Vzone")))
check("the month range is a declared policy, not a branch",
      "DEFAULT_LADDER" in SRC and "month_of_life == 7" not in SRC)

print("\nZ. CONTROL — the checks above can go RED")
check("negative control: a tighter window really does drop months",
      np.months_of_life(line(), params={"month_from": 2, "month_to": 2})["missing_count"] == 1)
check("negative control: an unchecked line really does block the claim",
      np.build([line()], resolve=lambda n, p: 7.5)[0]["claim"]["amount"] is None)
check("negative control: the overlap really can be non-zero", np.overlap(["x"], ["x"])["both_count"] == 1)

print(f"\n{'FAILED: ' + ', '.join(FAIL) if FAIL else 'ALL CHECKS PASSED'}")
sys.exit(1 if FAIL else 0)
