"""PROOF — THE REGISTER'S DAY-END TENDER COUNT and the cash declared at open (owner ask 2026-12-19:
*"create a cash register open and close process for all stores with tender count at the end of the
day and cash declare at the beginning of the day"*). stdlib only, DB-free.

    python3 harness_pos_register_count.py        (from backend/)

  §A THE VOCABULARY IS THE SHAPE — one row per tender the ORG offers, derived from the §POS-15 one
     home. No tender word is spelled in register_count.py, and `in_drawer` is declared on the
     vocabulary rather than inferred from a key.
  §B `offered` IS REQUIRED — a caller that has not asked the org cannot produce a sheet at all
     (owner directive 2026-10-30: a tenant's vocabulary is never a default).
  §C THE OPENING DECLARATION IS WHAT THE CLOSE IS MEASURED FROM — the float lands on the drawer leg
     and on no other, and the sheet carries it so no reader has to find it elsewhere.
  §D NOT COUNTED IS NOT ZERO — an absent count stays absent, its variance is None, and `counted_all`
     is False. A zero would read as a balanced leg.
  §E MONEY THAT SETTLES LATER IS NOT COUNTED — a sale on account is reported with its day total and
     no count box, so the sheet still SAYS what was rung on it.
  §F AN UNKNOWN TENDER IS REPORTED, NEVER DROPPED — money against a method this org does not offer
     comes back on its own rows; folding it away would make a short drawer look balanced.
  §G REFUSALS ARE SENTENCES WRITTEN ONCE — a negative count is refused, and the close is blocked
     until the drawer itself is counted.
  §H ENDPOINT + RPC WIRING — the close sheet and the close write both dereference this module, the
     endpoints are org-scoped and store-span checked, and the expected figures are computed on the
     SERVER (a client may not assert what the drawer should hold).
  §I CROSS-TENANT — two orgs with different declarations produce different sheets from the same
     payment rows, and neither org's vocabulary can reach the other's sheet.
  Negative controls prove each rule goes red.
"""
import io
import os
import re
import sys

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app.modules.pos import register_count as rc            # noqa: E402
from app.modules.pos import tender_vocabulary as tv         # noqa: E402

_pass = _fail = 0
MODULE = "backend/app/modules/pos/register_count.py"
ROUTER = "backend/app/modules/pos/router.py"
MIGRATION = "database/migrations/1172_pos_register_tender_count.sql"
INDEX = "docs/SYSTEM_DATA_FLOW_INDEX.md"


def check(name, cond, extra=""):
    global _pass, _fail
    if cond:
        _pass += 1
        print(f"  PASS  {name}")
    else:
        _fail += 1
        print(f"  FAIL  {name} {extra}")


def read(rel):
    with io.open(os.path.join(ROOT, rel), encoding="utf-8") as fh:
        return fh.read()


def refuses(fn, *a, **kw):
    try:
        fn(*a, **kw)
        return False
    except Exception:
        return True


# Two orgs that have declared DIFFERENT things. Neither set is written out by hand: each is what the
# §POS-15 one home answers for that org's own settings, which is the point of §I.
HOUSE = tv.offered({})                                              # nothing declared
EXTERNAL = tv.offered({tv.SUSPEND_CARDS_KEY: True, tv.TERMS_ENABLED_KEY: False})

PAYMENTS = [
    {"payment_method": "cash", "amount": 120.00},
    {"payment_method": "cash", "amount": 35.50},
    {"payment_method": "credit_card", "amount": 420.00},
    {"payment_method": "check", "amount": 60.00},
    {"payment_method": "terms", "amount": 250.00},
]
FLOAT = 200.00

print("§A  the vocabulary is the shape")
src = read(MODULE)
check("A1 a sheet has one row per tender the org offers",
      [r["key"] for r in rc.sheet(HOUSE, FLOAT, PAYMENTS)["rows"]] == [t["key"] for t in HOUSE])
check("A2 the two orgs' sheets have different rows, from the same payments",
      [r["key"] for r in rc.sheet(HOUSE, FLOAT, PAYMENTS)["rows"]]
      != [r["key"] for r in rc.sheet(EXTERNAL, FLOAT, PAYMENTS)["rows"]])
check("A3 NO tender key is spelled in register_count.py (RULE TWO / one home §POS-15)",
      not re.search(r"(?i)[\"'](cash|credit_card|debit_card|check|card_external|terms)[\"']", src))
check("A4 `in_drawer` is DECLARED on the vocabulary, not inferred here",
      '"in_drawer"' in read("backend/app/modules/pos/tender_vocabulary.py")
      and sum(1 for t in tv.all_tenders() if t.get("in_drawer")) == 1)
check("A5 the drawer leg is found by asking the vocabulary",
      rc.drawer_keys(HOUSE) == [t["key"] for t in tv.all_tenders() if t.get("in_drawer")])
check("A6 …and it does not IMPORT the vocabulary either — it is HANDED the org's tenders and reads "
      "only the facts declared on them, so it cannot reach a house default even by accident. The "
      "one place that resolves the vocabulary is the router (§H2)",
      "tender_vocabulary" not in src.split('"""', 2)[-1])
check("A7 the only facts it reads off a tender are DECLARED ones",
      set(re.findall(r'\.get\("(\w+)"\)', src)) <= {"settles_now", "in_drawer", "key", "label",
                                                     "icon", "payment_method", "amount", "rows",
                                                     "variance_total"})

print("\n§B  `offered` is required — a tenant's vocabulary is never a default")
check("B1 sheet() refuses when nobody asked the org", refuses(rc.sheet, None, FLOAT, PAYMENTS))
check("B2 expected_legs() refuses the same way", refuses(rc.expected_legs, None, FLOAT, PAYMENTS))
check("B3 no function takes a default for `offered`",
      not re.search(r"def \w+\(\s*offered\s*=", src))
check("B4 an org that offers NOTHING gets an empty sheet, never the house set",
      rc.sheet([], FLOAT, PAYMENTS)["rows"] == []
      and "no tender" in rc.sentence(rc.sheet([], FLOAT, PAYMENTS)))

print("\n§C  the opening declaration is what the close is measured from")
s = rc.sheet(HOUSE, FLOAT, PAYMENTS)
by_key = {r["key"]: r for r in s["rows"]}
drawer = rc.drawer_keys(HOUSE)[0]
check("C1 the float lands on the drawer leg", by_key[drawer]["expected"] == 200.00 + 155.50)
check("C2 and on NO other leg",
      all(r["expected"] == rc.totals_by_method(PAYMENTS).get(r["key"], 0.0)
          for r in s["rows"] if not r["in_drawer"]))
check("C3 the sheet carries the opening declaration it was measured from", s["opening_float"] == 200.00)
check("C4 drawer_expected is the drawer leg and only the drawer leg",
      rc.drawer_expected(HOUSE, FLOAT, PAYMENTS) == 355.50)
check("C5 a register opened with no float still has an honest drawer figure",
      rc.drawer_expected(HOUSE, 0, PAYMENTS) == 155.50)

print("\n§D  not counted is not zero")
part = rc.sheet(HOUSE, FLOAT, PAYMENTS, {drawer: 355.50})
pk = {r["key"]: r for r in part["rows"]}
check("D1 an uncounted leg's counted is None, not 0.0",
      all(pk[t["key"]]["counted"] is None for t in rc.countable(HOUSE) if t["key"] != drawer))
check("D2 an uncounted leg has NO variance", all(pk[t["key"]]["variance"] is None
                                                 for t in rc.countable(HOUSE) if t["key"] != drawer))
check("D3 counted_all is False while a countable leg is uncounted", part["counted_all"] is False)
check("D4 a counted zero is DISTINCT from not counted",
      rc.sheet(HOUSE, 0, [], {drawer: 0})["rows"][0]["counted"] == 0.0
      and rc.sheet(HOUSE, 0, [], {})["rows"][0]["counted"] is None)
full = {t["key"]: rc.expected_legs(HOUSE, FLOAT, PAYMENTS)[t["key"]] for t in rc.countable(HOUSE)}
done = rc.sheet(HOUSE, FLOAT, PAYMENTS, full)
check("D5 counting every countable leg balances and says so",
      done["counted_all"] is True and done["variance_total"] == 0.0
      and rc.sentence(done) == "Counted and balanced.")
check("D6 a short drawer is named short, an over drawer over",
      rc.sheet(HOUSE, FLOAT, PAYMENTS, {**full, drawer: full[drawer] - 20})["rows"][0]["over_short"] == "short"
      and rc.sheet(HOUSE, FLOAT, PAYMENTS, {**full, drawer: full[drawer] + 20})["rows"][0]["over_short"] == "over"
      and "short" in rc.sentence(rc.sheet(HOUSE, FLOAT, PAYMENTS, {**full, drawer: full[drawer] - 20})))

print("\n§E  money that settles later is not counted")
later = [t for t in HOUSE if not t.get("settles_now")]
check("E1 the org's deferred tender is OFFERED on the sheet", later and later[0]["key"] in by_key)
check("E2 it is marked uncountable", by_key[later[0]["key"]]["countable"] is False)
check("E3 its day total is still SHOWN (silence would read as none)",
      by_key[later[0]["key"]]["expected"] == 250.00)
check("E4 it is left out of the expected TOTAL a cashier is counting against",
      s["expected_total"] == 355.50 + 420.00 + 60.00)
check("E5 clean_counts refuses to take a count for it",
      rc.clean_counts({later[0]["key"]: 250.0}, HOUSE) == {})

print("\n§F  an unknown tender is reported, never dropped")
ODD = PAYMENTS + [{"payment_method": "gift_card", "amount": 75.00}, {"amount": 5.00}]
odd = rc.sheet(HOUSE, FLOAT, ODD)
check("F1 money on a method this org does not offer comes back on its own row",
      {r["key"] for r in odd["unrecognised"]} == {"gift_card", ""})
check("F2 with its real amount", {r["key"]: r["taken"] for r in odd["unrecognised"]}["gift_card"] == 75.00)
check("F3 it is NOT folded into the drawer",
      odd["drawer_expected"] == s["drawer_expected"])
check("F4 a payment with no method at all is named, not silently summed away",
      {r["key"]: r["label"] for r in odd["unrecognised"]}[""] == "(no tender recorded)")
check("F5 a tender the ORG switched off mid-day still reports its money",
      [r["key"] for r in rc.sheet(EXTERNAL, FLOAT, PAYMENTS)["unrecognised"]]
      == sorted(k for k in rc.totals_by_method(PAYMENTS) if k not in [t["key"] for t in EXTERNAL]))

print("\n§G  refusals are sentences written once")
check("G1 a negative count is refused", refuses(rc.clean_counts, {drawer: -1}, HOUSE))
check("G2 the refusal is the SAME sentence from blockers()",
      rc.blockers(HOUSE, {drawer: -1}) == ["a counted amount cannot be negative"])
check("G3 a close with the drawer uncounted is blocked",
      rc.blockers(HOUSE, {}) == ["count the cash in the drawer before closing"])
check("G4 counting the drawer is enough by default (the register's long-standing behaviour)",
      rc.blockers(HOUSE, {drawer: 1}) == [])
check("G5 a tenant that asked for a FULL tender count is blocked until every leg is counted",
      len(rc.blockers(HOUSE, {drawer: 1}, require_every_tender=True)) == 1
      and rc.blockers(HOUSE, full, require_every_tender=True) == [])
check("G6 the missing legs are NAMED in the refusal",
      "Credit" in rc.blockers(HOUSE, {drawer: 1}, require_every_tender=True)[0])
check("G7 an unknown key a client sends is dropped from the counts, not stored",
      rc.clean_counts({"gift_card": 10, drawer: 5}, HOUSE) == {drawer: 5.0})

print("\n§H  endpoint + RPC wiring")
router = read(ROUTER)
mig = read(MIGRATION)
sheet_ep = router[router.index('@router.get("/register/close-sheet")'):]
sheet_ep = sheet_ep[:sheet_ep.index("@router.", 10)]
close_ep = router[router.index('@router.post("/register/close")'):]
close_ep = close_ep[:close_ep.index("@router.", 10)]
open_ep = router[router.index('@router.post("/register/open")'):]
open_ep = open_ep[:open_ep.index("@router.", 10)]
drawer_ep = router[router.index('@router.get("/register/drawer-cash")'):]
drawer_ep = drawer_ep[:drawer_ep.index("@router.", 10)]
check("H1 the close sheet dereferences this module", "_rcount." in sheet_ep)
offered_fn = router[router.index("def _register_offered("):]
offered_fn = offered_fn[:offered_fn.index("\n@router.")]
session_fn = router[router.index("def _register_session_row("):]
session_fn = session_fn[:session_fn.index("\ndef _register_payments(")]
check("H2 it asks the ORG's own tender vocabulary, never a literal set",
      "_register_offered(" in sheet_ep
      and "_tender_cfg(" in offered_fn and "_tender.offered(" in offered_fn)
check("H3 it is store-span checked on the SESSION's own store (§POS-21)",
      "_register_session_row(" in sheet_ep
      and "_require_record_store(" in session_fn and "NULL_REFUSE" in session_fn)
check("H4 the close WRITE hands the counts to the RPC, which computes expected",
      '"p_tenders"' in close_ep and "expected" not in close_ep.split("rpc(")[1].split(")")[0])
check("H5 the close write is store-span checked too",
      "_require_record_store(" in close_ep)
check("H6 the drawer-cash read now DEREFERENCES the one home instead of re-deriving it",
      "_rcount.drawer_expected(" in drawer_ep)
check("H7 the open endpoint still records the opening declaration (float + denominations)",
      '"p_float"' in open_ep and '"p_denominations"' in open_ep)
check("H8 the migration adds the per-tender count column, additively and idempotently",
      "ADD COLUMN IF NOT EXISTS closing_tenders" in mig and "-- REVERT:" in mig)
check("H9 the RPC computes each leg's expected figure in the database",
      "closing_tenders" in mig and "sale_payments" in mig and "payment_method" in mig)
check("H10 a migration grants what it touches (house convention)",
      "grant select, insert, update, delete on pos.register_sessions to service_role" in mig.lower())
check("H11 RULE TWO — no carrier / tenant / store name in the module or the migration",
      not re.search(r"(?i)\b(boost|total\s+wireless|luxelink|cellfonz|vzone|verizon|t-?mobile|b-\d{3,})\b",
                    src + mig))
check("H12 the opening float is NOT re-derived at a caller — one home answers the drawer",
      "opening_float" not in drawer_ep.replace('"opening_float"', ""))

print("\n§I  cross-tenant — one org's declaration never reaches another's sheet")
h = rc.sheet(HOUSE, FLOAT, PAYMENTS)
e = rc.sheet(EXTERNAL, FLOAT, PAYMENTS)
check("I1 the org with card processing suspended has no integrated-card leg",
      not any(r["key"] in ("credit_card", "debit_card") for r in e["rows"]))
check("I2 and the house org still has it", any(r["key"] == "credit_card" for r in h["rows"]))
check("I3 the org that switched terms off has no deferred leg at all", rc.deferred(EXTERNAL) == [])
check("I4 each org's drawer leg is its own", rc.drawer_keys(EXTERNAL) == rc.drawer_keys(HOUSE))
check("I5 the same payments produce different expected totals per org",
      h["expected_total"] != e["expected_total"])
check("I6 neither sheet mutated the other org's offered list",
      tv.offered({}) == HOUSE and tv.offered({tv.SUSPEND_CARDS_KEY: True,
                                              tv.TERMS_ENABLED_KEY: False}) == EXTERNAL)

print("\n§J  registered in the index")
index = read(INDEX)
check("J1 the close sheet endpoint is registered", "/pos/register/close-sheet" in index)
check("J2 the one home is registered", "pos/register_count.py" in index)
check("J3 §POS-22 has a report row", "POS-22" in index)
check("J4 the migration is named in the index", "1172" in index)

print("\n§K  negative controls")
check("neg-A3 a module that spelled a tender key would be RED",
      bool(re.search(r"(?i)[\"'](cash|credit_card)[\"']", src + '"cash"')))
check("neg-B1 a sheet() that defaulted `offered` would be RED — it refuses None",
      refuses(rc.sheet, None, 0, []))
_raw = rc.totals_by_method(PAYMENTS)
check("neg-C1 a float added to every leg would be RED — exactly one leg exceeds its own payments",
      sum(1 for r in s["rows"] if r["expected"] != _raw.get(r["key"], 0.0)) == 1)
check("neg-D1 an uncounted leg rendered as 0.00 would be RED",
      part["rows"][1]["counted"] is None)
check("neg-F1 an unknown tender folded into the drawer would be RED",
      odd["drawer_expected"] == 355.50)
check("neg-G3 a close that let an uncounted drawer through would be RED",
      rc.blockers(HOUSE, {}) != [])
check("neg-H4 a close that trusted a client-sent expected figure would be RED",
      "p_expected" not in close_ep and "closing_expected" not in close_ep)

print(f"\n{_pass} passed, {_fail} failed")
if _fail:
    sys.exit(1)
print("OK — one count row per tender the ORG offers, the opening declaration on the drawer leg and "
      "no other, uncounted distinct from zero, an unknown tender reported rather than dropped, and "
      "every expected figure computed on the server.")
