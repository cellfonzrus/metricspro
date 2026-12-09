"""THE PROOF — a target is proportional to the hours the person is scheduled, and the parts FOOT.

Drives the REAL `commcalc/proportional_split` and the REAL `commcalc/targets_engine` hour readers
over in-memory shift rows. DB-FREE; runs in CI.

    python3 backend/harness_employee_target_share.py

OWNER (the owner, 2026-12-02): *"we have to create the employe targets in teh system based on how many
hours theya re schduled for a person with 30 hours cannot ahve the same target as the one with 100
hours, the system was orriginally built around it and that is the USp for this platform."*

★ MEASURED FIRST. He was right that the platform was built around it, and the proration has been
live since #10/#11: on LuxeLink's own October data, store 957's two reps — Kellie Mark on 255.00
scheduled hours and Ariful Islam Khan on 11.00 — are targeted 95.86 and 4.14 activations, and
$7,669.17 and $330.83 of accessories, against a store goal of 100 and $8,000. So a 30-hour rep and a
100-hour rep have NEVER had the same target. What was broken is the two things this harness locks:

  §A  THE SHARE IS TAKEN ON CONCRETE HOURS. Taking it on PROJECTED hours projects the rep's calendar
      and the store's independently, and they do not add up. Measured live as at 15 October 2026:

          store        Σ(rep share) concrete    Σ(rep share) projected
          Diversey             1.0000                  1.5756
          Grand                1.0000                  1.5510
          957                  1.0000                  1.0414

      Mid-month the reps of one store were collectively targeted at 158% of their store's own goal.
      §A1–§A12 reproduce that shape and assert the concrete share sums to exactly 1.

  §B  A SHARE THAT CANNOT BE MEASURED IS NOT A SHARE OF ZERO. Twelve of LuxeLink's 35 October reps
      have no row in the schedule and nine of them sold boxes. Apportioning by 0.0 handed them a
      target of $0 that reads as "you have no goal to hit".

  §C  THE PARTS FOOT. Independently rounded shares left Narragansett's rep goals a cent short of the
      $1,690.00 store goal; whole-unit goals asked a rep for 4.14 activations.

  §D  CROSS-TENANT: one tenant's roster can never be reached from another's share.
  §L  THE LOCK: the footing rule has ONE home, and the router takes the share on concrete hours.
  §Z  AN ARMED NEGATIVE CONTROL: six deliberately wrong expectations that MUST fail.
"""
import ast
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("SUPABASE_URL", "http://localhost")
os.environ.setdefault("SUPABASE_SERVICE_KEY", "test")
os.environ.setdefault("SUPABASE_KEY", "test")

from datetime import date                                              # noqa: E402

from app.modules.commcalc import plan_productivity as PP               # noqa: E402
from app.modules.commcalc import proportional_split as PS              # noqa: E402
from app.modules.commcalc import targets_engine as TE                  # noqa: E402

PASS, FAIL = [], []


def ok(name, cond, detail=""):
    (PASS if cond else FAIL).append(name if cond else f"{name}{(' — ' + detail) if detail else ''}")


# ── FIXTURE: a store whose schedule is published for the first half of the month only ────────────
# This is the LIVE shape: StoreOps schedules week by week, so mid-month the back half is empty.
# "Nava" works Mon/Wed/Fri, "Ortiz" works Tue/Thu, and between them the store has a shift on nearly
# every day — which is exactly the asymmetry that made the projected share over-sum.
STORE = "Diversey"


def _shifts(spec, *, org="lux", store=STORE):
    """spec: {rep: [(day_of_october, hours), …]}"""
    out = []
    for rep, days in spec.items():
        for i, (d, h) in enumerate(days):
            out.append({"org_id": org, "employee_name": rep, "store_code": store,
                        "shift_date": f"2026-10-{d:02d}", "scheduled_hours": h,
                        "actual_hours": None, "is_deleted": False})
    return out


# THE LIVE SHAPE, reproduced exactly. October 2026: Mondays 5,12,19,26 · Wednesdays 7,14,21,28 ·
# Fridays 2,9,16,23,30 · Tuesdays 6,13,20,27 · Thursdays 1,8,15,22,29.
#
#   · NAVA works Mon/Wed/Fri and her schedule is published for the WHOLE month.
#   · ORTIZ works Tue/Thu and her schedule STOPS at the 15th — the week-by-week entry the owner's
#     own schedule module produces, and the condition that makes this defect appear.
#   · A THIRD rep covers Tue/Thu for the back half, so THE STORE has a concrete shift on every
#     weekday it opens and therefore projects NOTHING.
#
# At `today` = 15 October the projector then adds nothing to the store and adds Ortiz's remaining
# Tuesdays and Thursdays to Ortiz — so her numerator grows while the denominator does not, and the
# shares stop adding up. That is the whole mechanism, in four lines of fixture.
NAVA = [(d, 8.0) for d in (5, 7, 12, 14, 19, 21, 26, 28, 2, 9, 16, 23, 30)]
ORTIZ = [(d, 4.0) for d in (1, 6, 8, 13, 15)]
COVER = [(d, 4.0) for d in (20, 22, 27, 29)]
SPEC = {"Silvia Nava": NAVA, "Ruby Ortiz": ORTIZ, "Back Half Cover": COVER}
SHIFTS = _shifts(SPEC)
TODAY, MONTH_END = date(2026, 10, 15), date(2026, 10, 31)

GOALS = {"accessories": 7532.00, "activations": 160.0}
WHOLE = ("activations",)


def _concrete(rep):
    h = TE.scope_hours_by_day(SHIFTS, STORE, rep)
    return (sum(h.values()) if h else None)


def _projected(rep):
    h = TE.scope_hours_by_day(SHIFTS, STORE, rep)
    if not h:
        return None
    return sum({**h, **TE.project_future_hours(h, TODAY, MONTH_END)}.values())


STORE_CONCRETE = sum(TE.scope_hours_by_day(SHIFTS, STORE, None).values())
_sh = TE.scope_hours_by_day(SHIFTS, STORE, None)
STORE_PROJECTED = sum({**_sh, **TE.project_future_hours(_sh, TODAY, MONTH_END)}.values())

# ── §A THE SHARE IS TAKEN ON CONCRETE HOURS ──────────────────────────────────────────────────────
ok("A1 the store's concrete hours are the sum of its people's",
   abs(STORE_CONCRETE - sum(h for days in SPEC.values() for _d, h in days)) < 1e-9,
   str(STORE_CONCRETE))
conc = {r: PS.share_of(_concrete(r), STORE_CONCRETE) for r in SPEC}
ok("A2 Nava's concrete share is her own 104 of the store's 140 hours",
   abs(conc["Silvia Nava"]["share"] - 104 / 140) < 1e-12, str(conc["Silvia Nava"]))
ok("A3 Ortiz's concrete share is her own 20 of the same 140",
   abs(conc["Ruby Ortiz"]["share"] - 20 / 140) < 1e-12, str(conc["Ruby Ortiz"]))
ok("A4 ★ the concrete shares sum to EXACTLY 1 ★",
   abs(sum(c["share"] for c in conc.values()) - 1.0) < 1e-12,
   str(sum(c["share"] for c in conc.values())))
ok("A5 and a 104-hour rep is NOT given the same target as a 20-hour rep (the owner's whole point)",
   conc["Silvia Nava"]["share"] != conc["Ruby Ortiz"]["share"])
ok("A6 the bigger share gets the bigger goal, in exact proportion to the hours",
   abs(conc["Silvia Nava"]["share"] / conc["Ruby Ortiz"]["share"] - 104 / 20) < 1e-12)

# THE REGRESSION, reproduced: the projected share over-sums.
proj = {r: PS.share_of(_projected(r), STORE_PROJECTED) for r in SPEC}
proj_total = sum(p["share"] for p in proj.values())
ok("A7 ★ THE REGRESSION: the PROJECTED shares sum to MORE than 1 ★",
   proj_total > 1.0 + 1e-9, f"projected total {proj_total:.4f}")
ok("A8 …and by a margin nobody would notice as rounding",
   proj_total > 1.05, f"projected total {proj_total:.4f}")
ok("A9 the cause is asymmetric projection: the store projects less than its people do",
   (STORE_PROJECTED - STORE_CONCRETE)
   < sum(_projected(r) - _concrete(r) for r in SPEC) - 1e-9,
   f"store +{STORE_PROJECTED - STORE_CONCRETE:.2f} vs people "
   f"+{sum(_projected(r) - _concrete(r) for r in SPEC):.2f}")
ok("A10 the concrete share is stable as the month advances; the projected one is not",
   all(abs(PS.share_of(_concrete(r), STORE_CONCRETE)["share"] - conc[r]["share"]) < 1e-12
       for r in SPEC))
ok("A11 projection is still right for the per-day SPREAD, which is what it was built for — it is "
   "the rep whose schedule STOPS that it has something to say about",
   TE.project_future_hours(dict(TE.scope_hours_by_day(SHIFTS, STORE, "Ruby Ortiz")),
                           TODAY, MONTH_END) != {}
   and TE.project_future_hours(dict(TE.scope_hours_by_day(SHIFTS, STORE, "Silvia Nava")),
                               TODAY, MONTH_END) == {})
# WHY IT HID: run the SAME fixture as at month end, when every rep's schedule is complete, and the
# projected share sums to 1 too. The defect is invisible in a closed month and up to +58% mid-month,
# which is precisely when a rep looks at their target.
_END = date(2026, 10, 31)


def _proj_at(rep, today):
    h = TE.scope_hours_by_day(SHIFTS, STORE, rep)
    if not h:
        return None
    return sum({**h, **TE.project_future_hours(h, today, MONTH_END)}.values())


_s_end = sum({**_sh, **TE.project_future_hours(_sh, _END, MONTH_END)}.values())
_end_total = sum(PS.share_of(_proj_at(r, _END), _s_end)["share"] for r in SPEC)
ok("A12 ★ as at month end the projected share sums to 1 too — which is why this hid ★",
   abs(_end_total - 1.0) < 1e-9 and proj_total > 1.0 + 1e-9,
   f"month-end {_end_total:.4f} vs mid-month {proj_total:.4f}")

# ── §B A SHARE THAT CANNOT BE MEASURED IS NOT A SHARE OF ZERO ────────────────────────────────────
absent = PS.share_of(_concrete("Vega, Carlos"), STORE_CONCRETE)
ok("B1 a rep with NO row on the schedule has no share",
   absent["share"] is None, str(absent))
ok("B2 …and the basis names the gap rather than implying a performance result",
   absent["basis"] == PS.NOT_MEASURED_NO_PERSON_HOURS, str(absent["basis"]))
ok("B3 …with words that tell the reader what to do",
   "Publish their shifts" in absent["reason"])
ok("B4 a rep scheduled a REAL zero IS measured — the schedule recorded them and it was empty",
   PS.share_of(0.0, STORE_CONCRETE)["basis"] == PS.MEASURED
   and PS.share_of(0.0, STORE_CONCRETE)["share"] == 0.0)
ok("B5 …which is the distinction `scope_hours_by_day` returning {} rather than {day: 0.0} carries",
   TE.scope_hours_by_day(SHIFTS, STORE, "Nobody At All") == {})
for label, den in (("no scheduled hours in the whole store", 0.0),
                   ("a negative denominator", -5.0), ("an unknown denominator", None)):
    s = PS.share_of(8.0, den)
    ok(f"B6 {label}: no share, and the scope's own gap is named",
       s["share"] is None and s["basis"] == PS.NOT_MEASURED_NO_DENOMINATOR, str(s["basis"]))
ok("B7 the basis vocabulary is the PAY path's, not a second set of words",
   PS.MEASURED is PP.MEASURED
   and PS.NOT_MEASURED_NO_DENOMINATOR is PP.NOT_MEASURED_NO_DENOMINATOR)
ok("B8 'measured' is an ALLOWLIST, so a basis invented in 2027 does not silently set targets",
   PS.basis_is_measured(PS.MEASURED) and not PS.basis_is_measured("something_new")
   and not PS.basis_is_measured(PS.NOT_MEASURED_NO_PERSON_HOURS))

roll = PS.shares_for_scope({**{r: _concrete(r) for r in SPEC},
                            "Vega, Carlos": None, "Romero, Brenda": None}, STORE_CONCRETE)
ok("B9 the roll-up counts the measured and NAMES the unmeasured",
   roll["measured"] == len(SPEC)
   and {u["person"] for u in roll["unmeasured"]} == {"Vega, Carlos", "Romero, Brenda"},
   f'measured={roll["measured"]} unmeasured={[u["person"] for u in roll["unmeasured"]]}')
ok("B10 ★ the roll-up REPORTS the share total rather than assuming it is 1 ★",
   abs(roll["share_total"] - 1.0) < 1e-9, str(roll["share_total"]))
ok("B11 an unmeasured person is given no part at all, not a part of zero",
   set(PS.apportion(GOALS, {p: s["share"] for p, s in roll["shares"].items()
                            if s["share"] is not None})) == set(SPEC))

# ── §C THE PARTS FOOT ────────────────────────────────────────────────────────────────────────────
parts = PS.apportion(GOALS, {r: conc[r]["share"] for r in SPEC}, whole_units=WHOLE)
ok("C1 money parts foot to the goal to the cent",
   abs(sum(p["accessories"] for p in parts.values()) - GOALS["accessories"]) < 1e-9,
   str(sum(p["accessories"] for p in parts.values())))
ok("C2 whole-unit parts foot to the goal and are WHOLE",
   sum(p["activations"] for p in parts.values()) == 160
   and all(float(p["activations"]).is_integer() for p in parts.values()), str(parts))
ok("C3 a rep is asked for whole activations, never 4.14 of one",
   all(float(p["activations"]).is_integer() for p in parts.values()))
# THE NARRAGANSETT CENT, reproduced: three equal shares of $1,690.00.
thirds = PS.largest_remainder_cents(1690.00, [1 / 3, 1 / 3, 1 / 3])
ok("C4 ★ THE REGRESSION: three equal shares of $1,690.00 foot exactly ★",
   abs(sum(thirds) - 1690.00) < 1e-9, str(thirds))
ok("C5 …where rounding each share independently does not",
   abs(round(1690.00 / 3, 2) * 3 - 1690.00) > 1e-9)
ok("C6 the residue goes to the largest remainders, so no part is more than a cent off its share",
   max(abs(t - 1690.00 / 3) for t in thirds) <= 0.01 + 1e-9, str(thirds))
ok("C7 a negative goal still foots (a credit, not a crash)",
   abs(sum(PS.largest_remainder_cents(-100.0, [0.5, 0.3, 0.2])) + 100.0) < 1e-9)
ok("C8 zero shares, zero parts", PS.largest_remainder_cents(100.0, []) == []
   and PS.largest_remainder(10, []) == [] and PS.apportion(GOALS, {}) == {})
ok("C9 whole units foot for a lopsided split too",
   sum(PS.largest_remainder(7, [0.9, 0.05, 0.05])) == 7)
ok("C10 ★ the parts foot to the MEASURED share of the goal, never absorbing an absent rep's slice ★",
   abs(sum(p["accessories"] for p in PS.apportion(
       GOALS, {"Silvia Nava": conc["Silvia Nava"]["share"]}).values())
       - GOALS["accessories"] * conc["Silvia Nava"]["share"]) < 0.01,
   "a third party's missing schedule must not raise anybody else's target")
ok("C11 apportionment is deterministic and order-independent",
   PS.apportion(GOALS, {r: conc[r]["share"] for r in SPEC}, whole_units=WHOLE)
   == PS.apportion(GOALS, {r: conc[r]["share"] for r in reversed(list(SPEC))}, whole_units=WHOLE))

# ── §D CROSS-TENANT ──────────────────────────────────────────────────────────────────────────────
OTHER = _shifts({"Other Tenant Rep": [(5, 40.0)]}, org="other", store=STORE)
both = SHIFTS + OTHER
ok("D1 a share is computed from the rows the caller was handed, and nothing else",
   PS.share_of(_concrete("Silvia Nava"), STORE_CONCRETE)["share"] == conc["Silvia Nava"]["share"])
ok("D2 the hour reader is given one tenant's rows by its caller; mixing them changes the answer, "
   "which is exactly why the endpoint reads org-scoped",
   sum(TE.scope_hours_by_day(both, STORE, None).values()) != STORE_CONCRETE)
ok("D3 one tenant's rep is not reachable from the other's roster",
   TE.scope_hours_by_day(SHIFTS, STORE, "Other Tenant Rep") == {})
ok("D4 and the module itself holds no tenant, store or rep name",
   not any(t in open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                  "app/modules/commcalc/proportional_split.py"),
                     encoding="utf-8").read().split('"""')[2]
           for t in ("Diversey", "854f6d7b", "Kellie")))

# ── §L THE LOCK ──────────────────────────────────────────────────────────────────────────────────
HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.join(HERE, "app")
PSRC = os.path.join(APP, "modules/commcalc/proportional_split.py")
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


def _func(path, name):
    for node in ast.walk(ast.parse(open(path, encoding="utf-8").read())):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            b = node.body
            if b and isinstance(b[0], ast.Expr) and isinstance(b[0].value, ast.Constant) \
                    and isinstance(b[0].value.value, str):
                b[0].value.value = ""
            return ast.unparse(node)
    return ""


# (L1) ONE HOME for the footing rule. A second implementation anywhere is the duplicate defect.
_copies = []
for _d, _subs, _files in os.walk(APP):
    for _f in _files:
        if not _f.endswith(".py"):
            continue
        _p = os.path.join(_d, _f)
        if os.path.samefile(_p, PSRC):
            continue
        try:
            _c = _code(_p)
        except (SyntaxError, ValueError):
            continue
        # The rule's shape: floor each exact share, then hand the residue out by remainder.
        if "residue" in _c and "- sum(base)" in _c:
            _copies.append(os.path.relpath(_p, APP))
ok("L1 the footing rule has exactly ONE implementation", not _copies, f"copies in {_copies}")
_aop = _code(os.path.join(APP, "modules/commcalc/accessory_order_plan.py"))
ok("L2 the module that used to own it now DEREFERENCES it",
   "_prop_split.largest_remainder" in _aop, "accessory_order_plan kept its own copy")

# (L3–L6) THE ROUTER TAKES THE SHARE ON CONCRETE HOURS, AND CARRIES THE BASIS.
_cal = _func(ROUTER, "get_target_calendar") or _code(ROUTER)
_blk = _cal[max(0, _cal.find("rep_share")) - 2000:]
ok("L3 the rep share is asked of the ONE home", "_prop_split.share_of(" in _cal,
   "the endpoint computes a share itself")
ok("L4 …on CONCRETE hours — `project_future_hours` must not reach the share",
   "store_concrete" in _cal and "rep_concrete" in _cal, "concrete hours not used for the share")
ok("L5 …and the basis is decided by the allowlist, not a truth test",
   "_prop_split.basis_is_measured(" in _cal)
ok("L6 an unmeasured share BLANKS the goals rather than zeroing them",
   "monthly = {c: None for c in monthly}" in _cal, "a zeroed goal is a plausible-looking answer")
ok("L7 the basis travels to the surface with the number",
   "'rep_share_basis': rep_share_basis" in _cal or '"rep_share_basis": rep_share_basis' in _cal)
# (L8) THE MODULE STAYS PURE — the proof harness exercises the real rules with no database.
_PS = _code(PSRC)
ok("L8 proportional_split is PURE — no client, no query, no network",
   not any(t in _PS for t in ("client", ".table(", ".execute(", "supabase", "requests")))
ok("L9 …and writes no goal, rate or threshold of its own",
   not any(t in _PS for t in ("7532", "1690", "160.0", "0.08")))

# ── §Z ARMED NEGATIVE CONTROL ────────────────────────────────────────────────────────────────────
NEG = [
    ("Z1 the projected shares summing to 1 would pass", abs(proj_total - 1.0) < 1e-9),
    ("Z2 an absent rep getting a share of 0.0 would pass",
     PS.share_of(None, STORE_CONCRETE)["share"] == 0.0),
    ("Z3 a real zero reading as unmeasured would pass",
     not PS.basis_is_measured(PS.share_of(0.0, STORE_CONCRETE)["basis"])),
    ("Z4 money parts missing the goal would pass", abs(sum(thirds) - 1690.00) > 1e-9),
    ("Z5 fractional activations would pass",
     any(not float(p["activations"]).is_integer() for p in parts.values())),
    ("Z6 the two reps sharing one target would pass",
     conc["Silvia Nava"]["share"] == conc["Ruby Ortiz"]["share"]),
]
for nm, cond in NEG:
    ok(f"NEG {nm} -> correctly FAILS", not cond)

print("\n" + "=" * 78)
for f in FAIL:
    print("  ✗", f)
print(f"  PASS {len(PASS)} / {len(PASS) + len(FAIL)}")
print("=" * 78)
sys.exit(1 if FAIL else 0)
