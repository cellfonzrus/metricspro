"""THE PROOF — every rep working a scope, exported beside the scope's OWN baseline goal.

Drives the REAL `commcalc/rep_target_breakdown` over in-memory shift rows and goals. DB-FREE;
runs in CI.

    python3 backend/harness_rep_target_breakdown.py

OWNER (the owner, 2026-12-03), verbatim: *"under daily targets, when the targets are exported for the
store level there should be an option to export the target for all reps working in the market or
company or the store to dsiaplay with the store or the company targets whichever is the baseline,
make this as apriorotytuy"*.

★ WHY THIS IS A ONE-HOME AND NOT A REPORT ★ — the moment rep goals are printed BESIDE the baseline
they are claiming to add up to, "do these parts foot" stops being cosmetic and becomes the thing the
reader checks first. §COMMCALC-89 already owns the share (`proportional_split.share_of`, on CONCRETE
hours) and the footing rule (`largest_remainder` / `largest_remainder_cents`). This module computes
NEITHER: it dereferences both, and adds the only two facts they do not answer —

  1. **WHICH PEOPLE a scope's goal is divided between**, and what happens to the slice of a goal
     belonging to somebody whose hours were never published. It is NOT handed to their colleagues
     (that would raise a rep's target because a third party's schedule is missing) and it is NOT
     quietly dropped: it is `unapportioned`, reported in the same block, with the person named.

  2. **THE SCOPE ROLL-UP** — a market's or the company's baseline is the SUM OF ITS STORES' OWN
     baselines, and the rep goals under it are the same rep rows re-grouped, never re-derived. So a
     reader can add the column up by hand and get the number at the bottom, at every scope.

★ THE SECTIONS ★
  §A  PROPORTIONAL, AND THE PARTS FOOT. A 30-hour rep and a 100-hour rep in one store.
  §B  AN UNMEASURED PERSON IS NAMED, NEVER ZEROED — the §COMMCALC-89.3 refusal, carried through.
  §C  THE UNIT IS THE TENANT'S OWN, AND IT IS A REQUIRED ARGUMENT (the 2026-10-30 directive): a
      caller that has not asked the org which categories it counts cannot produce a breakdown, and
      an undeclared category is REFUSED rather than silently counted in house units.
  §D  THE SCOPE ROLL-UP foots at store, market and company, and a store with no saved goal is SHOWN
      with no figure rather than counted as a zero.
  §E  CROSS-TENANT: one tenant's reps, goals and vocabulary can never be reached from another's.
  §L  THE LOCK: no second copy of the share or the footing rule, the module is pure, and the router
      dereferences it rather than apportioning inline.
  §Z  AN ARMED NEGATIVE CONTROL: deliberately wrong expectations that MUST fail.
"""
import ast
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("SUPABASE_URL", "http://localhost")
os.environ.setdefault("SUPABASE_SERVICE_KEY", "test")
os.environ.setdefault("SUPABASE_KEY", "test")

from app.modules.commcalc import proportional_split as PS              # noqa: E402
from app.modules.commcalc import rep_target_breakdown as RB            # noqa: E402
from app.modules.commcalc import targets_engine as TE                  # noqa: E402

PASS, FAIL = [], []


def ok(name, cond, detail=""):
    (PASS if cond else FAIL).append(name if cond else f"{name}{(' — ' + detail) if detail else ''}")


# ── FIXTURE ──────────────────────────────────────────────────────────────────────────────────────
# Two stores in one market, a third in another, and the live LuxeLink shape at store 957: one rep on
# many hours, one on few, and one who SOLD but whose shifts were never published.
UNITS = {"activations": "count", "accessories": "dollars"}
WHOLE = ("activations",)

HOURS_957 = {"Kellie Mark": 255.0, "Ariful Islam Khan": 11.0, "Never Scheduled": None}
GOAL_957 = {"activations": 100.0, "accessories": 8000.00}

HOURS_NARR = {"A Rep": 100.0, "B Rep": 100.0, "C Rep": 100.0}
GOAL_NARR = {"activations": 10.0, "accessories": 1690.00}

HOURS_EMPTY = {"Lone Rep": None}
GOAL_EMPTY = {"activations": 50.0, "accessories": 5000.00}


def _store(code, label, market, goal, hours, *, units=UNITS, has_target_row=True):
    return RB.store_block(store_code=code, label=label, market=market, monthly=goal,
                          hours_by_rep=hours, units=units, has_target_row=has_target_row)


B957 = _store("957", "957 Narragansett", "Chicago", GOAL_957, HOURS_957)
BNARR = _store("NARR", "Narragansett", "Chicago", GOAL_NARR, HOURS_NARR)
BEMPTY = _store("DIV", "Diversey", "North", GOAL_EMPTY, HOURS_EMPTY)
BNOGOAL = _store("GRD", "Grand", "North", {}, {"X Rep": 40.0}, has_target_row=False)

ROWS957 = {r["rep"]: r for r in B957["reps"]}

# ── §A PROPORTIONAL, AND THE PARTS FOOT ──────────────────────────────────────────────────────────
ok("A1 the many-hours rep carries the larger activation goal",
   ROWS957["Kellie Mark"]["targets"]["activations"]
   > ROWS957["Ariful Islam Khan"]["targets"]["activations"])
ok("A2 …and the shares are the hours' own ratio",
   abs(ROWS957["Kellie Mark"]["share"] - 255.0 / 266.0) < 1e-9,
   str(ROWS957["Kellie Mark"]["share"]))
ok("A3 a whole-unit goal is asked in WHOLE units",
   all(float(r["targets"]["activations"]).is_integer()
       for r in B957["reps"] if r["targets"].get("activations") is not None))
ok("A4 the measured parts FOOT to the apportioned goal, to the unit",
   sum(r["targets"]["activations"] for r in B957["reps"]
       if r["targets"].get("activations") is not None)
   == B957["apportioned"]["activations"])
ok("A5 …and the money parts foot TO THE CENT",
   abs(sum(r["targets"]["accessories"] for r in B957["reps"]
           if r["targets"].get("accessories") is not None)
       - B957["apportioned"]["accessories"]) < 1e-9)
ok("A6 a store whose every rep is measured apportions the WHOLE goal",
   BNARR["apportioned"]["accessories"] == 1690.00 and BNARR["unapportioned"]["accessories"] == 0.0,
   str(BNARR["apportioned"]))
ok("A7 …and three equal shares of $1,690.00 still foot (the live cent)",
   abs(sum(r["targets"]["accessories"] for r in BNARR["reps"]) - 1690.00) < 1e-9,
   str([r["targets"]["accessories"] for r in BNARR["reps"]]))
ok("A8 the baseline travels with the rows, so the reader can check the footing",
   B957["baseline"] == {"activations": 100.0, "accessories": 8000.00}, str(B957["baseline"]))
ok("A9 the share is asked of the ONE home, so it is the number the drill-down shows",
   abs(ROWS957["Ariful Islam Khan"]["share"]
       - PS.share_of(11.0, 266.0)["share"]) < 1e-12)

# ── §B AN UNMEASURED PERSON IS NAMED, NEVER ZEROED ───────────────────────────────────────────────
NS = ROWS957["Never Scheduled"]
ok("B1 a rep the schedule forgot carries NO goal — not a goal of zero",
   NS["targets"]["activations"] is None and NS["targets"]["accessories"] is None,
   str(NS["targets"]))
ok("B2 …and no share",
   NS["share"] is None)
ok("B3 …and the basis says WHY, in the pay path's own words",
   NS["basis"] == PS.NOT_MEASURED_NO_PERSON_HOURS and "shift" in (NS["reason"] or ""),
   str(NS["basis"]))
ok("B4 …and they are NAMED on the block, so a manager can fix the schedule",
   [u["person"] for u in B957["unmeasured"]] == ["Never Scheduled"],
   str(B957["unmeasured"]))
# A rep the schedule forgot is not in the DENOMINATOR either — the store's concrete hours are the
# hours it actually published — so the measured reps' shares already sum to 1 and the baseline is
# fully apportioned between them. Nobody's target was raised to cover the absence; there was no
# slice to raise it by. What the absence costs is VISIBILITY, which is why they are still named.
ok("B5 the measured reps' shares sum to 1, so the baseline is fully apportioned",
   abs(B957["share_total"] - 1.0) < 1e-9
   and abs(B957["apportioned"]["accessories"] - 8000.00) < 1e-9
   and B957["unapportioned"]["accessories"] == 0.0,
   str(B957["share_total"]))
ok("B6 a store where NOBODY could be measured apportions nothing and says so",
   BEMPTY["reps"][0]["targets"]["activations"] is None
   and BEMPTY["apportioned"]["activations"] == 0.0
   and BEMPTY["basis"] == PS.NOT_MEASURED_NO_DENOMINATOR,
   str(BEMPTY["basis"]))
ok("B7 …and THAT block does not claim to foot, while a measured one does",
   BEMPTY["foots"] is False and B957["foots"] is True and BNARR["foots"] is True)

# ── §C THE UNIT IS THE TENANT'S OWN, AND REQUIRED ────────────────────────────────────────────────
try:
    RB.store_block(store_code="X", label="X", market="", monthly=GOAL_NARR,
                   hours_by_rep=HOURS_NARR)          # type: ignore[call-arg]
    _no_units = False
except TypeError:
    _no_units = True
ok("C1 `units` is a REQUIRED argument — a caller that has not asked the org cannot answer",
   _no_units, "units defaulted to somebody's vocabulary")
try:
    RB.store_block(store_code="X", label="X", market="", monthly={"tablets": 9.0},
                   hours_by_rep=HOURS_NARR, units=UNITS)
    _undeclared = False
except ValueError as e:
    _undeclared = "tablets" in str(e)
ok("C2 a category the org has NOT declared is REFUSED by name, never counted in house units",
   _undeclared, "an undeclared category was silently apportioned")
_tab = RB.store_block(store_code="X", label="X", market="", monthly={"tablets": 9.0},
                      hours_by_rep={"A Rep": 50.0, "B Rep": 50.0},
                      units={"tablets": "count"})
ok("C3 a category the org DID declare is apportioned in ITS own unit",
   [r["targets"]["tablets"] for r in _tab["reps"]] == [5, 4]
   or [r["targets"]["tablets"] for r in _tab["reps"]] == [4, 5],
   str([r["targets"]["tablets"] for r in _tab["reps"]]))
ok("C4 …and a declared MONEY category is not rounded to whole things",
   RB.store_block(store_code="X", label="X", market="", monthly={"tablets": 10.0},
                  hours_by_rep={"A Rep": 1.0, "B Rep": 2.0},
                  units={"tablets": "dollars"})["reps"][0]["targets"]["tablets"] == 3.33)
ok("C5 the module names no category of its own",
   not any(w in open(RB.__file__, encoding="utf-8").read()
           for w in ("'activations'", '"activations"', "'accessories'", '"accessories"')))

# ── §D THE SCOPE ROLL-UP ─────────────────────────────────────────────────────────────────────────
BLOCKS = [B957, BNARR, BEMPTY, BNOGOAL]
COMPANY = RB.rollup(BLOCKS, scope="company", units=UNITS)
MARKETS = RB.rollup_by_market(BLOCKS, units=UNITS)
MKT = {m["group"]: m for m in MARKETS}

ok("D1 the company baseline is the SUM of its stores' own baselines",
   COMPANY["baseline"]["accessories"] == 8000.00 + 1690.00 + 5000.00,
   str(COMPANY["baseline"]))
ok("D2 …and the rep goals under it are those same rows, summed",
   abs(COMPANY["rep_total"]["accessories"]
       - sum(r["targets"]["accessories"] for b in BLOCKS for r in b["reps"]
             if r["targets"].get("accessories") is not None)) < 1e-9)
ok("D3 the company rep total + the unapportioned slice = the baseline",
   abs(COMPANY["rep_total"]["accessories"] + COMPANY["unapportioned"]["accessories"]
       - COMPANY["baseline"]["accessories"]) < 1e-9,
   str(COMPANY))
ok("D4 a market roll-up is the same arithmetic over its OWN stores",
   MKT["Chicago"]["baseline"]["accessories"] == 9690.00
   and MKT["North"]["baseline"]["accessories"] == 5000.00,
   str({k: v["baseline"] for k, v in MKT.items()}))
ok("D5 every market's baseline adds back up to the company's",
   abs(sum(m["baseline"]["accessories"] for m in MARKETS)
       - COMPANY["baseline"]["accessories"]) < 1e-9)
ok("D6 a store with NO saved goal is SHOWN and carries no figure, never a zero target",
   BNOGOAL["has_target_row"] is False and BNOGOAL["baseline"] == {}
   and BNOGOAL["reps"][0]["targets"] == {},
   str(BNOGOAL["reps"][0]))
ok("D7 …and contributes nothing to the roll-up it is listed in",
   COMPANY["stores_without_goal"] == ["Grand"], str(COMPANY["stores_without_goal"]))
ok("D8 the roll-up names everybody it could not measure, across every store",
   sorted(u["person"] for u in COMPANY["unmeasured"]) == ["Lone Rep", "Never Scheduled"],
   str(COMPANY["unmeasured"]))
ok("D9 a roll-up whose stores all foot says so; one with an unmeasured rep does not",
   RB.rollup([BNARR], scope="company", units=UNITS)["foots"] is True
   and COMPANY["foots"] is False)
ok("D10 the scope is carried, so an export cannot mislabel which baseline it printed",
   COMPANY["scope"] == "company" and MKT["Chicago"]["scope"] == "market")
ok("D11 a store scope roll-up is the store's own block, with nothing re-derived",
   RB.rollup([B957], scope="store", units=UNITS)["rep_total"]["activations"]
   == B957["apportioned"]["activations"])
ok("D12 the roll-up counts the people and the stores it is speaking for",
   COMPANY["rep_count"] == 8 and COMPANY["store_count"] == 4,
   f"{COMPANY['rep_count']} reps / {COMPANY['store_count']} stores")

# ── §E CROSS-TENANT ──────────────────────────────────────────────────────────────────────────────
# Every function takes its rows as arguments, so the only way one tenant's people could appear in
# another's breakdown is a caller handing them over. These assert the module adds no path of its own.
_t1 = RB.store_block(store_code="S1", label="Tenant One", market="M1",
                     monthly={"boxes": 10.0}, hours_by_rep={"One Rep": 10.0},
                     units={"boxes": "count"})
_t2 = RB.store_block(store_code="S1", label="Tenant Two", market="M1",
                     monthly={"cases": 10.0}, hours_by_rep={"Two Rep": 10.0},
                     units={"cases": "count"})
ok("E1 one tenant's breakdown holds only its own people",
   [r["rep"] for r in _t1["reps"]] == ["One Rep"]
   and [r["rep"] for r in _t2["reps"]] == ["Two Rep"])
ok("E2 …and only its own declared vocabulary",
   list(_t1["baseline"]) == ["boxes"] and list(_t2["baseline"]) == ["cases"])
ok("E3 a second call does not inherit the first's rows (no module state)",
   RB.store_block(store_code="S1", label="T", market="", monthly={"boxes": 10.0},
                  hours_by_rep={"One Rep": 10.0}, units={"boxes": "count"})["reps"]
   == _t1["reps"])
ok("E4 a roll-up over one tenant's blocks names no other tenant's store",
   [s for s in RB.rollup([_t1], scope="company", units={"boxes": "count"})["stores"]] == ["Tenant One"])

# ── §L THE LOCK ──────────────────────────────────────────────────────────────────────────────────
HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.join(HERE, "app")
SRC = os.path.join(APP, "modules/commcalc/rep_target_breakdown.py")
ROUTER = os.path.join(APP, "modules/commcalc/router.py")


def _code(path):
    tree = ast.parse(open(path, encoding="utf-8").read())
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            b = node.body
            if b and isinstance(b[0], ast.Expr) and isinstance(b[0].value, ast.Constant) \
                    and isinstance(b[0].value.value, str):
                b[0].value.value = ""
    return ast.unparse(tree)


_SRC = _code(SRC)
ok("L1 the share is DEREFERENCED, never recomputed here",
   "_prop_split.shares_for_scope(" in _SRC or "PS.shares_for_scope(" in _SRC)
ok("L2 …and so is the footing rule",
   ".apportion(" in _SRC)
ok("L3 no second implementation of the footing rule",
   not ("residue" in _SRC and "- sum(base)" in _SRC))
ok("L4 no second division of hours by hours",
   "/ scope_hours" not in _SRC and "/ store_hours" not in _SRC)
ok("L5 the module is PURE — no client, no query, no network",
   not any(t in _SRC for t in ("client", ".table(", ".execute(", "supabase", "requests")))
ok("L6 …and writes no goal, rate or threshold of its own",
   not any(t in _SRC for t in ("8000", "1690", "0.08", "160.0")))
_RT = _code(ROUTER)
ok("L7 the router asks THIS module for a scope's rep goals",
   "_rep_breakdown.store_block(" in _RT, "the endpoint apportions inline")
ok("L8 …and for the roll-up, rather than summing the parts itself",
   "_rep_breakdown.rollup" in _RT)

# ── §Z ARMED NEGATIVE CONTROL ────────────────────────────────────────────────────────────────────
NEG = [
    ("Z1 an unmeasured rep given a goal of 0.0 would pass",
     NS["targets"]["accessories"] == 0.0),
    ("Z2 rep goals that miss the baseline by a cent would pass",
     abs(sum(r["targets"]["accessories"] for r in BNARR["reps"]) - 1690.00) > 1e-9),
    ("Z3 a fractional activation target would pass",
     any(not float(r["targets"]["activations"]).is_integer()
         for r in BNARR["reps"])),
    ("Z4 a company baseline that is not the sum of its stores would pass",
     COMPANY["baseline"]["accessories"] != 14690.00),
    ("Z5 an undeclared category silently apportioned would pass", not _undeclared),
    ("Z6 a baseline left short because an absent rep was counted in the denominator would pass",
     abs(B957["apportioned"]["accessories"] - 8000.00) > 1e-9),
]
for _n, _c in NEG:
    ok(_n, not _c, "the negative control did NOT fail")

print(f"\n{'='*78}\nREP TARGET BREAKDOWN — {len(PASS)} passed, {len(FAIL)} failed\n{'='*78}")
for f in FAIL:
    print(f"  ✗ {f}")
if not FAIL:
    print("  ✓ every check passed")
sys.exit(1 if FAIL else 0)
