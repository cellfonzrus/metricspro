"""THE PROOF — productivity per hour the person was SCHEDULED, their OWN target against what they
achieved, and a stack rank of PEOPLE.

Drives the REAL `commcalc/productivity` over in-memory rows. DB-FREE; runs in CI.

    python3 backend/harness_rep_productivity_rank.py

OWNER, 2026-12-09, verbatim: *"i need a productivity report per hour the employee has been schduled
and their assigned targets vs what they have achieved and a stack ranker for all companies"*.

★ WHY THIS EXTENDS A REPORT RATHER THAN ADDING ONE ★ — the duplicate-check gate. `/productivity`
already carries three tabs (output per hour, a weighted stack ranking, a performance review) and
`productivity.py` is their one pure compute layer, so a second per-person ranking report beside it
would be two answers to "who is ahead", which is the defect the index rules forbid. What was WRONG
with the one that exists, measured on live November 2026 data before a line was written:

  1. ITS DENOMINATOR WAS THE CLOCK. Punch hours against published scheduled hours in November:
     4,921.3 / 5,519.2, 3,650.9 / 4,058.0, 356.0 / 543.0, and **0.0 / 17.0** — the fourth
     tenant publishes shifts and has not one punch row, so the report
     answered that whole tenant with a plausible blank. The 2026-10-30 directive's own class.
  2. THE TARGET IT SHOWED A PERSON WAS THEIR STORE'S, pinned on every rep of that store, so a rep
     on 30 scheduled hours and a rep on 100 at one store read identically — against the platform's
     stated USP (§COMMCALC-89) and against arithmetic live since §CORE-17.3.
  3. IT RANKED SPELLINGS. One person at seven stores, or under two spellings, ranked more than once
     — the §COMMCALC-76.11 class ("we dont have 84 reps": 84 rows naming 40 people).

★ THE SECTIONS ★
  §A  THE BASIS IS A REQUIRED ARGUMENT, and a caller that has not declared it gets no rate at all.
  §B  AN UNMEASURED DENOMINATOR IS NOT A ZERO ONE: an absent hours row is None, NAMED, and not
      rated; a scheduled-zero row is a measurement and reads as one.
  §C  PER SCHEDULED HOUR vs PER CLOCKED HOUR over the live Cellfonz/Vzone shapes — the same output
      answers differently on the two bases, and the tenant with no punches is still answerable.
  §D  THIS PERSON'S OWN TARGET AGAINST WHAT THEY ACHIEVED — two reps of one store on 30 and 100
      scheduled hours do NOT read the same attainment.
  §E  A RANK OF PEOPLE, NOT OF SPELLINGS: the fold is a REQUIRED argument, rates are RE-DERIVED
      from the summed parts rather than averaged, and the headcount is people.
  §F  CROSS-TENANT: one tenant's people, hours, goals and vocabulary are unreachable from another's
      fold, and a tenant that declared nothing is answered with nothing rather than house words.
  §L  THE LOCK: the basis cannot acquire a default, the catalog cannot grow a source the fold has
      no rule for, no second same-person matcher, and the router dereferences all of it.
  §Z  AN ARMED NEGATIVE CONTROL: deliberately wrong expectations that MUST fail.
"""
import ast
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("SUPABASE_URL", "http://localhost")
os.environ.setdefault("SUPABASE_SERVICE_KEY", "test")
os.environ.setdefault("SUPABASE_KEY", "test")

from app.modules.commcalc import productivity as P                     # noqa: E402
from app.modules.commcalc import proportional_split as PS              # noqa: E402

PASS, FAIL = [], []


def ok(name, cond, detail=""):
    (PASS if cond else FAIL).append(name if cond else f"{name}{(' — ' + detail) if detail else ''}")


def _code(path):
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), path)) as fh:
        return fh.read()


MOD = "app/modules/commcalc/productivity.py"
ROUTER = "app/modules/commcalc/router.py"

# ══════════════════════════════════════════════════════════════════════════════════════════════════
# FIXTURE — two stores of one tenant, in the live shapes measured on 2026-12-09.
#   S1: the §COMMCALC-89 shape — one rep on many scheduled hours, one on few, at one store.
#   S2: the no-punch tenant shape — shifts published, NOT ONE PUNCH ROW, so the clock is empty.
#   "Twice Spelled" works at both stores under two spellings: the §COMMCALC-76.11 fold.
# ══════════════════════════════════════════════════════════════════════════════════════════════════
STORE_REPS = {
    ("S1", "KELLIE MARK"): {"store_label": "Store One", "market": "Market One", "rep_label": "Kellie Mark",
                            "boxes": 60.0, "acc_sales": 3000.0},
    ("S1", "ARIFUL ISLAM KHAN"): {"store_label": "Store One", "market": "Market One",
                                  "rep_label": "Ariful Islam Khan", "boxes": 4.0, "acc_sales": 220.0},
    ("S1", "NEVER SCHEDULED"): {"store_label": "Store One", "market": "Market One",
                                "rep_label": "Never Scheduled", "boxes": 9.0, "acc_sales": 400.0},
    ("S1", "TWICE SPELLED"): {"store_label": "Store One", "market": "Market One",
                              "rep_label": "Twice Spelled", "boxes": 10.0, "acc_sales": 500.0},
    ("S2", "T SPELLED"): {"store_label": "Store Two", "market": "Market One", "rep_label": "T Spelled",
                          "boxes": 6.0, "acc_sales": 100.0},
}
#: Hours on the SCHEDULE. "Never Scheduled" has NO key — unknown, not zero. "Zero Hours" would be
#: a key whose value is 0.0, which IS a measurement; S2's rep carries one to prove the difference.
SCHED_HOURS = {
    ("S1", "KELLIE MARK"): 255.0,
    ("S1", "ARIFUL ISLAM KHAN"): 11.0,
    ("S1", "TWICE SPELLED"): 40.0,
    ("S2", "T SPELLED"): 17.0,
}
#: Hours on the CLOCK — the Vzone shape: store S2 has no punches at all.
CLOCK_HOURS = {
    ("S1", "KELLIE MARK"): 240.0,
    ("S1", "ARIFUL ISLAM KHAN"): 9.0,
    ("S1", "TWICE SPELLED"): 38.0,
}

SCHED = P.compute_productivity(STORE_REPS, SCHED_HOURS, hours_basis=P.HOURS_BASIS_SCHEDULED)
CLOCK = P.compute_productivity(STORE_REPS, CLOCK_HOURS, hours_basis=P.HOURS_BASIS_CLOCKED)


def _rep(payload, code, key):
    for s in payload["stores"]:
        if s["store_code"] != code:
            continue
        for r in s["reps"]:
            if r["rep_key"] == key:
                return r
    return None


# ── §A THE BASIS IS A REQUIRED ARGUMENT ──────────────────────────────────────────────────────────
print("§A — the hours basis is declared, never assumed")
try:
    P.compute_productivity(STORE_REPS, SCHED_HOURS)
    ok("A1 a caller that names no basis is REFUSED", False, "it returned a rate anyway")
except TypeError:
    ok("A1 a caller that names no basis is REFUSED", True)
try:
    P.compute_productivity(STORE_REPS, SCHED_HOURS, hours_basis="whatever")
    ok("A2 an unknown basis is REFUSED", False, "it accepted a basis nothing reads")
except ValueError:
    ok("A2 an unknown basis is REFUSED", True)
ok("A3 the payload STATES which hours it divided by", SCHED["hours_basis"] == "scheduled")
ok("A4 …and names the relation it read them from",
   "shifts" in SCHED["hours_basis_source"] and "timelog" in CLOCK["hours_basis_source"])
ok("A5 every store row carries the basis",
   all(s["hours_basis"] == "scheduled" for s in SCHED["stores"]))
ok("A6 every PERSON row carries it too, so an exported cell cannot lose it",
   all(r["hours_basis"] == "scheduled" for s in SCHED["stores"] for r in s["reps"]))
ok("A7 the totals carry it as well", SCHED["totals"]["hours_basis"] == "scheduled")
ok("A8 the two bases are never blended into one figure",
   SCHED["totals"]["hours"] != CLOCK["totals"]["hours"])

# ── §B AN UNMEASURED DENOMINATOR IS NOT A ZERO ONE ───────────────────────────────────────────────
print("§B — nobody recorded your hours is not the same as you were scheduled none")
_ns = _rep(SCHED, "S1", "NEVER SCHEDULED")
ok("B1 a person with no hours row reads None, never 0.0", _ns["hours"] is None)
ok("B2 …and gets NO rate rather than a rate of zero",
   _ns["boxes_per_hr"] is None and _ns["acc_per_hr"] is None)
ok("B3 …and no index against the store either", _ns["boxes_index"] is None)
ok("B4 …and says WHY, in the platform's one vocabulary for it",
   _ns["hours_reason"] == PS.NOT_MEASURED_NO_PERSON_HOURS)
ok("B5 …and is NAMED on the payload, not left to be noticed",
   any(u["rep"] == "Never Scheduled" for u in SCHED["hours_unmeasured"]))
ok("B6 the reason is a SENTENCE a reader can act on",
   "schedule" in (SCHED["hours_unmeasured_reason"] or "").lower())
ok("B7 the measured rows are still measured", _rep(SCHED, "S1", "KELLIE MARK")["hours"] == 255.0)
ok("B8 an absent row does not inflate the store denominator",
   SCHED["stores"][0]["store_hours"] == 306.0)
_zero = P.compute_productivity({("Z", "A"): {"store_label": "Z", "rep_label": "A", "boxes": 0.0,
                                             "acc_sales": 0.0}},
                               {("Z", "A"): 0.0}, hours_basis=P.HOURS_BASIS_SCHEDULED)
_zr = _zero["stores"][0]["reps"][0]
ok("B9 a MEASURED zero-hour row is measured — 0.0 hours, not unknown",
   _zr["hours"] == 0.0 and _zr["hours_measured"] is True)
ok("B10 …and still gets no rate, because dividing by zero is not a low rate",
   _zr["boxes_per_hr"] is None)
ok("B11 …and is NOT named as unmeasured, because it was measured",
   _zero["hours_unmeasured"] == [])

# ── §C PER SCHEDULED HOUR vs PER CLOCKED HOUR ────────────────────────────────────────────────────
print("§C — the same output, two honest answers, and the tenant with no clock is answerable")
_km_s, _km_c = _rep(SCHED, "S1", "KELLIE MARK"), _rep(CLOCK, "S1", "KELLIE MARK")
ok("C1 boxes per SCHEDULED hour", _km_s["boxes_per_hr"] == round(60.0 / 255.0, 3))
ok("C2 boxes per CLOCKED hour is a different figure", _km_c["boxes_per_hr"] == round(60.0 / 240.0, 3))
ok("C3 …and the clocked one is higher, because unworked scheduled time is in the schedule",
   _km_c["boxes_per_hr"] > _km_s["boxes_per_hr"])
_t_s, _t_c = _rep(SCHED, "S2", "T SPELLED"), _rep(CLOCK, "S2", "T SPELLED")
ok("C4 ★ THE NO-PUNCH TENANT ★ a tenant with no punch rows is ANSWERED on the schedule",
   _t_s["boxes_per_hr"] == round(6.0 / 17.0, 3))
ok("C5 …and on the clock is honestly unanswerable rather than zero",
   _t_c["boxes_per_hr"] is None and _t_c["hours"] is None)
ok("C6 …and that person is NAMED on the clocked payload",
   any(u["rep"] == "T Spelled" for u in CLOCK["hours_unmeasured"]))
ok("C7 the store baseline follows the basis too",
   SCHED["stores"][1]["store_boxes_per_hr"] == round(6.0 / 17.0, 3)
   and CLOCK["stores"][1]["store_boxes_per_hr"] is None)
ok("C8 accessory dollars per scheduled hour", _km_s["acc_per_hr"] == round(3000.0 / 255.0, 2))

# ══════════════════════════════════════════════════════════════════════════════════════════════════
# §D THIS PERSON'S OWN TARGET AGAINST WHAT THEY ACHIEVED
# The goals below are what `proportional_split`/`rep_target_breakdown` apportion for the S1 shape:
# a 100-activation / $8,000 store goal between 255 and 11 concrete hours → 96/4 and 7,669.17/330.83.
# ══════════════════════════════════════════════════════════════════════════════════════════════════
print("§D — a 30-hour rep and a 100-hour rep at one store do NOT read the same attainment")
PER_REP = {
    "KELLIE MARK": {"boxes": 60.0, "acc_sales": 3000.0, "scheduled_hours": 255.0,
                    "hours_worked": 240.0,
                    "person_target_activations": 96.0, "person_achieved_activations": 48.0,
                    "person_target_accessories": 7669.17, "person_achieved_accessories": 3000.0,
                    "_label": "Kellie Mark", "_market": "Market One", "_stores": ["Store One"]},
    "ARIFUL ISLAM KHAN": {"boxes": 4.0, "acc_sales": 220.0, "scheduled_hours": 11.0,
                          "hours_worked": 9.0,
                          "person_target_activations": 4.0, "person_achieved_activations": 4.0,
                          "person_target_accessories": 330.83, "person_achieved_accessories": 220.0,
                          "_label": "Ariful Islam Khan", "_market": "Market One", "_stores": ["Store One"]},
    "NEVER SCHEDULED": {"boxes": 9.0, "acc_sales": 400.0, "scheduled_hours": None,
                        "hours_worked": None,
                        "person_target_activations": None, "person_achieved_activations": 5.0,
                        "person_target_accessories": None, "person_achieved_accessories": 400.0,
                        "_label": "Never Scheduled", "_market": "Market One", "_stores": ["Store One"]},
    "TWICE SPELLED": {"boxes": 10.0, "acc_sales": 500.0, "scheduled_hours": 40.0,
                      "hours_worked": 38.0,
                      "person_target_activations": 15.0, "person_achieved_activations": 9.0,
                      "person_target_accessories": 1200.0, "person_achieved_accessories": 500.0,
                      "_label": "Twice Spelled", "_market": "Market One", "_stores": ["Store One"]},
    "T SPELLED": {"boxes": 6.0, "acc_sales": 100.0, "scheduled_hours": 17.0, "hours_worked": None,
                  "person_target_activations": 5.0, "person_achieved_activations": 3.0,
                  "person_target_accessories": 400.0, "person_achieved_accessories": 100.0,
                  "_label": "T Spelled", "_market": "Market One", "_stores": ["Store Two"]},
}


def _ident(k):
    """The same-person fold, as the router hands it over: the two spellings of one person fold and
    nobody else does. Stands in for `core/person_identity.people`, which the ROUTER dereferences —
    this module is handed the answer and owns no matcher of its own (§E, §L)."""
    return {"TWICE SPELLED": "TWICE SPELLED", "T SPELLED": "TWICE SPELLED"}.get(k, k)


PEOPLE, FOLDED = P.fold_to_people(PER_REP, _ident)
_km = PEOPLE["KELLIE MARK"]
_ar = PEOPLE["ARIFUL ISLAM KHAN"]
ok("D1 the 255-hour rep's own activation target is apportioned, not the store's 100",
   _km["person_target_activations"] == 96.0)
ok("D2 the 11-hour rep's is 4, so one store's goal is not two identical targets",
   _ar["person_target_activations"] == 4.0)
ok("D3 attainment is measured against THEIR OWN goal — 48 of 96",
   _km["target_attainment_activations"] == 50.0)
ok("D4 …and the 11-hour rep, on the same store goal, reads 100% of 4",
   _ar["target_attainment_activations"] == 100.0)
ok("D5 ★ THE DEFECT ★ the two reps of one store no longer read the same attainment",
   _km["target_attainment_activations"] != _ar["target_attainment_activations"])
ok("D6 accessory attainment comes off the apportioned dollars",
   _km["target_attainment_accessories"] == round(3000.0 / 7669.17 * 100, 3))
ok("D7 a person with no apportioned goal gets NO attainment, never 0%",
   PEOPLE["NEVER SCHEDULED"]["target_attainment_activations"] is None)
ok("D8 …and their achieved figure is still shown, because the sale happened",
   PEOPLE["NEVER SCHEDULED"]["person_achieved_activations"] == 5.0)

# ── §E A RANK OF PEOPLE, NOT OF SPELLINGS ────────────────────────────────────────────────────────
print("§E — people are ranked, their rates re-derived from the summed parts")
try:
    P.fold_to_people(PER_REP, None)
    ok("E1 the same-person fold is a REQUIRED argument", False, "it folded without one")
except ValueError:
    ok("E1 the same-person fold is a REQUIRED argument", True)
ok("E2 two spellings of one person become ONE row", "T SPELLED" not in PEOPLE)
ok("E3 …and the row says which spellings it came from",
   PEOPLE["TWICE SPELLED"]["_spellings"] == ["T Spelled", "Twice Spelled"])
ok("E4 …and which stores", PEOPLE["TWICE SPELLED"]["_stores"] == ["Store One", "Store Two"])
ok("E5 the headcount is PEOPLE, not rows", len(PEOPLE) == 4 and len(PER_REP) == 5)
ok("E6 quantities add", PEOPLE["TWICE SPELLED"]["boxes"] == 16.0)
ok("E7 ★ a rate is RE-DERIVED from the sums, never averaged ★ — 16 boxes over 57 scheduled hours",
   PEOPLE["TWICE SPELLED"]["boxes_per_sched_hour"] == round(16.0 / 57.0, 3))
_avg = (round(10.0 / 40.0, 3) + round(6.0 / 17.0, 3)) / 2
ok("E8 …which is NOT the average of the two per-store rates",
   abs(PEOPLE["TWICE SPELLED"]["boxes_per_sched_hour"] - _avg) > 1e-6)
ok("E9 a rate whose denominator is only partly measured uses the part that was — 38 clocked hours",
   PEOPLE["TWICE SPELLED"]["boxes_per_hour"] == round(16.0 / 38.0, 3))
ok("E10 a person nothing measured keeps None on that rate",
   PEOPLE["NEVER SCHEDULED"]["boxes_per_sched_hour"] is None)
ok("E11 the fold reports which rows it folded", FOLDED["TWICE SPELLED"] == ["T SPELLED", "TWICE SPELLED"])
REG = P.resolve_registry([
    {"item_key": "boxes_per_sched_hour", "label": "Boxes / scheduled hour",
     "source_key": "boxes_per_sched_hour", "standard": None, "standard_type": "number",
     "weight": 1.0, "count_in_stack_ranker": True, "count_in_review": False, "sort": 5},
    {"item_key": "target_attainment_activations", "source_key": "target_attainment_activations",
     "standard": 100.0, "standard_type": "percent", "weight": 1.0,
     "count_in_stack_ranker": True, "count_in_review": False, "sort": 6},
])
RANK = P.compute_rankings(REG, PEOPLE)
ok("E12 the ranker ranks the folded people", len(RANK["rows"]) == 4)
ok("E13 …in a deterministic order, best first",
   [r["rank"] for r in RANK["rows"]] == sorted(r["rank"] for r in RANK["rows"]))
ok("E14 …and the top row's score is the highest",
   RANK["rows"][0]["score"] >= max(r["score"] for r in RANK["rows"] if r["score"] is not None))
ok("E15 a stack-rank item can be the SCHEDULED-hour rate",
   any(i["source_key"] == "boxes_per_sched_hour" for i in RANK["items"]))
ok("E16 …and the person's OWN target attainment",
   any(i["source_key"] == "target_attainment_activations" for i in RANK["items"]))
ok("E17 an unmeasured metric is n/a and does not zero a score",
   any(b["na"] for r in RANK["rows"] for b in r["breakdown"] if r["rep"] == "Never Scheduled"))
_nv = [r for r in RANK["rows"] if r["rep"] == "Never Scheduled"][0]
ok("E18 …so the person is still ranked, on what COULD be measured", _nv["score"] is not None)

# ── §F CROSS-TENANT ──────────────────────────────────────────────────────────────────────────────
print("§F — one tenant's people, hours and goals are unreachable from another's")
OTHER = {
    "FOREIGN REP": {"boxes": 99.0, "acc_sales": 9999.0, "scheduled_hours": 10.0,
                    "person_target_activations": 1.0, "person_achieved_activations": 99.0,
                    "_label": "Foreign Rep", "_market": "Other", "_stores": ["Foreign Store"]},
}
F_PEOPLE, _ = P.fold_to_people(OTHER, _ident)
ok("F1 a fold over one tenant's rows yields only that tenant's people",
   set(F_PEOPLE) == {"FOREIGN REP"})
ok("F2 …and the other tenant's figures are nowhere in it",
   not any(p.get("boxes") == 16.0 for p in F_PEOPLE.values()))
F_RANK = P.compute_rankings(REG, F_PEOPLE)
ok("F3 the rank of a one-person tenant names that one person",
   [r["rep"] for r in F_RANK["rows"]] == ["Foreign Rep"])
ok("F4 ★ a RELATIVE item ranks against the caller's OWN cohort, never a borrowed field max ★",
   F_RANK["rows"][0]["score"] is not None
   and [b for b in F_RANK["rows"][0]["breakdown"]
        if b["source_key"] == "boxes_per_sched_hour"][0]["attainment"] == 100.0)
_EMPTY_PEOPLE, _ = P.fold_to_people({}, _ident)
_E_RANK = P.compute_rankings(REG, _EMPTY_PEOPLE)
ok("F5 a tenant with no rows is answered with NOTHING, never another tenant's rows",
   _E_RANK["rows"] == [])
_E_PROD = P.compute_productivity({}, {}, hours_basis=P.HOURS_BASIS_SCHEDULED)
ok("F6 …and its productivity payload is empty but still states its basis",
   _E_PROD["stores"] == [] and _E_PROD["hours_basis"] == "scheduled")
ok("F7 the module names no tenant, store, market or person of its own",
   not any(t in _code(MOD).lower() for t in
           ("luxelink", "vzone", "cellfonz", "diversey", "nostrand", "logistics")))

# ── §L THE LOCK ──────────────────────────────────────────────────────────────────────────────────
print("§L — the design cannot un-wire itself")
_SRC = _code(MOD)
_TREE = ast.parse(_SRC)
_fn = {n.name: n for n in ast.walk(_TREE) if isinstance(n, ast.FunctionDef)}
ok("L1 `hours_basis` is KEYWORD-ONLY and has NO default, so it cannot become a house word",
   "hours_basis" in [a.arg for a in _fn["compute_productivity"].args.kwonlyargs]
   and all(d is None for d in _fn["compute_productivity"].args.kw_defaults))
ok("L2 `person_of` is positional and has no default either",
   [a.arg for a in _fn["fold_to_people"].args.args] == ["per_rep_values", "person_of"]
   and not _fn["fold_to_people"].args.defaults)
ok("L3 EVERY catalog source has a declared fold rule",
   P.unfolded_sources() == (), f"unfolded: {P.unfolded_sources()}")
try:
    P.fold_rule("a_source_nobody_declared")
    ok("L4 …and a source with no rule is REFUSED rather than dropped", False)
except ValueError:
    ok("L4 …and a source with no rule is REFUSED rather than dropped", True)
ok("L5 the unmeasured vocabulary is DEREFERENCED from its one home, not restated",
   "_psplit.NOT_MEASURED_NO_PERSON_HOURS" in _SRC
   and '"not_measured_no_person_hours"' not in _SRC)
ok("L6 no same-person matcher lives here — the fold is handed in",
   not any(t in _SRC for t in ("folded_token_key", "token_key(", "loosely_same_person",
                               "declared_identities")))
ok("L7 the module stays PURE — no client, no query, no network",
   not any(t in _SRC for t in ("client", ".table(", ".execute(", "supabase", "requests")))
ok("L8 a rate is never the mean of rates — every rate folds from its own numerator and denominator",
   all(r[0] != "mean" for k, r in P.SOURCE_FOLD.items() if k.endswith(("_per_hour", "_per_sched_hour"))
       or k.startswith("target_attainment_")))
_RT = _code(ROUTER)
ok("L9 the router declares the basis on every call into the producer",
   _RT.count("compute_productivity(") == _RT.count("hours_basis="),
   "a caller divides by hours without saying which")
ok("L10 …and asks THIS module to fold people rather than folding them itself",
   "_prod.fold_to_people(" in _RT)
ok("L11 …through the platform's own same-person home",
   "_pi_identity.people(" in _RT or "people(" in _RT)
ok("L12 the scheduled hours are read through the declared scope-hours home, not a second reader",
   "scheduled_hours_by_key(" in _RT or "scope_hours_by_day(" in _RT)

# ── §Z ARMED NEGATIVE CONTROL ────────────────────────────────────────────────────────────────────
NEG = [
    ("Z1 an absent hours row read as 0.0 would pass", _ns["hours"] == 0.0),
    ("Z2 a rate on an unmeasured denominator would pass", _ns["boxes_per_hr"] is not None),
    ("Z3 two reps of one store reading the same attainment would pass",
     _km["target_attainment_activations"] == _ar["target_attainment_activations"]),
    ("Z4 a rate folded as the average of rates would pass",
     abs(PEOPLE["TWICE SPELLED"]["boxes_per_sched_hour"] - _avg) < 1e-9),
    ("Z5 one person ranked twice would pass", len(RANK["rows"]) == 5),
    ("Z6 a tenant with no punches reading zero per hour would pass",
     _t_c["boxes_per_hr"] == 0.0),
    ("Z7 a basis that could default would pass",
     any(d is not None for d in _fn["compute_productivity"].args.kw_defaults)),
]
for _n, _c in NEG:
    ok(_n, not _c, "the negative control did NOT fail")

print(f"\n{'='*78}\nREP PRODUCTIVITY PER SCHEDULED HOUR + STACK RANK — "
      f"{len(PASS)} passed, {len(FAIL)} failed\n{'='*78}")
for f in FAIL:
    print(f"  ✗ {f}")
if not FAIL:
    print("  ✓ every check passed")
sys.exit(1 if FAIL else 0)
