"""PROOF + LOCK — what each store RECEIVED, and why its filters answered nothing (index §COMMCALC-138).

OWNER REPORT 2026-12-20, verbatim: *"Commission received module over M1-M12 , the store filters pr
market filters are not populating , it seems it shows the commission as a whole for the month , i need
a reporting per store of much we ahve received,"*

THREE DEFECTS, EACH MEASURED LIVE BEFORE IT WAS FIXED, each reproduced here as a regression:

  1. A STORE PICK SELECTED NOTHING. `/core/filter-options` offers the ROSTER spelling of a store
     ("1 S 60th St, Philadelphia, PA 19139"); the report's rows are keyed on CANONICAL store identity
     ("1 S 60th street"), and `_leg_passes` compared the two letter-for-letter. Measured 2026-12-20 on
     the house org: that pick matched 0 of 31 index entries, so the WHOLE report emptied — which an
     operator reads as "this store earned nothing". The market filter worked, which is exactly why
     this hid.

  2. MASTER-AGENT MONEY WAS EXCLUDED UNDER ANY FILTER, ON A RETIRED CLAIM. The endpoint stated that
     VidaPay/master-agent money "carries no store address, so it is company-wide". That stopped being
     true on 2026-10-15 (§COMMCALC-12), when the leg trend learned to read the processor account ->
     store index (mig 314). Its SIBLING here was never wired, so for the tenant whose commission is
     100% master-agent money EVERY filter returned $0.00 — measured. One caller of a missing fact
     fixed and its sibling not is the patchwork the house rules forbid, so the read now lives in ONE
     module both endpoints dereference.

  3. THERE WAS NO STORE GRAIN AT ALL — the owner's actual ask. It is now a PIVOT of this report's own
     money through `commission_leg_store_trend`, the module that already pivots the leg trend, so
     Σ(per-store) ties to the company figure to the cent and says so per month.

WHAT THIS PROGRAM PROVES (A–H) AND LOCKS (L):
  A. A pick in ANY declared spelling selects, and a pick that binds nothing narrows to NOTHING and
     is NAMED — never widened to the company, never silently empty.
  B. Grouping master-agent money per store and bucketing it is the SAME money as bucketing the
     per-period roll-up: the component sums are linear, so the grain is strictly finer.
  C. An account the org's index cannot place keeps its own row; an org that declares no index
     identifies NOTHING and never borrows another tenant's answer (directive 2026-10-30).
  D. The daily-transaction grain reads the org's OWN residual order type and sign — config, never
     code — and names the overlap between the two "residual" readings rather than picking one.
  E. Σ(per-store cells) == the group total, per period and per rung; the per-stream matrix re-sums
     to each stream's own total. The store axis is a SHAPE of this report, not a second derivation.
  F. The rung columns come from the DATA (`commission_legs.months_present`): an M7 is a column the
     day it arrives and nothing counts to 6 or 12.
  G. The declared-category ruling is the one home's: a tenant whose own declaration names commission
     money in its own words is not read as $0.00 by a literal compare.
  H. RULE TWO — no carrier, tenant or product name in a branch in the new module.
  M. THE SIBLING, measured and fixed on 2026-12-20 (§COMMCALC-138b): /commcalc/carrier-vs-pay kept
     a private letter-for-letter store fold over its own `.split(',')` — the identical defect, named
     by §COMMCALC-138 and deliberately left for its own measurement. Taken live, November 2026: of
     the 25 stores the house org's rows name a picker option reached THREE; on the other tenant 4 of
     17. It now dereferences the same parse, the same resolution and the same predicate.
  N. AND A PICK IS NEVER NARROWED EITHER — found by M's endpoint test. "Whole value first, list only
     when the whole value binds nothing" cannot widen a selection and CAN narrow one: a resolver
     places a string by its leading street number too, so "1 S 60th street,103 Fulton Ave" bound ONE
     store and the second was dropped in silence, on every caller of the one home. Measured on the
     live breakout: $1,661.30 shown for a pick worth $3,366.20. The rule is now "whichever reading
     identifies more of this org's own stores wins, the whole value winning a tie".
  L. THE LOCK, with a negative control for every check: the build FAILS if `_leg_passes` goes back to
     comparing a raw pick, if a call site stops passing the resolved keys, if a SECOND copy of the
     master-agent per-store read appears, if either endpoint stops dereferencing the one home, or if
     the house's own spelling of a declared category comes back as a literal.

PURE / DB-FREE: imports the pure modules and runs them over literal rows, and reads the router's
SOURCE as text. No DB, no network, no clock.
Run: python3.11 harness_commission_received_store_axis.py
"""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from app.modules.account import store_identity as SI                      # noqa: E402
from app.modules.commcalc import commission_legs as LEGS                  # noqa: E402
from app.modules.commcalc import commission_received as CR                # noqa: E402
from app.modules.commcalc import commission_leg_store_trend as PIVOT      # noqa: E402
from app.modules.commcalc import ma_store_money as MASM                   # noqa: E402

FAILS = []


def eq(name, got, want):
    if got == want:
        print(f"  ok   {name}")
    else:
        FAILS.append(name)
        print(f"  FAIL {name}: got {got!r}, want {want!r}")


def check(name, cond, why=""):
    if cond:
        print(f"  ok   {name}")
    else:
        FAILS.append(name)
        print(f"  FAIL {name}{(' — ' + why) if why else ''}")


ROUTER = open(os.path.join(HERE, "app/modules/commcalc/router.py")).read()
RECEIVED = open(os.path.join(HERE, "app/modules/commcalc/commission_received.py")).read()
MASM_SRC = open(os.path.join(HERE, "app/modules/commcalc/ma_store_money.py")).read()

# The RULE-FIVE predicate, lifted out of the router by name so the proof runs the REAL function
# rather than a copy of it (the §58.10 trap: a lock that only asks whether the module mentions a fold).
_ns = {}
_m = re.search(r"\ndef _leg_passes\(.*?\n(?=\n\ndef )", ROUTER, re.S)
exec(_m.group(0), _ns)                                                    # noqa: S102 - our own source
leg_passes = _ns["_leg_passes"]


# ── A. A STORE PICK IN ANY DECLARED SPELLING SELECTS ─────────────────────────────────────────────
print("A. the pick and the row key in ONE key space")
#: One physical store, three spellings: the roster's (what the picker offers), the feed's (what the
#: rows are keyed on) and the carrier's code. This is the live house-org shape, measured 2026-12-20.
ROSTER = "1 S 60th St, Philadelphia, PA 19139"
CANON = "1 S 60th street"
CODE = "B-60TH"
_resolve = lambda s: {ROSTER: CANON, CANON: CANON, CODE: CANON}.get(str(s).strip(), s)  # noqa: E731
IDX = {CANON: {"store": CANON, "store_code": CODE, "market": "PA"},
       "103 Fulton Ave": {"store": "103 Fulton Ave", "store_code": "B-103", "market": "LI"}}

eq("A1 the roster spelling resolves to the canonical key",
   SI.pick_keys(_resolve, [ROSTER]), [CANON])
eq("A2 a carrier code resolves to the same store", SI.pick_keys(_resolve, [CODE]), [CANON])
eq("A3 picks are deduped and order-preserving, blanks dropped",
   SI.pick_keys(_resolve, [ROSTER, "", CODE, "103 Fulton Ave"]), [CANON, "103 Fulton Ave"])

# THE REGRESSION for defect 1, run through the REAL predicate.
_keys = set(SI.pick_keys(_resolve, [ROSTER]))
# THE DEFECT, in two halves: the RESOLVED pick selects (A4) and the RAW pick — which is what the
# endpoint handed this predicate before — selects NOTHING (L14). Neither half alone states it, and
# the endpoint-level regression is `tests/integration/test_commission_received_store_axis.py`,
# because a stamping is only proven through the real handler (§58.10).
check("A4 the RESOLVED pick selects the row the feed keyed its own way",
      leg_passes(IDX[CANON], set(), _keys),
      "measured live: 0 of 31 index entries matched the only spelling the picker offers")
check("A5 ... and it does not select another store",
      not leg_passes(IDX["103 Fulton Ave"], set(), _keys))
check("A6 no filter still passes everything", leg_passes(IDX[CANON], set(), set()))
check("A7 unmapped money is not claimed for a picked store", not leg_passes(None, set(), _keys))
check("A8 the market filter is untouched", leg_passes(IDX[CANON], {"PA"}, set())
      and not leg_passes(IDX[CANON], {"LI"}, set()))

# A pick that binds nothing: reported, and it narrows to nothing rather than widening.
_ev = SI.picks_bound(_resolve, ["9999 Nowhere Rd"], index=IDX,
                     codes=[e["store_code"] for e in IDX.values()])
eq("A9 a pick that binds no declared store is NAMED", _ev["unbound"], ["9999 Nowhere Rd"])
eq("A10 ... and binds nothing", _ev["bound"], [])
check("A11 ... and selects no row", not leg_passes(IDX[CANON], set(), set(_ev["keys"])),
      "an unbound pick must empty the report, never widen it to the company")
eq("A12 a pick that DOES bind is said to bind",
   SI.picks_bound(_resolve, [ROSTER], index=IDX)["bound"], [CANON])


# ── B/C. MASTER-AGENT MONEY, PER STORE, WITHOUT MOVING A DOLLAR ──────────────────────────────────
print("\nB. the master-agent store grain is a finer grain, not different money")
COMPONENTS = ["spiff_m1", "spiff_m2", "spiff_m3", "rebate"]
PKEY = {"2026-09": "September 2026", "September 2026": "September 2026",
        "2026-10": "October 2026", "October 2026": "October 2026"}
MA_RAW = [
    {"period": "2026-09", "merchant_account_id": "170075", "spiff_m1": 100.0, "spiff_m2": 10.0,
     "spiff_m3": 0.0, "rebate": 5.0},
    {"period": "2026-09", "merchant_account_id": "170082", "spiff_m1": 50.0, "spiff_m2": 0.0,
     "spiff_m3": 7.5, "rebate": 1.25},
    {"period": "September 2026", "merchant_account_id": "170075", "spiff_m1": 25.0, "spiff_m2": 0.0,
     "spiff_m3": 0.0, "rebate": 0.0},
    # an account the org's index does not know — money that must stay visible on its own row
    {"period": "2026-09", "merchant_account_id": "999999", "spiff_m1": 9.0, "spiff_m2": 0.0,
     "spiff_m3": 0.0, "rebate": 0.0},
    {"period": "2026-10", "merchant_account_id": "170082", "spiff_m1": 200.0, "spiff_m2": 20.0,
     "spiff_m3": 0.0, "rebate": 0.0},
]
MA_INDEX = {"170075": "2414 W Cermak Rd", "170082": "3735 W 26th St"}
store_of = MASM.store_of_index(MA_INDEX)
grouped = MASM.group_commission(MA_RAW, PKEY, "merchant_account_id", store_of, COMPONENTS)

legcls = LEGS.default_classifier()


def buckets(rows, comps):
    out = {"m1": 0.0, "trailing": 0.0, "unsplit": 0.0}
    for r in rows:
        res = legcls.ma(r, comps)
        for k in out:
            out[k] = round(out[k] + res["buckets"][k], 2)
    return out


# the per-PERIOD roll-up the database would have produced, for the same window
per_period = {}
for r in MA_RAW:
    lab = PKEY[r["period"]]
    g = per_period.setdefault(lab, {"period": lab})
    for c in COMPONENTS:
        g[c] = round(g.get(c, 0.0) + r[c], 2)
eq("B1 bucketing per store sums to bucketing per period (the whole linearity claim)",
   buckets(grouped, COMPONENTS), buckets(list(per_period.values()), COMPONENTS))
check("B2 the grain really is finer", len(grouped) > len(per_period),
      f"{len(grouped)} (period, store) rows out of {len(per_period)} periods")

print("\nC. an account nobody declared is its own row, and nothing is borrowed")
_miss = [r for r in grouped if r["store"] == MASM.MISS_KEY]
eq("C1 the unknown account keeps the honest miss key", len(_miss), 1)
eq("C2 ... carrying its own money", _miss[0]["spiff_m1"], 9.0)
check("C3 ... and it is not spread over the stores",
      sum(r["spiff_m1"] for r in grouped if r["store"]) == 375.0)
_none = MASM.group_commission(MA_RAW, PKEY, "merchant_account_id",
                              MASM.store_of_index(None), COMPONENTS)
check("C4 an org that declares no account index identifies NOTHING",
      {r["store"] for r in _none} == {MASM.MISS_KEY},
      "nothing declared means nothing identified — never another tenant's vocabulary")
check("C5 ... and still loses no money",
      round(sum(r["spiff_m1"] for r in _none), 2) == 384.0)
_other = MASM.group_commission(MA_RAW, PKEY, "merchant_account_id",
                               MASM.store_of_index({"170075": "SOMEONE ELSE'S STORE"}), COMPONENTS)
check("C6 one tenant's index cannot name another tenant's account",
      {r["store"] for r in _other} == {"SOMEONE ELSE'S STORE", MASM.MISS_KEY})

print("\nD. the daily-transaction grain is the ORG's own order type and sign")
TX_RAW = [
    {"period": "2026-09", "account_id": "170075", "order_type": "Postpaid Residual Order",
     "merchant_discount": 2.0, "retail_cost": -30.0},
    {"period": "2026-09", "account_id": "170075", "order_type": "Postpaid Branded MarketPlace",
     "merchant_discount": 3.0, "retail_cost": -500.0},
    {"period": "2026-09", "account_id": "170082", "order_type": "HOUSE RESIDUAL PLAN",
     "merchant_discount": 1.0, "retail_cost": -10.0},
]
_tx = {r["store"]: r for r in MASM.group_tx(TX_RAW, PKEY, "account_id", store_of,
                                            "Postpaid Residual Order", -1.0)}
eq("D1 airtime margin counts every row", _tx["2414 W Cermak Rd"]["airtime_all"], 5.0)
eq("D2 the overlap between the two residual readings is NAMED, not chosen",
   _tx["2414 W Cermak Rd"]["airtime_residual_orders"], 2.0)
eq("D3 the configured sign is applied", _tx["2414 W Cermak Rd"]["residual_orders"], 30.0)
_tx2 = {r["store"]: r for r in MASM.group_tx(TX_RAW, PKEY, "account_id", store_of,
                                             "HOUSE RESIDUAL PLAN", -1.0)}
eq("D4 ANOTHER org's declared order type selects that org's rows",
   _tx2["3735 W 26th St"]["residual_orders"], 10.0)
eq("D5 ... and not the first org's", _tx2["2414 W Cermak Rd"]["residual_orders"], 0.0)
check("D6 no order type and no sign is spelled in the module",
      "Postpaid" not in MASM_SRC.split('"""', 2)[2],
      "the residual order type is config; only the docstring may name it as provenance")


# ── E/F/G. THE STORE AXIS IS A SHAPE OF THIS REPORT ──────────────────────────────────────────────
print("\nE. Sum(per-store) == the company figure, per period and per rung")
PERIODS = ["September 2026", "October 2026"]
LABEL_ROWS = [
    {"source": "payment_detail", "period": "September 2026", "store_num": CANON,
     "label": "New Activation Bounty - Month 1", "category": "Commission", "amount": 400.0, "n": 4},
    {"source": "payment_detail", "period": "September 2026", "store_num": "103 Fulton Ave",
     "label": "New Activation Bounty - Month 3", "category": "Commission", "amount": 60.0, "n": 2},
    {"source": "payment_detail", "period": "October 2026", "store_num": CANON,
     "label": "New Activation Bounty - Month 1", "category": "Commission", "amount": 300.0, "n": 3},
    # a row whose store matched nothing: its own key, never spread
    {"source": "payment_detail", "period": "October 2026", "store_num": "",
     "label": "New Activation Bounty - Month 2", "category": "Commission", "amount": 11.0, "n": 1},
    {"source": "comp_report", "period": "September 2026", "store_num": CANON,
     "label": "Comp Commission - Month 1", "category": "Commission", "amount": 70.0, "n": 1},
]
MI_ROWS = [{"period": "September 2026", "salesforce_id": "SF1", "leg_month": 2, "mi": 20.0,
            "atu": 5.0, "n": 2},
           {"period": "October 2026", "salesforce_id": "SF2", "leg_month": 7, "mi": 35.0,
            "atu": 0.0, "n": 1}]
SFID_STORE = {"SF1": CANON, "SF2": "103 Fulton Ave"}
TX_ROWS = [{"period": "September 2026", "store": CANON, "airtime_all": 12.0,
            "airtime_residual_orders": 2.0, "residual_orders": 30.0, "n": 3, "n_residual": 1}]

built = CR.build_breakout(
    PERIODS, legcls, label_rows=LABEL_ROWS, ma_rows=[], mi_rows=MI_ROWS, tx_rows=TX_ROWS,
    components=COMPONENTS, period_key={p: p for p in PERIODS},
    comp_is_commission=lambda _l: True,
    pay_is_commission=lambda c: str(c or "").strip() == "Commission",
    store_of_sfid=lambda sf: SFID_STORE.get(sf, ""), by_store=True)

series = built["by_store_series"]
check("E1 a series is produced per GROUP, never one grand total over all of them",
      set(series) == {"commission", "comp", "residual"},
      "Comprehensive Comp is reported beside the commission total and never added into it")
for g, rows in series.items():
    gt = next(x for x in built["groups"] if x["group"] == g)
    for row in rows:
        shown = round(sum(c["total"] for c in row["by_store"].values()), 2)
        eq(f"E2 {g} {row['period']}: the stores re-sum to the group's own period figure",
           shown, gt["by_period"][row["period"]])
    eq(f"E3 {g}: and over the window",
       round(sum(sum(c["total"] for c in r["by_store"].values()) for r in rows), 2), gt["total"])

# the pivot the router hands this series to, run for real
rows, ladder_keys = PIVOT.pivot(PERIODS, series["commission"], IDX, [])
totals = PIVOT.totals_row(PERIODS, rows, ladder_keys, [])
ties = PIVOT.ties_to(PERIODS, totals, series["commission"])
check("E4 every month ties", all(v["ok"] for v in ties.values()))
eq("E5 money that matched no store is its own row, and it sorts last",
   [r["unattributed"] for r in rows], [False, False, True])
eq("E6 the unattributed row carries its own money",
   next(r for r in rows if r["unattributed"])["total"], 11.0)
eq("E7 a store the index names is named", rows[0]["store"], CANON)
eq("E8 ... with its market", rows[0]["market"], "PA")

print("\nF. the rung columns come from the DATA")
eq("F1 the rungs are the rungs the feed carried", sorted(ladder_keys), ["1", "2", "3"])
_mi_rows, _mi_keys = PIVOT.pivot(PERIODS, series["residual"], IDX, [])
check("F2 an M7 is a column the day it arrives", "7" in _mi_keys,
      "nothing here counts to 6 or to 12")
check("F3 no month COUNT is spelled in the store-axis code",
      not re.search(r"range\(1,\s*(7|13)\)", RECEIVED + MASM_SRC))

print("\nG. the declared category is the ONE HOME's ruling, not a literal")
_own_words = CR.build_breakout(
    PERIODS, legcls,
    label_rows=[dict(r, category="Carrier commission (our words)") for r in LABEL_ROWS],
    components=COMPONENTS, period_key={p: p for p in PERIODS},
    comp_is_commission=lambda _l: True,
    pay_is_commission=lambda c: "commission" in str(c or "").lower(), by_store=True)
check("G1 a tenant whose declaration names the money in its OWN words is not read as $0.00",
      any(s["key"] == "comm_epay" and s["total"] > 0 for s in _own_words["streams"]),
      "this is the directive-2026-10-30 class: a default carrying one tenant's vocabulary")
_literal = CR.build_breakout(
    PERIODS, legcls,
    label_rows=[dict(r, category="Carrier commission (our words)") for r in LABEL_ROWS],
    components=COMPONENTS, period_key={p: p for p in PERIODS},
    comp_is_commission=lambda _l: True, by_store=True)
check("G2 NEGATIVE CONTROL — the old literal compare really would read it as nothing",
      not any(s["key"] == "comm_epay" for s in _literal["streams"]))

print("\nH. RULE TWO — config, never code")
_body = MASM_SRC.split('"""', 2)[2]
VOCAB = ("boost", "vidapay", "luxelink", "cellfonz", "t-mobile", "metro", "philadelphia")
eq("H1 no carrier or tenant name appears in the new module's code",
   [w for w in VOCAB if w in _body.lower()], [])
check("H2 the account column is dereferenced, never spelled",
      "merchant_account_id" not in _body and "store_account_column" in _body)
check("H3 the account -> store index is dereferenced, never rebuilt",
      "canonical_store_index" in _body and "store_mapping" not in _body)


# ── L. THE LOCK — it cannot un-wire, and a second copy fails the build ───────────────────────────
print("\nL. the lock (each with its negative control)")
_passes_src = _m.group(0)
check("L1 `_leg_passes` takes RESOLVED keys, not the raw picks",
      "store_keys" in _passes_src and re.search(r"def _leg_passes\(ent, markets, store_keys\)",
                                                _passes_src) is not None)
check("L2 ... and never compares a pick as a substring of a store name",
      not re.search(r"\bs in \(ent", _passes_src),
      "`pick in ent['store']` is the defect: it answers in the wrong key space")
_calls = re.findall(r"_leg_passes\((?!ent, markets)[^\n]*", ROUTER)
check("L3 every call site passes the resolved key set",
      _calls and all(re.search(r"store_keys(_set)?\)", c) for c in _calls),
      f"a caller comparing raw picks again: {[c for c in _calls if 'store_keys' not in c]}")
_SI_SRC = open(os.path.join(HERE, "app/modules/account/store_identity.py")).read()
check("L4 the parse and the resolution each have ONE home, dereferenced",
      ROUTER.count("_store_identity.parse_picks") == 1
      and all(f"def {f}" in _SI_SRC for f in ("pick_keys", "picks_bound", "parse_picks")),
      "every endpoint reaches the pick through `_leg_store_picks`, which is the only caller")
# The two hits this budget allows are the leg pair's PRESENCE flags (`filtered = bool(...)`), which
# decide whether a filter was supplied at all and never select a row. What must not come back is a
# split that is then COMPARED — §M10 locks that, over the whole module, in any quoting.
check("L4b no endpoint splits a store pick itself in order to select with it",
      len(re.findall(r"\(store or ''\)\.split\(','\)", ROUTER)) <= 2,
      "a postal address contains commas; the parse rule is one home's, not each caller's")

# THE SECOND COPY. "Group the master-agent feeds per (period, store)" must be written ONCE. Other
# modules legitimately READ the account -> store index for their own questions (the GP report files
# income onto a store, the MA Overview NAMES an account) — those are callers of the one home, not
# copies of this grouping, which is the distinction a useful lock has to make.
_fold = []
for root, _dirs, files in os.walk(os.path.join(HERE, "app")):
    for fn in sorted(files):
        if not fn.endswith(".py"):
            continue
        path = os.path.join(root, fn)
        src = open(path).read()
        if re.search(r"def group_(commission|tx)\(", src) and fn != "ma_store_money.py":
            _fold.append(os.path.relpath(path, HERE))
        # the inline shape this change deleted: a per-(period, account) fold beside the raw read
        if fn != "ma_store_money.py" and re.search(
                r"store_account_column\(\s*['\"]?(raw_ma_commission|raw_ma_daily_tx|MA_COMMISSION|MA_DAILY_TX)",
                src):
            _fold.append(os.path.relpath(path, HERE))

eq("L5 the per-(period, store) fold for these feeds is written in exactly one module", _fold, [])
check("L6 BOTH endpoints dereference the one home",
      ROUTER.count("_ma_store_money.read_commission") == 2
      and ROUTER.count("_ma_store_money.read_tx") == 1,
      "the leg trend and the breakout both ask the same module; a third caller is welcome, a "
      "second COPY is not")
# The retired claim must not be ASSERTED to a reader any more. It survives exactly once, in the
# endpoint's docstring, as the history of what was wrong — which is documentation, not a note.
_asserted = [n for n in re.findall(r"notes\.append\((?:[^()]|\([^()]*\))*\)", ROUTER)
             if "carries" in n and "no store address" in n]
eq("L7 the retired claim is no longer asserted to a reader", _asserted, [])
eq("L8 ... and survives only as the recorded history of the defect",
   ROUTER.count("no store address, so it is company-wide"), 1)
check("L9 the store axis is PIVOTED by the module that already pivots the leg trend",
      "_leg_store_pivot.pivot(labels, _series" in ROUTER,
      "a second pivot would be the duplicate defect the index rules forbid")
check("L10 the breakout accepts the browser's own resolution BESIDE the pick",
      "store_keys: str" in ROUTER and "store_key_picks" in ROUTER)

# Negative controls: the sweeps must be able to go red.
_mut = _passes_src.replace("store_keys", "stores")
check("L11 NEGATIVE CONTROL — L1 fails on a predicate that takes the raw picks",
      re.search(r"def _leg_passes\(ent, markets, store_keys\)", _mut) is None)
#: The same detector L5 runs, over a source that HAS grown a second copy.
_second_copy = ("def group_commission(rows, period_key, account_col, store_of, components):\n"
                "    return []\n")
check("L12 NEGATIVE CONTROL — L5's detector really fires on a second copy",
      re.search(r"def group_(commission|tx)\(", _second_copy) is not None)
_second_read = "col = store_account_column('raw_ma_commission')\n"
check("L12b NEGATIVE CONTROL — ... and on a second raw read of the same feed",
      re.search(r"store_account_column\(\s*['\"]?(raw_ma_commission|raw_ma_daily_tx)",
                _second_read) is not None)
check("L13 NEGATIVE CONTROL — L6 fails when an endpoint stops dereferencing",
      ROUTER.replace("_ma_store_money.read_commission", "", 1)
      .count("_ma_store_money.read_commission") == 1)
check("L14 THE OTHER HALF OF THE DEFECT — the RAW pick, which the endpoint used to pass, "
      "selects nothing",
      not leg_passes(IDX[CANON], set(), {ROSTER}),
      "if an unresolved pick selects, this whole proof is vacuous")

# ── M. THE SIBLING THIS CHANGE PICKED UP: /commcalc/carrier-vs-pay/{period} ──────────────────────
# §COMMCALC-138 NAMED this endpoint and deliberately did not touch it: it kept a private
# letter-for-letter store fold over its own `.split(',')`. Measured live 2026-12-20 (November 2026):
# of the 25 stores the house org's rows name, a picker option reached THREE; on the other tenant,
# 4 of 17. The fold is gone and the pick comes from the same one home.
print("\nM. the sibling: the carrier-vs-pay store filter, in the rows' own key space")
_cvp = re.search(r"\ndef carrier_vs_pay_report\(.*?\n(?=\n\n@router)", ROUTER, re.S)
check("M1 the endpoint's body was found", _cvp is not None)
CVP = _cvp.group(0) if _cvp else ""
_OLD_FOLD = r"""\(r\.get\(['"]store['"]\) or ['"]['"]\)\.lower\(\) in stores"""
check("M2 the private letter-for-letter store fold is GONE",
      not re.search(_OLD_FOLD, CVP),
      "the picker offers the roster spelling and these rows carry the feed's — that compare "
      "answered for 3 of 25 stores, silently")
check("M3 ... and so is its own comma split of the pick",
      not re.search(r"""stores = \{s\.strip\(\)\.lower\(\)""", CVP),
      "a postal address contains commas; the parse rule has one home")
check("M4 the pick is resolved by the one home",
      "_leg_store_picks(_cvp_resolve, store, _cvp_idx)" in CVP,
      "`parse_picks` -> `pick_keys` -> `picks_bound`, dereferenced, never re-folded")
check("M5 ... and the filter test is the SHARED predicate, not a new one",
      "_leg_passes(_cvp_ent(r), markets, store_keys)" in CVP,
      "one surface must not keep two filter rules")
check("M6 a pick that binds nothing is NAMED on the payload",
      '"store_picks"' in CVP and 'store_pick_evidence["unbound"]' in CVP,
      "a store filter that silently selects no rows reads as a store that earned nothing")
check("M7 the identity index is read only when a filter is active",
      re.search(r'if markets or str\(store or ""\)\.strip\(\):\n\s+_cvp_idx', CVP) is not None,
      "an unfiltered call must pay nothing for the filter's machinery")
check("M8 NEGATIVE CONTROL — M2's detector fires on the fold it deleted",
      re.search(_OLD_FOLD,
                'kept = [r for r in rows if (r.get("store") or "").lower() in stores]')
      is not None)
check("M9 NEGATIVE CONTROL — M5's detector fires when the predicate becomes a local test",
      "_leg_passes(_cvp_ent(r), markets, store_keys)"
      not in "kept = [r for r in rows if _cvp_ent(r) in store_keys]")
#: Every endpoint that narrows commission money by a store pick reaches ONE predicate. A third
#: private fold appearing anywhere in this module fails the build here.
#: Comment lines are stripped first: this file and the endpoint both RECORD the deleted fold in
#: prose, and a lock that cannot tell a description from an instruction is a lock on documentation.
_CODE = "\n".join(ln for ln in ROUTER.splitlines() if not ln.lstrip().startswith("#"))
_private_folds = re.findall(
    r"""\(r(?:ow)?(?:\.get\(['"]store['"]\)|\[['"]store['"]\]) or ['"]['"]\)"""
    r"""\.(?:lower|upper)\(\) in \w+""", _CODE)
eq("M10 no endpoint in this module compares a store pick letter-for-letter", _private_folds, [])

# ── N. A PICK IS NEVER NARROWED EITHER (§COMMCALC-138b, found by M's endpoint test) ──────────────
print("\nN. the parse rule names every store that was ticked, not just the first")
_N_MAP = {ROSTER: CANON, CANON: CANON, CODE: CANON, "103 Fulton Ave": "103 Fulton Ave"}


def _lead_resolve(v):
    """A resolver that places a string by its LEADING STREET NUMBER as well as by its spelling —
    which is what `build_store_resolver` really does, and what an exact-match double hides."""
    t = str(v).strip()
    if t in _N_MAP:
        return _N_MAP[t]
    for spelling, key in _N_MAP.items():
        if spelling.split(" ")[0] == t.split(" ")[0]:
            return key
    return t


_N_IDX = {CANON: {"store": CANON, "store_code": CODE, "market": "PA"},
          "103 Fulton Ave": {"store": "103 Fulton Ave", "store_code": "B-103", "market": "LI"}}
_N_CODES = [e["store_code"] for e in _N_IDX.values()]
_two = SI.parse_picks(_lead_resolve, CANON + ",103 Fulton Ave", index=_N_IDX, codes=_N_CODES)
eq("N1 two stores ticked at once are TWO stores", sorted(_two["bound"]),
   sorted([CANON, "103 Fulton Ave"]))
_one = SI.parse_picks(_lead_resolve, ROSTER, index=_N_IDX, codes=_N_CODES)
eq("N2 ... and one comma-ful address is still ONE store", _one["bound"], [CANON])
eq("N3 ... whose fragments are not claimed as stores", _one["basis"], "whole_value")
check("N4 the rule is 'whichever reading names more of this org's stores', stated once",
      "identifies MORE of this org's OWN stores" in _SI_SRC,
      "it was re-derived as 'whole value first' once already, and that NARROWED every two-store "
      "pick to its first store — measured live on the breakout: $1,661.30 shown for a pick worth "
      "$3,366.20")
check("N5 NEGATIVE CONTROL — the defect really was a narrowing, not a widening",
      _lead_resolve(CANON + ",103 Fulton Ave") == CANON,
      "if the whole value had bound nothing there would have been nothing to narrow")

# THE SECOND COPY. "Group the master-agent feeds per (period, store)" must be written ONCE. Other
# modules legitimately READ the account -> store index for their own questions (the GP report files
# income onto a store, the MA Overview NAMES an account) — those are callers of the one home, not
# copies of this grouping, which is the distinction a useful lock has to make.
_fold = []
for root, _dirs, files in os.walk(os.path.join(HERE, "app")):
    for fn in sorted(files):
        if not fn.endswith(".py"):
            continue
        path = os.path.join(root, fn)
        src = open(path).read()
        if re.search(r"def group_(commission|tx)\(", src) and fn != "ma_store_money.py":
            _fold.append(os.path.relpath(path, HERE))
        # the inline shape this change deleted: a per-(period, account) fold beside the raw read
        if fn != "ma_store_money.py" and re.search(
                r"store_account_column\(\s*['\"]?(raw_ma_commission|raw_ma_daily_tx|MA_COMMISSION|MA_DAILY_TX)",
                src):
            _fold.append(os.path.relpath(path, HERE))

print()
if FAILS:
    print("FAILED (%d): %s" % (len(FAILS), "; ".join(FAILS)))
    sys.exit(1)
print("OK — a store pick selects in any declared spelling, master-agent money is attributed rather "
      "than excluded, and the per-store grid re-sums to the company figure to the cent.")
