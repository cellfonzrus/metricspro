"""Offline proof (no DB/network) for THE TARGET VERDICT — owner bug report 2026-09-10:

    "on the employe dashboad under my tagrets it shows 0 achieved with on target, that needs to be
     fixed"

THE DEFECT. Six screens decided the verdict with the same one-liner:

    need > 0 ? `${need} to go` : 'target met' / '✓ on track'

`need` is `max(0, monthly - achieved)` (targets_engine.compute_scope). A category with NO TARGET SET
has monthly 0 — which is also exactly what a MISSING target row collapses to, `float(get(cat, 0) or 0)`
— so `need` is 0 and the screen rendered a green pass. A rep with no goals and no sales was told they
were on track. §A below reproduces that input against the REAL engine and pins that `need` alone
genuinely cannot tell the two apart, which is why the shared helper takes `monthly` as well.

WHY A NEW HARNESS. No existing harness covered `compute_scope`'s per-category output or the render
vocabulary: harness_area_targets.py proves `aggregate_stores` (Σ per-store == aggregate),
harness_dm_target_attribution.py the DM attribution, harness_targets_rep_name_join.py the rep-name
join. None of them can see a verdict rendered in TSX.

§B/§C/§D are STATIC assertions over the shipped frontend source, on purpose: every value involved is a
legal string and all six pages render perfectly, so neither tsc nor a build can see a screen that says
"on track" to somebody with no target (index §24, the proof-harness audit).

Run: `cd backend && python3 harness_target_state.py`
"""
import os
import re
import sys
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app.modules.commcalc import targets_engine as te   # noqa: E402
from harnesslib import js_code_only   # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name if cond else f"{name} :: {detail}")


FE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "frontend", "src")


def src(rel):
    """The file's CODE, comments stripped (harnesslib.js_code_only).

    Required, not tidiness: the comment above each fixed line quotes the defect verbatim
    ("this read `need > 0 ? 'to go' : 'on track'`"), so a raw read matches the explanation and fails
    a file that is correct. That is exactly how §C2/§D2 failed on their first run here."""
    with open(os.path.join(FE, rel), encoding="utf-8") as fh:
        return js_code_only(fh.read())


# ══ A. THE ENGINE — the input that produced the lie, against the real code ═══════════════════════
TODAY = date(2026, 9, 10)
HOURS = {date(2026, 9, d): 8.0 for d in range(1, 21)}


def actuals(prem=0.0, byod=0.0, upg=0.0, acc=0.0, day=TODAY):
    return {day: {"prem": prem, "byod": byod, "upg": upg, "acc": acc}}


no_target = te.compute_scope({}, HOURS, {}, TODAY)
check("A1 a category with NO target set computes monthly 0",
      no_target["categories"]["activations"]["monthly"] == 0, no_target["categories"]["activations"])
check("A2 ... and achieved 0, because nothing was sold either",
      no_target["categories"]["activations"]["achieved_mtd"] == 0, no_target["categories"]["activations"])
check("A3 ... and THEREFORE need 0 — the exact input every screen was reading as 'target met'",
      no_target["categories"]["activations"]["need"] == 0, no_target["categories"]["activations"])

met = te.compute_scope({"activations": 10}, HOURS, actuals(prem=12), TODAY)
short = te.compute_scope({"activations": 10}, HOURS, actuals(prem=4), TODAY)
check("A4 a REAL target that was reached also reports need 0", met["categories"]["activations"]["need"] == 0,
      met["categories"]["activations"])
check("A5 a real target not yet reached reports the gap", short["categories"]["activations"]["need"] == 6,
      short["categories"]["activations"])
check("A6 SO `need` ALONE CANNOT TELL 'no goal' FROM 'goal met' — both are 0. This is the whole "
      "defect, and it is why targetState() takes `monthly` as well as `need`",
      no_target["categories"]["activations"]["need"] == met["categories"]["activations"]["need"] == 0
      and no_target["categories"]["activations"]["monthly"] != met["categories"]["activations"]["monthly"])

# ══ B. THE SHARED VOCABULARY ═════════════════════════════════════════════════════════════════════
ts = src("lib/target-state.ts")
check("B1 there is ONE shared verdict helper", "export function targetState(" in ts)
for kind in ("unknown", "unset", "met", "short"):
    check(f"B2 it names the '{kind}' state", f"'{kind}'" in ts)
check("B3 a MISSING figure is 'unknown' — not zero, not fine",
      re.search(r"if \(m == null \|\| n == null\)[\s\S]{0,120}kind: 'unknown'", ts) is not None)
check("B4 a computed scope with NO goal is 'unset' — checked BEFORE any pass can be returned",
      re.search(r"if \(m <= 0\)[\s\S]{0,120}kind: 'unset'", ts) is not None
      and ts.index("kind: 'unset'") < ts.index("kind: 'met'"))
# SCOPED TO `targetState`'s OWN BODY. It was a whole-file count until 2026-11-12, when the sibling
# trend verdict (§COMMCALC-72) moved in beside this one — which is exactly where it belongs, since a
# trend is the same kind of fact about the same goal and needs the same refusal to call the absence
# of a target a pass. A whole-file count would have forced that sibling to live somewhere else, and
# "the gate made me put the second copy in another file" is how this vocabulary drifted apart the
# first time. The count still pins precisely what it names: targetState's three non-passing states.
_TARGET_BODY = ts.split("export function targetState")[1].split("\nexport ")[0]
check("B5 'unset' and 'unknown' are NOT passing — the absence of a goal is never a pass",
      _TARGET_BODY.count("passing: false") == 3 and _TARGET_BODY.count("passing: true") == 1)
# AND THE SIBLING IS HELD TO THE SAME RULE, by name: two of its four states mean "nobody measured
# this" and exactly one may pass.
_TREND_BODY = ts.split("export function trendState")[1].split("\nexport ")[0] if "export function trendState" in ts else ""
check("B5b the trend verdict beside it refuses to pass without a measured, real target",
      bool(_TREND_BODY) and _TREND_BODY.count("passing: true") == 1
      and _TREND_BODY.count("passing: false") == 3)
check("B6 the helper takes need, NOT achieved, so a caller cannot hand in a pair that disagrees "
      "(a second way to compute the same answer is how this drifted)",
      "targetState(monthly: unknown, need: unknown)" in ts and "achieved" not in _TARGET_BODY)

# ══ C. EVERY RENDER SITE — the class, not just the reported instance ══════════════════════════════
SITES = [
    ("components/EmployeeWidgets.impl.tsx", "the employee dashboard 'My Targets' (REPORTED)"),
    ("app/(platform)/commcalc/targets/action-plan/page.tsx", "Action Plan (team box + per-store box)"),
    ("app/(platform)/commcalc/targets/page.tsx", "Targets table + detail card"),
    ("app/(platform)/commcalc/targets/my/page.tsx", "My Targets"),
]
OLD = re.compile(r"need\s*>\s*0\s*\?[\s\S]{0,200}?(target met|on track)")
for rel, label in SITES:
    body = src(rel)
    check(f"C1 {label} uses the shared verdict", "targetState(" in body
          and "@/lib/target-state" in body)
    check(f"C2 {label} no longer decides it from `need` alone", OLD.search(body) is None,
          (OLD.search(body).group(0)[:80] if OLD.search(body) else ""))

# The colour-only sites: green on a 0 `need` said "met" just as loudly as the words did.
tg = src("app/(platform)/commcalc/targets/page.tsx")
# C3 ASSERTS THE RULE, NOT A VARIABLE NAME. This used to pin the literal
# `color: targetState(a?.monthly, a?.need).color`, where `a` was the row's hard-coded
# `categories?.activations`. §COMMCALC-94 removed that read — the Store Summary now reports a goal
# the tenant PICKED, so the row's figures arrive as `storeGoalCells(s, sumGoal)` — and the lock went
# red on a change that obeyed it. A lock anchored on the name of a local is a lock that reddens on a
# rename and gets relaxed; this asks the thing that matters instead, and is STRICTER for it: the
# colour must come from the shared verdict given THAT GOAL'S OWN monthly and need, in whatever the
# row calls them, and no colour on the page may be decided from `need` alone (the ban below).
NEED_COLOUR = re.compile(r"color:\s*targetState\(\s*[A-Za-z_$][\w?.$]*\.monthly[^,]*,"
                         r"\s*[A-Za-z_$][\w?.$]*\.need[^)]*\)\.color")
# THE SET IS DECLARED, NOT COUNTED. A first pass asserted `len(...) >= 2`, and
# harness_subject_set_lock refused it by name: a bare lower bound on a set derived from the code
# cannot tell you that the RIGHT two cells are there, and a cell that leaves is invisible as long as
# another arrives. So the two verdict-coloured cells are spelled out — the Store Summary's row and
# the detail card's tile — and a cell that stops asking the shared verdict now NAMES ITSELF in the
# diff of the two sets.
NEED_COLOUR_SITES = {
    "color: targetState(g.monthly ?? undefined, g.need ?? undefined).color",  # the Store Summary row
    "color: targetState(m.monthly, m.need).color",                            # the detail card's tile
}
_need_colours = set(NEED_COLOUR.findall(tg))
check("C3 the Targets table colours `need` from the verdict, not from `need > 0`",
      _need_colours == NEED_COLOUR_SITES,
      f"missing {sorted(NEED_COLOUR_SITES - _need_colours)} / unexpected "
      f"{sorted(_need_colours - NEED_COLOUR_SITES)}")
# And the negative: a colour chosen from the figure itself must not exist anywhere on that page.
check("C3b ...and no colour on that page is decided from `need` alone",
      re.search(r"color:[^\n]{0,80}need\s*[><]", tg) is None,
      "a green on a zero `need` said \"target met\" as loudly as the words did")
check("C4 ... and so does its detail card",
      "color: targetState(m.monthly, m.need).color" in tg)
my = src("app/(platform)/commcalc/targets/my/page.tsx")
check("C5 ... and My Targets", "color: targetState(m.monthly, m.need).color" in my)

# ══ D. THE REPORTED INSTANCE ═════════════════════════════════════════════════════════════════════
ew = src("components/EmployeeWidgets.impl.tsx")
check("D1 the widget's verdict comes from the helper", "const ts = targetState(m.monthly, m.need)" in ew)
check("D2 the phrase the owner saw is gone from the targets widget",
      "on track" not in ew.split("My Targets")[1].split("</Card>")[0])
check("D3 the gap is still shown when there IS a real gap",
      "ts.kind === 'short' ? `${v(m.need)} to go`" in ew)
check("D4 the progress bar is drawn FLAT and neutral with no target, instead of '0% of the way "
      "there' toward a goal that does not exist",
      "ts.kind === 'met' || ts.kind === 'short' ? pct : 0" in ew and "'var(--border)'" in ew)

print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
if FAIL:
    print("FAILURES:")
    for f in FAIL:
        print(" -", f)
    sys.exit(1)
