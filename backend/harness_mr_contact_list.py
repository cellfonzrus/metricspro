"""DB-FREE PROOF: a contact list never claims a finer grain than its evidence, and "can this
company's data name a phone line" has exactly one answer (index §COMMCALC-145.5).

★ THE DEFECT THIS LOCKS OUT IS A LIST OF PHONE NUMBERS NOBODY CAN STAND BEHIND. The measured file
states SHARES by activation month, so a COUNT at a depth is a checkable fact and the identity of the
lines behind it is in no feed this platform holds for that company. A join invented to produce names
would hand a confident, wrong list to someone about to ring customers — and a wrong name is not a
rounding error, it is a call to the wrong person.

★ AND THE SECOND ONE, WHICH IS QUIETER: TWO ANSWERS TO WHETHER A FEED CAN NAME A LINE. The residual
watchdog already asks it, from a declaration that carries the measurement. A screen that asked again
from the same three tables would be a second answer waiting to disagree about whether a whole company
can be told anything at all. §E holds every asker to the one home.

★ AND THE THIRD: ZERO WEARING TWO FACES. "Already in the band", "the months have run out" and "we
could not work it out" all print zero people to contact, and only one of them is good news. §D keeps
them three sentences.

No client, no network, no clock.
"""
import ast
import inspect
import pathlib

from app.modules.commcalc import mr_bracket_plan as _plan
from app.modules.commcalc import mr_contact_list as cl
from app.modules.commcalc import residual_gap as rg

P = F = 0


def ck(label, cond):
    global P, F
    if cond:
        P += 1
        print("  ok   %s" % label)
    else:
        F += 1
        print("  FAIL %s" % label)


SRC = pathlib.Path(inspect.getsourcefile(cl)).read_text()
TREE = ast.parse(SRC)
HERE = pathlib.Path(inspect.getsourcefile(cl)).parent
ROUTER = (HERE / "router.py").read_text()
WATCHDOG = (HERE / "watchdog_router.py").read_text()
RG_SRC = pathlib.Path(inspect.getsourcefile(rg)).read_text()

POLICY = {"metric_key": "deep", "replenishments_required": 7, "lookback_months": 8,
          "window_months": 3, "min_activations": 15, "apply_offset_days": 14, "sort_order": 1}
GRID = [{"store_size_key": "s", "bracket": "top", "min_rate": {"deep": 0.57}},
        {"store_size_key": "s", "bracket": "mid", "min_rate": {"deep": 0.44}},
        {"store_size_key": "s", "bracket": "low", "min_rate": {"deep": 0.0}}]
ROWS = [{"year": 2026, "month": m, "location": "A", "activations": 100, "ratio_excluded": 0,
         "reached": {7: 20, 6: 50, 5: 80, 4: 100}} for m in (2, 3, 4)]


def _list(**kw):
    args = dict(policies=[POLICY], grid=GRID, year=2026, quarter=4, store_size_key="s",
                target_bracket="top", months_left=6, shape=rg.ORDER_LINKED)
    args.update(kw)
    rows = args.pop("retention_rows", ROWS)
    return cl.contact_list(rows, **args)


# ===================================================================== §A the grain
print("\n§A  THE GRAIN IS WHAT THE FEED CAN PROVE, AND NOTHING FINER")

ck("A1 a feed that can name a line gets lines", cl.grain(rg.PER_NUMBER) == cl.PER_LINE)
ck("A2 a feed that cannot gets counts", cl.grain(rg.ORDER_LINKED) == cl.PER_DEPTH)
ck("A3 a shape this version has never heard of buys NO grain it cannot prove — the allowlist "
   "posture, because the cost of being wrong is a list of names to ring",
   cl.grain("a shape from some later version") == cl.PER_DEPTH)
ck("A4 the grain tracks the declaration exactly, so the two cannot drift apart",
   all((cl.grain(s) == cl.PER_LINE) is rg.shape_answers(s)
       for s in (rg.PER_NUMBER, rg.ORDER_LINKED, rg.NO_FEED, "unknown")))
ck("A5 a feed that CAN name a line prints no excuse", cl.why_no_names(rg.PER_NUMBER) == "")
ck("A6 one that cannot prints the measured reason AND what to ask for — a reason with no ask leaves "
   "the reader nowhere", cl.NO_NAMES_NOTE in cl.why_no_names(rg.ORDER_LINKED))
ck("A7 no feed at all is its own sentence, not the other one",
   cl.why_no_names(rg.NO_FEED) != cl.why_no_names(rg.ORDER_LINKED) and cl.why_no_names(rg.NO_FEED))


# ===================================================================== §B the rows
print("\n§B  EVERY COUNT CARRIES WHAT BACKS IT")

_got = _list()
ck("B1 every row with people on it says what backs the number",
   _got["rows"] and all(r["evidence"] for r in _got["rows"] if r["lines"]))
ck("B2 a row's payments are its lines times its depth — a reader can check it rather than take it",
   all(r["payments"] == r["lines"] * r["depth"] for r in _got["rows"] if r["depth"]))
ck("B3 the deepest lines come first, because they are the cheapest to finish",
   [r["depth"] for r in _got["rows"] if r["depth"]]
   == sorted(r["depth"] for r in _got["rows"] if r["depth"]))
ck("B4 the evidence sentence names no table and no column — the reader is the person making the "
   "calls (index §19.38)",
   not any(w in cl.DEPTH_EVIDENCE.lower() for w in ("table", "column", "raw_", "select", "feed ")))
ck("B5 every row states the grain it was built at, so a row cannot be read at the wrong one",
   all(r["grain"] in (cl.PER_LINE, cl.PER_DEPTH) for r in _got["rows"]))


# ===================================================================== §C one set of numbers
print("\n§C  THE NUMBERS ARE SCREEN 4's OWN, NEVER A SECOND FUNNEL")

_p = _plan.plan(ROWS, policy=POLICY, grid=GRID, year=2026, quarter=4, store_size_key="s",
                target_bracket="top", months_left=6)
ck("C1 the payments equal the planner's", _got["payments"] == _p.payments_needed)
ck("C2 the lines equal the planner's", _got["lines"] == _p.lines_short)
ck("C3 the plan is CALLED, not reimplemented — no second funnel in this module",
   "_plan.plan_by_location(" in SRC and "def funnel" not in SRC and "def plan" not in SRC)
ck("C4 and no measurement of its own either", "def measure" not in SRC and "_mb.measure" not in SRC)
ck("C5 one location's lines are never offered to close another's gap",
   len({r["location"] for r in _list(
       retention_rows=ROWS + [dict(r, location="B", reached={7: 1}) for r in ROWS])["rows"]}) == 2)


# ===================================================================== §D three zeroes
print("\n§D  THREE WAYS TO NEED NOBODY, THREE SENTENCES")

_there = _list(retention_rows=[dict(r, reached={7: 90, 6: 95, 5: 100}) for r in ROWS])
_gone = _list(retention_rows=[dict(r, reached={7: 1}) for r in ROWS], months_left=1)
_undeclared = _list(target_bracket="a band nobody declared")
ck("D1 already in the band says so", _there["rows"][0]["why"] == cl.NOTHING_NEEDED)
ck("D2 the months having run out says THAT instead",
   _gone["rows"][0]["why"] and _gone["rows"][0]["why"] != cl.NOTHING_NEEDED)
ck("D3 a band nobody declared refuses in words and lists nobody",
   _undeclared["rows"] == [] and _undeclared["notice"])
ck("D4 ... and carries NO count, because zero there reads as 'nobody to contact'",
   _undeclared["payments"] is None)
ck("D5 the refusal still says why there are no names — both absences can hold at once",
   _undeclared["why_no_names"])
ck("D6 the three sentences are all different", len({_there["rows"][0]["why"],
                                                    _gone["rows"][0]["why"],
                                                    _undeclared["notice"]}) == 3)


# ===================================================================== §E one home for the shape
print("\n§E  WHETHER A FEED CAN NAME A LINE HAS EXACTLY ONE ANSWER")

ck("E1 this module asks the declaration rather than a feed",
   "_rg.shape_answers(" in SRC and "raw_" not in SRC)
ck("E2 the read that picks a company's shape lives beside the shapes it returns",
   "def evidence_shape(" in RG_SRC)
ck("E3 the residual watchdog DEREFERENCES that home rather than deriving it again",
   "_rg.evidence_shape(" in WATCHDOG)
ck("E4 ... and no longer walks the feed tables itself",
   "MI_RESIDUAL, _rg.PER_NUMBER" not in WATCHDOG)
ck("E5 this screen's endpoint reads the same home", "_rg.evidence_shape(" in ROUTER)
ck("E6 the per-line feed is asked FIRST, because a company can hold both families and only one of "
   "them answers", rg._SHAPE_BY_TABLE[0][1] == rg.PER_NUMBER)
ck("E7 the feed names come from the lineage registry, never spelled here",
   "data_lineage_registry" in RG_SRC
   and not [n for n in rg._SHAPE_BY_TABLE if n[0].startswith("raw_")])
# Read from the FUNCTION, not from a slice of the file: a character window is a second thing to keep
# current, and one that silently stops covering the line it was written for.
_SHAPE_FN = inspect.getsource(rg.evidence_shape)
ck("E8 a probe that FAILS is not an absent feed — it is reported and the answer falls to the shape "
   "that cannot answer, never to one that would let a surface claim it checked",
   "return NO_FEED" in _SHAPE_FN and "except Exception" in _SHAPE_FN and "WARN" in _SHAPE_FN)


# ===================================================================== §F RULE TWO
print("\n§F  RULE TWO — no carrier, tenant, product or band name, in code or in prose")

_VOCAB = ("total wireless", "boost", "verizon", "tracfone", "luxelink", "novawave", "lifeline",
          "cellfonz", "vzone", "7mr", "4mr", "new dealer", "access charge")
_hits = [w for w in _VOCAB if w in SRC.lower()]
ck("F1 no carrier, tenant, metric or band vocabulary: %r" % (_hits,), not _hits)
_lits = sorted({n.value for n in ast.walk(TREE)
                if isinstance(n, ast.Constant) and isinstance(n.value, (int, float))
                and not isinstance(n.value, bool) and n.value not in {0, 1, 2}})
ck("F2 no number of its own beyond {0, 1, 2}: %r" % (_lits,), not _lits)
_WORDS = ("three", "four", "five", "six", "seven", "eight", "nine", "ten", "fifteen", "twenty")
_word_hits = [(i + 1, w) for i, ln in enumerate(SRC.splitlines()) for w in _WORDS
              if w in ln.lower() and ("%" in ln or "{" in ln)]
ck("F3 no number spelled as a WORD beside an interpolated figure: %r" % (_word_hits,), not _word_hits)


# ===================================================================== §G negative controls
print("\n§G  NEGATIVE CONTROLS — each proves a check above can go red")

ck("G1 (control) the fixture's feed really CANNOT name a line, so §A2 is not vacuous",
   rg.shape_answers(rg.ORDER_LINKED) is False)
ck("G2 (control) a feed that can really does exist in the declaration, so §A1 is not vacuous",
   rg.shape_answers(rg.PER_NUMBER) is True)
ck("G3 (control) the fixture really needs people, so §B is not passing over an empty list",
   _got["payments"] and _got["lines"])
ck("G4 (control) a planted carrier name WOULD be seen by F1",
   any(w in "a module naming Total Wireless".lower() for w in _VOCAB))
ck("G5 (control) a planted literal WOULD be seen by F2",
   [n for n in ast.walk(ast.parse("x = 55\n"))
    if isinstance(n, ast.Constant) and n.value not in {0, 1, 2}])
ck("G6 (control) a planted second derivation of the shape WOULD be seen by E4",
   "MI_RESIDUAL, _rg.PER_NUMBER" in "for t, s in ((_lineage.MI_RESIDUAL, _rg.PER_NUMBER),)")
ck("G6a (control) reading the function really does reach its last line, which a 1,600-character "
   "window of the file did not — this check was red for that reason before it was fixed",
   _SHAPE_FN.strip().endswith("return NO_FEED"))
ck("G7 (control) the three zero-sentences really are reachable from this fixture, so §D is not "
   "comparing absent values",
   _there["rows"] and _gone["rows"] and _undeclared["notice"])

print("\n%d passed, %d failed" % (P, F))
raise SystemExit(1 if F else 0)
