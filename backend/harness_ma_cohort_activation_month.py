"""PROOF + LOCK — every trailing payment is tied back to the ACTIVATION MONTH that earned it, and
the EXPECTED figure beside it rests on a DECLARATION rather than on a rate in the code
(index §COMMCALC-140).

OWNER, 2026-12-22, reading the per-store Commission Received report: *"i need to see in teh m2-m6
columns the amount of money paid for the activations done in the previous months, for a given store,
the actiuvaiton done in january are m1 and the commisison recd for the same nunmber in feb is m2 and
so forth so if the foirst month the mrc is 50 we got paid $25 and the second month we got paid
$37.5, so if we did 100 activaiton in januray on $50 plans then comm for jan should be 2500 and feb
should be 3750 now in march the comm i sshoukd receive should be m1 for feb and m2 for feb and m3 for
jan and so forth for the following months"*.

WHAT WAS WRONG, AS A CLASS. Not a wrong number — a missing KEY. The report's M1..M6 columns are
summed over the whole window, so one column reads as one month's pay when it is as many cohorts' pay
as the window is long, and nothing said which activation month a trailing dollar belonged to. Every
fact needed to say it already had a home; no surface asked.

WHAT THIS PROGRAM PROVES (A-E) AND LOCKS (L):
  A. THE CONVENTION IS ONE FACT ASKED THREE WAYS. `leg_month_from_dates`, `period_of_leg` and the new
     `cohort_period_of` are mutual inverses, proved exhaustively, not by care.
  B. THE FOLD RE-PARTITIONS AND ADDS NOTHING: Σ(cohort cells) == Σ(the rung cells they came from),
     and the cohort shape and the payment shape carry the same money to the cent.
  C. THE EXPECTED SIDE IS A DECLARATION OR IT IS A SENTENCE. Nothing declared yields None and words —
     never 0.00, which would read as "the carrier owes nothing".
  D. EVERY TENANT IS PRICED BY ITS OWN CONTRACT, and one tenant's rate or gross-up cannot reach
     another's cohort (directive 2026-10-30).
  E. THE TWO LIMITS ARE PART OF THE ANSWER: a cohort older than the activation statement cannot be
     completed, and no payment can be matched to the line that earned it — both named, with the cells
     they touch.
  L. THE LOCK, each check with a negative control: the build FAILS if a second cohort fold or a
     second rung parser appears, if a caller stops dereferencing a one home, if a rate, a gross-up, a
     month count or `range(1, 7)` appears in the path, or if the carrier's words appear as a literal.

DB-FREE. Run: PYTHONPATH=backend python3 backend/harness_ma_cohort_activation_month.py
"""
import ast
import os
import re
import sys
from app.core.source_segment import source_segment  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from app.modules.commcalc import carrier_expected_comp as CEC              # noqa: E402
from app.modules.commcalc import commission_cohort as CO                   # noqa: E402
from app.modules.commcalc import commission_legs as LEGS                   # noqa: E402
from app.modules.commcalc import data_lineage_registry as LIN              # noqa: E402
from app.modules.commcalc import ma_store_money as MASM                    # noqa: E402
from app.modules.payables import projected_receipts as PROJ                # noqa: E402

FAILS = []
RAN = []


def check(name, cond, why=""):
    RAN.append(name)
    if cond:
        print(f"  ok   {name}")
    else:
        FAILS.append(name)
        print(f"  FAIL {name}{(' — ' + why) if why else ''}")


def src(rel):
    return open(os.path.join(HERE, rel)).read()


def code_only(text):
    """Source with docstrings and comments stripped, so a LOCK reads CODE and not prose.

    The same helper `harness_projected_receipts.py` uses, and for the same reason: this module's own
    docstrings QUOTE the rates and the offset these checks search for — that is how a measurement
    stays readable — so a sweep over raw source would fail on its own explanation."""
    tree = ast.parse(text)
    drop = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = getattr(node, "body", None)
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
                    and isinstance(body[0].value.value, str):
                for ln in range(body[0].lineno, (body[0].end_lineno or body[0].lineno) + 1):
                    drop.add(ln)
    kept = [("" if (i + 1) in drop else ln) for i, ln in enumerate(text.splitlines())]
    return "\n".join(re.sub(r"#.*$", "", ln) for ln in kept)


COHORT_SRC = src("app/modules/commcalc/commission_cohort.py")
LEGS_SRC = src("app/modules/commcalc/commission_legs.py")
ROUTER_SRC = src("app/modules/commcalc/router.py")
MASM_SRC = src("app/modules/commcalc/ma_store_money.py")
CEC_SRC = src("app/modules/commcalc/carrier_expected_comp.py")
PAY_ROUTER_SRC = src("app/modules/payables/router.py")

MODULES = []
for _root, _dirs, _files in os.walk(os.path.join(HERE, "app")):
    for _fn in sorted(_files):
        if _fn.endswith(".py"):
            MODULES.append(os.path.join(_root, _fn))


def _store(key, store, months, market="NY"):
    """One `commission_leg_store_trend.pivot` row — what the report already produced."""
    return {"store_key": key, "store": store, "store_code": "", "market": market,
            "unattributed": key == "",
            "months": {lab: {"period": lab, "ladder": dict(lad)} for lab, lad in months.items()}}


NOV = "November 2026"
WINDOW = ["June 2026", "July 2026", "August 2026", "September 2026", "October 2026", NOV]

print("A. the convention is ONE fact asked three ways")
print("-" * 98)

check("A1 rung 1 is the activation month itself — the offset is n-1 and never n",
      LEGS.cohort_period_of(NOV, 1) == "2026-11" and LEGS.cohort_period_of(NOV, 2) == "2026-10")

_round_trip = all(LEGS.cohort_period_of(LEGS.period_of_leg(d, n), n) == d[:7]
                  for n in range(1, 25)
                  for d in ("2026-01-15", "2026-08-31", "2026-12-01", "2025-02-28"))
check("A2 it is the exact inverse of `period_of_leg`, over every rung and several dates",
      _round_trip, "one rung of drift is a whole month of money on the wrong cohort")

check("A3 and the forward direction still agrees: a rung measured from dates round-trips too",
      all(LEGS.leg_month_from_dates(LEGS.period_of_leg("2026-03-10", n), "2026-03-10") == n
          for n in range(1, 13)))

check("A4 either spelling of a month resolves to ONE month",
      LEGS.cohort_period_of("2026-11", 4) == LEGS.cohort_period_of(NOV, 4))

check("A5 an unusable input is None, never a guessed month",
      all(LEGS.cohort_period_of(*bad) is None
          for bad in ((None, 2), ("not a month", 2), (NOV, None), (NOV, 0), (NOV, "x"))))

print("\nB. the fold re-partitions and adds nothing")
print("-" * 98)

ROWS = [_store("s1", "Store One", {lab: {"2": 1000.0, "3": 500.0} for lab in WINDOW}),
        _store("", "(No store matched)", {NOV: {"2": 25.0}})]
GOT = CO.fold(WINDOW, ROWS)
_rung_total = round(sum(v for r in ROWS for m in r["months"].values()
                        for v in m["ladder"].values()), 2)
check("B1 Σ(cohort cells) == Σ(the rung cells they were folded from)",
      round(sum(c["received"] for c in GOT["cells"]), 2) == _rung_total,
      f"{sum(c['received'] for c in GOT['cells'])} vs {_rung_total}")
check("B2 the cohort shape and the payment shape carry the same money",
      round(sum(r["received"] for r in GOT["cohort_rows"]), 2)
      == round(sum(r["received"] for r in GOT["payment_rows"]), 2) == _rung_total)
check("B3 the grain is (store, activation month, rung) — one cell per triple, no collapsing",
      len({(c["store_key"], c["activation_month"], c["rung"]) for c in GOT["cells"]})
      == len(GOT["cells"]))
check("B4 the window's M2 column is as many cohorts as the window is long — the reported defect",
      len([c for c in GOT["cells"] if c["rung"] == "2" and c["store_key"] == "s1"]) == len(WINDOW))
check("B5 money matching no store keeps its own row and is never spread over the stores",
      [c["received"] for c in GOT["cells"] if c["unattributed"]] == [25.0])

print("\nC. the expected side is a declaration or it is a sentence")
print("-" * 98)

LADDER = CEC.ladders_from_rows([{  # the shape production holds, read through the one home
    "component_key": "trailing", "rate_type": "pct_mrc", "value": "0.7500",
    "first_month": 2, "duration_months": 6, "payout_day_convention": "anniversary",
    "mrc_gross_up": "0.915", "first_rung_lag_days": 3, "later_rung_lag_days": 3,
    "effective_date": "2026-01-01"}])[0]
_exp = lambda rung, mrc, lines: CEC.rung_expectation(LADDER, rung, mrc, lines)   # noqa: E731
COHORTS = {("s1", "2026-11"): {"lines": 20, "list_mrc": 1000.0},
           ("s1", "2026-10"): {"lines": 20, "list_mrc": 1000.0},
           ("s1", "2026-09"): {"lines": 20, "list_mrc": 1000.0},
           ("s1", "2026-06"): {"lines": 20, "list_mrc": 1000.0}}
PRICED = CO.fold([NOV], [_store("s1", "Store One", {NOV: {"1": 500.0, "2": 600.0}})],
                 cohorts=COHORTS, expected_for=_exp, first_activation_month="2026-06")
_by = {c["rung"]: c for c in PRICED["cells"]}
check("C1 a declared rung is priced from the cohort's own list MRC (20 x $50 at 75% = $750)",
      _by["2"]["expected"] == 750.0 and _by["2"]["realisation"] == 80.0)
check("C2 a rung OUTSIDE the declared ladder is unknown and says why — never 0.00",
      _by["1"]["expected"] is None and _by["1"]["why"] == CO.WHY_NO_SCHEDULE
      and _by["1"]["received"] == 500.0)
check("C3 nothing declared at all yields None and a sentence, not a figure",
      CO.fold([NOV], [_store("s1", "S", {NOV: {"2": 5.0}})], cohorts=COHORTS,
              first_activation_month="2026-06")["cells"][0]["why"] == CO.WHY_NO_SCHEDULE
      and "own contract" in CO.WHY_TEXT[CO.WHY_NO_SCHEDULE])
check("C4 an unpriced cohort refuses rather than pricing a percentage over nothing",
      CEC.rung_expectation(LADDER, "2", None, 20) == (None, CO.WHY_UNPRICED))
check("C5 the gross-up is the DECLARED one and the conversion is the one home's",
      PROJ.list_mrc(45.75, basis=LIN.MRC_BASIS_NET, gross_up=0.915) == 50.0
      and PROJ.list_mrc(45.75, basis=LIN.MRC_BASIS_NET, gross_up=None) is None,
      "a net basis with nothing declared must refuse, not under-state")
check("C6 the headline ratio compares like with like — received of the COMPARABLE cells only",
      PRICED["totals"]["received"] == 1100.0
      and PRICED["totals"]["received_compared"] == 600.0
      and PRICED["totals"]["realisation"] == 80.0)

print("\nD. every tenant is priced by its OWN contract")
print("-" * 98)

OTHER = CEC.ladders_from_rows([{
    "component_key": "its own words", "rate_type": "pct_mrc", "value": "0.4000",
    "first_month": 1, "duration_months": 3, "payout_day_convention": "month_end",
    "mrc_gross_up": "0.95", "effective_date": "2026-01-01"}])[0]
check("D1 a second tenant's rate prices its own cohort and nothing of the first's",
      CEC.rung_expectation(OTHER, "1", 1000.0, 20)[0] == 400.0
      and CEC.rung_expectation(LADDER, "1", 1000.0, 20)[0] is None)
check("D2 and its gross-up is its own: $45.75 is $50.00 under one contract, $48.16 under the other",
      PROJ.list_mrc(45.75, basis=LIN.MRC_BASIS_NET, gross_up=0.915) == 50.0
      and PROJ.list_mrc(45.75, basis=LIN.MRC_BASIS_NET, gross_up=0.95) == 48.16)
check("D3 a half-declared ladder is NO ladder and is counted, never completed with an assumption",
      CEC.ladders_from_rows([{"component_key": "x", "rate_type": "pct_mrc", "value": 0.5,
                              "first_month": 2, "effective_date": "2026-01-01"}]) == ([], 1))
check("D4 a FLAT rate is per line and a percentage is not multiplied by the cohort twice",
      CEC.rung_expectation(
          CEC.ladders_from_rows([{"component_key": "f", "rate_type": "flat", "value": 5.0,
                                  "first_month": 1, "duration_months": 2,
                                  "payout_day_convention": "month_end",
                                  "effective_date": "2026-01-01"}])[0],
          "1", 1000.0, 20) == (100.0, None))

print("\nE. the two limits are part of the answer")
print("-" * 98)

EDGE = CO.fold([NOV], [_store("s1", "S", {NOV: {"6": 600.0, "12": 90.0,
                                                LEGS.LADDER_UNKNOWN: 7.5}})],
               cohorts=COHORTS, expected_for=_exp, first_activation_month="2026-06")
_lims = {l["limit"]: l for l in EDGE["limits"]}
check("E1 a cohort older than the activation statement cannot be completed, and is named",
      _lims[CO.WHY_BEFORE_FEED]["cells"] == 1
      and _lims[CO.WHY_BEFORE_FEED]["received"] == 90.0
      and _lims[CO.WHY_BEFORE_FEED]["months"] == ["2025-12"])
check("E2 the statement's FIRST month is flagged as part-loaded rather than compared in silence",
      _lims["activation_statement_first_month"]["months"] == ["2026-06"]
      and "part-loaded" in _lims["activation_statement_first_month"]["note"])
check("E3 a rung naming no month belongs to no cohort and is its own row",
      _lims[CO.WHY_NO_MONTH]["received"] == 7.5
      and all(c["activation_month"] is None for c in EDGE["cells"]
              if c["rung"] == CO.UNLABELLED_KEY))
check("E4 a company with NO statement is told once, not once per cell",
      len(CO.fold(WINDOW, ROWS, cohorts={}, expected_for=_exp,
                  first_activation_month=None)["limits"]) == 1)
check("E5 the unmatchable line is said on every answer",
      "different order numbers" in GOT["line_match_note"]
      and "different order numbers" in EDGE["line_match_note"])
check("E6 no limit is claimed when no cell is affected",
      CO.fold([NOV], [_store("s1", "S", {NOV: {"2": 100.0}})], cohorts=COHORTS,
              expected_for=_exp, first_activation_month="2026-01")["limits"] == [])

print("\nL. the lock (each with its negative control)")
print("-" * 98)

# ── L1 · ONE COHORT FOLD ─────────────────────────────────────────────────────────────────────────
_folds = [os.path.relpath(m, HERE) for m in MODULES
          if "def cells(" in open(m).read() and "activation_month" in open(m).read()
          and os.path.basename(m) != "commission_cohort.py"]
check("L1 the cohort fold exists in exactly ONE module", not _folds, repr(_folds))
check("L1-neg the sweep recognises a fold by its shape",
      "def cells(" in COHORT_SRC and "activation_month" in COHORT_SRC)

# ── L2 · ONE RUNG CONVENTION, AND THE COHORT DIRECTION IS PART OF IT ─────────────────────────────
#: The arithmetic that turns a rung into a month offset. It belongs to `commission_legs` — the one
#: home of the convention — and nowhere else; a caller doing it itself is the second copy this change
#: exists to prevent.
#: MONTH ARITHMETIC — turning a rung into a month, or a month into a rung — is `commission_legs`'
#: alone. The sweep is aimed at THIS CHANGE'S path rather than at the whole backend, because
#: `(n - 1)` and `% 12` are ordinary arithmetic elsewhere and a lock that cries wolf on unrelated
#: files gets switched off. What matters is that the modules this view is built from do none of it.
_MONTH_MATHS = re.compile(r"(\(\s*n\s*-\s*1\s*\)|[%/*]\s*12\b|\*\s*12\s*\+)")
_offset_files = [f for f, code in (("commission_cohort.py", code_only(COHORT_SRC)),
                                   ("the cohort endpoint", code_only(ROUTER_SRC)[
                                       code_only(ROUTER_SRC).find("def commission_received_cohort("):
                                   ].split("@router.get(")[0]))
                 if code and _MONTH_MATHS.search(code)]
check("L2 the fold does NO month arithmetic of its own", not _offset_files, repr(_offset_files))
check("L2-neg the sweep sees the arithmetic where it legitimately lives",
      bool(_MONTH_MATHS.search(code_only(LEGS_SRC))))

#: Naming the convention is DEREFERENCING it and is exactly what should happen; what must not happen
#: is a caller deriving the same answer itself (L2 above). So this check bounds WHO may name it —
#: its home, the fold, and the endpoint that chooses how far back to read — and insists each of them
#: does so through the home's own namespace rather than with a local copy of the name.
_COHORT_NAMERS = {"commission_legs.py": "the convention's home",
                  "commission_cohort.py": "the fold, which dereferences it per cell",
                  "router.py": "the endpoint, for how far back the activation read must reach"}
_cohort_callers = [os.path.relpath(m, HERE) for m in MODULES
                   if "cohort_period_of" in open(m).read()
                   and os.path.basename(m) not in _COHORT_NAMERS]
check("L3 only the convention's home, the fold and the endpoint name the cohort direction",
      not _cohort_callers, repr(_cohort_callers))
check("L3b and each of them DEREFERENCES it — no local re-definition outside its home",
      "_legs.cohort_period_of" in COHORT_SRC
      and "_commission_legs.cohort_period_of" in ROUTER_SRC
      and len([m for m in MODULES if "def cohort_period_of" in open(m).read()]) == 1)
check("L3-neg the allowlist is not stale — every named module still names it",
      all(any(os.path.basename(m) == f and "cohort_period_of" in open(m).read() for m in MODULES)
          for f in _COHORT_NAMERS))

# ── L4 · NO RATE, GROSS-UP OR MONTH COUNT IN THE PATH ────────────────────────────────────────────
#: The numbers that are CONFIG. A rate and a gross-up are this company's contract and a month count
#: is the ladder's own length; none may be a literal the code computes with. Prose may explain a
#: measurement — `ast` is what tells a sentence from a value.
BANNED_NUMBERS = (0.915, 0.75, 0.5, 0.25, 37.5)
PATH_FILES = {"commission_cohort.py": COHORT_SRC}


def _number_literals(code):
    return [n.value for n in ast.walk(ast.parse(code))
            if isinstance(n, ast.Constant) and isinstance(n.value, (int, float))
            and not isinstance(n.value, bool)]


_num_offenders = [(f, v) for f, code in PATH_FILES.items()
                  for v in _number_literals(code) if v in BANNED_NUMBERS]
check("L4 no rate and no gross-up is a literal in the fold", not _num_offenders,
      repr(_num_offenders))
check("L4-neg the scan finds a planted rate",
      0.75 in _number_literals("x = total * 0.75\n"))

_ranges = [f for f, code in PATH_FILES.items()
           if any(isinstance(n, ast.Call) and getattr(n.func, "id", "") == "range"
                  for n in ast.walk(ast.parse(code)))]
check("L5 the rung ladder is the data's — no `range(1, 7)` and no month count in the fold",
      not _ranges, repr(_ranges))
check("L5-neg the scan finds a planted range",
      any(isinstance(n, ast.Call) and getattr(n.func, "id", "") == "range"
          for n in ast.walk(ast.parse("for n in range(1, 7):\n    pass\n"))))

check("L6 the rung COLUMNS come from `commission_legs.months_present`, not from a count",
      "months_present(" in COHORT_SRC and "ladder_key(" in COHORT_SRC)
check("L6-neg and that home really is driven by the data",
      LEGS.months_present({"2": 1.0, "9": 1.0}) == ["2", "9"])

# ── L7 · EVERY CALLER DEREFERENCES ITS ONE HOME ──────────────────────────────────────────────────
_COHORT_HANDLER = ROUTER_SRC[ROUTER_SRC.index("def commission_received_cohort("):] \
    .split("@router.get(")[0]
for _needle, _why in (
        ("_legs_cohort.fold(", "the one cohort fold"),
        ("cec.fetch_ladder_rows(", "the declaration's own read"),
        ("_lineage.pricing_feed(", "WHICH feed states a line's monthly price"),
        ("_ma_store_money.read_activations(", "the one activation read"),
        ("_ma_store_money.first_activation_month(", "how far back the statement reaches"),
        ("commission_received_breakout(", "the report whose money this re-partitions"),
        ("_leg_passes(", "the store/market predicate every figure on this report passes")):
    check(f"L7 the endpoint dereferences {_why}", _needle in _COHORT_HANDLER, _needle)
check("L7 the expectation callback is the declaration's own detail, passed to the fold",
      "cec.rung_expectation_detail(" in ROUTER_SRC
      and "expected_for=_cohort_expected_for(ladders)" in _COHORT_HANDLER)
check("L7-neg the handler slice really is the handler (a missing needle would be visible)",
      "def commission_received_cohort(" not in _COHORT_HANDLER.split("\n", 1)[1]
      and len(_COHORT_HANDLER) > 1500)

check("L8 the endpoint reads NO feed of its own — no table name and no rung parse in its body",
      "raw_ma_daily_tx" not in _COHORT_HANDLER and "raw_ma_commission" not in _COHORT_HANDLER
      and "month_leg_of" not in _COHORT_HANDLER and "product_name" not in _COHORT_HANDLER)
check("L8-neg the sweep would see a feed named in a handler",
      "raw_ma_daily_tx" in "q = sc.table('raw_ma_daily_tx')")

# ── L9 · ONE ACTIVATION READ, DEREFERENCED BY BOTH CALLERS ───────────────────────────────────────
_act_defs = [os.path.relpath(m, HERE) for m in MODULES if "def read_activations" in open(m).read()]
check("L9 the activation read is defined in exactly ONE module",
      _act_defs == ["app/modules/commcalc/ma_store_money.py"], repr(_act_defs))
check("L9b and BOTH callers dereference it — the forward projection and the backward cohort",
      "read_activations(" in PAY_ROUTER_SRC and "def read_activations" not in PAY_ROUTER_SRC
      and "_ma_store_money.read_activations(" in ROUTER_SRC)
check("L9-neg the sweep can tell a definition from a call",
      "def read_activations" not in "x = read_activations(client)")

_feed_pickers = [os.path.relpath(m, HERE) for m in MODULES
                 if re.search(r"MRC_COLUMN_BY_TABLE\s*\[", open(m).read())
                 and os.path.basename(m) != "data_lineage_registry.py"]
check("L10 nobody indexes the MRC registry by hand — `pricing_feed` answers it", not _feed_pickers,
      repr(_feed_pickers))
check("L10-neg the registry still answers, and names a feed nobody spelled",
      LIN.pricing_feed() is not None and LIN.pricing_feed()[2] in
      (LIN.MRC_BASIS_NET, LIN.MRC_BASIS_LIST))

# ── L11 · THE LADDER DECLARATION HAS ONE HOME ────────────────────────────────────────────────────
_lad_shapers = [os.path.relpath(m, HERE) for m in MODULES
                if "def ladders_from_rows" in open(m).read()]
check("L11 a stored row becomes a ladder in exactly ONE module",
      _lad_shapers == ["app/modules/commcalc/carrier_expected_comp.py"], repr(_lad_shapers))
check("L11-neg and the payables projection reads it from there",
      "_cec.ladders_from_rows(" in PAY_ROUTER_SRC)

#: THE RETIRED SECOND HOME, named rather than quietly left. `commission_org_config`
#: `ma_leg_rate_schedule` / `ma_mrc_list_divisor` (migration 1015) propose a SECOND place to declare
#: the same two facts this view reads out of `carrier_expected_comp`. The columns exist in the live
#: database and are NULL on all four tenants with no reader anywhere, so wiring them would have
#: created the duplicate the house rules forbid. This check fails the build the day something starts
#: reading them, so the duplicate cannot arrive by accident.
_rate_schedule_readers = [os.path.relpath(m, HERE) for m in MODULES
                          if "ma_leg_rate_schedule" in open(m).read()
                          or "ma_mrc_list_divisor" in open(m).read()]
check("L12 the retired second rate home has no readers — one fact, one home",
      not _rate_schedule_readers, repr(_rate_schedule_readers))
check("L12-neg the sweep names the columns it forbids reading",
      "ma_leg_rate_schedule" in open(os.path.abspath(__file__)).read())

# ── L13 · THE CARRIER'S WORDS ARE DATA ───────────────────────────────────────────────────────────
CARRIER_WORDS = ("PostPaid Additional Spiff", "Retroactive Postpaid Spiff", "TBV MONTH")


def _value_strings(code):
    """Every string CONSTANT a module evaluates, minus its docstrings — the same distinction
    §COMMCALC-139's lock draws: prose may quote the carrier, a value may not."""
    tree = ast.parse(code)
    docs = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = getattr(node, "body", None) or []
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
                    and isinstance(body[0].value.value, str):
                docs.add(id(body[0].value))
    return [n.value for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs]


_word_offenders = [(f, w) for f, code in PATH_FILES.items()
                   for w in CARRIER_WORDS for v in _value_strings(code)
                   if w.lower() in v.lower()]
check("L13 the carrier's words appear in no string VALUE of the fold", not _word_offenders,
      repr(_word_offenders))
check("L13-neg the sweep finds the needle in a value, not in prose",
      any(w.lower() in v.lower() for w in CARRIER_WORDS
          for v in _value_strings('x = "TBV MONTH 3 New Activation"\n')))

print("\nF. an expected figure says how much of itself the carrier may withdraw (§COMMCALC-141)")
print("-" * 98)

# The declaration production holds since migration 1180: the first rungs are money the agreement
# OWES, the trailing rungs are incentive funding the carrier may withdraw on five days' written
# notice. Read through the one home, exactly as the endpoint reads it.
SPLIT_LADDER = CEC.ladders_from_rows([
    {"component_key": "owed", "rate_type": "pct_mrc", "value": "0.7500", "rung": 2,
     "first_month": 2, "duration_months": 2, "payout_day_convention": "anniversary",
     "mrc_gross_up": "0.915", "first_rung_lag_days": 3, "later_rung_lag_days": 3,
     "commission_kind": CEC.KIND_CONTRACTUAL, "effective_date": "2026-11-20"},
    {"component_key": "owed", "rate_type": "pct_mrc", "value": "0.7500", "rung": 3,
     "first_month": 3, "duration_months": 3, "payout_day_convention": "anniversary",
     "mrc_gross_up": "0.915", "first_rung_lag_days": 3, "later_rung_lag_days": 3,
     "commission_kind": CEC.KIND_SPF, "spf_notice_days": 5, "effective_date": "2026-11-20"}])[0]
_split_exp = lambda rung, mrc, lines: CEC.rung_expectation_detail(   # noqa: E731
    SPLIT_LADDER, rung, mrc, lines)
SPLIT = CO.fold([NOV], [_store("s1", "S", {NOV: {"2": 600.0, "3": 300.0}})],
                cohorts=COHORTS, expected_for=_split_exp, first_activation_month="2026-01",
                withdrawable_notice_days=5)
_split_by = {c["rung"]: c for c in SPLIT["cells"]}

check("F1 the owed rung and the withdrawable rung are two figures, not one",
      _split_by["2"]["contractual"] == 750.0 and _split_by["2"]["withdrawable"] == 0.0
      and _split_by["3"]["withdrawable"] == 750.0 and _split_by["3"]["contractual"] == 0.0)

check("F2 the window total splits too, and says what share may be withdrawn",
      SPLIT["totals"]["contractual_total"] == 750.0
      and SPLIT["totals"]["withdrawable_total"] == 750.0
      and SPLIT["totals"]["withdrawable_share"] == 50.0)

#: THE INVARIANT, on EVERY priced cell of every grid this harness folds: the parts are a partition of
#: the figure, never a second opinion about it. A split that does not add up is worse than no split,
#: because each half then looks like a measurement.
def _partition_holds(grid):
    for c in grid["cells"]:
        if c["expected"] is None:
            if (c["contractual"], c["withdrawable"], c["unstated"], c["kinds"]) \
                    != (None, None, None, []):
                return False
        elif round(c["contractual"] + c["withdrawable"] + c["unstated"], 2) != c["expected"]:
            return False
    return True


check("F3 contractual + withdrawable + unstated == total on every priced cell",
      all(_partition_holds(g) for g in (SPLIT, PRICED, EDGE)))

_unpriced_cell = next(c for c in PRICED["cells"] if c["expected"] is None)
check("F3b and a cell with NO expected figure has no parts either — never '$0.00 owed'",
      _unpriced_cell["contractual"] is None and _unpriced_cell["withdrawable"] is None
      and _unpriced_cell["unstated"] is None and _unpriced_cell["kinds"] == []
      and PRICED["totals"]["unstated_total"] is not None)

check("F4 an unstated promise is counted as NEITHER owed nor withdrawable",
      CEC.rung_expectation_detail(LADDER, "2", 1000.0, 20)["unstated"] == 750.0
      and CEC.rung_expectation_detail(LADDER, "2", 1000.0, 20)["contractual"] == 0.0,
      "the live row declared before migration 1180 states no kind — silence is not a promise")

check("F4b and the report says so in words rather than folding it into the owed side",
      CO.fold([NOV], [_store("s1", "S", {NOV: {"2": 100.0}})], cohorts=COHORTS,
              expected_for=_exp, first_activation_month="2026-01")["unstated_kind_note"]
      is not None)

check("F5 the notice the carrier must give is NAMED, in the words a reader is owed",
      "5 days' written notice" in SPLIT["withdrawable_note"]
      and SPLIT["withdrawable_notice_days"] == 5
      and "spf" not in SPLIT["withdrawable_note"].lower())

check("F5b an undeclared notice period is said, never invented",
      "not declared" in CO.withdrawable_note(None)
      and CO.withdrawable_note(1).count("1 day's") == 1)

check("F6 no promise sentence is claimed where no cell carries that promise",
      CO.fold([NOV], [_store("s1", "S", {NOV: {"2": 100.0}})], cohorts=COHORTS,
              expected_for=lambda *_a: CEC.rung_expectation_detail(SPLIT_LADDER, "2", 1000.0, 20),
              first_activation_month="2026-01")["withdrawable_note"] is None)

check("F7 the split is the DECLARATION'S: a tenant declaring nothing has no split at all",
      CO.fold([NOV], [_store("s1", "S", {NOV: {"2": 100.0}})], cohorts=COHORTS,
              first_activation_month="2026-01")["totals"]["withdrawable_total"] is None)

check("F8 a callback that states no promise states no promise — its money is UNSTATED, not owed",
      CO.fold([NOV], [_store("s1", "S", {NOV: {"2": 100.0}})], cohorts=COHORTS,
              expected_for=lambda *_a: (375.0, None),
              first_activation_month="2026-01")["totals"]["contractual_total"] == 0.0)

# ── L14 · THE SPLIT IS READ FROM THE WALK THAT PRICED IT, NEVER RE-DERIVED ────────────────────────
check("L14 the endpoint reads the DETAIL and classifies nothing itself",
      "cec.rung_expectation_detail(" in ROUTER_SRC
      and "cec.rung_expectation(" not in code_only(ROUTER_SRC))
check("L14-neg the sweep can tell the two-value dereference from the detail",
      "cec.rung_expectation(" in "x = cec.rung_expectation(l, r, m, n)")

_classifiers = [f for f, code in (("commission_cohort.py", code_only(COHORT_SRC)),)
                if "commission_kind" in code or "'spf'" in code or '"spf"' in code]
check("L15 the fold holds no opinion about which money is safe — it folds what it is handed",
      not _classifiers, repr(_classifiers))
check("L15-neg the sweep would see a classifier in the fold",
      "commission_kind" in "kind = lad.get('commission_kind')")

check("L15b and the ONE test of which kinds are withdrawable is the declaration's home",
      len([m for m in MODULES if "def kind_is_withdrawable" in open(m).read()]) == 1
      and "cec.kind_is_withdrawable(" in ROUTER_SRC)

# ── L16 · A TRUTHINESS TEST MAY NOT CREEP BACK ONTO AN EXPECTED FIGURE ──────────────────────────
#: 0.0 IS A DECLARED NOTHING AND None IS AN UNDECLARED ONE (§COMMCALC-141). `if cell["expected"]:`
#: collapses the two, so exactly one kind of truthiness test on an expected figure is allowed: the
#: one guarding the realisation DIVISION, where a zero denominator is the only question being asked.
def _expected_truthiness(code):
    tree = ast.parse(code)
    found = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.If, ast.IfExp)):
            t = node.test
            if isinstance(t, ast.Subscript) and isinstance(t.slice, ast.Constant) \
                    and t.slice.value == "expected":
                seg = source_segment(code, node) or ""
                found.append((node.lineno, "realisation" in seg or "* 100" in seg))
    return found


_truthy = _expected_truthiness(COHORT_SRC)
check("L16 every truthiness test on an expected figure guards the realisation division alone",
      _truthy and all(ok for _ln, ok in _truthy),
      repr([ln for ln, ok in _truthy if not ok]))
check("L16-neg the sweep catches a planted truthiness test that decides something else",
      _expected_truthiness('if cell["expected"]:\n    cell["why"] = "none"\n') == [(1, False)])

print("\n" + "=" * 98)
if FAILS:
    print("RED — %d check(s) failed:" % len(FAILS))
    for f in FAILS:
        print("  · " + f)
    sys.exit(1)
print("%d/%d checks passed" % (len(RAN), len(RAN)))
print("A trailing payment names the month that earned it, and what it SHOULD have been is a "
      "declaration or it is a sentence.")
