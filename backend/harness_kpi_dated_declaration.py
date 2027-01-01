"""THE LOCK — A KPI DECLARATION CARRIES A START DATE, AND NO CLOSED MONTH IS RE-SCORED.

CLAUDE.md, "A fix is a DESIGN fix or it is not a fix": *"Name the class, not the instance… One fact,
one home, dereferenced — never copied… Lock it so it cannot un-wire."*

THE ASK (OWNER DIRECTIVE 2026-12-11, verbatim excerpt): *"Trade ins are the 8th kpi, and they will be
measured for payout, effective January"*. There was nowhere on the platform to say "effective
January".

THE DEFECT THAT WOULD HAVE SHIPPED WITH IT. `commcalc.carrier_kpi_metric` (migration 060) says which
metrics a tenant is scored on and said nothing about when each one started counting, so saving a
metric made it scored for EVERY period the instant it was saved. The commission engine recalculates
closed months on demand — a late feed landing queues one — so a metric added in December would
re-score November and October the next time anything recalculated them, moving pay on months that
were already paid. Measured before building (house org, `rep_commissions`): 8 of 42 November reps sit
at 4 of 7 KPIs met on a $2,394.15 subtotal, and the reduced tier needs 5, so one more met metric is
about $598.54 of November pay moving on a month nobody asked to re-open.

THE CLASS: **a policy with no start date is a claim about every month that ever was.** The same class
twice already here — index §COMMCALC-86 (a policy stored per period, which evaporated the month after
it was set) and LuxeLink's clocked-hours switch, which needed a dated floor so September and October
stayed untouched.

WHAT FAILS THE BUILD
  (a) ONE HOME. `kpi_failing.metric_in_force` / `.defs_in_force` are the only deciders of "was this
      metric scored in that month". No second module may compare a start against a period.
  (b) THE READER DEREFERENCES IT. `router._kpi_defs` takes the period, reads `effective_from` and
      filters through the home — and does NOT answer a dated declaration with the house fallback.
  (c) THE MONEY PATH ASKS THE QUESTION. `_calc_inputs` passes the period being calculated, and every
      other caller either passes its own period or is excused here by name.
  (d) THE EIGHTH METRIC IS A TENANT DECLARATION, NOT A HOUSE DEFAULT, and it scores the rep's own
      count — never the carrier's logistics columns, never a store figure rolled down.
  (e) BEHAVIOURAL — the decision driven for real, including the text-comparison trap that makes
      'January 2027' sort before 'December 2026'.
  (f) NEGATIVE CONTROLS, each shown to fire.

Stdlib only, DB-free.    python3 backend/harness_kpi_dated_declaration.py
"""
import ast
import os
import re
import sys
from app.core.source_segment import source_segment  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app.modules.commcalc import kpi_failing as kf        # noqa: E402  (pure)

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


def read(rel):
    with open(os.path.join(APP, rel), encoding="utf-8") as fh:
        return fh.read()


def body_of(src, func):
    """The source text of one function, so a scan cannot be satisfied by a mention elsewhere in a
    50,000-line file. Anchored on the `def` itself rather than a regex match, because a decorator
    line matches first and would cut the body to nothing — a lock that looks armed and measures
    nothing (the trap this harness's sibling hit on PR #900)."""
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == func:
            return source_segment(src, node) or ""
    return ""


def py_files():
    for root, _dirs, files in os.walk(APP):
        for name in sorted(files):
            if name.endswith(".py"):
                yield os.path.relpath(os.path.join(root, name), APP)


def call_sites(src, name):
    """(enclosing top-level function, argument text) for every call to `name`, with nested calls kept
    whole. A `[^)]*` regex stops at the FIRST closing bracket, which for `_kpi_defs(org_id,
    _kpi_carrier_id(client, org_id), period)` is the inner one — so the period would read as absent
    and the lock would red on correct code. Balanced, through the parser."""
    out, stack = [], []

    class V(ast.NodeVisitor):
        def visit_FunctionDef(self, n):
            stack.append(n.name)
            self.generic_visit(n)
            stack.pop()

        visit_AsyncFunctionDef = visit_FunctionDef

        def visit_Call(self, n):
            if getattr(n.func, "id", None) == name and stack:
                out.append((stack[0], ", ".join((source_segment(src, a) or "")
                                                for a in n.args)))
            self.generic_visit(n)

    V().visit(ast.parse(src))
    return out


ROUTER = read("modules/commcalc/router.py")
KPIF = read("modules/commcalc/kpi_failing.py")
# THE BODY THAT DECIDES THIS, re-pointed 2026-12-17 (§COMMCALC-136). `_kpi_defs` kept its NAME and
# every caller, and its body moved to `_kpi_defs_split`, which answers the same registry read as two
# sets — scored this month, and declared for a later one. The facts below (tolerant read, fallback
# before the filter, period=None means no filter) are properties of THAT body, so they are checked
# there; b0 pins that the named reader is a dereference of it and nothing else, which is what stops
# the two from ever answering differently.
DEFS = body_of(ROUTER, "_kpi_defs_split")
NAMED = body_of(ROUTER, "_kpi_defs")
GATHER = body_of(ROUTER, "_calc_inputs")
TABLE = "carrier_kpi_metric"
COL = "effective_from"

# ══════════════════════════════════════════════════════════════════════════════════════════════════
print("\n(a) ONE HOME — nobody else decides whether a metric was scored in a month")
# ══════════════════════════════════════════════════════════════════════════════════════════════════
ok("a1 metric_in_force exists and is callable", callable(getattr(kf, "metric_in_force", None)))
ok("a2 defs_in_force exists and is callable", callable(getattr(kf, "defs_in_force", None)))
ok("a3 each is declared in kpi_failing and nowhere else",
   sum(1 for rel in py_files() if "def metric_in_force(" in read(rel)) == 1
   and sum(1 for rel in py_files() if "def defs_in_force(" in read(rel)) == 1)

# WHO MAY NAME THE COLUMN AT ALL. `effective_from` is a column name several unrelated tables use
# (store leases, the payroll hours basis), so the ban cannot be on the word — it is on naming it in
# the same breath as THIS table. A file that reads the KPI registry AND this column is answering the
# question this harness exists for, and only these two may.
REGISTRY_COL_EXCUSED = {
    "modules/commcalc/router.py": "the reader, the saver and the screen's probe.",
    "modules/commcalc/kpi_failing.py": "THE HOME — it judges the value (it names no table).",
}
_offenders = [rel for rel in py_files()
              if rel not in REGISTRY_COL_EXCUSED
              and TABLE in read(rel) and re.search(r"(?<![a-z_])%s" % COL, read(rel))]
ok("a4 no other module reads the registry's start date", not _offenders, _offenders)
_fns = [n.name for n in ast.walk(ast.parse(ROUTER))
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
        and TABLE in (source_segment(ROUTER, n) or "")
        and re.search(r"(?<![a-z_])%s" % COL, source_segment(ROUTER, n) or "")]
ok("a5 exactly the reader, the saver and the screen's probe name it in the router",
   sorted(_fns) == sorted(["_kpi_defs_split", "_kpi_definition_sets", "list_carrier_kpi_metrics",
                           "save_carrier_kpi_metric"]), _fns)
ok("a6 the home compares through the period-spelling home, never as text",
   "period_sort_key" in body_of(KPIF, "metric_in_force")
   and not re.search(r"effective_from\s*[<>]", KPIF))
ok("a7 the home grows no month-name table of its own",
   not re.search(r"['\"](?:january|december)['\"]", KPIF, re.I))

# ══════════════════════════════════════════════════════════════════════════════════════════════════
print("\n(b) THE READER DEREFERENCES IT — and a dated declaration is not answered with the house set")
# ══════════════════════════════════════════════════════════════════════════════════════════════════
ok("b1 _kpi_defs takes a period", re.search(r"def _kpi_defs\([^)]*period", NAMED) is not None)
ok("b2 it defaults to None, so every pre-existing caller is unmoved",
   re.search(r"def _kpi_defs\([^)]*period\s*=\s*None", NAMED) is not None
   and re.search(r"def _kpi_defs_split\([^)]*period\s*=\s*None", DEFS) is not None)
ok("b0 the named reader is a dereference of the split, with no filter of its own",
   "_kpi_defs_split(" in NAMED and COL not in NAMED and "defs_in_force" not in NAMED)
ok("b3 it dereferences the home rather than filtering itself", "defs_split(" in DEFS)
ok("b4 it writes no comparison of its own",
   not re.search(r"period_sort_key|%s\s*[<>]" % COL, DEFS))
ok("b5 it reads the column tolerantly (absent before the migration, never probed into a 400)",
   re.search(r"\.get\(['\"]%s['\"]\)" % COL, DEFS) is not None)
# THE ONE THAT MATTERS. `out or ACTION_KPI_DEFS` was the old tail: once the date filter runs, that
# `or` would answer "this tenant's metrics have not started yet" with the house seven — the "a
# default copied into data" defect pointing the other way.
ok("b6 the fallback is decided BEFORE the filter, never after",
   not re.search(r"defs_in_force\([^\n]*\)\s*or\s*ACTION_KPI_DEFS", DEFS)
   and "return out or ACTION_KPI_DEFS" not in DEFS)
ok("b7 the fallback still stands in when the tenant has declared nothing",
   "return ACTION_KPI_DEFS" in DEFS)
ok("b8 no period asked → the list comes back whole, by construction",
   re.search(r"if period is None:\s*\n\s*return out, \[\]", DEFS) is not None)
# ...AND NOTHING IS PENDING WHEN NO MONTH WAS NAMED. "Declared for later" is a claim ABOUT a month,
# so a caller that named none must not be handed one (§COMMCALC-136).
ok("b9 no period asked → nothing is reported as declared-for-later",
   kf.defs_split((("k", "K", "c", 1.0),), {"k": "January 2027"}, None)[1] == ())

# ══════════════════════════════════════════════════════════════════════════════════════════════════
print("\n(c) THE MONEY PATH ASKS THE QUESTION")
# ══════════════════════════════════════════════════════════════════════════════════════════════════
_MONEY = [a for _fn, a in call_sites(GATHER, "_kpi_defs")]
ok("c1 _calc_inputs passes the period being calculated",
   len(_MONEY) == 1 and _MONEY[0].rstrip().endswith("period"), _MONEY)
# EVERY OTHER CALLER, by name. A caller with a period in scope that does not pass it shows a set the
# pay engine did not score — the divergence §19.28 closed, in its dated form.
# BOTH SPELLINGS OF THE READER (§COMMCALC-136). `_kpi_defs` is the dereference every older caller
# uses and `_kpi_defs_split` is the body; a caller of either is a reader of the registry and owes the
# same answer to "does it know its month", so both are gathered here rather than one being a blind
# spot the other's name hides.
CALLS = call_sites(ROUTER, "_kpi_defs") + call_sites(ROUTER, "_kpi_defs_split")
_undated = [fn for fn, a in CALLS if len(a.split(",")) < 3]
ok("c2 every router call site passes a period", not _undated, _undated)
# THE DECLARED SET, not a count. A bare lower bound (`len(CALLS) >= 5`) is how a guard goes blind:
# it stays green while a reader disappears, and it cannot say WHICH reader. Named, so adding a sixth
# reader of the KPI registry is a deliberate edit here that re-asks "does it know its month".
KPI_DEFS_READERS = {
    "_calc_inputs":              "the pay path — the month being calculated",
    "get_kpi_failing":           "the failing-KPI report",
    "rep_coaching":              "the rep's own commission screen",
    "get_action_plan":           "the targets action plan",
    "_boost_payout_structure_doc": "the payout handout — the month it is FOR",
    # SIXTH, added with the qualification gate (§COMMCALC-120). The gate's picker must offer the
    # metrics the engine scores, not the registry as stored (which is empty for a tenant that has
    # declared none and is still scored on the built-in set). Its `period` is optional: the KPI
    # definitions editor asks for the whole set, the gate's picker asks for one month's.
    # RE-POINTED 2026-12-17 (§COMMCALC-136): the KPI-definitions endpoint no longer reads the
    # resolver itself. `_kpi_definition_sets` does, once, and BOTH KPI surfaces read that — the
    # admin screen and the rep's own dashboard, which until today each carried their own list of
    # seven metrics and the house targets. One builder is why they cannot name different sets.
    "_kpi_definition_sets":      "every KPI surface — the month being shown",
    # The named dereference itself (§COMMCALC-136). `_kpi_defs` is one line — it calls the split and
    # returns its first half — and it is listed because it IS a call site: leaving it out would mean
    # the lock could not tell this dereference from a reader that had grown a filter of its own.
    "_kpi_defs":                 "the named reader — passes the month straight through",
    # SEVENTH, added with the achievement award (§COMMCALC-122). The SAVE validates that an award
    # names a metric this tenant is measured on — the tenant's own vocabulary, never a house list
    # (owner directive 2026-10-30). It passes NO period ON PURPOSE: an award may be declared now and
    # start months from now, so the question is "is this one of your metrics at all", not "is it
    # scored this month". `period=None` is exactly that question, and this is the one reader for
    # which a period would be the defect.
    "save_config":               "the award's write — is this one of the tenant's own metrics",
}
ok("c3 the readers of the KPI registry are exactly the declared ones",
   {fn for fn, _a in CALLS} == set(KPI_DEFS_READERS),
   sorted({fn for fn, _a in CALLS} ^ set(KPI_DEFS_READERS)))
ok("c4 the pay engine does not re-read the registry itself — it is handed the set",
   ".table('%s')" % TABLE not in read("modules/commcalc/calculator.py")
   and '.table("%s")' % TABLE not in read("modules/commcalc/calculator.py"))

# ══════════════════════════════════════════════════════════════════════════════════════════════════
print("\n(d) THE EIGHTH METRIC — a tenant declaration, scoring the rep's own count")
# ══════════════════════════════════════════════════════════════════════════════════════════════════
KEY = "tradein"
ok("d1 it has a rep-grain feed column", kf.REP_DLAR_COLUMNS.get(KEY) == ("trade_ins",))
# A HOUSE DEFAULT WOULD SCORE EVERY TENANT (owner: "this is applicable to Cellfonz r us as kpi").
# BUILTIN_KPI_DEFS is what `_kpi_defs` falls back to for a tenant that has declared nothing, so a key
# added there is scored for tenants that never asked for it, on carriers that publish no such figure.
ok("d2 it is NOT in the house fallback set",
   KEY not in [k for (k, _l, _c, _d) in kf.BUILTIN_KPI_DEFS])
ok("d3 the carrier's own logistics columns score nobody",
   not any(c in cols for cols in kf.REP_DLAR_COLUMNS.values()
           for c in ("trade_ins_received", "trade_ins_reimbursed"))
   and not any(c in kf.STORE_KPI_COLUMNS.values()
               for c in ("trade_ins_received", "trade_ins_reimbursed")))
ok("d4 it is measured at rep grain", kf.grain_of(KEY) == kf.GRAIN_REP)
ok("d5 a rep with no advocate row reads no_data, never the store's number",
   kf.rep_kpi_values([(KEY, "T", "kpi_tradein_target", 3)],
                     rep_row={}, store_row={"trade_ins": 9})[0][KEY] is None)
ok("d6 a measured zero is a measurement, not a blank",
   kf.rep_kpi_values([(KEY, "T", "kpi_tradein_target", 3)],
                     rep_row={"trade_ins": 0})[0][KEY] == 0.0)
ok("d7 auto_fed derives from the feed maps, so no hand-entry box is offered for it",
   kf.auto_fed(KEY) is True and "REP_DLAR_COLUMNS" in body_of(KPIF, "auto_fed"))

# ══════════════════════════════════════════════════════════════════════════════════════════════════
print("\n(e) BEHAVIOURAL — the decision, driven for real")
# ══════════════════════════════════════════════════════════════════════════════════════════════════
SEVEN = [tuple(d) for d in kf.BUILTIN_KPI_DEFS]
EIGHT = SEVEN + [(KEY, "Trade-ins", "kpi_tradein_target", 3)]
STARTS = {KEY: "January 2027"}


def keys(period, starts=STARTS, defs=EIGHT):
    return [d[0] for d in kf.defs_in_force(defs, starts, period)]


ok("e1 an undated metric is in force for every period",
   keys("July 2026", {}) == [d[0] for d in EIGHT] and keys(None, {}) == [d[0] for d in EIGHT])
ok("e2 the month before the start does not score it", KEY not in keys("December 2026"))
ok("e3 the start month itself scores it", KEY in keys("January 2027"))
ok("e4 so does every month after", KEY in keys("February 2027") and KEY in keys("March 2028"))
# THE TRAP. As text, 'January 2027' < 'December 2026' — a string comparison would have scored the new
# metric in December and every earlier month whose name sorts late, and passed a casual reading.
# THE TRAP, stated as the comparison that actually goes wrong. 'December 2027' is ELEVEN MONTHS
# AFTER 'January 2027', and sorts BEFORE it as text — so `asked >= start` on the raw strings drops
# the metric for most of its first year, and reads perfectly to a casual eye.
ok("e5 the text-comparison trap is not taken",
   ("December 2027" < "January 2027")
   and KEY in keys("December 2027") and KEY in keys("August 2027")
   and KEY not in keys("December 2026") and KEY not in keys("November 2026"))
ok("e6 either period spelling works, on either side",
   KEY in keys("2027-01") and KEY in keys("January 2027", {KEY: "2027-01"})
   and KEY not in keys("2026-12", {KEY: "2027-01"}))
# A START NOBODY CAN READ MUST NOT SWITCH A METRIC OFF: the metric was declared, and silently
# dropping it is the blank that looks like "nobody sold any". A PERIOD nobody can read cannot judge a
# dated metric, so the dated one stays out — missing beats wrong on a money gate (§19.26).
ok("e7 an unreadable start leaves the metric in force", KEY in keys("January 2027", {KEY: "banana"}))
ok("e8 a month name with no year is not a period, so a dated metric is left out",
   KEY not in keys("october") and KEY not in keys(""))
ok("e9 a closed month's met count does not move when a dated metric is added",
   kf.score({"atu": 60, "protect": 90, "boostapp": 70, "familyplan": 50,
             "byod": 40, "tmr3": 75, "aal": 6, KEY: 9},
            kf.defs_in_force(EIGHT, STARTS, "November 2026"),
            {k: t for (k, _l, _c, t) in EIGHT})[:2]
   == (7, 7))
ok("e10 and from the start month it does",
   kf.score({"atu": 60, "protect": 90, "boostapp": 70, "familyplan": 50,
             "byod": 40, "tmr3": 75, "aal": 6, KEY: 9},
            kf.defs_in_force(EIGHT, STARTS, "January 2027"),
            {k: t for (k, _l, _c, t) in EIGHT})[:2]
   == (8, 8))
ok("e11 a metric nothing feeds is no_data, so declaring one moves no payout on its own",
   kf.score({"atu": 60}, kf.defs_in_force([("unlockhealth", "U", "kpi_unlockhealth_target", 1)],
                                          {"unlockhealth": "January 2027"}, "January 2027"),
            {"unlockhealth": 1})[:2] == (0, 0))
ok("e12 pure — neither function raises on rubbish",
   kf.defs_in_force(None, None, None) == () and kf.metric_in_force(None, None) is True
   and kf.defs_in_force([None, 5, ("atu",)], {}, "January 2027") == (("atu",),))

# ══════════════════════════════════════════════════════════════════════════════════════════════════
print("\n(g) A HAND-ENTERED FIGURE IS NOW A PAY INPUT, SO THE WRITE ASKS WHO IS TYPING")
# ══════════════════════════════════════════════════════════════════════════════════════════════════
# `commcalc.kpi_actual` is the home of a measured value for a registry metric no feed fills, and two
# changes of 2026-12-11 made it money: the eighth KPI is measured for payout (§COMMCALC-119) and the
# qualification gate decides whether a rep is paid at all off the met-count (§COMMCALC-120), reading a
# rep-scope row. The handler asked nobody who was typing. A stranger was refused by the middleware
# (measured: an unauthenticated GET of this path answers 401), but any signed-in user of any role was
# not — so a figure that turns commission on or off had no role gate at all.
SAVE = body_of(ROUTER, "save_kpi_actuals")
ok("g1 the write takes the caller's authorization", "authorization" in SAVE.split(":param")[0]
   and re.search(r"def save_kpi_actuals\([^)]*authorization", SAVE) is not None)
ok("g2 it dereferences the module's money-posture gate", "_require_commission_admin(" in SAVE)
ok("g3 the gate runs BEFORE anything is written",
   SAVE.index("_require_commission_admin(") < (SAVE.index(".upsert(") if ".upsert(" in SAVE
                                               else len(SAVE)))
# NOT a second role test. A handler that rolls its own "is this an admin" is the duplicate the house
# rules forbid, and it would drift from the one that degrades open for the house org.
ok("g4 it writes no role test of its own",
   not re.search(r"super_admin|caller\.get\(|role.*==.*admin", SAVE))
ok("g5 the gate itself is declared once, in this module",
   sum(1 for rel in py_files() if "def _require_commission_admin(" in read(rel)) == 1)

# ══════════════════════════════════════════════════════════════════════════════════════════════════
print("\n(f) NEGATIVE CONTROLS — each shown to fire")
# ══════════════════════════════════════════════════════════════════════════════════════════════════


def fires(label, broken_cond):
    ok("(f) a red build catches: %s" % label, not broken_cond,
       "the check PASSED on the sabotaged input — it measures nothing")


fires("the reader dropping the dereference",
      "defs_split(" in DEFS.replace("defs_split(", "_mine("))
fires("the reader answering a dated declaration with the house set",
      not re.search(r"defs_split\([^\n]*\)[\s\S]{0,80}or\s*ACTION_KPI_DEFS",
                    DEFS.replace("    in_force, pending = _kpi_failing.defs_split(out, starts, period)",
                                 "    in_force, pending = _kpi_failing.defs_split(out, starts, period) or ACTION_KPI_DEFS")))
# ...AND THE NAMED READER GROWING A FILTER OF ITS OWN, which is how two answers to "is this metric
# scored this month" come back (§COMMCALC-136).
fires("the named reader filtering instead of dereferencing the split",
      "_kpi_defs_split(" in NAMED.replace("_kpi_defs_split(", "_mine("))
fires("the money path dropping the period",
      re.search(r"'kpi_defs':\s*_kpi_defs\([^)]*,\s*period\)",
                GATHER.replace(", period)", ")")) is not None)
fires("the home comparing periods as text",
      not re.search(r"effective_from\s*[<>]", KPIF + "\nif effective_from > period: pass\n"))
fires("the eighth metric becoming a house default for every tenant",
      KEY not in [k for (k, _l, _c, _d) in tuple(kf.BUILTIN_KPI_DEFS)
                  + ((KEY, "T", "kpi_tradein_target", 3),)])
fires("a carrier logistics column being scored",
      not any(c in cols for cols in dict(kf.REP_DLAR_COLUMNS, x=("trade_ins_received",)).values()
              for c in ("trade_ins_received", "trade_ins_reimbursed")))
# d5 is sensitive to the map: drop the rep-grain declaration and the same call reads 9 off the
# STORE, which is the better-looking lie `rep_kpi_values` exists to refuse.
fires("a store figure being rolled down onto an unmeasured rep",
      kf.rep_kpi_values([(KEY, "T", "kpi_tradein_target", 3)], rep_row={},
                        store_row={"trade_ins": 9}, rep_columns={},
                        store_columns={KEY: "trade_ins"})[0][KEY] is None)
fires("an unreadable start switching a declared metric off",
      KEY not in keys("January 2027", {KEY: "banana"}))
fires("the hand-entry write losing its gate",
      "_require_commission_admin(" in SAVE.replace("_require_commission_admin(", "_pass("))
fires("the gate running after the write",
      (lambda b: b.index("_require_commission_admin(") < b.index(".upsert("))(
          SAVE.replace("    _require_commission_admin(authorization, org_id)\n", "")
          + "\n    _require_commission_admin(authorization, org_id)\n")
      if ".upsert(" in SAVE else False)
# the controls above are not vacuous: the unmodified tree is green
ok("(f) the unmodified tree is GREEN (the controls are not vacuous)", F == 0, "%d failed" % F)

print("\n%d passed, %d failed" % (P, F))
if F:
    sys.exit(1)
print("OK — a KPI declaration carries a start date, one home decides it, and no closed month is "
      "re-scored by adding a metric.")
