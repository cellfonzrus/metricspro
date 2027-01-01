"""THE LOCK — AN ACHIEVEMENT AWARD IS FLAT, DATED AT BOTH ENDS, AND PAID ON THE RECORD THAT PAYS.

CLAUDE.md, "A fix is a DESIGN fix or it is not a fix": *"Name the class, not the instance… One fact,
one home, dereferenced — never copied… Lock it so it cannot un-wire."*

THE ASK (OWNER DIRECTIVE 2026-12-11, verbatim): *"3 is the minimum to qualify for the spiff of $10
only for the month of December"*.

FOUR THINGS IN THAT SENTENCE WOULD HAVE GONE WRONG, and each has a section below.

  1. "ONLY FOR THE MONTH OF DECEMBER" — `boost_terms.config_in_force` carries a declaration FORWARD
     into every month nobody re-declares (index §COMMCALC-109). That is right for a rate, which
     stands until changed, and ruinous for a one-month award: it would be paid again in January,
     February and forever, with nobody re-declaring anything. THE CLASS, and the second half of
     §COMMCALC-119's: **a declaration with no END is a promise about every month that will ever be.**

  2. "$10" — `calculator` pays `subtotal × tier`. An award placed inside the subtotal is multiplied
     by the rep's KPI tier, and 32 of the house org's 35 December 2026 reps sit at 0.50, so a declared
     $10 would have reached them as $5.00. A flat sum is a flat sum.

  3. "3 ... TRADE-INS" — two records count trade-ins and they do NOT agree. Measured read-only on the
     house org for December 1-11 2026: the till (the declared paying basis, `trade_in_basis`, owner
     ruling 2026-10-12) showed 55 trade-ins and 8 reps at three or more; the carrier's advocate report
     showed 49 and 7. Reading the carrier's score for an award would pay a different set of people
     from the one the same row pays per trade-in, in the same month.

  4. "THE SPIFF" — three mechanisms already pay a rep extra and none can express this (the duplicate
     check is a build gate): `custom_spiffs` and the flat spiffs are per-UNIT with no level and no end
     month, and `daily_incentive`'s threshold kind splits a POOL among those who qualify, off a DAY's
     closing vocabulary rather than a month's KPI metrics.

WHAT FAILS THE BUILD
  (a) ONE HOME, NOTHING REIMPLEMENTED — the comparator is `management_incentive.qualifier_pass`, the
      window arithmetic is `kpi_failing.period_within` / `metric_in_force`, and the stamp drop is
      `column_tolerant.drop_optional`, which the KPI gate now dereferences too.
  (b) THE WINDOW — bounded at both ends, through `device_history.period_sort_key`, never as text.
  (c) THE PAYING RECORD WINS — `PAY_BASIS_METRICS`, and the engine passes the count it already
      resolved through `trade_in_basis`.
  (d) THE MONEY PATH — added AFTER the tier, scaled by the gate, and it reaches the PLAN engine too.
  (e) RULE TWO — no metric, level, amount, month, tenant or carrier literal in the module.
  (f) THE WRITE — admin-only, and a promise that can never pay is refused at the save.
  (g) MEASURABILITY — a level nobody can measure is not a level that was reached.
  (h) NEGATIVE CONTROLS, each shown to fire.

Stdlib only, DB-free.    python3 backend/harness_achievement_bonus.py
"""
import ast
import os
import sys
from app.core.source_segment import source_segment  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app.modules.commcalc import achievement_bonus as ab   # noqa: E402  (pure)
from app.modules.commcalc import kpi_failing as kf         # noqa: E402  (pure)
from app.modules.commcalc import management_incentive as mi  # noqa: E402  (pure)

APP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "app")
P = F = 0


def ok(label, cond, detail=""):
    global P, F
    if cond:
        P += 1
        print("  PASS  %s" % label)
    else:
        F += 1
        print("  FAIL  %s   %s" % (label, str(detail)[:400]))


def check(label, got, want):
    ok(label, got == want, "got %r want %r" % (got, want))


def read(rel):
    with open(os.path.join(APP, rel), encoding="utf-8") as fh:
        return fh.read()


def body_of(src, func):
    """The source of ONE function, anchored on the `def` through the parser — a regex match hits the
    decorator line first and would cut the body to nothing, a lock that looks armed and measures
    nothing (the trap PR #900 hit)."""
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == func:
            return source_segment(src, node) or ""
    return ""


def code_only(src):
    """`src` with every docstring and `#` comment blanked out, so a RULE TWO scan reads CODE.

    This matters more than it looks. The module's own header QUOTES the owner's sentence — the metric,
    the level, the amount and the month — and it must, because a reader needs to know what ruling the
    shape came from. A scan over raw text would therefore fail on the very prose the house rules ask
    for, and the obvious "fix" is to delete the quotation. So the scan is taught to read code instead.
    """
    tree = ast.parse(src)
    cuts = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) \
                and isinstance(node.value.value, str):
            cuts.append((node.lineno, node.end_lineno))
    lines = src.splitlines()
    for a, b in cuts:
        for n in range(a - 1, min(b, len(lines))):
            lines[n] = ""
    return "\n".join(l.split("#")[0] if not l.strip().startswith("#") else ""
                      for l in lines)


def py_files():
    for root, _dirs, files in os.walk(APP):
        for name in sorted(files):
            if name.endswith(".py"):
                yield os.path.relpath(os.path.join(root, name), APP)


MOD = read("modules/commcalc/achievement_bonus.py")
CALC = read("modules/commcalc/calculator.py")
ROUTER = read("modules/commcalc/router.py")
CT = read("core/column_tolerant.py")
GATE = read("modules/commcalc/kpi_gate.py")

# ══════════════════════════════════════════════════════════════════════════════════════════════════
print("\n── (a) ONE HOME — the comparator, the window and the drop are all borrowed ──────")
# ══════════════════════════════════════════════════════════════════════════════════════════════════
ok("a1 the comparator is `management_incentive.qualifier_pass`, dereferenced",
   "management_incentive" in MOD and "qualifier_pass" in MOD)
# Five comparisons spelled again here would be the copy that drifts the day `eq` grows a tolerance.
_OP_SIGNS = [s for s in ("v >= t", "v > t", "v <= t", "v < t", "value >=", "value <=")
             if s in MOD]
check("a1b and no comparison is reimplemented in this module", _OP_SIGNS, [])
ok("a2 every operator it offers is one the house comparator implements",
   all(mi.qualifier_pass(o, 5, 5) in (True, False) for o in ab.OPS))
# An operator this module offers that the comparator does not implement would read as `gte` for every
# value — a level the owner declared one way, judged the other. `qualifier_pass` answers False for an
# unknown operator, so each one is driven in the direction it names.
_DIRECTIONS = {"gte": (3, 3, True), "gt": (3, 3, False), "lte": (2, 3, True),
               "lt": (3, 3, False), "eq": (3, 3, True)}
check("a2b and every operator it offers behaves as its name says",
      sorted(o for o in ab.OPS
             if o not in _DIRECTIONS
             or mi.qualifier_pass(o, _DIRECTIONS[o][0], _DIRECTIONS[o][1]) is not _DIRECTIONS[o][2]),
      [])
ok("a3 the window arithmetic is `kpi_failing.period_within`, dereferenced",
   "kpi_failing" in MOD and "period_within" in MOD)
ok("a3b and this module compares no period itself",
   "period_sort_key" not in body_of(MOD, "resolve_awards"))
ok("a4 `period_within` lives in the SAME home as `metric_in_force` and reuses it",
   "metric_in_force(effective_from, period)" in body_of(read("modules/commcalc/kpi_failing.py"),
                                                        "period_within"))
ok("a5 the stamp drop is `column_tolerant.drop_optional` — one home",
   "drop_optional" in CT and "drop_optional" in body_of(MOD, "drop_unsupported_fields"))
ok("a5b and the KPI gate dereferences the same one, not its own loop",
   "drop_optional" in body_of(GATE, "drop_unsupported_fields")
   and "row.pop(" not in body_of(GATE, "drop_unsupported_fields"))
# A second module deciding "is this award in force" is the duplicate defect.
#
# ★ SCOPED TO ONE FUNCTION, 2026-12-16 ★ — this scan used to ask whether the two needles appeared
# ANYWHERE IN ONE FILE, and `modules/commcalc/router.py` is 58,000 lines serving every surface of
# the module. It already carried `effective_to` eight times for config windows that have nothing to
# do with an award, so the first unrelated route to sort display periods through the one period home
# turned the lock red — which is what happened (§COMMCALC-133 passes
# `device_history.period_sort_key` to the upgrade report so that report does not spell a month order
# of its own, the OPPOSITE of the defect this is guarding). A co-occurrence test over a file that
# large measures nothing but file size, and a lock that goes red for doing the right thing teaches
# the next author to stop dereferencing the one home.
#
# So it asks what it MEANS: does any ONE SCOPE — a function body, or the module's top level — both
# read an award's end date and compare periods itself. That is the shape of a second module deciding
# "is this award in force", and it is still red for exactly that; the control below proves it.
def _scopes(src):
    """Every function body in `src`, plus the module level with its function bodies removed.

    Sliced by LINE RANGE off the parse tree, not by `str.replace` of each segment: the largest file
    this walks is ~58,000 lines with ~1,900 functions in it, and cutting each segment out of the
    whole text in turn is quadratic enough to time the lock out.
    """
    lines = src.split("\n")
    tree = ast.parse(src)
    out, taken = [], set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            lo, hi = node.lineno - 1, (node.end_lineno or node.lineno)
            out.append("\n".join(lines[lo:hi]))
            taken.update(range(lo, hi))
    out.append("\n".join(l for i, l in enumerate(lines) if i not in taken))
    return out


def _decides_in_force(src):
    return any("effective_to" in scope and "period_sort_key" in scope for scope in _scopes(src))


_WINDOW_OUTSIDE = sorted(
    f for f in py_files()
    if f not in ("modules/commcalc/kpi_failing.py", "modules/commcalc/achievement_bonus.py")
    and "effective_to" in read(f) and "period_sort_key" in read(f)
    and _decides_in_force(read(f)))
check("a6 no other module compares an award's end date against a period", _WINDOW_OUTSIDE, [])
_A6_SABOTAGE = ("def _in_force(award, period):\n"
                "    return period_sort_key(award['effective_to']) >= period_sort_key(period)\n")

# ══════════════════════════════════════════════════════════════════════════════════════════════════
print("\n── (b) THE WINDOW — bounded at BOTH ends, and never compared as text ────────────")
# ══════════════════════════════════════════════════════════════════════════════════════════════════
DEC = {"metric_key": "tradein", "level": 3, "amount": 10,
       "effective_from": "December 2026", "effective_to": "December 2026"}
check("b1 the declared month pays", len(ab.resolve_awards([DEC], "December 2026")[0]), 1)
check("b2 the month AFTER the end does not", len(ab.resolve_awards([DEC], "January 2027")[0]), 0)
check("b3 the month BEFORE the start does not", len(ab.resolve_awards([DEC], "November 2026")[0]), 0)
check("b4 and the month that does not pay is REPORTED, not silently absent",
      [i["reason"] for i in ab.resolve_awards([DEC], "January 2027")[1]],
      ["not in force for this period"])
# THE TRAP: a later month in the same year whose NAME sorts earlier. 'December 2027' < 'January 2027'
# is True as text while being eleven months AFTER it, so a string compare keeps paying a bounded
# award for most of the following year and reads perfectly.
ok("b5 the text-sort trap: an award ending January 2027 does not pay in December 2027",
   "December 2027" < "January 2027"   # the trap is real...
   and len(ab.resolve_awards([dict(DEC, effective_from="January 2027",
                                   effective_to="January 2027")], "December 2027")[0]) == 0)
check("b6 the same month spelled the other way is the same month",
      len(ab.resolve_awards([dict(DEC, effective_from="2026-12", effective_to="2026-12")],
                            "December 2026")[0]), 1)
check("b7 an award with NO end is in force and says so",
      [a["unbounded"] for a in ab.resolve_awards([dict(DEC, effective_to="")], "March 2030")[0]],
      [True])
check("b8 an award with an end is NOT reported as unbounded",
      [a["unbounded"] for a in ab.resolve_awards([DEC], "December 2026")[0]], [False])
# The unreadable cases, mirrored from `metric_in_force` and asserted by name.
check("b9 an END nobody can place does not expire the award",
      kf.period_within("December 2026", "whenever", "March 2030"), True)
check("b10 a DATED award is refused when the period cannot be placed",
      kf.period_within("December 2026", "December 2026", "whenever"), False)
check("b10b an award with no dates at all has no date question to answer, so it stands",
      kf.period_within("", "", "whenever"), True)
check("b11 an unplaceable period is refused even an unbounded award",
      kf.period_within("December 2026", "", "whenever"), False)

# ══════════════════════════════════════════════════════════════════════════════════════════════════
print("\n── (c) THE PAYING RECORD WINS over the carrier's score ─────────────────────────")
# ══════════════════════════════════════════════════════════════════════════════════════════════════
check("c1 trade-ins are judged on the pay basis, not the KPI score",
      ab.value_for("tradein", {"tradein": 2}, {"trade_ins": 3}), 3.0)
check("c2 so the rep the engine pays per trade-in is the rep the award pays",
      ab.compute(ab.resolve_awards([DEC], "December 2026")[0],
                 {"tradein": 2}, {"trade_ins": 3})[0], 10.0)
check("c3 a metric with no declared pay basis is judged on the KPI score",
      ab.value_for("atu", {"atu": 61}, {"trade_ins": 99}), 61.0)
check("c4 a pay basis the engine did not compute falls back to the score, honestly",
      ab.value_for("tradein", {"tradein": 4}, {}), 4.0)
ok("c5 the pay-basis map names the home of the ruling it is dereferencing",
   "trade_in_basis" in MOD and "2026-10-12" in MOD)
ok("c6 the engine passes the count it ALREADY resolved through that home",
   "'trade_ins': rep.get('trade_ins')" in CALC)
# A SECOND COUNT inside this module would be the defect. It must own no classification at all.
check("c7 the module classifies no sales row of its own",
      [w for w in ("tender_type", "department", "category", "trans_id") if w in code_only(MOD)], [])

# ══════════════════════════════════════════════════════════════════════════════════════════════════
print("\n── (d) THE MONEY PATH — after the tier, scaled by the gate, both engines ───────")
# ══════════════════════════════════════════════════════════════════════════════════════════════════
ok("d1 the award is OUTSIDE the subtotal", "+ _bonus_paid" not in CALC.split("subtotal = ")[1].split("\n")[0])
ok("d2 and is added AFTER the tier multiplies the subtotal",
   "'total_payout': subtotal * tier + _bonus_paid," in CALC)
ok("d3 the gate is the one multiplier that touches it, read from the gate's own home",
   "_bonus_mult = _kpi_gate.gated_tier(1.0, _gate_v)" in CALC
   and "_bonus_paid = round(_bonus_total * _bonus_mult, 2)" in CALC)
ok("d4 the award reaches the PLAN engine too (a feature for every tenant)",
   "_bonus.stamp(plan_rows[-1]" in CALC and "_ab.row_amount(row)" in ROUTER)
ok("d5 the plan engine ADDS it where the plan amount lands, not to a replaced subtotal",
   "+ _ab.row_amount(row))" in ROUTER)
check("d6 a tenant that declared nothing gets no stamp at all, so its rows are byte-identical",
      sorted(ab.stamp({}, 0.0, [])), [])
check("d7 and no award means no money", ab.compute([], {"tradein": 99}, {"trade_ins": 99}), (0.0, []))
_r = ab.stamp({}, 10.0, ab.compute(ab.resolve_awards([DEC], "December 2026")[0], {}, {"trade_ins": 5})[1])
check("d8 the stamp records the amount", _r[ab.ROW_AMOUNT], 10.0)
check("d9 the gate's withholding is in the stamp, so money and record cannot disagree",
      ab.stamp({}, 10.0, ab.compute(ab.resolve_awards([DEC], "December 2026")[0],
                                    {}, {"trade_ins": 5})[1], 0.0)[ab.ROW_AMOUNT], 0.0)
ok("d10 and it says WHY in words",
   "gate" in ab.stamp({}, 10.0, ab.compute(ab.resolve_awards([DEC], "December 2026")[0],
                                           {}, {"trade_ins": 5})[1], 0.0)[ab.ROW_AWARDS]["withheld"].lower())
check("d11 an award is never a deduction", ab.row_amount({ab.ROW_AMOUNT: -50}), 0.0)
check("d12 a row no award touched reads 0.0, so existing plan pay is unchanged",
      ab.row_amount({}), 0.0)
ok("d13 the record waits for its column; the money does not — the drop names only the stamp",
   "drop_unsupported_fields" in ROUTER
   and "ROW_FIELDS" in code_only(body_of(MOD, "drop_unsupported_fields"))
   and "total_payout" not in code_only(body_of(MOD, "drop_unsupported_fields")))
check("d14 the stamp is dropped when the column is absent",
      ab.ROW_AMOUNT in ab.drop_unsupported_fields([{ab.ROW_AMOUNT: 10}], {})[0], False)
check("d15 and kept when it is present",
      ab.drop_unsupported_fields([{ab.ROW_AMOUNT: 10}], {ab.ROW_AMOUNT: True})[0][ab.ROW_AMOUNT], 10)
# ANCHORED ON THE FACT, NOT ON THE PUNCTUATION (widened 2026-12-14, §COMMCALC-125). This read
# `"*_ab.ROW_FIELDS)" in ROUTER` — the closing paren asserting the splat was the LAST item in the
# probe tuple. A THIRD optional stamp joining the same probe is exactly what the tuple is for, and
# it moved the paren, so a correct change reddened a lock that was only ever trying to prove the
# award's columns are probed. Reading the probe function's OWN body proves that strictly harder:
# the splat must be inside the probe, not merely somewhere in a 60,000-line file.
ok("d16 the writer probes the award's columns alongside the gate's",
   "*_ab.ROW_FIELDS" in body_of(ROUTER, "_probe_rep_comm_engine_cols")
   and "*_kpi_gate.ROW_FIELDS" in body_of(ROUTER, "_probe_rep_comm_engine_cols"))

# ══════════════════════════════════════════════════════════════════════════════════════════════════
print("\n── (e) RULE TWO — nothing in that sentence is spelled in code ──────────────────")
# ══════════════════════════════════════════════════════════════════════════════════════════════════
# THE DECLARED EXCEPTION, named rather than pattern-matched: `tradein` appears once, as the KEY of
# `PAY_BASIS_METRICS`, which is a ruling about WHICH RECORD PAYS and not a level, amount or month.
_CODE_BODY = code_only(MOD)
check("e1 the module names no month", [m for m in ("December", "January", "November") if m in _CODE_BODY], [])
# NOT a text scan for "10": `10 ** 9` is this platform's unplaceable-period sentinel and lives here
# legitimately. The claim is that the module declares no DEFAULT level or amount at module scope — a
# house default for either would be one tenant's promotion hiding behind a constant.
_MODULE_NUMBERS = sorted(
    t.targets[0].id for t in ast.parse(MOD).body
    if isinstance(t, ast.Assign) and isinstance(t.targets[0], ast.Name)
    and isinstance(t.value, ast.Constant) and isinstance(t.value.value, (int, float)))
check("e2 the module declares no default level and no default amount", _MODULE_NUMBERS, [])
check("e3 the module names no tenant or carrier",
      [t for t in ("Cellfonz", "Boost", "LuxeLink", "cellfonz", "boost") if t in _CODE_BODY], [])
_METRICS = [k for k in _CODE_BODY.split() if k.strip('",:') in ("tradein", "unlockhealth", "atu")]  # noqa: E501
check("e4 the only metric key in code is the declared pay-basis one", sorted(set(
      k.strip('",:') for k in _METRICS)), ["tradein"])
check("e5 and it is there as a PAY-BASIS ruling, nothing else",
      list(ab.PAY_BASIS_METRICS), ["tradein"])
ok("e6 no house list of metrics stands behind the vocabulary argument",
   "metric_keys=None" in MOD and "BUILTIN" not in _CODE_BODY)
check("e7 a tenant that declares nothing has no award — never another tenant's",
      ab.resolve_awards(None, "December 2026"), ([], []))

# ══════════════════════════════════════════════════════════════════════════════════════════════════
print("\n── (f) THE WRITE — admin-only, and an unpayable promise is refused ─────────────")
# ══════════════════════════════════════════════════════════════════════════════════════════════════
_SAVE = body_of(ROUTER, "save_config")
ok("f1 the write is gated by the module's own admin check", "_require_commission_admin" in _SAVE)
ok("f2 and the award column is one of the columns that triggers it", "_ab.CONFIG_COLUMN" in _SAVE)
ok("f3 the save validates before storing", "_ab.validate(" in _SAVE)
ok("f4 the metric list it validates against is the TENANT's, read per request",
   "_kpi_defs(org_id" in _SAVE)
ok("f5 a vocabulary read that fails leaves the check UNASKED, never refuses on it",
   "_known = None" in _SAVE)
check("f6 an award with no level is refused",
      [p["problem"] for p in ab.validate([{"metric_key": "tradein", "amount": 10}])],
      ["names no level to reach"])
check("f7 an award with no amount is refused",
      [p["problem"] for p in ab.validate([{"metric_key": "tradein", "level": 3}])],
      ["names no amount to pay"])
check("f8 an award on a metric the tenant does not measure is refused",
      [p["problem"] for p in ab.validate([{"metric_key": "nope", "level": 3, "amount": 10}],
                                         {"tradein"})],
      ["names 'nope', which this tenant is not measured on"])
check("f9 a negative award is refused",
      [p["problem"] for p in ab.validate([{"metric_key": "t", "level": 3, "amount": -10}])],
      ["pays a negative amount — an award is a payment, not a deduction"])
check("f10 a month nobody can place is refused",
      [p["problem"] for p in ab.validate([{"metric_key": "t", "level": 1, "amount": 1,
                                           "effective_from": "Smarch"}])],
      ["effective_from is not a month this system can place ('Smarch')"])
check("f11 a window that ends before it starts is refused",
      [p["problem"] for p in ab.validate([{"metric_key": "t", "level": 1, "amount": 1,
                                           "effective_from": "March 2027",
                                           "effective_to": "January 2027"}])],
      ["ends before it starts"])
check("f12 an UNBOUNDED award is not an error — it is a legitimate declaration",
      ab.validate([{"metric_key": "t", "level": 1, "amount": 1, "effective_from": "March 2027"}]), [])
check("f13 the owner's own ruling validates clean", ab.validate([DEC], {"tradein"}), [])

# ══════════════════════════════════════════════════════════════════════════════════════════════════
print("\n── (g) MEASURABILITY — a level nobody measured was not reached ─────────────────")
# ══════════════════════════════════════════════════════════════════════════════════════════════════
_A = ab.resolve_awards([DEC], "December 2026")[0]
_t, _rows = ab.compute(_A, {}, {})
check("g1 nothing measured pays nothing", _t, 0.0)
check("g2 and is reported as NOT MEASURED, not as a failed zero",
      (_rows[0]["measured"], _rows[0]["value"]), (False, None))
_t0, _rows0 = ab.compute(_A, {"tradein": 0}, {})
check("g3 a measured ZERO is a different fact, and is reported as measured",
      (_t0, _rows0[0]["measured"], _rows0[0]["value"]), (0.0, True, 0.0))
check("g4 falling short pays nothing", ab.compute(_A, {}, {"trade_ins": 2})[0], 0.0)
check("g5 reaching the level exactly pays", ab.compute(_A, {}, {"trade_ins": 3})[0], 10.0)
check("g6 exceeding it pays the SAME flat sum, never a multiple",
      ab.compute(_A, {}, {"trade_ins": 30})[0], 10.0)
check("g7 every declared award gets a row, paid or not", len(_rows), 1)
check("g8 an unfinished declaration is reported to the run, not swallowed",
      "achievement_bonus_ignored" in CALC, True)

# ══════════════════════════════════════════════════════════════════════════════════════════════════
print("\n── (h) ARMED negative controls — these MUST fail if the checks above are real ──")
# ══════════════════════════════════════════════════════════════════════════════════════════════════


def armed(label, cond):
    """`cond` is the SABOTAGED claim: it must be False, or the check above it proves nothing."""
    ok("h %s" % label, not cond, "the sabotage passed — the check above is vacuous")


armed("a second home deciding whether an award is in force would pass a6",
      not _decides_in_force(_A6_SABOTAGE))
armed("an award ending in December would be refused in December",
      len(ab.resolve_awards([DEC], "December 2026")[0]) == 0)
armed("a string compare would keep a January-2027 award alive in December 2027",
      ("December 2027" >= "January 2027"))
armed("the carrier's score would decide an award on trade-ins",
      ab.value_for("tradein", {"tradein": 2}, {"trade_ins": 3}) == 2.0)
armed("exceeding the level would pay a multiple of the award",
      ab.compute(_A, {}, {"trade_ins": 30})[0] > 10.0)
armed("an unmeasured level would read as reached",
      ab.compute(_A, {}, {})[0] > 0.0)
armed("a tenant with no declaration would acquire an award",
      ab.resolve_awards(None, "December 2026")[0] != [])
armed("the award would be inside the subtotal, where the tier halves it",
      "subtotal = prem_comm + byod_comm + upg_comm + acc_comm + setup_comm + trade_comm "
      "+ acima_comm + custom_comm + _bonus_paid" in CALC)
armed("a declaration missing its amount would be stored",
      ab.validate([{"metric_key": "tradein", "level": 3}]) == [])

print("\n" + "=" * 78)
print("  %s %d / %d" % ("PASS" if F == 0 else "FAIL", P, P + F))
print("=" * 78)
sys.exit(1 if F else 0)
