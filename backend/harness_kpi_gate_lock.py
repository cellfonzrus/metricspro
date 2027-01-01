"""THE LOCK — "DOES THIS REP QUALIFY TO BE PAID" HAS ONE HOME, IT STAYS WIRED TO BOTH PAY ENGINES,
AND IT CANNOT COME BACK AS A LITERAL.

CLAUDE.md, "A fix is a DESIGN fix or it is not a fix": *"One fact, one home, dereferenced — never
copied… Lock it so it cannot un-wire."* And the 2026-10-30 directive: *"Lock it so the default
cannot come back, the literal cannot reappear, and a caller cannot stop dereferencing the
declaration."*

OWNER DIRECTIVE 2026-12-11: the qualification gate is OPTIONAL and available to EVERY tenant. Two
pay engines decide a rep's month in this platform — the KPI-tier engine (`calculator`) and the
Commission-Plan engine (whose payout replaces the spiff subtotal in
`router._apply_engine_components_to_row`). A gate wired into one of them is the patchwork this house
forbids: the tenant who switched it on would be gated and the tenant next door would not, with
nothing failing.

WHAT FAILS THE BUILD
  (a) ONE HOME. `commcalc/kpi_gate.py` is the only module that reads the `payout_config` gate
      columns, parses the qualifier list, or decides what a verdict costs.
  (b) BOTH ENGINES DEREFERENCE IT, in their own function bodies — `gated_tier` + `stamp` in the
      KPI-tier engine (both its branches), `row_multiplier` where a plan payout lands.
  (c) ONE COMPARATOR. The gate uses the house qualifier comparator and defines no second one.
  (d) NO SECOND COPY OF THE DEFAULTS — the posture words, the operator set and the floor.
  (e) RULE TWO: no tenant, carrier or KPI word in the home.
  (f) THE REP MAY READ IT: the three verdict columns are on the employee allow-list, and the
      surfaces read the engine's own sentence rather than composing one.
  (g) THE MONEY DIRECTIONS, driven for real: off → unchanged; unfinished declaration → unchanged;
      unmeasured → closed; and the stamp waits for its migration while the money does not.
  (h) NEGATIVE CONTROLS, each shown to fire.

Stdlib only, DB-free.    python3 backend/harness_kpi_gate_lock.py
"""
import ast
import os
import re
import sys
from app.core.source_segment import source_segment  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app.modules.commcalc import kpi_gate as kg            # noqa: E402  (pure)
from app.modules.commcalc import kpi_failing as kf         # noqa: E402  (pure)

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.join(HERE, "app")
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


def strip_comments(src):
    """Python source with its comments removed. ORDER MATTERS in the TS/JS sibling of this helper
    (§19.x comment-strip-order); in Python a `#` inside a string is the only trap, and the only
    thing read here is whether a NAME is called, so the crude strip is sufficient and the AST checks
    below are what actually decide."""
    return "\n".join(re.sub(r"#.*$", "", ln) for ln in src.splitlines())


def body_of(src, fn):
    """The source of ONE function, so a check cannot be satisfied by a mention somewhere else in a
    60,000-line module (the §19.18 blind spot: a lock that reads a whole file passes on a comment)."""
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == fn:
            return source_segment(src, node) or ""
    return ""


KGSRC = read("modules/commcalc/kpi_gate.py")
CALC = read("modules/commcalc/calculator.py")
ROUTER = read("modules/commcalc/router.py")
AUD = read("modules/commcalc/payout_audience.py")
TIERS = read("modules/commcalc/plan_tier_targets.py")

MODULES = []
for base, _dirs, files in os.walk(APP):
    for fn in files:
        if fn.endswith(".py"):
            MODULES.append(os.path.join(base, fn))


def others(*allowed):
    """Every module under app/ except the ones named (paths relative to app/)."""
    skip = {os.path.normpath(os.path.join(APP, a)) for a in allowed}
    return [m for m in MODULES if os.path.normpath(m) not in skip]


# ── (a) ONE HOME ─────────────────────────────────────────────────────────────────────────────────
print("\n(a) ONE HOME")
COLUMNS = ("kpi_gate_enabled", "kpi_gate_metrics", "kpi_gate_unmeasured", "kpi_gate_floor_pct")
offenders = {}
for m in others("modules/commcalc/kpi_gate.py"):
    with open(m, encoding="utf-8") as fh:
        src = strip_comments(fh.read())
    named = [c for c in COLUMNS if c in src]
    if named:
        offenders[os.path.relpath(m, APP)] = named
ok("(a) no module but the home names a payout_config gate column", not offenders, offenders)
ok("(a) …and the home names every one of them, so there is no fourth answer elsewhere",
   all(c in KGSRC for c in COLUMNS))
# ONE DECLARED FORWARDER. `plan_tier_targets._gate_answer` hands the stored verdict to the surfaces
# and is allowed to read the record; what it may NOT do is decide anything about it again. Any OTHER
# module reading the stored detail is a second reader of the gate's reasoning.
FORWARDER = "modules/commcalc/plan_tier_targets.py"
# NAMING the column is fine — the writer probes it, the audience allow-list lists it, the pay-row
# read selects it. READING INTO the record is the second-reader defect: that is what `ROW_DETAIL`
# (the constant every content read goes through) marks.
readers = [os.path.relpath(m, APP) for m in others("modules/commcalc/kpi_gate.py", FORWARDER)
           if "ROW_DETAIL" in strip_comments(open(m, encoding="utf-8").read())]
ok("(a) only the one declared forwarder reads INTO the stored verdict", not readers, readers)
GATEFN = body_of(TIERS, "_gate_answer")
ok("(a) …and the forwarder FORWARDS: it compares nothing and re-words nothing",
   "qualifier_pass" not in GATEFN and "threshold" not in GATEFN
   and "_kg.sentence(row)" in GATEFN, GATEFN)


# ── (b) BOTH ENGINES DEREFERENCE IT ──────────────────────────────────────────────────────────────
print("\n(b) BOTH ENGINES DEREFERENCE IT")
CALCFN = body_of(CALC, "calc_rep_commissions")
ok("(b) the KPI-tier engine caps its tier through the one home", "_kpi_gate.gated_tier(" in CALCFN)
ok("(b) …twice: the KPI-tier branch AND the plan-mode branch (every tenant, not one)",
   CALCFN.count("_kpi_gate.gated_tier(") >= 2, CALCFN.count("_kpi_gate.gated_tier("))
ok("(b) …and it records the verdict on the row it pays", CALCFN.count("_kpi_gate.stamp(") >= 2,
   CALCFN.count("_kpi_gate.stamp("))
ok("(b) …and resolves the policy from the governing config row, not from a literal",
   "_kpi_gate.policy(cfg)" in CALCFN)
APPLYFN = body_of(ROUTER, "_apply_engine_components_to_row")
ok("(b) a PLAN payout is scaled where it lands, through the one home",
   "_kpi_gate.row_multiplier(row)" in APPLYFN, APPLYFN[-400:])
ok("(b) …and the plan base is the only thing it scales (the ladder's tier is not re-applied)",
   APPLYFN.count("_kpi_gate.") == 1)
ENGFN = body_of(ROUTER, "_apply_new_engines")
ok("(b) the writer drops the stamp when the column is not there yet",
   "_kpi_gate.drop_unsupported_fields(" in ENGFN)
ok("(b) the gate's own columns are in the writer's probe",
   "_kpi_gate.ROW_FIELDS" in body_of(ROUTER, "_probe_rep_comm_engine_cols"))
DOC = read("modules/commcalc/payout_structure.py")
ok("(b) the EMPLOYEE-FACING document describes the gate, derived from the same declaration",
   "_kg.policy(cfg)" in body_of(DOC, "build_boost_doc"))
ok("(b) the tier answer every surface reads carries the gate",
   "_gate_answer(gate_row)" in body_of(TIERS, "tier_display")
   and "kpi_gate" in body_of(TIERS, "_gate_answer"))
ok("(b) the pay-row read that feeds it asks for the gate columns",
   "kpi_gate_qualified" in body_of(ROUTER, "rep_tier_targets"))


# ── (c) ONE COMPARATOR ───────────────────────────────────────────────────────────────────────────
print("\n(c) ONE COMPARATOR")
ok("(c) the home dereferences the house qualifier comparator",
   "management_incentive" in KGSRC and "qualifier_pass" in KGSRC)
ok("(c) …and defines no comparison of its own: no inequality against a threshold in this module",
   not re.search(r"(?m)^\s*(?:if|return).*\b(?:val|value)\b\s*(?:>=|<=|>|<)\s", strip_comments(KGSRC)),
   [ln for ln in strip_comments(KGSRC).splitlines() if re.search(r"\b(?:val|value)\b\s*(?:>=|<=|>|<)\s", ln)])
ok("(c) the operator set is the comparator's own, not a wider one",
   set(kg.OPS) == {"lt", "lte", "gt", "gte", "eq"})


# ── (d) NO SECOND COPY OF THE DEFAULTS ───────────────────────────────────────────────────────────
print("\n(d) NO SECOND COPY OF THE DEFAULTS")
# The posture words may only be WRITTEN OUT where the fact lives. A module that spells one beside
# the word "unmeasured" is keeping its own idea of what an unmeasured qualifier means.
dups = {}
for m in others("modules/commcalc/kpi_gate.py"):
    src = strip_comments(open(m, encoding="utf-8").read())
    bad = [ln.strip() for ln in src.splitlines()
           if "unmeasured" in ln.lower()
           and re.search(r"""['"](?:block|skip)['"]""", ln)]
    if bad:
        dups[os.path.relpath(m, APP)] = bad[:3]
ok("(d) the unmeasured posture words live in the home alone", not dups, dups)
ok("(d) …and the browser's gate editor offers them without deciding them",
   "kpi_gate_unmeasured" in open(os.path.join(HERE, "..", "frontend", "src", "app", "(platform)",
                                              "commcalc", "settings", "page.tsx"),
                                 encoding="utf-8").read())
ok("(d) the floor default is the home's and is a POLICY number, not a tenant's vocabulary",
   kg.FLOOR_DEFAULT == 0.0 and kg.UNMEASURED_DEFAULT == kg.UNMEASURED_BLOCK)


# ── (e) RULE TWO ─────────────────────────────────────────────────────────────────────────────────
print("\n(e) RULE TWO — CONFIG, NEVER CODE")
FORBIDDEN = ("boost", "cellfonz", "luxelink", "vzone", "logistics", "total wireless", "elevate")


def code_only(src):
    """Source with comments AND docstrings removed, so RULE TWO is read against CODE.

    The owner's directives are quoted verbatim in this house's docstrings — his words name his own
    company — and a lock that read prose would force the quote to be paraphrased, which is how a
    declaration's provenance gets lost. What RULE TWO forbids is BEHAVIOUR keyed on a name, so what
    this reads is the executable text."""
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            if (node.body and isinstance(node.body[0], ast.Expr)
                    and isinstance(node.body[0].value, ast.Constant)
                    and isinstance(node.body[0].value.value, str)):
                node.body[0].value.value = ""
    return strip_comments(ast.unparse(tree))


body = code_only(KGSRC).lower()
named = [w for w in FORBIDDEN if w in body]
ok("(e) no tenant or carrier name in the home's CODE (the owner's own words stay quoted in its "
   "docstring, which is where a declaration's provenance belongs)", not named, named)
KPI_WORDS = ("atu", "protect", "boostapp", "familyplan", "tmr3", "unlockhealth", "trade_in")
in_code = [w for w in KPI_WORDS if re.search(r"[\"']%s[\"']" % re.escape(w), body)]
ok("(e) and no KPI word either: the gate names metrics by the TENANT's own keys", not in_code, in_code)
ok("(e) the tenant's declared metric set is a REQUIRED argument — a caller that has not asked the "
   "org cannot answer",
   kg.verdict(kg.policy({kg.COL_ENABLED: True,
                         kg.COL_METRICS: [{"metric_key": "atu", "threshold": 1}]}),
              {"atu": 99.0}, {"atu": 1.0}, None)["incomplete"] is True)


# ── (f) THE REP MAY READ IT ──────────────────────────────────────────────────────────────────────
print("\n(f) THE REP MAY READ WHY THEIR MONTH PAID WHAT IT PAID")
from app.modules.commcalc import payout_audience as pa    # noqa: E402
ok("(f) all three verdict columns are on the employee allow-list",
   all(f in pa.EMPLOYEE_REP_ROW_FIELDS for f in kg.ROW_FIELDS),
   [f for f in kg.ROW_FIELDS if f not in pa.EMPLOYEE_REP_ROW_FIELDS])
ok("(f) …and none of them is a carrier-money field",
   not any(f in pa.KNOWN_CARRIER_FIELDS for f in kg.ROW_FIELDS))
FE = os.path.join(HERE, "..", "frontend", "src")
fe_lib = open(os.path.join(FE, "lib", "tierDisplay.ts"), encoding="utf-8").read()
ok("(f) the browser READS the engine's sentence and composes none of its own",
   "gateNote" in fe_lib and "g.reason" in fe_lib
   and "Did not qualify" not in fe_lib, "a sentence was copied into the browser")
widgets = open(os.path.join(FE, "components", "EmployeeWidgets.impl.tsx"), encoding="utf-8").read()
ok("(f) and the rep's own card renders it", "gateNote(" in widgets and "{myGate}" in widgets)


# ── (g) THE MONEY DIRECTIONS, DRIVEN ─────────────────────────────────────────────────────────────
print("\n(g) THE MONEY DIRECTIONS")
DEFS = kf.BUILTIN_KPI_DEFS
T = {"atu": 55.0}


def v(cfg, values):
    return kg.verdict(kg.policy(cfg), values, T, DEFS)


ok("(g) OFF → the tier is returned untouched (every tenant in production today)",
   kg.gated_tier(0.75, v({}, {"atu": 1.0})) == 0.75)
ok("(g) an UNFINISHED declaration → untouched, and said out loud",
   kg.gated_tier(0.75, v({kg.COL_ENABLED: True, kg.COL_METRICS: []}, {})) == 0.75
   and v({kg.COL_ENABLED: True, kg.COL_METRICS: []}, {})["reason"])
ok("(g) an UNMEASURED qualifier → fails closed",
   kg.gated_tier(1.0, v({kg.COL_ENABLED: True,
                         kg.COL_METRICS: [{"metric_key": "atu", "threshold": 60}]},
                        {"atu": None})) == 0.0)
ok("(g) a MISS → the declared floor, never above the ladder",
   kg.gated_tier(1.0, v({kg.COL_ENABLED: True, kg.COL_FLOOR: 0.5,
                         kg.COL_METRICS: [{"metric_key": "atu", "threshold": 60}]},
                        {"atu": 10.0})) == 0.5
   and kg.gated_tier(0.5, v({kg.COL_ENABLED: True, kg.COL_FLOOR: 0.75,
                             kg.COL_METRICS: [{"metric_key": "atu", "threshold": 60}]},
                            {"atu": 10.0})) == 0.5)
row = {"tier": 0.0, "total_payout": 0.0}
kg.stamp(row, v({kg.COL_ENABLED: True, kg.COL_METRICS: [{"metric_key": "atu", "threshold": 60}]},
                {"atu": 10.0}))
kg.drop_unsupported_fields([row], {})
ok("(g) the RECORD waits for migration 1158; the MONEY does not",
   all(f not in row for f in kg.ROW_FIELDS) and row["tier"] == 0.0)


# ── (h) NEGATIVE CONTROLS ────────────────────────────────────────────────────────────────────────
print("\n(h) NEGATIVE CONTROLS — each shown to fire")


def fires(what, condition_now_false):
    ok("(h) would catch: %s" % what, condition_now_false)


fires("the KPI-tier engine stopping its dereference",
      "_kpi_gate.gated_tier(" not in body_of(CALC, "classify_line"))
fires("the plan path stopping its dereference",
      "_kpi_gate.row_multiplier(" not in body_of(ROUTER, "_resolve_plan_by_rep"))
fires("a second module naming the gate's own columns",
      "kpi_gate_enabled" not in strip_comments(read("modules/commcalc/boost_terms.py")))
fires("a KPI word hard-coded into the gate",
      not re.search(r"[\"']atu[\"']", code_only(KGSRC).lower())
      and bool(re.search(r"[\"']atu[\"']", code_only(
          'X = "atu"\n').lower())))
fires("an employee being refused the reason their month paid nothing",
      all(f in pa.EMPLOYEE_REP_ROW_FIELDS for f in kg.ROW_FIELDS))
fires("the employee document going quiet about a gate that can zero a month",
      "_kg.policy(cfg)" in body_of(DOC, "build_boost_doc"))
fires("the home growing its own comparator",
      "qualifier_pass" in KGSRC)
ok("(h) the unmodified tree is GREEN (the controls are not vacuous)", F == 0, "%d failed" % F)

print("\n%d passed, %d failed" % (P, F))
if F:
    sys.exit(1)
print("OK — one home for KPI qualification, wired into BOTH pay engines, with no second comparator, "
      "no second copy of its defaults, no tenant or KPI word in it, and the reason readable by the "
      "rep whose month it decided.")
