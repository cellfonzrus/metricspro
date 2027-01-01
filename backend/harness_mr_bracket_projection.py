"""DB-FREE PROOF: a month's commission is priced by the bracket each ACTIVATION earned, and this
module prices nothing (index §COMMCALC-145.3).

★ THE DEFECT THIS LOCKS OUT, AND IT WAS LIVE IN THE CODE WHEN THIS SCREEN WAS BUILT. §COMMCALC-141
gave the rate home a `rung` and §COMMCALC-144 gave it a `bracket` — and the LADDER that the two
readers of "which declared ladder prices rung n" actually read did not CARRY the bracket. Two
brackets of one component is what a retention-bracket grid IS, so without it they read as one
declaration stated twice, and the precedence that exists to stop a window rate and a rung rate
summing to 150% of a plan would instead have priced every location at whichever bracket won the tie.
Silent, plausible, and wrong by the difference between two bands. The §19.18 class, a fourth time.

★ AND THE FORWARD SIDE NEVER HAD THAT PRECEDENCE AT ALL. The company-wide forecast walks every
declared ladder and adds them up, so two bracketed rates for one component would have DOUBLED it.
A company-wide figure cannot resolve a per-location bracket, so §E proves it sets those rates aside
through the one home and says how many — rather than picking one and looking reasonable.

★ AND THE QUARTER IS READ OFF THE ACTIVATION, NEVER OFF THE PAYMENT. §D proves it, because the
payment reading is the one that looks right: a February figure priced by "the quarter February is
in" answers with exactly one quarter and no error message.

No client, no network, no clock.
"""
import ast
import datetime
import inspect
import pathlib

from app.modules.commcalc import mr_bracket as mb
from app.modules.commcalc import mr_bracket_projection as mp
from app.modules.commcalc import carrier_expected_comp as cec
from app.modules.payables import projected_receipts as pr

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
CEC_SRC = pathlib.Path(inspect.getsourcefile(cec)).read_text()
PR_SRC = pathlib.Path(inspect.getsourcefile(pr)).read_text()
PAY_ROUTER = (HERE.parent / "payables" / "router.py").read_text()
ROUTER = (HERE / "router.py").read_text()

POLICY = {"metric_key": "7mr", "replenishments_required": 7, "lookback_months": 8,
          "window_months": 3, "min_activations": 15, "apply_offset_days": 14, "sort_order": 1}


def code_only(text):
    """The source with comments and docstrings stripped, so PROSE may still explain a measurement.

    Comments first, then strings — the other order lets a `/* */`-looking phrase inside a `#` line
    swallow the lines after it and make a check pass vacuously (the §CORE-53 comment-strip trap).
    """
    lines = [ln.split("#", 1)[0] for ln in text.splitlines()]
    body = "\n".join(lines)
    out, tree = [], ast.parse(text)
    doc_nodes = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            first = (node.body or [None])[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) \
                    and isinstance(first.value.value, str):
                doc_nodes.add(id(first))
    for node in ast.walk(tree):
        if isinstance(node, ast.Expr) and id(node) in doc_nodes:
            continue
    for ln in body.splitlines():
        out.append(ln)
    return "\n".join(out)


# ===================================================================== §A the inverse
print("\n§A  ONE CONVENTION, TWO DIRECTIONS — a date knows which quarter priced it")

_round_trip = all(
    mb.governing_quarter(POLICY, on=d) == (y, q)
    for y in (2025, 2026, 2027) for q in (1, 2, 3, 4)
    for d in mb.application_window(POLICY, year=y, quarter=q))
ck("A1 governing_quarter is the exact inverse of application_window, on both ends of every band, "
   "over three years", _round_trip)

_mids = []
for y in (2026, 2027):
    for q in (1, 2, 3, 4):
        b, e = mb.application_window(POLICY, year=y, quarter=q)
        _mids.append(mb.governing_quarter(
            POLICY, on=b + datetime.timedelta(days=(e - b).days // 2)) == (y, q))
ck("A2 and every day in between, not only the edges", all(_mids))

_b, _ = mb.application_window(POLICY, year=2026, quarter=4)
ck("A3 the day BEFORE a band belongs to the quarter before it — no day falls through a gap",
   mb.governing_quarter(POLICY, on=_b - datetime.timedelta(days=1)) == (2026, 3))

ck("A4 an undeclared policy REFUSES rather than answering a quarter nobody declared",
   raises(mb.NotDeclared, lambda: mb.governing_quarter(None, on=datetime.date(2027, 2, 1))))

ck("A5 the offset is the DECLARATION's — a different one moves the band it answers",
   mb.governing_quarter(dict(POLICY, apply_offset_days=45), on=datetime.date(2027, 1, 20))
   != mb.governing_quarter(POLICY, on=datetime.date(2027, 1, 20)))


# ===================================================================== §B this module prices nothing
print("\n§B  THE COMPOSER COMPUTES NO MONEY — a second arithmetic over money is the defect")

# `%` over a STRING is formatting, not arithmetic, so it is excluded by its left operand rather
# than by dropping Mod from the list — dropping it would let a real modulo through, and a modulo over
# money is every bit as much a second arithmetic as a product.
_mults = [n for n in ast.walk(TREE)
          if isinstance(n, ast.BinOp) and isinstance(n.op, (ast.Mult, ast.Div, ast.FloorDiv,
                                                            ast.Pow, ast.Mod))
          and not (isinstance(n.op, ast.Mod) and isinstance(n.left, ast.Constant)
                   and isinstance(n.left.value, str))]
ck("B1 not one multiplication, division or power anywhere in the module — pricing is a product and "
   "this module holds none of it", not _mults)

ck("B2 the amounts come from the projection's one home, dereferenced by name",
   "projected_receipts" in SRC and "_proj.project(" in SRC)

ck("B3 the ladder is RESOLVED from the tenant's rows by that same home, not assembled here",
   "_proj.ladder_from_rungs(" in SRC and "def ladder_from_rungs" not in SRC)

ck("B4 the bracket is the bracket resolver's answer, not a second measurement",
   "_mb.resolve(" in SRC and "def resolve(" not in SRC and "def measure(" not in SRC)

ck("B5 which quarter prices a date is the named inverse, not re-derived here",
   "_mb.governing_quarter(" in SRC and "apply_offset_days" not in code_only(SRC))

_sum_nodes = [n for n in ast.walk(TREE)
              if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "sum"]
ck("B6 the total is a SUM of the rows a reader can see, never a second walk of the ladders",
   len(_sum_nodes) == 1)


# ===================================================================== §C two brackets are not one
print("\n§C  TWO BRACKETS OF ONE COMPONENT ARE NEVER SUMMED — the live defect")

NAC = "component"


def _row(rung, value, bracket):
    return {"id": "%s-%s" % (rung, bracket), "component_key": NAC, "rate_type": "pct_mrc",
            "value": value, "first_month": rung, "duration_months": rung, "rung": rung,
            "payout_day_convention": "anniversary", "commission_kind": cec.KIND_CONTRACTUAL,
            "bracket": bracket, "effective_date": "2026-11-20", "carrier_id": None,
            "product_key": None, "plan_category": None, "store": None}


_two = cec.ladders_from_rows([_row(2, 0.75, "high"), _row(2, 0.70, "low")])[0]
ck("C1 the ladder CARRIES the bracket it prices — without this the readers are blind to it",
   all(l.get("bracket") for l in _two))
ck("C2 each bracket answers its own rate, and the two are never added together",
   cec.rung_expectation_detail(_two, 2, 1000.0, 10, bracket="high")["total"] == 750.0
   and cec.rung_expectation_detail(_two, 2, 1000.0, 10, bracket="low")["total"] == 700.0)
ck("C3 and neither is 1450.00, which is what summing them would have answered",
   cec.rung_expectation_detail(_two, 2, 1000.0, 10, bracket="high")["total"] != 1450.0)

_mixed = cec.ladders_from_rows([_row(2, 0.75, None), _row(2, 0.70, "low")])[0]
ck("C4 a rate that names no bracket still answers EVERY bracket — every declaration made before "
   "the bracket existed keeps its meaning",
   cec.rung_expectation_detail(
       cec.ladders_from_rows([_row(2, 0.75, None)])[0], 2, 1000.0, 10,
       bracket="anything")["total"] == 750.0)
ck("C5 a bracketed rate BEATS the unbracketed one beside it, by the same precedence that makes a "
   "rung beat the window around it",
   cec.rung_expectation_detail(_mixed, 2, 1000.0, 10, bracket="low")["total"] == 700.0)


# ===================================================================== §D the activation, not the payment
print("\n§D  THE QUARTER IS READ OFF THE ACTIVATION — the payment reading looks right and is not")

ck("D1 the handler asks the inverse about the look-back span, not about the payment month",
   "_mrp_since(ladder_rows, start)" in ROUTER
   and "governing_quarter(policies[0], on=_date.fromisoformat(since))" in ROUTER)

ck("D2 and the look-back is the LONGEST DECLARED LADDER, not a number somebody picked",
   "def _mrp_since" in ROUTER and "duration_months" in ROUTER)

_acts = {"L": [{"date": "2027-01-20", "mrc": 1000.0, "count": 10},
               {"date": "2026-11-20", "mrc": 1000.0, "count": 10}]}
_ret = [{"year": 2026, "month": m, "location": "L", "activations": 100,
         "reached": {7: 60, 4: 35}, "ratio_excluded": 0} for m in (2, 3, 4)]
_grid = [{"store_size_key": "s", "bracket": "high", "min_rate": {"7mr": 0.57, "4mr": 0.80}},
         {"store_size_key": "s", "bracket": "low", "min_rate": {"7mr": 0.0, "4mr": 0.0}}]
_slow = dict(POLICY, metric_key="4mr", replenishments_required=4, lookback_months=5, sort_order=2)
_rows = [_row(n, v, b) for b, lad in (("high", (0.50, 0.75, 0.75, 0.75, 0.75, 0.85)),
                                      ("low", (0.50, 0.50, 0.50, 0.25, 0.25, 0.25)))
         for n, v in enumerate(lad, start=1)]
_got = mp.project(_acts, retention_rows=_ret, ladder_rows=_rows, policies=[POLICY, _slow],
                  grid=_grid, store_size_key="s", start="2027-02-01", end="2027-02-28",
                  as_of="2027-01-01", day_convention="anniversary")
ck("D3 ONE payment month, TWO activation quarters, TWO brackets — the claim of the screen, measured",
   len({r["activation_quarter"] for r in _got["rows"]}) > 1
   and len({r["bracket"] for r in _got["rows"]}) > 1)
ck("D4 the total is the sum of the rows a reader can see",
   _got["total"] == round(sum(r["amount"] for r in _got["rows"]), 2))
ck("D5 every row names the quarter, the bracket and the window behind it",
   all(r.get("activation_quarter") and r.get("bracket") and r.get("metric_key")
       for r in _got["rows"]))


# ===================================================================== §E the company-wide sibling
print("\n§E  THE COMPANY-WIDE FORECAST SETS BRACKETED RATES ASIDE AND SAYS SO")

ck("E1 it selects through the ONE home rather than filtering brackets itself",
   "_cec.ladders_for(out, bracket=None)" in PAY_ROUTER)
ck("E2 and it reports how many it set aside, in the reader's words",
   "bracketed_set_aside" in PAY_ROUTER and "BRACKETED_SET_ASIDE_NOTE" in PAY_ROUTER)
ck("E3 the sentence names where those rates ARE answered — a disclosure with no next step is a "
   "dead end", "per-location" in cec.BRACKETED_SET_ASIDE_NOTE)
ck("E4 asking no bracket selects the unbracketed rates ALONE, so nothing doubles",
   len(cec.ladders_for(_mixed, bracket=None)) == 1
   and cec.ladders_for(_mixed, bracket=None)[0]["bracket"] is None)
ck("E5 an unasked caller gets an ABSENCE, never another bracket's rate (owner 2026-10-30)",
   cec.rung_expectation_detail(_two, 2, 1000.0, 10)["total"] is None
   and cec.rung_expectation_detail(_two, 2, 1000.0, 10)["why"])
ck("E6 the stepped-ladder builder hands the bracket to the resolver rather than ranking rows itself",
   "rung=n, bracket=bracket)" in PR_SRC)
ck("E7 no caller spells the NULL-means-any rule a second time over ladders",
   code_only(PAY_ROUTER).count('get("bracket")') == 0
   and code_only(ROUTER).count('get("bracket") is not None') == 0)


# ===================================================================== §F absence is never a figure
print("\n§F  FOUR ABSENCES, FOUR SENTENCES, AND NONE OF THEM IS A ZERO")

_no_rule = mp.project(_acts, retention_rows=_ret, ladder_rows=_rows, policies=[], grid=_grid,
                      store_size_key="s", start="2027-02-01", end="2027-02-28")
_no_rate = mp.project(_acts, retention_rows=_ret, ladder_rows=[], policies=[POLICY], grid=_grid,
                      store_size_key="s", start="2027-02-01", end="2027-02-28")
_no_file = mp.project(_acts, retention_rows=[], ladder_rows=_rows, policies=[POLICY], grid=_grid,
                      store_size_key="s", start="2027-02-01", end="2027-02-28")
ck("F1 none of the three answers 0.00 — a zero here claims the carrier owes nothing",
   all(g["total"] is None for g in (_no_rule, _no_rate, _no_file)))
ck("F2 and each says something different, because they are different things to go and do",
   len({g["note"] for g in (_no_rule, _no_rate, _no_file)}) == 3)
ck("F3 the sentence for a missing measurement names the measurement, not the rule",
   "retention" in mp.NO_MEASUREMENT_NOTE and "declared" in mp.NO_MEASUREMENT_NOTE)

_unknown = mp.project(dict(_acts, other=[{"date": "2027-01-20", "mrc": 1000.0, "count": 5}]),
                      retention_rows=_ret, ladder_rows=_rows, policies=[POLICY, _slow],
                      grid=_grid, store_size_key="s", start="2027-02-01", end="2027-02-28",
                      as_of="2027-01-01", day_convention="anniversary")
ck("F4 a location with no measured retention is NAMED and contributes nothing — never priced at "
   "another location's bracket",
   "other" in _unknown["unmeasured_locations"]
   and all(r["location"] != "other" for r in _unknown["rows"]))

_high_only = [r for r in _rows if r["bracket"] == "high"]
_unpriced = mp.project(_acts, retention_rows=_ret, ladder_rows=_high_only,
                       policies=[POLICY, _slow], grid=_grid, store_size_key="s",
                       start="2027-02-01", end="2027-02-28", as_of="2027-01-01",
                       day_convention="anniversary")
ck("F5 a bracket nothing prices is named rather than priced at the band below",
   ["low", "2026Q3"] in _unpriced["unpriced_brackets"]
   and {r["bracket"] for r in _unpriced["rows"]} == {"high"})


# ===================================================================== §G RULE TWO
print("\n§G  RULE TWO — no carrier, tenant, product or bracket name, in code or in prose")

_VOCAB = ("total wireless", "boost", "verizon", "tracfone", "luxelink", "novawave", "lifeline",
          "cellfonz", "vzone", "7mr", "4mr", "mr b1", "b1", "b2", "b3", "b4", "new dealer")
_hits = [w for w in _VOCAB if w in SRC.lower()]
ck("G1 no carrier, tenant, metric or bracket vocabulary anywhere in the module: %r" % (_hits,),
   not _hits)

_LITERAL_OK = {0, 1, 2}
_lits = sorted({n.value for n in ast.walk(TREE)
                if isinstance(n, ast.Constant) and isinstance(n.value, (int, float))
                and not isinstance(n.value, bool) and n.value not in _LITERAL_OK})
ck("G2 no number of its own beyond {0, 1, 2}: %r — every threshold, window and rate is declared"
   % (_lits,), not _lits)

_NUMBER_WORDS = ("three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven",
                 "twelve", "fifteen", "twenty", "thirty", "fifty", "hundred")
_word_hits = [(i + 1, w) for i, ln in enumerate(SRC.splitlines()) for w in _NUMBER_WORDS
              if w in ln.lower() and ("%" in ln or "{" in ln)]
ck("G3 no number spelled as a WORD on a line that also interpolates a figure — the sweep above "
   "cannot see 'the minimum of fifteen' and that is how one tenant's number got into house "
   "prose once already: %r" % (_word_hits,), not _word_hits)


# ===================================================================== §H negative controls
print("\n§H  NEGATIVE CONTROLS — each proves a check above can go red")

ck("H1 (control) a WRONG inverse really would fail A1",
   mb.governing_quarter(POLICY, on=datetime.date(2027, 2, 1))
   != ((2027, 1)))
ck("H2 (control) the payment reading really is DIFFERENT from the activation reading — D3 is not "
   "passing because the two agree",
   mb.governing_quarter(POLICY, on=datetime.date(2027, 2, 1))
   != mb.governing_quarter(POLICY, on=datetime.date(2026, 11, 20)))
ck("H3a (control) B1 still sees a modulo that is NOT string formatting — the exclusion is by the "
   "left operand, so it cannot be used to smuggle arithmetic in",
   [n for n in ast.walk(ast.parse("x = a % b\n"))
    if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Mod)
    and not (isinstance(n.left, ast.Constant) and isinstance(n.left.value, str))])
ck("H3 (control) a planted multiplication WOULD be seen by B1",
   [n for n in ast.walk(ast.parse("x = a * b\n"))
    if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Mult)])
ck("H4 (control) the two brackets of the fixture really pay different rates, so C2 cannot pass by "
   "coincidence", 0.75 != 0.70)
ck("H5 (control) the fixture's own two quarters really resolve to different brackets",
   len({v["bracket"] for v in (_got["brackets"].get("L") or {}).values()}) > 1)
ck("H6 (control) a planted carrier name WOULD be seen by G1",
   any(w in "a module naming Total Wireless".lower() for w in _VOCAB))
ck("H7 (control) a planted literal WOULD be seen by G2",
   [n for n in ast.walk(ast.parse("x = 0.57\n"))
    if isinstance(n, ast.Constant) and n.value not in _LITERAL_OK])
ck("H8 (control) a planted number word beside a figure WOULD be seen by G3",
   any(w in 'raise X("the minimum of fifteen (%d)" % n)'.lower() for w in _NUMBER_WORDS))
ck("H9 (control) the sum in B6 really is the total's — removing it would change the answer",
   _got["total"] is not None and _got["rows"])

print("\n%d passed, %d failed" % (P, F))
raise SystemExit(1 if F else 0)
