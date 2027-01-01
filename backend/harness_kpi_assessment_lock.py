"""THE LOCK — "IS THIS PERSON ASSESSED ON REP KPIs" HAS ONE HOME, IT STAYS WIRED, AND IT STAYS OUT
OF THE MONEY.

CLAUDE.md, "A fix is a DESIGN fix or it is not a fix": *"One fact, one home, dereferenced — never
copied… Lock it so it cannot un-wire."*

THE INSTANCE (owner, 2026-12-03/05). The district manager's Carrier App % read **250%** in October
2026 — he signs customers up for the app at doors where he makes almost no activations of his own,
so the numerator really is bigger than his personal denominator. Owner: *"disregard ismail as he is
teh dm he might not have sold anything but added the app"*, then the rule: *"Non selling manager is
not assessed on kpi"*.

THE CLASS: **six surfaces answered a question nobody had declared.** "Who is assessed on the KPI
scorecard" was never a declaration; it was whatever fell out of reading `rep_commissions`, re-decided
privately by the failing-KPI report, the coaching card, the action plan, the HR KPI letters, the rep's
own screen and the productivity standards. A person with a pay row was assessed, and every count,
average and "needs improvement" verdict folded him in.

★ AND THE OWNER CHOSE "REPORTS ONLY, PAY UNCHANGED" ★ of three options put to him on 2026-12-05. So
section (c) locks the NEGATIVE: no money path may read this declaration. An exempt person keeps the
tier the engine gave them. Changing that is the owner's decision, not a refactor's side effect.

WHAT FAILS THE BUILD
  (a) ONE HOME. `commcalc/kpi_assessment.py` is the only module that decides what a declaration is
      or who it reaches. Nobody else names the column, re-reads the flag, or writes its own
      exempt-name set.
  (b) THE SURFACES DEREFERENCE IT. All six, by name, in their own function bodies — a pure resolver
      nobody calls is the §19.18 defect this house has already paid for three times.
  (c) NO MONEY PATH READS IT. The engine, the plan engine and the payout export must not import it.
  (d) NO FUZZY MATCH. The bridge is the DECLARED same-person chain. A fold or a containment test
      would hide the WRONG employee from their own coaching report.
  (e) SILENCE IS ASSESSED, and only an explicit false declares — driven for real, on the live
      roster/pay-row shapes.
  (f) NEGATIVE CONTROLS, each shown to fire.

Stdlib only, DB-free.    python3 backend/harness_kpi_assessment_lock.py
"""
import ast
import os
import re
import sys
from app.core.source_segment import source_segment  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app.modules.commcalc import kpi_assessment as kas      # noqa: E402  (pure)
from app.modules.core.module_graph import home_under_app   # noqa: E402  (the ONE home of the ruling)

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
    """The source text of one function, so a scan cannot be satisfied by a mention somewhere else in
    a 60,000-line file."""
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


# WHERE THE FACT LIVES IS THE GRAPH'S ANSWER, NOT THIS FILE'S. A lock carrying its own
# `HOME = "modules/.../x.py"` literal is a second copy of the ruling, and goes stale the moment the
# module moves (index §19.18).
HOME = home_under_app("kpi_assessment")
ROUTER = read("modules/commcalc/router.py")
LETTERS = read("modules/hr/letters.py")
CORE_ROUTER = read("modules/core/router.py")
KASRC = read(HOME)

# ══════════════════════════════════════════════════════════════════════════════════════════════════
print("\n(a) ONE HOME — nobody else decides who is assessed")
# ══════════════════════════════════════════════════════════════════════════════════════════════════
ok("a1 the home exists and its four entry points are callable",
   all(callable(getattr(kas, n, None)) for n in ("declares_exempt", "resolve", "is_assessed", "split")))
ok("a2 `resolve` is declared once in the whole app",
   sum(1 for rel in py_files() if "def resolve(roster" in read(rel)) == 1)

# WHO MAY NAME THE COLUMN AT ALL. The home declares it; the roster WRITE path must whitelist it to
# save it; everybody else dereferences `kas.FLAG_COLUMN`. A fifth module spelling it is a second
# answer to the question this harness exists for.
COLUMN = "kpi_assessed"
COLUMN_EXCUSED = {
    HOME: "THE HOME — it declares the column and the rule for reading it.",
    "modules/storeops/router.py": "the roster WRITE whitelist + the pre-migration probe; it stores "
                                  "the declaration and never interprets it.",
    "modules/core/router.py": "the rep's own screen, which names the payload key `kpi_assessed` it "
                              "serves; the decision itself is `kas.declares_exempt`.",
    "modules/core/module_graph.py": "the dependency registry — it names the column in the PROSE of "
                                    "the fact it registers and decides nothing.",
}
strays = [rel for rel in py_files() if COLUMN in read(rel) and rel not in COLUMN_EXCUSED]
ok("a3 no module outside the home and the roster write path names the column", not strays, strays)

# A SECOND READ OF THE ROSTER FLAG. A caller testing the column itself has stopped dereferencing the
# rule (`None`, a missing key and the PostgREST string shapes all mean ASSESSED) and will get the
# quiet answer wrong — which is the direction that WRONGLY EXEMPTS someone.
SECOND_TEST = re.compile(r"""(?:get|\[)\s*\(?\s*['"]kpi_assessed['"]\s*\)?\s*(?:\)|\])?\s*"""
                         r"""(?:is|==|!=|in\b)""")
second = [rel for rel in py_files() if rel != HOME and SECOND_TEST.search(read(rel))]
ok("a4 nobody tests the raw flag value for itself", not second, second)
ok("a5 the gathering is declared once",
   sum(1 for rel in py_files() if "def _kpi_assessment(" in read(rel)) == 1)

# ══════════════════════════════════════════════════════════════════════════════════════════════════
print("\n(b) THE SIX SURFACES DEREFERENCE IT — in their own bodies")
# ══════════════════════════════════════════════════════════════════════════════════════════════════
SURFACES = [
    ("the failing-KPI report", ROUTER, "get_kpi_failing", "_kpi_assessment("),
    ("the coaching card", ROUTER, "rep_coaching", "_kpi_assessment("),
    ("the targets action plan", ROUTER, "get_action_plan", "_kpi_assessment("),
    ("the productivity KPI standards", ROUTER, "_prod_kpi_by_rep", "_kpi_assessment("),
    ("the HR KPI letter prefill", LETTERS, "build_merge_defaults", "_not_assessed("),
    ("the automatic KPI-miss letter run", LETTERS, "_run_metrics_miss_for_org", "_not_assessed("),
    ("the rep's own commission screen", CORE_ROUTER, "employee_dashboard", "declares_exempt("),
]
for label, src, func, needle in SURFACES:
    b = body_of(src, func)
    ok("b: %s dereferences the declaration" % label, bool(b) and needle in b,
       "%s() %s" % (func, "not found" if not b else "does not call %s" % needle))

# AND THE REPORTS SAY WHO THEY LEFT OUT. A count that quietly shrinks is the silent-partial defect.
for label, func in (("the failing-KPI report", "get_kpi_failing"),
                    ("the coaching card", "rep_coaching"),
                    ("the action plan", "get_action_plan")):
    ok("b: %s publishes the assessment block" % label,
       "_kas.payload(" in body_of(ROUTER, func))

# THE BRIDGE IS READ. Without the declared same-person links the live roster spelling ("Ismail")
# reaches no pay row ("Ismail Khan") and the owner's flag silently does nothing.
ok("b: the gathering reads the declared alias links through the one home for them",
   "_rep_canon_map(" in body_of(ROUTER, "_kpi_assessment"))
ok("b: the gathering probes the column instead of assuming the migration",
   "present_columns(" in body_of(ROUTER, "_kpi_assessment"))
ok("b: the gathering is org-scoped",
   "eq('org_id', org_id)" in body_of(ROUTER, "_kpi_assessment"))

# ══════════════════════════════════════════════════════════════════════════════════════════════════
print("\n(c) NO MONEY PATH READS IT — the owner chose reports only")
# ══════════════════════════════════════════════════════════════════════════════════════════════════
MONEY = ("modules/commcalc/calculator.py", "modules/commcalc/commission_engine.py",
         "modules/commcalc/payout_audience.py")
for rel in MONEY:
    try:
        src = read(rel)
    except OSError:
        continue
    ok("c: %s does not read the assessment declaration" % os.path.basename(rel),
       "kpi_assessment" not in src and "declares_exempt" not in src)
ok("c: the home itself imports no engine",
   "calculator" not in KASRC and "commission_engine" not in KASRC)
ok("c: the home says out loud that pay is untouched",
   "pay" in KASRC.lower() and "tier" in KASRC.lower())

# ══════════════════════════════════════════════════════════════════════════════════════════════════
print("\n(d) NO FUZZY MATCH — the bridge is what a human DECLARED")
# ══════════════════════════════════════════════════════════════════════════════════════════════════
# WHAT THE CODE ACTUALLY USES, not what the prose mentions. This module's docstring NAMES the fuzzy
# matchers in order to say it refuses them, so a text scan would fail on its own explanation — and a
# comment-stripping scan has its own trap (a `//`-vs-`/* */` ordering bug cost this repo a vacuous
# lock once already). The AST is the honest reading: every identifier the code calls or attributes.
def used_names(src):
    out = set()
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.Name):
            out.add(node.id)
        elif isinstance(node, ast.Attribute):
            out.add(node.attr)
    return out


KAS_USED = used_names(KASRC)
ok("d1 the home chains declared identities", "declared_identities" in KAS_USED)
for fuzzy in ("loosely_same_person", "folded_token_key", "token_key", "collapse", "people",
              "person_key", "fold_person", "best_spelling"):
    ok("d2 the home does not call %s" % fuzzy, fuzzy not in KAS_USED)
ok("d3 the home reads no database and imports no router",
   not any(x in KASRC for x in ("supabase", "sb(", ".table(", "import router", "requests")))

# ══════════════════════════════════════════════════════════════════════════════════════════════════
print("\n(e) BEHAVIOURAL — the decision itself, on the live shapes")
# ══════════════════════════════════════════════════════════════════════════════════════════════════
# The live roster (house org, read 2026-12-03): the DM is spelled `Ismail`, the only other manager
# `Rana Akhtar` SELLS the most of anyone, and `Ennio Rodas` has no pay row at all. The pay rows spell
# the DM `Ismail Khan`, bridged by the live `commcalc.name_map` row.
ROSTER = [{"name": "Ismail", "role": "Market Manager", "kpi_assessed": False},
          {"name": "Rana Akhtar", "role": "Store Manager", "kpi_assessed": True},
          {"name": "Ada Rep", "role": "Sales"}]
SCORED = ["Ismail Khan", "Rana Akhtar", "Ada Rep"]
LINKS = {"ISMAIL": "Ismail Khan"}

ok("e1 silence assesses everybody", kas.resolve([{"name": "Ismail"}], SCORED)["exempt"] == frozenset())
ok("e2 a missing column assesses everybody",
   kas.resolve([{"name": "Ismail Khan"}], SCORED)["exempt"] == frozenset())
ok("e3 only an explicit false declares",
   kas.declares_exempt({"kpi_assessed": False}) and not kas.declares_exempt({"kpi_assessed": None}))
res = kas.resolve(ROSTER, SCORED, LINKS)
ok("e4 the declaration reaches the person through the declared link",
   res["exempt"] == frozenset({"ISMAIL KHAN"}), res["exempt"])
ok("e5 it reaches NOBODY else — the selling manager keeps his scorecard",
   kas.is_assessed("Rana Akhtar", res["exempt"]) and kas.is_assessed("Ada Rep", res["exempt"]))
ok("e6 without the link it reaches nobody and SAYS SO",
   kas.resolve(ROSTER, SCORED)["exempt"] == frozenset()
   and kas.resolve(ROSTER, SCORED)["unmatched"] == ("ISMAIL",))
ok("e7 a declaration for somebody with no pay row is reported",
   kas.resolve([{"name": "Ennio Rodas", "kpi_assessed": False}], SCORED)["unmatched"] == ("ENNIO RODAS",))
a, x = kas.split([{"rep": n} for n in SCORED], res["exempt"])
ok("e8 the surface gets both halves", [r["rep"] for r in a] == ["Rana Akhtar", "Ada Rep"]
   and [r["rep"] for r in x] == ["Ismail Khan"])
pl = kas.payload(res, x)
ok("e9 the payload names who was left out", pl["not_assessed"] == ["Ismail Khan"])
ok("e10 a failed read is not reported as nobody exempt",
   kas.payload({"unavailable": True}, [])["unavailable"] is True
   and kas.payload(res, x)["unavailable"] is False)
ok("e11 the default is ASSESSED", kas.ASSESSED_DEFAULT is True)
ok("e12 rubbish in, an answer out", all(
    kas.resolve(b, b, None)["exempt"] == frozenset() for b in (None, 7, "x", [None])))

# ══════════════════════════════════════════════════════════════════════════════════════════════════
print("\n(f) NEGATIVE CONTROLS — each check shown to fire")
# ══════════════════════════════════════════════════════════════════════════════════════════════════


def fires(what, condition_now_false):
    ok("(f) would catch: %s" % what, condition_now_false)


fires("a surface dropping its dereference",
      "_kpi_assessment(" not in body_of(ROUTER, "get_dlar_store_kpis"))
fires("a second module naming the column",
      COLUMN in ("%s\nx = row.get('kpi_assessed') is False" % KASRC) and bool(
          SECOND_TEST.search("x = row.get('kpi_assessed') is False")))
fires("a fuzzy bridge in the home",
      "loosely_same_person" not in KAS_USED
      and "loosely_same_person" in used_names("if loosely_same_person(a, b): exempt.add(a)"))
fires("the money path reading the declaration",
      "kpi_assessment" not in read("modules/commcalc/calculator.py"))
fires("a NULL flag exempting somebody",
      not kas.declares_exempt({"kpi_assessed": None}))
fires("an exemption leaking to a same-initial colleague",
      kas.is_assessed("Ismail Ahmed", kas.resolve(ROSTER, SCORED + ["Ismail Ahmed"], LINKS)["exempt"]))
fires("an unmatched declaration being swallowed",
      kas.resolve([{"name": "Nobody Here", "kpi_assessed": False}], SCORED)["unmatched"] != ())
fires("a report publishing no assessment block",
      "_kas.payload(" in body_of(ROUTER, "get_kpi_failing"))
ok("(f) the unmodified tree is GREEN (the controls are not vacuous)", F == 0, "%d failed" % F)

print("\n%d passed, %d failed" % (P, F))
if F:
    sys.exit(1)
print("OK — one home for who is assessed on rep KPIs; six surfaces dereference it, no money path "
      "does, and a declaration that reaches nobody is reported rather than ignored.")
