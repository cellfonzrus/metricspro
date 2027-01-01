#!/usr/bin/env python3
"""PROOF + BUILD LOCK — THE MR BRACKET IS A DECLARATION, NOT ARITHMETIC IN A FUNCTION BODY
(index §COMMCALC-144, migrations 1184/1185/1186).

OWNER DIRECTIVE 2027-01-01: *"build this into the platform in a generic way so all the tenants can
use some form of it, keep the months for payout predefined it changeable from the dashboard ... use
everything from thr manual to build a proper workflow nothing should be random"*.

THE CLASS, NAMED AS A CLASS AND NOT AS AN INSTANCE (owner directive 2026-09-20). The general fact is
not "one carrier introduced a seven-month retention bracket". It is that A CARRIER CAN MAKE OUR RATE
DEPEND ON HOW LONG OUR CUSTOMERS KEEP PAYING, over a window it defines, and nothing in the platform
could express that. The next carrier to do it will use different months, a different floor and a
different ladder — so the mechanism reads rows, and this harness fails the build the day one of
those numbers appears in code instead.

DB-FREE. No client, no network, no clock. Everything is rows in and answers out.
"""
import ast
import datetime
import re
import inspect
import pathlib
import sys

from app.modules.commcalc import mr_bracket as mb

P = F = 0


def ck(label, cond):
    global P, F
    if cond:
        P += 1
        print("  ok   %s" % label)
    else:
        F += 1
        print("  FAIL %s" % label)


# ===================================================================== §A the manual's own example
print("\n§A  THE MANUAL'S WORKED EXAMPLE (§1.26), run through the real resolver")

SEVEN = {"metric_key": "7MR", "replenishments_required": 7, "lookback_months": 8,
         "window_months": 3, "min_activations": 15, "apply_offset_days": 15, "sort_order": 0}
FOUR = {"metric_key": "4MR", "replenishments_required": 4, "lookback_months": 5,
        "window_months": 3, "min_activations": 15, "apply_offset_days": 15, "sort_order": 1}
POLICIES = [SEVEN, FOUR]

GRID = [{"bracket": "Bracket 1", "store_size_key": "s3", "min_rate": {"7MR": 0.57, "4MR": 0.80}},
        {"bracket": "Bracket 2", "store_size_key": "s3", "min_rate": {"7MR": 0.44, "4MR": 0.69}},
        {"bracket": "Bracket 3", "store_size_key": "s3", "min_rate": {"7MR": 0.31, "4MR": 0.55}},
        {"bracket": "Bracket 4", "store_size_key": "s3", "min_rate": {"7MR": 0.0, "4MR": 0.0}}]


def r(y, m, acts, reached=None, excluded=0, loc="L1"):
    return {"year": y, "month": m, "location": loc, "activations": acts,
            "reached": reached or {}, "ratio_excluded": excluded}


EXAMPLE = [r(2026, 2, 2), r(2026, 3, 7), r(2026, 4, 7)]
_ex = mb.measure(EXAMPLE, policy=SEVEN, year=2026, quarter=4)
ck("A1 'a total of 16 Activations' — the window pools to sixteen", _ex.denominator == 16)
ck("A2 sixteen clears the minimum, so the 7MR is valid for Q4 2026", _ex.valid is True)
ck("A3 February's two alone would fail a per-month reading of the floor",
   mb.measure([r(2026, 2, 2)], policy=SEVEN, year=2026, quarter=4).valid is False)
_short = mb.measure([r(2026, 2, 2), r(2026, 3, 6), r(2026, 4, 6)], policy=SEVEN,
                    year=2026, quarter=4)
ck("A4 'less than fifteen (15) Activations total' is not a valid window", _short.valid is False)
ck("A5 and it says so in words rather than returning a zero rate",
   _short.rate is None and bool(_short.why))

# ===================================================================== §B the window derivation
print("\n§B  WHERE THE WINDOW COMES FROM (§1.26, §1.27)")

ck("B1 7MR over Q4 2026 is February, March and April 2026",
   mb.window_months(SEVEN, year=2026, quarter=4) == [(2026, 2), (2026, 3), (2026, 4)])
ck("B2 4MR over Q4 2026 is May, June and July 2026",
   mb.window_months(FOUR, year=2026, quarter=4) == [(2026, 5), (2026, 6), (2026, 7)])
ck("B3 the count is from the quarter's COMMENCEMENT — January–March would be nine months back",
   mb.window_months(SEVEN, year=2026, quarter=4)[0] != (2026, 1))
ck("B4 the manual's own transfer example: October 2026 is reviewed in Q2 2027",
   (2026, 10) in mb.window_months(SEVEN, year=2027, quarter=2))
ck("B5 the bracket applies fifteen days after the quarter ends — 'January 15th-April 14th 2027'",
   mb.application_window(SEVEN, year=2026, quarter=4) ==
   (__import__("datetime").date(2027, 1, 15), __import__("datetime").date(2027, 4, 14)))

# ===================================================================== §C pooled, never averaged
print("\n§C  THE RATIO IS POOLED (§1.26's numerator / denominator wording)")

POOLED = [r(2026, 2, 100, {7: 60}), r(2026, 3, 100, {7: 60}), r(2026, 4, 38, {7: 16})]
_p = mb.measure(POOLED, policy=SEVEN, year=2026, quarter=4)
_avg = sum(x["reached"][7] / x["activations"] for x in POOLED) / len(POOLED)
ck("C1 pooled is 136 of 238", (_p.numerator, _p.denominator) == (136, 238))
ck("C2 pooling and averaging really do differ here", abs(_p.rate - _avg) > 0.005)
ck("C3 and they differ ACROSS A BAND — pooled reaches Bracket 1, averaged would not",
   mb.bracket_for(_p, grid=GRID, store_size_key="s3") == "Bracket 1" and _avg < 0.57)

# ===================================================================== §D Lifeline+
print("\n§D  A CATEGORY THAT COUNTS TOWARDS THE FLOOR BUT NOT THE RATIO (§1.26 last sentence)")

_ll = mb.measure([r(2026, 2, 10, {7: 4}, excluded=6), r(2026, 3, 10, {7: 4})],
                 policy=SEVEN, year=2026, quarter=4)
ck("D1 all twenty count towards the minimum", _ll.minimum_count == 20 and _ll.valid is True)
ck("D2 but the excluded six are out of the denominator", _ll.denominator == 14)

# ===================================================================== §E the fallback ORDER
print("\n§E  THE FALLBACK IS AN ORDER, NOT A CHOICE (Chart 1 footnote 2)")

_better_on_four = [r(2026, 2, 20, {7: 2}), r(2026, 5, 20, {4: 20})]
_res = mb.resolve(_better_on_four, policies=POLICIES, grid=GRID, year=2026, quarter=4,
                  store_size_key="s3")
ck("E1 a measurable 7MR is used even though 4MR would pay far better", _res.metric_key == "7MR")
ck("E2 neither window measurable is the New Dealer bracket, with a reason",
   (lambda x: x.bracket == mb.NEW_DEALER and bool(x.why))(
       mb.resolve([r(2026, 2, 3)], policies=POLICIES, grid=GRID, year=2026, quarter=4,
                  store_size_key="s3")))
ck("E3 one location's activations never reach another's window",
   mb.resolve_by_location([r(2026, 2, 16, loc="A"), r(2026, 2, 3, {7: 3}, loc="B")],
                          policies=POLICIES, grid=GRID, year=2026, quarter=4,
                          store_size_key="s3")["B"].bracket == mb.NEW_DEALER)

# ===================================================================== §F absence is not a default
print("\n§F  NOTHING DECLARED MEANS NOTHING ANSWERED (owner directive 2026-10-30)")


def raises(fn):
    try:
        fn()
    except mb.NotDeclared:
        return True
    except Exception:
        return False
    return False


def raises_type_error(fn):
    """A REQUIRED argument is refused by Python itself, which is the strongest refusal there is:
    a caller that has not asked the org cannot call the function at all."""
    try:
        fn()
    except TypeError:
        return True
    except Exception:
        return False
    return False


ck("F1 no policy refuses rather than assuming a house card",
   raises(lambda: mb.resolve([r(2026, 2, 50)], policies=[], grid=GRID, year=2026, quarter=4,
                             store_size_key="s3")))
ck("F2 no grid refuses",
   raises(lambda: mb.resolve([r(2026, 2, 50)], policies=POLICIES, grid=[], year=2026, quarter=4,
                             store_size_key="s3")))
ck("F3 a store size nobody declared refuses",
   raises(lambda: mb.resolve([r(2026, 2, 50, {7: 30})], policies=POLICIES, grid=GRID,
                             year=2026, quarter=4, store_size_key="s9")))
ck("F4 a grid that declares no floor for the metric asked refuses",
   raises(lambda: mb.bracket_for(_p, grid=[{"bracket": "B", "store_size_key": "s3",
                                            "min_rate": {"4MR": 0.5}}], store_size_key="s3")))

# ===================================================================== §G the source locks
print("\n§G  THE BUILD LOCKS — a policy number in code fails the day it is written")

SRC = pathlib.Path(inspect.getsourcefile(mb)).read_text()
TREE = ast.parse(SRC)

# Calendar facts a Gregorian quarter is made of. NOT policy: a quarter is three months whatever
# the contract says, and there are four of them. Everything else must arrive as a row.
CALENDAR_OK = {0, 1, 2, 3, 4, 12}
_bad = sorted({n.value for n in ast.walk(TREE)
               if isinstance(n, ast.Constant) and isinstance(n.value, (int, float))
               and not isinstance(n.value, bool) and n.value not in CALENDAR_OK})
ck("G1 no look-back, window length, floor or replenishment count is a literal: %r" % (_bad,),
   not _bad)
ck("G2 and in particular none of the manual's own numbers appear",
   not ({8, 5, 15, 7} & set(_bad)))

FORBIDDEN = ("total wireless", "verizon", "luxelink", "novawave", "boost", "vidapay",
             "lifeline", "tbv ", "cellfonz", "vzone")
_hits = [w for w in FORBIDDEN if w in SRC.lower()]
ck("G3 RULE TWO — no carrier, tenant or product name in the module: %r" % (_hits,), not _hits)

_sig = inspect.signature(mb.bracket_for).parameters
ck("G4 the grid and the store size are REQUIRED arguments with no house value behind them",
   all(_sig[k].default is inspect.Parameter.empty for k in ("grid", "store_size_key")))
ck("G5 this module holds no rate: nothing here is named like one",
   not any(w in SRC.lower() for w in ("pct_mrc", "rate_value", "list_mrc", "mrc_gross_up")))

# A NUMBER SPELLED AS A WORD IS STILL A NUMBER, and §G1's ast sweep cannot see it: it walks numeric
# literals, so "fifteen" sat beside the declared {minimum} in the floor message for one commit,
# contradicting any tenant that declares another floor. The owner's 2026-10-30 directive is exactly
# this class — one tenant's figure wearing house prose. So the words are swept too.
_NUMBER_WORDS = ("one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
                 "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen",
                 "eighteen", "nineteen", "twenty", "thirty", "forty", "fifty", "sixty",
                 "seventy", "eighty", "ninety", "hundred")
# "one" and "two" are allowed ONLY as English ("one home", "RULE TWO", "one of"), never next to a
# brace: the defect is a word asserting a FIGURE the declaration also supplies.
_spelled = [(n, w) for n, line in enumerate(SRC.splitlines(), 1)
            for w in _NUMBER_WORDS
            if re.search(r"\b" + w + r"\b", line, re.I) and "{" in line]
if _spelled:
    print(f"       G6 found: {_spelled[:3]}")
ck("G6 no number is spelled as a word beside a declared figure — the ast sweep cannot see those",
   not _spelled)

# ===================================================================== §I the writer degrades
print("\n§I  A KEY COLUMN THE SCHEMA LACKS DEGRADES IN WORDS, NEVER AS A RAW STORE ERROR")

from app.modules.commcalc import carrier_expected_comp as cec        # noqa: E402

# Read the router as TEXT, never import it: this harness must stay free of the web framework so it
# can run anywhere, which is the whole point of a DB-free proof.
_router_src = (pathlib.Path(inspect.getsourcefile(mb)).parent / "router.py").read_text()

ck("I1 the bracket is in the write key, so a write cannot silently drop it",
   "bracket" in cec.KEY_FIELDS and "bracket" in cec.WRITABLE_FIELDS)
ck("I2 every key column a migration adds is named in ONE list",
   set(cec.RUNG_KIND_COLUMNS) | {"bracket"} <= set(cec.SCHEMA_MAY_LAG_COLUMNS))
ck("I3 the writer reads THAT list, not a narrower one — the un-wiring §19.18 has cost three times",
   "cec.SCHEMA_MAY_LAG_COLUMNS" in _router_src
   and "for c in cec.RUNG_KIND_COLUMNS" not in _router_src)
ck("I4 and the sentence it shows names the migration to apply",
   "1186" in cec.SCHEMA_BEHIND_NOTE and "1180" in cec.SCHEMA_BEHIND_NOTE)

# ===================================================================== §J screen 1's arithmetic
print("\n§J  THE CALENDAR AND THE WORKED EXAMPLE ARE DERIVED, AND THE EXAMPLE INVENTS NOTHING")

SIZE = "s3"
J_ROWS = [r(2026, 2, 100, {7: 60}), r(2026, 3, 80, {7: 40}), r(2026, 4, 58, {7: 36})]
_plans = mb.calendar(policies=POLICIES, year=2026, quarter=4, count=4,
                     today=datetime.date(2027, 1, 1))
ck("J1 the calendar walks forward and rolls the year",
   [(p.year, p.quarter) for p in _plans] == [(2026, 4), (2027, 1), (2027, 2), (2027, 3)])
ck("J2 a closed quarter is marked decided and an open one is not — an open ratio can still rise",
   _plans[0].decided is True and _plans[1].decided is False)
ck("J3 the calendar carries one window per declared policy, in the declared order",
   [w.metric_key for w in _plans[0].windows] == [p["metric_key"] for p in POLICIES])
ck("J4 every window on the calendar is the one window_months gives — no second derivation",
   all(w.months == mb.window_months(p, year=2026, quarter=4)
       for w, p in zip(_plans[0].windows, POLICIES)))
ck("J5 the band a quarter prices is the one application_window gives",
   (_plans[0].applies_from, _plans[0].applies_to)
   == mb.application_window(POLICIES[0], year=2026, quarter=4))
ck("J6 a calendar nobody declared a window for is REFUSED, not drawn empty",
   raises(lambda: mb.calendar(policies=[], year=2026, quarter=4, count=1)))

_wex = mb.worked_example(J_ROWS, policy=POLICIES[0], grid=GRID, year=2026, quarter=4,
                         store_size_key=SIZE)
_reading = mb.measure(J_ROWS, policy=POLICIES[0], year=2026, quarter=4)
ck("J7 THE EXAMPLE AGREES WITH THE MEASUREMENT BECAUSE IT IS THE MEASUREMENT — one path, not two",
   (_wex.numerator, _wex.denominator, _wex.rate)
   == (_reading.numerator, _reading.denominator, _reading.rate))
ck("J8 its per-month breakdown SUMS to that measurement, so the steps cannot drift from the total",
   sum(s.counted for s in _wex.steps) == _reading.denominator
   and sum(s.reached for s in _wex.steps) == _reading.numerator)
_empty = mb.worked_example([], policy=POLICIES[0], grid=GRID, year=2026, quarter=4,
                           store_size_key=SIZE)
ck("J9 WITH NOTHING MEASURED IT SHOWS NOTHING AND SAYS SO — a made-up example reads as a real one",
   _empty.steps == [] and _empty.rate is None and _empty.bracket is None and _empty.why)
ck("J10 the store size is a REQUIRED argument, so a caller that has not asked the org cannot answer",
   raises_type_error(lambda: mb.worked_example(J_ROWS, policy=POLICIES[0], grid=GRID,
                                               year=2026, quarter=4)))
ck("J11 a size band nobody declared is refused BEFORE any figure is shown",
   raises(lambda: mb.worked_example(J_ROWS, policy=POLICIES[0], grid=GRID, year=2026, quarter=4,
                                    store_size_key="never declared by this tenant")))

# ===================================================================== §H negative controls
print("\n§H  NEGATIVE CONTROLS — each proves a check above can go red")

_nine = dict(SEVEN, lookback_months=9)
ck("H1 a different look-back really moves the window, so B1 is measuring something",
   mb.window_months(_nine, year=2026, quarter=4) == [(2026, 1), (2026, 2), (2026, 3)])
_two = dict(SEVEN, window_months=2)
ck("H2 a different window length really shortens it",
   len(mb.window_months(_two, year=2026, quarter=4)) == 2)
_floor = dict(SEVEN, min_activations=17)
ck("H3 raising the floor really invalidates the manual's own example",
   mb.measure(EXAMPLE, policy=_floor, year=2026, quarter=4).valid is False)
_strict = [dict(GRID[0], min_rate={"7MR": 0.99, "4MR": 0.99})] + GRID[1:]
ck("H4 a different grid really gives a different bracket, so no threshold is in the code",
   mb.bracket_for(_p, grid=_strict, store_size_key="s3") == "Bracket 2")
_offset = dict(SEVEN, apply_offset_days=0)
ck("H5 a different offset really moves the application date",
   mb.application_window(_offset, year=2026, quarter=4)[0] ==
   __import__("datetime").date(2026, 12, 31))
ck("H6 reversing the declared order really changes which window is used",
   mb.resolve(_better_on_four, policies=[FOUR, SEVEN], grid=GRID, year=2026, quarter=4,
              store_size_key="s3").metric_key == "4MR")
ck("H7 the fixture's own brackets differ, so §C and §H4 cannot pass by coincidence",
   len({g["bracket"] for g in GRID}) == len(GRID))
ck("H8 the narrower list really is narrower, so §I3 is not comparing a list with itself",
   set(cec.RUNG_KIND_COLUMNS) < set(cec.SCHEMA_MAY_LAG_COLUMNS))
ck("H10 (control) a different offset really moves the calendar's application band, so §J5 is live",
   mb.calendar(policies=[dict(POLICIES[0], apply_offset_days=1)], year=2026, quarter=4,
               count=1)[0].applies_from
   != mb.calendar(policies=POLICIES, year=2026, quarter=4, count=1)[0].applies_from)
ck("H11 (control) fewer reached really moves the example's bracket, so §J7 is not a constant",
   mb.worked_example([dict(row, reached={POLICIES[0]["replenishments_required"]: 0})
                      for row in J_ROWS],
                     policy=POLICIES[0], grid=GRID, year=2026, quarter=4,
                     store_size_key=SIZE).bracket != _wex.bracket)
ck("H9 (control) §G6 really can go red — the needle it hunts is found in a line that has one",
   bool([w for w in _NUMBER_WORDS
         if re.search(r"\b" + w + r"\b", 'the minimum of fifteen ({minimum})', re.I)]))

print("\n%d passed, %d failed" % (P, F))
sys.exit(1 if F else 0)
