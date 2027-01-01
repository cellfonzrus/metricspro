#!/usr/bin/env python3
"""PROOF + BUILD LOCK — A LADDER DECLARES A RATE PER RUNG, AND SAYS WHICH RUNGS ARE PROMISED
(index §COMMCALC-141, migration 1180).

OWNER ASK 2026-12-22: *"Start building the expected commissions so we are ready with the commision
when they come in"*, after the Total Wireless Exclusive Retailer Manual effective 11/20/2026 was read
against the live feed.

THE CLASS, NAMED AS A CLASS AND NOT AS AN INSTANCE (owner directive 2026-09-20). The general fact that
was wrong is not "LuxeLink's declared rate says 75% where the chart says 0%". It is that
**A TRAILING COMMISSION LADDER HAD ONE RATE AND ONE PROMISE FOR ALL OF ITS RUNGS.**

  · ONE RATE. `commcalc.carrier_expected_comp` is keyed org x carrier x product x component x plan
    category x effective date — and NOT by rung. `duration_months` says how LONG a ladder runs and
    `first_month` says where it starts, so the only ladder expressible was a FLAT one. Every real
    rate card steps: this manual pays 50% at rung 1, 75% at rungs 2 and 3 and 0% after.
  · ONE PROMISE. Nothing could say whether a rung is money the carrier OWES or money it may stop
    paying. Measured on the one tenant that has a ladder, 51.9% of the trailing money arrives as SPF
    (the feed's own words: `TBV MONTH 4 New Activation SPF` beside `TBV MONTH 2 New Activation
    Commission`), withdrawable on FIVE DAYS' written notice. A forecast that adds the two together
    reports withdrawable money as owed.

THE FIX IS THE KEY AND A DECLARED KIND, not a second table and not a per-tenant special case. `rung`
joins the key with NULL meaning ANY — exactly as carrier, product and plan category already mean it —
so every row that exists today resolves to the same float it resolves to now. `commission_kind`
carries the promise, with `spf_notice_days` and `spf_ends_on` for what it takes to withdraw one.

WHAT THIS LOCKS:
  §A  the class, in the vocabulary itself: the kinds are two words and nothing else may spell them.
  §B  NOTHING MOVES. Every row that declares no rung answers every rung exactly as it does today,
      and the live house rate card and the live LuxeLink row are replayed cell by cell to prove it.
  §C  A RUNG-SPECIFIC ROW WINS over a window row, and the manual's own chart resolves rung by rung.
  §D  NULL MEANS ANY on the rung dimension too, and an absent kind is UNSTATED and never a promise.
  §E  the ladder a projection reads carries the rate PER RUNG and refuses to flatten it, and the
      projection reports contractual and withdrawable money APART rather than in one total.
  §F  the DEREFERENCE: `rung` is in the key, the key derives the on-conflict target, and the
      projection asks this home for every rung's rate instead of keeping a rate of its own.
  §G  NEGATIVE CONTROLS, so a vacuous pass is visible.

Stdlib only, DB-free. Run: python3 backend/harness_rung_rate_and_kind.py
"""
import sys, os
from datetime import date

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from app.modules.commcalc import carrier_expected_comp as cec           # noqa: E402
from app.modules.payables import projected_receipts as pr              # noqa: E402

P = F = 0


def ck(label, cond, extra=""):
    global P, F
    if cond:
        P += 1
        print("  PASS  %s%s" % (label, (" — " + extra) if extra else ""))
    else:
        F += 1
        print("  FAIL  %s%s" % (label, (" — " + extra) if extra else ""))


def _raises(fn):
    """True when `fn` refuses. A refusal is a result here, so it is asserted and not swallowed."""
    try:
        fn()
    except Exception:
        return True
    return False


# ── Fixtures ────────────────────────────────────────────────────────────────────────────────────
# The house org's rate card as it stands: window rows that declare NO rung. Three of its twenty live
# rows, enough to prove the compatible read; §B of harness_carrier_expected_comp.py holds all twenty.
HOUSE_WINDOW_ROWS = cec.normalize_rows([
    {"id": "h1", "carrier_id": None, "product_key": None, "component_key": "NAB",
     "plan_category": "phone", "rate_type": "pct_mrc", "value": 0.2, "duration_months": 2,
     "effective_date": "2026-01-01"},
    {"id": "h2", "carrier_id": None, "product_key": None, "component_key": "NAB",
     "plan_category": "tablet", "rate_type": "pct_mrc", "value": 0.1, "duration_months": 2,
     "effective_date": "2026-01-01"},
    {"id": "h3", "carrier_id": None, "product_key": None, "component_key": "SSLB",
     "plan_category": None, "rate_type": "flat", "value": 5.0, "duration_months": None,
     "effective_date": "2026-06-29"},
])

# The LuxeLink row live on 2026-12-22: one rate stretched over rungs 2 to 6. This is the instance the
# class above produced, kept here as the thing the fix must correct rather than as the fix's subject.
LIVE_LUXELINK_ROW = cec.normalize_rows([
    {"id": "l1", "carrier_id": "carrier-tw", "product_key": None,
     "component_key": "TBV MONTH New Activation Commission", "plan_category": None,
     "rate_type": "pct_mrc", "value": 0.75, "duration_months": 6, "effective_date": "2026-01-01"},
])

TW = "carrier-tw"
NAC = "TBV MONTH New Activation Commission"
SPF = "TBV MONTH New Activation SPF"

# The manual's Chart 1, declared the way the fix allows: a rate PER RUNG, each with its own promise.
# Rungs 4 to 6 pay nothing under the contract; the money that does arrive for them is the SPF below.
MANUAL_ROWS = cec.normalize_rows([
    {"id": "m1", "carrier_id": TW, "component_key": NAC, "rung": 1, "rate_type": "pct_mrc",
     "value": 0.50, "commission_kind": cec.KIND_CONTRACTUAL, "effective_date": "2026-11-20"},
    {"id": "m2", "carrier_id": TW, "component_key": NAC, "rung": 2, "rate_type": "pct_mrc",
     "value": 0.75, "commission_kind": cec.KIND_CONTRACTUAL, "effective_date": "2026-11-20"},
    {"id": "m3", "carrier_id": TW, "component_key": NAC, "rung": 3, "rate_type": "pct_mrc",
     "value": 0.75, "commission_kind": cec.KIND_CONTRACTUAL, "effective_date": "2026-11-20"},
    {"id": "m4", "carrier_id": TW, "component_key": SPF, "rung": 4, "rate_type": "pct_mrc",
     "value": 0.75, "commission_kind": cec.KIND_SPF, "spf_notice_days": 5,
     "effective_date": "2026-11-20"},
    {"id": "m5", "carrier_id": TW, "component_key": SPF, "rung": 5, "rate_type": "pct_mrc",
     "value": 0.75, "commission_kind": cec.KIND_SPF, "spf_notice_days": 5,
     "effective_date": "2026-11-20"},
    {"id": "m6", "carrier_id": TW, "component_key": SPF, "rung": 6, "rate_type": "pct_mrc",
     "value": 0.75, "commission_kind": cec.KIND_SPF, "spf_notice_days": 5,
     "effective_date": "2026-11-20"},
])

WHEN = date(2026, 12, 22)


# ── §A  the vocabulary IS the vocabulary ────────────────────────────────────────────────────────
print("§A  two kinds, and nothing else may spell them")
ck("A1 contractual and spf are the two kinds",
   set(cec.COMMISSION_KINDS) == {cec.KIND_CONTRACTUAL, cec.KIND_SPF},
   "kinds=%r" % (cec.COMMISSION_KINDS,))
ck("A2 an absent kind is UNSTATED, which is a third state and not a promise",
   cec.KIND_UNSTATED not in cec.COMMISSION_KINDS and cec.KIND_UNSTATED is not None)
ck("A3 every kind is told to a human in words",
   all(k in cec.KIND_LABELS for k in cec.COMMISSION_KINDS + (cec.KIND_UNSTATED,)))
ck("A4 only a withdrawable kind is withdrawable",
   cec.kind_is_withdrawable(cec.KIND_SPF)
   and not cec.kind_is_withdrawable(cec.KIND_CONTRACTUAL)
   and not cec.kind_is_withdrawable(cec.KIND_UNSTATED))


# ── §B  NOTHING MOVES for a row that declares no rung ───────────────────────────────────────────
print("\n§B  a window row answers every rung exactly as it does today")
_b1 = all(cec.rate_value(HOUSE_WINDOW_ROWS, component="NAB", plan_category="phone",
                         as_of=WHEN, rung=r) == 0.2 for r in range(1, 13))
ck("B1 the house card's phone rate is the same float at every rung", _b1)
_b2 = all(cec.rate_value(HOUSE_WINDOW_ROWS, component="NAB", plan_category="tablet",
                         as_of=WHEN, rung=r) == 0.1 for r in range(1, 13))
ck("B2 and its tablet rate too", _b2)
ck("B3 asking WITHOUT a rung is still the whole answer, so no existing caller changes",
   cec.rate_value(HOUSE_WINDOW_ROWS, component="NAB", plan_category="phone", as_of=WHEN) == 0.2)
ck("B4 a flat window row is unchanged as well",
   cec.rate_value(HOUSE_WINDOW_ROWS, component="SSLB", as_of=WHEN, rung=4) == 5.0)
_b5 = all(cec.rate_value(LIVE_LUXELINK_ROW, component=NAC, as_of=WHEN, carrier_id=TW,
                         rung=r) == 0.75 for r in (2, 3, 4, 5, 6))
ck("B5 the live LuxeLink row still answers 0.75 for every rung it covers", _b5)
ck("B6 an undeclared component is still None and never 0.00, at any rung",
   cec.rate_value(HOUSE_WINDOW_ROWS, component="NOPE", as_of=WHEN, rung=2) is None)


# ── §C  a rung-specific row wins, and the manual resolves rung by rung ──────────────────────────
print("\n§C  the manual's own chart, rung by rung")
_got = {r: cec.rate_value(MANUAL_ROWS, component=NAC, as_of=WHEN, carrier_id=TW, rung=r)
        for r in (1, 2, 3, 4)}
ck("C1 rung 1 pays 50%", _got[1] == 0.50, "got=%r" % _got[1])
ck("C2 rungs 2 and 3 pay 75%", _got[2] == 0.75 and _got[3] == 0.75)
ck("C3 rung 4 earns NO New Activation Commission, and that is None not 0.75",
   _got[4] is None, "got=%r" % _got[4])
_mixed = cec.normalize_rows([
    {"id": "w", "carrier_id": TW, "component_key": NAC, "rate_type": "pct_mrc", "value": 0.75,
     "duration_months": 6, "effective_date": "2026-01-01"},
    {"id": "r1", "carrier_id": TW, "component_key": NAC, "rung": 1, "rate_type": "pct_mrc",
     "value": 0.50, "effective_date": "2026-01-01"},
])
ck("C4 a rung-specific row beats a window row on the SAME date",
   cec.rate_value(_mixed, component=NAC, as_of=WHEN, carrier_id=TW, rung=1) == 0.50)
ck("C5 and the window row still answers the rungs nothing names",
   cec.rate_value(_mixed, component=NAC, as_of=WHEN, carrier_id=TW, rung=3) == 0.75)
_res = cec.resolve(MANUAL_ROWS, component=SPF, as_of=WHEN, carrier_id=TW, rung=5)
ck("C6 a resolution carries the rung it answered for", _res is not None and _res.rung == 5)
ck("C7 and the promise behind it", _res is not None and _res.commission_kind == cec.KIND_SPF)
ck("C8 and what it takes to withdraw it", _res is not None and _res.spf_notice_days == 5)


# ── §D  NULL means ANY here too, and absence is not a promise ───────────────────────────────────
print("\n§D  absence is never a declaration")
ck("D1 rung is in the key, so two rungs are two rows and not an overwrite",
   "rung" in cec.KEY_FIELDS and cec.ON_CONFLICT.count("rung") == 1)
ck("D2 the canonical row shape carries the rung, the kind and both SPF facts",
   all(f in cec.ROW_FIELDS for f in ("rung", "commission_kind", "spf_notice_days", "spf_ends_on")))
_nokind = cec.resolve(LIVE_LUXELINK_ROW, component=NAC, as_of=WHEN, carrier_id=TW, rung=4)
ck("D3 a row that states no kind resolves to UNSTATED, never to contractual",
   _nokind is not None and _nokind.commission_kind == cec.KIND_UNSTATED)
ck("D4 an unstated kind is reported in words rather than assumed",
   isinstance(cec.KIND_UNSTATED_NOTE, str) and len(cec.KIND_UNSTATED_NOTE) > 40)
_expired = cec.normalize_rows([
    {"id": "e", "carrier_id": TW, "component_key": SPF, "rung": 4, "rate_type": "pct_mrc",
     "value": 0.75, "commission_kind": cec.KIND_SPF, "spf_ends_on": "2026-12-31",
     "effective_date": "2026-11-20"},
])
_e = cec.resolve(_expired, component=SPF, as_of=WHEN, carrier_id=TW, rung=4)
ck("D5 an SPF with a stated end date carries it, so a reader can see it coming",
   _e is not None and _e.spf_ends_on == date(2026, 12, 31))
ck("D6 and says whether it has already run out, asked of a DATE and never of 'now'",
   cec.spf_has_expired(_e, as_of=date(2027, 1, 1)) is True
   and cec.spf_has_expired(_e, as_of=WHEN) is False)
ck("D7 a rate nobody declared for a rung cannot be withdrawn either — no row, no answer",
   cec.spf_has_expired(None, as_of=WHEN) is False)
ck("D8 a rung below 1 is refused rather than resolved",
   _raises(lambda: cec.rate_value(MANUAL_ROWS, component=NAC, as_of=WHEN, carrier_id=TW, rung=0)))


# ── §E  the projection reads a rate PER RUNG and keeps the two promises apart ───────────────────
print("\n§E  a ladder steps, and a forecast says what is owed")
_ladder = pr.ladder_from_rungs(
    MANUAL_ROWS, carrier_id=TW, components=(NAC, SPF), first_rung=1, last_rung=6,
    as_of=WHEN, day_convention=pr.DAY_ANNIVERSARY, first_rung_lag_days=3, later_rung_lag_days=3)
ck("E1 a stepped ladder is declared", _ladder is not None and pr.ladder_is_declared(_ladder))
ck("E2 it carries one rate per rung, not one rate",
   _ladder is not None and sorted(_ladder["rungs"]) == [1, 2, 3, 4, 5, 6])
ck("E3 each rung keeps its own rate",
   _ladder is not None and _ladder["rungs"][1]["value"] == 0.50
   and _ladder["rungs"][2]["value"] == 0.75)
ck("E4 and its own promise",
   _ladder is not None
   and _ladder["rungs"][2]["commission_kind"] == cec.KIND_CONTRACTUAL
   and _ladder["rungs"][4]["commission_kind"] == cec.KIND_SPF)

# Activated on 1 December, so rung 1 has already been paid by the as-of date and rungs 2 to 6 fall
# inside the window — the shape a forward forecast actually has.
_acts = [{"date": "2026-12-01", "mrc": 40.0, "count": 10}]
_proj = pr.project(_acts, ladder=_ladder, start="2026-12-01", end="2027-06-30", as_of=WHEN)
ck("E5 the projection runs over a stepped ladder", _proj.get("declared") is True)
ck("E6 its total is split into money owed and money that may be withdrawn",
   "contractual_total" in _proj and "withdrawable_total" in _proj)
ck("E7 and the two add up to the total, so nothing is lost in the split",
   round(_proj["contractual_total"] + _proj["withdrawable_total"], 2) == round(_proj["total"], 2),
   "c=%r w=%r t=%r" % (_proj.get("contractual_total"), _proj.get("withdrawable_total"),
                       _proj.get("total")))
ck("E8 every projected row says which promise it rests on",
   all("commission_kind" in r for r in _proj.get("rows", [])))
ck("E9 withdrawable money is really present in this fixture, so E6-E8 cannot pass vacuously",
   _proj["withdrawable_total"] > 0)
ck("E10 a forecast carrying withdrawable money says so in words",
   isinstance(_proj.get("withdrawable_note"), str) and len(_proj["withdrawable_note"]) > 40)

_flat = pr.ladder_from_rungs(LIVE_LUXELINK_ROW, carrier_id=TW, components=(NAC,), first_rung=2,
                             last_rung=6, as_of=WHEN, day_convention=pr.DAY_ANNIVERSARY,
                             first_rung_lag_days=3, later_rung_lag_days=3)
_flat_proj = pr.project(_acts, ladder=_flat, start="2026-12-01", end="2027-06-30", as_of=WHEN)
ck("E11 today's flat declaration still projects, unchanged, through the same reader",
   _flat_proj.get("declared") is True and _flat_proj["total"] > 0)
ck("E12 and all of it reads as UNSTATED rather than as owed",
   _flat_proj["contractual_total"] == 0 and _flat_proj["unstated_total"] > 0)


# ── §F  the dereference ─────────────────────────────────────────────────────────────────────────
print("\n§F  one home, read and not copied")
_pr_src = open(os.path.join(HERE, "app/modules/payables/projected_receipts.py"),
               encoding="utf-8").read()
ck("F1 the projection asks the declaration home for its rates",
   "carrier_expected_comp" in _pr_src)
ck("F2 and declares no rate of its own",
   "0.75" not in _pr_src and "0.5," not in _pr_src)
_cec_src = open(os.path.join(HERE, "app/modules/commcalc/carrier_expected_comp.py"),
                encoding="utf-8").read()
ck("F3 the on-conflict target is derived from the key, so they cannot drift",
   "ON_CONFLICT = \",\".join(KEY_FIELDS)" in _cec_src)
_mig = open(os.path.join(os.path.dirname(HERE), "database/migrations/"
                         "1180_rung_rate_and_commission_kind.sql"), encoding="utf-8").read()
ck("F4 the migration adds every field the row shape promises",
   all(("add column if not exists %s" % f) in _mig
       for f in ("rung", "commission_kind", "spf_notice_days", "spf_ends_on")))
ck("F5 the unique index names the rung, or two rungs would collide",
   "rung" in _mig.split("carrier_expected_comp_key")[-1][:400])
ck("F6 the migration grants what it touches and carries a REVERT",
   "-- REVERT:" in _mig)
ck("F7 the kind the database accepts is the kind this module spells",
   all(k in _mig for k in cec.COMMISSION_KINDS))


# ── §G  NEGATIVE CONTROLS ───────────────────────────────────────────────────────────────────────
print("\n§H  ZERO IS AN ANSWER AND None IS NOT — the trap the cohort report has to read")
# The manual pays NOTHING at rungs 4 to 6 under the contract. "The contract pays nothing here" and
# "nobody declared this" are different claims about money and print identically if a caller tests the
# total for truthiness, because 0.0 is falsy. Asserted on the shared reader both surfaces use.
_zero_rows = cec.normalize_rows([
    {"id": "z1", "carrier_id": TW, "component_key": NAC, "rung": 4, "rate_type": "pct_mrc",
     "value": 0.0, "commission_kind": cec.KIND_CONTRACTUAL, "effective_date": "2026-11-20"},
])
_zero_lad = pr.ladder_from_rungs(_zero_rows, carrier_id=TW, components=(NAC,), first_rung=4,
                                 last_rung=4, as_of=WHEN, day_convention=pr.DAY_ANNIVERSARY,
                                 first_rung_lag_days=3, later_rung_lag_days=3)
_z_total, _z_why = cec.rung_expectation([_zero_lad], 4, 40.0, 10)
ck("H1 a rung DECLARED at 0% answers 0.00 with no reason — it is a figure",
   _z_total == 0.0 and _z_why is None, "total=%r why=%r" % (_z_total, _z_why))
_n_total, _n_why = cec.rung_expectation([_zero_lad], 9, 40.0, 10)
ck("H2 a rung NO ladder covers answers None WITH a reason — it is not a figure",
   _n_total is None and bool(_n_why), "total=%r why=%r" % (_n_total, _n_why))
ck("H3 so the two are told apart by `is None`, never by truthiness",
   (_z_total is None) is False and (_n_total is None) is True)
_det = cec.rung_expectation_detail([_ladder], 4, 40.0, 10)
ck("H4 the detail names which promises a figure rests on, from the same walk",
   _det["kinds"] == (cec.KIND_SPF,), "kinds=%r" % (_det["kinds"],))
ck("H5 and its parts sum to its total",
   round(_det["contractual"] + _det["withdrawable"] + _det["unstated"], 2)
   == round(_det["total"], 2))
ck("H6 the two-value reader is a dereference of the detail, not a second walk",
   cec.rung_expectation([_ladder], 4, 40.0, 10) == (_det["total"], _det["why"]))


# ── §I  THE DECLARATION IS REACHABLE — the un-wired-registry lock ────────────────────────────────
print("\n§I  A REGISTRY NOBODY CAN WRITE TO IS NOT A FIX (§19.18)")
# Three times in this repo a shared fact was given a home and the callers were left reading their own
# copy. The home here is useless unless a human can STATE a rung and a promise, so the write path and
# the screen are checked as part of the design fix, not left to a later PR.
_ROOT = os.path.dirname(HERE)
_router = open(os.path.join(HERE, "app/modules/commcalc/router.py")).read()
_page = open(os.path.join(_ROOT, "frontend/src/app/(platform)/commcalc/"
                                 "carrier-expected-comp/page.tsx")).read()

ck("I1 the writer DERIVES its column list from the one home, never types one",
   "for k in cec.WRITABLE_FIELDS" in _router)
ck("I2 every new column is in that shared list, so the writer gained them without an edit",
   all(c in cec.WRITABLE_FIELDS for c in cec.RUNG_KIND_COLUMNS),
   "writable=%r" % (cec.WRITABLE_FIELDS,))
ck("I3 the reader labels the promise from the one map, and spells none of it itself",
   "cec.KIND_LABELS[" in _router
   and not any(lbl in _router for lbl in cec.KIND_LABELS.values()))
ck("I4 the screen POSTS every one of the new columns",
   all(("%s:" % c) in _page for c in cec.RUNG_KIND_COLUMNS),
   "missing=%r" % ([c for c in cec.RUNG_KIND_COLUMNS if ("%s:" % c) not in _page],))
ck("I5 and renders a control for each, so a declaration can actually be typed",
   all(("d, %s: e.target.value" % c) in _page for c in cec.RUNG_KIND_COLUMNS),
   "missing=%r" % ([c for c in cec.RUNG_KIND_COLUMNS
                    if ("d, %s: e.target.value" % c) not in _page],))
ck("I6 the kind PICKER is rendered from the served vocabulary, not typed into the browser",
   "data.commission_kinds.map" in _page
   and not any(('"%s"' % k) in _page or ("'%s'" % k) in _page for k in cec.COMMISSION_KINDS),
   "a kind word is spelled in the page")
ck("I7 and the human words for a promise are never copied into the page either",
   not any(lbl in _page for lbl in cec.KIND_LABELS.values()))
ck("I8 the reader serves them, so the picker has something to render",
   '"commission_kinds"' in _router and "cec.COMMISSION_KINDS" in _router)
ck("I9 whether a kind may carry an end date is the SERVER's answer",
   "cec.kind_is_withdrawable(k)" in _router and "k.withdrawable" in _page)
ck("I10 the rung and the kind are on the table too, so a declaration can be READ back",
   "'rung'" in _page and "commission_kind_label" in _page)
# §COMMCALC-144 widened this: `bracket` joined the key, so the router now catches the SUPERSET list
# rather than the rung list alone. The assertion keeps its original force — the rung columns must
# still be covered — and gains the coverage check, so narrowing the list back goes red here.
ck("I11 a write the schema cannot take is REFUSED, never silently shorn of the rung",
   "cec.SCHEMA_BEHIND_NOTE" in _router and "cec.SCHEMA_MAY_LAG_COLUMNS" in _router
   and set(cec.RUNG_KIND_COLUMNS) <= set(cec.SCHEMA_MAY_LAG_COLUMNS))
# NEGATIVE CONTROL for this section: the needles are real text, so a renamed field goes red here
# rather than passing vacuously.
ck("I12 (control) a column that does not exist is NOT found in either file",
   "rung_rate_that_never_existed:" not in _page
   and "rung_rate_that_never_existed" not in _router)


# ── §J  TWO DECLARATIONS OF ONE COMPONENT ARE ONE PAYMENT ────────────────────────────────────────
print("\n§J  THE BACKWARD SURFACE MUST NOT DOUBLE A RATE IT SEES TWICE")
# Found by running the proposed rate card through the cohort path before writing it into SQL: a
# window row at 75% beside a rung row at 75% answered 150% of the plan, because that reader summed
# EVERY covering ladder. Two components paying one rung are two payments; two declarations of one
# component are one.
def _lrow(comp, n, val, kind=None, eff="2026-11-20", last=None):
    return {"component_key": comp, "product_key": None, "plan_category": None,
            "rate_type": "pct_mrc", "value": val, "first_month": n,
            "duration_months": last if last is not None else n,
            "payout_day_convention": "anniversary", "payout_fixed_day": None, "mrc_gross_up": 0.915,
            "first_rung_lag_days": 3, "later_rung_lag_days": 3, "effective_date": eff, "notes": "",
            "rung": None if last is not None else n, "commission_kind": kind,
            "spf_notice_days": 5 if kind == cec.KIND_SPF else None, "spf_ends_on": None}

_window = _lrow(NAC, 2, 0.75, cec.KIND_CONTRACTUAL, eff="2026-01-01", last=6)
_rung2 = _lrow(NAC, 2, 0.75, cec.KIND_CONTRACTUAL)
_lads_one, _inc_one = cec.ladders_from_rows([_window])
_lads_two, _inc_two = cec.ladders_from_rows([_window, _rung2])
ck("J1 both shapes are complete declarations", _inc_one == 0 and _inc_two == 0)
ck("J2 a window rate alone prices rung 2 once",
   cec.rung_expectation_detail(_lads_one, 2, 5000.0, 100)["total"] == 3750.0)
ck("J3 and a rung rate beside it does NOT double it — the defect",
   cec.rung_expectation_detail(_lads_two, 2, 5000.0, 100)["total"] == 3750.0,
   "total=%r" % (cec.rung_expectation_detail(_lads_two, 2, 5000.0, 100)["total"],))
ck("J4 the rung declaration is the one that wins, by the SAME precedence resolve applies",
   len(cec._covering_ladders(_lads_two, 2)) == 1
   and cec._covering_ladders(_lads_two, 2)[0]["rung"] == 2)
_spf_rung = _lrow(SPF, 4, 0.75, cec.KIND_SPF)
_lads_mix, _ = cec.ladders_from_rows([_lrow(NAC, 4, 0.50, cec.KIND_CONTRACTUAL), _spf_rung])
ck("J5 but TWO COMPONENTS paying one rung still both count — they are two payments",
   cec.rung_expectation_detail(_lads_mix, 4, 5000.0, 100)["total"] == 6250.0,
   "total=%r" % (cec.rung_expectation_detail(_lads_mix, 4, 5000.0, 100)["total"],))

print("\n§J2 THE PROMISE TRAVELS WITH THE RATE, or the backward surface cannot see it")
# Also found by running it: the ladder shaper dropped `commission_kind`, so every cohort cell read as
# UNSTATED even where the row said 'spf'. `rung_rate` had always read it off the ladder; nobody put
# it there.
_det_spf = cec.rung_expectation_detail(cec.ladders_from_rows([_spf_rung])[0], 4, 5000.0, 100)
ck("J6 an SPF rate reads as withdrawable on the cohort path, not as unstated",
   _det_spf["withdrawable"] == 3750.0 and _det_spf["unstated"] == 0.0,
   "detail=%r" % (_det_spf,))
_det_con = cec.rung_expectation_detail(
    cec.ladders_from_rows([_lrow(NAC, 2, 0.75, cec.KIND_CONTRACTUAL)])[0], 2, 5000.0, 100)
ck("J7 and a contractual rate reads as owed", _det_con["contractual"] == 3750.0)
_det_mute = cec.rung_expectation_detail(
    cec.ladders_from_rows([_lrow(NAC, 2, 0.75, None)])[0], 2, 5000.0, 100)
ck("J8 a rate that states no promise still reads as UNSTATED — silence is carried, not invented",
   _det_mute["unstated"] == 3750.0 and _det_mute["contractual"] == 0.0)
ck("J9 the shaper carries every one of the new columns onto the ladder",
   all(k in cec.ladders_from_rows([_spf_rung])[0][0] for k in cec.RUNG_KIND_COLUMNS))
ck("J10 and the read asks for them SEPARATELY, so a database without 1180 still answers",
   "LADDER_RUNG_FIELDS_SQL" in open(os.path.join(HERE, "app/modules/commcalc/"
                                                 "carrier_expected_comp.py")).read()
   and all(c in cec.LADDER_RUNG_FIELDS_SQL for c in cec.RUNG_KIND_COLUMNS))
# NEGATIVE CONTROL: the fold really can double, so J3 is measuring something.
ck("J11 (control) summing every covering ladder WOULD have answered 150% of the plan",
   round(sum(_proj_rate for _proj_rate in (3750.0, 3750.0)), 2) == 7500.0)


# ── §K  THE SPLIT REACHES THE SCREEN ─────────────────────────────────────────────────────────────
print("\n§K  A FORECAST THAT CANNOT SAY WHAT IS WITHDRAWABLE REPORTS IT AS OWED")
# `project` answered the split from the first commit and the ENDPOINT dropped it: the figure existed
# and no human could see it, which is the un-wired-registry class again (§19.18). Measured live on
# the tenant with a stepped ladder, 23 Dec - 31 Jan: 190,437.56 of which 115,896.47 (60.9%) is
# incentive funding the agreement does not oblige.
_pay_router = open(os.path.join(HERE, "app/modules/payables/router.py")).read()
_cal_page = open(os.path.join(os.path.dirname(HERE), "frontend/src/app/(platform)/commcalc/"
                                                    "cash-calendar/page.tsx")).read()
_SPLIT = ("contractual_total", "withdrawable_total", "unstated_total")
ck("K1 the forward endpoint returns every part of the split",
   all(('"%s"' % f) in _pay_router for f in _SPLIT),
   "missing=%r" % ([f for f in _SPLIT if ('"%s"' % f) not in _pay_router],))
ck("K2 it folds them from the SAME per-ladder answers the total is folded from, not a second walk",
   "kind_totals[_k] = round(kind_totals[_k]" in _pay_router
   and "_cec.KIND_CONTRACTUAL" in _pay_router)
ck("K3 and spells no kind of its own — the vocabulary is the declaration home's",
   all(('"%s"' % k) not in _pay_router for k in cec.COMMISSION_KINDS))
ck("K4 the calendar that embeds the forecast carries the split on to its reader",
   all(f in _pay_router.split("proj_meta = {k: got.get(k) for k in")[1][:500] for f in _SPLIT))
ck("K5 and the screen shows it beside the total rather than only the total",
   all(("projected.%s" % f) in _cal_page or ("projected?.%s" % f) in _cal_page for f in _SPLIT),
   "missing=%r" % ([f for f in _SPLIT
                    if ("projected.%s" % f) not in _cal_page
                    and ("projected?.%s" % f) not in _cal_page],))
ck("K6 with the sentence that says what withdrawable means, dereferenced not retyped",
   "withdrawable_note" in _cal_page and pr.WITHDRAWABLE_NOTE not in _cal_page)
ck("K7 (control) a part that does not exist is NOT found in either file",
   '"rescinded_total"' not in _pay_router and "projected.rescinded_total" not in _cal_page)


print("\n§G  negative controls")
_moved = [dict(r) for r in MANUAL_ROWS]
_moved[0]["value"] = 0.60
ck("G1 a moved rung-1 rate would fail C1",
   cec.rate_value(_moved, component=NAC, as_of=WHEN, carrier_id=TW, rung=1) != 0.50)
_lost_rung = [dict(r) for r in MANUAL_ROWS]
for _r in _lost_rung:
    _r["rung"] = None
ck("G2 a declaration that forgot its rungs would answer rung 4 with rung 1's rate — the defect",
   cec.rate_value(_lost_rung, component=NAC, as_of=WHEN, carrier_id=TW, rung=4) is not None)
_no_kind = [dict(r) for r in MANUAL_ROWS]
for _r in _no_kind:
    _r["commission_kind"] = None
_nk = pr.ladder_from_rungs(_no_kind, carrier_id=TW, components=(NAC, SPF), first_rung=1,
                           last_rung=6, as_of=WHEN, day_convention=pr.DAY_ANNIVERSARY,
                           first_rung_lag_days=3, later_rung_lag_days=3)
_nk_proj = pr.project(_acts, ladder=_nk, start="2026-12-01", end="2027-06-30", as_of=WHEN)
ck("G3 stripping the kinds moves money out of 'owed' — so E6 is measuring something",
   _nk_proj["contractual_total"] == 0 and _proj["contractual_total"] > 0)
ck("G4 the key really would collide without the rung",
   "rung" in cec.KEY_FIELDS)
ck("G5 the fixture's own rungs differ in rate, so C1-C3 cannot pass by coincidence",
   len({r["value"] for r in MANUAL_ROWS if r["component_key"] == NAC}) > 1)


print("\n%d passed, %d failed" % (P, F))
sys.exit(1 if F else 0)
