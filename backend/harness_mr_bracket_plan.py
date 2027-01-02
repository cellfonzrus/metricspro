"""DB-FREE PROOF: the payments are not the lines, and a plan nobody can execute is not a plan
(index §COMMCALC-145.4).

★ THE DEFECT THIS LOCKS OUT. "How many do we need" is almost always answered by multiplying a line
count by one, and that understates the cost of every line that is more than one replenishment short.
A line already several payments in is CHEAPER to finish than one that has made a single payment, so
the cheapest path takes the deepest lines first and the payment count exceeds the line count. §B
measures that the two differ on a fixture built so they cannot agree by coincidence.

★ AND THE SECOND ONE, WHICH IS WORSE BECAUSE IT LOOKS LIKE AN ANSWER. A replenishment happens once a
month, so a line five payments short with three months left in the quarter cannot reach the depth at
any price. Including it prices a plan nobody can execute — and that reads as a plan. §C proves those
lines are counted and named rather than spent.

★ AND THE THIRD, WHICH ALREADY HAPPENED BY HAND IN THIS PROJECT'S ANALYSIS. The lines to clear are
rounded UP: at a floor of 0.44 over a denominator of 300 the line is 132, not 131.99, and rounding
down reports arrival before it has happened. Same direction as `distance_to`, and §D holds them to
each other so one cannot be changed without the other.

★ AND THE FOURTH: A COST NOBODY STATED. The platform does not know a tenant's minimum access charge.
With no price there is NO cost — never 0.00, which reads as free. A price of 0.00 is a FIGURE and is
kept as one. §E is both halves of that.

No client, no network, no clock.
"""
import ast
import inspect
import math
import pathlib

from app.modules.commcalc import mr_bracket as mb
from app.modules.commcalc import mr_bracket_plan as mp

P = F = 0


def ck(label, cond):
    global P, F
    if cond:
        P += 1
        print("  ok   %s" % label)
    else:
        F += 1
        print("  FAIL %s" % label)


def raises(exc, fn):
    try:
        fn()
    except exc:
        return True
    except Exception:
        return False
    return False


SRC = pathlib.Path(inspect.getsourcefile(mp)).read_text()
TREE = ast.parse(SRC)
HERE = pathlib.Path(inspect.getsourcefile(mp)).parent
PAGES = HERE.parent.parent.parent.parent / "frontend" / "src" / "app" / "(platform)" / "commcalc"
COMPONENT = (HERE.parent.parent.parent.parent / "frontend" / "src" / "components" / "commcalc"
             / "BracketGrid.tsx")

POLICY = {"metric_key": "deep", "replenishments_required": 7, "lookback_months": 8,
          "window_months": 3, "min_activations": 15, "apply_offset_days": 14, "sort_order": 1}
GRID = [{"store_size_key": "s", "bracket": "top", "min_rate": {"deep": 0.57}},
        {"store_size_key": "s", "bracket": "mid", "min_rate": {"deep": 0.44}},
        {"store_size_key": "s", "bracket": "low", "min_rate": {"deep": 0.0}}]
#: 100 a month: 40 reached the depth, 30 are one payment short, 20 two, 10 three.
ROWS = [{"year": 2026, "month": m, "location": "L", "activations": 100, "ratio_excluded": 0,
         "reached": {7: 40, 6: 70, 5: 90, 4: 100}} for m in (2, 3, 4)]


#: A SECOND FIXTURE, whose gap is deliberately LARGER than the one-payment pool. The first cannot
#: show that payments exceed lines, because a gap the cheapest pool can cover is all single payments
#: — which is the coincidence §I3 and §B1 would otherwise pass on.
DEEP_GAP = [{"year": 2026, "month": m, "location": "L", "activations": 100, "ratio_excluded": 0,
             "reached": {7: 20, 6: 50, 5: 80, 4: 100}} for m in (2, 3, 4)]


def _plan(**kw):
    args = dict(policy=POLICY, grid=GRID, year=2026, quarter=4, store_size_key="s",
                target_bracket="mid", months_left=6)
    args.update(kw)
    rows = args.pop("rows", ROWS)
    return mp.plan(rows, **args)


# ===================================================================== §A the pool
print("\n§A  THE POOL IS ONE OF THE FILE'S COLUMNS MINUS THE NEXT — nothing is modelled")

_pool = mp.funnel(ROWS, policy=POLICY, year=2026, quarter=4)
ck("A1 one payment short = reached(6) - reached(7), over the whole window",
   _pool[1] == (70 - 40) * 3)
ck("A2 two short = reached(5) - reached(6)", _pool[2] == (90 - 70) * 3)
ck("A3 three short = reached(4) - reached(5)", _pool[3] == (100 - 90) * 3)
ck("A4 a depth the file does not carry is ABSENT from the pool, never an empty one — a month that "
   "has not reached a depth has not churned at it either",
   2 not in mp.funnel([dict(r, reached={7: 40, 6: 70}) for r in ROWS],
                      policy=POLICY, year=2026, quarter=4))
ck("A5 an undeclared policy refuses rather than reading a pool nobody declared",
   raises(mb.NotDeclared, lambda: mp.funnel(ROWS, policy=None, year=2026, quarter=4)))
ck("A6 the window is `mr_bracket.window_months`' answer, not a second derivation",
   "_mb.window_months(" in SRC and "lookback_months" not in SRC.split('"""')[-1])


# ===================================================================== §B payments != lines
print("\n§B  THE PAYMENTS ARE NOT THE LINES — the answer this screen replaces")

_big = _plan(rows=DEEP_GAP, target_bracket="top")
ck("B1 a gap larger than the one-payment pool costs MORE payments than lines",
   _big.payments_needed is not None and _big.lines_short is not None
   and _big.payments_needed > _big.lines_short)
ck("B2 and the difference is real, not rounding: %r payments for %r lines"
   % (_big.payments_needed, _big.lines_short),
   _big.payments_needed - _big.lines_short >= _big.by_depth.get(2, 0))
ck("B3 the deepest lines are spent FIRST — a small gap is closed entirely out of the cheapest pool",
   set(_plan().by_depth) == {1})
ck("B4 the breakdown IS the payment count, so a reader can check it rather than take it",
   sum(int(d) * n for d, n in _big.by_depth.items()) == _big.payments_needed)
ck("B5 and the breakdown's lines are exactly the gap — no line is spent twice and none is skipped",
   sum(_big.by_depth.values()) == _big.lines_short)


# ===================================================================== §C reachability
print("\n§C  A LINE THE MONTHS HAVE RUN OUT ON IS NAMED, NEVER SPENT")

_tight = _plan(rows=DEEP_GAP, target_bracket="top", months_left=1)
ck("C1 only lines within the months remaining are drawn on",
   all(int(d) <= 1 for d in _tight.by_depth))
ck("C2 the rest are COUNTED and reported rather than quietly dropped",
   _tight.unreachable_lines > 0)
ck("C3 a gap the remaining months cannot close is REFUSED in words, not priced",
   _plan(rows=[dict(r, reached={7: 1}) for r in ROWS],
         target_bracket="top", months_left=1).reachable is False)
ck("C4 ... and that refusal carries no payment count, because a number there reads as a plan",
   _plan(rows=[dict(r, reached={7: 1}) for r in ROWS],
         target_bracket="top", months_left=1).payments_needed is None)
ck("C5 a closed quarter has no months left, so its plans are OUT OF REACH rather than cheap",
   _plan(target_bracket="top", months_left=0).reachable is False)


# ===================================================================== §D rounded up
print("\n§D  THE LINES TO CLEAR ARE ROUNDED UP — the same direction as the distance")

_mid = _plan()
ck("D1 ceil(0.44 x 300) = 132, and 131 would report arrival one line early",
   _mid.numerator_needed == math.ceil(0.44 * 300) == 132)
_reading = mb.measure(ROWS, policy=POLICY, year=2026, quarter=4)
_dist = mb.distance_to(_reading, grid=GRID, store_size_key="s")
ck("D2 planning to the NEXT band agrees with `distance_to` exactly — one question, not two",
   _plan(target_bracket=_dist.next_bracket).lines_short == _dist.lines_short)
ck("D3 a location already in the band needs nothing AND says which of the two it is",
   _plan(rows=[dict(r, reached={7: 90, 6: 95, 5: 100}) for r in ROWS]).already_there is True)
ck("D4 ... with zero payments, which is a FIGURE here and not an absence",
   _plan(rows=[dict(r, reached={7: 90, 6: 95, 5: 100}) for r in ROWS]).payments_needed == 0)
ck("D5 an unmeasurable window has NO plan, not a plan of zero",
   _plan(rows=[]).payments_needed is None and _plan(rows=[]).why)
ck("D6 a band nobody declared REFUSES rather than being chosen for the user",
   raises(mb.NotDeclared, lambda: _plan(target_bracket="a band nobody declared")))


# ===================================================================== §E the cost
print("\n§E  NO COST WITHOUT A PRICE, AND ZERO IS A PRICE")

ck("E1 no price, no cost — never 0.00, which reads as free", _plan().cost is None)
ck("E2 a price prices the payments it was given and nothing else",
   _plan(price_per_payment=25.0).cost == round(_plan().payments_needed * 25.0, 2))
ck("E3 a price of zero is a FIGURE and is kept as one", _plan(price_per_payment=0.0).cost == 0.0)
ck("E4 a refused plan carries no cost either, whatever the price",
   _plan(rows=[dict(r, reached={7: 1}) for r in ROWS], target_bracket="top", months_left=1,
         price_per_payment=25.0).cost is None)
_ROUTER = (HERE / "router.py").read_text()
ck("E5 the endpoint reads the price from the CALLER and holds none of its own",
   "def _mrp_price" in _ROUTER and "price_per_payment" in _ROUTER)
ck("E6 ... and an unparseable price is no price rather than zero",
   "_mrp_price" in _ROUTER and "return None" in _ROUTER.split("def _mrp_price")[1][:700])


_PLAN_EP = _ROUTER.split('@router.get("/mr-bracket-plan")')[1].split("@router.")[0]
ck("E7 what a band WOULD pay is the ONE composer's answer with the band as an argument — a second "
   "derivation of 'what a month pays' would drift from Screen 3 on the first rate change",
   "override_bracket=" in _PLAN_EP and "_mrp_price" in _PLAN_EP)
ck("E8 ... run TWICE over the SAME month, so the gain is a difference and not two estimates",
   _PLAN_EP.count("mrp.project(") == 2)
ck("E9 ... and an absence on either side is an absence on the difference, never a gain of zero",
   'if now_total is None or then_total is None' in _PLAN_EP)


ck("E10 the endpoint asks the feed for the SHALLOWER depths too, through the one home that names "
   "them — carrying only the required depth leaves every pool absent, so every gap reads "
   "'cannot be reached' for a location holding hundreds of lines one payment away",
   "funnel_depths(" in _PLAN_EP)
ck("E11 ... and it does not spell that list itself",
   "STORED_DEPTHS" not in _PLAN_EP and "range(" not in _PLAN_EP)


# ===================================================================== §F per location
print("\n§F  EACH LOCATION IS PLANNED ON THE WINDOW THAT GOVERNS IT")

_mixed = ROWS + [dict(r, location="M", reached={7: 10, 6: 20, 5: 30}) for r in ROWS]
_plans = mp.plan_by_location(_mixed, policies=[POLICY], grid=GRID, year=2026, quarter=4,
                             store_size_key="s", target_bracket="mid", months_left=6)
ck("F1 one plan per location", set(_plans) == {"L", "M"})
ck("F2 one location's lines never close another's gap",
   _plans["L"].payments_needed == _plan().payments_needed)
ck("F3 the governing window is `mr_bracket.resolve`'s answer, not this module's — a location "
   "measured on its second metric is planned on THAT metric, or the cost is against a window the "
   "carrier is not using", "_mb.resolve(" in SRC and "def resolve(" not in SRC)
ck("F4 the measurement itself is `measure`'s, so this screen cannot disagree with Screen 2",
   "_mb.measure(" in SRC and "def measure(" not in SRC)
ck("F5 the bands are `_bands`' answer, dereferenced, not re-sorted here",
   "_mb._bands(" in SRC and "def _bands" not in SRC)


# ===================================================================== §G one grid, every screen
print("\n§G  THE GRID IS ONE RENDERING, DEREFERENCED BY EVERY SCREEN THAT SHOWS IT")

ck("G1 the shared component exists", COMPONENT.exists())
_grid_src = COMPONENT.read_text() if COMPONENT.exists() else ""
ck("G2 and its metric COLUMNS come from the declaration's own keys, never a house list",
   "Object.keys(r.min_rate" in _grid_src)
_pages = sorted(p for p in PAGES.glob("mr-bracket*/page.tsx")) if PAGES.exists() else []
_shows = [p for p in _pages if "The bracket grid" in p.read_text()
          or "BracketGrid" in p.read_text()]
ck("G3 every page that shows the grid imports the component: %r"
   % ([p.parent.name for p in _shows],),
   bool(_shows) and all("BracketGrid" in p.read_text() for p in _shows))
ck("G4 and NO page builds a grid table of its own — two tables rendering one declaration drift, "
   "and only one of them grows the day a column is added",
   not [p.parent.name for p in _pages if "min_rate" in p.read_text()
        and "BracketGrid" not in p.read_text()])
# A BARE LOWER BOUND ON A SET THIS FILE DERIVED FROM THE CODE IS A GUARD THAT CAN GO BLIND, and
# harness_derived_subject_sets fails the build for one (§B1): `>= 2` stays green when a page stops
# rendering the grid, as long as two others still do. So the set is PINNED by name. A screen added
# to it is a one-line edit in the same change that adds the screen, which is the point: the edit is
# where somebody reads what the grid is now on.
_GRID_SCREENS = {"mr-bracket", "mr-bracket-plan", "mr-bracket-contacts",
                 "mr-bracket-setup"}          # the editor renders it too (§COMMCALC-147)
ck("G5 exactly the screens declared to show the grid show it, so G3 is never passing over a set "
   "that quietly shrank: %r" % (sorted(p.parent.name for p in _shows),),
   {p.parent.name for p in _shows} == _GRID_SCREENS)


# ===================================================================== §H RULE TWO
print("\n§H  RULE TWO — no carrier, tenant, product or bracket name, in code or in prose")

_VOCAB = ("total wireless", "boost", "verizon", "tracfone", "luxelink", "novawave", "lifeline",
          "cellfonz", "vzone", "7mr", "4mr", "new dealer", "access charge")
_hits = [w for w in _VOCAB if w in SRC.lower()]
ck("H1 no carrier, tenant, metric or bracket vocabulary in the module: %r" % (_hits,), not _hits)
_grid_hits = [w for w in _VOCAB if w in _grid_src.lower()]
ck("H1a ... nor in the shared grid component: %r" % (_grid_hits,), not _grid_hits)

_LITERAL_OK = {0, 1, 2}
_lits = sorted({n.value for n in ast.walk(TREE)
                if isinstance(n, ast.Constant) and isinstance(n.value, (int, float))
                and not isinstance(n.value, bool) and n.value not in _LITERAL_OK})
ck("H2 no number of its own beyond {0, 1, 2}: %r" % (_lits,), not _lits)

_NUMBER_WORDS = ("three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven",
                 "twelve", "fifteen", "twenty", "thirty", "fifty", "hundred")
_word_hits = [(i + 1, w) for i, ln in enumerate(SRC.splitlines()) for w in _NUMBER_WORDS
              if w in ln.lower() and ("%" in ln or "{" in ln)]
ck("H3 no number spelled as a WORD on a line that also interpolates a figure — the sweep above "
   "cannot see 'the minimum of fifteen', which is how one tenant's number reached house prose "
   "once already: %r" % (_word_hits,), not _word_hits)


# ===================================================================== §I negative controls
print("\n§I  NEGATIVE CONTROLS — each proves a check above can go red")

ck("I1 (control) the fixture's pools really differ by depth, so §A cannot pass by coincidence",
   len({_pool[1], _pool[2], _pool[3]}) == 3)
ck("I2 (control) a one-payment-only fixture really WOULD make payments equal lines, so B1 is "
   "measuring something",
   mp.plan([dict(r, reached={7: 40, 6: 100, 5: 100, 4: 100}) for r in ROWS], policy=POLICY,
           grid=GRID, year=2026, quarter=4, store_size_key="s", target_bracket="top",
           months_left=6).payments_needed
   == mp.plan([dict(r, reached={7: 40, 6: 100, 5: 100, 4: 100}) for r in ROWS], policy=POLICY,
              grid=GRID, year=2026, quarter=4, store_size_key="s", target_bracket="top",
              months_left=6).lines_short)
ck("I3 (control) more months really DO reach more lines — §C is not passing on an empty pool",
   _plan(rows=DEEP_GAP, target_bracket="top", months_left=6).by_depth
   != _plan(rows=DEEP_GAP, target_bracket="top", months_left=1).by_depth)
# The measured case from this project's own analysis: 0.57 over a denominator of 238 is 135.66, so
# truncation answers 135 and the true line to clear is 136. 0.44 x 300 lands exactly on 132, which is
# why it cannot serve as this control — a control that cannot go red proves nothing.
ck("I4 (control) truncating a floor that does NOT land whole gives a different answer, so D1 is "
   "measuring the rounding", int(0.57 * 238) != math.ceil(0.57 * 238) == 136)
ck("I5 (control) a planted carrier name WOULD be seen by H1",
   any(w in "a module naming Total Wireless".lower() for w in _VOCAB))
ck("I6 (control) a planted literal WOULD be seen by H2",
   [n for n in ast.walk(ast.parse("x = 25.0\n"))
    if isinstance(n, ast.Constant) and n.value not in _LITERAL_OK])
ck("I7 (control) a planted hand-built grid table WOULD be seen by G4",
   "min_rate" in "const cells = rows.map(r => r.min_rate)"
   and "BracketGrid" not in "const cells = rows.map(r => r.min_rate)")
ck("I7a (control) a composer that can take a band with NOTHING calling it would be seen by E7 — "
   "the registry-before-its-callers defect, which has shipped here three times",
   "override_bracket=" not in "got = mrp.project(acts, retention_rows=rows)")
ck("I7b (control) the required depth ALONE really does leave the funnel empty, so E10 is measuring "
   "the defect and not a preference",
   not mp.funnel([dict(r, reached={7: 40}) for r in ROWS], policy=POLICY, year=2026, quarter=4))
ck("I8 (control) the two bands of the fixture really require different numerators, so D2 is not "
   "comparing a thing with itself",
   _plan(target_bracket="mid").numerator_needed != _plan(target_bracket="top").numerator_needed)

print("\n%d passed, %d failed" % (P, F))
raise SystemExit(1 if F else 0)
